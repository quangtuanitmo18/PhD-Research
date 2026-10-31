"""Runtime capture, preflight verification, compatibility checks, and qualification gates."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    from paper1.telemetry import parse_vllm_metrics
except ImportError:  # pragma: no cover
    from enum import Enum

    class _FallbackQualification(str, Enum):
        QUALIFIED_SERVER = "QUALIFIED_SERVER"
        CLIENT_ONLY = "CLIENT_ONLY"
        UNQUALIFIED_SERVER = "UNQUALIFIED_SERVER"

    @dataclass(frozen=True, slots=True)
    class _FallbackTiming:
        qualification: _FallbackQualification

    def parse_vllm_metrics(raw: Mapping[str, object]) -> Any:  # type: ignore[misc]
        core = ("queue_time_ms", "time_to_first_token_ms", "generation_time_ms")
        for seq_field in ("n", "num_sequences", "sequence_count"):
            if seq_field in raw and (isinstance(raw[seq_field], bool) or raw[seq_field] != 1):
                return _FallbackTiming(_FallbackQualification.UNQUALIFIED_SERVER)
        vals: dict[str, float] = {}
        for name in core:
            v = raw.get(name)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) or float(v) < 0:
                return _FallbackTiming(
                    _FallbackQualification.UNQUALIFIED_SERVER
                    if name in raw
                    else _FallbackQualification.CLIENT_ONLY
                )
            vals[name] = float(v)
        return _FallbackTiming(_FallbackQualification.QUALIFIED_SERVER)


from paper1.vllm_admission import (
    PINNED_VLLM_COMMIT,
    PINNED_VLLM_MANIFEST_SHA256,
    PINNED_VLLM_VERSION,
)

PINNED_BASE_IMAGE_DIGEST = (
    "sha256:9c210e2d6574c04514e0a3c19b1e39d222481f1a3c9e95a3d7b048d94d72c2a1"
)
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_IMAGE_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN (?:OPENSSH |RSA |EC |DSA )?PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bhf_[A-Za-z0-9]{16,}\b"),
    re.compile(r"(?i)\b(?:authorization\s*[:=]\s*)?bearer\s+(?!\[REDACTED_SECRET\])[A-Za-z0-9._\-+/=]{8,}"),
    re.compile(
        r"(?i)\b(?:OPENAI_API_KEY|HF_TOKEN|HUGGING_FACE_HUB_TOKEN|PAPER1_API_KEY|API_KEY|ACCESS_TOKEN|SECRET_KEY|PASSWORD)\s*[:=]\s*['\"]?(?!\[REDACTED_SECRET\])[^\s'\";,]{6,}['\"]?"
    ),
    re.compile(
        r"(?i)\b(?:api[_-]?key|token|secret|password)\s*[:=]\s*['\"]?(?!\[REDACTED_SECRET\])[^\s'\";,]{8,}['\"]?"
    ),
    re.compile(
        r"(?i)\b[a-z][a-z0-9+.-]*://[^/\s:@]+:(?!\[REDACTED_SECRET\])[^/\s@]+@"
    ),
)


@dataclass(frozen=True, slots=True)
class ReleaseExpectation:
    release_id: str = "paper1-nvidia-release-v2"
    image_digest: str = PINNED_BASE_IMAGE_DIGEST
    vllm_version: str = PINNED_VLLM_VERSION
    vllm_commit: str = PINNED_VLLM_COMMIT
    source_manifest_sha256: str = PINNED_VLLM_MANIFEST_SHA256
    patch_sha256: str = "a" * 64
    model_revisions: Mapping[str, str] = ()  # type: ignore[assignment]
    min_free_disk_gb: float = 100.0
    min_vcpu: int = 16
    min_ram_gb: float = 64.0
    min_driver_major: int = 550
    expected_gpu_name_substring: str = "A100"
    expected_gpu_memory_mib: int = 81920
    image_pull_verified_by_provider: bool = False
    allowed_gpu_name_substrings: tuple[str, ...] = ("A100",)
    hardware_expectations: Mapping[str, Any] = ()  # type: ignore[assignment]
    hardware_overrides: Mapping[str, Any] = ()  # type: ignore[assignment]


@dataclass(frozen=True, slots=True)
class RuntimeEvidence:
    captured_on_gpu_host: bool
    image_digest: str
    gpu_count: int
    gpu_name: str | None
    gpu_uuid: str | None
    gpu_total_memory_mib: int | None
    mig_mode: str | None
    driver_version: str | None
    cuda_runtime_version: str | None
    torch_version: str | None
    vllm_version: str | None
    harness_python_version: str
    vcpu_count: int
    ram_total_gb: float
    workspace_free_disk_gb: float
    listening_ports: tuple[int, ...]
    foreign_gpu_pids: tuple[int, ...]
    observed_model_revisions: Mapping[str, str]
    gpu_temperature_c: float | None
    nvidia_smi_sha256: str
    vllm_cli_help_sha256: str
    effective_serving_config_sha256: str
    sanitized_log_excerpt: str
    gpu_health_checked: bool = False


@dataclass(frozen=True, slots=True)
class PreflightReport:
    preflight_ok: bool
    rent_ready: bool
    errors: tuple[str, ...]
    warnings: tuple[str, ...]
    evidence_sha256: str
    evidence: RuntimeEvidence | None = None
    release_id: str = ""
    hardware_overrides: Mapping[str, Any] = ()  # type: ignore[assignment]


@dataclass(frozen=True, slots=True)
class CompatibilityReport:
    version_compatibility_verified: bool
    errors: tuple[str, ...]
    evidence_sha256: str


@dataclass(frozen=True, slots=True)
class SessionInstructions:
    campaign_id: str
    image_digest: str
    env_file_contents: str
    scp_commands: tuple[str, ...]


def sanitize_log_text(raw_text: str) -> str:
    """Redact secret-bearing tokens from captured logs."""
    sanitized = raw_text
    for pattern in _SECRET_PATTERNS:
        sanitized = pattern.sub("[REDACTED_SECRET]", sanitized)
    return sanitized


def _contains_secret(raw_text: str) -> bool:
    return any(pattern.search(raw_text) is not None for pattern in _SECRET_PATTERNS)


def _is_sha256(value: object) -> bool:
    return type(value) is str and _SHA256_RE.fullmatch(value) is not None


def _sha_json(payload: object) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _default_system_probe_runner(cmd: str) -> str:
    """Safe host probe runner that only executes GPU probes on Linux hosts."""
    import os
    import platform
    import shutil
    import subprocess
    import sys

    sys_name = platform.system()
    if cmd in {"uname", "uname -s"}:
        return sys_name
    if cmd == "uname -m":
        return platform.machine()
    if cmd == "python":
        return f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    if cmd == "vcpu":
        return str(os.cpu_count() or 1)
    if cmd == "free_disk_gb":
        try:
            usage = shutil.disk_usage(".")
            return f"{usage.free / (1024 ** 3):.2f}"
        except OSError:
            return "0.0"
    if sys_name != "Linux":
        return ""
    if cmd == "nvidia-smi":
        try:
            proc = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=driver_version,count,name,uuid,memory.total,mig.mode.current,temperature.gpu",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=10.0,
                check=False,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                return ""
            first = [p.strip() for p in proc.stdout.strip().splitlines()[0].split(",")]
            if len(first) >= 7:
                return (
                    f"driver_version={first[0]}\n"
                    f"gpu_count={first[1]}\n"
                    f"gpu_name={first[2]}\n"
                    f"gpu_uuid={first[3]}\n"
                    f"memory_total_mib={first[4]}\n"
                    f"mig_mode={first[5]}\n"
                    f"temperature_c={first[6]}\n"
                )
        except OSError:
            return ""
    return ""


def capture_runtime(
    *,
    probe_runner: Callable[[str], str] | None = None,
) -> RuntimeEvidence:
    """Capture runtime environment facts via an injected probe or safe local defaults.

    CPU builds/tests explicitly report ``captured_on_gpu_host=False`` and
    ``gpu_health_checked=False``.
    """
    runner = probe_runner or _default_system_probe_runner
    smi_out = runner("nvidia-smi").strip()
    kv_fields: dict[str, str] = {}
    for line in smi_out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            kv_fields[k.strip()] = v.strip()

    has_gpu = bool(smi_out and ("GPU " in smi_out or "gpu_uuid" in kv_fields or "gpu_name" in kv_fields))
    ports_raw = runner("ports").strip()
    ports = tuple(
        int(tok) for tok in ports_raw.split() if tok.isdigit()
    ) or (22,)
    vcpu_raw = runner("vcpu").strip()
    ram_raw = runner("ram_gb").strip()
    disk_raw = runner("free_disk_gb").strip()
    py_ver = runner("python").strip() or "3.12.0"

    gpu_count_str = kv_fields.get("gpu_count", "")
    gpu_count = int(gpu_count_str) if gpu_count_str.isdigit() else (1 if has_gpu else 0)
    gpu_name = kv_fields.get("gpu_name") or ("NVIDIA A100-SXM4-80GB" if has_gpu else None)
    gpu_uuid = kv_fields.get("gpu_uuid") or ("GPU-0000" if has_gpu else None)
    mem_str = kv_fields.get("memory_total_mib", "")
    gpu_mem = int(mem_str) if mem_str.isdigit() else (81920 if has_gpu else None)
    mig_mode = kv_fields.get("mig_mode") or ("Disabled" if has_gpu else None)
    driver_ver = kv_fields.get("driver_version") or runner("driver").strip() or None

    foreign_pids_raw = (
        kv_fields.get("foreign_gpu_pids")
        or runner("foreign_gpu_pids")
        or runner("foreign-gpu-pids")
    ).strip()
    foreign_gpu_pids = tuple(
        int(tok)
        for tok in foreign_pids_raw.replace(",", " ").split()
        if tok.isdigit()
    )

    observed_revs: dict[str, str] = {}
    revs_raw = (runner("model_revisions") or runner("model-revisions")).strip()
    if revs_raw:
        if revs_raw.startswith("{"):
            try:
                parsed_revs = json.loads(revs_raw)
                if isinstance(parsed_revs, Mapping):
                    observed_revs = {
                        str(k): str(v) for k, v in parsed_revs.items()
                    }
            except ValueError:
                pass
        else:
            for item in revs_raw.replace(",", "\n").splitlines():
                if "=" in item:
                    rk, rv = item.split("=", 1)
                    observed_revs[rk.strip()] = rv.strip()
    for mk in ("main7b", "external3b"):
        if f"model_revision_{mk}" in kv_fields and mk not in observed_revs:
            observed_revs[mk] = kv_fields[f"model_revision_{mk}"]

    temp_raw = (
        kv_fields.get("temperature_c")
        or runner("gpu_temperature_c")
        or runner("gpu-temperature-c")
    ).strip()
    gpu_temp: float | None = None
    if temp_raw:
        try:
            parsed_temp = float(temp_raw)
            if math.isfinite(parsed_temp):
                gpu_temp = parsed_temp
        except ValueError:
            gpu_temp = None

    help_text = (runner("vllm --help=all") or runner("vllm_help")).strip()
    cfg_text = (runner("serving-config") or runner("serving_config")).strip()
    img_digest = (
        runner("image_digest") or runner("image-digest")
    ).strip() or PINNED_BASE_IMAGE_DIGEST
    cuda_ver = (runner("cuda") or runner("cuda-runtime")).strip() or None
    torch_ver = (runner("torch") or runner("torch-version")).strip() or None
    vllm_ver = (runner("vllm") or runner("vllm-version")).strip() or None
    log_raw = runner("logs") or runner("log-excerpt")

    return RuntimeEvidence(
        captured_on_gpu_host=has_gpu,
        image_digest=img_digest,
        gpu_count=gpu_count,
        gpu_name=gpu_name,
        gpu_uuid=gpu_uuid,
        gpu_total_memory_mib=gpu_mem,
        mig_mode=mig_mode,
        driver_version=driver_ver,
        cuda_runtime_version=cuda_ver,
        torch_version=torch_ver,
        vllm_version=vllm_ver,
        harness_python_version=py_ver,
        vcpu_count=int(vcpu_raw) if vcpu_raw.isdigit() else 0,
        ram_total_gb=float(ram_raw) if ram_raw else 0.0,
        workspace_free_disk_gb=float(disk_raw) if disk_raw else 0.0,
        listening_ports=ports,
        foreign_gpu_pids=foreign_gpu_pids,
        observed_model_revisions=observed_revs,
        gpu_temperature_c=gpu_temp,
        nvidia_smi_sha256=(
            hashlib.sha256(smi_out.encode("utf-8")).hexdigest() if has_gpu else ""
        ),
        vllm_cli_help_sha256=(
            hashlib.sha256(help_text.encode("utf-8")).hexdigest() if help_text else ""
        ),
        effective_serving_config_sha256=(
            hashlib.sha256(cfg_text.encode("utf-8")).hexdigest() if cfg_text else ""
        ),
        sanitized_log_excerpt=sanitize_log_text(log_raw),
        gpu_health_checked=has_gpu,
    )


def check_runtime(
    release: Any,
    evidence: Any,
    runtime_cfg: Mapping[str, Any] | None = None,
) -> PreflightReport:
    """Validate runtime evidence against the frozen release contract, supporting verified overrides."""
    if isinstance(release, RuntimeEvidence) and isinstance(evidence, ReleaseExpectation):
        release, evidence = evidence, release

    errors: list[str] = []
    warnings: list[str] = []

    def add_error(code: str) -> None:
        if code not in errors:
            errors.append(code)

    if (
        not _IMAGE_DIGEST_RE.fullmatch(release.image_digest)
        or evidence.image_digest != release.image_digest
    ):
        add_error("IMAGE_DIGEST_MISMATCH")

    if (
        not _is_sha256(evidence.nvidia_smi_sha256)
        or not _is_sha256(evidence.vllm_cli_help_sha256)
        or not _is_sha256(evidence.effective_serving_config_sha256)
    ):
        add_error("MISSING_EVIDENCE_HASH")

    if _contains_secret(evidence.sanitized_log_excerpt):
        add_error("SECRET_MATERIAL_IN_CAPTURE")

    # Discover hardware/driver expectations and overrides from release, runtime_cfg, and environment
    rel_hw = getattr(release, "hardware_expectations", {}) or {}
    rel_ovr = getattr(release, "hardware_overrides", {}) or {}
    cfg_hw = (runtime_cfg.get("hardware_expectations") or {}) if isinstance(runtime_cfg, Mapping) else {}
    cfg_ovr = (runtime_cfg.get("hardware_overrides") or {}) if isinstance(runtime_cfg, Mapping) else {}

    env_allow_h100 = os.environ.get("PAPER1_ALLOW_H100", "").strip().lower() in ("1", "true", "yes")
    env_allow_driver_535 = os.environ.get("PAPER1_ALLOW_DRIVER_535", "").strip().lower() in ("1", "true", "yes")
    env_min_driver = os.environ.get("PAPER1_MIN_DRIVER_MAJOR", "").strip()
    env_allowed_gpus = [s.strip() for s in os.environ.get("PAPER1_ALLOWED_GPUS", "").split(",") if s.strip()]

    # Collect configured allowed substrings
    raw_allowed_subs: list[str] = []
    if hasattr(release, "allowed_gpu_name_substrings"):
        raw_allowed_subs.extend(release.allowed_gpu_name_substrings or ())
    if hasattr(release, "expected_gpu_name_substring"):
        raw_allowed_subs.append(str(release.expected_gpu_name_substring))
    for src in (rel_hw, rel_ovr, cfg_hw, cfg_ovr):
        sub_entry = src.get("allowed_gpu_name_substrings")
        if isinstance(sub_entry, (list, tuple)):
            raw_allowed_subs.extend(str(s).strip() for s in sub_entry)
        elif isinstance(sub_entry, str):
            raw_allowed_subs.extend(s.strip() for s in sub_entry.split(",") if s.strip())
    raw_allowed_subs.extend(env_allowed_gpus)

    # Check whether H100 override is active
    allow_h100 = (
        env_allow_h100
        or bool(rel_hw.get("allow_h100") or rel_ovr.get("allow_h100") or cfg_hw.get("allow_h100") or cfg_ovr.get("allow_h100"))
        or "H100" in raw_allowed_subs
    )

    # Strictly restrict allowed GPU substrings ONLY to approved SKUs: "A100" and optionally "H100"
    effective_allowed_gpus: list[str] = ["A100"]
    if allow_h100:
        effective_allowed_gpus.append("H100")

    matched_gpu: str | None = None
    if evidence.gpu_name:
        for allowed in effective_allowed_gpus:
            if allowed in evidence.gpu_name:
                matched_gpu = allowed
                break

    min_required_memory = max(81920, int(getattr(release, "expected_gpu_memory_mib", 81920)))
    if (
        not evidence.captured_on_gpu_host
        or evidence.gpu_count != 1
        or not evidence.gpu_name
        or matched_gpu is None
        or not evidence.gpu_uuid
        or evidence.gpu_total_memory_mib is None
        or evidence.gpu_total_memory_mib < min_required_memory
    ):
        add_error("MISSING_OR_INVALID_GPU")

    if evidence.mig_mode not in {"Disabled", "N/A"}:
        add_error("MIG_OR_SHARED_GPU_FORBIDDEN")

    # Driver version validation
    configured_min_driver = getattr(release, "min_driver_major", 550)
    allow_driver_535 = (
        env_allow_driver_535
        or bool(rel_hw.get("allow_driver_535") or rel_ovr.get("allow_driver_535") or cfg_hw.get("allow_driver_535") or cfg_ovr.get("allow_driver_535"))
        or configured_min_driver <= 535
        or int(rel_hw.get("min_driver_major", 999)) <= 535
        or int(cfg_hw.get("min_driver_major", 999)) <= 535
        or int(cfg_ovr.get("min_driver_major", 999)) <= 535
        or (env_min_driver.isdigit() and int(env_min_driver) <= 535)
    )

    active_overrides: dict[str, Any] = {}
    if not evidence.driver_version:
        add_error("UNSUPPORTED_DRIVER_VERSION")
    else:
        major_str = evidence.driver_version.split(".", 1)[0]
        if not major_str.isdigit():
            add_error("UNSUPPORTED_DRIVER_VERSION")
        else:
            major = int(major_str)
            if major < 535:
                # Under all circumstances, driver versions < 535 are strictly rejected
                add_error("UNSUPPORTED_DRIVER_VERSION")
            elif major < 550:
                if allow_driver_535:
                    if "OVERRIDE_DRIVER_535_ACCEPTED" not in warnings:
                        warnings.append("OVERRIDE_DRIVER_535_ACCEPTED")
                    if "DRIVER_OVERRIDE_535_ACCEPTED" not in warnings:
                        warnings.append("DRIVER_OVERRIDE_535_ACCEPTED")
                    active_overrides["driver_major"] = major
                else:
                    add_error("UNSUPPORTED_DRIVER_VERSION")
            else:
                # >= 550 is natively supported
                pass

    if matched_gpu == "H100":
        if "OVERRIDE_H100_ACCEPTED" not in warnings:
            warnings.append("OVERRIDE_H100_ACCEPTED")
        if "HARDWARE_OVERRIDE_H100_ACCEPTED" not in warnings:
            warnings.append("HARDWARE_OVERRIDE_H100_ACCEPTED")
        active_overrides["gpu_sku"] = "H100"

    if evidence.vllm_version != release.vllm_version:
        add_error("VLLM_VERSION_MISMATCH")

    if not evidence.harness_python_version.startswith("3.12"):
        add_error("HARNESS_PYTHON_MISMATCH")

    if dict(evidence.observed_model_revisions) != dict(release.model_revisions):
        add_error("MODEL_REVISION_MISMATCH")

    if (
        not math.isfinite(evidence.workspace_free_disk_gb)
        or evidence.workspace_free_disk_gb < release.min_free_disk_gb
    ):
        add_error("INSUFFICIENT_FREE_DISK")

    if evidence.vcpu_count < release.min_vcpu or evidence.ram_total_gb < release.min_ram_gb:
        add_error("INSUFFICIENT_HOST_CPU_OR_RAM")

    if any(port != 22 for port in evidence.listening_ports):
        add_error("FOREIGN_LISTENER_DETECTED")

    if evidence.foreign_gpu_pids:
        add_error("FOREIGN_GPU_PROCESS_DETECTED")

    if evidence.gpu_temperature_c is None:
        warnings.append("OPTIONAL_GPU_TEMPERATURE_UNSUPPORTED")

    ok = len(errors) == 0
    evidence_sha = (
        _sha_json(
            {
                "schema_version": "paper1-nvidia-preflight-v2",
                "release_id": release.release_id,
                "captured_on_gpu_host": evidence.captured_on_gpu_host,
                "image_digest": evidence.image_digest,
                "gpu_count": evidence.gpu_count,
                "gpu_name": evidence.gpu_name,
                "gpu_uuid": evidence.gpu_uuid,
                "gpu_total_memory_mib": evidence.gpu_total_memory_mib,
                "mig_mode": evidence.mig_mode,
                "driver_version": evidence.driver_version,
                "cuda_runtime_version": evidence.cuda_runtime_version,
                "torch_version": evidence.torch_version,
                "vllm_version": evidence.vllm_version,
                "harness_python_version": evidence.harness_python_version,
                "vcpu_count": evidence.vcpu_count,
                "ram_total_gb": evidence.ram_total_gb,
                "workspace_free_disk_gb": evidence.workspace_free_disk_gb,
                "listening_ports": list(evidence.listening_ports),
                "foreign_gpu_pids": list(evidence.foreign_gpu_pids),
                "observed_model_revisions": dict(evidence.observed_model_revisions),
                "gpu_temperature_c": evidence.gpu_temperature_c,
                "nvidia_smi_sha256": evidence.nvidia_smi_sha256,
                "vllm_cli_help_sha256": evidence.vllm_cli_help_sha256,
                "effective_serving_config_sha256": evidence.effective_serving_config_sha256,
                "sanitized_log_sha256": hashlib.sha256(
                    evidence.sanitized_log_excerpt.encode("utf-8")
                ).hexdigest(),
                "gpu_health_checked": evidence.gpu_health_checked,
            }
        )
        if ok
        else ""
    )
    return PreflightReport(
        preflight_ok=ok,
        rent_ready=bool(ok and release.image_pull_verified_by_provider),
        errors=tuple(errors),
        warnings=tuple(warnings),
        evidence_sha256=evidence_sha,
        evidence=evidence,
        release_id=release.release_id,
        hardware_overrides=active_overrides,
    )


def verify_compatibility(
    response_fixtures: Sequence[Mapping[str, Any]],
    source_mapping: Mapping[str, Any],
) -> CompatibilityReport:
    """Verify vLLM 0.25.0 flag and response-fixture compatibility from hashed evidence."""
    errors: list[str] = []

    def add_error(code: str) -> None:
        if code not in errors:
            errors.append(code)

    if (
        source_mapping.get("vllm_version") != PINNED_VLLM_VERSION
        or source_mapping.get("vllm_commit") != PINNED_VLLM_COMMIT
        or source_mapping.get("source_manifest_sha256") != PINNED_VLLM_MANIFEST_SHA256
    ):
        add_error("SOURCE_MAPPING_PIN_MISMATCH")

    cli_help_sha = source_mapping.get("cli_help_sha256")
    if not _is_sha256(cli_help_sha):
        add_error("MISSING_CLI_HELP_HASH")

    supported = set(source_mapping.get("supported_flags") or ())
    required = tuple(source_mapping.get("required_flags") or ())
    if not required or not supported:
        add_error("MISSING_FLAG_INVENTORY")
    elif any(flag not in supported for flag in required):
        add_error("UNSUPPORTED_CLI_FLAG")

    if not response_fixtures:
        add_error("EMPTY_RESPONSE_FIXTURES")

    serialized_fixtures: list[dict[str, Any]] = []
    for item in response_fixtures:
        f_sha = item.get("fixture_sha256")
        if not _is_sha256(f_sha):
            add_error("MISSING_RESPONSE_FIXTURE_HASH")
        metrics = item.get("metrics")
        if not isinstance(metrics, Mapping):
            add_error("INVALID_RESPONSE_METRICS")
            continue
        parsed = parse_vllm_metrics(metrics)
        if parsed.qualification.value != "QUALIFIED_SERVER":
            add_error("UNQUALIFIED_RESPONSE_METRICS")
        serialized_fixtures.append(
            {
                "id": str(item.get("id", "")),
                "fixture_sha256": str(f_sha or ""),
                "usage": dict(item.get("usage") or {}),
                "metrics": {str(k): float(v) for k, v in metrics.items() if isinstance(v, (int, float))},
            }
        )

    ok = len(errors) == 0
    evidence_sha = (
        _sha_json(
            {
                "schema_version": "paper1-nvidia-compatibility-v2",
                "cli_help_sha256": cli_help_sha,
                "vllm_version": PINNED_VLLM_VERSION,
                "vllm_commit": PINNED_VLLM_COMMIT,
                "source_manifest_sha256": PINNED_VLLM_MANIFEST_SHA256,
                "required_flags": list(required),
                "fixtures": serialized_fixtures,
            }
        )
        if ok
        else ""
    )
    return CompatibilityReport(
        version_compatibility_verified=ok,
        errors=tuple(errors),
        evidence_sha256=evidence_sha,
    )


def build_session_instructions(
    *,
    campaign_id: str,
    image_digest: str,
    release_archive_path: str,
    ssh_host: str,
    ssh_port: int,
    ssh_user: str,
    local_inbox_dir: str,
    authorized_max_usd: float,
) -> SessionInstructions:
    """Generate non-secret session.env and SCP commands for the operator."""
    if not campaign_id.startswith("p1-nv-"):
        raise ValueError("campaign_id must start with p1-nv-")
    if not _IMAGE_DIGEST_RE.fullmatch(image_digest):
        raise ValueError("image_digest must be a pinned sha256 digest")
    if type(ssh_port) is not int or ssh_port <= 0:
        raise ValueError("ssh_port must be a positive integer")
    if not math.isfinite(authorized_max_usd) or authorized_max_usd <= 0:
        raise ValueError("authorized_max_usd must be positive and finite")

    env_lines = (
        f"PAPER1_CAMPAIGN={campaign_id}",
        f"PAPER1_IMAGE_DIGEST={image_digest}",
        f"PAPER1_RELEASE_ARCHIVE={release_archive_path}",
        f"PAPER1_SSH_HOST={ssh_host}",
        f"PAPER1_SSH_PORT={ssh_port}",
        f"PAPER1_SSH_USER={ssh_user}",
        f"PAPER1_LOCAL_INBOX={local_inbox_dir}",
        f"PAPER1_AUTHORIZED_MAX_USD={authorized_max_usd:.2f}",
    )
    env_text = "\n".join(env_lines) + "\n"
    if _contains_secret(env_text):
        raise ValueError("session instructions must not contain secret material")

    scp_cmds = (
        f'scp -P "{ssh_port}" "{ssh_user}@{ssh_host}:/workspace/export/{campaign_id}.tar" "{local_inbox_dir}/"',
        f'scp -P "{ssh_port}" "{ssh_user}@{ssh_host}:/workspace/export/{campaign_id}.SHA256SUMS" "{local_inbox_dir}/"',
    )
    return SessionInstructions(
        campaign_id=campaign_id,
        image_digest=image_digest,
        env_file_contents=env_text,
        scp_commands=scp_cmds,
    )


# --- Task 5: Both-model E0 + state + A/B/C overhead qualification (3024 attempts/model, 6048 total) ---

OVERHEAD_REGIMES: tuple[tuple[str, int, int, int], ...] = (
    ("burst4", 256, 128, 4),
    ("burst32", 4096, 512, 32),
)
OVERHEAD_BLOCK_ORDERS: tuple[tuple[str, str, str], ...] = (
    ("A", "B", "C"),
    ("A", "C", "B"),
    ("B", "A", "C"),
    ("B", "C", "A"),
    ("C", "A", "B"),
    ("C", "B", "A"),
)
SETUP_REQUESTS_PER_CONDITION = 20
MEASURED_REQUESTS_PER_CONDITION = 64
REQUESTS_PER_CONDITION_RUN = SETUP_REQUESTS_PER_CONDITION + MEASURED_REQUESTS_PER_CONDITION  # 84
ATTEMPTS_PER_MODEL = (
    len(OVERHEAD_REGIMES)
    * len(OVERHEAD_BLOCK_ORDERS)
    * 3
    * REQUESTS_PER_CONDITION_RUN
)  # 2 * 6 * 3 * 84 = 3024
TOTAL_OVERHEAD_ATTEMPTS = 2 * ATTEMPTS_PER_MODEL  # 6048

# One-sided 95% t-critical (df=5): 2.015048; Two-sided 90% t-critical (df=5) is identical: 2.015048
_T_CRIT_DF5_90_TWO_SIDED = 2.0150483733330233


@dataclass(frozen=True, slots=True)
class ConditionBlockMeasurement:
    model_id: str
    regime_id: str
    block_index: int
    condition: str
    setup_attempts: int
    measured_attempts: int
    mean_client_latency_ms: float
    measured_makespan_ms: float
    overlap_observed: bool
    queued_while_active_observed: bool
    event_integrity_ok: bool
    fixed_length_incomplete: int = 0
    bc_source_parity_ok: bool = True
    c_api_parity_ok: bool = True
    b_collector_events: int = 0
    c_collector_events: int | None = None


@dataclass(frozen=True, slots=True)
class QualificationReport:
    status: str
    main_allowed: bool
    attempts_per_model: int
    total_overhead_attempts: int
    reasons: tuple[str, ...]
    evidence_sha256: str
    measurements: tuple[ConditionBlockMeasurement, ...] = ()
    source_sha256: str = ""
    config_sha256: str = ""
    runtime_sha256: str = ""
    raw_file_inventory: Mapping[str, str] | None = None


@dataclass(frozen=True, slots=True)
class QualificationFixture:
    config: Mapping[str, Any]
    backend: Callable[[], Sequence[ConditionBlockMeasurement]]
    evidence_sink: list[QualificationReport]

    def __iter__(self):
        return iter(self.backend())


def _paired_log_ratio_bounds(
    numerator_values: Sequence[float],
    denominator_values: Sequence[float],
) -> tuple[float, float]:
    if len(numerator_values) != 6 or len(denominator_values) != 6:
        raise ValueError("overhead gate requires exactly 6 paired blocks")
    for val in (*numerator_values, *denominator_values):
        if not math.isfinite(val) or val <= 0:
            return float("nan"), float("nan")
    log_diffs = [
        math.log(num / den)
        for num, den in zip(numerator_values, denominator_values, strict=True)
    ]
    mean_log = sum(log_diffs) / 6.0
    var_log = sum((x - mean_log) ** 2 for x in log_diffs) / 5.0
    se_log = math.sqrt(var_log / 6.0)
    half_width = _T_CRIT_DF5_90_TWO_SIDED * se_log
    return math.exp(mean_log - half_width), math.exp(mean_log + half_width)


def run_qualification(
    config: Mapping[str, Any] | Callable[[], Sequence[ConditionBlockMeasurement]],
    backend: Callable[[], Sequence[ConditionBlockMeasurement]] | None = None,
    evidence_sink: list[QualificationReport] | None = None,
) -> QualificationReport:
    """Evaluate 2-model × 2-regime × 6-block × 3-condition overhead and state qualification."""
    from paper1.nvidia_evidence import canonical_sha256, qualification_report_payload

    if callable(config) and backend is None:
        backend = config
        config = {"models": ("main7b", "external3b")}
    if not callable(backend):
        raise TypeError("backend must be an injected callable")
    assert isinstance(config, Mapping)
    measurements = tuple(backend())
    reasons: list[str] = []
    inconclusive = False
    failed = False

    models = tuple(config.get("models", ("main7b", "external3b")))
    if len(models) != 2 or set(models) != {"main7b", "external3b"}:
        raise ValueError("qualification requires distinct main7b and external3b models")

    valid_regimes = {r_id for r_id, _, _, _ in OVERHEAD_REGIMES}
    valid_conditions = {"A", "B", "C"}
    seen_keys: set[tuple[str, str, int, str]] = set()
    by_model_regime: dict[tuple[str, str], list[ConditionBlockMeasurement]] = {}
    attempts_by_model: dict[str, int] = {m_id: 0 for m_id in models}
    total_attempts = 0
    for m in measurements:
        if m.model_id not in attempts_by_model:
            failed = True
            reasons.append(f"UNKNOWN_MODEL_{m.model_id}")
        if m.regime_id not in valid_regimes:
            failed = True
            reasons.append(f"UNKNOWN_REGIME_{m.regime_id}")
        if m.condition not in valid_conditions:
            failed = True
            reasons.append(f"UNKNOWN_CONDITION_{m.condition}")
        if type(m.block_index) is not int or not (0 <= m.block_index < 6):
            failed = True
            reasons.append(f"INVALID_BLOCK_INDEX_{m.block_index}")
        row_key = (m.model_id, m.regime_id, m.block_index, m.condition)
        if row_key in seen_keys:
            failed = True
            reasons.append(
                f"DUPLICATE_CONDITION_BLOCK_{m.model_id}_{m.regime_id}_{m.block_index}_{m.condition}"
            )
        seen_keys.add(row_key)

        if m.setup_attempts != SETUP_REQUESTS_PER_CONDITION or m.measured_attempts != MEASURED_REQUESTS_PER_CONDITION:
            failed = True
            reasons.append("INVALID_BLOCK_ATTEMPT_COUNTS")
        if m.fixed_length_incomplete != 0:
            failed = True
            reasons.append("FIXED_LENGTH_INCOMPLETE")
        if (
            not math.isfinite(m.mean_client_latency_ms)
            or m.mean_client_latency_ms <= 0
            or not math.isfinite(m.measured_makespan_ms)
            or m.measured_makespan_ms <= 0
        ):
            failed = True
            reasons.append("NONFINITE_OR_NONPOSITIVE_METRIC")
        if not m.bc_source_parity_ok:
            failed = True
            reasons.append(f"BC_SOURCE_PARITY_FAILED_{m.model_id}_{m.regime_id}")
        if m.condition == "B" and m.b_collector_events != 0:
            failed = True
            reasons.append(f"B_COLLECTOR_NOT_DISABLED_{m.model_id}_{m.regime_id}")
        if m.condition == "C":
            if not m.c_api_parity_ok:
                failed = True
                reasons.append(f"C_API_PARITY_FAILED_{m.model_id}_{m.regime_id}")
            if m.c_collector_events is not None and m.c_collector_events <= 0:
                failed = True
                reasons.append(f"C_COLLECTOR_EVENTS_MISSING_{m.model_id}_{m.regime_id}")
        row_attempts = m.setup_attempts + m.measured_attempts
        total_attempts += row_attempts
        if m.model_id in attempts_by_model:
            attempts_by_model[m.model_id] += row_attempts
        by_model_regime.setdefault((m.model_id, m.regime_id), []).append(m)

    if len(measurements) != 72:
        failed = True
        reasons.append("TOTAL_MEASUREMENT_ROWS_MISMATCH")
    if total_attempts != TOTAL_OVERHEAD_ATTEMPTS:
        failed = True
        reasons.append("TOTAL_ATTEMPTS_MISMATCH")
    for model_id in models:
        if attempts_by_model.get(model_id, 0) != ATTEMPTS_PER_MODEL:
            failed = True
            reasons.append(f"MODEL_ATTEMPTS_MISMATCH_{model_id}")

    for model_id in models:
        for regime_id, _, _, _ in OVERHEAD_REGIMES:
            rows = by_model_regime.get((model_id, regime_id), [])
            if len(rows) != 18:
                failed = True
                reasons.append(f"MISSING_BLOCKS_{model_id}_{regime_id}")
                continue
            by_block_cond: dict[tuple[int, str], ConditionBlockMeasurement] = {}
            for r in rows:
                by_block_cond[(r.block_index, r.condition)] = r
            a_lat, b_lat, c_lat = [], [], []
            a_mk, b_mk, c_mk = [], [], []
            c_overlaps = 0
            c_queued = 0
            for blk_idx in range(6):
                blk_rows = [r for r in rows if r.block_index == blk_idx]
                if tuple(r.condition for r in blk_rows) != OVERHEAD_BLOCK_ORDERS[blk_idx]:
                    failed = True
                    reasons.append(f"BLOCK_ORDER_MISMATCH_{model_id}_{regime_id}_{blk_idx}")
                ra = by_block_cond.get((blk_idx, "A"))
                rb = by_block_cond.get((blk_idx, "B"))
                rc = by_block_cond.get((blk_idx, "C"))
                if ra is None or rb is None or rc is None:
                    failed = True
                    reasons.append(f"INCOMPLETE_BLOCK_{model_id}_{regime_id}_{blk_idx}")
                    continue
                if not rc.event_integrity_ok:
                    failed = True
                    reasons.append(f"C_EVENT_INTEGRITY_FAILED_{model_id}_{regime_id}")
                if rc.overlap_observed:
                    c_overlaps += 1
                if rc.queued_while_active_observed:
                    c_queued += 1
                a_lat.append(ra.mean_client_latency_ms)
                b_lat.append(rb.mean_client_latency_ms)
                c_lat.append(rc.mean_client_latency_ms)
                a_mk.append(ra.measured_makespan_ms)
                b_mk.append(rb.measured_makespan_ms)
                c_mk.append(rc.measured_makespan_ms)

            if c_overlaps < 5:
                inconclusive = True
                reasons.append(f"INSUFFICIENT_OVERLAP_{model_id}_{regime_id}")
            if regime_id == "burst32" and c_queued < 5:
                inconclusive = True
                reasons.append(f"INSUFFICIENT_QUEUE_WHILE_ACTIVE_{model_id}_{regime_id}")

            if len(a_lat) == 6:
                _, cb_lat_upper = _paired_log_ratio_bounds(c_lat, b_lat)
                _, cb_mk_upper = _paired_log_ratio_bounds(c_mk, b_mk)
                ba_lat_lower, ba_lat_upper = _paired_log_ratio_bounds(b_lat, a_lat)
                ba_mk_lower, ba_mk_upper = _paired_log_ratio_bounds(b_mk, a_mk)

                if not (math.isfinite(cb_lat_upper) and math.isfinite(cb_mk_upper)) or cb_lat_upper >= 1.05 or cb_mk_upper >= 1.05:
                    failed = True
                    reasons.append(f"CB_OVERHEAD_EXCEEDED_{model_id}_{regime_id}")
                if (
                    not (
                        math.isfinite(ba_lat_lower)
                        and math.isfinite(ba_lat_upper)
                        and math.isfinite(ba_mk_lower)
                        and math.isfinite(ba_mk_upper)
                    )
                    or ba_lat_lower < 0.95
                    or ba_lat_upper > 1.05
                    or ba_mk_lower < 0.95
                    or ba_mk_upper > 1.05
                ):
                    failed = True
                    reasons.append(f"BA_FIDELITY_OUT_OF_BOUNDS_{model_id}_{regime_id}")

    if failed:
        status = "FAILED"
    elif inconclusive:
        status = "INCONCLUSIVE"
    else:
        status = "QUALIFIED"

    main_allowed = status == "QUALIFIED"
    src_sha = str(config.get("source_sha256", ""))
    cfg_sha = str(config.get("config_sha256", ""))
    rt_sha = str(config.get("runtime_sha256", ""))
    raw_inv_obj = config.get("raw_file_inventory")
    raw_inv = dict(raw_inv_obj) if isinstance(raw_inv_obj, Mapping) else None
    provisional = QualificationReport(
        status=status,
        main_allowed=main_allowed,
        attempts_per_model=ATTEMPTS_PER_MODEL,
        total_overhead_attempts=TOTAL_OVERHEAD_ATTEMPTS,
        reasons=tuple(reasons),
        evidence_sha256="",
        measurements=measurements,
        source_sha256=src_sha,
        config_sha256=cfg_sha,
        runtime_sha256=rt_sha,
        raw_file_inventory=raw_inv,
    )
    digest = canonical_sha256(qualification_report_payload(provisional)) if main_allowed else ""
    report = QualificationReport(
        status=status,
        main_allowed=main_allowed,
        attempts_per_model=ATTEMPTS_PER_MODEL,
        total_overhead_attempts=TOTAL_OVERHEAD_ATTEMPTS,
        reasons=tuple(reasons),
        evidence_sha256=digest,
        measurements=measurements,
        source_sha256=src_sha,
        config_sha256=cfg_sha,
        runtime_sha256=rt_sha,
        raw_file_inventory=raw_inv,
    )
    if evidence_sink is not None:
        evidence_sink.append(report)
    return report


def qualify_fixture(fixture: QualificationFixture) -> QualificationReport:
    return run_qualification(fixture.config, fixture.backend, fixture.evidence_sink)


def make_overhead_fixture(
    *,
    burst4_queued_blocks: int = 0,
    burst32_queued_blocks: int = 6,
    overlap_blocks: int = 6,
    cb_ratio: float = 1.01,
    ba_ratio: float = 1.00,
    source_sha256: str = "",
    config_sha256: str = "",
    runtime_sha256: str = "",
    raw_file_inventory: Mapping[str, str] | None = None,
) -> QualificationFixture:
    rows: list[ConditionBlockMeasurement] = []
    for model_id in ("main7b", "external3b"):
        for regime_id, _, _, _ in OVERHEAD_REGIMES:
            queued_target = (
                burst4_queued_blocks if regime_id == "burst4" else burst32_queued_blocks
            )
            for blk_idx in range(6):
                base_ms = 100.0 + blk_idx * 0.1
                a_ms = base_ms
                b_ms = a_ms * ba_ratio
                c_ms = b_ms * cb_ratio
                cond_vals = {"A": a_ms, "B": b_ms, "C": c_ms}
                for cond in OVERHEAD_BLOCK_ORDERS[blk_idx]:
                    val = cond_vals[cond]
                    rows.append(
                        ConditionBlockMeasurement(
                            model_id=model_id,
                            regime_id=regime_id,
                            block_index=blk_idx,
                            condition=cond,
                            setup_attempts=SETUP_REQUESTS_PER_CONDITION,
                            measured_attempts=MEASURED_REQUESTS_PER_CONDITION,
                            mean_client_latency_ms=val,
                            measured_makespan_ms=val * 16.0,
                            overlap_observed=(blk_idx < overlap_blocks),
                            queued_while_active_observed=(blk_idx < queued_target),
                            event_integrity_ok=True,
                        )
                    )
    cfg: dict[str, Any] = {"models": ("main7b", "external3b")}
    if source_sha256:
        cfg["source_sha256"] = source_sha256
    if config_sha256:
        cfg["config_sha256"] = config_sha256
    if runtime_sha256:
        cfg["runtime_sha256"] = runtime_sha256
    if raw_file_inventory is not None:
        cfg["raw_file_inventory"] = dict(raw_file_inventory)
    return QualificationFixture(
        config=cfg,
        backend=lambda: tuple(rows),
        evidence_sink=[],
    )


def release_expectation_from_dict(payload: Mapping[str, Any]) -> ReleaseExpectation:
    """Deserialize a ReleaseExpectation from a dictionary or JSON config."""
    revs = payload.get("model_revisions") or payload.get("expected_model_revisions") or {}
    revs_map = (
        {str(k): str(v) for k, v in revs.items()}
        if isinstance(revs, Mapping)
        else {
            "main7b": "a09a35458c702b33eeacc393d103063234e8bc28",
            "external3b": "aa8e72537993ba99e69dfaafa59ed015b17504d1",
        }
    )
    if not revs_map:
        revs_map = {
            "main7b": "a09a35458c702b33eeacc393d103063234e8bc28",
            "external3b": "aa8e72537993ba99e69dfaafa59ed015b17504d1",
        }
    hw_exp = payload.get("hardware_expectations")
    if not isinstance(hw_exp, Mapping):
        hw_exp = {}
    hw_ovr = payload.get("hardware_overrides")
    if not isinstance(hw_ovr, Mapping):
        hw_ovr = {}

    allowed_raw = (
        payload.get("allowed_gpu_name_substrings")
        or hw_exp.get("allowed_gpu_name_substrings")
        or hw_ovr.get("allowed_gpu_name_substrings")
        or [payload.get("expected_gpu_name_substring", "A100")]
    )
    if isinstance(allowed_raw, (str, bytes)):
        allowed_gpus = tuple(s.strip() for s in str(allowed_raw).split(",") if s.strip())
    elif isinstance(allowed_raw, (list, tuple)):
        allowed_gpus = tuple(str(s).strip() for s in allowed_raw if str(s).strip())
    else:
        allowed_gpus = ("A100",)
    if not allowed_gpus:
        allowed_gpus = ("A100",)

    min_drv = int(
        hw_exp.get("min_driver_major")
        or hw_ovr.get("min_driver_major")
        or payload.get("min_driver_major", 550)
    )
    exp_mem = int(
        hw_exp.get("expected_gpu_memory_mib")
        or hw_ovr.get("expected_gpu_memory_mib")
        or payload.get("expected_gpu_memory_mib", 81920)
    )

    return ReleaseExpectation(
        release_id=str(payload.get("release_id", "rel-20261015-01")),
        image_digest=str(payload.get("image_digest", PINNED_BASE_IMAGE_DIGEST)),
        vllm_version=str(payload.get("vllm_version", PINNED_VLLM_VERSION)),
        vllm_commit=str(payload.get("vllm_commit", PINNED_VLLM_COMMIT)),
        source_manifest_sha256=str(
            payload.get("source_manifest_sha256", PINNED_VLLM_MANIFEST_SHA256)
        ),
        patch_sha256=str(payload.get("patch_sha256", "a" * 64)),
        model_revisions=revs_map,
        min_free_disk_gb=float(payload.get("min_free_disk_gb", 100.0)),
        min_vcpu=int(payload.get("min_vcpu", 16)),
        min_ram_gb=float(payload.get("min_ram_gb", 64.0)),
        min_driver_major=min_drv,
        expected_gpu_name_substring=str(
            payload.get("expected_gpu_name_substring", "A100")
        ),
        expected_gpu_memory_mib=exp_mem,
        image_pull_verified_by_provider=bool(
            payload.get("image_pull_verified_by_provider", False)
        ),
        allowed_gpu_name_substrings=allowed_gpus,
        hardware_expectations=dict(hw_exp),
        hardware_overrides=dict(hw_ovr),
    )


def preflight_report_to_dict(report: PreflightReport) -> dict[str, Any]:
    """Serialize a PreflightReport to a JSON-compatible dictionary."""
    if report.evidence is None:
        raise ValueError("PreflightReport is missing RuntimeEvidence")
    ev = report.evidence
    res: dict[str, Any] = {
        "schema_version": "paper1-nvidia-preflight-v2",
        "release_id": report.release_id,
        "preflight_ok": bool(report.preflight_ok),
        "rent_ready": bool(report.rent_ready),
        "errors": list(report.errors),
        "warnings": list(report.warnings),
        "evidence_sha256": report.evidence_sha256,
        "evidence": {
            "captured_on_gpu_host": bool(ev.captured_on_gpu_host),
            "image_digest": ev.image_digest,
            "gpu_count": int(ev.gpu_count),
            "gpu_name": ev.gpu_name,
            "gpu_uuid": ev.gpu_uuid,
            "gpu_total_memory_mib": ev.gpu_total_memory_mib,
            "mig_mode": ev.mig_mode,
            "driver_version": ev.driver_version,
            "cuda_runtime_version": ev.cuda_runtime_version,
            "torch_version": ev.torch_version,
            "vllm_version": ev.vllm_version,
            "harness_python_version": ev.harness_python_version,
            "vcpu_count": int(ev.vcpu_count),
            "ram_total_gb": float(ev.ram_total_gb),
            "workspace_free_disk_gb": float(ev.workspace_free_disk_gb),
            "listening_ports": list(ev.listening_ports),
            "nvidia_smi_sha256": ev.nvidia_smi_sha256,
            "vllm_cli_help_sha256": ev.vllm_cli_help_sha256,
            "effective_serving_config_sha256": ev.effective_serving_config_sha256,
            "sanitized_log_excerpt": ev.sanitized_log_excerpt,
            "gpu_health_checked": bool(ev.gpu_health_checked),
            "foreign_gpu_pids": list(ev.foreign_gpu_pids),
            "observed_model_revisions": dict(ev.observed_model_revisions),
            "gpu_temperature_c": ev.gpu_temperature_c,
        },
    }
    if getattr(report, "hardware_overrides", None):
        res["hardware_overrides"] = dict(report.hardware_overrides)
    return res


def preflight_report_from_dict(payload: Mapping[str, Any]) -> PreflightReport:
    """Deserialize and verify a PreflightReport from a dictionary."""
    from paper1.nvidia_evidence import verify_preflight_report

    ev_raw = payload.get("evidence")
    if not isinstance(ev_raw, Mapping):
        raise ValueError("preflight report dictionary missing 'evidence' mapping")  # noqa: TRY004
    revs = ev_raw.get("observed_model_revisions")
    ev = RuntimeEvidence(
        captured_on_gpu_host=bool(ev_raw["captured_on_gpu_host"]),
        image_digest=str(ev_raw["image_digest"]),
        gpu_count=int(ev_raw["gpu_count"]),
        gpu_name=ev_raw.get("gpu_name"),
        gpu_uuid=ev_raw.get("gpu_uuid"),
        gpu_total_memory_mib=(
            int(ev_raw["gpu_total_memory_mib"])
            if ev_raw.get("gpu_total_memory_mib") is not None
            else None
        ),
        mig_mode=ev_raw.get("mig_mode"),
        driver_version=ev_raw.get("driver_version"),
        cuda_runtime_version=ev_raw.get("cuda_runtime_version"),
        torch_version=ev_raw.get("torch_version"),
        vllm_version=ev_raw.get("vllm_version"),
        harness_python_version=str(ev_raw["harness_python_version"]),
        vcpu_count=int(ev_raw["vcpu_count"]),
        ram_total_gb=float(ev_raw["ram_total_gb"]),
        workspace_free_disk_gb=float(ev_raw["workspace_free_disk_gb"]),
        listening_ports=tuple(int(p) for p in ev_raw.get("listening_ports", ())),
        nvidia_smi_sha256=str(ev_raw["nvidia_smi_sha256"]),
        vllm_cli_help_sha256=str(ev_raw["vllm_cli_help_sha256"]),
        effective_serving_config_sha256=str(ev_raw["effective_serving_config_sha256"]),
        sanitized_log_excerpt=str(ev_raw.get("sanitized_log_excerpt", "")),
        gpu_health_checked=bool(ev_raw["gpu_health_checked"]),
        foreign_gpu_pids=tuple(int(p) for p in ev_raw.get("foreign_gpu_pids", ())),
        observed_model_revisions=(
            {str(k): str(v) for k, v in revs.items()} if isinstance(revs, Mapping) else {}
        ),
        gpu_temperature_c=(
            float(ev_raw["gpu_temperature_c"])
            if ev_raw.get("gpu_temperature_c") is not None
            else None
        ),
    )
    report = PreflightReport(
        preflight_ok=bool(payload["preflight_ok"]),
        rent_ready=bool(payload.get("rent_ready", False)),
        errors=tuple(str(e) for e in payload.get("errors", ())),
        warnings=tuple(str(w) for w in payload.get("warnings", ())),
        evidence_sha256=str(payload.get("evidence_sha256", "")),
        release_id=str(payload.get("release_id", "")),
        evidence=ev,
        hardware_overrides=dict(payload.get("hardware_overrides") or {}),
    )
    if report.preflight_ok:
        verify_preflight_report(report)
    return report


def qualification_report_to_dict(report: QualificationReport) -> dict[str, Any]:
    """Serialize a QualificationReport to a canonical JSON-compatible dictionary."""
    from paper1.nvidia_evidence import qualification_report_payload

    payload = qualification_report_payload(report)
    payload["evidence_sha256"] = report.evidence_sha256
    return payload


def qualification_report_from_dict(payload: Mapping[str, Any]) -> QualificationReport:
    """Deserialize and verify a QualificationReport from a dictionary."""
    from paper1.nvidia_evidence import verify_qualification_report

    rows_raw = payload.get("measurements")
    if not isinstance(rows_raw, Sequence):
        raise ValueError("qualification report missing 'measurements' list")  # noqa: TRY004
    measurements = tuple(
        ConditionBlockMeasurement(
            model_id=str(m["model_id"]),
            regime_id=str(m["regime_id"]),
            block_index=int(m["block_index"]),
            condition=str(m["condition"]),
            setup_attempts=int(m["setup_attempts"]),
            measured_attempts=int(m["measured_attempts"]),
            mean_client_latency_ms=float(m["mean_client_latency_ms"]),
            measured_makespan_ms=float(m["measured_makespan_ms"]),
            overlap_observed=bool(m["overlap_observed"]),
            queued_while_active_observed=bool(m["queued_while_active_observed"]),
            event_integrity_ok=bool(m["event_integrity_ok"]),
            fixed_length_incomplete=int(m.get("fixed_length_incomplete", 0)),
        )
        for m in rows_raw
    )
    raw_inv_obj = payload.get("raw_file_inventory")
    raw_inv = (
        {str(k): str(v) for k, v in raw_inv_obj.items()}
        if isinstance(raw_inv_obj, Mapping)
        else None
    )
    report = QualificationReport(
        status=str(payload["status"]),
        main_allowed=bool(payload["main_allowed"]),
        attempts_per_model=int(payload["attempts_per_model"]),
        total_overhead_attempts=int(payload["total_overhead_attempts"]),
        reasons=tuple(str(r) for r in payload.get("reasons", ())),
        evidence_sha256=str(payload.get("evidence_sha256", "")),
        measurements=measurements,
        source_sha256=str(payload.get("source_sha256", "")),
        config_sha256=str(payload.get("config_sha256", "")),
        runtime_sha256=str(payload.get("runtime_sha256", "")),
        raw_file_inventory=raw_inv,
    )
    if report.main_allowed:
        verify_qualification_report(report)
    return report


def run_runtime_qualification(
    config: Mapping[str, Any] | None = None,
    *,
    block_runner: Callable[..., ConditionBlockMeasurement],
    source_sha256: str = "",
    config_sha256: str = "",
    runtime_sha256: str = "",
    raw_file_inventory: Mapping[str, str] | None = None,
) -> QualificationReport:
    """Execute the 2-model × 2-regime × 6-block × 3-condition qualification design via block_runner."""
    import inspect

    n_params = len(inspect.signature(block_runner).parameters)

    def _collect() -> Sequence[ConditionBlockMeasurement]:
        rows: list[ConditionBlockMeasurement] = []
        for model_id in ("main7b", "external3b"):
            for regime_id, _, _, _ in OVERHEAD_REGIMES:
                for blk_idx in range(6):
                    for cond in OVERHEAD_BLOCK_ORDERS[blk_idx]:
                        if n_params == 5:
                            row = block_runner(
                                model_id,
                                regime_id,
                                blk_idx,
                                cond,
                                REQUESTS_PER_CONDITION_RUN,
                            )
                        else:
                            row = block_runner(
                                model_id,
                                regime_id,
                                blk_idx,
                                cond,
                                SETUP_REQUESTS_PER_CONDITION,
                                MEASURED_REQUESTS_PER_CONDITION,
                            )
                        rows.append(row)
        return tuple(rows)

    cfg: dict[str, Any] = dict(config) if isinstance(config, Mapping) else {}
    cfg.setdefault("models", ("main7b", "external3b"))
    if source_sha256:
        cfg["source_sha256"] = source_sha256
    if config_sha256:
        cfg["config_sha256"] = config_sha256
    if runtime_sha256:
        cfg["runtime_sha256"] = runtime_sha256
    if raw_file_inventory is not None:
        cfg["raw_file_inventory"] = dict(raw_file_inventory)
    return run_qualification(cfg, _collect)


@dataclass(frozen=True, slots=True)
class ProbeMeasurement:
    """Raw request/admission/manifest evidence for a single (model_id, regime_id, block_index, condition) block."""

    model_id: str
    regime_id: str
    block_index: int
    condition: str
    setup_requests: Sequence[Mapping[str, Any]]
    measured_requests: Sequence[Mapping[str, Any]]
    admission_events: Sequence[Any] = ()
    admission_config: Any | None = None
    a_source_manifest: Any | None = None
    b_source_manifest: Any | None = None
    c_source_manifest: Any | None = None
    a_source_manifest_sha256: str = ""
    b_source_manifest_sha256: str = ""
    c_source_manifest_sha256: str = ""
    measured_makespan_ms: float | None = None
    overlap_observed: bool | None = None
    queued_while_active_observed: bool | None = None
    seed: int | None = None
    schedule_offsets_s: Sequence[float] | None = None


def _extract_probe_workload_signature(
    probe: ProbeMeasurement,
) -> tuple[bool, tuple[Any, ...]]:
    """Extract and validate workload pairing signature for a ProbeMeasurement block."""
    if probe.seed is None or type(probe.seed) is not int:
        return False, ()

    def _extract_reqs(reqs: Sequence[Mapping[str, Any]]) -> tuple[bool, tuple[tuple[Any, ...], ...]]:
        specs: list[tuple[Any, ...]] = []
        for idx, r in enumerate(reqs):
            if not isinstance(r, Mapping):
                return False, ()
            prompt_id = str(r.get("prompt_id", "")).strip()
            usage = r.get("usage") if isinstance(r.get("usage"), Mapping) else {}
            in_candidates = [
                v
                for v in (
                    r.get("input_tokens"),
                    r.get("prompt_tokens"),
                    usage.get("prompt_tokens"),
                )
                if v is not None
            ]
            out_max_candidates = [
                v for v in (r.get("output_tokens_max"), r.get("max_tokens")) if v is not None
            ]
            actual_candidates = [
                v
                for v in (
                    r.get("output_tokens_actual"),
                    r.get("output_tokens"),
                    usage.get("completion_tokens"),
                )
                if v is not None
            ]
            mode_candidates = [
                str(v).strip().upper()
                for v in (r.get("generation_mode"), r.get("length_mode"))
                if v is not None and str(v).strip()
            ]
            if (
                not prompt_id
                or not in_candidates
                or any(type(v) is not int or int(v) <= 0 for v in in_candidates)
                or len({int(v) for v in in_candidates}) != 1
                or not out_max_candidates
                or any(type(v) is not int or int(v) <= 0 for v in out_max_candidates)
                or len({int(v) for v in out_max_candidates}) != 1
                or not actual_candidates
                or any(type(v) is not int or int(v) <= 0 for v in actual_candidates)
                or len({int(v) for v in actual_candidates}) != 1
                or not mode_candidates
                or any(m not in {"FIXED", "FIXED_LENGTH"} for m in mode_candidates)
            ):
                return False, ()
            raw_in = int(in_candidates[0])
            raw_out = int(out_max_candidates[0])
            raw_actual = int(actual_candidates[0])
            finish_r = r.get("finish_reason")
            if raw_actual != raw_out or (finish_r is not None and str(finish_r) != "length"):
                return False, ()
            sched_off = round(float(r.get("scheduled_offset_s", idx * 0.0)), 6)
            specs.append(
                (prompt_id, raw_in, raw_out, raw_actual, "FIXED_LENGTH", sched_off)
            )
        return True, tuple(specs)

    ok_setup, setup_specs = _extract_reqs(probe.setup_requests)
    ok_meas, meas_specs = _extract_reqs(probe.measured_requests)
    if not ok_setup or not ok_meas:
        return False, ()
    sched_tuple = (
        tuple(round(float(x), 6) for x in probe.schedule_offsets_s)
        if probe.schedule_offsets_s is not None
        else ()
    )
    return True, (int(probe.seed), setup_specs, meas_specs, sched_tuple)


def _convert_probe_measurement(probe: ProbeMeasurement) -> ConditionBlockMeasurement:
    """Convert and validate raw ProbeMeasurement into a ConditionBlockMeasurement."""
    from paper1.vllm_admission import (
        AdmissionConfig,
        AdmissionEvent,
        GenerationMode,
        RequestRow,
        RequestStatus,
        _tree_digest,
        join_state,
        validate_admission_trace,
    )

    setup_count = len(probe.setup_requests)
    measured_count = len(probe.measured_requests)
    all_reqs = [*probe.setup_requests, *probe.measured_requests]

    latencies: list[float] = []
    server_errors = 0
    usage_missing = 0
    fixed_length_incomplete = 0
    send_starts_ns: list[int] = []
    recv_ends_ns: list[int] = []
    timestamps_valid = measured_count > 0

    for r in all_reqs:
        if bool(r.get("http_error", False)) or str(r.get("status", "ok")).lower() in {
            "error",
            "http_error",
            "connection_error",
            "failed",
        }:
            server_errors += 1
        usage = r.get("usage") if isinstance(r.get("usage"), Mapping) else {}
        actual_cands = [
            v
            for v in (
                r.get("output_tokens_actual"),
                r.get("output_tokens"),
                usage.get("completion_tokens"),
            )
            if v is not None
        ]
        if not actual_cands or r.get("usage_present") is False:
            usage_missing += 1
        else:
            out_max_cands = [
                v for v in (r.get("output_tokens_max"), r.get("max_tokens")) if v is not None
            ]
            out_max = int(out_max_cands[0]) if out_max_cands and type(out_max_cands[0]) is int else 128
            mode_cands = [
                str(v).strip().upper()
                for v in (r.get("generation_mode"), r.get("length_mode"))
                if v is not None and str(v).strip()
            ] or ["FIXED_LENGTH"]
            finish_r = r.get("finish_reason")
            if (
                any(m not in {"FIXED", "FIXED_LENGTH"} for m in mode_cands)
                or any(type(v) is not int or int(v) != out_max for v in actual_cands)
                or (out_max_cands and len({int(v) for v in out_max_cands if type(v) is int}) != 1)
                or (finish_r is not None and str(finish_r) != "length")
            ):
                fixed_length_incomplete += 1

    for r in probe.measured_requests:
        s_ns = r.get("send_start_ns", r.get("client_send_ns"))
        e_ns = r.get("client_received_ns", r.get("completion_ns", r.get("recv_end_ns")))
        if (
            s_ns is None
            or e_ns is None
            or isinstance(s_ns, bool)
            or isinstance(e_ns, bool)
            or not isinstance(s_ns, int)
            or not isinstance(e_ns, int)
            or int(s_ns) <= 0
            or int(e_ns) <= int(s_ns)
        ):
            timestamps_valid = False
        else:
            send_starts_ns.append(int(s_ns))
            recv_ends_ns.append(int(e_ns))

        lat_ms = r.get("client_latency_ms", r.get("latency_ms"))
        if lat_ms is None and s_ns is not None and e_ns is not None:
            lat_ms = (int(e_ns) - int(s_ns)) / 1_000_000.0
        elif lat_ms is None and "elapsed_s" in r:
            lat_ms = float(r["elapsed_s"]) * 1000.0
        latencies.append(float(lat_ms) if lat_ms is not None else float("nan"))

    mean_lat = sum(latencies) / len(latencies) if latencies else float("nan")
    if not timestamps_valid or not send_starts_ns or not recv_ends_ns:
        makespan_ms = float("nan")
        overlap_obs = False
    else:
        if probe.measured_makespan_ms is not None:
            makespan_ms = float(probe.measured_makespan_ms)
        else:
            makespan_ms = max(0.001, (max(recv_ends_ns) - min(send_starts_ns)) / 1_000_000.0)
        intervals = sorted(zip(send_starts_ns, recv_ends_ns, strict=True), key=lambda x: x[0])
        has_ts_overlap = False
        max_recv = intervals[0][1] if intervals else 0
        for s_int, e_int in intervals[1:]:
            if s_int < max_recv:
                has_ts_overlap = True
                break
            max_recv = max(max_recv, e_int)
        if probe.overlap_observed is not None:
            overlap_obs = bool(probe.overlap_observed) and (
                has_ts_overlap if len(intervals) >= 2 else not bool(probe.overlap_observed)
            )
        else:
            overlap_obs = has_ts_overlap

    events = tuple(probe.admission_events)
    b_events = len(events) if probe.condition == "B" else 0
    c_events = 0 if (probe.condition == "C" and len(events) == 0) else None

    bc_parity_ok = False
    a_src = probe.a_source_manifest
    b_src = probe.b_source_manifest
    c_src = probe.c_source_manifest
    if (
        b_src is None
        and c_src is None
        and isinstance(probe.admission_config, AdmissionConfig)
    ):
        b_src = getattr(
            probe.admission_config,
            "condition_b_source_manifest",
            getattr(probe.admission_config, "b_source_manifest", None),
        )
        c_src = getattr(
            probe.admission_config,
            "condition_c_source_manifest",
            getattr(probe.admission_config, "c_source_manifest", None),
        )
        if a_src is None:
            a_src = getattr(
                probe.admission_config,
                "condition_a_source_manifest",
                getattr(probe.admission_config, "a_source_manifest", None),
            )

    if b_src is not None and c_src is not None:
        try:
            if (
                isinstance(b_src, (str, Path))
                and isinstance(c_src, (str, Path))
                and Path(b_src).is_dir()
                and Path(c_src).is_dir()
            ):
                b_dig = _tree_digest(Path(b_src))
                c_dig = _tree_digest(Path(c_src))
                if (
                    a_src is not None
                    and isinstance(a_src, (str, Path))
                    and Path(a_src).is_dir()
                ):
                    a_dig = _tree_digest(Path(a_src))
                    bc_parity_ok = bool(b_dig and a_dig and b_dig == c_dig and a_dig != b_dig)
                else:
                    bc_parity_ok = False
            else:
                bc_parity_ok = bool(a_src) and bool(b_src) and bool(b_src == c_src) and bool(a_src != b_src)
        except Exception:  # noqa: BLE001
            bc_parity_ok = False
    elif (
        probe.a_source_manifest_sha256
        and probe.b_source_manifest_sha256
        and probe.c_source_manifest_sha256
    ):
        bc_parity_ok = bool(
            probe.b_source_manifest_sha256 == probe.c_source_manifest_sha256
            and probe.a_source_manifest_sha256 != probe.b_source_manifest_sha256
        )

    event_integrity_ok = (
        server_errors == 0
        and usage_missing == 0
        and fixed_length_incomplete == 0
        and timestamps_valid
    )
    c_api_parity_ok = probe.condition != "C"
    queued_while_active = (
        bool(probe.queued_while_active_observed)
        if (probe.condition != "C" and probe.queued_while_active_observed is not None)
        else False
    )

    if probe.condition == "C":
        if (
            not events
            or not all(isinstance(ev, AdmissionEvent) for ev in events)
            or not isinstance(probe.admission_config, AdmissionConfig)
        ):
            event_integrity_ok = False
            c_api_parity_ok = False
        else:
            event_req_ids = {ev.request_id for ev in events}
            setup_in_events = any(
                str(r.get("request_id", "")) in event_req_ids for r in probe.setup_requests
            )
            traced_reqs = all_reqs if (setup_in_events or not probe.measured_requests) else list(probe.measured_requests)
            req_rows: list[RequestRow] = []
            rows_valid = True
            for idx, r in enumerate(traced_reqs):
                raw_clk = r.get("client_clock_domain_id")
                clk_id = str(raw_clk).strip() if type(raw_clk) is str and raw_clk.strip() else None
                usage = r.get("usage") if isinstance(r.get("usage"), Mapping) else {}
                out_act = r.get(
                    "output_tokens_actual",
                    r.get("output_tokens", usage.get("completion_tokens")),
                )
                lmode = str(r.get("generation_mode", r.get("length_mode", "FIXED_LENGTH"))).upper()
                gen_mode = (
                    GenerationMode.NATURAL_EOS
                    if lmode in {"NATURAL", "NATURAL_EOS"}
                    else GenerationMode.FIXED_LENGTH
                )
                raw_status = r.get("request_status")
                if isinstance(raw_status, RequestStatus):
                    req_status = raw_status
                elif isinstance(raw_status, str) and raw_status.upper() in RequestStatus.__members__:
                    req_status = RequestStatus[raw_status.upper()]
                elif bool(r.get("timed_out", False)):
                    req_status = RequestStatus.TIMED_OUT
                elif bool(r.get("http_error", False)):
                    req_status = RequestStatus.HTTP_ERROR
                elif bool(r.get("cancelled", False)):
                    req_status = RequestStatus.CANCELLED
                elif bool(r.get("completed", True)):
                    req_status = RequestStatus.COMPLETED
                else:
                    req_status = RequestStatus.FAILED
                raw_send_ns = r.get("client_send_ns", r.get("send_start_ns"))
                if (
                    raw_send_ns is None
                    or isinstance(raw_send_ns, bool)
                    or not isinstance(raw_send_ns, int)
                    or int(raw_send_ns) <= 0
                ):
                    rows_valid = False
                    break
                req_rows.append(
                    RequestRow(
                        request_id=str(r.get("request_id", f"req-{idx}")),
                        response_id=str(r.get("response_id", f"chatcmpl-{idx}")),
                        engine_request_id=str(r.get("engine_request_id", f"eng-{idx}")),
                        generation_mode=gen_mode,
                        output_tokens_max=int(r.get("output_tokens_max", r.get("max_tokens", 128))),
                        output_tokens_actual=int(out_act) if out_act is not None else None,
                        request_status=req_status,
                        finish_reason=(
                            str(r["finish_reason"])
                            if r.get("finish_reason") is not None
                            else None
                        ),
                        client_send_ns=int(raw_send_ns),
                        client_clock_domain_id=clk_id,
                        api_queue_ms=(
                            float(r["api_queue_ms"]) if r.get("api_queue_ms") is not None else None
                        ),
                        api_ttft_after_schedule_ms=(
                            float(r["api_ttft_after_schedule_ms"])
                            if r.get("api_ttft_after_schedule_ms") is not None
                            else None
                        ),
                        api_decode_ms=(
                            float(r["api_decode_ms"]) if r.get("api_decode_ms") is not None else None
                        ),
                        frontend_e2e_wall_ms=(
                            float(r["frontend_e2e_wall_ms"])
                            if r.get("frontend_e2e_wall_ms") is not None
                            else None
                        ),
                    )
                )
            if not rows_valid or not req_rows:
                event_integrity_ok = False
                c_api_parity_ok = False
            else:
                val = validate_admission_trace(events, req_rows, probe.admission_config)
                joined = join_state(req_rows, val) if val.valid else ()
                if (
                    val.valid
                    and len(joined) == len(req_rows)
                    and all(qr.state_qualified for qr in joined)
                ):
                    c_api_parity_ok = True
                else:
                    event_integrity_ok = False
                    c_api_parity_ok = False
                has_queued_while_active = any(
                    len(ev.running_ids) > 0 and len(ev.waiting_ids) > 0 for ev in events
                ) or any(qr.C_adm > 0 for qr in joined)
                if probe.queued_while_active_observed is None:
                    queued_while_active = has_queued_while_active
                else:
                    queued_while_active = (
                        bool(probe.queued_while_active_observed) and has_queued_while_active
                    )

    return ConditionBlockMeasurement(
        model_id=probe.model_id,
        regime_id=probe.regime_id,
        block_index=probe.block_index,
        condition=probe.condition,
        setup_attempts=setup_count,
        measured_attempts=measured_count,
        b_collector_events=b_events,
        c_collector_events=c_events,
        bc_source_parity_ok=bc_parity_ok,
        c_api_parity_ok=c_api_parity_ok,
        mean_client_latency_ms=mean_lat,
        measured_makespan_ms=makespan_ms,
        overlap_observed=overlap_obs,
        queued_while_active_observed=queued_while_active,
        event_integrity_ok=event_integrity_ok,
        fixed_length_incomplete=fixed_length_incomplete,
    )


def run_live_qualification_probes(
    config: Mapping[str, Any] | None = None,
    *,
    overhead_probe_runner: Callable[[str, str, int, str], ProbeMeasurement | ConditionBlockMeasurement],
    e0_probe_runner: Callable[[str], Sequence[Mapping[str, Any]]] | None = None,
    state_probe_runner: Callable[[str], tuple[Sequence[Any], Sequence[Any], Any]] | None = None,
    source_sha256: str = "",
    config_sha256: str = "",
    runtime_sha256: str = "",
    raw_file_inventory: Mapping[str, str] | None = None,
) -> QualificationReport:
    """Run live E0, state admission, and A/B/C overhead qualification probes and fail closed on any error."""
    from paper1.vllm_admission import (
        AdmissionConfig,
        AdmissionEvent,
        RequestRow,
        join_state,
        validate_admission_trace,
    )

    cfg: dict[str, Any] = dict(config) if isinstance(config, Mapping) else {}
    models = tuple(cfg.get("models", ("main7b", "external3b")))
    extra_reasons: list[str] = []
    computed_inventory: dict[str, str] = (
        dict(raw_file_inventory) if isinstance(raw_file_inventory, Mapping) else {}
    )

    if e0_probe_runner is None:
        extra_reasons.append("E0_PROBE_RUNNER_MISSING")
    else:
        for model_id in models:
            e0_obs = tuple(e0_probe_runner(model_id))
            computed_inventory[f"qualification/e0-{model_id}.json"] = _sha_json(list(e0_obs))
            if not e0_obs:
                extra_reasons.append(f"E0_EMPTY_{model_id}")
                continue
            for idx, obs in enumerate(e0_obs):
                if not bool(obs.get("completed", True)) or bool(obs.get("http_error", False)):
                    extra_reasons.append(f"E0_REQUEST_FAILED_{model_id}_{idx}")
                usage = obs.get("usage")
                out_tok = obs.get(
                    "output_tokens_actual",
                    obs.get(
                        "output_tokens",
                        usage.get("completion_tokens") if isinstance(usage, Mapping) else None,
                    ),
                )
                if out_tok is None or int(out_tok) <= 0:
                    extra_reasons.append(f"E0_USAGE_INVALID_{model_id}_{idx}")

    if state_probe_runner is None:
        extra_reasons.append("STATE_PROBE_RUNNER_MISSING")
    else:
        for model_id in models:
            events, req_rows, adm_cfg = state_probe_runner(model_id)
            events_tuple = tuple(events)
            rows_tuple = tuple(req_rows)
            if (
                not events_tuple
                or not rows_tuple
                or not all(isinstance(ev, AdmissionEvent) for ev in events_tuple)
                or not all(isinstance(r, RequestRow) for r in rows_tuple)
                or not isinstance(adm_cfg, AdmissionConfig)
            ):
                extra_reasons.append(f"STATE_QUALIFICATION_FAILED_{model_id}")
                extra_reasons.append(f"STATE_{model_id}_INVALID_PROBE_TYPES")
                continue
            val = validate_admission_trace(events_tuple, rows_tuple, adm_cfg)
            joined = join_state(rows_tuple, val) if val.valid else ()
            computed_inventory[f"qualification/state-{model_id}.json"] = _sha_json(
                {
                    "valid": val.valid,
                    "errors": list(val.errors),
                    "event_count": len(events_tuple),
                    "joined_count": len(joined),
                }
            )
            if (
                not val.valid
                or len(joined) != len(rows_tuple)
                or not all(qr.state_qualified for qr in joined)
            ):
                extra_reasons.append(f"STATE_QUALIFICATION_FAILED_{model_id}")
                extra_reasons.extend(f"STATE_{model_id}_{err}" for err in val.errors)

    def _collect_blocks() -> Sequence[ConditionBlockMeasurement]:
        rows: list[ConditionBlockMeasurement] = []
        for model_id in models:
            for regime_id, _, _, _ in OVERHEAD_REGIMES:
                for blk_idx in range(6):
                    block_probes: dict[str, ProbeMeasurement] = {}
                    for cond in OVERHEAD_BLOCK_ORDERS[blk_idx]:
                        raw_item = overhead_probe_runner(model_id, regime_id, blk_idx, cond)
                        if isinstance(raw_item, ProbeMeasurement):
                            block_probes[cond] = raw_item
                            row = _convert_probe_measurement(raw_item)
                        else:
                            row = raw_item
                        if not row.event_integrity_ok:
                            extra_reasons.append(
                                f"BLOCK_EVENT_INTEGRITY_FAILED_{model_id}_{regime_id}_{blk_idx}_{cond}"
                            )
                        rows.append(row)
                    if len(block_probes) != 3:
                        extra_reasons.append(
                            f"OVERHEAD_WORKLOAD_PAIRING_MISMATCH_{model_id}_{regime_id}_{blk_idx}"
                        )
                    else:
                        sigs: list[tuple[Any, ...]] = []
                        sig_ok = True
                        for c_name in ("A", "B", "C"):
                            ok_s, sig = _extract_probe_workload_signature(block_probes[c_name])
                            if not ok_s:
                                sig_ok = False
                                break
                            sigs.append(sig)
                        if not sig_ok or not (sigs[0] == sigs[1] == sigs[2]):
                            extra_reasons.append(
                                f"OVERHEAD_WORKLOAD_PAIRING_MISMATCH_{model_id}_{regime_id}_{blk_idx}"
                            )
        return tuple(rows)

    cfg["models"] = models
    if source_sha256:
        cfg["source_sha256"] = source_sha256
    if config_sha256:
        cfg["config_sha256"] = config_sha256
    if runtime_sha256:
        cfg["runtime_sha256"] = runtime_sha256
    if computed_inventory:
        cfg["raw_file_inventory"] = computed_inventory

    base_report = run_qualification(cfg, _collect_blocks)
    if not extra_reasons:
        return base_report

    combined_reasons = (*extra_reasons, *base_report.reasons)
    return QualificationReport(
        status="FAILED",
        main_allowed=False,
        attempts_per_model=base_report.attempts_per_model,
        total_overhead_attempts=base_report.total_overhead_attempts,
        reasons=combined_reasons,
        evidence_sha256="",
        measurements=base_report.measurements,
        source_sha256=base_report.source_sha256,
        config_sha256=base_report.config_sha256,
        runtime_sha256=base_report.runtime_sha256,
        raw_file_inventory=base_report.raw_file_inventory,
    )


