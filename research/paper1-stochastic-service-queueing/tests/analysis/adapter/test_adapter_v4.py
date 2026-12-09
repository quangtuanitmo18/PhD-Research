"""Plan D Task 8: v4 FINAL bundles (adapter) - deadline grid by model, E5 calibrated (DR-2 R4.6).

Reviewer ruling 2026-12-08 Q7/Q26 (second ruling Q27; index ruling 2026-12-05: E5 adapter per DR-2
R4.6, ``rho_target`` in FINAL scoring). DR-2 R4.6: 3B is recalibrated on 3B TRAIN data with "the 3B
DEADLINE-CAL deadline grid", and this "replaces the D9 deferral" for the recalibrated mode, so a v4
E5 FINAL bundle carries the 3B grid and ``transfer_mode = "CALIBRATED"``. The zero-shot block comes
from the same bundles in ``evaluate_e5_v4`` (Plan D Task 10), not from a second bundle set.
v3 campaigns keep the D9 behaviour (main7b grid, ``ZERO_SHOT``; old plan Q10: v3 untouched).
Synthetic fixtures only; no FINAL data is read.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from analysis.adapter import final_bundles as fb
from analysis.adapter.common import frozen_deadlines_s, load_scenario_freeze, transfer_mode
from analysis.adapter.schedule import final_schedule_hashes
from analysis.main import service_model as sm
from analysis.preregistered import campaign_rows as cr
from analysis.preregistered import sealed_final as sf
from tests.analysis.campaign_fixture import (
    RunSpec,
    build_campaign,
    write_export_inventory,
    write_receipt,
)
from tests.analysis.t8_fixtures import make_t8_freeze_fixture

CID = "nvidia-campaign-v4-final"
E3 = f"{CID}-main7b-E3-RHO092-seed11"
E5 = f"{CID}-external3b-E5-RHO085-seed11"
GRID_7B_MS = (1000.0, 2000.0, 2500.0, 5000.0)
GRID_3B_MS = (800.0, 1600.0, 2100.0, 4200.0)
N_ATT = 4
NOW = "2027-01-01T00:00:00+00:00"


def _att(pid):
    return [(f"{pid}{i}", "F1", 256, 128, 10 + i, "stop", 100.0 + i) for i in range(N_ATT)]


def _offsets():
    return [0.5 * i for i in range(N_ATT)]


def _plans():
    def plan(run_id, stage, cell, model, rho):
        return SimpleNamespace(run_id=run_id, split="FINAL", stage=stage, cell_id=cell, model_id=model,
                               workload_id="MIX1", arrival_mode="POISSON_RHO", generation_mode="NATURAL_EOS",
                               rho_nominal=rho)
    return {E3: plan(E3, "E3", "RHO092", "main7b", 0.92), E5: plan(E5, "E5", "RHO085", "external3b", 0.85)}


def _write_freeze(campaign: Path, grids: dict[str, tuple[float, ...]]) -> None:
    from paper1.nvidia_calibration import ConcreteSchedule, ScenarioFreeze, scenario_freeze_to_dict
    from paper1.nvidia_evidence import canonical_sha256, scenario_freeze_payload

    scheds = {
        rid: ConcreteSchedule(run_id=rid, model_id=p.model_id, stage=p.stage, rho_nominal=p.rho_nominal,
                              actual_lambda=2.0, arrival_offsets_s=tuple(_offsets()), schedule_sha256="0" * 64)
        for rid, p in _plans().items()
    }
    freeze = ScenarioFreeze(capacities={m: 10.0 for m in grids}, deadline_grids=dict(grids),
                            concrete_schedules=scheds, freeze_sha256="0" * 64,
                            capacity_evidence_sha256={}, deadline_source_sha256={})
    freeze = dataclasses.replace(freeze, freeze_sha256=canonical_sha256(scenario_freeze_payload(freeze)))
    path = campaign / "qualification" / "scenario-freeze.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(scenario_freeze_to_dict(freeze)), encoding="utf-8")


def _tree(root: Path, *, campaign_id: str | None, grids):
    runs = [
        RunSpec(E3, "RHO092", "FINAL", 11, "NATURAL_EOS", _att("f"), stage="E3", model_id="main7b",
                arrivals_s=_offsets()),
        RunSpec(E5, "RHO085", "FINAL", 11, "NATURAL_EOS", _att("g"), stage="E5", model_id="external3b",
                arrivals_s=_offsets()),
    ]
    campaign, assets = build_campaign(root, runs, campaign_id=campaign_id)
    _write_freeze(campaign, grids)
    return campaign, assets, load_scenario_freeze(campaign)


def _design(plans, assets, freeze):
    by_run, _ = cr.inventory_rows(assets, list(plans))
    return final_schedule_hashes(plans, by_run, freeze)


def _binding(written) -> cr.FrozenBinding:
    return cr.FrozenBinding(Path(written["manifest_path"]), Path(written["receipt_path"]),
                            str(written["receipt_sha256"]))


@pytest.fixture
def v4_tree(tmp_path):
    """A v4 FINAL tree opened through the sealed gate (7B and 3B receipts bound)."""
    campaign, assets, freeze = _tree(tmp_path, campaign_id=CID,
                                     grids={"main7b": GRID_7B_MS, "external3b": GRID_3B_MS})
    inv_path = write_export_inventory(campaign, CID)
    receipt = write_receipt(tmp_path / "copy-receipt.json", campaign, CID,
                            export_inventory_sha256=hashlib.sha256(inv_path.read_bytes()).hexdigest(),
                            archive_sha256="a" * 64)
    digest = sf.sealed_final_inventory_sha256(json.loads(inv_path.read_text()))
    m7, _ = make_t8_freeze_fixture(families=("lognormal",), deadlines_s=tuple(g / 1000.0 for g in GRID_7B_MS))
    m3, _ = make_t8_freeze_fixture(families=("gamma",), deadlines_s=tuple(g / 1000.0 for g in GRID_3B_MS))
    w7 = sm.write_frozen_model_bundle(m7, tmp_path / "frozen-main7b", sealed_final_inventory_sha256=digest)
    w3 = sm.write_frozen_model_bundle(m3, tmp_path / "frozen-external3b", sealed_final_inventory_sha256=digest)
    gate = cr.open_sealed_final_gate(
        campaign, copy_receipt=receipt, freeze=freeze, main7b=_binding(w7), external3b=_binding(w3),
        opening_log=sf.opening_log_path(campaign, CID), now=lambda: NOW,
    )
    plans = _plans()
    # Fixture shortcut: the t8 manifests carry no FINAL schedule hashes for these runs; the gate is
    # given this campaign's design hashes, as a manifest frozen for this campaign would carry them; per model
    # since F10 (reviewer ruling 2026-12-09 Q37): each FINAL run binds to its own model's manifest.
    gate.schedule_hashes = _design(plans, assets, freeze)
    gate.schedule_hashes_by_model = {"main7b": {E3: gate.schedule_hashes[E3]},
                                     "external3b": {E5: gate.schedule_hashes[E5]}}
    return SimpleNamespace(campaign=campaign, assets=assets, freeze=freeze, gate=gate, plans=plans)


def _spy(monkeypatch):
    opened: list[str] = []
    real = cr._read_json
    monkeypatch.setattr(cr, "_read_json", lambda p: (opened.append(str(p)), real(p))[1])
    return opened


def test_v3_transfer_mode_unchanged():
    assert transfer_mode("E5") == "ZERO_SHOT"
    assert transfer_mode("E5", campaign_version=3) == "ZERO_SHOT"
    assert transfer_mode("E3") == "NOT_APPLICABLE"


def test_v4_transfer_mode_e5_calibrated():
    assert transfer_mode("E5", campaign_version=4) == "CALIBRATED"
    for stage in ("E1", "E2", "E3", "E4"):
        assert transfer_mode(stage, campaign_version=4) == "NOT_APPLICABLE"
    with pytest.raises(ValueError, match="campaign_version"):
        transfer_mode("E5", campaign_version=5)


def test_e5_bundles_use_the_3b_grid(v4_tree, monkeypatch):
    opened = _spy(monkeypatch)
    bundles, report = fb.final_bundles(v4_tree.campaign, v4_tree.assets, gate=v4_tree.gate, plans=v4_tree.plans,
                                       freeze=v4_tree.freeze, models=["external3b"])
    assert [b["run_id"] for b in bundles] == [E5]
    b = bundles[0]
    assert b["Deadlines"] == list(frozen_deadlines_s(v4_tree.freeze, "external3b"))
    assert b["Deadlines"] == [g / 1000.0 for g in GRID_3B_MS]
    assert {x["transfer_mode"] for x in bundles} == {"CALIBRATED"}
    assert b["rho_target"] == 0.85  # carried for ρ_nom scoring (Q14/Q27)
    assert b["model_id"] == "external3b"
    # the 7B run is filtered out before any of its FINAL files is read
    assert not any(E3 in p for p in opened)
    assert report["runs_used"] == [E5] and report["runs_excluded"] == []
    assert report["models"] == ["external3b"]
    assert report["deadlines_s_by_model"] == {"external3b": [g / 1000.0 for g in GRID_3B_MS]}


def test_v4_bundles_take_the_grid_of_each_runs_model(v4_tree):
    bundles, report = fb.final_bundles(v4_tree.campaign, v4_tree.assets, gate=v4_tree.gate, plans=v4_tree.plans,
                                       freeze=v4_tree.freeze)
    by_run = {b["run_id"]: b for b in bundles}
    assert by_run[E3]["Deadlines"] == [g / 1000.0 for g in GRID_7B_MS]
    assert by_run[E3]["transfer_mode"] == "NOT_APPLICABLE"
    assert by_run[E3]["rho_target"] == 0.92
    assert by_run[E5]["Deadlines"] == [g / 1000.0 for g in GRID_3B_MS]
    assert by_run[E5]["transfer_mode"] == "CALIBRATED"
    assert report["models"] is None
    assert report["deadlines_s_by_model"] == {
        "external3b": [g / 1000.0 for g in GRID_3B_MS], "main7b": [g / 1000.0 for g in GRID_7B_MS],
    }
    assert report["campaign_version"] == 4


def test_v4_main7b_filter(v4_tree):
    bundles, report = fb.final_bundles(v4_tree.campaign, v4_tree.assets, gate=v4_tree.gate, plans=v4_tree.plans,
                                       freeze=v4_tree.freeze, models=["main7b"])
    assert [b["run_id"] for b in bundles] == [E3]
    assert report["runs_excluded"] == []  # the 3B run is out of scope, not "absent from the ledger"


def test_unknown_or_empty_model_filter_refused(v4_tree):
    kw = {"gate": v4_tree.gate, "plans": v4_tree.plans, "freeze": v4_tree.freeze}
    with pytest.raises(ValueError, match="models"):
        fb.final_bundles(v4_tree.campaign, v4_tree.assets, models=["main3b"], **kw)
    with pytest.raises(ValueError, match="models"):
        fb.final_bundles(v4_tree.campaign, v4_tree.assets, models=[], **kw)
    with pytest.raises(ValueError, match="models"):
        fb.final_bundles(v4_tree.campaign, v4_tree.assets, models="external3b", **kw)


def test_v4_e5_without_a_3b_grid_refused_not_given_the_7b_grid(tmp_path):
    campaign, assets, freeze = _tree(tmp_path, campaign_id=CID, grids={"main7b": GRID_7B_MS})
    plans = _plans()
    gate = cr.FinalGate("m" * 64, "r" * 64, cr._GATE_TOKEN, _design(plans, assets, freeze),
                        sealed=SimpleNamespace(campaign_id=CID, external3b_receipt_sha256="b" * 64,
                                               source_ledger_sha256=hashlib.sha256(
                                                   (campaign / "manifest" / "campaign-ledger.json").read_bytes()
                                               ).hexdigest()))
    with pytest.raises(ValueError, match="external3b"):
        fb.final_bundles(campaign, assets, gate=gate, plans=plans, freeze=freeze, models=["external3b"])


def test_v3_e5_keeps_main7b_grid_and_zero_shot(tmp_path):
    """v3 (no sealed gate): D9 behaviour unchanged, the report keeps its v3 keys."""
    campaign, assets, freeze = _tree(tmp_path, campaign_id=None,
                                     grids={"main7b": GRID_7B_MS, "external3b": GRID_3B_MS})
    plans = _plans()
    gate = cr.FinalGate("m" * 64, "r" * 64, cr._GATE_TOKEN, _design(plans, assets, freeze))
    bundles, report = fb.final_bundles(campaign, assets, gate=gate, plans=plans, freeze=freeze)
    by_run = {b["run_id"]: b for b in bundles}
    assert by_run[E5]["Deadlines"] == [g / 1000.0 for g in GRID_7B_MS]
    assert by_run[E5]["transfer_mode"] == "ZERO_SHOT"
    assert report["deadlines_s"] == [g / 1000.0 for g in GRID_7B_MS]
    assert not {"campaign_version", "models", "deadlines_s_by_model"} & set(report)
