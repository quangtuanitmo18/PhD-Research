"""Bounded sequential Mac pilot; all observations remain client metrics."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from time import monotonic
from typing import Literal

from paper1.backends import BackendResult, InferenceBackend
from paper1.pilot_config import PilotConfig, load_pilot_config_snapshot
from paper1.pilot_workload import (
    PlannedAttempt,
    PromptEntry,
    PromptFamily,
    build_measurement_plan,
    canonical_json_bytes,
)
from paper1.records import (
    BackendKind,
    GenerationMode,
    RequestRecord,
    RequestStatus,
    RunRecord,
    RunStatus,
)
from paper1.runner import run_open_loop
from paper1.storage import write_run_bundle
from paper1.workload import RequestSpec, ScheduledRequest

_MODEL_REVISION = "4f83f8f146fdf28b512a06562b671d7af4fab457"
PilotStatus = Literal[
    "COMPLETE_UNVALIDATED", "SMOKE_COMPLETE_UNVALIDATED", "WARMUP_NOT_STABLE", "PARTIAL", "FAILED"
]


@dataclass(frozen=True, slots=True)
class PilotRunConfig:
    backend: InferenceBackend
    backend_kind: BackendKind
    model: str
    protocol_path: Path
    pilot_config_path: Path
    prompt_bank_path: Path
    warmup_prompt_path: Path | None
    planned_workload_path: Path
    environment_manifest_path: Path
    output_root: Path
    seed: int
    smoke: bool = False
    run_id: str = field(default_factory=lambda: f"wp2a-{uuid.uuid4().hex}")


@dataclass(frozen=True, slots=True)
class PilotExecutionReport:
    status: PilotStatus
    reasons: tuple[str, ...]
    run_id: str
    run_dir: Path | None
    planned_measurement: int
    attempted_measurement: int
    completed_measurement: int
    undispatched_measurement: int
    warmup_attempted: int
    requests: tuple[RequestRecord, ...] = ()


@dataclass(frozen=True, slots=True)
class WarmupDecision:
    passed: bool
    terminal: bool
    reason: str
    attempts: int
    valid_completions: int


def evaluate_warmup(
    rows: Sequence[RequestRecord], config: PilotConfig, elapsed_s: float
) -> WarmupDecision:
    valid = [_valid_warmup(row) for row in rows]
    count = sum(valid)

    def decision(passed: bool, terminal: bool, reason: str) -> WarmupDecision:
        return WarmupDecision(passed, terminal, reason, len(rows), count)

    if elapsed_s >= config.warmup_max_seconds:
        return decision(False, True, "warmup_time_limit")
    block = config.warmup_block_size
    if (
        count >= config.warmup_min_completions
        and len(rows) >= 2 * block
        and len(rows) % block == 0
        and all(valid[-2 * block :])
    ):
        stable = True
        for metric in ("client_ttft_ms", "client_total_ms"):
            old = median(getattr(row, metric) for row in rows[-2 * block : -block])
            new = median(getattr(row, metric) for row in rows[-block:])
            stable &= abs(new - old) / max(old, 1.0) <= config.warmup_relative_median_tolerance
        if stable and len(rows) <= config.warmup_max_attempts:
            return decision(True, True, "stable_client_medians")
    if len(rows) >= config.warmup_max_attempts:
        return decision(False, True, "warmup_attempt_limit")
    return decision(False, False, "collect_next_block")


def _valid_warmup(row: RequestRecord) -> bool:
    return (
        row.request_status is RequestStatus.COMPLETED
        and not row.censored
        and row.input_tokens == row.expected_input_tokens
        and row.output_tokens_actual is not None
        and 0 <= row.output_tokens_actual <= row.output_tokens_max
        and all(
            value is not None and math.isfinite(value) and value >= 0
            for value in (row.client_total_ms, row.client_ttft_ms)
        )
    )


def _consume_cancellation() -> None:
    task = asyncio.current_task()
    if task is not None:
        while task.cancelling():
            task.uncancel()


async def _drain(task: asyncio.Task[BackendResult]) -> tuple[BackendResult | None, bool]:
    """Cancel once, then shield cleanup from repeated user interruptions."""
    task.cancel()
    interrupted = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            current_task = asyncio.current_task()
            # The backend may already be cancelled when a separate user cancel
            # reaches this task. Check our own signal before consuming it.
            if current_task is not None and current_task.cancelling():
                interrupted = True
            _consume_cancellation()
        except Exception:  # noqa: BLE001 - failed cleanup must retain the timed-out attempt
            break
    if task.cancelled():
        return None, interrupted
    try:
        result = task.result()
    except Exception:  # noqa: BLE001 - backend cleanup errors cannot discard an attempt
        return None, interrupted
    return (result if isinstance(result, BackendResult) else None), interrupted


async def _generate_with_timeout(
    backend: InferenceBackend, spec: RequestSpec, timeout_s: float
) -> BackendResult:
    sent_ns = time.perf_counter_ns()
    task = asyncio.create_task(backend.generate(spec))
    status = RequestStatus.TIMED_OUT
    error_type = "PilotAttemptTimeout"
    try:
        done, _ = await asyncio.wait((task,), timeout=timeout_s)
        if done:
            return task.result()
    except asyncio.CancelledError:
        _consume_cancellation()
        status, error_type = RequestStatus.CANCELLED, "PilotUserCancellation"
    except Exception as exc:  # noqa: BLE001 - every dispatched backend exception needs a row
        return BackendResult(
            request_id=spec.request_id,
            content="",
            input_tokens=None,
            output_tokens_actual=None,
            client_send_ns=sent_ns,
            client_received_ns=time.perf_counter_ns(),
            request_status=RequestStatus.FAILED,
            censored=True,
            error_type=type(exc).__name__,
        )
    partial, interrupted = await _drain(task)
    if interrupted:
        status, error_type = RequestStatus.CANCELLED, "PilotUserCancellation"
    if partial is None:
        partial = BackendResult(
            request_id=spec.request_id,
            content="",
            input_tokens=None,
            output_tokens_actual=None,
            client_send_ns=sent_ns,
            client_received_ns=time.perf_counter_ns(),
        )
    return replace(partial, request_status=status, censored=True, error_type=error_type)


@dataclass(frozen=True, slots=True)
class _OneResultBackend:
    result: BackendResult

    async def generate(self, spec: RequestSpec) -> BackendResult:
        return self.result


def _json(raw: bytes) -> object:
    value = json.loads(raw)
    if canonical_json_bytes(value) != raw:
        raise ValueError("pilot JSON inputs must be canonical")
    return value


def _prompt(value: object, *, seed: int, namespace: str) -> PromptEntry:
    if not isinstance(value, dict):
        raise TypeError("prompt entry must be an object")
    entry = PromptEntry(**{**value, "family": PromptFamily(value["family"])})
    if (
        type(entry.seed) is not int
        or entry.seed != seed
        or type(entry.input_tokens) is not int
        or entry.input_tokens <= 0
        or type(entry.variant_index) is not int
        or entry.variant_index < 0
        or not isinstance(entry.prompt, str)
        or not entry.prompt
        or not entry.prompt_id.startswith(f"{namespace}-")
        or hashlib.sha256(entry.prompt.encode()).hexdigest() != entry.prompt_sha256
    ):
        raise ValueError("prompt identity or checksum mismatch")
    return entry


@dataclass(frozen=True, slots=True)
class _Inputs:
    settings: PilotConfig
    prompts: dict[str, PromptEntry]
    warmup: PromptEntry | None
    plan: list[PlannedAttempt]
    artifacts: dict[str, bytes]
    digests: dict[str, str]
    environment: dict[str, object]


def _load_inputs(config: PilotRunConfig) -> _Inputs:
    if (
        not config.run_id
        or config.run_id in {".", ".."}
        or Path(config.run_id).name != config.run_id
        or "\\" in config.run_id
    ):
        raise ValueError("run ID must be one path component")
    if os.path.lexists(config.output_root / config.run_id):
        raise ValueError("run ID already exists")
    if config.backend_kind is not BackendKind.MLX:
        raise ValueError("WP2-A requires the MLX backend")
    if getattr(config.backend, "model", config.model) != config.model:
        raise ValueError("backend model does not match the pilot configuration")
    paths = {
        "protocol.toml": config.protocol_path,
        "pilot-config.toml": config.pilot_config_path,
        "prompt-bank.json": config.prompt_bank_path,
        "planned-workload.json": config.planned_workload_path,
        "environment.json": config.environment_manifest_path,
    }
    if not config.smoke:
        if config.warmup_prompt_path is None:
            raise ValueError("full pilot requires the warmup prompt")
        paths["warmup-prompt.json"] = config.warmup_prompt_path
    artifacts = {f"evidence/{name}": path.read_bytes() for name, path in paths.items()}
    digests = {name: hashlib.sha256(artifacts[f"evidence/{name}"]).hexdigest() for name in paths}
    snapshot = load_pilot_config_snapshot(config.pilot_config_path, config.protocol_path)
    # The existing loader validates locked constants. Check its snapshots against
    # the bytes retained above, rejecting concurrent edits before any dispatch.
    if (
        snapshot.digest != digests["pilot-config.toml"]
        or snapshot.protocol_digest != digests["protocol.toml"]
    ):
        raise ValueError("configuration changed during loading")
    settings = snapshot.config
    if type(config.seed) is not int or config.seed not in settings.seeds:
        raise ValueError("seed must be a configured workload seed")
    bank_value = _json(artifacts["evidence/prompt-bank.json"])
    if not isinstance(bank_value, list):
        raise TypeError("prompt bank must be an array")
    namespace = "smoke" if config.smoke else "measurement"
    bank = [_prompt(value, seed=config.seed, namespace=namespace) for value in bank_value]
    plan = build_measurement_plan(settings, bank, seed=config.seed, smoke=config.smoke)
    if artifacts["evidence/planned-workload.json"] != canonical_json_bytes(plan):
        raise ValueError("planned workload does not match the frozen prompt bank and seed")
    warmup = None
    if not config.smoke:
        warmup = _prompt(
            _json(artifacts["evidence/warmup-prompt.json"]), seed=config.seed, namespace="warmup"
        )
        if warmup.input_tokens != settings.warmup_input_tokens or warmup.prompt in {
            entry.prompt for entry in bank
        }:
            raise ValueError("warmup prompt must be the separate reference workload")
    environment = _json(artifacts["evidence/environment.json"])
    if not isinstance(environment, dict):
        raise TypeError("environment must be an object")
    # Pilot captures explicitly name the pinned snapshot. An older E0 manifest
    # without this field is not a fresh pilot environment capture.
    if (
        environment.get("model_snapshot") != config.model
        or environment.get("model_revision") != _MODEL_REVISION
        or Path(config.model).name != _MODEL_REVISION
    ):
        raise ValueError("model snapshot/config mismatch")
    for key in ("hardware_json", "power_thermal_settings_json", "serving_config_json"):
        value = json.loads(environment[key])
        if not isinstance(value, dict) or not value:
            raise ValueError("environment record evidence must be a nonempty JSON object")
    if environment.get("engine_version") != "0.31.3":
        raise ValueError("pilot requires the pinned MLX-LM runtime")
    serving = json.loads(environment["serving_config_json"])
    if type(serving.get("prompt_cache_size")) is not int or serving["prompt_cache_size"] != 0:
        raise ValueError("pilot requires explicit zero prompt cache capacity")
    if "generation_mode" in serving and serving["generation_mode"] != settings.generation_mode:
        raise ValueError("serving generation mode contradicts the pilot configuration")
    if "temperature" in serving and (
        type(serving["temperature"]) not in (int, float)
        or serving["temperature"] != settings.temperature
    ):
        raise ValueError("serving temperature contradicts the pilot configuration")
    power = json.loads(environment["power_thermal_settings_json"])
    if power.get("thermal_warning") is True:
        raise ValueError("pilot cannot dispatch with an explicit thermal warning")
    return _Inputs(
        settings,
        {entry.prompt_id: entry for entry in bank},
        warmup,
        plan,
        artifacts,
        digests,
        environment,
    )


def _record(
    config: PilotRunConfig,
    inputs: _Inputs,
    *,
    started_at: datetime,
    finished_at: datetime | None = None,
    status: RunStatus = RunStatus.RUNNING,
    measurement_start: datetime | None = None,
    measurement_end: datetime | None = None,
    counts: dict[str, int] | None = None,
) -> RunRecord:
    environment = inputs.environment
    settings = inputs.settings
    return RunRecord(
        schema_version="1.0.0",
        run_id=config.run_id,
        seed=config.seed,
        run_status=status,
        started_at=started_at,
        finished_at=finished_at,
        backend_kind=config.backend_kind,
        hardware_json=environment["hardware_json"],
        os_version=environment["os_version"],
        driver_version=environment.get("driver_version"),
        cuda_version=environment.get("cuda_version"),
        power_thermal_settings_json=environment["power_thermal_settings_json"],
        model_name=config.model,
        model_revision=environment["model_revision"],
        engine_version=environment["engine_version"],
        serving_config_json=environment["serving_config_json"],
        workload_generator_version="wp2a-1.0.0",
        workload_config_json=canonical_json_bytes(
            {
                "target_load_kind": settings.target_load_kind,
                "usage_scope": settings.usage_scope,
                "request_seed_enabled": False,
                "seed_scope": "prompt_variants_and_cell_order_only",
                "digests": inputs.digests,
                "phase_counts": counts or {},
            }
        ).decode(),
        warmup_policy_json=canonical_json_bytes(
            {
                key: value
                for key, value in settings.model_dump().items()
                if key.startswith("warmup_")
            }
        ).decode(),
        measurement_window_start_at=measurement_start,
        measurement_window_end_at=measurement_end,
        arrival_process=settings.arrival_process,
        target_load=settings.target_load,
        generation_mode=GenerationMode.NATURAL_EOS,
        deadlines_ms=[settings.client_deadline_ms],
        logs_json=canonical_json_bytes(environment.get("raw_captures", {})).decode(),
        checksums_json=canonical_json_bytes(inputs.digests).decode(),
    )


def _token_error(row: RequestRecord) -> str | None:
    if row.output_tokens_actual is not None and row.output_tokens_actual > row.output_tokens_max:
        return "output_token_mismatch"
    if row.input_tokens is not None and row.input_tokens != row.expected_input_tokens:
        return "input_token_mismatch"
    if row.request_status is RequestStatus.COMPLETED and (
        row.input_tokens is None or row.output_tokens_actual is None
    ):
        return "completed_usage_missing"
    return None


async def run_pilot(config: PilotRunConfig) -> PilotExecutionReport:
    """Consume preverified token inventories; publish only actual dispatched rows.

    Tokenizer preparation/verification belongs to the preparation command. This
    boundary rechecks hashes, phase/grid/order and model/config bindings locally.
    """
    planned = 12 if config.smoke else 240
    started_at = datetime.now(UTC)
    try:
        inputs = _load_inputs(config)
        _record(config, inputs, started_at=started_at)  # validate before dispatch
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return PilotExecutionReport(
            "FAILED",
            ("pre_dispatch_validation_failed",),
            config.run_id,
            None,
            planned,
            0,
            0,
            planned,
            0,
        )
    settings = inputs.settings
    origin = monotonic()
    warmup_rows: list[RequestRecord] = []
    measurement_rows: list[RequestRecord] = []
    measurement_start = measurement_end = None
    reasons: list[str] = []
    status: PilotStatus = "SMOKE_COMPLETE_UNVALIDATED" if config.smoke else "COMPLETE_UNVALIDATED"
    consecutive_failures = 0
    user_interrupted = False

    async def attempt(
        entry: PromptEntry, request_id: str, output_max: int, cell_id: str, timeout_s: float
    ) -> RequestRecord:
        nonlocal user_interrupted
        spec = RequestSpec(
            request_id=request_id,
            prompt=entry.prompt,
            expected_input_tokens=entry.input_tokens,
            output_tokens_max=output_max,
            generation_mode=GenerationMode.NATURAL_EOS,
            temperature=settings.temperature,
            deadline_ms=settings.client_deadline_ms,
        )
        result = await _generate_with_timeout(config.backend, spec, timeout_s)
        # No MLX server durations have been qualified. Preserve client clocks only.
        if isinstance(result, BackendResult):
            # Keep the interruption even if row normalization changes the status.
            user_interrupted |= result.error_type == "PilotUserCancellation"
            result = replace(result, raw_metrics={})
            if (
                result.request_status is RequestStatus.COMPLETED
                and result.output_tokens_actual is not None
                and result.output_tokens_actual > output_max
            ):
                # Schema v1 forbids an over-cap COMPLETED row. Preserve observed
                # usage in a failed attempt and stop on the explicit token error.
                result = replace(
                    result,
                    request_status=RequestStatus.FAILED,
                    censored=True,
                    error_type="PilotOutputTokenMismatch",
                )
        normalization = asyncio.create_task(
            run_open_loop(
                [ScheduledRequest(spec, 0.0)],
                _OneResultBackend(result),
                config.run_id,
                config.seed,
                workload_cell_id=cell_id,
            )
        )
        while True:
            try:
                # The real backend is drained. Finish retaining its result while
                # the pilot, not the runner, owns any new user interruption.
                rows = await asyncio.shield(normalization)
                return rows[0]
            except asyncio.CancelledError:
                user_interrupted = True
                _consume_cancellation()

    def stop_reason(row: RequestRecord) -> str | None:
        nonlocal consecutive_failures
        if user_interrupted or row.request_status is RequestStatus.CANCELLED:
            return "user_cancellation"
        if reason := _token_error(row):
            return reason
        if row.request_status is RequestStatus.COMPLETED:
            consecutive_failures = 0
        else:
            consecutive_failures += 1
        return (
            "consecutive_failure_limit"
            if consecutive_failures >= settings.consecutive_failure_limit
            else None
        )

    if not config.smoke:
        assert inputs.warmup is not None
        while True:
            elapsed = monotonic() - origin
            decision = evaluate_warmup(warmup_rows, settings, elapsed)
            if elapsed >= settings.run_timeout_s:
                status = "WARMUP_NOT_STABLE"
                reasons.append("run_time_limit")
                break
            if decision.terminal:
                if not decision.passed:
                    status = "WARMUP_NOT_STABLE"
                    reasons.append(decision.reason)
                break
            row = await attempt(
                inputs.warmup,
                f"warmup-{config.run_id}-{len(warmup_rows)}",
                settings.warmup_output_max,
                "warmup-reference",
                min(
                    settings.request_timeout_s,
                    settings.warmup_max_seconds - elapsed,
                    settings.run_timeout_s - elapsed,
                ),
            )
            warmup_rows.append(row)
            if reason := stop_reason(row):
                status = "PARTIAL"
                reasons.append(reason)
                break
    if not reasons:
        for item in inputs.plan:
            remaining = settings.run_timeout_s - (monotonic() - origin)
            if remaining <= 0:
                status = "PARTIAL"
                reasons.append("run_time_limit")
                break
            if measurement_start is None:
                measurement_start = datetime.now(UTC)
            row = await attempt(
                inputs.prompts[item.prompt_id],
                item.request_id,
                item.output_tokens_max,
                item.workload_cell_id,
                min(settings.request_timeout_s, remaining),
            )
            measurement_rows.append(row)
            measurement_end = datetime.now(UTC)
            if reason := stop_reason(row):
                status = "PARTIAL"
                reasons.append(reason)
                break
    counts = {
        "planned_measurement": planned,
        "attempted_measurement": len(measurement_rows),
        "completed_measurement": sum(
            row.request_status is RequestStatus.COMPLETED for row in measurement_rows
        ),
        "undispatched_measurement": planned - len(measurement_rows),
        "warmup_attempted": len(warmup_rows),
    }
    requests = tuple(warmup_rows + measurement_rows)
    run_dir = config.output_root / config.run_id
    summary = {
        "status": status,
        "reasons": reasons,
        "run_id": config.run_id,
        "usage_scope": settings.usage_scope,
        **counts,
        "warmup_request_ids": [row.request_id for row in warmup_rows],
        "measurement_request_ids": [row.request_id for row in measurement_rows],
    }
    artifacts = {
        **inputs.artifacts,
        "evidence/execution-summary.json": canonical_json_bytes(summary),
    }
    run = _record(
        config,
        inputs,
        started_at=started_at,
        finished_at=datetime.now(UTC),
        status=RunStatus.ABORTED if reasons else RunStatus.COMPLETED,
        measurement_start=measurement_start,
        measurement_end=measurement_end,
        counts=counts,
    )
    write_run_bundle(run_dir, run, requests, [], artifacts=artifacts)
    return PilotExecutionReport(
        status, tuple(reasons), config.run_id, run_dir, requests=requests, **counts
    )
