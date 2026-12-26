"""D4 crash and resume (signed note 2026-11-28, §4): with the record written off the request path, a
kill -9 never under-counts elapsed time on a same-boot resume, and a changed clock session still refuses.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from paper1.nvidia_runtime import BudgetWatchdog
from tests.test_nvidia_runtime import FakeMonotonicClock

CID = "p1-nv-d4-crash"
SHA = "e" * 64
SLOW_WRITE_S = 0.3

_CHILD = r"""
import json, sys, time
from pathlib import Path
from paper1 import nvidia_runtime as rt

real_write = rt.BudgetWatchdog._write_record_file

def slow_write(self, snap):
    time.sleep(__SLOW__)
    real_write(self, snap)

rt.BudgetWatchdog._write_record_file = slow_write
wd = rt.BudgetWatchdog(campaign_id=__CID__, campaign_dir=Path(sys.argv[1]), authorization_sha256=__SHA__,
                       max_seconds=86400.0, max_usd=1000.0, hourly_rate_usd=1.0, clock=time.monotonic)
print(json.dumps({"start": wd._last_clock}), flush=True)
while True:
    wd.check_and_advance("dispatch")
    time.sleep(0.005)
""".replace("__SLOW__", repr(SLOW_WRITE_S)).replace("__CID__", repr(CID)).replace("__SHA__", repr(SHA))


def _wd(camp: Path, clock=time.monotonic) -> BudgetWatchdog:  # type: ignore[no-untyped-def]
    return BudgetWatchdog(campaign_id=CID, campaign_dir=camp, authorization_sha256=SHA, max_seconds=86400.0,
                          max_usd=1000.0, hourly_rate_usd=1.0, clock=clock)


def _close(wd: BudgetWatchdog) -> None:
    close = getattr(wd, "close", None)
    if callable(close):
        close()


def test_kill9_resume_never_undercounts(tmp_path: Path) -> None:
    camp = tmp_path / "campaign"
    usage_path = camp / "manifest" / "budget-usage.json"
    src = Path(__file__).resolve().parents[1] / "src"
    env = {**os.environ, "PYTHONPATH": f"{src}{os.pathsep}{os.environ.get('PYTHONPATH', '')}",
           "PYTHONDONTWRITEBYTECODE": "1"}
    proc = subprocess.Popen([sys.executable, "-c", _CHILD, str(camp)], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, env=env)
    try:
        assert proc.stdout is not None
        start = float(json.loads(proc.stdout.readline())["start"])
        deadline = time.monotonic() + 10.0
        while not usage_path.is_file() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert usage_path.is_file(), "the child never wrote its record"
        time.sleep(2.7)  # several writer intervals, landing at an arbitrary point of a slow write
        assert proc.poll() is None, proc.stderr.read() if proc.stderr else ""
        kill_stamp = time.monotonic()
        os.kill(proc.pid, signal.SIGKILL)
        proc.wait(timeout=10.0)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10.0)
    assert proc.returncode == -signal.SIGKILL

    at_kill = json.loads(usage_path.read_text(encoding="utf-8"))
    age = kill_stamp - float(at_kill["last_clock_reading"])
    assert 0.0 <= age <= 1.0 + SLOW_WRITE_S + 0.2, f"record age at kill {age:.3f} s"

    # a leftover temporary file (a write cut by the kill, or planted here) is ignored
    (usage_path.parent / "budget-usage.json.tmp.999999").write_text("{not json", encoding="utf-8")

    wd = _wd(camp)
    try:
        resumed = wd.cumulative_elapsed_seconds
        resume_delay = wd._last_clock - kill_stamp
        lived = kill_stamp - start
        assert resumed >= lived - 0.05, f"under-count: resumed {resumed:.3f} s < lived {lived:.3f} s"
        assert resumed <= lived + resume_delay + 1.5
    finally:
        _close(wd)


def test_resume_refuses_on_clock_session_change(tmp_path: Path) -> None:
    camp = tmp_path / "campaign"
    clock = FakeMonotonicClock(100.0)
    clock.session_id = "session-1"  # type: ignore[attr-defined]
    wd = _wd(camp, clock=clock)
    try:
        clock.advance(10.0)
        wd.check_and_advance("dispatch")
        wd.persist_now() if hasattr(wd, "persist_now") else wd.persist()
    finally:
        _close(wd)
    rebooted = FakeMonotonicClock(5.0)
    rebooted.session_id = "session-2"  # type: ignore[attr-defined]
    with pytest.raises(ValueError, match="clock session changed"):
        _wd(camp, clock=rebooted)
