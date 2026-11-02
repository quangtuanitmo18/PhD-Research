"""Counterexamples for calibration timing and workload identity (no live engine)."""

import concurrent.futures
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

from paper1.nvidia_calibration import (
    CapCalWorkloadError,
    dispatch_scheduled_requests,
    run_deadline_calibration,
    select_cap_cal_prompt_pool,
)
from paper1.nvidia_commands import _LiveCapProbe, _LiveDeadlineProbe
from paper1.records import RequestStatus
from tests.test_cap_cal_construct_validity import _bundle, _dev_like_bundles


def test_dispatch_timestamp_includes_worker_start_delay(monkeypatch):
    real_executor = concurrent.futures.ThreadPoolExecutor
    monkeypatch.setattr(
        concurrent.futures, "ThreadPoolExecutor",
        lambda **kw: real_executor(**kw, initializer=lambda: time.sleep(0.05)),
    )
    out = dispatch_scheduled_requests(lambda x: x, [(1, 0.0)], time_scale=1.0, outstanding_cap=1)
    assert out.actual_send_offsets_s[0] >= 0.04
    assert out.raw_wall_offsets_s[0] >= 0.04


@pytest.mark.parametrize("metrics", [
    {}, {"frontend_e2e_wall_ms": 42.0},
    {"api_queue_ms": 1.0, "api_decode_ms": 40.0},
    {"api_queue_ms": -1.0, "api_ttft_after_schedule_ms": 5.0, "api_decode_ms": 40.0},
])
def test_deadline_calibration_rejects_missing_or_invalid_engine_timing(monkeypatch, metrics):
    class Backend:
        async def generate(self, spec):
            return SimpleNamespace(
                request_status=RequestStatus.COMPLETED, raw_metrics=metrics,
                client_send_ns=1_000_000_000, client_received_ns=2_000_000_000,
            )

    cap = _LiveCapProbe("main7b", "http://unused.invalid", runtime_cfg={
        "workload_bundles": _dev_like_bundles(), "deadline_cal_time_scale": 0.0,
        "allow_compressed_calibration_time": True,
    })
    monkeypatch.setattr(cap, "_backend", lambda **kw: Backend())
    monkeypatch.setattr("paper1.nvidia_commands._fetch_prometheus_metrics", lambda *a, **kw: {"drained": True})
    probe = _LiveDeadlineProbe(cap)
    probe.set_lambda_cap(10.0)
    evidence = probe("main7b", 101, 4)
    assert all(r["engine_total_ms"] is None for r in evidence.requests)
    assert all(r["status"] == "missing_engine_telemetry" for r in evidence.requests)
    # Invalid attempts remain recorded, but cannot form a scientific deadline grid.
    with pytest.raises(ValueError, match="engine telemetry"):
        run_deadline_calibration(
            model_id="main7b",
            runner=lambda *args: replace(evidence, requests=list(evidence.requests) * 275),
        )


@pytest.mark.parametrize("explicit", [True, False])
def test_mix1_pool_requires_all_four_marks(explicit):
    b = _bundle("train", "main7b", "NATURAL_EOS", "TRAIN", ((64, 32), (256, 128)))
    with pytest.raises(CapCalWorkloadError):
        select_cap_cal_prompt_pool({"cap_cal" if explicit else "train": b}, "main7b")


def test_calibration_rejects_skewed_pool_instead_of_calling_it_mix1():
    b = _bundle("train", "main7b", "NATURAL_EOS", "TRAIN")
    rows = list(b.prompts)
    # Inventory repetition must not turn a uniform MIX1 law into 97% short requests.
    rows.extend([rows[0]] * 200)
    cap = _LiveCapProbe("main7b", "http://unused.invalid", runtime_cfg={"workload_bundles": {"cap_cal": rows}})
    with pytest.raises(CapCalWorkloadError, match="distribution"):
        cap._request_spec("cal-0", 0)
