import pytest

from paper1.latency import (
    apply_server_metrics,
    derive_client_metrics,
    derive_deadline_indicators,
    validate_request_timing,
)
from paper1.records import MetricQualification, RequestRecord, ServerTiming
from tests.factories import make_request


def test_client_metrics_use_only_client_clock() -> None:
    row = RequestRecord.model_validate(
        {
            "schema_version": "1.0.0",
            "run_id": "r",
            "request_id": "q",
            "seed": 11,
            "workload_cell_id": "e0",
            "input_tokens": 8,
            "expected_input_tokens": 8,
            "output_tokens_max": 4,
            "output_tokens_actual": 4,
            "deadline_ms": 5.0,
            "request_status": "COMPLETED",
            "client_send_ns": 1_000_000,
            "client_first_token_ns": 3_000_000,
            "client_received_ns": 6_000_000,
            "metric_source": "client",
            "metric_qualification": "CLIENT_ONLY",
        }
    )

    derived = derive_client_metrics(row)

    assert derived.client_ttft_ms == 2.0
    assert derived.client_total_ms == 5.0
    assert row.client_ttft_ms is None
    assert row.client_total_ms is None


def test_client_metrics_reject_non_monotonic_timestamps() -> None:
    row = make_request(client_send_ns=3_000_000, client_first_token_ns=2_000_000)

    with pytest.raises(ValueError, match="client_first_token_ns must not precede client_send_ns"):
        derive_client_metrics(row)


def test_apply_server_metrics_uses_server_durations_and_computes_tpot() -> None:
    row = make_request(output_tokens_actual=4)
    timing = ServerTiming(
        queue_ms=2.0,
        ttft_after_schedule_ms=1.0,
        decode_ms=6.0,
        service_ms=7.0,
        total_ms=9.0,
        tpot_ms=99.0,
        source="server",
        qualification=MetricQualification.QUALIFIED_SERVER,
    )

    applied = apply_server_metrics(row, timing)

    assert applied.server_queue_ms == 2.0
    assert applied.server_service_ms == 7.0
    assert applied.server_total_ms == 9.0
    assert applied.server_ttft_after_schedule_ms == 1.0
    assert applied.server_decode_ms == 6.0
    assert applied.server_tpot_ms == 2.0
    assert applied.metric_source == "server"
    assert applied.metric_qualification is MetricQualification.QUALIFIED_SERVER
    assert row.server_tpot_ms == 2.0 / 186


@pytest.mark.parametrize(
    ("client_total_ms", "expected"),
    [(5.0, True), (5.001, False)],
)
def test_deadline_indicator_uses_client_total_at_inclusive_boundary(
    client_total_ms: float, expected: bool
) -> None:
    row = make_request(
        deadline_ms=5.0,
        client_total_ms=client_total_ms,
        client_deadline_met=None,
        metric_qualification=MetricQualification.CLIENT_ONLY,
        server_deadline_met=None,
    )

    derived = derive_deadline_indicators(row)

    assert derived.client_deadline_met is expected
    assert derived.server_deadline_met is None


@pytest.mark.parametrize(
    ("server_total_ms", "expected"),
    [(5.0, True), (5.001, False)],
)
def test_deadline_indicator_uses_qualified_server_total_at_inclusive_boundary(
    server_total_ms: float, expected: bool
) -> None:
    row = make_request(
        deadline_ms=5.0,
        client_total_ms=None,
        client_deadline_met=None,
        metric_qualification=MetricQualification.QUALIFIED_SERVER,
        server_total_ms=server_total_ms,
        server_deadline_met=None,
    )

    derived = derive_deadline_indicators(row)

    assert derived.client_deadline_met is None
    assert derived.server_deadline_met is expected


def test_deadline_indicators_keep_unavailable_and_censored_measurements_explicit() -> None:
    missing = derive_deadline_indicators(
        make_request(
            request_status="COMPLETED",
            client_total_ms=None,
            client_deadline_met=None,
            metric_qualification=MetricQualification.CLIENT_ONLY,
            server_total_ms=None,
            server_deadline_met=None,
        )
    )
    failed = derive_deadline_indicators(
        make_request(
            request_status="TIMED_OUT",
            censored=True,
            client_total_ms=5.0,
            client_deadline_met=None,
            metric_qualification=MetricQualification.CLIENT_ONLY,
            server_total_ms=None,
            server_deadline_met=None,
        )
    )

    assert missing.client_deadline_met is None
    assert missing.server_deadline_met is None
    assert failed.client_deadline_met is False
    assert failed.server_deadline_met is None


def test_apply_server_metrics_omits_tpot_for_zero_or_one_output_token() -> None:
    timing = ServerTiming(
        queue_ms=2.0,
        ttft_after_schedule_ms=1.0,
        decode_ms=6.0,
        service_ms=7.0,
        total_ms=9.0,
        tpot_ms=2.0,
        source="server",
        qualification=MetricQualification.QUALIFIED_SERVER,
    )

    assert apply_server_metrics(make_request(output_tokens_actual=0), timing).server_tpot_ms is None
    assert apply_server_metrics(make_request(output_tokens_actual=1), timing).server_tpot_ms is None


def test_server_decomposition_detects_inconsistency() -> None:
    row = make_request(server_queue_ms=2.0, server_service_ms=7.0, server_total_ms=10.0)

    assert "server_total_ms != server_queue_ms + server_service_ms" in validate_request_timing(row)


def test_timing_validation_checks_client_and_server_decompositions() -> None:
    row = make_request(
        client_send_ns=3_000_000,
        client_first_token_ns=2_000_000,
        client_received_ns=1_000_000,
        server_queue_ms=2.0,
        server_service_ms=7.0,
        server_total_ms=9.0,
        server_ttft_after_schedule_ms=3.0,
        server_decode_ms=3.0,
    )

    assert validate_request_timing(row) == [
        "client_first_token_ns must not precede client_send_ns",
        "client_received_ns must not precede client_send_ns",
        "client_received_ns must not precede client_first_token_ns",
        "server_service_ms != server_ttft_after_schedule_ms + server_decode_ms",
    ]
