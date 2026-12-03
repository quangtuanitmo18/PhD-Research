"""D4 R2: the closed-loop stop predicate of the qualification reads memory only (erratum 2026-11-30 §2).

``TraceTailStop`` was called under ``next_idx_lock`` before each slot's claim and read the admission
trace there: file I/O under a lock between a completion and the next send (R-D4.1, closed-loop clause).
A poller thread now reads the trace at ``TRACE_POLL_INTERVAL_S``; the predicate compares the last
published D16 with the target. The guard on the slot path is ``tests/test_d4_r3_sweep.py``
(qualification closed loop); here:

- (b) the closed-loop ceiling of the qualification runner does not depend on the trace read: with the
  read slowed to 100 ms it is within 5 % of the unslowed run (interleaved, medians, as T-D4.5);
- (c) the stop still fires, late by at most the interval: the attempts sent after the moment the live
  D16 reached n are bounded by interval x observed rate + slack;
- the poller's lifecycle: started and joined with the run, a final read at the end, read errors counted
  as before, any other error surfaced.
"""

from __future__ import annotations

import json
import math
import statistics
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from paper1 import nvidia_capacity_qualification as cq
from tests.d4_tracer import BlockingCallTracer
from tests.test_nvidia_capacity_closed_loop import (
    CLOCK,
    ConcurrentFakeEngine,
    _capacity,
    _drain_runner,
    _run_estimate,
    _seat,
)

READ_DELAY_S = 0.100  # erratum §2: the trace read slowed to 100 ms
POLL_INTERVAL_S = getattr(cq, "TRACE_POLL_INTERVAL_S", 0.0)


def _qualify(tmp_path: Path, *, completions: int, service_s: float) -> tuple[dict[str, Any], Path]:
    trace = tmp_path / "condition-c-admission.jsonl"
    rt_cfg = {
        "capacity_qualification_replicates": 1, "capacity_qualification_completions": completions,
        "clock_domain_id": CLOCK, "client_clock_domain_id": CLOCK, "c_admission_log_path": str(trace),
        "a_source_manifest": {"core.py": "a" * 64}, "b_source_manifest": {"core.py": "b" * 64},
        "c_source_manifest": {"core.py": "b" * 64},
    }
    seeded, campaign_dir, toml, auth = _seat(tmp_path, rt_cfg=rt_cfg)
    engine = ConcurrentFakeEngine(trace, service_s=service_s)
    _run_estimate(
        seeded, campaign_dir, toml, auth,
        capacity_qualification_backends={"main7b": engine}, drain_runner=_drain_runner,
        release_manifest=seeded.fix.release_path, client_clock_domain_probe=lambda: CLOCK,
    )
    return _capacity(campaign_dir), campaign_dir / "qualification" / "capacity-cl" / "main7b" / "rep1"


def _observations(rep_dir: Path) -> list[dict[str, Any]]:
    return json.loads((rep_dir / "observations.json").read_text("utf-8"))["observations"]


def _throughput(rep_dir: Path) -> float:
    obs = [o for o in _observations(rep_dir) if o.get("completed")]
    span_s = (max(int(o["completion_ns"]) for o in obs) - min(int(o["client_send_ns"]) for o in obs)) / 1e9
    return len(obs) / span_s


def _slow_the_read(mp: Any) -> None:
    real = cq.TraceTailStop._poll

    def slow(self):
        time.sleep(READ_DELAY_S)
        return real(self)

    mp.setattr(cq.TraceTailStop, "_poll", slow)


def test_poll_interval_is_set() -> None:
    assert POLL_INTERVAL_S == 0.02


def test_qualification_ceiling_independent_of_the_trace_read(tmp_path: Path, monkeypatch) -> None:
    """(b): closed loop k = 16 of the qualification runner; throughput with the trace read slowed to
    100 ms is within 5 % of the unslowed run (base, slowed, base, slowed; medians compared)."""
    bases: list[float] = []
    slows: list[float] = []
    for i in range(2):
        _cap, rep = _qualify(tmp_path / f"base{i}", completions=400, service_s=0.05)
        bases.append(_throughput(rep))
        with monkeypatch.context() as mp:
            _slow_the_read(mp)
            _cap, rep = _qualify(tmp_path / f"slowed{i}", completions=400, service_s=0.05)
            slows.append(_throughput(rep))
    base, slowed = statistics.median(bases), statistics.median(slows)
    print(f"R2 (b) qualification ceiling req/s: base {bases}, slowed {slows}")
    assert abs(slowed - base) <= 0.05 * base, {"base_req_s": bases, "slowed_req_s": slows}


def _crossing_ns(rep_dir: Path, target: int) -> int:
    """The trace time at which the live D16 (LiveD16Counter, the predicate's counter) reached ``target``."""
    counter = cq.LiveD16Counter()
    for line in (rep_dir / "evidence" / "admission-trace.jsonl").read_bytes().splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        counter.feed(event)
        if counter.d16 >= target:
            return int(event["monotonic_ns"])
    raise AssertionError("the live D16 never reached the target in the run's trace")


# K5 (2026-12-02): local disk. The fake engine appended its admission trace to tmp_path under its own lock on
# every request; on a slow disk that bounded the fake server, not the client (K4). Since the ruling of 2026-12-03
# the fake engine writes through a writer thread (tests/test_nvidia_capacity_closed_loop.py); the marker stays.
@pytest.mark.basetemp_disk("local")
def test_the_stop_fires_late_by_at_most_the_interval(tmp_path: Path) -> None:
    """(c): the run stops at D16 = n (not at its budget); the attempts sent after the moment the live D16
    reached n are at most interval x observed rate, plus one claim in progress per slot (k = 16)."""
    n = 400
    cap, rep = _qualify(tmp_path, completions=n, service_s=0.05)
    entry = cap["replicates"][0]
    assert entry["stopped_early"] is True and entry["attempted_requests"] < cq.qualification_attempt_budget(n)
    assert n <= entry["d16"]
    obs = _observations(rep)
    sends = sorted(int(o["client_send_ns"]) for o in obs)
    rate = (len(sends) - 1) / ((sends[-1] - sends[0]) / 1e9)
    crossing = _crossing_ns(rep, n)
    late = sum(1 for s in sends if s > crossing)
    bound = math.ceil(rate * POLL_INTERVAL_S) + cq.QUALIFICATION_K
    print(f"R2 (c) rate {rate:.1f} req/s, interval {POLL_INTERVAL_S} s, sent after the crossing {late}, "
          f"bound {bound}, d16 {entry['d16']}, attempted {entry['attempted_requests']}")
    assert late <= bound, {"late": late, "bound": bound, "rate": rate}


# ---- the poller ------------------------------------------------------------------------------------


def _completion_rows(count: int, *, k: int = 16) -> list[dict[str, Any]]:
    """k requests scheduled, then ``count`` steps that each complete one and schedule the next, so k run
    before every completion (the first ``QUALIFICATION_SKIP_COMPLETIONS`` are outside the window)."""
    rows = [{"monotonic_ns": 0, "event_kind": "FIRST_SCHEDULED", "engine_request_id": f"e{i}"} for i in range(k)]
    for i in range(count):
        rows.append({"monotonic_ns": i + 1, "event_kind": "COMPLETED", "engine_request_id": f"e{i}"})
        rows.append({"monotonic_ns": i + 1, "event_kind": "FIRST_SCHEDULED", "engine_request_id": f"e{i + k}"})
    return rows


def _live_d16(rows: list[dict[str, Any]]) -> int:
    counter = cq.LiveD16Counter()
    for row in rows:
        counter.feed(row)
    return counter.d16


def _write(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row) + "\n")


def test_the_predicate_reads_memory_only_and_does_not_wait_for_a_slow_read(tmp_path: Path, monkeypatch) -> None:
    trace = tmp_path / "trace.jsonl"
    trace.write_text("", encoding="utf-8")
    stop = cq.TraceTailStop(lambda: {"source_path": str(trace), "byte_offset": 0}, target=1)
    _slow_the_read(monkeypatch)  # every poll now takes 100 ms
    stop.start()
    try:
        time.sleep(0.05)  # the poller is inside a slowed read
        me = threading.get_ident()
        with BlockingCallTracer() as tracer:
            t0 = time.perf_counter()
            for _ in range(200):
                assert stop() is False
            elapsed = time.perf_counter() - t0
        assert [e for e in tracer.snapshot() if e.thread_id == me] == []
        assert elapsed < 0.05, elapsed  # it never waited for the 100 ms read
    finally:
        stop.close()


def test_the_poller_is_joined_with_a_final_read(tmp_path: Path) -> None:
    trace = tmp_path / "trace.jsonl"
    trace.write_text("", encoding="utf-8")
    stop = cq.TraceTailStop(lambda: {"source_path": str(trace), "byte_offset": 0}, target=3,
                            interval_s=60.0)  # the poller would not read again during this test
    before = {t.ident for t in threading.enumerate()}
    stop.start()
    poller = [t for t in threading.enumerate() if t.ident not in before]
    assert len(poller) == 1 and poller[0].daemon
    time.sleep(0.05)  # the first read (empty trace) is done
    rows = _completion_rows(cq.QUALIFICATION_SKIP_COMPLETIONS + 30)
    _write(trace, rows)
    assert stop() is False  # not read yet: the next read is 60 s away
    stop.close()
    assert not poller[0].is_alive()
    assert stop.counter.d16 == _live_d16(rows) >= 1  # the final read saw every row written before close
    assert stop.read_errors == 0
    stop.close()  # idempotent


def test_read_errors_are_counted_and_keep_the_run_going(tmp_path: Path) -> None:
    stop = cq.TraceTailStop(lambda: {"source_path": str(tmp_path / "missing.jsonl"), "byte_offset": 0}, target=1,
                            interval_s=0.005)
    stop.start()
    time.sleep(0.05)
    assert stop() is False
    stop.close()
    assert stop.read_errors >= 2  # every poll and the final read failed and were counted


def test_an_unexpected_poller_error_is_surfaced_on_the_slot_path(tmp_path: Path) -> None:
    def broken_mark() -> dict[str, Any]:
        raise RuntimeError("collector broken")

    stop = cq.TraceTailStop(broken_mark, target=1, interval_s=0.005)
    stop.start()
    time.sleep(0.05)
    with pytest.raises(RuntimeError, match="collector broken"):
        stop()
    stop.close()


def test_the_stop_rule_is_unchanged(tmp_path: Path) -> None:
    """Same condition as before: true once the live D16 of the run's segment is at least the target."""
    trace = tmp_path / "trace.jsonl"
    trace.write_text("", encoding="utf-8")
    rows = _completion_rows(cq.QUALIFICATION_SKIP_COMPLETIONS + 40)
    _write(trace, rows)
    d16 = _live_d16(rows)
    assert d16 > 0
    for target, expected in ((d16, True), (d16 + 1, False)):
        stop = cq.TraceTailStop(lambda: {"source_path": str(trace), "byte_offset": 0}, target=target)
        stop.start()
        deadline = time.monotonic() + 2.0
        while stop.counter.d16 < d16 and time.monotonic() < deadline:
            time.sleep(0.005)
        assert stop() is expected
        stop.close()
        assert stop.d16_at_stop == d16


# ---- review round 2 (2026-11-30) -------------------------------------------------------------------


def test_a_signal_during_the_final_read_propagates_unchanged(tmp_path: Path, monkeypatch) -> None:
    """Item 1: the final read runs on the caller's thread; a terminating signal there must reach the
    caller as itself (the controlled 128 + n exit), never be stored and re-raised as RuntimeError."""
    from paper1.nvidia_runtime import SignalTerminated

    trace = tmp_path / "trace.jsonl"
    trace.write_text("", encoding="utf-8")
    real = cq.TraceTailStop._poll
    caller = threading.get_ident()

    def poll(self):
        if threading.get_ident() == caller:
            raise SignalTerminated(15)
        return real(self)

    monkeypatch.setattr(cq.TraceTailStop, "_poll", poll)
    stop = cq.TraceTailStop(lambda: {"source_path": str(trace), "byte_offset": 0}, target=1, interval_s=0.005)
    stop.start()
    time.sleep(0.03)
    with pytest.raises(SignalTerminated):
        stop.close()
    stop.raise_poller_error()  # nothing stored


def test_close_does_not_hang_on_a_blocked_read(tmp_path: Path, monkeypatch, capsys) -> None:
    """Item 2 (signed note §3.3): the join is bounded; on timeout the final read is skipped (it would race
    the poller still inside its read), the flag is set, a warning is written, and live_stop carries the
    flag. A normal close keeps live_stop's key set unchanged."""
    trace = tmp_path / "trace.jsonl"
    trace.write_text("", encoding="utf-8")
    release = threading.Event()
    entered = threading.Event()
    real = cq.TraceTailStop._poll
    calls: list[int] = []

    def blocked(self):
        calls.append(threading.get_ident())
        entered.set()
        release.wait(10.0)
        return real(self)

    monkeypatch.setattr(cq.TraceTailStop, "_poll", blocked)
    stop = cq.TraceTailStop(lambda: {"source_path": str(trace), "byte_offset": 0}, target=1,
                            join_timeout_s=0.2)
    stop.start()
    assert entered.wait(2.0)
    t0 = time.monotonic()
    stop.close()
    elapsed = time.monotonic() - t0
    try:
        assert elapsed < 3.0, elapsed  # 0.2 s timeout; far below the 5 s default, tolerant to load
        assert stop.poller_join_timed_out is True
        assert calls == [calls[0]]  # no final read on the caller's thread
        assert "poller did not stop" in capsys.readouterr().err
        assert cq.live_stop_record(stop) == {"d16_at_stop": 0, "read_errors": 0, "poller_join_timed_out": True}
    finally:
        release.set()


def test_live_stop_record_keeps_its_keys_on_a_normal_close(tmp_path: Path) -> None:
    trace = tmp_path / "trace.jsonl"
    trace.write_text("", encoding="utf-8")
    stop = cq.TraceTailStop(lambda: {"source_path": str(trace), "byte_offset": 0}, target=1)
    stop.start()
    stop.close()
    assert stop.poller_join_timed_out is False
    assert set(cq.live_stop_record(stop)) == {"d16_at_stop", "read_errors"}
