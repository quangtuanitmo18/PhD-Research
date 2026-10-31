"""Deterministic test doubles shared by backend and runner tests."""

import asyncio
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from paper1.backends import BackendResult
from paper1.backends.openai_stream import OpenAIStreamingBackend
from paper1.records import BackendKind, GenerationMode, MetricQualification, RequestStatus
from paper1.workload import RequestSpec, ScheduledRequest


class PilotTrackingBackend:
    """Controlled client observations, including cancellation converted into a result."""

    def __init__(
        self, *, delay_s: float = 0.0, return_partial_on_cancel: bool = False,
        statuses: Sequence[RequestStatus] = (), result_updates: Mapping[str, object] | None = None,
        on_complete: Callable[[], object] | None = None,
    ) -> None:
        self.delay_s = delay_s
        self.return_partial_on_cancel = return_partial_on_cancel
        self.statuses = statuses
        self.result_updates = dict(result_updates or {})
        self.on_complete = on_complete
        self.specs: list[RequestSpec] = []
        self.active = self.maximum_active = self.cancelled = 0
        self.started = asyncio.Event()

    async def generate(self, spec: RequestSpec) -> BackendResult:
        index = len(self.specs)
        self.specs.append(spec)
        self.active += 1
        self.maximum_active = max(self.maximum_active, self.active)
        self.started.set()
        send = time.perf_counter_ns()
        status = self.statuses[index] if index < len(self.statuses) else RequestStatus.COMPLETED
        result = BackendResult(
            request_id=spec.request_id, content="ok", input_tokens=spec.expected_input_tokens,
            output_tokens_actual=2, client_send_ns=send, client_first_token_ns=send + 1_000_000,
            client_received_ns=send + 10_000_000, request_status=status,
            censored=status is not RequestStatus.COMPLETED, finish_reason="stop",
        )
        try:
            await asyncio.sleep(self.delay_s)
            if self.on_complete is not None:
                self.on_complete()
            return replace(result, **self.result_updates)
        except asyncio.CancelledError:
            self.cancelled += 1
            if not self.return_partial_on_cancel:
                raise
            return replace(
                result, content="partial", output_tokens_actual=1,
                request_status=RequestStatus.CANCELLED, censored=True,
            )
        finally:
            self.active -= 1


@dataclass(frozen=True, slots=True)
class FakeDelta:
    content: str | None


@dataclass(frozen=True, slots=True)
class FakeChoice:
    delta: FakeDelta
    finish_reason: str | None = None


@dataclass(frozen=True, slots=True)
class FakeUsage:
    prompt_tokens: int
    completion_tokens: int


@dataclass(frozen=True, slots=True)
class FakeChunk:
    """Subset of an OpenAI chat completion chunk consumed by the adapter."""

    choices: Sequence[FakeChoice]
    usage: FakeUsage | None = None
    model_extra: Mapping[str, object] | None = None
    id: str | None = None


class FakeAsyncStream:
    """Fixed async chunk stream that can terminate with a controlled failure."""

    def __init__(
        self,
        chunks: Sequence[FakeChunk],
        *,
        terminal_error: BaseException | None = None,
    ) -> None:
        self._chunks = iter(chunks)
        self._terminal_error = terminal_error
        self._raised_terminal_error = False

    @classmethod
    def from_payloads(
        cls,
        *,
        content_chunks: Sequence[str | None],
        usage: Mapping[str, int] | None = None,
        metrics: Mapping[str, object] | None = None,
        finish_reason: str = "stop",
    ) -> "FakeAsyncStream":
        chunks = [
            FakeChunk(
                choices=[
                    FakeChoice(
                        FakeDelta(content),
                        finish_reason if index == len(content_chunks) - 1 else None,
                    )
                ]
            )
            for index, content in enumerate(content_chunks)
        ]
        final_usage = (
            FakeUsage(
                prompt_tokens=usage["prompt_tokens"],
                completion_tokens=usage["completion_tokens"],
            )
            if usage is not None
            else None
        )
        chunks.append(
            FakeChunk(
                choices=[],
                usage=final_usage,
                model_extra={"metrics": dict(metrics)} if metrics is not None else {},
            )
        )
        return cls(chunks)

    def __aiter__(self) -> "FakeAsyncStream":
        return self

    async def __anext__(self) -> FakeChunk:
        try:
            return next(self._chunks)
        except StopIteration:
            if self._terminal_error is not None and not self._raised_terminal_error:
                self._raised_terminal_error = True
                raise self._terminal_error
            raise StopAsyncIteration from None


class _FakeStreamFactory:
    def __init__(self, stream: FakeAsyncStream) -> None:
        self.stream = stream
        self.payload: dict[str, Any] | None = None

    async def __call__(self, **payload: Any) -> FakeAsyncStream:
        self.payload = payload
        return self.stream


def backend_with_fake_stream(stream: FakeAsyncStream) -> OpenAIStreamingBackend:
    """Return a localhost backend whose external stream boundary is replaced."""

    backend = OpenAIStreamingBackend(
        base_url="http://localhost:8000/v1",
        model="test-model",
        api_key_env=None,
    )
    backend._stream_factory = _FakeStreamFactory(stream)
    return backend


def make_spec(request_id: str = "req-1") -> RequestSpec:
    """Return an eight-input-token, two-output-token request fixture."""

    return RequestSpec(
        request_id=request_id,
        prompt="deterministic test prompt",
        expected_input_tokens=8,
        output_tokens_max=2,
        generation_mode=GenerationMode.NATURAL_EOS,
        temperature=0.0,
        deadline_ms=1_000.0,
    )


class ControlledBackend:
    """Backend with per-request delays and outcomes for open-loop runner tests."""

    def __init__(
        self,
        completion_delay_s: float = 0.0,
        *,
        completion_delays_s: Mapping[str, float] | None = None,
        outcomes: Mapping[str, BackendResult | BaseException] | None = None,
    ) -> None:
        self.completion_delay_s = completion_delay_s
        self.completion_delays_s = dict(completion_delays_s or {})
        self.outcomes = dict(outcomes or {})
        self.dispatch_times: list[float] = []
        self.completion_order: list[str] = []
        self.active_tasks: set[asyncio.Task[object]] = set()
        self._dispatch_condition = asyncio.Condition()

    async def generate(self, spec: RequestSpec) -> BackendResult:
        loop = asyncio.get_running_loop()
        current_task = asyncio.current_task()
        assert current_task is not None
        self.active_tasks.add(current_task)
        async with self._dispatch_condition:
            self.dispatch_times.append(loop.time())
            self._dispatch_condition.notify_all()
        try:
            client_send_ns = time.perf_counter_ns()
            await asyncio.sleep(
                self.completion_delays_s.get(spec.request_id, self.completion_delay_s)
            )
            self.completion_order.append(spec.request_id)

            outcome = self.outcomes.get(spec.request_id)
            if isinstance(outcome, BaseException):
                raise outcome
            if outcome is not None:
                return outcome

            return BackendResult(
                request_id=spec.request_id,
                content="ok",
                input_tokens=spec.expected_input_tokens,
                output_tokens_actual=spec.output_tokens_max,
                client_send_ns=client_send_ns,
                client_first_token_ns=client_send_ns,
                client_received_ns=time.perf_counter_ns(),
                finish_reason="stop",
                request_status=RequestStatus.COMPLETED,
            )
        finally:
            self.active_tasks.discard(current_task)

    async def wait_for_dispatch_count(self, count: int) -> None:
        """Wait deterministically until at least ``count`` calls have started."""

        async with self._dispatch_condition:
            await self._dispatch_condition.wait_for(lambda: len(self.dispatch_times) >= count)

    async def cancel_active_tasks(self) -> None:
        """Clean up active fake calls after an intentionally failing test."""

        tasks = tuple(self.active_tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def make_schedule(offsets_s: Sequence[float]) -> list[ScheduledRequest]:
    """Build a deterministic schedule whose IDs preserve the input order."""

    return [
        ScheduledRequest(spec=make_spec(request_id=f"req-{index}"), offset_s=offset_s)
        for index, offset_s in enumerate(offsets_s)
    ]


class E0FakeBackend:
    """Deterministic, socket-free E0 backend with fixed usage observations."""

    def __init__(
        self,
        metrics: Mapping[str, object] | None,
        *,
        failed_request_ids: Sequence[str] = (),
    ) -> None:
        self.metrics = dict(metrics or {})
        self.failed_request_ids = set(failed_request_ids)
        self.specs: list[RequestSpec] = []
        self._next_send_ns = 1_000

    async def generate(self, spec: RequestSpec) -> BackendResult:
        self.specs.append(spec)
        send_ns = self._next_send_ns
        self._next_send_ns += 10
        if spec.request_id in self.failed_request_ids:
            return BackendResult(
                request_id=spec.request_id,
                content="",
                input_tokens=None,
                output_tokens_actual=None,
                client_send_ns=send_ns,
                client_received_ns=send_ns + 1,
                request_status=RequestStatus.REJECTED,
                censored=True,
                error_type="Overloaded",
            )
        return BackendResult(
            request_id=spec.request_id,
            content="ok",
            input_tokens=4,
            output_tokens_actual=3,
            raw_metrics=dict(self.metrics),
            client_send_ns=send_ns,
            client_first_token_ns=send_ns + 1,
            client_received_ns=send_ns + 2,
            finish_reason="stop",
            request_status=RequestStatus.COMPLETED,
            metric_qualification=(
                MetricQualification.UNQUALIFIED_SERVER
                if self.metrics
                else MetricQualification.CLIENT_ONLY
            ),
        )


def valid_vllm_metrics() -> dict[str, object]:
    """Return hand-checked, single-sequence vLLM request metrics."""

    return {
        "queue_time_ms": 3.0,
        "time_to_first_token_ms": 20.0,
        "generation_time_ms": 70.0,
        "n": 1,
    }


def run_e0_with_backend(
    tmp_path: Path,
    *,
    backend: str,
    metrics: Mapping[str, object] | None,
):
    """Run E0 through its public API using a deterministic local fake."""

    from paper1.e0 import E0Config, EnvironmentEvidence, run_e0

    backend_kind = BackendKind(backend.upper())
    fake_backend = E0FakeBackend(metrics)
    is_vllm = backend_kind is BackendKind.VLLM
    return run_e0(
        E0Config(
            backend=fake_backend,
            backend_kind=backend_kind,
            model="unit-test-model",
            protocol_path=Path(__file__).parents[1] / "configs" / "protocol-v1.toml",
            output_root=tmp_path,
            seed=11,
            request_count=4,
            models_probe=lambda: ("unit-test-model",),
            vllm_version="0.25.0",
            vllm_command_line_flags=("--enable-per-request-metrics",),
            vllm_version_compatibility_verified=True,
            environment=EnvironmentEvidence(
                model_revision="unit-test-revision",
                hardware_json=(
                    '{"gpu_name":"test-gpu","gpu_uuid":"GPU-test"}'
                    if is_vllm
                    else '{"platform":"macOS","chip":"Apple M3"}'
                ),
                os_version="test-os",
                driver_version="570.00" if is_vllm else None,
                cuda_version="12.8" if is_vllm else None,
                power_thermal_settings_json=(
                    '{"power_limit_w":"300","thermal_state":"nominal"}'
                    if is_vllm
                    else '{"power_mode":"default","thermal_state":"nominal"}'
                ),
                engine_version="0.25.0" if is_vllm else "mlx-lm-0.1.0",
                serving_config_json=(
                    '{"max_num_seqs":"32","scheduler_policy":"fcfs"}'
                    if is_vllm
                    else '{"context_length":"8192","generation_mode":"natural_eos"}'
                ),
                raw_captures=(
                    {
                        "linux_release": "NAME=Test Linux\n",
                        "nvidia_smi": "GPU test-gpu\n",
                        "cuda_version": "CUDA Version 12.8\n",
                        "vllm_version": "vLLM 0.25.0\n",
                    }
                    if is_vllm
                    else {
                        "macos_version": "ProductVersion: 15.0\n",
                        "system_info": "Chip: Apple M3\n",
                        "mlx_version": "mlx-lm 0.1.0\n",
                    }
                ),
            ),
        )
    )
