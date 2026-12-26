"""D4 regression (2026-11-30; bisected to 4996899): a signal during a run raced the run's own worker.

SIGTERM cut the main thread's wait in the run's ``stage_boundary`` run_with_timeout. Its interrupt path
then stopped the worker through ``interrupt_active_worker``, which held only the LAST active worker (the
per-request one) and waited on it. The cancelled request surfaced as a BudgetExceededError, the run's
worker wrote ``partial-observations.json`` with BUDGET_CEILING_EXCEEDED, and the main thread's
``_ensure_failure_artifact`` skipped because that partial existed: no failure artifact for a
signal-stopped run. D4 made the request path faster, so the worker usually won.

Ruling (binding):
1. interrupt_active_worker waits for the run's OUTERMOST worker (active workers are a stack);
2. a request cancelled by an interrupt is recorded as interrupted (SIGNAL_TERMINATED, or
   INTERRUPTED_DURING_COLLECTION for a KeyboardInterrupt), never BUDGET_CEILING_EXCEEDED; a genuine
   budget ceiling still gives BUDGET_CEILING_EXCEEDED;
3. a run ended by a signal always gets failure-artifact.json with SIGNAL_TERMINATED, even when
   partial-observations.json exists (the partial is kept as it is).
"""

from __future__ import annotations

import json
import os
import signal
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from paper1 import nvidia_runtime as rt
from paper1.nvidia_campaign import CampaignRunner
from paper1.nvidia_contract import expand_runs, load_campaign

SLOW_MAIN_S = 0.4


def _watchdog(tmp_path: Path, **kw: Any) -> rt.BudgetWatchdog:
    args = {"max_seconds": 86400.0, "max_usd": 1000.0, "hourly_rate_usd": 1.0}
    args.update(kw)
    return rt.BudgetWatchdog(
        campaign_id="p1-nv-d4-intr", campaign_dir=tmp_path / "camp", authorization_sha256="f" * 64, **args
    )


def _in_thread(fn) -> tuple[threading.Thread, list[BaseException]]:
    errors: list[BaseException] = []

    def _run() -> None:
        try:
            fn()
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    th = threading.Thread(target=_run, daemon=True)
    th.start()
    return th, errors


# ---------------------------------------------------------------- ruling 1 and 2, watchdog level


def test_interrupt_waits_for_the_outermost_worker_and_the_request_is_interrupted_not_a_budget_stop(
    tmp_path: Path, monkeypatch
) -> None:
    """The run's worker (outer) has a request worker (inner) in flight. The interrupt cancels both and
    returns only when the OUTER worker is done; the inner call raises SignalTerminated, never a
    BudgetExceededError."""
    monkeypatch.setattr(rt, "_RECEIVED_TERMINATING_SIGNALS", [signal.SIGTERM])
    wd = _watchdog(tmp_path)
    inner_started = threading.Event()
    events: list[Any] = []

    def inner(_timeout_s: float, cancel_token: rt.WatchdogCancellationToken) -> dict:
        inner_started.set()
        cancel_token.wait(5.0)
        return {}

    def outer(_timeout_s: float) -> dict:
        try:
            wd.run_with_timeout("request", inner, check_phase="await")
        except BaseException as exc:  # noqa: BLE001
            events.append(type(exc))
        time.sleep(0.3)  # the run's own abort path (its artifact write) takes a while
        events.append("outer-finished")
        return {}

    try:
        caller, _errs = _in_thread(lambda: wd.run_with_timeout("stage_boundary", outer))
        assert inner_started.wait(5.0)
        stopped = wd.interrupt_active_worker(grace_s=5.0)
        seen = list(events)
        caller.join(5.0)
        assert stopped is True
        assert seen == [rt.SignalTerminated, "outer-finished"], seen
        assert not wd.unsafe_unconfirmed_stop and wd.stop_confirmed
    finally:
        wd.close()


def test_a_keyboard_interrupt_is_recorded_as_a_keyboard_interrupt(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(rt, "_RECEIVED_TERMINATING_SIGNALS", [])
    wd = _watchdog(tmp_path)
    inner_started = threading.Event()
    events: list[Any] = []

    def inner(_timeout_s: float, cancel_token: rt.WatchdogCancellationToken) -> dict:
        inner_started.set()
        cancel_token.wait(5.0)
        return {}

    def outer(_timeout_s: float) -> dict:
        try:
            wd.run_with_timeout("request", inner, check_phase="await")
        except BaseException as exc:  # noqa: BLE001
            events.append(exc)
        return {}

    try:
        caller, _errs = _in_thread(lambda: wd.run_with_timeout("stage_boundary", outer))
        assert inner_started.wait(5.0)
        assert wd.interrupt_active_worker(grace_s=5.0, interrupt=KeyboardInterrupt()) is True
        caller.join(5.0)
        assert len(events) == 1
        assert type(events[0]) is KeyboardInterrupt and not isinstance(events[0], rt.SignalTerminated)
    finally:
        wd.close()


def test_after_an_interrupt_the_run_sends_no_new_request_and_a_later_call_works(tmp_path: Path, monkeypatch) -> None:
    """No request in flight when the interrupt arrives (open loop between two arrivals): the next request
    the run's worker tries is refused with the interrupt, never sent. Once the run's worker is done, the
    watchdog works again for the next command step."""
    monkeypatch.setattr(rt, "_RECEIVED_TERMINATING_SIGNALS", [signal.SIGTERM])
    wd = _watchdog(tmp_path)
    outer_started = threading.Event()
    sent: list[int] = []
    events: list[Any] = []

    def request(_timeout_s: float) -> dict:
        sent.append(1)
        return {}

    def outer(_timeout_s: float) -> dict:
        outer_started.set()
        time.sleep(0.2)  # waiting for the next arrival time
        try:
            wd.run_with_timeout("request", request, check_phase="await")
        except BaseException as exc:  # noqa: BLE001
            events.append(type(exc))
        return {}

    try:
        caller, _errs = _in_thread(lambda: wd.run_with_timeout("stage_boundary", outer))
        assert outer_started.wait(5.0)
        assert wd.interrupt_active_worker(grace_s=5.0) is True
        caller.join(5.0)
        assert events == [rt.SignalTerminated] and sent == []
        later: list[Any] = []
        th, errs = _in_thread(lambda: later.append(wd.run_with_timeout("request", request, check_phase="await")))
        th.join(5.0)
        assert errs == [] and len(later) == 1 and sent == [1]
    finally:
        wd.close()


def test_a_genuine_ceiling_during_await_is_still_a_budget_stop(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(rt, "_RECEIVED_TERMINATING_SIGNALS", [])
    wd = _watchdog(tmp_path)

    def hangs(_timeout_s: float, cancel_token: rt.WatchdogCancellationToken) -> dict:
        cancel_token.wait(5.0)
        return {}

    try:
        with pytest.raises(rt.BudgetExceededError, match="preempted"):
            wd.run_with_timeout("request", hangs, nominal_timeout_s=0.05, check_phase="await")
    finally:
        wd.close()


# ---------------------------------------------------------------- ruling 2, runtime level (execute_run)


def _runtime(tmp_path: Path, dispatcher, *, max_seconds: float = 3600.0) -> tuple[rt.NvidiaRuntime, Any]:
    from tests.test_nvidia_evidence import _build_valid_upstream_and_main_manifest
    from tests.test_nvidia_runtime import _make_valid_release_file

    campaign_id = "p1-nv-d4-intr-rt"
    _q, _c, _f, main_manifest, approvals = _build_valid_upstream_and_main_manifest(campaign_id)
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    run = replace(expand_runs(config)[0], attempt_budget=4, completion_target=4)
    runtime = rt.NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=tmp_path / "campaigns",
        release_manifest=_make_valid_release_file(tmp_path),
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization={
            "manifest_sha256": main_manifest["manifest_sha256"],
            "run_scope": campaign_id,
            "max_seconds": max_seconds,
            "max_usd": 50.0,
        },
        request_dispatcher=dispatcher,
    )
    return runtime, run


def _run_files(runtime: rt.NvidiaRuntime, name: str) -> list[Path]:
    return sorted(Path(runtime.watchdog.campaign_dir).rglob(name))


def test_execute_run_interrupted_mid_request_leaves_a_signal_failure_artifact_and_no_budget_partial(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(rt, "_RECEIVED_TERMINATING_SIGNALS", [signal.SIGTERM])
    started = threading.Event()
    sent: list[int] = []

    def dispatcher(_run: Any, idx: int, _timeout_s: float, cancel_token: rt.WatchdogCancellationToken) -> dict:
        sent.append(idx)
        if idx == 1:
            started.set()
            cancel_token.wait(5.0)
        return {"status": "ok", "completed": True}

    runtime, run = _runtime(tmp_path, dispatcher)
    wd = runtime.watchdog
    outcome: list[Any] = []
    caller, errs = _in_thread(
        lambda: outcome.append(wd.run_with_timeout("stage_boundary", lambda _t: runtime.execute_run(run, "sequential_s0")))
    )
    try:
        assert started.wait(10.0)
        assert wd.interrupt_active_worker(grace_s=10.0) is True
        caller.join(10.0)
        assert [type(e) for e in errs] == [rt.SignalTerminated], errs
        assert sent == [0, 1]  # nothing sent after the interrupt
        fails = _run_files(runtime, "failure-artifact.json")
        assert len(fails) == 1
        artifact = json.loads(fails[0].read_text("utf-8"))
        assert artifact["reason"] == "SIGNAL_TERMINATED" and artifact["unsent_reason"] == "SIGNAL_TERMINATED"
        assert artifact["completed_count"] == 1 and artifact["cancelled_count"] == 1
        assert _run_files(runtime, "partial-observations.json") == []
        # an interrupt is not a watchdog stop: no unconfirmed-stop mark, nothing halted
        assert not wd.unsafe_unconfirmed_stop and wd.stop_confirmed
        assert runtime._halted_by_watchdog is False
    finally:
        wd.close()


# K5 (2026-12-02): local disk. The former 0.10 s budget was smaller than the synchronous writes before the first
# request on a slow disk (launcher lock with fsync, budget records: 0.146 s in K3), so the ceiling was crossed at
# stage_boundary, not during the await. Budget 0.6 s (ruling of 2026-12-03; K3: passes on the slow disk); the
# dispatcher still waits 5 s, so the ceiling is still crossed during the await. The marker stays, as ruled.
CEILING_DURING_AWAIT_BUDGET_S = 0.6


@pytest.mark.basetemp_disk("local")
def test_execute_run_genuine_ceiling_during_await_still_records_budget_ceiling_exceeded(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(rt, "_RECEIVED_TERMINATING_SIGNALS", [])

    def dispatcher(_run: Any, _idx: int, _timeout_s: float, cancel_token: rt.WatchdogCancellationToken) -> dict:
        cancel_token.wait(5.0)
        return {"status": "ok", "completed": True}

    runtime, run = _runtime(tmp_path, dispatcher, max_seconds=CEILING_DURING_AWAIT_BUDGET_S)
    try:
        outcome = runtime.execute_run(run, "sequential_s0")
        assert outcome["status"] == "PARTIAL" and outcome["reason"] == "BUDGET_CEILING_EXCEEDED"
        partials = _run_files(runtime, "partial-observations.json")
        assert len(partials) == 1
        assert json.loads(partials[0].read_text("utf-8"))["reason"] == "BUDGET_CEILING_EXCEEDED"
        assert _run_files(runtime, "failure-artifact.json") == []
    finally:
        runtime.watchdog.close()


# ---------------------------------------------------------------- ruling 3, campaign level


def _fake_runner(root: Path) -> SimpleNamespace:
    return SimpleNamespace(root_dir=root, campaign_id="p1-nv-d4-intr", watchdog=SimpleNamespace(snapshot=lambda: {"x": 1}))


def _run(run_id: str) -> SimpleNamespace:
    return SimpleNamespace(run_id=run_id, split=SimpleNamespace(value="TRAIN"))


def test_a_signal_stopped_run_gets_its_failure_artifact_even_when_a_partial_exists(tmp_path: Path) -> None:
    runner = _fake_runner(tmp_path)
    run_dir = tmp_path / "raw" / "r-signal"
    run_dir.mkdir(parents=True)
    partial = run_dir / "partial-observations.json"
    partial.write_text('{"reason": "BUDGET_CEILING_EXCEEDED"}\n', encoding="utf-8")
    before = partial.read_bytes()
    CampaignRunner._ensure_failure_artifact(runner, _run("r-signal"), "SIGNAL_TERMINATED")
    artifact = json.loads((run_dir / "failure-artifact.json").read_text("utf-8"))
    assert artifact["reason"] == "SIGNAL_TERMINATED" and artifact["status"] == "PARTIAL"
    assert partial.read_bytes() == before  # the partial is kept as it is


def test_an_existing_failure_artifact_and_other_reasons_are_unchanged(tmp_path: Path) -> None:
    runner = _fake_runner(tmp_path)
    # the runtime's own artifact (with observations) is never rewritten
    own = tmp_path / "raw" / "r-own"
    own.mkdir(parents=True)
    (own / "failure-artifact.json").write_text('{"reason": "SIGNAL_TERMINATED", "observations": [1]}\n', "utf-8")
    CampaignRunner._ensure_failure_artifact(runner, _run("r-own"), "SIGNAL_TERMINATED")
    assert json.loads((own / "failure-artifact.json").read_text("utf-8"))["observations"] == [1]
    # a budget stop with its partial: no failure artifact, as before
    budget = tmp_path / "raw" / "r-budget"
    budget.mkdir(parents=True)
    (budget / "partial-observations.json").write_text("{}\n", encoding="utf-8")
    CampaignRunner._ensure_failure_artifact(runner, _run("r-budget"), "BUDGET_CEILING_EXCEEDED")
    assert not (budget / "failure-artifact.json").exists()


# ---------------------------------------------------------------- the race, deterministic (collect)


def test_collect_signal_with_the_worker_winning_the_race_still_leaves_the_signal_artifact(
    tmp_path: Path, monkeypatch
) -> None:
    """The flaky production-collect test with the race decided: the main thread's interrupt path is slowed
    by SLOW_MAIN_S before it records the failure artifact, so the run's worker always finishes first."""
    from paper1 import nvidia_commands as cmds
    from tests.v4_pilot_collect_fixtures import (
        ATTEMPTS,
        PILOT,
        FakeEngine,
        SamplerLog,
        collect_hooks,
        seat_and_freeze,
    )

    seeded, camp, _toml, runs, hooks, trace = seat_and_freeze(tmp_path, attempts=ATTEMPTS)
    chosen = [r.run_id for r in runs][:3]
    cfg_path = camp / "manifest" / "runtime-config.json"
    cfg = json.loads(cfg_path.read_text("utf-8"))
    cfg["run_ids"] = chosen
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    original = FakeEngine.generate
    order: list[str] = []
    sent: list[str] = []

    async def generate(self, spec):
        run_id = next(c for c in chosen if str(spec.request_id).startswith(c))
        if run_id not in order:
            order.append(run_id)
        if len(order) == 2 and not sent:
            sent.append(str(spec.request_id))
            os.kill(os.getpid(), signal.SIGTERM)
        return await original(self, spec)

    real_ensure = CampaignRunner._ensure_failure_artifact

    def slow_ensure(self, run, reason, *a, **kw):
        if reason == "SIGNAL_TERMINATED":
            time.sleep(SLOW_MAIN_S)
        return real_ensure(self, run, reason, *a, **kw)

    monkeypatch.setattr(FakeEngine, "generate", generate)
    monkeypatch.setattr(CampaignRunner, "_ensure_failure_artifact", slow_ensure)
    argv = ["collect", "--campaign", PILOT, "--root", str(seeded.root), "--manifest", str(camp / "main.json")]
    rc = cmds.campaign_main(argv, runtime_hooks=collect_hooks(seeded, camp, runs, hooks, FakeEngine(trace), SamplerLog()))
    assert sent and rc == 128 + signal.SIGTERM
    first, second = order
    third = next(c for c in chosen if c not in order)
    ledger = json.loads((camp / "manifest" / "campaign-ledger.json").read_text())
    assert ledger["runs"][first]["status"] == "COMPLETE"
    assert (ledger["runs"][second]["status"], ledger["runs"][second]["reason"]) == ("PARTIAL", "SIGNAL_TERMINATED")
    assert ledger["state"] == "PARTIAL" and ledger.get("stop_reason") == "SIGNAL_TERMINATED"
    run_dir = camp / "raw" / second
    artifact = json.loads((run_dir / "failure-artifact.json").read_text())
    assert artifact["reason"] == "SIGNAL_TERMINATED"
    partial = run_dir / "partial-observations.json"
    assert not partial.exists() or json.loads(partial.read_text())["reason"] != "BUDGET_CEILING_EXCEEDED"
    monkeypatch.setattr(FakeEngine, "generate", original)
    rc2 = cmds.campaign_main(argv, runtime_hooks=collect_hooks(seeded, camp, runs, hooks, FakeEngine(trace), SamplerLog()))
    ledger = json.loads((camp / "manifest" / "campaign-ledger.json").read_text())
    assert (ledger["runs"][second]["status"], ledger["runs"][second]["reason"]) == ("PARTIAL", "SIGNAL_TERMINATED")
    assert ledger["runs"][third]["status"] == "COMPLETE", (rc2, ledger["runs"][third])


# ---------------------------------------------------------------- final review items 3 and 4 (stack integrity)


def _wait_for(predicate, timeout_s: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return predicate()


def test_an_interrupt_between_the_checks_and_the_push_refuses_the_request(tmp_path: Path, monkeypatch) -> None:
    """Final review item 3: the refusal check and the push on the stack are one step under
    _active_workers_lock. An interrupt that lands after this call's stop checks (here inside
    require_stop_confirmed) and before the push must still refuse the request: nothing is sent."""
    monkeypatch.setattr(rt, "_RECEIVED_TERMINATING_SIGNALS", [signal.SIGTERM])
    wd = _watchdog(tmp_path)
    outer_started = threading.Event()
    sent: list[int] = []
    events: list[Any] = []
    interrupter: list[threading.Thread] = []
    real_require = rt.BudgetWatchdog.require_stop_confirmed

    def require(self, phase, *a, **kw):  # type: ignore[no-untyped-def]
        out = real_require(self, phase, *a, **kw)
        if phase == "request" and not interrupter:
            th, _errs = _in_thread(lambda: wd.interrupt_active_worker(grace_s=5.0))
            interrupter.append(th)
            assert _wait_for(lambda: wd._pending_interrupt is not None)
        return out

    monkeypatch.setattr(rt.BudgetWatchdog, "require_stop_confirmed", require)

    def request(_timeout_s: float) -> dict:
        sent.append(1)
        return {}

    def outer(_timeout_s: float) -> dict:
        outer_started.set()
        try:
            wd.run_with_timeout("request", request, check_phase="await")
        except BaseException as exc:  # noqa: BLE001
            events.append(type(exc))
        return {}

    try:
        caller, _errs = _in_thread(lambda: wd.run_with_timeout("stage_boundary", outer))
        assert outer_started.wait(5.0)
        caller.join(5.0)
        assert interrupter
        interrupter[0].join(5.0)
        assert sent == [] and events == [rt.SignalTerminated], (sent, events)
        assert wd._active_workers == [] and wd._pending_interrupt is None
    finally:
        wd.close()


def test_a_failed_persist_on_the_timeout_branch_still_takes_the_worker_off_the_stack(
    tmp_path: Path, monkeypatch
) -> None:
    """Final review item 4: on the timeout branch the watchdog gives the worker up even when the
    record write after the stop mark raises; the entry never stays on the stack (an interrupt would
    otherwise wait on a worker the watchdog already gave up, and the pending interrupt never clears)."""
    monkeypatch.setattr(rt, "_RECEIVED_TERMINATING_SIGNALS", [])
    wd = _watchdog(tmp_path)
    real_persist = wd.persist

    def persist():  # type: ignore[no-untyped-def]
        reason = wd.unconfirmed_stop_reason or ""
        if reason and not reason.startswith("CLEANUP_IN_PROGRESS"):
            raise OSError("simulated record write failure after the stop mark")
        return real_persist()

    def ignores_cancel(_timeout_s: float) -> dict:
        time.sleep(1.0)  # one C call: no cooperative cancel, the async injection waits for it
        return {}

    monkeypatch.setattr(wd, "persist", persist)
    try:
        with pytest.raises(OSError, match="simulated"):
            wd.run_with_timeout("request", ignores_cancel, nominal_timeout_s=0.05, check_phase="await")
        assert wd._active_workers == []
    finally:
        monkeypatch.setattr(wd, "persist", real_persist)
        time.sleep(1.1)  # let the sleeping worker end before the watchdog closes
        wd.close()


# ---------------------------------------------------------------- final review item 5 (ruling 3 for Ctrl-C)


def test_a_keyboard_interrupted_run_gets_its_failure_artifact_even_when_a_partial_exists(tmp_path: Path) -> None:
    """Ruling 3 extended (final review item 5): INTERRUPTED_DURING_COLLECTION, like SIGNAL_TERMINATED,
    always gets its failure artifact; the partial is kept as it is."""
    runner = _fake_runner(tmp_path)
    run_dir = tmp_path / "raw" / "r-ctrl-c"
    run_dir.mkdir(parents=True)
    partial = run_dir / "partial-observations.json"
    partial.write_text('{"reason": "BUDGET_CEILING_EXCEEDED"}\n', encoding="utf-8")
    before = partial.read_bytes()
    CampaignRunner._ensure_failure_artifact(runner, _run("r-ctrl-c"), "INTERRUPTED_DURING_COLLECTION")
    artifact = json.loads((run_dir / "failure-artifact.json").read_text("utf-8"))
    assert artifact["reason"] == "INTERRUPTED_DURING_COLLECTION" and artifact["status"] == "PARTIAL"
    assert partial.read_bytes() == before


def test_collect_keyboard_interrupt_with_the_worker_winning_leaves_the_interrupt_artifact(
    tmp_path: Path, monkeypatch
) -> None:
    """Campaign level (final review item 5): a Ctrl-C (KeyboardInterrupt in the main thread) during the
    second run of a production collect, with the main thread's interrupt path slowed so that the run's
    worker finishes first. The run is PARTIAL with INTERRUPTED_DURING_COLLECTION and its failure artifact
    says so; no budget partial."""
    import _thread

    from paper1 import nvidia_commands as cmds
    from tests.v4_pilot_collect_fixtures import (
        ATTEMPTS,
        PILOT,
        FakeEngine,
        SamplerLog,
        collect_hooks,
        seat_and_freeze,
    )

    seeded, camp, _toml, runs, hooks, trace = seat_and_freeze(tmp_path, attempts=ATTEMPTS)
    chosen = [r.run_id for r in runs][:3]
    cfg_path = camp / "manifest" / "runtime-config.json"
    cfg = json.loads(cfg_path.read_text("utf-8"))
    cfg["run_ids"] = chosen
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    original = FakeEngine.generate
    order: list[str] = []
    sent: list[str] = []

    async def generate(self, spec):
        run_id = next(c for c in chosen if str(spec.request_id).startswith(c))
        if run_id not in order:
            order.append(run_id)
        if len(order) == 2 and not sent:
            sent.append(str(spec.request_id))
            _thread.interrupt_main()  # Ctrl-C: KeyboardInterrupt in the main thread
        return await original(self, spec)

    real_ensure = CampaignRunner._ensure_failure_artifact

    def slow_ensure(self, run, reason, *a, **kw):
        if reason == "INTERRUPTED_DURING_COLLECTION":
            time.sleep(SLOW_MAIN_S)
        return real_ensure(self, run, reason, *a, **kw)

    monkeypatch.setattr(rt, "_RECEIVED_TERMINATING_SIGNALS", [])
    monkeypatch.setattr(FakeEngine, "generate", generate)
    monkeypatch.setattr(CampaignRunner, "_ensure_failure_artifact", slow_ensure)
    argv = ["collect", "--campaign", PILOT, "--root", str(seeded.root), "--manifest", str(camp / "main.json")]
    rc = cmds.campaign_main(argv, runtime_hooks=collect_hooks(seeded, camp, runs, hooks, FakeEngine(trace), SamplerLog()))
    assert sent and rc != 0
    first, second = order
    ledger = json.loads((camp / "manifest" / "campaign-ledger.json").read_text())
    assert ledger["runs"][first]["status"] == "COMPLETE"
    assert (ledger["runs"][second]["status"], ledger["runs"][second]["reason"]) == (
        "PARTIAL", "INTERRUPTED_DURING_COLLECTION")
    assert ledger["state"] == "PARTIAL"
    run_dir = camp / "raw" / second
    artifact = json.loads((run_dir / "failure-artifact.json").read_text())
    assert artifact["reason"] == "INTERRUPTED_DURING_COLLECTION"
    partial = run_dir / "partial-observations.json"
    assert not partial.exists() or json.loads(partial.read_text())["reason"] != "BUDGET_CEILING_EXCEEDED"


def test_an_interrupt_with_two_pool_requests_in_flight_cancels_both_and_records_every_observation(
    tmp_path: Path, monkeypatch
) -> None:
    """Final review item 5 (M4): a closed-loop run with two pool requests in flight. The interrupt
    cancels both (each raises the interrupt, neither is a budget stop), no worker removes another's
    stack entry, the interrupt returns only once the run's OUTERMOST worker is done (its artifact is on
    disk by then), and the final failure artifact holds every observation."""
    monkeypatch.setattr(rt, "_RECEIVED_TERMINATING_SIGNALS", [signal.SIGTERM])
    in_flight: set[int] = set()
    lock = threading.Lock()
    both = threading.Event()
    sent: list[int] = []

    def dispatcher(_run: Any, idx: int, _timeout_s: float, cancel_token: rt.WatchdogCancellationToken) -> dict:
        with lock:
            sent.append(idx)
        if idx < 2:
            return {"status": "ok", "completed": True}
        with lock:
            in_flight.add(idx)
            if len(in_flight) >= 2:
                both.set()
        cancel_token.wait(10.0)
        return {"status": "ok", "completed": True}

    runtime, run = _runtime(tmp_path, dispatcher)
    run = replace(run, client_concurrency=2, attempt_budget=6, completion_target=6)
    wd = runtime.watchdog
    caller, errs = _in_thread(
        lambda: wd.run_with_timeout("stage_boundary", lambda _t: runtime.execute_run(run, "closed_loop"))
    )
    try:
        assert both.wait(10.0)
        assert len(wd._active_workers) == 3  # the run's worker and the two pool requests
        assert wd.interrupt_active_worker(grace_s=10.0) is True
        fails = _run_files(runtime, "failure-artifact.json")  # the outermost worker has finished
        assert len(fails) == 1
        caller.join(10.0)
        assert [type(e) for e in errs] == [rt.SignalTerminated], errs
        assert sorted(sent) == [0, 1, 2, 3]  # nothing sent after the interrupt
        artifact = json.loads(fails[0].read_text("utf-8"))
        assert artifact["reason"] == "SIGNAL_TERMINATED"
        assert artifact["completed_count"] == 2 and artifact["cancelled_count"] == 2
        assert sorted(o["request_index"] for o in artifact["observations"]) == [0, 1, 2, 3]
        assert all(o["cancelled"] for o in artifact["observations"] if o["request_index"] >= 2)
        assert _run_files(runtime, "partial-observations.json") == []
        assert wd._active_workers == [] and wd._pending_interrupt is None
        assert not wd.unsafe_unconfirmed_stop and wd.stop_confirmed
    finally:
        wd.close()
