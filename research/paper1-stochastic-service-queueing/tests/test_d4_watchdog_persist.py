"""D4 watchdog on the writer (signed note 2026-11-28, §3.1, §3.2, §5, §7).

- ``check_and_advance("dispatch")`` / ``("await")`` defer the record write to the writer (``persist_soon``);
- every other phase, a cap being crossed, a stop mark and ``persist()`` write synchronously (``persist_now``);
- no write runs while any thread holds the watchdog lock;
- the ledger reload stays in every write (S1-S2).

Every watchdog is closed in a ``finally``; every wait is bounded.
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from paper1.nvidia_runtime import BudgetExceededError, BudgetWatchdog
from tests.test_nvidia_runtime import FakeMonotonicClock

CID = "p1-nv-d4-watchdog"
SHA = "d" * 64


def _wd(camp: Path, *, clock: Callable[[], float] = time.monotonic, max_seconds: float = 86_400.0) -> BudgetWatchdog:
    return BudgetWatchdog(
        campaign_id=CID,
        campaign_dir=camp,
        authorization_sha256=SHA,
        max_seconds=max_seconds,
        max_usd=1000.0,
        hourly_rate_usd=1.0,
        clock=clock,
    )


def _close(wd: BudgetWatchdog) -> None:
    close = getattr(wd, "close", None)
    if callable(close):
        close()


def _usage(camp: Path) -> dict:
    return json.loads((camp / "manifest" / "budget-usage.json").read_text(encoding="utf-8"))


def _wait_until(predicate: Callable[[], bool], timeout_s: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


class _WriteCounter:
    """Counts ``Path.write_text`` and ``os.replace`` calls by thread."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.lock = threading.Lock()
        self.replaces: list[int] = []
        self.write_texts: list[int] = []
        real_replace = os.replace
        real_write_text = Path.write_text
        counter = self

        def replace(src, dst, *a, **k):  # type: ignore[no-untyped-def]
            with counter.lock:
                counter.replaces.append(threading.get_ident())
            return real_replace(src, dst, *a, **k)

        def write_text(self_path, *a, **k):  # type: ignore[no-untyped-def]
            with counter.lock:
                counter.write_texts.append(threading.get_ident())
            return real_write_text(self_path, *a, **k)

        monkeypatch.setattr(os, "replace", replace)
        monkeypatch.setattr(Path, "write_text", write_text)

    def counts(self, ident: int | None = None) -> tuple[int, int]:
        with self.lock:
            if ident is None:
                return len(self.write_texts), len(self.replaces)
            return self.write_texts.count(ident), self.replaces.count(ident)


@pytest.fixture
def camp(tmp_path: Path) -> Iterator[Path]:
    yield tmp_path / "campaign"


def test_dispatch_and_await_do_not_write(camp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    wd = _wd(camp)
    try:
        counter = _WriteCounter(monkeypatch)
        main = threading.get_ident()
        t0 = time.monotonic()
        for _ in range(200):
            wd.check_and_advance("dispatch")
            wd.check_and_advance("await")
        in_calls = counter.counts(main)
        assert in_calls == (0, 0), f"the calling thread wrote during dispatch/await: {in_calls}"
        # the deferred write lands within one interval (plus one write)
        assert _wait_until(lambda: (camp / "manifest" / "budget-usage.json").is_file(), 3.0)
        elapsed = time.monotonic() - t0
        _wt, replaces = counter.counts()
        assert counter.counts(main) == (0, 0)
        assert 1 <= replaces <= math.ceil(elapsed / 1.0) + 1
        assert wd.phase_checks["dispatch"] == 200 and wd.phase_checks["await"] == 200
        assert _wait_until(lambda: _usage(camp)["phase_checks"]["await"] == 200, 3.0)
    finally:
        _close(wd)


def test_caps_still_enforced_in_memory(camp: Path) -> None:
    clock = FakeMonotonicClock()
    wd = _wd(camp, clock=clock, max_seconds=100.0)
    try:
        clock.advance(50.0)
        wd.check_and_advance("dispatch")  # under the cap: no raise
        clock.advance(50.0)
        with pytest.raises(BudgetExceededError, match="max_seconds"):
            wd.check_and_advance("dispatch")
        # the over-cap state was written synchronously before the raise
        usage = _usage(camp)
        assert usage["authorization_elapsed_seconds"] == pytest.approx(100.0)
        assert usage["phase_checks"]["dispatch"] == 2
        assert usage["remaining_seconds"] == pytest.approx(0.0)
        clock.advance(1.0)
        with pytest.raises(BudgetExceededError, match="max_seconds"):
            wd.check_and_advance("await")
        assert _usage(camp)["phase_checks"]["await"] == 1
    finally:
        _close(wd)


def test_other_phases_write_synchronously(camp: Path) -> None:
    clock = FakeMonotonicClock()
    wd = _wd(camp, clock=clock, max_seconds=100.0)
    try:
        clock.advance(10.0)
        wd.check_and_advance("stage_boundary")
        usage = _usage(camp)
        assert usage["phase_checks"]["stage_boundary"] == 1
        assert usage["cumulative_elapsed_seconds"] == pytest.approx(10.0)

        clock.advance(5.0)
        wd.check_and_advance("startup")
        assert _usage(camp)["phase_checks"]["startup"] == 1

        clock.advance(100.0)
        wd.record_budget_overrun("S3")
        overrun = _usage(camp)["by_authorization"][SHA]["budget_overrun"]
        assert overrun["stage"] == "S3" and overrun["elapsed_seconds"] == pytest.approx(115.0)

        wd.mark_unconfirmed_stop("TEST_STOP")
        snap = wd.persist()
        usage = _usage(camp)
        assert usage["unsafe_unconfirmed_stop"] is True and usage["unconfirmed_stop_reason"] == "TEST_STOP"
        assert snap["unconfirmed_stop_id"] == usage["unconfirmed_stop_id"] is not None

        with pytest.raises(BudgetExceededError, match="no remaining campaign budget"):
            wd.effective_timeout("request")
        assert _usage(camp)["cumulative_elapsed_seconds"] == pytest.approx(115.0)
    finally:
        _close(wd)


def test_persist_now_returns_the_snapshot_it_wrote(camp: Path) -> None:
    clock = FakeMonotonicClock()
    wd = _wd(camp, clock=clock)
    try:
        clock.advance(3.0)
        wd.sync_clock()
        snap = wd.persist_now()
        assert snap == _usage(camp)
        assert wd.persist() == _usage(camp)
    finally:
        _close(wd)


def test_no_caller_holds_watchdog_lock_during_write(camp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    wd = _wd(camp, max_seconds=86_400.0)
    violations: list[str] = []
    replaces: list[int] = []
    real_replace = os.replace

    def replace(src, dst, *a, **k):  # type: ignore[no-untyped-def]
        if str(dst).endswith("budget-usage.json"):
            replaces.append(1)
            if wd._lock._is_owned():
                violations.append("the writing thread holds the watchdog lock")
            elif not wd._lock.acquire(blocking=False):
                violations.append("another thread holds the watchdog lock during the write")
            else:
                wd._lock.release()
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(os, "replace", replace)
    try:
        wd.check_and_advance("stage_boundary")  # :1668
        wd.check_and_advance("startup")
        wd.record_budget_overrun("S1")  # :1653
        wd.mark_unconfirmed_stop("X")
        wd.persist()
        wd.accept_unconfirmed_stop_resolution()  # :1218
        wd.persist_now()
        with pytest.raises(RuntimeError, match="boom"):  # run_with_timeout error exit, :2022
            wd.run_with_timeout("startup", lambda _t: (_ for _ in ()).throw(RuntimeError("boom")))

        def _coop(_timeout_s: float) -> str:  # timeout: cleanup quarantine :1812 and exit :1994
            from paper1.nvidia_runtime import get_current_cancellation_token

            tok = get_current_cancellation_token()
            assert tok is not None
            tok.register_cancel_callback(lambda: None)
            return "cancelled" if tok.wait_cancelled(2.0) else "completed"

        with pytest.raises(BudgetExceededError, match="preempted"):
            wd.run_with_timeout("request", _coop, nominal_timeout_s=0.05, check_phase="dispatch")
        # caps crossed: check_and_advance (dispatch) and effective_timeout (:1710) write before raising
        wd.max_seconds = wd.authorization_elapsed_seconds
        with pytest.raises(BudgetExceededError):
            wd.check_and_advance("dispatch")
        with pytest.raises(BudgetExceededError):
            wd.effective_timeout("request")
        before = len(replaces)
        _close(wd)
        assert len(replaces) == before + 1  # close() is a final synchronous write
    finally:
        _close(wd)
    assert len(replaces) >= 12
    assert violations == []


def test_persist_now_under_the_watchdog_lock_is_refused(camp: Path) -> None:
    wd = _wd(camp)
    try:
        with wd._lock, pytest.raises(RuntimeError, match="watchdog lock"):
            wd.persist_now()
    finally:
        _close(wd)


def _ledger_with_flag(camp: Path, usage: dict) -> None:
    budget = {k: usage[k] for k in ("campaign_id", "cumulative_elapsed_seconds", "last_clock_reading",
                                    "clock_session_id")}
    budget.update(unsafe_unconfirmed_stop=True, stop_confirmed=False, engine_quiescence_confirmed=False)
    ledger = {
        "campaign_id": CID,
        "unsafe_unconfirmed_stop": True,
        "stop_confirmed": False,
        "engine_quiescence_confirmed": False,
        "unconfirmed_stop_reason": usage["unconfirmed_stop_reason"],
        "unconfirmed_stop_id": usage["unconfirmed_stop_id"],
        "budget_usage": budget,
    }
    (camp / "manifest" / "campaign-ledger.json").write_text(json.dumps(ledger), encoding="utf-8")


def _late_clear(wd: BudgetWatchdog) -> None:
    with wd._lock:
        wd.stop_confirmed = True
        wd.engine_quiescence_confirmed = True
        wd.unsafe_unconfirmed_stop = False
        wd.unconfirmed_stop_reason = None
        wd.unconfirmed_stop_id = None


def test_write_reloads_ledger_each_time(camp: Path) -> None:
    """S1-S2 in miniature: a late in-memory clear is undone by the next write, synchronous or deferred."""
    clock = FakeMonotonicClock()
    wd = _wd(camp, clock=clock)
    try:
        clock.advance(2.0)
        wd.mark_unconfirmed_stop("LATE_STOP_OWNED")
        usage = wd.persist()
        _ledger_with_flag(camp, usage)

        _late_clear(wd)
        wd.persist_now()  # synchronous write
        assert wd.unsafe_unconfirmed_stop is True
        assert _usage(camp)["unsafe_unconfirmed_stop"] is True

        _late_clear(wd)
        wd.check_and_advance("dispatch")  # deferred: the writer thread's write reloads the ledger too
        assert _wait_until(lambda: wd.unsafe_unconfirmed_stop is True, 3.0)
        assert _wait_until(lambda: _usage(camp)["phase_checks"]["dispatch"] == 1, 3.0)
        assert _usage(camp)["unsafe_unconfirmed_stop"] is True
    finally:
        _close(wd)


def test_drain_writer_stats_shape(camp: Path) -> None:
    wd = _wd(camp)
    try:
        wd.check_and_advance("dispatch")
        wd.persist_now()
        stats = wd.drain_writer_stats()
        assert set(stats) == {"by_kind", "record_age_max_ms", "writes_coalesced", "writer_errors",
                              "writer_error_first", "writer_error_last", "writer_dead"}
        assert set(stats["by_kind"]) == {"writer", "now", "now_in_caller"}
        assert stats["by_kind"]["now"]["count"] >= 1
        for row in stats["by_kind"].values():
            assert set(row) == {"count", "total_ns", "max_ns"}
        assert stats["writer_errors"] == 0 and stats["writer_dead"] == 0
        calls, dropped = wd.drain_persist_timings()
        total = sum(r["count"] for r in stats["by_kind"].values())
        assert dropped == 0 and len(calls) == total  # one v1 entry per write, every kind
        assert wd.drain_writer_stats()["by_kind"]["now"]["count"] == 0
    finally:
        _close(wd)


def test_close_is_idempotent_and_final(camp: Path) -> None:
    clock = FakeMonotonicClock()
    wd = _wd(camp, clock=clock)
    wd.check_and_advance("dispatch")
    clock.advance(4.0)
    wd.sync_clock()
    wd.close()
    assert _usage(camp)["cumulative_elapsed_seconds"] == pytest.approx(4.0)
    assert _usage(camp)["phase_checks"]["dispatch"] == 1
    wd.close()
    assert not wd._writer.is_alive()


def test_persist_soon_after_close_writes_in_the_caller(camp: Path) -> None:
    """Fix round 1, M4: after close() a deferred persist is written synchronously (now_in_caller), so the
    record is never left dirty with no writer."""
    clock = FakeMonotonicClock()
    wd = _wd(camp, clock=clock)
    wd.close()
    wd.drain_writer_stats()
    clock.advance(2.0)
    wd.check_and_advance("dispatch")
    usage = _usage(camp)
    assert usage["phase_checks"]["dispatch"] == 1
    assert usage["cumulative_elapsed_seconds"] == pytest.approx(2.0)
    stats = wd.drain_writer_stats()
    assert stats["by_kind"]["now_in_caller"]["count"] == 1
    assert stats["writer_dead"] == 0


def test_request_path_stop_check_does_not_resolve_the_campaign_dir(
    camp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fix round 1, I2 (R-D4.1): require_stop_confirmed runs under the watchdog lock on every request;
    the campaign directory is resolved once, at construction, not per call."""
    wd = _wd(camp)
    try:
        calls: list[str] = []
        real_realpath = os.path.realpath
        real_resolve = Path.resolve

        def realpath(p, *a, **k):  # type: ignore[no-untyped-def]
            calls.append("realpath")
            return real_realpath(p, *a, **k)

        def resolve(self_path, *a, **k):  # type: ignore[no-untyped-def]
            calls.append("resolve")
            return real_resolve(self_path, *a, **k)

        monkeypatch.setattr(os.path, "realpath", realpath)
        monkeypatch.setattr(Path, "resolve", resolve)
        for _ in range(200):
            wd.require_stop_confirmed("request")
        assert calls == []
    finally:
        monkeypatch.undo()
        _close(wd)


def test_watchdog_finalizer_uses_the_nonblocking_stop(camp: Path) -> None:
    """Fix round 1, M1: a collected watchdog stops its writer through ``request_stop_nowait``."""
    import gc

    wd = _wd(camp)
    writer = wd._writer
    del wd
    gc.collect()
    assert writer.stop_requested
    assert _wait_until(lambda: not (writer._thread and writer._thread.is_alive()), 3.0)


def test_clear_after_checks_survives_a_writer_reload_of_the_old_ledger(
    camp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Final review item 2: a writer reload that read the ledger BEFORE the L4 clear wrote it must not
    re-set the unsafe flags after the clear. The ledger is cleared first, the in-flight writes are
    drained, and only then is memory cleared (and written again). Memory and budget-usage.json both
    end confirmed."""
    from types import SimpleNamespace

    from paper1.nvidia_campaign import CampaignRunner

    wd = _wd(camp)
    release = threading.Event()
    try:
        wd.mark_unconfirmed_stop("LOCAL_FAILURE_STOP")
        usage = wd.persist()
        _ledger_with_flag(camp, usage)
        ledger_path = camp / "manifest" / "campaign-ledger.json"
        old_ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        real_load = BudgetWatchdog._load_persisted_elapsed_seconds
        real_read = BudgetWatchdog._read_ledger_once_per_version
        armed, entered = threading.Event(), threading.Event()
        paused: list[threading.Thread] = []

        def read_once(self):  # type: ignore[no-untyped-def]
            if paused and threading.current_thread() is paused[0]:
                return old_ledger  # this reload read the ledger before the clear replaced it
            return real_read(self)

        def load(self, **kw):  # type: ignore[no-untyped-def]
            if armed.is_set() and threading.current_thread() is not threading.main_thread():
                armed.clear()
                paused.append(threading.current_thread())
                entered.set()
                release.wait(5.0)
                try:
                    return real_load(self, **kw)
                finally:
                    paused.clear()
            return real_load(self, **kw)

        monkeypatch.setattr(BudgetWatchdog, "_load_persisted_elapsed_seconds", load)
        monkeypatch.setattr(BudgetWatchdog, "_read_ledger_once_per_version", read_once)
        armed.set()
        wd.persist_soon()  # a deferred write: the writer thread's reload pauses with the old ledger
        assert entered.wait(3.0)

        def releaser() -> None:
            # release once memory is cleared, or after 0.3 s (a clear that first drains the in-flight write)
            _wait_until(lambda: wd.unsafe_unconfirmed_stop is False, 0.3)
            release.set()

        t = threading.Thread(target=releaser, daemon=True)
        t.start()
        ns = SimpleNamespace(watchdog=wd, ledger_path=ledger_path)
        ns._read_ledger = lambda: CampaignRunner._read_ledger(ns)
        CampaignRunner._clear_stop_flags_after_checks(
            ns, SimpleNamespace(run_id="r-clear", split="TRAIN"), "WARMUP_TIMEOUT")
        t.join(3.0)
        wd.persist_now()  # one more write after the clear: still confirmed
        assert (wd.unsafe_unconfirmed_stop, wd.stop_confirmed, wd.engine_quiescence_confirmed) == (False, True, True)
        after = _usage(camp)
        assert (after["unsafe_unconfirmed_stop"], after["stop_confirmed"], after["engine_quiescence_confirmed"]) == (
            False, True, True)
        assert after["unconfirmed_stop_id"] is None
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        assert ledger["unsafe_unconfirmed_stop"] is False
        assert ledger["local_failure_stop_clearances"][0]["unconfirmed_stop_id"] == usage["unconfirmed_stop_id"]
    finally:
        release.set()
        _close(wd)
