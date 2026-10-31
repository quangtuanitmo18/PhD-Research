"""PyArrow schemas matching the normalized Paper 1 record contracts."""

import pyarrow as pa

SCHEMA_METADATA = {b"schema_version": b"1.0.0"}


def run_schema() -> pa.Schema:
    return pa.schema(
        [
            pa.field("schema_version", pa.string(), nullable=False),
            pa.field("run_id", pa.string(), nullable=False),
            pa.field("seed", pa.int32(), nullable=False),
            pa.field("run_status", pa.string(), nullable=False),
            pa.field("started_at", pa.timestamp("us", tz="UTC"), nullable=False),
            pa.field("finished_at", pa.timestamp("us", tz="UTC")),
            pa.field("backend_kind", pa.string(), nullable=False),
            pa.field("hardware_json", pa.string(), nullable=False),
            pa.field("os_version", pa.string(), nullable=False),
            pa.field("driver_version", pa.string()),
            pa.field("cuda_version", pa.string()),
            pa.field("power_thermal_settings_json", pa.string(), nullable=False),
            pa.field("model_name", pa.string(), nullable=False),
            pa.field("model_revision", pa.string(), nullable=False),
            pa.field("engine_version", pa.string(), nullable=False),
            pa.field("serving_config_json", pa.string(), nullable=False),
            pa.field("workload_generator_version", pa.string(), nullable=False),
            pa.field("workload_config_json", pa.string(), nullable=False),
            pa.field("warmup_policy_json", pa.string(), nullable=False),
            pa.field("measurement_window_start_at", pa.timestamp("us", tz="UTC")),
            pa.field("measurement_window_end_at", pa.timestamp("us", tz="UTC")),
            pa.field("arrival_process", pa.string(), nullable=False),
            pa.field("target_load", pa.float64(), nullable=False),
            pa.field("generation_mode", pa.string(), nullable=False),
            pa.field("deadlines_ms", pa.list_(pa.field("element", pa.float64())), nullable=False),
            pa.field("logs_json", pa.string(), nullable=False),
            pa.field("checksums_json", pa.string(), nullable=False),
        ],
        metadata=SCHEMA_METADATA,
    )


def request_schema() -> pa.Schema:
    return pa.schema(
        [
            pa.field("schema_version", pa.string(), nullable=False),
            pa.field("run_id", pa.string(), nullable=False),
            pa.field("request_id", pa.string(), nullable=False),
            pa.field("seed", pa.int32(), nullable=False),
            pa.field("workload_cell_id", pa.string(), nullable=False),
            pa.field("input_tokens", pa.int32()),
            pa.field("expected_input_tokens", pa.int32(), nullable=False),
            pa.field("output_tokens_max", pa.int32(), nullable=False),
            pa.field("deadline_ms", pa.float64(), nullable=False),
            pa.field("output_tokens_actual", pa.int32()),
            pa.field("offered_concurrency", pa.int32()),
            pa.field("admitted_concurrency", pa.int32()),
            pa.field("admitted_queue_length", pa.int32()),
            pa.field("request_status", pa.string(), nullable=False),
            pa.field("finish_reason", pa.string()),
            pa.field("client_send_ns", pa.int64(), nullable=False),
            pa.field("client_first_token_ns", pa.int64()),
            pa.field("client_received_ns", pa.int64()),
            pa.field("client_ttft_ms", pa.float64()),
            pa.field("client_total_ms", pa.float64()),
            pa.field("client_deadline_met", pa.bool_()),
            pa.field("server_queue_ms", pa.float64()),
            pa.field("server_service_ms", pa.float64()),
            pa.field("server_total_ms", pa.float64()),
            pa.field("server_deadline_met", pa.bool_()),
            pa.field("server_ttft_after_schedule_ms", pa.float64()),
            pa.field("server_decode_ms", pa.float64()),
            pa.field("server_tpot_ms", pa.float64()),
            pa.field("metric_source", pa.string(), nullable=False),
            pa.field("metric_qualification", pa.string(), nullable=False),
            pa.field("censored", pa.bool_(), nullable=False),
            pa.field("error_type", pa.string()),
        ],
        metadata=SCHEMA_METADATA,
    )


def iteration_schema() -> pa.Schema:
    return pa.schema(
        [
            pa.field("schema_version", pa.string(), nullable=False),
            pa.field("run_id", pa.string(), nullable=False),
            pa.field("iteration_index", pa.int32(), nullable=False),
            pa.field("iteration_start_ns", pa.int64(), nullable=False),
            pa.field("iteration_end_ns", pa.int64()),
            pa.field("iteration_duration_ms", pa.float64()),
            pa.field("running_request_ids", pa.list_(pa.field("element", pa.string())), nullable=False),
            pa.field("waiting_request_ids", pa.list_(pa.field("element", pa.string())), nullable=False),
            pa.field("admitted_request_ids", pa.list_(pa.field("element", pa.string())), nullable=False),
            pa.field("preempted_request_ids", pa.list_(pa.field("element", pa.string())), nullable=False),
            pa.field("completed_request_ids", pa.list_(pa.field("element", pa.string())), nullable=False),
            pa.field("running_request_count", pa.int32(), nullable=False),
            pa.field("waiting_request_count", pa.int32(), nullable=False),
            pa.field("admitted_request_count", pa.int32(), nullable=False),
            pa.field("preempted_request_count", pa.int32(), nullable=False),
            pa.field("completed_request_count", pa.int32(), nullable=False),
            pa.field("prefill_tokens", pa.int32()),
            pa.field("decode_tokens", pa.int32()),
            pa.field("batch_size", pa.int32()),
            pa.field("kv_cache_utilization", pa.float64()),
            pa.field("available_gpu_memory_bytes", pa.int64()),
            pa.field("available_cpu_memory_bytes", pa.int64()),
            pa.field("scheduler_event", pa.string()),
            pa.field("scheduler_phase", pa.string()),
        ],
        metadata=SCHEMA_METADATA,
    )
