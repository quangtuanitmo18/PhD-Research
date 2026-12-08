"""Batch plan A4: the v4 G5 report producer (audit D2), the D3 order and the G5 status fields.

Record 2 of 2026-12-07 §1.2 (G5 computed exactly as signed, with the pre-DEV note §1 reading, on
SELECTION, reported as a diagnostic in the receipt and the paper), §1.3 (claim rule), §1.4 (Table 3
and Fig. 5b / Fig. 6 captions carry the G5 status with the failing sub-gates). Reviewer ruling
2026-12-08 Q7: no candidate contract; order = TSV gates -> freeze FROZEN_WP5 -> G5 on the frozen
contract -> G5 status in the receipt (Category A under record 2 §1). Synthetic DEV tree only; no
FINAL data.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path

import pytest

import analysis.main.service_model as sm
from analysis.main import pipeline_v4 as pv4
from analysis.preregistered import wp5_contract, wp5_gates
from tests.analysis.v4_dev_tree_fixture import LAMBDA_CAP, build_dev_tree

NON_RHO = ("lognormal", "gamma", "weibull")


def _add_selection_schedules(tree) -> None:
    """The scenario freeze of the fixture has no concrete schedules; give the open-loop SELECTION runs
    planned offsets (design data), recomputing the freeze digest."""
    from analysis.adapter.common import run_plans
    from paper1.nvidia_calibration import (
        ConcreteSchedule,
        scenario_freeze_from_dict,
        scenario_freeze_to_dict,
    )
    from paper1.nvidia_evidence import canonical_sha256, scenario_freeze_payload

    path = tree.campaign / "qualification" / "scenario-freeze.json"
    freeze = scenario_freeze_from_dict(json.loads(path.read_text()))
    plans = run_plans(tree.config)
    schedules = {}
    for rid in tree.run_ids:
        plan = plans[rid]
        if getattr(plan.split, "value", plan.split) != "SELECTION":
            continue
        rho = float(plan.rho_nominal)
        offsets = tuple(round(i / (rho * LAMBDA_CAP), 6) for i in range(30))
        schedules[rid] = ConcreteSchedule(run_id=rid, model_id="main7b", stage=plan.stage, rho_nominal=rho,
                                          actual_lambda=rho * LAMBDA_CAP, arrival_offsets_s=offsets,
                                          schedule_sha256="0" * 64)
    freeze = dataclasses.replace(freeze, concrete_schedules=schedules, freeze_sha256="0" * 64)
    freeze = dataclasses.replace(freeze, freeze_sha256=canonical_sha256(scenario_freeze_payload(freeze)))
    path.write_text(json.dumps(scenario_freeze_to_dict(freeze)))


@pytest.fixture(scope="module")
def g5_world(tmp_path_factory):
    root = tmp_path_factory.mktemp("g5")
    tree = build_dev_tree(root / "tree")
    _add_selection_schedules(tree)
    mp = pytest.MonkeyPatch()
    # a non-rho winner: the *_rho path of evaluate_selection_adequacy is Plan D Task 3 (see the refusal test)
    mp.setattr(pv4, "FAMILIES_V4", NON_RHO)
    # the fixture's service law has a ln rho effect, so no non-rho kernel preserves the mean at every
    # load; this test is about the G5 producer, not the selection, so every candidate is made eligible
    real_check = sm.mean_preservation_check
    mp.setattr(sm, "mean_preservation_check", lambda m, s: {**real_check(m, s), "eligible": True})
    try:
        fit = pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config)
    finally:
        mp.undo()
    info = pv4.write_dev_fit(fit, root / "fit")
    return tree, fit, info, root


def _contract(fit, **over):
    prov = fit.provenance
    body = {
        "status": "FROZEN_WP5", "K": 16, "k_origin": "CONFIGURED", "k_sensitivity": [12, 16],
        "max_supported_c_adm": 16, "max_supported_q_adm": None, "state_subset": ["c_adm"],
        "calibration_provenance": {
            "train_split_sha256": prov["train_split_sha256"],
            "selection_split_sha256": prov["selection_split_sha256"],
            "selection_run_ids": list(prov["selection_run_ids"]),
            "fitted_model_sha256": prov["fitted_model_sha256"],
            "capacity_workload_sha256": "c" * 64, "admission_receipt_schema": "paper1-admission-receipt-v1",
            "release_json_sha256": "d" * 64, "decision_record_sha256": "e" * 64,
        },
    }
    body.update(over)
    body["contract_sha256"] = wp5_contract.compute_contract_sha256(body)
    return body


def _produce(g5_world, contract, out_name):
    tree, _fit, info, root = g5_world
    return pv4.g5_report_from_campaign_v4(
        tree.campaign, tree.assets, tree.config, dev_fit_path=Path(info["path"]),
        expected_dev_fit_sha256=info["sha256"], q1_state_contract=contract, out_dir=root / out_name)


def test_g5_on_the_frozen_contract_end_to_end(g5_world):
    tree, fit, info, root = g5_world
    assert fit.selection_report.winning_family in NON_RHO
    out = _produce(g5_world, _contract(fit), "g5-a")
    data = Path(out["path"]).read_bytes()
    assert hashlib.sha256(data).hexdigest() == out["sha256"]
    rep = json.loads(data)
    # pre-DEV note §1 reading, region RHO040/075/092, Q1-state on the frozen contract
    assert rep["pipeline_abstraction"] == "Q1-state"
    assert rep["selection_contract"] == "nvidia-campaign-v4"
    assert rep["declared_operating_region"] == [
        "OPEN-DEV:POISSON_RHO:rho=0.40", "OPEN-DEV:POISSON_RHO:rho=0.75", "OPEN-DEV:POISSON_RHO:rho=0.92"]
    assert rep["selection_run_ids"] == fit.provenance["selection_run_ids"]
    assert rep["fitted_model_sha256"] == fit.provenance["fitted_model_sha256"]
    assert rep["queue_policy"]["q1_state_contract"]["status"] == "FROZEN_WP5"
    # the WP5 gates CLI reads it by SHA-256 (any decision maps to an outcome)
    g5 = wp5_gates.g5_from_selection_report(Path(out["path"]), out["sha256"])
    assert g5["outcome"] in {"PASS", "FAIL", "INCONCLUSIVE"}
    # the re-verification recomputes the report from the DEV fit (any decision)
    kw = {"dev_fit_path": Path(info["path"]), "expected_dev_fit_sha256": info["sha256"],
          "q1_state_contract": _contract(fit)}
    assert pv4.verify_g5_selection_report_v4(
        Path(out["path"]), out["sha256"], tree.campaign, tree.assets, tree.config, **kw)["sha256"] == out["sha256"]
    with pytest.raises(FileExistsError):
        _produce(g5_world, _contract(fit), "g5-a")
    # a tampered report (re-hashed) no longer equals the recomputation
    body = json.loads(data)
    body["adequacy_decision"] = "ADEQUATE_IN_DECLARED_REGION" if body["adequacy_decision"] != (
        "ADEQUATE_IN_DECLARED_REGION") else "NOT_ADEQUATE"
    bad = root / "tampered.json"
    bad.write_bytes(json.dumps(body).encode())
    with pytest.raises(ValueError, match="recomputed"):
        pv4.verify_g5_selection_report_v4(bad, hashlib.sha256(bad.read_bytes()).hexdigest(), tree.campaign,
                                          tree.assets, tree.config, **kw)
    with pytest.raises(ValueError, match="SHA-256"):
        pv4.verify_g5_selection_report_v4(bad, "0" * 64, tree.campaign, tree.assets, tree.config, **kw)


def test_g5_refuses_a_contract_that_is_not_frozen_wp5(g5_world):
    # Q7: no candidate contract; G5 is computed only on the frozen FROZEN_WP5 contract (D3)
    _tree, fit, _info, _root = g5_world
    for status in ("UNSUPPORTED", "CANDIDATE", "G5_CANDIDATE"):
        with pytest.raises(ValueError, match="FROZEN_WP5"):
            _produce(g5_world, _contract(fit, status=status), f"g5-{status}")
    with pytest.raises(ValueError, match="FROZEN_WP5"):
        _produce(g5_world, {"status": "UNSUPPORTED", "reason": "TSV failed"}, "g5-unsupported")
    broken = _contract(fit)
    broken["contract_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="contract_sha256"):
        _produce(g5_world, broken, "g5-sha")


@pytest.mark.parametrize("key", ["train_split_sha256", "selection_split_sha256", "fitted_model_sha256",
                                 "selection_run_ids"])
def test_g5_refuses_a_contract_calibrated_on_another_fit(g5_world, key):
    _tree, fit, _info, _root = g5_world
    c = _contract(fit)
    prov = dict(c["calibration_provenance"])
    prov[key] = ["other-run"] if key == "selection_run_ids" else "f" * 64
    with pytest.raises(ValueError, match=key):
        _produce(g5_world, _contract(fit, calibration_provenance=prov), f"g5-prov-{key}")


def test_g5_refuses_without_an_eligible_kernel(g5_world):
    _tree, fit, _info, _root = g5_world
    dev_rows = object()
    no_kernel = dataclasses.replace(fit, selection_report=None)
    with pytest.raises(ValueError, match="no eligible kernel"):
        pv4.g5_selection_report_v4(no_kernel, dev_rows, [], [], q1_state_contract=_contract(fit))


# ---------------------------------------------------------------- a *_rho winner (Plan D Task 3)

RHO_ONLY = ("lognormal_rho", "gamma_rho", "weibull_rho")


@pytest.fixture(scope="module")
def g5_rho_world(tmp_path_factory):
    """Plan D Task 3; reviewer ruling 2026-12-08 (second) Q27: G5_RHO_WINNER_PENDING is gone and a
    *_rho winner gets a full G5 report (rho_target and the stored record 1 §5b clamp at every
    SELECTION prediction). The fixture's service law has a ln rho effect."""
    root = tmp_path_factory.mktemp("g5rho")
    tree = build_dev_tree(root / "tree")
    _add_selection_schedules(tree)
    mp = pytest.MonkeyPatch()
    mp.setattr(pv4, "FAMILIES_V4", RHO_ONLY)
    try:
        fit = pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config)
    finally:
        mp.undo()
    info = pv4.write_dev_fit(fit, root / "fit")
    return tree, fit, info, root


def test_g5_full_report_for_a_rho_winner(g5_rho_world):
    tree, fit, info, _root = g5_rho_world
    winner = fit.selection_report.winning_model
    assert sm.family_parts(winner.family)[1] and winner.rho_nom_clamp == (0.20, 0.92)
    assert not hasattr(pv4, "G5_RHO_PENDING")
    out = _produce(g5_rho_world, _contract(fit), "g5-rho")
    data = Path(out["path"]).read_bytes()
    rep = json.loads(data)
    assert rep["pipeline_abstraction"] == "Q1-state"
    assert rep["adequacy_decision"] in {"ADEQUATE_IN_DECLARED_REGION", "NOT_ADEQUATE", "INCONCLUSIVE"}
    assert set(rep["cells"]) == {"OPEN-DEV:RHO040", "OPEN-DEV:RHO075", "OPEN-DEV:RHO092"}
    assert all(c["in_declared_region"] for c in rep["cells"].values())
    g5 = wp5_gates.g5_from_selection_report(Path(out["path"]), out["sha256"])
    assert g5["outcome"] in {"PASS", "FAIL", "INCONCLUSIVE"}
    st = pv4.g5_status(rep, report_sha256=out["sha256"])
    assert st["outcome"] in {"PASS", "FAIL", "INCONCLUSIVE"}
    kw = {"dev_fit_path": Path(info["path"]), "expected_dev_fit_sha256": info["sha256"],
          "q1_state_contract": _contract(fit)}
    assert pv4.verify_g5_selection_report_v4(
        Path(out["path"]), out["sha256"], tree.campaign, tree.assets, tree.config, **kw)["sha256"] == out["sha256"]


# ---------------------------------------------------------------- G5 status for the receipt, Table 3, captions


def _cells(**status):
    targets = ("mean_latency", "p95_latency", "p99_latency", "deadline_completion_probability",
               "calibration_coverage")
    out = {}
    for cid, bad in status.items():
        tg = {t: {"status": "PASS"} for t in targets}
        tg["p99_latency"] = {"status": "NOT_TAIL_CELL"}
        tg.update(bad)
        out[cid] = {"in_declared_region": True, "pipeline_targets": tg}
    return out


def test_g5_status_fields_by_hand():
    rep = {"pipeline_abstraction": "Q1-state", "selection_contract": "nvidia-campaign-v4",
           "adequacy_decision": "NOT_ADEQUATE",
           "cells": {**_cells(**{"OPEN-DEV:POISSON_RHO:rho=0.92": {"mean_latency": {"status": "FAIL"},
                                                                     "calibration_coverage": {"status": "INCONCLUSIVE"}},
                                 "OPEN-DEV:POISSON_RHO:rho=0.40": {}}),
                     "CL-MIX1:K04": {"in_declared_region": False,
                                     "pipeline_targets": {"mean_latency": {"status": "FAIL"}}}}}
    st = pv4.g5_status(rep, report_sha256="a" * 64)
    assert st["outcome"] == "FAIL" and st["role"] == "DIAGNOSTIC" and st["blocks"] is False
    assert st["report_sha256"] == "a" * 64 and st["adequacy_decision"] == "NOT_ADEQUATE"
    # out-of-region cells are not G5 sub-gates; NOT_TAIL_CELL is not a failure (pre-DEV note §1)
    assert st["failing_sub_gates"] == [
        "OPEN-DEV:POISSON_RHO:rho=0.92:calibration_coverage=INCONCLUSIVE",
        "OPEN-DEV:POISSON_RHO:rho=0.92:mean_latency=FAIL"]
    assert st["table3_g5_status"] == ("G5 FAIL (OPEN-DEV:POISSON_RHO:rho=0.92:calibration_coverage=INCONCLUSIVE; "
                                      "OPEN-DEV:POISSON_RHO:rho=0.92:mean_latency=FAIL)")
    assert st["caption_g5_status"] == st["table3_g5_status"]
    assert st["adequacy_claim_allowed"] is False  # record 2 §1.3 needs G5 PASS and the FINAL verdicts
    ok = pv4.g5_status({**rep, "adequacy_decision": "ADEQUATE_IN_DECLARED_REGION",
                        "cells": _cells(**{"OPEN-DEV:POISSON_RHO:rho=0.40": {}})}, report_sha256="b" * 64)
    assert ok["outcome"] == "PASS" and ok["failing_sub_gates"] == [] and ok["table3_g5_status"] == "G5 PASS"
    assert ok["adequacy_claim_allowed"] == "ONLY_WITH_FINAL_PASS_IN_REGION"
    with pytest.raises(ValueError, match="Q1-state"):
        pv4.g5_status({**rep, "pipeline_abstraction": "Q1-serial"}, report_sha256="a" * 64)
    with pytest.raises(ValueError, match="nvidia-campaign-v4"):
        pv4.g5_status({k: v for k, v in rep.items() if k != "selection_contract"}, report_sha256="a" * 64)
    with pytest.raises(ValueError, match="report_sha256"):
        pv4.g5_status(rep, report_sha256="xyz")


def test_g5_not_evaluated_status():
    st = pv4.g5_not_evaluated_status("WP5 not frozen: TSV failed")
    assert st["outcome"] == "NOT_EVALUATED" and st["report_sha256"] is None and st["failing_sub_gates"] == []
    assert st["table3_g5_status"] == "G5 not evaluated (WP5 not frozen: TSV failed)"
    with pytest.raises(ValueError, match="reason"):
        pv4.g5_not_evaluated_status("")


def test_receipt_carries_the_g5_status(tmp_path):
    from tests.analysis.t8_fixtures import make_t8_freeze_fixture

    manifest, _ = make_t8_freeze_fixture(families=("lognormal",))
    st = pv4.g5_not_evaluated_status("fixture")
    rep_status = {**st, "outcome": "INCONCLUSIVE", "adequacy_decision": "INCONCLUSIVE", "report_sha256": "a" * 64,
                  "failing_sub_gates": ["x"], "table3_g5_status": "G5 INCONCLUSIVE (x)",
                  "caption_g5_status": "G5 INCONCLUSIVE (x)", "adequacy_claim_allowed": False}
    out = sm.write_frozen_model_bundle(manifest, tmp_path / "b", sealed_final_inventory_sha256="d" * 64,
                                       g5_diagnostic=rep_status)
    assert out["receipt"]["g5_diagnostic"] == rep_status
    sm.load_frozen_model_bundle(out["manifest_path"], out["receipt_path"], expected_receipt_sha256=out["receipt_sha256"])
    receipt = json.loads(Path(out["receipt_path"]).read_text())
    assert receipt["g5_diagnostic"]["outcome"] == "INCONCLUSIVE"
    # the status is covered by receipt_sha256
    receipt["g5_diagnostic"]["outcome"] = "PASS"
    Path(out["receipt_path"]).write_text(json.dumps(receipt))
    with pytest.raises(sm.ManifestIntegrityError, match="receipt_sha256"):
        sm.load_frozen_model_bundle(out["manifest_path"], out["receipt_path"],
                                    expected_receipt_sha256=out["receipt_sha256"])
    # the G5 status needs the v2 receipt (the v4 freeze) and is never silently dropped
    with pytest.raises(sm.ManifestIntegrityError, match="g5_diagnostic"):
        sm.write_frozen_model_bundle(manifest, tmp_path / "c", g5_diagnostic=rep_status)
    for bad in ({**rep_status, "outcome": "MAYBE"}, {**rep_status, "role": "GATE"},
                {k: v for k, v in rep_status.items() if k != "table3_g5_status"},
                {**rep_status, "report_sha256": "xyz"}):
        with pytest.raises(sm.ManifestIntegrityError, match="g5_diagnostic"):
            sm.write_frozen_model_bundle(manifest, tmp_path / f"d{len(list(tmp_path.iterdir()))}",
                                         sealed_final_inventory_sha256="d" * 64, g5_diagnostic=bad)
    # without the keyword the v1 / v2 receipts keep their key sets
    v2 = sm.write_frozen_model_bundle(manifest, tmp_path / "v2", sealed_final_inventory_sha256="d" * 64)
    assert "g5_diagnostic" not in v2["receipt"]
