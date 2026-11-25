"""Run-limits record L4 (signed 2026-11-25): a local run failure no longer ends collect.

When a run fails with a class B/C reason (``LOCAL_RUN_FAILURE_REASONS``), the harness stops the server it
owns, runs the quiescence checks the rental-1 scripts ran by hand (``c9c.sh``: no foreign lock or stop
fence, no GPU compute process, the vLLM port closed, no process referring to the campaign directory, the
server stop confirmed), writes them to the run's failure artifact under ``post_failure_checks`` and, when
every check passes, clears the halted state and goes on with the next run (the server is restarted).
A failed check, a non-local reason, a measurement failure and three consecutive failed runs still stop
the campaign PARTIAL.

The campaign is the pilot v4 fixture (``tests/v4_pilot_collect_fixtures.py``) collected through the
real CLI with the production ``NvidiaRuntime``; faults come in through the warm-up and drain hooks.
The system probes are fakes given through the ``quiescence_probes`` hook (as ``resolve-unconfirmed-stop``
takes them in ``tests/test_unconfirmed_stop_resolution.py``).
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import socket
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from paper1 import nvidia_campaign as camp
from paper1 import nvidia_commands as cmds
from paper1 import nvidia_runtime as nrt
from paper1.nvidia_runtime import (
    DrainFailureError,
    NvidiaRuntime,
    ProcessStopError,
    SignalTerminated,
    SingleGpuServerLifecycleManager,
    WarmupConvergenceError,
    WarmupTimeoutError,
)
from tests.v4_pilot_collect_fixtures import (
    PILOT,
    FakeEngine,
    SamplerLog,
    _drain_runner,
    _warmup_runner,
    collect_hooks,
    seat_and_freeze,
)

# Plan positions of the pilot runs used here (configs/nvidia-campaign-v4-pilot.toml order):
# 0, 2, 4, 6, 8 are main7b seed 11 (one macroblock); 24, 25 are external3b seed 11.
SAME_MODEL = (0, 2, 4, 6, 8)
WITH_SWITCH = (0, 2, 4, 24, 25)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _proc(tmp_path: Path, entries: dict[int, list[str]] | None = None,
          parents: dict[int, int] | None = None) -> Path:
    """A fake /proc: ``entries`` give cmdlines, ``parents`` give the ppid field of ``<pid>/stat``."""
    root = tmp_path / "proc"
    root.mkdir(parents=True, exist_ok=True)
    for pid, argv in (entries or {}).items():
        (root / str(pid)).mkdir(exist_ok=True)
        (root / str(pid) / "cmdline").write_bytes(b"\0".join(a.encode() for a in argv) + b"\0")
    for pid, ppid in (parents or {}).items():
        (root / str(pid)).mkdir(exist_ok=True)
        (root / str(pid) / "stat").write_text(f"{pid} (a (b) c) S {ppid} {pid} {pid} 0 -1\n", encoding="utf-8")
    return root


class _Campaign:
    """A frozen pilot campaign with ``picks`` selected; ``collect`` runs the real CLI once.

    The runner shuffles the runs of a (model, seed) macroblock, so faults are placed by execution
    position: ``order`` lists the run ids in the order their warm-up started.
    """

    def __init__(self, tmp_path: Path, picks: tuple[int, ...], monkeypatch, *,
                 engine_cls: type = FakeEngine) -> None:
        self.seeded, self.pilot, _toml, self.all_runs, self.hooks, trace_path = seat_and_freeze(tmp_path / "pilot")
        self.runs = [self.all_runs[i] for i in picks]
        self.ids = [r.run_id for r in self.runs]
        config_path = self.pilot / "manifest" / "runtime-config.json"
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
        cfg["run_ids"] = self.ids
        config_path.write_text(json.dumps(cfg, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        self.engine = engine_cls(trace_path)
        self.starts: list[tuple[str, int]] = []
        self.port = _free_port()
        self.proc_root = _proc(tmp_path)
        self.gpu = ""
        self.invocations = 0
        self.order: list[str] = []
        original = NvidiaRuntime.run_warmup

        def spy(rt, run_id, plan):
            self.order.append(run_id)
            return original(rt, run_id, plan)

        monkeypatch.setattr(NvidiaRuntime, "run_warmup", spy)

    @property
    def position(self) -> int:
        """Execution position of the run whose warm-up or drain is running now."""
        return len(self.order) - 1

    def collect(self, *, warmup=None, drain=None, real_warmup: bool = False, lifecycle: Any = None) -> int:
        """``lifecycle``: the production branch, a stateful lifecycle manager starts the servers (no
        ``server_starter`` hook), as collect wires a SingleGpuServerLifecycleManager."""
        h = collect_hooks(self.seeded, self.pilot, self.all_runs, self.hooks, self.engine, SamplerLog(),
                          real_warmup=real_warmup)
        if warmup is not None:
            h["warmup_runner"] = warmup
        if drain is not None:
            h["drain_runner"] = drain
        if lifecycle is not None:
            h.pop("server_starter")
            h["lifecycle_manager"] = lifecycle
        else:
            h["server_starter"] = lambda model, seed, _timeout: self.starts.append((str(model), int(seed)))
        h["quiescence_probes"] = {"gpu_probe": lambda: self.gpu, "ports_probe": lambda: "22",
                                  "proc_root": self.proc_root, "port": self.port}
        self.invocations += 1
        return cmds.campaign_main(["collect", "--campaign", PILOT, "--root", str(self.seeded.root),
                                   "--manifest", str(self.pilot / "main.json")], runtime_hooks=h)

    def ledger(self) -> dict[str, Any]:
        return json.loads((self.pilot / "manifest" / "campaign-ledger.json").read_text(encoding="utf-8"))

    def status(self) -> list[tuple[str, str | None]]:
        """(status, reason) of every run: the executed ones in execution order, then the others."""
        runs = self.ledger()["runs"]
        rest = [rid for rid in self.ids if rid not in self.order]
        return [(runs[rid]["status"], runs[rid]["reason"]) for rid in self.order + rest]

    def model(self, pos: int) -> str:
        return next(r.model_id for r in self.runs if r.run_id == self.order[pos])

    def artifact(self, pos: int) -> dict[str, Any]:
        path = self.pilot / "raw" / self.order[pos] / "failure-artifact.json"
        return json.loads(path.read_text(encoding="utf-8"))


def _failing_warmup(c: _Campaign, fail: set[int], make_exc):
    """The warm-up hook; the runs at execution positions ``fail`` raise ``make_exc()``."""

    def runner(run_id: str, plan: Any, timeout: float) -> dict[str, Any]:
        if c.position in fail:
            raise make_exc()
        return _warmup_runner(run_id, plan, timeout)

    return runner


def _request_failed() -> WarmupConvergenceError:
    exc = WarmupConvergenceError("warmup failed (failed=3, cancelled=0)")
    exc.reason_code = "WARMUP_REQUEST_FAILED"  # type: ignore[attr-defined]
    return exc


def _timeout() -> WarmupTimeoutError:
    exc = WarmupTimeoutError("warmup rate pacing / deadline exceeded (PHASE_DEADLINE_EXCEEDED)")
    exc.reason_code = "WARMUP_TIMEOUT"  # type: ignore[misc]
    return exc


class _HangingEngine(FakeEngine):
    """FakeEngine whose requests never answer while ``hang`` is set (the P05 seed 11 shape)."""

    hang = False

    async def generate(self, spec: Any):  # type: ignore[override]
        if self.hang:
            await asyncio.sleep(30.0)
        return await super().generate(spec)


def _hang_warmup_at(monkeypatch, c: _Campaign, pos: int, timeout_s: float) -> None:
    """The real warm-up of the run at execution position ``pos`` runs on a hanging engine with a short
    frozen timeout."""
    original_run, original_plan = NvidiaRuntime.run_warmup, camp.plan_cell_warmup

    def run_warmup(self, rid, plan):
        c.engine.hang = len(c.order) == pos  # the spy below appends this run next
        try:
            return original_run(self, rid, plan)
        finally:
            c.engine.hang = False

    def plan_cell_warmup(run, **kw):
        plan = original_plan(run, **kw)
        if len(c.order) == pos:  # planned just before this run's warm-up starts
            plan["warmup_timeout_s"] = timeout_s
        return plan

    monkeypatch.setattr(NvidiaRuntime, "run_warmup", run_warmup)
    monkeypatch.setattr(camp, "plan_cell_warmup", plan_cell_warmup)


# --- the nine tests of the brief ---------------------------------------------------------------------

DONE_OK = ("COMPLETE", "OK")
PLANNED = ("PLANNED_NOT_STARTED", None)


def test_warmup_timeout_on_run_2_runs_the_rest(tmp_path: Path, monkeypatch, capsys) -> None:
    """Record section 7, item 3: a campaign whose second run fails warm-up runs to the end in one collect.
    The timeout is the real one: the run's own warm-up waits on a hanging engine past its frozen timeout.
    Carried from the Task 2 review: the LEDGER reason (not only the exception) is WARMUP_TIMEOUT."""
    c = _Campaign(tmp_path, WITH_SWITCH, monkeypatch, engine_cls=_HangingEngine)
    _hang_warmup_at(monkeypatch, c, 1, timeout_s=0.5)
    rc = c.collect(real_warmup=True)
    err = capsys.readouterr().err
    # by the signed run-limits record L5 (2026-11-25): the timed-out run is rerun at the end and completes
    assert rc == 0, err
    assert c.invocations == 1
    # by the signed run-limits record L4 (2026-11-25): the failed run no longer ends collect
    # by the signed run-limits record L5 (2026-11-25): its rerun is execution position 5 (final status COMPLETE)
    assert c.order[5] == c.order[1]
    assert c.status() == [DONE_OK] * 6
    ledger = c.ledger()
    assert ledger["state"] == "CAPTURE_COMPLETE"  # by the signed run-limits record L5 (2026-11-25)
    assert ledger.get("stop_reason") is None
    attempt_1 = ledger["runs"][c.order[1]]["attempts"][0]
    assert (attempt_1["status"], attempt_1["reason"]) == ("FAILED", "WARMUP_TIMEOUT")
    artifact = json.loads((c.pilot / attempt_1["failure_artifact"]).read_text(encoding="utf-8"))
    assert artifact["reason"] == "WARMUP_TIMEOUT"
    checks = artifact["post_failure_checks"]
    assert checks["all_passed"] is True
    for name in ("lock_released", "no_process_references_campaign", "no_gpu_compute_process", "vllm_port_closed",
                 "server_stop"):
        assert checks[name]["passed"] is True, name
    # The run after the failure restarts the server, although it is in the same (model, seed) macroblock.
    # by the signed run-limits record L5 (2026-11-25): the 7B rerun after the 3B runs starts its own server
    assert [c.model(i) for i in range(6)] == ["main7b"] * 3 + ["external3b"] * 2 + ["main7b"]
    assert c.starts == [("main7b", 11), ("main7b", 11), ("external3b", 11), ("main7b", 11)]


def test_drain_failure_continues(tmp_path: Path, monkeypatch, capsys) -> None:
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch)

    def drain(run_id: str, timeout: float) -> dict[str, Any]:
        if c.position == 1:
            raise DrainFailureError("server did not drain within 30.0s")
        return _drain_runner(run_id, timeout)

    rc = c.collect(drain=drain)
    assert rc == 2, capsys.readouterr().err
    assert c.status() == [DONE_OK, ("FAILED", "DRAIN_FAILED_BEFORE_MEASUREMENT"), DONE_OK, DONE_OK, DONE_OK]
    assert c.ledger()["state"] == "FAILED"
    assert c.artifact(1)["post_failure_checks"]["all_passed"] is True


def test_failed_checks_stop_partial(tmp_path: Path, monkeypatch, capsys) -> None:
    """Record section 7, item 3: a fixture whose checks fail stops PARTIAL (a foreign GPU process)."""
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch)
    c.gpu = "4242"
    rc = c.collect(warmup=_failing_warmup(c, {1}, _request_failed))
    assert rc == 2, capsys.readouterr().err
    assert c.status() == [DONE_OK, ("FAILED", "WARMUP_REQUEST_FAILED")] + [PLANNED] * 3
    ledger = c.ledger()
    assert ledger["state"] == "PARTIAL"
    assert ledger["stop_reason"] == "POST_FAILURE_CHECKS_FAILED"  # review round 1, ruling R14
    checks = c.artifact(1)["post_failure_checks"]
    assert checks["all_passed"] is False
    assert checks["no_gpu_compute_process"] == {"passed": False, "probe_output": "4242"}
    assert checks["lock_released"]["passed"] is True  # the other checks are still recorded


def test_three_consecutive_failures_stop_partial(tmp_path: Path, monkeypatch, capsys) -> None:
    """Record section 7, item 3: three consecutive failed runs stop the campaign PARTIAL."""
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch)
    rc = c.collect(warmup=_failing_warmup(c, {1, 2, 3}, _request_failed))
    assert rc == 2, capsys.readouterr().err
    assert c.status() == [DONE_OK] + [("FAILED", "WARMUP_REQUEST_FAILED")] * 3 + [PLANNED]
    ledger = c.ledger()
    assert (ledger["state"], ledger["stop_reason"]) == ("PARTIAL", "CONSECUTIVE_RUN_FAILURES")
    for pos in (1, 2, 3):  # every failed run is still reported with its checks
        assert c.artifact(pos)["post_failure_checks"]["all_passed"] is True


def test_two_failures_then_a_success_reset_the_breaker(tmp_path: Path, monkeypatch, capsys) -> None:
    """The breaker counts consecutive failures only: fail, fail, success, fail runs to the end."""
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch)
    rc = c.collect(warmup=_failing_warmup(c, {1, 2, 4}, _request_failed))
    assert rc == 2, capsys.readouterr().err
    failed = ("FAILED", "WARMUP_REQUEST_FAILED")
    assert c.status() == [DONE_OK, failed, failed, DONE_OK, failed]
    assert c.ledger()["state"] == "FAILED" and c.ledger().get("stop_reason") is None


def test_breaker_counts_across_model_switch(tmp_path: Path, monkeypatch, capsys) -> None:
    """Review Focus 5: 7B, 7B, 3B fail in a row; the breaker counts across the model switch."""
    c = _Campaign(tmp_path, WITH_SWITCH, monkeypatch)
    rc = c.collect(warmup=_failing_warmup(c, {1, 2, 3}, _request_failed))
    assert rc == 2, capsys.readouterr().err
    assert [c.model(i) for i in (1, 2, 3)] == ["main7b", "main7b", "external3b"]
    assert c.status() == [DONE_OK] + [("FAILED", "WARMUP_REQUEST_FAILED")] * 3 + [PLANNED]
    ledger = c.ledger()
    assert (ledger["state"], ledger["stop_reason"]) == ("PARTIAL", "CONSECUTIVE_RUN_FAILURES")


def test_recovery_checks_ignore_own_process_tree(tmp_path: Path, monkeypatch, capsys) -> None:
    """Review Focus 2: the collect process and its parent name the campaign; the checks ignore them.
    A foreign process naming the campaign still fails the same check."""
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch)
    own_argv = ["python3", "-m", "paper1ctl", "collect", "--campaign", PILOT, "--root", str(c.seeded.root)]
    c.proc_root = _proc(tmp_path / "own", {os.getpid(): own_argv,
                                          os.getppid(): ["bash", "-c", f"paper1ctl collect {c.pilot}"]})
    rc = c.collect(warmup=_failing_warmup(c, {1}, _request_failed))
    assert rc == 2, capsys.readouterr().err
    assert [s for s, _r in c.status()] == ["COMPLETE", "FAILED", "COMPLETE", "COMPLETE", "COMPLETE"]
    scan = c.artifact(1)["post_failure_checks"]["no_process_references_campaign"]
    assert scan["passed"] is True and scan["live_references"] == []

    foreign = _proc(tmp_path / "foreign", {os.getpid(): own_argv, 999_999: ["tail", "-f", f"{c.pilot}/logs/x"]})
    checks = camp.quiescence_checks(
        c.pilot, PILOT, gpu_probe=lambda: "", ports_probe=lambda: "22", proc_root=foreign,
        exclude_pids=frozenset({os.getpid(), os.getppid()}), expect_lock_held_by_self=False, port=c.port,
    )
    assert checks["no_process_references_campaign"]["passed"] is False
    assert [h["pid"] for h in checks["no_process_references_campaign"]["live_references"]] == [999_999]
    assert checks["all_passed"] is False


def test_recovery_keeps_launcher_lock(tmp_path: Path, monkeypatch, capsys) -> None:
    """Review Focus 3: after recovery the launcher lock still holds the runner's token, without the
    quarantine marks, and ``stop_owned_campaign`` (which releases the lock) is never called. The failed
    run leaves the watchdog and the lock marked unconfirmed, as the rental-1 P05 seed 11 timeout did."""
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch)
    spy_warmup = NvidiaRuntime.run_warmup

    def run_warmup(self, run_id, plan):
        if len(c.order) != 1:
            return spy_warmup(self, run_id, plan)
        c.order.append(run_id)
        self.watchdog.mark_unconfirmed_stop(f"warmup for {run_id} has 1 unresolved in-flight request(s) after cancel grace")
        self._halted_by_watchdog = True
        self._mark_lock_unconfirmed_stop()
        self.watchdog.persist()
        raise _timeout()

    monkeypatch.setattr(NvidiaRuntime, "run_warmup", run_warmup)
    stop_owned_calls: list[Any] = []
    monkeypatch.setattr(nrt, "stop_owned_campaign", lambda *a, **k: stop_owned_calls.append((a, k)))
    seen: list[dict[str, Any]] = []
    original_recover = camp.CampaignRunner._recover_after_local_failure

    def recover(self, run, reason):
        lock_path = self.root_dir / "manifest" / "launcher.lock.json"
        before = json.loads(lock_path.read_text(encoding="utf-8"))
        ok = original_recover(self, run, reason)
        after = json.loads(lock_path.read_text(encoding="utf-8"))
        seen.append({"ok": ok, "token": self._ownership_token, "before": before, "after": after})
        return ok

    monkeypatch.setattr(camp.CampaignRunner, "_recover_after_local_failure", recover)
    rc = c.collect()
    # by the signed run-limits record L5 (2026-11-25): the timed-out run is rerun at the end and completes
    assert rc == 0, capsys.readouterr().err
    assert c.order[5] == c.order[1] and c.status() == [DONE_OK] * 6
    assert len(seen) == 1 and seen[0]["ok"] is True
    before, after = seen[0]["before"], seen[0]["after"]
    assert before["unsafe_unconfirmed_stop"] is True  # the failure quarantined the lock
    assert after["ownership_token"] == seen[0]["token"] == before["ownership_token"]
    assert after["pid"] == os.getpid()
    assert after.get("unsafe_unconfirmed_stop") is False and after.get("stop_confirmed") is True
    assert stop_owned_calls == []
    ledger = c.ledger()
    assert ledger["unsafe_unconfirmed_stop"] is False and ledger["stop_confirmed"] is True
    # The cleared stop stays in the ledger as history, pointing at the checks.
    # by the signed run-limits record L5 (2026-11-25): attempt 1's artifact moved to attempt-1/ before the rerun
    assert ledger["local_failure_stop_clearances"] == [{
        "run_id": c.order[1], "reason": "WARMUP_TIMEOUT",
        "unconfirmed_stop_reason": f"warmup for {c.order[1]} has 1 unresolved in-flight request(s) after cancel grace",
        "checks": f"raw/{c.order[1]}/attempt-1/failure-artifact.json#post_failure_checks",
    }]
    assert (c.pilot / "raw" / c.order[1] / "attempt-1" / "failure-artifact.json").is_file()
    assert not (c.pilot / "manifest" / "launcher.lock.json").exists()  # released at the end, as always
    # The campaign exports (no resolve-unconfirmed-stop needed: the L4 checks confirmed the stop).
    from tests.test_resume_after_metrics_fault import _export

    assert _export(c.seeded.root, tmp_path / "export") == 0, capsys.readouterr().err
    assert len(list((tmp_path / "export").glob("*.tar"))) == 1


def test_measurement_failure_still_stops(tmp_path: Path, monkeypatch, capsys) -> None:
    """A run that fails after measurement (the bundle does not verify) still stops the campaign."""
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch)
    original = camp._raw_evidence.verify_run_evidence

    def verify(bundle_dir: Path):
        if c.position == 1:
            return SimpleNamespace(ok=False, errors=["TEST_INJECTED"])
        return original(bundle_dir)

    monkeypatch.setattr(camp._raw_evidence, "verify_run_evidence", verify)
    recovered: list[str] = []
    monkeypatch.setattr(camp.CampaignRunner, "_recover_after_local_failure",
                        lambda self, run, reason: recovered.append(reason) or True)
    rc = c.collect()
    assert rc == 2, capsys.readouterr().err
    assert c.status() == [DONE_OK, ("FAILED", "RAW_EVIDENCE_INVALID:TEST_INJECTED")] + [PLANNED] * 3
    assert c.ledger()["state"] == "PARTIAL"
    assert recovered == []


def test_model_switch_after_recovered_failure_uses_new_name(tmp_path: Path, monkeypatch, capsys) -> None:
    """Record section 6 through L4: 7B times out in warm-up (backend halted) and is recovered; the next
    run is 3B and its requests carry ``external3b``, not ``main7b``."""
    c = _Campaign(tmp_path, (0, 2, 24), monkeypatch)
    rc = c.collect(warmup=_failing_warmup(c, {1}, _timeout))
    # by the signed run-limits record L5 (2026-11-25): the 7B timeout is rerun after the 3B run and completes
    assert rc == 0, capsys.readouterr().err
    assert c.status() == [DONE_OK] * 4
    assert [c.model(i) for i in range(4)] == ["main7b", "main7b", "external3b", "main7b"]
    models = [r["model"] for r in c.engine.requests]
    k = len(models) // 3
    assert models and models == ["main7b"] * k + ["external3b"] * k + ["main7b"] * k
    assert c.starts == [("main7b", 11), ("external3b", 11), ("main7b", 11)]


# --- carried test requests -----------------------------------------------------------------------------


def test_reasonless_warmup_failure_is_warmup_failed_and_stops(tmp_path: Path, monkeypatch, capsys) -> None:
    """Carried from the Task 2 review: a WarmupConvergenceError without a reason code is WARMUP_FAILED,
    which is not a local reason (a broken result path), so the campaign stops as before L4."""
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch)
    rc = c.collect(warmup=_failing_warmup(c, {1}, lambda: WarmupConvergenceError("no reason code")))
    assert rc == 2, capsys.readouterr().err
    assert c.status() == [DONE_OK, ("FAILED", "WARMUP_FAILED")] + [PLANNED] * 3
    assert c.ledger()["state"] == "PARTIAL"
    assert "post_failure_checks" not in c.artifact(1)


def test_outer_watchdog_preemption_during_warmup_is_warmup_timeout(tmp_path: Path, monkeypatch, capsys) -> None:
    """Carried from Task 5, option (a): on the KV-sampled (production) path the campaign's outer watchdog
    preempts a warm-up hung past its frozen timeout plus the margin. With budget left that is the run's
    own WARMUP_TIMEOUT (a local failure, L4 goes on), not BUDGET_CEILING_EXCEEDED."""
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch)
    original_plan = camp.plan_cell_warmup

    def plan_cell_warmup(run, **kw):
        plan = original_plan(run, **kw)
        if len(c.order) == 1:  # planned just before the second run's warm-up starts
            plan["warmup_timeout_s"] = 0.2
        return plan

    monkeypatch.setattr(camp, "plan_cell_warmup", plan_cell_warmup)
    monkeypatch.setattr(camp, "WARMUP_WATCHDOG_MARGIN_S", 0.2)

    def warmup(run_id: str, plan: Any, timeout: float) -> dict[str, Any]:
        if c.position == 1:
            time.sleep(1.0)  # the inner warm-up hangs past plan + margin
        return _warmup_runner(run_id, plan, timeout)

    rc = c.collect(warmup=warmup)
    # by the signed run-limits record L5 (2026-11-25): the timed-out run is rerun at the end and completes
    assert rc == 0, capsys.readouterr().err
    assert c.order[5] == c.order[1] and c.status() == [DONE_OK] * 6
    ledger = c.ledger()
    assert ledger["state"] == "CAPTURE_COMPLETE" and ledger.get("stop_reason") is None
    attempt_1 = ledger["runs"][c.order[1]]["attempts"][0]
    assert (attempt_1["status"], attempt_1["reason"]) == ("FAILED", "WARMUP_TIMEOUT")
    artifact = json.loads((c.pilot / attempt_1["failure_artifact"]).read_text(encoding="utf-8"))
    assert artifact["detail"]["outer_watchdog_preempted"] is True
    assert artifact["post_failure_checks"]["all_passed"] is True


@pytest.mark.parametrize("held", [True, False], ids=["held-by-self", "foreign-token"])
def test_quiescence_checks_lock_held_by_self(tmp_path: Path, held: bool) -> None:
    """``expect_lock_held_by_self``: the lock check passes only for this runner's token and pid, and
    never with a stop fence."""
    root = tmp_path / "campaign" / PILOT
    (root / "manifest").mkdir(parents=True)
    token = "a" * 32
    lock = {"schema_version": "paper1-nvidia-launcher-lock-v2", "campaign_id": PILOT, "pid": os.getpid(),
            "ownership_token": token if held else "b" * 32, "owned_processes": []}
    (root / "manifest" / "launcher.lock.json").write_text(json.dumps(lock), encoding="utf-8")
    kw = {"gpu_probe": lambda: "", "ports_probe": lambda: "22", "proc_root": _proc(tmp_path),
          "exclude_pids": frozenset(), "port": _free_port()}
    own = camp.quiescence_checks(root, PILOT, expect_lock_held_by_self=True, ownership_token=token, **kw)
    assert own["lock_released"]["passed"] is held and own["all_passed"] is held
    # resolve's mode: any lock is a failure.
    assert camp.quiescence_checks(root, PILOT, expect_lock_held_by_self=False, **kw)["lock_released"]["passed"] is False
    (root / "manifest" / "stop-in-progress.json").write_text("{}", encoding="utf-8")
    fenced = camp.quiescence_checks(root, PILOT, expect_lock_held_by_self=True, ownership_token=token, **kw)
    assert fenced["lock_released"]["passed"] is False


# --- review round 1 (Task 7 review finding A and ruling R14) -------------------------------------------


def test_signal_during_recovery_is_a_controlled_stop(tmp_path: Path, monkeypatch, capsys) -> None:
    """Finding A: SIGTERM arriving while recovery stops the server (raised inside the loop's except
    handler) ends collect PARTIAL with SIGNAL_TERMINATED, as the loop's own signal branches do; the
    ledger is not left COLLECTING."""
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch)

    def stop(self):
        raise SignalTerminated(signal.SIGTERM)

    monkeypatch.setattr(NvidiaRuntime, "stop_server_after_local_failure", stop)
    rc = c.collect(warmup=_failing_warmup(c, {1}, _request_failed))
    assert rc == 2, capsys.readouterr().err
    ledger = c.ledger()
    assert (ledger["state"], ledger["stop_reason"]) == ("PARTIAL", "SIGNAL_TERMINATED")
    assert c.status() == [DONE_OK, ("FAILED", "WARMUP_REQUEST_FAILED")] + [PLANNED] * 3
    assert not (c.pilot / "manifest" / "launcher.lock.json").exists()  # released on the way out


def test_recovery_checks_ignore_whole_ancestor_chain(tmp_path: Path, monkeypatch, capsys) -> None:
    """Ruling R14 (1): the whole ancestor chain of collect is excluded (a ``tmux new-session -d`` string
    two levels up names the campaign), while an unrelated process naming the campaign is still flagged."""
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch)
    me, parent, tmux, rsync = os.getpid(), os.getppid(), 900_001, 900_002
    tmux_argv = ["tmux", "new-session", "-d", f"paper1ctl collect --campaign {PILOT} --root {c.seeded.root}"]
    chain = {me: parent, parent: tmux, tmux: 1}
    c.proc_root = _proc(tmp_path / "chain", {tmux: tmux_argv}, chain)
    rc = c.collect(warmup=_failing_warmup(c, {1}, _request_failed))
    assert rc == 2, capsys.readouterr().err
    assert [s for s, _r in c.status()] == ["COMPLETE", "FAILED", "COMPLETE", "COMPLETE", "COMPLETE"]
    assert c.artifact(1)["post_failure_checks"]["no_process_references_campaign"]["passed"] is True

    assert camp.own_ancestor_pids(c.proc_root) == {me, parent, tmux, 1}
    sibling = _proc(tmp_path / "sibling", {tmux: tmux_argv, rsync: ["rsync", "--server", "-a", ".", str(c.pilot)]},
                    {**chain, rsync: tmux})
    checks = camp.quiescence_checks(
        c.pilot, PILOT, gpu_probe=lambda: "", ports_probe=lambda: "22", proc_root=sibling,
        exclude_pids=camp.own_ancestor_pids(sibling), expect_lock_held_by_self=False, port=c.port,
    )
    assert [h["pid"] for h in checks["no_process_references_campaign"]["live_references"]] == [rsync]
    # Without a readable stat (macOS, no /proc) only this pid and its parent are excluded.
    assert camp.own_ancestor_pids(tmp_path / "no-proc") == {me, parent}


class _FakeLifecycle:
    """A stateful lifecycle manager with the production manager's same-model no-op."""

    def __init__(self, *, fail_stop: bool = False) -> None:
        self.active_model: str | None = None
        self.log: list[tuple[str, str | None]] = []
        self.fail_stop = fail_stop

    def switch_model(self, model_id: str, condition: str = "C") -> str:
        if self.active_model == model_id:
            self.log.append(("noop", model_id))
        else:
            self.log.append(("start", model_id))
            self.active_model = model_id
        return "http://fake-engine.invalid/v1"

    def stop_without_drain(self, term_timeout_s: float = 5.0, kill_timeout_s: float = 5.0) -> None:
        self.log.append(("stop_without_drain", self.active_model))
        if self.fail_stop:
            raise ProcessStopError("failed to stop server process pid=4242 for main7b-C")
        self.active_model = None

    def drain_and_stop(self, term_timeout_s: float = 5.0, kill_timeout_s: float = 5.0) -> None:
        self.log.append(("drain_and_stop", self.active_model))
        self.active_model = None


@pytest.mark.parametrize("fail_stop", [False, True], ids=["stops", "stop-raises"])
def test_production_lifecycle_branch(tmp_path: Path, monkeypatch, capsys, fail_stop: bool) -> None:
    """Ruling R14 (2, 3): with a lifecycle manager (no ``server_starter``), recovery terminates the server
    without the drain wait and resets the manager, so the next run of the SAME model starts a fresh
    server. A manager that raises during the stop fails closed: PARTIAL, POST_FAILURE_CHECKS_FAILED."""
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch)
    lifecycle = _FakeLifecycle(fail_stop=fail_stop)
    rc = c.collect(warmup=_failing_warmup(c, {1}, _request_failed), lifecycle=lifecycle)
    assert rc == 2, capsys.readouterr().err
    checks = c.artifact(1)["post_failure_checks"]
    if not fail_stop:
        assert [s for s, _r in c.status()] == ["COMPLETE", "FAILED", "COMPLETE", "COMPLETE", "COMPLETE"]
        assert checks["all_passed"] is True
        assert checks["server_stop"]["report"]["lifecycle_stop"] == "TERMINATED_WITHOUT_DRAIN"
        # start, terminate without drain (state reset), a fresh start of the same model, the final stop
        assert lifecycle.log == [("start", "main7b"), ("stop_without_drain", "main7b"), ("start", "main7b"),
                                 ("drain_and_stop", "main7b")]
    else:
        assert c.status() == [DONE_OK, ("FAILED", "WARMUP_REQUEST_FAILED")] + [PLANNED] * 3
        ledger = c.ledger()
        assert (ledger["state"], ledger["stop_reason"]) == ("PARTIAL", "POST_FAILURE_CHECKS_FAILED")
        assert checks["all_passed"] is False and checks["server_stop"]["passed"] is False
        assert "ProcessStopError" in checks["server_stop"]["error"]
        assert ("drain_and_stop", "main7b") not in lifecycle.log[:2]  # the stop never drained


def test_real_lifecycle_manager_stop_without_drain_resets_state(tmp_path: Path, monkeypatch) -> None:
    """``SingleGpuServerLifecycleManager.stop_without_drain`` never runs the quiesce/drain wait,
    confirms the port is free and resets the manager (its same-model no-op no longer applies)."""
    import subprocess
    import sys

    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    mgr = SingleGpuServerLifecycleManager(tmp_path / "campaign", {"port_release_timeout_s": 1.0}, port=_free_port())
    mgr.active_model, mgr.active_condition, mgr.active_pid = "main7b", "C", proc.pid
    mgr.running_processes, mgr.port_bound = ["main7b-C"], True

    def no_drain(*_a, **_k):
        raise AssertionError("stop_without_drain must not drain")

    monkeypatch.setattr(mgr, "quiesce_and_drain", no_drain)
    mgr.stop_without_drain(term_timeout_s=0.5, kill_timeout_s=0.5)
    assert (mgr.active_model, mgr.active_condition, mgr.active_pid) == (None, None, None)
    assert mgr.running_processes == [] and mgr.port_bound is False
    assert "stop_without_drain server=main7b-C" in mgr.transition_log
    mgr.stop_without_drain()  # nothing runs: a no-op
