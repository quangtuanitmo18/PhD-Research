from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from paper1.nvidia_calibration import (
    CalibrationConfig,
    DeadlineCalibrationRun,
    ProbeObservation,
    SkeletonSchedule,
    capacity_report_to_dict,
    capacity_search,
    deadline_calibration_to_dict,
    freeze_rates_and_deadlines,
)
from paper1.nvidia_campaign import (
    CampaignRunner,
    CampaignState,
    ProviderApiForbiddenError,
    RunStatus,
)
from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_evidence import build_main_manifest
from paper1.nvidia_qualification import (
    PINNED_BASE_IMAGE_DIGEST,
    ReleaseExpectation,
    RuntimeEvidence,
    check_runtime,
    make_overhead_fixture,
    preflight_report_to_dict,
    qualification_report_to_dict,
    run_qualification,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
PYTHON_EXE = Path(sys.executable) if sys.executable else REPO_ROOT / ".venv" / "bin" / "python"
PREPARE_INPUTS_SCRIPT = REPO_ROOT / "environment" / "nvidia" / "prepare-operator-inputs.py"


class FixtureExportBackend:
    """Deterministic test-only backend for temporary campaign export/rehearsal fixtures."""

    def __init__(
        self,
        *,
        campaign_dir: Path,
        interrupt_on_run_id: str | None = None,
        partial_on_run_id: str | None = None,
    ) -> None:
        self.campaign_dir = campaign_dir
        self.interrupt_on_run_id = interrupt_on_run_id
        self.partial_on_run_id = partial_on_run_id
        self.started_run_ids: list[str] = []

    def call_provider_api(self, action: str) -> None:
        raise ProviderApiForbiddenError(f"provider API call forbidden inside harness: {action}")

    def restart_server(self, model_id: str, replicate_seed: int) -> None:
        logs_dir = self.campaign_dir / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        log_file = logs_dir / f"server-{model_id}-s{replicate_seed}.log"
        log_file.write_text(
            f"fixture server restart model={model_id} seed={replicate_seed}\n",
            encoding="utf-8",
        )

    def drain_queue(self, run_id: str) -> dict[str, object]:
        return {
            "run_id": run_id,
            "active_after_drain": 0,
            "waiting_after_drain": 0,
            "drained": True,
        }

    def run_warmup(self, run_id: str, warmup_plan: dict[str, object]) -> dict[str, object]:
        from paper1.nvidia_runtime import default_converged_warmup_windows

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
        logs_dir = self.campaign_dir / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        (logs_dir / f"{run_id}.log").write_text(
            f"fixture run log run_id={run_id} adapter={adapter_kind}\n",
            encoding="utf-8",
        )
        if run_id == self.interrupt_on_run_id:
            partial_dir = self.campaign_dir / "runs" / run_id
            partial_dir.mkdir(parents=True, exist_ok=True)
            (partial_dir / "partial-observations.json").write_text(
                json.dumps(
                    {
                        "schema_version": "paper1-nvidia-partial-observations-v1",
                        "run_id": run_id,
                        "completed_count": 3,
                        "observations": [{"req_idx": 0, "ttft_ms": 12.5}],
                    },
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            raise KeyboardInterrupt("fixture simulated interruption during run")
        if run_id == self.partial_on_run_id:
            return {
                "run_id": run_id,
                "status": "PARTIAL",
                "reason": "GENERATOR_CAP_REACHED",
                "completed_count": 10,
                "attempted_count": 20,
                "unsent_count": max(1, int(run_plan.completion_target) - 10),
                "unsent_reason": "GENERATOR_CAP_REACHED_OUTSTANDING_512",
                "regime_label": "finite-window empty-start",
                "observations": [
                    {"request_id": f"{run_id}-req-0", "ttft_ms": 11.0, "total_ms": 42.0}
                ],
                "request_rows": [
                    {"request_id": f"{run_id}-req-0", "output_tokens": 64, "finish_reason": "length"}
                ],
            }
        return {
            "run_id": run_id,
            "status": "COMPLETE",
            "reason": "OK",
            "completed_count": int(run_plan.completion_target),
            "attempted_count": int(run_plan.completion_target),
            "unsent_count": 0,
            "unsent_reason": None,
            "regime_label": (
                "finite-window empty-start"
                if run_plan.arrival_mode.value in {"POISSON_RHO", "PERIODIC_POISSON"}
                else "controlled"
            ),
            "observations": [
                {"request_id": f"{run_id}-req-0", "ttft_ms": 10.5, "total_ms": 40.0},
                {"request_id": f"{run_id}-req-1", "ttft_ms": 11.2, "total_ms": 41.5},
            ],
            "request_rows": [
                {"request_id": f"{run_id}-req-0", "output_tokens": 64, "finish_reason": "length"},
                {"request_id": f"{run_id}-req-1", "output_tokens": 64, "finish_reason": "length"},
            ],
        }


def make_campaign(
    root: Path,
    *,
    partial: bool = False,
    campaign_id: str = "p1-nv-20261025T000000Z-fixture",
) -> Path:
    """Create a small real-serialized campaign in `<root>/<campaign_id>` for export/verify tests."""
    config = load_campaign(REPO_ROOT / "configs" / "nvidia-campaign-v1.toml")
    all_runs = expand_runs(config)
    non_final_run = next(r for r in all_runs if r.split != "FINAL")
    final_run = next(r for r in all_runs if r.split == "FINAL")
    third_run = next(r for r in all_runs if r.run_id not in {non_final_run.run_id, final_run.run_id})
    selected_runs = (
        [non_final_run, final_run, third_run]
        if partial
        else [non_final_run, final_run]
    )

    campaign_dir = root / campaign_id
    backend = FixtureExportBackend(
        campaign_dir=campaign_dir,
        interrupt_on_run_id=third_run.run_id if partial else None,
    )

    caps = {"main7b": 10.0, "external3b": 16.0}
    source_sha256 = "b" * 64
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
        "researcher_approval": "fixture-researcher-approval",
        "supervisor_approval": "fixture-supervisor-approval",
    }
    runner = CampaignRunner(
        campaign_id=campaign_id,
        root_dir=root,
        runs=selected_runs,
        backend=backend,
        hardware_fingerprint={
            "gpu_uuid": "GPU-1111",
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
    runner.initialize_ledger()
    qual_dir = runner.root_dir / "qualification"
    qual_dir.mkdir(parents=True, exist_ok=True)
    (qual_dir / "overhead.json").write_text(
        json.dumps({"evidence_kind": "OFFLINE_FIXTURE", "campaign_id": campaign_id}, indent=2) + "\n",
        encoding="utf-8",
    )
    (runner.root_dir / "preflight.json").write_text(
        json.dumps({"evidence_kind": "OFFLINE_FIXTURE", "campaign_id": campaign_id, "preflight_ok": True}, indent=2)
        + "\n",
        encoding="utf-8",
    )
    state = runner.resume_collection()
    if partial:
        assert state is CampaignState.PARTIAL
        assert runner.get_run_status(third_run.run_id) is RunStatus.PARTIAL
    else:
        assert state is CampaignState.CAPTURE_COMPLETE
    return runner.root_dir


def rewrite_tar(
    source: Path,
    target: Path,
    *,
    remove: str | None = None,
    replace: dict[str, bytes] | None = None,
    extra_members: list[tuple[tarfile.TarInfo, bytes | None]] | None = None,
) -> Path:
    """Rewrite tar archive for tamper counterexamples while keeping inner export-inventory unchanged."""
    replace_map = dict(replace or {})
    target.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(source, "r") as src_tf, tarfile.open(target, "w") as dst_tf:
        for member in src_tf.getmembers():
            if remove is not None and member.name == remove:
                continue
            info = tarfile.TarInfo(name=member.name)
            info.mode = member.mode
            info.uid = member.uid
            info.gid = member.gid
            info.mtime = member.mtime
            info.type = member.type
            info.linkname = member.linkname
            if member.name in replace_map:
                payload = replace_map[member.name]
                info.size = len(payload)
                dst_tf.addfile(info, io.BytesIO(payload))
            elif member.isfile():
                extracted = src_tf.extractfile(member)
                raw = extracted.read() if extracted is not None else b""
                info.size = len(raw)
                dst_tf.addfile(info, io.BytesIO(raw))
            else:
                info.size = member.size
                dst_tf.addfile(info)
        for extra_info, extra_bytes in extra_members or []:
            if extra_bytes is not None:
                extra_info.size = len(extra_bytes)
                dst_tf.addfile(extra_info, io.BytesIO(extra_bytes))
            else:
                dst_tf.addfile(extra_info)

    sha = hashlib.sha256(target.read_bytes()).hexdigest()
    sums_path = target.with_suffix(".SHA256SUMS")
    sums_path.write_text(f"{sha}  {target.name}\n", encoding="utf-8")
    return target


@dataclass(frozen=True)
class RehearsalResult:
    receipt: dict[str, Any]
    source_bytes_unchanged: bool
    transcript_entries: tuple[dict[str, Any], ...]


def _make_valid_safetensors_bytes(
    tensor_name: str = "weight", payload: bytes = b"\x00" * 16
) -> bytes:
    header = json.dumps(
        {
            tensor_name: {
                "dtype": "F16",
                "shape": [2, 4],
                "data_offsets": [0, len(payload)],
            }
        }
    ).encode("utf-8")
    return len(header).to_bytes(8, byteorder="little", signed=False) + header + payload


def _populate_fixture_model_dir(
    target_dir: Path,
    model_key: str,
    *,
    include_weights: bool = True,
) -> None:
    import shutil

    from paper1.nvidia_release import PINNED_MODEL_ASSET_DESCRIPTORS

    desc = PINNED_MODEL_ASSET_DESCRIPTORS[model_key]
    src_tok = REPO_ROOT / desc.local_tokenizer_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    for item in src_tok.iterdir():
        if item.is_file():
            shutil.copy2(item, target_dir / item.name)
    if include_weights:
        shards = [
            w for w in desc.required_weight_files if w != "model.safetensors.index.json"
        ]
        payload = b"\x00" * 16
        weight_map = {f"layers.{idx}.weight": shard for idx, shard in enumerate(shards)}
        (target_dir / "model.safetensors.index.json").write_text(
            json.dumps(
                {
                    "metadata": {"total_size": len(shards) * len(payload)},
                    "weight_map": weight_map,
                }
            ),
            encoding="utf-8",
        )
        for idx, shard in enumerate(shards):
            (target_dir / shard).write_bytes(
                _make_valid_safetensors_bytes(f"layers.{idx}.weight", payload)
            )


def _write_fixture_release_json_with_weight_digests(
    base_release_path: Path,
    out_path: Path,
    *,
    payload: bytes = b"\x00" * 16,
) -> Path:
    from paper1.nvidia_release import PINNED_MODEL_ASSET_DESCRIPTORS

    base_release = json.loads(base_release_path.read_text(encoding="utf-8"))
    base_release["evidence_kind"] = "OFFLINE_FIXTURE"
    base_release["no_production_use"] = "OFFLINE_TEST_FIXTURE_ONLY"
    for model_key, desc in PINNED_MODEL_ASSET_DESCRIPTORS.items():
        shards = [
            w for w in desc.required_weight_files if w != "model.safetensors.index.json"
        ]
        weight_map = {f"layers.{idx}.weight": shard for idx, shard in enumerate(shards)}
        idx_bytes = json.dumps(
            {
                "metadata": {"total_size": len(shards) * len(payload)},
                "weight_map": weight_map,
            }
        ).encode("utf-8")
        digests = {
            "model.safetensors.index.json": hashlib.sha256(idx_bytes).hexdigest()
        }
        for idx, shard in enumerate(shards):
            shard_bytes = _make_valid_safetensors_bytes(
                f"layers.{idx}.weight", payload
            )
            digests[shard] = hashlib.sha256(shard_bytes).hexdigest()
        base_release["models"][model_key]["weight_file_digests"] = digests
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(base_release, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return out_path


def _snapshot_tree_bytes(root: Path) -> dict[str, bytes]:
    snap: dict[str, bytes] = {}
    if not root.is_dir():
        return snap
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            rel = path.relative_to(root).as_posix()
            snap[rel] = path.read_bytes()
    return snap


def _snapshot_tree_sha256(root: Path) -> dict[str, str]:
    return {
        rel: hashlib.sha256(raw).hexdigest()
        for rel, raw in _snapshot_tree_bytes(root).items()
    }


class OperatorWorkflowFixture:
    """Isolated temporary fixture for testing prepare-operator-inputs.py and 3-layer rehearsal."""

    def __init__(self, tmp_path: Path) -> None:
        from paper1.vllm_admission import (
            PINNED_VLLM_COMMIT,
            PINNED_VLLM_MANIFEST_SHA256,
            PINNED_VLLM_VERSION,
        )

        self.tmp_path = tmp_path
        self.root = tmp_path / "campaigns"
        self.campaign_id = "p1-nv-20261025T010000Z-opfix"
        self.campaign = self.root / self.campaign_id
        (self.campaign / "qualification").mkdir(parents=True, exist_ok=True)
        (self.campaign / "manifest").mkdir(parents=True, exist_ok=True)

        from paper1.nvidia_release import compute_build_code_sha256

        # Build an isolated valid temporary release descriptor bound to temporary source bytes
        self.release_dir = tmp_path / "release-env"
        self.release_dir.mkdir(parents=True, exist_ok=True)
        tracked_file = self.release_dir / "tracked.txt"
        tracked_file.write_bytes(b"offline-fixture-tracked-source\n")
        tracked_sha = hashlib.sha256(tracked_file.read_bytes()).hexdigest()
        file_digests = {"tracked.txt": tracked_sha}
        self.source_sha256 = compute_build_code_sha256(file_digests)
        self.config_sha256 = hashlib.sha256(
            (REPO_ROOT / "configs" / "nvidia-campaign-v1.toml").read_bytes()
        ).hexdigest()
        self.release_path = self.release_dir / "release.json"
        release_payload = {
            "schema_version": "paper1-nvidia-release-v1",
            "evidence_kind": "OFFLINE_FIXTURE",
            "release_id": "p1-nv-rel-fixture",
            "contract_sha256": self.config_sha256,
            "file_digests": file_digests,
        }
        self.release_path.write_text(
            json.dumps(release_payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        rel_exp = ReleaseExpectation(
            release_id="p1-nv-rel-fixture",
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
        self.preflight_report = check_runtime(rel_exp, rt_ev)
        self.runtime_sha256 = self.preflight_report.evidence_sha256
        pre_dict = preflight_report_to_dict(self.preflight_report)
        pre_dict["evidence_kind"] = "OFFLINE_FIXTURE"
        (self.campaign / "qualification" / "preflight-report.json").write_text(
            json.dumps(pre_dict, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        (self.campaign / "preflight.json").write_text(
            json.dumps(pre_dict, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        self._input_seq = 0

    def seed_qualification_and_calibration(self) -> None:
        raw_inv = {"qualification/overhead.json": "6" * 64}
        fix = make_overhead_fixture(
            cb_ratio=1.01,
            ba_ratio=1.00,
            source_sha256=self.source_sha256,
            config_sha256=self.config_sha256,
            runtime_sha256=self.runtime_sha256,
            raw_file_inventory=raw_inv,
        )
        qual_rep = run_qualification(fix.config, fix.backend)
        qual_dict = qualification_report_to_dict(qual_rep)
        (self.campaign / "qualification" / "qualification-report.json").write_text(
            json.dumps(qual_dict, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        (self.campaign / "qualification.json").write_text(
            json.dumps(qual_dict, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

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
            _Probe(10.0 / 1.25),
            CalibrationConfig(
                model_id="main7b",
                operator_cost_approved=True,
                source_sha256=self.source_sha256,
                config_sha256=self.config_sha256,
                runtime_sha256=self.runtime_sha256,
                raw_file_inventory=raw_inv,
            ),
        )
        cap_3b = capacity_search(
            _Probe(16.0 / 1.25),
            CalibrationConfig(
                model_id="external3b",
                operator_cost_approved=True,
                source_sha256=self.source_sha256,
                config_sha256=self.config_sha256,
                runtime_sha256=self.runtime_sha256,
                raw_file_inventory=raw_inv,
            ),
        )
        (self.campaign / "qualification" / "capacity-main7b.json").write_text(
            json.dumps(capacity_report_to_dict(cap_7b), indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        (self.campaign / "qualification" / "capacity-external3b.json").write_text(
            json.dumps(capacity_report_to_dict(cap_3b), indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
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
        (self.campaign / "qualification" / "deadline-cal-main7b.json").write_text(
            json.dumps(deadline_calibration_to_dict(dl_7b), indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        (self.campaign / "qualification" / "deadline-cal-external3b.json").write_text(
            json.dumps(deadline_calibration_to_dict(dl_3b), indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        skel_dict = {
            "run_id": "E3-rho040-s11",
            "model_id": "main7b",
            "stage": "E3",
            "rho_nominal": 0.40,
            "unit_arrival_offsets_s": [0.5, 1.5, 3.0],
            "skeleton_sha256": "a" * 64,
        }
        (self.campaign / "qualification" / "skeletons.json").write_text(
            json.dumps([skel_dict], indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        # Provide closed-loop run_ids in runtime-config so offline candidate-main does not need tokenizer assets unless testing open-loop
        config = load_campaign(REPO_ROOT / "configs" / "nvidia-campaign-v1.toml")
        closed_runs = [
            r.run_id
            for r in expand_runs(config)
            if r.arrival_mode.value not in {"POISSON_RHO", "PERIODIC_POISSON"}
        ][:2]
        (self.campaign / "manifest" / "runtime-config.json").write_text(
            json.dumps({"run_ids": closed_runs}, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    def write_cost_approval(
        self,
        *,
        max_seconds: float = 14400.0,
        max_usd: float = 25.0,
        operator_cost_approved: bool = True,
        approved_by: str = "fixture-operator",
        campaign_id: str | None = None,
    ) -> Path:
        self._input_seq += 1
        path = self.tmp_path / f"cost-approval-{self._input_seq:03d}.json"
        payload = {
            "schema_version": "paper1-nvidia-cost-approval-v1",
            "evidence_kind": "OFFLINE_FIXTURE",
            "campaign_id": campaign_id or self.campaign_id,
            "max_seconds": max_seconds,
            "max_usd": max_usd,
            "operator_cost_approved": operator_cost_approved,
            "approved_by": approved_by,
        }
        path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def run_input_script_raw(self, *args: str) -> Any:
        import subprocess

        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO_ROOT / "src")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [str(PYTHON_EXE), str(PREPARE_INPUTS_SCRIPT), *args],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def run_input_script(
        self,
        mode: str,
        *,
        scope: str = "qualify",
        max_seconds: float = 1800.0,
        max_usd: float = 5.0,
        output_dir: Path | None = None,
        cost_approval: Path | None = None,
    ) -> Path:
        self._input_seq += 1
        out_dir = output_dir or (self.tmp_path / f"prepared-{mode}-{self._input_seq:03d}")
        if mode == "stage":
            proc = self.run_input_script_raw(
                "stage",
                "--campaign",
                self.campaign_id,
                "--root",
                str(self.root),
                "--scope",
                scope,
                "--release",
                str(self.release_path),
                "--max-seconds",
                str(max_seconds),
                "--max-usd",
                str(max_usd),
                "--output-dir",
                str(out_dir),
            )
        elif mode == "candidate-main":
            ca = cost_approval or self.write_cost_approval(max_seconds=max_seconds, max_usd=max_usd)
            proc = self.run_input_script_raw(
                "candidate-main",
                "--campaign",
                self.campaign_id,
                "--root",
                str(self.root),
                "--cost-approval",
                str(ca),
                "--output-dir",
                str(out_dir),
            )
        else:
            raise ValueError(f"unknown mode {mode!r}")
        if proc.returncode != 0:
            raise RuntimeError(
                f"prepare-operator-inputs.py failed (rc={proc.returncode}): stdout={proc.stdout} stderr={proc.stderr}"
            )
        return out_dir

    def rehearse(self, *, partial: bool = False) -> RehearsalResult:
        """Execute bounded 2-layer offline rehearsal of O01..O13 (subprocess + campaign_main hooks)."""
        import contextlib
        import shutil
        import subprocess
        from dataclasses import replace

        from paper1.nvidia_commands import campaign_main
        from paper1.nvidia_release import (
            PINNED_MODEL_ASSET_DESCRIPTORS,
            write_build_delivery_receipt,
        )
        from paper1.nvidia_runtime import default_converged_warmup_windows
        from paper1.vllm_admission import PINNED_VLLM_VERSION

        self._input_seq += 1
        mode_tag = "part" if partial else "full"
        reh_base = self.tmp_path / f"rehearsal-{mode_tag}-{self._input_seq:03d}"
        sender_dir = reh_base / "sender-local"
        remote_dir = reh_base / "remote-pod"
        receiver_dir = reh_base / "receiver-local"
        sender_dir.mkdir(parents=True, exist_ok=True)
        remote_dir.mkdir(parents=True, exist_ok=True)
        receiver_dir.mkdir(parents=True, exist_ok=True)

        rehearsal_cid = f"p1-nv-20261025T020000Z-reh-{mode_tag}-{self._input_seq:02d}"
        remote_campaigns_root = remote_dir / "campaigns"
        rehearsal_campaign_dir = remote_campaigns_root / rehearsal_cid

        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO_ROOT / "src")
        env["PYTHONDONTWRITEBYTECODE"] = "1"

        transcript: list[dict[str, Any]] = []

        def _redact_sealed(text: str) -> str:
            if "sealed-final" in text and "outcome" in text:
                return "[REDACTED_SEALED_FINAL_OUTCOME]"
            return text

        def _record_subprocess(
            step_id: str,
            argv: list[str],
            *,
            cwd: Path,
            expected_rc: int = 0,
            artifact_dir: Path | None = None,
            transport_validation: str = "LOCAL_PROCESS_ONLY",
        ) -> subprocess.CompletedProcess[str]:
            before_hashes = _snapshot_tree_sha256(artifact_dir) if artifact_dir else {}
            proc = subprocess.run(
                argv,
                cwd=cwd,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            after_hashes = _snapshot_tree_sha256(artifact_dir) if artifact_dir else {}
            transcript.append(
                {
                    "step_id": step_id,
                    "layer": "LAYER1_SUBPROCESS_COMMAND",
                    "provenance": {
                        "evidence_kind": "OFFLINE_FIXTURE",
                        "campaign_id": rehearsal_cid,
                        "source_sha256": self.source_sha256,
                        "no_production_use": "OFFLINE_REHEARSAL_FIXTURE_NOT_GPU_QUALIFICATION",
                        "transport_validation": transport_validation,
                    },
                    "argv": list(argv),
                    "cwd": str(cwd),
                    "mocked_boundaries": [],
                    "exit_code": int(proc.returncode),
                    "expected_exit_code": int(expected_rc),
                    "before_artifact_hashes": before_hashes,
                    "after_artifact_hashes": after_hashes,
                    "stdout_redacted": _redact_sealed(proc.stdout.strip()),
                    "stderr_redacted": _redact_sealed(proc.stderr.strip()),
                }
            )
            assert proc.returncode == expected_rc, (
                f"Step {step_id} failed: expected rc={expected_rc}, got {proc.returncode}\n"
                f"stdout={proc.stdout}\nstderr={proc.stderr}"
            )
            return proc

        def _record_campaign_main(
            step_id: str,
            argv: list[str],
            *,
            runtime_hooks: dict[str, Any],
            mocked_boundaries: list[str],
            expected_rc: int = 0,
            artifact_dir: Path | None = None,
        ) -> tuple[int, str]:
            before_hashes = _snapshot_tree_sha256(artifact_dir) if artifact_dir else {}
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc = campaign_main(argv, runtime_hooks=runtime_hooks)
            after_hashes = _snapshot_tree_sha256(artifact_dir) if artifact_dir else {}
            stdout_str = out_buf.getvalue()
            stderr_str = err_buf.getvalue()
            transcript.append(
                {
                    "step_id": step_id,
                    "layer": "LAYER2_ORCHESTRATION_HOOKS",
                    "provenance": {
                        "evidence_kind": "OFFLINE_FIXTURE",
                        "campaign_id": rehearsal_cid,
                        "source_sha256": self.source_sha256,
                        "no_production_use": "OFFLINE_REHEARSAL_FIXTURE_NOT_GPU_QUALIFICATION",
                        "transport_validation": "LOCAL_IN_PROCESS_ORCHESTRATION",
                    },
                    "argv": ["paper1ctl", *argv],
                    "cwd": str(REPO_ROOT),
                    "mocked_boundaries": list(mocked_boundaries),
                    "exit_code": int(rc),
                    "expected_exit_code": int(expected_rc),
                    "before_artifact_hashes": before_hashes,
                    "after_artifact_hashes": after_hashes,
                    "stdout_redacted": _redact_sealed(stdout_str.strip()),
                    "stderr_redacted": _redact_sealed(stderr_str.strip()),
                }
            )
            assert rc == expected_rc, (
                f"Step {step_id} failed: expected rc={expected_rc}, got {rc}\n"
                f"stdout={stdout_str}\nstderr={stderr_str}"
            )
            return rc, stdout_str

        # O01: Local offline release-check (--descriptor-only --offline)
        prod_release_json = REPO_ROOT / "environment" / "nvidia" / "release.json"
        proc_o01 = _record_subprocess(
            "O01",
            [
                str(PYTHON_EXE),
                "-m",
                "paper1.nvidia_commands",
                "release-check",
                "--release",
                str(prod_release_json),
                "--descriptor-only",
                "--offline",
            ],
            cwd=REPO_ROOT,
            expected_rc=0,
        )
        o01_report = json.loads(proc_o01.stdout)
        assert o01_report["descriptor_verified"] is True

        # O02: Local stage/transfer bundle packaging
        sender_bundle_dir = sender_dir / "release-bundle-001"
        proc_o02 = _record_subprocess(
            "O02",
            [
                str(PYTHON_EXE),
                "-c",
                (
                    "import json; from pathlib import Path; "
                    "from paper1.nvidia_release import package_release_transfer_bundle; "
                    f"res = package_release_transfer_bundle(repo_root=Path({str(REPO_ROOT)!r}), "
                    f"out_dir=Path({str(sender_bundle_dir)!r})); "
                    "print(json.dumps(res, sort_keys=True))"
                ),
            ],
            cwd=REPO_ROOT,
            expected_rc=0,
            artifact_dir=sender_dir,
        )
        o02_res = json.loads(proc_o02.stdout)
        sender_bundle_root = Path(o02_res["bundle_root"])
        sender_transfer_receipt = sender_bundle_dir / "transfer-receipt.json"
        assert sender_bundle_root.is_dir() and sender_transfer_receipt.is_file()

        # O03: Simulated local directory copy of release bundle (NOT_SSH_VALIDATED) + verification + offline check
        remote_release_root = remote_dir / "release-extracted"
        shutil.copytree(sender_bundle_root, remote_release_root)
        for relpath, entry in o02_res["files"].items():
            copied_file = remote_release_root / relpath
            assert copied_file.is_file()
            assert hashlib.sha256(copied_file.read_bytes()).hexdigest() == entry["sha256"]
        extracted_release_json = remote_release_root / "environment" / "nvidia" / "release.json"
        _record_subprocess(
            "O03",
            [
                str(PYTHON_EXE),
                "-m",
                "paper1.nvidia_commands",
                "release-check",
                "--release",
                str(extracted_release_json),
                "--descriptor-only",
                "--offline",
            ],
            cwd=remote_release_root,
            expected_rc=0,
            artifact_dir=remote_release_root / "environment" / "nvidia",
            transport_validation="NOT_SSH_VALIDATED",
        )

        # O04 & O05: Verify production release.json blocks full-weights prepare-assets when weight_file_digests are {},
        # then run prepare-assets and release-check against a dedicated test-only fixture descriptor & synthetic weights
        model_source_root = remote_dir / "fixture-model-source"
        _populate_fixture_model_dir(model_source_root / "main7b", "main7b", include_weights=True)
        _populate_fixture_model_dir(model_source_root / "external3b", "external3b", include_weights=True)
        blocked_asset_root = remote_dir / "blocked-prod-assets"
        _record_subprocess(
            "O04_PROD_BLOCKED_CHECK",
            [
                str(PYTHON_EXE),
                "-m",
                "paper1.nvidia_commands",
                "prepare-assets",
                "--release",
                str(extracted_release_json),
                "--source-root",
                str(model_source_root),
                "--asset-root",
                str(blocked_asset_root),
                "--require-full-weights",
            ],
            cwd=remote_release_root,
            expected_rc=2,
            artifact_dir=blocked_asset_root,
        )

        fixture_release_json = _write_fixture_release_json_with_weight_digests(
            extracted_release_json,
            remote_release_root / "environment" / "nvidia" / "release-fixture.json",
        )
        fixture_rel_payload = json.loads(fixture_release_json.read_text(encoding="utf-8"))
        fixture_source_sha = str(fixture_rel_payload["build_code_sha256"])
        model_asset_root = remote_dir / "models"
        prepared_assets_receipt = model_asset_root / "prepared-assets-receipt.json"
        _record_subprocess(
            "O04",
            [
                str(PYTHON_EXE),
                "-m",
                "paper1.nvidia_commands",
                "prepare-assets",
                "--release",
                str(fixture_release_json),
                "--source-root",
                str(model_source_root),
                "--asset-root",
                str(model_asset_root),
                "--require-full-weights",
                "--receipt-out",
                str(prepared_assets_receipt),
            ],
            cwd=remote_release_root,
            expected_rc=0,
            artifact_dir=model_asset_root,
        )
        assert prepared_assets_receipt.is_file()

        build_receipt_path = remote_dir / "release-verification-receipt.json"
        # Follows the state of the shipped release-assets-v2 tree (decision of 2026-11-16): with
        # the tree built, a receipt is ready only if it binds the tokenizer recount run in the
        # built image; with the placeholder it carries no recount (as before).
        from paper1.nvidia_release import (
            WORKLOAD_ASSETS_V2_BUILT,
            WORKLOAD_ASSETS_V2_MANIFEST,
            workload_assets_v2_status,
        )

        receipt_fields: dict[str, str] = {"built_image_digest": PINNED_BASE_IMAGE_DIGEST}
        if workload_assets_v2_status(remote_release_root / WORKLOAD_ASSETS_V2_MANIFEST) == WORKLOAD_ASSETS_V2_BUILT:
            # a receipt that names the image the recount ran in must name a built image, which
            # cannot be the base image
            rehearsal_image = "sha256:" + "e" * 64
            receipt_fields = {
                "built_image_digest": rehearsal_image,
                "built_image_id": rehearsal_image,
                "recount_manifest_sha256": "c" * 64,
                "recount_image_id": rehearsal_image,
            }
        write_build_delivery_receipt(
            release_json_path=fixture_release_json,
            receipt_path=build_receipt_path,
            repo_root=remote_release_root,
            asset_root=model_asset_root,
            **receipt_fields,
        )
        _record_subprocess(
            "O05",
            [
                str(PYTHON_EXE),
                "-m",
                "paper1.nvidia_commands",
                "release-check",
                "--release",
                str(fixture_release_json),
                "--receipt",
                str(build_receipt_path),
                "--asset-root",
                str(model_asset_root),
                "--require-full-weights",
            ],
            cwd=remote_release_root,
            expected_rc=0,
            artifact_dir=model_asset_root,
        )

        # O06: Configure campaign runtime-config.json and run preflight via Layer 2 probe_runner hook
        config = load_campaign(REPO_ROOT / "configs" / "nvidia-campaign-v1.toml")
        all_runs = expand_runs(config)
        run_train = replace(
            next(
                r
                for r in all_runs
                if r.split.value == "TRAIN"
                and r.arrival_mode.value not in {"POISSON_RHO", "PERIODIC_POISSON"}
                and r.model_id == "main7b"
            ),
            attempt_budget=4,
            completion_target=3,
        )
        run_final = replace(
            next(
                r
                for r in all_runs
                if r.split.value == "FINAL"
                and r.arrival_mode.value not in {"POISSON_RHO", "PERIODIC_POISSON"}
                and r.model_id == "external3b"
            ),
            attempt_budget=4,
            completion_target=4,
        )
        rehearsal_runs = [run_train, run_final]
        (rehearsal_campaign_dir / "manifest").mkdir(parents=True, exist_ok=True)
        (rehearsal_campaign_dir / "manifest" / "runtime-config.json").write_text(
            json.dumps(
                {
                    "evidence_kind": "OFFLINE_FIXTURE",
                    "prepared_assets_receipt": str(prepared_assets_receipt),
                    "run_ids": [run_train.run_id, run_final.run_id],
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        rev_map = {
            k: desc.revision for k, desc in PINNED_MODEL_ASSET_DESCRIPTORS.items()
        }
        probe_outputs = {
            "uname -s": "Linux",
            "uname -m": "x86_64",
            "python": "3.12.9",
            "vcpu": "24",
            "ram_gb": "128.0",
            "free_disk_gb": "250.0",
            "ports": "22",
            "foreign-gpu-pids": "",
            "model-revisions": json.dumps(rev_map),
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
        _record_campaign_main(
            "O06",
            [
                "preflight",
                "--release",
                str(fixture_release_json),
                "--campaign",
                rehearsal_cid,
                "--root",
                str(remote_campaigns_root),
            ],
            runtime_hooks={"probe_runner": lambda cmd: probe_outputs.get(cmd, "")},
            mocked_boundaries=["probe_runner (offline hardware probe fixture)"],
            expected_rc=0,
            artifact_dir=rehearsal_campaign_dir,
        )
        pf_loaded = json.loads(
            (rehearsal_campaign_dir / "preflight.json").read_text(encoding="utf-8")
        )
        runtime_sha = str(pf_loaded["evidence_sha256"])

        # O07: Subprocess prepare-operator-inputs.py stage --scope qualify + install_active_stage_manifest + Layer 2 qualify
        qual_prep_dir = remote_dir / "prepared-qualify"
        _record_subprocess(
            "O07_PREPARE_STAGE",
            [
                str(PYTHON_EXE),
                str(remote_release_root / "environment" / "nvidia" / "prepare-operator-inputs.py"),
                "stage",
                "--campaign",
                rehearsal_cid,
                "--root",
                str(remote_campaigns_root),
                "--scope",
                "qualify",
                "--release",
                str(fixture_release_json),
                "--max-seconds",
                "1800",
                "--max-usd",
                "10.0",
                "--output-dir",
                str(qual_prep_dir),
            ],
            cwd=remote_release_root,
            expected_rc=0,
            artifact_dir=qual_prep_dir,
        )
        _record_subprocess(
            "O07_INSTALL_STAGE",
            [
                str(PYTHON_EXE),
                "-c",
                (
                    "import importlib.util, json; from pathlib import Path; "
                    f"p = Path({str(remote_release_root / 'environment/nvidia/prepare-operator-inputs.py')!r}); "
                    "spec = importlib.util.spec_from_file_location('prep', p); "
                    "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); "
                    f"res = mod.install_active_stage_manifest(Path({str(rehearsal_campaign_dir)!r}), "
                    f"campaign_id={rehearsal_cid!r}, stage_scope='qualify', "
                    f"candidate_stage_manifest=Path({str(qual_prep_dir / 'stage-manifest.json')!r})); "
                    "print(json.dumps(res, sort_keys=True))"
                ),
            ],
            cwd=remote_release_root,
            expected_rc=0,
            artifact_dir=rehearsal_campaign_dir,
        )
        qual_auth_path = remote_dir / "qualify-authorization.json"
        qual_auth_req = json.loads(
            (qual_prep_dir / "authorization.request.json").read_text(encoding="utf-8")
        )
        qual_auth_req["schema_version"] = "paper1-nvidia-authorization-v1"
        qual_auth_req.pop("target_schema_version", None)
        qual_auth_req["request_status"] = "HUMAN_APPROVED_OFFLINE_FIXTURE"
        qual_auth_req["evidence_kind"] = "OFFLINE_FIXTURE"
        qual_auth_req["no_production_use"] = "OFFLINE_TEST_FIXTURE_ONLY"
        qual_auth_path.write_text(
            json.dumps(qual_auth_req, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        raw_inv = {"qualification/overhead.json": "6" * 64}
        overhead_fix = make_overhead_fixture(
            cb_ratio=1.01,
            ba_ratio=1.00,
            source_sha256=fixture_source_sha,
            config_sha256=self.config_sha256,
            runtime_sha256=runtime_sha,
            raw_file_inventory=raw_inv,
        )
        _record_campaign_main(
            "O07",
            [
                "qualify",
                "--campaign",
                rehearsal_cid,
                "--root",
                str(remote_campaigns_root),
                "--authorization",
                str(qual_auth_path),
            ],
            runtime_hooks={
                "qualification_backend": overhead_fix.backend,
                "raw_file_inventory": raw_inv,
            },
            mocked_boundaries=["qualification_backend (offline overhead fixture)"],
            expected_rc=0,
            artifact_dir=rehearsal_campaign_dir,
        )

        # O08: Subprocess prepare-operator-inputs.py stage --scope estimate + install_active_stage_manifest + Layer 2 estimate
        est_prep_dir = remote_dir / "prepared-estimate"
        _record_subprocess(
            "O08_PREPARE_STAGE",
            [
                str(PYTHON_EXE),
                str(remote_release_root / "environment" / "nvidia" / "prepare-operator-inputs.py"),
                "stage",
                "--campaign",
                rehearsal_cid,
                "--root",
                str(remote_campaigns_root),
                "--scope",
                "estimate",
                "--release",
                str(fixture_release_json),
                "--max-seconds",
                "3600",
                "--max-usd",
                "15.0",
                "--output-dir",
                str(est_prep_dir),
            ],
            cwd=remote_release_root,
            expected_rc=0,
            artifact_dir=est_prep_dir,
        )
        _record_subprocess(
            "O08_INSTALL_STAGE",
            [
                str(PYTHON_EXE),
                "-c",
                (
                    "import importlib.util, json; from pathlib import Path; "
                    f"p = Path({str(remote_release_root / 'environment/nvidia/prepare-operator-inputs.py')!r}); "
                    "spec = importlib.util.spec_from_file_location('prep', p); "
                    "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); "
                    f"res = mod.install_active_stage_manifest(Path({str(rehearsal_campaign_dir)!r}), "
                    f"campaign_id={rehearsal_cid!r}, stage_scope='estimate', "
                    f"candidate_stage_manifest=Path({str(est_prep_dir / 'stage-manifest.json')!r})); "
                    "print(json.dumps(res, sort_keys=True))"
                ),
            ],
            cwd=remote_release_root,
            expected_rc=0,
            artifact_dir=rehearsal_campaign_dir,
        )
        est_auth_path = remote_dir / "estimate-authorization.json"
        est_auth_req = json.loads(
            (est_prep_dir / "authorization.request.json").read_text(encoding="utf-8")
        )
        est_auth_req["schema_version"] = "paper1-nvidia-authorization-v1"
        est_auth_req.pop("target_schema_version", None)
        est_auth_req["request_status"] = "HUMAN_APPROVED_OFFLINE_FIXTURE"
        est_auth_req["evidence_kind"] = "OFFLINE_FIXTURE"
        est_auth_req["no_production_use"] = "OFFLINE_TEST_FIXTURE_ONLY"
        est_auth_path.write_text(
            json.dumps(est_auth_req, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

        class _RehearsalCapProbe:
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

        _record_campaign_main(
            "O08",
            [
                "estimate",
                "--campaign",
                rehearsal_cid,
                "--root",
                str(remote_campaigns_root),
                "--authorization",
                str(est_auth_path),
            ],
            runtime_hooks={
                "capacity_probes": {
                    "main7b": _RehearsalCapProbe(8.0),
                    "external3b": _RehearsalCapProbe(16.0),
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
            mocked_boundaries=[
                "capacity_probes (offline Poisson probe fixture)",
                "deadline_runner (offline deadline calibration fixture)",
            ],
            expected_rc=0,
            artifact_dir=rehearsal_campaign_dir,
        )

        # O09: Subprocess prepare-operator-inputs.py candidate-main + Layer 2 freeze
        cost_approval_path = remote_dir / "cost-approval.json"
        cost_approval_path.write_text(
            json.dumps(
                {
                    "schema_version": "paper1-nvidia-cost-approval-v1",
                    "evidence_kind": "OFFLINE_FIXTURE",
                    "no_production_use": "OFFLINE_TEST_FIXTURE_ONLY",
                    "campaign_id": rehearsal_cid,
                    "max_seconds": 14400.0,
                    "max_usd": 25.0,
                    "operator_cost_approved": True,
                    "approved_by": "fixture-operator",
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        main_prep_dir = remote_dir / "prepared-main"
        _record_subprocess(
            "O09_PREPARE_CANDIDATE",
            [
                str(PYTHON_EXE),
                str(remote_release_root / "environment" / "nvidia" / "prepare-operator-inputs.py"),
                "candidate-main",
                "--campaign",
                rehearsal_cid,
                "--root",
                str(remote_campaigns_root),
                "--cost-approval",
                str(cost_approval_path),
                "--output-dir",
                str(main_prep_dir),
            ],
            cwd=remote_release_root,
            expected_rc=0,
            artifact_dir=main_prep_dir,
        )
        cand_main_payload = json.loads(
            (main_prep_dir / "candidate-main.json").read_text(encoding="utf-8")
        )
        approvals_req = json.loads(
            (main_prep_dir / "approvals.request.json").read_text(encoding="utf-8")
        )
        approvals_path = remote_dir / "approvals.json"
        approvals_path.write_text(
            json.dumps(
                {
                    "schema_version": "paper1-nvidia-approvals-v2",
                    "evidence_kind": "OFFLINE_FIXTURE",
                    "no_production_use": "OFFLINE_TEST_FIXTURE_ONLY",
                    "campaign_id": rehearsal_cid,
                    "manifest_sha256": str(approvals_req["manifest_sha256"]),
                    "max_seconds": 14400.0,
                    "max_usd": 25.0,
                    "operator_cost_approved": True,
                    "researcher_approval": "fixture-researcher-approval",
                    "supervisor_approval": "fixture-supervisor-approval",
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        main_auth_req = json.loads(
            (main_prep_dir / "main-authorization.request.json").read_text(encoding="utf-8")
        )
        main_auth_req["schema_version"] = "paper1-nvidia-authorization-v1"
        main_auth_req.pop("target_schema_version", None)
        main_auth_req["request_status"] = "HUMAN_APPROVED_OFFLINE_FIXTURE"
        main_auth_req["evidence_kind"] = "OFFLINE_FIXTURE"
        main_auth_req["no_production_use"] = "OFFLINE_TEST_FIXTURE_ONLY"
        main_auth_path = remote_dir / "main-authorization.json"
        main_auth_path.write_text(
            json.dumps(main_auth_req, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        _record_campaign_main(
            "O09",
            [
                "freeze",
                "--campaign",
                rehearsal_cid,
                "--root",
                str(remote_campaigns_root),
                "--approvals",
                str(approvals_path),
            ],
            runtime_hooks={"assets_verified": True},
            mocked_boundaries=["assets_verified (verified via O04/O05 fixture assets)"],
            expected_rc=0,
            artifact_dir=rehearsal_campaign_dir,
        )
        frozen_main_payload = json.loads(
            (rehearsal_campaign_dir / "manifest" / "main-manifest.json").read_text(encoding="utf-8")
        )
        assert frozen_main_payload == cand_main_payload

        # O10: Layer 2 collect + Layer 1 subprocess status & verify --measurement-only
        def _rehearsal_dispatcher(run: Any, idx: int, _t: float) -> dict[str, object]:
            req_id = f"{run.run_id}-req-{idx}"
            out_max = int(run.output_max_tokens or 64)
            gen_mode_str = str(getattr(run.generation_mode, "value", run.generation_mode))
            is_fixed = gen_mode_str in {"FIXED", "FIXED_LENGTH"}
            # If partial=True, make the final attempt of run_final fail so completed=3 < completion_target=4 -> PARTIAL!
            if partial and run.run_id == run_final.run_id and idx == 3:
                return {
                    "request_id": req_id,
                    "status": "error",
                    "completed": False,
                    "error_type": "transient_timeout",
                    "client_clock_domain_id": "host-monotonic:rehearsal-node",
                    "send_start_ns": 900_000_000 + idx * 10_000_000,
                }
            comp_tok = out_max if is_fixed else min(32, out_max)
            return {
                "request_id": req_id,
                "status": "ok",
                "completed": True,
                "client_clock_domain_id": "host-monotonic:rehearsal-node",
                "send_start_ns": 500_000_000 + idx * 10_000_000,
                "output_tokens_max": out_max,
                "output_tokens": comp_tok,
                "max_tokens": out_max,
                "usage": {"prompt_tokens": 48, "completion_tokens": comp_tok},
                "finish_reason": "length" if is_fixed else "stop",
            }

        expected_collect_rc = 2 if partial else 0
        _record_campaign_main(
            "O10",
            [
                "collect",
                "--campaign",
                rehearsal_cid,
                "--root",
                str(remote_campaigns_root),
                "--manifest",
                str(main_auth_path),
                "--release",
                str(fixture_release_json),
            ],
            runtime_hooks={
                "runs": rehearsal_runs,
                "request_dispatcher": _rehearsal_dispatcher,
                "server_starter": lambda _m, _s, _t: None,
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
            mocked_boundaries=[
                "request_dispatcher (offline request observation fixture)",
                "server_starter / warmup_runner / drain_runner (offline engine lifecycle hooks)",
            ],
            expected_rc=expected_collect_rc,
            artifact_dir=rehearsal_campaign_dir,
        )
        proc_status = _record_subprocess(
            "O10_STATUS",
            [
                str(PYTHON_EXE),
                "-m",
                "paper1.nvidia_commands",
                "status",
                "--campaign",
                rehearsal_cid,
                "--root",
                str(remote_campaigns_root),
            ],
            cwd=remote_release_root,
            expected_rc=0,
            artifact_dir=rehearsal_campaign_dir,
        )
        status_json = json.loads(proc_status.stdout)
        assert status_json["state"] == ("PARTIAL" if partial else "CAPTURE_COMPLETE")
        assert status_json["final_outcomes_exposed"] is False

        _record_subprocess(
            "O10_VERIFY_MEASUREMENT",
            [
                str(PYTHON_EXE),
                "-m",
                "paper1.nvidia_commands",
                "verify",
                "--campaign",
                rehearsal_cid,
                "--root",
                str(remote_campaigns_root),
                "--measurement-only",
            ],
            cwd=remote_release_root,
            expected_rc=0,
            artifact_dir=rehearsal_campaign_dir,
        )

        # O11: Layer 1 subprocess stop-owned + export
        _record_subprocess(
            "O11_STOP_OWNED",
            [
                str(PYTHON_EXE),
                "-m",
                "paper1.nvidia_commands",
                "stop-owned",
                "--campaign",
                rehearsal_cid,
                "--root",
                str(remote_campaigns_root),
            ],
            cwd=remote_release_root,
            expected_rc=0,
            artifact_dir=rehearsal_campaign_dir,
        )
        # Snapshot campaign bytes immediately before export
        before_export_bytes = _snapshot_tree_bytes(rehearsal_campaign_dir)
        export_dest = remote_dir / "exports" / f"{rehearsal_cid}-export-001"
        proc_export = _record_subprocess(
            "O11",
            [
                str(PYTHON_EXE),
                "-m",
                "paper1.nvidia_commands",
                "export",
                "--campaign",
                rehearsal_cid,
                "--root",
                str(remote_campaigns_root),
                "--destination",
                str(export_dest),
            ],
            cwd=remote_release_root,
            expected_rc=0,
            artifact_dir=rehearsal_campaign_dir,
        )
        export_json = json.loads(proc_export.stdout)
        remote_tar = Path(export_json["archive_path"])
        remote_sums = Path(export_json["sums_path"])
        assert remote_tar.is_file() and remote_sums.is_file()

        # O12: Simulated local copy (NOT_SSH_VALIDATED) + Layer 1 subprocess verify-copy
        recv_export_dir = receiver_dir / "exports" / f"{rehearsal_cid}-export-001"
        recv_export_dir.mkdir(parents=True, exist_ok=True)
        recv_tar = recv_export_dir / remote_tar.name
        recv_sums = recv_export_dir / remote_sums.name
        shutil.copy2(remote_tar, recv_tar)
        shutil.copy2(remote_sums, recv_sums)
        assert (
            hashlib.sha256(recv_tar.read_bytes()).hexdigest()
            == hashlib.sha256(remote_tar.read_bytes()).hexdigest()
        )
        recv_receipt = receiver_dir / "receipts" / f"{rehearsal_cid}-copy-receipt-001.json"
        proc_verify_copy = _record_subprocess(
            "O12",
            [
                str(PYTHON_EXE),
                "-m",
                "paper1.nvidia_commands",
                "verify-copy",
                "--archive",
                str(recv_tar),
                "--sums",
                str(recv_sums),
                "--receipt-out",
                str(recv_receipt),
            ],
            cwd=REPO_ROOT,
            expected_rc=0,
            artifact_dir=receiver_dir,
            transport_validation="NOT_SSH_VALIDATED",
        )
        receipt_payload = json.loads(proc_verify_copy.stdout)
        assert recv_receipt.is_file()

        # O13: Layer 1 subprocess closeout check (no provider API, no deletion)
        _record_subprocess(
            "O13",
            [
                str(PYTHON_EXE),
                "-c",
                (
                    "import json, sys; from pathlib import Path; "
                    f"r = json.loads(Path({str(recv_receipt)!r}).read_text(encoding='utf-8')); "
                    "assert r.get('state') == 'COPY_VERIFIED'; "
                    "assert r.get('provider_termination_performed') is False; "
                    "print(json.dumps({'state': r['state'], 'source_campaign_state': r['source_campaign_state'], "
                    "'provider_termination_performed': r['provider_termination_performed']}, sort_keys=True))"
                ),
            ],
            cwd=REPO_ROOT,
            expected_rc=0,
            artifact_dir=receiver_dir,
        )

        after_copy_bytes = _snapshot_tree_bytes(rehearsal_campaign_dir)
        source_bytes_unchanged = (
            before_export_bytes == after_copy_bytes and len(before_export_bytes) > 0
        )
        return RehearsalResult(
            receipt=receipt_payload,
            source_bytes_unchanged=source_bytes_unchanged,
            transcript_entries=tuple(transcript),
        )


import pytest


@pytest.fixture
def operator_fixture(tmp_path: Path) -> OperatorWorkflowFixture:
    return OperatorWorkflowFixture(tmp_path)
