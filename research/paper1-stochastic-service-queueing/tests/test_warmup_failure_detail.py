"""WARMUP_CONVERGENCE_FAILED records its numbers (T9 rerun 2026-11-23, W1; Category A).

In T9 every reduced-pilot run failed warm-up and the failure artifact said only the reason.
"""

from __future__ import annotations

from paper1.nvidia_campaign import WARMUP_CONVERGENCE_THRESHOLDS, warmup_failure_detail
from paper1.nvidia_runtime import WarmupConvergenceError


def _window(med_ms: float, rps: float, q: float) -> dict:
    return {"median_service_ms": med_ms, "rps": rps, "mean_queue_depth": q, "window_span_s": 49 / rps,
            "latencies_ms": [1.0] * 50}


def test_the_detail_has_error_thresholds_plan_counts_windows_and_drifts() -> None:
    result = {"warmup_completed": 200, "warmup_attempted": 205, "converged": False, "unsent_reason": None,
              "dispatch_observations": [{"x": 1}] * 205,
              "windows": [_window(500, 5.0, 1.0), _window(510, 4.0, 1.5), _window(505, 5.2, 1.0), _window(500, 4.1, 0.5)]}
    plan = {"warmup_min": 100, "warmup_max": 200, "warmup_load": "configured", "schedule": [1, 2, 3]}
    d = warmup_failure_detail(WarmupConvergenceError("did not converge"), result, plan)
    assert d["error"] == "WarmupConvergenceError: did not converge"
    assert d["thresholds"] == WARMUP_CONVERGENCE_THRESHOLDS
    assert d["plan"] == {"warmup_min": 100, "warmup_max": 200, "warmup_load": "configured"}  # no lists
    assert d["counts"]["warmup_completed"] == 200 and d["counts"]["warmup_attempted"] == 205
    assert len(d["windows"]) == 4 and "latencies_ms" not in d["windows"][0]
    last = d["consecutive_window_drift"][-1]
    assert last == {"latency": round(5 / 505, 6), "rps": round(1.1 / 5.2, 6), "queue_depth": 0.5}
    assert "dispatch_observations" not in d


def test_without_a_result_the_detail_still_has_the_error_and_thresholds() -> None:
    d = warmup_failure_detail(WarmupConvergenceError("x"), None, None)
    assert d["result"] is None and d["error"].endswith("x") and "thresholds" in d
