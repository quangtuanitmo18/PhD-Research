"""Same-parent, no-replace publication of strict overhead condition evidence."""

from __future__ import annotations

import ctypes
import errno
import os
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from paper1.engine_event_source import _open_directory
from paper1.engine_overhead_collection import (
    ConditionCollection,
    _bind_collection,
    _check_directory,
    _decode_collection,
    _identity,
    _read_file,
    _read_tree,
    _sha,
    _write_file,
)
from paper1.engine_overhead_evidence import (
    ConditionBundleManifest,
    ConditionExecution,
    FileDigest,
    canonical_protected_source_hashes,
)
from paper1.engine_overhead_prepare import (
    OverheadPreparation,
    _canonical,
    _preparation_payload,
    attest_overhead_inputs,
)
from paper1.engine_overhead_workload import OverheadCondition
from paper1.json_evidence import strict_json_loads
from paper1.records import RequestStatus

_CLIENT_FILES = {"collection.json", "requests.jsonl"}
_ENGINE_FILES = {"events.jsonl", "joins.json", "recorder-health.json"}
_BUNDLE_FILES = _CLIENT_FILES | {"condition-execution.json", "manifest.json"}


@dataclass(frozen=True, slots=True)
class PublishedConditionBundle:
    path: Path
    condition_bundle_manifest_sha256: str


def _rename_at_no_replace(fd: int, source: str, target: str) -> None:
    """Anchor both sides to the same open parent, including across path races."""
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        rename, flag = libc.renameatx_np, 4
    elif sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        rename, flag = libc.renameat2, 1
    else:
        raise OSError(errno.ENOTSUP, "no-replace directory rename unavailable")
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(fd, os.fsencode(source), fd, os.fsencode(target), flag):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), target)


def _bind_execution(execution: ConditionExecution, collection: ConditionCollection) -> None:
    rows = collection.rows
    if any((row.study_id, row.run_id, row.block_index, row.order_position, row.condition) !=
           (execution.study_id, execution.run_id, execution.block_index,
            execution.order_position, execution.condition) for row in rows):
        raise ValueError("execution and collection identity mismatch")
    planned = set(execution.planned_pair_keys)
    if set(execution.attempted_pair_keys) != planned - set(collection.undispatched_pair_keys):
        raise ValueError("attempted accounting mismatch")
    if (set(execution.terminal_pair_keys) != set(collection.completed_order)
            or set(execution.failed_pair_keys) != {r.pair_key for r in rows if r.status is not RequestStatus.COMPLETED}
            or execution.undispatched_pair_keys != collection.undispatched_pair_keys
            or not set(collection.stop_reasons) <= set(execution.stop_reasons)):
        raise ValueError("execution terminal/stop accounting mismatch")
    start, finish = map(datetime.fromisoformat,
                        (collection.started_at_utc, collection.finished_at_utc))
    if execution.started_at_utc > start or execution.finished_at_utc < finish:
        raise ValueError("collection is outside execution lifetime")


def _read_bundle(path: Path) -> tuple[ConditionBundleManifest, bytes, dict[str, bytes]]:
    fd = _open_directory(path)
    try:
        raw = _read_file(fd, "manifest.json")
        manifest = ConditionBundleManifest.from_payload(strict_json_loads(raw))
        if raw != manifest.to_json_bytes():
            raise ValueError("bundle manifest is not canonical")
        expected = _BUNDLE_FILES | ({"engine"} if manifest.condition is OverheadCondition.C else set())
        if set(os.listdir(fd)) != expected:
            raise ValueError("bundle inventory is not exact")
        files = {name: _read_file(fd, name) for name in sorted(_BUNDLE_FILES - {"manifest.json"})}
        if manifest.condition is OverheadCondition.C:
            files.update({f"engine/{name}": data for name, data in
                          _read_tree(path / "engine", _ENGINE_FILES).items()})
        digests = tuple(FileDigest(name, _sha(raw), len(raw)) for name, raw in sorted(files.items()))
        if manifest.files != digests:
            raise ValueError("bundle checksum digest mismatch")
        execution = ConditionExecution.from_payload(strict_json_loads(files["condition-execution.json"]))
        if files["condition-execution.json"] != execution.to_json_bytes():
            raise ValueError("execution is not canonical")
        if (manifest.study_id, manifest.run_id, manifest.block_index, manifest.order_position,
            manifest.condition) != (execution.study_id, execution.run_id, execution.block_index,
                                    execution.order_position, execution.condition):
            raise ValueError("bundle identity mismatch")
        _bind_execution(execution, _decode_collection(files))
        _check_directory(path, fd)
        if set(os.listdir(fd)) != expected:
            raise ValueError("bundle inventory changed")
        return manifest, raw, files
    finally:
        os.close(fd)


def attest_condition_bundle(path: Path, *, expected_manifest_sha256: str | None = None) -> PublishedConditionBundle:
    """Recheck exact inventory/schemas/checksums; optionally bind an external digest."""
    _, raw, _ = _read_bundle(path)
    digest = _sha(raw)
    if expected_manifest_sha256 is not None and digest != expected_manifest_sha256:
        raise ValueError("bundle manifest digest mismatch")
    return PublishedConditionBundle(Path(path), digest)


def publish_condition_bundle(
    *, preparation: OverheadPreparation, collection: ConditionCollection,
    execution: ConditionExecution, client_staging: Path, engine_staging: Path | None,
    condition_bundle_dir: Path,
) -> PublishedConditionBundle:
    """Publish only checked staging bound to the exact prepared plan and execution.

    C engine semantics belong to the separate Task 6 validator. This boundary
    preserves its exact stable bytes and enforces the execution's flush claim.
    Failed publication leaves visibly separate staging for owned-parent recovery.
    """
    if not isinstance(preparation, OverheadPreparation) or not isinstance(collection, ConditionCollection) or not isinstance(execution, ConditionExecution):
        raise TypeError("publication requires exact preparation, collection, and execution types")
    attest_overhead_inputs(preparation)
    matches = [run for run in preparation.plan.runs if run.run_id == execution.run_id]
    if len(matches) != 1:
        raise ValueError("execution run is not bound to preparation")
    plan = matches[0]
    if (execution.study_id, execution.block_index, execution.order_position, execution.condition) != (
            preparation.study_id, plan.block_index, plan.order_position, plan.condition):
        raise ValueError("execution identity differs from preparation")
    _bind_collection(collection, plan)
    _bind_execution(execution, collection)
    if execution.planned_pair_keys != tuple(a.pair_key for a in plan.attempts):
        raise ValueError("execution plan order mismatch")
    condition = plan.condition.value
    source = preparation.source_preparation
    source_root = getattr(source, f"{condition.lower()}_root")
    protected = canonical_protected_source_hashes(
        FileDigest(f.relative_path, f.sha256, f.size_bytes)
        for f in source.protected_files if f.condition == condition
    )
    if execution.source_root != str(source_root) or execution.protected_source_hashes != protected:
        raise ValueError("execution source differs from preparation")
    hashes = {str(source_root / f.relative_path): f.sha256 for f in protected}
    if any(hashes.get(module.resolved_path) != module.sha256 for module in execution.resolved_module_paths):
        raise ValueError("resolved module digest mismatch")
    stage = Path(preparation.paths["staging_root"]) / plan.run_id
    output = Path(condition_bundle_dir)
    if client_staging != stage / "client" or output != Path(preparation.paths["condition_bundle_root"]) / plan.run_id:
        raise ValueError("publication path is not manifest-bound")
    if os.path.lexists(output):
        raise FileExistsError(output)
    if plan.condition is OverheadCondition.C:
        if engine_staging != stage / "engine" or not execution.engine_staging_present or execution.engine_flush_complete is not True:
            raise ValueError("C requires its bound flushed engine staging")
    elif engine_staging is not None or os.path.lexists(stage / "engine"):
        raise ValueError("A/B cannot have engine staging or placeholders")
    if condition != "A":
        environment = {item.name: item.value for item in execution.instrumentation_environment}
        if environment["PAPER1_MEI_STAGING_DIR"] != str(stage / "engine"):
            raise ValueError("engine environment path mismatch")
    files = _read_tree(client_staging, _CLIENT_FILES)
    if _decode_collection(files, plan) != collection:
        raise ValueError("client staging differs from supplied collection")
    files["condition-execution.json"] = execution.to_json_bytes()
    if engine_staging is not None:
        files.update({f"engine/{name}": raw for name, raw in _read_tree(engine_staging, _ENGINE_FILES).items()})
    manifest = ConditionBundleManifest(
        schema_version=ConditionBundleManifest.schema, study_id=preparation.study_id,
        run_id=plan.run_id, block_index=plan.block_index, order_position=plan.order_position,
        condition=plan.condition, preparation_manifest_sha256=_sha(_canonical(_preparation_payload(preparation))),
        workload_sha256=preparation.paths["workload_sha256"],
        source_tree_sha256=getattr(source, f"{condition.lower()}_tree_sha256"),
        request_schema_version="paper1.mei_overhead.request.v1",
        execution_schema_version=ConditionExecution.schema,
        files=tuple(FileDigest(name, _sha(raw), len(raw)) for name, raw in sorted(files.items())),
        published_at_utc=datetime.now(UTC),
    )
    files["manifest.json"] = manifest.to_json_bytes()
    parent = output.parent
    parent_fd = _open_directory(parent)
    stage_name = f".{output.name}.staging-{uuid.uuid4().hex}"
    fd = None
    try:
        os.mkdir(stage_name, 0o700, dir_fd=parent_fd)
        fd = os.open(stage_name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
        original_identity = _identity(os.fstat(fd))
        for name, raw in sorted(files.items()):
            target_fd = fd
            if name.startswith("engine/"):
                if "engine" not in os.listdir(fd):
                    os.mkdir("engine", 0o700, dir_fd=fd)
                target_fd = os.open("engine", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            try:
                _write_file(target_fd, name.split("/")[-1], raw, readonly=True)
            finally:
                if target_fd != fd:
                    os.close(target_fd)
        if "engine" in os.listdir(fd):
            engine_fd = os.open("engine", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            try:
                os.fchmod(engine_fd, 0o555)
                os.fsync(engine_fd)
            finally:
                os.close(engine_fd)
        os.fchmod(fd, 0o555)
        os.fsync(fd)
        _check_directory(parent, parent_fd)
        _check_directory(parent / stage_name, fd)
        if _read_bundle(parent / stage_name)[1] != files["manifest.json"]:
            raise ValueError("staged manifest changed")
        _rename_at_no_replace(parent_fd, stage_name, output.name)
        os.fsync(parent_fd)
        _check_directory(parent, parent_fd)
        if _identity(os.stat(output.name, dir_fd=parent_fd, follow_symlinks=False)) != original_identity:
            raise ValueError("published directory identity changed")
        return attest_condition_bundle(output, expected_manifest_sha256=_sha(files["manifest.json"]))
    finally:
        if fd is not None:
            os.close(fd)
        os.close(parent_fd)
