"""Clock-safe latency derivation and timing-quality checks."""

from math import isfinite

from paper1.records import MetricQualification, RequestRecord, RequestStatus, ServerTiming

_NANOSECONDS_PER_MILLISECOND = 1_000_000


def _client_timestamp_errors(record: RequestRecord) -> list[str]:
    errors: list[str] = []
    if (
        record.client_first_token_ns is not None
        and record.client_first_token_ns < record.client_send_ns
    ):
        errors.append("client_first_token_ns must not precede client_send_ns")
    if (
        record.client_received_ns is not None
        and record.client_received_ns < record.client_send_ns
    ):
        errors.append("client_received_ns must not precede client_send_ns")
    if (
        record.client_first_token_ns is not None
        and record.client_received_ns is not None
        and record.client_received_ns < record.client_first_token_ns
    ):
        errors.append("client_received_ns must not precede client_first_token_ns")
    return errors


def derive_client_metrics(record: RequestRecord) -> RequestRecord:
    """Return a copy with client latency derived from monotonic client timestamps."""
    errors = _client_timestamp_errors(record)
    if errors:
        raise ValueError(errors[0])

    client_ttft_ms = None
    if record.client_first_token_ns is not None:
        client_ttft_ms = (
            record.client_first_token_ns - record.client_send_ns
        ) / _NANOSECONDS_PER_MILLISECOND

    client_total_ms = None
    if record.client_received_ns is not None:
        client_total_ms = (
            record.client_received_ns - record.client_send_ns
        ) / _NANOSECONDS_PER_MILLISECOND

    return derive_deadline_indicators(record.model_copy(
        update={
            "client_ttft_ms": client_ttft_ms,
            "client_total_ms": client_total_ms,
        }
    ))


def derive_deadline_indicators(record: RequestRecord) -> RequestRecord:
    """Derive deadline outcomes without mixing client and server clock domains.

    Client outcomes use client-total time whenever it is observed. Server outcomes
    are populated only for qualified server timing; a client-only row therefore
    remains explicitly unavailable on the server side. Non-completed attempts with
    an observed duration are recorded as not timely completed (``False``).
    """
    client_deadline_met = None
    if record.client_total_ms is not None:
        client_deadline_met = (
            record.request_status is RequestStatus.COMPLETED
            and record.client_total_ms <= record.deadline_ms
        )

    server_deadline_met = None
    if (
        record.metric_qualification is MetricQualification.QUALIFIED_SERVER
        and record.server_total_ms is not None
    ):
        server_deadline_met = (
            record.request_status is RequestStatus.COMPLETED
            and record.server_total_ms <= record.deadline_ms
        )

    return record.model_copy(
        update={
            "client_deadline_met": client_deadline_met,
            "server_deadline_met": server_deadline_met,
        }
    )


def apply_server_metrics(record: RequestRecord, metrics: ServerTiming) -> RequestRecord:
    """Return a copy populated from server-provided durations only."""
    server_tpot_ms = None
    if (
        record.output_tokens_actual is not None
        and record.output_tokens_actual > 1
        and metrics.decode_ms is not None
    ):
        server_tpot_ms = metrics.decode_ms / (record.output_tokens_actual - 1)

    return derive_deadline_indicators(record.model_copy(
        update={
            "server_queue_ms": metrics.queue_ms,
            "server_service_ms": metrics.service_ms,
            "server_total_ms": metrics.total_ms,
            "server_ttft_after_schedule_ms": metrics.ttft_after_schedule_ms,
            "server_decode_ms": metrics.decode_ms,
            "server_tpot_ms": server_tpot_ms,
            "metric_source": metrics.source,
            "metric_qualification": metrics.qualification,
        }
    ))


def validate_request_timing(record: RequestRecord, tolerance_ms: float = 0.01) -> list[str]:
    """Return clock-order and qualified-server decomposition violations."""
    if not isfinite(tolerance_ms) or tolerance_ms < 0:
        raise ValueError("tolerance_ms must be finite and non-negative")

    errors = _client_timestamp_errors(record)
    if record.metric_qualification is MetricQualification.QUALIFIED_SERVER:
        # Gap 6A: a QUALIFIED_SERVER row must carry the full decomposition; a missing
        # sub-metric would otherwise silently skip the T = W + S and S = TTFT + decode checks.
        missing_core = [
            name
            for name in (
                "server_total_ms",
                "server_queue_ms",
                "server_service_ms",
                "server_ttft_after_schedule_ms",
                "server_decode_ms",
            )
            if getattr(record, name) is None
        ]
        if missing_core:
            errors.append(f"QUALIFIED_SERVER missing {', '.join(missing_core)}")
        if (
            record.server_total_ms is not None
            and record.server_queue_ms is not None
            and record.server_service_ms is not None
            and abs(record.server_total_ms - (record.server_queue_ms + record.server_service_ms))
            > tolerance_ms
        ):
            errors.append("server_total_ms != server_queue_ms + server_service_ms")
        if (
            record.server_service_ms is not None
            and record.server_ttft_after_schedule_ms is not None
            and record.server_decode_ms is not None
            and abs(
                record.server_service_ms
                - (record.server_ttft_after_schedule_ms + record.server_decode_ms)
            )
            > tolerance_ms
        ):
            errors.append(
                "server_service_ms != server_ttft_after_schedule_ms + server_decode_ms"
            )
    if record.server_tpot_ms is not None and (
        record.output_tokens_actual is None or record.output_tokens_actual <= 1
    ):
        errors.append("server_tpot_ms requires output_tokens_actual > 1")
    return errors
