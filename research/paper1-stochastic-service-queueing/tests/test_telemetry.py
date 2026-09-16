"""Tests for strict vLLM per-request timing normalization."""

import pytest

from paper1.records import MetricQualification, ServerTiming
from paper1.telemetry import (
    build_vllm_capability_record,
    parse_vllm_metrics,
    qualify_server_timing,
)


def test_vllm_metrics_define_w_s_and_t() -> None:
    timing = parse_vllm_metrics(
        {
            "queue_time_ms": 3.0,
            "time_to_first_token_ms": 20.0,
            "generation_time_ms": 70.0,
            "mean_itl_ms": 7.0,
        }
    )

    assert timing.queue_ms == 3.0
    assert timing.service_ms == 90.0
    assert timing.total_ms == 93.0
    assert qualify_server_timing(timing).value == "QUALIFIED_SERVER"


def test_missing_queue_time_is_client_only() -> None:
    timing = parse_vllm_metrics({"time_to_first_token_ms": 20.0})

    assert qualify_server_timing(timing).value == "CLIENT_ONLY"


def test_invalid_core_field_is_unqualified_even_if_another_field_is_missing() -> None:
    timing = parse_vllm_metrics(
        {
            "queue_time_ms": True,
            "time_to_first_token_ms": 20.0,
        }
    )

    assert timing.queue_ms is None
    assert timing.service_ms is None
    assert timing.total_ms is None
    assert qualify_server_timing(timing) is MetricQualification.UNQUALIFIED_SERVER


def test_mean_itl_is_observed_but_never_synthesizes_missing_decode_time() -> None:
    timing = parse_vllm_metrics(
        {
            "queue_time_ms": 3.0,
            "time_to_first_token_ms": 20.0,
            "mean_itl_ms": 7.0,
        }
    )

    assert timing.decode_ms is None
    assert timing.service_ms is None
    assert timing.total_ms is None
    assert timing.tpot_ms == 7.0
    assert qualify_server_timing(timing) is MetricQualification.CLIENT_ONLY


def test_explicit_multi_sequence_metrics_are_unqualified() -> None:
    timing = parse_vllm_metrics(
        {
            "queue_time_ms": 3.0,
            "time_to_first_token_ms": 20.0,
            "generation_time_ms": 70.0,
            "n": 2,
        }
    )

    assert qualify_server_timing(timing) is MetricQualification.UNQUALIFIED_SERVER


def test_any_conflicting_multi_sequence_metadata_is_unqualified() -> None:
    timing = parse_vllm_metrics(
        {
            "queue_time_ms": 3.0,
            "time_to_first_token_ms": 20.0,
            "generation_time_ms": 70.0,
            "n": 1,
            "sequence_count": 2,
        }
    )

    assert qualify_server_timing(timing) is MetricQualification.UNQUALIFIED_SERVER


def test_qualification_rejects_an_inconsistent_server_decomposition() -> None:
    timing = ServerTiming(
        queue_ms=3.0,
        ttft_after_schedule_ms=20.0,
        decode_ms=70.0,
        service_ms=89.0,
        total_ms=93.0,
        tpot_ms=None,
        source="vllm.per_request_metrics",
        qualification=MetricQualification.QUALIFIED_SERVER,
    )

    assert qualify_server_timing(timing) is MetricQualification.UNQUALIFIED_SERVER


def test_capability_record_captures_the_main_vllm_qualification_gate() -> None:
    raw_metrics = {
        "queue_time_ms": 3.0,
        "time_to_first_token_ms": 20.0,
        "generation_time_ms": 70.0,
    }

    capability = build_vllm_capability_record(
        vllm_version="0.25.0",
        command_line_flags=("--enable-per-request-metrics",),
        endpoint_type="/v1/chat/completions",
        streaming_usage_enabled=True,
        usage_bearing_final_chunk_observed=True,
        raw_metrics=raw_metrics,
    )

    assert capability.vllm_version == "0.25.0"
    assert capability.command_line_flags == ("--enable-per-request-metrics",)
    assert capability.endpoint_type == "/v1/chat/completions"
    assert capability.streaming_usage_enabled is True
    assert capability.usage_bearing_final_chunk_observed is True
    assert capability.required_timing_fields_observed is True
    assert capability.main_server_timing_qualified is True
    assert capability.paired_metrics_overhead_test_required_before_e3 is True


def test_capability_rejects_missing_metrics_flag_or_usage_final_chunk() -> None:
    raw_metrics = {
        "queue_time_ms": 3.0,
        "time_to_first_token_ms": 20.0,
        "generation_time_ms": 70.0,
    }

    missing_flag = build_vllm_capability_record(
        vllm_version="0.25.0",
        command_line_flags=(),
        endpoint_type="/v1/chat/completions",
        streaming_usage_enabled=True,
        usage_bearing_final_chunk_observed=True,
        raw_metrics=raw_metrics,
    )
    missing_final_usage_chunk = build_vllm_capability_record(
        vllm_version="0.25.0",
        command_line_flags=("--enable-per-request-metrics",),
        endpoint_type="/v1/chat/completions",
        streaming_usage_enabled=True,
        usage_bearing_final_chunk_observed=False,
        raw_metrics=raw_metrics,
    )

    assert missing_flag.main_server_timing_qualified is False
    assert missing_final_usage_chunk.main_server_timing_qualified is False


def test_capability_requires_an_exact_version_and_unambiguous_metrics_enablement() -> None:
    raw_metrics = {
        "queue_time_ms": 3.0,
        "time_to_first_token_ms": 20.0,
        "generation_time_ms": 70.0,
    }

    no_metrics = build_vllm_capability_record(
        vllm_version="0.25.0",
        command_line_flags=(
            "--enable-per-request-metrics",
            "--no-enable-per-request-metrics",
        ),
        endpoint_type="/v1/chat/completions",
        streaming_usage_enabled=True,
        usage_bearing_final_chunk_observed=True,
        raw_metrics=raw_metrics,
    )

    assert no_metrics.main_server_timing_qualified is False

    with pytest.raises(ValueError, match="vllm_version"):
        build_vllm_capability_record(
            vllm_version="",
            command_line_flags=("--enable-per-request-metrics",),
            endpoint_type="/v1/chat/completions",
            streaming_usage_enabled=True,
            usage_bearing_final_chunk_observed=True,
            raw_metrics=raw_metrics,
        )
