"""Normalized inference backend contracts."""

import contextvars
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Protocol

from paper1.records import MetricQualification, RequestStatus
from paper1.workload import RequestSpec


class SendGate:
    """Where a request waits for its scheduled send time, and the stamp taken right after.

    The load generator prepares a request ahead of its scheduled time (worker thread, event
    loop, encoded body) and sets a gate in ``SEND_GATE``; a backend that honours it calls
    :func:`stamp_send` as the last thing before it hands the request to the transport. The
    stamp is ``time.perf_counter_ns()``, the clock of ``client_send_ns``.
    """

    __slots__ = ("_wait", "stamp_ns")

    def __init__(self, wait: Callable[[], None] | None = None) -> None:
        self._wait = wait
        self.stamp_ns: int | None = None

    def pass_and_stamp(self) -> int:
        if self._wait is not None:
            self._wait()
        self.stamp_ns = time.perf_counter_ns()
        return self.stamp_ns


SEND_GATE: contextvars.ContextVar[SendGate | None] = contextvars.ContextVar(
    "paper1_send_gate", default=None
)


def stamp_send() -> int | None:
    """Pass the current send gate, if any, and return its stamp (None without a gate)."""
    gate = SEND_GATE.get()
    return None if gate is None else gate.pass_and_stamp()


def sent_ns(fallback_ns: int) -> int:
    """The gate's stamp when the request passed one, else ``fallback_ns``."""
    gate = SEND_GATE.get()
    return fallback_ns if gate is None or gate.stamp_ns is None else gate.stamp_ns


@dataclass(frozen=True, slots=True)
class BackendResult:
    """One attempted inference request, including partial and failed responses."""

    request_id: str
    content: str
    input_tokens: int | None
    output_tokens_actual: int | None
    raw_metrics: dict[str, object] = field(default_factory=dict)
    client_send_ns: int = 0
    client_first_token_ns: int | None = None
    client_received_ns: int | None = None
    finish_reason: str | None = None
    request_status: RequestStatus = RequestStatus.FAILED
    metric_qualification: MetricQualification = MetricQualification.CLIENT_ONLY
    censored: bool = False
    error_type: str | None = None
    raw_usage: Mapping[str, object] | None = None


class InferenceBackend(Protocol):
    """Interface implemented by normalized asynchronous inference backends."""

    async def generate(self, spec: RequestSpec) -> BackendResult:
        """Generate one response without dropping failed attempts."""
        ...
