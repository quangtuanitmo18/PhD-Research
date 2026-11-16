"""v4 S3: the primary deadline d0 is the DEADLINE-CAL q0.90 value, selected by label (DR-5 R5.6)."""

from __future__ import annotations

import pytest

import analysis.main.service_model as sm
from paper1.nvidia_calibration import (
    DEADLINE_QUANTILE_LABELS,
    DeadlineCalibrationRun,
    _compute_deadline_grid,
    compute_deadline_quantiles_ms,
)

SHA = "ab" * 32
GRID_MS = [210.0, 480.0, 530.0, 1060.0]
LABELS = {"q0.50": 210.0, "q0.90": 480.0, "q0.95": 530.0, "2xq0.95": 1060.0}


def _policy(labels: object = LABELS, grid: list[float] | None = None) -> dict[str, object]:
    grid = GRID_MS if grid is None else grid
    source: dict[str, object] = {"model_id": "main7b", "deadline_grid_ms": grid, "scenario_freeze_sha256": SHA}
    if labels is not None:
        source["deadline_quantiles_ms"] = labels
    return sm.build_t10_evaluation_policy(
        deadlines_s=sm.deadlines_s_from_calibration_grid_ms(grid), deadline_source=source
    )


def test_d0_is_selected_by_label_and_converted_once() -> None:
    policy = _policy()
    assert sm.primary_deadline_s(policy) == 0.48
    assert policy["deadlines_s"] == [g / 1000.0 for g in GRID_MS]
    shuffled = {k: LABELS[k] for k in ("2xq0.95", "q0.95", "q0.90", "q0.50")}
    assert sm.primary_deadline_s(_policy(shuffled)) == 0.48
    assert _policy(shuffled) == policy
    assert sm.PRIMARY_DEADLINE_DEFINITION == "DEADLINE_CAL_Q0_90"


def test_d0_is_not_a_grid_position() -> None:
    # q0.50 == q0.90 collapses the grid to three values; d0 is then the first one, not the second
    grid = [480.0, 530.0, 1060.0]
    labels = {"q0.50": 480.0, "q0.90": 480.0, "q0.95": 530.0, "2xq0.95": 1060.0}
    assert sm.primary_deadline_s(_policy(labels, grid)) == 0.48


def test_label_grid_mismatch_and_bad_labels_are_refused() -> None:
    with pytest.raises(sm.ManifestIntegrityError, match="not in the deadline grid"):
        _policy({**LABELS, "q0.90": 481.0})
    with pytest.raises(sm.ManifestIntegrityError, match="exactly the labels"):
        _policy({"q0.90": 480.0})
    with pytest.raises(sm.ManifestIntegrityError, match="exactly the labels"):
        _policy({**LABELS, "q0.99": 1060.0})
    with pytest.raises(sm.ManifestIntegrityError, match="non-decreasing"):
        _policy({**LABELS, "q0.50": 530.0})


def test_policy_without_labels_keeps_its_payload_and_is_refused_for_d0() -> None:
    legacy = _policy(labels=None)
    assert set(legacy["deadline_source"]) == {"model_id", "deadline_grid_ms", "scenario_freeze_sha256"}
    with pytest.raises(sm.ManifestIntegrityError, match="never taken by grid position"):
        sm.primary_deadline_s(legacy)
    no_source = sm.build_t10_evaluation_policy(deadlines_s=[0.21, 0.48])
    with pytest.raises(sm.ManifestIntegrityError, match="never taken by grid position"):
        sm.primary_deadline_s(no_source)


def test_calibration_returns_labels_that_are_grid_members() -> None:
    run = DeadlineCalibrationRun(
        model_id="main7b", stage="DEADLINE-CAL", seed=101, attempted_requests=1100,
        completed_requests=1001, engine_total_ms=tuple(float(i) for i in range(1, 1002)),
        source_sha256=SHA,
    )
    labelled = compute_deadline_quantiles_ms(run)
    assert tuple(labelled) == DEADLINE_QUANTILE_LABELS == sm.DEADLINE_QUANTILE_LABELS
    assert labelled == {"q0.50": 501.0, "q0.90": 901.0, "q0.95": 951.0, "2xq0.95": 1902.0}
    grid = _compute_deadline_grid(run)
    assert grid == (501.0, 901.0, 951.0, 1902.0)
    assert sm.primary_deadline_s(_policy(labelled, list(grid))) == 0.901
