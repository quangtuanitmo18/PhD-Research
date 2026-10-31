from datetime import UTC, datetime

from paper1.records import IterationRecord, RequestRecord, RunRecord


def make_run(**overrides: object) -> RunRecord:
    values = {
        "schema_version": "1.0.0",
        "run_id": "run-001",
        "seed": 11,
        "run_status": "COMPLETED",
        "started_at": datetime(2026, 9, 16, 0, 0, tzinfo=UTC),
        "finished_at": datetime(2026, 9, 16, 0, 5, tzinfo=UTC),
        "backend_kind": "VLLM",
        "hardware_json": '{"gpu":"NVIDIA A100"}',
        "os_version": "Ubuntu 24.04",
        "driver_version": "570.00",
        "cuda_version": "12.8",
        "power_thermal_settings_json": '{"power_limit_w":300}',
        "model_name": "example-model",
        "model_revision": "abc123",
        "engine_version": "0.10.0",
        "serving_config_json": '{"max_num_seqs":32}',
        "workload_generator_version": "1.0.0",
        "workload_config_json": '{"arrival":"poisson"}',
        "warmup_policy_json": '{"min_completions":200}',
        "measurement_window_start_at": datetime(2026, 9, 16, 0, 1, tzinfo=UTC),
        "measurement_window_end_at": datetime(2026, 9, 16, 0, 4, tzinfo=UTC),
        "arrival_process": "poisson",
        "target_load": 0.8,
        "generation_mode": "FIXED_LENGTH",
        "deadlines_ms": [50.0, 100.0],
        "logs_json": '{"engine":"engine.log"}',
        "checksums_json": '{"engine.log":"sha256"}',
    }
    return RunRecord.model_validate(values | overrides)


def make_request(**overrides: object) -> RequestRecord:
    values = {
        "schema_version": "1.0.0",
        "run_id": "run-001",
        "request_id": "req-001",
        "seed": 11,
        "workload_cell_id": "cell-001",
        "input_tokens": 512,
        "expected_input_tokens": 512,
        "output_tokens_max": 256,
        "deadline_ms": 100.0,
        "output_tokens_actual": 187,
        "offered_concurrency": 4,
        "admitted_concurrency": 4,
        "admitted_queue_length": 2,
        "request_status": "COMPLETED",
        "finish_reason": "stop",
        "client_send_ns": 1_000_000,
        "client_first_token_ns": 2_000_000,
        "client_received_ns": 6_000_000,
        "client_ttft_ms": 1.0,
        "client_total_ms": 5.0,
        "client_deadline_met": True,
        "server_queue_ms": 2.0,
        "server_service_ms": 3.0,
        "server_total_ms": 5.0,
        "server_deadline_met": True,
        "server_ttft_after_schedule_ms": 1.0,
        "server_decode_ms": 2.0,
        "server_tpot_ms": 2.0 / 186,
        "metric_source": "vllm",
        "metric_qualification": "QUALIFIED_SERVER",
        "censored": False,
        "error_type": None,
    }
    return RequestRecord.model_validate(values | overrides)


def make_iteration(**overrides: object) -> IterationRecord:
    values = {
        "schema_version": "1.0.0",
        "run_id": "run-001",
        "iteration_index": 0,
        "iteration_start_ns": 10_000_000,
        "iteration_end_ns": 12_000_000,
        "iteration_duration_ms": 2.0,
        "running_request_ids": ["req-001"],
        "waiting_request_ids": [],
        "admitted_request_ids": ["req-001"],
        "preempted_request_ids": [],
        "completed_request_ids": [],
        "running_request_count": 1,
        "waiting_request_count": 0,
        "admitted_request_count": 1,
        "preempted_request_count": 0,
        "completed_request_count": 0,
        "prefill_tokens": 512,
        "decode_tokens": 1,
        "batch_size": 1,
        "kv_cache_utilization": 0.25,
        "available_gpu_memory_bytes": 1_000_000_000,
        "available_cpu_memory_bytes": 2_000_000_000,
        "scheduler_event": "DECODE",
        "scheduler_phase": "decode",
    }
    return IterationRecord.model_validate(values | overrides)
