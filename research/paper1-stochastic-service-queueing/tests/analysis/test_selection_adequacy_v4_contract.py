"""Pre-DEV note §1 (signed 2026-12-05) in code: WP5 G5 under the v4 contract.

Category A, reviewer ruling 2026-12-07 C.1 (phase-1 audit report §3, defect D1). Under the v4 contract
no OPEN-DEV SELECTION cell is a tail cell, p99 is ``NOT_TAIL_CELL`` at 0.40, 0.75 and 0.92, the "at
least one tail open cell" requirement and the tail completion floor do not apply to G5, and the
declared region RHO040/075/092 is passed explicitly. Earlier campaigns keep today's behaviour.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from analysis.main.evaluate import (
    SELECTION_CONTRACT_V4,
    V4_G5_DECLARED_OPERATING_REGION,
    _is_tail_selection_cell,
    _selection_overall_decision,
    canonical_schedule_rows_sha256,
    compute_fitted_model_sha256,
    evaluate_selection_adequacy,
    verify_selection_adequacy_report,
)
from analysis.main.service_model import (
    QueuePolicy,
    S0Policy,
    fit_s0,
    select_service_family,
)
from analysis.main.uncertainty import UncertaintyPolicy
from tests.analysis.t8_fixtures import make_t8_selection_fixture

_DRAIN_OK: dict[str, Any] = {"drained": True, "active_after_drain": 0, "waiting_after_drain": 0}
_POL = UncertaintyPolicy.default()


@pytest.mark.parametrize("rho", [0.40, 0.75, 0.92])
def test_v4_open_dev_selection_cell_is_never_a_tail_cell(rho: float) -> None:
    kw = {"cell_id": f"OPEN-DEV:RHO{round(rho * 100):03d}", "stage": "OPEN-DEV",
          "arrival_mode": "POISSON_RHO", "rho_val": rho, "uncertainty_policy": _POL}
    assert _is_tail_selection_cell(**kw, selection_contract=SELECTION_CONTRACT_V4) is False


def test_legacy_contract_keeps_open_dev_tail_cells() -> None:
    kw = {"stage": "OPEN-DEV", "arrival_mode": "POISSON_RHO", "uncertainty_policy": _POL}
    assert _is_tail_selection_cell(cell_id="OPEN-DEV:RHO075", rho_val=0.75, **kw) is True
    assert _is_tail_selection_cell(cell_id="OPEN-DEV:RHO092", rho_val=0.92, **kw) is True
    assert _is_tail_selection_cell(cell_id="OPEN-DEV:RHO040", rho_val=0.40, **kw) is False


def test_unknown_selection_contract_refused() -> None:
    with pytest.raises(ValueError, match="selection_contract"):
        _is_tail_selection_cell(cell_id="OPEN-DEV:RHO075", stage="OPEN-DEV", arrival_mode="POISSON_RHO",
                                rho_val=0.75, uncertainty_policy=_POL, selection_contract="nvidia-campaign-v3")


def test_v4_decision_can_be_adequate_without_a_tail_cell() -> None:
    kw = {"is_diagnostic_only": False, "has_uncovered_region": False,
          "open_cids": ["OPEN-DEV:RHO040", "OPEN-DEV:RHO075", "OPEN-DEV:RHO092"], "tail_open_cids": [],
          "cell_decisions": ["ADEQUATE_IN_DECLARED_REGION"] * 3}
    assert _selection_overall_decision(**kw, selection_contract=SELECTION_CONTRACT_V4) == (
        "PREDICTIVE_QUEUE_SIMULATION", "ADEQUATE_IN_DECLARED_REGION")
    # Earlier campaigns: the missing tail open cell still blocks ADEQUATE (unchanged behaviour).
    assert _selection_overall_decision(**kw, selection_contract=None) == (
        "PREDICTIVE_QUEUE_SIMULATION", "INCONCLUSIVE")
    # v4 keeps every other requirement.
    assert _selection_overall_decision(**{**kw, "open_cids": []}, selection_contract=SELECTION_CONTRACT_V4)[1] \
        == "INCONCLUSIVE"
    assert _selection_overall_decision(**{**kw, "has_uncovered_region": True},
                                       selection_contract=SELECTION_CONTRACT_V4)[1] == "INCONCLUSIVE"
    bad = {**kw, "cell_decisions": ["ADEQUATE_IN_DECLARED_REGION", "NOT_ADEQUATE", "INCONCLUSIVE"]}
    assert _selection_overall_decision(**bad, selection_contract=SELECTION_CONTRACT_V4)[1] == "NOT_ADEQUATE"


def test_v4_region_constant_is_the_three_open_dev_loads() -> None:
    assert V4_G5_DECLARED_OPERATING_REGION == (
        "OPEN-DEV:POISSON_RHO:rho=0.40",
        "OPEN-DEV:POISSON_RHO:rho=0.75",
        "OPEN-DEV:POISSON_RHO:rho=0.92",
    )


# ---------------------------------------------------------------- end to end (small fixture)


@pytest.fixture(scope="module")
def fitted() -> tuple[Any, Any, Any]:
    train, selection, lm = make_t8_selection_fixture()
    sel_rep = select_service_family(train, selection, families=("lognormal",), length_model=lm)
    s0_train = [{**r, "completed": True, "state_qualified": True, "arrival_mode": "SEQUENTIAL", "stage": "E1",
                 "c_adm": 1, "q_adm": 0} for r in train]
    s0_fit = fit_s0(s0_train, winning_family=sel_rep.winning_family, length_model=lm,
                    policy=S0Policy(min_rows_per_mode=1))
    return sel_rep, lm, s0_fit


def _open_dev_rows(stage: str, rho: float, cell: str) -> tuple[list[dict[str, Any]], dict[str, str], list[dict]]:
    rows: list[dict[str, Any]] = []
    anchors: dict[str, str] = {}
    bundles: list[dict[str, Any]] = []
    for seed in (47, 61, 79):
        rid = f"v4-{cell}-seed{seed}"
        row = {"attempt_index": 0, "request_id": f"{rid}-measurement-00000", "run_id": rid, "model_id": "main7b",
               "stage": stage, "cell_id": cell, "arrival_mode": "POISSON_RHO", "rho_target": rho,
               "planned_rate_rps": 1.0, "phase": "MEASUREMENT", "planned_offset_s": 0.0, "arrival_s": 0.0,
               "generation_mode": "FIXED_LENGTH", "task_class": "SYNTHETIC_RETRIEVAL", "completed": True,
               "state_qualified": True, "input_tokens": 64, "output_max_tokens": 8, "output_tokens": 8,
               "c_adm": 1, "q_adm": 0, "split": "SELECTION", "wait_s": 0.1, "service_s": 0.2, "total_s": 0.3}
        sched = [{"attempt_index": 0, "request_id": row["request_id"], "phase": "MEASUREMENT",
                  "planned_offset_s": 0.0, "input_tokens": 64, "output_max_tokens": 8,
                  "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH"}]
        anchors[rid] = canonical_schedule_rows_sha256(sched)
        rows.append(row)
        bundles.append({"run_id": rid, "model_id": "main7b", "stage": stage, "arrival_mode": "POISSON_RHO",
                        "workload_id": "MIX1", "rho_target": rho, "planned_rate_rps": 1.0,
                        "schedule_sha256": anchors[rid], "planned_schedule": sched, "records": [row],
                        "drain_evidence": dict(_DRAIN_OK)})
    return rows, anchors, bundles


def _common(fitted: tuple[Any, Any, Any], anchors: dict[str, str]) -> dict[str, Any]:
    sel_rep, lm, s0_fit = fitted
    return {"selection_report": sel_rep, "length_model": lm, "s0_fit": s0_fit,
            "queue_policy": QueuePolicy(arrival_source="FROZEN_CONCRETE_SCHEDULE", mc_replications=2, base_seed=42,
                                        final_schedule_sha256_by_run=anchors),
            "uncertainty_policy": _POL, "deadlines_s": (0.3,), "train_split_sha256": "a" * 64,
            "selection_split_sha256": "b" * 64,
            "fitted_model_sha256": compute_fitted_model_sha256(sel_rep, lm, s0_fit)}


@pytest.mark.parametrize("rho,cell", [(0.75, "RHO075"), (0.92, "RHO092")])
def test_v4_selection_report_marks_p99_not_tail_cell(fitted, rho: float, cell: str) -> None:
    rows, anchors, bundles = _open_dev_rows("OPEN-DEV", rho, cell)
    rep = evaluate_selection_adequacy(rows, selection_bundles=bundles, **_common(fitted, anchors),
                                      declared_operating_region=V4_G5_DECLARED_OPERATING_REGION,
                                      selection_contract=SELECTION_CONTRACT_V4)
    cid = f"OPEN-DEV:{cell}"
    assert rep["selection_contract"] == SELECTION_CONTRACT_V4
    assert rep["cells"][cid]["in_declared_region"] is True
    assert rep["cells"][cid]["pipeline_targets"]["p99_latency"]["status"] == "NOT_TAIL_CELL"
    assert rep["pipeline_targets"]["p99_latency"] == {"status": "NOT_TAIL_CELL", "interval": None}


def test_legacy_selection_report_unchanged_for_open_dev_tail_cell(fitted) -> None:
    rows, anchors, bundles = _open_dev_rows("OPEN-DEV", 0.75, "RHO075")
    rep = evaluate_selection_adequacy(rows, selection_bundles=bundles, **_common(fitted, anchors),
                                      declared_operating_region=("E3:POISSON_RHO:rho=0.40..0.75",))
    assert "selection_contract" not in rep
    assert rep["cells"]["OPEN-DEV:RHO075"]["pipeline_targets"]["p99_latency"]["status"] != "NOT_TAIL_CELL"


def test_v4_selection_refuses_the_code_default_region(fitted) -> None:
    rows, anchors, bundles = _open_dev_rows("OPEN-DEV", 0.75, "RHO075")
    with pytest.raises(ValueError, match="declared region"):
        evaluate_selection_adequacy(rows, selection_bundles=bundles, **_common(fitted, anchors),
                                    selection_contract=SELECTION_CONTRACT_V4)
    with pytest.raises(ValueError, match="declared region"):
        evaluate_selection_adequacy(rows, selection_bundles=bundles, **_common(fitted, anchors),
                                    declared_operating_region=("OPEN-DEV:POISSON_RHO:rho=0.40..0.75",),
                                    selection_contract=SELECTION_CONTRACT_V4)


def test_verifier_refuses_a_contract_mismatch(fitted) -> None:
    rows, anchors, bundles = _open_dev_rows("OPEN-DEV", 0.75, "RHO075")
    common = _common(fitted, anchors)
    rep = evaluate_selection_adequacy(rows, selection_bundles=bundles, **common,
                                      declared_operating_region=V4_G5_DECLARED_OPERATING_REGION,
                                      selection_contract=SELECTION_CONTRACT_V4)
    sha = hashlib.sha256(json.dumps(rep, sort_keys=True).encode()).hexdigest()
    vkw = {"actual_selection_adequacy_sha256": sha, "expected_selection_adequacy_sha256": sha,
           "selection_records": rows, "selection_report": common["selection_report"],
           "length_model": common["length_model"], "s0_fit": common["s0_fit"],
           "queue_policy": common["queue_policy"], "uncertainty_policy": _POL, "deadlines_s": (0.3,),
           "actual_train_split_sha256": "a" * 64, "actual_selection_split_sha256": "b" * 64,
           "selection_bundles": bundles}
    with pytest.raises(RuntimeError, match="selection_contract"):
        verify_selection_adequacy_report(rep, **vkw)  # a v4 report read as an earlier campaign
    legacy = {k: v for k, v in rep.items() if k != "selection_contract"}
    with pytest.raises(RuntimeError, match="selection_contract"):
        verify_selection_adequacy_report(legacy, **vkw, selection_contract=SELECTION_CONTRACT_V4)
