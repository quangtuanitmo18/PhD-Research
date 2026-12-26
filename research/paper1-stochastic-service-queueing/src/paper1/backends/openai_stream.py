"""OpenAI-compatible single-sequence streaming backend."""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request
import weakref
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlparse

from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI

from paper1.generation_evidence import GenerationParamsRecorder
from paper1.records import GenerationMode, MetricQualification, RequestStatus
from paper1.workload import RequestSpec

from .base import BackendResult, sent_ns, stamp_send

_LOCAL_DUMMY_API_KEY = "local-unauthenticated"
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_RESPONSE_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


class ResponseIdBridgeError(RuntimeError):
    """A response ID cannot be retained as valid bridge evidence."""


class MissingUsageMetadataError(RuntimeError):
    """Final SSE stream chunk omitted required prompt/completion token usage."""


class FixedLengthShortfallError(RuntimeError):
    """Fixed-length request completed with output_tokens_actual != output_tokens_max."""


def _validate_optional_finite_float(name: str, value: float | None) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number or None")  # noqa: TRY004
    fval = float(value)
    if not math.isfinite(fval):
        raise ValueError(f"{name} must be finite")
    return fval


def _validate_optional_int(name: str, value: int | None) -> int | None:
    if value is None:
        return None
    if type(value) is not int:
        raise ValueError(f"{name} must be an int or None")
    return value


def _parse_sse_chunk_dict(payload: Mapping[str, Any]) -> Any:
    choices: list[Any] = []
    raw_choices = payload.get("choices")
    if isinstance(raw_choices, list):
        for ch in raw_choices:
            if not isinstance(ch, Mapping):
                continue
            delta_map = ch.get("delta") if isinstance(ch.get("delta"), Mapping) else {}
            delta = SimpleNamespace(
                content=delta_map.get("content"),
                role=delta_map.get("role"),
            )
            choices.append(
                SimpleNamespace(
                    delta=delta,
                    finish_reason=ch.get("finish_reason"),
                    index=ch.get("index", 0),
                )
            )
    raw_usage = payload.get("usage")
    usage = (
        SimpleNamespace(
            prompt_tokens=raw_usage.get("prompt_tokens"),
            completion_tokens=raw_usage.get("completion_tokens"),
            total_tokens=raw_usage.get("total_tokens"),
        )
        if isinstance(raw_usage, Mapping)
        else None
    )
    extra = {
        str(k): v
        for k, v in payload.items()
        if k not in {"id", "choices", "usage", "model", "object", "created"}
    }
    if isinstance(payload.get("metrics"), Mapping) and "metrics" not in extra:
        extra["metrics"] = dict(payload["metrics"])
    return SimpleNamespace(
        id=payload.get("id"),
        choices=choices,
        usage=usage,
        model_extra=extra,
        metrics=payload.get("metrics"),
        raw_usage=dict(raw_usage) if isinstance(raw_usage, Mapping) else None,
    )


class OpenAIStreamingBackend:
    """Normalize a single OpenAI-compatible chat completion stream."""

    # The backend passes ``paper1.backends.base.SEND_GATE`` right before the transport call, so
    # the load generator may prepare a request ahead of its scheduled send time.
    honours_send_gate = True

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key_env: str | None,
        *,
        send_request_id_header: bool = False,
        vllm_mode: bool = False,
        response_id_observer: Callable[[str, str], None] | None = None,
        response_id_failure_observer: Callable[[], None] | None = None,
        top_p: float | None = None,
        top_k: int | None = None,
        repetition_penalty: float | None = None,
        presence_penalty: float | None = None,
        frequency_penalty: float | None = None,
        seed: int | None = None,
        enforce_usage_and_length: bool = False,
        timeout_s: float | None = None,
        use_http_sse: bool = False,
    ) -> None:
        if not base_url:
            raise ValueError("base_url must not be empty")
        if not model:
            raise ValueError("model must not be empty")
        if api_key_env == "":
            raise ValueError("api_key_env must be a non-empty name or None")
        if type(vllm_mode) is not bool:
            raise ValueError("vllm_mode must be a bool")
        if type(enforce_usage_and_length) is not bool:
            raise ValueError("enforce_usage_and_length must be a bool")
        self.base_url = base_url
        self.model = model
        self.api_key_env = api_key_env
        self.send_request_id_header = send_request_id_header
        self.vllm_mode = vllm_mode
        self.response_id_observer = response_id_observer
        self.response_id_failure_observer = response_id_failure_observer
        self.top_p = _validate_optional_finite_float("top_p", top_p)
        self.top_k = _validate_optional_int("top_k", top_k)
        self.repetition_penalty = _validate_optional_finite_float(
            "repetition_penalty", repetition_penalty
        )
        self.presence_penalty = _validate_optional_finite_float(
            "presence_penalty", presence_penalty
        )
        self.frequency_penalty = _validate_optional_finite_float(
            "frequency_penalty", frequency_penalty
        )
        self.seed = _validate_optional_int("seed", seed)
        self.enforce_usage_and_length = enforce_usage_and_length
        self.timeout_s = _validate_optional_finite_float("timeout_s", timeout_s)
        self.use_http_sse = bool(use_http_sse)
        # Evidence of the generation parameters sent (no prompt text); the runtime resets it at the
        # start of a run and writes its summary at the end.
        self.generation_params_recorder = GenerationParamsRecorder()
        self._client: AsyncOpenAI | None = None
        self._clients_by_loop: weakref.WeakKeyDictionary[Any, AsyncOpenAI] = (
            weakref.WeakKeyDictionary()
        )
        self._stream_factory: Callable[..., Awaitable[Any]] | None = (
            self._http_sse_stream_factory if self.use_http_sse else None
        )
        self._observed_response_ids: dict[str, str] = {}
        self._response_id_lock = threading.Lock()

    def get_observed_response_id(self, request_id: str) -> str | None:
        """Return the last observed response_id for request_id, if any."""
        with self._response_id_lock:
            return self._observed_response_ids.get(request_id)

    @classmethod
    def from_generation_contract(
        cls,
        base_url: str,
        model: str,
        contract: Any,
        *,
        api_key_env: str | None = None,
        seed: int | None = None,
        response_id_observer: Callable[[str, str], None] | None = None,
        response_id_failure_observer: Callable[[], None] | None = None,
        enforce_usage_and_length: bool = True,
        timeout_s: float | None = None,
        use_http_sse: bool = False,
    ) -> OpenAIStreamingBackend:
        """Construct a vLLM-mode streaming backend locked to a GenerationContract."""
        get_val = (
            contract.get
            if isinstance(contract, Mapping)
            else lambda k, d=None: getattr(contract, k, d)
        )
        return cls(
            base_url=base_url,
            model=model,
            api_key_env=api_key_env,
            send_request_id_header=True,
            vllm_mode=True,
            response_id_observer=response_id_observer,
            response_id_failure_observer=response_id_failure_observer,
            top_p=get_val("top_p", 1.0),
            top_k=get_val("top_k", -1),
            repetition_penalty=get_val("repetition_penalty", 1.0),
            presence_penalty=get_val("presence_penalty", 0.0),
            frequency_penalty=get_val("frequency_penalty", 0.0),
            seed=seed,
            enforce_usage_and_length=enforce_usage_and_length,
            timeout_s=timeout_s,
            use_http_sse=use_http_sse,
        )

    async def generate(self, spec: RequestSpec) -> BackendResult:
        """Consume one stream and return success or a normalized failure result."""

        client_send_ns = time.perf_counter_ns()
        content_parts: list[str] = []
        client_first_token_ns: int | None = None
        finish_reason: str | None = None
        last_chunk: Any | None = None
        response_id: str | None = None
        with self._response_id_lock:
            self._observed_response_ids.pop(spec.request_id, None)

        try:
            stream = await self._create_stream(spec)
            client_send_ns = sent_ns(client_send_ns)
            async for chunk in stream:
                last_chunk = chunk
                chunk_id = getattr(chunk, "id", None)
                if self.send_request_id_header:
                    response_id = self._observe_response_id(
                        spec.request_id,
                        response_id,
                        chunk_id,
                    )
                elif (
                    response_id is None
                    and isinstance(chunk_id, str)
                    and _RESPONSE_ID_PATTERN.match(chunk_id)
                ):
                    response_id = chunk_id
                if response_id is not None:
                    with self._response_id_lock:
                        self._observed_response_ids[spec.request_id] = response_id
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
            # Cancellation owns this path, including an observer's explicit
            # CancelledError. Production bridge observers are synchronous and
            # do not cancel; ordinary observer failures use the integrity sink.
            client_received_ns = time.perf_counter_ns()
            self._clear_current_task_cancellation()
            return self._failure_result(
                spec=spec,
                exc=exc,
                status=RequestStatus.CANCELLED,
                content_parts=content_parts,
                client_send_ns=sent_ns(client_send_ns),
                client_first_token_ns=client_first_token_ns,
                client_received_ns=client_received_ns,
                finish_reason=finish_reason,
                last_chunk=last_chunk,
            )
        except Exception as exc:  # noqa: BLE001 - unknown failures must still produce a record
            client_received_ns = time.perf_counter_ns()
            if isinstance(exc, ResponseIdBridgeError) and self.response_id_failure_observer:
                try:
                    self.response_id_failure_observer()
                except Exception:  # noqa: BLE001, S110 - retain original bridge failure and evidence
                    pass
            return self._failure_result(
                spec=spec,
                exc=exc,
                status=self._classify_exception(exc),
                content_parts=content_parts,
                client_send_ns=sent_ns(client_send_ns),
                client_first_token_ns=client_first_token_ns,
                client_received_ns=client_received_ns,
                finish_reason=finish_reason,
                last_chunk=last_chunk,
            )
        input_tokens, output_tokens_actual, raw_metrics, raw_usage = self._final_metadata(
            last_chunk
        )
        if self.enforce_usage_and_length:
            if (
                type(input_tokens) is not int
                or input_tokens < 0
                or type(output_tokens_actual) is not int
                or output_tokens_actual < 0
            ):
                return self._failure_result(
                    spec=spec,
                    exc=MissingUsageMetadataError("missing or invalid prompt/completion token usage"),
                    status=RequestStatus.FAILED,
                    content_parts=content_parts,
                    client_send_ns=client_send_ns,
                    client_first_token_ns=client_first_token_ns,
                    client_received_ns=client_received_ns,
                    finish_reason=finish_reason,
                    last_chunk=last_chunk,
                )
            if (
                spec.generation_mode is GenerationMode.FIXED_LENGTH
                and output_tokens_actual != spec.output_tokens_max
            ):
                return self._failure_result(
                    spec=spec,
                    exc=FixedLengthShortfallError(
                        f"expected output_tokens_actual={spec.output_tokens_max}, got {output_tokens_actual}"
                    ),
                    status=RequestStatus.FAILED,
                    content_parts=content_parts,
                    client_send_ns=client_send_ns,
                    client_first_token_ns=client_first_token_ns,
                    client_received_ns=client_received_ns,
                    finish_reason=finish_reason,
                    last_chunk=last_chunk,
                )
            if spec.generation_mode is GenerationMode.NATURAL_EOS and (
                output_tokens_actual <= 0 or output_tokens_actual > spec.output_tokens_max
            ):
                return self._failure_result(
                    spec=spec,
                    exc=FixedLengthShortfallError(
                        f"natural EOS output_tokens_actual={output_tokens_actual} out of range 1..{spec.output_tokens_max}"
                    ),
                    status=RequestStatus.FAILED,
                    content_parts=content_parts,
                    client_send_ns=client_send_ns,
                    client_first_token_ns=client_first_token_ns,
                    client_received_ns=client_received_ns,
                    finish_reason=finish_reason,
                    last_chunk=last_chunk,
                )
        return BackendResult(
            request_id=spec.request_id,
            content="".join(content_parts),
            input_tokens=input_tokens,
            output_tokens_actual=output_tokens_actual,
            raw_metrics=raw_metrics,
            raw_usage=raw_usage,
            client_send_ns=client_send_ns,
            client_first_token_ns=client_first_token_ns,
            client_received_ns=client_received_ns,
            finish_reason=finish_reason,
            request_status=RequestStatus.COMPLETED,
            metric_qualification=self._qualification(raw_metrics),
        )

    async def _http_sse_stream_factory(self, **payload: object) -> AsyncIterator[Any]:
        url = self.base_url.rstrip("/") + "/chat/completions"
        api_key = self._resolve_api_key()
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "Authorization": f"Bearer {api_key}",
        }
        req_body = dict(payload)
        extra_headers = req_body.pop("extra_headers", None)
        if isinstance(extra_headers, Mapping):
            headers.update({str(k): str(v) for k, v in extra_headers.items()})
        extra_body = req_body.pop("extra_body", None)
        if isinstance(extra_body, Mapping):
            req_body.update({str(k): v for k, v in extra_body.items()})
        encoded = json.dumps(req_body).encode("utf-8")
        req = urllib.request.Request(url, data=encoded, headers=headers, method="POST")
        eff_timeout = self.timeout_s if self.timeout_s is not None and self.timeout_s > 0 else 300.0
        try:
            # Last statement before the transport: wait at the send gate (if the generator set
            # one) and stamp the send. urlopen then connects and writes.
            stamp_send()
            resp = _open_urllib_sse_stream(req, eff_timeout)
        except urllib.error.HTTPError as exc:
            fake_req = SimpleNamespace(method="POST", url=url)
            fake_resp = SimpleNamespace(status_code=int(exc.code), request=fake_req, headers={})
            raise APIStatusError(f"HTTP {exc.code}: {exc.reason}", response=fake_resp, body=None) from exc
        except TimeoutError as exc:
            raise TimeoutError(f"SSE request timed out after {eff_timeout}s") from exc
        except urllib.error.URLError as exc:
            if isinstance(getattr(exc, "reason", None), (TimeoutError, socket.timeout)):
                raise TimeoutError(f"SSE request timed out after {eff_timeout}s") from exc
            fake_req = SimpleNamespace(method="POST", url=url)
            raise APIConnectionError(request=fake_req) from exc

        async def _iter_sse() -> AsyncIterator[Any]:
            try:
                while True:
                    try:
                        raw_line = resp.readline()
                    except TimeoutError as exc:
                        raise TimeoutError(f"SSE stream read timed out after {eff_timeout}s") from exc
                    if not raw_line:
                        break
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str or data_str == "[DONE]":
                        if data_str == "[DONE]":
                            break
                        continue
                    parsed = json.loads(data_str)
                    if isinstance(parsed, Mapping):
                        yield _parse_sse_chunk_dict(parsed)
            finally:
                try:
                    resp.close()
                except Exception:  # noqa: BLE001, S110
                    pass

        return _iter_sse()

    async def _create_stream(self, spec: RequestSpec) -> Any:
        if spec.generation_mode is GenerationMode.FIXED_LENGTH:
            vllm_extra_body: dict[str, object] = {
                "ignore_eos": True,
                "min_tokens": spec.output_tokens_max,
            }
        elif spec.generation_mode is GenerationMode.NATURAL_EOS:
            vllm_extra_body = {"ignore_eos": False}
        else:
            raise ValueError("unsupported generation mode")
        if self.top_k is not None:
            vllm_extra_body["top_k"] = self.top_k
        if self.repetition_penalty is not None:
            vllm_extra_body["repetition_penalty"] = self.repetition_penalty
        payload: dict[str, object] = {
            "model": self.model,
            "messages": [{"role": "user", "content": spec.prompt}],
            "max_tokens": spec.output_tokens_max,
            "temperature": spec.temperature,
            "n": 1,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if self.top_p is not None:
            payload["top_p"] = self.top_p
        if self.presence_penalty is not None:
            payload["presence_penalty"] = self.presence_penalty
        if self.frequency_penalty is not None:
            payload["frequency_penalty"] = self.frequency_penalty
        if self.seed is not None:
            payload["seed"] = self.seed
        if self.vllm_mode:
            payload["extra_body"] = vllm_extra_body
        if self.send_request_id_header:
            header_name = "X-Request-Id" if self.vllm_mode else "X-Paper1-Request-ID"
            payload["extra_headers"] = {header_name: spec.request_id}
        # Evidence only: recorded AFTER the send stamp (the transport call returned or failed), never
        # before it, so the copy and the counting cannot move the open-loop send time. The recorded
        # payload is the same final wire payload, without ``messages``.
        try:
            if self._stream_factory is not None:
                return await self._stream_factory(**payload)
            client = self._get_client()
            stamp_send()
            return await client.chat.completions.create(**payload)
        finally:
            try:
                self.generation_params_recorder.record(payload, spec.generation_mode.value)
            except Exception:  # noqa: BLE001, S110  # evidence only; never affects the send
                pass

    def _observe_response_id(
        self,
        harness_request_id: str,
        observed_response_id: str | None,
        chunk_response_id: object | None,
    ) -> str | None:
        if chunk_response_id is None:
            return observed_response_id
        if not isinstance(chunk_response_id, str) or _RESPONSE_ID_PATTERN.fullmatch(
            chunk_response_id
        ) is None:
            raise ResponseIdBridgeError("response ID is not a safe bridge identity")
        if observed_response_id is not None:
            if chunk_response_id != observed_response_id:
                raise ResponseIdBridgeError("response ID changed within one stream")
            return observed_response_id
        if self.response_id_observer is not None:
            try:
                self.response_id_observer(harness_request_id, chunk_response_id)
            except Exception as exc:
                raise ResponseIdBridgeError("response ID observer failed") from exc
        return chunk_response_id

    def _get_client(self) -> AsyncOpenAI:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is None:
            if self._client is None:
                self._client = AsyncOpenAI(
                    base_url=self.base_url,
                    api_key=self._resolve_api_key(),
                    max_retries=0,
                )
            return self._client
        client = self._clients_by_loop.get(loop)
        if client is None:
            client = AsyncOpenAI(
                base_url=self.base_url,
                api_key=self._resolve_api_key(),
                max_retries=0,
            )
            self._clients_by_loop[loop] = client
            if self._client is None:
                self._client = client
        return client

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
        input_tokens, output_tokens_actual, raw_metrics, raw_usage = cls._final_metadata(last_chunk)
        return BackendResult(
            request_id=spec.request_id,
            content="".join(content_parts),
            input_tokens=input_tokens,
            output_tokens_actual=output_tokens_actual,
            raw_metrics=raw_metrics,
            raw_usage=raw_usage,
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
    def _final_metadata(
        last_chunk: Any | None,
    ) -> tuple[int | None, int | None, dict[str, object], dict[str, object] | None]:
        """Return (input_tokens, output_tokens, raw_metrics, raw_usage).

        ``raw_usage`` is verbatim on the HTTP SSE path (``chunk.raw_usage``, the
        payload's ``usage`` mapping with key order and values preserved). On SDK
        chunk objects it is SDK-normalised: ``usage.model_dump(exclude_unset=True)``
        when available, else ``None``.
        """
        if last_chunk is None:
            return None, None, {}, None
        usage = getattr(last_chunk, "usage", None)
        input_tokens = getattr(usage, "prompt_tokens", None)
        output_tokens_actual = getattr(usage, "completion_tokens", None)
        model_extra = getattr(last_chunk, "model_extra", None)
        metrics = model_extra.get("metrics") if isinstance(model_extra, Mapping) else None
        if not isinstance(metrics, Mapping):
            metrics = getattr(last_chunk, "metrics", None)
        raw_metrics = dict(metrics) if isinstance(metrics, Mapping) else {}
        raw_usage = getattr(last_chunk, "raw_usage", None)
        if isinstance(raw_usage, Mapping):
            raw_usage = dict(raw_usage)
        elif usage is not None and callable(getattr(usage, "model_dump", None)):
            raw_usage = usage.model_dump(exclude_unset=True)
        else:
            raw_usage = None
        return input_tokens, output_tokens_actual, raw_metrics, raw_usage

    @staticmethod
    def _qualification(raw_metrics: Mapping[str, object]) -> MetricQualification:
        if raw_metrics:
            return MetricQualification.UNQUALIFIED_SERVER
        return MetricQualification.CLIENT_ONLY


def _open_urllib_sse_stream(req: urllib.request.Request, eff_timeout: float) -> Any:
    return urllib.request.urlopen(req, timeout=eff_timeout)
