"""D4 writer module (note 2026-11-28 §3.2, §3.3): BudgetRecordWriter.

Times are scaled down from the note (interval 0.05-0.2 s instead of 1.0 s, a 2 s stuck write instead
of 40 s). Every wait is bounded and every writer is stopped in a ``finally``.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable

import pytest

from paper1.budget_writer import PERSIST_INTERVAL_S, BudgetRecordWriter


class FakeWrite:
    """A ``write_once`` that records (start, end, thread) per call and can sleep or raise."""

    def __init__(self, behaviour: Callable[[int], None] | None = None) -> None:
        self._behaviour = behaviour
        self._lock = threading.Lock()
        self.calls: list[tuple[float, float, int]] = []
        self.started = threading.Event()
        self.ok = 0

    def __call__(self) -> None:
        start = time.monotonic()
        self.started.set()
        with self._lock:
            index = len(self.calls) + 1
        try:
            if self._behaviour is not None:
                self._behaviour(index)
            self.ok += 1
        finally:
            with self._lock:
                self.calls.append((start, time.monotonic(), threading.get_ident()))


def _wait_until(predicate: Callable[[], bool], timeout_s: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return predicate()


def test_interval_constant_is_the_signed_value() -> None:
    assert PERSIST_INTERVAL_S == 1.0


def test_mark_dirty_never_blocks() -> None:
    fake = FakeWrite(lambda _i: time.sleep(0.5))
    writer = BudgetRecordWriter(fake, interval_s=0.05)
    writer.start()
    try:
        writer.mark_dirty()
        assert fake.started.wait(2.0)
        t0 = time.perf_counter()
        for _ in range(1000):
            writer.mark_dirty()
        assert time.perf_counter() - t0 < 0.1
    finally:
        writer.stop(final_write=False)


def test_writer_coalesces_and_respects_interval() -> None:
    fake = FakeWrite()
    writer = BudgetRecordWriter(fake, interval_s=0.2)
    t0 = time.perf_counter()
    writer.start()
    try:
        for _ in range(100):
            writer.mark_dirty()
            time.sleep(0.01)
        time.sleep(0.3)
        stats = writer.stats()
        elapsed = time.perf_counter() - t0
    finally:
        writer.stop(final_write=False)
    # final review item 7: the upper bound follows the measured elapsed time (a slow machine sleeps
    # longer than 0.01 s per step), at most one write per interval plus the first
    assert 4 <= stats["writes"] <= math.ceil(elapsed / 0.2) + 1, (stats["writes"], elapsed)
    assert stats["writes_coalesced"] > 0
    assert all(kind == "writer" for _s, _d, kind in stats["durations_ns"])


def test_write_now_waits_for_a_write_started_after_the_call() -> None:
    fake = FakeWrite(lambda i: time.sleep(0.3) if i == 1 else None)
    writer = BudgetRecordWriter(fake, interval_s=0.05)
    writer.start()
    try:
        writer.mark_dirty()
        assert fake.started.wait(2.0)
        t_call = time.monotonic()
        writer.write_now(timeout_s=5.0)
        t_return = time.monotonic()
    finally:
        writer.stop(final_write=False)
    first_start, first_end, _ = fake.calls[0]
    assert first_start < t_call < first_end  # the call came while write 1 was running
    later = [(s, e) for s, e, _ in fake.calls if s > t_call]
    assert later, "no write started after the call"
    assert later[0][1] <= t_return
    assert any(kind == "now" for _s, _d, kind in writer.stats()["durations_ns"])


def test_writes_are_serialized_and_never_go_backwards() -> None:
    counter_lock = threading.Lock()
    counter = [0]
    persisted: list[int] = []
    in_write = threading.Lock()
    overlaps = [0]

    def write_once() -> None:
        if not in_write.acquire(blocking=False):
            overlaps[0] += 1
            return
        try:
            with counter_lock:
                value = counter[0]
            time.sleep(0.002)
            persisted.append(value)
        finally:
            in_write.release()

    writer = BudgetRecordWriter(write_once, interval_s=0.05)
    writer.start()
    errors: list[BaseException] = []

    def worker(n: int) -> None:
        try:
            for i in range(25):
                with counter_lock:
                    counter[0] += 1
                if (i + n) % 3 == 0:
                    writer.write_now(timeout_s=5.0)
                else:
                    writer.mark_dirty()
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join(10.0)
        assert not any(t.is_alive() for t in threads)
        writer.write_now(timeout_s=5.0)
    finally:
        writer.stop(final_write=False)
    assert errors == []
    assert overlaps[0] == 0
    assert persisted == sorted(persisted)
    assert persisted[-1] == 8 * 25


def test_writer_retries_after_write_error() -> None:
    def behaviour(i: int) -> None:
        if i <= 3:
            raise OSError(f"disk error {i}")

    fake = FakeWrite(behaviour)
    writer = BudgetRecordWriter(fake, interval_s=0.05)
    writer.start()
    try:
        writer.mark_dirty()  # never raises, whatever the write does
        assert _wait_until(lambda: fake.ok >= 1)
        time.sleep(0.2)  # four intervals: a dirty record would be written again
        stats = writer.stats()
        calls = len(fake.calls)
        writer.mark_dirty()
    finally:
        writer.stop(final_write=False)
    assert calls == 4  # three failures, one success, then clean: no further write
    assert stats["writer_errors"] == 3
    assert stats["writes"] == 1
    assert "disk error 1" in stats["writer_error_first"]
    assert "disk error 3" in stats["writer_error_last"]
    assert stats["writer_error_first"].startswith("OSError")


def test_write_now_raises_the_error_of_its_write() -> None:
    fail = threading.Event()

    def behaviour(_i: int) -> None:
        if fail.is_set():
            raise OSError("no space left")

    fake = FakeWrite(behaviour)
    writer = BudgetRecordWriter(fake, interval_s=10.0)
    writer.start()
    try:
        writer.write_now(timeout_s=5.0)
        fail.set()
        with pytest.raises(OSError, match="no space left"):
            writer.write_now(timeout_s=5.0)
        fail.clear()
        writer.write_now(timeout_s=5.0)
    finally:
        writer.stop(final_write=False)
    assert writer.stats()["writer_errors"] == 1


def test_write_now_waits_for_a_write_in_flight_past_its_timeout() -> None:
    """Fix round 1, I1 (note §3.3): a slow write in flight is waited for (bounded by that write), not
    turned into a TimeoutError; a filesystem that stays down still blocks the synchronous caller."""
    release = threading.Event()
    fake = FakeWrite(lambda i: release.wait(2.0) if i == 1 else None)
    writer = BudgetRecordWriter(fake, interval_s=0.05)
    writer.start()
    try:
        writer.mark_dirty()
        assert fake.started.wait(2.0)
        t0 = time.monotonic()
        writer.write_now(timeout_s=0.5)  # write 1 blocks ~2 s, then write 2 (ours) runs
        waited = time.monotonic() - t0
    finally:
        release.set()
        writer.stop(final_write=False)
    assert waited >= 1.0
    assert len(fake.calls) == 2


def test_write_now_times_out_loudly_on_a_stuck_hand_off() -> None:
    """The timeout still applies when the thread is alive, nothing is in flight and our write never
    starts (a genuinely stuck hand-off)."""
    fake = FakeWrite()
    writer = BudgetRecordWriter(fake, interval_s=0.05)
    stuck = threading.Event()
    writer._next_write_kind = lambda: (stuck.wait(5.0), None)[1]  # type: ignore[method-assign]
    writer.start()
    try:
        t0 = time.monotonic()
        with pytest.raises(TimeoutError):
            writer.write_now(timeout_s=0.2)
        assert time.monotonic() - t0 < 2.0
        assert fake.calls == []
    finally:
        stuck.set()
        writer.stop(final_write=False)


def test_finalizer_stop_never_blocks_on_the_condition() -> None:
    """Fix round 1, M1: the GC finalizer may run on the writer thread while it holds ``_cond``."""
    writer = BudgetRecordWriter(FakeWrite(), interval_s=0.05)
    writer.start()
    done = threading.Event()
    with writer._cond:  # simulate the finalizer running while _cond is held
        t = threading.Thread(target=lambda: (writer.request_stop_nowait(), done.set()))
        t.start()
        assert done.wait(1.0), "request_stop_nowait blocked on _cond"
    t.join(1.0)
    assert _wait_until(lambda: not (writer._thread and writer._thread.is_alive()), 3.0)


def test_base_exception_in_caller_write_is_not_a_writer_error() -> None:
    """Fix round 1, M5: KeyboardInterrupt (SignalTerminated) is re-raised, not counted."""
    writer = BudgetRecordWriter(FakeWrite(lambda _i: (_ for _ in ()).throw(KeyboardInterrupt())), interval_s=0.05)
    with pytest.raises(KeyboardInterrupt):
        writer.write_now(timeout_s=1.0)  # never started: written in the caller
    stats = writer.stats()
    assert stats["writer_errors"] == 0 and stats["writer_error_first"] is None


class _BadStr(Exception):
    def __str__(self) -> str:
        raise ValueError("no str")


def test_error_whose_str_raises_is_counted_by_type_name() -> None:
    """Fix round 1, P1: the bookkeeping never escapes, so write_now never waits on a lost sequence."""
    fail = threading.Event()
    fail.set()

    def behaviour(_i: int) -> None:
        if fail.is_set():
            raise _BadStr()

    fake = FakeWrite(behaviour)
    writer = BudgetRecordWriter(fake, interval_s=10.0)
    writer.start()
    try:
        with pytest.raises(_BadStr):
            writer.write_now(timeout_s=2.0)
        fail.clear()
        writer.write_now(timeout_s=2.0)
        assert writer.is_alive()
    finally:
        writer.stop(final_write=False)
    stats = writer.stats()
    assert stats["writer_errors"] == 1 and stats["writer_error_first"] == "_BadStr"


def test_run_outer_except_counts_a_scheduling_clock_error() -> None:
    """Parked P2: a clock error in the writer's scheduling (``_next_write_kind``, outside a write) is
    counted, the thread survives and the next write succeeds."""
    calls = {"writer_thread": 0}
    raised = threading.Event()

    def clock() -> int:
        if threading.current_thread().name == "paper1-budget-writer":
            calls["writer_thread"] += 1
            # calls 1 and 2 time the first write; call 3 is _next_write_kind's scheduling read
            if calls["writer_thread"] == 3 and not raised.is_set():
                raised.set()
                raise RuntimeError("scheduling clock broke")
        return time.monotonic_ns()

    fake = FakeWrite()
    writer = BudgetRecordWriter(fake, interval_s=0.05, clock=clock)
    writer.start()
    try:
        writer.mark_dirty()
        assert _wait_until(lambda: fake.ok >= 1)
        writer.mark_dirty()
        assert _wait_until(raised.is_set)
        assert _wait_until(lambda: fake.ok >= 2), "the write after the error never happened"
        assert writer.is_alive()
        stats = writer.stats()
    finally:
        writer.stop(final_write=False)
    assert stats["writer_errors"] == 1
    assert stats["writer_error_first"] == "RuntimeError: scheduling clock broke"
    assert stats["writer_dead"] == 0


def test_dead_writer_falls_back_to_caller() -> None:
    fake = FakeWrite()
    writer = BudgetRecordWriter(fake, interval_s=0.05)
    writer._run = lambda: None  # type: ignore[method-assign]  # the thread ends with no stop request
    writer.start()
    assert _wait_until(lambda: not writer.is_alive())
    writer.write_now(timeout_s=5.0)
    stats = writer.stats()
    assert len(fake.calls) == 1
    assert fake.calls[0][2] == threading.get_ident()
    assert stats["writer_dead"] == 1
    assert [kind for _s, _d, kind in stats["durations_ns"]] == ["now_in_caller"]


def test_stopped_writer_is_not_counted_dead() -> None:
    fake = FakeWrite()
    writer = BudgetRecordWriter(fake, interval_s=0.05)
    writer.start()
    writer.stop(final_write=True)
    assert not writer.is_alive()
    writer.mark_dirty()
    writer.write_now(timeout_s=5.0)  # a late persist_now is still durable, written in the caller
    stats = writer.stats()
    assert stats["writer_dead"] == 0
    assert len(fake.calls) == 2
    assert fake.calls[-1][2] == threading.get_ident()
    assert stats["durations_ns"][-1][2] == "now_in_caller"


def test_writer_survives_a_clock_error_outside_write_once() -> None:
    raised = threading.Event()

    def clock() -> int:
        if threading.current_thread().name == "paper1-budget-writer" and not raised.is_set():
            raised.set()
            raise RuntimeError("clock broke")
        return time.monotonic_ns()

    fake = FakeWrite()
    writer = BudgetRecordWriter(fake, interval_s=0.05, clock=clock)
    writer.start()
    try:
        writer.mark_dirty()
        assert _wait_until(lambda: fake.ok >= 1)
        assert writer.is_alive()
        stats = writer.stats()
        writer.write_now(timeout_s=5.0)  # still served by the thread
    finally:
        writer.stop(final_write=False)
    assert raised.is_set()
    assert stats["writer_errors"] == 1
    assert stats["writer_error_first"] == "RuntimeError: clock broke"
    assert stats["writer_dead"] == 0
    assert stats["writes"] == 1
    assert fake.calls[-1][2] != threading.get_ident()


def test_never_started_writer_falls_back_to_caller() -> None:
    fake = FakeWrite()
    writer = BudgetRecordWriter(fake, interval_s=0.05)
    writer.mark_dirty()
    writer.write_now(timeout_s=5.0)
    assert len(fake.calls) == 1
    assert fake.calls[0][2] == threading.get_ident()
    assert writer.stats()["writer_dead"] == 1  # mark_dirty and the fallback: one dead writer


def test_record_age_is_reported_while_a_write_is_stuck() -> None:
    release = threading.Event()
    fake = FakeWrite(lambda _i: release.wait(2.0))
    writer = BudgetRecordWriter(fake, interval_s=0.05)
    writer.start()
    try:
        writer.mark_dirty()
        assert fake.started.wait(2.0)
        time.sleep(1.6)
        stats = writer.drain_stats()
    finally:
        release.set()
        writer.stop(final_write=False)
    assert stats["record_age_max_ms"] >= 1500
    assert stats["writes"] == 0


def test_drain_stats_resets_counters() -> None:
    fake = FakeWrite()
    writer = BudgetRecordWriter(fake, interval_s=0.05)
    writer.start()
    try:
        writer.write_now(timeout_s=5.0)
        first = writer.drain_stats()
        second = writer.stats()
    finally:
        writer.stop(final_write=False)
    assert first["writes"] == 1 and len(first["durations_ns"]) == 1
    assert second["writes"] == 0 and second["durations_ns"] == []
    assert second["writer_error_first"] is None


def test_stop_does_a_final_write() -> None:
    fake = FakeWrite()
    writer = BudgetRecordWriter(fake, interval_s=10.0)
    writer.start()
    writer.write_now(timeout_s=5.0)  # starts the 10 s interval: mark_dirty alone will not write
    writer.mark_dirty()
    before = len(fake.calls)
    writer.stop(final_write=True)
    assert len(fake.calls) == before + 1
    assert not writer.is_alive()
