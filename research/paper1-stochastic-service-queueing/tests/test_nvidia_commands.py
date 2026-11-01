from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from paper1.nvidia_calibration import (
    DeadlineCalibrationRun,
    ProbeObservation,
)
from paper1.nvidia_commands import (
    _build_production_estimate_probes,
    _build_production_qualify_probes,
    _LiveCapProbe,
    _resolve_model_base_url,
    _run_estimate_cmd,
)
from paper1.nvidia_runtime import NvidiaRuntime
from tests.operator_workflow_fixtures import (
    PREPARE_INPUTS_SCRIPT,
    OperatorWorkflowFixture,
)
from tests.test_nvidia_evidence import _build_valid_upstream_and_main_manifest


class MockSingleGpuLifecycleHarness:
    """Mock lifecycle manager tracking condition/model transitions and quiescence."""

    def __init__(self, port: int = 8000) -> None:
        self.port = port
        self.active_condition: str | None = None
        self.active_model: str | None = None
        self.running_processes: list[str] = []
        self.transition_log: list[str] = []
        self.drained_count = 0
        self.stopped_count = 0

    def switch_condition(self, condition: str, model_id: str = "main7b") -> str:
        self.active_condition = condition
        self.active_model = model_id
        proc_name = f"{model_id}-{condition}"
        if self.running_processes:
            prev = self.running_processes.pop()
            self.transition_log.append(f"quiesce_and_drain server={prev}")
            self.transition_log.append(f"stop_sigterm server={prev}")
        self.running_processes.append(proc_name)
        self.transition_log.append(f"start server={proc_name}")
        return f"http://127.0.0.1:{self.port}/v1"

    def switch_model(self, model_id: str) -> str:
        cond = self.active_condition or "C"
        self.active_condition = cond
        self.active_model = model_id
        proc_name = f"{model_id}-{cond}"
        if self.running_processes:
            prev = self.running_processes.pop()
            self.transition_log.append(f"quiesce_and_drain server={prev}")
            self.transition_log.append(f"stop_sigterm server={prev}")
        self.running_processes.append(proc_name)
        self.transition_log.append(f"start server={proc_name}")
        return f"http://127.0.0.1:{self.port}/v1"

    def drain_and_stop(self) -> None:
        self.drained_count += 1
        if self.running_processes:
            prev = self.running_processes.pop()
            self.transition_log.append(f"quiesce_and_drain server={prev}")
            self.transition_log.append(f"stop_sigterm server={prev}")
        self.stopped_count += 1


@pytest.fixture
def workflow_fixture(tmp_path: Path) -> OperatorWorkflowFixture:
    return OperatorWorkflowFixture(tmp_path)


def test_qualify_probes_no_upfront_health_check() -> None:
    """Requirement R3: Qualification probe builder must not perform up-front dual-model health checks against offline endpoints."""
    offline_cfg = {
        "base_url": "http://127.0.0.1:59999/v1",
        "clock_domain_id": "clk-test",
    }
    # Port 59999 is offline. Probe building must succeed without attempting connections.
    probes = _build_production_qualify_probes(offline_cfg)
    assert probes is not None, "Expected tuple of probes, got None"
    overhead_probe, e0_probe, state_probe = probes
    assert callable(overhead_probe)
    assert callable(e0_probe)
    assert callable(state_probe)


def test_qualify_single_gpu_dynamic_lifecycle_transitions() -> None:
    """Requirement R3: Qualification overhead probe dynamically drives single-GPU condition switching across A, B, and C."""
    mock_lifecycle = MockSingleGpuLifecycleHarness(port=8000)
    rt_cfg = {
        "lifecycle_manager": mock_lifecycle,
        "clock_domain_id": "clk-test",
    }

    url_a = _resolve_model_base_url(rt_cfg, "main7b", condition="A")
    assert url_a == "http://127.0.0.1:8000/v1"
    assert mock_lifecycle.active_condition == "A"
    assert mock_lifecycle.running_processes == ["main7b-A"]

    url_b = _resolve_model_base_url(rt_cfg, "main7b", condition="B")
    assert url_b == "http://127.0.0.1:8000/v1"
    assert mock_lifecycle.active_condition == "B"
    assert mock_lifecycle.running_processes == ["main7b-B"]

    url_c = _resolve_model_base_url(rt_cfg, "main7b", condition="C")
    assert url_c == "http://127.0.0.1:8000/v1"
    assert mock_lifecycle.active_condition == "C"
    assert mock_lifecycle.running_processes == ["main7b-C"]

    assert any("quiesce_and_drain server=main7b-A" in msg for msg in mock_lifecycle.transition_log)
    assert any("quiesce_and_drain server=main7b-B" in msg for msg in mock_lifecycle.transition_log)
    assert any("start server=main7b-C" in msg for msg in mock_lifecycle.transition_log)


def test_estimate_probes_no_upfront_health_check() -> None:
    """Requirement R3: Estimate probe builder must not require up-front health checks against offline endpoints."""
    offline_cfg = {
        "base_url": "http://127.0.0.1:59999/v1",
        "poisson_max_workers": 16,
    }
    probes = _build_production_estimate_probes(offline_cfg)
    assert probes is not None, "Expected tuple of estimate probes, got None"
    cap_runners, dl_probes = probes
    assert "main7b" in cap_runners and "external3b" in cap_runners
    assert "main7b" in dl_probes and "external3b" in dl_probes
    assert isinstance(cap_runners["main7b"], _LiveCapProbe)
    assert isinstance(cap_runners["external3b"], _LiveCapProbe)


def test_estimate_single_gpu_model_switching(workflow_fixture: OperatorWorkflowFixture) -> None:
    """Requirement R3: _run_estimate_cmd switches single-GPU servers cleanly between main7b and external3b."""
    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    helper_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper_mod)

    qual_prep = workflow_fixture.run_input_script("stage", scope="qualify")
    helper_mod.install_active_stage_manifest(
        workflow_fixture.campaign,
        campaign_id=workflow_fixture.campaign_id,
        stage_scope="qualify",
        candidate_stage_manifest=qual_prep / "stage-manifest.json",
    )
    workflow_fixture.seed_qualification_and_calibration()

    est_prep = workflow_fixture.run_input_script("stage", scope="estimate")
    est_auth = workflow_fixture.tmp_path / "est-auth.json"
    est_auth_payload = json.loads(
        (est_prep / "authorization.request.json").read_text(encoding="utf-8")
    )
    est_auth_payload["schema_version"] = "paper1-nvidia-authorization-v1"
    est_auth_payload["request_status"] = "HUMAN_APPROVED_OFFLINE_FIXTURE"
    est_auth_payload["evidence_kind"] = "OFFLINE_FIXTURE"
    est_auth.write_text(json.dumps(est_auth_payload, indent=2) + "\n", encoding="utf-8")

    helper_mod.install_active_stage_manifest(
        workflow_fixture.campaign,
        campaign_id=workflow_fixture.campaign_id,
        stage_scope="estimate",
        candidate_stage_manifest=est_prep / "stage-manifest.json",
    )

    class MockCapRunner:
        def __init__(self, model_id: str) -> None:
            self.model_id = model_id
            self.base_url = "http://127.0.0.1:8000/v1"

        def set_base_url(self, url: str) -> None:
            self.base_url = url

        def measure_closed_loop_r0(self) -> float:
            return 10.0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            if rate_rps <= 10.0 * 1.25:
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

    mock_lifecycle = MockSingleGpuLifecycleHarness(port=8000)
    runners = {
        "main7b": MockCapRunner("main7b"),
        "external3b": MockCapRunner("external3b"),
    }
    deadlines = {
        "main7b": DeadlineCalibrationRun(
            model_id="main7b",
            stage="DEADLINE-CAL",
            seed=101,
            attempted_requests=10,
            completed_requests=10,
            engine_total_ms=(10.0, 20.0),
            source_sha256=workflow_fixture.source_sha256,
        ),
        "external3b": DeadlineCalibrationRun(
            model_id="external3b",
            stage="DEADLINE-CAL",
            seed=101,
            attempted_requests=10,
            completed_requests=10,
            engine_total_ms=(5.0, 10.0),
            source_sha256=workflow_fixture.source_sha256,
        ),
    }

    parser = argparse.ArgumentParser()
    parser.add_argument("--campaign", default=workflow_fixture.campaign_id)
    parser.add_argument("--root", default=str(workflow_fixture.root))
    parser.add_argument("--authorization", type=Path, default=est_auth)
    args = parser.parse_args([])

    with patch("paper1.nvidia_commands._check_http_health", return_value=True):
        rc = _run_estimate_cmd(
            args,
            runtime_hooks={
                "capacity_runners": runners,
                "deadline_calibrations": deadlines,
                "lifecycle_manager": mock_lifecycle,
                "skeletons": [
                    {
                        "run_id": "r1",
                        "model_id": "main7b",
                        "stage": "S1",
                        "rho_nominal": 0.5,
                        "unit_arrival_offsets_s": [0.1, 0.2],
                        "skeleton_sha256": "a" * 64,
                    }
                ],
            },
        )

    assert rc == 0, f"Expected _run_estimate_cmd to succeed with 0, got {rc}"
    assert "start server=main7b-C" in mock_lifecycle.transition_log
    assert "start server=external3b-C" in mock_lifecycle.transition_log
    assert mock_lifecycle.drained_count >= 1, "Expected drain_and_stop to be called after estimation"
    assert len(mock_lifecycle.running_processes) == 0, "No server process should remain active after estimation"


def test_collect_lifecycle_model_restart(workflow_fixture: OperatorWorkflowFixture) -> None:
    """Requirement R3: Collect wires server_starter to lifecycle manager and dynamically updates stream backend model."""
    mock_lifecycle = MockSingleGpuLifecycleHarness(port=8000)

    class DummyBackend:
        def __init__(self, model: str) -> None:
            self.model = model

    stream_backend = DummyBackend("main7b")
    starter_calls: list[str] = []

    def starter(model_id: str, *args: Any, **kwargs: Any) -> str:
        starter_calls.append(model_id)
        return mock_lifecycle.switch_model(model_id)

    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        workflow_fixture.campaign_id
    )
    runtime = NvidiaRuntime(
        campaign_id=workflow_fixture.campaign_id,
        campaign_dir=workflow_fixture.campaign,
        release_manifest=json.loads(workflow_fixture.release_path.read_text(encoding="utf-8")),
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization={
            "schema_version": "paper1-nvidia-authorization-v1",
            "campaign_id": workflow_fixture.campaign_id,
            "run_scope": workflow_fixture.campaign_id,
            "max_seconds": 3600.0,
            "max_usd": 10.0,
            "hourly_rate_usd": 1.99,
            "authorization_sha256": "a" * 64,
            "manifest_sha256": main_manifest["manifest_sha256"],
        },
        stage_scope="main",
        stream_backend=stream_backend,
        server_starter=starter,
    )

    # Calling restart_server must invoke starter and update _stream_backend.model
    runtime.restart_server("external3b", replicate_seed=11)
    assert starter_calls == ["external3b"]
    assert mock_lifecycle.active_model == "external3b"
    assert stream_backend.model == "external3b"

    runtime.restart_server("main7b", replicate_seed=12)
    assert starter_calls == ["external3b", "main7b"]
    assert mock_lifecycle.active_model == "main7b"
    assert stream_backend.model == "main7b"


def test_prompt_convergence_and_recycled_warmup_resolution() -> None:
    """Requirement R3: Prompt recycling maintains canonical request ID f'{run_id}-warmup-{req_idx:05d}' without '-r{req_idx}' suffix."""
    run_id = "test-camp-main7b-RHO040-seed11"
    bank = [
        {
            "id": f"prompt-{i:03d}",
            "prompt_text": f"Research prompt contents {i}",
            "input_tokens": 64,
            "output_tokens_max": 32,
        }
        for i in range(10)
    ]
    bundles = {f"bundle-{run_id}": bank}

    class DummyRuntime:
        def __init__(self, b: dict[str, Any]) -> None:
            self._workload_bundles = b
            self._concrete_schedules = {}

    runtime = DummyRuntime(bundles)
    plan_dict = {
        "run_id": run_id,
        "bundle_id": f"bundle-{run_id}",
        "generation_mode": "FIXED_LENGTH",
        "input_tokens": 64,
        "output_tokens_max": 32,
    }

    # Test initial inventory (req_idx < 10)
    prompt_0 = NvidiaRuntime._resolve_workload_prompt(
        runtime,  # type: ignore[arg-type]
        plan_dict,
        0,
        phase="WARMUP",
    )
    assert prompt_0["request_id"] == f"{run_id}-warmup-00000"

    # Test recycled inventory (req_idx = 25 >= 10)
    prompt_25 = NvidiaRuntime._resolve_workload_prompt(
        runtime,  # type: ignore[arg-type]
        plan_dict,
        25,
        phase="WARMUP",
    )
    assert prompt_25["request_id"] == f"{run_id}-warmup-00025"
    assert not prompt_25["request_id"].endswith("-r25"), "Recycled prompt request_id must not have divergent suffix"
    assert prompt_25["prompt_id"] == "prompt-005"  # 25 % 10 = 5

    # Verify warmup schedule row matching
    sched_entries = [
        {"request_id": f"{run_id}-warmup-{idx:05d}", "planned_offset_s": idx * 0.1}
        for idx in range(30)
    ]
    for idx, row in enumerate(sched_entries):
        resolved = NvidiaRuntime._resolve_workload_prompt(
            runtime,  # type: ignore[arg-type]
            plan_dict,
            idx,
            phase="WARMUP",
        )
        assert resolved["request_id"] == row["request_id"]


def test_estimate_cmd_instantiates_production_lifecycle_manager_from_json_config(
    workflow_fixture: OperatorWorkflowFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify _run_estimate_cmd instantiates SingleGpuServerLifecycleManager from pure JSON runtime-config.json without callable hooks."""
    import time

    from paper1.backends.openai_stream import OpenAIStreamingBackend
    from paper1.records import RequestStatus
    from paper1.workload import RequestSpec

    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    helper_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper_mod)

    qual_prep = workflow_fixture.run_input_script("stage", scope="qualify")
    helper_mod.install_active_stage_manifest(
        workflow_fixture.campaign,
        campaign_id=workflow_fixture.campaign_id,
        stage_scope="qualify",
        candidate_stage_manifest=qual_prep / "stage-manifest.json",
    )
    workflow_fixture.seed_qualification_and_calibration()

    est_prep = workflow_fixture.run_input_script("stage", scope="estimate")
    est_auth = workflow_fixture.tmp_path / "est-auth-json.json"
    est_auth_payload = json.loads(
        (est_prep / "authorization.request.json").read_text(encoding="utf-8")
    )
    est_auth_payload["schema_version"] = "paper1-nvidia-authorization-v1"
    est_auth_payload["request_status"] = "HUMAN_APPROVED_OFFLINE_FIXTURE"
    est_auth_payload["evidence_kind"] = "OFFLINE_FIXTURE"
    est_auth.write_text(json.dumps(est_auth_payload, indent=2) + "\n", encoding="utf-8")

    helper_mod.install_active_stage_manifest(
        workflow_fixture.campaign,
        campaign_id=workflow_fixture.campaign_id,
        stage_scope="estimate",
        candidate_stage_manifest=est_prep / "stage-manifest.json",
    )

    # Write pure JSON runtime-config.json on disk (no Python callables!)
    wl_dir = workflow_fixture.campaign / "workload"
    wl_dir.mkdir(parents=True, exist_ok=True)
    prompt_file = wl_dir / "prompts.jsonl"
    prompt_file.write_text(
        json.dumps(
            {
                "id": "p-001",
                "prompt_text": "Test prompt for CLI JSON lifecycle",
                "input_tokens": 16,
                "output_tokens_max": 16,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    skel_path = workflow_fixture.campaign / "manifest" / "skeletons.json"
    skel_path.write_text(
        json.dumps(
            [
                {
                    "run_id": "nvidia-campaign-v1-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11",
                    "model_id": "main7b",
                    "stage": "OPEN-DEV",
                    "rho_nominal": 0.40,
                    "unit_arrival_offsets_s": [0.1, 0.2],
                    "skeleton_sha256": "a" * 64,
                }
            ],
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    rt_cfg_json = {
        "schema_version": "paper1-nvidia-runtime-config-v1",
        "campaign_id": workflow_fixture.campaign_id,
        "workload_dir": str(wl_dir),
        "warmup_schedule_dir": str(wl_dir),
        "skeletons_path": "manifest/skeletons.json",
        "source_manifests_path": "manifest/source-manifests.json",
        "admission_log_dir": str(workflow_fixture.campaign / "logs" / "admission"),
        "single_gpu_lifecycle": True,
        "port": 18081,
        "r0_probe_attempts": 4,
        # CAP-CAL R0 is a closed-loop C16 measurement; bound it for the offline fixture.
        "r0_max_requests": 8,
        "r0_warmup_s": 0.0,
        "r0_window_s": 5.0,
        # CAP-CAL/DEADLINE-CAL require an explicit MIX1/NATURAL_EOS prompt identity.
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
            ]
        },
        "deadline_cal_time_scale": 0.0,
        "allow_compressed_calibration_time": True,
        "outstanding_cap": 4096,
        "poisson_window_duration_s": 4.0,
        "poisson_subwindow_seconds": 1.0,
        "poisson_dispatch_duration_s": 0.0,
        "poisson_telemetry_samples": 120,
        "poisson_drain_timeout_s": 0.5,
    }
    (workflow_fixture.campaign / "manifest" / "runtime-config.json").write_text(
        json.dumps(rt_cfg_json, indent=2) + "\n",
        encoding="utf-8",
    )

    spawned_cmds: list[list[str]] = []
    active_pids: set[int] = set()

    class _FakeProc:
        _next_pid = 71000

        def __init__(self, cmd: Any, **kwargs: Any) -> None:
            _FakeProc._next_pid += 1
            self.pid = _FakeProc._next_pid
            self.cmd = [str(c) for c in cmd]
            self._rc: int | None = None
            # Assert single-GPU invariant: no two server processes active simultaneously
            assert len(active_pids) == 0, f"Concurrent server processes active: {active_pids}"
            active_pids.add(self.pid)
            spawned_cmds.append(self.cmd)

        def poll(self) -> int | None:
            return self._rc

        def terminate(self) -> None:
            self._rc = 0
            active_pids.discard(self.pid)

        def kill(self) -> None:
            self._rc = -9
            active_pids.discard(self.pid)

        def wait(self, timeout: float | None = None) -> int:
            self._rc = 0
            active_pids.discard(self.pid)
            return 0

    current_probe_rate = {"rate": 0.0}
    orig_run_poisson = _LiveCapProbe.run_poisson_probe

    def _tracked_run_poisson(self: _LiveCapProbe, rate_rps: float) -> ProbeObservation:
        current_probe_rate["rate"] = rate_rps
        return orig_run_poisson(self, rate_rps)

    monkeypatch.setattr(_LiveCapProbe, "run_poisson_probe", _tracked_run_poisson)

    import threading

    single_slot = threading.Semaphore(1)

    class _FakeStreamBackend:
        def __init__(self, **kwargs: object) -> None:
            pass

        async def generate(self, spec: RequestSpec) -> Any:
            if str(spec.request_id).startswith("r0-"):
                # One-slot fake server with 0.1 s service: closed-loop C16 R0 ~= 10 rps.
                with single_slot:
                    time.sleep(0.1)  # noqa: ASYNC251 - blocking like the urllib SSE backend
            now_ns = time.time_ns()
            overloaded = str(spec.request_id).startswith("cap-") and current_probe_rate["rate"] > 12.5

            class _Res:
                def __init__(self) -> None:
                    self.request_status = (
                        RequestStatus.HTTP_ERROR if overloaded else RequestStatus.COMPLETED
                    )
                    self.raw_metrics = {
                        "client_send_ns": now_ns,
                        "client_received_ns": now_ns + 100_000_000,
                        "api_queue_ms": 1.0,
                        "api_ttft_after_schedule_ms": 40.0,
                        "api_decode_ms": 60.0,
                        "frontend_e2e_wall_ms": 100.0,
                    }
                    self.client_send_ns = now_ns
                    self.client_received_ns = now_ns + 100_000_000
                    self.output_tokens_actual = 16
                    self.finish_reason = "stop"

            return _Res()

        @classmethod
        def from_generation_contract(cls, **kwargs: object) -> _FakeStreamBackend:
            return cls(**kwargs)

    monkeypatch.setattr("subprocess.Popen", _FakeProc)
    monkeypatch.setattr("paper1.nvidia_runtime.is_process_alive", lambda pid: pid in active_pids)
    monkeypatch.setattr("paper1.nvidia_runtime._check_http_health", lambda *a, **kw: len(active_pids) == 1)
    monkeypatch.setattr("paper1.nvidia_commands._check_http_health", lambda *a, **kw: len(active_pids) == 1)
    monkeypatch.setattr(
        "paper1.nvidia_runtime._fetch_prometheus_metrics",
        lambda *a, **kw: {"drained": True, "running": 0.0, "waiting": 0.0},
    )
    monkeypatch.setattr(
        "paper1.nvidia_commands._fetch_prometheus_metrics",
        lambda *a, **kw: {
            "drained": True,
            "running": 0.0,
            "waiting": 50.0 if current_probe_rate["rate"] > 12.5 else 1.0,
            "vllm:gpu_cache_usage_perc": 0.1,
        },
    )
    monkeypatch.setattr(
        OpenAIStreamingBackend,
        "from_generation_contract",
        _FakeStreamBackend.from_generation_contract,
    )

    parser = argparse.ArgumentParser()
    parser.add_argument("--campaign", default=workflow_fixture.campaign_id)
    parser.add_argument("--root", default=str(workflow_fixture.root))
    parser.add_argument("--authorization", type=Path, default=est_auth)
    args = parser.parse_args([])

    # Call _run_estimate_cmd with NO Python callables in runtime_hooks!
    rc = _run_estimate_cmd(args, runtime_hooks={"assets_verified": True})
    assert rc == 0
    assert len(spawned_cmds) == 2
    assert "main7b" in spawned_cmds[0]
    assert "external3b" in spawned_cmds[1]
    assert len(active_pids) == 0

