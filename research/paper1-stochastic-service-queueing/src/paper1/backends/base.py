"""Normalized inference backend contracts."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from paper1.records import MetricQualification, RequestStatus
from paper1.workload import RequestSpec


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
