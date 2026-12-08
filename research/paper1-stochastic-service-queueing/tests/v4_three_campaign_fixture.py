"""Three separate campaign v4 directories: DEV (7B), DEV-3B (3B) and FINAL.

Config-digest note option A' (signed 2026-12-07), condition 6. Each campaign has its own
real-shaped preflight (the shape of ``OperatorWorkflowFixture``'s preflight plus ``host_cpu``;
synthetic values; the per-capture fields differ from campaign to campaign as on a real pod), its
own qualification report stamped with its own contract digest and runtime digest, and its own
``qualification/overhead.json`` inventory digest (so the raw inventories of two campaigns carry
an equal key with different digests). Calibration files are copied verbatim, as the operator does:
DEV -> DEV-3B (7B files), DEV-3B -> FINAL (all), and the preflight copies are written as
``qualification/source-preflight-report-<campaign>.json``.

No GPU and no workload assets; the release descriptor is synthetic but bound to the reports'
``source_sha256`` (its ``file_digests`` hash to it) and carries the real v4 config digests.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from paper1 import nvidia_commands as cmds
from paper1.nvidia_calibration import (
    SOURCE_PREFLIGHT_COPY_TEMPLATE,
    CalibrationConfig,
    DeadlineCalibrationRun,
    ProbeObservation,
    capacity_report_to_dict,
    capacity_search,
    deadline_calibration_to_dict,
)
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
from paper1.nvidia_release import compute_build_code_sha256

REPO_ROOT = Path(__file__).resolve().parents[1]
DEV = "nvidia-campaign-v4-dev"
DEV_3B = "nvidia-campaign-v4-dev-3b"
FINAL = "nvidia-campaign-v4-final"
PILOT = "nvidia-campaign-v4-pilot"
TOPUP = "nvidia-campaign-v4-dev-topup"  # DR-4 §5 top-up (Plan A1 Tasks 9-10)
REPLACEMENT = "nvidia-campaign-v4-dev-replacement"  # record 1 of 2026-12-07 §6.1 a (batch plan I3)
V4_IDS = (DEV, DEV_3B, FINAL, "nvidia-campaign-v4-main", PILOT, TOPUP, REPLACEMENT)

SKEL_7B = [{"run_id": f"{DEV}-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11", "model_id": "main7b",
            "stage": "OPEN-DEV", "rho_nominal": 0.40, "unit_arrival_offsets_s": [0.5, 1.5, 3.0],
            "skeleton_sha256": "a" * 64}]
SKEL_3B = [{"run_id": f"{DEV_3B}-external3b-OPEN-DEV-3B-RHO075-NATURAL_EOS-seed11", "model_id": "external3b",
            "stage": "OPEN-DEV-3B", "rho_nominal": 0.75, "unit_arrival_offsets_s": [0.5, 1.5, 3.0],
            "skeleton_sha256": "b" * 64}]
SKEL_FINAL = [
    {"run_id": f"{FINAL}-main7b-E3-RHO020-NATURAL_EOS-seed11", "model_id": "main7b", "stage": "E3",
     "rho_nominal": 0.20, "unit_arrival_offsets_s": [0.5, 1.5, 3.0], "skeleton_sha256": "c" * 64},
    {"run_id": f"{FINAL}-external3b-E5-MIX040-NATURAL_EOS-seed11", "model_id": "external3b", "stage": "E5",
     "rho_nominal": 0.40, "unit_arrival_offsets_s": [0.5, 1.5, 3.0], "skeleton_sha256": "d" * 64},
]
SKEL_TOPUP = [
    {"run_id": f"{TOPUP}-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed113", "model_id": "main7b", "stage": "OPEN-DEV",
     "rho_nominal": 0.40, "unit_arrival_offsets_s": [0.5, 1.5, 3.0], "skeleton_sha256": "e" * 64},
    {"run_id": f"{TOPUP}-external3b-OPEN-DEV-3B-RHO020-NATURAL_EOS-seed113", "model_id": "external3b",
     "stage": "OPEN-DEV-3B", "rho_nominal": 0.20, "unit_arrival_offsets_s": [0.5, 1.5, 3.0],
     "skeleton_sha256": "f" * 64},
]
SKEL_REPLACEMENT = [
    {"run_id": f"{REPLACEMENT}-main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed127", "model_id": "main7b",
     "stage": "OPEN-DEV", "rho_nominal": 0.75, "unit_arrival_offsets_s": [0.5, 1.5, 3.0], "skeleton_sha256": "1" * 64},
]
SKELETONS = {DEV: SKEL_7B, DEV_3B: SKEL_3B, FINAL: SKEL_FINAL, TOPUP: SKEL_TOPUP, REPLACEMENT: SKEL_REPLACEMENT}
HOST_CPU = {"cpu_model_name": "AMD EPYC 7763 64-Core Processor", "cpu_sockets": 2, "cpu_physical_cores": 128,
            "cpu_logical_cpus": 256, "kernel_release": "6.8.0-45-generic", "error": None}
# Per-capture values of each campaign's preflight (they differ by construction on one pod).
_PER_CAPTURE = {
    DEV: {"gpu_temperature_c": 38.0, "workspace_free_disk_gb": 190.0, "sanitized_log_excerpt": "log dev"},
    DEV_3B: {"gpu_temperature_c": 44.0, "workspace_free_disk_gb": 160.0, "sanitized_log_excerpt": "log dev-3b",
             "nvidia_smi_sha256": "8" * 64},
    FINAL: {"gpu_temperature_c": 47.0, "workspace_free_disk_gb": 120.0, "sanitized_log_excerpt": "log final",
            "nvidia_smi_sha256": "9" * 64},
    TOPUP: {"gpu_temperature_c": 45.0, "workspace_free_disk_gb": 140.0, "sanitized_log_excerpt": "log topup",
            "nvidia_smi_sha256": "7" * 64},
    REPLACEMENT: {"gpu_temperature_c": 44.0, "workspace_free_disk_gb": 150.0, "sanitized_log_excerpt": "log repl",
                  "nvidia_smi_sha256": "6" * 64},
}
CAPACITY_R0 = {"main7b": 10.0 / 1.25, "external3b": 16.0 / 1.25}


class _Probe:
    def __init__(self, r0: float) -> None:
        self._r0 = r0

    def measure_closed_loop_r0(self) -> float:
        return self._r0

    def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
        ok = rate_rps <= self._r0 * 1.25
        return ProbeObservation(
            rate_rps=rate_rps, attempted_requests=1200, completed_requests=1200 if ok else 900,
            model_or_server_errors=0, safety_cap_reached=False, dispatch_lag_p99_s=0.001,
            window_mean_q=(1.0, 1.1, 1.2, 1.2) if ok else (2.0, 8.0, 15.0, 30.0), resource_samples_count=120,
        )


def _write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class ThreeCampaigns:
    """Builds DEV, DEV-3B and FINAL under ``<tmp>/campaigns`` with one synthetic release."""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.root = tmp_path / "campaigns"
        self.config_sha256 = {
            cid: hashlib.sha256((REPO_ROOT / "configs" / f"{cid}.toml").read_bytes()).hexdigest() for cid in V4_IDS
        }
        file_digests = {f"configs/{cid}.toml": sha for cid, sha in self.config_sha256.items()}
        file_digests["tracked.txt"] = hashlib.sha256(b"three-campaign-fixture\n").hexdigest()
        self.source_sha256 = compute_build_code_sha256(file_digests)
        self.release = {
            "schema_version": "paper1-nvidia-release-v1",
            "release_id": "p1-nv-rel-fixture",
            "build_code_sha256": self.source_sha256,
            "file_digests": file_digests,
            "phase_campaigns_v4": {
                cid: {"campaign_id": cid, "contract_path": f"configs/{cid}.toml",
                      "contract_sha256": self.config_sha256[cid], "schema_version": "1.3.0"}
                for cid in V4_IDS
            },
        }
        self.runtime_sha256: dict[str, str] = {}

    # ---- one campaign -------------------------------------------------------------------------
    def dir(self, cid: str) -> Path:
        return self.root / cid

    def toml(self, cid: str) -> Path:
        return REPO_ROOT / "configs" / f"{cid}.toml"

    def preflight_dict(self, cid: str, **stable_changes: Any) -> dict[str, Any]:
        from paper1.vllm_admission import (
            PINNED_VLLM_COMMIT,
            PINNED_VLLM_MANIFEST_SHA256,
            PINNED_VLLM_VERSION,
        )

        per_capture = dict(_PER_CAPTURE.get(cid, {}))
        fields: dict[str, Any] = {
            "captured_on_gpu_host": True, "image_digest": PINNED_BASE_IMAGE_DIGEST, "gpu_count": 1,
            "gpu_name": "NVIDIA A100-SXM4-80GB", "gpu_uuid": "GPU-1111", "gpu_total_memory_mib": 81920,
            "mig_mode": "Disabled", "driver_version": "550.54.15", "cuda_runtime_version": "12.4",
            "torch_version": "2.6.0", "vllm_version": PINNED_VLLM_VERSION, "harness_python_version": "3.12.9",
            "vcpu_count": 16, "ram_total_gb": 128.0, "workspace_free_disk_gb": 250.0, "listening_ports": (22,),
            "foreign_gpu_pids": (), "observed_model_revisions": {"main7b": "r7", "external3b": "r3"},
            "gpu_temperature_c": 42.0, "nvidia_smi_sha256": "2" * 64, "vllm_cli_help_sha256": "3" * 64,
            "effective_serving_config_sha256": "4" * 64, "sanitized_log_excerpt": "ok", "gpu_health_checked": True,
            "host_cpu": dict(HOST_CPU),
        }
        fields.update(per_capture)
        fields.update(stable_changes)
        rel_exp = ReleaseExpectation(
            release_id="p1-nv-rel-fixture", image_digest=str(fields["image_digest"]),
            vllm_version=str(fields["vllm_version"]), vllm_commit=PINNED_VLLM_COMMIT,
            source_manifest_sha256=PINNED_VLLM_MANIFEST_SHA256, patch_sha256="1" * 64,
            model_revisions={"main7b": "r7", "external3b": "r3"},
        )
        report = check_runtime(rel_exp, RuntimeEvidence(**fields))
        assert report.preflight_ok, report.errors
        return preflight_report_to_dict(report)

    def seat(self, cid: str, **stable_changes: Any) -> Path:
        """Campaign directory with its own preflight and its own qualification report."""
        target = self.dir(cid)
        (target / "qualification").mkdir(parents=True, exist_ok=True)
        (target / "manifest").mkdir(parents=True, exist_ok=True)
        pre = self.preflight_dict(cid, **stable_changes)
        self.runtime_sha256[cid] = str(pre["evidence_sha256"])
        _write(target / "qualification" / "preflight-report.json", pre)
        _write(target / "preflight.json", pre)
        raw_inv = {"qualification/overhead.json": hashlib.sha256(f"overhead {cid}".encode()).hexdigest()}
        fix = make_overhead_fixture(
            cb_ratio=1.01, ba_ratio=1.00, source_sha256=self.source_sha256,
            config_sha256=self.config_sha256[cid], runtime_sha256=self.runtime_sha256[cid], raw_file_inventory=raw_inv,
        )
        qual = qualification_report_to_dict(run_qualification(fix.config, fix.backend))
        _write(target / "qualification" / "qualification-report.json", qual)
        _write(target / "qualification.json", qual)
        _write(target / "manifest" / "runtime-config.json", {})
        _write(target / "manifest" / "release.json", self.release)
        return target

    def calibrate(self, cid: str, model_id: str, *, config_sha256: str | None = None) -> None:
        """Capacity, DEADLINE-CAL and workload evidence of one model, made by campaign ``cid``."""
        qual = self.dir(cid) / "qualification"
        raw_inv = json.loads((qual / "qualification-report.json").read_text(encoding="utf-8"))["raw_file_inventory"]
        cap = capacity_search(
            _Probe(CAPACITY_R0[model_id]),
            CalibrationConfig(
                model_id=model_id, operator_cost_approved=True, source_sha256=self.source_sha256,
                config_sha256=config_sha256 or self.config_sha256[cid], runtime_sha256=self.runtime_sha256[cid],
                raw_file_inventory={**raw_inv, f"qualification/capacity-{model_id}.jsonl": self.runtime_sha256[cid]},
            ),
        )
        _write(qual / f"capacity-{model_id}.json", capacity_report_to_dict(cap))
        n, base, span = (1050, 100, 900) if model_id == "main7b" else (1040, 50, 450)
        dl = DeadlineCalibrationRun(
            model_id=model_id, stage="DEADLINE-CAL", seed=101, attempted_requests=1100, completed_requests=n,
            engine_total_ms=tuple(float(base + (i % span)) for i in range(n)),
            source_sha256="3" * 64 if model_id == "main7b" else "4" * 64,
        )
        _write(qual / f"deadline-cal-{model_id}.json", deadline_calibration_to_dict(dl))
        _write(qual / f"capacity-workload-{model_id}.json",
               {"schema_version": "paper1-cap-cal-evidence-v2", "model_id": model_id, "campaign": cid})

    def copy_calibration(self, src: str, dst: str, model_id: str) -> None:
        for name in (f"capacity-{model_id}.json", f"deadline-cal-{model_id}.json", f"capacity-workload-{model_id}.json"):
            shutil.copy2(self.dir(src) / "qualification" / name, self.dir(dst) / "qualification" / name)

    def copy_preflight(self, src: str, dst: str) -> None:
        """The operator's verified copy of ``src``'s preflight in ``dst`` (note §5, A' runtime)."""
        src_qual = self.dir(src) / "qualification"
        own = src_qual / "preflight-report.json"
        name = SOURCE_PREFLIGHT_COPY_TEMPLATE.format(campaign_id=src)
        source = own if own.is_file() else src_qual / name
        shutil.copy2(source, self.dir(dst) / "qualification" / name)

    # ---- the commands -------------------------------------------------------------------------
    def hooks(self, cid: str, **extra: Any) -> dict[str, Any]:
        return {"campaign_config_path": str(self.toml(cid)), "skeletons": SKELETONS[cid], **extra}

    def candidate(self, cid: str, **extra_hooks: Any) -> tuple[dict, Any]:
        manifest, freeze, _ = cmds.prepare_candidate_main_manifest(
            self.dir(cid), campaign_id=cid, max_seconds=3600.0, max_usd=25.0,
            runtime_hooks=self.hooks(cid, **extra_hooks), persist_schedules=False, hourly_rate_usd=1.99,
        )
        return manifest, freeze

    def freeze(self, cid: str) -> int:
        manifest, _ = self.candidate(cid)
        approvals = self.tmp / f"approvals-{cid}.json"
        approvals.write_text(json.dumps({
            "schema_version": "paper1-nvidia-approvals-v2", "campaign_id": cid,
            "manifest_sha256": manifest["manifest_sha256"], "operator_cost_approved": True,
            "researcher_approval": "sig-r", "supervisor_approval": "sig-s",
            "max_seconds": 3600.0, "max_usd": 25.0, "hourly_rate_usd": 1.99,
        }), encoding="utf-8")
        return cmds.campaign_main(
            ["freeze", "--campaign", cid, "--root", str(self.root), "--approvals", str(approvals)],
            runtime_hooks=self.hooks(cid),
        )

    # ---- the signed pod order -----------------------------------------------------------------
    def build_dev(self, **stable_changes: Any) -> None:
        self.seat(DEV, **stable_changes)
        self.calibrate(DEV, "main7b")
        assert self.freeze(DEV) == 0

    def build_dev3b(self, *, freeze: bool = True, **stable_changes: Any) -> None:
        self.seat(DEV_3B, **stable_changes)
        self.calibrate(DEV_3B, "external3b")
        self.copy_calibration(DEV, DEV_3B, "main7b")
        self.copy_preflight(DEV, DEV_3B)
        if freeze:
            assert self.freeze(DEV_3B) == 0

    def build_final(self, **stable_changes: Any) -> Path:
        final = self.seat(FINAL, **stable_changes)
        for model_id in ("main7b", "external3b"):
            self.copy_calibration(DEV_3B, FINAL, model_id)
        self.copy_preflight(DEV, FINAL)
        self.copy_preflight(DEV_3B, FINAL)
        shutil.copy2(self.dir(DEV) / "qualification" / "scenario-freeze.json", final / "manifest" / "dev-scenario-freeze.json")
        shutil.copy2(self.dir(DEV_3B) / "qualification" / "scenario-freeze.json",
                     final / "manifest" / "dev3b-scenario-freeze.json")
        _write(final / "manifest" / "runtime-config.json", {
            cmds.DEV_SCENARIO_FREEZE_PATH_KEY: "manifest/dev-scenario-freeze.json",
            cmds.DEV3B_SCENARIO_FREEZE_PATH_KEY: "manifest/dev3b-scenario-freeze.json",
        })
        return final

    def build_topup(self, **stable_changes: Any) -> Path:
        """The DR-4 §5 top-up seated like FINAL: both DEV calibrations and both DEV freezes, verbatim."""
        return self.build_dev_contingent(TOPUP, **stable_changes)

    def build_dev_contingent(self, cid: str, **stable_changes: Any) -> Path:
        """The top-up or the replacement campaign (batch plan I3), seated like FINAL: both DEV calibrations and
        both DEV freezes, verbatim."""
        topup = self.seat(cid, **stable_changes)
        for model_id in ("main7b", "external3b"):
            self.copy_calibration(DEV_3B, cid, model_id)
        self.copy_preflight(DEV, cid)
        self.copy_preflight(DEV_3B, cid)
        shutil.copy2(self.dir(DEV) / "qualification" / "scenario-freeze.json", topup / "manifest" / "dev-scenario-freeze.json")
        shutil.copy2(self.dir(DEV_3B) / "qualification" / "scenario-freeze.json",
                     topup / "manifest" / "dev3b-scenario-freeze.json")
        _write(topup / "manifest" / "runtime-config.json", {
            cmds.DEV_SCENARIO_FREEZE_PATH_KEY: "manifest/dev-scenario-freeze.json",
            cmds.DEV3B_SCENARIO_FREEZE_PATH_KEY: "manifest/dev3b-scenario-freeze.json",
        })
        return topup
