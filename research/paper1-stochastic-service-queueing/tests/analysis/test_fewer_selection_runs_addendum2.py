"""D10 (batch plan item 57; reviewer round-16 ruling): F13 accepts the fourth cause of the signed second addendum of
2026-12-14 to the FEWER_SELECTION_RUNS record (``docs/decisions/2026-12-14-paper1-fewer-selection-runs-addendum-2.md``).

§1.1 fourth cause: an OPEN-DEV SELECTION run of main7b that is not COMPLETE, has no rerun still due under run-limits
L5, and is not replaceable under record 1 §6.1 (a) (its loss reason is not CLIENT_TIMEOUT_CONFIRMED_STOP). §1.2: the
loss reason is read from the campaign ledger, never typed. §2.1: for each such lost run the flag lists the run id,
its ledger status, its stop reason and, when present, its unconfirmed-stop reason (from the unconfirmed-stop
resolution record the ledger names in ``unconfirmed_stop_resolution_history``, SHA-256 checked, for that run). §1.2
of the record (each load >= 2 runs, each seed >= 2 loads) and §1.3 are unchanged. §2.2: G2 on the runs present.

R2 run 3 (2026-12-14): the forced stall ended the DEV run RHO040 seed 47 PARTIAL BUDGET_CEILING_EXCEEDED with the
unconfirmed stop CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST; no replacement campaign; 7B fit-dev refused (8 of 9
SELECTION runs, no FEWER block). Synthetic ledgers and trees; no FINAL data.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from analysis.main import pipeline_v4 as pv4
from tests.analysis.v4_dev_tree_fixture import build_dev_tree
from tests.analysis.v4_fewer_runs_tree_fixture import lost_id, write_dev_config_copy

FLAG = "FEWER_SELECTION_RUNS"
KEY = "fewer_selection_runs"
BUDGET = ("PARTIAL", "BUDGET_CEILING_EXCEEDED")
UNCONFIRMED = "CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST"
ADDENDUM = "docs/decisions/2026-12-14-paper1-fewer-selection-runs-addendum-2.md"


def _dev_ledger(root: Path, lost: dict[str, dict], *, resolution_for: str | None = None,
                tamper_record: bool = False) -> Path:
    """A DEV campaign holding the ledger (every OPEN-DEV SELECTION run of main7b COMPLETE except ``lost``: run id ->
    ledger entry) and, with ``resolution_for``, the v2 unconfirmed-stop resolution record of that run named in the
    ledger's ``unconfirmed_stop_resolution_history`` (the shape R2 run 3 wrote)."""
    from paper1.nvidia_replacement import replaceable_dev_runs

    dev = Path(root) / "dev"
    (dev / "manifest").mkdir(parents=True)
    runs = {rid: lost.get(rid, {"status": "COMPLETE", "reason": None, "attempts": [{}]})
            for rid in replaceable_dev_runs()}
    ledger: dict = {"runs": runs, "stop_reason": "BUDGET_CEILING_EXCEEDED", "unconfirmed_stop_reason": UNCONFIRMED,
                    "unsafe_unconfirmed_stop": False}
    if resolution_for is not None:
        rec = dev / "manifest" / "unconfirmed-stop-resolutions" / "1.json"
        rec.parent.mkdir(parents=True)
        rec.write_text(json.dumps({"schema_version": "paper1-nvidia-unconfirmed-stop-resolution-v2",
                                   "campaign_id": "nvidia-campaign-v4-dev", "run_id": resolution_for,
                                   "stop_reason": UNCONFIRMED, "original_unconfirmed_stop_reason": UNCONFIRMED}))
        sha = hashlib.sha256(rec.read_bytes()).hexdigest()
        if tamper_record:
            rec.write_text(rec.read_text() + " ")
        ref = {"path": "manifest/unconfirmed-stop-resolutions/1.json", "sha256": sha}
        ledger["unconfirmed_stop_resolution_history"] = [ref]
        ledger["unconfirmed_stop_resolved"] = ref
    (dev / "manifest" / "campaign-ledger.json").write_text(json.dumps(ledger))
    write_dev_config_copy(dev)
    return dev


def _entry(status: str, reason: str, **extra) -> dict:
    return {"status": status, "reason": reason, "attempts": [{}], **extra}


def test_a_partial_budget_ceiling_run_with_an_unconfirmed_stop_is_the_fourth_cause(tmp_path: Path):
    lost = lost_id("RHO040", 47)
    dev = _dev_ledger(tmp_path, {lost: _entry(*BUDGET)}, resolution_for=lost)
    block = pv4.fewer_selection_runs_v4(dev, None)
    assert block["flag"] == FLAG and block["n_runs_present"] == 8 and block["n_runs_planned"] == 9
    (entry,) = block["lost_runs"]
    assert entry["lost_run_id"] == lost and entry["seed"] == 47 and entry["rho_nom"] == 0.40
    assert entry["reason"] == pv4.LOST_NOT_REPLACEABLE
    assert (entry["dev_status"], entry["dev_reason"]) == BUDGET  # ledger status and stop reason, read not typed
    assert entry["unconfirmed_stop_reason"] == UNCONFIRMED
    assert entry["addendum"] == pv4.FEWER_SELECTION_RUNS_ADDENDUM_2 and ADDENDUM in entry["addendum"]
    assert entry["replacement_run_id"] is None


def test_the_unconfirmed_stop_reason_is_left_out_when_no_record_names_the_run(tmp_path: Path):
    lost = lost_id("RHO040", 47)
    other = lost_id("RHO075", 61)
    dev = _dev_ledger(tmp_path, {lost: _entry(*BUDGET)}, resolution_for=other)
    (entry,) = pv4.fewer_selection_runs_v4(dev, None)["lost_runs"]
    assert entry["reason"] == pv4.LOST_NOT_REPLACEABLE and "unconfirmed_stop_reason" not in entry


def test_without_a_matching_record_the_flag_says_not_recorded_and_never_infers(tmp_path: Path):
    """Reviewer round-17 ruling item 60: when no resolution record the ledger names matches the run, the flag gives
    the run status, the campaign-level ledger stop reason and "unconfirmed-stop reason: not recorded"; the reason is
    never inferred (not from the ledger's campaign-level unconfirmed_stop_reason either)."""
    lost = lost_id("RHO040", 47)
    for resolution_for in (None, lost_id("RHO075", 61)):
        root = tmp_path / str(resolution_for)
        dev = _dev_ledger(root, {lost: _entry(*BUDGET)}, resolution_for=resolution_for)
        (entry,) = pv4.fewer_selection_runs_v4(dev, None)["lost_runs"]
        assert entry["dev_status"] == "PARTIAL"
        assert entry["campaign_ledger_stop_reason"] == "BUDGET_CEILING_EXCEEDED"
        assert entry["unconfirmed_stop_reason_note"] == "unconfirmed-stop reason: not recorded"
        assert "unconfirmed_stop_reason" not in entry


def test_with_a_matching_record_no_not_recorded_note_is_given(tmp_path: Path):
    lost = lost_id("RHO040", 47)
    dev = _dev_ledger(tmp_path, {lost: _entry(*BUDGET)}, resolution_for=lost)
    (entry,) = pv4.fewer_selection_runs_v4(dev, None)["lost_runs"]
    assert entry["unconfirmed_stop_reason"] == UNCONFIRMED and "unconfirmed_stop_reason_note" not in entry


def test_a_resolution_record_that_differs_from_the_ledger_digest_is_refused(tmp_path: Path):
    lost = lost_id("RHO040", 47)
    dev = _dev_ledger(tmp_path, {lost: _entry(*BUDGET)}, resolution_for=lost, tamper_record=True)
    with pytest.raises(ValueError, match="SHA-256"):
        pv4.fewer_selection_runs_v4(dev, None)


def test_another_non_replaceable_loss_is_the_fourth_cause_too(tmp_path: Path):
    """A PARTIAL INSUFFICIENT_COMPLETIONS run (no L5 rerun is ever due for PARTIAL): refused before the addendum
    (test_fewer_selection_runs ``other_loss``); the addendum §1.1 accepts it."""
    lost = lost_id("RHO075", 61)
    dev = _dev_ledger(tmp_path, {lost: _entry("PARTIAL", "INSUFFICIENT_COMPLETIONS")})
    (entry,) = pv4.fewer_selection_runs_v4(dev, None)["lost_runs"]
    assert entry["reason"] == pv4.LOST_NOT_REPLACEABLE and entry["dev_reason"] == "INSUFFICIENT_COMPLETIONS"


def test_a_run_with_an_l5_rerun_still_due_is_still_refused(tmp_path: Path):
    lost = lost_id("RHO040", 47)
    dev = _dev_ledger(tmp_path, {lost: _entry("FAILED", "WARMUP_TIMEOUT")})  # one attempt of MAX_ATTEMPTS = 2
    with pytest.raises(ValueError, match="FEWER_SELECTION_RUNS_OUT_OF_SCOPE"):
        pv4.fewer_selection_runs_v4(dev, None)


def test_a_replaceable_loss_without_its_replacement_is_still_refused(tmp_path: Path):
    lost = lost_id("RHO040", 47)
    dev = _dev_ledger(tmp_path, {lost: _entry("PARTIAL", "CLIENT_TIMEOUT_CONFIRMED_STOP")})
    with pytest.raises(ValueError, match="FEWER_SELECTION_RUNS_OUT_OF_SCOPE"):
        pv4.fewer_selection_runs_v4(dev, None)


def test_record_1_2_still_applies_to_the_fourth_cause(tmp_path: Path):
    a, b = lost_id("RHO040", 47), lost_id("RHO040", 61)
    dev = _dev_ledger(tmp_path, {a: _entry(*BUDGET), b: _entry(*BUDGET)})
    with pytest.raises(ValueError, match="load 0.40 keeps 1 run"):
        pv4.fewer_selection_runs_v4(dev, None)


def test_fit_dev_without_a_replacement_campaign_reads_the_fourth_cause(tmp_path: Path):
    """The R2 run 3 case end to end on a synthetic DEV tree: fit-dev with no replacement campaign flags the lost run;
    G2 (wp5_gates) carries the same lost run on the runs present (G2 addendum §2-§3, addendum 2 §2.2)."""
    from analysis.preregistered import wp5_gates as wg

    tree = build_dev_tree(tmp_path / "tree")
    lost = lost_id("RHO040", 47)
    path = tree.campaign / "manifest" / "campaign-ledger.json"
    ledger = json.loads(path.read_text())
    ledger["runs"][lost]["status"], ledger["runs"][lost]["reason"] = BUDGET
    path.write_text(json.dumps(ledger))
    write_dev_config_copy(tree.campaign)
    fit = pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config)
    prov = fit.provenance
    (entry,) = prov[KEY]["lost_runs"]
    assert entry["lost_run_id"] == lost and entry["reason"] == pv4.LOST_NOT_REPLACEABLE
    assert lost not in prov["selection_run_ids"] and len(prov["selection_run_ids"]) == 8
    assert fit.h3[KEY] == prov[KEY] and fit.mean_preservation[KEY] == prov[KEY]
    g2 = wg.dev_wp5_inputs(tree.campaign, tree.assets)["g2"]
    (still,) = g2[KEY]["lost_runs"]
    assert still["lost_run_id"] == lost and still["reason"] == pv4.LOST_NOT_REPLACEABLE
    assert lost in g2["lost_run_traces_descriptive"]["runs"]
