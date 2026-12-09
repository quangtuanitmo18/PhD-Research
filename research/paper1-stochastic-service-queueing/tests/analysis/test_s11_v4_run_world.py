"""Plan D Task 15, the part that waited for Task 14: ``s11_v4.run_world`` on the real chain.

Tree (``v4_tree.write_world_tree``: DEV, DEV-3B, FINAL) -> ``python -m analysis.main.pipeline_v4`` ``fit-dev`` ->
``freeze`` (FROZEN_WP5 contract from the world's known K = 16, or UNSUPPORTED without an eligible kernel) ->
``fit-dev`` 3B -> ``freeze-3b`` -> ``evaluate`` (Plan C's sealed gate, ``score_final_v4`` / ``score_e5_v4``) ->
``display_v4.render_all`` with ``data_label = "synthetic rehearsal"``. Every pipeline step goes through
``pipeline_v4.main`` with ``--rehearsal``, as on real data.

F10 (reviewer ruling 2026-12-09 Q37) fixed the two production defects ``run_world`` found (the single-model gate
binding, now per model and before the opening log; ``GAMMA_RENEWAL`` for E6) and moved every refusal of
``evaluate`` that needs no FINAL content before the sealed gate logs its opening (tests below).

Batch plan A5; record 2 of 2026-12-07 §4; reviewer ruling 2026-12-08 Q7/Q26 (ruling Q27). Small sizes only;
S11 itself (the reference and signed designs on the frozen chain) is Plan D Task 16, a checkpoint, and is
not run here. Synthetic data only: the sealed-final digest is the tree's own (a fixture).
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from analysis.main import pipeline_v4 as pv4
from analysis.preregistered import campaign_rows as cr
from analysis.rehearsal import s11_v4 as s11
from analysis.rehearsal import worlds_v4 as wv

SMALL = {"*": 40}


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    """run_world on W3 at small sizes. A refused step keeps what ran before it (``WorldRunRefused.partial``)."""
    home = tmp_path_factory.mktemp("home")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    try:
        world = wv.make_reference_worlds(moment_sample=20_000)["W3"]
        root = home / "paper1-results" / "rehearsal" / "w3-small"
        try:
            out, refused = s11.run_world(world, root, design="reference", sizes=SMALL), None
        except s11.WorldRunRefused as exc:
            out, refused = exc.partial, exc
    finally:
        mp.undo()
    return out, refused


def test_run_world_drives_the_cli_steps_with_rehearsal(ran):
    out, _refused = ran
    assert [s["cmd"] for s in out["steps"]] == ["fit-dev", "freeze", "fit-dev", "freeze-3b", "evaluate"]
    assert [s["exit_code"] for s in out["steps"][:4]] == [0, 0, 0, 0]
    assert all("--rehearsal" in s["argv"] for s in out["steps"])
    assert out["world"] == "W3" and out["design"] == "reference" and out["sizes"] == SMALL
    for step in out["steps"][:4]:
        assert Path(step["out"], pv4.CLI_RUN_FILE).is_file()  # pipeline_v4.main wrote it, nothing re-implemented


def test_freeze_commits_to_the_sealed_final_digest_of_the_final_tree(ran):
    from analysis.main import service_model as sm

    out, _refused = ran
    mf = out["freeze_7b"]["model_freeze"]
    receipt = sm.read_verified_freeze_receipt(Path(mf["receipt_path"]), expected_receipt_sha256=mf["receipt_sha256"])
    assert receipt["sealed_final_inventory_sha256"] == out["trees"]["final"]["sealed_final_inventory_sha256"]
    m3 = out["freeze_3b"]["model_freeze"]
    receipt3 = sm.read_verified_freeze_receipt(Path(m3["receipt_path"]), expected_receipt_sha256=m3["receipt_sha256"])
    assert receipt3["parent_manifest_sha256"] == mf["manifest_sha256"]
    assert receipt3["sealed_final_inventory_sha256"] == receipt["sealed_final_inventory_sha256"]


def test_the_wp5_contract_follows_the_fit(ran):
    out, _refused = ran
    contract = json.loads(Path(out["wp5_contract_path"]).read_text())
    if out["eligible_kernel"]:
        from analysis.preregistered.wp5_contract import validate_frozen_wp5_contract

        assert contract["status"] == "FROZEN_WP5" and contract["K"] == 16 and contract["max_supported_c_adm"] == 16
        validate_frozen_wp5_contract(contract)
        assert out["freeze_7b"]["g5_report"] is not None  # Q7 order: G5 on the frozen contract
    else:
        assert contract["status"] == "UNSUPPORTED" and contract["reason"]


def test_run_world_reaches_render_all_with_e3_e6_e5_and_one_opening(ran):
    """End to end (F10, reviewer ruling 2026-12-09 Q37 point 5; replaces the single-model gate-binding reproducer):
    ``run_world`` -> ``evaluate`` -> ``display_v4.render_all`` with E3, E6 and E5 present; the opening log has
    exactly one OPENED line; E6 offsets in the FINAL bundles equal the tree's gamma-renewal offsets."""
    from analysis.adapter import final_bundles as fb
    from analysis.adapter.common import load_scenario_freeze, plan_field, run_plans
    from analysis.main import service_model as sm

    out, refused = ran
    assert refused is None, refused and refused.stderr
    assert [s["exit_code"] for s in out["steps"]] == [0, 0, 0, 0, 0]
    lines = [json.loads(x) for x in Path(out["opening_log"]).read_text().splitlines()]
    assert [line["event"] for line in lines] == ["OPENED"] and lines[0]["external3b_status"] == "BOUND"
    assert out["display"] and all(Path(out["display_dir"], n).is_file() for n in out["display"])
    assert out["data_label"] == s11.SYNTHETIC_DATA_LABEL

    info = out["trees"]["final"]
    plans = run_plans(Path(info["config"]))
    stage_runs = {st: sorted(r for r, p in plans.items() if plan_field(p, "stage") == st) for st in ("E3", "E5", "E6")}
    assert all(stage_runs.values())
    rep = json.loads(Path(out["final_report_path"]).read_text())
    assert sorted(rep["per_run"]) == sorted(stage_runs["E3"] + stage_runs["E6"])
    assert {rep["per_run"][r]["cell"] for r in stage_runs["E6"]} == {"E6:0.75"}
    assert rep["frozen_final_runs_not_given"] == []
    rep5 = json.loads(Path(out["e5_report_path"]).read_text())
    assert rep5["status"] == "EVALUATED" and sorted(rep5["measured"]) == stage_runs["E5"]

    # E6 bundles as evaluate built them, rebuilt without a second opening: a fixture gate carrying the two frozen
    # manifests' schedules (the sealed gate's per-model maps); the bundles are the adapter's FINAL bundles.
    camp = Path(info["campaign_dir"])
    freeze = load_scenario_freeze(camp)
    hashes = {}
    for key, model in (("freeze_7b", "main7b"), ("freeze_3b", "external3b")):
        m = out[key]["model_freeze"]
        man, _ = sm.load_frozen_model_bundle(Path(m["manifest_path"]), Path(m["receipt_path"]),
                                             expected_receipt_sha256=m["receipt_sha256"])
        hashes[model] = dict(man.freeze_context.evaluation_policy["queue_policy"]["final_schedule_sha256_by_run"])
    line = lines[0]
    gate = cr.FinalGate(line["main7b_manifest_sha256"], line["main7b_receipt_sha256"], cr._GATE_TOKEN,
                        hashes["main7b"], sealed=cr.SealedBinding(**{k: line[k] for k in cr.SealedBinding.__dataclass_fields__}),
                        schedule_hashes_by_model=hashes)
    with cr.allow_rehearsal_data():
        bundles, _report = fb.final_bundles(camp, Path(info["asset_root"]), gate=gate, plans=plans, freeze=freeze,
                                            models=["main7b"])
    e6 = {b["run_id"]: b for b in bundles if b["stage"] == "E6"}
    assert sorted(e6) == stage_runs["E6"]
    for rid, b in e6.items():
        gamma = list(freeze.concrete_schedules[rid].arrival_offsets_s)  # the tree's gamma-renewal offsets
        assert [s["planned_offset_s"] for s in b["planned_schedule"]] == gamma
        assert all(b2 > a for a, b2 in itertools.pairwise(gamma)) and gamma[-1] > 0.0
        assert b["planned_rate_rps"] == float(freeze.concrete_schedules[rid].actual_lambda)


# --- F10 (reviewer ruling 2026-12-09 Q37 points 1-2): refusals that need no FINAL content come before the
# sealed gate logs its opening. Each test works on a copy of the world's FINAL campaign (its own opening log
# beside it) and checks that the refusal leaves no opening-log line. Synthetic data only.


def _final(ran, tmp_path):
    """A copy of the FINAL campaign (fresh opening log) and the inputs ``evaluate`` takes."""
    import shutil

    from analysis.adapter.common import load_scenario_freeze, run_plans
    from analysis.preregistered import sealed_final as sf

    out, _ = ran
    info = out["trees"]["final"]
    src = Path(info["campaign_dir"])
    camp = tmp_path / "final-copy" / src.name
    shutil.copytree(src, camp)
    cid = info["campaign_id"]
    receipt = src.parent / f"{cid}.copy-receipt.json"
    assert receipt.is_file()
    return SimpleNamespace(
        camp=camp, cid=cid, log=sf.opening_log_path(camp, cid), receipt=receipt,
        asset_root=Path(info["asset_root"]), config=Path(info["config"]), plans=run_plans(Path(info["config"])),
        freeze=load_scenario_freeze(camp), m7=out["freeze_7b"]["model_freeze"], m3=out["freeze_3b"]["model_freeze"],
        home=_home_of(Path(out["opening_log"])),
    )


def _home_of(path: Path) -> Path:
    for parent in path.parents:
        if parent.name == "paper1-results":
            return parent.parent
    raise AssertionError(f"{path} is not under paper1-results")


def _binding(m) -> cr.FrozenBinding:
    return cr.FrozenBinding(Path(m["manifest_path"]), Path(m["receipt_path"]), str(m["receipt_sha256"]))


def _gate_kw(f, **over):
    kw = {"copy_receipt": f.receipt, "freeze": f.freeze, "main7b": _binding(f.m7), "external3b": _binding(f.m3),
          "opening_log": f.log, "final_plans": f.plans, "asset_root": f.asset_root}
    kw.update(over)
    return kw


def _no_line(f) -> None:
    assert not f.log.exists() or f.log.read_text() == ""


def _shift_offsets(freeze, run_id):
    import dataclasses

    sched = freeze.concrete_schedules[run_id]
    moved = dataclasses.replace(sched, arrival_offsets_s=tuple(x + 0.5 for x in sched.arrival_offsets_s))
    return dataclasses.replace(freeze, concrete_schedules={**freeze.concrete_schedules, run_id: moved})


def _runs(f, stage):
    from analysis.adapter.common import plan_field

    return sorted(rid for rid, p in f.plans.items() if plan_field(p, "stage") == stage)


@pytest.mark.parametrize("stage, model", [("E3", "main7b"), ("E6", "main7b"), ("E5", "external3b")])
def test_gate_binds_each_final_run_to_its_own_models_manifest_before_the_opening(ran, tmp_path, stage, model):
    f = _final(ran, tmp_path)
    run = _runs(f, stage)[0]
    with cr.allow_rehearsal_data(), pytest.raises(ValueError, match=f"does not match .* for {model}"):
        cr.open_sealed_final_gate(f.camp, **_gate_kw(f, freeze=_shift_offsets(f.freeze, run)))
    _no_line(f)


def test_gate_binds_e3_e6_e5_and_opens_once(ran, tmp_path):
    f = _final(ran, tmp_path)
    with cr.allow_rehearsal_data():
        gate = cr.open_sealed_final_gate(f.camp, **_gate_kw(f))
    assert sorted(gate.schedule_hashes_by_model) == ["external3b", "main7b"]
    assert set(gate.schedule_hashes_by_model["external3b"]) == set(_runs(f, "E5"))
    assert set(gate.schedule_hashes_by_model["main7b"]) == set(_runs(f, "E3")) | set(_runs(f, "E6"))
    assert [json.loads(x)["event"] for x in f.log.read_text().splitlines()] == ["OPENED"]


def test_e5_excluded_and_reported_when_the_3b_freeze_is_declared_not_frozen(ran, tmp_path):
    from analysis.adapter import final_bundles as fb

    f = _final(ran, tmp_path)
    with cr.allow_rehearsal_data():
        gate = cr.open_sealed_final_gate(f.camp, **_gate_kw(f, external3b=None, external3b_not_frozen=True))
        bundles, report = fb.final_bundles(f.camp, f.asset_root, gate=gate, plans=f.plans, freeze=f.freeze,
                                           allow_excluded_runs=True)
    assert sorted(gate.schedule_hashes_by_model) == ["main7b"]
    assert {b["stage"] for b in bundles} == {"E3", "E6"}
    assert sorted(e["run_id"] for e in report["runs_not_opened"]) == _runs(f, "E5")
    assert {e["reason"] for e in report["runs_not_opened"]} == {cr.E5_NOT_OPENED_REASON}
    assert [json.loads(x)["external3b_status"] for x in f.log.read_text().splitlines()] == ["NOT_FROZEN"]


def test_gate_refuses_a_final_run_of_an_unknown_model_before_the_opening(ran, tmp_path):
    import dataclasses

    f = _final(ran, tmp_path)
    run = _runs(f, "E3")[0]
    plans = {**f.plans, run: dataclasses.replace(f.plans[run], model_id="other7b")}
    with cr.allow_rehearsal_data(), pytest.raises(ValueError, match="other7b"):
        cr.open_sealed_final_gate(f.camp, **_gate_kw(f, final_plans=plans))
    _no_line(f)


def test_gate_refuses_another_7b_manifest_than_the_callers_before_the_opening(ran, tmp_path):
    f = _final(ran, tmp_path)
    with cr.allow_rehearsal_data(), pytest.raises(ValueError, match="not the one the caller verified"):
        cr.open_sealed_final_gate(f.camp, **_gate_kw(f, expected_main7b_manifest_sha256="0" * 64))
    _no_line(f)


def test_gate_refuses_a_ledger_final_run_outside_the_config_before_the_opening(ran, tmp_path):
    f = _final(ran, tmp_path)
    run = _runs(f, "E3")[0]
    plans = {k: v for k, v in f.plans.items() if k != run}
    with cr.allow_rehearsal_data(), pytest.raises(ValueError, match="not FINAL runs of the config"):
        cr.open_sealed_final_gate(f.camp, **_gate_kw(f, final_plans=plans))
    _no_line(f)


def _ledger_view(monkeypatch, change):
    """``campaign_rows`` reads the ledger as ``change(ledger)``; the file bytes (and every digest) are unchanged."""
    real = cr._read_json

    def read(path):
        body = real(path)
        return change(body) if Path(path).name == "campaign-ledger.json" else body

    monkeypatch.setattr(cr, "_read_json", read)


@pytest.mark.parametrize("case", ["absent", "no_bundle_sha256"])
def test_gate_refuses_ledger_defects_before_the_opening(ran, tmp_path, monkeypatch, case):
    f = _final(ran, tmp_path)
    run = _runs(f, "E6")[0]

    def change(body):
        runs = dict(body["runs"])
        if case == "absent":
            runs.pop(run)
        else:
            runs[run] = {k: v for k, v in runs[run].items() if k != "bundle_sha256"}
        return {**body, "runs": runs}

    _ledger_view(monkeypatch, change)
    match = "does not hold planned FINAL runs" if case == "absent" else "without a ledger bundle_sha256"
    with cr.allow_rehearsal_data(), pytest.raises(ValueError, match=match):
        cr.open_sealed_final_gate(f.camp, **_gate_kw(f))
    _no_line(f)


def _evaluate(f, out_dir, *extra, m7=None, m3=True):
    m7 = m7 or f.m7
    three = ["--manifest-3b", f.m3["manifest_path"], "--receipt-3b", f.m3["receipt_path"], "--receipt-3b-sha256",
             f.m3["receipt_sha256"]] if m3 else ["--external3b-not-frozen"]
    return s11._pv4(["evaluate", "--manifest", m7["manifest_path"], "--receipt", m7["receipt_path"],
                     "--receipt-sha256", m7["receipt_sha256"], *three, "--campaign-dir", f.camp,
                     "--copy-receipt", f.receipt, "--asset-root", f.asset_root, "--final-config", f.config,
                     "--opening-log", f.log, *extra, "--rehearsal", "--out", out_dir])


def _out(f, name):
    return f.home / "paper1-results" / "rehearsal" / "f10" / name


def test_evaluate_refuses_a_7b_receipt_without_its_g5_block_before_the_opening(ran, tmp_path, monkeypatch):
    from analysis.main import service_model as sm

    f = _final(ran, tmp_path)
    monkeypatch.setenv("HOME", str(f.home))
    man, _ = sm.load_frozen_model_bundle(Path(f.m7["manifest_path"]), Path(f.m7["receipt_path"]),
                                         expected_receipt_sha256=f.m7["receipt_sha256"])
    receipt = json.loads(Path(f.m7["receipt_path"]).read_text())
    # the same manifest, a v2 receipt committing to the same sealed-final digest, without the G5 block
    w = sm.write_frozen_model_bundle(man, tmp_path / "no-g5", sealed_final_inventory_sha256=receipt[
        "sealed_final_inventory_sha256"], parent_manifest_sha256=None)
    code, err = _evaluate(f, _out(f, "no-g5"), m7={k: str(v) for k, v in w.items()})
    assert code == 2 and "g5_diagnostic" in err
    _no_line(f)


def test_evaluate_refuses_an_out_that_cannot_be_created_before_the_opening(ran, tmp_path, monkeypatch):
    f = _final(ran, tmp_path)
    monkeypatch.setenv("HOME", str(f.home))
    blocker = _out(f, "a-file")
    blocker.parent.mkdir(parents=True, exist_ok=True)
    blocker.write_text("x")
    code, err = _evaluate(f, blocker / "evaluate")
    assert code == 2 and "cannot be created" in err
    _no_line(f)


def test_evaluate_refuses_final_runs_without_one_lambda_cap_before_the_opening(ran, tmp_path, monkeypatch):
    import dataclasses

    from analysis.adapter import common

    f = _final(ran, tmp_path)
    monkeypatch.setenv("HOME", str(f.home))
    run = _runs(f, "E3")[0]
    sched = f.freeze.concrete_schedules[run]
    bad = dataclasses.replace(f.freeze, concrete_schedules={
        **f.freeze.concrete_schedules, run: dataclasses.replace(sched, actual_lambda=sched.actual_lambda * 1.01)})
    monkeypatch.setattr(common, "load_scenario_freeze", lambda _d: bad)
    code, err = _evaluate(f, _out(f, "cap"))
    assert code == 2 and "share one lambda-hat_cap" in err
    _no_line(f)


def test_evaluate_refuses_3b_deadlines_other_than_the_freeze_grid_before_the_opening(ran, tmp_path, monkeypatch):
    import dataclasses

    from analysis.adapter import common

    f = _final(ran, tmp_path)
    monkeypatch.setenv("HOME", str(f.home))
    grids = {**f.freeze.deadline_grids, "external3b": tuple(2.0 * g for g in f.freeze.deadline_grids["external3b"])}
    monkeypatch.setattr(common, "load_scenario_freeze", lambda _d: dataclasses.replace(f.freeze, deadline_grids=grids))
    code, err = _evaluate(f, _out(f, "o2-3b"))
    assert code == 2 and "3B frozen deadlines_s" in err
    _no_line(f)


@pytest.mark.parametrize("flag, body, match", [
    ("--s7-inputs", {}, "'wald'"),
    ("--m8-inputs", {"inventory_by_request": {}}, "'repeat_subset'"),
    ("--m8-inputs", {"inventory_by_request": {}, "repeat_subset": {}}, "not in the M8 inventory"),
])
def test_evaluate_refuses_unusable_s7_m8_inputs_before_the_opening(ran, tmp_path, monkeypatch, flag, body, match):
    f = _final(ran, tmp_path)
    monkeypatch.setenv("HOME", str(f.home))
    path = tmp_path / "inputs.json"
    path.write_text(json.dumps(body))
    code, err = _evaluate(f, _out(f, f"inputs-{flag}-{len(body)}"), flag, path)
    assert code == 2 and match in err
    _no_line(f)


def test_run_world_refuses_an_output_outside_the_rehearsal_results(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    world = wv.make_reference_worlds(moment_sample=2_000)["W1"]
    with pytest.raises(ValueError, match="paper1-results/rehearsal"):
        s11.run_world(world, tmp_path / "elsewhere", design="reference", sizes=SMALL)
    assert not (tmp_path / "elsewhere").exists()


def test_run_world_refuses_an_unknown_design(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    world = wv.make_reference_worlds(moment_sample=2_000)["W1"]
    with pytest.raises(ValueError, match="design"):
        s11.run_world(world, tmp_path / "paper1-results" / "rehearsal" / "x", design="tiny")


def test_design_sizes():
    ref = s11.design_sizes("reference")
    assert ref["CL-MIX1:K01"] == 2000 and ref["CL-MIX1"] == 1000 and ref["OPEN-DEV"] == 2000 and ref["E3"] == 2000
    assert s11.design_seeds("reference")["E3"] == (11, 29, 47, 1001, 1002, 1003)
    assert s11.design_sizes("signed") == {"*": None}  # the config's completion targets (sample-size §2)
    assert s11.design_seeds("signed") is None
