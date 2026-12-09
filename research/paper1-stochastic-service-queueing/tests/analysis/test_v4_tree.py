"""Plan D Task 14: the v4 campaign tree writer for synthetic world runs (``analysis/rehearsal/v4_tree.py``).

Batch plan A5; record 2 of 2026-12-07 §4; reviewer ruling 2026-12-08 Q7/Q26 (ruling Q27: Plan D Task 14 runs
as Category A). Small sizes (40 requests per run). Every tree is written from a synthetic world
(``worlds_v4``) with the real run ids of the v4 configs; the data are rehearsal data (flagged), read here
under ``allow_rehearsal_data`` as the pipeline CLI does with ``--rehearsal``. No FINAL or sealed-final file is
opened by any test: the sealed-final digest is recomputed from the tree's own export inventory (a fixture file).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from analysis.adapter.common import load_scenario_freeze, plan_field, run_plans
from analysis.preregistered import campaign_rows as cr
from analysis.preregistered import sealed_final as sf
from analysis.rehearsal import v4_tree as vt
from analysis.rehearsal import worlds_v4 as wv

REPO = Path(__file__).resolve().parents[2]
DEV = REPO / "configs" / "nvidia-campaign-v4-dev.toml"
DEV3B = REPO / "configs" / "nvidia-campaign-v4-dev-3b.toml"
MAIN = REPO / "configs" / "nvidia-campaign-v4-main.toml"
FINAL = REPO / "configs" / "nvidia-campaign-v4-final.toml"
SIZES = {"*": 40}


@pytest.fixture(scope="module")
def w3() -> wv.World:
    return wv.make_reference_worlds(moment_sample=20_000)["W3"]


@pytest.fixture(scope="module")
def dev_tree(tmp_path_factory, w3):
    return vt.write_world_tree(tmp_path_factory.mktemp("pd14-dev"), w3, config=DEV, sizes=SIZES)


@pytest.fixture(scope="module")
def final_tree(tmp_path_factory, w3):
    return vt.write_world_tree(tmp_path_factory.mktemp("pd14-final"), w3, config=FINAL, sizes=SIZES)


def test_every_run_of_the_config_is_written_with_its_real_run_id(dev_tree, final_tree):
    for tree, config in ((dev_tree, DEV), (final_tree, FINAL)):
        assert set(tree.run_ids) == set(run_plans(config))
        ledger = json.loads((tree.campaign_dir / "manifest" / "campaign-ledger.json").read_text())
        assert ledger["campaign_id"] == tree.campaign_id == tree.campaign_dir.name
        assert set(ledger["runs"]) == set(tree.run_ids)
        assert all(e["status"] == "COMPLETE" for e in ledger["runs"].values())


def test_the_main_config_stages_are_covered_by_the_dev_dev3b_and_final_trees():
    """Old plan Q4: every stage of the v4 DEV and main configs has at least one run in a world tree."""
    stages = {p.stage for p in run_plans(MAIN).values()}
    covered = set()
    for cfg in vt.WORLD_CONFIGS.values():
        covered |= {p.stage for p in run_plans(cfg).values()}
    assert stages <= covered
    assert set(vt.WORLD_CONFIGS) == {"dev", "dev-3b", "final"}


def test_final_runs_sit_under_sealed_final_and_nowhere_else(final_tree):
    plans = run_plans(FINAL)
    for rid in final_tree.run_ids:
        assert plan_field(plans[rid], "split") == "FINAL"
        assert (final_tree.campaign_dir / "sealed-final" / rid / "bundle.json").is_file()
        assert not (final_tree.campaign_dir / "raw" / rid).exists()


def test_load_rows_reads_every_dev_run(dev_tree):
    with cr.allow_rehearsal_data():
        loaded = cr.load_rows(dev_tree.campaign_dir, dev_tree.asset_root, splits=["TRAIN", "SELECTION"])
    assert loaded.excluded == []
    assert sorted(loaded.used_runs) == sorted(dev_tree.run_ids)
    assert len(loaded.rows) == 40 * len(dev_tree.run_ids)


def test_rehearsal_data_is_refused_without_the_flag(dev_tree):
    with pytest.raises(cr.RehearsalDataError):
        cr.load_rows(dev_tree.campaign_dir, dev_tree.asset_root, splits=["TRAIN"])


def test_final_rows_need_the_gate(final_tree):
    with cr.allow_rehearsal_data(), pytest.raises(cr.ForbiddenSplitError):
        cr.load_rows(final_tree.campaign_dir, final_tree.asset_root, splits=["FINAL"])


def test_diagnostics_mu_hat_computed(dev_tree):
    from analysis.preregistered.diagnostics_v4 import build_diagnostics

    with cr.allow_rehearsal_data():
        diag = build_diagnostics(dev_tree.campaign_dir, dev_tree.asset_root)
    assert diag["sections"]["mu_hat"]["status"] == "COMPUTED"
    assert diag["sections"]["mu_hat"]["models"]["main7b"]["status"] == "COMPUTED"
    assert diag["sections"]["mu_hat"]["models"]["main7b"]["rejected_runs"] == []


def test_measurement_report_has_no_blocking_failure(dev_tree):
    from analysis.preregistered.measurement_report_v4 import build_report

    with cr.allow_rehearsal_data():
        rep = build_report(dev_tree.campaign_dir, dev_tree.asset_root)
    assert rep["summary"]["blocking_failures"] == []
    assert all(body["usable"] for body in rep["runs"].values())
    # the open-loop runs carry the measurement origin (M4 computed, not invalid)
    m4 = [c for body in rep["runs"].values() for c in body["checks"] if c["check"] == "M4"]
    assert any(c["outcome"] == "PASS" for c in m4)


def test_fit_dev_v4_runs_on_the_tree(dev_tree):
    from analysis.main import pipeline_v4 as pv4

    with cr.allow_rehearsal_data():
        fit = pv4.fit_dev_v4(dev_tree.campaign_dir, dev_tree.asset_root, DEV, model_id="main7b")
    assert fit.model_id == "main7b"
    assert fit.lambda_cap_rps == pytest.approx(dev_tree.lambda_cap_rps["main7b"])
    assert fit.provenance["ledger_sha256"]


def test_deadline_grid_from_a_world_run_at_040_seed_101(dev_tree, w3):
    """The DEADLINE-CAL grid of the scenario freeze is ``_compute_deadline_grid`` of a world run at rho 0.40,
    seed 101, 1 100 attempts (as ``analysis/rehearsal/pipeline.py`` does for v2/v3)."""
    from paper1.nvidia_calibration import _compute_deadline_grid, compute_deadline_quantiles_ms

    run = vt.deadline_calibration_run(w3, "main7b")
    assert (run.stage, run.seed, run.attempted_requests) == ("DEADLINE-CAL", 101, 1100)
    freeze = load_scenario_freeze(dev_tree.campaign_dir)
    assert tuple(freeze.deadline_grids["main7b"]) == _compute_deadline_grid(run)
    assert dict(freeze.deadline_quantiles_ms["main7b"]) == compute_deadline_quantiles_ms(run)
    assert dev_tree.deadline_grid_ms["main7b"] == _compute_deadline_grid(run)


def test_capacity_file_and_open_loop_schedules(dev_tree, w3):
    cap = json.loads((dev_tree.campaign_dir / "qualification" / "capacity-main7b.json").read_text())
    assert cap["status"] == "RESOLVED" and cap["lambda_cap_hat_rps"] == pytest.approx(w3.lambda_cap_rps)
    freeze = load_scenario_freeze(dev_tree.campaign_dir)
    plans = run_plans(DEV)
    open_ids = {r for r, p in plans.items() if plan_field(p, "arrival_mode") == "POISSON_RHO"}
    assert set(freeze.concrete_schedules) == open_ids
    for rid in open_ids:
        sched = freeze.concrete_schedules[rid]
        assert sched.actual_lambda == plans[rid].rho_nominal * w3.lambda_cap_rps
        assert len(sched.arrival_offsets_s) == 40


def test_bundles_use_the_production_serialisers(dev_tree):
    """``write_run_bundle`` layout (it writes sorted keys), ``request_row_to_dict`` keys, the admission-trace sidecar bound by
    digest, the measurement origin on open-loop runs."""
    import hashlib

    plans = run_plans(DEV)
    rid = next(r for r, p in plans.items() if p.stage == "OPEN-DEV" and plan_field(p, "split") == "TRAIN")
    run_dir = dev_tree.campaign_dir / "raw" / rid
    bundle = json.loads((run_dir / "bundle.json").read_text())
    assert bundle["schema_version"] == "paper1-nvidia-run-bundle-v1" and bundle["rehearsal"] is True
    assert (run_dir / "observations.json").is_file()  # written by write_run_bundle beside the bundle
    keys = set(bundle["outcome"]["request_rows"][0])
    assert keys == {"request_id", "response_id", "engine_request_id", "generation_mode", "output_tokens_max",
                    "output_tokens_actual", "request_status", "finish_reason", "C_adm", "Q_adm", "W_ms", "S_ms",
                    "T_ms", "preemption_count", "fixed_length_achieved", "state_qualified",
                    "disqualification_reasons"}
    side = bundle["outcome"]["raw_evidence"]["sidecars"]["admission-trace.jsonl"]
    assert hashlib.sha256((run_dir / "evidence" / "admission-trace.jsonl").read_bytes()).hexdigest() == side["sha256"]
    assert isinstance(bundle["outcome"]["measurement_origin_ns"], int)
    assert bundle["outcome"]["adapter_kind"] == "open_loop_precomputed"
    assert bundle["warmup_plan"]["rho_nominal"] == plans[rid].rho_nominal


def test_sealed_final_digest_is_plan_c_s_inventory_digest(final_tree, dev_tree):
    """Plan D assumed ``sealed_final_inventory_sha256(campaign_dir)``; Plan C's function is
    ``analysis.preregistered.sealed_final.sealed_final_inventory_sha256(inventory)`` on the export inventory."""
    inv_path = final_tree.campaign_dir / "manifest" / "export-inventory.json"
    inv = json.loads(inv_path.read_text())
    assert final_tree.sealed_final_inventory_sha256 == sf.sealed_final_inventory_sha256(inv)
    receipt = json.loads(final_tree.copy_receipt.read_text())
    assert receipt["state"] == "COPY_VERIFIED" and receipt["campaign_id"] == final_tree.campaign_id
    cr.check_receipt(final_tree.copy_receipt, final_tree.campaign_dir, final_tree.campaign_id)
    assert dev_tree.sealed_final_inventory_sha256 is None  # no FINAL run, no sealed-final digest


def test_e6_reuses_the_e3_075_requests_of_its_seed(final_tree):
    """``request_sequence_from = "E3/RHO075"``: the E6 run sends the E3 0.75 run's requests (DR-4 note
    2026-11-15), drawn from the design inventory."""
    inv = {}
    for line in (final_tree.asset_root / "workloads" / "measurement-open-skeleton.jsonl").read_text().splitlines():
        row = json.loads(line)
        inv.setdefault(row["run_id"], []).append(row)
    plans = run_plans(FINAL)
    e6 = next(r for r, p in plans.items() if p.stage == "E6" and p.replicate_seed == 11)
    e3 = next(r for r, p in plans.items() if p.stage == "E3" and p.cell_id == "RHO075" and p.replicate_seed == 11)
    assert [r["input_tokens"] for r in inv[e6]] == [r["input_tokens"] for r in inv[e3]][: len(inv[e6])]


def test_sizes_and_seed_override(tmp_path, w3):
    sizes = {"*": 30, "OPEN-DEV": 25, "CL-MIX1:K16": 35}
    a = vt.write_world_tree(tmp_path / "a", w3, config=DEV, sizes=sizes)
    b = vt.write_world_tree(tmp_path / "b", w3, config=DEV, sizes=sizes, seeds_override={"OPEN-DEV": (101, 202, 303)})
    plans = run_plans(DEV)
    with cr.allow_rehearsal_data():
        la = cr.load_rows(a.campaign_dir, a.asset_root, splits=["TRAIN", "SELECTION"])
        lb = cr.load_rows(b.campaign_dir, b.asset_root, splits=["TRAIN", "SELECTION"])
    count = {}
    for r in la.rows:
        count[r.run_id] = count.get(r.run_id, 0) + 1
    for rid, n in count.items():
        p = plans[rid]
        assert n == (25 if p.stage == "OPEN-DEV" else 35 if (p.stage, p.cell_id) == ("CL-MIX1", "K16") else 30)
    sa = {(r.run_id, r.attempt_index): r.s_ms for r in la.rows}
    sb = {(r.run_id, r.attempt_index): r.s_ms for r in lb.rows}
    assert any(sa[k] != sb[k] for k in sa if plans[k[0]].stage == "OPEN-DEV")
    assert all(sa[k] == sb[k] for k in sa if plans[k[0]].stage != "OPEN-DEV")
    with pytest.raises(ValueError, match="sizes"):
        vt.write_world_tree(tmp_path / "c", w3, config=DEV, sizes={})


def test_a_none_size_is_the_config_completion_target():
    plans = run_plans(FINAL)
    p = next(p for p in plans.values() if p.stage == "E3" and p.cell_id == "RHO092")
    assert vt._size(p, {"*": None}) == p.completion_target == 10333
    assert vt._size(p, {"E3": 50, "*": None}) == 50
