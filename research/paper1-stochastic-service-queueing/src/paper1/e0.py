"""E0 instrumentation qualification for Paper 1 experiment backends."""

from __future__ import annotations

import asyncio
import hashlib
import json
import tempfile
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pyarrow.parquet as pq

from paper1.artifacts import sha256_file
from paper1.backends import BackendResult, InferenceBackend
from paper1.json_evidence import canonical_json_object, strict_json_loads
from paper1.latency import validate_request_timing
from paper1.protocol import ProtocolSnapshot, load_protocol_snapshot
from paper1.records import (
    BackendKind,
    GenerationMode,
    MetricQualification,
    RequestStatus,
    RunRecord,
    RunStatus,
)
from paper1.runner import run_open_loop
from paper1.storage import write_run_bundle
from paper1.telemetry import VllmCapabilityRecord, build_vllm_capability_record
from paper1.workload import RequestSpec, ScheduledRequest, poisson_schedule

_SCHEMA_VERSION = "1.0.0"
_WORKLOAD_CELL_ID = "E0_SMOKE"
_PROMPT = "Reply with the number one."
_OUTPUT_TOKENS_MAX = 16
_TEMPERATURE = 0.0
_DEADLINE_MS = 1_000.0
_NON_CONCRETE_VERSION_VALUES = frozenset(
    {"unknown", "unavailable", "not-installed", "latest", "main", "master", "dev", "development"}
)
_SECRET_KEYS = frozenset(
    {"api_key", "access_token", "auth_token", "secret", "password", "authorization"}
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


@dataclass(frozen=True, slots=True)
class E0Config:
    """Inputs and evidence sources for one E0 qualification run."""

    backend: InferenceBackend
    backend_kind: BackendKind
    model: str
    protocol_path: Path
    output_root: Path
    seed: int
    request_count: int = 20
    models_probe: Callable[[], Sequence[str]] = field(default=lambda: ())
    run_id: str = field(default_factory=lambda: f"e0-{uuid.uuid4().hex}")
    vllm_version: str | None = None
    vllm_command_line_flags: tuple[str, ...] = ()
    vllm_parser_identifier: str = "vllm-per-request-metrics-v1"
    vllm_version_compatibility_verified: bool = False
    environment: EnvironmentEvidence | None = None


@dataclass(frozen=True, slots=True)
class EnvironmentEvidence:
    """Explicit, non-secret run environment evidence captured before finalization."""

    model_revision: str
    hardware_json: str
    os_version: str
    driver_version: str | None
    cuda_version: str | None
    power_thermal_settings_json: str
    engine_version: str
    serving_config_json: str
    raw_captures: dict[str, str]


@dataclass(frozen=True, slots=True)
class QualificationReport:
    """Human-readable E0 result; a final bundle exists only after successful preflight."""

    status: str
    reasons: tuple[str, ...]
    run_id: str
    run_dir: Path | None
    attempted_requests: int
    capability: VllmCapabilityRecord | None = None


class _CapturingBackend:
    """Keep normalized backend results available for E0 evidence checks."""

    def __init__(self, backend: InferenceBackend) -> None:
        self._backend = backend
        self.results: dict[str, BackendResult] = {}

    async def generate(self, spec: RequestSpec) -> BackendResult:
        result = await self._backend.generate(spec)
        self.results[spec.request_id] = result
        return result


def run_e0(config: E0Config) -> QualificationReport:
    """Run the E0 preflight, sanity request, burst, and immutable artifact checks."""

    return asyncio.run(_run_e0(config))


async def _run_e0(config: E0Config) -> QualificationReport:
    try:
        config = replace(config, environment=canonicalize_environment_evidence(config.environment))
    except ValueError:
        return QualificationReport(
            status="FAILED",
            reasons=("environment JSON evidence is invalid",),
            run_id=config.run_id,
            run_dir=None,
            attempted_requests=0,
        )
    protocol, reasons = _preflight(config)
    if reasons:
        return QualificationReport(
            status="FAILED",
            reasons=tuple(reasons),
            run_id=config.run_id,
            run_dir=None,
            attempted_requests=0,
        )
    assert protocol is not None

    started_at = datetime.now(UTC)
    backend = _CapturingBackend(config.backend)
    sanity_spec = _request_spec(config.run_id, "sanity")
    sanity_rows = await run_open_loop(
        [ScheduledRequest(sanity_spec, 0.0)],
        backend,
        config.run_id,
        config.seed,
        workload_cell_id=_WORKLOAD_CELL_ID,
    )
    burst_specs = [_request_spec(config.run_id, f"burst-{index}") for index in range(config.request_count - 1)]
    burst_offsets = poisson_schedule(100.0, len(burst_specs), config.seed)
    measurement_window_start_at = datetime.now(UTC)
    burst_rows = await run_open_loop(
        [ScheduledRequest(spec, offset) for spec, offset in zip(burst_specs, burst_offsets)],
        backend,
        config.run_id,
        config.seed,
        workload_cell_id=_WORKLOAD_CELL_ID,
    )
    finished_at = datetime.now(UTC)
    rows = [*sanity_rows, *burst_rows]
    measurement_window_end_at = measurement_window_start_at + timedelta(
        seconds=burst_offsets[-1]
    )

    capability = _vllm_capability(config, backend.results.get(sanity_spec.request_id))
    reasons.extend(_validate_rows(rows, config))
    if config.backend_kind is BackendKind.VLLM and not _vllm_rows_qualified(rows, capability):
        reasons.append("qualified server timing")
    if not reasons:
        reasons.extend(
            _verify_bundle(
                config,
                protocol,
                rows,
                started_at,
                measurement_window_start_at,
                measurement_window_end_at,
                finished_at,
                capability,
            )
        )
    else:
        reasons.extend(
            _write_bundle_for_failed_qualification(
                config,
                protocol,
                rows,
                started_at,
                measurement_window_start_at,
                measurement_window_end_at,
                finished_at,
                capability,
            )
        )

    run_dir = config.output_root / config.run_id
    if not run_dir.exists():
        return QualificationReport(
            status="FAILED",
            reasons=tuple(dict.fromkeys([*reasons, "immutable bundle was not written"])),
            run_id=config.run_id,
            run_dir=None,
            attempted_requests=len(rows),
            capability=capability,
        )

    if config.backend_kind is BackendKind.MLX and not reasons:
        reasons.append("server queue/service telemetry is unavailable on MLX pilots")
        status = "PILOT_ONLY"
    elif config.backend_kind is BackendKind.VLLM and not reasons:
        status = "QUALIFIED_MAIN"
    else:
        status = "FAILED"
    return QualificationReport(
        status=status,
        reasons=tuple(dict.fromkeys(reasons)),
        run_id=config.run_id,
        run_dir=run_dir,
        attempted_requests=len(rows),
        capability=capability,
    )


def _preflight(config: E0Config) -> tuple[ProtocolSnapshot | None, list[str]]:
    reasons: list[str] = []
    if not config.model.strip():
        reasons.append("model identifier must be concrete")
    if config.request_count < 2:
        reasons.append("request_count must include a sanity request and burst")
    if config.seed < 0:
        reasons.append("seed must be non-negative")
    reasons.extend(_validate_environment_evidence(config))
    if (
        not config.run_id.strip()
        or Path(config.run_id).name != config.run_id
        or config.run_id in {".", ".."}
    ):
        reasons.append("run ID must be a unique filename")
    protocol: ProtocolSnapshot | None = None
    if not config.protocol_path.is_file():
        reasons.append("protocol file is required")
    else:
        try:
            protocol = load_protocol_snapshot(config.protocol_path)
        except Exception as exc:  # noqa: BLE001 - invalid protocol blocks data collection
            reasons.append(f"protocol file is invalid ({type(exc).__name__})")
    try:
        available_models = tuple(config.models_probe())
    except Exception as exc:  # noqa: BLE001 - endpoint availability is E0 evidence
        reasons.append(f"/models endpoint is unavailable ({type(exc).__name__})")
    else:
        if config.model not in available_models:
            reasons.append("model identifier is not available from /models")
    final_dir = config.output_root / config.run_id
    if final_dir.exists() or final_dir.is_symlink():
        reasons.append("final destination must be empty")
    try:
        config.output_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".e0-preflight-", dir=config.output_root):
            pass
    except OSError as exc:
        reasons.append(f"staging directory is not writable ({type(exc).__name__})")
    return protocol, reasons


def _request_spec(run_id: str, suffix: str) -> RequestSpec:
    return RequestSpec(
        request_id=f"{run_id}-{suffix}",
        prompt=_PROMPT,
        expected_input_tokens=4,
        output_tokens_max=_OUTPUT_TOKENS_MAX,
        generation_mode=GenerationMode.NATURAL_EOS,
        temperature=_TEMPERATURE,
        deadline_ms=_DEADLINE_MS,
    )


def _vllm_capability(
    config: E0Config,
    probe: BackendResult | None,
) -> VllmCapabilityRecord | None:
    if config.backend_kind is not BackendKind.VLLM:
        return None
    raw_metrics: Mapping[str, object] = {} if probe is None else probe.raw_metrics
    return build_vllm_capability_record(
        vllm_version=config.vllm_version or "unavailable",
        command_line_flags=config.vllm_command_line_flags,
        endpoint_type="openai.chat.completions",
        streaming_usage_enabled=True,
        usage_bearing_final_chunk_observed=(
            probe is not None
            and probe.request_status is RequestStatus.COMPLETED
            and not probe.censored
            and probe.input_tokens is not None
            and probe.output_tokens_actual is not None
        ),
        raw_metrics=raw_metrics,
        parser_identifier=config.vllm_parser_identifier,
        version_compatibility_verified=config.vllm_version_compatibility_verified,
    )


def _validate_rows(rows: Sequence[object], config: E0Config) -> list[str]:
    reasons: list[str] = []
    if len(rows) != config.request_count:
        reasons.append("request cardinality")
        return reasons
    completed_requests = 0
    for row in rows:
        if not hasattr(row, "request_status"):
            reasons.append("request records are malformed")
            break
        if row.client_received_ns is None:
            reasons.append("client receive timestamp")
        reasons.extend(validate_request_timing(row))
        if row.request_status.value == "COMPLETED":
            completed_requests += 1
            if row.input_tokens is None or row.output_tokens_actual is None:
                reasons.append("token usage")
    if completed_requests == 0:
        reasons.append("token usage")
    return list(dict.fromkeys(reasons))


def _vllm_rows_qualified(
    rows: Sequence[object], capability: VllmCapabilityRecord | None
) -> bool:
    return bool(capability and capability.main_server_timing_qualified) and all(
        row.metric_qualification is MetricQualification.QUALIFIED_SERVER
        for row in rows
        if row.request_status.value == "COMPLETED"
    )


def _run_record(
    config: E0Config,
    protocol: ProtocolSnapshot,
    *,
    run_status: RunStatus,
    started_at: datetime,
    measurement_window_start_at: datetime,
    measurement_window_end_at: datetime,
    finished_at: datetime,
    capability: VllmCapabilityRecord | None,
) -> RunRecord:
    assert config.environment is not None
    serving_settings = _parse_nonempty_json_object(config.environment.serving_config_json)
    assert serving_settings is not None
    serving_config: dict[str, object] = {
        "backend": config.backend_kind.value,
        "settings": serving_settings,
    }
    if capability is not None:
        serving_config["vllm_capability"] = asdict(capability)
    return RunRecord(
        schema_version=_SCHEMA_VERSION,
        run_id=config.run_id,
        seed=config.seed,
        run_status=run_status,
        started_at=started_at,
        finished_at=finished_at,
        backend_kind=config.backend_kind,
        hardware_json=config.environment.hardware_json,
        os_version=config.environment.os_version,
        driver_version=config.environment.driver_version,
        cuda_version=config.environment.cuda_version,
        power_thermal_settings_json=config.environment.power_thermal_settings_json,
        model_name=config.model,
        model_revision=config.environment.model_revision,
        engine_version=config.environment.engine_version,
        serving_config_json=json.dumps(serving_config, sort_keys=True, separators=(",", ":")),
        workload_generator_version="paper1-e0-v1",
        workload_config_json=json.dumps(
            {
                "phase": "E0",
                "request_count": config.request_count,
                "protocol": protocol.config.schema_version,
                "protocol_digest": protocol.digest,
            },
            sort_keys=True,
        ),
        warmup_policy_json='{"kind":"none"}',
        measurement_window_start_at=measurement_window_start_at,
        measurement_window_end_at=measurement_window_end_at,
        arrival_process="open_loop_smoke_burst",
        target_load=0.0,
        generation_mode=GenerationMode.NATURAL_EOS,
        deadlines_ms=[_DEADLINE_MS],
        logs_json=json.dumps(config.environment.raw_captures, sort_keys=True, separators=(",", ":")),
        checksums_json=json.dumps(
            {
                key: hashlib.sha256(value.encode("utf-8")).hexdigest()
                for key, value in sorted(config.environment.raw_captures.items())
            },
            sort_keys=True,
            separators=(",", ":"),
        ),
    )


def _write_bundle(
    config: E0Config,
    protocol: ProtocolSnapshot,
    rows: Sequence[object],
    started_at: datetime,
    measurement_window_start_at: datetime,
    measurement_window_end_at: datetime,
    finished_at: datetime,
    capability: VllmCapabilityRecord | None,
    *,
    run_status: RunStatus,
) -> None:
    write_run_bundle(
        config.output_root / config.run_id,
        _run_record(
            config,
            protocol,
            run_status=run_status,
            started_at=started_at,
            measurement_window_start_at=measurement_window_start_at,
            measurement_window_end_at=measurement_window_end_at,
            finished_at=finished_at,
            capability=capability,
        ),
        rows,
        [],
    )


def _verify_bundle(
    config: E0Config,
    protocol: ProtocolSnapshot,
    rows: Sequence[object],
    started_at: datetime,
    measurement_window_start_at: datetime,
    measurement_window_end_at: datetime,
    finished_at: datetime,
    capability: VllmCapabilityRecord | None,
) -> list[str]:
    try:
        _write_bundle(
            config,
            protocol,
            rows,
            started_at,
            measurement_window_start_at,
            measurement_window_end_at,
            finished_at,
            capability,
            run_status=RunStatus.COMPLETED,
        )
        run_dir = config.output_root / config.run_id
        manifest = json.loads((run_dir / "manifest.json").read_text())
        request_table = pq.read_table(run_dir / "requests.parquet")
        if request_table.num_rows != config.request_count:
            return ["Parquet request cardinality"]
        if manifest.get("parquet_files", {}).get("requests.parquet", {}).get("row_count") != config.request_count:
            return ["manifest request cardinality"]
        expected_checksums = {
            path.name: sha256_file(path)
            for path in (run_dir / "run.parquet", run_dir / "requests.parquet", run_dir / "iterations.parquet")
        }
        observed_checksums = {
            name: digest
            for digest, name in (
                line.split("  ", maxsplit=1)
                for line in (run_dir / "SHA256SUMS").read_text().splitlines()
            )
        }
        if expected_checksums != observed_checksums:
            return ["bundle checksums"]
    except Exception as exc:  # noqa: BLE001 - artifact validation must fail closed
        return [f"Parquet round-trip or manifest validation failed ({type(exc).__name__})"]
    return []


def _write_bundle_for_failed_qualification(
    config: E0Config,
    protocol: ProtocolSnapshot,
    rows: Sequence[object],
    started_at: datetime,
    measurement_window_start_at: datetime,
    measurement_window_end_at: datetime,
    finished_at: datetime,
    capability: VllmCapabilityRecord | None,
) -> list[str]:
    try:
        _write_bundle(
            config,
            protocol,
            rows,
            started_at,
            measurement_window_start_at,
            measurement_window_end_at,
            finished_at,
            capability,
            run_status=RunStatus.FAILED,
        )
    except Exception as exc:  # noqa: BLE001 - preserve an explicit failed qualification reason
        return [f"failed qualification bundle could not be written ({type(exc).__name__})"]
    return []


def _validate_environment_evidence(config: E0Config) -> list[str]:
    environment = config.environment
    if environment is None:
        return ["environment evidence is required"]
    reasons: list[str] = []
    if (
        not _is_concrete_version(environment.model_revision)
        or environment.model_revision.strip().casefold() == config.model.strip().casefold()
    ):
        reasons.append("model revision must be immutable evidence")
    if not environment.os_version.strip() or not _is_concrete_version(environment.engine_version):
        reasons.append("environment version evidence is invalid")
    schema = _BACKEND_ENVIRONMENT_SCHEMAS[config.backend_kind]
    structured_values = (
        (environment.hardware_json, schema["hardware"]),
        (environment.power_thermal_settings_json, schema["power"]),
        (environment.serving_config_json, schema["serving"]),
    )
    if any(not _matches_structured_evidence(value, required_keys) for value, required_keys in structured_values):
        reasons.append("environment JSON evidence is invalid")
    if not _matches_raw_captures(environment.raw_captures, schema["captures"]):
        reasons.append("environment capture evidence is invalid")
    if any(
        _contains_secret_key(_parse_nonempty_json_object(value))
        or _contains_sensitive_value(_parse_nonempty_json_object(value))
        for value, _required_keys in structured_values
    ) or _contains_sensitive_value(
        (
            environment.model_revision,
            environment.os_version,
            environment.driver_version,
            environment.cuda_version,
            environment.engine_version,
            environment.raw_captures,
        )
    ):
        reasons.append("environment evidence contains prohibited key")
    if config.backend_kind is BackendKind.VLLM and (
        not _is_concrete_version(environment.driver_version)
        or not _is_concrete_version(environment.cuda_version)
        or not _is_concrete_version(config.vllm_version)
        or environment.engine_version != config.vllm_version
    ):
        reasons.append("vLLM environment evidence is invalid")
    return reasons


def canonicalize_environment_evidence(environment: EnvironmentEvidence | None) -> EnvironmentEvidence | None:
    """Reject duplicate JSON keys and retain canonical structured evidence only."""

    if environment is None:
        return None
    return replace(
        environment,
        hardware_json=canonical_json_object(environment.hardware_json, require_nonempty=True),
        power_thermal_settings_json=canonical_json_object(
            environment.power_thermal_settings_json, require_nonempty=True
        ),
        serving_config_json=canonical_json_object(environment.serving_config_json, require_nonempty=True),
    )


def _parse_nonempty_json_object(value: str) -> dict[str, object] | None:
    try:
        payload = strict_json_loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    return payload if type(payload) is dict and payload else None


def _contains_secret_key(value: object) -> bool:
    if isinstance(value, Mapping):
        return any(
            (isinstance(key, str) and key.casefold() in _SECRET_KEYS)
            or _contains_secret_key(item)
            for key, item in value.items()
        )
    if isinstance(value, list):
        return any(_contains_secret_key(item) for item in value)
    return False


def _matches_structured_evidence(value: str, required_keys: tuple[str, ...]) -> bool:
    payload = _parse_nonempty_json_object(value)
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
            _contains_secret_key(key) or _contains_sensitive_value(item)
            for key, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(_contains_sensitive_value(item) for item in value)
    return False


def _is_concrete_version(value: str | None) -> bool:
    return bool(value and value.strip() and value.strip().casefold() not in _NON_CONCRETE_VERSION_VALUES)
