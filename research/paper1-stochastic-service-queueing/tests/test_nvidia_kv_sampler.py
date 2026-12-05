"""Out-of-band KV-cache sampler of campaign v4 (DR-4 M3; S8 Q5, signed 2026-11-16): a separate
process, at most 1 Hz, started around each run and never inside the load generator."""

from __future__ import annotations

import itertools
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from paper1.nvidia_commands import KvSampledBackend, run_kv_sampler

ROOT = Path(__file__).resolve().parents[1]


def _rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_sampler_writes_one_row_per_tick_and_records_failed_scrapes(tmp_path: Path) -> None:
    values = iter([0.10, 0.55, None, 0.30])
    slept: list[float] = []

    def fetch(url: str):
        value = next(values)
        if value is None:
            raise OSError("connection refused")
        return {"vllm:kv_cache_usage_perc": value, "running": 3.0, "waiting": 1.0}  # vLLM 0.25.0 name

    ticks = iter([False, False, False, False, True])
    out = tmp_path / "logs" / "run.jsonl"
    count = run_kv_sampler("http://x/v1", out, fetch=fetch, sleep=slept.append,
                           should_stop=lambda: next(ticks))
    rows = _rows(out)
    assert count == len(rows) == 4 and slept == [1.0] * 4
    assert [r.get("kv_cache_usage_perc") for r in rows] == [0.10, 0.55, None, 0.30]
    assert rows[2]["error"] == "OSError" and "running" not in rows[2]
    assert all(r["schema"] == "paper1-kv-sample-v1" and r["t_unix_ns"] > 0 for r in rows)


def test_every_kv_row_has_a_monotonic_stamp_6d6_g5(tmp_path: Path) -> None:
    """Sample-size record 6D.6, G5: every row, the error row included, carries t_mono_ns."""
    calls = {"n": 0}

    def fetch(url: str):
        calls["n"] += 1
        if calls["n"] > 2:
            raise OSError("connection refused")
        return {"vllm:kv_cache_usage_perc": 0.2, "running": 1.0, "waiting": 0.0}

    ticks = iter([False, False, False, True])
    out = tmp_path / "kv.jsonl"
    run_kv_sampler("http://x/v1", out, fetch=fetch, sleep=lambda _s: None,
                   max_seconds=None, should_stop=lambda: next(ticks))
    rows = _rows(out)
    assert len(rows) == 3 and rows[2]["error"] == "OSError"
    assert all(type(r["t_mono_ns"]) is int for r in rows)
    stamps = [r["t_mono_ns"] for r in rows]
    assert stamps == sorted(stamps)
    assert all(r["schema"] == "paper1-kv-sample-v1" for r in rows)


def test_sampler_refuses_more_than_1_hz_and_an_existing_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="at least 1.0 s"):
        run_kv_sampler("http://x", tmp_path / "a.jsonl", interval_s=0.5, should_stop=lambda: True)
    assert not (tmp_path / "a.jsonl").exists()
    (tmp_path / "b.jsonl").write_text("")
    with pytest.raises(FileExistsError):
        run_kv_sampler("http://x", tmp_path / "b.jsonl", should_stop=lambda: True)


class _Metrics(BaseHTTPRequestHandler):
    hits = 0

    def do_GET(self):
        type(self).hits += 1
        body = json.dumps({"running": 2, "waiting": 0, "vllm:kv_cache_usage_perc": 0.42}).encode()  # vLLM 0.25.0 name
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def test_sampler_runs_as_a_separate_process_and_stops_on_terminate(tmp_path: Path) -> None:
    server = HTTPServer(("127.0.0.1", 0), _Metrics)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    out = tmp_path / "kv" / "run.jsonl"
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    try:
        proc = subprocess.Popen(
            [sys.executable, "-m", "paper1.nvidia_commands", "kv-sample",
             "--url", f"http://127.0.0.1:{server.server_port}/v1", "--out", str(out)],
            env=env,
        )
        assert proc.pid != os.getpid()
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline and (not out.exists() or len(_rows(out)) < 2):
            time.sleep(0.2)
        proc.terminate()
        assert proc.wait(timeout=10.0) == 0
    finally:
        server.shutdown()
    rows = _rows(out)
    assert 2 <= len(rows) <= 22 and _Metrics.hits >= 2
    assert all(r["kv_cache_usage_perc"] == 0.42 and r["running"] == 2.0 for r in rows)
    gaps = [(b["t_unix_ns"] - a["t_unix_ns"]) / 1e9 for a, b in itertools.pairwise(rows)]
    assert all(gap >= 0.99 for gap in gaps)  # never faster than 1 Hz


class _Process:
    def __init__(self, argv):
        self.argv, self.terminated, self.waited = list(argv), False, False

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        self.waited = True
        return 0


class _Inner:
    def __init__(self):
        self.calls, self.marker = [], "inner-attribute"

    def execute_run(self, run, adapter_kind):
        self.calls.append((run.run_id, adapter_kind))
        if run.run_id == "boom":
            raise RuntimeError("run failed")
        return {"run_id": run.run_id}


def test_backend_wrapper_samples_every_run_except_the_sampler_off_stage(tmp_path: Path) -> None:
    launched: list[_Process] = []

    def launcher(argv):
        launched.append(_Process(argv))
        return launched[-1]

    inner = _Inner()
    backend = KvSampledBackend(inner, url="http://server/v1", out_dir=tmp_path / "kv", launcher=launcher)
    on = SimpleNamespace(run_id="r-on", stage="OPEN-DEV-LONG")
    off = SimpleNamespace(run_id="r-off", stage="OPEN-DEV-NOSAMPLER")
    assert backend.execute_run(on, "adapter") == {"run_id": "r-on"}
    assert backend.execute_run(off, "adapter") == {"run_id": "r-off"}
    assert inner.calls == [("r-on", "adapter"), ("r-off", "adapter")]
    assert len(launched) == 1 and launched[0].terminated and launched[0].waited
    argv = launched[0].argv
    assert argv[1:4] == ["-m", "paper1.nvidia_commands", "kv-sample"]
    assert argv[argv.index("--interval") + 1] == "1.0"
    assert argv[argv.index("--out") + 1] == str(tmp_path / "kv" / "r-on.jsonl")
    # the sampler is stopped also when the run raises, and the error is the run's own
    with pytest.raises(RuntimeError, match="run failed"):
        backend.execute_run(SimpleNamespace(run_id="boom", stage="E1"), "adapter")
    assert launched[1].terminated
    # a second attempt of the same run never overwrites the first file
    (tmp_path / "kv" / "r-on.jsonl").write_text("")
    backend.execute_run(on, "adapter")
    assert launched[2].argv[launched[2].argv.index("--out") + 1].endswith("r-on.attempt2.jsonl")
    # every other attribute is the wrapped backend's, reads and writes
    assert backend.marker == "inner-attribute"
    backend._ownership_token = "tok"
    assert inner._ownership_token == "tok"


def test_a_sampler_that_cannot_start_does_not_stop_the_run(tmp_path: Path) -> None:
    def launcher(argv):
        raise OSError("no such executable")

    inner = _Inner()
    backend = KvSampledBackend(inner, url="http://server/v1", out_dir=tmp_path / "kv", launcher=launcher)
    assert backend.execute_run(SimpleNamespace(run_id="r", stage="E1"), "a") == {"run_id": "r"}
