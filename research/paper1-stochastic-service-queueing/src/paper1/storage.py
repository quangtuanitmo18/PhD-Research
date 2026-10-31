"""Atomic, schema-validated Parquet bundles for immutable experiment runs."""

import ctypes
import errno
import os
import shutil
import stat
import sys
import tempfile
from collections.abc import Mapping, Sequence
from datetime import datetime
from enum import Enum
from pathlib import Path, PurePosixPath
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from paper1.arrow_schemas import iteration_schema, request_schema, run_schema
from paper1.artifacts import finalize_run_bundle
from paper1.records import IterationRecord, RequestRecord, RunRecord

_ITERATION_REQUEST_ID_FIELDS = (
    "running_request_ids",
    "waiting_request_ids",
    "admitted_request_ids",
    "preempted_request_ids",
    "completed_request_ids",
)
_FINALIZATION_FILENAMES = frozenset({"manifest.json", "SHA256SUMS"})
_RESERVED_ARTIFACT_ROOT_NAMES = frozenset(
    {"manifest.json", "SHA256SUMS", "run.parquet", "requests.parquet", "iterations.parquet"}
)
_CHECKSUM_LINE_SEPARATORS = frozenset("\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029")


def write_run_bundle(
    run_dir: Path,
    run: RunRecord,
    requests: Sequence[RequestRecord],
    iterations: Sequence[IterationRecord],
    *,
    artifacts: Mapping[str, bytes] | None = None,
) -> None:
    """Write a finalized run bundle without replacing an existing target directory."""
    run_dir = Path(run_dir)
    _reject_existing_target(run_dir)
    _validate_records(run, requests, iterations)
    artifact_specs = _validate_artifacts(artifacts)

    run_dir.parent.mkdir(parents=True, exist_ok=True)
    staging_dir = Path(
        tempfile.mkdtemp(prefix=f".{run_dir.name}.staging-", dir=run_dir.parent)
    )
    finalized = False
    try:
        parquet_files = _write_parquet_files(staging_dir, run, requests, iterations)
        artifact_files = _write_artifact_files(staging_dir, artifact_specs)
        manifest: dict[str, object] = {
            "run_id": run.run_id,
            "schema_version": run.schema_version,
            "parquet_files": parquet_files,
        }
        if artifact_files:
            manifest["artifact_files"] = artifact_files
        finalize_run_bundle(
            staging_dir,
            manifest,
        )
        finalized = True
        _reject_existing_target(run_dir)
        _rename_no_replace(staging_dir, run_dir)
    except Exception:
        if not finalized:
            shutil.rmtree(staging_dir, ignore_errors=True)
        raise


def _reject_existing_target(run_dir: Path) -> None:
    if os.path.lexists(run_dir):
        raise FileExistsError(run_dir)


def _rename_no_replace(source: Path, target: Path) -> None:
    """Atomically rename a directory, failing if ``target`` exists."""
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        rename = libc.renameatx_np
        source_directory_fd = target_directory_fd = -2  # AT_FDCWD on macOS
        no_replace_flag = 0x00000004  # RENAME_EXCL
    elif sys.platform.startswith("linux"):
        try:
            rename = libc.renameat2
        except AttributeError as exc:
            raise OSError(errno.ENOTSUP, "renameat2 is unavailable on this host") from exc
        source_directory_fd = target_directory_fd = -100  # AT_FDCWD on Linux
        no_replace_flag = 0x00000001  # RENAME_NOREPLACE
    else:
        raise OSError(errno.ENOTSUP, "atomic no-replace directory publication is unsupported")

    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(
        source_directory_fd,
        os.fsencode(source),
        target_directory_fd,
        os.fsencode(target),
        no_replace_flag,
    ) == 0:
        return

    error_number = ctypes.get_errno()
    if error_number == errno.EEXIST:
        raise FileExistsError(error_number, os.strerror(error_number), target)
    raise OSError(error_number, os.strerror(error_number), target)


def _validate_records(
    run: RunRecord,
    requests: Sequence[RequestRecord],
    iterations: Sequence[IterationRecord],
) -> None:
    if not isinstance(run, RunRecord):
        raise TypeError("run must be a RunRecord")
    if any(not isinstance(request, RequestRecord) for request in requests):
        raise TypeError("requests must contain only RequestRecord values")
    if any(not isinstance(iteration, IterationRecord) for iteration in iterations):
        raise TypeError("iterations must contain only IterationRecord values")

    schemas = (run_schema(), request_schema(), iteration_schema())
    expected_schema_version = _schema_version(schemas[0])
    if any(_schema_version(schema) != expected_schema_version for schema in schemas[1:]):
        raise ValueError("Arrow schema metadata must use one schema_version")

    records: Sequence[RunRecord | RequestRecord | IterationRecord] = [
        run,
        *requests,
        *iterations,
    ]
    if any(record.schema_version != expected_schema_version for record in records):
        raise ValueError("record schema_version must match Arrow schema metadata")
    if any(record.run_id != run.run_id for record in [*requests, *iterations]):
        raise ValueError("all records must use the RunRecord run_id")

    request_ids = [request.request_id for request in requests]
    if len(request_ids) != len(set(request_ids)):
        raise ValueError("request IDs must be unique")
    request_id_set = set(request_ids)
    for iteration in iterations:
        for field_name in _ITERATION_REQUEST_ID_FIELDS:
            referenced_ids = getattr(iteration, field_name)
            if unknown_ids := set(referenced_ids) - request_id_set:
                raise ValueError(f"iteration references unknown request_id values: {sorted(unknown_ids)}")


def _write_parquet_files(
    staging_dir: Path,
    run: RunRecord,
    requests: Sequence[RequestRecord],
    iterations: Sequence[IterationRecord],
) -> dict[str, dict[str, int | str]]:
    file_specs = (
        ("run.parquet", [run], run_schema()),
        ("requests.parquet", requests, request_schema()),
        ("iterations.parquet", iterations, iteration_schema()),
    )
    parquet_files: dict[str, dict[str, int | str]] = {}
    for filename, records, schema in file_specs:
        table = pa.Table.from_pylist([_arrow_row(record) for record in records], schema=schema)
        if not table.schema.equals(schema, check_metadata=True):
            raise ValueError(f"{filename} does not match its declared Arrow schema")

        path = staging_dir / filename
        pq.write_table(table, path)
        metadata = pq.ParquetFile(path).metadata
        persisted_schema = pq.read_schema(path)
        if not persisted_schema.equals(schema) or persisted_schema.metadata != schema.metadata:
            raise ValueError(f"{filename} Parquet schema does not match its declared Arrow schema")
        if metadata.num_rows != table.num_rows:
            raise ValueError(f"{filename} Parquet row count does not match its table")
        parquet_files[filename] = {
            "row_count": metadata.num_rows,
            "schema_version": _schema_version(persisted_schema),
        }
    return parquet_files


def _validate_artifacts(
    artifacts: Mapping[str, bytes] | None,
) -> tuple[tuple[str, bytes], ...]:
    if artifacts is None:
        return ()
    if not isinstance(artifacts, Mapping):
        raise TypeError("artifacts must be a mapping of paths to bytes")

    validated: list[tuple[str, bytes]] = []
    normalized_paths: set[str] = set()
    for raw_path, content in artifacts.items():
        if not isinstance(raw_path, str):
            raise TypeError("artifact paths must be strings")
        if not isinstance(content, bytes):
            raise TypeError("artifact contents must be bytes")
        if _contains_checksum_line_separator(raw_path):
            raise ValueError("artifact path contains a checksum line separator")

        path = PurePosixPath(raw_path)
        if path.is_absolute():
            raise ValueError("artifact paths must be relative")
        if raw_path == "" or path.as_posix() == ".":
            raise ValueError("artifact paths must not be empty or dot paths")
        if ".." in path.parts:
            raise ValueError("artifact paths must not contain '..'")

        normalized_path = path.as_posix()
        if path.parts[0] in _RESERVED_ARTIFACT_ROOT_NAMES or path.name in _FINALIZATION_FILENAMES:
            raise ValueError("artifact path collides with a reserved bundle file")
        if normalized_path in normalized_paths:
            raise ValueError("artifact paths must be unique after normalization")
        normalized_paths.add(normalized_path)
        validated.append((normalized_path, content))

    for normalized_path in normalized_paths:
        parent = PurePosixPath(normalized_path).parent
        while parent.as_posix() != ".":
            if parent.as_posix() in normalized_paths:
                raise ValueError("artifact paths must not collide with artifact directories")
            parent = parent.parent
    return tuple(validated)


def _contains_checksum_line_separator(path: str) -> bool:
    """Return whether ``str.splitlines()`` would split a SHA256SUMS path."""
    return any(character in _CHECKSUM_LINE_SEPARATORS for character in path)


def _write_artifact_files(
    staging_dir: Path, artifacts: Sequence[tuple[str, bytes]]
) -> dict[str, dict[str, int]]:
    artifact_files: dict[str, dict[str, int]] = {}
    for relative_path, content in artifacts:
        _write_artifact_file(staging_dir, relative_path, content)
        artifact_files[relative_path] = {"byte_count": len(content)}
    return artifact_files


def _write_artifact_file(staging_dir: Path, relative_path: str, content: bytes) -> None:
    components = PurePosixPath(relative_path).parts
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory_fd = os.open(staging_dir, directory_flags)
    try:
        for component in components[:-1]:
            try:
                os.mkdir(component, dir_fd=directory_fd)
            except FileExistsError:
                pass

            mode = os.lstat(component, dir_fd=directory_fd).st_mode
            if stat.S_ISLNK(mode):
                raise ValueError("artifact path collides with a symlink")
            if not stat.S_ISDIR(mode):
                raise ValueError("artifact path collides with a non-directory")

            child_fd = os.open(component, directory_flags, dir_fd=directory_fd)
            os.close(directory_fd)
            directory_fd = child_fd

        try:
            artifact_fd = os.open(
                components[-1],
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=directory_fd,
            )
        except FileExistsError as exc:
            raise ValueError("artifact path collides with an existing file or symlink") from exc
        with os.fdopen(artifact_fd, "wb") as artifact_file:
            artifact_file.write(content)
            artifact_file.flush()
            os.fsync(artifact_file.fileno())
    finally:
        os.close(directory_fd)


def _schema_version(schema: pa.Schema) -> str:
    metadata = schema.metadata or {}
    try:
        return metadata[b"schema_version"].decode("utf-8")
    except KeyError as exc:
        raise ValueError("Arrow schema metadata must include schema_version") from exc


def _arrow_row(record: RunRecord | RequestRecord | IterationRecord) -> dict[str, Any]:
    return {key: _arrow_value(value) for key, value in record.model_dump(mode="python").items()}


def _arrow_value(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value
    if isinstance(value, list):
        return [_arrow_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _arrow_value(item) for key, item in value.items()}
    return value
