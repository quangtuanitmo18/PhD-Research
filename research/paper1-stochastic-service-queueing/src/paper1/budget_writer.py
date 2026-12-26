"""D4 budget-record writer (signed note 2026-11-28, §3.2 and §3.3).

``BudgetRecordWriter`` takes the budget record's file write off the request path. The owner (the
budget watchdog) passes ``write_once`` = steps 2-4 of note §3.2 (reload, merge and snapshot under the
watchdog lock, write and rename). This class owns step 1 (``_write_lock``) and step 5 (stats).

- ``mark_dirty()`` (``persist_soon``): memory only, never blocks on I/O.
- ``write_now()`` (``persist_now``): returns after a write that STARTED after the call has finished;
  re-raises that write's error. A write in flight is waited for (bounded by that write, note §3.3);
  ``TimeoutError`` only when nothing is in flight and the requested write never starts.
- A dead (or never started) writer thread: ``write_now()`` writes in the calling thread with the
  same procedure and counts ``writer_dead``.

Lock order: ``_write_lock`` may be held while taking ``_cond``; ``_cond`` is never held while
taking ``_write_lock`` or while ``write_once`` runs.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

PERSIST_INTERVAL_S: float = 1.0  # note §3.2, Q3 (signed)

_IDLE_WAIT_S = 1.0  # bounded wait of the writer when nothing is dirty
_LIVENESS_POLL_S = 0.05  # write_now re-checks the writer's liveness at least this often
_STOP_JOIN_TIMEOUT_S = 30.0
_RESULTS_KEPT = 1024

KIND_WRITER = "writer"
KIND_NOW = "now"
KIND_NOW_IN_CALLER = "now_in_caller"


def _describe(exc: BaseException) -> str:
    """``Type: message``; never raises (an exception whose ``__str__`` fails gives its type name)."""
    name = type(exc).__name__
    try:
        return f"{name}: {exc}"
    except Exception:  # noqa: BLE001 - bookkeeping must not escape (fix round 1, P1)
        return name


class BudgetRecordWriter:
    def __init__(
        self,
        write_once: Callable[[], None],
        *,
        interval_s: float = PERSIST_INTERVAL_S,
        clock: Callable[[], int] = time.monotonic_ns,
        name: str = "paper1-budget-writer",
    ) -> None:
        if interval_s <= 0:
            raise ValueError("interval_s must be positive")
        self._write_once = write_once
        self._interval_s = interval_s
        self._interval_ns = int(interval_s * 1_000_000_000)
        self._clock = clock
        self._name = name
        self._write_lock = threading.Lock()  # note §3.2 step 1
        self._cond = threading.Condition(threading.Lock())
        self._thread: threading.Thread | None = None
        self._stop_requested = False
        # State under _cond.
        self._dirty = False
        self._dirty_since_ns: int | None = None
        self._inflight_since_ns: int | None = None
        self._in_flight = False  # a write (any kind) is between its start and its completion
        self._last_attempt_ns: int | None = None
        self._started_seq = 0
        self._completed_seq = 0
        self._want_seq = 0  # write_now asks for a write with seq >= this
        self._results: dict[int, BaseException | None] = {}
        self._dead_noted = False
        self._reset_counters()

    def _reset_counters(self) -> None:
        self._writes = 0
        self._writes_coalesced = 0
        self._writer_errors = 0
        self._writer_error_first: str | None = None
        self._writer_error_last: str | None = None
        self._writer_dead = 0
        self._record_age_max_ns = 0
        self._durations: list[tuple[int, int, str]] = []

    # -- lifecycle -------------------------------------------------------------------------------

    def start(self) -> None:
        with self._cond:
            if self._thread is not None:
                raise RuntimeError("budget writer already started")
            self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
            thread = self._thread
        thread.start()

    def is_alive(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive() and not self._stop_requested

    def _thread_died(self) -> bool:
        """Not alive WITHOUT a stop request: never started, or the thread ended on its own."""
        thread = self._thread
        return not self._stop_requested and (thread is None or not thread.is_alive())

    @property
    def stop_requested(self) -> bool:
        return self._stop_requested

    def request_stop_nowait(self) -> None:
        """Ask the thread to stop without ever blocking (for a GC finalizer, which may run on the
        writer thread while it holds ``_cond``). The thread sees the flag at its next bounded wake."""
        self._stop_requested = True
        if self._cond.acquire(blocking=False):
            try:
                self._cond.notify_all()
            finally:
                self._cond.release()

    def stop(self, *, final_write: bool = True) -> None:
        """Stop the thread; with ``final_write`` do one more write first (``persist_now``)."""
        try:
            if final_write:
                self.write_now()
        finally:
            with self._cond:
                self._stop_requested = True
                self._cond.notify_all()
                thread = self._thread
            if thread is not None and thread is not threading.current_thread():
                thread.join(_STOP_JOIN_TIMEOUT_S)

    # -- persist_soon / persist_now --------------------------------------------------------------

    def mark_dirty(self) -> None:
        """Mark the record dirty. Memory only: no I/O, no wait on ``_write_lock``."""
        died = self._thread_died()
        with self._cond:
            if self._dirty:
                self._writes_coalesced += 1
            else:
                self._dirty = True
                self._dirty_since_ns = self._clock()
                self._cond.notify_all()
            if died:
                self._note_dead_locked()

    def write_now(self, *, timeout_s: float = 30.0) -> None:
        """Return after a write that started after this call has finished; raise its error.

        After ``stop()`` the write runs in the caller (a late ``persist_now`` stays durable) and is
        not counted as ``writer_dead``; a thread that ended without a stop request is.
        """
        if not self.is_alive():
            self._write_in_caller()
            return
        deadline = time.monotonic() + timeout_s
        with self._cond:
            target = self._started_seq + 1
            self._want_seq = max(self._want_seq, target)
            self._cond.notify_all()
            while self._completed_seq < target:
                if not self.is_alive():
                    break
                if self._in_flight:
                    # Note §3.3: a write in flight is waited for (only _write_lock is unbounded); the
                    # timeout covers a stuck hand-off only, so it restarts while writes are running.
                    deadline = time.monotonic() + timeout_s
                    self._cond.wait(_LIVENESS_POLL_S)
                    continue
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(
                        f"budget record write not started within {timeout_s} s with no write in flight"
                    )
                self._cond.wait(min(remaining, _LIVENESS_POLL_S))
            else:
                error = self._results.get(target)
                if error is not None:
                    raise error
                return
        # The thread ended (or was stopped) while we waited: write in the caller.
        self._write_in_caller()

    def _note_dead_locked(self) -> None:
        if not self._dead_noted:  # recorded once per run (reset by drain_stats)
            self._dead_noted = True
            self._writer_dead += 1

    def _write_in_caller(self) -> None:
        if self._thread_died():
            with self._cond:
                self._note_dead_locked()
        error = self._perform_write(KIND_NOW_IN_CALLER)
        if error is not None:
            raise error

    def _note_error_locked(self, error: BaseException) -> None:
        self._writer_errors += 1
        message = _describe(error)
        if self._writer_error_first is None:
            self._writer_error_first = message
        self._writer_error_last = message

    def _keep_dirty_locked(self, since: int | None) -> None:
        if self._dirty and self._dirty_since_ns is not None:
            since = self._dirty_since_ns if since is None else min(since, self._dirty_since_ns)
        self._dirty = True
        self._dirty_since_ns = since

    # -- the write (note §3.2 steps 1 and 5 around write_once = steps 2-4) ---------------------

    def _perform_write(self, kind: str) -> BaseException | None:
        """One write. Returns its error (from ``write_once`` or from the clock), never raises."""
        return self._perform_write_detail(kind)[0]

    def _perform_write_detail(self, kind: str) -> tuple[BaseException | None, bool]:
        """One write: (its error, whether the clock failed). Never raises.

        Every started write is completed in the bookkeeping, so no ``write_now`` waits on it in vain.
        """
        with self._write_lock:
            with self._cond:
                self._started_seq += 1
                seq = self._started_seq
                taken_since = self._dirty_since_ns
                self._dirty = False
                self._dirty_since_ns = None
                self._inflight_since_ns = taken_since
                self._in_flight = True
            start: int | None = None
            end: int | None = None
            error: BaseException | None = None
            clock_failed = False
            try:
                start = self._clock()
                with self._cond:
                    self._last_attempt_ns = start
                try:
                    self._write_once()
                except BaseException as exc:  # noqa: BLE001 - counted, kept dirty, retried (§3.3)
                    error = exc
                end = self._clock()
            except BaseException as exc:  # noqa: BLE001 - clock failure, outside write_once
                error = error if error is not None else exc
                clock_failed = True
            with self._cond:
                self._inflight_since_ns = None
                self._in_flight = False
                if start is not None and end is not None:
                    self._durations.append((start, end - start, kind))
                if error is None:
                    self._writes += 1
                    if taken_since is not None and end is not None:
                        self._record_age_max_ns = max(self._record_age_max_ns, end - taken_since)
                else:
                    if isinstance(error, Exception):  # M5: KeyboardInterrupt / SignalTerminated not counted
                        self._note_error_locked(error)
                    self._keep_dirty_locked(taken_since if taken_since is not None else start)
                self._completed_seq = seq
                self._results[seq] = error
                self._results.pop(seq - _RESULTS_KEPT, None)
                self._cond.notify_all()
        return error, clock_failed

    def _run(self) -> None:
        while True:
            try:
                kind = self._next_write_kind()
                if kind is None:
                    return
                _error, backoff = self._perform_write_detail(kind)
            except BaseException as exc:  # noqa: BLE001 - the writer never dies silently (§3.3)
                with self._cond:
                    self._note_error_locked(exc)
                    self._keep_dirty_locked(None)
                backoff = True
            if backoff:  # the clock cannot schedule the retry: wait one interval in real time
                with self._cond:
                    if self._stop_requested:
                        return
                    self._cond.wait(self._interval_s)

    def _next_write_kind(self) -> str | None:
        """Wait (bounded) until a write is due; ``None`` on a stop request."""
        with self._cond:
            while True:
                if self._stop_requested:
                    return None
                if self._started_seq < self._want_seq:
                    return KIND_NOW
                timeout = _IDLE_WAIT_S
                if self._dirty:
                    if self._last_attempt_ns is None:
                        return KIND_WRITER
                    now = self._clock()
                    due = self._last_attempt_ns + self._interval_ns
                    if now >= due:
                        return KIND_WRITER
                    timeout = min(timeout, (due - now) / 1_000_000_000)
                self._cond.wait(timeout)

    # -- stats -----------------------------------------------------------------------------------

    def _stats_locked(self) -> dict[str, Any]:
        age_ns = self._record_age_max_ns
        outstanding = [t for t in (self._inflight_since_ns, self._dirty_since_ns) if t is not None]
        if outstanding:
            age_ns = max(age_ns, self._clock() - min(outstanding))
        return {
            "writes": self._writes,
            "writes_coalesced": self._writes_coalesced,
            "writer_errors": self._writer_errors,
            "writer_error_first": self._writer_error_first,
            "writer_error_last": self._writer_error_last,
            "writer_dead": self._writer_dead,
            "record_age_max_ms": age_ns / 1_000_000,
            "durations_ns": list(self._durations),
        }

    def stats(self) -> dict[str, Any]:
        with self._cond:
            return self._stats_locked()

    def drain_stats(self) -> dict[str, Any]:
        """``stats()``, then reset the counters (one run's stats)."""
        with self._cond:
            result = self._stats_locked()
            self._reset_counters()
            self._dead_noted = False
            return result
