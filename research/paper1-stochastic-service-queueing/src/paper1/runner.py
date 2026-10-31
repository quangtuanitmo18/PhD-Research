"""Open-loop asynchronous dispatch for precomputed request schedules."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Sequence
from dataclasses import dataclass

from paper1.backends import BackendResult, InferenceBackend
from paper1.latency import apply_server_metrics, derive_client_metrics
from paper1.records import MetricQualification, RequestRecord, RequestStatus
from paper1.telemetry import parse_vllm_metrics
from paper1.workload import RequestSpec, ScheduledRequest

_SCHEMA_VERSION = "1.0.0"


@dataclass(frozen=True, slots=True)
class _AttemptOutcome:
    value: BackendResult | BaseException | object
    fallback_send_ns: int
    fallback_received_ns: int


async def _invoke_backend(
    backend: InferenceBackend,
    spec: RequestSpec,
) -> _AttemptOutcome:
    fallback_send_ns = time.perf_counter_ns()
    try:
        value: BackendResult | BaseException | object = await backend.generate(spec)
    except asyncio.CancelledError as exc:
        value = exc
    except Exception as exc:  # noqa: BLE001 - every attempted request needs a row
        value = exc
    return _AttemptOutcome(
        value=value,
        fallback_send_ns=fallback_send_ns,
        fallback_received_ns=time.perf_counter_ns(),
    )


def _failure_status(exc: BaseException) -> RequestStatus:
    if isinstance(exc, asyncio.CancelledError):
        return RequestStatus.CANCELLED
    if isinstance(exc, TimeoutError):
        return RequestStatus.TIMED_OUT
    return RequestStatus.FAILED


def _consume_current_task_cancellation() -> None:
    task = asyncio.current_task()
    if task is None:
        return
    pending_requests = task.cancelling()
    for _ in range(pending_requests):
        task.uncancel()


async def _cancel_and_drain(
    tasks: Sequence[asyncio.Task[_AttemptOutcome]],
) -> list[_AttemptOutcome | BaseException]:
    while True:
        for task in tasks:
            if not task.done():
                task.cancel()
        try:
            return await asyncio.gather(*tasks, return_exceptions=True)
        except asyncio.CancelledError:
            _consume_current_task_cancellation()


def _failure_record(
    *,
    scheduled: ScheduledRequest,
    run_id: str,
    seed: int,
    workload_cell_id: str,
    offered_concurrency: int,
    client_send_ns: int,
    client_received_ns: int,
    exc: BaseException,
) -> RequestRecord:
    return derive_client_metrics(
        RequestRecord(
            schema_version=_SCHEMA_VERSION,
            run_id=run_id,
            request_id=scheduled.spec.request_id,
            seed=seed,
            workload_cell_id=workload_cell_id,
            input_tokens=None,
            expected_input_tokens=scheduled.spec.expected_input_tokens,
            output_tokens_max=scheduled.spec.output_tokens_max,
            deadline_ms=scheduled.spec.deadline_ms,
            output_tokens_actual=None,
            offered_concurrency=offered_concurrency,
            admitted_concurrency=None,
            admitted_queue_length=None,
            request_status=_failure_status(exc),
            client_send_ns=client_send_ns,
            client_received_ns=client_received_ns,
            metric_source="client",
            metric_qualification=MetricQualification.CLIENT_ONLY,
            censored=True,
            error_type=type(exc).__name__,
        )
    )


def _result_record(
    *,
    scheduled: ScheduledRequest,
    result: BackendResult,
    run_id: str,
    seed: int,
    workload_cell_id: str,
    offered_concurrency: int,
) -> RequestRecord:
    if result.request_id != scheduled.spec.request_id:
        raise ValueError("backend result request_id does not match the scheduled request")

    record = RequestRecord(
        schema_version=_SCHEMA_VERSION,
        run_id=run_id,
        request_id=scheduled.spec.request_id,
        seed=seed,
        workload_cell_id=workload_cell_id,
        # This is observed backend usage only. Workload expectation has its own field.
        input_tokens=result.input_tokens,
        expected_input_tokens=scheduled.spec.expected_input_tokens,
        output_tokens_max=scheduled.spec.output_tokens_max,
        deadline_ms=scheduled.spec.deadline_ms,
        output_tokens_actual=result.output_tokens_actual,
        offered_concurrency=offered_concurrency,
        admitted_concurrency=None,
        admitted_queue_length=None,
        request_status=result.request_status,
        finish_reason=result.finish_reason,
        client_send_ns=result.client_send_ns,
        client_first_token_ns=result.client_first_token_ns,
        client_received_ns=result.client_received_ns,
        metric_source="client",
        metric_qualification=MetricQualification.CLIENT_ONLY,
        censored=result.censored,
        error_type=result.error_type,
    )
    record = derive_client_metrics(record)
    if result.raw_metrics:
        record = apply_server_metrics(record, parse_vllm_metrics(result.raw_metrics))
    return record


def _normalize_outcome(
    *,
    scheduled: ScheduledRequest,
    outcome: _AttemptOutcome | BaseException,
    run_id: str,
    seed: int,
    workload_cell_id: str,
    offered_concurrency: int,
) -> RequestRecord:
    if isinstance(outcome, BaseException):
        now_ns = time.perf_counter_ns()
        return _failure_record(
            scheduled=scheduled,
            run_id=run_id,
            seed=seed,
            workload_cell_id=workload_cell_id,
            offered_concurrency=offered_concurrency,
            client_send_ns=now_ns,
            client_received_ns=now_ns,
            exc=outcome,
        )

    value = outcome.value
    if isinstance(value, BaseException):
        return _failure_record(
            scheduled=scheduled,
            run_id=run_id,
            seed=seed,
            workload_cell_id=workload_cell_id,
            offered_concurrency=offered_concurrency,
            client_send_ns=outcome.fallback_send_ns,
            client_received_ns=outcome.fallback_received_ns,
            exc=value,
        )
    if not isinstance(value, BackendResult):
        value = TypeError("backend.generate() must return BackendResult")
        return _failure_record(
            scheduled=scheduled,
            run_id=run_id,
            seed=seed,
            workload_cell_id=workload_cell_id,
            offered_concurrency=offered_concurrency,
            client_send_ns=outcome.fallback_send_ns,
            client_received_ns=outcome.fallback_received_ns,
            exc=value,
        )

    try:
        return _result_record(
            scheduled=scheduled,
            result=value,
            run_id=run_id,
            seed=seed,
            workload_cell_id=workload_cell_id,
            offered_concurrency=offered_concurrency,
        )
    except Exception as exc:  # noqa: BLE001 - normalization failures remain observable rows
        return _failure_record(
            scheduled=scheduled,
            run_id=run_id,
            seed=seed,
            workload_cell_id=workload_cell_id,
            offered_concurrency=offered_concurrency,
            client_send_ns=outcome.fallback_send_ns,
            client_received_ns=outcome.fallback_received_ns,
            exc=exc,
        )


async def run_open_loop(
    schedule: Sequence[ScheduledRequest],
    backend: InferenceBackend,
    run_id: str,
    seed: int,
    *,
    workload_cell_id: str,
) -> list[RequestRecord]:
    """Dispatch at absolute offsets, drain all attempts, and preserve schedule order."""

    if not workload_cell_id.strip():
        raise ValueError("workload_cell_id must not be blank")

    loop = asyncio.get_running_loop()
    origin = loop.time()
    dispatched: list[ScheduledRequest] = []
    tasks: list[asyncio.Task[_AttemptOutcome]] = []
    offered_concurrency: list[int] = []
    outstanding: set[asyncio.Task[_AttemptOutcome]] = set()

    cancelled = False
    try:
        for scheduled in schedule:
            delay_s = origin + scheduled.offset_s - loop.time()
            if delay_s > 0:
                await asyncio.sleep(delay_s)
            outstanding.difference_update(
                task for task in tuple(outstanding) if task.done()
            )
            task = asyncio.create_task(_invoke_backend(backend, scheduled.spec))
            dispatched.append(scheduled)
            tasks.append(task)
            outstanding.add(task)
            offered_concurrency.append(len(outstanding))
            task.add_done_callback(outstanding.discard)
    except asyncio.CancelledError:
        _consume_current_task_cancellation()
        cancelled = True

    if cancelled:
        outcomes = await _cancel_and_drain(tasks)
    else:
        try:
            outcomes = await asyncio.gather(*tasks, return_exceptions=True)
        except asyncio.CancelledError:
            _consume_current_task_cancellation()
            outcomes = await _cancel_and_drain(tasks)

    return [
        _normalize_outcome(
            scheduled=scheduled,
            outcome=outcome,
            run_id=run_id,
            seed=seed,
            workload_cell_id=workload_cell_id,
            offered_concurrency=offered,
        )
        for scheduled, outcome, offered in zip(
            dispatched, outcomes, offered_concurrency, strict=True
        )
    ]
