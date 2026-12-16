"""Fake ``vllm.entrypoints.openai.api_server`` for the pass-2e T3 chain test (no GPU, no model).

Started by the real lifecycle manager as ``<upstream python> -m vllm.entrypoints.openai.api_server
<flags>``. The T3 wrapper puts this package on ``PYTHONPATH`` only for that launch. What it does:

* refuses any launch flag that differs from the signed ``[serving]`` contract (independent list
  below, not the harness's own check) and records the full command and the ``PAPER1_*``
  environment, with a pid file, under ``$FAKE_VLLM_RECORD_DIR``;
* serves ``/health``, ``/metrics`` (running, waiting, KV usage from its own scheduler),
  ``/v1/models`` and streaming ``/v1/chat/completions`` with usage and per-request metrics;
* runs a minimal real queue: 16 slots, FCFS waiting queue, service time = base + tokens x per-token;
* with ``PAPER1_ADMISSION_ENABLED=1`` drives the real ``paper1.vllm_admission`` collector through
  the same hooks the admission patch calls (enqueue, schedule decision, natural completion,
  close), so the trace, receipt and confirmation files are written by the harness's own code.
  Since sample-size record 6D.5 F4 the collector lives in a separate engine process
  (``vllm.v1.engine.fake_core``) that this server spawns and stops as vLLM 0.25.0 does: SIGTERM, wait
  FAKE_VLLM_ENGINE_SHUTDOWN_TIMEOUT_S (default 0), then SIGKILL; FAKE_VLLM_ENGINE_TEARDOWN_S (0.2) is
  the engine's teardown before its collector close. There is no single-process mode.

Numbers from this server mean nothing; it exists so that every code path of the rental day runs.

Environment (all optional): FAKE_VLLM_RECORD_DIR, FAKE_VLLM_BASE_MS (5), FAKE_VLLM_PER_TOKEN_MS (0.2),
FAKE_VLLM_STARTUP_S (0.2), FAKE_VLLM_CHUNK_PER_TOKEN (1: one content chunk per token), FAKE_VLLM_TOKEN_TABLE (JSON {sha256(prompt): tokens}),
FAKE_VLLM_DELAY_FIRST_TOKEN_MATCH (substring of the X-Request-Id; FAKE_VLLM_DELAY_FIRST_TOKEN_EXCLUDE
excludes ids that contain it, e.g. "-warmup-") with
FAKE_VLLM_DELAY_FIRST_TOKEN_S, FAKE_VLLM_METRICS_ERROR (1: /metrics answers 500),
FAKE_VLLM_STALL_MID_STREAM_MATCH with FAKE_VLLM_STALL_MID_STREAM_S (stop sending after the first chunk;
FAKE_VLLM_STALL_MID_STREAM_COUNT stalls only the first N matching requests, unset: every one).

Fault knobs of the v4 estimate scenarios (Task 9, reviewer R4; all off by default):
FAKE_VLLM_ERROR_MATCH with FAKE_VLLM_ERROR_EVERY (every N-th matching chat request answers HTTP 500
and never reaches the engine), FAKE_VLLM_SLOWDOWN_MATCH with FAKE_VLLM_SLOWDOWN_FACTOR (a matching
request's service time, base + tokens x per-token, is multiplied by the factor). Every injected
error or stall is recorded in $FAKE_VLLM_RECORD_DIR/injected-<pid>.jsonl.
"""

from __future__ import annotations

import enum
import hashlib
import json
import os
import secrets
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

MAX_NUM_SEQS = 16
# Signed [serving] contract of configs/nvidia-campaign-v4-*.toml, written out independently.
EXPECTED_VALUE_FLAGS = {
    "--dtype": "bfloat16",
    "--tensor-parallel-size": "1",
    "--pipeline-parallel-size": "1",
    "--max-model-len": "8192",
    "--max-num-seqs": "16",
    "--max-num-batched-tokens": "8192",
    "--scheduling-policy": "fcfs",
    "--gpu-memory-utilization": "0.90",
    "--kv-cache-dtype": "auto",
    "--host": "127.0.0.1",
}
EXPECTED_BOOL_FLAGS = {"--no-async-scheduling", "--enable-chunked-prefill", "--no-enable-prefix-caching",
                       "--enable-per-request-metrics"}
MANAGED_VALUE_FLAGS = {"--model", "--served-model-name", "--port", "--seed"}


class Status(enum.Enum):
    WAITING = 1
    RUNNING = 2
    FINISHED_STOPPED = 3
    FINISHED_LENGTH_CAPPED = 4


def _parse_flags(argv: list[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    bools: set[str] = set()
    i = 0
    while i < len(argv):
        tok = argv[i]
        if "=" in tok and tok.startswith("--"):
            key, val = tok.split("=", 1)
            values[key] = val
        elif tok in EXPECTED_VALUE_FLAGS or tok in MANAGED_VALUE_FLAGS:
            if i + 1 >= len(argv):
                raise SystemExit(f"fake vllm: flag {tok} has no value")
            values[tok] = argv[i + 1]
            i += 1
        elif tok.startswith("--"):
            bools.add(tok)
        else:
            raise SystemExit(f"fake vllm: unexpected argument {tok!r}")
        i += 1
    wrong = {k: values.get(k) for k, v in EXPECTED_VALUE_FLAGS.items() if values.get(k) != v}
    missing_bools = EXPECTED_BOOL_FLAGS - bools
    extra_bools = bools - EXPECTED_BOOL_FLAGS
    extra_values = set(values) - set(EXPECTED_VALUE_FLAGS) - MANAGED_VALUE_FLAGS
    if wrong or missing_bools or extra_bools or extra_values:
        raise SystemExit(
            f"fake vllm: launch flags differ from the signed serving contract: wrong={wrong} "
            f"missing={sorted(missing_bools)} extra={sorted(extra_bools | extra_values)}"
        )
    for key in ("--model", "--served-model-name", "--port"):
        if key not in values:
            raise SystemExit(f"fake vllm: missing managed flag {key}")
    return values


class Request:
    """Duck type of vllm.v1.request.Request for the admission collector hooks."""

    client_index = 0

    def __init__(self, external_id: str, prompt_tokens: int, out_tokens: int, finish: str) -> None:
        self.external_req_id = external_id
        self.request_id = f"{external_id}-{secrets.token_hex(4)}"
        self.status = Status.WAITING
        self.events: list[Any] = []
        self.arrival = 0.0  # set under the scheduler lock at enqueue (event order of the trace)
        self.envelope_at: float | None = None
        self.prompt_tokens = prompt_tokens
        self.out_tokens = out_tokens
        self.finish = finish
        self.scheduled_at: float | None = None
        self.first_token_at: float | None = None
        self.done_at: float | None = None
        self.first_token = threading.Event()
        self.done = threading.Event()
        self.service_factor = 1.0  # FAKE_VLLM_SLOWDOWN_FACTOR for a matching request, else 1

    def is_finished(self) -> bool:
        return self.status in (Status.FINISHED_STOPPED, Status.FINISHED_LENGTH_CAPPED)

    def get_finished_reason(self) -> str:
        return self.finish


def _snapshot(req: Any) -> dict[str, Any]:
    return {
        "request_id": req.request_id, "external_req_id": req.external_req_id, "status": req.status.name,
        "events": [[e.type.name, e.timestamp] for e in req.events], "finish": req.finish,
    }


class EngineHookProxy:
    """The three collector hooks the Scheduler calls, sent to the engine process as JSON lines.

    Sample-size record 6D.5 F4: on the pod the collector lives in the EngineCore process, not in the
    API server. A write to a dead engine is dropped (the server is stopping or the engine was killed).
    """

    def __init__(self, proc: subprocess.Popen) -> None:
        self.proc = proc
        self._lock = threading.Lock()

    def _send(self, hook: str, reqs: Any, running_reqs: Any, waiting_reqs: Any, **extra: Any) -> None:
        msg = {"hook": hook, "reqs": [_snapshot(r) for r in reqs],
               "running": [r.request_id for r in running_reqs], "waiting": [r.request_id for r in waiting_reqs],
               **extra}
        data = (json.dumps(msg) + "\n").encode()
        with self._lock, suppress(OSError, ValueError):
            self.proc.stdin.write(data)
            self.proc.stdin.flush()
            self.proc.stdout.readline()  # the engine's ack: the event is recorded before we go on

    def record_enqueued_request(self, *, request: Any, running_reqs: Any, waiting_reqs: Any, **_kw: Any) -> None:
        self._send("enqueue", [request], running_reqs, waiting_reqs)

    def record_schedule_decision(
        self, *, scheduled_new_reqs: Any, running_reqs: Any, waiting_reqs: Any, scheduled_timestamp: float,
        **_kw: Any,
    ) -> None:
        self._send("schedule", scheduled_new_reqs, running_reqs, waiting_reqs, ts=scheduled_timestamp)

    def record_natural_completions(
        self, *, stopped_running_reqs: Any, engine_core_outputs: Any, running_reqs: Any, waiting_reqs: Any,
        **_kw: Any,
    ) -> None:
        self._send("complete", stopped_running_reqs, running_reqs, waiting_reqs, ts=engine_core_outputs[0].timestamp)


def _spawn_engine() -> subprocess.Popen:
    """vLLM 0.25.0 shape: the engine is a child in the server's process group (no new session)."""
    # The fake package must come first in the child too: on Linux the T3 sitecustomize only puts it on
    # the server's sys.path, not on PYTHONPATH (and the image has a real ``vllm`` that would win).
    pkg_root = str(Path(__file__).resolve().parents[3])
    env = os.environ.copy()
    env["PYTHONPATH"] = pkg_root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    proc = subprocess.Popen(
        [sys.executable, "-m", "vllm.v1.engine.fake_core"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env,
    )
    ready = proc.stdout.readline() if proc.stdout is not None else b""
    if ready.strip() != b"ready":
        raise SystemExit(f"fake vllm: the engine process did not start (rc={proc.poll()})")
    return proc


def _log(msg: str) -> None:
    """A stderr line that cannot end the stop path: the lifecycle pipes stderr to the collect process, and after
    the chain's D-1 SIGKILL of collect the pipe has no reader (BrokenPipeError; S9 container attempt 2,
    docs/evidence/t9-v4-s9-stale-pid-repro-2026-12-16/)."""
    with suppress(OSError, ValueError):
        print(msg, file=sys.stderr, flush=True)


def _stop_engine(proc: subprocess.Popen) -> None:
    """The 0.25.0 stop path (g3-receipt/README.md:128-132): SIGTERM, wait the timeout, then SIGKILL."""
    timeout_s = float(os.environ.get("FAKE_VLLM_ENGINE_SHUTDOWN_TIMEOUT_S", "0"))
    _log(f"stopping engine client mode=abort timeout={timeout_s:g}s")
    if proc.poll() is None:
        with suppress(OSError):
            proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            _log("force killing remaining processes count=1")
            with suppress(OSError):
                proc.kill()
            proc.wait()


class Scheduler:
    def __init__(self, collector: Any | None) -> None:
        self.collector = collector
        self.lock = threading.Condition()
        self.waiting: deque[Request] = deque()
        self.running: list[Request] = []
        self.base_s = float(os.environ.get("FAKE_VLLM_BASE_MS", "5")) / 1000.0
        self.per_token_s = float(os.environ.get("FAKE_VLLM_PER_TOKEN_MS", "0.2")) / 1000.0
        self.delay_match = os.environ.get("FAKE_VLLM_DELAY_FIRST_TOKEN_MATCH", "")
        self.delay_s = float(os.environ.get("FAKE_VLLM_DELAY_FIRST_TOKEN_S", "0"))
        # Review of 2026-11-23: the delayed request must be a measured one, not a warm-up request.
        self.delay_exclude = os.environ.get("FAKE_VLLM_DELAY_FIRST_TOKEN_EXCLUDE", "")
        self.delay_used = False
        self.stopping = False
        threading.Thread(target=self._loop, name="fake-vllm-scheduler", daemon=True).start()

    def submit(self, req: Request) -> None:
        with self.lock:
            req.arrival = time.monotonic()
            req.events.append(SimpleNamespace(type=SimpleNamespace(name="QUEUED"), timestamp=req.arrival))
            self.waiting.append(req)
            if self.collector is not None:
                self.collector.record_enqueued_request(
                    request=req, running_reqs=list(self.running), waiting_reqs=list(self.waiting),
                    skipped_waiting_reqs=(), log_stats_enabled=True,
                )
            self.lock.notify_all()

    def _loop(self) -> None:
        while True:
            with self.lock:
                now = time.monotonic()
                finished = [r for r in self.running if r.done_at is not None and r.done_at <= now]
                for r in finished:
                    self.running.remove(r)
                    # A loop that wakes after done_at (oversleep longer than the decode window,
                    # e.g. 8 tokens x 0.2 ms) must still release the handler waiting for the first
                    # token; before 2026-11-21 such a request hung forever (found by T3 stage 2).
                    r.first_token.set()
                    r.envelope_at = now  # the output envelope timestamp the trace records
                    r.status = Status.FINISHED_LENGTH_CAPPED if r.finish == "length" else Status.FINISHED_STOPPED
                if finished and self.collector is not None:
                    self.collector.record_natural_completions(
                        stopped_running_reqs=finished, stopped_preempted_reqs=(),
                        engine_core_outputs={0: SimpleNamespace(timestamp=now)},
                        running_reqs=list(self.running), waiting_reqs=list(self.waiting),
                        skipped_waiting_reqs=(), log_stats_enabled=True,
                    )
                for r in finished:
                    r.done.set()
                # A schedule decision happens after the completions just recorded (the trace's
                # batch order): take its timestamp now, not at the top of the loop.
                now = time.monotonic()
                scheduled: list[Request] = []
                while self.waiting and len(self.running) < MAX_NUM_SEQS:
                    r = self.waiting.popleft()
                    r.status = Status.RUNNING
                    r.scheduled_at = now
                    delay = 0.0
                    if (self.delay_match and self.delay_match in r.external_req_id and not self.delay_used
                            and not (self.delay_exclude and self.delay_exclude in r.external_req_id)):
                        delay, self.delay_used = self.delay_s, True
                        _record_delay(r.external_req_id, delay)
                    r.first_token_at = now + delay + self.base_s * r.service_factor
                    r.done_at = r.first_token_at + r.out_tokens * self.per_token_s * r.service_factor
                    self.running.append(r)
                    scheduled.append(r)
                if scheduled and self.collector is not None:
                    self.collector.record_schedule_decision(
                        scheduled_new_reqs=scheduled, scheduled_resumed_reqs=(),
                        running_reqs=list(self.running), waiting_reqs=list(self.waiting),
                        skipped_waiting_reqs=(), preempted_req_ids=(), scheduled_timestamp=now,
                        log_stats_enabled=True,
                    )
                for r in self.running:
                    if r.first_token_at is not None and r.first_token_at <= now:
                        r.first_token.set()
                if self.stopping and not self.running and not self.waiting:
                    return
                wake = [r.done_at for r in self.running if r.done_at] + [
                    r.first_token_at for r in self.running if r.first_token_at and not r.first_token.is_set()
                ]
                timeout = max(0.0005, min(wake) - time.monotonic()) if wake else 0.05
                self.lock.wait(timeout=timeout)

    def counts(self) -> tuple[int, int]:
        with self.lock:
            return len(self.running), len(self.waiting)


def _token_table() -> dict[str, int]:
    path = os.environ.get("FAKE_VLLM_TOKEN_TABLE", "")
    if path and Path(path).is_file():
        return {str(k): int(v) for k, v in json.loads(Path(path).read_text(encoding="utf-8")).items()}
    return {}


def _record_delay(request_id: str, delay_s: float) -> None:
    """T3 C2: which request got the delayed first token (the test checks it completed)."""
    record_dir = os.environ.get("FAKE_VLLM_RECORD_DIR", "")
    if record_dir:
        Path(record_dir).mkdir(parents=True, exist_ok=True)
        (Path(record_dir) / f"ttft-delay-{os.getpid()}.json").write_text(
            json.dumps({"request_id": request_id, "delay_s": delay_s}) + "\n", encoding="utf-8")


_INJECTED_LOCK = threading.Lock()


def _record_injection(kind: str, request_id: str) -> None:
    """Task 9 scenarios: which request got an injected fault (the chain test counts them)."""
    record_dir = os.environ.get("FAKE_VLLM_RECORD_DIR", "")
    if not record_dir:
        return
    Path(record_dir).mkdir(parents=True, exist_ok=True)
    line = json.dumps({"kind": kind, "request_id": request_id, "monotonic": time.monotonic()}) + "\n"
    with _INJECTED_LOCK, (Path(record_dir) / f"injected-{os.getpid()}.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(line)


class _MatchCounter:
    """Counts the chat requests whose X-Request-Id contains ``match`` (thread-safe)."""

    def __init__(self, match: str) -> None:
        self.match = match
        self.count = 0
        self._lock = threading.Lock()

    def hit(self, request_id: str) -> int:
        """0 when the id does not match, else the 1-based index of this matching request."""
        if not self.match or self.match not in request_id:
            return 0
        with self._lock:
            self.count += 1
            return self.count


def _record_launch(argv: list[str]) -> None:
    record_dir = os.environ.get("FAKE_VLLM_RECORD_DIR", "")
    if not record_dir:
        return
    out = Path(record_dir)
    out.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k.startswith(("PAPER1_", "FAKE_VLLM_")) or k == "PYTHONPATH"}
    (out / f"launch-{os.getpid()}.json").write_text(
        json.dumps({"pid": os.getpid(), "argv": [sys.executable, "-m", "vllm.entrypoints.openai.api_server", *argv],
                    "env": env, "started_monotonic": time.monotonic()}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (out / f"server-{os.getpid()}.pid").write_text(str(os.getpid()), encoding="utf-8")


def main(argv: list[str]) -> int:
    flags = _parse_flags(argv)
    _record_launch(argv)
    engine = _spawn_engine()
    collector = EngineHookProxy(engine)
    scheduler = Scheduler(collector)
    tokens = _token_table()
    served = flags["--served-model-name"]
    ready_at = time.monotonic() + float(os.environ.get("FAKE_VLLM_STARTUP_S", "0.2"))
    metrics_error = os.environ.get("FAKE_VLLM_METRICS_ERROR") == "1"
    error_every = int(os.environ.get("FAKE_VLLM_ERROR_EVERY", "0") or "0")
    error_hits = _MatchCounter(os.environ.get("FAKE_VLLM_ERROR_MATCH", "") if error_every > 0 else "")
    slowdown_match = os.environ.get("FAKE_VLLM_SLOWDOWN_MATCH", "")
    slowdown_factor = float(os.environ.get("FAKE_VLLM_SLOWDOWN_FACTOR", "1") or "1")
    stall_hits = _MatchCounter(os.environ.get("FAKE_VLLM_STALL_MID_STREAM_MATCH", ""))
    stall_count_raw = os.environ.get("FAKE_VLLM_STALL_MID_STREAM_COUNT", "")
    stall_limit = int(stall_count_raw) if stall_count_raw else None  # None: every matching request

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_args: Any) -> None:
            return

        def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path.startswith("/health"):
                self._send(200 if time.monotonic() >= ready_at else 503, b"{}")
            elif self.path.startswith("/metrics"):
                if metrics_error:
                    self._send(500, b"metrics unavailable (fault injected)", "text/plain")
                    return
                running, waiting = scheduler.counts()
                body = (
                    f"vllm:num_requests_running{{model_name=\"{served}\"}} {running}\n"
                    f"vllm:num_requests_waiting{{model_name=\"{served}\"}} {waiting}\n"
                    f"vllm:kv_cache_usage_perc{{model_name=\"{served}\"}} {running / MAX_NUM_SEQS:.4f}\n"
                ).encode()
                self._send(200, body, "text/plain; version=0.0.4")
            elif self.path.startswith("/v1/models"):
                self._send(200, json.dumps({"object": "list", "data": [{"id": served}]}).encode())
            else:
                self._send(404, b"{}")

        def do_POST(self) -> None:
            if not self.path.startswith("/v1/chat/completions"):
                self._send(404, b"{}")
                return
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
            client_id = self.headers.get("X-Request-Id") or secrets.token_hex(6)
            ext = "chatcmpl-" + client_id
            hit = error_hits.hit(client_id)
            if hit and hit % error_every == 0:
                # Task 9 UNRESOLVED scenario: a server error before the engine (no trace event)
                _record_injection("http_500", client_id)
                self._send(500, b'{"error": "injected server error (FAKE_VLLM_ERROR_EVERY)"}')
                self.close_connection = True
                return
            msgs = body.get("messages") or [{}]
            prompt = str(msgs[0].get("content", ""))
            prompt_tokens = tokens.get(hashlib.sha256(prompt.encode("utf-8")).hexdigest(), max(1, len(prompt) // 4))
            max_tokens = int(body.get("max_tokens", 16))
            if body.get("ignore_eos"):
                out_tokens, finish = max_tokens, "length"
            else:
                out_tokens = max(1, min(max_tokens, 1 + int(hashlib.sha256(prompt.encode()).hexdigest()[:4], 16) % max_tokens))
                finish = "length" if out_tokens >= max_tokens else "stop"
            req = Request(ext, prompt_tokens, out_tokens, finish)
            if slowdown_match and slowdown_match in client_id:
                req.service_factor = slowdown_factor
            # No register_client_mapping: on the pod the engine runs in its own process, so the
            # frontend's mapping never reaches the collector and events carry request_id None (T12).
            scheduler.submit(req)
            req.first_token.wait()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            first = {"id": ext, "object": "chat.completion.chunk", "model": served,
                     "choices": [{"index": 0, "delta": {"role": "assistant", "content": "t"}, "finish_reason": None}]}
            self.wfile.write(f"data: {json.dumps(first)}\n\n".encode())
            self.wfile.flush()
            stall_hit = stall_hits.hit(client_id)
            if stall_hit and (stall_limit is None or stall_hit <= stall_limit):
                # fault for the D2 timeout case: stop sending chunks mid-stream, then hang up
                _record_injection("stall_mid_stream", client_id)
                time.sleep(float(os.environ.get("FAKE_VLLM_STALL_MID_STREAM_S", "5")))
                req.done.wait()
                self.close_connection = True
                return
            req.done.wait()
            if os.environ.get("FAKE_VLLM_CHUNK_PER_TOKEN") == "1" and out_tokens > 2:
                # Load-generator ceiling benchmark (N2, 2026-11-28): one content chunk per token, as
                # vLLM streams, so the client's per-chunk cost is measured. Off by default (the chain
                # keeps three chunks per request).
                mid = {"id": ext, "object": "chat.completion.chunk", "model": served,
                       "choices": [{"index": 0, "delta": {"content": "t"}, "finish_reason": None}]}
                line = f"data: {json.dumps(mid)}\n\n".encode()
                for _ in range(out_tokens - 2):
                    self.wfile.write(line)
                self.wfile.flush()
            queue_ms = ((req.scheduled_at or req.arrival) - req.arrival) * 1000.0
            ttft_ms = ((req.first_token_at or 0.0) - (req.scheduled_at or 0.0)) * 1000.0
            decode_ms = ((req.envelope_at or 0.0) - (req.first_token_at or 0.0)) * 1000.0
            # vLLM 0.25.0 shape: a last content chunk carries finish_reason; then a separate final
            # usage chunk with choices [] carries usage and PerRequestTimingMetrics (real names only,
            # None fields left out: chat_completion/serving.py:748-790, engine/protocol.py:118-123).
            last_content = {"id": ext, "object": "chat.completion.chunk", "model": served,
                            "choices": [{"index": 0, "delta": {"content": "!"}, "finish_reason": finish}]}
            metrics = {"time_to_first_token_ms": ttft_ms, "generation_time_ms": decode_ms,
                       "queue_time_ms": queue_ms}
            if out_tokens > 1:
                metrics["mean_itl_ms"] = decode_ms / (out_tokens - 1)
            if ttft_ms + decode_ms > 0:
                metrics["tokens_per_second"] = out_tokens / (ttft_ms + decode_ms) * 1000.0
            usage_chunk = {
                "id": ext, "object": "chat.completion.chunk", "model": served, "choices": [],
                "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": out_tokens,
                          "total_tokens": prompt_tokens + out_tokens},
                "metrics": metrics,
            }
            self.wfile.write(
                f"data: {json.dumps(last_content)}\n\ndata: {json.dumps(usage_chunk)}\n\ndata: [DONE]\n\n".encode()
            )
            self.wfile.flush()
            self.close_connection = True

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        request_queue_size = 256

    httpd = Server((flags["--host"], int(flags["--port"])), Handler)
    stop = threading.Event()

    def _server_event(event: str) -> None:
        # Reviewer A2 (2026-11-27): a stale server-<pid>.pid must say how the server ended. SIGTERM
        # received and the finally block reached are recorded; a pid file with no "finally_end" was
        # killed before its cleanup (after "sigterm": the lifecycle's SIGKILL on timeout; without it:
        # SIGKILL or OOM). Test code (fake server) only.
        rd = os.environ.get("FAKE_VLLM_RECORD_DIR", "")
        if rd:
            with suppress(OSError), open(Path(rd) / "server-events.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"pid": os.getpid(), "event": event, "monotonic": time.monotonic()}) + "\n")

    def _on_term(_signum: int, _frame: Any) -> None:
        _server_event(f"signal_{_signum}")
        stop.set()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _on_term)
    signal.signal(signal.SIGINT, _on_term)
    try:
        httpd.serve_forever(poll_interval=0.05)
    finally:
        _stop_engine(engine)
        record_dir = os.environ.get("FAKE_VLLM_RECORD_DIR", "")
        if record_dir:
            (Path(record_dir) / f"server-{os.getpid()}.pid").unlink(missing_ok=True)
        _server_event("finally_end")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
