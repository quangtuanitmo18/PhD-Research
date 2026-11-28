"""D4 budget-record writer (signed note 2026-11-28, §3.2 and §3.3).

``BudgetRecordWriter`` takes the budget record's file write off the request path. The owner (the
budget watchdog) passes ``write_once`` = steps 2-4 of note §3.2 (reload, merge and snapshot under the
watchdog lock, write and rename). This class owns step 1 (``_write_lock``) and step 5 (stats).

- ``mark_dirty()`` (``persist_soon``): memory only, never blocks on I/O.
- ``write_now()`` (``persist_now``): returns after a write that STARTED after the call has finished;
  re-raises that write's error; raises ``TimeoutError`` instead of waiting silently.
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
    return f"{type(exc).__name__}: {exc}"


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
        alive = self.is_alive()
        with self._cond:
            if self._dirty:
                self._writes_coalesced += 1
            else:
                self._dirty = True
                self._dirty_since_ns = self._clock()
                self._cond.notify_all()
            if not alive and not self._dead_noted:
                self._dead_noted = True
                self._writer_dead += 1

    def write_now(self, *, timeout_s: float = 30.0) -> None:
        """Return after a write that started after this call has finished; raise its error."""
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
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"budget record write not finished within {timeout_s} s")
                self._cond.wait(min(remaining, _LIVENESS_POLL_S))
            else:
                error = self._results.get(target)
                if error is not None:
                    raise error
                return
        # The thread died while we waited: write in the caller.
        self._write_in_caller()

    def _write_in_caller(self) -> None:
        with self._cond:
            if not self._dead_noted:  # recorded once per run (reset by drain_stats)
                self._dead_noted = True
                self._writer_dead += 1
        error = self._perform_write(KIND_NOW_IN_CALLER)
        if error is not None:
            raise error

    # -- the write (note §3.2 steps 1 and 5 around write_once = steps 2-4) ---------------------

    def _perform_write(self, kind: str) -> BaseException | None:
        with self._write_lock:
            with self._cond:
                self._started_seq += 1
                seq = self._started_seq
                taken_since = self._dirty_since_ns
                self._dirty = False
                self._dirty_since_ns = None
                start = self._clock()
                self._inflight_since_ns = taken_since
                self._last_attempt_ns = start
            error: BaseException | None = None
            try:
                self._write_once()
            except BaseException as exc:  # noqa: BLE001 - counted, kept dirty, retried (§3.3)
                error = exc
            end = self._clock()
            with self._cond:
                self._inflight_since_ns = None
                self._durations.append((start, end - start, kind))
                if error is None:
                    self._writes += 1
                    if taken_since is not None:
                        self._record_age_max_ns = max(self._record_age_max_ns, end - taken_since)
                else:
                    self._writer_errors += 1
                    message = _describe(error)
                    if self._writer_error_first is None:
                        self._writer_error_first = message
                    self._writer_error_last = message
                    since = taken_since if taken_since is not None else start
                    if self._dirty and self._dirty_since_ns is not None:
                        since = min(since, self._dirty_since_ns)
                    self._dirty = True
                    self._dirty_since_ns = since
                self._completed_seq = seq
                self._results[seq] = error
                self._results.pop(seq - _RESULTS_KEPT, None)
                self._cond.notify_all()
        return error

    def _run(self) -> None:
        while True:
            with self._cond:
                while True:
                    if self._stop_requested:
                        return
                    if self._started_seq < self._want_seq:
                        kind = KIND_NOW
                        break
                    timeout = _IDLE_WAIT_S
                    if self._dirty:
                        now = self._clock()
                        if self._last_attempt_ns is None:
                            kind = KIND_WRITER
                            break
                        due = self._last_attempt_ns + self._interval_ns
                        if now >= due:
                            kind = KIND_WRITER
                            break
                        timeout = min(timeout, (due - now) / 1_000_000_000)
                    self._cond.wait(timeout)
            self._perform_write(kind)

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
