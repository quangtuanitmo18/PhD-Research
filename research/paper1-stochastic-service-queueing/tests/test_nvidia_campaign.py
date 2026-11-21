from __future__ import annotations

import hashlib
import io
import json
import tarfile
from pathlib import Path
from typing import Any

import pytest

from paper1.nvidia_campaign import (
    MACROBLOCK_ORDER,
    ArtifactSufficiencyStatus,
    CampaignContext,
    CampaignRunner,
    CampaignState,
    CompetingLauncherError,
    ConfigurationDriftError,
    ProviderApiForbiddenError,
    RunStatus,
    advance_campaign,
    build_macroblock_schedule,
    export_campaign_archive,
    plan_cell_warmup,
    verify_campaign_copy,
)
from paper1.nvidia_commands import campaign_main, prepare_candidate_main_manifest
from paper1.nvidia_contract import expand_runs, load_campaign


class FakeBackend:
    def __init__(self, *, interrupt_on_run_id: str | None = None, cap_exceed_on_run_id: str | None = None) -> None:
        self.started_run_ids: list[str] = []
        self.server_restarts: list[tuple[str, int]] = []
        self.drains: list[str] = []
        self.warmups: list[dict[str, object]] = []
        self.adapter_calls: list[tuple[str, str]] = []
        self.interrupt_on_run_id = interrupt_on_run_id
        self.cap_exceed_on_run_id = cap_exceed_on_run_id

    def call_provider_api(self, action: str) -> None:
        raise ProviderApiForbiddenError(f"provider API call forbidden inside harness: {action}")

    def restart_server(self, model_id: str, replicate_seed: int) -> None:
        self.server_restarts.append((model_id, replicate_seed))

    def drain_queue(self, run_id: str) -> dict[str, object]:
        self.drains.append(run_id)
        return {"run_id": run_id, "active_after_drain": 0, "waiting_after_drain": 0, "drained": True}

    def run_warmup(self, run_id: str, warmup_plan: dict[str, object]) -> dict[str, object]:
        from paper1.nvidia_runtime import default_converged_warmup_windows

        self.warmups.append(warmup_plan)
        return {
            "run_id": run_id,
            "warmup_completed": 200,
            "warmup_attempted": 200,
            "elapsed_s": 100.0,
            "warmup_load_mode": warmup_plan.get("warmup_load", "cell"),
            "phase_reset_to_zero": warmup_plan["reset_e4_phase_zero"],
            "windows": default_converged_warmup_windows(),
        }

    def execute_run(self, run_plan: Any, adapter_kind: str) -> dict[str, object]:
        run_id = str(run_plan.run_id)
        self.started_run_ids.append(run_id)
        self.adapter_calls.append((run_id, adapter_kind))
        if run_id == self.interrupt_on_run_id:
            raise KeyboardInterrupt("simulated operator Ctrl-C or SSH disconnect")
        if run_id == self.cap_exceed_on_run_id:
            return {
                "run_id": run_id,
                "status": "PARTIAL",
                "reason": "GENERATOR_CAP_REACHED",
                "completed_count": 500,
                "attempted_count": 1012,
                "unsent_count": 1188,
                "unsent_reason": "GENERATOR_CAP_REACHED_OUTSTANDING_512",
                "regime_label": "finite-window empty-start",
            }
        return {
            "run_id": run_id,
            "status": "COMPLETE",
            "reason": "OK",
            "completed_count": int(run_plan.completion_target),
            "attempted_count": int(run_plan.completion_target),
            "unsent_count": 0,
            "unsent_reason": None,
            "regime_label": "finite-window empty-start"
            if run_plan.arrival_mode.value in {"POISSON_RHO", "PERIODIC_POISSON"}
            else "controlled",
        }


def _make_test_runner(
    *,
    campaign_id: str,
    root_dir: Path,
    runs: Any,
    backend: Any,
    gpu_uuid: str = "GPU-1111",
    source_sha256: str = "b" * 64,
    lambda_cap_by_model: dict[str, float] | None = None,
) -> CampaignRunner:
    from paper1.nvidia_calibration import (
        CalibrationConfig,
        DeadlineCalibrationRun,
        ProbeObservation,
        SkeletonSchedule,
        capacity_search,
        freeze_rates_and_deadlines,
    )
    from paper1.nvidia_evidence import build_main_manifest
    from paper1.nvidia_qualification import make_overhead_fixture, run_qualification

    caps = lambda_cap_by_model or {"main7b": 10.0, "external3b": 16.0}
    cfg_sha = "1" * 64
    rt_sha = "2" * 64
    raw_inv = {"qualification/overhead.json": "6" * 64}
    fix = make_overhead_fixture(
        cb_ratio=1.01,
        ba_ratio=1.00,
        source_sha256=source_sha256,
        config_sha256=cfg_sha,
        runtime_sha256=rt_sha,
        raw_file_inventory=raw_inv,
    )
    qual_rep = run_qualification(fix.config, fix.backend)

    class _Probe:
        def __init__(self, r0: float) -> None:
            self._r0 = r0

        def measure_closed_loop_r0(self) -> float:
            return self._r0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            if rate_rps <= self._r0 * 1.25:
                return ProbeObservation(
                    rate_rps=rate_rps,
                    attempted_requests=1200,
                    completed_requests=1200,
                    model_or_server_errors=0,
                    safety_cap_reached=False,
                    dispatch_lag_p99_s=0.001,
                    window_mean_q=(1.0, 1.1, 1.2, 1.2),
                    resource_samples_count=120,
                )
            return ProbeObservation(
                rate_rps=rate_rps,
                attempted_requests=1200,
                completed_requests=900,
                model_or_server_errors=0,
                safety_cap_reached=False,
                dispatch_lag_p99_s=0.001,
                window_mean_q=(2.0, 8.0, 15.0, 30.0),
                resource_samples_count=120,
            )

    cap_7b = capacity_search(
        _Probe(caps["main7b"] / 1.25),
        CalibrationConfig(
            model_id="main7b",
            operator_cost_approved=True,
            source_sha256=source_sha256,
            config_sha256=cfg_sha,
            runtime_sha256=rt_sha,
            raw_file_inventory=raw_inv,
        ),
    )
    cap_3b = capacity_search(
        _Probe(caps["external3b"] / 1.25),
        CalibrationConfig(
            model_id="external3b",
            operator_cost_approved=True,
            source_sha256=source_sha256,
            config_sha256=cfg_sha,
            runtime_sha256=rt_sha,
            raw_file_inventory=raw_inv,
        ),
    )
    dl_7b = DeadlineCalibrationRun(
        model_id="main7b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1050,
        engine_total_ms=tuple(float(100 + (i % 900)) for i in range(1050)),
        source_sha256="3" * 64,
    )
    dl_3b = DeadlineCalibrationRun(
        model_id="external3b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1040,
        engine_total_ms=tuple(float(50 + (i % 450)) for i in range(1040)),
        source_sha256="4" * 64,
    )
    skel = SkeletonSchedule(
        run_id="E3-rho040-s11",
        model_id="main7b",
        stage="E3",
        rho_nominal=0.40,
        unit_arrival_offsets_s=(0.5, 1.5, 3.0),
        skeleton_sha256="a" * 64,
    )
    freeze = freeze_rates_and_deadlines(
        {"main7b": cap_7b, "external3b": cap_3b},
        {"main7b": dl_7b, "external3b": dl_3b},
        (skel,),
        operator_cost_approved=True,
    )
    manifest = build_main_manifest(
        campaign_id=campaign_id,
        qualification_report=qual_rep,
        capacity_reports={"main7b": cap_7b, "external3b": cap_3b},
        scenario_freeze=freeze,
        source_sha256=source_sha256,
        config_sha256=cfg_sha,
        runtime_sha256=rt_sha,
        raw_file_inventory=raw_inv,
        max_seconds=36000.0,
        max_usd=100.0,
    )
    approvals = {
        "schema_version": "paper1-nvidia-approvals-v2",
        "campaign_id": campaign_id,
        "manifest_sha256": str(manifest["manifest_sha256"]),
        "operator_cost_approved": True,
        "researcher_approval": "sig-r",
        "supervisor_approval": "sig-s",
    }
    return CampaignRunner(
        campaign_id=campaign_id,
        root_dir=root_dir,
        runs=runs,
        backend=backend,
        hardware_fingerprint={
            "gpu_uuid": gpu_uuid,
            "image_digest": "sha256:" + "a" * 64,
            "source_sha256": source_sha256,
        },
        authorized_ceiling={
            "max_seconds": 36000,
            "max_usd": 100.0,
            "manifest_sha256": manifest["manifest_sha256"],
            "run_scope": campaign_id,
        },
        verified_manifest=manifest,
        verified_approvals=approvals,
        lambda_cap_by_model=caps,
    )


class CampaignFixtureHarness:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path
        self.config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
        self.runs = expand_runs(self.config)
        self.run_ids = [r.run_id for r in self.runs[:3]]
        self.backend = FakeBackend()
        self.provider_actions: list[str] = []
        self.copy_receipt: dict[str, object] | None = None
        self.runner: CampaignRunner | None = None

    def with_states(self, *states: str) -> CampaignFixtureHarness:
        selected_runs = self.runs[: len(states)]
        self.run_ids = [r.run_id for r in selected_runs]
        self.runner = _make_test_runner(
            campaign_id="p1-nv-20261015T120000Z-fixture",
            root_dir=self.tmp_path / "campaign",
            runs=selected_runs,
            backend=self.backend,
        )
        self.runner.initialize_ledger()
        for run, st in zip(selected_runs, states, strict=True):
            if st != "PLANNED_NOT_STARTED":
                self.runner.record_terminal_or_started_state(run.run_id, RunStatus(st), reason="seeded_fixture")
        return self

    def resume(self) -> CampaignState:
        assert self.runner is not None
        return self.runner.resume_collection()

    def complete(self) -> CampaignFixtureHarness:
        self.with_states("PLANNED_NOT_STARTED", "PLANNED_NOT_STARTED")
        assert self.runner is not None
        self.runner.resume_collection()
        return self


@pytest.fixture
def campaign_fixture(tmp_path: Path) -> CampaignFixtureHarness:
    return CampaignFixtureHarness(tmp_path)


def test_completed_or_started_run_is_never_replayed(campaign_fixture: CampaignFixtureHarness) -> None:
    c = campaign_fixture.with_states("COMPLETE", "FAILED", "PLANNED_NOT_STARTED")
    c.resume()
    assert c.backend.started_run_ids == [c.run_ids[2]]


def test_gpu_exit_does_not_authorize_provider_termination(campaign_fixture: CampaignFixtureHarness) -> None:
    c = campaign_fixture.complete()
    assert not c.provider_actions
    assert c.copy_receipt is None


def test_started_interrupted_run_is_marked_partial_and_not_replayed_on_resume(tmp_path: Path) -> None:
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    runs = expand_runs(config)[:3]
    backend = FakeBackend(interrupt_on_run_id=runs[0].run_id)
    runner = _make_test_runner(
        campaign_id="p1-nv-20261015T120000Z-ctrlc",
        root_dir=tmp_path / "campaign",
        runs=runs,
        backend=backend,
    )
    runner.initialize_ledger()
    state = runner.resume_collection()
    assert state is CampaignState.PARTIAL
    assert runner.get_run_status(runs[0].run_id) is RunStatus.PARTIAL

    # Reconnect after SSH disconnect / Ctrl-C: runs[0] must NEVER be replayed
    backend.interrupt_on_run_id = None
    state2 = runner.resume_collection()
    assert state2 is CampaignState.PARTIAL
    assert backend.started_run_ids == [runs[0].run_id, runs[1].run_id, runs[2].run_id]
    assert runner.get_run_status(runs[0].run_id) is RunStatus.PARTIAL
    assert runner.get_run_status(runs[1].run_id) is RunStatus.COMPLETE
    assert runner.get_run_status(runs[2].run_id) is RunStatus.COMPLETE


def test_competing_launcher_is_blocked_and_stale_lock_is_recoverable(tmp_path: Path) -> None:
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    runs = expand_runs(config)[:1]
    runner = _make_test_runner(
        campaign_id="p1-nv-20261015T120000Z-lock",
        root_dir=tmp_path / "campaign",
        runs=runs,
        backend=FakeBackend(),
    )
    runner.initialize_ledger()
    runner.acquire_lock(pid=999999, alive_check=lambda _pid: True)
    with pytest.raises(CompetingLauncherError, match="active launcher lock"):
        runner.acquire_lock(pid=100001, alive_check=lambda _pid: True)

    # Stale lock (dead PID) can be recovered with explicit stale check
    runner.acquire_lock(pid=100001, alive_check=lambda pid: pid != 999999)
    runner.release_lock(pid=100001)


def test_hardware_or_source_drift_blocks_same_configuration_resume(tmp_path: Path) -> None:
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    runs = expand_runs(config)[:2]
    backend = FakeBackend(interrupt_on_run_id=runs[0].run_id)
    runner = _make_test_runner(
        campaign_id="p1-nv-20261015T120000Z-drift",
        root_dir=tmp_path / "campaign",
        runs=runs,
        backend=backend,
        gpu_uuid="GPU-1111",
    )
    runner.initialize_ledger()
    assert runner.resume_collection() is CampaignState.PARTIAL

    runner_drifted = _make_test_runner(
        campaign_id="p1-nv-20261015T120000Z-drift",
        root_dir=tmp_path / "campaign",
        runs=runs,
        backend=FakeBackend(),
        gpu_uuid="GPU-2222",
    )
    with pytest.raises(ConfigurationDriftError, match="gpu_uuid"):
        runner_drifted.resume_collection()


def test_macroblock_counterbalancing_and_e4_steady_warmup() -> None:
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    runs = expand_runs(config)
    ordered = build_macroblock_schedule(runs, lambda_cap_by_model={"main7b": 10.0, "external3b": 16.0})
    assert len(ordered) == 132
    assert MACROBLOCK_ORDER == (
        ("main7b", 11),
        ("external3b", 11),
        ("external3b", 29),
        ("main7b", 29),
        ("main7b", 47),
        ("external3b", 47),
    )
    seen_blocks: list[tuple[str, int]] = []
    for run in ordered:
        pair = (run.model_id, run.replicate_seed)
        if not seen_blocks or seen_blocks[-1] != pair:
            seen_blocks.append(pair)
    assert tuple(seen_blocks) == MACROBLOCK_ORDER

    e4_runs = [r for r in ordered if r.stage == "E4"]
    assert len(e4_runs) == 3
    warmup = plan_cell_warmup(e4_runs[0], lambda_cap=10.0)
    assert warmup["warmup_mode"] == "steady_poisson"
    assert warmup["warmup_rate_rps"] == pytest.approx(6.0)
    assert warmup["uses_periodic_low_high"] is False
    assert warmup["drain_before_measurement"] is True
    assert warmup["reset_e4_phase_zero"] is True
    assert warmup["window_label"] == "finite-window empty-start"


def test_full_fake_campaign_accounting_and_server_restarts_only_at_macroblock_boundaries(tmp_path: Path) -> None:
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    runs = build_macroblock_schedule(
        expand_runs(config),
        lambda_cap_by_model={"main7b": 10.0, "external3b": 16.0},
    )
    backend = FakeBackend()
    runner = _make_test_runner(
        campaign_id="p1-nv-20261015T120000Z-full",
        root_dir=tmp_path / "campaign",
        runs=runs,
        backend=backend,
    )
    runner.initialize_ledger()
    state = runner.resume_collection()
    assert state is CampaignState.CAPTURE_COMPLETE
    assert len(backend.started_run_ids) == 132
    assert tuple(backend.server_restarts) == MACROBLOCK_ORDER
    assert len(backend.drains) == 132
    assert runner.artifact_sufficiency_status() is ArtifactSufficiencyStatus.DATA_CAPTURE_COMPLETE


def test_export_and_verify_copy_rejects_traversal_and_writes_receipt_outside_archive(tmp_path: Path) -> None:
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    runs = expand_runs(config)[:2]
    runner = _make_test_runner(
        campaign_id="p1-nv-20261015T120000Z-export",
        root_dir=tmp_path / "campaign",
        runs=runs,
        backend=FakeBackend(),
    )
    runner.initialize_ledger()
    runner.resume_collection()

    export_dir = tmp_path / "export"
    archive_path, sums_path = export_campaign_archive(runner.root_dir, export_dir)
    assert archive_path.is_file()
    assert sums_path.is_file()

    receipt_path = tmp_path / "receipts" / "copy-receipt.json"
    receipt = verify_campaign_copy(archive_path, sums_path=sums_path, receipt_out=receipt_path)
    assert receipt["schema_version"] == "paper1-nvidia-copy-receipt-v2"
    assert receipt["state"] == CampaignState.COPY_VERIFIED.value
    assert receipt["completed_runs"] == 2
    assert len(str(receipt["export_inventory_sha256"])) == 64
    assert "verified" not in receipt
    assert receipt_path.is_file()

    # Corrupt archive with a path-traversal member -> must reject
    evil_archive = tmp_path / "evil.tar"
    with tarfile.open(evil_archive, "w") as tf:
        info = tarfile.TarInfo(name="../escape.txt")
        payload = b"evil"
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))
    with pytest.raises(ValueError, match="unsafe archive member"):
        verify_campaign_copy(evil_archive, sums_path=None, receipt_out=tmp_path / "evil-receipt.json")


def test_advance_campaign_and_paper1ctl_commands(tmp_path: Path) -> None:
    from paper1.nvidia_calibration import (
        CalibrationConfig,
        DeadlineCalibrationRun,
        ProbeObservation,
        SkeletonSchedule,
        capacity_search,
        freeze_rates_and_deadlines,
    )
    from paper1.nvidia_evidence import build_main_manifest
    from paper1.nvidia_qualification import (
        PINNED_BASE_IMAGE_DIGEST,
        ReleaseExpectation,
        RuntimeEvidence,
        check_runtime,
        make_overhead_fixture,
        run_qualification,
    )
    from paper1.vllm_admission import (
        PINNED_VLLM_COMMIT,
        PINNED_VLLM_MANIFEST_SHA256,
        PINNED_VLLM_VERSION,
    )

    rel = ReleaseExpectation(
        release_id="p1-nv-rel",
        image_digest=PINNED_BASE_IMAGE_DIGEST,
        vllm_version=PINNED_VLLM_VERSION,
        vllm_commit=PINNED_VLLM_COMMIT,
        source_manifest_sha256=PINNED_VLLM_MANIFEST_SHA256,
        patch_sha256="1" * 64,
        model_revisions={"main7b": "r7", "external3b": "r3"},
    )
    rt_ev = RuntimeEvidence(
        captured_on_gpu_host=True,
        image_digest=PINNED_BASE_IMAGE_DIGEST,
        gpu_count=1,
        gpu_name="NVIDIA A100-SXM4-80GB",
        gpu_uuid="GPU-1111",
        gpu_total_memory_mib=81920,
        mig_mode="Disabled",
        driver_version="550.54.15",
        cuda_runtime_version="12.4",
        torch_version="2.6.0",
        vllm_version=PINNED_VLLM_VERSION,
        harness_python_version="3.12.9",
        vcpu_count=16,
        ram_total_gb=128.0,
        workspace_free_disk_gb=250.0,
        listening_ports=(22,),
        foreign_gpu_pids=(),
        observed_model_revisions={"main7b": "r7", "external3b": "r3"},
        gpu_temperature_c=42.0,
        nvidia_smi_sha256="2" * 64,
        vllm_cli_help_sha256="3" * 64,
        effective_serving_config_sha256="4" * 64,
        sanitized_log_excerpt="ok",
        gpu_health_checked=True,
    )
    preflight_rep = check_runtime(rel, rt_ev)

    prov_src = "3" * 64
    prov_cfg = "4" * 64
    prov_rt = preflight_rep.evidence_sha256
    prov_inv = {"qualification/overhead.json": "6" * 64}
    fix = make_overhead_fixture(
        cb_ratio=1.01,
        ba_ratio=1.00,
        source_sha256=prov_src,
        config_sha256=prov_cfg,
        runtime_sha256=prov_rt,
        raw_file_inventory=prov_inv,
    )
    qual_rep = run_qualification(fix.config, fix.backend)

    class _Probe:
        def __init__(self, r0: float) -> None:
            self._r0 = r0

        def measure_closed_loop_r0(self) -> float:
            return self._r0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            if rate_rps <= self._r0 * 1.25:
                return ProbeObservation(
                    rate_rps=rate_rps,
                    attempted_requests=1200,
                    completed_requests=1200,
                    model_or_server_errors=0,
                    safety_cap_reached=False,
                    dispatch_lag_p99_s=0.001,
                    window_mean_q=(1.0, 1.1, 1.2, 1.2),
                    resource_samples_count=120,
                )
            return ProbeObservation(
                rate_rps=rate_rps,
                attempted_requests=1200,
                completed_requests=900,
                model_or_server_errors=0,
                safety_cap_reached=False,
                dispatch_lag_p99_s=0.001,
                window_mean_q=(2.0, 8.0, 15.0, 30.0),
                resource_samples_count=120,
            )

    cap_7b = capacity_search(
        _Probe(8.0),
        CalibrationConfig(
            model_id="main7b",
            operator_cost_approved=True,
            source_sha256=prov_src,
            config_sha256=prov_cfg,
            runtime_sha256=prov_rt,
            raw_file_inventory=prov_inv,
        ),
    )
    cap_3b = capacity_search(
        _Probe(16.0),
        CalibrationConfig(
            model_id="external3b",
            operator_cost_approved=True,
            source_sha256=prov_src,
            config_sha256=prov_cfg,
            runtime_sha256=prov_rt,
            raw_file_inventory=prov_inv,
        ),
    )
    dl_7b = DeadlineCalibrationRun(
        model_id="main7b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1050,
        engine_total_ms=tuple(float(100 + (i % 900)) for i in range(1050)),
        source_sha256="1" * 64,
    )
    dl_3b = DeadlineCalibrationRun(
        model_id="external3b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1040,
        engine_total_ms=tuple(float(50 + (i % 450)) for i in range(1040)),
        source_sha256="2" * 64,
    )
    skel = SkeletonSchedule(
        run_id="E3-rho040-s11",
        model_id="main7b",
        stage="E3",
        rho_nominal=0.40,
        unit_arrival_offsets_s=(0.5, 1.5, 3.0),
        skeleton_sha256="a" * 64,
    )
    freeze = freeze_rates_and_deadlines(
        {"main7b": cap_7b, "external3b": cap_3b},
        {"main7b": dl_7b, "external3b": dl_3b},
        (skel,),
        operator_cost_approved=True,
    )
    main_manifest = build_main_manifest(
        campaign_id="p1-nv-20261015T120000Z-state",
        qualification_report=qual_rep,
        capacity_reports={"main7b": cap_7b, "external3b": cap_3b},
        scenario_freeze=freeze,
        source_sha256=prov_src,
        config_sha256=prov_cfg,
        runtime_sha256=prov_rt,
        raw_file_inventory=prov_inv,
        max_seconds=36000.0,
        max_usd=100.0,
    )
    manifest_sha = str(main_manifest["manifest_sha256"])

    ctx = CampaignContext(
        campaign_id="p1-nv-20261015T120000Z-state",
        state=CampaignState.PREPARED,
        preflight_ok=True,
        qualified=True,
        estimated=True,
        human_approvals_verified=True,
        capture_complete=False,
        copy_verified=False,
        preflight_report=preflight_rep,
        qualification_report=qual_rep,
        capacity_reports={"main7b": cap_7b, "external3b": cap_3b},
        scenario_freeze=freeze,
        main_manifest=main_manifest,
        approvals_payload={
            "schema_version": "paper1-nvidia-approvals-v2",
            "campaign_id": "p1-nv-20261015T120000Z-state",
            "manifest_sha256": manifest_sha,
            "operator_cost_approved": True,
            "researcher_approval": "sig-r",
            "supervisor_approval": "sig-s",
        },
        manifest_sha256=manifest_sha,
    )
    assert advance_campaign(ctx) is CampaignState.PREFLIGHT_OK
    ctx.state = CampaignState.PREFLIGHT_OK
    assert advance_campaign(ctx) is CampaignState.QUALIFIED
    ctx.state = CampaignState.QUALIFIED
    assert advance_campaign(ctx) is CampaignState.ESTIMATED
    ctx.state = CampaignState.ESTIMATED
    assert advance_campaign(ctx) is CampaignState.MAIN_READY

    # CLI commands require explicit authorization for GPU-touching commands and never run live by default
    campaign_dir = tmp_path / "cli-campaign"
    rc = campaign_main(["status", "--campaign", "p1-nv-20261015T120000Z-cli", "--root", str(campaign_dir)])
    assert rc == 0
    assert not campaign_dir.exists()

    # Unauthorized collect must fail closed
    rc_unauth = campaign_main(
        ["collect", "--campaign", "p1-nv-20261015T120000Z-cli", "--root", str(campaign_dir), "--manifest", str(tmp_path / "missing.json")]
    )
    assert rc_unauth != 0

    # stop-owned never calls provider termination
    rc_stop = campaign_main(["stop-owned", "--campaign", "p1-nv-20261015T120000Z-cli", "--root", str(campaign_dir)])
    assert rc_stop == 0
    stop_report = json.loads(
        (campaign_dir / "p1-nv-20261015T120000Z-cli" / "stop-owned-report.json").read_text(encoding="utf-8")
    )
    assert stop_report["provider_terminated"] is False


def test_c5_i3_warmup_convergence_insufficient_completions_fatal_stop_and_paper1ctl_real_gates(
    tmp_path: Path,
) -> None:
    from paper1.nvidia_campaign import evaluate_warmup_convergence

    # I3: Warm-up convergence rule (>=200 completions, <=5% relative diff across last two 50-completion windows, <=440 attempts, <=1800s)
    ok_wu = evaluate_warmup_convergence(
        completions=200,
        attempts=210,
        elapsed_s=120.0,
        prev_window_median_ms=100.0,
        curr_window_median_ms=103.0,
        prev_window_rps=5.0,
        curr_window_rps=5.1,
    )
    assert ok_wu["converged"] is True

    bad_wu = evaluate_warmup_convergence(
        completions=400,
        attempts=441,
        elapsed_s=120.0,
        prev_window_median_ms=100.0,
        curr_window_median_ms=120.0,
        prev_window_rps=5.0,
        curr_window_rps=4.0,
    )
    assert bad_wu["converged"] is False

    # I3: Insufficient completions (< completion_target) must be marked PARTIAL (INSUFFICIENT_COMPLETIONS), not COMPLETE
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    runs = expand_runs(config)[:2]
    backend = FakeBackend(cap_exceed_on_run_id=runs[0].run_id)
    runner = _make_test_runner(
        campaign_id="p1-nv-20261015T120000Z-insuff",
        root_dir=tmp_path / "insuff-campaign",
        runs=runs,
        backend=backend,
    )
    runner.initialize_ledger()
    state = runner.resume_collection()
    assert state is CampaignState.PARTIAL
    assert runner.get_run_status(runs[0].run_id) is RunStatus.PARTIAL

    # C5: freeze must reject when preflight/qualification/estimate artifacts are absent
    cli_root = tmp_path / "cli-strict"
    approvals_file = tmp_path / "approvals.json"
    approvals_file.write_text(
        json.dumps({"researcher_signature": "sig-r", "supervisor_signature": "sig-s"}),
        encoding="utf-8",
    )
    assert (
        campaign_main(
            ["freeze", "--campaign", "p1-nv-20261015T120000Z-cli", "--approvals", str(approvals_file), "--root", str(cli_root)]
        )
        != 0
    )

    # release-check and prepare-assets verify file_digests and workload_assets
    sample_file = tmp_path / "sample.txt"
    sample_file.write_bytes(b"verified-release-bytes\n")
    sample_sha = hashlib.sha256(sample_file.read_bytes()).hexdigest()
    release_json = tmp_path / "release.json"
    release_json.write_text(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-release-v1",
                "file_digests": {"sample.txt": sample_sha},
            }
        ),
        encoding="utf-8",
    )
    assert campaign_main(["release-check", "--release", str(release_json), "--offline"]) == 0
    asset_root = tmp_path / "prepared-assets"
    assert (
        campaign_main(
            ["prepare-assets", "--release", str(release_json), "--asset-root", str(asset_root)]
        )
        != 0
    )
    assert not (asset_root / "prepared-assets-receipt.json").exists()

    # Tamper with sample.txt -> release-check must fail closed (exit 2)
    sample_file.write_bytes(b"tampered\n")
    assert campaign_main(["release-check", "--release", str(release_json), "--offline"]) == 2


def test_pre_remediation_release_manifest_fails_closed_on_remediated_source() -> None:
    project_root = Path(__file__).resolve().parents[1]
    release_manifest = project_root / "environment" / "nvidia" / "release.json"
    assert release_manifest.is_file()
    # Until T6/T7 regenerates release.json, the pre-remediation release.json has stale source digests and must fail closed
    assert campaign_main(["release-check", "--release", str(release_manifest), "--offline"]) == 2


def test_qualify_rejects_bad_authorization(tmp_path: Path) -> None:
    auth = tmp_path / "auth.json"
    auth.write_text(
        json.dumps(
            {
                "manifest_sha256": "not-a-hash",
                "run_scope": "other",
                "max_seconds": -1,
                "max_usd": -1,
            }
        ),
        encoding="utf-8",
    )
    root = tmp_path / "capture"
    rc = campaign_main(
        [
            "qualify",
            "--campaign",
            "review",
            "--root",
            str(root),
            "--authorization",
            str(auth),
        ]
    )
    assert rc != 0
    assert not (root / "qualification.json").exists()


def test_t0_blocks_fake_pass_receipts_and_empty_release_manifest(tmp_path: Path) -> None:
    # Empty release {"schema_version": "anything"} must fail closed
    empty_rel = tmp_path / "empty-release.json"
    empty_rel.write_text(json.dumps({"schema_version": "anything"}), encoding="utf-8")
    assert campaign_main(["release-check", "--release", str(empty_rel), "--offline"]) != 0

    no_files_rel = tmp_path / "no-files-release.json"
    no_files_rel.write_text(
        json.dumps({"schema_version": "paper1-nvidia-release-v1", "file_digests": {}}),
        encoding="utf-8",
    )
    assert campaign_main(["release-check", "--release", str(no_files_rel), "--offline"]) != 0

    # Even with syntactically valid authorization, unimplemented runtime commands must fail closed
    # and never fabricate QUALIFIED, preflight_ok, estimated, verified, or empty exit-0 collect.
    valid_auth = tmp_path / "valid-auth.json"
    valid_auth.write_text(
        json.dumps(
            {
                "manifest_sha256": "a" * 64,
                "run_scope": "review",
                "max_seconds": 600,
                "max_usd": 10.0,
            }
        ),
        encoding="utf-8",
    )
    root = tmp_path / "no-fake-pass"
    assert (
        campaign_main(
            [
                "qualify",
                "--campaign",
                "review",
                "--root",
                str(root),
                "--authorization",
                str(valid_auth),
            ]
        )
        != 0
    )
    assert not (root / "qualification.json").exists()

    assert (
        campaign_main(
            [
                "estimate",
                "--campaign",
                "review",
                "--root",
                str(root),
                "--authorization",
                str(valid_auth),
            ]
        )
        != 0
    )
    assert not (root / "estimate.json").exists()

    assert (
        campaign_main(
            [
                "preflight",
                "--release",
                str(Path(__file__).resolve().parents[1] / "environment" / "nvidia" / "release.json"),
                "--campaign",
                "review",
                "--root",
                str(root),
            ]
        )
        != 0
    )
    assert not (root / "preflight.json").exists()

    assert (
        campaign_main(
            [
                "collect",
                "--campaign",
                "review",
                "--manifest",
                str(valid_auth),
                "--root",
                str(root),
            ]
        )
        != 0
    )

    # Even if synthetic preflight/qualification/estimate JSON files exist on disk, freeze must fail closed
    # until T1/T5 evidence chain is wired, and must not write main.json with MAIN_READY.
    root.mkdir(parents=True, exist_ok=True)
    (root / "preflight.json").write_text(json.dumps({"preflight_ok": True}), encoding="utf-8")
    (root / "qualification.json").write_text(json.dumps({"main_allowed": True}), encoding="utf-8")
    (root / "estimate.json").write_text(json.dumps({"estimated": True}), encoding="utf-8")
    approvals = tmp_path / "approvals.json"
    approvals.write_text(
        json.dumps({"researcher_signature": "sig-r", "supervisor_signature": "sig-s"}),
        encoding="utf-8",
    )
    assert (
        campaign_main(
            [
                "freeze",
                "--campaign",
                "review",
                "--approvals",
                str(approvals),
                "--root",
                str(root),
            ]
        )
        != 0
    )
    assert not (root / "main.json").exists()

    # Active launcher.lock.json must not be unlinked without actually stopping the owned process (T2).
    lock_dir = root / "manifest"
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_file = lock_dir / "launcher.lock.json"
    lock_file.write_text(json.dumps({"pid": 999999, "campaign_id": "review"}), encoding="utf-8")
    assert (
        campaign_main(
            [
                "stop-owned",
                "--campaign",
                "review",
                "--root",
                str(root),
            ]
        )
        != 0
    )
    assert lock_file.is_file()


def test_t2_campaign_runner_budget_ceiling_and_stop_owned_ownership(tmp_path: Path) -> None:
    import sys

    from paper1.nvidia_evidence import build_stage_manifest
    from paper1.nvidia_runtime import BudgetExceededError, NvidiaRuntime, is_process_alive

    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    runs = expand_runs(config)[:2]
    current_t = 100.0

    def _clock() -> float:
        return current_t

    class _ClockAdvancingBackend(FakeBackend):
        def execute_run(self, run_plan: Any, adapter_kind: str) -> dict[str, object]:
            nonlocal current_t
            current_t += 15.0
            return super().execute_run(run_plan, adapter_kind)

    runner = _make_test_runner(
        campaign_id="p1-nv-20261016T150000Z-t2camp",
        root_dir=tmp_path / "campaigns",
        runs=runs,
        backend=_ClockAdvancingBackend(),
    )
    runner._clock = _clock
    runner.watchdog._clock = _clock
    runner.watchdog._last_clock = _clock()
    runner.watchdog.max_seconds = 20.0

    state = runner.resume_collection()
    assert state is CampaignState.PARTIAL
    assert runner.get_run_status(runs[0].run_id) is RunStatus.COMPLETE
    assert runner.get_run_status(runs[1].run_id) is RunStatus.PARTIAL
    ledger = json.loads(runner.ledger_path.read_text(encoding="utf-8"))
    assert ledger["stop_reason"] == "BUDGET_CEILING_EXCEEDED"
    assert (runner.root_dir / "manifest" / "budget-usage.json").is_file()

    # Subsequent resume after budget ceiling reached must fail closed before dispatching
    current_t += 6.0
    with pytest.raises(BudgetExceededError):
        runner.resume_collection()

    # Spawn a real owned child via NvidiaRuntime and stop via CLI `stop-owned`
    sample_asset = tmp_path / "asset.txt"
    sample_asset.write_text("asset-v1\n", encoding="utf-8")
    rel_path = tmp_path / "release.json"
    rel_path.write_text(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-release-v1",
                "file_digests": {
                    "asset.txt": hashlib.sha256(sample_asset.read_bytes()).hexdigest()
                },
            }
        ),
        encoding="utf-8",
    )
    stage_manifest = build_stage_manifest(
        campaign_id="p1-nv-20261016T150000Z-t2stop",
        stage_scope="qualify",
        source_sha256="b" * 64,
        config_sha256="1" * 64,
        runtime_sha256="2" * 64,
        max_seconds=300.0,
        max_usd=5.0,
    )
    rt = NvidiaRuntime(
        campaign_id="p1-nv-20261016T150000Z-t2stop",
        campaign_dir=tmp_path / "campaigns",
        release_manifest=rel_path,
        verified_manifest=stage_manifest,
        authorization={
            "manifest_sha256": stage_manifest["manifest_sha256"],
            "run_scope": "p1-nv-20261016T150000Z-t2stop",
            "stage_scope": "qualify",
            "max_seconds": 300.0,
            "max_usd": 5.0,
        },
        stage_scope="qualify",
    )
    handle = rt.spawn_owned_process([sys.executable, "-c", "import time; time.sleep(60)"], role="worker")
    assert is_process_alive(handle.pid)
    rc = campaign_main(
        [
            "stop-owned",
            "--campaign",
            "p1-nv-20261016T150000Z-t2stop",
            "--root",
            str(tmp_path / "campaigns"),
        ]
    )
    assert rc == 0
    assert not is_process_alive(handle.pid)
    assert not rt.lock_path.exists()
    stop_rep = json.loads((rt.campaign_dir / "stop-owned-report.json").read_text(encoding="utf-8"))
    assert stop_rep["stopped_owned_pid"] == handle.pid
    assert stop_rep["provider_terminated"] is False


def test_t5_campaign_runner_rejects_bare_warmup_and_undrained_queue_before_measurement(
    tmp_path: Path,
) -> None:
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    runs = expand_runs(config)[:1]

    class _BareWarmupBackend(FakeBackend):
        def run_warmup(self, run_id: str, warmup_plan: dict[str, object]) -> dict[str, object]:
            return {
                "run_id": run_id,
                "warmup_completed": 200,
                "phase_reset_to_zero": warmup_plan["reset_e4_phase_zero"],
            }

    bare_backend = _BareWarmupBackend()
    runner_bare = _make_test_runner(
        campaign_id="p1-nv-20261019T120000Z-barewu",
        root_dir=tmp_path / "bare-wu",
        runs=runs,
        backend=bare_backend,
    )
    runner_bare.initialize_ledger()
    state_bare = runner_bare.resume_collection()
    assert state_bare is CampaignState.FAILED
    assert runner_bare.get_run_status(runs[0].run_id) is RunStatus.FAILED
    assert bare_backend.started_run_ids == []

    class _UndrainedBackend(FakeBackend):
        def drain_queue(self, run_id: str) -> dict[str, object]:
            return {
                "run_id": run_id,
                "active_after_drain": 1,
                "waiting_after_drain": 0,
                "drained": True,
            }

    undrained_backend = _UndrainedBackend()
    runner_undrained = _make_test_runner(
        campaign_id="p1-nv-20261019T120000Z-undrained",
        root_dir=tmp_path / "undrained",
        runs=runs,
        backend=undrained_backend,
    )
    runner_undrained.initialize_ledger()
    state_undrained = runner_undrained.resume_collection()
    assert state_undrained is CampaignState.FAILED
    assert runner_undrained.get_run_status(runs[0].run_id) is RunStatus.FAILED
    assert undrained_backend.started_run_ids == []


def test_t5_cli_preflight_qualify_estimate_freeze_collect_and_local_mock_canary(
    tmp_path: Path,
) -> None:
    from dataclasses import replace

    from paper1.nvidia_calibration import ProbeObservation
    from paper1.nvidia_contract import GenerationMode
    from paper1.nvidia_evidence import build_stage_manifest
    from paper1.nvidia_qualification import (
        PINNED_BASE_IMAGE_DIGEST,
        make_overhead_fixture,
    )
    from paper1.nvidia_runtime import (
        build_request_rows_from_observations,
        default_converged_warmup_windows,
    )
    from paper1.vllm_admission import (
        PINNED_VLLM_COMMIT,
        PINNED_VLLM_MANIFEST_SHA256,
        PINNED_VLLM_VERSION,
        AdmissionConfig,
        AdmissionEvent,
        join_state,
        validate_admission_trace,
    )

    campaign_id = "p1-nv-20261019T140000Z-e2e"
    campaigns_root = tmp_path / "campaigns"
    sample_file = tmp_path / "tracked_asset.txt"
    sample_file.write_text("tracked-v1\n", encoding="utf-8")
    sample_sha = hashlib.sha256(sample_file.read_bytes()).hexdigest()

    release_path = tmp_path / "release.json"
    release_payload = {
        "schema_version": "paper1-nvidia-release-v1",
        "release_id": "rel-e2e-v1",
        "image_digest": PINNED_BASE_IMAGE_DIGEST,
        "vllm_version": PINNED_VLLM_VERSION,
        "vllm_commit": PINNED_VLLM_COMMIT,
        "source_manifest_sha256": PINNED_VLLM_MANIFEST_SHA256,
        "patch_sha256": "a" * 64,
        "source_sha256": "b" * 64,
        "config_sha256": "1" * 64,
        "model_revisions": {"main7b": "rev7", "external3b": "rev3"},
        "file_digests": {"tracked_asset.txt": sample_sha},
    }
    release_path.write_text(json.dumps(release_payload, indent=2), encoding="utf-8")

    # 1. CLI preflight via runtime_hooks probe_runner
    probe_outputs = {
        "uname -s": "Linux",
        "uname -m": "x86_64",
        "python": "3.12.9",
        "vcpu": "24",
        "ram_gb": "128.0",
        "free_disk_gb": "200.0",
        "ports": "22",
        "foreign-gpu-pids": "",
        "model-revisions": json.dumps({"main7b": "rev7", "external3b": "rev3"}),
        "image-digest": PINNED_BASE_IMAGE_DIGEST,
        "vllm-version": PINNED_VLLM_VERSION,
        "torch-version": "2.6.0+cu124",
        "cuda-runtime": "12.4",
        "nvidia-smi": (
            "driver_version=550.54.15\n"
            "gpu_count=1\n"
            "gpu_name=NVIDIA A100-SXM4-80GB\n"
            "gpu_uuid=GPU-1111\n"
            "memory_total_mib=81920\n"
            "mig_mode=Disabled\n"
            "temperature_c=41.0\n"
        ),
        "vllm --help=all": (
            "--served-model-name --dtype --tensor-parallel-size --pipeline-parallel-size "
            "--max-model-len --max-num-seqs --max-num-batched-tokens --gpu-memory-utilization "
            "--kv-cache-dtype --scheduling-policy --no-async-scheduling --enable-chunked-prefill "
            "--no-enable-prefix-caching --generation-config --seed --enable-per-request-metrics"
        ),
        "serving-config": "vllm serve --scheduling-policy fcfs --max-model-len 8192",
        "log-excerpt": "INFO vllm ready",
    }
    rc_pf = campaign_main(
        [
            "preflight",
            "--release",
            str(release_path),
            "--campaign",
            campaign_id,
            "--root",
            str(campaigns_root),
        ],
        runtime_hooks={"probe_runner": lambda cmd: probe_outputs.get(cmd, "")},
    )
    assert rc_pf == 0
    pf_json = json.loads(
        (campaigns_root / campaign_id / "preflight.json").read_text(encoding="utf-8")
    )
    assert pf_json["preflight_ok"] is True
    runtime_sha = str(pf_json["evidence_sha256"])

    # 2. CLI qualify via stage authorization + runtime_hooks
    qual_stage_manifest = build_stage_manifest(
        campaign_id=campaign_id,
        stage_scope="qualify",
        source_sha256="b" * 64,
        config_sha256="1" * 64,
        runtime_sha256=runtime_sha,
        max_seconds=1800.0,
        max_usd=10.0,
    )
    qual_auth_path = tmp_path / "qual-auth.json"
    qual_auth_path.write_text(
        json.dumps(
            {
                **qual_stage_manifest,
                "run_scope": campaign_id,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    raw_inv = {"qualification/overhead.json": "6" * 64}
    base_fix = make_overhead_fixture(
        cb_ratio=1.01,
        ba_ratio=1.00,
        source_sha256="b" * 64,
        config_sha256="1" * 64,
        runtime_sha256=runtime_sha,
        raw_file_inventory=raw_inv,
    )
    rc_qual = campaign_main(
        [
            "qualify",
            "--campaign",
            campaign_id,
            "--root",
            str(campaigns_root),
            "--authorization",
            str(qual_auth_path),
        ],
        runtime_hooks={
            "qualification_backend": base_fix.backend,
            "raw_file_inventory": raw_inv,
        },
    )
    assert rc_qual == 0
    qual_json = json.loads(
        (campaigns_root / campaign_id / "qualification.json").read_text(encoding="utf-8")
    )
    assert qual_json["main_allowed"] is True

    # 3. CLI estimate via stage authorization + runtime_hooks
    est_stage_manifest = build_stage_manifest(
        campaign_id=campaign_id,
        stage_scope="estimate",
        source_sha256="b" * 64,
        config_sha256="1" * 64,
        runtime_sha256=runtime_sha,
        max_seconds=3600.0,
        max_usd=15.0,
    )
    est_auth_path = tmp_path / "est-auth.json"
    est_auth_path.write_text(
        json.dumps(
            {
                **est_stage_manifest,
                "run_scope": campaign_id,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    class _CapProbe:
        def __init__(self, r0: float) -> None:
            self._r0 = r0

        def measure_closed_loop_r0(self) -> float:
            return self._r0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            if rate_rps <= self._r0 * 1.25:
                return ProbeObservation(
                    rate_rps=rate_rps,
                    attempted_requests=1200,
                    completed_requests=1200,
                    model_or_server_errors=0,
                    safety_cap_reached=False,
                    dispatch_lag_p99_s=0.001,
                    window_mean_q=(1.0, 1.1, 1.2, 1.2),
                    resource_samples_count=120,
                )
            return ProbeObservation(
                rate_rps=rate_rps,
                attempted_requests=1200,
                completed_requests=900,
                model_or_server_errors=0,
                safety_cap_reached=False,
                dispatch_lag_p99_s=0.001,
                window_mean_q=(2.0, 8.0, 15.0, 30.0),
                resource_samples_count=120,
            )

    rc_est = campaign_main(
        [
            "estimate",
            "--campaign",
            campaign_id,
            "--root",
            str(campaigns_root),
            "--authorization",
            str(est_auth_path),
        ],
        runtime_hooks={
            "capacity_probes": {
                "main7b": _CapProbe(8.0),
                "external3b": _CapProbe(16.0),
            },
            "deadline_runner": lambda model_id, seed, attempted: {
                "stage": "DEADLINE-CAL",
                "model_id": model_id,
                "seed": seed,
                "attempted_requests": attempted,
                "completed_requests": 1050,
                "engine_total_ms": [
                    float((100 if model_id == "main7b" else 50) + (i % 400))
                    for i in range(1050)
                ],
            },
            "skeletons": [
                {
                    "run_id": "E3-rho040-s11",
                    "model_id": "main7b",
                    "stage": "E3",
                    "rho_nominal": 0.40,
                    "unit_arrival_offsets_s": [0.5, 1.5, 3.0],
                    "skeleton_sha256": "a" * 64,
                }
            ],
            "raw_file_inventory": raw_inv,
        },
    )
    assert rc_est == 0
    assert (campaigns_root / campaign_id / "estimate.json").is_file()

    # 4. CLI freeze with dual human approvals bound to candidate manifest_sha256
    base_approvals = {
        "operator_cost_approved": True,
        "researcher_approval": "sig-researcher-t5",
        "supervisor_approval": "sig-supervisor-t5",
        "max_seconds": 3600.0,
        "max_usd": 50.0,
    }
    candidate_manifest, _, _ = prepare_candidate_main_manifest(
        campaigns_root / campaign_id,
        campaign_id=campaign_id,
        max_seconds=3600.0,
        max_usd=50.0,
        operator_cost_approved=True,
        persist_schedules=False,
    )
    approvals_in = tmp_path / "approvals-in.json"
    approvals_in.write_text(
        json.dumps(
            {
                **base_approvals,
                "manifest_sha256": str(candidate_manifest["manifest_sha256"]),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    rc_freeze = campaign_main(
        [
            "freeze",
            "--campaign",
            campaign_id,
            "--approvals",
            str(approvals_in),
            "--root",
            str(campaigns_root),
        ]
    )
    assert rc_freeze == 0
    main_manifest_path = campaigns_root / campaign_id / "main.json"
    assert main_manifest_path.is_file()

    # 5. CLI collect + Local Mock Canary covering main7b + external3b, fixed + natural,
    # queue/cancel/preempt admission lifecycle, transient failure, insufficient completions -> PARTIAL,
    # and no replay of started runs.
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    all_runs = expand_runs(config)
    run_main_fixed = replace(
        next(
            r
            for r in all_runs
            if r.model_id == "main7b" and r.generation_mode == GenerationMode.FIXED_LENGTH
        ),
        attempt_budget=4,
        completion_target=3,
    )
    run_ext_nat = replace(
        next(
            r
            for r in all_runs
            if r.model_id == "external3b" and r.generation_mode == GenerationMode.NATURAL_EOS
        ),
        attempt_budget=4,
        completion_target=4,
    )
    canary_runs = [run_main_fixed, run_ext_nat]

    canary_events: list[AdmissionEvent] = []
    seq_counter = {"seq": 0}

    def _next_seq() -> int:
        val = seq_counter["seq"]
        seq_counter["seq"] += 1
        return val

    def _canary_dispatcher(run: Any, idx: int, _t: float) -> dict[str, object]:
        req_id = f"{run.run_id}-req-{idx}"
        resp_id = f"chatcmpl-{run.run_id}-{idx}"
        eng_id = f"eng-{run.run_id}-{idx}"
        out_max = int(run.output_max_tokens or 256)
        if run.run_id == run_main_fixed.run_id:
            if idx == 0:
                # Normal queued -> first_scheduled -> preempted -> readmitted -> completed fixed-length request
                canary_events.extend(
                    [
                        AdmissionEvent(
                            request_id=req_id,
                            engine_request_id=eng_id,
                            event_kind="QUEUED",
                            decision_id=None,
                            monotonic_ns=100_000_000,
                            clock_domain_id="host-monotonic:canary-node",
                            running_ids=(),
                            waiting_ids=(eng_id,),
                            preempted_ids=(),
                            terminal_reason=None,
                            external_request_id=resp_id,
                            native_queued_ns=100_000_000,
                            log_stats_enabled=True,
                            event_seq=_next_seq(),
                        ),
                        AdmissionEvent(
                            request_id=req_id,
                            engine_request_id=eng_id,
                            event_kind="FIRST_SCHEDULED",
                            decision_id="dec-000001",
                            monotonic_ns=110_000_000,
                            clock_domain_id="host-monotonic:canary-node",
                            running_ids=(eng_id,),
                            waiting_ids=(),
                            preempted_ids=(),
                            terminal_reason=None,
                            external_request_id=resp_id,
                            native_scheduled_ns=110_000_000,
                            log_stats_enabled=True,
                            event_seq=_next_seq(),
                        ),
                        AdmissionEvent(
                            request_id=req_id,
                            engine_request_id=eng_id,
                            event_kind="PREEMPTED",
                            decision_id=None,
                            monotonic_ns=120_000_000,
                            clock_domain_id="host-monotonic:canary-node",
                            running_ids=(),
                            waiting_ids=(eng_id,),
                            preempted_ids=(eng_id,),
                            terminal_reason=None,
                            external_request_id=resp_id,
                            log_stats_enabled=True,
                            event_seq=_next_seq(),
                        ),
                        AdmissionEvent(
                            request_id=req_id,
                            engine_request_id=eng_id,
                            event_kind="READMITTED",
                            decision_id="dec-000002",
                            monotonic_ns=130_000_000,
                            clock_domain_id="host-monotonic:canary-node",
                            running_ids=(eng_id,),
                            waiting_ids=(),
                            preempted_ids=(),
                            terminal_reason=None,
                            external_request_id=resp_id,
                            native_scheduled_ns=130_000_000,
                            log_stats_enabled=True,
                            event_seq=_next_seq(),
                        ),
                        AdmissionEvent(
                            request_id=req_id,
                            engine_request_id=eng_id,
                            event_kind="COMPLETED",
                            decision_id=None,
                            monotonic_ns=200_000_000,
                            clock_domain_id="host-monotonic:canary-node",
                            running_ids=(),
                            waiting_ids=(),
                            preempted_ids=(),
                            terminal_reason="length",
                            external_request_id=resp_id,
                            native_output_envelope_ns=200_000_000,
                            pre_finish_status="RUNNING",
                            log_stats_enabled=True,
                            event_seq=_next_seq(),
                        ),
                    ]
                )
                return {
                    "request_id": req_id,
                    "response_id": resp_id,
                    "engine_request_id": eng_id,
                    "status": "ok",
                    "completed": True,
                    "client_clock_domain_id": "host-monotonic:canary-node",
                    "send_start_ns": 95_000_000,
                    "output_tokens_max": out_max,
                    "usage": {"prompt_tokens": 64, "completion_tokens": out_max},
                    "finish_reason": "length",
                    "api_queue_ms": 10.0,
                    "api_ttft_after_schedule_ms": 10.0,
                    "api_decode_ms": 80.0,
                }
            if idx == 1:
                # Transient error / cancelled while queued before admission
                canary_events.extend(
                    [
                        AdmissionEvent(
                            request_id=req_id,
                            engine_request_id=eng_id,
                            event_kind="QUEUED",
                            decision_id=None,
                            monotonic_ns=300_000_000,
                            clock_domain_id="host-monotonic:canary-node",
                            running_ids=(),
                            waiting_ids=(eng_id,),
                            preempted_ids=(),
                            terminal_reason=None,
                            external_request_id=resp_id,
                            native_queued_ns=300_000_000,
                            log_stats_enabled=True,
                            event_seq=_next_seq(),
                        ),
                        AdmissionEvent(
                            request_id=req_id,
                            engine_request_id=eng_id,
                            event_kind="CANCELLED",
                            decision_id=None,
                            monotonic_ns=320_000_000,
                            clock_domain_id="host-monotonic:canary-node",
                            running_ids=(),
                            waiting_ids=(),
                            preempted_ids=(),
                            terminal_reason="abort",
                            external_request_id=resp_id,
                            pre_finish_status="WAITING",
                            log_stats_enabled=True,
                            event_seq=_next_seq(),
                        ),
                    ]
                )
                return {
                    "request_id": req_id,
                    "response_id": resp_id,
                    "engine_request_id": eng_id,
                    "status": "error",
                    "completed": False,
                    "cancelled": True,
                    "error_type": "transient_disconnect",
                    "client_clock_domain_id": "host-monotonic:canary-node",
                    "send_start_ns": 295_000_000,
                    "output_tokens_max": out_max,
                }
            # Remaining requests complete normally -> 3 completions out of 4 attempts == completion_target (3)!
            base_ns = 400_000_000 + idx * 100_000_000
            canary_events.extend(
                [
                    AdmissionEvent(
                        request_id=req_id,
                        engine_request_id=eng_id,
                        event_kind="QUEUED",
                        decision_id=None,
                        monotonic_ns=base_ns,
                        clock_domain_id="host-monotonic:canary-node",
                        running_ids=(),
                        waiting_ids=(eng_id,),
                        preempted_ids=(),
                        terminal_reason=None,
                        external_request_id=resp_id,
                        native_queued_ns=base_ns,
                        log_stats_enabled=True,
                        event_seq=_next_seq(),
                    ),
                    AdmissionEvent(
                        request_id=req_id,
                        engine_request_id=eng_id,
                        event_kind="FIRST_SCHEDULED",
                        decision_id=f"dec-00000{idx + 1}",
                        monotonic_ns=base_ns + 10_000_000,
                        clock_domain_id="host-monotonic:canary-node",
                        running_ids=(eng_id,),
                        waiting_ids=(),
                        preempted_ids=(),
                        terminal_reason=None,
                        external_request_id=resp_id,
                        native_scheduled_ns=base_ns + 10_000_000,
                        log_stats_enabled=True,
                        event_seq=_next_seq(),
                    ),
                    AdmissionEvent(
                        request_id=req_id,
                        engine_request_id=eng_id,
                        event_kind="COMPLETED",
                        decision_id=None,
                        monotonic_ns=base_ns + 80_000_000,
                        clock_domain_id="host-monotonic:canary-node",
                        running_ids=(),
                        waiting_ids=(),
                        preempted_ids=(),
                        terminal_reason="length",
                        external_request_id=resp_id,
                        native_output_envelope_ns=base_ns + 80_000_000,
                        pre_finish_status="RUNNING",
                        log_stats_enabled=True,
                        event_seq=_next_seq(),
                    ),
                ]
            )
            return {
                "request_id": req_id,
                "response_id": resp_id,
                "engine_request_id": eng_id,
                "status": "ok",
                "completed": True,
                "client_clock_domain_id": "host-monotonic:canary-node",
                "send_start_ns": base_ns - 5_000_000,
                "output_tokens_max": out_max,
                "usage": {"prompt_tokens": 64, "completion_tokens": out_max},
                "finish_reason": "length",
                "api_queue_ms": 10.0,
                "api_ttft_after_schedule_ms": 10.0,
                "api_decode_ms": 60.0,
            }
        # external3b natural length: make idx == 3 fail so completed=3 < completion_target=4 -> PARTIAL!
        if idx == 3:
            return {
                "request_id": req_id,
                "status": "error",
                "completed": False,
                "error_type": "transient_timeout",
                "client_clock_domain_id": "host-monotonic:canary-node",
                "send_start_ns": 900_000_000,
            }
        return {
            "request_id": req_id,
            "status": "ok",
            "completed": True,
            "client_clock_domain_id": "host-monotonic:canary-node",
            "send_start_ns": 800_000_000 + idx * 10_000_000,
            "usage": {"prompt_tokens": 48, "completion_tokens": 20},
            "finish_reason": "stop",
        }

    adm_cfg = AdmissionConfig(
        clock_domain_id="host-monotonic:canary-node",
        require_bc_source_identity=False,
    )
    rc_collect = campaign_main(
        [
            "collect",
            "--campaign",
            campaign_id,
            "--manifest",
            str(main_manifest_path),
            "--release",
            str(release_path),
            "--root",
            str(campaigns_root),
        ],
        runtime_hooks={
            "runs": canary_runs,
            "request_dispatcher": _canary_dispatcher,
            "server_starter": lambda _m, _s, _t: None,
            "admission_collector": lambda run_id: (
                tuple(canary_events) if run_id == run_main_fixed.run_id else (),
                adm_cfg,
            ),
            "warmup_runner": lambda run_id, plan, _t: {
                "run_id": run_id,
                "warmup_completed": 200,
                "warmup_attempted": 200,
                "elapsed_s": 100.0,
                "warmup_load_mode": str(plan.get("warmup_load", "configured")),
                "phase_reset_to_zero": bool(plan.get("reset_e4_phase_zero", False)),
                "converged": True,
                "windows": default_converged_warmup_windows(),
            },
            "drain_runner": lambda run_id, _t: {
                "run_id": run_id,
                "active_after_drain": 0,
                "waiting_after_drain": 0,
                "drained": True,
            },
        },
    )
    # Because run_ext_nat had 3 completions < completion_target (4), campaign is PARTIAL (exit code 2)
    assert rc_collect == 2
    ledger = json.loads(
        (campaigns_root / campaign_id / "manifest" / "campaign-ledger.json").read_text(
            encoding="utf-8"
        )
    )
    assert ledger["runs"][run_main_fixed.run_id]["status"] == "COMPLETE"
    assert ledger["runs"][run_ext_nat.run_id]["status"] == "PARTIAL"

    # Verify admission lifecycle join on run_main_fixed observations
    split_val = getattr(run_main_fixed.split, "value", run_main_fixed.split)
    prefix = "sealed-final" if split_val == "FINAL" else "raw"
    bundle_main = json.loads(
        (campaigns_root / campaign_id / prefix / run_main_fixed.run_id / "bundle.json").read_text(
            encoding="utf-8"
        )
    )
    req_rows = build_request_rows_from_observations(
        run_main_fixed, bundle_main["outcome"]["observations"]
    )
    val_trace = validate_admission_trace(canary_events, req_rows, adm_cfg)
    assert val_trace.valid is True
    assert val_trace.lifecycle_by_request[f"{run_main_fixed.run_id}-req-0"].preemption_count == 1
    assert val_trace.lifecycle_by_request[f"{run_main_fixed.run_id}-req-1"].cancelled_before_admission is True
    joined = join_state(req_rows, val_trace)
    assert len(joined) == 4
    assert joined[0].preemption_count == 1

    # Verify per-run observations.json, warmup-evidence.json, drain-evidence.json are persisted
    # and that observations.json includes joined QualifiedRequest rows in request_rows
    for run_dir in (
        campaigns_root / campaign_id / prefix / run_main_fixed.run_id,
        campaigns_root / campaign_id / "runs" / run_main_fixed.run_id,
    ):
        assert (run_dir / "observations.json").is_file()
        assert (run_dir / "warmup-evidence.json").is_file()
        assert (run_dir / "drain-evidence.json").is_file()
        obs_payload = json.loads((run_dir / "observations.json").read_text(encoding="utf-8"))
        assert len(obs_payload["request_rows"]) == 4
        assert obs_payload["request_rows"][0]["preemption_count"] == 1
        assert obs_payload["request_rows"][0]["state_qualified"] is True
        assert obs_payload["request_rows"][1]["request_status"] == "CANCELLED"

    # Verify estimate.json includes eta_estimate with Runbook §9 1.5x planning buffer
    est_payload = json.loads(
        (campaigns_root / campaign_id / "estimate.json").read_text(encoding="utf-8")
    )
    assert "eta_estimate" in est_payload
    assert est_payload["eta_estimate"]["upper_planning_seconds"] == pytest.approx(
        est_payload["eta_estimate"]["fixed_overhead_s"]
        + 1.5 * est_payload["eta_estimate"]["variable_seconds"]
    )

    # Verify CLI estimate fails closed if authorization explicitly sets operator_cost_approved=False
    bad_est_auth_path = tmp_path / "est-auth-unapproved.json"
    bad_est_auth_path.write_text(
        json.dumps(
            {
                **est_stage_manifest,
                "run_scope": campaign_id,
                "operator_cost_approved": False,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    assert (
        campaign_main(
            [
                "estimate",
                "--campaign",
                campaign_id,
                "--root",
                str(campaigns_root),
                "--authorization",
                str(bad_est_auth_path),
            ],
            runtime_hooks={
                "capacity_probes": {
                    "main7b": _CapProbe(8.0),
                    "external3b": _CapProbe(16.0),
                },
            },
        )
        == 2
    )

    # Verify CLI freeze fails closed if operator_cost_approved is omitted or max_seconds is 0
    bad_approvals_missing_flag = tmp_path / "approvals-missing-op.json"
    bad_approvals_missing_flag.write_text(
        json.dumps(
            {
                "approved_by": "operator-e2e",
                "approved_at_utc": "2026-10-19T14:10:00Z",
                "max_seconds": 3600.0,
                "max_usd": 15.0,
            }
        ),
        encoding="utf-8",
    )
    assert (
        campaign_main(
            [
                "freeze",
                "--campaign",
                campaign_id,
                "--approvals",
                str(bad_approvals_missing_flag),
                "--root",
                str(campaigns_root),
            ]
        )
        == 2
    )

    bad_approvals_zero_sec = tmp_path / "approvals-zero-sec.json"
    bad_approvals_zero_sec.write_text(
        json.dumps(
            {
                "operator_cost_approved": True,
                "approved_by": "operator-e2e",
                "approved_at_utc": "2026-10-19T14:10:00Z",
                "max_seconds": 0.0,
                "max_usd": 15.0,
            }
        ),
        encoding="utf-8",
    )
    assert (
        campaign_main(
            [
                "freeze",
                "--campaign",
                campaign_id,
                "--approvals",
                str(bad_approvals_zero_sec),
                "--root",
                str(campaigns_root),
            ]
        )
        == 2
    )


def test_t5_remediation_local_http_server_production_except_qualify(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Preflight, estimate, freeze and collect on the production path (no runtime hooks) against a
    local HTTP server; qualify's successful run is the one hooked step (qualify_backend fixture).
    Production qualify is covered by tests/test_t3_rental_day_chain.py::test_production_qualify_on_the_fake_engine
    (renamed 2026-11-21; see the acceptance erratum)."""
    import io
    import shutil
    import threading
    import time
    import urllib.error
    import urllib.request
    from collections.abc import Mapping
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from paper1.nvidia_evidence import build_stage_manifest
    from paper1.nvidia_qualification import PINNED_BASE_IMAGE_DIGEST
    from paper1.vllm_admission import (
        PINNED_VLLM_COMMIT,
        PINNED_VLLM_MANIFEST_SHA256,
        PINNED_VLLM_VERSION,
    )

    server_counts = {"health": 0, "metrics": 0, "chat": 0}
    captured_chat_prompts: list[str] = []
    count_lock = threading.Lock()
    trace_lock = threading.Lock()
    m01_lock = threading.Lock()
    m01_pair: dict[str, dict[str, object]] = {}
    m01_server_barrier = threading.Barrier(2, timeout=0.5)
    m01_written_evt = threading.Event()

    adm_log_path = tmp_path / "condition-c-admission.jsonl"
    clock_domain_id = "host-monotonic:local-vllm"
    trace_state: dict[str, object] = {
        "seq": 0,
        "dec": 0,
        "next_ns": 0,
        "corrupt": False,
    }

    def _append_overlapped_pair_events(
        r0: Mapping[str, object],
        r1: Mapping[str, object],
    ) -> None:
        with trace_lock:
            seq = int(trace_state["seq"])  # type: ignore[arg-type]
            dec = int(trace_state["dec"])  # type: ignore[arg-type]
            base_ns = max(
                time.perf_counter_ns() + 1_000_000,
                int(trace_state["next_ns"]),  # type: ignore[arg-type]
            )
            id0, eng0, ext0 = str(r0["req_id"]), str(r0["eng_id"]), str(r0["resp_id"])
            id1, eng1, ext1 = str(r1["req_id"]), str(r1["eng_id"]), str(r1["resp_id"])
            dec_ms0 = float(r0["dec_ms"])  # type: ignore[arg-type]
            dec_ms1 = float(r1["dec_ms"])  # type: ignore[arg-type]
            fin0 = str(r0["fin_reason"])
            fin1 = str(r1["fin_reason"])

            q0 = base_ns
            sch0 = q0 + 10_000_000
            q1 = sch0 + 1_000_000
            sch1 = q1 + 10_000_000
            s0_ns = round((10.0 + dec_ms0) * 1_000_000.0)
            s1_ns = round((10.0 + dec_ms1) * 1_000_000.0)
            cmp0 = max(sch1 + 1_000_000, sch0 + s0_ns)
            cmp1 = max(cmp0 + 1_000_000, sch1 + s1_ns)

            evs = [
                {
                    "request_id": id0,
                    "engine_request_id": eng0,
                    "event_kind": "QUEUED",
                    "decision_id": None,
                    "monotonic_ns": q0,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [],
                    "waiting_ids": [eng0],
                    "preempted_ids": [],
                    "terminal_reason": None,
                    "external_request_id": ext0,
                    "native_queued_ns": q0,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": None,
                    "pre_finish_status": None,
                    "log_stats_enabled": True,
                    "event_seq": seq,
                },
                {
                    "request_id": id0,
                    "engine_request_id": eng0,
                    "event_kind": "FIRST_SCHEDULED",
                    "decision_id": f"dec-{dec + 1:06d}",
                    "monotonic_ns": sch0,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [eng0],
                    "waiting_ids": [],
                    "preempted_ids": [],
                    "terminal_reason": None,
                    "external_request_id": ext0,
                    "native_queued_ns": None,
                    "native_scheduled_ns": sch0,
                    "native_output_envelope_ns": None,
                    "pre_finish_status": None,
                    "log_stats_enabled": True,
                    "event_seq": seq + 1,
                },
                {
                    "request_id": id1,
                    "engine_request_id": eng1,
                    "event_kind": "QUEUED",
                    "decision_id": None,
                    "monotonic_ns": q1,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [eng0],
                    "waiting_ids": [eng1],
                    "preempted_ids": [],
                    "terminal_reason": None,
                    "external_request_id": ext1,
                    "native_queued_ns": q1,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": None,
                    "pre_finish_status": None,
                    "log_stats_enabled": True,
                    "event_seq": seq + 2,
                },
                {
                    "request_id": id1,
                    "engine_request_id": eng1,
                    "event_kind": "FIRST_SCHEDULED",
                    "decision_id": f"dec-{dec + 2:06d}",
                    "monotonic_ns": sch1,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [eng0, eng1],
                    "waiting_ids": [],
                    "preempted_ids": [],
                    "terminal_reason": None,
                    "external_request_id": ext1,
                    "native_queued_ns": None,
                    "native_scheduled_ns": sch1,
                    "native_output_envelope_ns": None,
                    "pre_finish_status": None,
                    "log_stats_enabled": True,
                    "event_seq": seq + 3,
                },
                {
                    "request_id": id0,
                    "engine_request_id": eng0,
                    "event_kind": "COMPLETED",
                    "decision_id": None,
                    "monotonic_ns": cmp0,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [eng1],
                    "waiting_ids": [],
                    "preempted_ids": [],
                    "terminal_reason": fin0,
                    "external_request_id": ext0,
                    "native_queued_ns": None,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": cmp0,
                    "pre_finish_status": "RUNNING",
                    "log_stats_enabled": True,
                    "event_seq": seq + 4,
                },
                {
                    "request_id": id1,
                    "engine_request_id": eng1,
                    "event_kind": "COMPLETED",
                    "decision_id": None,
                    "monotonic_ns": cmp1,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [],
                    "waiting_ids": [],
                    "preempted_ids": [],
                    "terminal_reason": fin1,
                    "external_request_id": ext1,
                    "native_queued_ns": None,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": cmp1,
                    "pre_finish_status": "RUNNING",
                    "log_stats_enabled": True,
                    "event_seq": seq + 5,
                },
            ]
            with adm_log_path.open("a", encoding="utf-8") as fh:
                for ev in evs:
                    fh.write(json.dumps(ev, sort_keys=True) + "\n")
            trace_state["seq"] = seq + 6
            trace_state["dec"] = dec + 2
            trace_state["next_ns"] = cmp1 + 1_000_000

    def _append_single_req_events(
        *,
        req_id: str,
        eng_id: str,
        resp_id: str,
        w_ms: float,
        ttft_ms: float,
        dec_ms: float,
        fin_reason: str,
    ) -> None:
        with trace_lock:
            seq = int(trace_state["seq"])  # type: ignore[arg-type]
            dec = int(trace_state["dec"])  # type: ignore[arg-type]
            base_ns = max(
                time.perf_counter_ns() + 1_000_000,
                int(trace_state["next_ns"]),  # type: ignore[arg-type]
            )
            q_ns = base_ns
            sch_ns = q_ns + round(w_ms * 1_000_000.0)
            cmp_ns = sch_ns + round((ttft_ms + dec_ms) * 1_000_000.0)
            if bool(trace_state.get("corrupt")):
                # Emit COMPLETED without FIRST_SCHEDULED to trigger ADMISSION_TRACE_INVALID
                bad_ev = {
                    "request_id": req_id,
                    "engine_request_id": eng_id,
                    "event_kind": "COMPLETED",
                    "decision_id": None,
                    "monotonic_ns": cmp_ns,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [],
                    "waiting_ids": [],
                    "preempted_ids": [],
                    "terminal_reason": fin_reason,
                    "external_request_id": resp_id,
                    "native_queued_ns": None,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": cmp_ns,
                    "pre_finish_status": "RUNNING",
                    "log_stats_enabled": True,
                    "event_seq": seq,
                }
                with adm_log_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(bad_ev, sort_keys=True) + "\n")
                trace_state["seq"] = seq + 1
                trace_state["next_ns"] = cmp_ns + 1_000_000
                return

            evs = [
                {
                    "request_id": req_id,
                    "engine_request_id": eng_id,
                    "event_kind": "QUEUED",
                    "decision_id": None,
                    "monotonic_ns": q_ns,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [],
                    "waiting_ids": [eng_id],
                    "preempted_ids": [],
                    "terminal_reason": None,
                    "external_request_id": resp_id,
                    "native_queued_ns": q_ns,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": None,
                    "pre_finish_status": None,
                    "log_stats_enabled": True,
                    "event_seq": seq,
                },
                {
                    "request_id": req_id,
                    "engine_request_id": eng_id,
                    "event_kind": "FIRST_SCHEDULED",
                    "decision_id": f"dec-{dec + 1:06d}",
                    "monotonic_ns": sch_ns,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [eng_id],
                    "waiting_ids": [],
                    "preempted_ids": [],
                    "terminal_reason": None,
                    "external_request_id": resp_id,
                    "native_queued_ns": None,
                    "native_scheduled_ns": sch_ns,
                    "native_output_envelope_ns": None,
                    "pre_finish_status": None,
                    "log_stats_enabled": True,
                    "event_seq": seq + 1,
                },
                {
                    "request_id": req_id,
                    "engine_request_id": eng_id,
                    "event_kind": "COMPLETED",
                    "decision_id": None,
                    "monotonic_ns": cmp_ns,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [],
                    "waiting_ids": [],
                    "preempted_ids": [],
                    "terminal_reason": fin_reason,
                    "external_request_id": resp_id,
                    "native_queued_ns": None,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": cmp_ns,
                    "pre_finish_status": "RUNNING",
                    "log_stats_enabled": True,
                    "event_seq": seq + 2,
                },
            ]
            with adm_log_path.open("a", encoding="utf-8") as fh:
                for ev in evs:
                    fh.write(json.dumps(ev, sort_keys=True) + "\n")
            trace_state["seq"] = seq + 3
            trace_state["dec"] = dec + 1
            trace_state["next_ns"] = cmp_ns + 1_000_000

    cap_metrics_state: dict[str, object] = {
        "active": False,
        "model": "main7b",
        "rate": 0.0,
        "poll_idx": 0,
    }
    warmup_pacing_state: dict[str, float] = {"origin_s": 0.0, "step": 0.0}
    r0_slot = threading.Semaphore(1)

    def _serve_http_request(
        method: str,
        path: str,
        body_bytes: bytes,
        headers: Mapping[str, str] | None = None,
    ) -> tuple[int, bytes]:
        if method == "GET" and path.startswith("/health"):
            with count_lock:
                server_counts["health"] += 1
            return 200, b'{"status":"ok"}\n'
        if method == "GET" and path.startswith("/metrics"):
            running_q = 0
            waiting_q = 0
            with count_lock:
                server_counts["metrics"] += 1
                if bool(cap_metrics_state.get("active")):
                    p_idx = int(cap_metrics_state["poll_idx"])  # type: ignore[arg-type]
                    cap_metrics_state["poll_idx"] = p_idx + 1
                    if p_idx + 1 >= 120:
                        cap_metrics_state["active"] = False
                    c_model = str(cap_metrics_state.get("model", "main7b"))
                    c_rate = float(cap_metrics_state.get("rate", 0.0))  # type: ignore[arg-type]
                    cap_limit = 10.0 if c_model == "main7b" else 20.0
                    drift = max(0.0, c_rate - cap_limit)
                    running_q = 1
                    waiting_q = round(drift * (p_idx + 0.5))
            return (
                200,
                (
                    f"# HELP vllm:num_requests_running Running requests\n"
                    f"vllm:num_requests_running {running_q}\n"
                    f"# HELP vllm:num_requests_waiting Waiting requests\n"
                    f"vllm:num_requests_waiting {waiting_q}\n"
                ).encode(),
            )
        if method == "GET" and path.startswith("/v1/models"):
            return (
                200,
                json.dumps(
                    {
                        "object": "list",
                        "data": [{"id": "main7b"}, {"id": "external3b"}],
                    }
                ).encode("utf-8"),
            )
        if method == "POST" and path.startswith("/v1/chat/completions"):
            req_json = json.loads(body_bytes.decode("utf-8"))
            msgs = req_json.get("messages") or []
            prompt_str = str(msgs[0].get("content", "")) if msgs else ""
            max_toks = int(req_json.get("max_tokens", 16))
            ignore_eos = bool(req_json.get("ignore_eos", False))
            hdrs = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
            req_id = hdrs.get("x-request-id", "")

            if req_id.startswith("warmup-") or "-warmup-" in req_id:
                with count_lock:
                    if req_id.endswith(("-a0000", "-warmup-00000", "-0")):
                        warmup_pacing_state["origin_s"] = time.monotonic()
                        warmup_pacing_state["step"] = 1.0
                    else:
                        if warmup_pacing_state["origin_s"] <= 0.0:
                            warmup_pacing_state["origin_s"] = time.monotonic()
                        warmup_pacing_state["step"] += 1.0
                    target_mono = (
                        warmup_pacing_state["origin_s"] + warmup_pacing_state["step"] * 0.006
                    )
                sleep_dur = target_mono - time.monotonic()
                if sleep_dur > 0.0:
                    time.sleep(sleep_dur)

            with count_lock:
                server_counts["chat"] += 1
                captured_chat_prompts.append(prompt_str)
                seq_num = server_counts["chat"]
                if req_id.startswith("cap-") and req_id.endswith("-0"):
                    parts = req_id.split("-")
                    if len(parts) >= 4:
                        cap_metrics_state["active"] = True
                        cap_metrics_state["model"] = parts[1]
                        cap_metrics_state["rate"] = float(parts[2])
                        cap_metrics_state["poll_idx"] = 0

            if ignore_eos:
                out_toks = max_toks
                fin_reason = "length"
            else:
                out_toks = min(max(1, max_toks - 1), 16 + (seq_num % 48))
                fin_reason = "stop"

            resp_id = f"chatcmpl-live-{seq_num}"
            eng_id = f"eng-live-{seq_num}"
            w_ms = 10.0
            ttft_ms = 10.0
            dec_ms = 50.0
            _e2e_ms = 80.0

            if req_id.startswith("qual-"):
                b_idx = 0
                for part in req_id.split("-"):
                    if part.startswith("b") and part[1:].isdigit():
                        b_idx = int(part[1:])
                        break
                base_ms = 100.0 + b_idx * 0.1
                cond_lat_ms = base_ms * (1.01 if "-C-b" in req_id else 1.00)
                dec_ms = cond_lat_ms - 30.0
                _e2e_ms = cond_lat_ms
            elif req_id.startswith("dlcal-"):
                tail = req_id.rsplit("-", 1)[-1]
                dl_idx = int(tail) if tail.isdigit() else seq_num
                base_lat = 100.0 if "main7b" in req_id else 50.0
                ttft_ms = 15.0
                dec_ms = base_lat + float(dl_idx % 400)
                _e2e_ms = w_ms + ttft_ms + dec_ms
            elif req_id.startswith("r0-"):
                # Emulate a one-slot engine so the closed-loop C16 R0 measures wall-clock
                # capacity (~10 rps main7b, ~20 rps external3b) like the metrics model below.
                with r0_slot:
                    time.sleep(0.1 if "main7b" in req_id else 0.05)
                w_ms = 5.0
                ttft_ms = 10.0
                if "external3b" in req_id:
                    dec_ms = 47.5
                    _e2e_ms = 62.5
                else:
                    dec_ms = 110.0
                    _e2e_ms = 125.0

            is_qual_pair = req_id.startswith("qual-") and req_id.endswith(("-m0", "-m1"))
            is_state_pair = req_id.startswith("state-req-") and req_id.endswith(("-0", "-1"))
            if is_qual_pair or is_state_pair:
                slot = "m0" if req_id.endswith(("-m0", "-0")) else "m1"
                emit_c = ("-C-b" in req_id) or is_state_pair
                if emit_c:
                    with m01_lock:
                        m01_pair[slot] = {
                            "req_id": req_id,
                            "eng_id": eng_id,
                            "resp_id": resp_id,
                            "dec_ms": dec_ms,
                            "fin_reason": fin_reason,
                        }
                try:
                    m01_server_barrier.wait()
                except threading.BrokenBarrierError:
                    pass
                if emit_c:
                    if slot == "m0":
                        with m01_lock:
                            r0_info = dict(m01_pair["m0"])
                            r1_info = dict(m01_pair["m1"])
                        _append_overlapped_pair_events(r0_info, r1_info)
                        m01_written_evt.set()
                    else:
                        m01_written_evt.wait(timeout=0.5)
                        m01_written_evt.clear()
            elif (
                (req_id.startswith("qual-") and "-C-b" in req_id and "-m" in req_id)
                or req_id.startswith("state-")
                or ("-req-" in req_id and not req_id.startswith("warmup-"))
            ):
                _append_single_req_events(
                    req_id=req_id,
                    eng_id=eng_id,
                    resp_id=resp_id,
                    w_ms=w_ms,
                    ttft_ms=ttft_ms,
                    dec_ms=dec_ms,
                    fin_reason=fin_reason,
                )

            chunk1 = {
                "id": resp_id,
                "object": "chat.completion.chunk",
                "model": req_json.get("model", "main7b"),
                "choices": [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": "tok"},
                        "finish_reason": None,
                    }
                ],
            }
            chunk2 = {
                "id": resp_id,
                "object": "chat.completion.chunk",
                "model": req_json.get("model", "main7b"),
                "choices": [
                    {
                        "index": 0,
                        "delta": {"content": "!"},
                        "finish_reason": fin_reason,
                    }
                ],
                "usage": {
                    "prompt_tokens": 64,
                    "completion_tokens": out_toks,
                    "total_tokens": 64 + out_toks,
                },
                "metrics": {  # vLLM 0.25.0 PerRequestTimingMetrics names (metric-names note M3)
                    "queue_time_ms": w_ms,
                    "time_to_first_token_ms": ttft_ms,
                    "generation_time_ms": dec_ms,
                },
            }
            sse_payload = (
                f"data: {json.dumps(chunk1)}\n\n"
                f"data: {json.dumps(chunk2)}\n\n"
                "data: [DONE]\n\n"
            ).encode()
            return 200, sse_payload
        return 404, b""

    class _LocalVllmHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            code, payload = _serve_http_request("GET", self.path, b"", dict(self.headers))
            self.send_response(code)
            self.end_headers()
            if payload:
                self.wfile.write(payload)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length)
            code, payload = _serve_http_request(
                "POST", self.path, raw_body, dict(self.headers)
            )
            self.send_response(code)
            if code == 200:
                if self.path.startswith("/v1/chat/completions"):
                    self.send_header("Content-Type", "text/event-stream")
                else:
                    self.send_header("Content-Type", "application/json")
            self.end_headers()
            if payload:
                self.wfile.write(payload)

    class _HighBacklogHTTPServer(ThreadingHTTPServer):
        request_queue_size = 128

    httpd: ThreadingHTTPServer | None = None
    port = 18089
    try:
        httpd = _HighBacklogHTTPServer(("127.0.0.1", 0), _LocalVllmHandler)
        port = httpd.server_address[1]
        srv_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        srv_thread.start()
    except OSError:
        httpd = None

    orig_urlopen = urllib.request.urlopen
    target_prefix = f"http://127.0.0.1:{port}"

    class _InProcessHttpResponse(io.BytesIO):
        def __init__(self, status: int, body: bytes) -> None:
            super().__init__(body)
            self.status = status

    def _sandbox_aware_urlopen(req: object, timeout: float | None = None) -> object:
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if httpd is not None:
            try:
                return orig_urlopen(req, timeout=timeout)
            except urllib.error.URLError as exc:
                if not isinstance(getattr(exc, "reason", None), PermissionError):
                    raise
        if not str(url).startswith(target_prefix):
            raise urllib.error.URLError("connection refused")
        path = str(url)[len(target_prefix) :] or "/"
        method = getattr(req, "get_method", lambda: "GET")()
        body = getattr(req, "data", None) or b""
        req_headers = (
            dict(req.header_items()) if hasattr(req, "header_items") else {}  # type: ignore[attr-defined]
        )
        code, payload = _serve_http_request(method, path, body, req_headers)
        if code != 200:
            raise urllib.error.HTTPError(str(url), code, "Not Found", {}, None)  # type: ignore[arg-type]
        return _InProcessHttpResponse(code, payload)

    monkeypatch.setattr(urllib.request, "urlopen", _sandbox_aware_urlopen)

    try:
        base_url = f"http://127.0.0.1:{port}/v1"
        campaign_id = "p1-nv-20261019T180000Z-live"
        campaigns_root = tmp_path / "campaigns"
        campaign_dir = campaigns_root / campaign_id
        manifest_dir = campaign_dir / "manifest"
        manifest_dir.mkdir(parents=True, exist_ok=True)

        sample_file = tmp_path / "tracked_live.txt"
        sample_file.write_text("tracked-live-v1\n", encoding="utf-8")
        sample_sha = hashlib.sha256(sample_file.read_bytes()).hexdigest()

        release_path = tmp_path / "release.json"
        release_payload = {
            "schema_version": "paper1-nvidia-release-v1",
            "release_id": "rel-live-v1",
            "image_digest": PINNED_BASE_IMAGE_DIGEST,
            "vllm_version": PINNED_VLLM_VERSION,
            "vllm_commit": PINNED_VLLM_COMMIT,
            "source_manifest_sha256": PINNED_VLLM_MANIFEST_SHA256,
            "patch_sha256": "a" * 64,
            "source_sha256": "b" * 64,
            "config_sha256": "1" * 64,
            "model_revisions": {"main7b": "rev7", "external3b": "rev3"},
            "file_digests": {"tracked_live.txt": sample_sha},
        }
        release_path.write_text(json.dumps(release_payload, indent=2), encoding="utf-8")

        config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
        first_run = expand_runs(config)[0]

        probe_outputs = {
            "uname -s": "Linux",
            "uname -m": "x86_64",
            "python": "3.12.9",
            "vcpu": "24",
            "ram_gb": "128.0",
            "free_disk_gb": "200.0",
            "ports": "22",
            "foreign-gpu-pids": "",
            "model-revisions": json.dumps({"main7b": "rev7", "external3b": "rev3"}),
            "image-digest": PINNED_BASE_IMAGE_DIGEST,
            "vllm-version": PINNED_VLLM_VERSION,
            "torch-version": "2.6.0+cu124",
            "cuda-runtime": "12.4",
            "nvidia-smi": (
                "driver_version=550.54.15\n"
                "gpu_count=1\n"
                "gpu_name=NVIDIA A100-SXM4-80GB\n"
                "gpu_uuid=GPU-1111\n"
                "memory_total_mib=81920\n"
                "mig_mode=Disabled\n"
                "temperature_c=41.0\n"
            ),
            "vllm --help=all": (
                "--served-model-name --dtype --tensor-parallel-size --pipeline-parallel-size "
                "--max-model-len --max-num-seqs --max-num-batched-tokens --gpu-memory-utilization "
                "--kv-cache-dtype --scheduling-policy --no-async-scheduling --enable-chunked-prefill "
                "--no-enable-prefix-caching --generation-config --seed --enable-per-request-metrics"
            ),
            "serving-config": "vllm serve --scheduling-policy fcfs --max-model-len 8192",
            "log-excerpt": "INFO vllm ready",
        }

        # 0a. Verify preflight fails closed (rc == 2) when runtime-config points to an unreachable server
        (manifest_dir / "runtime-config.json").write_text(
            json.dumps({"base_url": "http://127.0.0.1:1/v1"}),
            encoding="utf-8",
        )
        assert (
            campaign_main(
                [
                    "preflight",
                    "--release",
                    str(release_path),
                    "--campaign",
                    campaign_id,
                    "--root",
                    str(campaigns_root),
                ]
            )
            == 2
        )

        # 0b. [P1-B] Verify preflight fails closed (rc == 2) if runtime-config.json contains probe_outputs
        (manifest_dir / "runtime-config.json").write_text(
            json.dumps({"base_url": base_url, "probe_outputs": probe_outputs}),
            encoding="utf-8",
        )
        assert (
            campaign_main(
                [
                    "preflight",
                    "--release",
                    str(release_path),
                    "--campaign",
                    campaign_id,
                    "--root",
                    str(campaigns_root),
                ]
            )
            == 2
        )

        # 0c. [P1-C / P1-A] Verify preflight fails closed (rc == 2) if runtime-config.json attempts
        # require_persistent_mount=false, proc_mounts_path, or running_container_image_digest
        for forbidden_cfg in (
            {"base_url": base_url, "require_persistent_mount": False},
            {"base_url": base_url, "proc_mounts_path": str(tmp_path / "fake_mounts")},
            {"base_url": base_url, "running_container_image_digest": "sha256:" + "c" * 64},
        ):
            (manifest_dir / "runtime-config.json").write_text(
                json.dumps(forbidden_cfg),
                encoding="utf-8",
            )
            assert (
                campaign_main(
                    [
                        "preflight",
                        "--release",
                        str(release_path),
                        "--campaign",
                        campaign_id,
                        "--root",
                        str(campaigns_root),
                    ]
                )
                == 2
            )

        # Write production runtime-config.json pointing to the live local HTTP server (no probe_outputs)
        runtime_cfg: dict[str, object] = {
            "base_url": base_url,
            "clock_domain_id": clock_domain_id,
            "client_clock_domain_id": clock_domain_id,
            "c_admission_log_path": str(adm_log_path),
            "r0_probe_requests": 8,
            "r0_max_requests": 8,
            "r0_warmup_s": 0.0,
            "poisson_probe_requests": 8,
            "deadline_cal_time_scale": 0.002,
            "allow_compressed_calibration_time": True,
            "outstanding_cap": 1024,
            "run_ids": [first_run.run_id],
            "attempt_budget_override": 2,
            "completion_target_override": 2,
            "skeletons": [
                {
                    "run_id": "E3-rho040-s11",
                    "model_id": "main7b",
                    "stage": "E3",
                    "rho_nominal": 0.40,
                    "unit_arrival_offsets_s": [0.1, 0.2, 0.3, 0.4],
                    "skeleton_sha256": "a" * 64,
                }
            ],
            "workload_bundles": {
                "cap_cal": [
                    {
                        "prompt_id": f"cap-cal-{i}",
                        "prompt_text": f"CAP-CAL MIX1 prompt {i}",
                        "input_tokens": mark[0],
                        "output_tokens_max": mark[1],
                        "generation_mode": "NATURAL_EOS",
                        "split": "TRAIN",
                    }
                    for i, mark in enumerate(((64, 32), (256, 128), (1024, 256), (4096, 512)))
                ],
                first_run.run_id: [
                    {
                        "request_id": f"{first_run.run_id}-req-0",
                        "prompt_id": "live-prompt-0",
                        "prompt_text": "Live production bound prompt zero",
                        "input_tokens": 64,
                        "output_tokens_max": int(first_run.output_max_tokens or 16),
                        "generation_mode": first_run.generation_mode.value,
                    },
                    {
                        "request_id": f"{first_run.run_id}-req-1",
                        "prompt_id": "live-prompt-1",
                        "prompt_text": "Live production bound prompt one",
                        "input_tokens": 64,
                        "output_tokens_max": int(first_run.output_max_tokens or 16),
                        "generation_mode": first_run.generation_mode.value,
                    },
                ]
            },
        }
        (manifest_dir / "runtime-config.json").write_text(
            json.dumps(runtime_cfg, indent=2),
            encoding="utf-8",
        )

        # 1. preflight with runtime_hooks=None (system probe runner monkeypatched in test fixture)
        monkeypatch.setattr(
            "paper1.nvidia_qualification.make_system_probe_runner",
            lambda **_kwargs: (lambda cmd: str(probe_outputs.get(cmd, ""))),
        )
        rc_pf = campaign_main(
            [
                "preflight",
                "--release",
                str(release_path),
                "--campaign",
                campaign_id,
                "--root",
                str(campaigns_root),
            ]
        )
        assert rc_pf == 0
        pf_json = json.loads((campaign_dir / "preflight.json").read_text(encoding="utf-8"))
        runtime_sha = str(pf_json["evidence_sha256"])

        # 2a. qualify with runtime_hooks=None fails closed when source_manifests are missing
        qual_stage_manifest = build_stage_manifest(
            campaign_id=campaign_id,
            stage_scope="qualify",
            source_sha256="b" * 64,
            config_sha256="1" * 64,
            runtime_sha256=runtime_sha,
            max_seconds=1800.0,
            max_usd=10.0,
        )
        qual_auth_path = tmp_path / "qual-auth-live.json"
        qual_auth_path.write_text(
            json.dumps({**qual_stage_manifest, "run_scope": campaign_id}, indent=2),
            encoding="utf-8",
        )
        assert (
            campaign_main(
                [
                    "qualify",
                    "--campaign",
                    campaign_id,
                    "--root",
                    str(campaigns_root),
                    "--authorization",
                    str(qual_auth_path),
                ]
            )
            == 2
        )

        # 2b. Counterexample: non-zero Condition B collector events fail closed during qualify
        b_adm_log_path = tmp_path / "b-admission-trace.jsonl"
        b_adm_log_path.write_text(
            json.dumps(
                {
                    "request_id": "qual-main7b-burst4-B-b0-m0",
                    "engine_request_id": "eng-b-leak",
                    "event_kind": "QUEUED",
                    "decision_id": None,
                    "monotonic_ns": 1000,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [],
                    "waiting_ids": ["eng-b-leak"],
                    "preempted_ids": [],
                    "terminal_reason": None,
                    "external_request_id": "chatcmpl-eng-b-leak",
                    "native_queued_ns": 1000,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": None,
                    "pre_finish_status": None,
                    "log_stats_enabled": True,
                    "event_seq": 0,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        runtime_cfg["a_source_manifest"] = {"core.py": "a" * 64}
        runtime_cfg["b_source_manifest"] = {"core.py": "b" * 64}
        runtime_cfg["c_source_manifest"] = {"core.py": "b" * 64}
        runtime_cfg["b_admission_log_path"] = str(b_adm_log_path)
        (manifest_dir / "runtime-config.json").write_text(
            json.dumps(runtime_cfg, indent=2),
            encoding="utf-8",
        )
        assert (
            campaign_main(
                [
                    "qualify",
                    "--campaign",
                    campaign_id,
                    "--root",
                    str(campaigns_root),
                    "--authorization",
                    str(qual_auth_path),
                ]
            )
            == 2
        )
        (campaigns_root / ".consumed-authorizations.json").unlink(missing_ok=True)
        (campaign_dir / "qualification.json").unlink(missing_ok=True)
        shutil.rmtree(campaign_dir / "qualification", ignore_errors=True)
        b_adm_log_path.write_text("", encoding="utf-8")
        adm_log_path.write_text("", encoding="utf-8")
        trace_state["seq"] = 0
        trace_state["dec"] = 0
        trace_state["next_ns"] = 0

        # 2c. Clean Condition B log; qualify succeeds. The ONE hooked step (review 2026-11-21): real
        # vLLM sends no end-to-end time, so production qualify measures client timestamps, and this
        # in-process server is too noisy for the signed 5 % A/B/C gates. Production qualify is
        # covered by tests/test_t3_rental_day_chain.py::test_production_qualify_on_the_fake_engine. 2a and 2b above still run qualify's production path (both refused).
        from paper1.nvidia_qualification import make_overhead_fixture

        rc_qual = campaign_main(
            [
                "qualify",
                "--campaign",
                campaign_id,
                "--root",
                str(campaigns_root),
                "--authorization",
                str(qual_auth_path),
            ],
            runtime_hooks={"qualify_backend": make_overhead_fixture(cb_ratio=1.01, ba_ratio=1.00).backend},
        )
        assert rc_qual == 0
        qual_json = json.loads((campaign_dir / "qualification.json").read_text(encoding="utf-8"))
        assert qual_json["main_allowed"] is True

        # 3. estimate with runtime_hooks=None
        est_stage_manifest = build_stage_manifest(
            campaign_id=campaign_id,
            stage_scope="estimate",
            source_sha256="b" * 64,
            config_sha256="1" * 64,
            runtime_sha256=runtime_sha,
            max_seconds=3600.0,
            max_usd=15.0,
        )
        est_auth_path = tmp_path / "est-auth-live.json"
        est_auth_path.write_text(
            json.dumps({**est_stage_manifest, "run_scope": campaign_id}, indent=2),
            encoding="utf-8",
        )
        rc_est = campaign_main(
            [
                "estimate",
                "--campaign",
                campaign_id,
                "--root",
                str(campaigns_root),
                "--authorization",
                str(est_auth_path),
            ]
        )
        assert rc_est == 0
        assert (campaign_dir / "estimate.json").is_file()

        # 4. freeze with runtime_hooks=None bound to candidate manifest_sha256
        base_approvals_live = {
            "operator_cost_approved": True,
            "researcher_approval": "sig-researcher-live",
            "supervisor_approval": "sig-supervisor-live",
            "max_seconds": 3600.0,
            "max_usd": 50.0,
        }
        candidate_manifest_live, _, _ = prepare_candidate_main_manifest(
            campaign_dir,
            campaign_id=campaign_id,
            max_seconds=3600.0,
            max_usd=50.0,
            operator_cost_approved=True,
            persist_schedules=False,
        )
        approvals_in = tmp_path / "approvals-live.json"
        approvals_in.write_text(
            json.dumps(
                {
                    **base_approvals_live,
                    "manifest_sha256": str(candidate_manifest_live["manifest_sha256"]),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        rc_freeze = campaign_main(
            [
                "freeze",
                "--campaign",
                campaign_id,
                "--approvals",
                str(approvals_in),
                "--root",
                str(campaigns_root),
            ]
        )
        assert rc_freeze == 0
        main_manifest_path = campaign_dir / "main.json"
        assert main_manifest_path.is_file()

        # 5. collect with runtime_hooks=None (runs real 200-request streaming warmup + 2 measurement requests)
        rc_collect = campaign_main(
            [
                "collect",
                "--campaign",
                campaign_id,
                "--manifest",
                str(main_manifest_path),
                "--root",
                str(campaigns_root),
            ]
        )
        assert rc_collect == 0
        assert server_counts["health"] >= 3
        assert server_counts["metrics"] >= 10
        assert server_counts["chat"] >= 1000
        assert captured_chat_prompts.count("Live production bound prompt zero") >= 101
        assert captured_chat_prompts.count("Live production bound prompt one") >= 101
        assert "Live production bound prompt zero [warmup-req-0]" not in captured_chat_prompts

        obs_path = campaign_dir / "raw" / first_run.run_id / "observations.json"
        if not obs_path.is_file():
            obs_path = campaign_dir / "sealed-final" / first_run.run_id / "observations.json"
        assert obs_path.is_file()
        obs_payload = json.loads(obs_path.read_text(encoding="utf-8"))
        assert obs_payload["status"] == "COMPLETE"
        req_rows = obs_payload.get("request_rows") or []
        assert len(req_rows) == 2
        for row in req_rows:
            assert row["state_qualified"] is True
            assert row["C_adm"] is not None
            assert row["Q_adm"] is not None

        # 6. Counterexample: corrupted/invalid Condition C admission trace during collect fails closed (rc == 2)
        shutil.rmtree(obs_path.parent, ignore_errors=True)
        shutil.rmtree(campaign_dir / "runs" / first_run.run_id, ignore_errors=True)
        (campaign_dir / "manifest" / "campaign-ledger.json").unlink(missing_ok=True)
        (campaigns_root / ".consumed-authorizations.json").unlink(missing_ok=True)
        adm_log_path.write_text("", encoding="utf-8")
        trace_state["seq"] = 0
        trace_state["corrupt"] = True

        rc_collect_bad = campaign_main(
            [
                "collect",
                "--campaign",
                campaign_id,
                "--manifest",
                str(main_manifest_path),
                "--root",
                str(campaigns_root),
            ]
        )
        assert rc_collect_bad == 2
        bad_obs_payload = json.loads(obs_path.read_text(encoding="utf-8"))
        assert bad_obs_payload["status"] == "FAILED"
        bad_ledger = json.loads(
            (campaign_dir / "manifest" / "campaign-ledger.json").read_text(encoding="utf-8")
        )
        assert bad_ledger["runs"][first_run.run_id]["status"] == "FAILED"
        assert bad_ledger["runs"][first_run.run_id]["reason"] == "ADMISSION_TRACE_INVALID"
    finally:
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()


def test_t5_cli_end_to_end_production_except_qualify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Preflight, estimate, freeze and collect on the production path (no runtime hooks) against a
    local HTTP server; qualify's successful run is the one hooked step (qualify_backend fixture).
    Production qualify is covered by tests/test_t3_rental_day_chain.py::test_production_qualify_on_the_fake_engine
    (renamed 2026-11-21; see the acceptance erratum)."""
    from paper1.nvidia_commands import (
        _read_admission_events_from_disk,
        _resolve_explicit_client_clock_domain_id,
        _resolve_model_base_url,
    )
    from paper1.vllm_admission import VllmAdmissionCollector, collector_receipt_path

    # Verify client_clock_domain_id is never spoofed from engine clock_domain_id
    assert _resolve_explicit_client_clock_domain_id({"clock_domain_id": "eng-dom-1"}) is None
    assert (
        _resolve_explicit_client_clock_domain_id(
            {"clock_domain_id": "eng-dom-1", "client_clock_domain_id": "cli-dom-1"}
        )
        == "cli-dom-1"
    )

    # Verify condition-specific URL resolution and condition_switch_hook invocation
    switched: list[tuple[str, str]] = []
    cfg_cond = {
        "condition_urls": {
            "main7b": {"A": "http://127.0.0.1:18001/v1", "C": "http://127.0.0.1:18003/v1"}
        },
        "condition_switch_hook": lambda m, c: switched.append((m, c)),
    }
    assert (
        _resolve_model_base_url(cfg_cond, "main7b", "C")
        == "http://127.0.0.1:18003/v1"
    )
    assert switched == [("main7b", "C")]

    # Verify per-run c_admission_log_dir with and without collector receipt (.receipt.json)
    log_dir = tmp_path / "per-run-adm"
    log_dir.mkdir(parents=True, exist_ok=True)
    run_trace = log_dir / "E1-run-01.jsonl"
    collector = VllmAdmissionCollector(
        clock_domain_id="host-monotonic:test",
        enabled=True,
        log_path=run_trace,
        auto_start_writer=True,
    )
    collector.record_queued(
        request_id="E1-run-01-req-0",
        engine_request_id="eng-r0",
        external_request_id="chatcmpl-r0",
        running_ids=(),
        waiting_ids=("eng-r0",),
        monotonic_ns=1000,
        native_queued_ns=1000,
        log_stats_enabled=True,
    )
    assert collector.wait_for_writer(timeout_s=2.0)
    # Without receipt (.receipt.json absent): reads via allow_incomplete=True
    evs_no_receipt = _read_admission_events_from_disk(
        {"c_admission_log_dir": str(log_dir)},
        tmp_path,
        run_id="E1-run-01",
    )
    assert len(evs_no_receipt) == 1
    assert evs_no_receipt[0].request_id == "E1-run-01-req-0"

    # Close collector to write .receipt.json and verify strict receipt validation
    collector.close()
    receipt_file = collector_receipt_path(run_trace)
    assert receipt_file.is_file()
    evs_with_receipt = _read_admission_events_from_disk(
        {"c_admission_log_dir": str(log_dir)},
        tmp_path,
        run_id="E1-run-01",
    )
    assert len(evs_with_receipt) == 1

    # Tamper with receipt trace_sha256 -> fails closed when receipt is present
    bad_rec = json.loads(receipt_file.read_text(encoding="utf-8"))
    bad_rec["trace_sha256"] = "0" * 64
    receipt_file.write_text(json.dumps(bad_rec), encoding="utf-8")
    with pytest.raises(ValueError, match="not complete/healthy"):
        _read_admission_events_from_disk(
            {"c_admission_log_dir": str(log_dir)},
            tmp_path,
            run_id="E1-run-01",
        )

    test_t5_remediation_local_http_server_production_except_qualify(
        tmp_path / "live_e2e", monkeypatch
    )

