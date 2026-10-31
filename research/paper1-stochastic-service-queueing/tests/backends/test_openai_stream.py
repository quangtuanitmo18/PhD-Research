import asyncio
from dataclasses import replace
from types import SimpleNamespace

import httpx2
import pytest
from openai import APIConnectionError, APIStatusError, APITimeoutError

from paper1.backends import openai_stream
from paper1.records import GenerationMode, MetricQualification, RequestStatus
from tests.fakes import (
    FakeAsyncStream,
    FakeChoice,
    FakeChunk,
    FakeDelta,
    FakeUsage,
    backend_with_fake_stream,
    make_spec,
)


@pytest.mark.asyncio
@pytest.mark.parametrize("finish", ["stop", "length"])
async def test_overhead_abc_share_http_observer_and_exact_endpoints(monkeypatch, finish):
    from paper1.engine_overhead_client_worker import build_backend
    from tests.test_engine_overhead_collection import plan_for

    payloads = []
    for condition in "ABC":
        ids = {}
        preparation = SimpleNamespace(
            model_snapshot="/frozen/model",
            environment_contract={"http": {"base_url": "http://127.0.0.1:8080/v1"}},
        )
        backend = build_backend(preparation, ids)
        attempt = plan_for(condition).attempts[0]

        async def factory(attempt=attempt, **payload):
            payloads.append(payload)
            return FakeAsyncStream([
                FakeChunk(choices=[FakeChoice(FakeDelta("generated"), finish)],
                          usage=FakeUsage(attempt.spec.expected_input_tokens, 3),
                          id="common-response"),
            ])

        backend._stream_factory = factory
        ticks = iter([100, 150, 200])
        monkeypatch.setattr(openai_stream.time, "perf_counter_ns", lambda ticks=ticks: next(ticks))
        result = await backend.generate(attempt.spec)
        assert ids == {attempt.pair_key: "common-response"}
        assert result.client_send_ns == 100 and result.client_received_ns == 200
        assert result.finish_reason == finish
        assert backend.base_url == "http://127.0.0.1:8080/v1"
        assert backend.model == "/frozen/model" and backend.api_key_env is None
    assert payloads[0] == payloads[1] == payloads[2]
    assert payloads[0]["extra_headers"] == {"X-Paper1-Request-ID": attempt.pair_key}
    assert "seed" not in payloads[0]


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


class BlockAfterFirstChunkStream:
    """Yield one response-ID chunk, then suspend until the test releases it."""

    def __init__(self, chunk: FakeChunk) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self._chunk = chunk
        self._index = 0

    def __aiter__(self) -> "BlockAfterFirstChunkStream":
        return self

    async def __anext__(self) -> FakeChunk:
        if self._index == 0:
            self._index += 1
            return self._chunk
        if self._index == 1:
            self._index += 1
            self.entered.set()
            await self.release.wait()
        raise StopAsyncIteration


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


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("generation_mode", "expected_extra_body"),
    [
        (GenerationMode.FIXED_LENGTH, {"ignore_eos": True, "min_tokens": 5}),
        (GenerationMode.NATURAL_EOS, {"ignore_eos": False}),
    ],
)
async def test_vllm_mode_sends_generation_controls(
    generation_mode: GenerationMode, expected_extra_body: dict[str, object]
) -> None:
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://localhost:8000/v1",
        model="test-model",
        api_key_env=None,
        vllm_mode=True,
    )
    calls: list[dict[str, object]] = []

    async def factory(**payload: object) -> FakeAsyncStream:
        calls.append(payload)
        return FakeAsyncStream([])

    backend._stream_factory = factory
    spec = replace(
        make_spec(),
        output_tokens_max=5,
        generation_mode=generation_mode,
    )

    await backend.generate(spec)

    assert calls[0]["max_tokens"] == 5
    assert calls[0]["extra_body"] == expected_extra_body


@pytest.mark.asyncio
async def test_generic_fixed_length_request_does_not_send_vllm_controls() -> None:
    backend = backend_with_fake_stream(FakeAsyncStream([]))
    spec = replace(
        make_spec(),
        output_tokens_max=5,
        generation_mode=GenerationMode.FIXED_LENGTH,
    )

    await backend.generate(spec)

    factory = backend._stream_factory
    assert factory is not None
    assert "extra_body" not in factory.payload


@pytest.mark.asyncio
async def test_default_path_does_not_send_instrumentation_header_or_seed() -> None:
    backend = backend_with_fake_stream(FakeAsyncStream([]))
    calls: list[dict[str, object]] = []

    async def factory(**payload: object) -> FakeAsyncStream:
        calls.append(payload)
        return FakeAsyncStream([])

    backend._stream_factory = factory

    await backend.generate(make_spec())

    assert "extra_headers" not in calls[0]
    assert "seed" not in calls[0]


@pytest.mark.asyncio
async def test_opt_in_path_sends_harness_request_id_header() -> None:
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://localhost:8000/v1",
        model="test-model",
        api_key_env=None,
        send_request_id_header=True,
    )
    calls: list[dict[str, object]] = []

    async def factory(**payload: object) -> FakeAsyncStream:
        calls.append(payload)
        return FakeAsyncStream([])

    backend._stream_factory = factory

    await backend.generate(make_spec(request_id="probe-1"))

    assert calls[0]["extra_headers"] == {"X-Paper1-Request-ID": "probe-1"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("send_request_id_header", "expected_headers"),
    [
        (True, {"X-Request-Id": "probe-1"}),
        (False, None),
    ],
)
async def test_vllm_request_id_header_is_explicitly_routed(
    send_request_id_header: bool,
    expected_headers: dict[str, str] | None,
) -> None:
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://localhost:8000/v1",
        model="test-model",
        api_key_env=None,
        send_request_id_header=send_request_id_header,
        vllm_mode=True,
    )
    calls: list[dict[str, object]] = []

    async def factory(**payload: object) -> FakeAsyncStream:
        calls.append(payload)
        return FakeAsyncStream([])

    backend._stream_factory = factory

    await backend.generate(make_spec(request_id="probe-1"))

    assert calls[0].get("extra_headers") == expected_headers


@pytest.mark.parametrize("invalid_vllm_mode", [None, 0, 1, "true"])
def test_vllm_mode_requires_a_strict_bool(invalid_vllm_mode: object) -> None:
    with pytest.raises(ValueError, match="vllm_mode must be a bool"):
        openai_stream.OpenAIStreamingBackend(
            base_url="http://localhost:8000/v1",
            model="test-model",
            api_key_env=None,
            vllm_mode=invalid_vllm_mode,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_generation_mode", ["FIXED_LENGTH", "UNKNOWN"])
async def test_invalid_generation_mode_fails_before_sending(
    invalid_generation_mode: str,
) -> None:
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://localhost:8000/v1",
        model="test-model",
        api_key_env=None,
        vllm_mode=True,
    )
    calls: list[dict[str, object]] = []

    async def factory(**payload: object) -> FakeAsyncStream:
        calls.append(payload)
        return FakeAsyncStream([])

    backend._stream_factory = factory
    spec = make_spec()
    object.__setattr__(spec, "generation_mode", invalid_generation_mode)

    result = await backend.generate(spec)

    assert result.request_status is RequestStatus.FAILED
    assert result.error_type == "ValueError"
    assert calls == []


@pytest.mark.asyncio
async def test_vllm_response_id_observer_receives_the_actual_streamed_id() -> None:
    observed: list[tuple[str, str]] = []
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://localhost:8000/v1",
        model="test-model",
        api_key_env=None,
        send_request_id_header=True,
        vllm_mode=True,
        response_id_observer=lambda request_id, response_id: observed.append(
            (request_id, response_id)
        ),
    )
    backend._stream_factory = lambda **payload: asyncio.sleep(
        0,
        result=FakeAsyncStream([FakeChunk(choices=[], id="cmpl-engine-identity-17")]),
    )

    await backend.generate(make_spec(request_id="harness-1"))

    assert observed == [("harness-1", "cmpl-engine-identity-17")]


@pytest.mark.asyncio
async def test_vllm_fixed_length_retains_short_actual_count_and_finish_reason() -> None:
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://localhost:8000/v1",
        model="test-model",
        api_key_env=None,
        vllm_mode=True,
    )
    backend._stream_factory = lambda **payload: asyncio.sleep(
        0,
        result=FakeAsyncStream(
            [
                FakeChunk(
                    choices=[FakeChoice(FakeDelta("short"), "stop")],
                    usage=FakeUsage(prompt_tokens=8, completion_tokens=3),
                )
            ]
        ),
    )
    spec = replace(
        make_spec(),
        output_tokens_max=5,
        generation_mode=GenerationMode.FIXED_LENGTH,
    )

    result = await backend.generate(spec)

    assert result.request_status is RequestStatus.COMPLETED
    assert result.output_tokens_actual == 3
    assert result.finish_reason == "stop"


@pytest.mark.asyncio
async def test_opt_in_response_id_is_observed_once_across_empty_and_usage_chunks() -> None:
    observed: list[tuple[str, str]] = []
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://localhost:8000/v1",
        model="test-model",
        api_key_env=None,
        send_request_id_header=True,
        response_id_observer=lambda harness_id, response_id: observed.append((harness_id, response_id)),
    )
    backend._stream_factory = lambda **payload: asyncio.sleep(
        0,
        result=FakeAsyncStream(
            [
                FakeChunk(choices=[FakeChoice(FakeDelta("token"))], id="server-1"),
                FakeChunk(choices=[], id="server-1"),
                FakeChunk(
                    choices=[],
                    usage=FakeUsage(prompt_tokens=8, completion_tokens=1),
                    id="server-1",
                ),
            ]
        ),
    )

    result = await backend.generate(make_spec(request_id="harness-1"))

    assert result.request_status is RequestStatus.COMPLETED
    assert result.content == "token"
    assert observed == [("harness-1", "server-1")]


@pytest.mark.asyncio
async def test_concurrent_stream_response_ids_remain_with_their_harness_requests() -> None:
    observed: list[tuple[str, str]] = []
    first = BlockAfterFirstChunkStream(FakeChunk(choices=[], id="server-a"))
    second = BlockAfterFirstChunkStream(FakeChunk(choices=[], id="server-b"))
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://localhost:8000/v1",
        model="test-model",
        api_key_env=None,
        send_request_id_header=True,
        response_id_observer=lambda harness_id, response_id: observed.append((harness_id, response_id)),
    )

    async def factory(**payload: object) -> BlockAfterFirstChunkStream:
        request_id = payload["extra_headers"]["X-Paper1-Request-ID"]
        return first if request_id == "harness-a" else second

    backend._stream_factory = factory
    tasks = [
        asyncio.create_task(backend.generate(make_spec(request_id="harness-a"))),
        asyncio.create_task(backend.generate(make_spec(request_id="harness-b"))),
    ]
    await asyncio.gather(first.entered.wait(), second.entered.wait())

    assert set(observed) == {("harness-a", "server-a"), ("harness-b", "server-b")}

    first.release.set()
    second.release.set()
    results = await asyncio.gather(*tasks)

    assert [result.request_status for result in results] == [
        RequestStatus.COMPLETED,
        RequestStatus.COMPLETED,
    ]


@pytest.mark.asyncio
async def test_inconsistent_response_ids_return_controlled_bridge_failure() -> None:
    observed: list[tuple[str, str]] = []
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://localhost:8000/v1",
        model="test-model",
        api_key_env=None,
        send_request_id_header=True,
        response_id_observer=lambda harness_id, response_id: observed.append((harness_id, response_id)),
    )
    backend._stream_factory = lambda **payload: asyncio.sleep(
        0,
        result=FakeAsyncStream(
            [
                FakeChunk(choices=[], id="server-1"),
                FakeChunk(choices=[], id="server-2"),
            ]
        ),
    )

    result = await backend.generate(make_spec(request_id="harness-1"))

    assert result.request_status is RequestStatus.FAILED
    assert result.error_type == "ResponseIdBridgeError"
    assert observed == [("harness-1", "server-1")]
    assert result.raw_metrics == {}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("invalid_response_id", "case"),
    [
        ("", "empty"),
        (17, "non-string"),
        ("invalid response ID", "malformed"),
        ("a" * 129, "too-long"),
    ],
)
async def test_invalid_response_id_fails_closed_before_observer(
    invalid_response_id: object, case: str
) -> None:
    del case
    observed: list[tuple[str, str]] = []
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://localhost:8000/v1",
        model="test-model",
        api_key_env=None,
        send_request_id_header=True,
        response_id_observer=lambda harness_id, response_id: observed.append((harness_id, response_id)),
    )
    backend._stream_factory = lambda **payload: asyncio.sleep(
        0, result=FakeAsyncStream([FakeChunk(choices=[], id=invalid_response_id)])
    )

    result = await backend.generate(make_spec(request_id="harness-1"))

    assert result.request_status is RequestStatus.FAILED
    assert result.error_type == "ResponseIdBridgeError"
    assert observed == []


@pytest.mark.asyncio
async def test_response_id_is_retained_when_stream_fails_later() -> None:
    observed: list[tuple[str, str]] = []
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://localhost:8000/v1",
        model="test-model",
        api_key_env=None,
        send_request_id_header=True,
        response_id_observer=lambda harness_id, response_id: observed.append((harness_id, response_id)),
    )
    backend._stream_factory = lambda **payload: asyncio.sleep(
        0,
        result=FakeAsyncStream(
            [FakeChunk(choices=[], id="server-1")], terminal_error=RuntimeError("later failure")
        ),
    )

    result = await backend.generate(make_spec(request_id="harness-1"))

    assert result.request_status is RequestStatus.FAILED
    assert observed == [("harness-1", "server-1")]


@pytest.mark.asyncio
async def test_response_id_is_retained_when_stream_is_cancelled() -> None:
    observed: list[tuple[str, str]] = []
    stream = BlockAfterFirstChunkStream(FakeChunk(choices=[], id="server-1"))
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://localhost:8000/v1",
        model="test-model",
        api_key_env=None,
        send_request_id_header=True,
        response_id_observer=lambda harness_id, response_id: observed.append((harness_id, response_id)),
    )
    backend._stream_factory = lambda **payload: asyncio.sleep(0, result=stream)
    task = asyncio.create_task(backend.generate(make_spec(request_id="harness-1")))
    await stream.entered.wait()

    task.cancel()
    result = await task

    assert result.request_status is RequestStatus.CANCELLED
    assert observed == [("harness-1", "server-1")]


@pytest.mark.asyncio
async def test_observer_failure_returns_controlled_bridge_failure() -> None:
    def broken_observer(harness_request_id: str, server_response_id: str) -> None:
        del harness_request_id, server_response_id
        raise RuntimeError("sink unavailable")

    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://localhost:8000/v1",
        model="test-model",
        api_key_env=None,
        send_request_id_header=True,
        response_id_observer=broken_observer,
    )
    backend._stream_factory = lambda **payload: asyncio.sleep(
        0, result=FakeAsyncStream([FakeChunk(choices=[], id="server-1")])
    )

    result = await backend.generate(make_spec(request_id="harness-1"))

    assert result.request_status is RequestStatus.FAILED
    assert result.error_type == "ResponseIdBridgeError"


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


@pytest.mark.asyncio
async def test_from_generation_contract_locks_vllm_parameters_and_enforces_usage_and_length() -> None:
    from paper1.nvidia_contract import GenerationConfig

    contract = GenerationConfig(
        temperature=0.0,
        top_p=1.0,
        top_k=-1,
        repetition_penalty=1.0,
        presence_penalty=0.0,
        frequency_penalty=0.0,
        n=1,
        request_seed_enabled=False,
    )
    backend = openai_stream.OpenAIStreamingBackend.from_generation_contract(
        base_url="http://127.0.0.1:8000/v1",
        model="main7b",
        contract=contract,
        seed=11,
    )
    stream = FakeAsyncStream.from_payloads(
        content_chunks=["tok1", "tok2"],
        usage={"prompt_tokens": 64, "completion_tokens": 16},
    )
    recorded_payloads: list[dict[str, object]] = []

    async def recording_factory(**payload: object) -> FakeAsyncStream:
        recorded_payloads.append(dict(payload))
        return stream

    backend._stream_factory = recording_factory
    fixed_spec = replace(
        make_spec(request_id="req-fixed-16"),
        generation_mode=GenerationMode.FIXED_LENGTH,
        output_tokens_max=16,
    )
    res_ok = await backend.generate(fixed_spec)
    assert res_ok.request_status is RequestStatus.COMPLETED
    assert res_ok.output_tokens_actual == 16
    assert recorded_payloads[0]["top_p"] == 1.0
    assert recorded_payloads[0]["presence_penalty"] == 0.0
    assert recorded_payloads[0]["frequency_penalty"] == 0.0
    assert recorded_payloads[0]["seed"] == 11
    assert recorded_payloads[0]["extra_headers"] == {"X-Request-Id": "req-fixed-16"}
    assert recorded_payloads[0]["extra_body"] == {
        "ignore_eos": True,
        "min_tokens": 16,
        "top_k": -1,
        "repetition_penalty": 1.0,
    }

    # Empty contract mapping also defaults to locked Runbook §3 values (top_p=1.0, top_k=-1, repetition_penalty=1.0)
    default_backend = openai_stream.OpenAIStreamingBackend.from_generation_contract(
        base_url="http://127.0.0.1:8000/v1",
        model="main7b",
        contract={},
    )
    assert default_backend.top_p == 1.0
    assert default_backend.top_k == -1
    assert default_backend.repetition_penalty == 1.0

    # Missing usage metadata -> FAILED with MissingUsageMetadataError
    backend_missing_usage = openai_stream.OpenAIStreamingBackend.from_generation_contract(
        base_url="http://127.0.0.1:8000/v1",
        model="main7b",
        contract=contract,
    )
    backend_missing_usage._stream_factory = lambda **_kw: asyncio.sleep(
        0,
        result=FakeAsyncStream.from_payloads(content_chunks=["tok"], usage=None),
    )
    res_no_usage = await backend_missing_usage.generate(fixed_spec)
    assert res_no_usage.request_status is RequestStatus.FAILED
    assert res_no_usage.error_type == "MissingUsageMetadataError"
    assert res_no_usage.censored is True

    # Fixed-length shortfall (actual 15 != max 16) -> FAILED with FixedLengthShortfallError
    backend_shortfall = openai_stream.OpenAIStreamingBackend.from_generation_contract(
        base_url="http://127.0.0.1:8000/v1",
        model="main7b",
        contract=contract,
    )
    backend_shortfall._stream_factory = lambda **_kw: asyncio.sleep(
        0,
        result=FakeAsyncStream.from_payloads(
            content_chunks=["tok"],
            usage={"prompt_tokens": 64, "completion_tokens": 15},
        ),
    )
    res_short = await backend_shortfall.generate(fixed_spec)
    assert res_short.request_status is RequestStatus.FAILED
    assert res_short.error_type == "FixedLengthShortfallError"
    assert res_short.censored is True

    # Natural EOS exceeding output_tokens_max or returning 0 tokens -> FAILED with FixedLengthShortfallError
    nat_spec = replace(
        make_spec(request_id="req-nat-16"),
        generation_mode=GenerationMode.NATURAL_EOS,
        output_tokens_max=16,
    )
    backend_nat_over = openai_stream.OpenAIStreamingBackend.from_generation_contract(
        base_url="http://127.0.0.1:8000/v1",
        model="main7b",
        contract=contract,
    )
    backend_nat_over._stream_factory = lambda **_kw: asyncio.sleep(
        0,
        result=FakeAsyncStream.from_payloads(
            content_chunks=["tok"],
            usage={"prompt_tokens": 64, "completion_tokens": 17},
        ),
    )
    res_nat_over = await backend_nat_over.generate(nat_spec)
    assert res_nat_over.request_status is RequestStatus.FAILED
    assert res_nat_over.error_type == "FixedLengthShortfallError"
    assert res_nat_over.censored is True

    backend_nat_zero = openai_stream.OpenAIStreamingBackend.from_generation_contract(
        base_url="http://127.0.0.1:8000/v1",
        model="main7b",
        contract=contract,
    )
    backend_nat_zero._stream_factory = lambda **_kw: asyncio.sleep(
        0,
        result=FakeAsyncStream.from_payloads(
            content_chunks=[],
            usage={"prompt_tokens": 64, "completion_tokens": 0},
        ),
    )
    res_nat_zero = await backend_nat_zero.generate(nat_spec)
    assert res_nat_zero.request_status is RequestStatus.FAILED
    assert res_nat_zero.error_type == "FixedLengthShortfallError"
    assert res_nat_zero.censored is True
