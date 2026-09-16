import asyncio
from dataclasses import replace

import httpx2
import pytest
from openai import APIConnectionError, APIStatusError, APITimeoutError

from paper1.backends import openai_stream
from paper1.records import MetricQualification, RequestStatus
from tests.fakes import (
    FakeAsyncStream,
    FakeChoice,
    FakeChunk,
    FakeDelta,
    backend_with_fake_stream,
    make_spec,
)


class SuspendedAsyncStream:
    """Stream that exposes a deterministic suspension point to its test."""

    def __init__(self, chunk: FakeChunk | None = None) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self._chunk = chunk
        self._finished = False

    def __aiter__(self) -> "SuspendedAsyncStream":
        return self

    async def __anext__(self) -> FakeChunk:
        if self._finished:
            raise StopAsyncIteration
        self.entered.set()
        await self.release.wait()
        self._finished = True
        if self._chunk is None:
            raise StopAsyncIteration
        return self._chunk


@pytest.mark.asyncio
async def test_streaming_backend_records_first_and_last_chunk(monkeypatch) -> None:
    stream = FakeAsyncStream.from_payloads(
        content_chunks=["one", " two"],
        usage={"prompt_tokens": 8, "completion_tokens": 2},
        metrics={
            "queue_time_ms": 3.0,
            "time_to_first_token_ms": 20.0,
            "generation_time_ms": 10.0,
            "mean_itl_ms": 10.0,
        },
    )
    backend = backend_with_fake_stream(stream)
    clock = iter([1_000, 2_000, 3_000])
    monkeypatch.setattr(openai_stream.time, "perf_counter_ns", lambda: next(clock))

    result = await backend.generate(make_spec(request_id="req-stream"))

    assert result.request_id == "req-stream"
    assert result.content == "one two"
    assert result.input_tokens == 8
    assert result.output_tokens_actual == 2
    assert result.client_send_ns < result.client_first_token_ns <= result.client_received_ns
    assert result.finish_reason == "stop"
    assert result.request_status is RequestStatus.COMPLETED
    assert result.metric_qualification is MetricQualification.UNQUALIFIED_SERVER
    assert result.raw_metrics["queue_time_ms"] == 3.0


@pytest.mark.asyncio
async def test_first_token_time_ignores_empty_content_chunks(monkeypatch) -> None:
    stream = FakeAsyncStream.from_payloads(
        content_chunks=[None, "", "token"],
        usage={"prompt_tokens": 8, "completion_tokens": 1},
    )
    backend = backend_with_fake_stream(stream)
    clock = iter([10, 20, 30])
    monkeypatch.setattr(openai_stream.time, "perf_counter_ns", lambda: next(clock))

    result = await backend.generate(make_spec())

    assert result.client_send_ns == 10
    assert result.client_first_token_ns == 20
    assert result.client_received_ns == 30


@pytest.mark.asyncio
async def test_success_timestamp_precedes_metadata_parsing(monkeypatch) -> None:
    backend = backend_with_fake_stream(
        FakeAsyncStream.from_payloads(
            content_chunks=["token"],
            usage={"prompt_tokens": 8, "completion_tokens": 1},
        )
    )
    clock = iter([10, 20, 30, 40])
    parse_times: list[int] = []
    original_parser = openai_stream.OpenAIStreamingBackend._final_metadata

    def recording_parser(chunk: object) -> tuple[int | None, int | None, dict[str, object]]:
        parse_times.append(openai_stream.time.perf_counter_ns())
        return original_parser(chunk)

    monkeypatch.setattr(openai_stream.time, "perf_counter_ns", lambda: next(clock))
    monkeypatch.setattr(
        openai_stream.OpenAIStreamingBackend,
        "_final_metadata",
        staticmethod(recording_parser),
    )

    result = await backend.generate(make_spec())

    assert result.client_received_ns == 30
    assert parse_times == [40]


@pytest.mark.asyncio
async def test_missing_usage_and_metrics_remain_missing() -> None:
    backend = backend_with_fake_stream(
        FakeAsyncStream.from_payloads(content_chunks=[""], usage=None, metrics=None)
    )

    result = await backend.generate(make_spec())

    assert result.input_tokens is None
    assert result.output_tokens_actual is None
    assert result.raw_metrics == {}
    assert result.metric_qualification is MetricQualification.CLIENT_ONLY
    assert result.client_first_token_ns is None
    assert result.client_received_ns is not None
    assert not {"queue_ms", "service_ms", "total_ms"} & result.raw_metrics.keys()


@pytest.mark.asyncio
async def test_observed_zero_usage_is_not_treated_as_missing() -> None:
    backend = backend_with_fake_stream(
        FakeAsyncStream.from_payloads(
            content_chunks=[],
            usage={"prompt_tokens": 0, "completion_tokens": 0},
        )
    )

    result = await backend.generate(make_spec())

    assert result.input_tokens == 0
    assert result.output_tokens_actual == 0


@pytest.mark.asyncio
async def test_only_final_chunk_contributes_usage_and_raw_metrics() -> None:
    stream = FakeAsyncStream(
        [
            FakeChunk(
                choices=[],
                model_extra={"metrics": {"queue_time_ms": 99.0}},
            ),
            FakeChunk(choices=[], model_extra={}),
        ]
    )
    backend = backend_with_fake_stream(stream)

    result = await backend.generate(make_spec())

    assert result.input_tokens is None
    assert result.output_tokens_actual is None
    assert result.raw_metrics == {}
    assert result.metric_qualification is MetricQualification.CLIENT_ONLY


@pytest.mark.asyncio
async def test_request_payload_is_one_usage_bearing_stream() -> None:
    backend = backend_with_fake_stream(FakeAsyncStream.from_payloads(content_chunks=[]))
    spec = make_spec()

    result = await backend.generate(spec)

    factory = backend._stream_factory
    assert factory is not None
    payload = factory.payload
    assert payload == {
        "model": "test-model",
        "messages": [{"role": "user", "content": "deterministic test prompt"}],
        "max_tokens": 2,
        "temperature": 0.0,
        "n": 1,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    assert not hasattr(result, "prompt")


def _request() -> httpx2.Request:
    return httpx2.Request("POST", "http://localhost:8000/v1/chat/completions")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        (APITimeoutError(_request()), RequestStatus.TIMED_OUT),
        (APIConnectionError(request=_request()), RequestStatus.CONNECTION_ERROR),
        (
            APIStatusError(
                "server rejected request",
                response=httpx2.Response(503, request=_request()),
                body=None,
            ),
            RequestStatus.HTTP_ERROR,
        ),
        (RuntimeError("unexpected"), RequestStatus.FAILED),
    ],
)
async def test_failures_return_censored_results(
    error: Exception, expected_status: RequestStatus
) -> None:
    backend = backend_with_fake_stream(FakeAsyncStream([], terminal_error=error))

    result = await backend.generate(make_spec(request_id="req-failed"))

    assert result.request_id == "req-failed"
    assert result.request_status is expected_status
    assert result.error_type == type(error).__name__
    assert result.censored is True
    assert result.content == ""
    assert result.input_tokens is None
    assert result.output_tokens_actual is None
    assert result.client_received_ns is not None


@pytest.mark.asyncio
async def test_failure_timestamp_precedes_metadata_parsing(monkeypatch) -> None:
    backend = backend_with_fake_stream(
        FakeAsyncStream([], terminal_error=APITimeoutError(_request()))
    )
    clock = iter([10, 20, 30])
    parse_times: list[int] = []
    original_parser = openai_stream.OpenAIStreamingBackend._final_metadata

    def recording_parser(chunk: object) -> tuple[int | None, int | None, dict[str, object]]:
        parse_times.append(openai_stream.time.perf_counter_ns())
        return original_parser(chunk)

    monkeypatch.setattr(openai_stream.time, "perf_counter_ns", lambda: next(clock))
    monkeypatch.setattr(
        openai_stream.OpenAIStreamingBackend,
        "_final_metadata",
        staticmethod(recording_parser),
    )

    result = await backend.generate(make_spec())

    assert result.client_received_ns == 20
    assert parse_times == [30]


@pytest.mark.asyncio
async def test_connection_failure_during_stream_creation_returns_a_result() -> None:
    backend = backend_with_fake_stream(FakeAsyncStream([]))

    async def fail_before_stream(**payload: object) -> FakeAsyncStream:
        del payload
        raise APIConnectionError(request=_request())

    backend._stream_factory = fail_before_stream

    result = await backend.generate(make_spec(request_id="req-connect"))

    assert result.request_id == "req-connect"
    assert result.request_status is RequestStatus.CONNECTION_ERROR
    assert result.client_received_ns is not None
    assert result.censored is True


@pytest.mark.asyncio
async def test_timeout_preserves_partial_content_and_first_token_time() -> None:
    stream = FakeAsyncStream(
        [FakeChunk(choices=[FakeChoice(FakeDelta("partial"))])],
        terminal_error=TimeoutError(),
    )
    backend = backend_with_fake_stream(stream)

    result = await backend.generate(make_spec())

    assert result.request_status is RequestStatus.TIMED_OUT
    assert result.content == "partial"
    assert result.client_first_token_ns is not None


@pytest.mark.asyncio
async def test_cancellation_returns_a_censored_result() -> None:
    backend = backend_with_fake_stream(
        FakeAsyncStream([], terminal_error=asyncio.CancelledError())
    )

    result = await backend.generate(make_spec(request_id="req-cancelled"))

    assert result.request_id == "req-cancelled"
    assert result.request_status is RequestStatus.CANCELLED
    assert result.error_type == "CancelledError"
    assert result.censored is True


@pytest.mark.asyncio
async def test_task_cancellation_result_clears_all_accepted_cancel_requests() -> None:
    stream = SuspendedAsyncStream()
    backend = backend_with_fake_stream(stream)
    task = asyncio.create_task(backend.generate(make_spec(request_id="req-task-cancelled")))
    await stream.entered.wait()

    # Two accepted requests establish that returning a normal result must drain
    # the complete pending count, rather than decrementing it only once.
    assert task.cancel() is True
    assert task.cancel() is True
    assert task.cancelling() == 2

    result = await task

    assert result.request_status is RequestStatus.CANCELLED
    assert task.done() is True
    assert task.cancelled() is False
    assert task.cancelling() == 0


@pytest.mark.asyncio
async def test_deadline_is_not_used_as_a_transport_timeout() -> None:
    stream = SuspendedAsyncStream(FakeChunk(choices=[]))
    backend = backend_with_fake_stream(stream)
    spec = replace(make_spec(request_id="req-zero-deadline"), deadline_ms=0.0)
    task = asyncio.create_task(backend.generate(spec))
    await stream.entered.wait()

    stream.release.set()
    result = await task

    assert result.request_status is RequestStatus.COMPLETED
    assert result.error_type is None


def test_localhost_uses_dummy_key_instead_of_ambient_openai_key(
    monkeypatch, caplog
) -> None:
    captured: dict[str, object] = {}

    class ClientRecorder:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    monkeypatch.setenv("OPENAI_API_KEY", "ambient-secret-must-not-be-used")
    monkeypatch.setattr(openai_stream, "AsyncOpenAI", ClientRecorder)
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://127.0.0.1:8000/v1",
        model="test-model",
        api_key_env=None,
    )

    backend._get_client()

    assert captured["api_key"] == "local-unauthenticated"
    assert captured["max_retries"] == 0
    assert "ambient-secret-must-not-be-used" not in repr(backend)
    assert "ambient-secret-must-not-be-used" not in caplog.text


def test_remote_backend_reads_only_the_configured_key_environment(
    monkeypatch, caplog
) -> None:
    captured: dict[str, object] = {}

    class ClientRecorder:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    monkeypatch.setenv("PAPER1_API_KEY", "configured-test-secret")
    monkeypatch.setenv("OPENAI_API_KEY", "ambient-secret-must-not-be-used")
    monkeypatch.setattr(openai_stream, "AsyncOpenAI", ClientRecorder)
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="https://inference.example/v1",
        model="test-model",
        api_key_env="PAPER1_API_KEY",
    )

    backend._get_client()

    assert captured["api_key"] == "configured-test-secret"
    assert captured["api_key"] != "ambient-secret-must-not-be-used"
    assert "configured-test-secret" not in repr(backend)
    assert "configured-test-secret" not in caplog.text


def test_remote_backend_rejects_missing_configured_credentials(monkeypatch) -> None:
    monkeypatch.delenv("PAPER1_MISSING_API_KEY", raising=False)
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="https://inference.example/v1",
        model="test-model",
        api_key_env="PAPER1_MISSING_API_KEY",
    )

    with pytest.raises(ValueError, match="PAPER1_MISSING_API_KEY"):
        backend._get_client()
