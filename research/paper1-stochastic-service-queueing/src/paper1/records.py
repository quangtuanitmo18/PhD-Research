"""Versioned, clock-safe normalized records for Paper 1 experiments."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from math import isfinite
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class RunStatus(str, Enum):
    PLANNED = "PLANNED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    ABORTED = "ABORTED"


class BackendKind(str, Enum):
    MLX = "MLX"
    VLLM = "VLLM"
    OPENAI_COMPATIBLE = "OPENAI_COMPATIBLE"


class GenerationMode(str, Enum):
    FIXED_LENGTH = "FIXED_LENGTH"
    NATURAL_EOS = "NATURAL_EOS"


class RequestStatus(str, Enum):
    COMPLETED = "COMPLETED"
    TIMED_OUT = "TIMED_OUT"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    CONNECTION_ERROR = "CONNECTION_ERROR"
    HTTP_ERROR = "HTTP_ERROR"
    FAILED = "FAILED"


class MetricQualification(str, Enum):
    CLIENT_ONLY = "CLIENT_ONLY"
    UNQUALIFIED_SERVER = "UNQUALIFIED_SERVER"
    QUALIFIED_SERVER = "QUALIFIED_SERVER"


def _validate_non_negative(name: str, value: float | None) -> None:
    if value is not None and (not isfinite(value) or value < 0):
        raise ValueError(f"{name} must be finite and non-negative")


@dataclass(frozen=True, slots=True)
class ServerTiming:
    """Nullable server-duration observations, never absolute server clock values."""

    queue_ms: float | None
    ttft_after_schedule_ms: float | None
    decode_ms: float | None
    service_ms: float | None
    total_ms: float | None
    tpot_ms: float | None
    source: str
    qualification: MetricQualification

    def __post_init__(self) -> None:
        for name in (
            "queue_ms",
            "ttft_after_schedule_ms",
            "decode_ms",
            "service_ms",
            "total_ms",
            "tpot_ms",
        ):
            _validate_non_negative(name, getattr(self, name))
        if not self.source:
            raise ValueError("source must not be empty")
        object.__setattr__(self, "qualification", MetricQualification(self.qualification))


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class RunRecord(_Record):
    schema_version: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    seed: int = Field(ge=0)
    run_status: RunStatus
    started_at: datetime
    finished_at: datetime | None = None
    backend_kind: BackendKind
    hardware_json: str = Field(min_length=1)
    os_version: str = Field(min_length=1)
    driver_version: str | None = None
    cuda_version: str | None = None
    power_thermal_settings_json: str = Field(min_length=1)
    model_name: str = Field(min_length=1)
    model_revision: str = Field(min_length=1)
    engine_version: str = Field(min_length=1)
    serving_config_json: str = Field(min_length=1)
    workload_generator_version: str = Field(min_length=1)
    workload_config_json: str = Field(min_length=1)
    warmup_policy_json: str = Field(min_length=1)
    measurement_window_start_at: datetime | None = None
    measurement_window_end_at: datetime | None = None
    arrival_process: str = Field(min_length=1)
    target_load: float = Field(ge=0)
    generation_mode: GenerationMode
    deadlines_ms: list[float] = Field(default_factory=list)
    logs_json: str = Field(min_length=1)
    checksums_json: str = Field(min_length=1)

    @field_validator(
        "started_at",
        "finished_at",
        "measurement_window_start_at",
        "measurement_window_end_at",
    )
    @classmethod
    def validate_utc_datetime(cls, value: datetime | None) -> datetime | None:
        if value is not None and (
            value.tzinfo is None or value.utcoffset() != timedelta(0)
        ):
            raise ValueError("timestamps must be UTC datetimes")
        return value

    @field_validator("deadlines_ms")
    @classmethod
    def validate_deadlines(cls, values: list[float]) -> list[float]:
        for value in values:
            _validate_non_negative("deadline", value)
        return values

    @model_validator(mode="after")
    def validate_time_ranges(self) -> Self:
        if self.finished_at is not None and self.finished_at < self.started_at:
            raise ValueError("finished_at must not precede started_at")
        if (
            self.measurement_window_start_at is not None
            and self.measurement_window_end_at is not None
            and self.measurement_window_end_at < self.measurement_window_start_at
        ):
            raise ValueError("measurement window end must not precede its start")
        return self


class RequestRecord(_Record):
    schema_version: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    request_id: str = Field(min_length=1)
    seed: int = Field(ge=0)
    workload_cell_id: str = Field(min_length=1)
    input_tokens: int | None = Field(default=None, ge=0)
    expected_input_tokens: int = Field(ge=0)
    output_tokens_max: int = Field(ge=0)
    deadline_ms: float = Field(ge=0)
    output_tokens_actual: int | None = Field(default=None, ge=0)
    offered_concurrency: int | None = Field(default=None, ge=0)
    admitted_concurrency: int | None = Field(default=None, ge=0)
    admitted_queue_length: int | None = Field(default=None, ge=0)
    request_status: RequestStatus
    finish_reason: str | None = None
    client_send_ns: int = Field(ge=0)
    client_first_token_ns: int | None = Field(default=None, ge=0)
    client_received_ns: int | None = Field(default=None, ge=0)
    client_ttft_ms: float | None = Field(default=None, ge=0)
    client_total_ms: float | None = Field(default=None, ge=0)
    client_deadline_met: bool | None = None
    server_queue_ms: float | None = Field(default=None, ge=0)
    server_service_ms: float | None = Field(default=None, ge=0)
    server_total_ms: float | None = Field(default=None, ge=0)
    server_deadline_met: bool | None = None
    server_ttft_after_schedule_ms: float | None = Field(default=None, ge=0)
    server_decode_ms: float | None = Field(default=None, ge=0)
    server_tpot_ms: float | None = Field(default=None, ge=0)
    metric_source: str = Field(min_length=1)
    metric_qualification: MetricQualification
    censored: bool = False
    error_type: str | None = None

    @model_validator(mode="after")
    def validate_actual_output(self) -> Self:
        if (
            self.request_status is RequestStatus.COMPLETED
            and self.output_tokens_actual is not None
            and self.output_tokens_actual > self.output_tokens_max
        ):
            raise ValueError("completed output_tokens_actual cannot exceed output_tokens_max")
        return self


class IterationRecord(_Record):
    schema_version: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    iteration_index: int = Field(ge=0)
    iteration_start_ns: int = Field(ge=0)
    iteration_end_ns: int | None = Field(default=None, ge=0)
    iteration_duration_ms: float | None = Field(default=None, ge=0)
    running_request_ids: list[str] = Field(default_factory=list)
    waiting_request_ids: list[str] = Field(default_factory=list)
    admitted_request_ids: list[str] = Field(default_factory=list)
    preempted_request_ids: list[str] = Field(default_factory=list)
    completed_request_ids: list[str] = Field(default_factory=list)
    running_request_count: int = Field(ge=0)
    waiting_request_count: int = Field(ge=0)
    admitted_request_count: int = Field(ge=0)
    preempted_request_count: int = Field(ge=0)
    completed_request_count: int = Field(ge=0)
    prefill_tokens: int | None = Field(default=None, ge=0)
    decode_tokens: int | None = Field(default=None, ge=0)
    batch_size: int | None = Field(default=None, ge=0)
    kv_cache_utilization: float | None = Field(default=None, ge=0)
    available_gpu_memory_bytes: int | None = Field(default=None, ge=0)
    available_cpu_memory_bytes: int | None = Field(default=None, ge=0)
    scheduler_event: str | None = None
    scheduler_phase: str | None = None

    @model_validator(mode="after")
    def validate_iteration_window(self) -> Self:
        if self.iteration_end_ns is not None and self.iteration_end_ns < self.iteration_start_ns:
            raise ValueError("iteration_end_ns must not precede iteration_start_ns")
        return self
