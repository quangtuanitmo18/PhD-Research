"""Spec v4 S6 step 3: GAMMA_RENEWAL arrivals (signed DR-4 R4.9b; S6 decision Q4)."""

from __future__ import annotations

import itertools
import math
import random
from pathlib import Path

import pytest

from paper1.nvidia_campaign import adapter_kind_for_run, plan_cell_warmup
from paper1.nvidia_contract import ArrivalMode, expand_runs, load_campaign
from paper1.nvidia_workload import (
    _OPEN_MODES,
    UNIT_EXPONENTIAL_STREAM,
    UNIT_GAMMA_STREAM,
    _concrete_schedule_row,
    _seed,
    unit_increments,
)

CONFIGS = Path(__file__).resolve().parents[1] / "configs"
N = 100_000


def _take(n: int, *args: object) -> list[float]:
    return list(itertools.islice(unit_increments(*args), n))  # type: ignore[arg-type]


def _mean_scv(values: list[float]) -> tuple[float, float]:
    mean = math.fsum(values) / len(values)
    var = math.fsum((v - mean) ** 2 for v in values) / (len(values) - 1)
    return mean, var / mean**2


@pytest.fixture(scope="module")
def runs():
    plan = expand_runs(load_campaign(CONFIGS / "nvidia-campaign-v4-final.toml"))
    return {(r.stage, r.cell_id, r.replicate_seed): r for r in plan}


def test_gamma_increments_have_mean_one_over_lambda_and_scv_one_over_alpha(runs) -> None:
    e6 = runs[("E6", "BURST075", 11)]
    draws = _take(N, e6.run_id, "MEASUREMENT", e6.arrival_mode, e6.interarrival_shape)
    mean, scv = _mean_scv(draws)
    assert mean == pytest.approx(1.0, rel=0.01)
    assert scv == pytest.approx(1.0 / 0.5, rel=0.03)
    lam = 0.75 * 7.3  # rho_nom * lambda_cap, any positive capacity
    gaps = [d / lam for d in draws]
    assert math.fsum(gaps) / N == pytest.approx(1.0 / lam, rel=0.01)
    assert _mean_scv(gaps)[1] == pytest.approx(2.0, rel=0.03)  # SCV does not depend on lambda
    row = _concrete_schedule_row({"phase": "MEASUREMENT", "run_id": e6.run_id, "attempt_index": 0,
                                  "request_id": "x", "split": "FINAL"}, e6, 3.0, 7.3)
    assert row["scheduled_offset_s"] == pytest.approx(3.0 / lam)


def test_shape_one_is_the_exponential_law() -> None:
    draws = sorted(_take(N, "ks-run", "MEASUREMENT", ArrivalMode.GAMMA_RENEWAL, 1.0))
    d_stat = max(
        max((i + 1) / N - (1.0 - math.exp(-x)), (1.0 - math.exp(-x)) - i / N) for i, x in enumerate(draws)
    )
    assert d_stat < 1.358 / math.sqrt(N)  # Kolmogorov-Smirnov critical value at the 5 % level
    mean, scv = _mean_scv(draws)
    assert mean == pytest.approx(1.0, rel=0.01) and scv == pytest.approx(1.0, rel=0.03)


def test_poisson_streams_are_the_pre_1_3_0_draws(runs) -> None:
    e3 = runs[("E3", "RHO075", 11)]
    for phase in ("MEASUREMENT", "WARMUP"):
        rng = random.Random(_seed(e3.run_id, phase, "unit-exponential"))
        assert _take(500, e3.run_id, phase, e3.arrival_mode, None) == [rng.expovariate(1.0) for _ in range(500)]
    assert (UNIT_EXPONENTIAL_STREAM, UNIT_GAMMA_STREAM) == ("unit-exponential", "unit-gamma")


def test_gamma_stream_is_separate_seeded_and_measurement_only(runs) -> None:
    e6 = runs[("E6", "BURST075", 11)]
    e3 = runs[("E3", "RHO075", 11)]
    args = (e6.run_id, "MEASUREMENT", e6.arrival_mode, e6.interarrival_shape)
    first = _take(200, *args)
    assert first == _take(200, *args)  # deterministic
    rng = random.Random(_seed(e6.run_id, "MEASUREMENT", "unit-gamma"))
    assert first == [rng.gammavariate(0.5, 2.0) for _ in range(200)]
    assert first != _take(200, e3.run_id, "MEASUREMENT", e3.arrival_mode, None)
    other_seed = runs[("E6", "BURST075", 29)]
    assert first != _take(200, other_seed.run_id, "MEASUREMENT", other_seed.arrival_mode, 0.5)
    # the warm-up of a gamma run is Poisson, from the exponential stream of that run
    rng = random.Random(_seed(e6.run_id, "WARMUP", "unit-exponential"))
    assert _take(200, e6.run_id, "WARMUP", e6.arrival_mode, e6.interarrival_shape) == [
        rng.expovariate(1.0) for _ in range(200)
    ]
    for bad in (None, 0.0, -1.0):
        with pytest.raises(ValueError, match="positive interarrival_shape"):
            _take(1, e6.run_id, "MEASUREMENT", ArrivalMode.GAMMA_RENEWAL, bad)


def test_gamma_run_is_an_open_loop_run_everywhere_the_mode_is_switched_on(runs) -> None:
    e6 = runs[("E6", "BURST075", 47)]
    e3 = runs[("E3", "RHO075", 47)]
    assert ArrivalMode.GAMMA_RENEWAL in _OPEN_MODES
    assert adapter_kind_for_run(e6) == adapter_kind_for_run(e3) == "open_loop_precomputed"
    warm6, warm3 = plan_cell_warmup(e6, lambda_cap=8.0), plan_cell_warmup(e3, lambda_cap=8.0)
    for key in ("warmup_mode", "warmup_load", "warmup_rate_rps", "arrival_rate_rps",
                "drain_before_measurement", "reset_e4_phase_zero", "window_label"):
        assert warm6[key] == warm3[key]
    assert warm6["warmup_mode"] == "steady_poisson" and warm6["warmup_rate_rps"] == 6.0
    assert warm6["drain_before_measurement"] is True
    base = {"phase": "MEASUREMENT", "attempt_index": 0, "request_id": "x", "split": "FINAL"}
    row6 = _concrete_schedule_row({**base, "run_id": e6.run_id}, e6, 12.0, 8.0)
    row3 = _concrete_schedule_row({**base, "run_id": e3.run_id}, e3, 12.0, 8.0)
    assert row6["scheduled_offset_s"] == row3["scheduled_offset_s"] == 2.0
