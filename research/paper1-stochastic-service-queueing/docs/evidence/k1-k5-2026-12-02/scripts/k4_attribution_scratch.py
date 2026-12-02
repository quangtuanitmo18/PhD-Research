"""K4 scratch (reviewer ruling 2026-12-02): where is the 59 req/s bound of the closed-loop stop test?

Not committed. Runs the qualification closed loop of tests/test_d4_closed_loop_stop.py (k = 16, service
0.05 s, n = 400) with the fake engine's admission trace and the campaign directory placed independently on
the slowed prefix (/slow, slowfs.so delays) or on the container disk (/fast), and with an instrumented fake
engine lock. Each case is one pytest node so it gets its own process and slowfs log. Prints one line
``K4-RESULT {json}`` per case.

Cases: trace{fast,slow} x campaign{fast,slow}, and "buffered": the trace on /slow written by a writer
thread (as the real collector does), campaign on /slow.
"""

from __future__ import annotations

import json
import os
import queue
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from paper1 import nvidia_capacity_qualification as cq
from tests.test_d4_closed_loop_stop import _crossing_ns, _observations
from tests.test_nvidia_capacity_closed_loop import (
    CLOCK,
    ConcurrentFakeEngine,
    _capacity,
    _drain_runner,
    _run_estimate,
    _seat,
)


class TimedLock:
    """threading.Lock with the wait to acquire and the hold time summed per thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.wait_ns: dict[str, int] = {}
        self.hold_ns: dict[str, int] = {}
        self.acquires = 0
        self._t_acq = threading.local()

    def __enter__(self):
        t0 = time.perf_counter_ns()
        self._lock.acquire()
        t1 = time.perf_counter_ns()
        name = threading.current_thread().name
        self.wait_ns[name] = self.wait_ns.get(name, 0) + (t1 - t0)
        self.acquires += 1
        self._t_acq.t = t1
        return self

    def __exit__(self, *exc):
        name = threading.current_thread().name
        self.hold_ns[name] = self.hold_ns.get(name, 0) + (time.perf_counter_ns() - self._t_acq.t)
        self._lock.release()
        return False


class TimedEngine(ConcurrentFakeEngine):
    """The test's fake engine, unchanged, with its lock timed and its trace write timed."""

    def __init__(self, trace_path: Path, *, service_s: float) -> None:
        super().__init__(trace_path, service_s=service_s)
        self._lock = TimedLock()
        self.write_ns = 0
        self.writes = 0

    def _write(self, rows: list[dict[str, Any]]) -> None:
        t0 = time.perf_counter_ns()
        super()._write(rows)
        self.write_ns += time.perf_counter_ns() - t0
        self.writes += 1


class BufferedEngine(TimedEngine):
    """Same events and order; the file I/O moves to one writer thread (as the real collector's
    background writer): ``_write`` only enqueues under the lock."""

    def __init__(self, trace_path: Path, *, service_s: float) -> None:
        super().__init__(trace_path, service_s=service_s)
        self._q: queue.Queue = queue.Queue()
        self._handle = self.trace_path.open("a", encoding="utf-8", newline="")
        self._writer = threading.Thread(target=self._drain, name="fake-engine-trace-writer", daemon=True)
        self._writer.start()

    def _drain(self) -> None:
        while True:
            lines = [self._q.get()]
            while True:
                try:
                    lines.append(self._q.get_nowait())
                except queue.Empty:
                    break
            stop = None in lines
            self._handle.write("".join(x for x in lines if x is not None))
            self._handle.flush()
            if stop:
                return

    def _write(self, rows: list[dict[str, Any]]) -> None:
        t0 = time.perf_counter_ns()
        for row in rows:
            self._q.put(json.dumps({**row, "event_seq": self._seq}, sort_keys=True) + "\n")
            self._seq += 1
        self.write_ns += time.perf_counter_ns() - t0
        self.writes += 1


def _qualify(campaign_tmp: Path, trace: Path, engine_cls, *, completions: int = 400, service_s: float = 0.05):
    rt_cfg = {
        "capacity_qualification_replicates": 1, "capacity_qualification_completions": completions,
        "clock_domain_id": CLOCK, "client_clock_domain_id": CLOCK, "c_admission_log_path": str(trace),
        "a_source_manifest": {"core.py": "a" * 64}, "b_source_manifest": {"core.py": "b" * 64},
        "c_source_manifest": {"core.py": "b" * 64},
    }
    seeded, campaign_dir, toml, auth = _seat(campaign_tmp, rt_cfg=rt_cfg)
    engine = engine_cls(trace, service_s=service_s)
    t0 = time.perf_counter()
    _run_estimate(
        seeded, campaign_dir, toml, auth,
        capacity_qualification_backends={"main7b": engine}, drain_runner=_drain_runner,
        release_manifest=seeded.fix.release_path, client_clock_domain_probe=lambda: CLOCK,
    )
    wall = time.perf_counter() - t0
    return engine, _capacity(campaign_dir), campaign_dir / "qualification" / "capacity-cl" / "main7b" / "rep1", wall


CASES = {
    "trace_fast_campaign_fast": ("/fast", "/fast", TimedEngine),
    "trace_fast_campaign_slow": ("/fast", "/slow", TimedEngine),
    "trace_slow_campaign_fast": ("/slow", "/fast", TimedEngine),
    "trace_slow_campaign_slow": ("/slow", "/slow", TimedEngine),
    "buffered_trace_slow_campaign_slow": ("/slow", "/slow", BufferedEngine),
}


@pytest.mark.parametrize("case", list(CASES))
def test_k4_case(case: str) -> None:
    trace_root, camp_root, cls = CASES[case]
    tag = f"k4-{case}-{os.getpid()}"
    trace_dir = Path(trace_root) / tag / "trace"
    trace_dir.mkdir(parents=True)
    camp_tmp = Path(camp_root) / tag / "campaign"
    camp_tmp.mkdir(parents=True)
    engine, cap, rep, wall = _qualify(camp_tmp, trace_dir / "condition-c-admission.jsonl", cls)
    if isinstance(engine, BufferedEngine):
        engine._q.put(None)
        engine._writer.join(10)
    entry = cap["replicates"][0]
    obs = _observations(rep)
    done = [o for o in obs if o.get("completed")]
    span = (max(int(o["completion_ns"]) for o in done) - min(int(o["client_send_ns"]) for o in done)) / 1e9
    sends = sorted(int(o["client_send_ns"]) for o in obs)
    try:
        late = sum(1 for s in sends if s > _crossing_ns(rep, 400))
    except AssertionError:
        late = None
    lock = engine._lock
    out = {
        "case": case, "pid": os.getpid(), "wall_s": round(wall, 2),
        "completed": len(done), "throughput_req_s": round(len(done) / span, 1),
        "stopped_early": entry.get("stopped_early"), "d16": entry.get("d16"),
        "attempted": entry.get("attempted_requests"), "status": entry.get("status"),
        "reason": entry.get("unresolved_reason") or entry.get("reason"),
        "max_running": engine.max_running, "sent_after_crossing": late,
        "engine_write_ms_total": round(engine.write_ns / 1e6, 1), "engine_writes": engine.writes,
        "engine_write_ms_mean": round(engine.write_ns / 1e6 / max(1, engine.writes), 3),
        "engine_lock_acquires": lock.acquires,
        "engine_lock_wait_ms_total": round(sum(lock.wait_ns.values()) / 1e6, 1),
        "engine_lock_hold_ms_total": round(sum(lock.hold_ns.values()) / 1e6, 1),
        "engine_lock_threads": len(lock.wait_ns),
        "entry_scalars": {k: v for k, v in entry.items() if not isinstance(v, (list, dict))},
    }
    print("K4-RESULT " + json.dumps(out, sort_keys=True))
