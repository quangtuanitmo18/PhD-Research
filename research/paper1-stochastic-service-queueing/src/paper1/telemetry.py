"""Strict normalization for vLLM per-request timing metrics."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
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
_PARSER_IDENTIFIER = "vllm-per-request-metrics-v1"
_UNKNOWN_VLLM_VERSIONS = frozenset({"unknown", "unavailable", "not-installed"})
_EVIDENCE_BOOLEAN_FIELDS = (
    "streaming_usage_enabled",
    "usage_bearing_final_chunk_observed",
    "required_timing_fields_observed",
    "single_sequence",
    "paired_metrics_overhead_test_required_before_e3",
    "version_compatibility_verified",
)
_TIMING_FIELDS = (
    "queue_ms",
    "ttft_after_schedule_ms",
    "decode_ms",
    "service_ms",
    "total_ms",
    "tpot_ms",
)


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
    parser_identifier: str = _PARSER_IDENTIFIER
    version_compatibility_verified: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.vllm_version, str) or not self.vllm_version:
            raise ValueError("vllm_version must not be empty")
        if not isinstance(self.endpoint_type, str) or not self.endpoint_type:
            raise ValueError("endpoint_type must not be empty")
        if not isinstance(self.parser_identifier, str) or not self.parser_identifier:
            raise ValueError("parser_identifier must not be empty")
        for field in _EVIDENCE_BOOLEAN_FIELDS:
            if type(getattr(self, field)) is not bool:
                raise ValueError(f"{field} must be a bool")

    @property
    def has_exact_vllm_version(self) -> bool:
        """Whether the recorded version is not an empty or placeholder value."""
        normalized_version = self.vllm_version.strip().lower()
        return bool(normalized_version) and normalized_version not in _UNKNOWN_VLLM_VERSIONS

    @property
    def main_server_timing_qualified(self) -> bool:
        """Whether this configuration and response meet the main timing gate."""
        return (
            self.has_exact_vllm_version
            and self.parser_identifier == _PARSER_IDENTIFIER
            and "--enable-per-request-metrics" in self.command_line_flags
            and "--no-enable-per-request-metrics" not in self.command_line_flags
            and "--disable-log-stats" not in self.command_line_flags
            and self.streaming_usage_enabled is True
            and self.usage_bearing_final_chunk_observed is True
            and self.required_timing_fields_observed is True
            and self.single_sequence is True
            and self.version_compatibility_verified is True
        )


def _valid_duration(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, Real):
        return None
    try:
        duration = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not isfinite(duration) or duration < 0:
        return None
    return duration


def _derived_duration(left: float | None, right: float | None) -> float | None:
    if left is None or right is None:
        return None
    return _valid_duration(left + right)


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
    parser_identifier: str = _PARSER_IDENTIFIER,
    version_compatibility_verified: bool = False,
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
        parser_identifier=parser_identifier,
        version_compatibility_verified=version_compatibility_verified,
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
    provisional_qualification = MetricQualification.CLIENT_ONLY
    if has_invalid_core_value or not _is_single_sequence(raw):
        provisional_qualification = MetricQualification.UNQUALIFIED_SERVER

    service_ms = _derived_duration(ttft_ms, decode_ms)
    total_ms = _derived_duration(queue_ms, service_ms)
    provisional = ServerTiming(
        queue_ms=queue_ms,
        ttft_after_schedule_ms=ttft_ms,
        decode_ms=decode_ms,
        service_ms=service_ms,
        total_ms=total_ms,
        tpot_ms=_valid_duration(raw.get("mean_itl_ms")),
        source=_METRIC_SOURCE,
        qualification=provisional_qualification,
    )
    return replace(provisional, qualification=qualify_server_timing(provisional))


def qualify_server_timing(timing: ServerTiming) -> MetricQualification:
    """Independently qualify vLLM timing values, never trusting embedded status."""
    if timing.source != _METRIC_SOURCE:
        return MetricQualification.UNQUALIFIED_SERVER
    values = {field: _valid_duration(getattr(timing, field)) for field in _TIMING_FIELDS}
    has_invalid_value = any(
        getattr(timing, field) is not None and value is None
        for field, value in values.items()
    )
    if has_invalid_value:
        return MetricQualification.UNQUALIFIED_SERVER

    queue_ms = values["queue_ms"]
    ttft_ms = values["ttft_after_schedule_ms"]
    decode_ms = values["decode_ms"]
    service_ms = values["service_ms"]
    total_ms = values["total_ms"]
    if queue_ms is None or ttft_ms is None or decode_ms is None:
        if timing.qualification is MetricQualification.UNQUALIFIED_SERVER:
            return MetricQualification.UNQUALIFIED_SERVER
        return MetricQualification.CLIENT_ONLY
    if service_ms is None or total_ms is None:
        return MetricQualification.UNQUALIFIED_SERVER
    if not isclose(
        service_ms,
        ttft_ms + decode_ms,
        rel_tol=0.0,
        abs_tol=_DECOMPOSITION_TOLERANCE_MS,
    ):
        return MetricQualification.UNQUALIFIED_SERVER
    if not isclose(
        total_ms,
        queue_ms + service_ms,
        rel_tol=0.0,
        abs_tol=_DECOMPOSITION_TOLERANCE_MS,
    ):
        return MetricQualification.UNQUALIFIED_SERVER
    if timing.qualification is MetricQualification.UNQUALIFIED_SERVER:
        return MetricQualification.UNQUALIFIED_SERVER
    return MetricQualification.QUALIFIED_SERVER
