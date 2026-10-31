"""Socket-free pilot gates, retained attempts and frozen evidence contracts."""

import asyncio
import hashlib
import importlib
import importlib.util
import json
from dataclasses import asdict, replace
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from paper1.backends import BackendResult
from paper1.pilot_config import load_pilot_config
from paper1.pilot_workload import (
    build_measurement_plan,
    build_prompt_bank,
    build_smoke_prompt_bank,
    build_warmup_prompt,
    canonical_json_bytes,
)
from paper1.records import BackendKind, MetricQualification, RequestRecord, RequestStatus
from tests.fakes import ControlledBackend, make_spec

REVISION = "4f83f8f146fdf28b512a06562b671d7af4fab457"
MODEL = f"/local/Qwen2.5-3B-Instruct-4bit/snapshots/{REVISION}"


@pytest.fixture
def pilot():
    # Keep RED a behavioral assertion about the missing public API, not an import error.
    assert importlib.util.find_spec("paper1.pilot") is not None, "pilot orchestration is missing"
    return importlib.import_module("paper1.pilot")


@pytest.fixture
def settings():
    return load_pilot_config(Path("configs/wp2a-mac-pilot-v1.toml"))


def counter(prompt):
    return 1 + prompt.count(" note") + prompt.count(" detail")


def fixture_config(pilot, tmp_path, backend, *, smoke=True):
    settings = load_pilot_config(Path("configs/wp2a-mac-pilot-v1.toml"))
    bank = (build_smoke_prompt_bank if smoke else build_prompt_bank)(
        settings, seed=11, count_tokens=counter
    )
    plan = build_measurement_plan(settings, bank, seed=11, smoke=smoke)
    environment = {
        "model_snapshot": MODEL,
        "model_revision": REVISION,
        "hardware_json": '{"chip":"test"}',
        "os_version": "test-os",
        "engine_version": "0.31.3",
        "power_thermal_settings_json": '{"thermal_warning":false}',
        "serving_config_json": '{"prompt_cache_size":0}',
    }
    for name, value in (
        ("prompt-bank.json", bank),
        ("planned-workload.json", plan),
        ("environment.json", environment),
        ("warmup-prompt.json", build_warmup_prompt(settings, seed=11, count_tokens=counter)),
    ):
        (tmp_path / name).write_bytes(canonical_json_bytes(value))
    return pilot.PilotRunConfig(
        backend=backend,
        backend_kind=BackendKind.MLX,
        model=MODEL,
        protocol_path=Path("configs/protocol-v1.toml"),
        pilot_config_path=Path("configs/wp2a-mac-pilot-v1.toml"),
        prompt_bank_path=tmp_path / "prompt-bank.json",
        warmup_prompt_path=None if smoke else tmp_path / "warmup-prompt.json",
        planned_workload_path=tmp_path / "planned-workload.json",
        environment_manifest_path=tmp_path / "environment.json",
        output_root=tmp_path / "runs",
        seed=11,
        smoke=smoke,
        run_id="pilot-test",
    )


def warmup_row(**updates):
    row = RequestRecord(
        schema_version="1.0.0",
        run_id="run",
        request_id="warmup",
        seed=11,
        workload_cell_id="warmup-reference",
        expected_input_tokens=256,
        input_tokens=256,
        output_tokens_max=32,
        output_tokens_actual=12,
        deadline_ms=60000,
        request_status=RequestStatus.COMPLETED,
        client_send_ns=0,
        client_first_token_ns=1_000_000,
        client_received_ns=10_000_000,
        client_ttft_ms=1.0,
        client_total_ms=10.0,
        metric_source="client",
        metric_qualification=MetricQualification.CLIENT_ONLY,
    )
    return row.model_copy(update=updates)


@pytest.mark.parametrize("count,passed,terminal", [(199, False, False), (200, True, True)])
def test_warmup_minimum_boundary(pilot, settings, count, passed, terminal):
    decision = pilot.evaluate_warmup([warmup_row()] * count, settings, elapsed_s=1)
    assert (decision.passed, decision.terminal) == (passed, terminal)
    assert decision.valid_completions == count


@pytest.mark.parametrize("metric", ["client_total_ms", "client_ttft_ms"])
def test_both_client_metrics_must_stabilize(pilot, settings, metric):
    rows = [warmup_row()] * 180 + [warmup_row(**{metric: 100.0})] * 20
    assert not pilot.evaluate_warmup(rows, settings, 1).passed


def test_warmup_checks_only_completed_nonoverlapping_blocks(pilot, settings):
    rows = [warmup_row()] * 180 + [warmup_row(client_ttft_ms=2.0)] * 20
    rows += [warmup_row(client_ttft_ms=2.0)] * 19
    assert not pilot.evaluate_warmup(rows, settings, 1).passed
    rows.append(warmup_row(client_ttft_ms=2.0))
    assert pilot.evaluate_warmup(rows, settings, 1).passed


@pytest.mark.parametrize(
    "updates",
    [
        {"request_status": RequestStatus.FAILED},
        {"input_tokens": 255},
        {"output_tokens_actual": None},
        {"client_ttft_ms": None},
        {"client_total_ms": float("nan")},
        {"censored": True},
    ],
)
def test_block_with_one_invalid_completion_is_ineligible(pilot, settings, updates):
    rows = [warmup_row()] * 219 + [warmup_row(**updates)]
    assert not pilot.evaluate_warmup(rows, settings, 1).passed


def test_relative_median_uses_one_millisecond_floor(pilot, settings):
    rows = [warmup_row(client_ttft_ms=0.01)] * 180
    rows += [warmup_row(client_ttft_ms=0.10)] * 20
    assert pilot.evaluate_warmup(rows, settings, 1).passed


def test_400_unstable_attempts_exhaust_warmup(pilot, settings):
    rows = [warmup_row(client_ttft_ms=1 + (i // 20) % 2) for i in range(400)]
    decision = pilot.evaluate_warmup(rows, settings, 1)
    assert not decision.passed and decision.terminal and decision.attempts == 400


def test_15_minute_limit_prevents_late_warmup_pass(pilot, settings):
    decision = pilot.evaluate_warmup([warmup_row()] * 200, settings, 900)
    assert decision.terminal and not decision.passed


async def test_smoke_is_sequential_with_12_cells_and_frozen_evidence(pilot, tmp_path):
    from tests.fakes import PilotTrackingBackend

    backend = PilotTrackingBackend(delay_s=0.001)
    config = fixture_config(pilot, tmp_path, backend)
    original = {
        name: path.read_bytes()
        for name, path in {
            "protocol.toml": config.protocol_path,
            "pilot-config.toml": config.pilot_config_path,
            "prompt-bank.json": config.prompt_bank_path,
            "planned-workload.json": config.planned_workload_path,
            "environment.json": config.environment_manifest_path,
        }.items()
    }
    report = await pilot.run_pilot(config)
    assert report.status == "SMOKE_COMPLETE_UNVALIDATED"
    assert report.attempted_measurement == report.completed_measurement == 12
    assert report.undispatched_measurement == report.warmup_attempted == 0
    assert backend.maximum_active == 1 and backend.active == 0
    assert len({row.workload_cell_id for row in report.requests}) == 12
    assert all(row.offered_concurrency == 1 for row in report.requests)
    assert all("seed" not in asdict(spec) for spec in backend.specs)
    assert all(row.server_service_ms is None for row in report.requests)
    assert all(
        row.metric_qualification is MetricQualification.CLIENT_ONLY for row in report.requests
    )
    run = pq.read_table(report.run_dir / "run.parquet").to_pylist()[0]
    assert run["arrival_process"] == "SEQUENTIAL_CLOSED_LOOP_PILOT"
    assert run["target_load"] == 1.0 and run["deadlines_ms"] == [60000.0]
    assert run["measurement_window_start_at"] is not None
    workload = json.loads(run["workload_config_json"])
    assert workload["target_load_kind"] == "outstanding_client_request_limit"
    assert workload["usage_scope"] == "PILOT_DEBUG"
    assert workload["request_seed_enabled"] is False
    for name, raw in original.items():
        assert (report.run_dir / "evidence" / name).read_bytes() == raw
        assert workload["digests"][name] == hashlib.sha256(raw).hexdigest()
    summary = json.loads((report.run_dir / "evidence/execution-summary.json").read_bytes())
    assert len(summary["measurement_request_ids"]) == 12
    assert summary["warmup_request_ids"] == []


async def test_timeout_cancels_and_drains_partial_backend(pilot):
    from tests.fakes import PilotTrackingBackend

    backend = PilotTrackingBackend(delay_s=60, return_partial_on_cancel=True)
    result = await pilot._generate_with_timeout(backend, make_spec(), 0.001)
    assert backend.active == 0 and backend.cancelled == 1
    assert result.request_status is RequestStatus.TIMED_OUT
    assert result.censored and result.error_type == "PilotAttemptTimeout"
    assert result.content == "partial" and result.output_tokens_actual == 1


async def test_timeout_that_propagates_cancellation_is_normalized(pilot):
    backend = ControlledBackend(completion_delay_s=60)
    result = await pilot._generate_with_timeout(backend, make_spec(), 0.001)
    assert result.request_status is RequestStatus.TIMED_OUT
    assert result.error_type == "PilotAttemptTimeout" and not backend.active_tasks


async def test_user_cancellation_retains_active_attempt_and_stops(pilot, tmp_path):
    from tests.fakes import PilotTrackingBackend

    backend = PilotTrackingBackend(delay_s=60, return_partial_on_cancel=True)
    config = fixture_config(pilot, tmp_path, backend)
    task = asyncio.create_task(pilot.run_pilot(config))
    started = asyncio.create_task(backend.started.wait())
    await asyncio.wait((started, task), return_when=asyncio.FIRST_COMPLETED)
    if task.done():
        started.cancel()
        await asyncio.gather(started, return_exceptions=True)
        await task
    task.cancel()
    report = await task
    assert report.status == "PARTIAL" and report.attempted_measurement == 1
    assert report.requests[0].request_status is RequestStatus.CANCELLED
    assert report.requests[0].output_tokens_actual == 1
    assert report.undispatched_measurement == 11 and backend.active == 0
    assert pq.read_table(report.run_dir / "requests.parquet").num_rows == 1


@pytest.mark.parametrize(
    "statuses,count",
    [
        ([RequestStatus.FAILED] * 3, 3),
        ([RequestStatus.FAILED] * 2 + [RequestStatus.COMPLETED] + [RequestStatus.FAILED] * 3, 6),
    ],
)
async def test_three_consecutive_failures_stop_and_success_resets(pilot, tmp_path, statuses, count):
    from tests.fakes import PilotTrackingBackend

    backend = PilotTrackingBackend(statuses=statuses)
    report = await pilot.run_pilot(fixture_config(pilot, tmp_path, backend))
    assert report.status == "PARTIAL" and report.attempted_measurement == count
    assert report.undispatched_measurement == 12 - count
    assert pq.read_table(report.run_dir / "requests.parquet").num_rows == count


@pytest.mark.parametrize(
    "updates", [{"input_tokens": None}, {"input_tokens": 9}, {"output_tokens_actual": None}]
)
async def test_token_contract_violation_stops_after_offending_row(pilot, tmp_path, updates):
    from tests.fakes import PilotTrackingBackend

    backend = PilotTrackingBackend(result_updates=updates)
    report = await pilot.run_pilot(fixture_config(pilot, tmp_path, backend))
    assert report.status == "PARTIAL" and len(report.requests) == 1
    assert report.requests[0].request_status is RequestStatus.COMPLETED


async def test_run_limit_stops_before_next_attempt(pilot, tmp_path, monkeypatch):
    from tests.fakes import PilotTrackingBackend

    clock = [0.0]
    monkeypatch.setattr(pilot, "monotonic", lambda: clock[0])
    backend = PilotTrackingBackend(on_complete=lambda: clock.__setitem__(0, 2700.0))
    report = await pilot.run_pilot(fixture_config(pilot, tmp_path, backend))
    assert report.status == "PARTIAL" and report.attempted_measurement == 1
    assert report.undispatched_measurement == 11


async def test_full_run_gates_measurement_and_records_phase_membership(pilot, tmp_path):
    from tests.fakes import PilotTrackingBackend

    backend = PilotTrackingBackend()
    report = await pilot.run_pilot(fixture_config(pilot, tmp_path, backend, smoke=False))
    assert report.status == "COMPLETE_UNVALIDATED"
    assert report.warmup_attempted == 200 and report.attempted_measurement == 240
    assert all(row.workload_cell_id == "warmup-reference" for row in report.requests[:200])
    assert len({row.request_id for row in report.requests}) == 440
    assert (report.run_dir / "evidence/warmup-prompt.json").is_file()


async def test_unstable_warmup_publishes_only_warmup(pilot, tmp_path, monkeypatch):
    from tests.fakes import PilotTrackingBackend

    clock = [0.0]
    monkeypatch.setattr(pilot, "monotonic", lambda: clock[0])
    backend = PilotTrackingBackend(on_complete=lambda: clock.__setitem__(0, 900.0))
    report = await pilot.run_pilot(fixture_config(pilot, tmp_path, backend, smoke=False))
    assert report.status == "WARMUP_NOT_STABLE"
    assert report.warmup_attempted == 1 and report.attempted_measurement == 0
    run = pq.read_table(report.run_dir / "run.parquet").to_pylist()[0]
    assert run["measurement_window_start_at"] is None and run["run_status"] == "ABORTED"


@pytest.mark.parametrize(
    "damage", ["model", "backend_model", "revision", "plan", "prompt", "config", "existing"]
)
async def test_invalid_inputs_fail_without_dispatch_or_new_bundle(pilot, tmp_path, damage):
    from tests.fakes import PilotTrackingBackend

    backend = PilotTrackingBackend()
    config = fixture_config(pilot, tmp_path, backend)
    if damage == "model":
        config = replace(config, model="other-model")
    elif damage == "backend_model":
        backend.model = "other-model"
    elif damage == "revision":
        env = json.loads(config.environment_manifest_path.read_bytes())
        env["model_revision"] = "wrong-revision"
        config.environment_manifest_path.write_bytes(canonical_json_bytes(env))
    elif damage == "plan":
        plan = json.loads(config.planned_workload_path.read_bytes())
        config.planned_workload_path.write_bytes(canonical_json_bytes(plan[:-1]))
    elif damage == "prompt":
        bank = json.loads(config.prompt_bank_path.read_bytes())
        bank[-1]["prompt"] = "changed"
        config.prompt_bank_path.write_bytes(canonical_json_bytes(bank))
    elif damage == "config":
        path = tmp_path / "invalid.toml"
        path.write_bytes(config.pilot_config_path.read_bytes().replace(b"120", b"121"))
        config = replace(config, pilot_config_path=path)
    else:
        (config.output_root / config.run_id).mkdir(parents=True)
    report = await pilot.run_pilot(config)
    assert report.status == "FAILED" and report.run_dir is None
    assert backend.specs == []
    assert not list(config.output_root.rglob("*.parquet"))


async def test_input_mutation_after_dispatch_does_not_change_evidence(pilot, tmp_path):
    from tests.fakes import PilotTrackingBackend

    backend = PilotTrackingBackend()
    config = fixture_config(pilot, tmp_path, backend)
    original = config.environment_manifest_path.read_bytes()
    backend.on_complete = lambda: config.environment_manifest_path.write_text("changed")
    report = await pilot.run_pilot(config)
    assert (report.run_dir / "evidence/environment.json").read_bytes() == original


async def test_output_cap_violation_retains_usage_and_stops(pilot, tmp_path):
    from tests.fakes import PilotTrackingBackend

    backend = PilotTrackingBackend(result_updates={"output_tokens_actual": 513})
    report = await pilot.run_pilot(fixture_config(pilot, tmp_path, backend))
    assert report.status == "PARTIAL" and report.attempted_measurement == 1
    assert report.requests[0].output_tokens_actual == 513
    assert report.requests[0].error_type == "PilotOutputTokenMismatch"


async def test_integrated_timeout_is_retained_in_parquet(pilot, tmp_path, monkeypatch):
    from tests.fakes import PilotTrackingBackend

    backend = PilotTrackingBackend(delay_s=60, return_partial_on_cancel=True)
    original = pilot._generate_with_timeout

    async def short_timeout(backend, spec, timeout_s):
        return await original(backend, spec, 0.001)

    monkeypatch.setattr(pilot, "_generate_with_timeout", short_timeout)
    report = await pilot.run_pilot(fixture_config(pilot, tmp_path, backend))
    assert report.attempted_measurement == 3 and backend.active == 0
    rows = pq.read_table(report.run_dir / "requests.parquet").to_pylist()
    assert all(row["request_status"] == "TIMED_OUT" and row["censored"] for row in rows)
    assert all(row["error_type"] == "PilotAttemptTimeout" for row in rows)


async def test_repeated_user_cancel_does_not_interrupt_backend_cleanup(pilot, tmp_path):
    entered, cleaning, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

    class Backend:
        cleaned = False

        async def generate(self, spec):
            entered.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cleaning.set()
                await release.wait()
                self.cleaned = True
                return BackendResult(
                    request_id=spec.request_id,
                    content="partial",
                    input_tokens=None,
                    output_tokens_actual=1,
                    client_send_ns=1,
                    client_first_token_ns=2,
                    client_received_ns=3,
                    request_status=RequestStatus.CANCELLED,
                    censored=True,
                )

    backend = Backend()
    task = asyncio.create_task(pilot.run_pilot(fixture_config(pilot, tmp_path, backend)))
    await entered.wait()
    task.cancel()
    await cleaning.wait()
    task.cancel()
    await asyncio.sleep(0)
    release.set()
    report = await task
    assert backend.cleaned and report.attempted_measurement == 1
    assert report.requests[0].output_tokens_actual == 1
    assert report.requests[0].request_status is RequestStatus.CANCELLED


async def test_mlx_server_metrics_are_not_promoted(pilot, tmp_path):
    from tests.fakes import PilotTrackingBackend

    backend = PilotTrackingBackend(
        result_updates={
            "raw_metrics": {
                "queue_time_ms": 1.0,
                "time_to_first_token_ms": 2.0,
                "generation_time_ms": 3.0,
            },
        }
    )
    report = await pilot.run_pilot(fixture_config(pilot, tmp_path, backend))
    assert all(
        row.server_queue_ms is None
        and row.server_service_ms is None
        and row.server_total_ms is None
        for row in report.requests
    )


async def test_backend_exception_is_a_retained_failure(pilot, tmp_path):
    class Backend:
        async def generate(self, spec):
            raise RuntimeError("controlled backend error")

    report = await pilot.run_pilot(fixture_config(pilot, tmp_path, Backend()))
    assert report.attempted_measurement == 3
    assert all(
        row.request_status is RequestStatus.FAILED and row.error_type == "RuntimeError"
        for row in report.requests
    )


@pytest.mark.parametrize("smoke,limit", [(True, 2700), (False, 900)])
async def test_active_attempt_timeout_is_clipped_to_remaining_budget(
    pilot, tmp_path, monkeypatch, smoke, limit
):
    from tests.fakes import PilotTrackingBackend

    clock = iter([0.0, limit - 0.001, float(limit)])
    monkeypatch.setattr(pilot, "monotonic", lambda: next(clock))
    backend = PilotTrackingBackend(delay_s=60, return_partial_on_cancel=True)
    config = fixture_config(pilot, tmp_path, backend, smoke=smoke)
    report = await asyncio.wait_for(pilot.run_pilot(config), timeout=1)
    assert len(report.requests) == 1 and backend.active == 0
    assert report.requests[0].request_status is RequestStatus.TIMED_OUT
    assert report.status == ("PARTIAL" if smoke else "WARMUP_NOT_STABLE")


async def test_actual_openai_payload_omits_generation_seed(pilot, tmp_path):
    from paper1.backends.openai_stream import OpenAIStreamingBackend
    from tests.fakes import FakeAsyncStream

    payloads = []
    backend = OpenAIStreamingBackend(
        base_url="http://localhost:8000/v1", model=MODEL, api_key_env=None
    )

    async def stream_factory(**payload):
        payloads.append(payload)
        return FakeAsyncStream.from_payloads(
            content_chunks=["ok"],
            usage={
                "prompt_tokens": counter(payload["messages"][0]["content"]),
                "completion_tokens": 1,
            },
        )

    backend._stream_factory = stream_factory
    report = await pilot.run_pilot(fixture_config(pilot, tmp_path, backend))
    assert report.attempted_measurement == 12
    assert all("seed" not in payload and payload["temperature"] == 0 for payload in payloads)


async def test_user_cancel_while_timed_out_backend_becomes_cancelled_stops_dispatch(
    pilot, tmp_path, monkeypatch
):
    """A cancelled inner task must not hide cancellation requested on the pilot."""
    from tests.fakes import PilotTrackingBackend

    parent_task = None

    class Backend(PilotTrackingBackend):
        async def generate(self, spec):
            try:
                return await super().generate(spec)
            except asyncio.CancelledError:
                parent_task.cancel()
                raise

    original = pilot._generate_with_timeout

    async def short_timeout(backend, spec, timeout_s):
        return await original(backend, spec, 0.001)

    monkeypatch.setattr(pilot, "_generate_with_timeout", short_timeout)
    backend = Backend(delay_s=60)
    parent_task = asyncio.create_task(pilot.run_pilot(fixture_config(pilot, tmp_path, backend)))
    report = await parent_task
    assert report.status == "PARTIAL" and report.reasons == ("user_cancellation",)
    assert len(backend.specs) == report.attempted_measurement == 1
    assert backend.active == 0 and report.undispatched_measurement == 11
    assert pq.read_table(report.run_dir / "requests.parquet").num_rows == 1


async def test_user_cancel_during_result_normalization_stops_despite_completed_row(
    pilot, tmp_path, monkeypatch
):
    """Runner cancellation recovery must not erase the pilot's interruption signal."""
    from tests.fakes import PilotTrackingBackend

    original = pilot._OneResultBackend.generate
    parent_task = None
    cancellation_sent = False

    async def cancel_before_result(self, spec):
        nonlocal cancellation_sent
        result = await original(self, spec)
        if not cancellation_sent:
            cancellation_sent = True
            asyncio.get_running_loop().call_soon(parent_task.cancel)
        return result

    monkeypatch.setattr(pilot._OneResultBackend, "generate", cancel_before_result)
    backend = PilotTrackingBackend()
    parent_task = asyncio.create_task(pilot.run_pilot(fixture_config(pilot, tmp_path, backend)))
    report = await parent_task
    assert report.status == "PARTIAL" and report.reasons == ("user_cancellation",)
    assert len(backend.specs) == report.attempted_measurement == 1
    assert report.requests[0].request_status is RequestStatus.COMPLETED
    assert report.requests[0].output_tokens_actual == 2
    assert report.undispatched_measurement == 11 and backend.active == 0
    assert pq.read_table(report.run_dir / "requests.parquet").num_rows == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("engine_version", "wrong-runtime"),
        ("serving_config_json", '{"prompt_cache_size":8}'),
        ("serving_config_json", '{"temperature":0}'),
        ("serving_config_json", '{"prompt_cache_size":false}'),
        ("serving_config_json", '{"prompt_cache_size":0,"generation_mode":"FIXED_LENGTH"}'),
        ("serving_config_json", '{"prompt_cache_size":0,"temperature":0.5}'),
        ("serving_config_json", '{"prompt_cache_size":0,"temperature":false}'),
        ("power_thermal_settings_json", '{"thermal_warning":true,"gpu_temperature":"unavailable"}'),
    ],
)
async def test_environment_contradictions_reject_before_any_dispatch(pilot, tmp_path, field, value):
    from tests.fakes import PilotTrackingBackend

    backend = PilotTrackingBackend()
    config = fixture_config(pilot, tmp_path, backend)
    environment = json.loads(config.environment_manifest_path.read_bytes())
    environment[field] = value
    config.environment_manifest_path.write_bytes(canonical_json_bytes(environment))
    report = await pilot.run_pilot(config)
    assert report.status == "FAILED" and report.run_dir is None
    assert report.requests == () and backend.specs == []
    assert not config.output_root.exists()


async def test_unknown_gpu_temperature_is_preserved_without_claiming_no_warning(pilot, tmp_path):
    from tests.fakes import PilotTrackingBackend

    backend = PilotTrackingBackend()
    config = fixture_config(pilot, tmp_path, backend)
    environment = json.loads(config.environment_manifest_path.read_bytes())
    environment["power_thermal_settings_json"] = '{"gpu_temperature":"unavailable"}'
    environment["serving_config_json"] = (
        '{"prompt_cache_size":0,"temperature":0,"generation_mode":"NATURAL_EOS"}'
    )
    captured = canonical_json_bytes(environment)
    config.environment_manifest_path.write_bytes(captured)
    report = await pilot.run_pilot(config)
    assert report.status == "SMOKE_COMPLETE_UNVALIDATED"
    assert (report.run_dir / "evidence/environment.json").read_bytes() == captured
    run = pq.read_table(report.run_dir / "run.parquet").to_pylist()[0]
    assert json.loads(run["power_thermal_settings_json"]) == {"gpu_temperature": "unavailable"}
