from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from paper1.nvidia_campaign import (
    CampaignRunner,
    CampaignState,
    ProviderApiForbiddenError,
    RunStatus,
)
from paper1.nvidia_commands import campaign_main
from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_runtime import (
    BudgetExceededError,
    BudgetWatchdog,
    NvidiaRuntime,
    OwnershipError,
    ProcessStopError,
    SingleGpuServerLifecycleManager,
    default_converged_warmup_windows,
    get_process_pgid,
    get_process_start_identity,
    stop_owned_campaign,
)
from tests.test_nvidia_evidence import _build_valid_upstream_and_main_manifest


class FakeMonotonicClock:
    def __init__(self, initial: float = 1000.0) -> None:
        self.current = float(initial)

    def __call__(self) -> float:
        return self.current

    def advance(self, seconds: float) -> float:
        self.current += float(seconds)
        return self.current


def _make_valid_release_file(tmp_path: Path) -> Path:
    sample_file = tmp_path / "sample_tracked.txt"
    sample_file.write_text("paper1-release-fixture\n", encoding="utf-8")
    import hashlib

    digest = hashlib.sha256(sample_file.read_bytes()).hexdigest()
    release_path = tmp_path / "release.json"
    release_path.write_text(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-release-v1",
                "release_id": "rel-test-v1",
                "file_digests": {"sample_tracked.txt": digest},
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    return release_path


def test_runtime_import_has_no_live_side_effects_and_rejects_bad_authorization_or_zero_budget(
    tmp_path: Path,
) -> None:
    campaign_id = "p1-nv-t2-auth-budget0"
    campaigns_root = tmp_path / "campaigns"
    release_path = _make_valid_release_file(tmp_path)
    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        campaign_id
    )
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    run_plan = expand_runs(config)[0]

    dispatched: list[int] = []

    def _dispatcher(_run: Any, req_idx: int, _timeout_s: float) -> dict[str, object]:
        dispatched.append(req_idx)
        return {"status": "ok", "completed": True}

    # 1. max_seconds = 0 must be rejected in constructor with 0 dispatches
    with pytest.raises(ValueError, match="max_seconds|budget"):
        NvidiaRuntime(
            campaign_id=campaign_id,
            root_dir=campaigns_root,
            release_manifest=release_path,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            authorization={
                "manifest_sha256": main_manifest["manifest_sha256"],
                "run_scope": campaign_id,
                "max_seconds": 0.0,
                "max_usd": 50.0,
            },
            request_dispatcher=_dispatcher,
        )
    assert len(dispatched) == 0

    # 2. max_usd = 0 must be rejected in constructor with 0 dispatches
    with pytest.raises(ValueError, match="max_usd|budget"):
        NvidiaRuntime(
            campaign_id=campaign_id,
            root_dir=campaigns_root,
            release_manifest=release_path,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            authorization={
                "manifest_sha256": main_manifest["manifest_sha256"],
                "run_scope": campaign_id,
                "max_seconds": 3600.0,
                "max_usd": 0.0,
            },
            request_dispatcher=_dispatcher,
        )
    assert len(dispatched) == 0

    # 3. storage_reserve_usd >= max_usd leaves 0 operational budget -> rejected with 0 dispatches
    with pytest.raises(BudgetExceededError, match="storage_reserve_usd|budget|USD"):
        NvidiaRuntime(
            campaign_id=campaign_id,
            root_dir=campaigns_root,
            release_manifest=release_path,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            authorization={
                "manifest_sha256": main_manifest["manifest_sha256"],
                "run_scope": campaign_id,
                "max_seconds": 3600.0,
                "max_usd": 10.0,
                "storage_reserve_usd": 10.0,
            },
            request_dispatcher=_dispatcher,
        )
    assert len(dispatched) == 0

    # 4. Wrong run_scope must be rejected with 0 dispatches
    with pytest.raises(ValueError, match="run_scope"):
        NvidiaRuntime(
            campaign_id=campaign_id,
            root_dir=campaigns_root,
            release_manifest=release_path,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            authorization={
                "manifest_sha256": main_manifest["manifest_sha256"],
                "run_scope": "other-campaign",
                "max_seconds": 3600.0,
                "max_usd": 50.0,
            },
            request_dispatcher=_dispatcher,
        )
    assert len(dispatched) == 0

    # 5. Provider billing API is strictly forbidden inside NvidiaRuntime
    runtime = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=campaigns_root,
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization={
            "manifest_sha256": main_manifest["manifest_sha256"],
            "run_scope": campaign_id,
            "max_seconds": 3600.0,
            "max_usd": 50.0,
        },
        request_dispatcher=_dispatcher,
    )
    with pytest.raises(ProviderApiForbiddenError):
        runtime.call_provider_api("terminate_pod")
    assert len(dispatched) == 0
    assert run_plan.timeout_s == 300


def test_budget_watchdog_bounds_nominal_timeouts_and_stops_mid_run_with_partial_counts(
    tmp_path: Path,
) -> None:
    from dataclasses import replace

    campaign_id = "p1-nv-t2-midrun-budget"
    campaigns_root = tmp_path / "campaigns"
    release_path = _make_valid_release_file(tmp_path)
    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        campaign_id
    )
    clock = FakeMonotonicClock(1000.0)

    dispatched_indices: list[int] = []
    observed_timeouts: list[float] = []

    def _dispatcher(
        _run: Any,
        req_idx: int,
        timeout_s: float,
    ) -> dict[str, object]:
        dispatched_indices.append(req_idx)
        observed_timeouts.append(timeout_s)
        # Advance 15s during dispatch and 15s during await (30s per request)
        clock.advance(15.0)
        return {"status": "ok", "completed": True, "await_advance_s": 15.0}

    runtime = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=campaigns_root,
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization={
            "manifest_sha256": main_manifest["manifest_sha256"],
            "run_scope": campaign_id,
            "max_seconds": 100.0,
            "max_usd": 50.0,
        },
        request_dispatcher=_dispatcher,
        warmup_runner=lambda _r, _p, _t: {
            "warmup_completed": 200,
            "converged": True,
            "windows": default_converged_warmup_windows(),
        },
        drain_probe=lambda _r, _t: {"active_after_drain": 0, "waiting_after_drain": 0, "drained": True},
        clock=clock,
        hourly_rate_usd=3.60,
    )

    # Check nominal timeout bounding before any elapsed time (remaining=100s < request=300, drain=600, warmup=1800)
    assert runtime.watchdog.effective_timeout("request") == pytest.approx(100.0)
    assert runtime.watchdog.effective_timeout("drain") == pytest.approx(100.0)
    assert runtime.watchdog.effective_timeout("warmup") == pytest.approx(100.0)

    # Also check when remaining ceiling is 5000s that nominal caps (300/600/3600) apply
    big_watchdog = BudgetWatchdog(
        campaign_id=campaign_id,
        campaign_dir=campaigns_root / "big-check",
        authorization_sha256="a" * 64,
        max_seconds=5000.0,
        max_usd=500.0,
        clock=clock,
    )
    assert big_watchdog.effective_timeout("request") == pytest.approx(300.0)
    assert big_watchdog.effective_timeout("drain") == pytest.approx(600.0)
    # by the signed uniform-cap amendment B3 (2026-11-25): NOMINAL_WARMUP_TIMEOUT_S 1800 -> 3600
    assert big_watchdog.effective_timeout("warmup") == pytest.approx(3600.0)

    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    base_run = expand_runs(config)[0]
    short_run = replace(base_run, attempt_budget=10, completion_target=8)

    # Startup, warmup, drain each advance clock by 2s (6s total; 94s remaining)
    runtime.restart_server(short_run.model_id, short_run.replicate_seed)
    clock.advance(2.0)
    runtime.run_warmup(short_run.run_id, {"warmup_mode": "sequential", "reset_e4_phase_zero": False})
    clock.advance(2.0)
    drain_res = runtime.drain_queue(short_run.run_id)
    assert drain_res["drained"] is True
    clock.advance(2.0)

    outcome = runtime.execute_run(short_run, "sequential_s0")
    assert outcome["status"] == "PARTIAL"
    assert outcome["reason"] == "BUDGET_CEILING_EXCEEDED"
    # With 94s remaining and 30s per request (15s dispatch + 15s await):
    # req 0 -> 36s, req 1 -> 66s, req 2 -> 96s (completed=3), req 3 dispatch+await -> 126s >= 100s (stopped!)
    assert outcome["completed_count"] == 3
    assert outcome["attempted_count"] == 4
    assert outcome["unsent_count"] == 6
    assert outcome["unsent_reason"] == "BUDGET_CEILING_EXCEEDED"
    assert len(dispatched_indices) == 4
    assert all(0.0 < t <= 100.0 for t in observed_timeouts)

    # Verify all watchdog measurement points were recorded
    phases = runtime.watchdog.phase_checks
    for required_phase in ("startup", "warmup", "drain", "dispatch", "await", "stage_boundary"):
        assert phases.get(required_phase, 0) >= 1

    # Partial artifact must exist on disk
    partial_path = Path(str(outcome["partial_artifact_path"]))
    assert partial_path.is_file()


def test_cumulative_budget_persists_across_resume_and_blocks_reset_on_harness_restart(
    tmp_path: Path,
) -> None:
    from dataclasses import replace

    campaign_id = "p1-nv-t2-resume-budget"
    campaigns_root = tmp_path / "campaigns"
    release_path = _make_valid_release_file(tmp_path)
    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        campaign_id
    )
    clock = FakeMonotonicClock(5000.0)
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    runs = [
        replace(r, attempt_budget=4, completion_target=4)
        for r in expand_runs(config)[:2]
    ]

    # Hourly rate $3.60/hr = $0.001/sec.
    # max_usd = $0.10, storage_reserve_usd = $0.02 -> $0.08 remaining = 80.0 seconds effective USD ceiling
    # (even though max_seconds = 200.0s).
    auth = {
        "manifest_sha256": main_manifest["manifest_sha256"],
        "run_scope": campaign_id,
        "max_seconds": 200.0,
        "max_usd": 0.10,
        "hourly_rate_usd": 3.60,
        "billing_quantum_seconds": 1.0,
        "storage_reserve_usd": 0.02,
    }

    dispatched_runs: list[tuple[str, int]] = []
    interrupt_on_second_run = True

    def _dispatcher(run: Any, req_idx: int, _timeout_s: float) -> dict[str, object]:
        if interrupt_on_second_run and run.run_id == runs[1].run_id and req_idx == 0:
            raise KeyboardInterrupt("operator disconnect before second run request finishes")
        dispatched_runs.append((run.run_id, req_idx))
        clock.advance(12.5)  # 4 requests * 12.5s = 50.0s in run 0
        return {"status": "ok", "completed": True}

    runtime1 = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=campaigns_root,
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        request_dispatcher=_dispatcher,
        warmup_runner=lambda _r, _p, _t: {
            "warmup_completed": 200,
            "converged": True,
            "windows": default_converged_warmup_windows(),
        },
        drain_probe=lambda _r, _t: {"active_after_drain": 0, "waiting_after_drain": 0, "drained": True},
        clock=clock,
    )
    runner1 = CampaignRunner(
        campaign_id=campaign_id,
        root_dir=campaigns_root,
        runs=runs,
        backend=runtime1,
        hardware_fingerprint={
            "gpu_uuid": "GPU-1",
            "image_digest": "sha256:" + "a" * 64,
            "source_sha256": "b" * 64,
        },
        authorized_ceiling=auth,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
        clock=clock,
    )
    state1 = runner1.resume_collection()
    assert state1 is CampaignState.PARTIAL
    assert runner1.get_run_status(runs[0].run_id) is RunStatus.COMPLETE
    assert runner1.get_run_status(runs[1].run_id) is RunStatus.PARTIAL
    assert runtime1.watchdog.cumulative_elapsed_seconds == pytest.approx(50.0)
    assert runtime1.watchdog.cumulative_estimated_usd == pytest.approx(0.02 + 0.05)
    assert runtime1.watchdog.remaining_seconds() == pytest.approx(30.0)

    # Restart harness with a 3rd run added to plan; cumulative 50s must be loaded from disk (not reset to 0!)
    run3 = replace(expand_runs(config)[2], attempt_budget=4, completion_target=4)
    runs_with_run3 = [*runs, run3]
    interrupt_on_second_run = False

    runtime2 = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=campaigns_root,
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        request_dispatcher=_dispatcher,
        warmup_runner=lambda _r, _p, _t: {
            "warmup_completed": 200,
            "converged": True,
            "windows": default_converged_warmup_windows(),
        },
        drain_probe=lambda _r, _t: {"active_after_drain": 0, "waiting_after_drain": 0, "drained": True},
        clock=clock,
    )
    assert runtime2.watchdog.cumulative_elapsed_seconds == pytest.approx(50.0)
    assert runtime2.watchdog.remaining_seconds() == pytest.approx(30.0)

    runner2 = CampaignRunner(
        campaign_id=campaign_id,
        root_dir=campaigns_root,
        runs=runs_with_run3,
        backend=runtime2,
        hardware_fingerprint={
            "gpu_uuid": "GPU-1",
            "image_digest": "sha256:" + "a" * 64,
            "source_sha256": "b" * 64,
        },
        authorized_ceiling=auth,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
        clock=clock,
    )
    # Run 3 needs 4 * 12.5s = 50s, but only 30s ($0.03) remains before hitting $0.10 max_usd!
    state2 = runner2.resume_collection()
    assert state2 is CampaignState.PARTIAL
    assert runner2.get_run_status(run3.run_id) is RunStatus.PARTIAL
    assert runtime2.watchdog.remaining_seconds() == pytest.approx(0.0)

    # Third restart when budget is already 0: must reject before any dispatch!
    before_count = len(dispatched_runs)
    run4 = replace(expand_runs(config)[3], attempt_budget=4, completion_target=4)
    runtime3 = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=campaigns_root,
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        request_dispatcher=_dispatcher,
        warmup_runner=lambda _r, _p, _t: {
            "warmup_completed": 200,
            "converged": True,
            "windows": default_converged_warmup_windows(),
        },
        drain_probe=lambda _r, _t: {"active_after_drain": 0, "waiting_after_drain": 0, "drained": True},
        clock=clock,
    )
    runner3 = CampaignRunner(
        campaign_id=campaign_id,
        root_dir=campaigns_root,
        runs=[*runs_with_run3, run4],
        backend=runtime3,
        hardware_fingerprint={
            "gpu_uuid": "GPU-1",
            "image_digest": "sha256:" + "a" * 64,
            "source_sha256": "b" * 64,
        },
        authorized_ceiling=auth,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
        clock=clock,
    )
    with pytest.raises(BudgetExceededError, match="budget|USD|ceiling"):
        runner3.resume_collection()
    assert len(dispatched_runs) == before_count

    # Fourth check: final billing quantum boundary (billing_quantum_seconds = 60.0s, max_affordable_seconds = 60.0s)
    quantum_clock = FakeMonotonicClock(9000.0)
    quantum_wd = BudgetWatchdog(
        campaign_id=campaign_id,
        campaign_dir=tmp_path / "quantum-check",
        authorization_sha256="b" * 64,
        max_seconds=300.0,
        max_usd=0.06,
        hourly_rate_usd=3.60,
        billing_quantum_seconds=60.0,
        storage_reserve_usd=0.0,
        clock=quantum_clock,
    )
    assert quantum_wd.max_affordable_seconds() == pytest.approx(60.0)
    # Advance 10s into the 60s quantum: billed_seconds rounds up to 60s ($0.06 == max_usd),
    # but 50s of already-billed time remain inside this quantum!
    quantum_clock.advance(10.0)
    snap_q = quantum_wd.check_and_advance("dispatch")
    assert snap_q["billed_seconds"] == pytest.approx(60.0)
    assert snap_q["cumulative_estimated_usd"] == pytest.approx(0.06)
    assert quantum_wd.effective_timeout("request") == pytest.approx(50.0)
    # Advancing the remaining 50s reaches max_affordable_seconds (60.0s) -> must raise BudgetExceededError
    quantum_clock.advance(50.0)
    with pytest.raises(BudgetExceededError, match="max_usd"):
        quantum_wd.check_and_advance("await")

    # Fifth check: corrupted, rolled-back, or deleted budget-usage.json when ledger has history must fail closed
    usage_file = campaigns_root / campaign_id / "manifest" / "budget-usage.json"
    saved_usage_bytes = usage_file.read_bytes()

    # 5a. Rolled-back budget-usage.json (smaller cumulative_elapsed_seconds than campaign-ledger.json)
    rolled_back = json.loads(saved_usage_bytes.decode("utf-8"))
    rolled_back["cumulative_elapsed_seconds"] = 5.0
    usage_file.write_text(json.dumps(rolled_back), encoding="utf-8")
    with pytest.raises(ValueError, match="smaller than campaign-ledger.json"):
        NvidiaRuntime(
            campaign_id=campaign_id,
            root_dir=campaigns_root,
            release_manifest=release_path,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            authorization=auth,
            request_dispatcher=_dispatcher,
            clock=clock,
        )

    # 5b. Corrupted JSON in budget-usage.json
    usage_file.write_text("{corrupted-json", encoding="utf-8")
    with pytest.raises(ValueError, match="corrupted budget-usage.json"):
        NvidiaRuntime(
            campaign_id=campaign_id,
            root_dir=campaigns_root,
            release_manifest=release_path,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            authorization=auth,
            request_dispatcher=_dispatcher,
            clock=clock,
        )

    # 5c. Deleted budget-usage.json when campaign-ledger.json records prior usage
    usage_file.unlink()
    with pytest.raises(ValueError, match="missing budget-usage.json"):
        NvidiaRuntime(
            campaign_id=campaign_id,
            root_dir=campaigns_root,
            release_manifest=release_path,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            authorization=auth,
            request_dispatcher=_dispatcher,
            clock=clock,
        )
    usage_file.write_bytes(saved_usage_bytes)


def test_stop_owned_terminates_real_cpu_child_process_and_escalates_term_to_kill(
    tmp_path: Path,
) -> None:
    campaign_id = "p1-nv-t2-stop-owned"
    campaigns_root = tmp_path / "campaigns"
    release_path = _make_valid_release_file(tmp_path)
    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        campaign_id
    )
    runtime = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=campaigns_root,
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization={
            "manifest_sha256": main_manifest["manifest_sha256"],
            "run_scope": campaign_id,
            "max_seconds": 3600.0,
            "max_usd": 50.0,
        },
        term_timeout_s=0.5,
        kill_timeout_s=1.0,
    )

    # 1. Spawn a real CPU child process that responds normally to SIGTERM
    ready_file_1 = tmp_path / "child1.ready"
    handle1 = runtime.spawn_owned_process(
        [
            sys.executable,
            "-c",
            f"import pathlib, time; pathlib.Path({str(ready_file_1)!r}).write_text('ok'); time.sleep(60)",
        ],
        role="cpu_worker_term",
        cwd=tmp_path,
    )
    assert handle1.pid > 0
    assert (campaigns_root / campaign_id / "manifest" / "launcher.lock.json").is_file()

    # Stop via CLI paper1ctl stop-owned
    rc = campaign_main(["stop-owned", "--campaign", campaign_id, "--root", str(campaigns_root)])
    assert rc == 0
    assert not (campaigns_root / campaign_id / "manifest" / "launcher.lock.json").exists()
    report_path = campaigns_root / campaign_id / "stop-owned-report.json"
    assert report_path.is_file()
    report1 = json.loads(report_path.read_text(encoding="utf-8"))
    assert report1["stopped_owned_pid"] == handle1.pid
    assert handle1.pid in report1["stopped_owned_pids"]
    assert report1["lock_released"] is True
    assert report1["provider_terminated"] is False

    # 2. Spawn a stubborn CPU child process that traps SIGTERM and requires SIGKILL escalation
    ready_file_2 = tmp_path / "child2.ready"
    handle2 = runtime.spawn_owned_process(
        [
            sys.executable,
            "-c",
            (
                "import pathlib, signal, time; "
                "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                f"pathlib.Path({str(ready_file_2)!r}).write_text('ready'); "
                "time.sleep(60)"
            ),
        ],
        role="cpu_worker_stubborn",
        cwd=tmp_path,
    )
    # Wait up to 2s for child2 to install SIG_IGN handler
    import time

    deadline = time.monotonic() + 2.0
    while not ready_file_2.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert ready_file_2.is_file()

    report2 = runtime.stop_owned()
    assert report2["stopped_owned_pid"] == handle2.pid
    assert report2["terminated_via"] == "SIGKILL"
    assert report2["lock_released"] is True
    assert not (campaigns_root / campaign_id / "manifest" / "launcher.lock.json").exists()

    # 3. Spawn a leader process that spawns a grandchild in the same process group (pgid == leader.pid):
    # Leader exits on SIGTERM, while grandchild ignores SIGTERM; stop_owned must detect the surviving
    # grandchild in the process group and escalate to SIGKILL so the grandchild is also killed!
    grandchild_pid_file = tmp_path / "grandchild.pid"
    handle3 = runtime.spawn_owned_process(
        [
            sys.executable,
            "-c",
            (
                "import pathlib, subprocess, sys, time; "
                "gc = subprocess.Popen([sys.executable, '-c', "
                "\"import pathlib, os, signal, time; "
                "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                f"pathlib.Path({str(grandchild_pid_file)!r}).write_text(str(os.getpid())); "
                "time.sleep(60)\"]); "
                "time.sleep(60)"
            ),
        ],
        role="cpu_leader_with_grandchild",
        cwd=tmp_path,
    )
    deadline_gc = time.monotonic() + 3.0
    while not grandchild_pid_file.exists() and time.monotonic() < deadline_gc:
        time.sleep(0.02)
    assert grandchild_pid_file.is_file()
    gc_pid = int(grandchild_pid_file.read_text(encoding="utf-8").strip())

    report3 = runtime.stop_owned()
    assert report3["stopped_owned_pid"] == handle3.pid
    assert report3["terminated_via"] == "SIGKILL"
    from paper1.nvidia_runtime import is_process_alive

    assert not is_process_alive(gc_pid)


def test_stop_owned_refuses_foreign_process_pid_reuse_and_failed_kill_keeps_lock(
    tmp_path: Path,
) -> None:
    campaign_id = "p1-nv-t2-ownership-guard"
    campaigns_root = tmp_path / "campaigns"
    campaign_dir = campaigns_root / campaign_id
    manifest_dir = campaign_dir / "manifest"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    lock_path = manifest_dir / "launcher.lock.json"

    # Start an independent foreign process outside NvidiaRuntime ownership
    foreign_proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        cwd=tmp_path,
        start_new_session=True,
    )
    try:
        foreign_pid = foreign_proc.pid
        foreign_pgid = get_process_pgid(foreign_pid)
        actual_start_id = get_process_start_identity(foreign_pid)
        assert foreign_pgid is not None
        assert actual_start_id is not None

        # Case 1: Lock file belongs to a different campaign_id -> must refuse to signal foreign_proc
        lock_path.write_text(
            json.dumps(
                {
                    "schema_version": "paper1-nvidia-launcher-lock-v2",
                    "campaign_id": "foreign-campaign-id",
                    "pid": foreign_pid,
                    "pgid": foreign_pgid,
                    "start_identity": actual_start_id,
                    "ownership_token": "tok-foreign-123",
                    "owned_processes": [],
                }
            ),
            encoding="utf-8",
        )
        with pytest.raises(OwnershipError, match="campaign_id|ownership"):
            stop_owned_campaign(campaign_dir, campaign_id=campaign_id)
        assert foreign_proc.poll() is None
        assert lock_path.is_file()

        # Case 2: Simulated PID reuse (matching campaign_id and PID, but kernel start_identity differs)
        lock_path.write_text(
            json.dumps(
                {
                    "schema_version": "paper1-nvidia-launcher-lock-v2",
                    "campaign_id": campaign_id,
                    "pid": foreign_pid,
                    "pgid": foreign_pgid,
                    "start_identity": "Mon Jan  1 00:00:00 1999",
                    "ownership_token": "tok-valid-123",
                    "owned_processes": [
                        {
                            "pid": foreign_pid,
                            "pgid": foreign_pgid,
                            "campaign_id": campaign_id,
                            "role": "reused_pid",
                            "start_identity": "Mon Jan  1 00:00:00 1999",
                            "ownership_token": "tok-valid-123",
                            "argv": ["python"],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        with pytest.raises(OwnershipError, match="start_identity|PID reuse|ownership"):
            stop_owned_campaign(campaign_dir, campaign_id=campaign_id)
        assert campaign_main(["stop-owned", "--campaign", campaign_id, "--root", str(campaigns_root)]) == 2
        assert foreign_proc.poll() is None
        assert lock_path.is_file()

        # Case 3: Simulated ProcessStopError when owned process fails to die after SIGTERM and SIGKILL
        lock_path.write_text(
            json.dumps(
                {
                    "schema_version": "paper1-nvidia-launcher-lock-v2",
                    "campaign_id": campaign_id,
                    "pid": os.getpid(),
                    "pgid": os.getpgid(os.getpid()),
                    "start_identity": get_process_start_identity(os.getpid()) or "self",
                    "ownership_token": "tok-valid-123",
                    "owned_processes": [
                        {
                            "pid": foreign_pid,
                            "pgid": foreign_pgid,
                            "campaign_id": campaign_id,
                            "role": "unkillable_sim",
                            "start_identity": actual_start_id,
                            "ownership_token": "tok-valid-123",
                            "argv": ["python"],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        signals_attempted: list[tuple[int, int]] = []

        def _noop_signal(target_id: int, sig: int, *, use_pgid: bool = False) -> None:
            _ = use_pgid
            signals_attempted.append((target_id, int(sig)))

        with pytest.raises(ProcessStopError, match="did not terminate|failed to stop"):
            stop_owned_campaign(
                campaign_dir,
                campaign_id=campaign_id,
                term_timeout_s=0.05,
                kill_timeout_s=0.05,
                signal_sender=_noop_signal,
            )
        # Lock must STILL be held when termination could not be confirmed!
        assert lock_path.is_file()
        assert foreign_proc.poll() is None
        assert len(signals_attempted) == 2
    finally:
        foreign_proc.kill()
        foreign_proc.wait(timeout=5.0)


def test_ctrl_c_and_client_disconnect_preserve_failure_artifacts_and_partial_ledger(
    tmp_path: Path,
) -> None:
    from dataclasses import replace

    campaign_id = "p1-nv-t2-interrupt-artifacts"
    campaigns_root = tmp_path / "campaigns"
    release_path = _make_valid_release_file(tmp_path)
    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        campaign_id
    )
    clock = FakeMonotonicClock(2000.0)
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    runs = [
        replace(r, attempt_budget=5, completion_target=5)
        for r in expand_runs(config)[:2]
    ]

    def _dispatcher(run: Any, req_idx: int, _timeout_s: float) -> dict[str, object]:
        clock.advance(1.0)
        if run.run_id == runs[0].run_id and req_idx == 2:
            raise ConnectionError("simulated SSH/client stream disconnect")
        if run.run_id == runs[1].run_id and req_idx == 1:
            raise KeyboardInterrupt("simulated operator Ctrl-C")
        return {"status": "ok", "completed": True}

    auth = {
        "manifest_sha256": main_manifest["manifest_sha256"],
        "run_scope": campaign_id,
        "max_seconds": 3600.0,
        "max_usd": 50.0,
    }
    runtime = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=campaigns_root,
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        request_dispatcher=_dispatcher,
        warmup_runner=lambda _r, _p, _t: {
            "warmup_completed": 200,
            "converged": True,
            "windows": default_converged_warmup_windows(),
        },
        drain_probe=lambda _r, _t: {"active_after_drain": 0, "waiting_after_drain": 0, "drained": True},
        clock=clock,
    )
    runner = CampaignRunner(
        campaign_id=campaign_id,
        root_dir=campaigns_root,
        runs=runs,
        backend=runtime,
        hardware_fingerprint={
            "gpu_uuid": "GPU-1",
            "image_digest": "sha256:" + "a" * 64,
            "source_sha256": "b" * 64,
        },
        authorized_ceiling=auth,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
        clock=clock,
    )

    state = runner.resume_collection()
    assert state is CampaignState.PARTIAL
    assert runner.get_run_status(runs[0].run_id) is RunStatus.PARTIAL
    assert runner.get_run_status(runs[1].run_id) is RunStatus.PARTIAL

    # Both runs must have failure/partial artifacts preserved on disk
    for r in runs:
        prefix = "sealed-final" if r.split == "FINAL" else "raw"
        run_dir = campaigns_root / campaign_id / prefix / r.run_id
        assert (run_dir / "failure-artifact.json").is_file() or (run_dir / "partial-observations.json").is_file()


def test_p1_watchdog_preempts_blocking_callbacks_across_all_phases(tmp_path: Path) -> None:
    import time
    from dataclasses import replace

    campaign_id = "p1-nv-t2-preempt-hang"
    campaigns_root = tmp_path / "campaigns"
    release_path = _make_valid_release_file(tmp_path)
    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        campaign_id
    )
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    short_run = replace(expand_runs(config)[0], attempt_budget=2, completion_target=2)
    late_side_effects: list[str] = []

    def _blocking_startup(_m: str, _s: int, _t: float) -> None:
        time.sleep(0.35)
        late_side_effects.append("startup_after_timeout")

    def _blocking_warmup(_rid: str, _wp: Any, _t: float) -> dict[str, Any]:
        time.sleep(0.35)
        late_side_effects.append("warmup_after_timeout")
        return {"warmup_completed": 1}

    def _blocking_drain(_rid: str, _t: float) -> dict[str, Any]:
        time.sleep(0.35)
        late_side_effects.append("drain_after_timeout")
        return {"drained": True}

    def _blocking_request(_r: Any, _idx: int, _t: float) -> dict[str, Any]:
        time.sleep(0.35)
        late_side_effects.append("request_after_timeout")
        return {"status": "ok", "completed": True}

    # 1. Preempt hanging startup callback (0.10s budget vs 0.35s sleep)
    rt_startup = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=campaigns_root / "startup",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization={
            "manifest_sha256": main_manifest["manifest_sha256"],
            "run_scope": campaign_id,
            "max_seconds": 0.10,
            "max_usd": 50.0,
        },
        server_starter=_blocking_startup,
    )
    t0 = time.monotonic()
    with pytest.raises(BudgetExceededError, match="preempted|exceeded"):
        rt_startup.restart_server("main7b", 101)
    elapsed_startup = time.monotonic() - t0
    assert elapsed_startup < 0.24, f"startup callback was not preempted in time: {elapsed_startup:.3f}s"
    assert late_side_effects == []

    # 2. Preempt hanging warmup and drain callbacks
    rt_warmup = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=campaigns_root / "warmup",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization={
            "manifest_sha256": main_manifest["manifest_sha256"],
            "run_scope": campaign_id,
            "max_seconds": 0.10,
            "max_usd": 50.0,
        },
        warmup_runner=_blocking_warmup,
    )
    t0 = time.monotonic()
    with pytest.raises(BudgetExceededError, match="preempted|exceeded"):
        rt_warmup.run_warmup(short_run.run_id, {"warmup_mode": "sequential"})
    assert (time.monotonic() - t0) < 0.24
    assert late_side_effects == []

    rt_drain = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=campaigns_root / "drain",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization={
            "manifest_sha256": main_manifest["manifest_sha256"],
            "run_scope": campaign_id,
            "max_seconds": 0.10,
            "max_usd": 50.0,
        },
        drain_probe=_blocking_drain,
    )
    t0 = time.monotonic()
    with pytest.raises(BudgetExceededError, match="preempted|exceeded"):
        rt_drain.drain_queue(short_run.run_id)
    assert (time.monotonic() - t0) < 0.24
    assert late_side_effects == []

    # 3. Preempt hanging request_dispatcher inside execute_run and return PARTIAL immediately
    rt_req = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=campaigns_root / "request",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization={
            "manifest_sha256": main_manifest["manifest_sha256"],
            "run_scope": campaign_id,
            "max_seconds": 0.10,
            "max_usd": 50.0,
        },
        request_dispatcher=_blocking_request,
    )
    t0 = time.monotonic()
    outcome = rt_req.execute_run(short_run, "sequential_s0")
    elapsed_req = time.monotonic() - t0
    assert elapsed_req < 0.24, f"request callback was not preempted in time: {elapsed_req:.3f}s"
    assert outcome["status"] == "PARTIAL"
    assert outcome["reason"] == "BUDGET_CEILING_EXCEEDED"
    assert outcome["completed_count"] == 0
    assert outcome["attempted_count"] == 1
    assert outcome["unsent_count"] == 1
    assert late_side_effects == []
    # Wait past the full 0.35s sleep window and verify zero post-timeout side effects occurred
    time.sleep(0.32)
    assert late_side_effects == []


def test_p1_watchdog_recovers_uncheckpointed_elapsed_time_after_crash_restart(
    tmp_path: Path,
) -> None:
    campaign_id = "p1-nv-t2-uncheckpointed-crash"
    campaign_dir = tmp_path / "campaigns" / campaign_id
    clock = FakeMonotonicClock(1000.0)

    # Budget: 100s; Checkpoint at 10s elapsed
    wd1 = BudgetWatchdog(
        campaign_id=campaign_id,
        campaign_dir=campaign_dir,
        authorization_sha256="c" * 64,
        max_seconds=100.0,
        max_usd=50.0,
        clock=clock,
    )
    clock.advance(10.0)
    wd1.check_and_advance("startup")
    assert wd1.cumulative_elapsed_seconds == pytest.approx(10.0)
    assert wd1.remaining_seconds() == pytest.approx(90.0)

    # Crash/hang: 120s elapses on monotonic clock WITHOUT any checkpoint write
    clock.advance(120.0)

    # Restart watchdog: must account for the 120s uncheckpointed gap (10 + 120 = 130s elapsed, 0s remaining)
    wd2 = BudgetWatchdog(
        campaign_id=campaign_id,
        campaign_dir=campaign_dir,
        authorization_sha256="c" * 64,
        max_seconds=100.0,
        max_usd=50.0,
        clock=clock,
    )
    assert wd2.cumulative_elapsed_seconds == pytest.approx(130.0)
    assert wd2.remaining_seconds() == pytest.approx(0.0)
    with pytest.raises(BudgetExceededError, match="max_seconds|budget"):
        wd2.check_and_advance("stage_boundary")

    # Reboot / changed clock_session_id must fail closed so uncheckpointed time is never treated as free
    reboot_clock = FakeMonotonicClock(5.0)
    reboot_clock.session_id = "rebooted_session_2"  # type: ignore[attr-defined]
    with pytest.raises(ValueError, match="clock session changed|failing closed"):
        BudgetWatchdog(
            campaign_id=campaign_id,
            campaign_dir=campaign_dir,
            authorization_sha256="c" * 64,
            max_seconds=100.0,
            max_usd=50.0,
            clock=reboot_clock,
        )


def test_p1_atomic_single_instance_lock_contention_and_interleaved_stale_recovery(
    tmp_path: Path,
) -> None:
    import threading

    from paper1.nvidia_campaign import CompetingLauncherError
    from paper1.nvidia_runtime import LAUNCHER_LOCK_SCHEMA_V2, acquire_launcher_lock_atomic

    campaign_id = "p1-nv-t2-atomic-lock"
    lock_path = tmp_path / "campaigns" / campaign_id / "manifest" / "launcher.lock.json"
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Interleaved stale-lock recovery:
    # Launcher A sees stale lock (pid=999991) and enters alive_check(999991).
    # While A is inside alive_check, Launcher B acquires the lock.
    # Result: B must succeed, A must raise CompetingLauncherError, and B's lock must remain intact!
    lock_path.write_text(
        json.dumps(
            {
                "schema_version": LAUNCHER_LOCK_SCHEMA_V2,
                "campaign_id": campaign_id,
                "pid": 999991,
                "pgid": 999991,
                "start_identity": "stale-start-id",
                "ownership_token": "tok-stale-0000",
                "owned_processes": [],
            }
        ),
        encoding="utf-8",
    )
    b_results: list[dict[str, Any]] = []

    def _interleaved_alive_check(pid: int) -> bool:
        if pid == 999991 and not b_results:
            res_b = acquire_launcher_lock_atomic(
                lock_path,
                campaign_id=campaign_id,
                effective_pid=os.getpid(),
                ownership_token="tok-launcher-B-winner",
                alive_check=lambda _p: False,
            )
            b_results.append(res_b)
        return False

    with pytest.raises(CompetingLauncherError):
        acquire_launcher_lock_atomic(
            lock_path,
            campaign_id=campaign_id,
            effective_pid=999992,
            ownership_token="tok-launcher-A-loser",
            alive_check=_interleaved_alive_check,
        )
    assert len(b_results) == 1
    persisted_lock = json.loads(lock_path.read_text(encoding="utf-8"))
    assert persisted_lock["ownership_token"] == "tok-launcher-B-winner"
    assert persisted_lock["pid"] == os.getpid()

    # 2. Multi-threaded race when no lock file exists yet:
    lock_path.unlink()
    barrier = threading.Barrier(2)
    successes: list[str] = []
    failures: list[Exception] = []

    def _contend(tok: str, fake_pid: int) -> None:
        barrier.wait(timeout=5.0)
        try:
            acquire_launcher_lock_atomic(
                lock_path,
                campaign_id=campaign_id,
                effective_pid=fake_pid,
                ownership_token=tok,
                alive_check=lambda _p: True,
                allow_same_pid_reentrant=False,
            )
            successes.append(tok)
        except CompetingLauncherError as exc:
            failures.append(exc)

    t1 = threading.Thread(target=_contend, args=("tok-thread-1", os.getpid()))
    t2 = threading.Thread(target=_contend, args=("tok-thread-2", os.getpid()))
    t1.start()
    t2.start()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)

    assert len(successes) == 1
    assert len(failures) == 1
    winner_lock = json.loads(lock_path.read_text(encoding="utf-8"))
    assert winner_lock["ownership_token"] == successes[0]


def test_p1_dead_leader_requires_verified_group_member_ownership_and_preserves_grandchild_kill(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time

    import paper1.nvidia_runtime as nr
    from paper1.nvidia_runtime import LAUNCHER_LOCK_SCHEMA_V2, is_process_alive

    campaign_id = "p1-nv-t2-dead-leader-group"
    campaign_dir = tmp_path / "campaigns" / campaign_id
    manifest_dir = campaign_dir / "manifest"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    lock_path = manifest_dir / "launcher.lock.json"

    # Case 1: Leader PID (999991) is dead and recorded_pgid == recorded_pid,
    # but group alive is mocked True with no verifiable owned group members -> must raise OwnershipError with 0 signals!
    lock_path.write_text(
        json.dumps(
            {
                "schema_version": LAUNCHER_LOCK_SCHEMA_V2,
                "campaign_id": campaign_id,
                "pid": 999991,
                "pgid": 999991,
                "start_identity": "dead-leader-start",
                "ownership_token": "tok-dead-leader-1234",
                "owned_processes": [],
            }
        ),
        encoding="utf-8",
    )
    sent_signals: list[tuple[int, int, bool]] = []
    with monkeypatch.context() as mp:
        mp.setattr(nr, "is_process_group_alive", lambda _pid, _pgid: True)
        with pytest.raises(OwnershipError, match="no verifiable live members|lacks verified campaign ownership"):
            stop_owned_campaign(
                campaign_dir,
                campaign_id=campaign_id,
                signal_sender=lambda t, s, use_pgid=False: sent_signals.append((t, s, use_pgid)),
            )
    assert len(sent_signals) == 0
    assert lock_path.is_file()

    # Case 2: Leader process is dead, and a foreign process is in the group without campaign ownership token -> reject!
    foreign_proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        cwd=tmp_path,
        start_new_session=True,
    )
    try:
        f_pid = foreign_proc.pid
        f_pgid = get_process_pgid(f_pid)
        assert f_pgid == f_pid
        lock_path.write_text(
            json.dumps(
                {
                    "schema_version": LAUNCHER_LOCK_SCHEMA_V2,
                    "campaign_id": campaign_id,
                    "pid": 999992,
                    "pgid": 999992,
                    "start_identity": "stale-leader-start",
                    "ownership_token": "tok-dead-leader-1234",
                    "owned_processes": [],
                }
            ),
            encoding="utf-8",
        )
        with monkeypatch.context() as mp:
            # Simulate dead leader pid=999992 while group 999992 has live foreign member f_pid (without token)
            mp.setattr(nr, "is_process_group_alive", lambda _pid, _pgid: True)
            mp.setattr(nr, "get_process_group_members", lambda _pg: [f_pid])
            with pytest.raises(OwnershipError, match="lacks verified campaign ownership"):
                stop_owned_campaign(
                    campaign_dir,
                    campaign_id=campaign_id,
                    signal_sender=lambda t, s, use_pgid=False: sent_signals.append((t, s, use_pgid)),
                )
        assert len(sent_signals) == 0
        assert foreign_proc.poll() is None
    finally:
        foreign_proc.kill()
        foreign_proc.wait(timeout=5.0)

    # Case 3: Real owned leader spawns grandchild in same group and leader EXITS before stop_owned_campaign runs.
    # Surviving grandchild has PAPER1_CAMPAIGN_ID & PAPER1_OWNERSHIP_TOKEN in kernel environ -> verified & stopped!
    lock_path.unlink()
    release_path = _make_valid_release_file(tmp_path)
    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        campaign_id
    )
    runtime = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=tmp_path / "campaigns",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization={
            "manifest_sha256": main_manifest["manifest_sha256"],
            "run_scope": campaign_id,
            "max_seconds": 3600.0,
            "max_usd": 50.0,
        },
        term_timeout_s=0.3,
        kill_timeout_s=1.0,
    )
    gc_pid_file = tmp_path / "orphan_gc.pid"
    handle = runtime.spawn_owned_process(
        [
            sys.executable,
            "-c",
            (
                "import pathlib, subprocess, sys, time; "
                "subprocess.Popen([sys.executable, '-c', "
                f"\"import os, pathlib, time; pathlib.Path({str(gc_pid_file)!r}).write_text(str(os.getpid())); time.sleep(60)\"]); "
                "time.sleep(0.2)"
            ),
        ],
        role="short_lived_leader",
        cwd=tmp_path,
    )
    deadline = time.monotonic() + 3.0
    while (not gc_pid_file.exists() or is_process_alive(handle.pid)) and time.monotonic() < deadline:
        time.sleep(0.03)
    assert gc_pid_file.is_file()
    assert not is_process_alive(handle.pid)
    orphan_gc_pid = int(gc_pid_file.read_text(encoding="utf-8").strip())
    assert is_process_alive(orphan_gc_pid)

    rep = runtime.stop_owned()
    assert rep["stopped_owned_pid"] == handle.pid
    assert not is_process_alive(orphan_gc_pid)
    assert not runtime.lock_path.exists()


def test_p1_stop_owned_blocks_concurrent_spawn_and_catches_late_registered_child(
    tmp_path: Path,
) -> None:
    import paper1.nvidia_runtime as nr
    from paper1.nvidia_runtime import is_process_alive

    campaign_id = "p1-nv-t2-stop-spawn-race"
    campaigns_root = tmp_path / "campaigns"
    release_path = _make_valid_release_file(tmp_path)
    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        campaign_id
    )
    runtime = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=campaigns_root,
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization={
            "manifest_sha256": main_manifest["manifest_sha256"],
            "run_scope": campaign_id,
            "max_seconds": 3600.0,
            "max_usd": 50.0,
        },
        term_timeout_s=0.2,
        kill_timeout_s=0.5,
    )

    # 1. While stop-in-progress fence exists, spawn_owned_process must refuse to spawn and raise ProcessStopError
    fence_path = runtime.campaign_dir / "manifest" / "stop-in-progress.json"
    fence_path.parent.mkdir(parents=True, exist_ok=True)
    fence_path.write_text(json.dumps({"status": "STOPPING"}), encoding="utf-8")
    with pytest.raises(ProcessStopError, match="stop-owned is currently in progress|stopping"):
        runtime.spawn_owned_process([sys.executable, "-c", "import time; time.sleep(10)"])
    fence_path.unlink()

    # 2. If a late child is injected into launcher.lock.json during stop_owned_campaign and signal_sender
    # fails to kill that late child, stop_owned_campaign must NOT release lock or write STOPPED!
    h1 = runtime.spawn_owned_process([sys.executable, "-c", "import time; time.sleep(60)"], role="child1")
    late_proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        cwd=tmp_path,
        start_new_session=True,
        env={
            **os.environ,
            "PAPER1_CAMPAIGN_ID": campaign_id,
            "PAPER1_OWNERSHIP_TOKEN": h1.ownership_token,
        },
    )
    try:
        late_pid = late_proc.pid
        late_pgid = get_process_pgid(late_pid) or late_pid
        late_start = get_process_start_identity(late_pid)
        assert late_start is not None
        injected = False

        def _inject_and_ignore_late(target_id: int, sig: int, *, use_pgid: bool = False) -> None:
            nonlocal injected
            if target_id == h1.pid or target_id == h1.pgid:
                nr._default_signal_sender(target_id, sig, use_pgid=use_pgid)
            if not injected:
                injected = True
                lp = json.loads(runtime.lock_path.read_text(encoding="utf-8"))
                lp["owned_processes"].append(
                    {
                        "pid": late_pid,
                        "pgid": late_pgid,
                        "campaign_id": campaign_id,
                        "role": "late_child",
                        "start_identity": late_start,
                        "ownership_token": h1.ownership_token,
                    }
                )
                runtime.lock_path.write_text(json.dumps(lp), encoding="utf-8")
            # Intentionally do NOT signal late_pid so it stays alive during this first call

        with pytest.raises(ProcessStopError, match="did not terminate|still alive"):
            stop_owned_campaign(
                runtime.campaign_dir,
                campaign_id=campaign_id,
                term_timeout_s=0.05,
                kill_timeout_s=0.05,
                signal_sender=_inject_and_ignore_late,
            )
        # Lock must still exist and owned-processes.json must NOT be STOPPED while late_proc is alive!
        assert runtime.lock_path.is_file()
        reg_now = json.loads(runtime.owned_processes_path.read_text(encoding="utf-8"))
        assert reg_now["status"] != "STOPPED"
        assert is_process_alive(late_pid)

        # Now run stop_owned_campaign with real signal sender: late_proc is discovered, verified, and killed!
        rep_final = stop_owned_campaign(
            runtime.campaign_dir,
            campaign_id=campaign_id,
            term_timeout_s=0.2,
            kill_timeout_s=0.5,
        )
        assert not is_process_alive(late_pid)
        assert late_pid in rep_final["stopped_owned_pids"]
        assert not runtime.lock_path.exists()
        reg_final = json.loads(runtime.owned_processes_path.read_text(encoding="utf-8"))
        assert reg_final["status"] == "STOPPED"
    finally:
        if late_proc.poll() is None:
            late_proc.kill()
            late_proc.wait(timeout=5.0)


def test_p1_watchdog_timeout_cancels_work_with_zero_post_timeout_side_effects(
    tmp_path: Path,
) -> None:
    import time

    from paper1.nvidia_runtime import get_current_cancellation_token, is_process_alive

    # 1. Exact reproduction of reviewer scenario: 0.05s budget, callback sleeps 0.10s then mutates state.
    # Must raise BudgetExceededError around ~0.05s, have zero side effect at timeout, AND zero side effect after 0.16s!
    wd = BudgetWatchdog(
        campaign_id="p1-nv-t2-cancel-plain",
        campaign_dir=tmp_path / "campaigns" / "p1-nv-t2-cancel-plain",
        authorization_sha256="a" * 64,
        max_seconds=0.05,
        max_usd=50.0,
    )
    effects: list[str] = []

    def _sleep_then_mutate(_timeout_s: float) -> str:
        time.sleep(0.10)
        effects.append("mutated_after_timeout")
        return "done"

    t0 = time.monotonic()
    with pytest.raises(BudgetExceededError, match="preempted|exceeded"):
        wd.run_with_timeout("request", _sleep_then_mutate, check_phase="dispatch")
    elapsed = time.monotonic() - t0
    assert elapsed < 0.12
    assert effects == [], "side effect occurred at timeout"
    time.sleep(0.12)
    assert effects == [], "side effect occurred after timeout (worker was not cancelled)"
    # Best-effort PyThreadState_SetAsyncExc without cooperative token/cancel_fn/owned process stop
    # is NOT treated as a verified confirmed stop.
    assert wd.stop_confirmed is False
    assert wd.unsafe_unconfirmed_stop is True

    # 2. Cooperative transport / cancellation token callback: cancelled immediately at 0.05s with confirmed stop.
    wd_coop = BudgetWatchdog(
        campaign_id="p1-nv-t2-cancel-coop",
        campaign_dir=tmp_path / "campaigns" / "p1-nv-t2-cancel-coop",
        authorization_sha256="b" * 64,
        max_seconds=0.05,
        max_usd=50.0,
    )
    coop_effects: list[str] = []
    transport_closed: list[bool] = []

    def _coop_worker(_timeout_s: float) -> str:
        tok = get_current_cancellation_token()
        assert tok is not None
        tok.register_cancel_callback(lambda: transport_closed.append(True))
        if tok.wait_cancelled(0.30):
            return "cancelled"
        coop_effects.append("late_write")
        return "completed"

    t0 = time.monotonic()
    with pytest.raises(BudgetExceededError, match="preempted|exceeded"):
        wd_coop.run_with_timeout("request", _coop_worker, check_phase="dispatch")
    assert (time.monotonic() - t0) < 0.12
    assert transport_closed == [True]
    assert coop_effects == []
    time.sleep(0.10)
    assert coop_effects == []
    assert wd_coop.stop_confirmed is True
    assert wd_coop.unsafe_unconfirmed_stop is False

    # 3. Owned subprocess worker killed via stop_owned_on_timeout before it can write post-timeout side effect.
    campaign_id = "p1-nv-t2-cancel-owned-proc"
    release_path = _make_valid_release_file(tmp_path)
    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        campaign_id
    )
    marker_file = tmp_path / "late_proc_side_effect.txt"
    runtime = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=tmp_path / "campaigns",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization={
            "manifest_sha256": main_manifest["manifest_sha256"],
            "run_scope": campaign_id,
            "max_seconds": 0.15,
            "max_usd": 50.0,
        },
        term_timeout_s=0.05,
        kill_timeout_s=0.10,
        stop_owned_on_timeout=True,
    )
    proc_pids: list[int] = []

    def _spawn_and_wait_owned(_m: str, _s: int, _t: float) -> None:
        h = runtime.spawn_owned_process(
            [
                sys.executable,
                "-c",
                (
                    f"import pathlib, time; time.sleep(0.45); "
                    f"pathlib.Path({str(marker_file)!r}).write_text('late_side_effect')"
                ),
            ],
            role="owned_worker_on_timeout",
            cwd=tmp_path,
        )
        proc_pids.append(h.pid)
        while is_process_alive(h.pid):
            time.sleep(0.01)

    runtime._server_starter = _spawn_and_wait_owned
    with pytest.raises(BudgetExceededError, match="preempted|exceeded"):
        runtime.restart_server("main7b", 101)
    assert len(proc_pids) == 1
    assert not is_process_alive(proc_pids[0])
    time.sleep(0.35)
    assert not marker_file.exists(), "owned worker wrote side effect after timeout"
    assert runtime.watchdog.stop_confirmed is True
    assert runtime.watchdog.unsafe_unconfirmed_stop is False


def test_p1_uncooperative_worker_marks_unsafe_state_retains_lock_and_blocks_resume(
    tmp_path: Path,
) -> None:
    import threading
    import time
    from dataclasses import replace

    from paper1.nvidia_runtime import UnconfirmedStopError

    campaign_id = "p1-nv-t2-uncooperative-worker"
    campaigns_root = tmp_path / "campaigns"
    release_path = _make_valid_release_file(tmp_path)
    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        campaign_id
    )
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    runs = [replace(r, attempt_budget=2, completion_target=2) for r in expand_runs(config)[:2]]
    release_uncooperative = threading.Event()
    late_mutations: list[str] = []

    def _uncooperative_dispatcher(_run: Any, _idx: int, _t: float) -> dict[str, Any]:
        # Actively swallow BaseException / async cancellation while release_uncooperative is unset
        deadline = time.monotonic() + 2.0
        while not release_uncooperative.is_set() and time.monotonic() < deadline:
            try:
                time.sleep(0.02)
            except BaseException:  # noqa: BLE001
                late_mutations.append("swallowed_cancel")
        late_mutations.append("uncooperative_finished")
        return {"status": "ok", "completed": True}

    try:
        runtime = NvidiaRuntime(
            campaign_id=campaign_id,
            root_dir=campaigns_root,
            release_manifest=release_path,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            authorization={
                "manifest_sha256": main_manifest["manifest_sha256"],
                "run_scope": campaign_id,
                "max_seconds": 0.06,
                "max_usd": 50.0,
            },
            request_dispatcher=_uncooperative_dispatcher,
            warmup_runner=lambda _r, _p, _t: {
                "warmup_completed": 200,
                "converged": True,
                "windows": default_converged_warmup_windows(),
            },
            drain_probe=lambda _r, _t: {"active_after_drain": 0, "waiting_after_drain": 0, "drained": True},
            cancel_grace_s=0.05,
        )
        runner = CampaignRunner(
            campaign_id=campaign_id,
            runs=runs,
            root_dir=campaigns_root,
            backend=runtime,
            hardware_fingerprint={
                "gpu_uuid": "GPU-1",
                "image_digest": "sha256:" + "a" * 64,
                "source_sha256": "b" * 64,
            },
            authorized_ceiling={
                "manifest_sha256": main_manifest["manifest_sha256"],
                "run_scope": campaign_id,
                "max_seconds": 0.06,
                "max_usd": 50.0,
            },
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
        )
        state = runner.resume_collection()
        assert state is CampaignState.PARTIAL

        # Because the worker swallowed cancellation and remained alive past cancel_grace_s:
        # 1. Watchdog must mark stop_confirmed=False and unsafe_unconfirmed_stop=True
        assert runtime.watchdog.stop_confirmed is False
        assert runtime.watchdog.unsafe_unconfirmed_stop is True

        # 2. launcher.lock.json MUST NOT be released and must record unsafe_unconfirmed_stop=True
        assert runner.lock_path.is_file(), "launcher.lock.json was released despite unconfirmed worker stop"
        lock_data = json.loads(runner.lock_path.read_text(encoding="utf-8"))
        assert lock_data["stop_confirmed"] is False
        assert lock_data["unsafe_unconfirmed_stop"] is True

        # 3. Both budget-usage.json and campaign-ledger.json record the unconfirmed stop state
        budget_data = json.loads((runner.root_dir / "manifest" / "budget-usage.json").read_text(encoding="utf-8"))
        ledger_data = json.loads(runner.ledger_path.read_text(encoding="utf-8"))
        assert budget_data["stop_confirmed"] is False
        assert budget_data["unsafe_unconfirmed_stop"] is True
        assert ledger_data["stop_confirmed"] is False
        assert ledger_data["unsafe_unconfirmed_stop"] is True

        # 4. Calling resume_collection() or acquire_lock() while stop is unconfirmed MUST fail closed!
        with pytest.raises(UnconfirmedStopError, match="unconfirmed|quarantined"):
            runner.resume_collection()
        with pytest.raises(UnconfirmedStopError, match="unconfirmed|quarantined"):
            runner.acquire_lock()
    finally:
        release_uncooperative.set()
        time.sleep(0.05)


def test_p1_in_flight_server_request_on_client_timeout_requires_engine_stop_confirmation(
    tmp_path: Path,
) -> None:
    import time
    from dataclasses import replace

    from paper1.nvidia_runtime import UnconfirmedStopError, get_current_cancellation_token

    # Case A: Client request already sent to server; client times out and exits its wait loop,
    # but server/engine is still processing (engine_quiescence_probe returns False, no owned kill).
    # Client timeout alone MUST NOT be treated as a clean confirmed stop!
    campaign_id_a = "p1-nv-t2-inflight-unconfirmed"
    campaigns_root = tmp_path / "campaigns"
    release_path = _make_valid_release_file(tmp_path)
    _qual_a, _caps_a, _freeze_a, main_manifest_a, approvals_a = _build_valid_upstream_and_main_manifest(
        campaign_id_a
    )
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    short_run = replace(expand_runs(config)[0], attempt_budget=2, completion_target=2)

    def _client_times_out_while_server_busy(_run: Any, _idx: int, _t: float) -> dict[str, Any]:
        tok = get_current_cancellation_token()
        if tok is not None:
            tok.mark_request_sent()
        time.sleep(0.25)
        return {"status": "ok", "completed": True}

    rt_unconfirmed = NvidiaRuntime(
        campaign_id=campaign_id_a,
        root_dir=campaigns_root,
        release_manifest=release_path,
        verified_manifest=main_manifest_a,
        verified_approvals=approvals_a,
        authorization={
            "manifest_sha256": main_manifest_a["manifest_sha256"],
            "run_scope": campaign_id_a,
            "max_seconds": 0.05,
            "max_usd": 50.0,
        },
        request_dispatcher=_client_times_out_while_server_busy,
        warmup_runner=lambda _r, _p, _t: {
            "warmup_completed": 200,
            "converged": True,
            "windows": default_converged_warmup_windows(),
        },
        drain_probe=lambda _r, _t: {"active_after_drain": 0, "waiting_after_drain": 0, "drained": True},
        engine_quiescence_probe=lambda: False,
        cancel_grace_s=0.05,
    )
    runner_a = CampaignRunner(
        campaign_id=campaign_id_a,
        runs=[short_run],
        root_dir=campaigns_root,
        backend=rt_unconfirmed,
        hardware_fingerprint={
            "gpu_uuid": "GPU-1",
            "image_digest": "sha256:" + "a" * 64,
            "source_sha256": "b" * 64,
        },
        authorized_ceiling={
            "manifest_sha256": main_manifest_a["manifest_sha256"],
            "run_scope": campaign_id_a,
            "max_seconds": 0.05,
            "max_usd": 50.0,
        },
        verified_manifest=main_manifest_a,
        verified_approvals=approvals_a,
        lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
    )
    state_a = runner_a.resume_collection()
    assert state_a is CampaignState.PARTIAL
    assert rt_unconfirmed.watchdog.engine_quiescence_confirmed is False
    assert rt_unconfirmed.watchdog.stop_confirmed is False
    assert rt_unconfirmed.watchdog.unsafe_unconfirmed_stop is True
    assert runner_a.lock_path.is_file(), "lock must be retained when server is still processing in-flight request"
    with pytest.raises(UnconfirmedStopError, match="unconfirmed|quarantined"):
        runner_a.resume_collection()

    # Case B: Request already sent to server, AND on timeout engine_abort_fn aborts the server request
    # and engine_quiescence_probe confirms the server is quiescent -> stop_confirmed is True!
    campaign_id_b = "p1-nv-t2-inflight-aborted"
    _qual_b, _caps_b, _freeze_b, main_manifest_b, approvals_b = _build_valid_upstream_and_main_manifest(
        campaign_id_b
    )
    server_busy = {"in_flight": False}

    def _client_sends_and_waits(_run: Any, _idx: int, _t: float) -> dict[str, Any]:
        tok = get_current_cancellation_token()
        server_busy["in_flight"] = True
        if tok is not None:
            tok.mark_request_sent()
            tok.register_engine_abort_callback(lambda: server_busy.__setitem__("in_flight", False))
            tok.wait_cancelled(0.25)
        return {"status": "ok", "completed": True}

    rt_confirmed = NvidiaRuntime(
        campaign_id=campaign_id_b,
        root_dir=campaigns_root,
        release_manifest=release_path,
        verified_manifest=main_manifest_b,
        verified_approvals=approvals_b,
        authorization={
            "manifest_sha256": main_manifest_b["manifest_sha256"],
            "run_scope": campaign_id_b,
            "max_seconds": 0.05,
            "max_usd": 50.0,
        },
        request_dispatcher=_client_sends_and_waits,
        engine_quiescence_probe=lambda: not server_busy["in_flight"],
        cancel_grace_s=0.05,
    )
    outcome_b = rt_confirmed.execute_run(short_run, "sequential_s0")
    assert outcome_b["status"] == "PARTIAL"
    assert server_busy["in_flight"] is False
    assert rt_confirmed.watchdog.engine_quiescence_confirmed is True
    assert rt_confirmed.watchdog.stop_confirmed is True
    assert rt_confirmed.watchdog.unsafe_unconfirmed_stop is False


def test_p1_hanging_cancel_stop_and_probe_callbacks_are_bounded_and_quarantine_before_cleanup(
    tmp_path: Path,
) -> None:
    import time
    from dataclasses import replace

    from paper1.nvidia_runtime import UnconfirmedStopError, acquire_launcher_lock_atomic

    # 1. Exact reproduction of Reviewer P1 #1:
    # Operation budget: 0.03s, cancel_grace_s: 0.01s, cancel_fn sleeps 0.20s.
    # Also verify that unsafe_unconfirmed_stop is persisted to disk BEFORE cancel_fn starts blocking.
    campaign_id = "p1-nv-t2-hanging-cancel-fn"
    campaign_dir = tmp_path / "campaigns" / campaign_id
    lock_path = campaign_dir / "manifest" / "launcher.lock.json"
    acquire_launcher_lock_atomic(
        lock_path,
        campaign_id=campaign_id,
        effective_pid=os.getpid(),
        ownership_token="tok_hang_cancel_01",
    )

    wd = BudgetWatchdog(
        campaign_id=campaign_id,
        campaign_dir=campaign_dir,
        authorization_sha256="a" * 64,
        max_seconds=0.03,
        max_usd=50.0,
        cancel_grace_s=0.01,
    )
    observed_during_cancel: dict[str, Any] = {}

    def _hanging_cancel_fn() -> None:
        # Read disk state at the very start of cancel_fn before blocking
        budget_on_disk = json.loads((campaign_dir / "manifest" / "budget-usage.json").read_text(encoding="utf-8"))
        lock_on_disk = json.loads(lock_path.read_text(encoding="utf-8"))
        observed_during_cancel["budget_unsafe"] = budget_on_disk.get("unsafe_unconfirmed_stop")
        observed_during_cancel["budget_stop_confirmed"] = budget_on_disk.get("stop_confirmed")
        observed_during_cancel["lock_unsafe"] = lock_on_disk.get("unsafe_unconfirmed_stop")
        observed_during_cancel["lock_stop_confirmed"] = lock_on_disk.get("stop_confirmed")
        time.sleep(0.20)

    t0 = time.monotonic()
    with pytest.raises(BudgetExceededError, match="preempted|exceeded"):
        wd.run_with_timeout(
            "request",
            lambda _t: time.sleep(0.30),
            check_phase="dispatch",
            cancel_fn=_hanging_cancel_fn,
        )
    elapsed = time.monotonic() - t0
    # Must return after ~0.03s + 0.01s grace, well under 0.12s (never waiting 0.20s+ for cancel_fn)
    assert elapsed < 0.12, f"hanging cancel_fn blocked watchdog for {elapsed:.3f}s"
    assert observed_during_cancel == {
        "budget_unsafe": True,
        "budget_stop_confirmed": False,
        "lock_unsafe": True,
        "lock_stop_confirmed": False,
    }
    assert wd.stop_confirmed is False
    assert wd.unsafe_unconfirmed_stop is True
    assert "CLEANUP_DEADLINE_EXCEEDED" in (wd.unconfirmed_stop_reason or "")

    # 2. Hanging stop_owned_fn and hanging confirm_stopped_fn must also be bounded by cancel_grace_s,
    # keep launcher.lock.json quarantined, and block resume_collection().
    campaign_id_2 = "p1-nv-t2-hanging-stop-and-probe"
    campaigns_root = tmp_path / "campaigns"
    release_path = _make_valid_release_file(tmp_path)
    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        campaign_id_2
    )
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    short_run = replace(expand_runs(config)[0], attempt_budget=2, completion_target=2)

    rt = NvidiaRuntime(
        campaign_id=campaign_id_2,
        root_dir=campaigns_root,
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization={
            "manifest_sha256": main_manifest["manifest_sha256"],
            "run_scope": campaign_id_2,
            "max_seconds": 0.03,
            "max_usd": 50.0,
        },
        request_dispatcher=lambda _r, _i, _t: time.sleep(0.30),
        warmup_runner=lambda _r, _p, _t: {
            "warmup_completed": 200,
            "converged": True,
            "windows": default_converged_warmup_windows(),
        },
        drain_probe=lambda _r, _t: {"active_after_drain": 0, "waiting_after_drain": 0, "drained": True},
        engine_quiescence_probe=lambda: (time.sleep(0.25), True)[1],
        cancel_grace_s=0.02,
    )
    runner = CampaignRunner(
        campaign_id=campaign_id_2,
        runs=[short_run],
        root_dir=campaigns_root,
        backend=rt,
        hardware_fingerprint={
            "gpu_uuid": "GPU-1",
            "image_digest": "sha256:" + "a" * 64,
            "source_sha256": "b" * 64,
        },
        authorized_ceiling={
            "manifest_sha256": main_manifest["manifest_sha256"],
            "run_scope": campaign_id_2,
            "max_seconds": 0.03,
            "max_usd": 50.0,
        },
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
    )
    t0 = time.monotonic()
    state = runner.resume_collection()
    elapsed_runner = time.monotonic() - t0
    assert elapsed_runner < 0.15, f"hanging probe blocked runner for {elapsed_runner:.3f}s"
    assert state is CampaignState.PARTIAL
    assert rt.watchdog.stop_confirmed is False
    assert rt.watchdog.unsafe_unconfirmed_stop is True
    assert runner.lock_path.is_file(), "quarantined lock must be retained when cleanup times out"
    with pytest.raises(UnconfirmedStopError, match="unconfirmed|quarantined"):
        runner.resume_collection()


def test_p1_cancel_token_helper_never_reinvokes_callback_on_value_or_type_error(
    tmp_path: Path,
) -> None:
    from dataclasses import replace

    from paper1.nvidia_runtime import (
        WatchdogCancellationToken,
        _call_with_optional_cancel_token,
    )

    # 1. Direct unit test on _call_with_optional_cancel_token for callbacks with and without
    # cancel_token parameter raising ValueError or TypeError after a side effect.
    token = WatchdogCancellationToken()

    for exc_cls in (ValueError, TypeError):
        calls_with_tok: list[int] = []

        def _cb_with_token(
            _timeout_s: float,
            *,
            cancel_token: Any = None,
            _exc: type[Exception] = exc_cls,
            _calls: list[int] = calls_with_tok,
        ) -> None:
            assert cancel_token is token
            _calls.append(1)
            raise _exc("simulated callback error after sending request")

        with pytest.raises(exc_cls, match="simulated callback error"):
            _call_with_optional_cancel_token(_cb_with_token, 1.0, token)
        assert len(calls_with_tok) == 1, f"expected 1 call for {exc_cls.__name__} with token, got {len(calls_with_tok)}"

        calls_plain: list[int] = []

        def _cb_plain(
            _timeout_s: float,
            _exc: type[Exception] = exc_cls,
            _calls: list[int] = calls_plain,
        ) -> None:
            _calls.append(1)
            raise _exc("simulated plain callback error after side effect")

        with pytest.raises(exc_cls, match="simulated plain callback error"):
            _call_with_optional_cancel_token(_cb_plain, 1.0, token)
        assert len(calls_plain) == 1, f"expected 1 call for {exc_cls.__name__} plain, got {len(calls_plain)}"

    # 2. End-to-end test via BudgetWatchdog.run_with_timeout and NvidiaRuntime stage wrappers
    campaign_id = "p1-nv-t2-no-duplicate-call"
    campaigns_root = tmp_path / "campaigns"
    release_path = _make_valid_release_file(tmp_path)
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    short_run = replace(expand_runs(config)[0], attempt_budget=3, completion_target=3)

    for idx, exc_cls in enumerate((ValueError, TypeError)):
        dispatch_calls: list[int] = []

        def _failing_dispatcher(
            _run: Any,
            _req_idx: int,
            _timeout_s: float,
            *,
            cancel_token: Any = None,
            _exc: type[Exception] = exc_cls,
            _calls: list[int] = dispatch_calls,
        ) -> dict[str, Any]:
            assert cancel_token is not None
            _calls.append(1)
            raise _exc("request failed after side effect")

        cid = f"{campaign_id}-{idx}"
        _q, _c, _f, mm, app = _build_valid_upstream_and_main_manifest(cid)
        rt = NvidiaRuntime(
            campaign_id=cid,
            root_dir=campaigns_root,
            release_manifest=release_path,
            verified_manifest=mm,
            verified_approvals=app,
            authorization={
                "manifest_sha256": mm["manifest_sha256"],
                "run_scope": cid,
                "max_seconds": 60.0,
                "max_usd": 50.0,
            },
            request_dispatcher=_failing_dispatcher,
        )
        with pytest.raises(exc_cls, match="request failed after side effect"):
            rt.execute_run(short_run, "sequential_s0")
        assert len(dispatch_calls) == 1, (
            f"dispatcher was invoked {len(dispatch_calls)} times on {exc_cls.__name__} instead of 1"
        )


def test_t5_warmup_and_drain_verification_reject_unconverged_or_undrained_evidence() -> None:
    from paper1.nvidia_runtime import (
        DrainFailureError,
        WarmupConvergenceError,
        default_converged_warmup_windows,
        verify_drain_evidence,
        verify_warmup_result,
    )

    # 1. Bare {"warmup_completed": 200} without 50-completion window evidence MUST fail closed
    with pytest.raises(WarmupConvergenceError, match="50-completion window"):
        verify_warmup_result({"warmup_completed": 200, "phase_reset_to_zero": False})

    # 2. Changed 2026-11-23 by the signed warm-up note W-e
    # (docs/decisions/2026-11-23-paper1-v4-warmup-convergence-note.md): a 25 % latency drift between the
    # last two windows is no longer a refusal; it is returned as a diagnostic (drift_role). Before the
    # note this asserted a "did not converge" refusal.
    drift_res = verify_warmup_result(
        {
            "warmup_completed": 200,
            "warmup_attempted": 210,
            "elapsed_s": 50.0,
            "windows": [
                {"completions": 50, "median_service_ms": 100.0, "rps": 5.0},
                {"completions": 50, "median_service_ms": 100.0, "rps": 5.0},
                {"completions": 50, "median_service_ms": 100.0, "rps": 5.0},
                {"completions": 50, "median_service_ms": 125.0, "rps": 5.0},
            ],
        }
    )
    assert drift_res["relative_latency_drift"] == pytest.approx(0.25)
    assert drift_res["drift_role"] == "DIAGNOSTIC_ONLY"
    assert drift_res["engine_warmth_gate"] == "NOT_MEASURED_NO_OBSERVATIONS"

    # 3. E4 warmup plan requires 0.6*lambda_cap and phase_reset_to_zero=True
    e4_plan = {
        "warmup_load": "0.6*lambda_cap",
        "reset_e4_phase_zero": True,
    }
    with pytest.raises(WarmupConvergenceError, match="phase_reset_to_zero"):
        verify_warmup_result(
            {
                "warmup_completed": 200,
                "warmup_attempted": 200,
                "elapsed_s": 40.0,
                "warmup_load_mode": "0.6*lambda_cap",
                "phase_reset_to_zero": False,
                "windows": default_converged_warmup_windows(),
            },
            warmup_plan=e4_plan,
        )
    valid_wu = verify_warmup_result(
        {
            "warmup_completed": 200,
            "warmup_attempted": 200,
            "elapsed_s": 40.0,
            "warmup_load_mode": "0.6*lambda_cap",
            "phase_reset_to_zero": True,
            "windows": default_converged_warmup_windows(),
        },
        warmup_plan=e4_plan,
    )
    assert valid_wu["converged"] is True

    # 4. Drain verification rejects nonzero active or waiting requests
    with pytest.raises(DrainFailureError, match="active_after_drain"):
        verify_drain_evidence(
            {"drained": True, "active_after_drain": 1, "waiting_after_drain": 0}
        )
    with pytest.raises(DrainFailureError, match="waiting_after_drain"):
        verify_drain_evidence(
            {"drained": True, "active_after_drain": 0, "waiting_after_drain": 2}
        )
    assert (
        verify_drain_evidence(
            {"drained": True, "active_after_drain": 0, "waiting_after_drain": 0}
        )["drained"]
        is True
    )


def test_t5_generators_safety_cap_512_telemetry_redaction_and_client_clock_domain_never_spoofed(
    tmp_path: Path,
) -> None:
    from dataclasses import replace

    from paper1.nvidia_campaign import ConfigurationDriftError
    from paper1.nvidia_contract import ArrivalMode
    from paper1.nvidia_runtime import build_request_rows_from_observations
    from paper1.vllm_admission import (
        AdmissionConfig,
        AdmissionEvent,
        join_state,
        validate_admission_trace,
    )

    campaign_id = "p1-nv-t5-generators-and-join"
    campaigns_root = tmp_path / "campaigns"
    release_path = _make_valid_release_file(tmp_path)
    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        campaign_id
    )
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    all_runs = expand_runs(config)
    e2_run = next(r for r in all_runs if r.arrival_mode == ArrivalMode.CLOSED_LOOP)
    e3_run = next(r for r in all_runs if r.arrival_mode == ArrivalMode.POISSON_RHO)
    e4_run = next(r for r in all_runs if r.arrival_mode == ArrivalMode.PERIODIC_POISSON)

    # 1. Closed-loop concurrency and Open-loop Poisson / Periodic with telemetry redaction
    clock = FakeMonotonicClock(1000.0)
    telemetry_calls: list[int] = []

    def _telemetry_sampler() -> dict[str, object]:
        telemetry_calls.append(1)
        return {
            "gpu_util_pct": 85.0,
            "note": "Authorization: Bearer sk-secret1234567890abcdefghijklmnop",
        }

    rt = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=campaigns_root,
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization={
            "manifest_sha256": main_manifest["manifest_sha256"],
            "run_scope": campaign_id,
            "max_seconds": 3600.0,
            "max_usd": 50.0,
        },
        request_dispatcher=lambda _run, idx, _t: (
            clock.advance(0.6),
            {
                "status": "ok",
                "completed": True,
                "usage": {"prompt_tokens": 64, "completion_tokens": _run.output_max_tokens or 256},
                "finish_reason": "length" if _run.generation_mode.value == "FIXED_LENGTH" else "stop",
                "outstanding_requests": 4,
            },
        )[1],
        telemetry_sampler=_telemetry_sampler,
        concrete_schedules={
            e3_run.run_id: {"arrival_offsets_s": [0.1, 0.5, 1.2, 2.0]},
            e4_run.run_id: {"arrival_offsets_s": [0.2, 0.8, 1.5, 2.4]},
        },
        clock=clock,
    )
    out_e2 = rt.execute_run(
        replace(e2_run, attempt_budget=4, completion_target=4),
        "closed_loop",
    )
    assert out_e2["status"] == "COMPLETE"
    assert out_e2["completed_count"] == 4
    assert len(telemetry_calls) >= 1

    tel_artifact = json.loads(
        Path(str(out_e2["telemetry_artifact_path"])).read_text(encoding="utf-8")
    )
    for sample in tel_artifact["samples"]:
        assert "sk-secret1234567890abcdefghijklmnop" not in json.dumps(sample)

    out_e3 = rt.execute_run(
        replace(e3_run, attempt_budget=4, completion_target=4),
        "open_loop_poisson",
    )
    assert out_e3["status"] == "COMPLETE"
    assert out_e3["regime_label"] == "finite-window empty-start"

    out_e4 = rt.execute_run(
        replace(e4_run, attempt_budget=4, completion_target=4),
        "open_loop_periodic",
    )
    assert out_e4["status"] == "COMPLETE"
    assert out_e4["regime_label"] == "finite-window empty-start"

    # 2. Safety cap 512 in open-loop stops immediately with GENERATOR_CAP_REACHED and records unsent_count
    rt_cap = NvidiaRuntime(
        campaign_id=f"{campaign_id}-cap",
        root_dir=campaigns_root,
        release_manifest=release_path,
        verified_manifest=_build_valid_upstream_and_main_manifest(f"{campaign_id}-cap")[3],
        verified_approvals=_build_valid_upstream_and_main_manifest(f"{campaign_id}-cap")[4],
        authorization={
            "manifest_sha256": _build_valid_upstream_and_main_manifest(f"{campaign_id}-cap")[3][
                "manifest_sha256"
            ],
            "run_scope": f"{campaign_id}-cap",
            "max_seconds": 3600.0,
            "max_usd": 50.0,
        },
        request_dispatcher=lambda _run, idx, _t: {
            "status": "ok",
            "completed": True,
            "outstanding_requests": 513 if idx == 1 else 10,
        },
        max_outstanding_requests=512,
        clock=clock,
    )
    out_cap = rt_cap.execute_run(
        replace(e3_run, attempt_budget=6, completion_target=5),
        "open_loop_poisson",
    )
    assert out_cap["status"] == "PARTIAL"
    assert out_cap["reason"] == "GENERATOR_CAP_REACHED"
    assert out_cap["attempted_count"] == 2
    assert out_cap["unsent_count"] == 4
    assert out_cap["unsent_reason"] == "GENERATOR_CAP_REACHED_OUTSTANDING_512"

    # 3. Live fingerprint drift raises ConfigurationDriftError
    rt_drift = NvidiaRuntime(
        campaign_id=f"{campaign_id}-drift",
        root_dir=campaigns_root,
        release_manifest=release_path,
        verified_manifest=_build_valid_upstream_and_main_manifest(f"{campaign_id}-drift")[3],
        verified_approvals=_build_valid_upstream_and_main_manifest(f"{campaign_id}-drift")[4],
        authorization={
            "manifest_sha256": _build_valid_upstream_and_main_manifest(f"{campaign_id}-drift")[3][
                "manifest_sha256"
            ],
            "run_scope": f"{campaign_id}-drift",
            "max_seconds": 3600.0,
            "max_usd": 50.0,
        },
        fingerprint_probe=lambda: {"source_sha256": "f" * 64},
        clock=clock,
    )
    with pytest.raises(ConfigurationDriftError, match="source_sha256"):
        rt_drift.restart_server("main7b", 11)

    # 4. build_request_rows_from_observations + validate_admission_trace / join_state:
    # client_clock_domain_id MUST come strictly from client evidence and NEVER be spoofed from engine clock_domain_id
    adm_cfg = AdmissionConfig(
        clock_domain_id="host-monotonic:engine-node-A",
        require_bc_source_identity=False,
    )
    events = [
        AdmissionEvent(
            request_id="req-join-0",
            engine_request_id="eng-0",
            event_kind="QUEUED",
            decision_id=None,
            monotonic_ns=100_000_000,
            clock_domain_id="host-monotonic:engine-node-A",
            running_ids=(),
            waiting_ids=("eng-0",),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="chatcmpl-0",
            native_queued_ns=100_000_000,
            log_stats_enabled=True,
            event_seq=0,
        ),
        AdmissionEvent(
            request_id="req-join-0",
            engine_request_id="eng-0",
            event_kind="FIRST_SCHEDULED",
            decision_id="dec-000001",
            monotonic_ns=120_000_000,
            clock_domain_id="host-monotonic:engine-node-A",
            running_ids=("eng-0",),
            waiting_ids=(),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="chatcmpl-0",
            native_scheduled_ns=120_000_000,
            log_stats_enabled=True,
            event_seq=1,
        ),
        AdmissionEvent(
            request_id="req-join-0",
            engine_request_id="eng-0",
            event_kind="COMPLETED",
            decision_id=None,
            monotonic_ns=200_000_000,
            clock_domain_id="host-monotonic:engine-node-A",
            running_ids=(),
            waiting_ids=(),
            preempted_ids=(),
            terminal_reason="length",
            external_request_id="chatcmpl-0",
            native_output_envelope_ns=200_000_000,
            pre_finish_status="RUNNING",
            log_stats_enabled=True,
            event_seq=2,
        ),
    ]

    # Missing client_clock_domain_id in observation must keep None (never copy engine clock_domain_id)
    rows_missing_clock = build_request_rows_from_observations(
        e2_run,
        [
            {
                "request_id": "req-join-0",
                "response_id": "chatcmpl-0",
                "engine_request_id": "eng-0",
                "request_index": 0,
                "status": "ok",
                "completed": True,
                "send_start_ns": 90_000_000,
                "output_tokens_max": 128,
                "usage": {"prompt_tokens": 64, "completion_tokens": 128},
                "finish_reason": "length",
                "api_queue_ms": 20.0,
                "api_ttft_after_schedule_ms": 10.0,
                "api_decode_ms": 70.0,
            }
        ],
        client_clock_domain_id=None,
    )
    assert rows_missing_clock[0].client_clock_domain_id is None

    # Mismatched client_clock_domain_id is preserved verbatim (never overwritten with engine clock_domain_id)
    rows_mismatch_clock = build_request_rows_from_observations(
        e2_run,
        [
            {
                "request_id": "req-join-0",
                "response_id": "chatcmpl-0",
                "engine_request_id": "eng-0",
                "request_index": 0,
                "status": "ok",
                "completed": True,
                "client_clock_domain_id": "host-monotonic:client-node-B",
                "send_start_ns": 90_000_000,
                "output_tokens_max": 128,
                "usage": {"prompt_tokens": 64, "completion_tokens": 128},
                "finish_reason": "length",
                "api_queue_ms": 20.0,
                "api_ttft_after_schedule_ms": 10.0,
                "api_decode_ms": 70.0,
            }
        ],
    )
    assert rows_mismatch_clock[0].client_clock_domain_id == "host-monotonic:client-node-B"

    # Matching measured client_clock_domain_id enables same-domain timestamp ordering check and joins cleanly
    rows_matching_clock = build_request_rows_from_observations(
        e2_run,
        [
            {
                "request_id": "req-join-0",
                "response_id": "chatcmpl-0",
                "engine_request_id": "eng-0",
                "request_index": 0,
                "status": "ok",
                "completed": True,
                "client_clock_domain_id": "host-monotonic:engine-node-A",
                "send_start_ns": 90_000_000,
                "output_tokens_max": 128,
                "usage": {"prompt_tokens": 64, "completion_tokens": 128},
                "finish_reason": "length",
                "api_queue_ms": 20.0,
                "api_ttft_after_schedule_ms": 10.0,
                "api_decode_ms": 70.0,
            }
        ],
    )
    val_ok = validate_admission_trace(events, rows_matching_clock, adm_cfg)
    assert val_ok.valid is True
    joined_rows = join_state(rows_matching_clock, val_ok)
    assert len(joined_rows) == 1
    assert joined_rows[0].W_ms == pytest.approx(20.0)

    # Same-domain timestamp violation (client_send_ns > queued_ns) is caught when client_clock_domain_id matches
    rows_bad_order = build_request_rows_from_observations(
        e2_run,
        [
            {
                "request_id": "req-join-0",
                "response_id": "chatcmpl-0",
                "engine_request_id": "eng-0",
                "request_index": 0,
                "status": "ok",
                "completed": True,
                "client_clock_domain_id": "host-monotonic:engine-node-A",
                "send_start_ns": 150_000_000,
                "output_tokens_max": 128,
                "usage": {"prompt_tokens": 64, "completion_tokens": 128},
                "finish_reason": "length",
                "api_queue_ms": 20.0,
                "api_ttft_after_schedule_ms": 10.0,
                "api_decode_ms": 70.0,
            }
        ],
    )
    val_bad = validate_admission_trace(events, rows_bad_order, adm_cfg)
    assert val_bad.valid is False
    assert "INVALID_TIMESTAMP_ORDER" in val_bad.errors

    # Verify Runbook §7 warmup convergence rules (<=5% service latency drift, <=5% RPS drift, <=440 attempts, <=1800s)
    from paper1.nvidia_runtime import (
        WarmupConvergenceError,
        default_converged_warmup_windows,
        verify_warmup_result,
    )

    plan_wu = {
        "warmup_requests": 200,
        "max_warmup_requests": 400,
        "warmup_load": "configured",
        "reset_e4_phase_zero": False,
    }
    base_wu = {
        "run_id": "run-wu",
        "warmup_completed": 200,
        "warmup_attempted": 200,
        "elapsed_s": 50.0,
        "warmup_load_mode": "configured",
        "phase_reset_to_zero": False,
        "converged": True,
        "windows": default_converged_warmup_windows(),
    }
    assert verify_warmup_result(base_wu, plan_wu)["converged"] is True

    # Changed 2026-11-23 by the signed warm-up note W-e: 8 % latency or RPS drift between the last two
    # windows is recorded as a diagnostic, not refused (it was a refusal under Runbook §7 before the note).
    windows_8pct_lat = default_converged_warmup_windows()
    windows_8pct_lat[-1]["median_service_ms"] = float(windows_8pct_lat[-2]["median_service_ms"]) * 1.08
    windows_8pct_lat[-1]["mean_latency_ms"] = float(windows_8pct_lat[-2]["mean_latency_ms"]) * 1.08
    lat_res = verify_warmup_result({**base_wu, "windows": windows_8pct_lat}, plan_wu)
    assert lat_res["relative_latency_drift"] == pytest.approx(0.08) and lat_res["drift_role"] == "DIAGNOSTIC_ONLY"

    windows_8pct_rps = default_converged_warmup_windows()
    windows_8pct_rps[-1]["rps"] = float(windows_8pct_rps[-2]["rps"]) * 1.08
    rps_res = verify_warmup_result({**base_wu, "windows": windows_8pct_rps}, plan_wu)
    assert rps_res["relative_rps_drift"] == pytest.approx(0.08) and rps_res["drift_role"] == "DIAGNOSTIC_ONLY"

    # warmup_attempted > 440 must be rejected per Runbook §7
    with pytest.raises(WarmupConvergenceError, match="exceeds max 440"):
        verify_warmup_result({**base_wu, "warmup_attempted": 441}, plan_wu)

    # elapsed_s above the nominal warm-up ceiling must be rejected per Runbook §7
    # by the signed uniform-cap amendment B3 (2026-11-25): the default ceiling is 3600 s (was 1800 s)
    with pytest.raises(WarmupConvergenceError, match="exceeds max 3600s"):
        verify_warmup_result({**base_wu, "elapsed_s": 3601.0}, plan_wu)


def test_t5_remediation_real_concurrency_open_loop_workload_binding_quarantine_and_fail_closed(
    tmp_path: Path,
) -> None:
    import threading
    import time
    from dataclasses import replace

    from paper1.backends.base import BackendResult
    from paper1.nvidia_contract import ArrivalMode
    from paper1.nvidia_runtime import (
        DrainFailureError,
        WarmupConvergenceError,
        build_request_rows_from_observations,
    )
    from paper1.nvidia_workload import PromptSpecRecord, WorkloadBundle
    from paper1.records import (
        GenerationMode as BackendGenerationMode,
    )
    from paper1.records import (
        MetricQualification,
    )
    from paper1.records import (
        RequestStatus as BackendRequestStatus,
    )
    from paper1.vllm_admission import (
        AdmissionConfig,
        AdmissionEvent,
        validate_admission_trace,
    )
    from paper1.workload import RequestSpec

    campaign_id = "p1-nv-t5-remediation"
    release_path = _make_valid_release_file(tmp_path)
    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        campaign_id
    )
    auth = {
        "manifest_sha256": main_manifest["manifest_sha256"],
        "run_scope": campaign_id,
        "max_seconds": 3600.0,
        "max_usd": 50.0,
    }

    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    all_runs = expand_runs(config)
    e2_base = next(r for r in all_runs if r.arrival_mode == ArrivalMode.CLOSED_LOOP)
    e3_base = next(r for r in all_runs if r.arrival_mode == ArrivalMode.POISSON_RHO)
    sample_e2_run = replace(
        e2_base,
        run_id="E2-c4-r1",
        client_concurrency=4,
        attempt_budget=8,
        completion_target=8,
        cell_id="C2",
    )
    sample_e3_run = replace(
        e3_base,
        run_id="E3-rho060-s11",
        attempt_budget=4,
        completion_target=4,
        cell_id="B1",
    )

    # 1. [P1 #4] Fail-closed run_warmup and drain_queue when no runner/probe/backend is configured
    bare_rt = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=tmp_path / "root-1",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
    )
    with pytest.raises(WarmupConvergenceError, match="no warmup_runner or stream_backend"):
        bare_rt.run_warmup(
            sample_e2_run.run_id,
            {"warmup_requests": 200, "max_warmup_requests": 400, "warmup_load": "configured"},
        )
    with pytest.raises(DrainFailureError, match="no drain_probe configured"):
        bare_rt.drain_queue(sample_e2_run.run_id)

    # 2. [P1 #1] Closed-loop E2 real concurrency (C=4 overlapping workers) and real max_in_flight_observed
    active_lock = threading.Lock()
    active_now = 0
    peak_active = 0
    barrier = threading.Barrier(4, timeout=2.0)

    def _concurrent_e2_dispatcher(run_spec: object, req_idx: int, _timeout_s: float) -> dict[str, object]:
        nonlocal active_now, peak_active
        s_ns = time.monotonic_ns()
        with active_lock:
            active_now += 1
            peak_active = max(peak_active, active_now)
        if req_idx < 4:
            barrier.wait()
        time.sleep(0.03)
        with active_lock:
            active_now -= 1
        e_ns = time.monotonic_ns()
        return {
            "request_id": f"{getattr(run_spec, 'run_id', 'e2')}-req-{req_idx}",
            "status": "ok",
            "completed": True,
            "send_start_ns": s_ns,
            "first_token_ns": s_ns + 5_000_000,
            "client_received_ns": e_ns,
            "output_tokens_max": 128,
            "output_tokens_actual": 128,
            "finish_reason": "length",
            "usage": {"prompt_tokens": 64, "completion_tokens": 128},
        }

    rt_e2 = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=tmp_path / "root-2",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        request_dispatcher=_concurrent_e2_dispatcher,
        warmup_runner=lambda _r, _p, _t: {
            "warmup_completed": 200,
            "converged": True,
            "windows": default_converged_warmup_windows(),
        },
        drain_probe=lambda _r, _t: {"active_after_drain": 0, "waiting_after_drain": 0, "drained": True},
    )
    res_e2 = rt_e2.execute_run(sample_e2_run, "closed_loop")
    assert peak_active == 4
    assert res_e2["max_in_flight_observed"] == 4

    # 3. [P1 #1] Open-loop E3 scheduled arrival offsets dispatch asynchronously without waiting for prior completion
    ol_lock = threading.Lock()
    ol_active = 0
    ol_peak = 0
    ol_send_times: list[float] = []
    t0_ol = time.monotonic()

    def _open_loop_dispatcher(run_spec: object, req_idx: int, _timeout_s: float) -> dict[str, object]:
        nonlocal ol_active, ol_peak
        s_ns = time.monotonic_ns()
        with ol_lock:
            ol_send_times.append(time.monotonic() - t0_ol)
            ol_active += 1
            ol_peak = max(ol_peak, ol_active)
        time.sleep(0.08)
        with ol_lock:
            ol_active -= 1
        e_ns = time.monotonic_ns()
        return {
            "request_id": f"{getattr(run_spec, 'run_id', 'e3')}-req-{req_idx}",
            "status": "ok",
            "completed": True,
            "send_start_ns": s_ns,
            "first_token_ns": s_ns + 5_000_000,
            "client_received_ns": e_ns,
            "output_tokens_max": 128,
            "output_tokens_actual": 128,
            "finish_reason": "length",
            "usage": {"prompt_tokens": 64, "completion_tokens": 128},
        }

    rt_e3 = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=tmp_path / "root-3",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        request_dispatcher=_open_loop_dispatcher,
        concrete_schedules={
            sample_e3_run.run_id: {"arrival_offsets_s": [0.0, 0.01, 0.02, 0.03]},
        },
        warmup_runner=lambda _r, _p, _t: {
            "warmup_completed": 200,
            "converged": True,
            "windows": default_converged_warmup_windows(),
        },
        drain_probe=lambda _r, _t: {"active_after_drain": 0, "waiting_after_drain": 0, "drained": True},
    )
    res_e3 = rt_e3.execute_run(sample_e3_run, "open_loop_poisson")
    assert ol_peak >= 3
    assert res_e3["max_in_flight_observed"] >= 3

    # 4. [P1 #2] & [P1 #3] & [P1 #5] & [Measurement Bug #2]:
    # Real WorkloadBundle binding, fail-closed missing bundle, periodic 1Hz telemetry, and TIMED_OUT quarantine
    captured_specs: list[RequestSpec] = []
    should_timeout = False

    class _FakeStreamBackend:
        base_url = "http://127.0.0.1:18000/v1"
        clock_domain_id = "host-monotonic:client-node-1"

        def get_observed_response_id(self, request_id: str) -> str | None:
            return f"chatcmpl-{request_id}"

        async def generate(self, spec: RequestSpec) -> BackendResult:
            captured_specs.append(spec)
            s_ns = time.monotonic_ns()
            await asyncio.sleep(0.09)
            e_ns = time.monotonic_ns()
            if should_timeout:
                return BackendResult(
                    request_id=spec.request_id,
                    content="",
                    input_tokens=spec.expected_input_tokens,
                    output_tokens_actual=0,
                    raw_metrics={},
                    client_send_ns=s_ns,
                    client_first_token_ns=None,
                    client_received_ns=e_ns,
                    finish_reason=None,
                    request_status=BackendRequestStatus.TIMED_OUT,
                    metric_qualification=MetricQualification.CLIENT_ONLY,
                    censored=True,
                    error_type="TimeoutError",
                )
            return BackendResult(
                request_id=spec.request_id,
                content="tok",
                input_tokens=spec.expected_input_tokens,
                output_tokens_actual=spec.output_tokens_max,
                raw_metrics={
                    "queue_time": 0.010,
                    "prefill_time": 0.005,
                    "decode_time": 0.070,
                },
                client_send_ns=s_ns,
                client_first_token_ns=s_ns + 15_000_000,
                client_received_ns=e_ns,
                finish_reason="length",
                request_status=BackendRequestStatus.COMPLETED,
                metric_qualification=MetricQualification.UNQUALIFIED_SERVER,
                censored=False,
                error_type=None,
            )

    import asyncio

    # 4a. Missing workload bundle with stream_backend fails closed
    rt_no_bundle = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=tmp_path / "root-4",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        stream_backend=_FakeStreamBackend(),
        warmup_runner=lambda _r, _p, _t: {
            "warmup_completed": 200,
            "converged": True,
            "windows": default_converged_warmup_windows(),
        },
        drain_probe=lambda _r, _t: {"active_after_drain": 0, "waiting_after_drain": 0, "drained": True},
    )
    with pytest.raises(ValueError, match="workload bundle"):
        rt_no_bundle.execute_run(
            replace(sample_e2_run, run_id="E2-no-bundle", client_concurrency=1, attempt_budget=1, completion_target=1),
            "closed_loop",
        )

    # 4b. Real WorkloadBundle binding + periodic telemetry sampling during request execution
    bundle_c2 = WorkloadBundle(
        run_id="E2-stream-bound",
        model_id="main7b",
        cell_id="C2",
        phase="MEASUREMENT",
        generation_mode="FIXED_LENGTH",
        prompts=(
            PromptSpecRecord(
                request_id="req-stream-0",
                prompt_id="real-prompt-001",
                prompt_text="Explain Little's Law in queueing systems.",
                input_tokens=192,
                output_tokens_max=128,
                generation_mode="FIXED_LENGTH",
            ),
            PromptSpecRecord(
                request_id="req-stream-1",
                prompt_id="real-prompt-002",
                prompt_text="Derive Pollaczek-Khinchine mean waiting time.",
                input_tokens=256,
                output_tokens_max=128,
                generation_mode="FIXED_LENGTH",
            ),
        ),
    )

    telemetry_calls: list[float] = []

    def _periodic_tel_sampler() -> dict[str, object]:
        telemetry_calls.append(time.monotonic())
        return {"running": 1.0, "waiting": 0.0, "kv_cache_usage_perc": 0.12}

    rt_stream = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=tmp_path / "root-5",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        stream_backend=_FakeStreamBackend(),
        workload_bundles={
            "E2-stream-bound": bundle_c2,
            "E2-stream-timeout": bundle_c2,
            "C2": bundle_c2,
        },
        client_clock_domain_probe=lambda: "host-monotonic:client-node-1",
        telemetry_sampler=_periodic_tel_sampler,
        telemetry_interval_s=0.025,
        warmup_runner=lambda _r, _p, _t: {
            "warmup_completed": 200,
            "converged": True,
            "windows": default_converged_warmup_windows(),
        },
        drain_probe=lambda _r, _t: {"active_after_drain": 0, "waiting_after_drain": 0, "drained": True},
    )
    res_stream = rt_stream.execute_run(
        replace(
            sample_e2_run,
            run_id="E2-stream-bound",
            client_concurrency=1,
            attempt_budget=2,
            completion_target=2,
        ),
        "closed_loop",
    )
    assert len(captured_specs) == 2
    assert captured_specs[0].prompt == "Explain Little's Law in queueing systems."
    assert captured_specs[0].expected_input_tokens == 192
    assert captured_specs[0].generation_mode == BackendGenerationMode.FIXED_LENGTH
    assert captured_specs[1].prompt == "Derive Pollaczek-Khinchine mean waiting time."
    assert captured_specs[1].expected_input_tokens == 256
    obs_list = res_stream["observations"]
    assert obs_list[0]["prompt_id"] == "real-prompt-001"
    assert obs_list[0]["input_tokens"] == 192
    assert obs_list[0]["response_id"].startswith("chatcmpl-")
    assert obs_list[0]["client_clock_domain_id"] == "host-monotonic:client-node-1"
    # Periodic telemetry sampler fired multiple times during the 2 x 90ms requests
    assert res_stream["telemetry_samples_count"] >= 3
    assert len(telemetry_calls) >= 3

    # 4c. [P1 #3] Client TIMED_OUT sets engine_stopped_confirmed=False and triggers unsafe_unconfirmed_stop quarantine
    should_timeout = True
    res_timeout = rt_stream.execute_run(
        replace(
            sample_e2_run,
            run_id="E2-stream-timeout",
            client_concurrency=1,
            attempt_budget=1,
            completion_target=1,
        ),
        "closed_loop",
    )
    assert res_timeout["status"] == "PARTIAL"
    assert res_timeout["stop_confirmed"] is False
    assert res_timeout["unsafe_unconfirmed_stop"] is True
    assert res_timeout["unconfirmed_stop_reason"] == "CLIENT_TIMEOUT_WITH_IN_FLIGHT_SERVER_REQUEST"
    assert rt_stream.watchdog.unsafe_unconfirmed_stop is True

    # 5. [P1 #5] FIXED_LENGTH_EARLY_STOP caught by validate_admission_trace and join_state,
    # and build_request_rows_from_observations preserves finish_reason="stop" and timestamps
    early_stop_rows = build_request_rows_from_observations(
        sample_e2_run,
        [
            {
                "request_id": "req-early-0",
                "response_id": "chatcmpl-early-0",
                "engine_request_id": "eng-early-0",
                "request_index": 0,
                "status": "ok",
                "completed": True,
                "send_start_ns": 100_000_000,
                "first_token_ns": 120_000_000,
                "completion_ns": 180_000_000,
                "output_tokens_max": 128,
                "output_tokens_actual": 128,
                "finish_reason": "stop",
                "api_queue_ms": 10.0,
                "api_ttft_after_schedule_ms": 10.0,
                "api_decode_ms": 60.0,
            }
        ],
    )
    assert early_stop_rows[0].finish_reason == "stop"
    assert early_stop_rows[0].client_clock_domain_id is None
    assert early_stop_rows[0].client_send_ns == 100_000_000
    assert early_stop_rows[0].frontend_e2e_wall_ms == pytest.approx(80.0)
    assert obs_list[0]["first_token_ns"] is not None
    assert obs_list[0]["completion_ns"] > obs_list[0]["send_start_ns"]

    early_events = (
        AdmissionEvent(
            request_id="req-early-0",
            engine_request_id="eng-early-0",
            event_kind="QUEUED",
            decision_id=None,
            monotonic_ns=105_000_000,
            clock_domain_id="host-monotonic:engine-node-A",
            running_ids=(),
            waiting_ids=("eng-early-0",),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="chatcmpl-early-0",
            native_queued_ns=105_000_000,
            log_stats_enabled=True,
            event_seq=0,
        ),
        AdmissionEvent(
            request_id="req-early-0",
            engine_request_id="eng-early-0",
            event_kind="FIRST_SCHEDULED",
            decision_id="dec-000001",
            monotonic_ns=115_000_000,
            clock_domain_id="host-monotonic:engine-node-A",
            running_ids=("eng-early-0",),
            waiting_ids=(),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="chatcmpl-early-0",
            native_scheduled_ns=115_000_000,
            log_stats_enabled=True,
            event_seq=1,
        ),
        AdmissionEvent(
            request_id="req-early-0",
            engine_request_id="eng-early-0",
            event_kind="COMPLETED",
            decision_id=None,
            monotonic_ns=185_000_000,
            clock_domain_id="host-monotonic:engine-node-A",
            running_ids=(),
            waiting_ids=(),
            preempted_ids=(),
            terminal_reason="stop",
            external_request_id="chatcmpl-early-0",
            native_output_envelope_ns=185_000_000,
            pre_finish_status="RUNNING",
            log_stats_enabled=True,
            event_seq=2,
        ),
    )
    adm_cfg_early = AdmissionConfig(
        clock_domain_id="host-monotonic:engine-node-A",
        require_bc_source_identity=False,
    )
    val_early = validate_admission_trace(early_events, early_stop_rows, adm_cfg_early)
    assert val_early.valid is False
    assert "FIXED_LENGTH_EARLY_STOP" in val_early.errors

    # 6. Fast closed-loop E2 dispatcher without internal sleep or external barrier still overlaps all C=4 workers
    rt_fast_e2 = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=tmp_path / "root-fast-e2",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        request_dispatcher=lambda run_spec, req_idx, _t: {
            "request_id": f"{getattr(run_spec, 'run_id', 'e2')}-req-{req_idx}",
            "status": "ok",
            "completed": True,
            "output_tokens_max": 128,
            "output_tokens_actual": 128,
            "finish_reason": "length",
            "usage": {"prompt_tokens": 64, "completion_tokens": 128},
        },
        warmup_runner=lambda _r, _p, _t: {
            "warmup_completed": 200,
            "converged": True,
            "windows": default_converged_warmup_windows(),
        },
        drain_probe=lambda _r, _t: {"active_after_drain": 0, "waiting_after_drain": 0, "drained": True},
    )
    res_fast_e2 = rt_fast_e2.execute_run(sample_e2_run, "closed_loop")
    assert res_fast_e2["status"] == "COMPLETE"
    assert res_fast_e2["max_in_flight_observed"] == 4

    # 7. Fake-clock open-loop overlap tracking via await_advance_s and exact max_outstanding_requests boundary
    fake_ol_clock = FakeMonotonicClock(1000.0)
    rt_fake_ol = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=tmp_path / "root-fake-ol",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        clock=fake_ol_clock,
        max_outstanding_requests=4,
        request_dispatcher=lambda run_spec, req_idx, _t: {
            "request_id": f"{getattr(run_spec, 'run_id', 'e3')}-req-{req_idx}",
            "status": "ok",
            "completed": True,
            "await_advance_s": 0.50,
            "output_tokens_max": 128,
            "output_tokens_actual": 128,
            "finish_reason": "length",
            "usage": {"prompt_tokens": 64, "completion_tokens": 128},
        },
        concrete_schedules={
            sample_e3_run.run_id: {"arrival_offsets_s": [0.0, 0.1, 0.2, 0.3]},
        },
    )
    res_fake_ol = rt_fake_ol.execute_run(sample_e3_run, "open_loop_poisson")
    # 4 overlapping requests with max_outstanding_requests=4 must succeed (in_flight == 4 <= 4)
    assert res_fake_ol["status"] == "COMPLETE"
    assert res_fake_ol["max_in_flight_observed"] == 4

    # With max_outstanding_requests=3, the 4th overlapping request (in_flight == 4 > 3) triggers GENERATOR_CAP_REACHED
    rt_fake_ol_cap = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=tmp_path / "root-fake-ol-cap",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        clock=FakeMonotonicClock(1000.0),
        max_outstanding_requests=3,
        request_dispatcher=lambda run_spec, req_idx, _t: {
            "request_id": f"{getattr(run_spec, 'run_id', 'e3')}-req-{req_idx}",
            "status": "ok",
            "completed": True,
            "await_advance_s": 0.50,
            "output_tokens_max": 128,
            "output_tokens_actual": 128,
            "finish_reason": "length",
            "usage": {"prompt_tokens": 64, "completion_tokens": 128},
        },
        concrete_schedules={
            sample_e3_run.run_id: {"arrival_offsets_s": [0.0, 0.1, 0.2, 0.3]},
        },
    )
    res_fake_ol_cap = rt_fake_ol_cap.execute_run(sample_e3_run, "open_loop_poisson")
    assert res_fake_ol_cap["status"] == "PARTIAL"
    assert res_fake_ol_cap["reason"] == "GENERATOR_CAP_REACHED"
    assert res_fake_ol_cap["safety_cap_reached"] is True
    assert res_fake_ol_cap["attempted_count"] == 3
    assert res_fake_ol_cap["completed_count"] == 3
    assert res_fake_ol_cap["cancelled_count"] == 0
    assert len(res_fake_ol_cap["observations"]) == 3

    # 8. [Blocker 1] Warmup real-clock rate pacing, field synchronization, and timeout ceiling enforcement
    from paper1.nvidia_campaign import plan_cell_warmup
    from paper1.nvidia_runtime import (
        WarmupConvergenceError,
        WarmupTimeoutError,
        verify_warmup_result,
    )

    e4_run = next(r for r in expand_runs(load_campaign(Path("configs/nvidia-campaign-v1.toml"))) if r.stage == "E4")
    e4_wp_dict = plan_cell_warmup(e4_run, lambda_cap=0.01)
    assert e4_wp_dict["arrival_rate_rps"] == pytest.approx(0.006)
    assert e4_wp_dict["warmup_rate_rps"] == pytest.approx(0.006)
    assert e4_wp_dict["concurrency"] == e4_run.client_concurrency
    assert e4_wp_dict["client_concurrency"] == e4_run.client_concurrency

    # Unpaced synthetic result claiming 200 completions in 0.028s at 0.006 rps must fail verify_warmup_result
    with pytest.raises(WarmupConvergenceError, match="warmup"):
        verify_warmup_result(
            {
                "warmup_completed": 200,
                "warmup_attempted": 200,
                "elapsed_s": 0.028,
                "converged": True,
                "windows": [
                    {"median_service_latency_ms": 50.0, "rps": 0.006},
                    {"median_service_latency_ms": 50.0, "rps": 0.006},
                ],
            },
            e4_wp_dict,
        )

    # On a real clock (time.monotonic without .advance()), run_warmup paces at 0.006 rps and hits warmup_timeout_s=0.12s
    # instead of blasting 200 requests in 0.028s
    warmup_dispatched = 0

    class _FastWarmupStreamBackend:
        async def generate(self, spec: RequestSpec) -> BackendResult:
            nonlocal warmup_dispatched
            warmup_dispatched += 1
            s_ns = time.monotonic_ns()
            return BackendResult(
                request_id=spec.request_id,
                content="tok",
                input_tokens=spec.expected_input_tokens,
                output_tokens_actual=spec.output_tokens_max,
                raw_metrics={"queue_time": 0.001, "prefill_time": 0.001, "decode_time": 0.003},
                client_send_ns=s_ns,
                client_first_token_ns=s_ns + 1_000_000,
                client_received_ns=s_ns + 5_000_000,
                finish_reason="length",
                request_status=BackendRequestStatus.COMPLETED,
                metric_qualification=MetricQualification.UNQUALIFIED_SERVER,
                censored=False,
                error_type=None,
            )

    rt_real_wu = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=tmp_path / "root-real-wu",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        clock=time.monotonic,
        stream_backend=_FastWarmupStreamBackend(),
        workload_bundles={e4_run.run_id: bundle_c2, "C2": bundle_c2},
    )
    with pytest.raises(WarmupTimeoutError, match="timeout"):
        rt_real_wu.run_warmup(
            e4_run.run_id,
            {**e4_wp_dict, "warmup_timeout_s": 0.12, "synthetic_timer_fixture": True},
        )
    # At 0.006 rps (~166.7s spacing), at most 1 request (at t=0) can be dispatched before 0.12s timeout
    assert warmup_dispatched == 1

    # 9. [Blocker 2] Safety cap preserves observations and accounting for all already-sent requests
    sent_barrier = threading.Barrier(2, timeout=2.0)
    finish_gate = threading.Event()
    dispatched_indices: list[int] = []

    def _cap_two_sent_disp(run_spec: Any, req_idx: int, _t: float) -> dict[str, Any]:
        dispatched_indices.append(req_idx)
        sent_barrier.wait()
        finish_gate.wait(timeout=2.0)
        return {
            "request_id": f"{getattr(run_spec, 'run_id', 'e3')}-req-{req_idx}",
            "status": "ok",
            "completed": True,
            "output_tokens_max": 128,
            "output_tokens_actual": 128,
            "finish_reason": "length",
            "usage": {"prompt_tokens": 64, "completion_tokens": 128},
        }

    def _release_after_cap() -> None:
        time.sleep(0.06)
        finish_gate.set()

    releaser = threading.Thread(target=_release_after_cap, daemon=True)
    releaser.start()

    rt_two_sent_cap = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=tmp_path / "root-two-sent-cap",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        clock=time.monotonic,
        max_outstanding_requests=2,
        request_dispatcher=_cap_two_sent_disp,
        concrete_schedules={
            sample_e3_run.run_id: {"arrival_offsets_s": [0.0, 0.0, 0.02, 0.03]},
        },
    )
    res_two_sent = rt_two_sent_cap.execute_run(sample_e3_run, "open_loop_poisson")
    releaser.join(timeout=2.0)
    assert res_two_sent["status"] == "PARTIAL"
    assert res_two_sent["reason"] == "GENERATOR_CAP_REACHED"
    assert res_two_sent["safety_cap_reached"] is True
    assert dispatched_indices == [0, 1]
    assert res_two_sent["attempted_count"] == 2
    assert res_two_sent["completed_count"] == 2
    assert res_two_sent["cancelled_count"] == 0
    assert res_two_sent["timed_out_count"] == 0
    assert len(res_two_sent["observations"]) == 2
    assert {o["request_index"] for o in res_two_sent["observations"]} == {0, 1}

    # 10. [Blocker 5] _fetch_prometheus_metrics and drain_queue fail closed on missing gauges
    import io
    from unittest.mock import patch

    from paper1.nvidia_commands import _fetch_prometheus_metrics

    b_url = "http://127.0.0.1:8000/v1"
    for bad_body in (
        b"# HELP vllm:unrelated_metric test\nvllm:unrelated_metric 42.0\n",
        b"vllm:num_requests_running 0.0\n",
        b'{"unrelated": 1}',
    ):
        with (
            patch("urllib.request.urlopen", return_value=io.BytesIO(bad_body)),
            pytest.raises(ValueError, match="missing required"),
        ):
            _fetch_prometheus_metrics(b_url, timeout_s=1.0)

    rt_bad_drain = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=tmp_path / "root-bad-drain",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        drain_probe=lambda _r, t: _fetch_prometheus_metrics(b_url, timeout_s=t),
    )
    with (
        patch(
            "urllib.request.urlopen",
            return_value=io.BytesIO(b"# HELP vllm:unrelated_metric test\nvllm:unrelated_metric 42.0\n"),
        ),
        pytest.raises(ValueError, match="missing required"),
    ):
        rt_bad_drain.drain_queue("E2-bad-drain")

    # 11. [Blocker 7] NvidiaRuntime.execute_run reconciles collector events with request_id=None
    null_req_events = (
        AdmissionEvent(
            request_id=None,
            engine_request_id="cmpl-e2-req-0-0",
            event_kind="QUEUED",
            decision_id=None,
            monotonic_ns=105_000_000,
            clock_domain_id="host-monotonic:engine-node-A",
            running_ids=(),
            waiting_ids=("cmpl-e2-req-0-0",),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="cmpl-e2-req-0",
            native_queued_ns=105_000_000,
            log_stats_enabled=True,
            event_seq=0,
        ),
        AdmissionEvent(
            request_id=None,
            engine_request_id="cmpl-e2-req-0-0",
            event_kind="FIRST_SCHEDULED",
            decision_id="dec-000001",
            monotonic_ns=115_000_000,
            clock_domain_id="host-monotonic:engine-node-A",
            running_ids=("cmpl-e2-req-0-0",),
            waiting_ids=(),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="cmpl-e2-req-0",
            native_scheduled_ns=115_000_000,
            log_stats_enabled=True,
            event_seq=1,
        ),
        AdmissionEvent(
            request_id=None,
            engine_request_id="cmpl-e2-req-0-0",
            event_kind="COMPLETED",
            decision_id=None,
            monotonic_ns=175_000_000,
            clock_domain_id="host-monotonic:engine-node-A",
            running_ids=(),
            waiting_ids=(),
            preempted_ids=(),
            terminal_reason="length",
            external_request_id="cmpl-e2-req-0",
            native_output_envelope_ns=175_000_000,
            pre_finish_status="RUNNING",
            log_stats_enabled=True,
            event_seq=2,
        ),
    )
    single_e2_run = replace(
        sample_e2_run,
        client_concurrency=1,
        attempt_budget=1,
        completion_target=1,
    )
    adm_cfg_reconcile = AdmissionConfig(
        clock_domain_id="host-monotonic:engine-node-A",
        require_bc_source_identity=False,
    )
    rt_reconcile = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=tmp_path / "root-reconcile",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        request_dispatcher=lambda _run_spec, _req_idx, _t: {
            "request_id": "e2-req-0",
            "response_id": "chatcmpl-e2-req-0",
            "engine_request_id": None,
            "status": "ok",
            "completed": True,
            "send_start_ns": 100_000_000,
            "first_token_ns": 120_000_000,
            "completion_ns": 180_000_000,
            "client_clock_domain_id": "host-monotonic:engine-node-A",
            "output_tokens_max": 128,
            "output_tokens_actual": 128,
            "finish_reason": "length",
            "usage": {"prompt_tokens": 64, "completion_tokens": 128},
            "api_queue_ms": 10.0,
            "api_ttft_after_schedule_ms": 10.0,
            "api_decode_ms": 50.0,
        },
        admission_collector=lambda _r: (null_req_events, adm_cfg_reconcile),
    )
    res_reconcile = rt_reconcile.execute_run(single_e2_run, "closed_loop")
    assert res_reconcile["status"] == "COMPLETE"
    assert res_reconcile["admission_valid"] is True
    assert res_reconcile["request_rows"][0]["W_ms"] == pytest.approx(10.0)
    assert res_reconcile["request_rows"][0]["engine_request_id"] == "cmpl-e2-req-0-0"

    # 12. verify_warmup_result rejects unpaced sub-second burst against scheduled arrival offsets
    with pytest.raises(WarmupConvergenceError, match="shorter than scheduled"):
        verify_warmup_result(
            {
                "warmup_completed": 200,
                "elapsed_s": 0.028,
                "schedule_source": "FROZEN_WARMUP_SCHEDULE",
                "dispatch_observations": [
                    {
                        "attempt_index": idx,
                        "request_id": f"E3-warmup-{idx:05d}",
                        "planned_offset_s": idx * 0.1,
                        "actual_send_offset_s": 0.0,
                        "completion_offset_s": 0.001,
                        "status": "COMPLETED",
                    }
                    for idx in range(200)
                ],
                "windows": [
                    {"completed": 100, "mean_ttft_ms": 20.0, "mean_tpot_ms": 5.0},
                    {"completed": 100, "mean_ttft_ms": 20.2, "mean_tpot_ms": 5.1},
                ],
            },
            warmup_plan={"stage": "E3", "rho_nominal": 0.5, "lambda_cap": 20.0},
        )

    # 13. _fetch_prometheus_metrics rejects fractional or NaN gauges and sums multi-label series
    for invalid_prom in (
        b"vllm:num_requests_running 0.4\nvllm:num_requests_waiting 0.0\n",
        b"vllm:num_requests_running NaN\nvllm:num_requests_waiting 0.0\n",
    ):
        with (
            patch("urllib.request.urlopen", return_value=io.BytesIO(invalid_prom)),
            pytest.raises(ValueError),
        ):
            _fetch_prometheus_metrics(b_url, timeout_s=1.0)

    multi_label_prom = (
        b'vllm:num_requests_running{model_name="m",engine="0"} 1.0 1700000000\n'
        b'vllm:num_requests_running{model_name="m",engine="1"} 2.0 1700000000\n'
        b'vllm:num_requests_waiting{model_name="m",engine="0"} 0.0 1700000000\n'
    )
    with patch("urllib.request.urlopen", return_value=io.BytesIO(multi_label_prom)):
        parsed_multi = _fetch_prometheus_metrics(b_url, timeout_s=1.0)
    assert parsed_multi["running"] == 3
    assert parsed_multi["waiting"] == 0
    assert parsed_multi["drained"] is False


def test_single_gpu_server_launcher_python_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify SingleGpuServerLifecycleManager._build_server_command resolves Python binary in priority order:
    runtime_cfg['upstream_python'] -> os.environ['PAPER1_UPSTREAM_PYTHON'] -> 'python3'.
    """
    campaign_dir = tmp_path / "campaign"
    campaign_dir.mkdir(parents=True, exist_ok=True)

    # 1. runtime_cfg takes top priority even when PAPER1_UPSTREAM_PYTHON is set
    monkeypatch.setenv("PAPER1_UPSTREAM_PYTHON", "/usr/bin/env_python3")
    mgr1 = SingleGpuServerLifecycleManager(
        campaign_dir=campaign_dir,
        runtime_cfg={"upstream_python": "/custom/runtime/python3"},
    )
    cmd1, _ = mgr1._build_server_command("main7b", "C")
    assert cmd1[0] == "/custom/runtime/python3"

    # 2. os.environ['PAPER1_UPSTREAM_PYTHON'] takes priority when runtime_cfg is unset or empty whitespace
    mgr2 = SingleGpuServerLifecycleManager(
        campaign_dir=campaign_dir,
        runtime_cfg={"upstream_python": "   "},
    )
    cmd2, _ = mgr2._build_server_command("main7b", "C")
    assert cmd2[0] == "/usr/bin/env_python3"

    mgr2_empty = SingleGpuServerLifecycleManager(
        campaign_dir=campaign_dir,
        runtime_cfg={},
    )
    cmd2_empty, _ = mgr2_empty._build_server_command("main7b", "C")
    assert cmd2_empty[0] == "/usr/bin/env_python3"

    # 3. Default fallback to "python3" when neither runtime_cfg nor environment variable is set
    monkeypatch.delenv("PAPER1_UPSTREAM_PYTHON", raising=False)
    mgr3 = SingleGpuServerLifecycleManager(
        campaign_dir=campaign_dir,
        runtime_cfg={},
    )
    cmd3, _ = mgr3._build_server_command("main7b", "C")
    assert cmd3[0] == "python3"


def test_single_gpu_server_launcher_model_path_priority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify SingleGpuServerLifecycleManager._build_server_command resolves model_path
    following the exact 4-level priority hierarchy:
    (1) runtime_cfg[f"{model_id}_model_path"]
    (2) prepared-assets-receipt.json materialized path for model_id
    (3) PAPER1_MODEL_ASSET_ROOT / model_id
    (4) Fallback to campaign_dir / "models" / model_id
    """
    campaign_dir = tmp_path / "campaign"
    campaign_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir = campaign_dir / "manifest"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    models_dir = campaign_dir / "models"
    models_dir.mkdir(parents=True, exist_ok=True)

    # Setup environment variable for Level 3
    env_asset_root = tmp_path / "env_models"
    env_asset_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAPER1_MODEL_ASSET_ROOT", str(env_asset_root))

    # Setup receipt for Level 2
    receipt_path = manifest_dir / "prepared-assets-receipt.json"
    receipt_data = {
        "schema_version": "paper1-nvidia-assets-receipt-v2",
        "status": "FULL_WEIGHTS_READY",
        "verified": True,
        "models": {
            "main7b": {
                "asset_dir": "/receipt/materialized/main7b",
            },
            "external3b": "/receipt/materialized/external3b_str",
        },
    }
    receipt_path.write_text(json.dumps(receipt_data) + "\n", encoding="utf-8")

    # Priority 1: runtime_cfg override beats Level 2, 3, and 4
    mgr_p1 = SingleGpuServerLifecycleManager(
        campaign_dir=campaign_dir,
        runtime_cfg={"main7b_model_path": "/priority1/override/main7b"},
    )
    cmd_p1, _ = mgr_p1._build_server_command("main7b", "C")
    assert cmd_p1[cmd_p1.index("--model") + 1] == "/priority1/override/main7b"

    # Priority 2: receipt path resolves when Priority 1 is absent (both dict entry and str entry)
    mgr_p2 = SingleGpuServerLifecycleManager(
        campaign_dir=campaign_dir,
        runtime_cfg={},
    )
    cmd_p2_main, _ = mgr_p2._build_server_command("main7b", "C")
    assert cmd_p2_main[cmd_p2_main.index("--model") + 1] == "/receipt/materialized/main7b"

    cmd_p2_ext, _ = mgr_p2._build_server_command("external3b", "C")
    assert cmd_p2_ext[cmd_p2_ext.index("--model") + 1] == "/receipt/materialized/external3b_str"

    # Priority 2 fallback to asset_root inside receipt
    receipt_fallback_path = tmp_path / "custom-receipt.json"
    receipt_fallback_path.write_text(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-assets-receipt-v2",
                "asset_root": "/receipt_root",
                "models": {},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    mgr_p2_root = SingleGpuServerLifecycleManager(
        campaign_dir=campaign_dir,
        runtime_cfg={"prepared_assets_receipt": str(receipt_fallback_path)},
    )
    cmd_p2_root, _ = mgr_p2_root._build_server_command("main7b", "C")
    assert cmd_p2_root[cmd_p2_root.index("--model") + 1] == "/receipt_root/main7b"

    # Priority 3: PAPER1_MODEL_ASSET_ROOT / model_id when receipt is absent or does not match
    receipt_path.unlink()
    mgr_p3 = SingleGpuServerLifecycleManager(
        campaign_dir=campaign_dir,
        runtime_cfg={},
    )
    cmd_p3, _ = mgr_p3._build_server_command("main7b", "C")
    assert cmd_p3[cmd_p3.index("--model") + 1] == str(env_asset_root / "main7b")

    # Priority 4: campaign_dir / "models" / model_id when environment variable is unset
    monkeypatch.delenv("PAPER1_MODEL_ASSET_ROOT", raising=False)
    mgr_p4 = SingleGpuServerLifecycleManager(
        campaign_dir=campaign_dir,
        runtime_cfg={},
    )
    cmd_p4, _ = mgr_p4._build_server_command("main7b", "C")
    assert cmd_p4[cmd_p4.index("--model") + 1] == str(models_dir / "main7b")


def test_single_gpu_server_launcher_canonical_locked_flags(tmp_path: Path) -> None:
    """Verify SingleGpuServerLifecycleManager._build_server_command includes all 14 canonical locked
    serving contract parameters and flags.
    """
    campaign_dir = tmp_path / "campaign"
    campaign_dir.mkdir(parents=True, exist_ok=True)

    mgr = SingleGpuServerLifecycleManager(
        campaign_dir=campaign_dir,
        port=18080,
        runtime_cfg={
            "seed": 42,
            "extra_server_args": ["--chat-template", "/path/to/template.jinja"],
        },
    )
    cmd, _ = mgr._build_server_command("main7b", "C")

    # Canonical entrypoint
    assert cmd[1] == "-m"
    assert cmd[2] == "vllm.entrypoints.openai.api_server"

    # Helper to retrieve flag value
    def get_flag_value(flag: str) -> str:
        idx = cmd.index(flag)
        return cmd[idx + 1]

    # Verify all 14 canonical locked parameters
    # 1. --dtype bfloat16
    assert get_flag_value("--dtype") == "bfloat16"
    # 2. --tensor-parallel-size 1
    assert get_flag_value("--tensor-parallel-size") == "1"
    # 3. --pipeline-parallel-size 1
    assert get_flag_value("--pipeline-parallel-size") == "1"
    # 4. --max-model-len 8192
    assert get_flag_value("--max-model-len") == "8192"
    # 5. --max-num-seqs 16
    assert get_flag_value("--max-num-seqs") == "16"
    # 6. --max-num-batched-tokens 8192
    assert get_flag_value("--max-num-batched-tokens") == "8192"
    # 7. --scheduling-policy fcfs
    assert get_flag_value("--scheduling-policy") == "fcfs"
    # 8. --no-async-scheduling (boolean flag)
    assert "--no-async-scheduling" in cmd
    # 9. --enable-chunked-prefill (boolean flag)
    assert "--enable-chunked-prefill" in cmd
    # 10. --no-enable-prefix-caching (boolean flag)
    assert "--no-enable-prefix-caching" in cmd
    # 11. --gpu-memory-utilization 0.90
    assert get_flag_value("--gpu-memory-utilization") == "0.90"
    # 12. --kv-cache-dtype auto
    assert get_flag_value("--kv-cache-dtype") == "auto"
    # 13. --enable-per-request-metrics (boolean flag)
    assert "--enable-per-request-metrics" in cmd
    # 14. --host 127.0.0.1
    assert get_flag_value("--host") == "127.0.0.1"

    # Additional standard flags: port, served-model-name, model, seed, extra args
    assert get_flag_value("--port") == "18080"
    assert get_flag_value("--served-model-name") == "main7b"
    assert get_flag_value("--model") == str(campaign_dir / "models" / "main7b")
    assert get_flag_value("--seed") == "42"
    assert "--chat-template" in cmd
    assert get_flag_value("--chat-template") == "/path/to/template.jinja"


def test_single_gpu_server_launcher_condition_isolation(tmp_path: Path) -> None:
    """Verify Condition A/B/C, calibration, and collection isolation in SingleGpuServerLifecycleManager:
    - Condition A and B set PAPER1_ADMISSION_ENABLED='0' and omit PAPER1_ADMISSION_LOG_PATH
    - Condition C, calibration, and collection set PAPER1_ADMISSION_ENABLED='1' and PAPER1_ADMISSION_LOG_PATH
    - Command argument vectors are identical across all conditions
    """
    campaign_dir = tmp_path / "campaign"
    campaign_dir.mkdir(parents=True, exist_ok=True)
    custom_adm_dir = tmp_path / "admission_logs"

    mgr = SingleGpuServerLifecycleManager(
        campaign_dir=campaign_dir,
        port=18088,
        runtime_cfg={
            "admission_log_dir": str(custom_adm_dir),
            "condition_pythonpath": {
                "C": "/opt/paper1/admission_patch",
            },
        },
    )

    # Condition A
    cmd_a, env_a = mgr._build_server_command("main7b", "A")
    assert env_a["PAPER1_ADMISSION_ENABLED"] == "0"
    assert "PAPER1_ADMISSION_LOG_PATH" not in env_a

    # Condition B
    cmd_b, env_b = mgr._build_server_command("main7b", "B")
    assert env_b["PAPER1_ADMISSION_ENABLED"] == "0"
    assert "PAPER1_ADMISSION_LOG_PATH" not in env_b

    # Condition C
    cmd_c, env_c = mgr._build_server_command("main7b", "C")
    assert env_c["PAPER1_ADMISSION_ENABLED"] == "1"
    assert env_c["PAPER1_ADMISSION_LOG_PATH"] == str(custom_adm_dir / "admission-main7b-c.jsonl")
    assert env_c.get("PYTHONPATH") == "/opt/paper1/admission_patch"

    # Calibration / Collection condition handling
    cmd_cal, env_cal = mgr._build_server_command("main7b", "calibration")
    assert env_cal["PAPER1_ADMISSION_ENABLED"] == "1"
    assert env_cal["PAPER1_ADMISSION_LOG_PATH"] == str(custom_adm_dir / "admission-main7b-c.jsonl")

    cmd_col, env_col = mgr._build_server_command("main7b", "collection")
    assert env_col["PAPER1_ADMISSION_ENABLED"] == "1"
    assert env_col["PAPER1_ADMISSION_LOG_PATH"] == str(custom_adm_dir / "admission-main7b-c.jsonl")

    # Argument vectors (cmd) must be completely identical across all conditions
    assert cmd_a == cmd_b
    assert cmd_b == cmd_c
    assert cmd_c == cmd_cal
    assert cmd_cal == cmd_col


def test_p1_3_locked_serving_flags_cannot_be_overridden_via_extra_args_or_runtime_cfg(
    tmp_path: Path,
) -> None:
    """Regression test for [P1-3]:
    Verify SingleGpuServerLifecycleManager._build_server_command and validate_locked_server_command
    reject any attempt to override, duplicate, or negate locked/managed serving flags via
    extra_server_args, extra_args, or runtime_cfg.
    """
    from paper1.nvidia_runtime import validate_locked_server_command

    campaign_dir = tmp_path / "campaign"
    campaign_dir.mkdir(parents=True, exist_ok=True)

    forbidden_extra_vectors = [
        ["--max-num-seqs", "32"],
        ["--max-num-seqs=32"],
        ["--max_num_seqs", "32"],
        ["--max-num-seqs", "16"],  # duplicate even with same value
        ["--max-model-len", "4096"],
        ["--max-num-batched-tokens=4096"],
        ["--dtype", "float16"],
        ["--scheduling-policy", "priority"],
        ["--gpu-memory-utilization", "0.95"],
        ["--kv-cache-dtype", "fp8"],
        ["--tensor-parallel-size", "2"],
        ["-tp", "2"],
        ["--pipeline-parallel-size", "2"],
        ["-pp", "2"],
        ["--host", "0.0.0.0"],
        ["--port", "9000"],
        ["--model", "/tmp/evil-model"],
        ["--served-model-name", "evil"],
        ["--enable-prefix-caching"],
        ["--async-scheduling"],
        ["--no-enable-chunked-prefill"],
        ["--disable-chunked-prefill"],
        ["--no-enable-per-request-metrics"],
        ["--enforce-eager"],
    ]

    for extra_vec in forbidden_extra_vectors:
        mgr = SingleGpuServerLifecycleManager(
            campaign_dir=campaign_dir,
            runtime_cfg={"extra_server_args": extra_vec},
        )
        with pytest.raises(ValueError, match="Locked serving contract violation"):
            mgr._build_server_command("main7b", "C")

        mgr_alias = SingleGpuServerLifecycleManager(
            campaign_dir=campaign_dir,
            runtime_cfg={"extra_args": extra_vec},
        )
        with pytest.raises(ValueError, match="Locked serving contract violation"):
            mgr_alias._build_server_command("main7b", "C")

    # Reject raw string extra_server_args
    mgr_str = SingleGpuServerLifecycleManager(
        campaign_dir=campaign_dir,
        runtime_cfg={"extra_server_args": "--max-num-seqs 32"},
    )
    with pytest.raises(ValueError, match="Locked serving contract violation"):
        mgr_str._build_server_command("main7b", "C")

    # Reject direct runtime_cfg overrides of locked contract fields
    bad_cfg_overrides = [
        {"host": "0.0.0.0"},
        {"gpu_memory_utilization": "0.85"},
        {"gpu_memory_utilization": "not-a-float"},
        {"max_num_seqs": 32},
        {"dtype": "float16"},
        {"scheduling_policy": "priority"},
        {"enable_prefix_caching": True},
        {"async_scheduling": True},
        {"enable_chunked_prefill": False},
    ]
    for bad_cfg in bad_cfg_overrides:
        mgr_bad = SingleGpuServerLifecycleManager(
            campaign_dir=campaign_dir,
            runtime_cfg=bad_cfg,
        )
        with pytest.raises(ValueError, match="Locked serving contract violation"):
            mgr_bad._build_server_command("main7b", "C")

    # Direct validate_locked_server_command rejects trailing duplicate/override even if constructed manually
    valid_mgr = SingleGpuServerLifecycleManager(campaign_dir=campaign_dir)
    valid_cmd, _ = valid_mgr._build_server_command("main7b", "C")
    assert validate_locked_server_command(valid_cmd) == valid_cmd
    with pytest.raises(ValueError, match="duplicate or overridden locked serving flag --max-num-seqs"):
        validate_locked_server_command([*valid_cmd, "--max-num-seqs", "32"])


def test_p1_2_post_launch_start_server_verifies_proc_cmdline_and_hash_parity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression test for post-launch [P1-2]:
    Verify SingleGpuServerLifecycleManager.start_server validates /proc/<pid>/cmdline
    against the locked serving contract and preflight effective_serving_config_sha256.
    """
    import hashlib

    import paper1.nvidia_runtime as rt_mod
    from paper1.nvidia_qualification import _probe_effective_serving_config_with_source

    campaign_dir = tmp_path / "campaign"
    campaign_dir.mkdir(parents=True, exist_ok=True)
    proc_root = tmp_path / "proc"
    proc_root.mkdir(parents=True, exist_ok=True)

    planned_cfg, planned_src = _probe_effective_serving_config_with_source(campaign_dir=campaign_dir)
    assert planned_src == "planned_launcher"
    expected_sha = hashlib.sha256(planned_cfg.encode("utf-8")).hexdigest()

    monkeypatch.setattr(rt_mod, "_check_http_health", lambda base_url, timeout_s=1.0: True)
    monkeypatch.setattr(
        rt_mod,
        "_fetch_prometheus_metrics",
        lambda base_url, timeout_s=2.0: {"drained": True, "running": 0.0, "waiting": 0.0},
    )
    monkeypatch.setattr(rt_mod, "is_process_alive", lambda _pid: False)

    mgr_template = SingleGpuServerLifecycleManager(campaign_dir=campaign_dir, port=18100)
    valid_cmd, _ = mgr_template._build_server_command("main7b", "C")

    # 1. Valid /proc/<pid>/cmdline matching planned config succeeds and records observed_proc_cmdline
    pid_good = 5151
    good_dir = proc_root / str(pid_good)
    good_dir.mkdir(parents=True, exist_ok=True)
    (good_dir / "cmdline").write_bytes(b"\x00".join(t.encode("utf-8") for t in valid_cmd) + b"\x00")

    mgr_good = SingleGpuServerLifecycleManager(
        campaign_dir=campaign_dir,
        port=18100,
        runtime_cfg={
            "proc_root": str(proc_root),
            "verify_proc_cmdline": True,
            "expected_serving_config_sha256": expected_sha,
            "server_spawn_hook": lambda model_id, cond: {"pid": pid_good},
        },
    )
    mgr_good.start_server("main7b", "C")
    assert mgr_good.serving_config_source == "observed_proc_cmdline"
    assert mgr_good.last_observed_serving_config_sha256 == expected_sha
    mgr_good.stop_server()

    # 2. Tampered /proc/<pid>/cmdline (--max-num-seqs 32) fails closed during start_server
    pid_bad = 5252
    bad_dir = proc_root / str(pid_bad)
    bad_dir.mkdir(parents=True, exist_ok=True)
    tampered_cmd = [*valid_cmd, "--max-num-seqs", "32"]
    (bad_dir / "cmdline").write_bytes(b"\x00".join(t.encode("utf-8") for t in tampered_cmd) + b"\x00")

    mgr_bad = SingleGpuServerLifecycleManager(
        campaign_dir=campaign_dir,
        port=18101,
        runtime_cfg={
            "proc_root": str(proc_root),
            "verify_proc_cmdline": True,
            "expected_serving_config_sha256": expected_sha,
            "server_spawn_hook": lambda model_id, cond: {"pid": pid_bad},
        },
    )
    with pytest.raises(RuntimeError, match="cmdline contract verification failed"):
        mgr_bad.start_server("main7b", "C")
    assert mgr_bad.active_pid is None
    assert mgr_bad.port_bound is False
