"""OpenAI-compatible single-sequence streaming backend."""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from urllib.parse import urlparse

from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI

from paper1.records import MetricQualification, RequestStatus
from paper1.workload import RequestSpec

from .base import BackendResult

_LOCAL_DUMMY_API_KEY = "local-unauthenticated"
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class OpenAIStreamingBackend:
    """Normalize a single OpenAI-compatible chat completion stream."""

    def __init__(self, base_url: str, model: str, api_key_env: str | None) -> None:
        if not base_url:
            raise ValueError("base_url must not be empty")
        if not model:
            raise ValueError("model must not be empty")
        if api_key_env == "":
            raise ValueError("api_key_env must be a non-empty name or None")
        self.base_url = base_url
        self.model = model
        self.api_key_env = api_key_env
        self._client: AsyncOpenAI | None = None
        self._stream_factory: Callable[..., Awaitable[Any]] | None = None

    async def generate(self, spec: RequestSpec) -> BackendResult:
        """Consume one stream and return success or a normalized failure result."""

        client_send_ns = time.perf_counter_ns()
        content_parts: list[str] = []
        client_first_token_ns: int | None = None
        finish_reason: str | None = None
        last_chunk: Any | None = None

        try:
            stream = await self._create_stream(spec)
            async for chunk in stream:
                last_chunk = chunk
                for choice in chunk.choices:
                    choice_finish_reason = getattr(choice, "finish_reason", None)
                    if choice_finish_reason is not None:
                        finish_reason = choice_finish_reason
                    chunk_content = getattr(choice.delta, "content", None)
                    if chunk_content:
                        if client_first_token_ns is None:
                            client_first_token_ns = time.perf_counter_ns()
                        content_parts.append(chunk_content)
            client_received_ns = time.perf_counter_ns()
        except asyncio.CancelledError as exc:
            client_received_ns = time.perf_counter_ns()
            self._clear_current_task_cancellation()
            return self._failure_result(
                spec=spec,
                exc=exc,
                status=RequestStatus.CANCELLED,
                content_parts=content_parts,
                client_send_ns=client_send_ns,
                client_first_token_ns=client_first_token_ns,
                client_received_ns=client_received_ns,
                finish_reason=finish_reason,
                last_chunk=last_chunk,
            )
        except Exception as exc:  # noqa: BLE001 - unknown failures must still produce a record
            client_received_ns = time.perf_counter_ns()
            return self._failure_result(
                spec=spec,
                exc=exc,
                status=self._classify_exception(exc),
                content_parts=content_parts,
                client_send_ns=client_send_ns,
                client_first_token_ns=client_first_token_ns,
                client_received_ns=client_received_ns,
                finish_reason=finish_reason,
                last_chunk=last_chunk,
            )
        input_tokens, output_tokens_actual, raw_metrics = self._final_metadata(last_chunk)
        return BackendResult(
            request_id=spec.request_id,
            content="".join(content_parts),
            input_tokens=input_tokens,
            output_tokens_actual=output_tokens_actual,
            raw_metrics=raw_metrics,
            client_send_ns=client_send_ns,
            client_first_token_ns=client_first_token_ns,
            client_received_ns=client_received_ns,
            finish_reason=finish_reason,
            request_status=RequestStatus.COMPLETED,
            metric_qualification=self._qualification(raw_metrics),
        )

    async def _create_stream(self, spec: RequestSpec) -> Any:
        payload: dict[str, object] = {
            "model": self.model,
            "messages": [{"role": "user", "content": spec.prompt}],
            "max_tokens": spec.output_tokens_max,
            "temperature": spec.temperature,
            "n": 1,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if self._stream_factory is not None:
            return await self._stream_factory(**payload)
        return await self._get_client().chat.completions.create(**payload)

    def _get_client(self) -> AsyncOpenAI:
        if self._client is None:
            self._client = AsyncOpenAI(
                base_url=self.base_url,
                api_key=self._resolve_api_key(),
                max_retries=0,
            )
        return self._client

    def _resolve_api_key(self) -> str:
        if self.api_key_env is not None:
            api_key = os.environ.get(self.api_key_env)
            if not api_key:
                raise ValueError(f"configured API key environment variable is unset: {self.api_key_env}")
            return api_key
        if (urlparse(self.base_url).hostname or "").lower() in _LOCAL_HOSTS:
            return _LOCAL_DUMMY_API_KEY
        raise ValueError("api_key_env is required for non-local OpenAI-compatible servers")

    @staticmethod
    def _classify_exception(exc: Exception) -> RequestStatus:
        if isinstance(exc, (APITimeoutError, TimeoutError)):
            return RequestStatus.TIMED_OUT
        if isinstance(exc, APIConnectionError):
            return RequestStatus.CONNECTION_ERROR
        if isinstance(exc, APIStatusError):
            return RequestStatus.HTTP_ERROR
        return RequestStatus.FAILED

    @staticmethod
    def _clear_current_task_cancellation() -> None:
        task = asyncio.current_task()
        if task is None:
            return
        # Returning a CANCELLED result consumes cancellation as data. Drain the
        # exact pending-count snapshot; cancellation requests arriving later are
        # separate events and are not consumed by this synchronous operation.
        pending_requests = task.cancelling()
        for _ in range(pending_requests):
            task.uncancel()

    @classmethod
    def _failure_result(
        cls,
        *,
        spec: RequestSpec,
        exc: BaseException,
        status: RequestStatus,
        content_parts: list[str],
        client_send_ns: int,
        client_first_token_ns: int | None,
        client_received_ns: int,
        finish_reason: str | None,
        last_chunk: Any | None,
    ) -> BackendResult:
        input_tokens, output_tokens_actual, raw_metrics = cls._final_metadata(last_chunk)
        return BackendResult(
            request_id=spec.request_id,
            content="".join(content_parts),
            input_tokens=input_tokens,
            output_tokens_actual=output_tokens_actual,
            raw_metrics=raw_metrics,
            client_send_ns=client_send_ns,
            client_first_token_ns=client_first_token_ns,
            client_received_ns=client_received_ns,
            finish_reason=finish_reason,
            request_status=status,
            metric_qualification=cls._qualification(raw_metrics),
            censored=True,
            error_type=type(exc).__name__,
        )

    @staticmethod
    def _final_metadata(last_chunk: Any | None) -> tuple[int | None, int | None, dict[str, object]]:
        if last_chunk is None:
            return None, None, {}
        usage = getattr(last_chunk, "usage", None)
        input_tokens = getattr(usage, "prompt_tokens", None)
        output_tokens_actual = getattr(usage, "completion_tokens", None)
        model_extra = getattr(last_chunk, "model_extra", None)
        metrics = model_extra.get("metrics") if isinstance(model_extra, Mapping) else None
        raw_metrics = dict(metrics) if isinstance(metrics, Mapping) else {}
        return input_tokens, output_tokens_actual, raw_metrics

    @staticmethod
    def _qualification(raw_metrics: Mapping[str, object]) -> MetricQualification:
        if raw_metrics:
            return MetricQualification.UNQUALIFIED_SERVER
        return MetricQualification.CLIENT_ONLY
