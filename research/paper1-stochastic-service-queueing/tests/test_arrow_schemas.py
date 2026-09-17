import pyarrow as pa

from paper1.arrow_schemas import iteration_schema, request_schema, run_schema


def test_request_arrow_schema_has_clock_domains_and_qualification() -> None:
    names = set(request_schema().names)
    assert {"client_send_ns", "client_received_ns"} <= names
    assert {"server_queue_ms", "server_service_ms", "server_total_ms"} <= names
    assert {"metric_source", "metric_qualification"} <= names
    assert {"deadline_ms", "client_deadline_met", "server_deadline_met"} <= names


def test_schemas_are_versioned_and_preserve_required_types() -> None:
    run = run_schema()
    request = request_schema()
    iteration = iteration_schema()
    for schema in (run, request, iteration):
        assert schema.metadata == {b"schema_version": b"1.0.0"}
    assert run.field("started_at").type == pa.timestamp("us", tz="UTC")
    assert request.field("input_tokens").type == pa.int32()
    assert request.field("input_tokens").nullable is True
    assert request.field("expected_input_tokens").type == pa.int32()
    assert request.field("expected_input_tokens").nullable is False
    assert request.field("deadline_ms").type == pa.float64()
    assert request.field("deadline_ms").nullable is False
    assert request.field("client_deadline_met").type == pa.bool_()
    assert request.field("server_deadline_met").type == pa.bool_()
    assert request.field("offered_concurrency").type == pa.int32()
    assert request.field("offered_concurrency").nullable is True
    assert request.field("client_send_ns").type == pa.int64()
    assert request.field("server_total_ms").type == pa.float64()
    assert iteration.field("iteration_index").type == pa.int32()


def test_iteration_arrow_schema_includes_full_e6_contract() -> None:
    names = set(iteration_schema().names)
    assert {
        "running_request_ids",
        "waiting_request_ids",
        "admitted_request_ids",
        "preempted_request_ids",
        "completed_request_ids",
        "prefill_tokens",
        "decode_tokens",
        "batch_size",
        "kv_cache_utilization",
        "scheduler_event",
    } <= names
