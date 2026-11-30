"""D4 signals (signed note 2026-11-28, §3.4, T-D4.6; run-limits L8.4): a terminating signal ends a command
through its unwinding path. The handler never writes the budget record; the final flush is the
``close()`` of each watchdog the command owns, and it waits for a writer write in flight.

The signal tests run ``collect`` in a SUBPROCESS (never signal the pytest process): the real production
collect on the rehearsal's fake engine, with the file write slowed to 0.5 s.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import textwrap
import threading
import time
import traceback
from pathlib import Path

from paper1 import nvidia_runtime as rt

ROOT = Path(__file__).resolve().parents[1]
SLOW_WRITE_S = 0.5
CHILD_LIMIT_S = 30.0

_CHILD = textwrap.dedent("""
    import asyncio, json, sys, threading, time
    from pathlib import Path
    from paper1 import nvidia_commands as cmds, nvidia_runtime as rt
    from tests.v4_pilot_collect_fixtures import (
        PILOT, FakeEngine, SamplerLog, collect_hooks, seat_and_freeze)

    tmp = Path(sys.argv[1])
    marks = tmp / "marks"
    marks.mkdir()
    seeded, campaign_dir, _toml, runs, hooks, trace_path = seat_and_freeze(tmp / "fx", attempts=200)
    config_path = campaign_dir / "manifest" / "runtime-config.json"
    config = json.loads(config_path.read_text("utf-8"))
    config["run_ids"] = [runs[0].run_id]
    config_path.write_text(json.dumps(config), encoding="utf-8")

    class SlowEngine(FakeEngine):
        async def generate(self, spec):
            await asyncio.sleep(0.02)
            return await super().generate(spec)

    all_hooks = collect_hooks(seeded, campaign_dir, runs, hooks, SlowEngine(trace_path), SamplerLog())

    state = {"writer_in_flight": False, "writes": 0}
    real_write = rt.BudgetWatchdog._write_record_file
    real_now = rt.BudgetWatchdog.persist_now

    def slow_write(self, snap):
        on_writer = threading.current_thread() is not threading.main_thread()
        if on_writer:
            state["writer_in_flight"] = True
            state["writes"] += 1
            if state["writes"] == 1:
                (marks / "first_write").write_text(str(time.time()))
            if state["writes"] == 3:  # the run is under way
                (marks / "writer_write").write_text(str(time.time()))
        try:
            time.sleep(__SLOW__)
            real_write(self, snap)
        finally:
            state["writer_in_flight"] = False

    armed = {"once": True}

    def now(self):
        # case B: the first stage-boundary persist_now() of the main thread is made to find a writer
        # write in flight (mark dirty, wait until the writer has started its slow write), so it waits
        if armed["once"] and state["writes"] >= 3 and threading.current_thread() is threading.main_thread():
            armed["once"] = False
            self.persist_soon()
            end = time.monotonic() + 5.0
            while not state["writer_in_flight"] and time.monotonic() < end:
                time.sleep(0.005)
            (marks / "now_waits").write_text(str(time.time()))
            (marks / "in_write_now").write_text("1")  # main thread enters write_now just below
        return real_now(self)

    rt.BudgetWatchdog._write_record_file = slow_write
    rt.BudgetWatchdog.persist_now = now
    (marks / "ready").write_text("1")
    t0 = time.monotonic()
    rc = cmds.campaign_main(
        ["collect", "--campaign", PILOT, "--root", str(seeded.root), "--manifest", str(campaign_dir / "main.json")],
        runtime_hooks=all_hooks)
    (marks / "exit").write_text(json.dumps({"rc": rc, "elapsed": time.monotonic() - t0, "at": time.time()}))
    sys.exit(rc)
""").replace("__SLOW__", repr(SLOW_WRITE_S))


def _wait_for(path: Path, proc: subprocess.Popen, limit: float = 90.0) -> None:
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if path.exists():
            return
        if proc.poll() is not None:
            raise AssertionError(f"child exited ({proc.returncode}) before {path.name}")
        time.sleep(0.01)
    raise AssertionError(f"timed out waiting for {path.name}")


def _run_signal_case(tmp_path: Path, marker: str, extra_delay_s: float) -> tuple[Path, int, float]:
    """Run collect in a child, send SIGTERM once ``marker`` exists. Returns (usage path, rc, marker mtime)."""
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
           "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT / "tests"), str(ROOT)])}
    proc = subprocess.Popen([sys.executable, "-c", _CHILD, str(tmp_path)], env=env, cwd=ROOT,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        marks = tmp_path / "marks"
        _wait_for(marks / "ready", proc)
        # collect has started once the stage-start writes begin; wait for the case's marker
        _wait_for(marks / marker, proc)
        time.sleep(extra_delay_s)
        marked_at = (marks / marker).stat().st_mtime
        (tmp_path / "signal_at").write_text(str(time.time()))
        (tmp_path / "signal_mono").write_text(repr(time.monotonic()))  # CLOCK_MONOTONIC is system-wide
        proc.send_signal(signal.SIGTERM)
        try:
            _out, err = proc.communicate(timeout=CHILD_LIMIT_S)
        except subprocess.TimeoutExpired:
            proc.kill()
            _out, err = proc.communicate()
            raise AssertionError(f"child did not exit within {CHILD_LIMIT_S}s (deadlock?)\n{err[-2000:]}") from None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate()
    assert proc.returncode == 128 + int(signal.SIGTERM), (proc.returncode, err[-3000:])
    usage = tmp_path / "fx" / "campaign" / "campaigns" / "nvidia-campaign-v4-pilot" / "manifest" / "budget-usage.json"
    return usage, proc.returncode, marked_at


def _assert_final_flush(usage: Path, marked_at: float) -> None:
    assert usage.is_file()
    # the final record was written after the signal arrived: newer than the marker of the write that
    # was in flight, and it carries elapsed time up to the stop (not the start-time value)
    assert usage.stat().st_mtime > marked_at
    record = json.loads(usage.read_text("utf-8"))
    assert record["cumulative_elapsed_seconds"] > 1.0
    assert not list(usage.parent.glob("budget-usage.tmp.*")), "a temporary record file was left behind"
    # the flush ran after the signal: the record's last clock reading is not before the signal
    signal_mono = float((usage.parents[5] / "signal_mono").read_text())
    assert record["last_clock_reading"] >= signal_mono


def test_sigterm_during_writer_write(tmp_path: Path) -> None:
    usage, _rc, marked_at = _run_signal_case(tmp_path, "writer_write", 0.0)
    _assert_final_flush(usage, marked_at)
    exit_info = json.loads((tmp_path / "marks" / "exit").read_text("utf-8"))
    record = json.loads(usage.read_text("utf-8"))
    # the stage's elapsed (the record) equals the run's elapsed within 1 s: the run began at the first
    # record write, and the clock stopped between the signal and the final write's completion
    first = float((tmp_path / "marks" / "first_write").read_text())
    signalled = float((tmp_path / "signal_at").read_text())
    elapsed = record["cumulative_elapsed_seconds"]
    assert signalled - first - 1.0 <= elapsed <= usage.stat().st_mtime - first + 1.0
    assert exit_info["rc"] == 128 + int(signal.SIGTERM)


def test_sigterm_during_persist_now_wait(tmp_path: Path) -> None:
    usage, _rc, marked_at = _run_signal_case(tmp_path, "now_waits", 0.1)
    # the main thread was inside persist_now (waiting for the in-flight writer write) at the signal
    assert (tmp_path / "marks" / "in_write_now").is_file()
    _assert_final_flush(usage, marked_at)


def test_signal_handler_never_writes(monkeypatch) -> None:
    """The handler body runs no ``os.replace`` (the record's rename) and never calls persist_now()."""
    calls: list[tuple[str, bool]] = []
    real_replace = os.replace

    def spy_replace(src, dst, *a, **k):  # type: ignore[no-untyped-def]
        in_handler = any(f.name == "_handler" and "nvidia_runtime" in f.filename
                         for f in traceback.extract_stack())
        calls.append((threading.current_thread().name, in_handler))
        return real_replace(src, dst, *a, **k)

    def forbidden(self):  # type: ignore[no-untyped-def]
        raise AssertionError("persist_now() called from a signal handler")

    monkeypatch.setattr(os, "replace", spy_replace)
    monkeypatch.setattr(rt.BudgetWatchdog, "persist_now", forbidden)
    with rt.terminating_signals_raise() as received:
        try:
            signal.raise_signal(signal.SIGTERM)
            raised = False
        except rt.SignalTerminated:
            raised = True
    assert raised and received == [int(signal.SIGTERM)]
    assert not [c for c in calls if c[1]]


def test_close_still_flushes_when_sync_clock_raises(tmp_path: Path) -> None:
    from paper1 import nvidia_commands as cmds

    class _Clock:
        def __init__(self) -> None:
            self.t = 100.0

        def __call__(self) -> float:
            return self.t

    clock = _Clock()
    wd = rt.BudgetWatchdog(campaign_id="p1-nv-d4-sig", campaign_dir=tmp_path, authorization_sha256="e" * 64,
                           max_seconds=86400.0, max_usd=1000.0, hourly_rate_usd=1.0, clock=clock)
    try:
        wd.check_and_advance("dispatch")
        usage = wd.usage_path
        before = json.loads(usage.read_text("utf-8")) if usage.is_file() else {}
        wd.cumulative_elapsed_seconds += 5.0  # a dirty in-memory change only a final write can save
        clock.t = 50.0  # backwards: sync_clock raises
        cmds._close_watchdogs(wd)
        after = json.loads(usage.read_text("utf-8"))
        assert after["cumulative_elapsed_seconds"] >= before.get("cumulative_elapsed_seconds", 0.0) + 5.0
    finally:
        wd.close()
