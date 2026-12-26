"""D4 request path (signed note 2026-11-28, §2.1 R-D4.1/R-D4.2, §3.5; tests T-D4.1, T-D4.2, T-D4.5).

The budget record's file write (note §3.2 step 4, ``BudgetWatchdog._write_record_file``) is off the
request path: a slowed write does not delay sends, no blocking call runs between a request's
hand-over and its send, no blocking call runs under ``state_lock`` or the watchdog lock on the
outcomes after which a run goes on (O1-O3), and the closed loop's throughput does not depend on the
write. All runs use the production ``collect`` with the rehearsal's fake engine.

Timing tests (T-D4.1, T-D4.5) are sensitive to load on the machine; the p99 convention is the pacing
test's (110 requests, so the p99 is the 109th smallest lag and one isolated late send does not decide it).
"""

from __future__ import annotations

import asyncio
import dataclasses
import functools
import json
import statistics
import sys
import threading
import time
from pathlib import Path
from typing import Any

from analysis.preregistered.measurement_checks_v4 import quantile_higher
from paper1 import nvidia_commands as cmds
from paper1 import nvidia_runtime as runtime_mod
from paper1.backends.base import BackendResult
from paper1.nvidia_runtime import BudgetWatchdog, NvidiaRuntime
from paper1.records import RequestStatus
from tests.d4_tracer import BlockingCallTracer, TraceEvent
from tests.test_nvidia_v4_send_pacing import _collect_three_runs
from tests.v4_pilot_collect_fixtures import (
    PILOT,
    FakeEngine,
    SamplerLog,
    collect_hooks,
    seat_and_freeze,
)

WRITE_DELAY_S = 0.100  # note §8 T-D4.1: the write step slowed by 100 ms


def _slow_the_write(monkeypatch) -> None:
    real = BudgetWatchdog._write_record_file

    def slow(self, snap):
        time.sleep(WRITE_DELAY_S)
        return real(self, snap)

    monkeypatch.setattr(BudgetWatchdog, "_write_record_file", slow)


def _outcome(campaign_dir: Path, run_id: str) -> dict[str, Any]:
    return json.loads((campaign_dir / "raw" / run_id / "bundle.json").read_text("utf-8"))["outcome"]


def _lags_ms(outcome: dict[str, Any]) -> list[float]:
    origin = outcome["measurement_origin_ns"]
    return sorted((o["client_send_ns"] - origin) / 1e6 - 1000.0 * o["scheduled_offset_s"]
                  for o in outcome["observations"])


class _RunSpy:
    """Captures the runtime (for the tracer's lock source), the dispatch thread of each run, and which
    worker and request thread carried each request (``_wrap_stage_callback`` is called on the worker
    as ``(dispatcher, run_plan, req_idx)``; the callable it returns runs on the request thread)."""

    def __init__(self, monkeypatch) -> None:
        self.runtime: NvidiaRuntime | None = None
        self.dispatch_tid: dict[str, int] = {}
        self.worker_tid: dict[tuple[str, int], int] = {}
        self.request_tid: dict[tuple[str, int], int] = {}
        self.results: dict[str, dict[str, Any]] = {}
        real_execute = NvidiaRuntime.execute_run
        real_wrap = runtime_mod._wrap_stage_callback
        spy = self

        def execute_run(rt, run_plan, adapter_kind):
            spy.runtime = rt
            spy.dispatch_tid[str(run_plan.run_id)] = threading.get_ident()
            result = real_execute(rt, run_plan, adapter_kind)
            spy.results[str(run_plan.run_id)] = dict(result)
            return result

        def wrap_stage_callback(cb, *prefix_args, coerce_dict=False):
            wrapped = real_wrap(cb, *prefix_args, coerce_dict=coerce_dict)
            if len(prefix_args) != 2 or not hasattr(prefix_args[0], "run_id") or not isinstance(prefix_args[1], int):
                return wrapped  # not a request (server start, warm-up, drain)
            key = (str(prefix_args[0].run_id), int(prefix_args[1]))
            spy.worker_tid[key] = threading.get_ident()

            @functools.wraps(wrapped)  # keeps the signature the cancel-token inspection reads
            def on_request_thread(*args, **kwargs):
                spy.request_tid[key] = threading.get_ident()
                return wrapped(*args, **kwargs)

            return on_request_thread

        monkeypatch.setattr(NvidiaRuntime, "execute_run", execute_run)
        monkeypatch.setattr(runtime_mod, "_wrap_stage_callback", wrap_stage_callback)

    def locks(self):
        rt = self.runtime
        if rt is None:
            return []
        return [("watchdog", getattr(getattr(rt, "watchdog", None), "_lock", None)),
                ("state_lock", getattr(rt, "_state_lock_for_tests", None))]


def _describe(events: list[TraceEvent], limit: int = 12) -> list[str]:
    return [f"{e.thread_name} {e.call} locks={list(e.held_locks)} via {'<'.join(e.stack[:6])}"
            for e in events[:limit]]


def _gate_rows(campaign_dir: Path, run_id: str) -> dict[int, int]:
    timings = json.loads((campaign_dir / "raw" / run_id / "run-timings.json").read_text("utf-8"))
    return {int(r["request_index"]): int(r["handover_ns"]) for r in timings["gate"]["requests"]
            if r["handover_ns"] is not None}


def _window_violations(tracer: BlockingCallTracer, spy: _RunSpy, campaign_dir: Path,
                       run_id: str) -> tuple[list[TraceEvent], int]:
    """Wrapped calls between each request's hand-over and its send stamp, on the dispatch thread and
    the request's worker and request threads; the gate's own sleep in wait_until_send_time is allowed."""
    handover = _gate_rows(campaign_dir, run_id)
    sends = {int(o["request_index"]): int(o["client_send_ns"]) for o in _outcome(campaign_dir, run_id)["observations"]}
    events = [e for e in tracer.snapshot() if not (e.call == "time.sleep" and e.in_function("wait_until_send_time"))]
    dispatch = spy.dispatch_tid[run_id]
    found: list[TraceEvent] = []
    checked = 0
    for idx, send_ns in sends.items():
        start_ns = handover.get(idx)
        assert start_ns is not None, (run_id, idx)
        threads = {dispatch, spy.worker_tid.get((run_id, idx)), spy.request_tid.get((run_id, idx))}
        assert None not in threads, (run_id, idx)  # every request was attributed
        checked += 1
        found += [e for e in events if e.thread_id in threads and start_ns <= e.t_ns <= send_ns]
    return found, checked


# Controller ruling (2026-11-29): macOS: the signed pacing test covers Mac lag; this test asserts the D4
# claim only (the write never delays a send). Linux: signed p99 < 1 ms (note §8 T-D4.1, §9).
LAG_P99_LIMIT_MS: float | None = None if sys.platform == "darwin" else 1.0
# Controller ruling (2026-11-30): blocked-send signature. A send that a record write blocked leaves right
# when that write ends; a send that merely happens during a write is not evidence (writes cover about 10 %
# of a run, and 1-14 ms jitter late sends occur outside writes too: the 1.172 ms send of request 66 that
# fell inside the slowed write's sleep, 2026-11-30, failed the earlier any-overlap check by chance).
BLOCKED_MIN_LAG_MS = 20.0
BLOCKED_AFTER_END_NS = 5_000_000


def _write_blocked_sends(sends: list[tuple[int, int, int]], writes: list[tuple[int, int]]) -> list[tuple[int, float]]:
    """``(request_index, lag_ms)`` of sends with the write-blocked signature: lag >= 20 ms and the send
    stamp within 5 ms after the end of a write that began before the send's scheduled time
    (write_start <= scheduled <= write_end <= sent <= write_end + 5 ms). ``sends`` are
    ``(request_index, scheduled_ns, sent_ns)``; ``writes`` are ``(start_ns, end_ns)``."""
    flagged: list[tuple[int, float]] = []
    for idx, due_ns, sent_ns in sends:
        lag_ms = (sent_ns - due_ns) / 1e6
        if lag_ms >= BLOCKED_MIN_LAG_MS and any(
            start <= due_ns <= end <= sent_ns <= end + BLOCKED_AFTER_END_NS for start, end in writes
        ):
            flagged.append((idx, lag_ms))
    return flagged


def _lag_during_vs_outside_writes(sends: list[tuple[int, int, int]],
                                  writes: list[tuple[int, int]]) -> dict[str, float | None]:
    """Diagnostic only: the largest lag of sends stamped during a write and outside every write."""
    during = [(s - d) / 1e6 for _i, d, s in sends if any(a <= s <= b for a, b in writes)]
    outside = [(s - d) / 1e6 for _i, d, s in sends if not any(a <= s <= b for a, b in writes)]
    return {"max_lag_ms_during_writes": max(during, default=None), "sends_during_writes": len(during),
            "max_lag_ms_outside_writes": max(outside, default=None)}


def test_write_blocked_signature_checker() -> None:
    """Self-test of the T-D4.1 checker on synthetic data (ruling 2026-11-30)."""
    ms = 1_000_000
    writes = [(1_000 * ms, 1_110 * ms)]  # one 110 ms write
    blocked = (1, 1_051 * ms, 1_111 * ms)  # due during the write, left 1 ms after its end: lag 60 ms
    inside = (2, 1_060 * ms, 1_060 * ms + 1_200_000)  # left during the write, 1.2 ms late
    stalled = (3, 2_000 * ms, 2_127 * ms)  # 127 ms late, no write ends near it
    assert _write_blocked_sends([blocked, inside, stalled], writes) == [(1, 60.0)]
    assert _write_blocked_sends([inside, stalled], writes) == []


def _write_intervals(campaign_dir: Path, run_id: str) -> list[tuple[int, int]]:
    """(start_ns, end_ns) of every record write in the run (run-timings ``persist.calls``: writer and
    persist_now writes, perf_counter_ns, the clock of client_send_ns)."""
    timings = json.loads((campaign_dir / "raw" / run_id / "run-timings.json").read_text("utf-8"))
    persist = timings["persist"]
    assert persist["dropped_count"] == 0, run_id
    return [(int(start), int(start) + int(duration)) for start, duration in persist["calls"]]


def _assert_tracer_live(tracer: BlockingCallTracer, spy: _RunSpy) -> None:
    """Positive control (Task 3 review, I1): the tracer saw the run, and the lock check works on the
    run's real locks, so an empty violation list is not an artefact of a dead tracer or hook."""
    events = tracer.snapshot()
    assert events, "the tracer recorded nothing"
    assert any(e.call == "time.sleep" and e.in_function("wait_until_send_time") for e in events), \
        "no gate wait was recorded"
    writer_writes = [e for e in events if e.call in {"os.replace", "Path.write_text"}
                     and e.thread_name.startswith("paper1-budget-writer")]
    assert writer_writes, "no record write was recorded on the writer thread"
    rt = spy.runtime
    assert rt is not None and rt._state_lock_for_tests is not None, "the state_lock test hook is not set"
    # no recorded call legitimately held a lock (that is the assertion of the tests), so the held-lock
    # check is exercised directly on the run's own locks
    assert tracer.held_locks_now() == ()
    with rt._state_lock_for_tests:
        assert tracer.held_locks_now() == ("state_lock",)
    with rt.watchdog._lock:
        assert tracer.held_locks_now() == ("watchdog",)


def test_tracer_records_calls_and_the_locks_held(tmp_path: Path) -> None:
    """Self-test of the tracer: a wrapped call is recorded once, with the lock its thread held."""
    lock = threading.RLock()
    real_sleep, real_write_text = time.sleep, Path.write_text
    with BlockingCallTracer(lambda: [("state_lock", lock), ("absent", None)]) as tracer:
        (tmp_path / "a.txt").write_text("x", encoding="utf-8")  # Path.write_text -> Path.open: one event
        with lock:
            time.sleep(0)
    mine = [e for e in tracer.snapshot() if e.thread_id == threading.get_ident()]  # not a lingering writer
    assert [(e.call, e.held_locks) for e in mine] == [
        ("Path.write_text", ()), ("time.sleep", ("state_lock",))]
    assert time.sleep is real_sleep and Path.write_text is real_write_text  # restored on exit
    before = len(tracer.snapshot())
    time.sleep(0)
    assert len(tracer.snapshot()) == before  # nothing recorded after exit


def test_slow_write_does_not_delay_sends(tmp_path: Path, monkeypatch) -> None:
    """T-D4.1: with the write slowed by 100 ms, every request reaches its gate in time and no send has
    the write-blocked signature (every platform); on Linux the dispatch lag p99 also stays below 1 ms in
    every run (4.3, 4.6 and 6.7 req/s)."""
    _slow_the_write(monkeypatch)
    campaign_dir, chosen, _engine, collect = _collect_three_runs(tmp_path, attempts=110)
    assert collect() == 0
    report = {}
    diagnostics: dict[str, dict[str, float | None]] = {}
    for run_id in chosen:
        outcome = _outcome(campaign_dir, run_id)
        lags = _lags_ms(outcome)
        assert len(lags) == 110
        report[run_id] = (outcome["send_pacing"]["late_at_gate"], quantile_higher(lags, 0.99))
        writes = _write_intervals(campaign_dir, run_id)
        assert len(writes) >= 3, run_id  # the writer wrote during the run: the check below is not empty
        origin = outcome["measurement_origin_ns"]
        sends = [(int(o["request_index"]), origin + round(o["scheduled_offset_s"] * 1e9), int(o["client_send_ns"]))
                 for o in outcome["observations"]]
        diagnostics[run_id] = _lag_during_vs_outside_writes(sends, writes)
        # non-vacuity: at least one send was due while a write was in progress, so the check had a case
        assert any(start <= due <= end for _i, due, _s in sends for start, end in writes), run_id
        blocked = _write_blocked_sends(sends, writes)
        assert not blocked, (run_id, blocked)
    print(f"T-D4.1 (late_at_gate, lag p99 ms) per run: {report}")  # recorded on every platform
    print(f"T-D4.1 lag during vs outside writes (diagnostic only): {diagnostics}")
    assert all(late == 0 for late, _p99 in report.values()), report
    if LAG_P99_LIMIT_MS is not None:
        assert all(p99 < LAG_P99_LIMIT_MS for _late, p99 in report.values()), report


def test_no_blocking_call_between_handover_and_send(tmp_path: Path, monkeypatch) -> None:
    """T-D4.2: no wrapped call between a request's hand-over and its send (except the gate's own wait),
    and no wrapped call with state_lock or the watchdog lock held while the requests run (O1)."""
    _slow_the_write(monkeypatch)  # a write in progress would be seen on the request path if it were there
    campaign_dir, chosen, _engine, collect = _collect_three_runs(tmp_path, attempts=30)
    spy = _RunSpy(monkeypatch)
    with BlockingCallTracer(spy.locks) as tracer:
        assert collect() == 0
    _assert_tracer_live(tracer, spy)
    for run_id in chosen:
        found, checked = _window_violations(tracer, spy, campaign_dir, run_id)
        assert checked == 30
        assert not found, (run_id, len(found), _describe(found))
        observations = _outcome(campaign_dir, run_id)["observations"]
        start_ns = min(_gate_rows(campaign_dir, run_id).values())
        end_ns = max(int(o["completion_ns"]) for o in observations)
        under = tracer.under_locks(start_ns=start_ns, end_ns=end_ns)
        assert not under, (run_id, len(under), _describe(under))


class _FaultyEngine(FakeEngine):
    """The rehearsal engine with O2 faults chosen per request by the dispatcher wrapper (thread-local)."""

    fault = threading.local()

    async def generate(self, spec: Any) -> BackendResult:
        result = await super().generate(spec)
        kind = getattr(self.fault, "kind", None)
        if kind == "http_error":
            return dataclasses.replace(result, request_status=RequestStatus.HTTP_ERROR, error_type="HTTP_500",
                                       content="", input_tokens=None, output_tokens_actual=None,
                                       finish_reason=None, raw_usage=None)
        if kind == "usage_missing":
            return dataclasses.replace(result, input_tokens=None, output_tokens_actual=None, raw_usage=None)
        if kind == "short_fixed":
            short = int(result.output_tokens_actual or 1) - 1
            return dataclasses.replace(result, output_tokens_actual=short, raw_usage={
                "prompt_tokens": 48, "completion_tokens": short, "total_tokens": 48 + short})
        return result


# request index -> outcome driven (O2 by the engine; O3 by the dispatcher, which the stream backend
# cannot produce: the production dispatcher marks a request sent before the backend is called)
_FAULTS = {1: "http_error", 2: "usage_missing", 3: "short_fixed", 4: "timeout_not_sent", 5: "timeout_engine_stopped"}


def test_outcomes_o2_o3_hold_no_lock_across_io(tmp_path: Path, monkeypatch) -> None:
    """O2 (HTTP error, usage missing, short FIXED_LENGTH) and O3 (client timeout not sent, or with the
    engine already stopped): the run goes on to COMPLETE and no wrapped call runs under the locks."""
    seeded, campaign_dir, _toml, runs, hooks, trace_path = seat_and_freeze(tmp_path, attempts=16)
    open_loop = next(r.run_id for r in runs if r.rho_nominal is not None)
    fixed = next(r.run_id for r in runs if "FIXED_LENGTH" in str(r.run_id))
    config_path = campaign_dir / "manifest" / "runtime-config.json"
    config = json.loads(config_path.read_text("utf-8"))
    config.update(run_ids=[open_loop, fixed], attempt_budget_override=16, completion_target_override=10)
    config_path.write_text(json.dumps(config), encoding="utf-8")
    engine = _FaultyEngine(trace_path)
    all_hooks = collect_hooks(seeded, campaign_dir, runs, hooks, engine, SamplerLog())

    real_build = NvidiaRuntime._build_stream_dispatcher

    def build(rt):
        dispatch = real_build(rt)

        def faulty(run_plan, req_idx, timeout_s):
            kind = _FAULTS.get(int(req_idx))
            _FaultyEngine.fault.kind = kind
            try:
                resp = dict(dispatch(run_plan, req_idx, timeout_s))
            finally:
                _FaultyEngine.fault.kind = None
            # O3: the response is replaced by the client-timeout result. The engine still served the
            # request, so the admission trace has its events and the run's evidence joins.
            if kind == "timeout_not_sent":
                return {**resp, "completed": False, "transport_completed": False, "timed_out": True,
                        "request_sent": False}
            if kind == "timeout_engine_stopped":
                return {**resp, "completed": False, "transport_completed": False, "timed_out": True,
                        "request_sent": True, "engine_stopped_confirmed": True}
            return resp

        return faulty

    monkeypatch.setattr(NvidiaRuntime, "_build_stream_dispatcher", build)
    spy = _RunSpy(monkeypatch)
    argv = ["collect", "--campaign", PILOT, "--root", str(seeded.root), "--manifest", str(campaign_dir / "main.json")]
    with BlockingCallTracer(spy.locks) as tracer:
        cmds.campaign_main(argv, runtime_hooks=all_hooks)
    _assert_tracer_live(tracer, spy)
    for run_id in (open_loop, fixed):
        result = spy.results[run_id]
        # the request loop went on to the last attempt: no outcome set abort_event
        assert result["timed_out_count"] == 2 and result["attempted_count"] == 16, run_id
        assert result["completed_count"] >= 10 and not result["unsafe_unconfirmed_stop"], run_id
    assert (spy.results[open_loop]["status"], spy.results[open_loop]["reason"]) == ("COMPLETE", "OK")
    # The short FIXED_LENGTH request is a completed request with a shortfall: the loop goes on (O2), and
    # after the loop the admission join does not qualify it (FIXED_LENGTH_SHORTFALL), so this run ends
    # FAILED there, as it does today. That is the evidence layer, after the request path.
    # Pins current post-loop join behaviour; update if the join is relaxed (reported to the reviewer 2026-11-30).
    assert (spy.results[fixed]["status"], spy.results[fixed]["reason"]) == ("FAILED", "ADMISSION_TRACE_INVALID")
    # HTTP error and missing usage come back from the stream dispatcher as not completed (cancelled);
    # the short FIXED_LENGTH one is counted as such (on the NATURAL_EOS run it is a valid answer)
    assert spy.results[open_loop]["cancelled_count"] == 2 and spy.results[open_loop]["completed_count"] == 12
    assert spy.results[fixed]["cancelled_count"] == 3 and spy.results[fixed]["fixed_length_incomplete_count"] == 1
    under = tracer.under_locks()
    assert not under, (len(under), _describe(under))


class _ServiceTimeEngine(FakeEngine):
    """The rehearsal engine with a fixed 50 ms service time after the send (closed-loop throughput)."""

    async def generate(self, spec: Any) -> BackendResult:
        result = await super().generate(spec)
        await asyncio.sleep(0.050)
        done_ns = time.perf_counter_ns()
        return dataclasses.replace(result, client_first_token_ns=done_ns, client_received_ns=done_ns)


def _closed_loop_throughput(tmp_path: Path) -> float:
    seeded, campaign_dir, _toml, runs, hooks, trace_path = seat_and_freeze(tmp_path, attempts=960)
    k16 = next(r.run_id for r in runs if "-K16-" in str(r.run_id))
    config_path = campaign_dir / "manifest" / "runtime-config.json"
    config = json.loads(config_path.read_text("utf-8"))
    config["run_ids"] = [k16]
    config_path.write_text(json.dumps(config), encoding="utf-8")
    engine = _ServiceTimeEngine(trace_path)
    all_hooks = collect_hooks(seeded, campaign_dir, runs, hooks, engine, SamplerLog())
    argv = ["collect", "--campaign", PILOT, "--root", str(seeded.root), "--manifest", str(campaign_dir / "main.json")]
    assert cmds.campaign_main(argv, runtime_hooks=all_hooks) == 0
    observations = _outcome(campaign_dir, k16)["observations"]
    assert len(observations) == 960 and all(o["completed"] for o in observations)
    span_s = (max(int(o["completion_ns"]) for o in observations)
              - min(int(o["client_send_ns"]) for o in observations)) / 1e9
    return len(observations) / span_s


def test_closed_loop_ceiling_independent_of_write(tmp_path: Path, monkeypatch) -> None:
    """T-D4.5: closed loop k = 16; throughput with the write slowed to 100 ms is within 5 % of the
    throughput with no slowdown. Final review item 7 (ruling 2026-11-30): the runs are interleaved
    (base, slowed, base, slowed) and the medians compared, so a drift of the machine between two
    single runs is not read as an effect of the write; the 5 % threshold is unchanged."""
    bases: list[float] = []
    slows: list[float] = []
    for i in range(2):
        bases.append(_closed_loop_throughput(tmp_path / f"base{i}"))
        with monkeypatch.context() as mp:
            _slow_the_write(mp)
            slows.append(_closed_loop_throughput(tmp_path / f"slowed{i}"))
    base, slowed = statistics.median(bases), statistics.median(slows)
    assert abs(slowed - base) <= 0.05 * base, {"base_req_s": bases, "slowed_req_s": slows}
