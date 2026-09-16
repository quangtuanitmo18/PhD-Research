"""Strict normalization for vLLM per-request timing metrics."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from math import isclose, isfinite
from numbers import Real

from paper1.records import MetricQualification, ServerTiming

_METRIC_SOURCE = "vllm.per_request_metrics"
_CORE_FIELDS = (
    "queue_time_ms",
    "time_to_first_token_ms",
    "generation_time_ms",
)
_SEQUENCE_COUNT_FIELDS = ("n", "num_sequences", "sequence_count")
_DECOMPOSITION_TOLERANCE_MS = 1e-9


@dataclass(frozen=True, slots=True)
class VllmCapabilityRecord:
    """Versioned evidence for the vLLM server-timing qualification gate.

    Per-request metrics overhead must be measured by paired metrics-on and
    metrics-off runs before E3; this record keeps that obligation visible.
    """

    vllm_version: str
    command_line_flags: tuple[str, ...]
    endpoint_type: str
    streaming_usage_enabled: bool
    usage_bearing_final_chunk_observed: bool
    required_timing_fields_observed: bool
    single_sequence: bool
    paired_metrics_overhead_test_required_before_e3: bool = True

    def __post_init__(self) -> None:
        if not self.vllm_version:
            raise ValueError("vllm_version must not be empty")
        if not self.endpoint_type:
            raise ValueError("endpoint_type must not be empty")

    @property
    def main_server_timing_qualified(self) -> bool:
        """Whether this configuration and response meet the main timing gate."""
        return (
            "--enable-per-request-metrics" in self.command_line_flags
            and "--no-enable-per-request-metrics" not in self.command_line_flags
            and "--disable-log-stats" not in self.command_line_flags
            and self.streaming_usage_enabled
            and self.usage_bearing_final_chunk_observed
            and self.required_timing_fields_observed
            and self.single_sequence
        )


def _valid_duration(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, Real):
        return None
    duration = float(value)
    if not isfinite(duration) or duration < 0:
        return None
    return duration


def _is_single_sequence(raw: Mapping[str, object]) -> bool:
    """Return whether optional request metadata identifies exactly one sequence."""
    for field in _SEQUENCE_COUNT_FIELDS:
        if field not in raw:
            continue
        value = raw[field]
        if isinstance(value, bool) or not isinstance(value, Real):
            return False
        if value != 1:
            return False
    return True


def _all_core_fields_observed(raw: Mapping[str, object]) -> bool:
    return all(name in raw and _valid_duration(raw[name]) is not None for name in _CORE_FIELDS)


def build_vllm_capability_record(
    *,
    vllm_version: str,
    command_line_flags: Iterable[str],
    endpoint_type: str,
    streaming_usage_enabled: bool,
    usage_bearing_final_chunk_observed: bool,
    raw_metrics: Mapping[str, object],
) -> VllmCapabilityRecord:
    """Capture exact vLLM evidence without transforming the raw metric map.

    The caller records the installed vLLM version and invoked command-line flags.
    A version whose field semantics differ from this parser remains unqualified
    until it has a dedicated parser and tests.
    """
    return VllmCapabilityRecord(
        vllm_version=vllm_version,
        command_line_flags=tuple(command_line_flags),
        endpoint_type=endpoint_type,
        streaming_usage_enabled=streaming_usage_enabled,
        usage_bearing_final_chunk_observed=usage_bearing_final_chunk_observed,
        required_timing_fields_observed=_all_core_fields_observed(raw_metrics),
        single_sequence=_is_single_sequence(raw_metrics),
    )


def parse_vllm_metrics(raw: Mapping[str, object]) -> ServerTiming:
    """Return only validated vLLM durations; raw metrics remain upstream for audit."""
    values = {name: _valid_duration(raw.get(name)) for name in _CORE_FIELDS}
    queue_ms = values["queue_time_ms"]
    ttft_ms = values["time_to_first_token_ms"]
    decode_ms = values["generation_time_ms"]

    has_invalid_core_value = any(
        name in raw and value is None for name, value in values.items()
    )
    if has_invalid_core_value or not _is_single_sequence(raw):
        qualification = MetricQualification.UNQUALIFIED_SERVER
    elif any(name not in raw for name in _CORE_FIELDS):
        qualification = MetricQualification.CLIENT_ONLY
    else:
        qualification = MetricQualification.QUALIFIED_SERVER

    service_ms = None
    total_ms = None
    if ttft_ms is not None and decode_ms is not None:
        service_ms = ttft_ms + decode_ms
    if queue_ms is not None and service_ms is not None:
        total_ms = queue_ms + service_ms

    return ServerTiming(
        queue_ms=queue_ms,
        ttft_after_schedule_ms=ttft_ms,
        decode_ms=decode_ms,
        service_ms=service_ms,
        total_ms=total_ms,
        tpot_ms=_valid_duration(raw.get("mean_itl_ms")),
        source=_METRIC_SOURCE,
        qualification=qualification,
    )


def qualify_server_timing(timing: ServerTiming) -> MetricQualification:
    """Return the parser's qualification after checking its core decomposition."""
    if timing.qualification is not MetricQualification.QUALIFIED_SERVER:
        return timing.qualification
    if timing.source != _METRIC_SOURCE:
        return MetricQualification.UNQUALIFIED_SERVER
    if (
        timing.queue_ms is None
        or timing.ttft_after_schedule_ms is None
        or timing.decode_ms is None
        or timing.service_ms is None
        or timing.total_ms is None
    ):
        return MetricQualification.CLIENT_ONLY
    if not isclose(
        timing.service_ms,
        timing.ttft_after_schedule_ms + timing.decode_ms,
        rel_tol=0.0,
        abs_tol=_DECOMPOSITION_TOLERANCE_MS,
    ):
        return MetricQualification.UNQUALIFIED_SERVER
    if not isclose(
        timing.total_ms,
        timing.queue_ms + timing.service_ms,
        rel_tol=0.0,
        abs_tol=_DECOMPOSITION_TOLERANCE_MS,
    ):
        return MetricQualification.UNQUALIFIED_SERVER
    return MetricQualification.QUALIFIED_SERVER
