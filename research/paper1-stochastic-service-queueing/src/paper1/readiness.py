"""Read-only WP0/WP1 qualification checks for finalized experiment bundles."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import pyarrow.parquet as pq
from pydantic import ValidationError

from paper1.arrow_schemas import iteration_schema, request_schema, run_schema
from paper1.artifacts import sha256_file, write_json_atomic
from paper1.json_evidence import strict_json_loads
from paper1.latency import derive_deadline_indicators, validate_request_timing
from paper1.records import (
    BackendKind,
    IterationRecord,
    MetricQualification,
    RequestRecord,
    RequestStatus,
    RunRecord,
    RunStatus,
)
from paper1.telemetry import VllmCapabilityRecord

_PARQUET_FILES = ("run.parquet", "requests.parquet", "iterations.parquet")
_SCHEMAS = {
    "run.parquet": run_schema(),
    "requests.parquet": request_schema(),
    "iterations.parquet": iteration_schema(),
}
_FINALIZATION_FILES = frozenset({"manifest.json", "SHA256SUMS"})
_SERVER_METRIC_FIELDS = (
    "server_queue_ms",
    "server_service_ms",
    "server_total_ms",
    "server_ttft_after_schedule_ms",
    "server_decode_ms",
)
_EXPECTED_VLLM_QUALIFICATION_FLAGS = ("--enable-per-request-metrics",)
_EXPECTED_VLLM_PARSER_IDENTIFIER = "vllm-per-request-metrics-v1"
_EXPECTED_VLLM_METRIC_SOURCE = "vllm.per_request_metrics"
_NON_CONCRETE_VERSION_VALUES = frozenset(
    {"unknown", "unavailable", "not-installed", "latest", "main", "master", "dev", "development"}
)
_SENSITIVE_VALUE_MARKERS = ("authorization:", "bearer ", "api_key", "api-key", "password=", "token=")
_BACKEND_ENVIRONMENT_SCHEMAS = {
    BackendKind.MLX: {
        "hardware": ("platform", "chip"),
        "power": ("power_mode", "thermal_state"),
        "serving": ("context_length", "generation_mode"),
        "captures": ("macos_version", "system_info", "mlx_version"),
    },
    BackendKind.VLLM: {
        "hardware": ("gpu_name", "gpu_uuid"),
        "power": ("power_limit_w", "thermal_state"),
        "serving": ("max_num_seqs", "scheduler_policy"),
        "captures": ("linux_release", "nvidia_smi", "cuda_version", "vllm_version"),
    },
}
_PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True, slots=True)
class ReadinessReport:
    """Result of one deterministic readiness validation."""

    ready: bool
    status: str
    reasons: tuple[str, ...]
    run_id: str
    path: Path


def validate_readiness(
    run_dir: Path,
    *,
    backend: str,
    report_root: Path | None = None,
    protocol_path: Path | None = None,
) -> ReadinessReport:
    """Validate a finalized E0 bundle without changing any raw-bundle file."""
    bundle = Path(run_dir)
    normalized_backend = backend.upper()
    if normalized_backend not in {"MLX", "VLLM"}:
        raise ValueError("backend must be 'mlx' or 'vllm'")
    root = Path(report_root) if report_root is not None else _PROJECT_ROOT / "results" / "reports"
    _require_report_root_outside_bundle(bundle, root)

    reasons: list[str] = []
    manifest = _read_manifest(bundle, reasons)
    _verify_checksums(bundle, reasons)
    tables = _read_parquet(bundle, manifest, reasons)
    run, requests, iterations = _parse_records(tables, reasons)
    if run is not None:
        _validate_bundle_contract(run, requests, iterations, manifest, reasons)
        _validate_protocol_digest(run, protocol_path or _PROJECT_ROOT / "configs/protocol-v1.toml", reasons)
        _validate_environment_fields(run, reasons)
        _validate_e0_accounting(run, requests, reasons)
        _validate_request_rows(requests, reasons)
        if normalized_backend == "VLLM":
            _validate_vllm(run, requests, reasons)
        else:
            _validate_mlx(run, requests, reasons)
    else:
        reasons.append("run record is unavailable")

    blocking_reasons = tuple(dict.fromkeys(reasons))
    if normalized_backend == "MLX":
        status = "PILOT_ONLY" if not blocking_reasons else "FAILED"
        ready = False
        reasons.append("MLX is pilot-only and not main-ready")
    else:
        status = "QUALIFIED_MAIN" if not blocking_reasons else "FAILED"
        ready = status == "QUALIFIED_MAIN"

    report_id = _safe_report_id(run.run_id if run is not None else bundle.name)
    report_path = root / f"{report_id}-readiness.json"
    final_reasons = tuple(dict.fromkeys(reasons))
    write_json_atomic(
        report_path,
        {
            "backend": normalized_backend,
            "ready": ready,
            "reasons": list(final_reasons),
            "run_id": report_id,
            "status": status,
        },
    )
    return ReadinessReport(ready, status, final_reasons, report_id, report_path)


def _read_manifest(bundle: Path, reasons: list[str]) -> dict[str, Any] | None:
    try:
        payload = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        reasons.append("manifest validation failed")
        return None
    if type(payload) is not dict or payload.get("finalized") is not True:
        reasons.append("manifest validation failed")
        return None
    return payload


def _verify_checksums(bundle: Path, reasons: list[str]) -> None:
    try:
        lines = (bundle / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
        observed: dict[str, str] = {}
        for line in lines:
            digest, relative = line.split("  ", maxsplit=1)
            if len(digest) != 64 or any(character not in "0123456789abcdef" for character in digest):
                raise ValueError("invalid digest")
            relative_path = PurePosixPath(relative)
            if (
                relative_path.is_absolute()
                or ".." in relative_path.parts
                or relative_path.as_posix() != relative
            ):
                raise ValueError("unsafe checksum path")
            path = bundle / Path(relative)
            if relative in observed or path.is_symlink() or not path.is_file():
                raise ValueError("invalid checksum entry")
            observed[relative] = digest
        expected_paths = {
            path.relative_to(bundle).as_posix()
            for path in bundle.rglob("*")
            if path.is_file() and path.name not in _FINALIZATION_FILES
        }
        if set(observed) != expected_paths or any(
            sha256_file(bundle / relative) != digest for relative, digest in observed.items()
        ):
            raise ValueError("checksum mismatch")
    except (OSError, UnicodeError, ValueError):
        reasons.append("checksum verification failed")


def _read_parquet(
    bundle: Path, manifest: dict[str, Any] | None, reasons: list[str]
) -> dict[str, Any]:
    tables: dict[str, Any] = {}
    manifest_files = manifest.get("parquet_files") if manifest is not None else None
    if type(manifest_files) is not dict or set(manifest_files) != set(_PARQUET_FILES):
        reasons.append("manifest validation failed")
    for filename in _PARQUET_FILES:
        try:
            table = pq.read_table(bundle / filename)
        except Exception:  # noqa: BLE001 - corrupt Parquet is a blocking evidence failure
            reasons.append("Parquet validation failed")
            continue
        tables[filename] = table
        expected_schema = _SCHEMAS[filename]
        if not table.schema.equals(expected_schema, check_metadata=True):
            reasons.append("schema version mismatch")
        if manifest_files and isinstance(manifest_files.get(filename), dict):
            file_manifest = manifest_files[filename]
            if (
                file_manifest.get("row_count") != table.num_rows
                or file_manifest.get("schema_version")
                != expected_schema.metadata[b"schema_version"].decode("utf-8")
            ):
                reasons.append("manifest/Parquet row count mismatch")
    return tables


def _parse_records(
    tables: Mapping[str, Any], reasons: list[str]
) -> tuple[RunRecord | None, list[RequestRecord], list[IterationRecord]]:
    try:
        runs = [RunRecord.model_validate(row) for row in tables["run.parquet"].to_pylist()]
        requests = [
            RequestRecord.model_validate(row) for row in tables["requests.parquet"].to_pylist()
        ]
        iterations = [
            IterationRecord.model_validate(row) for row in tables["iterations.parquet"].to_pylist()
        ]
    except (KeyError, ValidationError, TypeError, ValueError):
        reasons.append("record contract validation failed")
        return None, [], []
    if len(runs) != 1:
        reasons.append("run record cardinality mismatch")
        return None, requests, iterations
    return runs[0], requests, iterations


def _validate_bundle_contract(
    run: RunRecord,
    requests: list[RequestRecord],
    iterations: list[IterationRecord],
    manifest: dict[str, Any] | None,
    reasons: list[str],
) -> None:
    if manifest is None or manifest.get("run_id") != run.run_id:
        reasons.append("manifest run_id mismatch")
    if manifest is None or manifest.get("schema_version") != run.schema_version:
        reasons.append("schema version mismatch")
    if any(record.schema_version != run.schema_version for record in [*requests, *iterations]):
        reasons.append("schema version mismatch")
    if any(record.run_id != run.run_id for record in [*requests, *iterations]):
        reasons.append("cross-table run_id mismatch")
    request_ids = [request.request_id for request in requests]
    if len(request_ids) != len(set(request_ids)):
        reasons.append("duplicate request_id")
    iteration_ids = [iteration.iteration_index for iteration in iterations]
    if len(iteration_ids) != len(set(iteration_ids)):
        reasons.append("duplicate iteration_index")
    request_id_set = set(request_ids)
    for iteration in iterations:
        request_states = (
            *iteration.running_request_ids,
            *iteration.waiting_request_ids,
            *iteration.admitted_request_ids,
            *iteration.preempted_request_ids,
            *iteration.completed_request_ids,
        )
        if set(request_states) - request_id_set:
            reasons.append("iteration references unknown request_id")
        state_lists = (
            iteration.running_request_ids,
            iteration.waiting_request_ids,
            iteration.admitted_request_ids,
            iteration.preempted_request_ids,
            iteration.completed_request_ids,
        )
        if any(len(state) != len(set(state)) for state in state_lists):
            reasons.append("iteration request state contains duplicate request_id")
        if len(request_states) != len(set(request_states)):
            reasons.append("iteration request states overlap")
        if (
            iteration.running_request_count != len(iteration.running_request_ids)
            or iteration.waiting_request_count != len(iteration.waiting_request_ids)
            or iteration.admitted_request_count != len(iteration.admitted_request_ids)
            or iteration.preempted_request_count != len(iteration.preempted_request_ids)
            or iteration.completed_request_count != len(iteration.completed_request_ids)
        ):
            reasons.append("iteration request-count mismatch")


def _validate_protocol_digest(run: RunRecord, protocol_path: Path, reasons: list[str]) -> None:
    workload = _parse_json_object(run.workload_config_json)
    try:
        expected_digest = sha256_file(protocol_path)
    except OSError:
        reasons.append("protocol digest mismatch")
        return
    if workload is None or workload.get("protocol_digest") != expected_digest:
        reasons.append("protocol digest mismatch")


def _validate_environment_fields(run: RunRecord, reasons: list[str]) -> None:
    if (
        not _is_concrete_version(run.model_revision)
        or run.model_revision.strip().casefold() == run.model_name.strip().casefold()
    ):
        reasons.append("model revision is not immutable")
    if not _is_concrete_version(run.engine_version):
        reasons.append("engine version is not immutable")
    if any(
        not _parse_json_object(getattr(run, field))
        for field in ("workload_config_json", "warmup_policy_json")
    ):
        reasons.append("required environment/config fields are invalid")
    _validate_embedded_environment(run, reasons)
    if (
        run.finished_at is None
        or run.measurement_window_start_at is None
        or run.measurement_window_end_at is None
        or not (
            run.started_at
            <= run.measurement_window_start_at
            <= run.measurement_window_end_at
            <= run.finished_at
        )
    ):
        reasons.append("run timestamp invariant failed")


def _validate_e0_accounting(
    run: RunRecord, requests: list[RequestRecord], reasons: list[str]
) -> None:
    workload = _parse_json_object(run.workload_config_json)
    request_count = workload.get("request_count") if workload is not None else None
    if workload is None or workload.get("phase") != "E0" or run.run_status is not RunStatus.COMPLETED:
        reasons.append("E0 status is not completed")
    if type(request_count) is not int or request_count < 1 or request_count != len(requests):
        reasons.append("attempted/completed accounting mismatch")
    if any(request.request_status not in RequestStatus for request in requests):
        reasons.append("attempted/completed accounting mismatch")


def _validate_request_rows(requests: list[RequestRecord], reasons: list[str]) -> None:
    for request in requests:
        timing_errors = validate_request_timing(request)
        if any(error.startswith("server_") for error in timing_errors):
            reasons.append("server timing invariant failed")
        if any(error.startswith("client_") for error in timing_errors):
            reasons.append("client timestamp invariant failed")
        if request.request_status is RequestStatus.COMPLETED and (
            request.input_tokens is None
            or request.output_tokens_actual is None
            or request.output_tokens_actual > request.output_tokens_max
        ):
            reasons.append("completed token-count constraint failed")
        if request.request_status is RequestStatus.COMPLETED and not _has_client_completion_timing(request):
            reasons.append("completed client timing is invalid")
        expected_deadlines = derive_deadline_indicators(request)
        if (
            request.client_deadline_met != expected_deadlines.client_deadline_met
            or request.server_deadline_met != expected_deadlines.server_deadline_met
        ):
            reasons.append("deadline completion indicator invariant failed")


def _validate_vllm(run: RunRecord, requests: list[RequestRecord], reasons: list[str]) -> None:
    if run.backend_kind is not BackendKind.VLLM:
        reasons.append("backend does not match run bundle")
    serving_config = _parse_json_object(run.serving_config_json)
    _validate_vllm_environment(run, serving_config, reasons)
    capability_payload = serving_config.get("vllm_capability") if serving_config else None
    capability = _parse_vllm_capability(capability_payload)
    if capability is None:
        reasons.append("vLLM capability evidence is invalid")
    completed = [request for request in requests if request.request_status is RequestStatus.COMPLETED]
    if not completed:
        reasons.append("vLLM requires completed requests")
    if capability is None or not _is_exact_vllm_capability(capability, run):
        reasons.append("vLLM capability evidence is not exact")
    for request in completed:
        if (
            request.metric_qualification is not MetricQualification.QUALIFIED_SERVER
            or request.metric_source != _EXPECTED_VLLM_METRIC_SOURCE
            or any(getattr(request, field) is None for field in _SERVER_METRIC_FIELDS)
        ):
            reasons.append("vLLM server timing is not qualified")


def _parse_json_object(value: str) -> dict[str, Any] | None:
    try:
        payload = strict_json_loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    return payload if type(payload) is dict else None


def _safe_report_id(value: str) -> str:
    if (
        value.strip()
        and Path(value).name == value
        and value not in {".", ".."}
        and not any(ord(character) < 32 or ord(character) == 127 for character in value)
    ):
        return value
    return f"invalid-run-{hashlib.sha256(value.encode('utf-8')).hexdigest()[:16]}"


def _require_report_root_outside_bundle(bundle: Path, report_root: Path) -> None:
    """Reject a report destination that resolves into immutable raw evidence."""
    try:
        report_root.resolve().relative_to(bundle.resolve())
    except ValueError:
        return
    raise ValueError("report_root must resolve outside the finalized run bundle")


def _is_concrete_version(value: str | None) -> bool:
    return bool(value and value.strip() and value.strip().casefold() not in _NON_CONCRETE_VERSION_VALUES)


def _has_client_completion_timing(request: RequestRecord) -> bool:
    if request.client_received_ns is None or request.client_total_ms is None:
        return False
    if validate_request_timing(request):
        return False
    return abs(request.client_total_ms - (request.client_received_ns - request.client_send_ns) / 1_000_000) <= 0.01


def _validate_mlx(run: RunRecord, requests: list[RequestRecord], reasons: list[str]) -> None:
    if run.backend_kind is not BackendKind.MLX:
        reasons.append("backend does not match run bundle")
        return
    if not any(
        request.request_status is RequestStatus.COMPLETED
        and not request.censored
        and request.input_tokens is not None
        and request.output_tokens_actual is not None
        and _has_client_completion_timing(request)
        for request in requests
    ):
        reasons.append("MLX requires successful token-bearing completion")


def _validate_vllm_environment(
    run: RunRecord, serving_config: dict[str, Any] | None, reasons: list[str]
) -> None:
    if (
        not _is_concrete_version(run.driver_version)
        or not _is_concrete_version(run.cuda_version)
        or not serving_config
        or serving_config.get("backend") != BackendKind.VLLM.value
    ):
        reasons.append("vLLM environment evidence is invalid")


def _is_exact_vllm_capability(capability: VllmCapabilityRecord, run: RunRecord) -> bool:
    return (
        capability.command_line_flags == _EXPECTED_VLLM_QUALIFICATION_FLAGS
        and capability.parser_identifier == _EXPECTED_VLLM_PARSER_IDENTIFIER
        and capability.version_compatibility_verified is True
        and _is_concrete_version(capability.vllm_version)
        and _is_concrete_version(run.engine_version)
        and capability.vllm_version == run.engine_version
        and capability.streaming_usage_enabled is True
        and capability.usage_bearing_final_chunk_observed is True
        and capability.required_timing_fields_observed is True
        and capability.single_sequence is True
    )


def _parse_vllm_capability(payload: object) -> VllmCapabilityRecord | None:
    if type(payload) is not dict:
        return None
    flags = payload.get("command_line_flags")
    if type(flags) is not list or any(type(flag) is not str for flag in flags):
        return None
    try:
        return VllmCapabilityRecord(**(payload | {"command_line_flags": tuple(flags)}))
    except (TypeError, ValueError):
        return None


def _validate_embedded_environment(run: RunRecord, reasons: list[str]) -> None:
    schema = _BACKEND_ENVIRONMENT_SCHEMAS.get(run.backend_kind)
    if schema is None:
        reasons.append("required environment/config fields are invalid")
        return
    serving = _parse_json_object(run.serving_config_json)
    structured_values = (
        (run.hardware_json, schema["hardware"]),
        (run.power_thermal_settings_json, schema["power"]),
        (json.dumps(serving.get("settings")) if serving else "", schema["serving"]),
    )
    if any(
        not _matches_structured_evidence(value, required_keys)
        for value, required_keys in structured_values
    ):
        reasons.append("required environment/config fields are invalid")
    captures = _parse_json_object(run.logs_json)
    checksum_map = _parse_json_object(run.checksums_json)
    if _contains_sensitive_value(
        (
            run.model_revision,
            run.os_version,
            run.driver_version,
            run.cuda_version,
            run.engine_version,
            *(_parse_json_object(value) for value, _required_keys in structured_values),
            captures,
        )
    ):
        reasons.append("environment evidence contains prohibited key")
    if not _matches_raw_captures(captures, schema["captures"]):
        reasons.append("environment capture evidence is invalid")
        return
    expected_checksums = {
        key: hashlib.sha256(value.encode("utf-8")).hexdigest() for key, value in captures.items()
    }
    if checksum_map != expected_checksums:
        reasons.append("environment capture checksum mismatch")


def _matches_structured_evidence(value: str, required_keys: tuple[str, ...]) -> bool:
    payload = _parse_json_object(value)
    return bool(
        payload
        and set(payload) == set(required_keys)
        and all(type(item) is str and item.strip() for item in payload.values())
    )


def _matches_raw_captures(captures: object, required_keys: tuple[str, ...]) -> bool:
    if type(captures) is not dict or set(captures) != set(required_keys):
        return False
    return all(
        type(value) is str
        and value.strip()
        and value.endswith("\n")
        and not _looks_like_file_reference(value)
        and not _contains_sensitive_value(value)
        for value in captures.values()
    )


def _looks_like_file_reference(value: str) -> bool:
    normalized = value.strip()
    if "\n" in normalized or "\r" in normalized:
        return False
    lowered = normalized.casefold()
    return (
        lowered.startswith("file://")
        or normalized.startswith(("/", "./", "../", "~"))
        or "/" in normalized
        or "\\" in normalized
        or lowered.endswith((".log", ".txt", ".json"))
    )


def _contains_sensitive_value(value: object) -> bool:
    if isinstance(value, str):
        return any(marker in value.casefold() for marker in _SENSITIVE_VALUE_MARKERS)
    if isinstance(value, Mapping):
        return any(
            key.casefold() in {"api_key", "access_token", "auth_token", "secret", "password", "authorization"}
            or _contains_sensitive_value(item)
            for key, item in value.items()
            if isinstance(key, str)
        )
    if isinstance(value, (list, tuple)):
        return any(_contains_sensitive_value(item) for item in value)
    return False
