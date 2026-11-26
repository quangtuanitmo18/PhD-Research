"""Signed W-1 amendment (2026-11-23) to the W-e warm-up rule: measurability per window.

T9 on image 2g: a warm 3B engine (median per-token time 10.127 ms vs 10.104 ms) was refused as
WARMUP_ENGINE_WARMTH_UNMEASURABLE because one of its 100 warm-up requests had no per-token time and
the implementation required 100 in total. The amendment: the first and the last 50 dispatched warm-up
requests each need at least 10 per-token times; each median is over the present ones; the counts are
recorded per run (amendment 2a). Real run_warmup on the frozen Poisson WARMUP schedule throughout.
"""

from __future__ import annotations

import random

import pytest

from paper1.backends.base import BackendResult
from paper1.nvidia_campaign import warmup_failure_detail
from paper1.nvidia_runtime import WarmupConvergenceError, verify_warmup_result
from paper1.records import MetricQualification, RequestStatus
from tests.test_warmup_clock_contract import (  # noqa: F401 (fixture)
    _we_runtime,
    frozen_schedule_bundle,
)


def _backend(clock, *, single_token: set[int], cold_until: int = 0, cold_factor: float = 1.0):
    """The W-e test engine (10 ms per token +-20 %), with N = 1 output token (no per-token time) at the
    given dispatch indices."""
    rng = random.Random(11)
    count = {"n": 0}

    class _Backend:
        async def generate(self, spec):
            idx = count["n"]
            count["n"] += 1
            n_out = 1 if idx in single_token else rng.choice((32, 96, 128, 256, 400))
            tpt_ms = 10.0 * rng.uniform(0.8, 1.2) * (cold_factor if idx < cold_until else 1.0)
            ttft_ms = 20.0 + rng.uniform(0.0, 200.0)
            s_ns = int(clock() * 1_000_000_000)
            first_ns = s_ns + int(ttft_ms * 1e6)
            recv_ns = first_ns + int(tpt_ms * max(0, n_out - 1) * 1e6)
            return BackendResult(
                request_id=spec.request_id, content="tok", input_tokens=spec.expected_input_tokens,
                output_tokens_actual=n_out,
                raw_metrics={"queue_time": 0.0, "prefill_time": ttft_ms / 1000.0,
                             "decode_time": tpt_ms * max(0, n_out - 1) / 1000.0, "waiting": 0.0},
                client_send_ns=s_ns, client_first_token_ns=first_ns, client_received_ns=recv_ns,
                finish_reason="stop" if n_out == 1 else "length", request_status=RequestStatus.COMPLETED,
                metric_qualification=MetricQualification.UNQUALIFIED_SERVER, censored=False, error_type=None,
            )

    return _Backend()


def _pilot_size(wp: dict) -> dict:
    """The pilot's warm-up size (warmup_min 100), where T9 failed."""
    return {**wp, "warmup_min": 100}


def test_the_t9_case_one_missing_of_100_on_a_warm_engine_passes(tmp_path, frozen_schedule_bundle) -> None:  # noqa: F811
    """Changed by the signed W-1 amendment: 99 of 100 per-token times was UNMEASURABLE (T9 on 2g)."""
    rt, run, wp = _we_runtime(tmp_path, frozen_schedule_bundle, "t9case", lambda c: _backend(c, single_token={73}))
    wp = _pilot_size(wp)
    res = rt.run_warmup(run.run_id, wp)
    assert res["warmup_completed"] == 100
    verified = verify_warmup_result(res, wp)
    assert verified["engine_warmth_gate"] == "PASSED"
    counts = verified["engine_warmth_window_counts"]
    assert counts["completed_requests"] == 100 and counts["per_token_times"] == 99
    assert counts["missing_share"] == pytest.approx(0.01)
    assert counts["first_window"]["per_token_times"] + counts["last_window"]["per_token_times"] == 99
    assert verified["warmup_rule"].startswith("W-e") and "W-1" in verified["warmup_rule"]


def test_one_missing_in_each_window_is_measured(tmp_path, frozen_schedule_bundle) -> None:  # noqa: F811
    rt, run, wp = _we_runtime(tmp_path, frozen_schedule_bundle, "each", lambda c: _backend(c, single_token={2, 97}))
    wp = _pilot_size(wp)
    verified = verify_warmup_result(rt.run_warmup(run.run_id, wp), wp)
    counts = verified["engine_warmth_window_counts"]
    assert (counts["first_window"], counts["last_window"]) == (
        {"requests": 50, "per_token_times": 49}, {"requests": 50, "per_token_times": 49})
    assert verified["engine_warmth_gate"] == "PASSED" and verified["engine_warmth_ratio"] == pytest.approx(1.0, abs=0.2)


def test_nine_in_a_window_is_unmeasurable_and_the_counts_are_recorded(tmp_path, frozen_schedule_bundle) -> None:  # noqa: F811
    """41 of the first 50 dispatched have N = 1: 9 per-token times, below the minimum of 10."""
    rt, run, wp = _we_runtime(tmp_path, frozen_schedule_bundle, "nine",
                              lambda c: _backend(c, single_token=set(range(41))))
    wp = _pilot_size(wp)
    with pytest.raises(WarmupConvergenceError, match=r"WARMTH_UNMEASURABLE.*at least 10.*got 9 and 50") as info:
        rt.run_warmup(run.run_id, wp)
    assert info.value.reason_code == "WARMUP_ENGINE_WARMTH_UNMEASURABLE"
    counts = info.value.window_counts
    assert counts["first_window"]["per_token_times"] == 9 and counts["last_window"]["per_token_times"] == 50
    detail = warmup_failure_detail(info.value, rt.last_warmup_result, wp)
    assert detail["engine_warmth_window_counts"] == counts  # amendment 2a: in the failure artifact


def test_ten_in_a_window_is_enough(tmp_path, frozen_schedule_bundle) -> None:  # noqa: F811
    rt, run, wp = _we_runtime(tmp_path, frozen_schedule_bundle, "ten",
                              lambda c: _backend(c, single_token=set(range(40))))
    wp = _pilot_size(wp)
    verified = verify_warmup_result(rt.run_warmup(run.run_id, wp), wp)
    assert verified["engine_warmth_window_counts"]["first_window"]["per_token_times"] == 10
    assert verified["engine_warmth_gate"] == "PASSED"


def test_a_cold_engine_with_missing_values_is_still_refused(tmp_path, frozen_schedule_bundle) -> None:  # noqa: F811
    rt, run, wp = _we_runtime(tmp_path, frozen_schedule_bundle, "cold",
                              lambda c: _backend(c, single_token={5, 11, 80}, cold_until=60, cold_factor=3.0))
    wp = _pilot_size(wp)
    with pytest.raises(WarmupConvergenceError, match="WARMUP_ENGINE_NOT_WARM") as info:
        rt.run_warmup(run.run_id, wp)
    assert info.value.window_counts["first_window"]["per_token_times"] == 48
