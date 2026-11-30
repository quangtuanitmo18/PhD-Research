"""R3 sweep (D4 erratum 2026-11-30 §2): every production path with a send, run under the extended guard.

One guard test per path. Each runs the production code of the path in process on a fake engine, under
``tests.d4_sweep.SendPathSweep`` (the T-D4.2 ``BlockingCallTracer`` plus task, thread, send and lock
records), and asserts R-D4.1 from what happened at run time:

- at least one send was observed (non-vacuity), and every send was checked;
- no wrapped call between a request's hand-over or claim and its send on any thread that carries it
  (for the closed loop: from a slot's completion to its next send), except the intended waits;
- no wrapped call under a lock that a carrier thread waited on inside such a window.

Paths: collect open loop, collect closed loop, qualification closed loop (the R2 guard, red before the
poller), check probe, DEADLINE-CAL, warm-up, rehearsal (collect on a rehearsal campaign). The summary of
each run is printed (``-s``) for the evidence record.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from paper1 import nvidia_calibration as cal
from paper1 import nvidia_commands as cmds
from paper1.backends.base import BackendResult, stamp_send
from paper1.records import RequestStatus
from tests.d4_sweep import SendPathSweep, SweepResult
from tests.test_nvidia_capacity_closed_loop import (
    CLOCK,
    ConcurrentFakeEngine,
    _drain_runner,
    _PoolRunner,
    _run_estimate,
    _seat,
)
from tests.v4_pilot_collect_fixtures import (
    PILOT,
    FakeEngine,
    SamplerLog,
    collect_hooks,
    seat_and_freeze,
)


def _collect_argv(seeded: Any, campaign_dir: Path) -> list[str]:
    return ["collect", "--campaign", PILOT, "--root", str(seeded.root), "--manifest", str(campaign_dir / "main.json")]


def _only_runs(campaign_dir: Path, run_ids: list[str]) -> None:
    config_path = campaign_dir / "manifest" / "runtime-config.json"
    config = json.loads(config_path.read_text("utf-8"))
    config["run_ids"] = run_ids
    config_path.write_text(json.dumps(config), encoding="utf-8")


# ---- the paths -------------------------------------------------------------------------------------


def _collect(tmp_path: Path, sweep: SendPathSweep, select: Any, *, attempts: int,
             real_warmup: bool = False) -> list[str]:
    seeded, campaign_dir, _toml, runs, hooks, trace_path = seat_and_freeze(tmp_path, attempts=attempts)
    chosen = select(runs)
    _only_runs(campaign_dir, chosen)
    engine = FakeEngine(trace_path)
    all_hooks = collect_hooks(seeded, campaign_dir, runs, hooks, engine, SamplerLog(), real_warmup=real_warmup)
    sweep.watch_backend(engine)
    with sweep:
        assert cmds.campaign_main(_collect_argv(seeded, campaign_dir), runtime_hooks=all_hooks) == 0
    return chosen


def path_collect_open_loop(tmp_path: Path, sweep: SendPathSweep, _mp: Any) -> SweepResult:
    _collect(tmp_path, sweep, lambda runs: [r.run_id for r in runs if r.rho_nominal is not None][:3], attempts=30)
    return sweep.analyse("collect open loop")


def path_collect_closed_loop(tmp_path: Path, sweep: SendPathSweep, _mp: Any) -> SweepResult:
    _collect(tmp_path, sweep, lambda runs: [next(r.run_id for r in runs if "-K16-" in str(r.run_id))], attempts=96)
    return sweep.analyse("collect closed loop")


def path_qualification_closed_loop(tmp_path: Path, sweep: SendPathSweep, _mp: Any) -> SweepResult:
    trace = tmp_path / "condition-c-admission.jsonl"
    rt_cfg = {
        "capacity_qualification_replicates": 1, "capacity_qualification_completions": 200,
        "clock_domain_id": CLOCK, "client_clock_domain_id": CLOCK, "c_admission_log_path": str(trace),
        "a_source_manifest": {"core.py": "a" * 64}, "b_source_manifest": {"core.py": "b" * 64},
        "c_source_manifest": {"core.py": "b" * 64},
    }
    seeded, campaign_dir, toml, auth = _seat(tmp_path, rt_cfg=rt_cfg)
    engine = sweep.watch_backend(ConcurrentFakeEngine(trace, service_s=0.03))
    with sweep:
        _run_estimate(
            seeded, campaign_dir, toml, auth,
            capacity_qualification_backends={"main7b": engine}, drain_runner=_drain_runner,
            release_manifest=seeded.fix.release_path, client_clock_domain_probe=lambda: CLOCK,
        )
    assert engine.max_running == 16
    assert (campaign_dir / "qualification" / "capacity-cl" / "main7b" / "rep1" / "bundle.json").is_file()
    return sweep.analyse("qualification closed loop")


class _StampingBackend:
    """A probe engine: passes the send gate (if any), stamps the send, answers after 5 ms."""

    def __init__(self) -> None:
        self.calls = 0

    async def generate(self, spec: Any) -> BackendResult:
        send_ns = stamp_send() or time.perf_counter_ns()
        self.calls += 1
        await asyncio.sleep(0.005)
        done_ns = time.perf_counter_ns()
        return BackendResult(
            request_id=str(spec.request_id), content="tok!", input_tokens=48, output_tokens_actual=8,
            raw_metrics={"queue_time_ms": 0.1, "time_to_first_token_ms": 1.0, "generation_time_ms": 4.0},
            client_send_ns=send_ns, client_first_token_ns=done_ns, client_received_ns=done_ns,
            finish_reason="stop", request_status=RequestStatus.COMPLETED,
            raw_usage={"prompt_tokens": 48, "completion_tokens": 8, "total_tokens": 56},
        )


class _ProbeOnPool(cmds._LiveCapProbe):
    """The production probe (``run_poisson_probe``, ``dispatch_scheduled_requests``) with the fixture
    pool, a stamping fake engine and the 480 s window paced in about 1.5 s."""

    def __init__(self, backend: _StampingBackend, runtime_cfg: dict[str, Any]) -> None:
        super().__init__("main7b", "http://127.0.0.1:1/v1", runtime_cfg=runtime_cfg,
                         poisson_window_s=cal.CHECK_PROBE_WINDOW_S, poisson_subwindow_s=cal.CHECK_PROBE_SUBWINDOW_S)
        self.fake_backend = backend

    def prompt_pool(self) -> tuple[dict[str, Any], ...]:
        return _PoolRunner().prompt_pool()

    def _backend(self, seed: int) -> Any:
        return self.fake_backend


def _no_metrics(monkeypatch: Any) -> None:
    monkeypatch.setattr(cmds, "_fetch_prometheus_metrics",
                        lambda _url: {"drained": True, "waiting": 0.0, "running": 0.0})


def path_check_probe(tmp_path: Path, sweep: SendPathSweep, monkeypatch: Any) -> SweepResult:
    _no_metrics(monkeypatch)
    backend = sweep.watch_backend(_StampingBackend())
    with sweep:
        probe = _ProbeOnPool(backend, {"poisson_dispatch_duration_s": 1.5, "request_timeout_s": 300.0,
                                        "outstanding_cap": 512})
        observation = probe.run_poisson_probe(0.25)  # about 120 requests in the 480 s window
    assert observation.attempted_requests == backend.calls > 0
    return sweep.analyse("check probe")


def path_deadline_cal(tmp_path: Path, sweep: SendPathSweep, monkeypatch: Any) -> SweepResult:
    _no_metrics(monkeypatch)
    backend = sweep.watch_backend(_StampingBackend())
    with sweep:
        probe = _ProbeOnPool(backend, {"request_timeout_s": 300.0, "outstanding_cap": 512,
                                        "deadline_cal_time_scale": 0.005, "allow_compressed_calibration_time": True,
                                        "deadline_cal_drain_timeout_s": 0.5})
        runner = cmds._LiveDeadlineProbe(probe)
        runner.set_lambda_cap(10.0)  # 4 rps at rho 0.40: 1100 requests in about 275 s, paced in about 1.4 s
        run = cal.run_deadline_calibration(model_id="main7b", probe_runner=runner)
    assert run.attempted_requests == backend.calls == 1100
    return sweep.analyse("DEADLINE-CAL")


def path_warmup(tmp_path: Path, sweep: SendPathSweep, _mp: Any) -> SweepResult:
    _collect(tmp_path, sweep, lambda runs: [r.run_id for r in runs if r.rho_nominal is not None][:1], attempts=12,
             real_warmup=True)
    warmup = [s for s in sweep.sends if "-warmup-" in s.request_id]
    assert warmup and len(warmup) < len(sweep.sends)  # the measurement sends are not part of this path
    return sweep.analyse("warm-up", sends=warmup)


def _is_warmup(request_id: str) -> bool:
    """Warm-up request ids: ``<run>-warmup-NNNNN`` (open loop) or ``warmup-<run>-aNNNN`` (closed loop)."""
    return "-warmup-" in request_id or request_id.startswith("warmup-")


def _k16(runs: Any) -> list[str]:
    return [next(r.run_id for r in runs if "-K16-" in str(r.run_id))]


def path_warmup_closed_loop(tmp_path: Path, sweep: SendPathSweep, _mp: Any) -> SweepResult:
    """Review round 2, item 3: the closed-loop warm-up of a K16 run (``run_warmup``, warmup_mode
    closed_loop, 16 slots refilled by the dispatcher after each harvested completion)."""
    _collect(tmp_path, sweep, _k16, attempts=12, real_warmup=True)
    warmup = [s for s in sweep.sends if _is_warmup(s.request_id)]
    assert warmup and len(warmup) < len(sweep.sends)
    assert any(t.name == "_execute_attempt" for t in sweep.tasks)
    return sweep.analyse("warm-up closed loop", sends=warmup, refill=True)


def path_rehearsal(tmp_path: Path, sweep: SendPathSweep, _mp: Any) -> SweepResult:
    from paper1 import nvidia_rehearsal as rh

    seeded, pilot_dir, _toml, runs, hooks, trace_path = seat_and_freeze(tmp_path / "pilot")
    reh_root = tmp_path / "rehearsal"
    reh_dir = rh.init_rehearsal_from_frozen(pilot_dir, rehearsal_root=reh_root)
    engine = FakeEngine(trace_path)
    all_hooks = {**collect_hooks(seeded, reh_dir, runs, hooks, engine, SamplerLog(), real_warmup=True),
                 "rehearsal_root": reh_root}
    sweep.watch_backend(engine)
    with sweep:
        rc = cmds.campaign_main(["collect", "--campaign", PILOT, "--root", str(reh_root),
                                 "--manifest", str(reh_dir / "main.json")], runtime_hooks=all_hooks)
    assert rc == 0
    assert len(list((reh_dir / "raw").glob("*/bundle.json"))) == 4
    return sweep.analyse("rehearsal")


PATHS = {
    "collect-open-loop": path_collect_open_loop,
    "collect-closed-loop": path_collect_closed_loop,
    "qualification-closed-loop": path_qualification_closed_loop,
    "check-probe": path_check_probe,
    "deadline-cal": path_deadline_cal,
    "warm-up": path_warmup,
    "warm-up-closed-loop": path_warmup_closed_loop,
    "rehearsal": path_rehearsal,
}


def test_sweep_tool_finds_a_call_in_a_window_and_under_a_send_path_lock(tmp_path: Path) -> None:
    """Positive control of the sweep tool: a closed loop of two slots whose claim reads a file under the
    claim lock is flagged twice (in the window, and under a lock the slots wait on); the same loop
    without the read is clean."""
    import concurrent.futures
    import threading

    def run(sweep: SendPathSweep, *, read: bool) -> None:
        backend = sweep.watch_backend(_StampingBackend())
        marker = tmp_path / "marker"
        marker.write_text("x", encoding="utf-8")
        with sweep:
            # a lock created by "paper1" code is tracked; the loop below stands in for production code
            lock = _make_paper1_lock()
            next_idx = iter(range(8))

            def _closed_loop_worker() -> None:
                while True:
                    with lock:
                        if read:
                            marker.read_text(encoding="utf-8")
                        idx = next(next_idx, None)
                    if idx is None:
                        return
                    spec = type("Spec", (), {"request_id": f"r-{idx}"})()
                    worker = threading.Thread(target=lambda s=spec: asyncio.run(backend.generate(s)))
                    worker.start()
                    worker.join()

            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                for fut in [pool.submit(_closed_loop_worker) for _ in range(2)]:
                    fut.result()

    clean, dirty = SendPathSweep(), SendPathSweep()
    run(clean, read=False)
    run(dirty, read=True)
    ok, bad = clean.analyse("control-clean"), dirty.analyse("control-dirty")
    assert ok.sends == bad.sends == 8 and ok.verdict == "PASS", ok.describe()
    assert bad.verdict == "FAIL" and bad.window_calls and bad.lock_calls, bad.describe()
    assert {e.call for e in bad.window_calls} == {"Path.read_text"}


def _make_paper1_lock() -> Any:
    import threading

    namespace = {"__name__": "paper1.sweep_control", "threading": threading}
    exec("def make():\n    return threading.Lock()\n", namespace)  # noqa: S102 - a creation site in "paper1"
    return namespace["make"]()


@pytest.mark.parametrize("path", list(PATHS))
def test_send_path_guard(path: str, tmp_path: Path, monkeypatch) -> None:
    sweep = SendPathSweep()
    result = PATHS[path](tmp_path, sweep, monkeypatch)
    summary = result.describe()
    print(f"R3 sweep {path}: {json.dumps(summary, sort_keys=True)}")
    assert result.sends > 0 and result.windows_checked >= result.sends, summary
    assert result.send_path_locks, summary  # lock tracking was live: the send path waited on tracked locks
    assert not result.window_calls, summary
    assert not result.lock_calls, summary


def test_refill_window_catches_a_read_between_a_harvested_completion_and_the_next_send(
        tmp_path: Path, monkeypatch) -> None:
    """Positive control of the closed-loop warm-up refill window (review round 2, item 3): a file read
    injected on the dispatcher right after ``wait`` returns a completed warm-up attempt (before the slot
    is refilled) is flagged by the refill window; the hand-over window alone (submit -> send) misses it."""
    import concurrent.futures

    marker = tmp_path / "marker"
    marker.write_text("x", encoding="utf-8")
    real_wait = concurrent.futures.wait

    def wait_then_read(*args: Any, **kwargs: Any) -> Any:
        result = real_wait(*args, **kwargs)
        if sys._getframe(1).f_code.co_name == "run_warmup":
            marker.read_text(encoding="utf-8")
        return result

    monkeypatch.setattr(concurrent.futures, "wait", wait_then_read)
    sweep = SendPathSweep()
    path_warmup_closed_loop(tmp_path / "run", sweep, monkeypatch)
    warmup = [s for s in sweep.sends if _is_warmup(s.request_id)]
    with_refill = sweep.analyse("control refill", sends=warmup, refill=True)
    without = sweep.analyse("control hand-over only", sends=warmup)
    injected = {(e.thread_id, e.t_ns) for e in with_refill.window_calls
                if e.call == "Path.read_text" and e.in_function("wait_then_read")}
    handover_hits = {(e.thread_id, e.t_ns) for e in without.window_calls if e.in_function("wait_then_read")}
    only_refill = injected - handover_hits
    print(f"refill control: flagged {len(injected)} with the refill window, {len(handover_hits)} by the hand-over "
          f"window, {len(only_refill)} only by the refill window")
    assert injected and with_refill.verdict == "FAIL", with_refill.describe()
    # Review round 3, item 3 (sharpened): reads that only the refill window catches exist. The hand-over
    # window cannot be required to have NO hit: a read on the dispatcher while another submitted attempt is
    # still unsent lies inside that attempt's (submit, send) window, and is correctly flagged there too.
    assert only_refill, (len(injected), len(handover_hits))
    assert handover_hits <= injected  # the refill window only widens the dispatcher's windows


def test_module_level_paper1_locks_are_tracked_during_the_sweep() -> None:
    """Review round 2, item 5: module-level locks of paper1 modules are swapped for tracked locks while
    the sweep is active and restored afterwards."""
    from paper1 import nvidia_runtime as runtime_mod
    from paper1 import vllm_admission
    from tests.d4_sweep import _TrackedLock

    originals = (runtime_mod._UNCONFIRMED_WORKERS_LOCK, runtime_mod._LAUNCHER_LOCK_QUARANTINE_IO_LOCK,
                 vllm_admission._ACTIVE_PATHS_LOCK)
    with SendPathSweep():
        swapped = (runtime_mod._UNCONFIRMED_WORKERS_LOCK, runtime_mod._LAUNCHER_LOCK_QUARANTINE_IO_LOCK,
                   vllm_admission._ACTIVE_PATHS_LOCK)
        assert all(isinstance(lock, _TrackedLock) for lock in swapped)
        assert swapped[0].name == "nvidia_runtime._UNCONFIRMED_WORKERS_LOCK"
    assert (runtime_mod._UNCONFIRMED_WORKERS_LOCK, runtime_mod._LAUNCHER_LOCK_QUARANTINE_IO_LOCK,
            vllm_admission._ACTIVE_PATHS_LOCK) == originals


def _patched_state() -> tuple[Any, ...]:
    import concurrent.futures
    import threading

    from paper1 import nvidia_runtime as runtime_mod

    return (threading.Lock, threading.RLock, threading.Thread.start, concurrent.futures.ThreadPoolExecutor.submit,
            runtime_mod._UNCONFIRMED_WORKERS_LOCK, time.sleep)


@pytest.mark.parametrize("where", ["enter", "exit"])
def test_the_sweep_restores_every_patch_when_the_tracer_fails(where: str, monkeypatch) -> None:
    """Review round 3, item 1: if the tracer fails on entry (part-way) or on exit, every patch of the
    sweep (lock factories, module-level locks, submit, Thread.start, the tracer's own wraps) is undone."""
    from tests.d4_tracer import BlockingCallTracer

    before = _patched_state()
    if where == "enter":
        real_enter = BlockingCallTracer.__enter__

        def failing_enter(self):
            real_enter(self)  # every wrap is installed, then the entry fails
            raise RuntimeError("tracer entry failed")

        monkeypatch.setattr(BlockingCallTracer, "__enter__", failing_enter)
        with pytest.raises(RuntimeError, match="entry failed"), SendPathSweep():
            pass
    else:
        real_exit = BlockingCallTracer.__exit__

        def failing_exit(self, *exc):
            real_exit(self, *exc)
            raise RuntimeError("tracer exit failed")

        monkeypatch.setattr(BlockingCallTracer, "__exit__", failing_exit)
        with pytest.raises(RuntimeError, match="exit failed"), SendPathSweep():
            pass
    assert _patched_state() == before
