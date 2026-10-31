import asyncio
from dataclasses import replace

import pytest

from paper1.backends import BackendResult
from paper1.records import MetricQualification, RequestStatus
from paper1.runner import run_open_loop
from tests.fakes import ControlledBackend, make_schedule


class _DiscardCallbackSuppressedTask(asyncio.Task[object]):
    """Task that withholds set.discard callbacks while delivering all others."""

    def add_done_callback(self, callback: object, *, context: object = None) -> None:
        if (
            getattr(callback, "__name__", None) == "discard"
            and isinstance(getattr(callback, "__self__", None), set)
        ):
            return
        super().add_done_callback(callback, context=context)  # type: ignore[arg-type]


def _backend_result(
    request_id: str,
    status: RequestStatus,
    *,
    input_tokens: int | None = None,
    output_tokens_actual: int | None = None,
    raw_metrics: dict[str, object] | None = None,
    censored: bool = True,
    error_type: str | None = None,
) -> BackendResult:
    return BackendResult(
        request_id=request_id,
        content="",
        input_tokens=input_tokens,
        output_tokens_actual=output_tokens_actual,
        raw_metrics=raw_metrics or {},
        client_send_ns=1_000_000,
        client_first_token_ns=3_000_000 if status is RequestStatus.COMPLETED else None,
        client_received_ns=6_000_000,
        finish_reason="stop" if status is RequestStatus.COMPLETED else None,
        request_status=status,
        metric_qualification=MetricQualification.CLIENT_ONLY,
        censored=censored,
        error_type=error_type,
    )


@pytest.mark.asyncio
async def test_runner_dispatches_open_loop_and_tracks_offered_concurrency() -> None:
    backend = ControlledBackend(completion_delay_s=0.05)
    schedule = make_schedule(offsets_s=[0.0, 0.005, 0.010])

    rows = await run_open_loop(
        schedule,
        backend,
        run_id="r",
        seed=11,
        workload_cell_id="cell-1",
    )

    assert backend.dispatch_times[1] - backend.dispatch_times[0] >= 0.003
    assert backend.dispatch_times[2] - backend.dispatch_times[0] >= 0.008
    assert backend.dispatch_times[1] - backend.dispatch_times[0] < 0.02
    assert backend.dispatch_times[2] - backend.dispatch_times[1] < 0.02
    assert [row.offered_concurrency for row in rows] == [1, 2, 3]
    assert all(row.admitted_concurrency is None for row in rows)
    assert all(row.admitted_queue_length is None for row in rows)


@pytest.mark.asyncio
async def test_runner_offered_concurrency_excludes_completed_attempts() -> None:
    backend = ControlledBackend(completion_delay_s=0.001)

    rows = await run_open_loop(
        make_schedule(offsets_s=[0.0, 0.02]),
        backend,
        run_id="r",
        seed=11,
        workload_cell_id="cell-1",
    )

    assert [row.offered_concurrency for row in rows] == [1, 1]


@pytest.mark.asyncio
async def test_runner_purges_done_tasks_before_counting_offered_concurrency() -> None:
    loop = asyncio.get_running_loop()
    original_factory = loop.get_task_factory()

    def suppress_discard_callback_factory(
        loop: asyncio.AbstractEventLoop,
        coroutine: object,
        context: object = None,
    ) -> asyncio.Task[object]:
        return _DiscardCallbackSuppressedTask(  # type: ignore[arg-type]
            coroutine,
            loop=loop,
            context=context,  # type: ignore[arg-type]
        )

    loop.set_task_factory(suppress_discard_callback_factory)  # type: ignore[arg-type]
    try:
        rows = await run_open_loop(
            make_schedule(offsets_s=[0.0, 0.02]),
            ControlledBackend(completion_delay_s=0.001),
            run_id="r",
            seed=11,
            workload_cell_id="cell-1",
        )
    finally:
        loop.set_task_factory(original_factory)

    assert [row.offered_concurrency for row in rows] == [1, 1]


@pytest.mark.asyncio
async def test_runner_cancellation_during_dispatch_sleep_drains_attempted_requests() -> None:
    backend = ControlledBackend(completion_delay_s=10.0)
    runner_task = asyncio.create_task(
        run_open_loop(
            make_schedule(offsets_s=[0.0, 1.0]),
            backend,
            run_id="r",
            seed=11,
            workload_cell_id="cell-1",
        )
    )
    await backend.wait_for_dispatch_count(1)
    runner_task.cancel()

    try:
        rows = await runner_task
    finally:
        await backend.cancel_active_tasks()

    assert [row.request_id for row in rows] == ["req-0"]
    assert [row.request_status for row in rows] == [RequestStatus.CANCELLED]
    assert backend.active_tasks == set()
    assert runner_task.cancelling() == 0


@pytest.mark.asyncio
async def test_runner_cancellation_during_drain_returns_every_dispatched_request() -> None:
    backend = ControlledBackend(completion_delay_s=10.0)
    runner_task = asyncio.create_task(
        run_open_loop(
            make_schedule(offsets_s=[0.0, 0.001]),
            backend,
            run_id="r",
            seed=11,
            workload_cell_id="cell-1",
        )
    )
    await backend.wait_for_dispatch_count(2)
    runner_task.cancel()

    try:
        rows = await runner_task
    finally:
        await backend.cancel_active_tasks()

    assert [row.request_id for row in rows] == ["req-0", "req-1"]
    assert [row.request_status for row in rows] == [
        RequestStatus.CANCELLED,
        RequestStatus.CANCELLED,
    ]
    assert backend.active_tasks == set()
    assert runner_task.cancelling() == 0


@pytest.mark.asyncio
async def test_runner_preserves_schedule_order_while_draining_all_requests() -> None:
    backend = ControlledBackend(
        completion_delays_s={"req-0": 0.03, "req-1": 0.01, "req-2": 0.0}
    )
    schedule = make_schedule(offsets_s=[0.0, 0.001, 0.002])

    rows = await run_open_loop(
        schedule,
        backend,
        run_id="r",
        seed=11,
        workload_cell_id="cell-1",
    )

    assert backend.completion_order == ["req-2", "req-1", "req-0"]
    assert [row.request_id for row in rows] == ["req-0", "req-1", "req-2"]
    assert all(row.client_received_ns is not None for row in rows)


@pytest.mark.asyncio
async def test_runner_retains_failures_and_never_substitutes_expected_usage() -> None:
    schedule = make_schedule(offsets_s=[0.0, 0.001, 0.002, 0.003, 0.004])
    original_offsets = [request.offset_s for request in schedule]
    backend = ControlledBackend(
        outcomes={
            "req-0": _backend_result("req-0", RequestStatus.REJECTED, error_type="Overloaded"),
            "req-1": _backend_result("req-1", RequestStatus.TIMED_OUT, error_type="TimeoutError"),
            "req-2": asyncio.CancelledError(),
            "req-3": RuntimeError("unexpected"),
            "req-4": _backend_result(
                "req-4",
                RequestStatus.COMPLETED,
                input_tokens=None,
                output_tokens_actual=2,
                censored=False,
            ),
        }
    )

    rows = await run_open_loop(
        schedule,
        backend,
        run_id="r",
        seed=11,
        workload_cell_id="cell-1",
    )

    assert [row.request_status for row in rows] == [
        RequestStatus.REJECTED,
        RequestStatus.TIMED_OUT,
        RequestStatus.CANCELLED,
        RequestStatus.FAILED,
        RequestStatus.COMPLETED,
    ]
    assert [request.offset_s for request in schedule] == original_offsets
    assert all(row.expected_input_tokens == 8 for row in rows)
    assert all(row.input_tokens is None for row in rows)
    assert rows[2].error_type == "CancelledError"
    assert rows[3].error_type == "RuntimeError"
    assert all(row.client_received_ns is not None for row in rows)


@pytest.mark.asyncio
async def test_runner_applies_client_latency_and_qualified_server_timing() -> None:
    backend = ControlledBackend(
        outcomes={
            "req-0": _backend_result(
                "req-0",
                RequestStatus.COMPLETED,
                input_tokens=7,
                output_tokens_actual=2,
                raw_metrics={
                    "queue_time_ms": 3.0,
                    "time_to_first_token_ms": 20.0,
                    "generation_time_ms": 70.0,
                },
                censored=False,
            )
        }
    )

    [row] = await run_open_loop(
        make_schedule(offsets_s=[0.0]),
        backend,
        run_id="r",
        seed=11,
        workload_cell_id="cell-1",
    )

    assert row.input_tokens == 7
    assert row.expected_input_tokens == 8
    assert row.deadline_ms == 1_000.0
    assert row.client_deadline_met is True
    assert row.server_deadline_met is True
    assert row.client_ttft_ms == 2.0
    assert row.client_total_ms == 5.0
    assert row.server_queue_ms == 3.0
    assert row.server_service_ms == 90.0
    assert row.server_total_ms == 93.0
    assert row.metric_source == "vllm.per_request_metrics"
    assert row.metric_qualification is MetricQualification.QUALIFIED_SERVER
    assert row.admitted_concurrency is None
    assert row.admitted_queue_length is None


@pytest.mark.asyncio
async def test_runner_propagates_each_request_deadline_exactly() -> None:
    schedule = make_schedule(offsets_s=[0.0])
    schedule[0] = replace(schedule[0], spec=replace(schedule[0].spec, deadline_ms=17.25))

    [row] = await run_open_loop(
        schedule, ControlledBackend(), run_id="r", seed=11, workload_cell_id="cell-1"
    )

    assert row.deadline_ms == 17.25


@pytest.mark.asyncio
async def test_runner_rejects_blank_workload_cell_id_before_dispatch() -> None:
    backend = ControlledBackend()

    with pytest.raises(ValueError, match="workload_cell_id must not be blank"):
        await run_open_loop(
            make_schedule(offsets_s=[0.0]),
            backend,
            run_id="r",
            seed=11,
            workload_cell_id="  ",
        )

    assert backend.dispatch_times == []
