"""Warm-up failure reason codes (signed run-limits record L3, 2026-11-25).

Every warm-up failure used to be labelled WARMUP_CONVERGENCE_FAILED although no convergence test exists
(signed W-e rule). Each cause now has its own code: timeout, failed request, attempt ceiling.
"""

from __future__ import annotations

import asyncio
import time

import pytest

from paper1.backends.base import BackendResult
from paper1.nvidia_campaign import plan_cell_warmup
from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_runtime import (
    LOCAL_RUN_FAILURE_REASONS,
    WARMUP_REASON_ATTEMPT_CEILING,
    WARMUP_REASON_REQUEST_FAILED,
    WARMUP_REASON_TIMEOUT,
    NvidiaRuntime,
    WarmupConvergenceError,
    WarmupTimeoutError,
)
from paper1.records import MetricQualification, RequestStatus
from paper1.workload import RequestSpec
from tests.test_warmup_clock_contract import (  # noqa: F401  (imports the fixture)
    CAMPAIGN_PATH,
    _make_runtime_context,
    _make_workload_bundle,
    _we_runtime,
    frozen_schedule_bundle,
)


def _result(spec: RequestSpec, clock_s: float, *, dur_s: float, status: RequestStatus,
            error_type: str | None = None) -> BackendResult:
    s_ns = int(clock_s * 1_000_000_000)
    recv_ns = s_ns + int(dur_s * 1e9)
    ok = status is RequestStatus.COMPLETED
    return BackendResult(
        request_id=spec.request_id, content="tok" if ok else "",
        input_tokens=spec.expected_input_tokens if ok else None,
        output_tokens_actual=64 if ok else None,
        raw_metrics={"queue_time": 0.0, "prefill_time": 0.1, "decode_time": dur_s - 0.1, "waiting": 0.0},
        client_send_ns=s_ns, client_first_token_ns=s_ns + 100_000_000, client_received_ns=recv_ns,
        finish_reason="length" if ok else None, request_status=status,
        metric_qualification=MetricQualification.UNQUALIFIED_SERVER, censored=False, error_type=error_type,
    )


def test_the_constants_and_the_local_failure_set() -> None:
    assert (WARMUP_REASON_TIMEOUT, WARMUP_REASON_REQUEST_FAILED, WARMUP_REASON_ATTEMPT_CEILING) == (
        "WARMUP_TIMEOUT", "WARMUP_REQUEST_FAILED", "WARMUP_ATTEMPT_CEILING")
    assert LOCAL_RUN_FAILURE_REASONS == {
        "WARMUP_TIMEOUT", "WARMUP_REQUEST_FAILED", "WARMUP_ATTEMPT_CEILING",
        "WARMUP_ENGINE_NOT_WARM", "WARMUP_ENGINE_WARMTH_UNMEASURABLE", "DRAIN_FAILED_BEFORE_MEASUREMENT"}
    assert WarmupTimeoutError.reason_code == "WARMUP_TIMEOUT"


def test_warmup_timeout_reason_is_warmup_timeout(tmp_path, frozen_schedule_bundle) -> None:  # noqa: F811  # noqa: F811
    """Sequential warm-up, a 6.4 s request, timeout 600 s, warmup_min 100: the 600 s ceiling is reached."""

    def factory(clock):
        class _Slow:
            async def generate(self, spec: RequestSpec) -> BackendResult:
                start = clock()
                clock.advance(6.4)  # the fake clock only moves when told: the request takes 6.4 s
                return _result(spec, start, dur_s=6.4, status=RequestStatus.COMPLETED)
        return _Slow()

    rt, run, wp = _we_runtime(tmp_path, frozen_schedule_bundle, "timeout", factory)
    wp = {**wp, "warmup_min": 100, "warmup_timeout_s": 600.0}
    with pytest.raises(WarmupTimeoutError) as exc:
        rt.run_warmup(run.run_id, wp)
    assert exc.value.reason_code == "WARMUP_TIMEOUT"


def test_failed_warmup_request_reason_is_request_failed(tmp_path, frozen_schedule_bundle) -> None:  # noqa: F811
    """The engine answers HTTP 404 (wrong model name)."""

    def factory(clock):
        class _NotFound:
            async def generate(self, spec: RequestSpec) -> BackendResult:
                return _result(spec, clock(), dur_s=0.01, status=RequestStatus.HTTP_ERROR, error_type="HTTP_404")
        return _NotFound()

    rt, run, wp = _we_runtime(tmp_path, frozen_schedule_bundle, "http404", factory)
    with pytest.raises(WarmupConvergenceError) as exc:
        rt.run_warmup(run.run_id, wp)
    assert not isinstance(exc.value, WarmupTimeoutError)
    assert exc.value.reason_code == "WARMUP_REQUEST_FAILED"


def test_generator_cap_reason_is_attempt_ceiling(tmp_path) -> None:
    """Real clock, one outstanding request allowed, requests slower than the arrival gap."""
    cid = "p1-nv-reason-cap"
    release_path, main_manifest, approvals, auth = _make_runtime_context(tmp_path, cid)
    run = next(r for r in expand_runs(load_campaign(CAMPAIGN_PATH)) if r.stage == "E3" and r.model_id == "main7b")
    bundle = _make_workload_bundle(run.run_id, run.cell_id)

    class _Slow:
        async def generate(self, spec: RequestSpec) -> BackendResult:
            await asyncio.sleep(0.4)
            return _result(spec, time.monotonic(), dur_s=0.4, status=RequestStatus.COMPLETED)

    rt = NvidiaRuntime(
        campaign_id=cid, root_dir=tmp_path / "root", release_manifest=release_path,
        verified_manifest=main_manifest, verified_approvals=approvals, authorization=auth,
        clock=time.monotonic, stream_backend=_Slow(), max_outstanding_requests=1,
        workload_bundles={run.run_id: bundle, run.cell_id: bundle},
    )
    wp = {**plan_cell_warmup(run, lambda_cap=50.0), "warmup_rate_rps": 20.0, "arrival_rate_rps": 20.0,
          "warmup_timeout_s": 20.0, "synthetic_timer_fixture": True,
          "arrival_offsets_s": [idx * 0.05 for idx in range(220)]}
    with pytest.raises(WarmupConvergenceError) as exc:
        rt.run_warmup(run.run_id, wp)
    assert exc.value.reason_code == "WARMUP_ATTEMPT_CEILING"
