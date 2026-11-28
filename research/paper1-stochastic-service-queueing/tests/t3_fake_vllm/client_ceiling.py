"""Load-generator ceiling benchmark (reviewer ruling 2026-11-28, N2; pilot-2 step L1).

Measures, on the machine it runs on, the highest request rate the harness can drive, and where the time
goes. Three parts, each a number for the report:

1. ``client``: the harness's own streaming client (``OpenAIStreamingBackend``, ``vllm_mode``, HTTP SSE,
   as qualification and collect use it) against the fake vLLM server with near-zero service time
   (``FAKE_VLLM_BASE_MS=0``, ``FAKE_VLLM_PER_TOKEN_MS=0``), FIXED_LENGTH outputs of N tokens:
   - closed loop with k = 16 workers: sustained requests/s and SSE chunks/s (one chunk per token,
     ``FAKE_VLLM_CHUNK_PER_TOKEN=1``, as vLLM streams);
   - open loop (Poisson) at doubling rates: the highest rate achieved within 5 % with dispatch lag
     p99 below 50 ms.
2. ``persist``: ``BudgetWatchdog.persist()`` on a given campaign directory. The runtime calls it twice
   per request under the watchdog lock (``nvidia_runtime.py`` request path), so it bounds the harness
   at ``1 / (2 x persist)`` requests/s. On the T9 pod (network volume) it was about 55 ms per call.
3. ``harness``: the bound ``min(client, 1 / (2 x persist))``, the figure step L1 compares with
   3 x the planned rate.

Prints one JSON document. Reads and writes only under ``--workdir``. No GPU, no network beyond
127.0.0.1. Usage:

    python -m tests.t3_fake_vllm.client_ceiling --workdir <dir> [--campaign-dir <dir on the campaign disk>]
        [--tokens 32 1024] [--duration-s 20] [--port 0]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import signal
import socket
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

SERVER_PKG = Path(__file__).resolve().parent / "server_pkg"


def _quantile(xs: list[float], f: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return s[int(f * (len(s) - 1))]


def _server_argv(port: int, model_dir: Path) -> list[str]:
    sys.path.insert(0, str(SERVER_PKG))
    from vllm.entrypoints.openai import api_server as fake  # the fake package, not a real vLLM

    sys.path.pop(0)
    argv = ["--model", str(model_dir), "--served-model-name", "main7b", "--port", str(port), "--seed", "0"]
    for flag, value in fake.EXPECTED_VALUE_FLAGS.items():
        argv += [flag, value]
    argv += sorted(fake.EXPECTED_BOOL_FLAGS)
    return argv


def free_port() -> int:
    """A port the OS reports free on 127.0.0.1 (a fixed port can be held by another program)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def start_server(workdir: Path, port: int, python: str) -> subprocess.Popen:
    model_dir = workdir / "model"
    model_dir.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("FAKE_VLLM_", "PAPER1_"))}
    env.update({"PYTHONPATH": str(SERVER_PKG), "FAKE_VLLM_BASE_MS": "0", "FAKE_VLLM_PER_TOKEN_MS": "0",
                "FAKE_VLLM_STARTUP_S": "0", "FAKE_VLLM_CHUNK_PER_TOKEN": "1", "FAKE_VLLM_RECORD_DIR": str(workdir / "record"),
                "PYTHONDONTWRITEBYTECODE": "1"})
    log = open(workdir / "fake-server.log", "w", encoding="utf-8")  # noqa: SIM115 (lives with the process)
    proc = subprocess.Popen([python, "-m", "vllm.entrypoints.openai.api_server", *_server_argv(port, model_dir)],
                            env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"fake server exited rc={proc.returncode}; see {workdir / 'fake-server.log'}")
        try:  # our fake server, not whatever else may answer on the port
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=1) as r:
                if r.status == 200 and b"main7b" in r.read():
                    return proc
        except OSError:
            pass
        time.sleep(0.2)
    raise RuntimeError("fake server did not become healthy within 60 s")


def stop_server(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=10)


def _backend(port: int) -> Any:
    from paper1.backends.openai_stream import OpenAIStreamingBackend

    return OpenAIStreamingBackend(f"http://127.0.0.1:{port}/v1", "main7b", None, vllm_mode=True,
                                  use_http_sse=True, timeout_s=60.0)


def _spec(i: int, tokens: int) -> Any:
    from paper1.records import GenerationMode
    from paper1.workload import RequestSpec

    return RequestSpec(request_id=f"ceiling-{tokens}-{i}", prompt="ceiling benchmark prompt", expected_input_tokens=4,
                       output_tokens_max=tokens, generation_mode=GenerationMode.FIXED_LENGTH, temperature=0.0,
                       deadline_ms=60000.0)


async def closed_loop(port: int, tokens: int, duration_s: float, k: int = 16) -> dict[str, Any]:
    backend = _backend(port)
    done: list[tuple[int, int, int]] = []  # (send_ns, received_ns, tokens)
    errors = 0
    stop_at = time.perf_counter() + duration_s
    counter = 0

    async def worker() -> None:
        nonlocal counter, errors
        while time.perf_counter() < stop_at:
            counter += 1
            res = await backend.generate(_spec(counter, tokens))
            if res.request_status.value == "COMPLETED":
                done.append((res.client_send_ns, res.client_received_ns or 0, int(res.output_tokens_actual or 0)))
            else:
                errors += 1

    t0 = time.perf_counter()
    await asyncio.gather(*(worker() for _ in range(k)))
    wall = time.perf_counter() - t0
    lat = [(r - s) / 1e6 for s, r, _ in done if r]
    return {"mode": "closed_loop", "k": k, "tokens": tokens, "wall_s": round(wall, 2), "completed": len(done),
            "errors": errors, "requests_per_s": round(len(done) / wall, 2),
            "sse_chunks_per_s": round(sum(t for _, _, t in done) / wall, 1),
            "client_latency_ms_median": _quantile(lat, 0.5), "client_latency_ms_p99": _quantile(lat, 0.99)}


async def open_loop_at(port: int, tokens: int, rate: float, duration_s: float) -> dict[str, Any]:
    backend = _backend(port)
    rng = random.Random(1234)
    lags: list[float] = []
    done = 0
    errors = 0
    tasks = []

    async def one(i: int, due: float) -> None:
        nonlocal done, errors
        lags.append((time.perf_counter() - due) * 1000.0)
        res = await backend.generate(_spec(i, tokens))
        if res.request_status.value == "COMPLETED":
            done += 1
        else:
            errors += 1

    t0 = time.perf_counter()
    due = t0
    i = 0
    while due - t0 < duration_s:
        due += rng.expovariate(rate)
        delay = due - time.perf_counter()
        if delay > 0:
            await asyncio.sleep(delay)
        i += 1
        tasks.append(asyncio.create_task(one(i, due)))
    await asyncio.gather(*tasks)
    wall = time.perf_counter() - t0
    return {"rate_target": rate, "sent": i, "completed": done, "errors": errors,
            "rate_achieved": round(done / wall, 2), "dispatch_lag_ms_p50": _quantile(lags, 0.5),
            "dispatch_lag_ms_p99": _quantile(lags, 0.99)}


async def open_loop_sweep(port: int, tokens: int, duration_s: float) -> dict[str, Any]:
    rows = []
    rate = 4.0
    best = None
    while rate <= 4096:
        def _ok(r: dict[str, Any], target: float) -> bool:
            return r["errors"] == 0 and r["rate_achieved"] >= 0.95 * target and (r["dispatch_lag_ms_p99"] or 0) < 50.0

        row = await open_loop_at(port, tokens, rate, duration_s)
        rows.append(row)
        if not _ok(row, rate):  # one retry: a single scheduling spike must not end the sweep
            row = await open_loop_at(port, tokens, rate, duration_s)
            row["retry"] = True
            rows.append(row)
            if not _ok(row, rate):
                break
        best = rate
        rate *= 2
    return {"mode": "open_loop", "tokens": tokens, "highest_rate_ok": best, "rows": rows}


def persist_bench(campaign_dir: Path, n: int = 200) -> dict[str, Any]:
    from paper1.nvidia_runtime import BudgetWatchdog

    campaign_dir.mkdir(parents=True, exist_ok=True)
    wd = BudgetWatchdog(campaign_id="p1-ceiling-bench", campaign_dir=campaign_dir / "p1-ceiling-bench",
                        authorization_sha256="a" * 64, max_seconds=3600.0, max_usd=10.0)
    durs = []
    for _ in range(n):
        t = time.perf_counter_ns()
        wd.persist()
        durs.append((time.perf_counter_ns() - t) / 1e6)
    med = statistics.median(durs)
    return {"campaign_dir": str(campaign_dir), "calls": n, "persist_ms_median": round(med, 3),
            "persist_ms_p90": round(_quantile(durs, 0.9) or 0, 3),
            "persist_ms_p99": round(_quantile(durs, 0.99) or 0, 3),
            "persist_ms_max": round(max(durs), 3),
            "bound_requests_per_s": round(1000.0 / (2 * med), 1) if med > 0 else None}


def measured_ceiling_rps(campaign_dir: Path, *, workdir: Path | None = None, tokens: int = 1024,
                         duration_s: float = 5.0, with_client: bool = True) -> dict[str, Any]:
    """The harness ceiling on this machine for test design (N3): ``min(client closed loop at k = 16,
    1 / (2 x persist on campaign_dir))`` in requests/s. ``with_client=False`` measures persist only
    (for in-process tests that use no HTTP client)."""
    out: dict[str, Any] = {"persist": persist_bench(campaign_dir, n=50)}
    bounds = [out["persist"]["bound_requests_per_s"]]
    if with_client:
        wd = workdir or (campaign_dir / "client-ceiling")
        wd.mkdir(parents=True, exist_ok=True)
        port = free_port()
        proc = start_server(wd, port, os.environ.get("PAPER1_UPSTREAM_PYTHON") or sys.executable)
        try:
            out["client"] = asyncio.run(closed_loop(port, tokens, duration_s))
        finally:
            stop_server(proc)
        bounds.append(out["client"]["requests_per_s"])
    out["ceiling_requests_per_s"] = min(b for b in bounds if b)
    return out


def service_s_for_half_ceiling(ceiling_rps: float, *, k: int = 16, floor_s: float) -> float:
    """Service time per request so that a closed loop of k needs at most half the ceiling:
    k / service <= ceiling / 2, never below ``floor_s`` (the test's designed value)."""
    return max(floor_s, 2.0 * k / ceiling_rps)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", type=Path, required=True)
    ap.add_argument("--campaign-dir", type=Path, default=None,
                    help="a directory on the disk the campaign will use (default: <workdir>/campaign)")
    ap.add_argument("--tokens", type=int, nargs="+", default=[32, 1024])
    ap.add_argument("--duration-s", type=float, default=20.0)
    ap.add_argument("--port", type=int, default=0, help="0: a free port chosen by the OS")
    ap.add_argument("--python", default=os.environ.get("PAPER1_UPSTREAM_PYTHON") or sys.executable,
                    help="interpreter that runs the fake server (it needs only the standard library)")
    args = ap.parse_args(argv)
    args.workdir.mkdir(parents=True, exist_ok=True)
    out: dict[str, Any] = {"schema_version": "paper1-client-ceiling-v1", "host": os.uname().nodename,
                           "cpu_count": os.cpu_count(), "python": sys.version.split()[0]}
    out["persist"] = persist_bench(args.campaign_dir or args.workdir / "campaign")
    args.port = args.port or free_port()
    proc = start_server(args.workdir, args.port, args.python)
    try:
        out["client"] = []
        for tokens in args.tokens:
            out["client"].append(asyncio.run(closed_loop(args.port, tokens, args.duration_s)))
            out["client"].append(asyncio.run(open_loop_sweep(args.port, tokens, max(5.0, args.duration_s / 2))))
    finally:
        stop_server(proc)
    bound = out["persist"]["bound_requests_per_s"]
    out["harness"] = [
        {"tokens": c["tokens"], "mode": c["mode"],
         "client_requests_per_s": c.get("requests_per_s", c.get("highest_rate_ok")),
         "persist_bound_requests_per_s": bound,
         "harness_ceiling_requests_per_s": min(x for x in (c.get("requests_per_s", c.get("highest_rate_ok")), bound)
                                               if x is not None)}
        for c in out["client"]
    ]
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
