"""G2 reads replacement and top-up runs; a lost run's partial trace is reported descriptively (signed G2 addendum
of 2026-12-09 to the FEWER_SELECTION_RUNS record, ``docs/decisions/2026-12-09-paper1-fewer-selection-runs-g2-addendum.md``
§1-§5; reviewer ruling 2026-12-09 Q39).

§1: a COMPLETE replacement run (seed 127/131/137, SELECTION) stands in the lost run's (cell, seed) slot. §2: a run still
lost is flagged ``FEWER_SELECTION_RUNS`` (id, split, reason) and G2 runs on the runs present; a load with no run left is
NOT_EVALUATED. §3: the lost run's partial admission trace (decisions, blocked decisions, max_running, preempted
attempts) is reported with ``gate: False`` and never changes the outcome. §4: a COMPLETE top-up run (seed 113, TRAIN)
stands in a lost TRAIN run of its cell, else it is an extra run. Without the new inputs the output is unchanged.

Synthetic trees with real run ids and real-format admission traces (FIRST_SCHEDULED / COMPLETED with the scheduler's
running_ids / waiting_ids, decision ids). No FINAL data."""

from __future__ import annotations

import hashlib
import json
import random
import shutil
from pathlib import Path

import pytest

from analysis.preregistered import wp5_gates as w
from tests.analysis.campaign_fixture import RunSpec, build_campaign, rehash_assets, rehash_bundle
from tests.analysis.v4_dev_tree_fixture import _patch_bundle, _simulate, build_dev_tree
from tests.analysis.v4_replacement_tree_fixture import (
    REPLACEMENT_CONFIG,
    build_dev_tree_with_replacement,
)
from tests.analysis.v4_topup_tree_fixture import (
    SELECTION_SCHEMA,
    start_report_path,
    write_start_report,
)

DEV = "nvidia-campaign-v4-dev"
REPL = "nvidia-campaign-v4-dev-replacement"
TOPUP = "nvidia-campaign-v4-dev-topup"
CT = ("PARTIAL", "CLIENT_TIMEOUT_CONFIRMED_STOP")
N_REQ = 12
FLAG_KEY = "fewer_selection_runs"
LOST_TRACE_KEY = "lost_run_traces_descriptive"


def dev_id(cell: str, seed: int) -> str:
    return f"{DEV}-main7b-OPEN-DEV-{cell}-NATURAL_EOS-seed{seed}"


def topup_id(cell: str) -> str:
    return f"{TOPUP}-main7b-OPEN-DEV-{cell}-NATURAL_EOS-seed113"


@pytest.fixture(autouse=True)
def _dev_config_bound(monkeypatch):
    """The replacement rule checks the DEV config against ``release.json`` ``file_digests`` (Q43.3); these
    fixtures depend on neither the committed nor an interim descriptor: the recorded digest is the config's own."""
    import paper1.nvidia_replacement as nr

    monkeypatch.setattr(nr, "_recorded_dev_config_sha256",
                        lambda root: hashlib.sha256((Path(root) / nr.DEV_CONFIG_RELPATH).read_bytes()).hexdigest())


def _g2_ready(campaign: Path, run_id: str) -> None:
    """Real-format trace for G2: every event carries the scheduler's ``waiting_ids`` (empty here: the fixture's
    K-slot engine never queues) and every request row a ``preemption_count``."""
    run_dir = campaign / "raw" / run_id
    path = run_dir / "evidence" / "admission-trace.jsonl"
    events = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    for event in events:
        event.setdefault("waiting_ids", [])
    _write_trace(campaign, run_id, events, [0] * _rows(campaign, run_id))


def _rows(campaign: Path, run_id: str) -> int:
    return len(json.loads((campaign / "raw" / run_id / "bundle.json").read_text())["outcome"]["request_rows"])


def _write_trace(campaign: Path, run_id: str, events: list[dict], preemptions: list[int]) -> None:
    run_dir = campaign / "raw" / run_id
    data = "".join(json.dumps(e, sort_keys=True) + "\n" for e in events).encode()
    (run_dir / "evidence").mkdir(exist_ok=True)
    (run_dir / "evidence" / "admission-trace.jsonl").write_bytes(data)
    bundle = json.loads((run_dir / "bundle.json").read_text())
    bundle["outcome"]["raw_evidence"]["sidecars"] = {
        "admission-trace.jsonl": {"sha256": hashlib.sha256(data).hexdigest()}}
    for row, count in zip(bundle["outcome"]["request_rows"], preemptions, strict=True):
        row["preemption_count"] = count
    (run_dir / "bundle.json").write_text(json.dumps(bundle))
    rehash_bundle(campaign, run_id)


def _set_status(campaign: Path, run_id: str, status: tuple[str, str | None]) -> None:
    path = campaign / "manifest" / "campaign-ledger.json"
    ledger = json.loads(path.read_text())
    ledger["runs"][run_id]["status"], ledger["runs"][run_id]["reason"] = status
    path.write_text(json.dumps(ledger))


def _open_dev_main(campaign: Path) -> list[str]:
    ledger = json.loads((campaign / "manifest" / "campaign-ledger.json").read_text())
    return sorted(rid for rid, e in ledger["runs"].items()
                  if e.get("stage") == "OPEN-DEV" and e.get("split") in ("TRAIN", "SELECTION")
                  and "-main7b-" in rid and (campaign / "raw" / rid / "evidence" / "admission-trace.jsonl").is_file())


# a lost run's partial trace that would FAIL G2 (a) and push the blocked fraction up if it were gated:
# 20 requests run at once (> K = 16) and every decision leaves a request waiting
def _bad_trace() -> list[dict]:
    events, running = [], []
    for i in range(20):
        events.append({"event_kind": "QUEUED", "engine_request_id": f"q{i}", "monotonic_ns": 10 * i,
                       "decision_id": None, "running_ids": list(running), "waiting_ids": [f"q{i}"]})
        running.append(f"q{i}")
        events.append({"event_kind": "FIRST_SCHEDULED", "engine_request_id": f"q{i}", "monotonic_ns": 10 * i + 5,
                       "decision_id": f"d{i}", "running_ids": list(running), "waiting_ids": ["q-late"]})
    return events


def _world(tmp_path: Path, *, replacement: str | None = None, lost_train: tuple[tuple[str, int], ...] = (),
           lost_other: tuple[tuple[str, int], ...] = (), topup_cells: tuple[str, ...] = (),
           lost_trace: list[dict] | None = None):
    """(DEV campaign, assets, replacement campaign or None, top-up campaign or None, lost run ids).

    ``replacement``: "complete" (RHO075 seed 61 lost, its seed-127 replacement COMPLETE) or "lost" (the replacement
    PARTIAL too); ``lost_train`` / ``lost_other``: DEV OPEN-DEV runs set PARTIAL CLIENT_TIMEOUT_CONFIRMED_STOP;
    ``topup_cells``: cells with a COMPLETE seed-113 TRAIN run in the top-up campaign."""
    rep = None
    lost: list[str] = []
    if replacement is None:
        tree = build_dev_tree(tmp_path / "tree", n_req=N_REQ)
    else:
        world = build_dev_tree_with_replacement(tmp_path, n_req=N_REQ)
        tree, rep = world.tree, world.replacement
        lost.append(world.lost_run)
        if replacement == "lost":
            _set_status(rep, world.replacement_run, CT)
    campaign, assets = tree.campaign, tree.assets
    for rid in _open_dev_main(campaign):
        _g2_ready(campaign, rid)
    if rep is not None:
        for rid in _open_dev_main(rep):
            _g2_ready(rep, rid)
    for cell, seed in (*lost_train, *lost_other):
        _set_status(campaign, dev_id(cell, seed), CT)
        lost.append(dev_id(cell, seed))
    if lost_trace is not None:
        for rid in lost:
            rows = _rows(campaign, rid)
            _write_trace(campaign, rid, lost_trace, [1] + [0] * (rows - 1))
            _set_status(campaign, rid, CT)  # rehash_bundle keeps the status; set again for clarity
    top = None
    if topup_cells:
        specs, sims = [], {}
        for k, cell in enumerate(topup_cells):
            rid, rho = topup_id(cell), int(cell[3:]) / 100.0
            attempts, c_adm, timing = _simulate(rid, N_REQ, rho, "NATURAL_EOS", random.Random(113 + k), 0.05, False)
            specs.append(RunSpec(rid, cell, "TRAIN", 113, "NATURAL_EOS", attempts, stage="OPEN-DEV", model_id="main7b"))
            sims[rid] = (c_adm, timing, rho)
        top, top_assets = build_campaign(tmp_path / "topup", specs, campaign_id=TOPUP)
        for rid, (c_adm, timing, rho) in sims.items():
            _patch_bundle(top, rid, c_adm, timing, rho=rho, split="TRAIN")
            _g2_ready(top, rid)
        # a self-qualified top-up campaign (reviewer ruling 2026-12-09 Q41: G2 reads the top-up through the shared
        # eligibility check): the selection file and the campaign's own start check (note of 2026-12-08 line 7)
        (top / "manifest" / "topup-selection.json").write_text(json.dumps({
            "schema": SELECTION_SCHEMA,
            "cells": [{"stage": "OPEN-DEV", "cell_id": cell, "gate": "C_ADM"} for cell in topup_cells]}))
        write_start_report(top, "main7b", [("OPEN-DEV", cell) for cell in topup_cells])
        # the top-up's own asset tree, as its export carries it (reviewer round-16 ruling item 56, D9)
        shutil.copytree(top_assets, top / "workload")
        inv = assets / "workloads" / "measurement-closed-inventory.jsonl"
        inv.write_text(inv.read_text() + (top_assets / "workloads" / "measurement-closed-inventory.jsonl").read_text())
        rehash_assets(assets)
    return campaign, assets, rep, top, lost


def _g2_runs(g2) -> int:
    """Runs of the WP5 §3 G2 cells (the DEV tree also holds OPEN-DEV RHO020 TRAIN runs, read by G2 as today)."""
    return sum(1 for r in g2["runs"].values() if r["cell_id"] in ("RHO040", "RHO075", "RHO092"))


def _inputs(campaign, assets, rep=None, top=None, **kw):
    return w.dev_wp5_inputs(campaign, assets, replacement_campaign_dir=rep,
                            replacement_campaign_config=None if rep is None else REPLACEMENT_CONFIG,
                            topup_campaign_dir=top, **kw)


# ---- reproducer (today) and §1: the replacement stands in the lost run's slot ---------------------------------


def test_a_lost_selection_run_with_a_complete_replacement_is_not_evaluated_without_the_replacement(tmp_path):
    campaign, assets, _rep, _top, _lost = _world(tmp_path, replacement="complete")
    g2 = w.dev_wp5_inputs(campaign, assets)["g2"]  # today: DEV only
    assert g2["missing_cells_or_seeds"] == ["RHO075|61"] and g2["outcome"] == "NOT_EVALUATED"
    assert FLAG_KEY not in g2 and LOST_TRACE_KEY not in g2  # no new key without the new inputs


def test_addendum_1_the_complete_replacement_fills_the_lost_slot(tmp_path):
    campaign, assets, rep, _top, (lost,) = _world(tmp_path, replacement="complete")
    g2 = _inputs(campaign, assets, rep)["g2"]
    rid = f"{REPL}-main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed127"
    assert g2["missing_cells_or_seeds"] == [] and g2["rejected_runs"] == []
    assert g2["outcome"] == "PASS" and g2["k_origin"] == "CONFIGURED" and g2["K"] == 16
    assert g2["runs"][rid]["stands_in_for"] == lost and g2["runs"][rid]["campaign"] == "REPLACEMENT"
    assert g2["runs"][rid]["cell_id"] == "RHO075" and g2["runs"][rid]["seed"] == 127
    assert g2["runs"][rid]["split"] == "SELECTION"
    assert lost not in g2["runs"] and _g2_runs(g2) == 15
    assert FLAG_KEY not in g2  # nothing stays lost
    assert g2["thresholds"] == {"k_configured": 16, "delta_blk": 0.05, "delta_pre": 0.01}  # §1.3 unchanged
    assert g2["stand_ins"] == [{"run_id": rid, "campaign": "REPLACEMENT", "stands_in_for": lost,
                                "cell_id": "RHO075", "slot_seed": 61, "seed": 127, "split": "SELECTION"}]
    assert rid in g2["blocked_state_time_descriptive"]["runs"]


def test_addendum_3_the_lost_runs_partial_trace_is_reported_and_never_gates(tmp_path):
    campaign, assets, rep, _top, (lost,) = _world(tmp_path / "bad", replacement="complete", lost_trace=_bad_trace())
    g2 = _inputs(campaign, assets, rep)["g2"]
    desc = g2[LOST_TRACE_KEY]
    assert desc["gate"] is False
    entry = desc["runs"][lost]
    assert entry["read"] is True and entry["split"] == "SELECTION" and entry["cell_id"] == "RHO075"
    # 20 decisions, the first 15 with a request waiting while fewer than K = 16 run; up to 20 running (> K)
    assert entry["decisions"] == 20 and entry["blocked_decisions"] == 15 and entry["max_running"] == 20
    assert entry["preempted_attempts"] == 1 and entry["dev_status"] == "PARTIAL"
    assert entry["dev_reason"] == "CLIENT_TIMEOUT_CONFIRMED_STOP"
    # the outcome is the one with a benign lost trace: the lost trace never enters (a)-(c)
    c2, a2, r2, _t, _l = _world(tmp_path / "good", replacement="complete")
    g2_ok = _inputs(c2, a2, r2)["g2"]
    for key in ("outcome", "K", "k_origin", "max_running", "decisions", "blocked_decisions", "blocked_fraction",
                "preempted_fraction_by_cell", "out_of_scope_cells", "missing_cells_or_seeds"):
        assert g2[key] == g2_ok[key], key
    assert g2["max_running"] <= 16


def test_addendum_3_an_unreadable_lost_trace_is_reported_with_its_reason(tmp_path):
    campaign, assets, rep, _top, (lost,) = _world(tmp_path, replacement="complete")
    (campaign / "raw" / lost / "evidence" / "admission-trace.jsonl").unlink()
    g2 = _inputs(campaign, assets, rep)["g2"]
    entry = g2[LOST_TRACE_KEY]["runs"][lost]
    assert entry["read"] is False and "no admission-trace sidecar" in entry["reason"]
    assert g2["outcome"] == "PASS"


# ---- §2: a run still lost -------------------------------------------------------------------------------------


def test_addendum_2_a_lost_replacement_leaves_the_run_lost_flagged_and_g2_on_the_runs_present(tmp_path):
    campaign, assets, rep, _top, (lost,) = _world(tmp_path, replacement="lost")
    g2 = _inputs(campaign, assets, rep)["g2"]
    assert g2["outcome"] == "PASS" and g2["missing_cells_or_seeds"] == ["RHO075|61"]
    assert lost not in g2["runs"] and _g2_runs(g2) == 14
    block = g2[FLAG_KEY]
    assert block["flag"] == "FEWER_SELECTION_RUNS"
    assert "2026-12-09-paper1-fewer-selection-runs-record.md" in block["record"]
    assert "2026-12-09-paper1-fewer-selection-runs-g2-addendum.md" in block["addendum"]
    (entry,) = block["lost_runs"]
    assert entry["lost_run_id"] == lost and entry["split"] == "SELECTION"
    assert entry["reason"] == "REPLACEMENT_LOST_ACCEPTED_FEWER_RUNS" and entry["cell_id"] == "RHO075"
    assert g2[LOST_TRACE_KEY]["runs"][lost]["read"] is True
    assert g2["replacement_excluded_runs"] == [
        {"run_id": f"{REPL}-main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed127", "reason": "ledger status PARTIAL"}]


def test_addendum_4_a_lost_train_run_without_a_top_up_is_flagged_with_its_split(tmp_path):
    campaign, assets, _rep, top, (lost,) = _world(tmp_path, lost_train=(("RHO040", 11),), topup_cells=("RHO092",))
    g2 = _inputs(campaign, assets, top=top)["g2"]
    assert g2["outcome"] == "PASS" and g2["missing_cells_or_seeds"] == ["RHO040|11"]
    (entry,) = g2[FLAG_KEY]["lost_runs"]
    assert entry["lost_run_id"] == lost and entry["split"] == "TRAIN" and entry["seed"] == 11
    assert entry["reason"] == "NO_COMPLETE_TOPUP_RUN" and entry["dev_status"] == "PARTIAL"
    # §4.4: the RHO092 top-up replaces nothing and is read as an extra run
    assert g2["runs"][topup_id("RHO092")]["campaign"] == "TOPUP"
    assert g2["runs"][topup_id("RHO092")]["stands_in_for"] is None
    assert g2["extra_runs"] == [topup_id("RHO092")] and _g2_runs(g2) == 15


def test_addendum_4_a_lost_train_run_with_a_top_up_of_its_cell_is_replaced(tmp_path):
    campaign, assets, _rep, top, (lost,) = _world(tmp_path, lost_train=(("RHO040", 29),), topup_cells=("RHO040",))
    today = w.dev_wp5_inputs(campaign, assets)["g2"]
    assert today["outcome"] == "NOT_EVALUATED" and today["missing_cells_or_seeds"] == ["RHO040|29"]  # reproducer
    g2 = _inputs(campaign, assets, top=top)["g2"]
    assert g2["outcome"] == "PASS" and g2["missing_cells_or_seeds"] == [] and FLAG_KEY not in g2
    run = g2["runs"][topup_id("RHO040")]
    assert run["stands_in_for"] == lost and run["split"] == "TRAIN" and run["seed"] == 113
    assert g2["extra_runs"] == [] and g2[LOST_TRACE_KEY]["runs"][lost]["split"] == "TRAIN"


def test_addendum_2_2_a_load_without_any_run_is_not_evaluated(tmp_path):
    every = tuple(("RHO040", s) for s in (11, 29, 47, 61, 79))
    campaign, assets, _rep, top, _lost = _world(tmp_path, lost_train=every[:2], lost_other=every[2:],
                                                topup_cells=("RHO092",))
    g2 = _inputs(campaign, assets, top=top)["g2"]
    assert g2["outcome"] == "NOT_EVALUATED" and "§2.2" in g2["reason"] and "RHO040" in g2["reason"]


def test_a_selection_loss_without_the_replacement_campaign_keeps_todays_path(tmp_path):
    campaign, assets, _rep, top, _lost = _world(tmp_path, lost_other=(("RHO092", 79),), topup_cells=("RHO092",))
    g2 = _inputs(campaign, assets, top=top)["g2"]
    assert g2["outcome"] == "NOT_EVALUATED" and g2["missing_cells_or_seeds"] == ["RHO092|79"]
    assert g2["reason"] == "an expected OPEN-DEV cell/seed is not evaluated (WP5 §3 G2)"


def test_a_loss_outside_the_fewer_scope_keeps_todays_not_evaluated(tmp_path):
    # RHO075 loses seed 61 (replacement lost) and seed 47 (no replacement named): outside record §1 (not a loss the
    # replacement rule leaves lost), so G2 stays NOT_EVALUATED as today and the refusal is reported
    campaign, assets, rep, _top, _lost = _world(tmp_path, replacement="lost", lost_other=(("RHO075", 47),))
    g2 = _inputs(campaign, assets, rep)["g2"]
    assert g2["outcome"] == "NOT_EVALUATED" and sorted(g2["missing_cells_or_seeds"]) == ["RHO075|47", "RHO075|61"]
    assert "FEWER_SELECTION_RUNS_OUT_OF_SCOPE" in g2["fewer_selection_runs_refusal"]
    assert FLAG_KEY not in g2


def test_without_the_new_inputs_the_output_is_unchanged(tmp_path):
    campaign, assets, _rep, _top, _lost = _world(tmp_path)
    assert w.dev_wp5_inputs(campaign, assets) == _inputs(campaign, assets)
    out = w.dev_wp5_inputs(campaign, assets)
    assert set(out["g2"]) == {"thresholds", "decisions", "blocked_decisions", "max_running",
                              "preempted_fraction_by_cell", "record", "decision_basis", "outcome",
                              "a_running_within_ceiling", "blocked_fraction", "k_origin", "K", "resign_required",
                              "out_of_scope_cells", "runs", "rejected_runs", "missing_cells_or_seeds",
                              "excluded_runs", "blocked_state_time_descriptive"}


def test_the_replacement_dir_and_config_go_together(tmp_path):
    with pytest.raises(ValueError, match="go together"):
        w.dev_wp5_inputs(tmp_path, tmp_path, replacement_campaign_dir=tmp_path)


def test_a_top_up_run_that_is_not_seed_113_train_is_refused(tmp_path):
    campaign, assets, _rep, top, _lost = _world(tmp_path, topup_cells=("RHO092",))
    path = top / "manifest" / "campaign-ledger.json"
    ledger = json.loads(path.read_text())
    ledger["runs"][topup_id("RHO092")]["replicate_seed"] = 11
    path.write_text(json.dumps(ledger))
    bpath = top / "raw" / topup_id("RHO092") / "bundle.json"
    bundle = json.loads(bpath.read_text())
    bundle["replicate_seed"] = 11
    bpath.write_text(json.dumps(bundle))
    rehash_bundle(top, topup_id("RHO092"))
    with pytest.raises(ValueError, match="seed 113"):
        _inputs(campaign, assets, top=top)


def test_a_top_up_campaign_that_did_not_self_qualify_is_refused(tmp_path):
    """Reviewer ruling 2026-12-09 Q41 (carry-over from c7e9adb): G2 reads a top-up campaign only through the shared
    eligibility check; a campaign whose own start check stopped it (note of 2026-12-08 line 7) is refused, named."""
    campaign, assets, _rep, top, _lost = _world(tmp_path, lost_train=(("RHO040", 29),), topup_cells=("RHO040",))
    write_start_report(top, "main7b", [("OPEN-DEV", "RHO040")], may_start=False)
    with pytest.raises(ValueError, match="TOPUP_NOT_SELF_QUALIFIED"):
        _inputs(campaign, assets, top=top)
    start_report_path(top, "main7b").unlink()
    with pytest.raises(ValueError, match="TOPUP_NOT_SELF_QUALIFIED"):
        _inputs(campaign, assets, top=top)


# ---- §5 plumbing: the CLI passes the campaigns, the WP5 report carries the flag and the trace -------------------


def test_cli_passes_the_replacement_and_top_up_campaigns(tmp_path, capsys):
    campaign, assets, rep, _top, (lost,) = _world(tmp_path, replacement="lost")
    out = tmp_path / "wp5.json"
    code = w.main(["--campaign-dir", str(campaign), "--asset-root", str(assets), "--out", str(out),
                   "--replacement-campaign-dir", str(rep), "--replacement-campaign-config", str(REPLACEMENT_CONFIG)])
    assert code == 1  # INCOMPLETE: no attested gates given
    g2 = json.loads(out.read_text())["gates"]["G2"]
    assert g2["outcome"] == "PASS"
    assert g2[FLAG_KEY]["lost_runs"][0]["lost_run_id"] == lost
    assert g2[LOST_TRACE_KEY]["gate"] is False and g2[LOST_TRACE_KEY]["runs"][lost]["read"] is True
    out2 = tmp_path / "wp5-pair.json"
    assert w.main(["--campaign-dir", str(campaign), "--asset-root", str(assets), "--out", str(out2),
                   "--replacement-campaign-dir", str(rep)]) == 2
    assert "go together" in capsys.readouterr().err


def test_addendum_4_4_a_rho020_top_up_is_read_like_a_dev_rho020_run_not_refused(tmp_path):
    """Signed G2 addendum §4.4: a COMPLETE top-up run that stands in for no lost run is read by G2 as an extra run.
    A RHO020 top-up (valid for the C_ADM gate, note of 2026-12-08 line 2) is read exactly as the DEV RHO020 runs
    are: present in ``runs``, outside the WP5 §3 G2 cells, so it never changes the G2 outcome."""
    campaign, assets, _rep, top, _lost = _world(tmp_path, topup_cells=("RHO020",))
    base = _inputs(campaign, assets)["g2"]
    g2 = _inputs(campaign, assets, top=top)["g2"]
    run = g2["runs"][topup_id("RHO020")]
    assert run["campaign"] == "TOPUP" and run["stands_in_for"] is None and run["cell_id"] == "RHO020"
    assert g2["extra_runs"] == [topup_id("RHO020")]
    assert g2["outcome"] == base["outcome"] and g2["missing_cells_or_seeds"] == base["missing_cells_or_seeds"]
    assert _g2_runs(g2) == 15
