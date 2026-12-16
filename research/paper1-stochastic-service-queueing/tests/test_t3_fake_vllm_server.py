"""Pass 2e T3, stage 1: the fake vLLM server is good enough to stand in for the engine.

Started through the T3 wrapper exactly as the lifecycle starts vLLM; a burst larger than the 16
slots makes a real FCFS queue; the admission trace is written by the harness's own collector and
must pass the harness's own ``validate_admission_trace``; launch flags are checked and recorded.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from paper1.nvidia_runtime import _join_admission, build_request_rows_from_observations
from paper1.vllm_admission import AdmissionConfig, VllmAdmissionCollector
from tests.t3_fake_vllm import fake_env, free_port
from tests.test_vllm_metric_names import VLLM_0_25_0_PER_REQUEST_TIMING_FIELDS

CLOCK = "paper1-host-monotonic"
SIGNED_FLAGS = [
    "--dtype", "bfloat16", "--tensor-parallel-size", "1", "--pipeline-parallel-size", "1",
    "--max-model-len", "8192", "--max-num-seqs", "16", "--max-num-batched-tokens", "8192",
    "--scheduling-policy", "fcfs", "--no-async-scheduling", "--enable-chunked-prefill",
    "--no-enable-prefix-caching", "--gpu-memory-utilization", "0.90", "--kv-cache-dtype", "auto",
    "--enable-per-request-metrics",
]


def _launch(tmp_path: Path, port: int, flags: list[str], *, admission: bool = True,
            engine_timeout_s: str = "0") -> subprocess.Popen:
    record = tmp_path / "record"
    env = fake_env(record, extra={
        "PAPER1_ADMISSION_ENABLED": "1" if admission else "0",
        "PAPER1_ADMISSION_LOG_PATH": str(tmp_path / "trace.jsonl"),
        "PAPER1_CLOCK_DOMAIN_ID": CLOCK,
        "FAKE_VLLM_BASE_MS": "20", "FAKE_VLLM_PER_TOKEN_MS": "1",
        "FAKE_VLLM_ENGINE_SHUTDOWN_TIMEOUT_S": engine_timeout_s,
    })
    cmd = [env["PAPER1_UPSTREAM_PYTHON"], "-m", "vllm.entrypoints.openai.api_server",
           "--model", str(tmp_path), "--served-model-name", "main7b", "--host", "127.0.0.1",
           "--port", str(port), *flags]
    return subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _wait_healthy(port: int, proc: subprocess.Popen, timeout_s: float = 20.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise AssertionError(f"fake server exited: {proc.stderr.read().decode()[-2000:]}")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as resp:
                if resp.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.05)
    raise AssertionError("fake server never became healthy")


def _chat(port: int, rid: str, max_tokens: int) -> dict:
    body = json.dumps({"model": "main7b", "messages": [{"role": "user", "content": "x" * 400}],
                       "max_tokens": max_tokens, "stream": True, "ignore_eos": True,
                       "min_tokens": max_tokens}).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions", data=body,
                                 headers={"Content-Type": "application/json", "X-Request-Id": rid})
    send_ns = time.perf_counter_ns()
    with urllib.request.urlopen(req, timeout=30) as resp:
        frames = [json.loads(line[6:]) for line in resp.read().decode().splitlines()
                  if line.startswith("data: ") and line != "data: [DONE]"]
    return {"rid": rid, "frames": frames, "usage_chunk": frames[-1], "send_ns": send_ns,
            "recv_ns": time.perf_counter_ns()}


def test_a_burst_is_queued_fcfs_and_the_trace_passes_the_harness_validation(tmp_path: Path) -> None:
    port = free_port()
    # Sample-size record §6D.5 F4: the split fake's default 0 s engine stop leaves the collector receipt
    # IN_PROGRESS (the harness seals it, see the F4 tests below); this test reads the trace through the
    # collector's own completeness check, so the engine is given a 10 s stop (scenario E of the G3 receipt).
    proc = _launch(tmp_path, port, SIGNED_FLAGS, engine_timeout_s="10")
    try:
        _wait_healthy(port, proc)
        with ThreadPoolExecutor(max_workers=32) as pool:
            results = list(pool.map(lambda i: _chat(port, f"t3-req-{i:03d}", 24), range(48)))
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=2) as resp:
            metrics = resp.read().decode()
    finally:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=20)
    assert proc.returncode == 0, proc.stderr.read().decode()[-2000:]
    assert "vllm:kv_cache_usage_perc" in metrics and "vllm:num_requests_waiting" in metrics

    # vLLM 0.25.0 shape: last content chunk has finish_reason; final usage chunk has choices [] and
    # only the real PerRequestTimingMetrics names (signed metric-names note M3).
    for r in results:
        usage_chunk, last_content = r["usage_chunk"], r["frames"][-2]
        assert usage_chunk["choices"] == [] and last_content["choices"][0]["finish_reason"] == "length"
        assert set(usage_chunk["metrics"]) <= VLLM_0_25_0_PER_REQUEST_TIMING_FIELDS
        assert usage_chunk["id"] == f"chatcmpl-{r['rid']}"
    queued = [r for r in results if r["usage_chunk"]["metrics"]["queue_time_ms"] > 1.0]
    assert queued, "a 48-request burst on 16 slots must queue some requests"
    assert all(r["usage_chunk"]["usage"]["completion_tokens"] == 24 for r in results)

    events = VllmAdmissionCollector.read_jsonl_events(tmp_path / "trace.jsonl")
    assert {e.clock_domain_id for e in events} == {CLOCK}
    assert {e.request_id for e in events} == {None}, "as on the pod: no client mapping reaches the engine"
    assert {e.event_kind for e in events} >= {"QUEUED", "FIRST_SCHEDULED", "COMPLETED"}
    assert max(len(e.running_ids) for e in events) == 16
    # Production path: rows from the raw chunk metrics (real names), then the admission join, which
    # links by external_request_id and fills the engine ids, then validation.
    observations = [
        {
            "request_id": r["rid"], "response_id": r["usage_chunk"]["id"], "status": "COMPLETED",
            "generation_mode": "FIXED_LENGTH", "output_tokens_max": 24, "output_tokens_actual": 24,
            "finish_reason": "length", "raw_metrics": r["usage_chunk"]["metrics"],
            "client_send_ns": r["send_ns"], "completion_ns": r["recv_ns"], "client_clock_domain_id": CLOCK,
        }
        for r in results
    ]
    rows = build_request_rows_from_observations(observations, client_clock_domain_id=CLOCK)
    assert all(row.api_queue_ms is not None and row.api_decode_ms is not None for row in rows)
    _events, _joined, trace_invalid, adm_valid, adm_errors = _join_admission(
        events, list(rows), AdmissionConfig(clock_domain_id=CLOCK, max_num_seqs=16, require_bc_source_identity=False)
    )
    assert adm_valid and not trace_invalid, adm_errors

    launches = [json.loads(p.read_text()) for p in (tmp_path / "record").glob("launch-*.json")]
    assert len(launches) == 1
    assert launches[0]["env"]["PAPER1_CLOCK_DOMAIN_ID"] == CLOCK
    assert "--max-num-seqs" in launches[0]["argv"]
    assert not list((tmp_path / "record").glob("server-*.pid")), "pid file must be removed on a clean stop"
    calls = [json.loads(line) for line in (tmp_path / "record" / "wrapper-calls.jsonl").read_text().splitlines()]
    assert [c["branch"] for c in calls] == ["fake_server"]


@pytest.mark.parametrize(
    "change",
    [("--max-num-seqs", "32"), ("--enable-prefix-caching", None), ("--gpu-memory-utilization", "0.95")],
)
def test_launch_flags_that_differ_from_the_signed_contract_are_refused(tmp_path: Path, change) -> None:
    flags = list(SIGNED_FLAGS)
    flag, value = change
    if flag == "--enable-prefix-caching":
        flags[flags.index("--no-enable-prefix-caching")] = flag
    else:
        flags[flags.index(flag) + 1] = value
    proc = _launch(tmp_path, free_port(), flags, admission=False)
    proc.wait(timeout=20)
    assert proc.returncode != 0
    assert b"differ from the signed serving contract" in proc.stderr.read()


def test_wrapper_sends_other_calls_to_the_real_python(tmp_path: Path) -> None:
    record = tmp_path / "record"
    record.mkdir()
    env = fake_env(record)
    out = subprocess.run([env["PAPER1_UPSTREAM_PYTHON"], "-c", "import sys; print(sys.executable)"],
                         env=env, capture_output=True, text=True, check=True)
    assert os.path.realpath(out.stdout.strip()) == os.path.realpath(env["FAKE_VLLM_REAL_PYTHON"])
    call = json.loads((record / "wrapper-calls.jsonl").read_text().splitlines()[0])
    assert call["branch"] == "real_python" and call["arg1"] == "-c"


def test_a_mid_stream_stall_is_recorded_as_timed_out(tmp_path: Path) -> None:
    """Signed D2 report: an inactivity timeout firing mid-stream must be TIMED_OUT, not 'missing usage'.

    The fake server sends the first chunk, then stops for 4 s; the real stream backend runs with a
    test-only 1 s inactivity limit (production uses [limits] request_timeout_s = 300 for both layers).
    """
    import asyncio

    from paper1.backends.openai_stream import OpenAIStreamingBackend
    from paper1.records import RequestStatus as Status
    from paper1.workload import GenerationMode, RequestSpec

    port = free_port()
    record = tmp_path / "record"
    env = fake_env(record, extra={"FAKE_VLLM_STALL_MID_STREAM_MATCH": "stall-me", "FAKE_VLLM_STALL_MID_STREAM_S": "4",
                                  "PAPER1_ADMISSION_ENABLED": "0"})
    cmd = [env["PAPER1_UPSTREAM_PYTHON"], "-m", "vllm.entrypoints.openai.api_server", "--model", str(tmp_path),
           "--served-model-name", "main7b", "--host", "127.0.0.1", "--port", str(port), *SIGNED_FLAGS]
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        _wait_healthy(port, proc)
        backend = OpenAIStreamingBackend.from_generation_contract(
            base_url=f"http://127.0.0.1:{port}/v1", model="main7b", contract={}, use_http_sse=True, timeout_s=1.0,
        )
        spec = RequestSpec(request_id="d2-stall-me-0", prompt="x" * 200, expected_input_tokens=50,
                           output_tokens_max=8, generation_mode=GenerationMode.FIXED_LENGTH, temperature=0.0,
                           deadline_ms=30_000.0)
        result = asyncio.run(backend.generate(spec))
        ok_spec = RequestSpec(request_id="d2-normal-0", prompt="x" * 200, expected_input_tokens=50,
                              output_tokens_max=8, generation_mode=GenerationMode.FIXED_LENGTH, temperature=0.0,
                           deadline_ms=30_000.0)
        ok = asyncio.run(backend.generate(ok_spec))
    finally:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=20)
    assert result.request_status is Status.TIMED_OUT, (result.request_status, result.error_type)
    assert result.error_type in {"TimeoutError", "APITimeoutError"}, result.error_type
    assert ok.request_status is Status.COMPLETED and ok.output_tokens_actual == 8


# ---- sample-size record 2026-12-04 §6D.5 F4: the fake is split into API server + engine process ----

def _run_split_session(tmp_path: Path, extra_env: dict[str, str] | None = None):
    """Launch the fake as the lifecycle does (own session), send 20 requests, stop it with the real
    lifecycle stop path; returns (trace, manager, server_pid, record_dir)."""
    from paper1 import nvidia_runtime as rt

    port = free_port()
    record = tmp_path / "record"
    campaign = tmp_path / "campaign"
    trace = campaign / "logs" / "admission" / "admission-main7b-c.jsonl"
    trace.parent.mkdir(parents=True)
    env = fake_env(record, extra={
        "PAPER1_ADMISSION_ENABLED": "1", "PAPER1_ADMISSION_LOG_PATH": str(trace),
        "PAPER1_CLOCK_DOMAIN_ID": CLOCK, "FAKE_VLLM_BASE_MS": "5", "FAKE_VLLM_PER_TOKEN_MS": "0.2",
        **(extra_env or {}),
    })
    cmd = [env["PAPER1_UPSTREAM_PYTHON"], "-m", "vllm.entrypoints.openai.api_server", "--model", str(tmp_path),
           "--served-model-name", "main7b", "--host", "127.0.0.1", "--port", str(port), *SIGNED_FLAGS]
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)
    try:
        _wait_healthy(port, proc)
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda i: _chat(port, f"f4-req-{i:03d}", 8), range(20)))
        mgr = rt.SingleGpuServerLifecycleManager(
            campaign, {"term_timeout_s": 20.0, "kill_timeout_s": 5.0, "port_release_timeout_s": 5.0}, port=port,
        )
        mgr.active_proc = proc
        mgr.active_pid = proc.pid
        mgr.active_pgid = rt.get_process_pgid(proc.pid) or proc.pid
        mgr.active_start_identity = rt.get_process_start_identity(proc.pid)
        mgr.running_processes = ["main7b-C"]
        mgr.port_bound = True
        mgr.active_admission_log_path = str(trace)
        mgr._terminate_owned_process_and_release_port("main7b-C", stop_mode="drain")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    return trace, mgr, proc.pid, record


def test_split_fake_reproduces_the_unsealed_receipt_and_the_harness_seals_it_6d5_f4(tmp_path: Path) -> None:
    import hashlib

    from paper1.vllm_admission import (
        collector_confirm_marker_path,
        collector_receipt_path,
        load_admission_seal,
    )

    trace, mgr, _pid, _record = _run_split_session(tmp_path)
    receipt = json.loads(collector_receipt_path(trace).read_text())
    assert receipt["flush_status"] == "IN_PROGRESS"
    assert receipt["trace_sha256"] is None
    assert collector_confirm_marker_path(trace).stat().st_size == 0
    seal = load_admission_seal(trace)
    assert seal is not None and seal["status"] == "SEALED"
    assert seal["requests"] == 20
    assert seal["trace_sha256"] == hashlib.sha256(trace.read_bytes()).hexdigest()
    assert mgr.admission_seal_errors == []


def test_split_fake_with_a_10_s_engine_timeout_closes_the_collector(tmp_path: Path) -> None:
    import hashlib

    from paper1.vllm_admission import collector_receipt_path

    trace, _mgr, _pid, _record = _run_split_session(tmp_path, {"FAKE_VLLM_ENGINE_SHUTDOWN_TIMEOUT_S": "10"})
    receipt = json.loads(collector_receipt_path(trace).read_text())
    assert receipt["flush_status"] == "COMPLETE"
    assert receipt["trace_sha256"] == hashlib.sha256(trace.read_bytes()).hexdigest()


def test_the_engine_runs_in_its_own_process(tmp_path: Path) -> None:
    _trace, _mgr, server_pid, record = _run_split_session(tmp_path)
    engines = [json.loads(p.read_text()) for p in record.glob("engine-*.json")]
    assert len(engines) == 1
    assert engines[0]["pid"] != server_pid
    assert engines[0]["server_pid"] == server_pid


def test_fake_server_cleans_up_when_its_log_pipe_has_no_reader(tmp_path: Path) -> None:
    """S9 container attempt 2 (2026-12-16; docs/evidence/t9-v4-s9-stale-pid-repro-2026-12-16/): the lifecycle
    pipes the server's stdout/stderr to the collect process; after the chain's D-1 SIGKILL of collect the pipe
    has no reader, and stop-owned's SIGTERM must still let the fake server remove its pid file."""
    port = free_port()
    record = tmp_path / "record"
    env = fake_env(record, extra={"PAPER1_ADMISSION_ENABLED": "0"})
    cmd = [env["PAPER1_UPSTREAM_PYTHON"], "-m", "vllm.entrypoints.openai.api_server", "--model", str(tmp_path),
           "--served-model-name", "main7b", "--host", "127.0.0.1", "--port", str(port), *SIGNED_FLAGS]
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as resp:
                    if resp.status == 200:
                        break
            except OSError:
                time.sleep(0.05)
        else:
            raise AssertionError("fake server never became healthy")
        proc.stdout.close()  # the reader is gone, as after the SIGKILL of collect
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=20)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    events = [json.loads(line)["event"] for line in (record / "server-events.jsonl").read_text().splitlines()]
    assert "finally_end" in events, events
    assert not list(record.glob("server-*.pid"))
