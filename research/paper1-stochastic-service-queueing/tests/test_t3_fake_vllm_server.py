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

from paper1.vllm_admission import (
    AdmissionConfig,
    GenerationMode,
    RequestRow,
    RequestStatus,
    VllmAdmissionCollector,
    validate_admission_trace,
)
from tests.t3_fake_vllm import fake_env, free_port

CLOCK = "paper1-host-monotonic"
SIGNED_FLAGS = [
    "--dtype", "bfloat16", "--tensor-parallel-size", "1", "--pipeline-parallel-size", "1",
    "--max-model-len", "8192", "--max-num-seqs", "16", "--max-num-batched-tokens", "8192",
    "--scheduling-policy", "fcfs", "--no-async-scheduling", "--enable-chunked-prefill",
    "--no-enable-prefix-caching", "--gpu-memory-utilization", "0.90", "--kv-cache-dtype", "auto",
    "--enable-per-request-metrics",
]


def _launch(tmp_path: Path, port: int, flags: list[str], *, admission: bool = True) -> subprocess.Popen:
    record = tmp_path / "record"
    env = fake_env(record, extra={
        "PAPER1_ADMISSION_ENABLED": "1" if admission else "0",
        "PAPER1_ADMISSION_LOG_PATH": str(tmp_path / "trace.jsonl"),
        "PAPER1_CLOCK_DOMAIN_ID": CLOCK,
        "FAKE_VLLM_BASE_MS": "20", "FAKE_VLLM_PER_TOKEN_MS": "1",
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
    send_ns = time.monotonic_ns()
    with urllib.request.urlopen(req, timeout=30) as resp:
        frames = [json.loads(line[6:]) for line in resp.read().decode().splitlines()
                  if line.startswith("data: ") and line != "data: [DONE]"]
    return {"rid": rid, "last": frames[-1], "send_ns": send_ns}


def test_a_burst_is_queued_fcfs_and_the_trace_passes_the_harness_validation(tmp_path: Path) -> None:
    port = free_port()
    proc = _launch(tmp_path, port, SIGNED_FLAGS)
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

    queued = [r for r in results if r["last"]["metrics"]["api_queue_ms"] > 1.0]
    assert queued, "a 48-request burst on 16 slots must queue some requests"
    assert all(r["last"]["usage"]["completion_tokens"] == 24 for r in results)
    assert {r["last"]["metrics"]["clock_domain_id"] for r in results} == {CLOCK}

    events = VllmAdmissionCollector.read_jsonl_events(tmp_path / "trace.jsonl")
    assert {e.clock_domain_id for e in events} == {CLOCK}
    assert {e.event_kind for e in events} >= {"QUEUED", "FIRST_SCHEDULED", "COMPLETED"}
    assert max(len(e.running_ids) for e in events) == 16
    rows = [
        RequestRow(
            request_id=r["rid"], response_id=r["last"]["id"],
            engine_request_id=r["last"]["metrics"]["engine_request_id"],
            generation_mode=GenerationMode.FIXED_LENGTH, output_tokens_max=24, output_tokens_actual=24,
            request_status=RequestStatus.COMPLETED, finish_reason=r["last"]["choices"][0]["finish_reason"],
            api_queue_ms=r["last"]["metrics"]["api_queue_ms"],
            api_ttft_after_schedule_ms=r["last"]["metrics"]["api_ttft_after_schedule_ms"],
            api_decode_ms=r["last"]["metrics"]["api_decode_ms"],
            client_send_ns=r["send_ns"], client_clock_domain_id=CLOCK,
        )
        for r in results
    ]
    validation = validate_admission_trace(events, rows, AdmissionConfig(clock_domain_id=CLOCK, max_num_seqs=16,
                                                                        require_bc_source_identity=False))
    assert validation.valid, validation.errors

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
