"""Strict, immutable evidence contracts for the Mac engine-overhead gate.

These types deliberately keep every evidence boundary explicit.  They are pure
data validation and canonical serialization; importing this module never loads
an engine or starts a process.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from typing import ClassVar, Self

from paper1.engine_overhead_workload import OverheadCondition
from paper1.records import GenerationMode, RequestStatus

REQUEST_SCHEMA_VERSION = "paper1.mei_overhead.request.v1"
EXECUTION_SCHEMA_VERSION = "paper1.mei_overhead.condition_execution.v1"
BUNDLE_SCHEMA_VERSION = "paper1.mei_overhead.condition_bundle.v1"
LIFECYCLE_SCHEMA_VERSION = "paper1.mei_overhead.lifecycle.v1"
LOGGER_SCHEMA_VERSION = "paper1.mlx_engine_events.v1"
C_ENGINE_ARTIFACT_PATHS = (
    "engine/events.jsonl",
    "engine/joins.json",
    "engine/recorder-health.json",
)

_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z", re.ASCII)
_DIGEST = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_REQUEST_FIELDS = (
    "schema_version", "study_id", "run_id", "block_index", "order_position", "condition",
    "pair_key", "phase", "dispatch_mode", "burst_group", "sequence_index", "cell_id", "family",
    "prompt_sha256", "expected_input_tokens", "output_tokens_max", "generation_mode", "temperature",
    "client_send_ns", "client_received_ns", "input_tokens", "output_tokens_actual", "finish_reason",
    "status", "response_id", "error_type",
)
_EXECUTION_FIELDS = (
    "schema_version", "study_id", "run_id", "block_index", "order_position", "condition",
    "source_root", "resolved_module_paths", "protected_source_hashes", "logger_enabled",
    "logger_schema_version", "instrumentation_environment", "planned_pair_keys", "attempted_pair_keys",
    "terminal_pair_keys", "failed_pair_keys", "undispatched_pair_keys", "planned_count", "attempted_count",
    "terminal_count", "failed_count", "undispatched_count", "setup_count", "measured_count",
    "started_at_utc", "finished_at_utc", "power_samples", "server_pid", "client_pid", "server_exit_code",
    "client_exit_code", "stop_reasons", "cleanup_started", "cleanup_complete", "listener_released",
    "engine_staging_present", "engine_flush_complete",
)
_BUNDLE_FIELDS = (
    "schema_version", "study_id", "run_id", "block_index", "order_position", "condition",
    "preparation_manifest_sha256", "workload_sha256", "source_tree_sha256", "request_schema_version",
    "execution_schema_version", "files", "published_at_utc",
)
_LIFECYCLE_REF_FIELDS = (
    "run_id", "block_index", "order_position", "condition", "state", "condition_bundle",
    "condition_bundle_manifest_sha256", "c_validation_report", "c_validation_report_sha256",
)
_LIFECYCLE_FIELDS = (
    "schema_version", "study_id", "preparation_manifest_sha256", "started_at_utc", "finished_at_utc",
    "lifecycle_outcome", "condition_runs", "attempted_launches", "completed_launches", "cooldowns_completed",
    "retries", "replacements", "extra_blocks", "stop_reasons", "final_power_sample", "no_owned_processes",
    "listener_released", "deadline_exhausted",
)
_ORDERS = ("ABC", "ACB", "BAC", "BCA", "CAB", "CBA")


def _exact_payload(payload: object, fields: tuple[str, ...], name: str) -> dict[str, object]:
    if type(payload) is not dict:
        raise TypeError(f"{name} payload must be a JSON object")
    keys = set(payload)
    expected = set(fields)
    if keys != expected:
        missing = sorted(expected - keys)
        extra = sorted(keys - expected)
        raise ValueError(f"{name} payload has invalid keys: missing={missing}, extra={extra}")
    return payload


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{name} must be non-empty text")
    return value


def _safe_id(value: object, name: str) -> str:
    value = _text(value, name)
    if not _SAFE_ID.fullmatch(value):
        raise ValueError(f"{name} must be a safe identifier")
    return value


def _digest(value: object, name: str) -> str:
    value = _text(value, name)
    if not _DIGEST.fullmatch(value):
        raise ValueError(f"{name} must be a lowercase SHA-256 digest")
    return value


def _integer(value: object, name: str, *, minimum: int | None = None) -> int:
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer, never a boolean")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


def _optional_integer(value: object, name: str) -> int | None:
    return None if value is None else _integer(value, name)


def _boolean(value: object, name: str) -> bool:
    if type(value) is not bool:
        raise TypeError(f"{name} must be a boolean")
    return value


def _finite_number(value: object, name: str) -> float | int:
    if type(value) not in {int, float} or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return value


def _utc_datetime(value: object, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() != UTC.utcoffset(None):
        raise ValueError(f"{name} must be a UTC datetime")
    return value.astimezone(UTC)


def _parse_utc(value: object, name: str) -> datetime:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be an ISO UTC timestamp")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an ISO UTC timestamp") from exc
    return _utc_datetime(parsed, name)


def _datetime_payload(value: datetime) -> str:
    return _utc_datetime(value, "datetime").isoformat()


def _safe_relative_path(value: object, name: str) -> str:
    value = _text(value, name)
    if value.startswith("/") or "\x00" in value or "\\" in value:
        raise ValueError(f"{name} must be a safe relative path")
    parts = value.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError(f"{name} must be a safe relative path")
    return value


def _safe_absolute_path(value: object, name: str) -> str:
    value = _text(value, name)
    if not value.startswith("/") or "\x00" in value or "\\" in value or any(part in {"", ".", ".."} for part in value.split("/")[1:]):
        raise ValueError(f"{name} must be a safe absolute path")
    return value


def _canonical_bytes(payload: dict[str, object]) -> bytes:
    return json.dumps(payload, allow_nan=False, separators=(",", ":"), sort_keys=True).encode("utf-8") + b"\n"


def _block_position(block_index: object, order_position: object) -> tuple[int, int]:
    block = _integer(block_index, "block_index", minimum=1)
    position = _integer(order_position, "order_position", minimum=1)
    if block > 6 or position > 3:
        raise ValueError("block_index/order_position are outside the frozen schedule")
    return block, position


def _bound_run_id(
    study_id: str, run_id: str, block_index: int, order_position: int, condition: OverheadCondition
) -> None:
    expected = f"mei-oh-v1-{study_id}-b{block_index}-o{order_position}-{condition.value}"
    if run_id != expected:
        raise ValueError("run identity does not match the frozen workload schedule")


def _json_payload(data: bytes, name: str) -> dict[str, object]:
    if not isinstance(data, bytes):
        raise TypeError(f"{name} JSON must be bytes")
    try:
        parsed = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{name} JSON is invalid") from exc
    if type(parsed) is not dict:
        raise ValueError(f"{name} JSON must be an object")
    return parsed


@dataclass(frozen=True, slots=True)
class FileDigest:
    relative_path: str
    sha256: str
    size_bytes: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "relative_path", _safe_relative_path(self.relative_path, "relative_path"))
        object.__setattr__(self, "sha256", _digest(self.sha256, "sha256"))
        object.__setattr__(self, "size_bytes", _integer(self.size_bytes, "size_bytes", minimum=0))

    def to_payload(self) -> dict[str, object]:
        return {"relative_path": self.relative_path, "sha256": self.sha256, "size_bytes": self.size_bytes}

    @classmethod
    def from_payload(cls, payload: object) -> Self:
        value = _exact_payload(payload, ("relative_path", "sha256", "size_bytes"), "FileDigest")
        return cls(value["relative_path"], value["sha256"], value["size_bytes"])


def canonical_protected_source_hashes(values: Iterable[FileDigest]) -> tuple[FileDigest, ...]:
    """Return the lexical source-digest representation required by execution evidence."""
    entries = tuple(values)
    if any(not isinstance(value, FileDigest) for value in entries):
        raise TypeError("protected source hashes must contain FileDigest values")
    return tuple(sorted(entries, key=lambda value: value.relative_path))


@dataclass(frozen=True, slots=True)
class ResolvedModuleEvidence:
    module_name: str
    resolved_path: str
    sha256: str

    def __post_init__(self) -> None:
        module_parts = _text(self.module_name, "module_name").split(".")
        if any(not _SAFE_ID.fullmatch(part) for part in module_parts):
            raise ValueError("module_name must be a safe dotted module name")
        object.__setattr__(self, "resolved_path", _safe_absolute_path(self.resolved_path, "resolved_path"))
        object.__setattr__(self, "sha256", _digest(self.sha256, "sha256"))

    def to_payload(self) -> dict[str, object]:
        return {"module_name": self.module_name, "resolved_path": self.resolved_path, "sha256": self.sha256}

    @classmethod
    def from_payload(cls, payload: object) -> Self:
        value = _exact_payload(payload, ("module_name", "resolved_path", "sha256"), "ResolvedModuleEvidence")
        return cls(value["module_name"], value["resolved_path"], value["sha256"])


@dataclass(frozen=True, slots=True)
class EnvironmentEntry:
    name: str
    value: str

    def __post_init__(self) -> None:
        if self.name not in {
            "PAPER1_MEI_RUN_ID", "PAPER1_MEI_SERVER_INSTANCE_ID", "PAPER1_MEI_ENABLED", "PAPER1_MEI_STAGING_DIR",
        }:
            raise ValueError("environment name is not in the frozen MEI allowlist")
        _text(self.value, "environment value")
        if self.name == "PAPER1_MEI_ENABLED" and self.value not in {"0", "1"}:
            raise ValueError("PAPER1_MEI_ENABLED must be 0 or 1")
        if self.name in {"PAPER1_MEI_RUN_ID", "PAPER1_MEI_SERVER_INSTANCE_ID"}:
            _safe_id(self.value, "environment identity")
        if self.name == "PAPER1_MEI_STAGING_DIR":
            _safe_absolute_path(self.value, "PAPER1_MEI_STAGING_DIR")

    def to_payload(self) -> dict[str, object]:
        return {"name": self.name, "value": self.value}

    @classmethod
    def from_payload(cls, payload: object) -> Self:
        value = _exact_payload(payload, ("name", "value"), "EnvironmentEntry")
        return cls(_text(value["name"], "environment name"), _text(value["value"], "environment value"))


@dataclass(frozen=True, slots=True)
class PowerSample:
    captured_at_utc: datetime
    monotonic_ns: int
    stage: str
    ac_power: bool
    low_power_mode: bool
    thermal_warning: bool | None
    raw_capture_sha256: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "captured_at_utc", _utc_datetime(self.captured_at_utc, "captured_at_utc"))
        object.__setattr__(self, "monotonic_ns", _integer(self.monotonic_ns, "monotonic_ns", minimum=0))
        if self.stage not in {"PRE_LAUNCH", "RUNNING", "POST_CONDITION", "FINAL"}:
            raise ValueError("invalid power sample stage")
        _boolean(self.ac_power, "ac_power")
        _boolean(self.low_power_mode, "low_power_mode")
        if self.thermal_warning is not None:
            _boolean(self.thermal_warning, "thermal_warning")
        object.__setattr__(self, "raw_capture_sha256", _digest(self.raw_capture_sha256, "raw_capture_sha256"))

    def to_payload(self) -> dict[str, object]:
        return {
            "captured_at_utc": _datetime_payload(self.captured_at_utc), "monotonic_ns": self.monotonic_ns,
            "stage": self.stage, "ac_power": self.ac_power, "low_power_mode": self.low_power_mode,
            "thermal_warning": self.thermal_warning, "raw_capture_sha256": self.raw_capture_sha256,
        }

    @classmethod
    def from_payload(cls, payload: object) -> Self:
        value = _exact_payload(
            payload,
            ("captured_at_utc", "monotonic_ns", "stage", "ac_power", "low_power_mode", "thermal_warning", "raw_capture_sha256"),
            "PowerSample",
        )
        return cls(
            _parse_utc(value["captured_at_utc"], "captured_at_utc"), value["monotonic_ns"],
            _text(value["stage"], "stage"), value["ac_power"], value["low_power_mode"],
            value["thermal_warning"], value["raw_capture_sha256"],
        )


@dataclass(frozen=True, slots=True)
class ConditionEvidenceRow:
    schema_version: str
    study_id: str
    run_id: str
    block_index: int
    order_position: int
    condition: OverheadCondition
    pair_key: str
    phase: str
    dispatch_mode: str
    burst_group: int | None
    sequence_index: int
    cell_id: str
    family: str
    prompt_sha256: str
    expected_input_tokens: int
    output_tokens_max: int
    generation_mode: GenerationMode
    temperature: float | int
    client_send_ns: int
    client_received_ns: int | None
    input_tokens: int | None
    output_tokens_actual: int | None
    finish_reason: str | None
    status: RequestStatus
    response_id: str | None
    error_type: str | None

    schema: ClassVar[str] = REQUEST_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != self.schema:
            raise ValueError("incompatible request schema version")
        _safe_id(self.study_id, "study_id")
        _safe_id(self.run_id, "run_id")
        block, position = _block_position(self.block_index, self.order_position)
        object.__setattr__(self, "condition", OverheadCondition(self.condition))
        _bound_run_id(self.study_id, self.run_id, block, position, self.condition)
        _safe_id(self.pair_key, "pair_key")
        if self.phase not in {"SETUP", "SEQUENTIAL", "BURST"}:
            raise ValueError("invalid request phase")
        if self.dispatch_mode not in {"SEQUENTIAL", "BURST"}:
            raise ValueError("invalid dispatch mode")
        if self.phase == "BURST":
            if self.dispatch_mode != "BURST":
                raise ValueError("burst rows require a valid burst group")
            _integer(self.burst_group, "burst_group", minimum=1)
            if self.burst_group not in {1, 2}:
                raise ValueError("burst rows require a valid burst group")
        elif self.dispatch_mode != "SEQUENTIAL" or self.burst_group is not None:
            raise ValueError("non-burst rows must dispatch sequentially without a burst group")
        _integer(self.sequence_index, "sequence_index", minimum=0)
        if self.sequence_index >= 16:
            raise ValueError("sequence_index must be below sixteen")
        expected_phase = "SETUP" if self.sequence_index < 4 else "SEQUENTIAL" if self.sequence_index < 8 else "BURST"
        expected_group = None if self.sequence_index < 8 else 1 if self.sequence_index < 12 else 2
        if self.phase != expected_phase or self.burst_group != expected_group:
            raise ValueError("request phase does not match sequence partition")
        _safe_id(self.cell_id, "cell_id")
        if self.family not in {"SUMMARIZE_NOTES", "LIST_PROPERTIES"}:
            raise ValueError("invalid task family")
        _digest(self.prompt_sha256, "prompt_sha256")
        if _integer(self.expected_input_tokens, "expected_input_tokens", minimum=1) not in {64, 256}:
            raise ValueError("invalid expected input token count")
        if _integer(self.output_tokens_max, "output_tokens_max", minimum=1) != 32:
            raise ValueError("output token cap must be 32")
        object.__setattr__(self, "generation_mode", GenerationMode(self.generation_mode))
        if self.generation_mode is not GenerationMode.NATURAL_EOS:
            raise ValueError("overhead generation must use natural EOS")
        if _finite_number(self.temperature, "temperature") != 0:
            raise ValueError("temperature must be zero")
        _integer(self.client_send_ns, "client_send_ns", minimum=1)
        received = _optional_integer(self.client_received_ns, "client_received_ns")
        if received is not None and received <= self.client_send_ns:
            raise ValueError("client_received_ns must follow client_send_ns")
        for name in ("input_tokens", "output_tokens_actual"):
            value = getattr(self, name)
            if value is not None:
                _integer(value, name, minimum=0)
        object.__setattr__(self, "status", RequestStatus(self.status))
        if self.finish_reason is not None and self.finish_reason not in {"stop", "length"}:
            raise ValueError("invalid finish_reason")
        for name in ("response_id", "error_type"):
            value = getattr(self, name)
            if value is not None:
                _safe_id(value, name)
        if self.status is RequestStatus.COMPLETED:
            if None in (self.client_received_ns, self.input_tokens, self.output_tokens_actual, self.finish_reason, self.response_id):
                raise ValueError("completed rows require terminal response evidence")
            if self.input_tokens != self.expected_input_tokens or self.output_tokens_actual > self.output_tokens_max:
                raise ValueError("completed row token evidence does not match the frozen request")
            if self.error_type is not None:
                raise ValueError("completed rows cannot have an error type")
        elif self.finish_reason is not None:
            raise ValueError("non-completed rows cannot claim a finish reason")

    def to_payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version, "study_id": self.study_id, "run_id": self.run_id,
            "block_index": self.block_index, "order_position": self.order_position, "condition": self.condition.value,
            "pair_key": self.pair_key, "phase": self.phase, "dispatch_mode": self.dispatch_mode,
            "burst_group": self.burst_group, "sequence_index": self.sequence_index, "cell_id": self.cell_id,
            "family": self.family, "prompt_sha256": self.prompt_sha256,
            "expected_input_tokens": self.expected_input_tokens, "output_tokens_max": self.output_tokens_max,
            "generation_mode": self.generation_mode.value, "temperature": self.temperature,
            "client_send_ns": self.client_send_ns, "client_received_ns": self.client_received_ns,
            "input_tokens": self.input_tokens, "output_tokens_actual": self.output_tokens_actual,
            "finish_reason": self.finish_reason, "status": self.status.value, "response_id": self.response_id,
            "error_type": self.error_type,
        }

    @classmethod
    def from_payload(cls, payload: object) -> Self:
        value = _exact_payload(payload, _REQUEST_FIELDS, "ConditionEvidenceRow")
        return cls(**value)  # type: ignore[arg-type]

    @classmethod
    def from_json_bytes(cls, data: bytes) -> Self:
        return cls.from_payload(_json_payload(data, "ConditionEvidenceRow"))

    def to_json_bytes(self) -> bytes:
        return _canonical_bytes(self.to_payload())


@dataclass(frozen=True, slots=True)
class ConditionExecution:
    schema_version: str
    study_id: str
    run_id: str
    block_index: int
    order_position: int
    condition: OverheadCondition
    source_root: str
    resolved_module_paths: tuple[ResolvedModuleEvidence, ...]
    protected_source_hashes: tuple[FileDigest, ...]
    logger_enabled: bool | None
    logger_schema_version: str | None
    instrumentation_environment: tuple[EnvironmentEntry, ...]
    planned_pair_keys: tuple[str, ...]
    attempted_pair_keys: tuple[str, ...]
    terminal_pair_keys: tuple[str, ...]
    failed_pair_keys: tuple[str, ...]
    undispatched_pair_keys: tuple[str, ...]
    planned_count: int
    attempted_count: int
    terminal_count: int
    failed_count: int
    undispatched_count: int
    setup_count: int
    measured_count: int
    started_at_utc: datetime
    finished_at_utc: datetime
    power_samples: tuple[PowerSample, ...]
    server_pid: int | None
    client_pid: int | None
    server_exit_code: int | None
    client_exit_code: int | None
    stop_reasons: tuple[str, ...]
    cleanup_started: bool
    cleanup_complete: bool
    listener_released: bool
    engine_staging_present: bool
    engine_flush_complete: bool | None

    schema: ClassVar[str] = EXECUTION_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != self.schema:
            raise ValueError("incompatible execution schema version")
        _safe_id(self.study_id, "study_id")
        _safe_id(self.run_id, "run_id")
        block, position = _block_position(self.block_index, self.order_position)
        object.__setattr__(self, "condition", OverheadCondition(self.condition))
        _bound_run_id(self.study_id, self.run_id, block, position, self.condition)
        object.__setattr__(self, "source_root", _safe_absolute_path(self.source_root, "source_root"))
        object.__setattr__(self, "resolved_module_paths", tuple(self.resolved_module_paths))
        object.__setattr__(self, "protected_source_hashes", tuple(self.protected_source_hashes))
        object.__setattr__(self, "instrumentation_environment", tuple(self.instrumentation_environment))
        object.__setattr__(self, "power_samples", tuple(self.power_samples))
        for value in self.resolved_module_paths:
            if not isinstance(value, ResolvedModuleEvidence) or not value.resolved_path.startswith(self.source_root + "/"):
                raise ValueError("resolved modules must be strict evidence under source_root")
        if not self.resolved_module_paths or tuple(sorted(self.resolved_module_paths, key=lambda item: item.module_name)) != self.resolved_module_paths:
            raise ValueError("resolved module evidence must be non-empty and sorted")
        if len({item.module_name for item in self.resolved_module_paths}) != len(self.resolved_module_paths):
            raise ValueError("resolved module names must be unique")
        if any(not isinstance(value, FileDigest) for value in self.protected_source_hashes):
            raise TypeError("protected_source_hashes must contain FileDigest values")
        if tuple(sorted(self.protected_source_hashes, key=lambda item: item.relative_path)) != self.protected_source_hashes:
            raise ValueError("protected source hashes must be sorted")
        if len({item.relative_path for item in self.protected_source_hashes}) != len(self.protected_source_hashes):
            raise ValueError("protected source hashes must be unique")
        if any(not isinstance(value, EnvironmentEntry) for value in self.instrumentation_environment):
            raise TypeError("instrumentation_environment must contain EnvironmentEntry values")
        if tuple(sorted(self.instrumentation_environment, key=lambda item: item.name)) != self.instrumentation_environment:
            raise ValueError("instrumentation environment must be sorted")
        if len({item.name for item in self.instrumentation_environment}) != len(self.instrumentation_environment):
            raise ValueError("instrumentation environment names must be unique")
        if any(not isinstance(value, PowerSample) for value in self.power_samples):
            raise TypeError("power_samples must contain PowerSample values")
        if tuple(sorted(self.power_samples, key=lambda item: (item.captured_at_utc, item.monotonic_ns, item.stage))) != self.power_samples:
            raise ValueError("power samples must be sorted")
        if len(set(self.power_samples)) != len(self.power_samples):
            raise ValueError("power samples must be unique")
        self._validate_condition_environment()
        self._validate_accounting()
        object.__setattr__(self, "started_at_utc", _utc_datetime(self.started_at_utc, "started_at_utc"))
        object.__setattr__(self, "finished_at_utc", _utc_datetime(self.finished_at_utc, "finished_at_utc"))
        if self.finished_at_utc < self.started_at_utc:
            raise ValueError("finished_at_utc cannot precede started_at_utc")
        for name in ("server_pid", "client_pid"):
            value = getattr(self, name)
            if value is not None:
                _integer(value, name, minimum=1)
        for name in ("server_exit_code", "client_exit_code"):
            value = getattr(self, name)
            if value is not None:
                _integer(value, name)
        object.__setattr__(self, "stop_reasons", tuple(self.stop_reasons))
        if tuple(sorted(self.stop_reasons)) != self.stop_reasons or len(set(self.stop_reasons)) != len(self.stop_reasons):
            raise ValueError("stop_reasons must be sorted and unique")
        for reason in self.stop_reasons:
            _safe_id(reason, "stop reason")
        _boolean(self.cleanup_started, "cleanup_started")
        _boolean(self.cleanup_complete, "cleanup_complete")
        _boolean(self.listener_released, "listener_released")
        _boolean(self.engine_staging_present, "engine_staging_present")
        if self.engine_flush_complete is not None:
            _boolean(self.engine_flush_complete, "engine_flush_complete")

    def _validate_condition_environment(self) -> None:
        if self.condition is OverheadCondition.A:
            if any((self.logger_enabled is not None, self.logger_schema_version is not None, self.instrumentation_environment, self.engine_staging_present, self.engine_flush_complete is not None)):
                raise ValueError("condition A cannot carry instrumentation evidence")
            return
        expected_enabled = self.condition is OverheadCondition.C
        expected_environment = {
            "PAPER1_MEI_RUN_ID": self.run_id,
            "PAPER1_MEI_ENABLED": "1" if expected_enabled else "0",
        }
        environment = {entry.name: entry.value for entry in self.instrumentation_environment}
        if set(environment) != {
            "PAPER1_MEI_RUN_ID", "PAPER1_MEI_SERVER_INSTANCE_ID", "PAPER1_MEI_ENABLED", "PAPER1_MEI_STAGING_DIR",
        } or any(environment[name] != value for name, value in expected_environment.items()):
            raise ValueError("B/C instrumentation environment must match the frozen allowlist")
        if self.logger_enabled is not expected_enabled or self.logger_schema_version != LOGGER_SCHEMA_VERSION:
            raise ValueError("B/C logger attestation does not match its condition")
        if self.condition is OverheadCondition.B:
            if self.engine_staging_present or self.engine_flush_complete is not None:
                raise ValueError("condition B cannot carry engine artifacts or flush state")
        elif not self.engine_staging_present or self.engine_flush_complete is not True:
            raise ValueError("condition C requires completed engine staging flush")

    def _validate_accounting(self) -> None:
        names = (
            "planned_pair_keys", "attempted_pair_keys", "terminal_pair_keys", "failed_pair_keys", "undispatched_pair_keys",
        )
        for name in names:
            values = tuple(getattr(self, name))
            object.__setattr__(self, name, values)
            if len(set(values)) != len(values):
                raise ValueError(f"{name} must be unique")
            for value in values:
                _safe_id(value, name)
        planned = set(self.planned_pair_keys)
        attempted = set(self.attempted_pair_keys)
        terminal = set(self.terminal_pair_keys)
        failed = set(self.failed_pair_keys)
        undispatched = set(self.undispatched_pair_keys)
        if len(planned) != 16 or not attempted <= planned or not terminal <= attempted or not failed <= terminal:
            raise ValueError("invalid planned/attempted/terminal accounting")
        if undispatched != planned - attempted:
            raise ValueError("undispatched pair keys must be exactly planned minus attempted")
        expected_counts = (len(planned), len(attempted), len(terminal), len(failed), len(undispatched))
        actual_counts = (self.planned_count, self.attempted_count, self.terminal_count, self.failed_count, self.undispatched_count)
        if actual_counts != expected_counts or any(type(value) is not int for value in actual_counts):
            raise ValueError("condition execution counts must exactly match their pair-key sets")
        _integer(self.setup_count, "setup_count", minimum=0)
        _integer(self.measured_count, "measured_count", minimum=0)
        if self.setup_count != 4 or self.measured_count != 12:
            raise ValueError("the frozen workload contains four setup and twelve measured attempts")

    def to_payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version, "study_id": self.study_id, "run_id": self.run_id,
            "block_index": self.block_index, "order_position": self.order_position, "condition": self.condition.value,
            "source_root": self.source_root, "resolved_module_paths": [item.to_payload() for item in self.resolved_module_paths],
            "protected_source_hashes": [item.to_payload() for item in self.protected_source_hashes],
            "logger_enabled": self.logger_enabled, "logger_schema_version": self.logger_schema_version,
            "instrumentation_environment": [item.to_payload() for item in self.instrumentation_environment],
            "planned_pair_keys": list(self.planned_pair_keys), "attempted_pair_keys": list(self.attempted_pair_keys),
            "terminal_pair_keys": list(self.terminal_pair_keys), "failed_pair_keys": list(self.failed_pair_keys),
            "undispatched_pair_keys": list(self.undispatched_pair_keys), "planned_count": self.planned_count,
            "attempted_count": self.attempted_count, "terminal_count": self.terminal_count, "failed_count": self.failed_count,
            "undispatched_count": self.undispatched_count, "setup_count": self.setup_count, "measured_count": self.measured_count,
            "started_at_utc": _datetime_payload(self.started_at_utc), "finished_at_utc": _datetime_payload(self.finished_at_utc),
            "power_samples": [item.to_payload() for item in self.power_samples], "server_pid": self.server_pid,
            "client_pid": self.client_pid, "server_exit_code": self.server_exit_code, "client_exit_code": self.client_exit_code,
            "stop_reasons": list(self.stop_reasons), "cleanup_started": self.cleanup_started,
            "cleanup_complete": self.cleanup_complete, "listener_released": self.listener_released,
            "engine_staging_present": self.engine_staging_present, "engine_flush_complete": self.engine_flush_complete,
        }

    @classmethod
    def from_payload(cls, payload: object) -> Self:
        value = _exact_payload(payload, _EXECUTION_FIELDS, "ConditionExecution")
        values = dict(value)
        for field, parser in (
            ("resolved_module_paths", ResolvedModuleEvidence), ("protected_source_hashes", FileDigest),
            ("instrumentation_environment", EnvironmentEntry), ("power_samples", PowerSample),
        ):
            raw = values[field]
            if type(raw) is not list:
                raise TypeError(f"{field} must be a JSON array")
            values[field] = tuple(parser.from_payload(item) for item in raw)
        for field in ("planned_pair_keys", "attempted_pair_keys", "terminal_pair_keys", "failed_pair_keys", "undispatched_pair_keys", "stop_reasons"):
            raw = values[field]
            if type(raw) is not list:
                raise TypeError(f"{field} must be a JSON array")
            values[field] = tuple(raw)
        values["started_at_utc"] = _parse_utc(values["started_at_utc"], "started_at_utc")
        values["finished_at_utc"] = _parse_utc(values["finished_at_utc"], "finished_at_utc")
        return cls(**values)  # type: ignore[arg-type]

    @classmethod
    def from_json_bytes(cls, data: bytes) -> Self:
        return cls.from_payload(_json_payload(data, "ConditionExecution"))

    def to_json_bytes(self) -> bytes:
        return _canonical_bytes(self.to_payload())


@dataclass(frozen=True, slots=True)
class ConditionBundleManifest:
    schema_version: str
    study_id: str
    run_id: str
    block_index: int
    order_position: int
    condition: OverheadCondition
    preparation_manifest_sha256: str
    workload_sha256: str
    source_tree_sha256: str
    request_schema_version: str
    execution_schema_version: str
    files: tuple[FileDigest, ...]
    published_at_utc: datetime

    schema: ClassVar[str] = BUNDLE_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != self.schema:
            raise ValueError("incompatible bundle schema version")
        _safe_id(self.study_id, "study_id")
        _safe_id(self.run_id, "run_id")
        block, position = _block_position(self.block_index, self.order_position)
        object.__setattr__(self, "condition", OverheadCondition(self.condition))
        _bound_run_id(self.study_id, self.run_id, block, position, self.condition)
        for name in ("preparation_manifest_sha256", "workload_sha256", "source_tree_sha256"):
            _digest(getattr(self, name), name)
        if self.request_schema_version != REQUEST_SCHEMA_VERSION or self.execution_schema_version != EXECUTION_SCHEMA_VERSION:
            raise ValueError("bundle must bind the frozen request and execution schemas")
        object.__setattr__(self, "files", tuple(self.files))
        if not self.files or any(not isinstance(item, FileDigest) for item in self.files):
            raise ValueError("bundle must contain strict file digests")
        if tuple(sorted(self.files, key=lambda item: item.relative_path)) != self.files:
            raise ValueError("bundle file digests must be sorted")
        paths = {item.relative_path for item in self.files}
        if len(paths) != len(self.files):
            raise ValueError("bundle file paths must be unique")
        engine_paths = {path for path in paths if path.startswith("engine/")}
        if self.condition is OverheadCondition.C:
            if not set(C_ENGINE_ARTIFACT_PATHS) <= engine_paths:
                raise ValueError("condition C bundle lacks the required engine artifact subtree")
        elif engine_paths:
            raise ValueError("A/B bundles cannot contain placeholder engine artifacts")
        object.__setattr__(self, "published_at_utc", _utc_datetime(self.published_at_utc, "published_at_utc"))

    def to_payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version, "study_id": self.study_id, "run_id": self.run_id,
            "block_index": self.block_index, "order_position": self.order_position, "condition": self.condition.value,
            "preparation_manifest_sha256": self.preparation_manifest_sha256, "workload_sha256": self.workload_sha256,
            "source_tree_sha256": self.source_tree_sha256, "request_schema_version": self.request_schema_version,
            "execution_schema_version": self.execution_schema_version, "files": [item.to_payload() for item in self.files],
            "published_at_utc": _datetime_payload(self.published_at_utc),
        }

    @classmethod
    def from_payload(cls, payload: object) -> Self:
        value = _exact_payload(payload, _BUNDLE_FIELDS, "ConditionBundleManifest")
        files = value["files"]
        if type(files) is not list:
            raise TypeError("files must be a JSON array")
        values = dict(value)
        values["files"] = tuple(FileDigest.from_payload(item) for item in files)
        values["published_at_utc"] = _parse_utc(values["published_at_utc"], "published_at_utc")
        return cls(**values)  # type: ignore[arg-type]

    @classmethod
    def from_json_bytes(cls, data: bytes) -> Self:
        return cls.from_payload(_json_payload(data, "ConditionBundleManifest"))

    def to_json_bytes(self) -> bytes:
        return _canonical_bytes(self.to_payload())


class LifecycleState(str, Enum):
    PLANNED_NOT_STARTED = "PLANNED_NOT_STARTED"
    STARTED_NO_BUNDLE = "STARTED_NO_BUNDLE"
    BUNDLE_PUBLISHED = "BUNDLE_PUBLISHED"
    C_VALIDATED = "C_VALIDATED"


@dataclass(frozen=True, slots=True)
class LifecycleConditionRef:
    run_id: str
    block_index: int
    order_position: int
    condition: OverheadCondition
    state: LifecycleState
    condition_bundle: str | None
    condition_bundle_manifest_sha256: str | None
    c_validation_report: str | None
    c_validation_report_sha256: str | None

    def __post_init__(self) -> None:
        _safe_id(self.run_id, "run_id")
        _block_position(self.block_index, self.order_position)
        object.__setattr__(self, "condition", OverheadCondition(self.condition))
        object.__setattr__(self, "state", LifecycleState(self.state))
        artifact_values = (
            self.condition_bundle, self.condition_bundle_manifest_sha256,
            self.c_validation_report, self.c_validation_report_sha256,
        )
        if self.state in {LifecycleState.PLANNED_NOT_STARTED, LifecycleState.STARTED_NO_BUNDLE}:
            if any(value is not None for value in artifact_values):
                raise ValueError("incomplete lifecycle refs cannot carry published artifacts")
        elif self.state is LifecycleState.BUNDLE_PUBLISHED:
            if self.condition_bundle is None or self.condition_bundle_manifest_sha256 is None or any(value is not None for value in artifact_values[2:]):
                raise ValueError("bundle-published refs require only bundle evidence")
        else:
            if self.condition is not OverheadCondition.C or any(value is None for value in artifact_values):
                raise ValueError("C_VALIDATED requires all C artifacts")
        if self.condition_bundle is not None:
            object.__setattr__(self, "condition_bundle", _safe_relative_path(self.condition_bundle, "condition_bundle"))
        if self.condition_bundle_manifest_sha256 is not None:
            object.__setattr__(self, "condition_bundle_manifest_sha256", _digest(self.condition_bundle_manifest_sha256, "condition_bundle_manifest_sha256"))
        if self.c_validation_report is not None:
            object.__setattr__(self, "c_validation_report", _safe_relative_path(self.c_validation_report, "c_validation_report"))
        if self.c_validation_report_sha256 is not None:
            object.__setattr__(self, "c_validation_report_sha256", _digest(self.c_validation_report_sha256, "c_validation_report_sha256"))

    def to_payload(self) -> dict[str, object]:
        return {
            "run_id": self.run_id, "block_index": self.block_index, "order_position": self.order_position,
            "condition": self.condition.value, "state": self.state.value, "condition_bundle": self.condition_bundle,
            "condition_bundle_manifest_sha256": self.condition_bundle_manifest_sha256,
            "c_validation_report": self.c_validation_report,
            "c_validation_report_sha256": self.c_validation_report_sha256,
        }

    @classmethod
    def from_payload(cls, payload: object) -> Self:
        value = _exact_payload(payload, _LIFECYCLE_REF_FIELDS, "LifecycleConditionRef")
        return cls(**value)  # type: ignore[arg-type]


@dataclass(frozen=True, slots=True)
class LifecycleRecord:
    schema_version: str
    study_id: str
    preparation_manifest_sha256: str
    started_at_utc: datetime
    finished_at_utc: datetime
    lifecycle_outcome: str
    condition_runs: tuple[LifecycleConditionRef, ...]
    attempted_launches: int
    completed_launches: int
    cooldowns_completed: int
    retries: int
    replacements: int
    extra_blocks: int
    stop_reasons: tuple[str, ...]
    final_power_sample: PowerSample | None
    no_owned_processes: bool
    listener_released: bool
    deadline_exhausted: bool

    schema: ClassVar[str] = LIFECYCLE_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != self.schema:
            raise ValueError("incompatible lifecycle schema version")
        _safe_id(self.study_id, "study_id")
        _digest(self.preparation_manifest_sha256, "preparation_manifest_sha256")
        object.__setattr__(self, "started_at_utc", _utc_datetime(self.started_at_utc, "started_at_utc"))
        object.__setattr__(self, "finished_at_utc", _utc_datetime(self.finished_at_utc, "finished_at_utc"))
        if self.finished_at_utc < self.started_at_utc:
            raise ValueError("finished_at_utc cannot precede started_at_utc")
        if self.lifecycle_outcome not in {"COMPLETE", "STOPPED", "FAILED"}:
            raise ValueError("invalid lifecycle outcome")
        object.__setattr__(self, "condition_runs", tuple(self.condition_runs))
        if len(self.condition_runs) != 18 or any(not isinstance(ref, LifecycleConditionRef) for ref in self.condition_runs):
            raise ValueError("lifecycle records must retain exactly eighteen condition refs")
        self._validate_frozen_order()
        first_incomplete = next(
            (index for index, ref in enumerate(self.condition_runs) if not self._is_terminal_ref(ref)), 18
        )
        if any(
            ref.state is not LifecycleState.PLANNED_NOT_STARTED
            for ref in self.condition_runs[first_incomplete + 1:]
        ):
            raise ValueError("every lifecycle ref after a stop must be planned-not-started")
        attempted = sum(ref.state is not LifecycleState.PLANNED_NOT_STARTED for ref in self.condition_runs)
        completed = sum(ref.state in {LifecycleState.BUNDLE_PUBLISHED, LifecycleState.C_VALIDATED} for ref in self.condition_runs)
        for name in ("attempted_launches", "completed_launches", "cooldowns_completed", "retries", "replacements", "extra_blocks"):
            _integer(getattr(self, name), name, minimum=0)
        if self.attempted_launches != attempted or self.completed_launches != completed:
            raise ValueError("lifecycle launch counts must match lifecycle refs")
        if self.cooldowns_completed > min(completed, 17) or any(value != 0 for value in (self.retries, self.replacements, self.extra_blocks)):
            raise ValueError("lifecycle cannot contain retries, replacements, extra blocks, or excess cooldowns")
        if self.lifecycle_outcome == "COMPLETE":
            if first_incomplete != 18 or self.attempted_launches != 18 or self.completed_launches != 18 or self.cooldowns_completed != 17:
                raise ValueError("complete lifecycle must retain all completed launches and cooldowns")
            for ref in self.condition_runs:
                expected = LifecycleState.C_VALIDATED if ref.condition is OverheadCondition.C else LifecycleState.BUNDLE_PUBLISHED
                if ref.state is not expected:
                    raise ValueError("complete lifecycle has an invalid terminal state")
        object.__setattr__(self, "stop_reasons", tuple(self.stop_reasons))
        if tuple(sorted(self.stop_reasons)) != self.stop_reasons or len(set(self.stop_reasons)) != len(self.stop_reasons):
            raise ValueError("lifecycle stop_reasons must be sorted and unique")
        for reason in self.stop_reasons:
            _safe_id(reason, "stop reason")
        if self.lifecycle_outcome != "COMPLETE" and not self.stop_reasons:
            raise ValueError("stopped lifecycle must preserve a stop reason")
        if self.final_power_sample is not None and not isinstance(self.final_power_sample, PowerSample):
            raise TypeError("final_power_sample must be a PowerSample or null")
        _boolean(self.no_owned_processes, "no_owned_processes")
        _boolean(self.listener_released, "listener_released")
        _boolean(self.deadline_exhausted, "deadline_exhausted")

    def _validate_frozen_order(self) -> None:
        for index, ref in enumerate(self.condition_runs):
            block = index // 3 + 1
            position = index % 3 + 1
            condition = _ORDERS[block - 1][position - 1]
            expected_run_id = f"mei-oh-v1-{self.study_id}-b{block}-o{position}-{condition}"
            if (ref.block_index, ref.order_position, ref.condition.value, ref.run_id) != (block, position, condition, expected_run_id):
                raise ValueError("condition refs must match the frozen manifest order")

    @staticmethod
    def _is_terminal_ref(ref: LifecycleConditionRef) -> bool:
        expected = (
            LifecycleState.C_VALIDATED
            if ref.condition is OverheadCondition.C
            else LifecycleState.BUNDLE_PUBLISHED
        )
        return ref.state is expected

    def to_payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version, "study_id": self.study_id,
            "preparation_manifest_sha256": self.preparation_manifest_sha256,
            "started_at_utc": _datetime_payload(self.started_at_utc), "finished_at_utc": _datetime_payload(self.finished_at_utc),
            "lifecycle_outcome": self.lifecycle_outcome, "condition_runs": [ref.to_payload() for ref in self.condition_runs],
            "attempted_launches": self.attempted_launches, "completed_launches": self.completed_launches,
            "cooldowns_completed": self.cooldowns_completed, "retries": self.retries, "replacements": self.replacements,
            "extra_blocks": self.extra_blocks, "stop_reasons": list(self.stop_reasons),
            "final_power_sample": None if self.final_power_sample is None else self.final_power_sample.to_payload(),
            "no_owned_processes": self.no_owned_processes, "listener_released": self.listener_released,
            "deadline_exhausted": self.deadline_exhausted,
        }

    @classmethod
    def from_payload(cls, payload: object) -> Self:
        value = _exact_payload(payload, _LIFECYCLE_FIELDS, "LifecycleRecord")
        refs = value["condition_runs"]
        reasons = value["stop_reasons"]
        if type(refs) is not list or type(reasons) is not list:
            raise TypeError("condition_runs and stop_reasons must be JSON arrays")
        values = dict(value)
        values["condition_runs"] = tuple(LifecycleConditionRef.from_payload(item) for item in refs)
        values["stop_reasons"] = tuple(reasons)
        values["started_at_utc"] = _parse_utc(values["started_at_utc"], "started_at_utc")
        values["finished_at_utc"] = _parse_utc(values["finished_at_utc"], "finished_at_utc")
        if values["final_power_sample"] is not None:
            values["final_power_sample"] = PowerSample.from_payload(values["final_power_sample"])
        return cls(**values)  # type: ignore[arg-type]

    @classmethod
    def from_json_bytes(cls, data: bytes) -> Self:
        return cls.from_payload(_json_payload(data, "LifecycleRecord"))

    def to_json_bytes(self) -> bytes:
        return _canonical_bytes(self.to_payload())
