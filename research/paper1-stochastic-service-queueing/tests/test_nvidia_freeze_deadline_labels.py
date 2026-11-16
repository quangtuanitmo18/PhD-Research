"""Spec v4 S6 step 5a: the scenario freeze of a campaign v4 carries the labelled DEADLINE-CAL
quantiles (DR-5 R5.6); the freeze payload of earlier campaigns is unchanged."""

from __future__ import annotations

from dataclasses import replace

import pytest

import analysis.main.service_model as sm
from paper1.nvidia_calibration import (
    DeadlineCalibrationRun,
    ProbeObservation,
    SkeletonSchedule,
    capacity_search,
    compute_deadline_quantiles_ms,
    freeze_rates_and_deadlines,
    scenario_freeze_from_dict,
    scenario_freeze_to_dict,
)
from paper1.nvidia_evidence import scenario_freeze_payload, verify_scenario_freeze
from tests.test_nvidia_calibration import calibration_config, make_probe_obs


class _Probe:
    def __init__(self, r0: float) -> None:
        self._r0 = r0

    def measure_closed_loop_r0(self) -> float:
        return self._r0

    def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
        if rate_rps <= self._r0 * 1.25:
            return make_probe_obs(rate_rps)
        return make_probe_obs(rate_rps, completed=900, attempted=1200)


def _inputs() -> dict:
    caps = {"main7b": capacity_search(_Probe(8.0), calibration_config(model_id="main7b")),
            "external3b": capacity_search(_Probe(16.0), calibration_config(model_id="external3b"))}
    cals = {
        "main7b": DeadlineCalibrationRun("main7b", "DEADLINE-CAL", 101, 1100, 1050,
                                         tuple(float(100 + (i % 900)) for i in range(1050)), "1" * 64),
        "external3b": DeadlineCalibrationRun("external3b", "DEADLINE-CAL", 101, 1100, 1040,
                                             tuple(float(50 + (i % 450)) for i in range(1040)), "2" * 64),
    }
    skeletons = (
        SkeletonSchedule("E3-rho040-s11", "main7b", "E3", 0.40, (0.5, 1.5, 3.0), "a" * 64),
        SkeletonSchedule("E5-rho085-s11", "external3b", "E5", 0.85, (0.4, 1.2, 2.0), "b" * 64),
    )
    return {"capacities": caps, "deadline_calibrations": cals, "skeletons": skeletons,
            "operator_cost_approved": True}


def test_earlier_campaign_freeze_payload_and_digest_are_unchanged() -> None:
    plain = freeze_rates_and_deadlines(**_inputs())
    assert plain.deadline_quantiles_ms is None
    payload = scenario_freeze_payload(plain)
    assert "deadline_quantiles_ms" not in payload
    labelled = freeze_rates_and_deadlines(**_inputs(), include_deadline_quantiles=True)
    # everything except the new key is identical, so a pre-1.3.0 freeze keeps its digest
    with_labels = scenario_freeze_payload(labelled)
    assert {k: v for k, v in with_labels.items() if k != "deadline_quantiles_ms"} == payload
    assert labelled.freeze_sha256 != plain.freeze_sha256
    # round trip (an absent raw-file inventory comes back as {}; compare what is hashed)
    back = scenario_freeze_from_dict(scenario_freeze_to_dict(plain))
    assert scenario_freeze_payload(back) == payload and back.freeze_sha256 == plain.freeze_sha256
    assert back.deadline_quantiles_ms is None


def test_v4_freeze_carries_labels_and_d0_is_read_from_them() -> None:
    inputs = _inputs()
    freeze = freeze_rates_and_deadlines(**inputs, include_deadline_quantiles=True)
    verify_scenario_freeze(freeze)
    for model in ("main7b", "external3b"):
        labels = freeze.deadline_quantiles_ms[model]
        assert labels == compute_deadline_quantiles_ms(inputs["deadline_calibrations"][model])
        assert set(labels.values()) <= set(freeze.deadline_grids[model])
    stored = scenario_freeze_to_dict(freeze)
    back = scenario_freeze_from_dict(stored)
    assert back.deadline_quantiles_ms == freeze.deadline_quantiles_ms
    assert scenario_freeze_payload(back) == scenario_freeze_payload(freeze)
    assert back.freeze_sha256 == freeze.freeze_sha256
    grid = stored["deadline_grids_ms"]["main7b"]
    policy = sm.build_t10_evaluation_policy(
        deadlines_s=sm.deadlines_s_from_calibration_grid_ms(grid),
        deadline_source={"model_id": "main7b", "deadline_grid_ms": grid,
                         "scenario_freeze_sha256": freeze.freeze_sha256,
                         "deadline_quantiles_ms": stored["deadline_quantiles_ms"]["main7b"]},
    )
    assert sm.primary_deadline_s(policy) == stored["deadline_quantiles_ms"]["main7b"]["q0.90"] / 1000.0


def test_tampered_labels_are_refused() -> None:
    freeze = freeze_rates_and_deadlines(**_inputs(), include_deadline_quantiles=True)
    moved = {**freeze.deadline_quantiles_ms, "main7b": {**freeze.deadline_quantiles_ms["main7b"], "q0.90": 1.0}}
    with pytest.raises(ValueError, match="outside the deadline grid"):
        verify_scenario_freeze(replace(freeze, deadline_quantiles_ms=moved))
    swapped = {**freeze.deadline_quantiles_ms,
               "main7b": {**freeze.deadline_quantiles_ms["main7b"],
                          "q0.90": freeze.deadline_quantiles_ms["main7b"]["q0.95"]}}
    with pytest.raises(ValueError, match="digest mismatch"):
        verify_scenario_freeze(replace(freeze, deadline_quantiles_ms=swapped))
    stored = scenario_freeze_to_dict(freeze)
    stored.pop("deadline_quantiles_ms")
    with pytest.raises(ValueError, match="digest mismatch"):
        scenario_freeze_from_dict(stored)
