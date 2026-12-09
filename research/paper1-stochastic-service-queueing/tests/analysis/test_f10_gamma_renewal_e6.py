"""F10 defect 2 (reviewer ruling 2026-12-09 Q37 points 3-4): E6 (``GAMMA_RENEWAL``) is an open-loop arrival mode.

Before the fix ``analysis.adapter.common.OPEN_LOOP_MODES`` lacked ``GAMMA_RENEWAL``, so an E6 FINAL bundle had
``planned_rate_rps = None`` and every planned offset 0.0 (``schedule.schedule_rows``), and ``evaluate_final_v4``
raised ``TypeError``. The fix carries E6's frozen gamma-renewal offsets and rate into the bundle; the frozen E6
schedule hash (``final_schedule_hashes``) is computed from those offsets, and an E6 model row gets the plan's
``rho_nominal`` as ``rho_target`` (DR-2 R4.4 point 1: the planned load of an open-loop row).

Synthetic world tree only (``v4_tree.write_world_tree``, FINAL under ``sealed-final/``); the gate is a fixture
gate built from the tree's own design hashes, as in ``tests/analysis/adapter/test_adapter_v4.py``.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from analysis.adapter import final_bundles as fb
from analysis.adapter.common import OPEN_LOOP_MODES, load_scenario_freeze, plan_field, run_plans
from analysis.adapter.schedule import final_schedule_hashes, schedule_rows
from analysis.preregistered import campaign_rows as cr
from analysis.rehearsal import v4_tree as vt
from analysis.rehearsal import worlds_v4 as wv


@pytest.fixture(scope="module")
def final_tree(tmp_path_factory):
    world = wv.make_reference_worlds(moment_sample=2_000)["W1"]
    tree = vt.write_world_tree(tmp_path_factory.mktemp("f10-e6"), world, config=vt.WORLD_CONFIGS["final"],
                               sizes={"*": 6})
    plans = run_plans(tree.config)
    freeze = load_scenario_freeze(tree.campaign_dir)
    e6 = sorted(rid for rid, p in plans.items() if plan_field(p, "stage") == "E6")
    return SimpleNamespace(tree=tree, plans=plans, freeze=freeze, e6=e6)


def test_gamma_renewal_is_an_open_loop_mode():
    assert "GAMMA_RENEWAL" in OPEN_LOOP_MODES
    assert OPEN_LOOP_MODES == vt.OPEN_LOOP_MODES  # the world tree writes E6 offsets for the same modes


def test_e6_schedule_rows_carry_the_frozen_gamma_offsets(final_tree):
    assert final_tree.e6, "the v4 FINAL config has E6 runs"
    by_run, _ = cr.inventory_rows(final_tree.tree.asset_root, final_tree.e6)
    for rid in final_tree.e6:
        rows = schedule_rows(final_tree.plans[rid], by_run[rid], final_tree.freeze)
        offsets = [r["planned_offset_s"] for r in rows]
        assert offsets == list(final_tree.freeze.concrete_schedules[rid].arrival_offsets_s)
        assert any(o > 0.0 for o in offsets)


def test_e6_bundles_carry_offsets_and_rate(final_tree):
    tree, plans, freeze = final_tree.tree, final_tree.plans, final_tree.freeze
    by_run, _ = cr.inventory_rows(tree.asset_root, sorted(plans))
    design = final_schedule_hashes(plans, by_run, freeze)
    ledger = tree.campaign_dir / "manifest" / "campaign-ledger.json"
    # fixture gate (as test_adapter_v4.py): this campaign's design hashes, a sealed binding of this ledger
    gate = cr.FinalGate("m" * 64, "r" * 64, cr._GATE_TOKEN, design,
                        sealed=cr.SealedBinding(
                            campaign_id=tree.campaign_id,
                            source_ledger_sha256=hashlib.sha256(ledger.read_bytes()).hexdigest(),
                            archive_sha256="a" * 64, export_inventory_sha256="e" * 64,
                            sealed_final_inventory_sha256=str(tree.sealed_final_inventory_sha256),
                            main7b_receipt_sha256="r" * 64, main7b_manifest_sha256="m" * 64,
                            external3b_receipt_sha256="b" * 64, external3b_manifest_sha256="c" * 64))
    with cr.allow_rehearsal_data():  # a synthetic world tree is rehearsal data (as pipeline_v4 --rehearsal)
        bundles, _report = fb.final_bundles(tree.campaign_dir, tree.asset_root, gate=gate, plans=plans,
                                            freeze=freeze, models=["main7b"])
    e6 = {b["run_id"]: b for b in bundles if b["stage"] == "E6"}
    assert sorted(e6) == final_tree.e6
    for rid, b in e6.items():
        sched = freeze.concrete_schedules[rid]
        assert b["arrival_mode"] == "GAMMA_RENEWAL"
        assert [s["planned_offset_s"] for s in b["planned_schedule"]] == list(sched.arrival_offsets_s)
        assert [r["arrival_s"] for r in b["records"]] == list(sched.arrival_offsets_s)
        assert b["planned_rate_rps"] == float(sched.actual_lambda)
        assert b["rho_target"] == pytest.approx(0.75)
        assert b["schedule_sha256"] == design[rid]


def test_e6_model_rows_get_the_planned_load(final_tree):
    """model_rows.py: an E6 row's ``rho_target`` is the plan's ``rho_nominal`` (was None). ``model_rows`` reads
    TRAIN / SELECTION only; the one non-FINAL GAMMA_RENEWAL run of any config is PILOT-E6 (pilot config, TRAIN)."""
    from analysis.adapter import model_rows as mr

    plan = final_tree.plans[final_tree.e6[0]]
    rho = plan_field(plan, "rho_nominal") if str(plan_field(plan, "arrival_mode")) in mr.OPEN_LOOP_MODES else None
    assert rho == pytest.approx(0.75)
    pilot = run_plans(Path(vt.REPO) / "configs" / "nvidia-campaign-v4-pilot.toml")
    gamma = {rid: (plan_field(p, "stage"), plan_field(p, "split")) for rid, p in pilot.items()
             if str(plan_field(p, "arrival_mode")) == "GAMMA_RENEWAL"}
    assert set(gamma.values()) == {("PILOT-E6", "TRAIN")}
