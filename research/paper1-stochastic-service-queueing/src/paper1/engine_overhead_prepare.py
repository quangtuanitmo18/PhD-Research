"""Strict offline preparation and attestation for the overhead study."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
from typing import Any

from paper1.engine_event_source import _open_directory, _read_regular
from paper1.engine_overhead_environment import (
    LEGACY_SCHEMA as LEGACY_CHILD_ENVIRONMENT_SCHEMA,
)
from paper1.engine_overhead_environment import (
    SCHEMA as CHILD_ENVIRONMENT_SCHEMA,
)
from paper1.engine_overhead_environment import (
    capture_child_environment,
    validate_child_environment,
)
from paper1.engine_overhead_evidence import (
    BUNDLE_SCHEMA_VERSION,
    EXECUTION_SCHEMA_VERSION,
    LIFECYCLE_SCHEMA_VERSION,
    REQUEST_SCHEMA_VERSION,
)
from paper1.engine_overhead_source import (
    ProtectedSourceFile,
    SourcePreparation,
    _require_same_directory,
    attest_overhead_sources,
    prepare_overhead_sources,
)
from paper1.engine_overhead_workload import (
    ConditionRunPlan,
    OverheadAttempt,
    OverheadCondition,
    OverheadStudyPlan,
    workload_payload,
)
from paper1.json_evidence import strict_json_loads
from paper1.records import GenerationMode
from paper1.storage import _rename_no_replace
from paper1.workload import RequestSpec

LEGACY_MANIFEST_SCHEMA_VERSION = "paper1.mei_overhead.prepare.v1"
V2_MANIFEST_SCHEMA_VERSION = "paper1.mei_overhead.prepare.v2"
MANIFEST_SCHEMA_VERSION = "paper1.mei_overhead.prepare.v3"
MODEL_REVISION = "4f83f8f146fdf28b512a06562b671d7af4fab457"
RUNTIME_VERSIONS = {
    "mlx": "0.32.2",
    "mlx_metal": "0.32.2",
    "mlx_lm": "0.31.3",
    "transformers": "5.17.0",
}
_WORKLOAD_SCHEMA_VERSION = "paper1.mei_overhead.workload.v1"
_DIGEST = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_HF_REPO = "models--mlx-community--Qwen2.5-3B-Instruct-4bit"
_HF_LINK = re.compile(r"\.\./\.\./blobs/([0-9a-f]{40}|[0-9a-f]{64})\Z", re.ASCII)
_OUTPUT_ROOTS = {
    "condition_bundle_root": "live/condition-bundles",
    "lifecycle_root": "live/lifecycle",
    "staging_root": "live/staging",
    "report_root": "reports",
}
_LEGACY_MANIFEST_FIELDS = (
    "schema_version",
    "study_id",
    "seed",
    "plan",
    "source_preparation",
    "model_snapshot",
    "model_inventory",
    "analysis_contract",
    "deadlines",
    "environment_contract",
    "paths",
    "approved_phase",
    "live_authorized",
    "authorized_at_utc",
)
_MANIFEST_FIELDS = _LEGACY_MANIFEST_FIELDS + ("controller_source",)
_CONTROLLER_RUNNERS = {
    V2_MANIFEST_SCHEMA_VERSION: ("experiments/run_mlx_event_overhead.py",),
    MANIFEST_SCHEMA_VERSION: (
        "experiments/run_mlx_event_overhead.py",
        "experiments/run_mlx_event_overhead_once.py",
    ),
}


def _analysis_contract() -> dict[str, object]:
    return {
        "versions": {
            "design_id": "P1-MEI-OH-01",
            "workload_schema_version": _WORKLOAD_SCHEMA_VERSION,
            "request_schema_version": REQUEST_SCHEMA_VERSION,
            "execution_schema_version": EXECUTION_SCHEMA_VERSION,
            "bundle_schema_version": BUNDLE_SCHEMA_VERSION,
            "lifecycle_schema_version": LIFECYCLE_SCHEMA_VERSION,
            "instrumentation_version": "mlx-int-v1",
            "event_semantics_version": "p1-mei-events-v1",
            "event_schema_version": "paper1.mlx_engine_events.v1",
        },
        "counts": {"blocks": 6, "launches": 18, "setup_attempts": 72, "measured_attempts": 216, "all_attempts": 288},
        "client_timing": {
            "clock": "time.perf_counter_ns",
            "send_boundary": "immediately before stream/request creation",
            "received_boundary": "immediately after complete stream exhaustion and response finalization",
        },
        "primary_metrics": {
            "mean_client_response_latency_ms": "sum((client_received_ns-client_send_ns)/1e6)/12",
            "measured_workload_makespan_s": "(max(client_received_ns)-min(client_send_ns))/1e9",
        },
        "ratios": {"logger_overhead": "C/B", "patch_fidelity": "B/A", "transform": "natural_log"},
        "formulas": {
            "d_cb": "log(X_C/X_B)",
            "d_ba": "log(X_B/X_A)",
            "point_ratio": "exp(mean(d))",
            "u_cb_95": "exp(mean(d_cb)+2.0150483733330233*stdev(d_cb)/sqrt(6))",
            "l_cb_95": "exp(mean(d_cb)-2.0150483733330233*stdev(d_cb)/sqrt(6))",
            "ba_90_interval": (
                "exp(mean(d_ba)+/-2.0150483733330233*stdev(d_ba)/sqrt(6))"
            ),
        },
        "overhead_margin": 0.05,
        "logger_confidence": "one-sided 95% upper bound",
        "patch_confidence": "two-sided 90% equivalence interval",
        "block_unit_n": 6,
        "sample_sd_divisor": 5,
        "t_critical_0_95_df5": 2.0150483733330233,
        "float_serialization": "format(value, '.17g')",
        "decision_rules": {
            "logger_acceptable": "U_C/B_95 < 1.05",
            "logger_rejected": "L_C/B_95 >= 1.05",
            "patch_equivalent": "0.95 <= L_B/A_90 and U_B/A_90 <= 1.05",
            "patch_rejected": "U_B/A_90 < 0.95 or L_B/A_90 > 1.05",
        },
        "status_precedence": ["INVALID_EVIDENCE", "REJECTED", "INCONCLUSIVE", "ACCEPTED"],
        "coverage": {"observed_overlap_min_c_runs": 5, "queued_while_active_min_c_runs": 5, "c_run_count": 6},
        "request_contract": {"output_tokens_max": 32, "generation_mode": "NATURAL_EOS", "temperature": 0, "generation_seed": None},
    }


def _deadlines() -> dict[str, int]:
    return {"request_s": 60, "condition_s": 240, "cleanup_s": 30, "cooldown_s": 30, "study_s": 3600}


def _environment_contract(
    runtime_identity: dict[str, object], child_environment=None, *, controller_root=None
) -> dict[str, object]:
    versions = _runtime_versions(runtime_identity)
    if versions != RUNTIME_VERSIONS:
        raise ValueError("runtime version tuple is incompatible")
    if child_environment is not None:
        validate_child_environment(
            child_environment, runtime_identity, controller_root=controller_root
        )
    return {
        **({"child_environment": child_environment} if child_environment is not None else {}),
        "runtime_versions": versions,
        "runtime_identity": runtime_identity,
        "model_revision": MODEL_REVISION,
        "condition_a_mei_environment": [],
        "condition_bc_mei_allowlist": [
            "PAPER1_MEI_RUN_ID",
            "PAPER1_MEI_SERVER_INSTANCE_ID",
            "PAPER1_MEI_ENABLED",
            "PAPER1_MEI_STAGING_DIR",
        ],
        "condition_enabled_values": {"A": None, "B": "0", "C": "1"},
        "scheduler": {
            "serving_path": "single_process_batchable_chat",
            "decode_concurrency": 4,
            "prompt_concurrency": 1,
            "prefill_step_size": 512,
            "prompt_cache_size": 0,
        },
        "http": {
            "host": "127.0.0.1",
            "port": 8080,
            "base_url": "http://127.0.0.1:8080/v1",
            "send_request_id_header": True,
            "request_id_header": "X-Paper1-Request-ID",
            "response_id_observer": True,
        },
        "private_client_controls": {
            "authorized_manifest_sha256_env": (
                "PAPER1_OVERHEAD_AUTHORIZED_MANIFEST_SHA256"
            ),
            "absolute_condition_deadline_env": (
                "PAPER1_OVERHEAD_ABSOLUTE_CONDITION_DEADLINE"
            ),
        },
        "recorder": {"mode": "bounded_memory_end_flush", "buffer_capacity_events": 8192},
    }


@dataclass(frozen=True, slots=True)
class OverheadPreparation:
    schema_version: str
    study_id: str
    seed: int
    plan: OverheadStudyPlan
    source_preparation: SourcePreparation
    model_snapshot: Path
    model_inventory: dict[str, dict[str, object]]
    analysis_contract: dict[str, object]
    deadlines: dict[str, int]
    environment_contract: dict[str, object]
    paths: dict[str, str]
    approved_phase: str
    live_authorized: bool
    authorized_at_utc: datetime | None
    controller_source: dict[str, object] | None = None


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(data: object) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def _exact_dict(value: object, fields: tuple[str, ...], name: str) -> dict[str, Any]:
    if type(value) is not dict or set(value) != set(fields):
        raise ValueError(f"{name} schema is not exact")
    return value


def _strict_directory(path: Path) -> Path:
    path = Path(path)
    if ".." in path.parts or not path.is_absolute():
        raise ValueError("strict absolute directory path is required")
    if path.is_symlink():
        raise ValueError("strict directory path must not be a symlink")
    if not path.exists() or not path.is_dir():
        raise ValueError("strict directory path is required")
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current /= part
        if current.is_symlink():
            raise ValueError("strict directory path must not cross a symlink")
    return path


def _strict_file(path: Path) -> Path:
    path = Path(path)
    _strict_directory(path.parent)
    mode = path.lstat().st_mode
    if not stat.S_ISREG(mode):
        raise ValueError("strict regular file path is required")
    return path


def _read_regular_fd(parent_fd: int, name: str) -> bytes:
    try:
        descriptor = os.open(
            name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd
        )
    except OSError as exc:
        raise OSError("inventory entry must be a no-follow regular file") from exc
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("inventory entry is not a regular file")
        contents = stream.read()
        after = os.fstat(stream.fileno())
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError("inventory entry changed while reading")
        return contents


def _inventory_directory_fd(
    directory_fd: int, prefix: Path = Path()
) -> dict[str, dict[str, object]]:
    result: dict[str, dict[str, object]] = {}
    for name in sorted(os.listdir(directory_fd)):
        relative = prefix / name
        entry = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        if stat.S_ISDIR(entry.st_mode):
            try:
                child_fd = os.open(
                    name,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                    dir_fd=directory_fd,
                )
            except OSError as exc:
                raise OSError("inventory directory must be opened no-follow") from exc
            try:
                result.update(_inventory_directory_fd(child_fd, relative))
            finally:
                os.close(child_fd)
        elif stat.S_ISREG(entry.st_mode):
            raw = _read_regular_fd(directory_fd, name)
            result[relative.as_posix()] = {"sha256": _sha(raw), "size_bytes": len(raw)}
        else:
            raise ValueError("inventory contains a symlink or special non-regular entry")
    return result


def _inventory_directory(root: Path) -> dict[str, dict[str, object]]:
    root = _strict_directory(root)
    directory_fd = _open_directory(root)
    try:
        result = _inventory_directory_fd(directory_fd)
    finally:
        os.close(directory_fd)
    if not result:
        raise ValueError("model inventory is empty")
    return result


def _controller_project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _inventory_python_tree_fd(
    directory_fd: int, prefix: Path, *, include_bytecode: bool,
    require_readonly: bool = False,
) -> dict[str, dict[str, object]]:
    result: dict[str, dict[str, object]] = {}
    names = sorted(os.listdir(directory_fd))
    writable = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
    for name in names:
        relative = prefix / name
        entry = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        if require_readonly and entry.st_mode & writable:
            raise ValueError("frozen controller entry became writable")
        if stat.S_ISDIR(entry.st_mode):
            try:
                child_fd = os.open(
                    name,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                    dir_fd=directory_fd,
                )
            except OSError as exc:
                raise OSError("controller directory must be opened no-follow") from exc
            try:
                result.update(
                    _inventory_python_tree_fd(
                        child_fd,
                        relative,
                        include_bytecode=include_bytecode,
                        require_readonly=require_readonly,
                    )
                )
            finally:
                os.close(child_fd)
        elif stat.S_ISREG(entry.st_mode):
            if relative.suffix == ".py" or (
                include_bytecode and relative.suffix == ".pyc"
            ):
                raw = _read_regular_fd(directory_fd, name)
                result[relative.as_posix()] = {
                    "sha256": _sha(raw),
                    "size_bytes": len(raw),
                }
        else:
            raise ValueError(
                "controller source contains a symlink or special non-regular entry"
            )
        rebound = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        if (
            entry.st_dev,
            entry.st_ino,
            entry.st_mode,
            entry.st_size,
            entry.st_mtime_ns,
        ) != (
            rebound.st_dev,
            rebound.st_ino,
            rebound.st_mode,
            rebound.st_size,
            rebound.st_mtime_ns,
        ):
            raise ValueError("controller source entry changed while reading")
    if sorted(os.listdir(directory_fd)) != names:
        raise ValueError("controller source inventory changed while reading")
    return result


def _open_child_directory(
    parent_fd: int, name: str, *, require_readonly: bool = False
) -> int:
    try:
        descriptor = os.open(
            name,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
            dir_fd=parent_fd,
        )
    except OSError as exc:
        raise OSError("controller directory must be opened no-follow") from exc
    if require_readonly and os.fstat(descriptor).st_mode & (
        stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
    ):
        os.close(descriptor)
        raise ValueError("frozen controller directory became writable")
    return descriptor


def _inventory_controller_source(
    project_root: Path, *, schema_version: str, require_readonly: bool = False
) -> dict[str, object]:
    if schema_version not in _CONTROLLER_RUNNERS:
        raise ValueError("controller inventory schema is incompatible")
    include_bytecode = schema_version == MANIFEST_SCHEMA_VERSION
    project_root = _strict_directory(project_root)
    root_fd = _open_directory(project_root)
    src_fd = package_fd = experiments_fd = None
    try:
        if require_readonly and os.fstat(root_fd).st_mode & (
            stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
        ):
            raise ValueError("frozen controller root became writable")
        src_fd = _open_child_directory(
            root_fd, "src", require_readonly=require_readonly
        )
        package_fd = _open_child_directory(
            src_fd, "paper1", require_readonly=require_readonly
        )
        files = _inventory_python_tree_fd(
            package_fd,
            Path("src/paper1"),
            include_bytecode=include_bytecode,
            require_readonly=require_readonly,
        )
        experiments_fd = _open_child_directory(
            root_fd, "experiments", require_readonly=require_readonly
        )
        for relative in _CONTROLLER_RUNNERS[schema_version]:
            name = Path(relative).name
            entry = os.stat(name, dir_fd=experiments_fd, follow_symlinks=False)
            if require_readonly and entry.st_mode & (
                stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
            ):
                raise ValueError("frozen controller runner became writable")
            runner = _read_regular_fd(experiments_fd, name)
            rebound = os.stat(name, dir_fd=experiments_fd, follow_symlinks=False)
            if (
                entry.st_dev,
                entry.st_ino,
                entry.st_mode,
                entry.st_size,
                entry.st_mtime_ns,
            ) != (
                rebound.st_dev,
                rebound.st_ino,
                rebound.st_mode,
                rebound.st_size,
                rebound.st_mtime_ns,
            ):
                raise ValueError("controller runner changed while reading")
            files[relative] = {
                "sha256": _sha(runner),
                "size_bytes": len(runner),
            }
    finally:
        for descriptor in (experiments_fd, package_fd, src_fd, root_fd):
            if descriptor is not None:
                os.close(descriptor)
    if len(files) < 2:
        raise ValueError("controller source inventory is incomplete")
    return {"project_root": str(project_root), "files": files}


def _stage_controller_snapshot(
    active_root: Path,
    staging_root: Path,
    final_root: Path,
    captured: dict[str, object],
) -> dict[str, object]:
    """Copy the exact attested controller bytes into one read-only prepared tree."""
    staging_root.mkdir(mode=0o755)
    files = captured["files"]
    for relative, expected in sorted(files.items()):
        raw = _read_regular(active_root / relative)
        if _sha(raw) != expected["sha256"] or len(raw) != expected["size_bytes"]:
            raise ValueError("controller source changed while freezing snapshot")
        destination = staging_root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(raw)
        destination.chmod(0o444)
    frozen = _inventory_controller_source(
        staging_root, schema_version=MANIFEST_SCHEMA_VERSION
    )
    if frozen["files"] != files:
        raise ValueError("frozen controller snapshot differs from captured bytes")
    for directory in sorted(
        (path for path in staging_root.rglob("*") if path.is_dir()),
        key=lambda path: len(path.parts),
        reverse=True,
    ):
        directory.chmod(0o555)
    staging_root.chmod(0o555)
    return {"project_root": str(final_root), "files": files}


def _hf_snapshot(root: Path) -> bool:
    return (root.name == MODEL_REVISION and root.parent.name == "snapshots"
            and root.parent.parent.name == _HF_REPO)


def _model_identity(entry: os.stat_result) -> tuple[int, ...]:
    # In-call race checks only: these machine-local fields never enter the manifest.
    return (entry.st_dev, entry.st_ino, entry.st_mode, entry.st_nlink,
            entry.st_size, entry.st_mtime_ns, entry.st_ctime_ns)


def _model_file_row(
    parent_fd: int, name: str, link: str | None, expected: os.stat_result,
) -> dict[str, object]:
    if not stat.S_ISREG(expected.st_mode):
        raise ValueError("model inventory requires a regular file")
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                             dir_fd=parent_fd)
    except OSError as exc:
        raise OSError("model inventory entry must be a no-follow regular file") from exc
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("model inventory requires a regular file")
        if before.st_mode & 0o022 or before.st_nlink != 1:
            raise ValueError("model inventory file permissions or link count are unsafe")
        if _model_identity(expected) != _model_identity(before):
            raise ValueError("model inventory file changed before open")
        digest = hashlib.sha256()
        size = 0
        while chunk := os.read(descriptor, 1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
        after = os.fstat(descriptor)
        bound = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        if (size != before.st_size or _model_identity(before) != _model_identity(after)
                or _model_identity(before) != _model_identity(bound)):
            raise ValueError("model inventory file changed while reading")
        return {"kind": "regular" if link is None else "hf_blob_link",
                "sha256": digest.hexdigest(), "size_bytes": size, "link_target": link}
    finally:
        os.close(descriptor)


def inventory_model_snapshot(model_snapshot: Path) -> dict[str, dict[str, object]]:
    """Hash stable no-follow model inputs; only the pinned flat HF layout may link.

    This is an attestation, not a filesystem transaction or a lock against a
    malicious same-UID writer after the last check. Callers must re-attest at
    their use/publication boundary. No cache permissions are changed.
    """
    root = Path(model_snapshot).absolute()
    if ".." in root.parts:
        raise ValueError("model inventory path traversal is forbidden")
    if root.name != MODEL_REVISION:
        raise ValueError("pinned model snapshot revision is required")
    descriptors: list[int] = []
    bindings = []
    members: dict[int, dict[str, os.stat_result]] = {}
    links: list[tuple[int, str, str]] = []
    try:
        def open_directory(parent_fd: int, name: str, tracked: bool) -> int:
            before = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                         dir_fd=parent_fd)
            descriptors.append(fd)
            opened = os.fstat(fd)
            if _model_identity(before) != _model_identity(opened):
                raise ValueError("model inventory directory changed before open")
            if tracked:
                if opened.st_mode & 0o022:
                    raise ValueError("model inventory directory permissions are unsafe")
                names = os.listdir(fd)
                members[fd] = {name: os.stat(name, dir_fd=fd, follow_symlinks=False)
                               for name in names}
            bindings.append((parent_fd, name, fd, opened, tracked))
            return fd

        anchor_fd = os.open(root.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        descriptors.append(anchor_fd)
        root_fd = anchor_fd
        repo_fd = None
        tracked_root = root.parent.parent if _hf_snapshot(root) else root
        current = Path(root.anchor)
        for part in root.parts[1:]:
            current /= part
            root_fd = open_directory(root_fd, part,
                                     current == tracked_root or tracked_root in current.parents)
            if current == tracked_root:
                repo_fd = root_fd
        blobs_fd = (open_directory(repo_fd, "blobs", True) if _hf_snapshot(root) else None)

        def walk(directory_fd: int, prefix: Path = Path()) -> dict[str, dict[str, object]]:
            rows = {}
            for name, entry in sorted(members[directory_fd].items()):
                relative = prefix / name
                if stat.S_ISDIR(entry.st_mode) and blobs_fd is None:
                    child = open_directory(directory_fd, name, True)
                    rows.update(walk(child, relative))
                elif stat.S_ISREG(entry.st_mode):
                    rows[relative.as_posix()] = _model_file_row(directory_fd, name, None, entry)
                elif stat.S_ISLNK(entry.st_mode) and blobs_fd is not None:
                    link = os.readlink(name, dir_fd=directory_fd)
                    match = _HF_LINK.fullmatch(link)
                    if match is None:
                        raise ValueError("model inventory link is not a canonical HF blob link")
                    if match[1] not in members[blobs_fd]:
                        raise ValueError("model inventory blob link is dangling")
                    links.append((directory_fd, name, link))
                    rows[name] = _model_file_row(blobs_fd, match[1], link,
                                                 members[blobs_fd][match[1]])
                else:
                    raise ValueError("model inventory contains a symlink or special entry")
            return rows

        result = walk(root_fd)
        if not result:
            raise ValueError("model inventory is empty")
        for fd, name, text in links:
            if os.readlink(name, dir_fd=fd) != text:
                raise ValueError("model inventory link text changed")
        for fd, entries in members.items():
            if set(os.listdir(fd)) != set(entries):
                raise ValueError("model inventory directory members changed")
            for name, before in entries.items():
                after = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if _model_identity(before) != _model_identity(after):
                    raise ValueError("model inventory entry changed")
        for parent_fd, name, fd, before, tracked in reversed(bindings):
            bound = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
            held = os.fstat(fd)
            # Unrelated activity above the cache is not model membership drift.
            width = 7 if tracked else 3
            if (_model_identity(before)[:width] != _model_identity(bound)[:width]
                    or _model_identity(before)[:width] != _model_identity(held)[:width]):
                raise ValueError("model inventory directory binding changed")
        return result
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def _file_identity(path: Path) -> dict[str, object]:
    path = Path(os.path.abspath(path))
    raw = _read_regular(path)
    return {"path": str(path), "sha256": _sha(raw), "size_bytes": len(raw)}


def _python_identity(launch: Path) -> dict[str, object]:
    """Bind launch environment separately from the resolved interpreter binary.

    Python virtualenv executables commonly are symlinks. Resolve only to hash
    the binary; retaining the lexical launch path preserves pyvenv.cfg discovery.
    Recapture checks the target and config again before every private dispatch.
    """
    launch = Path(os.path.abspath(launch))
    fd = _open_directory(launch.parent)
    os.close(fd)
    config = launch.parent.parent / "pyvenv.cfg"
    return {
        "python_executable": _file_identity(launch.resolve(strict=True)),
        "python_launch": {"path": str(launch),
                          "venv_config": _file_identity(config) if os.path.lexists(config) else None},
    }


def _runtime_identity_from_paths(
    python_executable: Path, distributions: dict[str, tuple[str, Path]]
) -> dict[str, object]:
    """Build a runtime identity from no-follow reads; tests use fixture installations."""
    captured: dict[str, object] = {}
    for name, (version, root) in sorted(distributions.items()):
        root = _strict_directory(Path(root).absolute())
        inventory = _inventory_directory(root)
        captured[name] = {
            "version": version,
            "files": [
                {
                    "path": str(root / relative),
                    "sha256": details["sha256"],
                    "size_bytes": details["size_bytes"],
                }
                for relative, details in inventory.items()
            ],
        }
    return {
        **_python_identity(python_executable),
        "distributions": captured,
    }


def _capture_runtime_identity() -> dict[str, object]:
    package_names = {
        "mlx": "mlx",
        "mlx_metal": "mlx-metal",
        "mlx_lm": "mlx-lm",
        "transformers": "transformers",
    }
    captured: dict[str, object] = {}
    try:
        for logical_name, package_name in package_names.items():
            installed = distribution(package_name)
            files = []
            for relative in sorted(installed.files or (), key=str):
                relative_text = str(relative).replace(os.sep, "/")
                if "__pycache__" in relative_text.split("/") or relative_text.endswith(".pyc"):
                    continue
                candidate = Path(installed.locate_file(relative)).absolute()
                identity = _file_identity(candidate)
                files.append(identity)
            if not files:
                raise ValueError("runtime distribution file inventory is empty")
            captured[logical_name] = {"version": installed.version, "files": files}
    except PackageNotFoundError as exc:
        raise ValueError("pinned runtime installation is unavailable") from exc
    return {
        **_python_identity(Path(sys.executable)),
        "distributions": captured,
    }


def _runtime_versions(runtime_identity: object) -> dict[str, str]:
    if type(runtime_identity) is not dict or set(runtime_identity) != {
        "python_executable",
        "python_launch",
        "distributions",
    }:
        raise ValueError("runtime identity schema is not exact")
    executable = runtime_identity["python_executable"]
    if type(executable) is not dict or set(executable) != {"path", "sha256", "size_bytes"}:
        raise ValueError("python runtime identity is invalid")
    launch = runtime_identity["python_launch"]
    if (type(launch) is not dict or set(launch) != {"path", "venv_config"}
            or not isinstance(launch["path"], str) or not Path(launch["path"]).is_absolute()
            or ".." in Path(launch["path"]).parts):
        raise ValueError("python launch identity is invalid")
    config = launch["venv_config"]
    if config is not None and (
        type(config) is not dict or set(config) != {"path", "sha256", "size_bytes"}
        or config["path"] != str(Path(launch["path"]).parent.parent / "pyvenv.cfg")
        or not isinstance(config["sha256"], str) or _DIGEST.fullmatch(config["sha256"]) is None
        or type(config["size_bytes"]) is not int or config["size_bytes"] < 0
    ):
        raise ValueError("python launch config is invalid")
    distributions = runtime_identity["distributions"]
    if type(distributions) is not dict or set(distributions) != set(RUNTIME_VERSIONS):
        raise ValueError("runtime distribution identity is invalid")
    versions: dict[str, str] = {}
    for name, entry in distributions.items():
        if type(entry) is not dict or set(entry) != {"version", "files"}:
            raise ValueError("runtime distribution identity is invalid")
        if not isinstance(entry["version"], str) or type(entry["files"]) is not list or not entry["files"]:
            raise ValueError("runtime distribution identity is incomplete")
        for file_identity in entry["files"]:
            if type(file_identity) is not dict or set(file_identity) != {
                "path",
                "sha256",
                "size_bytes",
            }:
                raise ValueError("runtime file identity is invalid")
            if (
                not isinstance(file_identity["path"], str)
                or not Path(file_identity["path"]).is_absolute()
                or not isinstance(file_identity["sha256"], str)
                or _DIGEST.fullmatch(file_identity["sha256"]) is None
                or type(file_identity["size_bytes"]) is not int
                or file_identity["size_bytes"] < 0
            ):
                raise ValueError("runtime file identity is invalid")
        versions[name] = entry["version"]
    if (
        not isinstance(executable["path"], str)
        or not Path(executable["path"]).is_absolute()
        or not isinstance(executable["sha256"], str)
        or _DIGEST.fullmatch(executable["sha256"]) is None
        or type(executable["size_bytes"]) is not int
        or executable["size_bytes"] < 0
    ):
        raise ValueError("python runtime identity is invalid")
    return versions


def _source_payload(source: SourcePreparation) -> dict[str, object]:
    return {
        "a_root": str(source.a_root),
        "b_root": str(source.b_root),
        "c_root": str(source.c_root),
        "a_tree_sha256": source.a_tree_sha256,
        "b_tree_sha256": source.b_tree_sha256,
        "c_tree_sha256": source.c_tree_sha256,
        "protected_files": [
            {"condition": item.condition, "relative_path": item.relative_path, "sha256": item.sha256, "size_bytes": item.size_bytes}
            for item in source.protected_files
        ],
    }


def _source_from_payload(payload: object) -> SourcePreparation:
    value = _exact_dict(payload, ("a_root", "b_root", "c_root", "a_tree_sha256", "b_tree_sha256", "c_tree_sha256", "protected_files"), "source preparation")
    protected = value["protected_files"]
    if type(protected) is not list:
        raise ValueError("protected source inventory must be a list")
    entries: list[ProtectedSourceFile] = []
    for item in protected:
        row = _exact_dict(item, ("condition", "relative_path", "sha256", "size_bytes"), "protected source file")
        if row["condition"] not in {"A", "B", "C"} or not isinstance(row["relative_path"], str) or not row["relative_path"]:
            raise ValueError("protected source file identity is invalid")
        if Path(row["relative_path"]).is_absolute() or ".." in Path(row["relative_path"]).parts:
            raise ValueError("protected source path is unsafe")
        if not isinstance(row["sha256"], str) or _DIGEST.fullmatch(row["sha256"]) is None:
            raise ValueError("protected source digest is invalid")
        if type(row["size_bytes"]) is not int or row["size_bytes"] < 0:
            raise ValueError("protected source size is invalid")
        entries.append(ProtectedSourceFile(**row))
    if not entries or len(entries) != len(set(entries)):
        raise ValueError("protected source inventory is empty or duplicated")
    digests = (value["a_tree_sha256"], value["b_tree_sha256"], value["c_tree_sha256"])
    if any(not isinstance(item, str) or _DIGEST.fullmatch(item) is None for item in digests):
        raise ValueError("source tree digest is invalid")
    return SourcePreparation(
        Path(value["a_root"]), Path(value["b_root"]), Path(value["c_root"]),
        value["a_tree_sha256"], value["b_tree_sha256"], value["c_tree_sha256"], tuple(entries),
    )


def _plan_from_payload(payload: object) -> OverheadStudyPlan:
    value = _exact_dict(payload, ("schema_version", "study_id", "seed", "run_count", "attempt_count", "runs"), "workload")
    if value["schema_version"] != _WORKLOAD_SCHEMA_VERSION or value["run_count"] != 18 or value["attempt_count"] != 288:
        raise ValueError("workload version or counts are incompatible")
    if type(value["seed"]) is not int or type(value["runs"]) is not list:
        raise ValueError("workload seed or runs are invalid")
    runs: list[ConditionRunPlan] = []
    attempt_fields = (
        "request_id", "pair_key", "phase", "dispatch_mode", "burst_group", "sequence_index", "cell_id",
        "family", "prompt", "prompt_sha256", "expected_input_tokens", "output_tokens_max",
        "generation_mode", "temperature", "deadline_ms",
    )
    for run_item in value["runs"]:
        run = _exact_dict(run_item, ("run_id", "block_index", "order_position", "condition", "attempts"), "condition run")
        if type(run["attempts"]) is not list:
            raise ValueError("condition attempts must be a list")
        attempts: list[OverheadAttempt] = []
        for attempt_item in run["attempts"]:
            item = _exact_dict(attempt_item, attempt_fields, "overhead attempt")
            spec = RequestSpec(
                request_id=item["request_id"], prompt=item["prompt"], expected_input_tokens=item["expected_input_tokens"],
                output_tokens_max=item["output_tokens_max"], generation_mode=GenerationMode(item["generation_mode"]),
                temperature=item["temperature"], deadline_ms=item["deadline_ms"],
            )
            attempts.append(OverheadAttempt(
                pair_key=item["pair_key"], spec=spec, phase=item["phase"], dispatch_mode=item["dispatch_mode"],
                burst_group=item["burst_group"], sequence_index=item["sequence_index"], cell_id=item["cell_id"],
                family=item["family"], prompt_sha256=item["prompt_sha256"],
            ))
        runs.append(ConditionRunPlan(
            run_id=run["run_id"], block_index=run["block_index"], order_position=run["order_position"],
            condition=OverheadCondition(run["condition"]), attempts=tuple(attempts),
        ))
    plan = OverheadStudyPlan(study_id=value["study_id"], seed=value["seed"], runs=tuple(runs))
    if workload_payload(plan) != value:
        raise ValueError("workload payload is not canonical")
    return plan


def _paths(output: Path, workload_sha256: str) -> dict[str, str]:
    return {
        "prepared_root": str(output),
        "source_root": str(output / "sources"),
        "workload_manifest": str(output / "workload.json"),
        "workload_sha256": workload_sha256,
        **{key: str(output / relative) for key, relative in _OUTPUT_ROOTS.items()},
    }


def _preparation_payload(preparation: OverheadPreparation) -> dict[str, object]:
    payload = {
        "schema_version": preparation.schema_version,
        "study_id": preparation.study_id,
        "seed": preparation.seed,
        "plan": workload_payload(preparation.plan),
        "source_preparation": _source_payload(preparation.source_preparation),
        "model_snapshot": str(preparation.model_snapshot),
        "model_inventory": preparation.model_inventory,
        "analysis_contract": preparation.analysis_contract,
        "deadlines": preparation.deadlines,
        "environment_contract": preparation.environment_contract,
        "paths": preparation.paths,
        "approved_phase": preparation.approved_phase,
        "live_authorized": preparation.live_authorized,
        "authorized_at_utc": None,
    }
    if preparation.schema_version == LEGACY_MANIFEST_SCHEMA_VERSION:
        if preparation.controller_source is not None:
            raise ValueError("legacy manifest must not contain controller source")
        return payload
    if preparation.schema_version in {V2_MANIFEST_SCHEMA_VERSION, MANIFEST_SCHEMA_VERSION}:
        payload["controller_source"] = preparation.controller_source
        return payload
    raise ValueError("manifest schema version is incompatible")


def _validate_model_inventory(inventory: object, root: Path) -> None:
    if type(inventory) is not dict or not inventory:
        raise ValueError("model inventory is required")
    for name, item in inventory.items():
        if (type(name) is not str or not name or "\x00" in name
                or any(part in {"", ".", ".."} for part in name.split("/"))
                or Path(name).is_absolute() or (_hf_snapshot(root) and "/" in name)):
            raise ValueError("model inventory path is unsafe")
        row = _exact_dict(item, ("kind", "sha256", "size_bytes", "link_target"),
                          "model inventory row")
        if (type(row["sha256"]) is not str or _DIGEST.fullmatch(row["sha256"]) is None
                or type(row["size_bytes"]) is not int or row["size_bytes"] < 0
                or type(row["kind"]) is not str):
            raise ValueError("model inventory row types or digest are invalid")
        if row["kind"] == "regular":
            valid = row["link_target"] is None
        elif row["kind"] == "hf_blob_link":
            valid = (_hf_snapshot(root) and type(row["link_target"]) is str
                     and _HF_LINK.fullmatch(row["link_target"]) is not None)
        else:
            valid = False
        if not valid:
            raise ValueError("model inventory kind and link target are incompatible")


def _validate_controller_source(
    controller_source: object, *, schema_version: str, expected_project_root: Path
) -> None:
    if schema_version not in _CONTROLLER_RUNNERS:
        raise ValueError("controller inventory schema is incompatible")
    include_bytecode = schema_version == MANIFEST_SCHEMA_VERSION
    value = _exact_dict(
        controller_source, ("project_root", "files"), "controller source"
    )
    project_root = value["project_root"]
    if (
        type(project_root) is not str
        or not project_root
        or not Path(project_root).is_absolute()
        or ".." in Path(project_root).parts
        or str(Path(project_root)) != project_root
        or Path(project_root) != expected_project_root
    ):
        raise ValueError("controller project root is unsafe or does not match")
    files = value["files"]
    runners = frozenset(_CONTROLLER_RUNNERS[schema_version])
    if type(files) is not dict or not files or not runners <= set(files):
        raise ValueError("controller source inventory is required")
    package_count = 0
    for name, item in files.items():
        if (
            type(name) is not str
            or not name
            or "\x00" in name
            or Path(name).is_absolute()
            or any(part in {"", ".", ".."} for part in name.split("/"))
        ):
            raise ValueError("controller source path is unsafe")
        if name in runners:
            pass
        elif name.startswith("src/paper1/") and (
            name.endswith(".py") or (include_bytecode and name.endswith(".pyc"))
        ):
            package_count += name.endswith(".py")
        else:
            raise ValueError("controller source path is outside the required inventory")
        row = _exact_dict(item, ("sha256", "size_bytes"), "controller source row")
        if (
            type(row["sha256"]) is not str
            or _DIGEST.fullmatch(row["sha256"]) is None
            or type(row["size_bytes"]) is not int
            or row["size_bytes"] < 0
        ):
            raise ValueError("controller source row is invalid")
    if package_count == 0:
        raise ValueError("controller package inventory is empty")


def _validate_static(preparation: OverheadPreparation) -> None:
    if preparation.schema_version == LEGACY_MANIFEST_SCHEMA_VERSION:
        if preparation.controller_source is not None:
            raise ValueError("legacy manifest must not contain controller source")
    elif preparation.schema_version in {V2_MANIFEST_SCHEMA_VERSION, MANIFEST_SCHEMA_VERSION}:
        _validate_controller_source(
            preparation.controller_source,
            schema_version=preparation.schema_version,
            expected_project_root=(
                Path(preparation.paths["prepared_root"]) / "controller"
                if preparation.schema_version == MANIFEST_SCHEMA_VERSION
                else _controller_project_root()
            ),
        )
    else:
        raise ValueError("manifest schema version is incompatible")
    if preparation.study_id != preparation.plan.study_id or preparation.seed != preparation.plan.seed:
        raise ValueError("manifest workload identity changed")
    if preparation.analysis_contract != _analysis_contract():
        raise ValueError("analysis contract version or value changed")
    if preparation.deadlines != _deadlines():
        raise ValueError("deadline contract changed")
    environment = preparation.environment_contract
    http = environment.get("http")
    controls = environment.get("private_client_controls")
    if (
        type(http) is not dict
        or type(http.get("port")) is not int
        or type(http.get("base_url")) is not str
        or type(controls) is not dict
        or type(controls.get("authorized_manifest_sha256_env")) is not str
        or type(controls.get("absolute_condition_deadline_env")) is not str
    ):
        raise ValueError("environment endpoint or private-client control types changed")
    runtime_identity = environment.get("runtime_identity")
    controller_root = (
        Path(preparation.controller_source["project_root"]) / "src"
        if preparation.schema_version == MANIFEST_SCHEMA_VERSION
        else None
    )
    if preparation.environment_contract != _environment_contract(
        runtime_identity,
        environment.get("child_environment"),
        controller_root=controller_root,
    ):
        raise ValueError("environment or runtime version contract changed")
    child_contract = environment.get("child_environment")
    if preparation.schema_version == V2_MANIFEST_SCHEMA_VERSION and (
        type(child_contract) is not dict
        or child_contract.get("schema_version") != LEGACY_CHILD_ENVIRONMENT_SCHEMA
    ):
        raise ValueError("v2 manifest requires its original child environment schema")
    if preparation.schema_version == MANIFEST_SCHEMA_VERSION and (
        type(child_contract) is not dict
        or child_contract.get("schema_version") != CHILD_ENVIRONMENT_SCHEMA
    ):
        raise ValueError("v3 manifest requires a closed child environment")
    if preparation.model_snapshot.name != MODEL_REVISION:
        raise ValueError("model snapshot revision changed")
    _validate_model_inventory(preparation.model_inventory, preparation.model_snapshot)
    if preparation.approved_phase != "PREPARED_NOT_AUTHORIZED" or preparation.live_authorized is not False or preparation.authorized_at_utc is not None:
        raise ValueError("prepared manifest is not in the offline unauthorized phase")


def prepare_overhead_inputs(
    *,
    plan: OverheadStudyPlan,
    source_package: Path,
    model_snapshot: Path,
    output_dir: Path,
    patch_path: Path,
    runtime_path: Path,
    expected_model_inventory: dict[str, dict[str, object]] | None = None,
) -> Path:
    """Publish a canonical prepared-only manifest without importing live runtimes."""
    output = Path(output_dir)
    if ".." in output.parts:
        raise ValueError("output path traversal is forbidden")
    if os.path.lexists(output):
        raise FileExistsError(output)
    if not isinstance(plan, OverheadStudyPlan):
        raise TypeError("plan must be an OverheadStudyPlan")
    model = _strict_directory(Path(model_snapshot).absolute())
    source = _strict_directory(Path(source_package).absolute())
    active_controller_root = _controller_project_root()
    active_controller_source = _inventory_controller_source(
        active_controller_root, schema_version=MANIFEST_SCHEMA_VERSION
    )
    if model.name != MODEL_REVISION:
        raise ValueError("pinned model snapshot revision is required")
    model_inventory = inventory_model_snapshot(model)
    if expected_model_inventory is not None:
        _validate_model_inventory(expected_model_inventory, model)
        if model_inventory != expected_model_inventory:
            raise ValueError("model snapshot inventory changed before preparation")
    output = output.absolute()
    parent = _strict_directory(output.parent)
    parent_fd = _open_directory(parent)
    staging: Path | None = None
    published = False
    try:
        if any(
            root == output or root in output.parents or output in root.parents
            for root in (source, model)
        ):
            raise ValueError("prepared output must not overlap source or model inputs")
        runtime_identity = _capture_runtime_identity()
        workload = workload_payload(plan)
        workload_bytes = _canonical(workload)
        workload_sha256 = _sha(workload_bytes)
        staging = Path(tempfile.mkdtemp(prefix=f".{output.name}.staging-", dir=parent))
        staging_identity = staging.stat()
        _require_same_directory(parent, parent_fd, "after staging creation")
        controller_source = _stage_controller_snapshot(
            active_controller_root,
            staging / "controller",
            output / "controller",
            active_controller_source,
        )
        child_environment = capture_child_environment(
            runtime_identity,
            closed=True,
            controller_root=output / "controller/src",
            controller_access_root=staging / "controller/src",
        )
        _environment_contract(
            runtime_identity,
            child_environment,
            controller_root=output / "controller/src",
        )
        staged_sources = prepare_overhead_sources(
            source_package=source,
            destination=staging / "sources",
            patch_path=Path(patch_path),
            runtime_path=Path(runtime_path),
        )
        final_sources = SourcePreparation(
            output / "sources/A", output / "sources/B", output / "sources/C",
            staged_sources.a_tree_sha256, staged_sources.b_tree_sha256, staged_sources.c_tree_sha256,
            staged_sources.protected_files,
        )
        (staging / "workload.json").write_bytes(workload_bytes)
        preparation = OverheadPreparation(
            schema_version=MANIFEST_SCHEMA_VERSION,
            study_id=plan.study_id,
            seed=plan.seed,
            plan=plan,
            source_preparation=final_sources,
            model_snapshot=model,
            model_inventory=model_inventory,
            analysis_contract=_analysis_contract(),
            deadlines=_deadlines(),
            environment_contract=_environment_contract(
                runtime_identity,
                child_environment,
                controller_root=output / "controller/src",
            ),
            paths=_paths(output, workload_sha256),
            approved_phase="PREPARED_NOT_AUTHORIZED",
            live_authorized=False,
            authorized_at_utc=None,
            controller_source=controller_source,
        )
        (staging / "manifest.json").write_bytes(_canonical(_preparation_payload(preparation)))
        for path in (staging / "workload.json", staging / "manifest.json"):
            path.chmod(0o444)
        (staging / "live").mkdir(mode=0o700)
        for relative in _OUTPUT_ROOTS.values():
            output_root = staging / relative
            output_root.mkdir(mode=0o700)
            output_root.chmod(0o700)
        (staging / "live").chmod(0o555)
        staging.chmod(0o555)
        _require_same_directory(parent, parent_fd, "before publication")
        if inventory_model_snapshot(model) != model_inventory:
            raise ValueError("model snapshot inventory changed before publication")
        if _inventory_controller_source(
            staging / "controller", schema_version=MANIFEST_SCHEMA_VERSION
        )["files"] != controller_source["files"]:
            raise ValueError("frozen controller inventory changed before publication")
        if capture_child_environment(
            runtime_identity,
            closed=True,
            controller_root=output / "controller/src",
            controller_access_root=staging / "controller/src",
        ) != child_environment:
            raise ValueError("closed execution environment changed before publication")
        _rename_no_replace(staging, output)
        published = True
        _require_same_directory(parent, parent_fd, "after publication")
        published_stat = os.stat(output.name, dir_fd=parent_fd, follow_symlinks=False)
        if (published_stat.st_dev, published_stat.st_ino) != (
            staging_identity.st_dev,
            staging_identity.st_ino,
        ):
            raise OSError("published manifest identity changed after publication")
        return output / "manifest.json"
    finally:
        if not published and staging is not None and staging.exists() and not staging.is_symlink():
            for path in staging.rglob("*"):
                try:
                    path.chmod(0o700 if path.is_dir() else 0o600)
                except OSError:
                    pass
            staging.chmod(0o700)
            shutil.rmtree(staging)
        os.close(parent_fd)


def _from_payload(payload: object) -> OverheadPreparation:
    if type(payload) is not dict:
        raise ValueError("overhead preparation manifest schema is not exact")
    schema_version = payload.get("schema_version")
    if schema_version == LEGACY_MANIFEST_SCHEMA_VERSION:
        value = _exact_dict(
            payload, _LEGACY_MANIFEST_FIELDS, "overhead preparation manifest"
        )
        controller_source = None
    elif schema_version in {V2_MANIFEST_SCHEMA_VERSION, MANIFEST_SCHEMA_VERSION}:
        value = _exact_dict(payload, _MANIFEST_FIELDS, "overhead preparation manifest")
        controller_source = value["controller_source"]
    else:
        raise ValueError("manifest schema version is incompatible")
    if type(value["model_inventory"]) is not dict or not value["model_inventory"]:
        raise ValueError("model inventory is required")
    if type(value["analysis_contract"]) is not dict or type(value["deadlines"]) is not dict or type(value["environment_contract"]) is not dict or type(value["paths"]) is not dict:
        raise ValueError("manifest contracts must be objects")
    if value["authorized_at_utc"] is not None:
        raise ValueError("prepared-only authorization timestamp must be null")
    preparation = OverheadPreparation(
        schema_version=value["schema_version"],
        study_id=value["study_id"],
        seed=value["seed"],
        plan=_plan_from_payload(value["plan"]),
        source_preparation=_source_from_payload(value["source_preparation"]),
        model_snapshot=Path(value["model_snapshot"]),
        model_inventory=value["model_inventory"],
        analysis_contract=value["analysis_contract"],
        deadlines=value["deadlines"],
        environment_contract=value["environment_contract"],
        paths=value["paths"],
        approved_phase=value["approved_phase"],
        live_authorized=value["live_authorized"],
        authorized_at_utc=None,
        controller_source=controller_source,
    )
    _validate_static(preparation)
    return preparation


def load_overhead_manifest(
    path: Path, *, require_live: bool = False, now: datetime | None = None
) -> OverheadPreparation:
    """Load exact prepared-only inputs; live requests always fail closed."""
    del now
    manifest = _strict_file(Path(path).absolute())
    payload = strict_json_loads(manifest.read_bytes())
    preparation = _from_payload(payload)
    expected_root = manifest.parent
    if preparation.paths != _paths(expected_root, preparation.paths.get("workload_sha256", "")):
        raise ValueError("prepared artifact paths changed or escaped their root")
    if preparation.source_preparation.a_root != expected_root / "sources/A" or preparation.source_preparation.b_root != expected_root / "sources/B" or preparation.source_preparation.c_root != expected_root / "sources/C":
        raise ValueError("prepared source paths changed or escaped their root")
    attest_overhead_inputs(preparation)
    if require_live:
        raise ValueError("manifest is not live authorized")
    return preparation


def _attest_output_roots(prepared_root: Path, schema_version: str) -> None:
    """Validate fixed directory boundaries, never their future evidence contents."""
    writable = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
    for ancestor, expected in (
        (
            prepared_root,
            {"manifest.json", "workload.json", "sources", "live", "reports"}
            | ({"controller"} if schema_version == MANIFEST_SCHEMA_VERSION else set()),
        ),
        (prepared_root / "live", {"staging", "condition-bundles", "lifecycle"}),
    ):
        descriptor = _open_directory(ancestor)
        try:
            if os.fstat(descriptor).st_mode & writable:
                raise ValueError("prepared root or live ancestor became writable")
            if set(os.listdir(descriptor)) != expected:
                raise ValueError("prepared output root directory entries are missing or undeclared")
        finally:
            os.close(descriptor)
    for relative in _OUTPUT_ROOTS.values():
        descriptor = _open_directory(prepared_root / relative)
        try:
            mode = stat.S_IMODE(os.fstat(descriptor).st_mode)
            if mode & 0o700 != 0o700 or mode & 0o7022:
                raise ValueError("output root permissions must allow owner-only write")
        finally:
            os.close(descriptor)


def attest_overhead_inputs(preparation: OverheadPreparation) -> None:
    """Rehash the exact source, model, workload, and manifest bytes."""
    if not isinstance(preparation, OverheadPreparation):
        raise TypeError("preparation must be OverheadPreparation")
    _validate_static(preparation)
    prepared_root = _strict_directory(Path(preparation.paths["prepared_root"]))
    if preparation.paths != _paths(prepared_root, preparation.paths.get("workload_sha256", "")):
        raise ValueError("prepared artifact paths changed or escaped their root")
    _attest_output_roots(prepared_root, preparation.schema_version)
    writable = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
    if prepared_root.stat().st_mode & writable:
        raise ValueError("prepared root became writable")
    manifest = _strict_file(prepared_root / "manifest.json")
    attest_overhead_sources(preparation.source_preparation)
    model = _strict_directory(preparation.model_snapshot)
    if inventory_model_snapshot(model) != preparation.model_inventory:
        raise ValueError("model snapshot inventory changed")
    if preparation.controller_source is not None:
        project_root = Path(preparation.controller_source["project_root"])
        if _inventory_controller_source(
            project_root,
            schema_version=preparation.schema_version,
            require_readonly=(
                preparation.schema_version == MANIFEST_SCHEMA_VERSION
            ),
        ) != preparation.controller_source:
            raise ValueError("controller source inventory changed")
    if _capture_runtime_identity() != preparation.environment_contract["runtime_identity"]:
        raise ValueError("runtime identity or digest changed")
    child_environment = preparation.environment_contract.get("child_environment")
    controller_root = (
        Path(preparation.controller_source["project_root"]) / "src"
        if preparation.schema_version == MANIFEST_SCHEMA_VERSION
        else None
    )
    if child_environment is not None and capture_child_environment(
        preparation.environment_contract["runtime_identity"],
        closed=child_environment.get("schema_version") == CHILD_ENVIRONMENT_SCHEMA,
        controller_root=controller_root,
        harness_root=child_environment.get("harness_root"),
    ) != child_environment:
        raise ValueError("child environment or dependency digest changed")
    workload_path = _strict_file(Path(preparation.paths["workload_manifest"]))
    workload_bytes = workload_path.read_bytes()
    if _sha(workload_bytes) != preparation.paths["workload_sha256"]:
        raise ValueError("workload digest changed")
    if workload_bytes != _canonical(workload_payload(preparation.plan)):
        raise ValueError("workload manifest bytes changed")
    if workload_path.stat().st_mode & writable:
        raise ValueError("prepared workload became writable")
    if manifest.stat().st_mode & writable:
        raise ValueError("prepared manifest became writable")
    if manifest.read_bytes() != _canonical(_preparation_payload(preparation)):
        raise ValueError("preparation manifest bytes changed")
