"""Deterministic test doubles shared by backend and runner tests."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from paper1.backends.openai_stream import OpenAIStreamingBackend
from paper1.records import GenerationMode
from paper1.workload import RequestSpec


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
