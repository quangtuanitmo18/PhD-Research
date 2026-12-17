"""Runtime capture, preflight verification, compatibility checks, and qualification gates."""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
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
    AdmissionTraceMissingError,
)

PINNED_BASE_IMAGE_DIGEST = (
    "sha256:e1c1ff1af9a15921bfa11d1d95047258c1797392cdbfa296e7639da446b23f97"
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
    base_image_digest: str = PINNED_BASE_IMAGE_DIGEST
    built_image_digest: str = ""
    build_code_sha256: str = ""
    release_descriptor_sha256: str = ""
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
    serving_config_source: str = "unverified"
    base_image_digest: str = ""
    built_image_digest: str = ""
    container_image_identity_source: str = "unverified"
    probe_status: Mapping[str, str] = field(default_factory=dict)
    probe_errors: tuple[str, ...] = ()
    listening_sockets: tuple[Mapping[str, Any], ...] = ()
    # Host CPU identity (diagnostic; None for evidence written before the field existed).
    host_cpu: Mapping[str, Any] | None = None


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


def _probe_linux_ram_gb(
    proc_meminfo_path: Path | str | None = None,
    cgroup_v2_path: Path | str | None = None,
    cgroup_v1_path: Path | str | None = None,
) -> str:
    """Measure effective total RAM in GB, accounting for cgroup v1/v2 limits (fail-closed on corrupted cgroups)."""
    meminfo_file = Path(proc_meminfo_path or "/proc/meminfo")
    host_bytes: int | None = None

    if proc_meminfo_path is not None and (meminfo_file.is_symlink() or not meminfo_file.is_file()):
        return ""

    if meminfo_file.exists() or meminfo_file.is_symlink():
        if meminfo_file.is_symlink() or not meminfo_file.is_file():
            return ""
        try:
            for line in meminfo_file.read_text(encoding="utf-8").splitlines():
                if line.startswith("MemTotal:"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit() and int(parts[1]) > 0:
                        host_bytes = int(parts[1]) * 1024
                        break
                    return ""
        except (OSError, UnicodeDecodeError):
            return ""

    if host_bytes is None:
        if proc_meminfo_path is not None or platform.system() == "Linux":
            return ""
        if sys.platform == "darwin":
            with suppress(OSError, subprocess.SubprocessError, ValueError):
                out = subprocess.check_output(
                    ["sysctl", "-n", "hw.memsize"], text=True, timeout=2.0
                )
                if out.strip().isdigit():
                    host_bytes = int(out.strip())
        if host_bytes is None:
            with suppress(ValueError, OSError, AttributeError):
                pages = os.sysconf("SC_PHYS_PAGES")
                page_size = os.sysconf("SC_PAGE_SIZE")
                if pages > 0 and page_size > 0:
                    host_bytes = pages * page_size

    if host_bytes is None or host_bytes <= 0:
        return ""

    effective_bytes = host_bytes

    # cgroup v2: fail closed if present or explicitly configured and unreadable/corrupted
    cg2_file = Path(cgroup_v2_path or "/sys/fs/cgroup/memory.max")
    if not (cg2_file.exists() or cg2_file.is_symlink()) and cgroup_v2_path is None:
        alt_cg2 = Path("/sys/fs/cgroup/memory/memory.max")
        if alt_cg2.exists() or alt_cg2.is_symlink():
            cg2_file = alt_cg2
    if cgroup_v2_path is not None and not (cg2_file.exists() or cg2_file.is_symlink()):
        return ""
    if cg2_file.exists() or cg2_file.is_symlink():
        if cg2_file.is_symlink() or not cg2_file.is_file():
            return ""
        try:
            val_str = cg2_file.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            return ""
        if not val_str:
            return ""
        if val_str == "max":
            pass
        elif val_str.isdigit():
            cg2_limit = int(val_str)
            if cg2_limit <= 0:
                return ""
            if cg2_limit < (1 << 62):
                effective_bytes = min(effective_bytes, cg2_limit)
        else:
            return ""

    # cgroup v1: fail closed if present or explicitly configured and unreadable/corrupted
    cg1_file = Path(cgroup_v1_path or "/sys/fs/cgroup/memory/memory.limit_in_bytes")
    if not (cg1_file.exists() or cg1_file.is_symlink()) and cgroup_v1_path is None:
        alt_cg1 = Path("/sys/fs/cgroup/memory.limit_in_bytes")
        if alt_cg1.exists() or alt_cg1.is_symlink():
            cg1_file = alt_cg1
    if cgroup_v1_path is not None and not (cg1_file.exists() or cg1_file.is_symlink()):
        return ""
    if cg1_file.exists() or cg1_file.is_symlink():
        if cg1_file.is_symlink() or not cg1_file.is_file():
            return ""
        try:
            val_str = cg1_file.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            return ""
        if not val_str:
            return ""
        if val_str in ("-1", "max"):
            pass
        elif val_str.isdigit():
            cg1_limit = int(val_str)
            if cg1_limit <= 0:
                return ""
            if cg1_limit < (1 << 62):
                effective_bytes = min(effective_bytes, cg1_limit)
        else:
            return ""

    return f"{effective_bytes / (1024 ** 3):.2f}"


def _probe_linux_vcpu(
    cgroup_v2_path: Path | str | None = None,
    cgroup_v1_quota_path: Path | str | None = None,
    cgroup_v1_period_path: Path | str | None = None,
    base_cpu_override: float | None = None,
) -> str:
    """Measure effective vCPU count considering affinity and cgroups (fail-closed on corrupted cgroups)."""
    if base_cpu_override is not None:
        try:
            base_cpus = float(base_cpu_override)
        except (TypeError, ValueError):
            return ""
        if not math.isfinite(base_cpus) or base_cpus <= 0:
            return ""
    else:
        try:
            base_cpus = float(len(os.sched_getaffinity(0)))  # type: ignore[attr-defined]
        except (AttributeError, OSError):
            cpu_cnt = os.cpu_count()
            if cpu_cnt is None or cpu_cnt <= 0:
                return ""
            base_cpus = float(cpu_cnt)
        if base_cpus <= 0:
            return ""

    effective_cpus = base_cpus

    # cgroup v2: fail closed if present or explicitly configured and unreadable/corrupted
    cg2_file = Path(cgroup_v2_path or "/sys/fs/cgroup/cpu.max")
    if not (cg2_file.exists() or cg2_file.is_symlink()) and cgroup_v2_path is None:
        alt_cg2 = Path("/sys/fs/cgroup/cpu/cpu.max")
        if alt_cg2.exists() or alt_cg2.is_symlink():
            cg2_file = alt_cg2
    if cgroup_v2_path is not None and not (cg2_file.exists() or cg2_file.is_symlink()):
        return ""
    if cg2_file.exists() or cg2_file.is_symlink():
        if cg2_file.is_symlink() or not cg2_file.is_file():
            return ""
        try:
            toks = cg2_file.read_text(encoding="utf-8").strip().split()
        except (OSError, UnicodeDecodeError):
            return ""
        if not toks or len(toks) > 2:
            return ""
        if toks[0] == "max":
            if len(toks) == 2 and (not toks[1].isdigit() or int(toks[1]) <= 0):
                return ""
        elif len(toks) == 2 and toks[0].isdigit() and toks[1].isdigit():
            quota, period = int(toks[0]), int(toks[1])
            if quota <= 0 or period <= 0:
                return ""
            effective_cpus = min(effective_cpus, quota / period)
        else:
            return ""

    # cgroup v1: fail closed if present or explicitly configured and unreadable/corrupted
    q_file = Path(cgroup_v1_quota_path or "/sys/fs/cgroup/cpu/cpu.cfs_quota_us")
    if not (q_file.exists() or q_file.is_symlink()) and cgroup_v1_quota_path is None:
        alt_q = Path("/sys/fs/cgroup/cpu.cfs_quota_us")
        if alt_q.exists() or alt_q.is_symlink():
            q_file = alt_q
    p_file = Path(cgroup_v1_period_path or "/sys/fs/cgroup/cpu/cpu.cfs_period_us")
    if not (p_file.exists() or p_file.is_symlink()) and cgroup_v1_period_path is None:
        alt_p = Path("/sys/fs/cgroup/cpu.cfs_period_us")
        if alt_p.exists() or alt_p.is_symlink():
            p_file = alt_p

    v1_explicit = cgroup_v1_quota_path is not None or cgroup_v1_period_path is not None
    v1_any_exists = (
        q_file.exists() or q_file.is_symlink() or p_file.exists() or p_file.is_symlink()
    )
    if v1_explicit or v1_any_exists:
        if (
            q_file.is_symlink()
            or not q_file.is_file()
            or p_file.is_symlink()
            or not p_file.is_file()
        ):
            return ""
        try:
            q_str = q_file.read_text(encoding="utf-8").strip()
            p_str = p_file.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            return ""
        if not q_str or not p_str or not p_str.isdigit() or int(p_str) <= 0:
            return ""
        period = int(p_str)
        if q_str == "-1":
            pass
        elif q_str.isdigit() and int(q_str) > 0:
            quota = int(q_str)
            effective_cpus = min(effective_cpus, quota / period)
        else:
            return ""

    if effective_cpus <= 0:
        return ""
    return str(max(1, int(effective_cpus)))


def _has_symlink_component(path: Path) -> bool:
    """Return True if path or any of its ancestor components is a symbolic link."""
    raw = os.path.abspath(path) if ".." not in Path(path).parts else str(path)
    if sys.platform == "darwin":
        for prefix in ("/var/", "/tmp/", "/etc/"):
            if raw.startswith(prefix):
                raw = "/private" + raw
                break
        if raw in {"/var", "/tmp", "/etc"}:
            raw = "/private" + raw
    cur = Path(raw)
    if os.path.islink(cur):
        return True
    for parent in cur.parents:
        if os.path.islink(parent):
            return True
    return False


_EPHEMERAL_ROOT_FSTYPES: frozenset[str] = frozenset(
    {"rootfs", "tmpfs", "ramfs", "devtmpfs"}
)

# Default mount table on Linux (decision 2026-11-20-paper1-v4-preflight-probes-note.md, Part A).
_DEFAULT_PROC_MOUNTS_PATH = Path("/proc/self/mounts")


def _verify_persistent_workspace_mount(
    workspace_dir: Path,
    *,
    proc_mounts_path: Path | str | None = None,
    root_path: Path | str = "/",
) -> bool:
    """Verify that workspace_dir is mounted as a persistent filesystem and has not fallen back to container rootfs."""
    mounts_file: Path | None = None
    if proc_mounts_path is not None:
        mounts_file = Path(proc_mounts_path)
    elif platform.system() == "Linux":
        # /proc/mounts is the symlink "self/mounts" on every Linux host; read its target, which is a
        # regular file. An explicit proc_mounts_path that is a symlink is still refused below.
        mounts_file = _DEFAULT_PROC_MOUNTS_PATH

    ws_norm = os.path.abspath(workspace_dir)
    if mounts_file is not None:
        if mounts_file.is_symlink() or not mounts_file.is_file():
            return False
        try:
            lines = mounts_file.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            return False
        best_mount_point: str | None = None
        best_fstype: str | None = None
        for raw_line in lines:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) < 3:
                return False
            mp = parts[1].replace("\\040", " ")
            fstype = parts[2].strip().lower()
            mp_norm = os.path.abspath(mp)
            if ws_norm == mp_norm or (
                mp_norm != "/" and ws_norm.startswith(mp_norm.rstrip("/") + "/")
            ) or mp_norm == "/":
                if best_mount_point is None or len(mp_norm) > len(best_mount_point):
                    best_mount_point = mp_norm
                    best_fstype = fstype
        if (
            best_mount_point is None
            or best_mount_point == "/"
            or best_fstype is None
            or best_fstype in _EPHEMERAL_ROOT_FSTYPES
        ):
            return False
        return True

    try:
        ws_stat = os.stat(workspace_dir, follow_symlinks=False)
        root_stat = os.stat(root_path, follow_symlinks=False)
    except OSError:
        return False
    if ws_stat.st_dev == root_stat.st_dev and not os.path.ismount(workspace_dir):
        return False
    return True


def _probe_free_disk_gb(
    campaign_dir: Path | str | None = None,
    workspace_path: Path | str | None = None,
    *,
    runtime_cfg: Mapping[str, Any] | None = None,
    proc_mounts_path: Path | str | None = None,
    require_persistent_mount: bool | None = None,
) -> str:
    """Measure free disk space in GB strictly on the persistent /workspace volume without rootfs or '.' fallback."""
    if isinstance(runtime_cfg, Mapping) and any(
        k in runtime_cfg
        for k in ("workspace_path", "proc_mounts_path", "require_persistent_mount")
    ):
        return "ERROR:WORKSPACE_DISK_PROBE_FAILED"

    if workspace_path is not None:
        target_workspace = Path(workspace_path)
    else:
        target_workspace = Path("/workspace")

    if (
        _has_symlink_component(target_workspace)
        or not target_workspace.exists()
        or not target_workspace.is_dir()
    ):
        return "ERROR:WORKSPACE_DISK_PROBE_FAILED"

    eff_mounts = proc_mounts_path
    must_check_mount = (
        True if require_persistent_mount is None else bool(require_persistent_mount)
    )

    if must_check_mount and not _verify_persistent_workspace_mount(
        target_workspace,
        proc_mounts_path=eff_mounts,
    ):
        return "ERROR:WORKSPACE_DISK_PROBE_FAILED"

    if campaign_dir is not None:
        camp_p = Path(campaign_dir)
        if _has_symlink_component(camp_p):
            return "ERROR:WORKSPACE_DISK_PROBE_FAILED"
        if must_check_mount and camp_p.exists():
            try:
                ws_abs = os.path.abspath(target_workspace)
                camp_abs = os.path.abspath(camp_p)
                if eff_mounts is not None:
                    if camp_abs != ws_abs and not camp_abs.startswith(ws_abs.rstrip("/") + "/"):
                        return "ERROR:WORKSPACE_DISK_PROBE_FAILED"
                elif os.stat(camp_p, follow_symlinks=False).st_dev != os.stat(
                    target_workspace, follow_symlinks=False
                ).st_dev:
                    return "ERROR:WORKSPACE_DISK_PROBE_FAILED"
            except OSError:
                return "ERROR:WORKSPACE_DISK_PROBE_FAILED"

    try:
        usage = shutil.disk_usage(target_workspace)
    except OSError:
        return "ERROR:WORKSPACE_DISK_PROBE_FAILED"

    return f"{usage.free / (1024 ** 3):.2f}"


def _probe_listening_ports(
    tcp_path: Path | str | None = None,
    tcp6_path: Path | str | None = None,
) -> str:
    """Inspect listening TCP ports from /proc/net/tcp and /proc/net/tcp6 (state 0A = TCP_LISTEN).

    Fails closed by returning ``ERROR:LISTENING_PORTS_PROBE_FAILED`` if neither /proc/net/tcp*
    nor ``ss -lnt`` can be validly read and parsed.
    """
    ports: set[int] = set()
    valid_proc_tables = 0

    paths = [
        Path(tcp_path or "/proc/net/tcp"),
        Path(tcp6_path or "/proc/net/tcp6"),
    ]
    for p_path in paths:
        if p_path.exists() or p_path.is_symlink():
            if p_path.is_symlink() or not p_path.is_file():
                return "ERROR:LISTENING_PORTS_PROBE_FAILED"
            try:
                lines = p_path.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                return "ERROR:LISTENING_PORTS_PROBE_FAILED"
            if not lines or "local_address" not in lines[0]:
                return "ERROR:LISTENING_PORTS_PROBE_FAILED"
            for line in lines[1:]:
                if not line.strip():
                    continue
                toks = line.split()
                if len(toks) < 4 or ":" not in toks[1]:
                    return "ERROR:LISTENING_PORTS_PROBE_FAILED"
                local_addr = toks[1]
                port_hex = local_addr.rsplit(":", 1)[1]
                try:
                    port_val = int(port_hex, 16)
                except ValueError:
                    return "ERROR:LISTENING_PORTS_PROBE_FAILED"
                if toks[3].upper() == "0A":
                    ports.add(port_val)
            valid_proc_tables += 1

    if valid_proc_tables > 0:
        return " ".join(str(p) for p in sorted(ports))

    if tcp_path is not None or tcp6_path is not None:
        return "ERROR:LISTENING_PORTS_PROBE_FAILED"

    try:
        res = subprocess.run(
            ["ss", "-lnt"],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "ERROR:LISTENING_PORTS_PROBE_FAILED"

    if res.returncode != 0 or not res.stdout.strip():
        return "ERROR:LISTENING_PORTS_PROBE_FAILED"

    ss_lines = [ln for ln in res.stdout.splitlines() if ln.strip()]
    if not ss_lines:
        return "ERROR:LISTENING_PORTS_PROBE_FAILED"
    for line in ss_lines[1:]:
        toks = line.split()
        if len(toks) < 4:
            return "ERROR:LISTENING_PORTS_PROBE_FAILED"
        if toks[0].upper() == "LISTEN":
            addr = toks[3]
            if ":" not in addr:
                return "ERROR:LISTENING_PORTS_PROBE_FAILED"
            p_str = addr.rsplit(":", 1)[1]
            if not p_str.isdigit():
                return "ERROR:LISTENING_PORTS_PROBE_FAILED"
            ports.add(int(p_str))

    return " ".join(str(p) for p in sorted(ports))


# Signed rule B1 (docs/decisions/2026-11-20-paper1-v4-preflight-probes-note.md, §6): a listener bound
# to exactly Docker's embedded DNS address and held by no process in the container is exempt.
_DOCKER_EMBEDDED_DNS_ADDRESS = "127.0.0.11"
_DOCKER_DNS_EXEMPT_REASON = "DOCKER_EMBEDDED_DNS_NO_CONTAINER_OWNER"


def _decode_proc_net_address(hex_addr: str) -> str:
    """Decode a /proc/net/tcp{,6} local address (host byte order, 32-bit words) to text."""
    import ipaddress

    raw = bytes.fromhex(hex_addr)
    if len(raw) == 4:
        return str(ipaddress.IPv4Address(raw[::-1]))
    if len(raw) == 16:
        swapped = b"".join(raw[i : i + 4][::-1] for i in range(0, 16, 4))
        return str(ipaddress.IPv6Address(swapped))
    raise ValueError(hex_addr)


def _read_listening_rows(path: Path) -> list[tuple[str, int, int]] | None:
    """Return (address, port, inode) of LISTEN rows, [] if the table is absent, None if malformed."""
    if not (path.exists() or path.is_symlink()):
        return []
    if path.is_symlink() or not path.is_file():
        return None
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    if not lines or "local_address" not in lines[0]:
        return None
    rows: list[tuple[str, int, int]] = []
    for line in lines[1:]:
        toks = line.split()
        if not toks:
            continue
        if len(toks) < 10 or ":" not in toks[1]:
            return None
        if toks[3].upper() != "0A":
            continue
        addr_hex, port_hex = toks[1].rsplit(":", 1)
        try:
            rows.append((_decode_proc_net_address(addr_hex), int(port_hex, 16), int(toks[9])))
        except ValueError:
            return None
    return rows


def _socket_owners(
    inodes: set[int], proc_root: Path
) -> tuple[dict[int, list[dict[str, Any]]], bool]:
    """Map socket inodes to the processes that hold them; the flag is False if any fd table was unreadable."""
    owners: dict[int, list[dict[str, Any]]] = {i: [] for i in inodes}
    complete = True
    try:
        pids = [name for name in os.listdir(proc_root) if name.isdigit()]
    except OSError:
        return owners, False
    for pid in pids:
        fd_dir = proc_root / pid / "fd"
        try:
            fds = os.listdir(fd_dir)
        except (FileNotFoundError, ProcessLookupError):
            continue  # the process exited during the scan
        except OSError:
            complete = False
            continue
        for fd in fds:
            try:
                target = os.readlink(fd_dir / fd)
            except FileNotFoundError:
                continue
            except OSError:
                complete = False
                continue
            if target.startswith("socket:[") and target.endswith("]"):
                try:
                    inode = int(target[len("socket:[") : -1])
                except ValueError:
                    continue
                if inode in owners:
                    try:
                        cmd = (proc_root / pid / "cmdline").read_bytes().replace(b"\0", b" ").strip()
                        cmd_txt = cmd.decode("utf-8", "replace")[:120]
                    except OSError:
                        cmd_txt = ""
                    owners[inode].append({"pid": int(pid), "cmd": cmd_txt})
    return owners, complete


def _probe_listening_sockets(
    tcp_path: Path | str | None = None,
    tcp6_path: Path | str | None = None,
    proc_root: Path | str | None = None,
) -> str:
    """List listening TCP sockets with address, port, inode and owning processes (JSON).

    A socket is exempt only if bound to exactly 127.0.0.11 and held by no process of the container,
    with every fd table readable. Returns ``ERROR:LISTENING_SOCKETS_PROBE_FAILED`` on malformed tables.
    """
    rows: list[tuple[str, int, int]] = []
    for p in (Path(tcp_path or "/proc/net/tcp"), Path(tcp6_path or "/proc/net/tcp6")):
        got = _read_listening_rows(p)
        if got is None:
            return "ERROR:LISTENING_SOCKETS_PROBE_FAILED"
        rows.extend(got)
    owners, complete = _socket_owners({inode for _, _, inode in rows}, Path(proc_root or "/proc"))
    out: list[dict[str, Any]] = []
    for address, port, inode in sorted(rows, key=lambda r: (r[1], r[0], r[2])):
        held = owners.get(inode, [])
        exempt = address == _DOCKER_EMBEDDED_DNS_ADDRESS and complete and not held
        out.append(
            {
                "address": address,
                "port": port,
                "inode": inode,
                "owners": held,
                "owner_known": complete,
                "exempt": exempt,
                "exempt_reason": _DOCKER_DNS_EXEMPT_REASON if exempt else None,
            }
        )
    return json.dumps(out, sort_keys=True)


def _socket_exemption_valid(sock: Mapping[str, Any]) -> bool:
    return (
        sock.get("address") == _DOCKER_EMBEDDED_DNS_ADDRESS
        and sock.get("owner_known") is True
        and not sock.get("owners")
        and sock.get("exempt_reason") == _DOCKER_DNS_EXEMPT_REASON
    )


def _probe_foreign_gpu_pids(harness_pids: Iterable[int] | None = None) -> str:
    """Query foreign GPU compute processes via nvidia-smi, accounting for PID namespaces and unobservable usage.

    Fails closed by returning ``ERROR:GPU_PROCESS_PROBE_FAILED`` if either nvidia-smi query fails
    or returns malformed data.
    """
    known_pids: set[int] = set()
    if harness_pids:
        known_pids.update(int(p) for p in harness_pids)
    with suppress(OSError):
        known_pids.add(os.getpid())
    with suppress(OSError, AttributeError):
        known_pids.add(os.getppid())

    foreign_pids: list[int] = []

    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-compute-apps=pid,used_memory",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=10.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "ERROR:GPU_PROCESS_PROBE_FAILED"

    if proc.returncode != 0 or proc.stdout is None:
        return "ERROR:GPU_PROCESS_PROBE_FAILED"

    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split(",")]
        if not parts or not parts[0].isdigit():
            return "ERROR:GPU_PROCESS_PROBE_FAILED"
        pid = int(parts[0])
        if pid not in known_pids:
            foreign_pids.append(pid)

    try:
        mem_proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=memory.used",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=10.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "ERROR:GPU_PROCESS_PROBE_FAILED"

    if mem_proc.returncode != 0 or mem_proc.stdout is None:
        return "ERROR:GPU_PROCESS_PROBE_FAILED"

    parsed_mem_lines = 0
    for line in mem_proc.stdout.splitlines():
        line_str = line.strip()
        if not line_str:
            continue
        parts = [p.strip() for p in line_str.split(",") if p.strip()]
        val = parts[-1] if parts else ""
        if not val.isdigit():
            return "ERROR:GPU_PROCESS_PROBE_FAILED"
        parsed_mem_lines += 1
        used_mib = int(val)
        if used_mib > 1000 and not foreign_pids and not harness_pids:
            foreign_pids.append(999999)

    if parsed_mem_lines == 0:
        return "ERROR:GPU_PROCESS_PROBE_FAILED"

    return " ".join(str(p) for p in sorted(set(foreign_pids)))


def _resolve_upstream_python(runtime_cfg: Mapping[str, Any] | None = None) -> str:
    """Resolve Python interpreter where vLLM and CUDA are installed."""
    env_py = os.environ.get("PAPER1_UPSTREAM_PYTHON")
    if env_py and os.path.isfile(env_py) and os.access(env_py, os.X_OK):
        return env_py
    if isinstance(runtime_cfg, Mapping):
        cfg_py = runtime_cfg.get("upstream_python")
        if cfg_py and isinstance(cfg_py, str) and os.path.isfile(cfg_py) and os.access(cfg_py, os.X_OK):
            return cfg_py
    usr_bin_py = "/usr/bin/python3"
    if os.path.isfile(usr_bin_py) and os.access(usr_bin_py, os.X_OK):
        return usr_bin_py
    return sys.executable


def _probe_python_package_version(pkg_name: str, upstream_python: str) -> str:
    """Detect package version in upstream Python environment."""
    if not upstream_python:
        return ""
    try:
        proc = subprocess.run(
            [upstream_python, "-c", f"import {pkg_name}; print({pkg_name}.__version__)"],
            capture_output=True,
            text=True,
            timeout=10.0,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def _probe_cuda_runtime_version(upstream_python: str) -> str:
    """Detect CUDA runtime version via PyTorch or nvcc."""
    if upstream_python:
        try:
            proc = subprocess.run(
                [upstream_python, "-c", "import torch; print(torch.version.cuda or '')"],
                capture_output=True,
                text=True,
                timeout=10.0,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass

    try:
        proc = subprocess.run(
            ["nvcc", "--version"],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
        if proc.returncode == 0:
            m = re.search(r"release (\d+\.\d+)", proc.stdout)
            if m:
                return m.group(1)
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


_INSTALLED_VLLM_SOURCE_SCRIPT = (
    "import hashlib, importlib.util, json, pathlib, sys\n"
    "spec = importlib.util.find_spec('vllm')\n"
    "site = pathlib.Path(spec.origin).resolve().parent.parent\n"
    "out = {}\n"
    "for rel in json.loads(sys.argv[1]):\n"
    "    p = site / rel\n"
    "    out[rel] = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None\n"
    "print(json.dumps(out, sort_keys=True))\n"
)


def _probe_installed_vllm_source(upstream_python: str) -> str:
    """SHA-256 of the installed vllm files the release ships or patches, as a JSON object.

    Runs in the upstream Python without importing vllm (``importlib.util.find_spec``). Returns
    an empty string when the probe cannot run.
    """
    from paper1.nvidia_release import VllmSourceManifestMissingError, pinned_installed_vllm_files

    if not upstream_python:
        return ""
    try:
        expected_files = sorted(pinned_installed_vllm_files())
    except VllmSourceManifestMissingError:
        return ""  # check_installed_vllm_source reports the missing manifest
    try:
        proc = subprocess.run(
            [
                upstream_python,
                "-c",
                _INSTALLED_VLLM_SOURCE_SCRIPT,
                json.dumps(expected_files),
            ],
            capture_output=True,
            text=True,
            timeout=60.0,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


SOURCE_MANIFESTS_SCHEMA = "paper1-nvidia-source-manifests-v1"


def check_source_manifest_diff(a: Mapping[str, str], b: Mapping[str, str], c: Mapping[str, str]) -> None:
    """Note D5 (signed 2026-11-20): B = C, and A and B differ in exactly the two patched files.

    Raises ``ValueError`` with a reason code; any other difference set (more, fewer or different
    paths) is refused, also for manifests given by flags.
    """
    from paper1.nvidia_release import PINNED_VLLM_PATCHED_FILE_SHA256

    if not a or not b or not c:
        raise ValueError("SOURCE_MANIFESTS_MISSING: a, b and c must be non-empty")
    if dict(b) != dict(c):
        raise ValueError("SOURCE_MANIFESTS_B_NOT_EQUAL_C")
    diff = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
    expected = sorted(PINNED_VLLM_PATCHED_FILE_SHA256)
    if diff != expected:
        raise ValueError(f"SOURCE_MANIFESTS_DIFF_SET: {diff} != {expected}")


def derive_v4_source_manifests(upstream_python: str, root: Path | None = None) -> dict[str, Any]:
    """The A/B/C source manifests of campaign v4, derived in the image (note D5).

    A = the 24 ``vllm/`` files of the pinned upstream subset under the release root, each checked
    against its manifest digest; B = C = the same paths in the installed (patched) vLLM of the
    upstream Python. Raises ``ValueError`` when either side cannot be read or the difference set is
    not exactly the two patched files.
    """
    from paper1.nvidia_release import PINNED_UPSTREAM_VLLM_RELPATH, release_root

    base = (Path(root) if root is not None else release_root()) / PINNED_UPSTREAM_VLLM_RELPATH
    try:
        files = json.loads((base / "manifest.json").read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"SOURCE_MANIFESTS_UPSTREAM_UNREADABLE: {base}: {type(exc).__name__}") from exc
    a: dict[str, str] = {}
    for entry in files:
        rel = str(entry["path"])
        if not rel.startswith("vllm/"):
            continue
        path = base / rel
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"SOURCE_MANIFESTS_UPSTREAM_FILE_MISSING: {rel}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != entry["sha256"]:
            raise ValueError(f"SOURCE_MANIFESTS_UPSTREAM_FILE_DIFFERS: {rel}")
        a[rel] = digest
    probe = _probe_installed_vllm_source(upstream_python)
    if not probe:
        raise ValueError("SOURCE_MANIFESTS_INSTALLED_VLLM_UNREADABLE: the upstream Python found no vllm")
    installed = json.loads(probe)
    if not isinstance(installed, dict) or set(installed) != set(a) or any(v is None for v in installed.values()):
        raise ValueError("SOURCE_MANIFESTS_INSTALLED_VLLM_INCOMPLETE")
    b = {str(k): str(v) for k, v in installed.items()}
    check_source_manifest_diff(a, b, dict(b))
    return {
        "schema_version": SOURCE_MANIFESTS_SCHEMA,
        "derivation": "D5: A = pinned upstream vllm/ subset; B = C = installed patched vllm (same paths)",
        "a_source_manifest": a,
        "b_source_manifest": b,
        "c_source_manifest": dict(b),
    }


def check_installed_vllm_source(
    probe_output: str, release_root: Path | str | None = None
) -> list[str]:
    """Probe errors for the installed vllm package (empty when it is the declared one).

    ``VLLM_SOURCE_MANIFEST_MISSING:<reason>`` when the release's own source manifest cannot be
    read (the expected digests come from it, under ``PAPER1_RELEASE_ROOT``);
    ``VLLM_INSTALLED_SOURCE_UNVERIFIABLE`` when the probe gave nothing parseable;
    ``VLLM_PATCH_NOT_APPLIED`` when a patched file still has its upstream content;
    ``VLLM_INSTALLED_SOURCE_MISMATCH:<n>`` for ``n`` files that are neither.
    ``release_root`` is accepted for symmetry with the other probes; the expected digests are
    those of the release (its source manifest and the two pinned patched-file digests).
    """
    from paper1.nvidia_release import (
        PINNED_VLLM_UPSTREAM_SHA256_OF_PATCHED_FILES,
        VllmSourceManifestMissingError,
        pinned_installed_vllm_files,
    )

    del release_root
    try:
        pinned = pinned_installed_vllm_files()
    except VllmSourceManifestMissingError as exc:
        return [f"VLLM_SOURCE_MANIFEST_MISSING:{exc}"]
    try:
        observed = json.loads(probe_output) if probe_output else None
    except ValueError:
        observed = None
    if not isinstance(observed, dict) or set(observed) != set(pinned):
        return ["VLLM_INSTALLED_SOURCE_UNVERIFIABLE"]
    errors: list[str] = []
    unpatched = [
        rel
        for rel, upstream in PINNED_VLLM_UPSTREAM_SHA256_OF_PATCHED_FILES.items()
        if observed.get(rel) == upstream
    ]
    if unpatched:
        errors.append("VLLM_PATCH_NOT_APPLIED")
    mismatched = [
        rel
        for rel, expected in pinned.items()
        if observed.get(rel) != expected and rel not in unpatched
    ]
    if mismatched:
        errors.append(f"VLLM_INSTALLED_SOURCE_MISMATCH:{len(mismatched)}")
    return errors


def _probe_vllm_cli_help(upstream_python: str) -> str:
    """Collect CLI help text from vLLM entrypoint."""
    if not upstream_python:
        return ""
    try:
        proc = subprocess.run(
            [upstream_python, "-m", "vllm.entrypoints.cli.main", "serve", "--help=all"],
            capture_output=True,
            text=True,
            timeout=30.0,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout
    except (OSError, subprocess.SubprocessError):
        pass

    try:
        proc = subprocess.run(
            [upstream_python, "-m", "vllm.entrypoints.openai.api_server", "--help"],
            capture_output=True,
            text=True,
            timeout=30.0,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def _probe_model_revisions_on_disk(
    campaign_dir: Path | str | None = None,
    runtime_cfg: Mapping[str, Any] | None = None,
    release: Any | None = None,
    model_asset_root: Path | str | None = None,
) -> str:
    """Verify materialized model REVISION files on disk under model asset root."""
    roots: list[Path] = []
    if model_asset_root is not None:
        roots.append(Path(model_asset_root))

    if isinstance(runtime_cfg, Mapping):
        rp = runtime_cfg.get("prepared_assets_receipt")
        if rp:
            receipt_path = Path(rp)
            if receipt_path.is_file() and not receipt_path.is_symlink():
                roots.append(receipt_path.parent)

    env_root = os.environ.get("PAPER1_MODEL_ASSET_ROOT")
    if env_root:
        roots.append(Path(env_root))

    roots.append(Path("/workspace/models/qwen2.5-v1"))

    if campaign_dir:
        roots.append(Path(campaign_dir) / "models")
    roots.append(Path("models"))

    model_root: Path | None = None
    for r in roots:
        if r.is_dir() and not r.is_symlink():
            model_root = r
            break

    if model_root is None:
        return ""

    observed: dict[str, str] = {}
    for model_key in ("main7b", "external3b"):
        model_dir = model_root / model_key
        if model_dir.is_symlink():
            continue
        rev_file = model_dir / "REVISION"
        if rev_file.is_file() and not rev_file.is_symlink():
            try:
                val = rev_file.read_text(encoding="utf-8").strip()
                if val:
                    observed[model_key] = val
            except OSError:
                pass

    if len(observed) < 2:
        return ""

    return json.dumps(observed)


_VERIFIED_IMAGE_IDENTITY_SOURCES = frozenset(
    {
        "verified_receipt_and_baked_release",
        "verified_receipt_and_container_runtime",
    }
)

_FORBIDDEN_IMAGE_IDENTITY_CFG_KEYS = frozenset(
    {
        "build_receipt_path",
        "running_container_image_digest",
        "container_release_root",
        "require_container_runtime_identity",
    }
)


def _probe_running_image_identity(
    campaign_dir: Path | str | None = None,
    runtime_cfg: Mapping[str, Any] | None = None,
    receipt_path: Path | str | None = None,
    release: Any | None = None,
    *,
    container_release_root: Path | str | None = None,
    container_identity_path: Path | str | None = None,
) -> dict[str, str]:
    """Verify and separate base_image_digest, built_image_digest, and running container identity.

    Proves that:
    1. ``release-build-receipt.json`` conforms to ``paper1-nvidia-build-receipt-v2`` with
       explicit ``base_image_digest``, ``built_image_digest_status`` in ``{"IMAGE_BUILT", "GPU_QUALIFIED"}``,
       valid SHA-256 ``release_descriptor_sha256`` and ``build_code_sha256``, and
       ``built_image_digest != base_image_digest``.
    2. The receipt's ``base_image_digest``, ``build_code_sha256``, and ``release_descriptor_sha256``
       match the release expectation when provided.
    3. Independent container runtime evidence (baked ``/opt/paper1/environment/nvidia/release.json``
       plus tracked files and optional container runtime identity file) matches the receipt's
       ``release_descriptor_sha256``, ``build_code_sha256``, and ``built_image_digest`` / ``built_image_id``.
       A build receipt alone without verified container runtime identity is rejected fail-closed.
    """
    exp_base_digest = str(
        getattr(release, "base_image_digest", "")
        or getattr(release, "image_digest", "")
        or PINNED_BASE_IMAGE_DIGEST
    )
    exp_build_code_sha = str(getattr(release, "build_code_sha256", "") or "")
    exp_rel_desc_sha = str(getattr(release, "release_descriptor_sha256", "") or "")
    exp_built_digest = str(getattr(release, "built_image_digest", "") or "")

    if isinstance(runtime_cfg, Mapping) and any(
        k in runtime_cfg for k in _FORBIDDEN_IMAGE_IDENTITY_CFG_KEYS
    ):
        return {
            "image_digest": "",
            "base_image_digest": exp_base_digest,
            "built_image_digest": "",
            "container_image_identity_source": "container_runtime_mismatch",
            "error": "ERROR:CONTAINER_RUNTIME_IDENTITY_MISMATCH",
        }

    receipt_paths: list[Path] = []
    if receipt_path is not None:
        receipt_paths.append(Path(receipt_path))

    receipt_paths.append(Path("/workspace/release-build-receipt.json"))

    if campaign_dir:
        receipt_paths.append(Path(campaign_dir) / "manifest" / "release-build-receipt.json")
        receipt_paths.append(Path(campaign_dir) / "release-build-receipt.json")

    receipt_paths.append(Path("release-build-receipt.json"))

    seen_paths: set[str] = set()
    for rp in receipt_paths:
        rp_key = str(rp)
        if rp_key in seen_paths:
            continue
        seen_paths.add(rp_key)
        if _has_symlink_component(rp):
            if receipt_path is not None:
                return {
                    "image_digest": "",
                    "base_image_digest": exp_base_digest,
                    "built_image_digest": "",
                    "container_image_identity_source": "invalid_receipt",
                    "error": "ERROR:BUILD_RECEIPT_INVALID",
                }
            continue
        if not rp.is_file():
            continue
        try:
            data = json.loads(rp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {
                "image_digest": "",
                "base_image_digest": exp_base_digest,
                "built_image_digest": "",
                "container_image_identity_source": "invalid_receipt",
                "error": "ERROR:BUILD_RECEIPT_INVALID",
            }
        if not isinstance(data, Mapping):
            return {
                "image_digest": "",
                "base_image_digest": exp_base_digest,
                "built_image_digest": "",
                "container_image_identity_source": "invalid_receipt",
                "error": "ERROR:BUILD_RECEIPT_INVALID",
            }

        schema_ver = str(data.get("schema_version") or "")
        status = str(data.get("built_image_digest_status") or "")
        built_digest = str(data.get("built_image_digest") or "")
        rec_image_id = str(data.get("built_image_id") or "")
        rec_oci_digest = str(data.get("oci_manifest_digest") or "")
        rec_base_digest = str(data.get("base_image_digest") or "")
        rec_rel_sha = str(data.get("release_descriptor_sha256") or "")
        rec_code_sha = str(data.get("build_code_sha256") or "")

        if (
            schema_ver != "paper1-nvidia-build-receipt-v2"
            or not _IMAGE_DIGEST_RE.fullmatch(built_digest)
            or not _IMAGE_DIGEST_RE.fullmatch(rec_base_digest)
            or built_digest == rec_base_digest
            or (rec_image_id and (not _IMAGE_DIGEST_RE.fullmatch(rec_image_id) or rec_image_id == rec_base_digest))
            or (rec_oci_digest and (not _IMAGE_DIGEST_RE.fullmatch(rec_oci_digest) or rec_oci_digest == rec_base_digest))
            or status not in {"IMAGE_BUILT", "GPU_QUALIFIED"}
            or not _is_sha256(rec_rel_sha)
            or not _is_sha256(rec_code_sha)
        ):
            return {
                "image_digest": "",
                "base_image_digest": rec_base_digest or exp_base_digest,
                "built_image_digest": "",
                "container_image_identity_source": "invalid_receipt",
                "error": "ERROR:BUILD_RECEIPT_INVALID",
            }

        allowed_receipt_digests = {
            d
            for d in (built_digest, rec_image_id, rec_oci_digest)
            if _IMAGE_DIGEST_RE.fullmatch(d) and d != rec_base_digest
        }

        if exp_base_digest and rec_base_digest != exp_base_digest:
            return {
                "image_digest": "",
                "base_image_digest": rec_base_digest,
                "built_image_digest": built_digest,
                "container_image_identity_source": "release_mismatch",
                "error": "ERROR:BUILD_RECEIPT_RELEASE_MISMATCH",
            }
        if exp_build_code_sha and _is_sha256(exp_build_code_sha) and rec_code_sha != exp_build_code_sha:
            return {
                "image_digest": "",
                "base_image_digest": rec_base_digest,
                "built_image_digest": built_digest,
                "container_image_identity_source": "release_mismatch",
                "error": "ERROR:BUILD_RECEIPT_RELEASE_MISMATCH",
            }
        if exp_rel_desc_sha and _is_sha256(exp_rel_desc_sha) and rec_rel_sha != exp_rel_desc_sha:
            return {
                "image_digest": "",
                "base_image_digest": rec_base_digest,
                "built_image_digest": built_digest,
                "container_image_identity_source": "release_mismatch",
                "error": "ERROR:BUILD_RECEIPT_RELEASE_MISMATCH",
            }
        if exp_built_digest and _IMAGE_DIGEST_RE.fullmatch(exp_built_digest) and exp_built_digest not in allowed_receipt_digests:
            return {
                "image_digest": "",
                "base_image_digest": rec_base_digest,
                "built_image_digest": built_digest,
                "container_image_identity_source": "release_mismatch",
                "error": "ERROR:BUILD_RECEIPT_RELEASE_MISMATCH",
            }

        eff_release_root = (
            Path(container_release_root)
            if container_release_root is not None
            else Path("/opt/paper1")
        )
        if container_release_root is None:
            rel_root_abs = os.path.abspath(eff_release_root)
            if rel_root_abs == "/workspace" or rel_root_abs.startswith("/workspace/"):
                return {
                    "image_digest": "",
                    "base_image_digest": rec_base_digest,
                    "built_image_digest": built_digest,
                    "container_image_identity_source": "container_runtime_mismatch",
                    "error": "ERROR:CONTAINER_RUNTIME_IDENTITY_MISMATCH",
                }

        baked_rel_file = eff_release_root / "environment" / "nvidia" / "release.json"
        if not (baked_rel_file.exists() or baked_rel_file.is_symlink()):
            return {
                "image_digest": "",
                "base_image_digest": rec_base_digest,
                "built_image_digest": built_digest,
                "container_image_identity_source": "receipt_only_unverified_runtime",
                "error": "ERROR:CONTAINER_RUNTIME_IDENTITY_MISMATCH",
            }
        if (
            _has_symlink_component(eff_release_root)
            or _has_symlink_component(baked_rel_file)
            or not baked_rel_file.is_file()
        ):
            return {
                "image_digest": "",
                "base_image_digest": rec_base_digest,
                "built_image_digest": built_digest,
                "container_image_identity_source": "container_runtime_mismatch",
                "error": "ERROR:CONTAINER_RUNTIME_IDENTITY_MISMATCH",
            }
        try:
            baked_bytes = baked_rel_file.read_bytes()
            baked_sha = hashlib.sha256(baked_bytes).hexdigest()
            baked_json = json.loads(baked_bytes.decode("utf-8"))
        except (OSError, ValueError):
            return {
                "image_digest": "",
                "base_image_digest": rec_base_digest,
                "built_image_digest": built_digest,
                "container_image_identity_source": "container_runtime_mismatch",
                "error": "ERROR:CONTAINER_RUNTIME_IDENTITY_MISMATCH",
            }
        if not isinstance(baked_json, Mapping):
            return {
                "image_digest": "",
                "base_image_digest": rec_base_digest,
                "built_image_digest": built_digest,
                "container_image_identity_source": "container_runtime_mismatch",
                "error": "ERROR:CONTAINER_RUNTIME_IDENTITY_MISMATCH",
            }
        baked_code_sha = str(baked_json.get("build_code_sha256") or "")
        if (
            baked_sha != rec_rel_sha
            or not _is_sha256(baked_code_sha)
            or baked_code_sha != rec_code_sha
        ):
            return {
                "image_digest": "",
                "base_image_digest": rec_base_digest,
                "built_image_digest": built_digest,
                "container_image_identity_source": "container_runtime_mismatch",
                "error": "ERROR:CONTAINER_RUNTIME_IDENTITY_MISMATCH",
            }

        baked_file_digests = baked_json.get("file_digests")
        if isinstance(baked_file_digests, Mapping) and baked_file_digests:
            from paper1.nvidia_release import compute_build_code_sha256

            observed_digests: dict[str, str] = {}
            for rel_f, exp_f_sha in baked_file_digests.items():
                rel_f_str = str(rel_f)
                exp_f_str = str(exp_f_sha)
                cand_f = eff_release_root / rel_f_str
                if (
                    not _is_sha256(exp_f_str)
                    or _has_symlink_component(cand_f)
                    or not cand_f.is_file()
                ):
                    return {
                        "image_digest": "",
                        "base_image_digest": rec_base_digest,
                        "built_image_digest": built_digest,
                        "container_image_identity_source": "container_runtime_mismatch",
                        "error": "ERROR:CONTAINER_RUNTIME_IDENTITY_MISMATCH",
                    }
                try:
                    obs_f_sha = hashlib.sha256(cand_f.read_bytes()).hexdigest()
                except OSError:
                    return {
                        "image_digest": "",
                        "base_image_digest": rec_base_digest,
                        "built_image_digest": built_digest,
                        "container_image_identity_source": "container_runtime_mismatch",
                        "error": "ERROR:CONTAINER_RUNTIME_IDENTITY_MISMATCH",
                    }
                if obs_f_sha != exp_f_str:
                    return {
                        "image_digest": "",
                        "base_image_digest": rec_base_digest,
                        "built_image_digest": built_digest,
                        "container_image_identity_source": "container_runtime_mismatch",
                        "error": "ERROR:CONTAINER_RUNTIME_IDENTITY_MISMATCH",
                    }
                observed_digests[rel_f_str] = obs_f_sha
            if compute_build_code_sha256(observed_digests) != rec_code_sha:
                return {
                    "image_digest": "",
                    "base_image_digest": rec_base_digest,
                    "built_image_digest": built_digest,
                    "container_image_identity_source": "container_runtime_mismatch",
                    "error": "ERROR:CONTAINER_RUNTIME_IDENTITY_MISMATCH",
                }

        id_file_candidates: list[Path] = []
        if container_identity_path is not None:
            id_file_candidates.append(Path(container_identity_path))
        else:
            id_file_candidates.extend(
                (
                    eff_release_root / "environment" / "nvidia" / "container-image-identity.json",
                    Path("/etc/paper1-image-identity.json"),
                )
            )
        has_container_id_file = False
        for id_cand in id_file_candidates:
            if not (id_cand.exists() or id_cand.is_symlink()):
                if container_identity_path is not None:
                    return {
                        "image_digest": "",
                        "base_image_digest": rec_base_digest,
                        "built_image_digest": built_digest,
                        "container_image_identity_source": "container_runtime_mismatch",
                        "error": "ERROR:CONTAINER_RUNTIME_IDENTITY_MISMATCH",
                    }
                continue
            if _has_symlink_component(id_cand) or not id_cand.is_file():
                return {
                    "image_digest": "",
                    "base_image_digest": rec_base_digest,
                    "built_image_digest": built_digest,
                    "container_image_identity_source": "container_runtime_mismatch",
                    "error": "ERROR:CONTAINER_RUNTIME_IDENTITY_MISMATCH",
                }
            try:
                id_payload = json.loads(id_cand.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {
                    "image_digest": "",
                    "base_image_digest": rec_base_digest,
                    "built_image_digest": built_digest,
                    "container_image_identity_source": "container_runtime_mismatch",
                    "error": "ERROR:CONTAINER_RUNTIME_IDENTITY_MISMATCH",
                }
            if not isinstance(id_payload, Mapping):
                return {
                    "image_digest": "",
                    "base_image_digest": rec_base_digest,
                    "built_image_digest": built_digest,
                    "container_image_identity_source": "container_runtime_mismatch",
                    "error": "ERROR:CONTAINER_RUNTIME_IDENTITY_MISMATCH",
                }
            rt_digests = {
                str(id_payload.get(k) or "").strip()
                for k in ("built_image_digest", "built_image_id", "oci_manifest_digest", "image_digest")
                if str(id_payload.get(k) or "").strip()
            }
            rt_rel_sha = str(id_payload.get("release_descriptor_sha256") or "").strip()
            rt_code_sha = str(id_payload.get("build_code_sha256") or "").strip()
            if (
                not rt_digests
                or any(not _IMAGE_DIGEST_RE.fullmatch(d) or d == rec_base_digest for d in rt_digests)
                or not (rt_digests & allowed_receipt_digests)
                or (rt_rel_sha and rt_rel_sha != rec_rel_sha)
                or (rt_code_sha and rt_code_sha != rec_code_sha)
            ):
                return {
                    "image_digest": "",
                    "base_image_digest": rec_base_digest,
                    "built_image_digest": built_digest,
                    "container_image_identity_source": "container_runtime_mismatch",
                    "error": "ERROR:CONTAINER_RUNTIME_IDENTITY_MISMATCH",
                }
            has_container_id_file = True
            break

        id_source = (
            "verified_receipt_and_container_runtime"
            if has_container_id_file
            else "verified_receipt_and_baked_release"
        )

        return {
            "image_digest": built_digest,
            "base_image_digest": rec_base_digest,
            "built_image_digest": built_digest,
            "container_image_identity_source": id_source,
            "error": "",
        }

    return {
        "image_digest": "",
        "base_image_digest": exp_base_digest,
        "built_image_digest": "",
        "container_image_identity_source": "missing",
        "error": "",
    }


def _probe_running_image_digest(
    campaign_dir: Path | str | None = None,
    runtime_cfg: Mapping[str, Any] | None = None,
    receipt_path: Path | str | None = None,
    release: Any | None = None,
    *,
    container_release_root: Path | str | None = None,
    container_identity_path: Path | str | None = None,
) -> str:
    """Discover running container image digest from verified build receipt and runtime identity."""
    info = _probe_running_image_identity(
        campaign_dir=campaign_dir,
        runtime_cfg=runtime_cfg,
        receipt_path=receipt_path,
        release=release,
        container_release_root=container_release_root,
        container_identity_path=container_identity_path,
    )
    if info.get("error"):
        return info["error"]
    return info.get("built_image_digest") or info.get("image_digest") or ""


def _validate_override_cmdline_tokens(tokens: Sequence[str]) -> bool:
    """Validate that an override command string contains no forbidden, duplicate, or conflicting locked flags."""
    from paper1.nvidia_runtime import (
        FORBIDDEN_SERVING_FLAGS,
        LOCKED_SERVING_REQUIRED_BOOL_FLAGS,
        LOCKED_SERVING_VALUE_FLAGS,
        MANAGED_SERVER_VALUE_FLAGS,
        _normalize_cli_flag_token,
    )

    seen_flags: set[str] = set()
    value_taking = set(LOCKED_SERVING_VALUE_FLAGS.keys()) | set(MANAGED_SERVER_VALUE_FLAGS) | {"--seed"}
    idx = 0
    n = len(tokens)
    while idx < n:
        tok = str(tokens[idx]).strip()
        if not tok.startswith("-"):
            idx += 1
            continue
        norm_flag, inline_val = _normalize_cli_flag_token(tok)
        if norm_flag is None:
            idx += 1
            continue
        if norm_flag in FORBIDDEN_SERVING_FLAGS:
            return False
        if (
            norm_flag in LOCKED_SERVING_VALUE_FLAGS
            or norm_flag in LOCKED_SERVING_REQUIRED_BOOL_FLAGS
            or norm_flag in MANAGED_SERVER_VALUE_FLAGS
            or norm_flag == "--seed"
        ):
            if norm_flag in seen_flags:
                return False
            seen_flags.add(norm_flag)
        if norm_flag in value_taking:
            if inline_val is not None:
                val = inline_val
                idx += 1
            else:
                if idx + 1 >= n:
                    return False
                val = str(tokens[idx + 1]).strip()
                if not val or val.startswith("-"):
                    return False
                idx += 2
            if norm_flag in LOCKED_SERVING_VALUE_FLAGS:
                expected = LOCKED_SERVING_VALUE_FLAGS[norm_flag]
                if norm_flag == "--gpu-memory-utilization":
                    try:
                        if abs(float(val) - float(expected)) > 1e-9:
                            return False
                    except ValueError:
                        return False
                elif val != expected:
                    return False
        else:
            if inline_val is not None and norm_flag in LOCKED_SERVING_REQUIRED_BOOL_FLAGS:
                return False
            idx += 1
    return True


def _probe_effective_serving_config_with_source(
    campaign_dir: Path | str | None = None,
    runtime_cfg: Mapping[str, Any] | None = None,
    proc_cmdline_override: str | None = None,
    *,
    require_observed: bool = False,
) -> tuple[str, str]:
    """Derive serving config string and its provenance source ('observed_proc_cmdline' vs 'planned_launcher').

    Never returns a static hardcoded fallback string and never labels a planned pre-launch
    launcher configuration as 'observed'.
    """
    from paper1.nvidia_runtime import (
        SingleGpuServerLifecycleManager,
        canonicalize_serving_config_from_command,
        validate_locked_server_command,
    )

    if proc_cmdline_override is not None:
        override_str = str(proc_cmdline_override).strip()
        if not override_str:
            return "", "missing_observed_process"
        override_tokens = [tok for tok in override_str.split() if tok]
        if not _validate_override_cmdline_tokens(override_tokens):
            return "", "invalid_observed_process"
        return override_str, "observed_proc_cmdline"

    cfg_map: Mapping[str, Any] = runtime_cfg if isinstance(runtime_cfg, Mapping) else {}
    must_observe = bool(require_observed or cfg_map.get("require_observed_serving_config", False))

    server_pid = cfg_map.get("server_pid")
    if server_pid is None and isinstance(cfg_map.get("server_pid_by_model"), Mapping):
        pids = cfg_map["server_pid_by_model"]
        server_pid = pids.get("main7b") or next(iter(pids.values()), None)

    if server_pid is not None:
        if isinstance(server_pid, bool) or not isinstance(server_pid, int) or int(server_pid) <= 0:
            return "", "invalid_observed_process"
        proc_root = Path(str(cfg_map.get("proc_root") or "/proc"))
        cmdline_file = proc_root / str(int(server_pid)) / "cmdline"
        if cmdline_file.is_symlink() or not cmdline_file.is_file():
            return "", "missing_observed_process"
        try:
            raw_bytes = cmdline_file.read_bytes()
        except OSError:
            return "", "missing_observed_process"
        if b"\x00" in raw_bytes:
            tokens = [
                part.decode("utf-8", errors="replace").strip()
                for part in raw_bytes.split(b"\x00")
                if part.strip()
            ]
        else:
            tokens = [
                part.strip()
                for part in raw_bytes.decode("utf-8", errors="replace").split()
                if part.strip()
            ]
        if not tokens:
            return "", "missing_observed_process"
        try:
            validate_locked_server_command(tokens)
            canonical = canonicalize_serving_config_from_command(tokens)
        except ValueError:
            return "", "invalid_observed_process"
        return canonical, "observed_proc_cmdline"

    if must_observe:
        return "", "missing_observed_process"

    # Pre-launch: derive planned serving configuration dynamically from SingleGpuServerLifecycleManager
    try:
        mgr = SingleGpuServerLifecycleManager(
            campaign_dir=Path(campaign_dir) if campaign_dir is not None else Path("."),
            runtime_cfg=dict(cfg_map),
        )
        planned_cmd, _ = mgr._build_server_command("main7b", "C")
        validate_locked_server_command(planned_cmd)
        planned_canonical = canonicalize_serving_config_from_command(planned_cmd)
    except (ValueError, TypeError, OSError, KeyError):
        return "", "invalid_planned_launcher"

    return planned_canonical, "planned_launcher"


def _probe_effective_serving_config(
    campaign_dir: Path | str | None = None,
    runtime_cfg: Mapping[str, Any] | None = None,
    proc_cmdline_override: str | None = None,
    *,
    require_observed: bool = False,
) -> str:
    """Derive effective serving config string from running process or validated planned launcher."""
    cfg_str, _ = _probe_effective_serving_config_with_source(
        campaign_dir=campaign_dir,
        runtime_cfg=runtime_cfg,
        proc_cmdline_override=proc_cmdline_override,
        require_observed=require_observed,
    )
    return cfg_str


def make_system_probe_runner(
    campaign_dir: Path | str | None = None,
    runtime_cfg: Mapping[str, Any] | None = None,
    release: Any | None = None,
    *,
    receipt_path: Path | str | None = None,
    container_release_root: Path | str | None = None,
    container_identity_path: Path | str | None = None,
    workspace_path: Path | str | None = None,
    proc_mounts_path: Path | str | None = None,
) -> Callable[[str], str]:
    """Construct a context-aware probe runner for Linux host qualification."""
    upstream_py = _resolve_upstream_python(runtime_cfg)

    def _runner(cmd: str) -> str:
        sys_name = platform.system()
        if cmd in {"uname", "uname -s"}:
            return sys_name
        if cmd == "uname -m":
            return platform.machine()
        if cmd == "python":
            return f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        if cmd == "vcpu":
            return _probe_linux_vcpu()
        if cmd == "ram_gb":
            return _probe_linux_ram_gb()
        if cmd == "host_cpu":
            from paper1.nvidia_evidence import read_host_cpu

            return json.dumps(read_host_cpu(), sort_keys=True)
        if cmd == "free_disk_gb":
            return _probe_free_disk_gb(
                campaign_dir=campaign_dir,
                runtime_cfg=runtime_cfg,
                workspace_path=workspace_path,
                proc_mounts_path=proc_mounts_path,
            )
        if cmd in {"ports", "listening_ports"}:
            return _probe_listening_ports()
        if cmd == "listening_sockets":
            return _probe_listening_sockets()
        if cmd in {"foreign_gpu_pids", "foreign-gpu-pids"}:
            return _probe_foreign_gpu_pids()
        if cmd in {"vllm", "vllm-version"}:
            return _probe_python_package_version("vllm", upstream_py)
        if cmd in {"torch", "torch-version"}:
            return _probe_python_package_version("torch", upstream_py)
        if cmd in {"cuda", "cuda-runtime"}:
            return _probe_cuda_runtime_version(upstream_py)
        if cmd in {"vllm --help=all", "vllm_help", "vllm-help"}:
            return _probe_vllm_cli_help(upstream_py)
        if cmd == "vllm-installed-source":
            return _probe_installed_vllm_source(upstream_py)
        if cmd in {"serving-config", "serving_config"}:
            return _probe_effective_serving_config(campaign_dir=campaign_dir, runtime_cfg=runtime_cfg)
        if cmd in {"serving-config-source", "serving_config_source"}:
            _, src = _probe_effective_serving_config_with_source(
                campaign_dir=campaign_dir, runtime_cfg=runtime_cfg
            )
            return src
        if cmd in {"model_revisions", "model-revisions"}:
            return _probe_model_revisions_on_disk(campaign_dir=campaign_dir, runtime_cfg=runtime_cfg, release=release)
        if cmd in {"image_digest", "image-digest"}:
            return _probe_running_image_digest(
                campaign_dir=campaign_dir,
                runtime_cfg=runtime_cfg,
                release=release,
                receipt_path=receipt_path,
                container_release_root=container_release_root,
                container_identity_path=container_identity_path,
            )
        if cmd in {"base_image_digest", "base-image-digest"}:
            return _probe_running_image_identity(
                campaign_dir=campaign_dir,
                runtime_cfg=runtime_cfg,
                release=release,
                receipt_path=receipt_path,
                container_release_root=container_release_root,
                container_identity_path=container_identity_path,
            ).get("base_image_digest", "")
        if cmd in {"built_image_digest", "built-image-digest"}:
            return _probe_running_image_identity(
                campaign_dir=campaign_dir,
                runtime_cfg=runtime_cfg,
                release=release,
                receipt_path=receipt_path,
                container_release_root=container_release_root,
                container_identity_path=container_identity_path,
            ).get("built_image_digest", "")
        if cmd in {"image_identity_source", "image-identity-source"}:
            return _probe_running_image_identity(
                campaign_dir=campaign_dir,
                runtime_cfg=runtime_cfg,
                release=release,
                receipt_path=receipt_path,
                container_release_root=container_release_root,
                container_identity_path=container_identity_path,
            ).get("container_image_identity_source", "unverified")
        if cmd in {"driver", "driver_version"}:
            if sys_name == "Linux":
                try:
                    proc = subprocess.run(
                        ["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader,nounits"],
                        capture_output=True,
                        text=True,
                        timeout=5.0,
                        check=False,
                    )
                    if proc.returncode == 0 and proc.stdout.strip():
                        return proc.stdout.strip().splitlines()[0].strip()
                except (OSError, subprocess.SubprocessError):
                    pass
            return ""
        if cmd in {"logs", "log-excerpt"}:
            if campaign_dir:
                log_dir = Path(campaign_dir) / "logs"
                if log_dir.is_dir():
                    for lf in sorted(log_dir.glob("*.log")):
                        try:
                            return lf.read_text(encoding="utf-8")[-4096:]
                        except OSError:
                            pass
            return ""
        if cmd == "nvidia-smi":
            if sys_name != "Linux":
                return ""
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
            except subprocess.TimeoutExpired:
                return "ERROR:NVIDIA_SMI_TIMEOUT"
            except (OSError, subprocess.SubprocessError):
                return ""
        return ""

    _runner.paper1_system_probe_runner = True  # type: ignore[attr-defined]
    return _runner


def _default_system_probe_runner(cmd: str) -> str:
    """Safe host probe runner that collects real system evidence."""
    return make_system_probe_runner()(cmd)


def capture_runtime(
    probe_runner: Callable[[str], str] | None = None,
    *,
    runner: Callable[[str], str] | None = None,
    campaign_dir: Path | str | None = None,
    runtime_cfg: Mapping[str, Any] | None = None,
    release: Any | None = None,
    receipt_path: Path | str | None = None,
    container_release_root: Path | str | None = None,
    container_identity_path: Path | str | None = None,
    **kwargs: Any,
) -> RuntimeEvidence:
    """Capture runtime environment facts via an injected probe or real host inspection.

    CPU builds/tests explicitly report ``captured_on_gpu_host=False`` and
    ``gpu_health_checked=False``. Distinguishes successful measurements from probe errors.
    """
    eff_runner = probe_runner or runner
    if eff_runner is None:
        eff_runner = make_system_probe_runner(
            campaign_dir=campaign_dir,
            runtime_cfg=runtime_cfg,
            release=release,
            receipt_path=receipt_path,
            container_release_root=container_release_root,
            container_identity_path=container_identity_path,
        )

    probe_status: dict[str, str] = {}
    probe_errors: list[str] = []

    def record_probe_error(code: str) -> None:
        if code and code not in probe_errors:
            probe_errors.append(code)

    smi_out = eff_runner("nvidia-smi").strip()
    if smi_out.startswith("ERROR:"):
        record_probe_error(smi_out.removeprefix("ERROR:").strip() or "NVIDIA_SMI_PROBE_FAILED")
        smi_out = ""
    kv_fields: dict[str, str] = {}
    for line in smi_out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            kv_fields[k.strip()] = v.strip()

    if smi_out and not kv_fields:
        m = re.search(r"GPU\s+\d+:\s+([^(]+?)\s+\(UUID:\s+([^)]+)\)", smi_out)
        if m:
            kv_fields["gpu_name"] = m.group(1).strip()
            kv_fields["gpu_uuid"] = m.group(2).strip()
            kv_fields["gpu_count"] = "1"

    has_gpu = bool(smi_out and ("GPU " in smi_out or "gpu_uuid" in kv_fields or "gpu_name" in kv_fields))
    ports_raw = eff_runner("ports").strip()
    if ports_raw.startswith("ERROR:"):
        err_code = ports_raw.removeprefix("ERROR:").strip() or "LISTENING_PORTS_PROBE_FAILED"
        record_probe_error(err_code)
        probe_status["listening_ports"] = "error"
        ports: tuple[int, ...] = ()
    else:
        probe_status["listening_ports"] = "ok"
        ports = tuple(int(tok) for tok in ports_raw.split() if tok.isdigit())

    # Signed rule B1: record every listening socket; drop a port only if every socket on it is a
    # valid Docker-DNS exemption. Without a usable socket probe the port rule applies unchanged.
    listening_sockets: tuple[Mapping[str, Any], ...] = ()
    sockets_raw = eff_runner("listening_sockets").strip()
    if sockets_raw.startswith("ERROR:"):
        probe_status["listening_sockets"] = "error"
    elif sockets_raw:
        try:
            parsed_socks = json.loads(sockets_raw)
        except ValueError:
            parsed_socks = None
        if isinstance(parsed_socks, list) and all(isinstance(x, Mapping) for x in parsed_socks):
            probe_status["listening_sockets"] = "ok"
            listening_sockets = tuple(dict(x) for x in parsed_socks)
            by_port: dict[int, list[Mapping[str, Any]]] = {}
            for sock in listening_sockets:
                with suppress(TypeError, ValueError):
                    by_port.setdefault(int(sock.get("port")), []).append(sock)
            exempt_ports = {
                port
                for port, socks in by_port.items()
                if socks and all(bool(x.get("exempt")) and _socket_exemption_valid(x) for x in socks)
            }
            ports = tuple(p for p in ports if p not in exempt_ports)
        else:
            probe_status["listening_sockets"] = "error"

    vcpu_raw = eff_runner("vcpu").strip()
    if vcpu_raw.startswith("ERROR:") or not vcpu_raw or not vcpu_raw.isdigit() or int(vcpu_raw) <= 0:
        if vcpu_raw.startswith("ERROR:"):
            record_probe_error(vcpu_raw.removeprefix("ERROR:").strip() or "CGROUP_CPU_PROBE_FAILED")
        probe_status["vcpu"] = "error"
        vcpu_val = 0
    else:
        probe_status["vcpu"] = "ok"
        vcpu_val = int(vcpu_raw)

    # Host CPU identity: diagnostic only, fail-soft (an unknown or failing probe leaves None).
    host_cpu_val: dict[str, Any] | None = None
    try:
        host_cpu_raw = str(eff_runner("host_cpu") or "").strip()
        parsed_cpu = json.loads(host_cpu_raw) if host_cpu_raw.startswith("{") else None
        if isinstance(parsed_cpu, dict):
            host_cpu_val = parsed_cpu
    except Exception:  # noqa: BLE001 - diagnostic probe must never fail qualification
        host_cpu_val = None

    ram_raw = eff_runner("ram_gb").strip()
    ram_val = 0.0
    if ram_raw.startswith("ERROR:") or not ram_raw:
        if ram_raw.startswith("ERROR:"):
            record_probe_error(ram_raw.removeprefix("ERROR:").strip() or "CGROUP_MEMORY_PROBE_FAILED")
        probe_status["ram_gb"] = "error"
    else:
        try:
            parsed_ram = float(ram_raw)
            if math.isfinite(parsed_ram) and parsed_ram > 0:
                ram_val = parsed_ram
                probe_status["ram_gb"] = "ok"
            else:
                probe_status["ram_gb"] = "error"
        except ValueError:
            probe_status["ram_gb"] = "error"

    disk_raw = eff_runner("free_disk_gb").strip()
    disk_val = 0.0
    if isinstance(runtime_cfg, Mapping) and any(
        k in runtime_cfg
        for k in ("workspace_path", "proc_mounts_path", "require_persistent_mount")
    ):
        record_probe_error("WORKSPACE_DISK_PROBE_FAILED")
        probe_status["workspace_free_disk_gb"] = "error"
    elif disk_raw.startswith("ERROR:") or not disk_raw:
        if disk_raw.startswith("ERROR:"):
            record_probe_error(
                disk_raw.removeprefix("ERROR:").strip() or "WORKSPACE_DISK_PROBE_FAILED"
            )
        probe_status["workspace_free_disk_gb"] = "error"
    else:
        try:
            parsed_disk = float(disk_raw)
            if math.isfinite(parsed_disk) and parsed_disk >= 0:
                disk_val = parsed_disk
                probe_status["workspace_free_disk_gb"] = "ok"
            else:
                probe_status["workspace_free_disk_gb"] = "error"
        except ValueError:
            probe_status["workspace_free_disk_gb"] = "error"

    py_ver = eff_runner("python").strip()

    gpu_count_str = kv_fields.get("gpu_count", "")
    gpu_count = int(gpu_count_str) if gpu_count_str.isdigit() else 0
    gpu_name = kv_fields.get("gpu_name") or None
    gpu_uuid = kv_fields.get("gpu_uuid") or None
    mem_str = kv_fields.get("memory_total_mib", "")
    gpu_mem = int(mem_str) if mem_str.isdigit() else None
    mig_mode = kv_fields.get("mig_mode") or None
    driver_ver = kv_fields.get("driver_version") or eff_runner("driver").strip() or None

    foreign_pids_raw = (
        kv_fields.get("foreign_gpu_pids")
        or eff_runner("foreign_gpu_pids")
        or eff_runner("foreign-gpu-pids")
    ).strip()
    if foreign_pids_raw.startswith("ERROR:"):
        err_code = foreign_pids_raw.removeprefix("ERROR:").strip() or "GPU_PROCESS_PROBE_FAILED"
        record_probe_error(err_code)
        probe_status["foreign_gpu_pids"] = "error"
        foreign_gpu_pids: tuple[int, ...] = ()
    else:
        probe_status["foreign_gpu_pids"] = "ok"
        foreign_gpu_pids = tuple(
            int(tok)
            for tok in foreign_pids_raw.replace(",", " ").split()
            if tok.isdigit()
        )

    observed_revs: dict[str, str] = {}
    revs_raw = (eff_runner("model_revisions") or eff_runner("model-revisions")).strip()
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
        or eff_runner("gpu_temperature_c")
        or eff_runner("gpu-temperature-c")
    ).strip()
    gpu_temp: float | None = None
    if temp_raw:
        try:
            parsed_temp = float(temp_raw)
            if math.isfinite(parsed_temp):
                gpu_temp = parsed_temp
        except ValueError:
            gpu_temp = None

    help_text = (eff_runner("vllm --help=all") or eff_runner("vllm_help")).strip()
    # Real host inspection: no runner given, or the system runner of make_system_probe_runner (the
    # path `paper1ctl preflight` takes). Before 2026-11-20 the second case skipped both checks,
    # against the decisions V5-c and gap (b) of 2026-11-16/17 (audit item 5).
    real_host = (probe_runner is None and runner is None) or bool(
        getattr(eff_runner, "paper1_system_probe_runner", False)
    )
    if real_host:
        # The installed vllm package is hashed on the host and compared with what the release
        # declares: the shipped files unchanged, the two patched files equal to the patch's
        # result. Declared hashes alone prove nothing about the image that is running.
        source_errors = check_installed_vllm_source(
            eff_runner("vllm-installed-source"), container_release_root
        )
        for source_error in source_errors:
            record_probe_error(source_error)
        probe_status["vllm_installed_source"] = "error" if source_errors else "ok"
        # Real host inspection (the pod): the CLI itself must list the five serving flags the
        # campaign uses. The image build can only check their definitions statically, because
        # `vllm serve --help` needs the GPU driver. A missing flag is a probe error, which
        # check_runtime turns into a failed preflight (the campaign is refused).
        from paper1.nvidia_release import REQUIRED_VLLM_CLI_FLAGS

        missing_flags = [flag for flag in REQUIRED_VLLM_CLI_FLAGS if flag not in help_text]
        if missing_flags:
            probe_status["vllm_cli_flags"] = "error"
            record_probe_error("VLLM_CLI_REQUIRED_FLAGS_MISSING:" + ",".join(missing_flags))
        else:
            probe_status["vllm_cli_flags"] = "ok"
    cfg_text = (eff_runner("serving-config") or eff_runner("serving_config")).strip()
    cfg_src_raw = (
        eff_runner("serving-config-source") or eff_runner("serving_config_source")
    ).strip()
    if cfg_text:
        if cfg_src_raw:
            serving_config_source = cfg_src_raw
        elif isinstance(runtime_cfg, Mapping) and (
            runtime_cfg.get("server_pid") is not None
            or runtime_cfg.get("server_pid_by_model") is not None
        ):
            serving_config_source = "observed_proc_cmdline"
        else:
            serving_config_source = "planned_launcher"
        probe_status["serving_config"] = serving_config_source
    else:
        serving_config_source = cfg_src_raw or "missing"
        probe_status["serving_config"] = "error"

    img_raw = (
        eff_runner("image_digest") or eff_runner("image-digest")
    ).strip()
    base_img_raw = (
        eff_runner("base_image_digest") or eff_runner("base-image-digest")
    ).strip()
    built_img_raw = (
        eff_runner("built_image_digest") or eff_runner("built-image-digest")
    ).strip()
    img_src_raw = (
        eff_runner("image_identity_source") or eff_runner("image-identity-source")
    ).strip()

    exp_base_digest = str(
        getattr(release, "base_image_digest", "")
        or getattr(release, "image_digest", "")
        or PINNED_BASE_IMAGE_DIGEST
    )
    receipt_identity: dict[str, str] = {}
    if (
        campaign_dir is not None
        or runtime_cfg is not None
        or receipt_path is not None
        or container_release_root is not None
        or container_identity_path is not None
    ):
        receipt_identity = _probe_running_image_identity(
            campaign_dir=campaign_dir,
            runtime_cfg=runtime_cfg,
            release=release,
            receipt_path=receipt_path,
            container_release_root=container_release_root,
            container_identity_path=container_identity_path,
        )

    if img_raw.startswith("ERROR:"):
        err_code = img_raw.removeprefix("ERROR:").strip() or "BUILD_RECEIPT_INVALID"
        record_probe_error(err_code)
        probe_status["image_digest"] = "error"
        img_digest = ""
        base_img_digest = base_img_raw or receipt_identity.get("base_image_digest") or exp_base_digest
        built_img_digest = ""
        img_id_source = "error"
    elif receipt_identity.get("error"):
        err_code = receipt_identity["error"].removeprefix("ERROR:").strip() or "BUILD_RECEIPT_INVALID"
        record_probe_error(err_code)
        probe_status["image_digest"] = "error"
        img_digest = ""
        base_img_digest = receipt_identity.get("base_image_digest") or exp_base_digest
        built_img_digest = receipt_identity.get("built_image_digest") or ""
        img_id_source = receipt_identity.get("container_image_identity_source") or "error"
    elif receipt_identity.get("built_image_digest"):
        rec_built = receipt_identity["built_image_digest"]
        if (
            img_raw
            and img_raw != rec_built
            and img_raw != receipt_identity.get("base_image_digest")
        ):
            record_probe_error("CONTAINER_RUNTIME_IDENTITY_MISMATCH")
            probe_status["image_digest"] = "error"
            img_digest = ""
            base_img_digest = receipt_identity.get("base_image_digest") or exp_base_digest
            built_img_digest = rec_built
            img_id_source = "container_runtime_mismatch"
        else:
            img_digest = rec_built
            base_img_digest = receipt_identity.get("base_image_digest") or exp_base_digest
            built_img_digest = rec_built
            img_id_source = (
                receipt_identity.get("container_image_identity_source")
                or "verified_receipt_and_baked_release"
            )
            probe_status["image_digest"] = "ok"
    else:
        img_digest = img_raw
        base_img_digest = base_img_raw or exp_base_digest
        built_img_digest = built_img_raw or (
            img_digest if img_digest and img_digest != base_img_digest else ""
        )
        img_id_source = img_src_raw or ("probe_runner" if img_digest else "missing")
        probe_status["image_digest"] = "ok" if img_digest else "error"

    cuda_ver = (eff_runner("cuda") or eff_runner("cuda-runtime")).strip() or None
    torch_ver = (eff_runner("torch") or eff_runner("torch-version")).strip() or None
    vllm_ver = (eff_runner("vllm") or eff_runner("vllm-version")).strip() or None
    log_raw = eff_runner("logs") or eff_runner("log-excerpt")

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
        vcpu_count=vcpu_val,
        host_cpu=host_cpu_val,
        ram_total_gb=ram_val,
        workspace_free_disk_gb=disk_val,
        listening_ports=ports,
        listening_sockets=listening_sockets,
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
        serving_config_source=serving_config_source,
        probe_status=probe_status,
        probe_errors=tuple(probe_errors),
        base_image_digest=base_img_digest,
        built_image_digest=built_img_digest,
        container_image_identity_source=img_id_source,
    )


# nvidia-smi "name" must contain this string (for example "NVIDIA A100-SXM4-80GB").
APPROVED_GPU_NAME_SUBSTRING = "A100-SXM4-80GB"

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
        if code and code not in errors:
            errors.append(code)

    exp_base_digest = str(
        getattr(release, "base_image_digest", "")
        or getattr(release, "image_digest", "")
        or ""
    )
    exp_built_digest = str(getattr(release, "built_image_digest", "") or "")
    ev_img_digest = str(getattr(evidence, "image_digest", "") or "")
    ev_base_digest = str(getattr(evidence, "base_image_digest", "") or "")
    ev_built_digest = str(getattr(evidence, "built_image_digest", "") or "")
    ev_id_source = str(
        getattr(evidence, "container_image_identity_source", "unverified") or "unverified"
    )

    if isinstance(runtime_cfg, Mapping) and any(
        k in runtime_cfg
        for k in ("workspace_path", "proc_mounts_path", "require_persistent_mount")
    ):
        add_error("WORKSPACE_DISK_PROBE_FAILED")
        add_error("INSUFFICIENT_FREE_DISK")

    if isinstance(runtime_cfg, Mapping) and any(
        k in runtime_cfg
        for k in (
            "build_receipt_path",
            "running_container_image_digest",
            "container_release_root",
            "require_container_runtime_identity",
        )
    ):
        rt_identity = _probe_running_image_identity(runtime_cfg=runtime_cfg, release=release)
        if rt_identity.get("error"):
            add_error(rt_identity["error"].removeprefix("ERROR:").strip() or "BUILD_RECEIPT_INVALID")
            add_error("IMAGE_DIGEST_MISMATCH")
        elif rt_identity.get("built_image_digest"):
            if ev_img_digest and ev_img_digest != rt_identity["built_image_digest"]:
                add_error("CONTAINER_RUNTIME_IDENTITY_MISMATCH")
                add_error("IMAGE_DIGEST_MISMATCH")

    if not _IMAGE_DIGEST_RE.fullmatch(exp_base_digest) or not _IMAGE_DIGEST_RE.fullmatch(ev_img_digest):
        add_error("IMAGE_DIGEST_MISMATCH")
    elif ev_base_digest and ev_base_digest != exp_base_digest:
        add_error("IMAGE_DIGEST_MISMATCH")
    elif ev_id_source in {
        "error",
        "invalid_receipt",
        "release_mismatch",
        "container_runtime_mismatch",
        "receipt_only_unverified_runtime",
        "verified_build_receipt",
        "verified_receipt_and_container_env",
    }:
        add_error("CONTAINER_RUNTIME_IDENTITY_MISMATCH")
        add_error("IMAGE_DIGEST_MISMATCH")
    elif exp_built_digest:
        if (
            not _IMAGE_DIGEST_RE.fullmatch(exp_built_digest)
            or exp_built_digest == exp_base_digest
            or ev_img_digest != exp_built_digest
            or (ev_built_digest and ev_built_digest != exp_built_digest)
            or (
                ev_id_source not in _VERIFIED_IMAGE_IDENTITY_SOURCES
                and ev_id_source not in {"unverified", "probe_runner"}
            )
        ):
            add_error("IMAGE_DIGEST_MISMATCH")
    elif ev_built_digest:
        if (
            not _IMAGE_DIGEST_RE.fullmatch(ev_built_digest)
            or ev_built_digest == exp_base_digest
            or ev_img_digest != ev_built_digest
            or ev_id_source not in _VERIFIED_IMAGE_IDENTITY_SOURCES
        ):
            add_error("IMAGE_DIGEST_MISMATCH")
    elif ev_img_digest != release.image_digest:
        add_error("IMAGE_DIGEST_MISMATCH")

    if (
        not _is_sha256(evidence.nvidia_smi_sha256)
        or not _is_sha256(evidence.vllm_cli_help_sha256)
        or not _is_sha256(evidence.effective_serving_config_sha256)
    ):
        add_error("MISSING_EVIDENCE_HASH")

    if _contains_secret(evidence.sanitized_log_excerpt):
        add_error("SECRET_MATERIAL_IN_CAPTURE")

    # Fail closed on any explicit probe failure recorded in RuntimeEvidence
    for p_err in getattr(evidence, "probe_errors", ()) or ():
        add_error(str(p_err))
        if p_err == "GPU_PROCESS_PROBE_FAILED":
            add_error("FOREIGN_GPU_PROCESS_DETECTED")
        elif p_err == "LISTENING_PORTS_PROBE_FAILED":
            add_error("FOREIGN_LISTENER_DETECTED")
        elif p_err in {"CGROUP_MEMORY_PROBE_FAILED", "CGROUP_CPU_PROBE_FAILED"}:
            add_error("INSUFFICIENT_HOST_CPU_OR_RAM")
        elif p_err == "WORKSPACE_DISK_PROBE_FAILED":
            add_error("INSUFFICIENT_FREE_DISK")
        elif p_err in {
            "BUILD_RECEIPT_INVALID",
            "BUILD_RECEIPT_RELEASE_MISMATCH",
            "CONTAINER_RUNTIME_IDENTITY_MISMATCH",
        }:
            add_error("IMAGE_DIGEST_MISMATCH")

    p_status = getattr(evidence, "probe_status", {}) or {}
    if isinstance(p_status, Mapping):
        if p_status.get("foreign_gpu_pids") == "error":
            add_error("GPU_PROCESS_PROBE_FAILED")
            add_error("FOREIGN_GPU_PROCESS_DETECTED")
        if p_status.get("listening_ports") == "error":
            add_error("LISTENING_PORTS_PROBE_FAILED")
            add_error("FOREIGN_LISTENER_DETECTED")
        if p_status.get("ram_gb") == "error" or p_status.get("vcpu") == "error":
            add_error("INSUFFICIENT_HOST_CPU_OR_RAM")
        if p_status.get("workspace_free_disk_gb") == "error":
            add_error("INSUFFICIENT_FREE_DISK")
        if p_status.get("image_digest") == "error":
            add_error("IMAGE_DIGEST_MISMATCH")

    require_observed_cfg = bool(
        isinstance(runtime_cfg, Mapping)
        and (
            runtime_cfg.get("require_observed_serving_config")
            or runtime_cfg.get("server_pid") is not None
            or runtime_cfg.get("server_pid_by_model") is not None
        )
    )
    cfg_source = str(getattr(evidence, "serving_config_source", "unverified") or "unverified")
    if require_observed_cfg and not cfg_source.startswith("observed"):
        add_error("OBSERVED_SERVING_CONFIG_REQUIRED")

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

    # Strictly restrict allowed GPU names to the approved SKU - the SXM4 80 GB A100 of the locked
    # hardware class (DR-4 R4.12), so a PCIe A100 no longer passes - and optionally "H100".
    effective_allowed_gpus: list[str] = [APPROVED_GPU_NAME_SUBSTRING]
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
    for sock in getattr(evidence, "listening_sockets", ()) or ():
        claims_exempt = bool(sock.get("exempt"))
        exempt_ok = claims_exempt and _socket_exemption_valid(sock)
        # Refuse a broken exemption claim, and any non-exempt socket other than SSH.
        if (claims_exempt and not exempt_ok) or (not claims_exempt and sock.get("port") != 22):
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
                "listening_sockets": [dict(x) for x in evidence.listening_sockets],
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
                # Joins the digest only when captured (older evidence keeps its digest).
                **(
                    {"host_cpu": dict(evidence.host_cpu)}
                    if getattr(evidence, "host_cpu", None)
                    else {}
                ),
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


# --- Task 5: Both-model E0 + state + A/B/C overhead qualification (6048 attempts/model, 12096 total) ---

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
# Signed addendum 2026-12-17 (docs/decisions/2026-12-17-paper1-qualify-overhead-gate-12-blocks-addendum.md §1.1):
# 12 blocks per model x regime cell = the six permutations run twice (blocks 0-5, then 6-11 in the same order).
OVERHEAD_BLOCK_COUNT = 12
OVERHEAD_BLOCK_SCHEDULE: tuple[tuple[str, str, str], ...] = OVERHEAD_BLOCK_ORDERS * (
    OVERHEAD_BLOCK_COUNT // len(OVERHEAD_BLOCK_ORDERS)
)
# C-run overlap / queue-while-active coverage: the source design's 5 of 6 blocks, same proportion -> 10 of 12.
OVERHEAD_COVERAGE_MIN_BLOCKS = OVERHEAD_BLOCK_COUNT * 5 // 6
SETUP_REQUESTS_PER_CONDITION = 20
MEASURED_REQUESTS_PER_CONDITION = 64
REQUESTS_PER_CONDITION_RUN = SETUP_REQUESTS_PER_CONDITION + MEASURED_REQUESTS_PER_CONDITION  # 84
ATTEMPTS_PER_MODEL = (
    len(OVERHEAD_REGIMES)
    * OVERHEAD_BLOCK_COUNT
    * 3
    * REQUESTS_PER_CONDITION_RUN
)  # 2 * 12 * 3 * 84 = 6048
TOTAL_OVERHEAD_ATTEMPTS = 2 * ATTEMPTS_PER_MODEL  # 12096

# Two-sided 90% t-critical, df = OVERHEAD_BLOCK_COUNT - 1 = 11: t(0.95; 11) (same as the one-sided 95% value)
_T_CRIT_DF11_90_TWO_SIDED = 1.7958848187040437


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
    n = OVERHEAD_BLOCK_COUNT
    if len(numerator_values) != n or len(denominator_values) != n:
        raise ValueError(f"overhead gate requires exactly {n} paired blocks")
    for val in (*numerator_values, *denominator_values):
        if not math.isfinite(val) or val <= 0:
            return float("nan"), float("nan")
    log_diffs = [
        math.log(num / den)
        for num, den in zip(numerator_values, denominator_values, strict=True)
    ]
    mean_log = sum(log_diffs) / n
    var_log = sum((x - mean_log) ** 2 for x in log_diffs) / (n - 1)
    se_log = math.sqrt(var_log / n)
    half_width = _T_CRIT_DF11_90_TWO_SIDED * se_log
    return math.exp(mean_log - half_width), math.exp(mean_log + half_width)


def _finite_or_none(value: float) -> float | None:
    return float(value) if isinstance(value, (int, float)) and math.isfinite(value) else None


def overhead_bounds_diagnostics(
    measurements: Sequence[ConditionBlockMeasurement],
) -> list[dict[str, Any]]:
    """The overhead gate's numbers, for the failure record (diagnostic only; decision of 2026-11-21).

    Recomputes, from the measured rows, the same paired log-ratio intervals ``run_qualification``
    compares with the signed thresholds (C/B upper < 1.05; B/A within [0.95, 1.05]): per model and
    regime, for latency and makespan, the interval ends and the point ratio (geometric mean of the
    OVERHEAD_BLOCK_COUNT block ratios). It decides nothing: the qualify verdict comes from ``run_qualification`` alone.
    A group without OVERHEAD_BLOCK_COUNT complete A/B/C blocks is listed with ``complete`` false and no bounds.
    """
    groups: dict[tuple[str, str], dict[tuple[int, str], ConditionBlockMeasurement]] = {}
    for m in measurements:
        groups.setdefault((str(m.model_id), str(m.regime_id)), {})[(m.block_index, str(m.condition))] = m
    out: list[dict[str, Any]] = []
    for (model_id, regime_id), cells in sorted(groups.items()):
        entry: dict[str, Any] = {"model_id": model_id, "regime_id": regime_id}
        series: dict[str, list[float]] = {}
        complete = True
        for cond in ("A", "B", "C"):
            lat, mk = [], []
            for blk in range(OVERHEAD_BLOCK_COUNT):
                row = cells.get((blk, cond))
                if row is None:
                    complete = False
                    break
                lat.append(float(row.mean_client_latency_ms))
                mk.append(float(row.measured_makespan_ms))
            series[f"{cond}_lat"], series[f"{cond}_mk"] = lat, mk
        entry["complete"] = complete
        if complete:
            for name, num, den in (
                ("cb_latency", "C_lat", "B_lat"), ("cb_makespan", "C_mk", "B_mk"),
                ("ba_latency", "B_lat", "A_lat"), ("ba_makespan", "B_mk", "A_mk"),
            ):
                lower, upper = _paired_log_ratio_bounds(series[num], series[den])
                pairs = list(zip(series[num], series[den], strict=True))
                point = (
                    math.exp(sum(math.log(n / d) for n, d in pairs) / OVERHEAD_BLOCK_COUNT)
                    if all(math.isfinite(v) and v > 0 for pair in pairs for v in pair) else float("nan")
                )
                entry[name] = {"lower": _finite_or_none(lower), "point": _finite_or_none(point),
                               "upper": _finite_or_none(upper)}
        out.append(entry)
    return out


def measurement_rows_for_record(
    measurements: Sequence[ConditionBlockMeasurement],
) -> list[dict[str, Any]]:
    """The measured rows as JSON values (a non-finite float becomes null, so the file stays JSON)."""
    import dataclasses

    rows = []
    for m in measurements:
        row = dataclasses.asdict(m)
        rows.append({k: (_finite_or_none(v) if isinstance(v, float) else v) for k, v in row.items()})
    return rows


def run_qualification(
    config: Mapping[str, Any] | Callable[[], Sequence[ConditionBlockMeasurement]],
    backend: Callable[[], Sequence[ConditionBlockMeasurement]] | None = None,
    evidence_sink: list[QualificationReport] | None = None,
) -> QualificationReport:
    """Evaluate 2-model × 2-regime × 12-block × 3-condition overhead and state qualification."""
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
        if type(m.block_index) is not int or not (0 <= m.block_index < OVERHEAD_BLOCK_COUNT):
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

    if len(measurements) != len(models) * len(OVERHEAD_REGIMES) * OVERHEAD_BLOCK_COUNT * 3:  # 144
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
            if len(rows) != OVERHEAD_BLOCK_COUNT * 3:  # 36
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
            for blk_idx in range(OVERHEAD_BLOCK_COUNT):
                blk_rows = [r for r in rows if r.block_index == blk_idx]
                if tuple(r.condition for r in blk_rows) != OVERHEAD_BLOCK_SCHEDULE[blk_idx]:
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

            if c_overlaps < OVERHEAD_COVERAGE_MIN_BLOCKS:
                inconclusive = True
                reasons.append(f"INSUFFICIENT_OVERLAP_{model_id}_{regime_id}")
            if regime_id == "burst32" and c_queued < OVERHEAD_COVERAGE_MIN_BLOCKS:
                inconclusive = True
                reasons.append(f"INSUFFICIENT_QUEUE_WHILE_ACTIVE_{model_id}_{regime_id}")

            if len(a_lat) == OVERHEAD_BLOCK_COUNT:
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
    burst32_queued_blocks: int = OVERHEAD_BLOCK_COUNT,
    overlap_blocks: int = OVERHEAD_BLOCK_COUNT,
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
            for blk_idx in range(OVERHEAD_BLOCK_COUNT):
                base_ms = 100.0 + blk_idx * 0.1
                a_ms = base_ms
                b_ms = a_ms * ba_ratio
                c_ms = b_ms * cb_ratio
                cond_vals = {"A": a_ms, "B": b_ms, "C": c_ms}
                for cond in OVERHEAD_BLOCK_SCHEDULE[blk_idx]:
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


def release_expectation_from_dict(
    payload: Mapping[str, Any],
    *,
    release_descriptor_sha256: str = "",
) -> ReleaseExpectation:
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
    container_img = payload.get("container_image")
    if not isinstance(container_img, Mapping):
        container_img = {}
    upstream_vllm = payload.get("upstream_vllm")
    if not isinstance(upstream_vllm, Mapping):
        upstream_vllm = {}

    base_img = str(
        payload.get("base_image_digest")
        or container_img.get("dockerfile_from_digest")
        or container_img.get("linux_amd64_digest")
        or upstream_vllm.get("docker_linux_amd64_digest")
        or payload.get("image_digest")
        or PINNED_BASE_IMAGE_DIGEST
    )
    raw_built = str(payload.get("built_image_digest") or "").strip()
    built_img = raw_built if _IMAGE_DIGEST_RE.fullmatch(raw_built) else ""
    build_code_sha = str(payload.get("build_code_sha256") or "")
    rel_desc_sha = str(
        release_descriptor_sha256 or payload.get("release_descriptor_sha256") or ""
    )

    return ReleaseExpectation(
        release_id=str(payload.get("release_id", "rel-20261015-01")),
        image_digest=str(payload.get("image_digest") or base_img),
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
        base_image_digest=base_img,
        built_image_digest=built_img,
        build_code_sha256=build_code_sha,
        release_descriptor_sha256=rel_desc_sha,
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
            "listening_sockets": [dict(x) for x in ev.listening_sockets],
            **({"host_cpu": dict(ev.host_cpu)} if getattr(ev, "host_cpu", None) else {}),
            "nvidia_smi_sha256": ev.nvidia_smi_sha256,
            "vllm_cli_help_sha256": ev.vllm_cli_help_sha256,
            "effective_serving_config_sha256": ev.effective_serving_config_sha256,
            "sanitized_log_excerpt": ev.sanitized_log_excerpt,
            "gpu_health_checked": bool(ev.gpu_health_checked),
            "foreign_gpu_pids": list(ev.foreign_gpu_pids),
            "observed_model_revisions": dict(ev.observed_model_revisions),
            "gpu_temperature_c": ev.gpu_temperature_c,
            "serving_config_source": getattr(ev, "serving_config_source", "unverified"),
            "probe_status": dict(getattr(ev, "probe_status", {}) or {}),
            "probe_errors": list(getattr(ev, "probe_errors", ()) or ()),
            "base_image_digest": getattr(ev, "base_image_digest", "") or "",
            "built_image_digest": getattr(ev, "built_image_digest", "") or "",
            "container_image_identity_source": getattr(
                ev, "container_image_identity_source", "unverified"
            ),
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
    p_status = ev_raw.get("probe_status")
    p_errors = ev_raw.get("probe_errors")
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
        listening_sockets=tuple(
            dict(x) for x in ev_raw.get("listening_sockets", ()) if isinstance(x, Mapping)
        ),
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
        serving_config_source=str(ev_raw.get("serving_config_source") or "unverified"),
        host_cpu=(
            dict(ev_raw["host_cpu"]) if isinstance(ev_raw.get("host_cpu"), Mapping) else None
        ),
        probe_status=(
            {str(k): str(v) for k, v in p_status.items()} if isinstance(p_status, Mapping) else {}
        ),
        probe_errors=(
            tuple(str(x) for x in p_errors) if isinstance(p_errors, (list, tuple)) else ()
        ),
        base_image_digest=str(ev_raw.get("base_image_digest") or ""),
        built_image_digest=str(ev_raw.get("built_image_digest") or ""),
        container_image_identity_source=str(
            ev_raw.get("container_image_identity_source") or "unverified"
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
    """Execute the 2-model × 2-regime × 12-block × 3-condition qualification design via block_runner."""
    import inspect

    n_params = len(inspect.signature(block_runner).parameters)

    def _collect() -> Sequence[ConditionBlockMeasurement]:
        rows: list[ConditionBlockMeasurement] = []
        for model_id in ("main7b", "external3b"):
            for regime_id, _, _, _ in OVERHEAD_REGIMES:
                for blk_idx in range(OVERHEAD_BLOCK_COUNT):
                    for cond in OVERHEAD_BLOCK_SCHEDULE[blk_idx]:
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
            try:
                events, req_rows, adm_cfg = state_probe_runner(model_id)
            except AdmissionTraceMissingError:
                # No trace file at all (unpatched vLLM or collector off): a reasoned failure of
                # this model's state qualification, not an unexplained exception.
                extra_reasons.append(f"STATE_QUALIFICATION_FAILED_{model_id}")
                extra_reasons.append(f"STATE_{model_id}_TRACE_MISSING")
                continue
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
                for blk_idx in range(OVERHEAD_BLOCK_COUNT):
                    block_probes: dict[str, ProbeMeasurement] = {}
                    for cond in OVERHEAD_BLOCK_SCHEDULE[blk_idx]:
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


