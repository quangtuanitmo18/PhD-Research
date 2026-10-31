"""Immutable request specifications and reproducible open-loop schedules."""

import random
from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite, nextafter

from .records import GenerationMode


def _validate_nonnegative_finite(name: str, value: float) -> None:
    if not isfinite(value) or value < 0:
        raise ValueError(f"{name} must be finite and non-negative")


@dataclass(frozen=True, slots=True)
class RequestSpec:
    """The exact request inputs used by a workload cell.

    ``expected_input_tokens`` is a workload expectation only; observed server
    usage remains the source of truth for recorded input-token measurements.
    """

    request_id: str
    prompt: str
    expected_input_tokens: int
    output_tokens_max: int
    generation_mode: GenerationMode
    temperature: float
    deadline_ms: float

    def __post_init__(self) -> None:
        if not self.request_id:
            raise ValueError("request_id must not be empty")
        if self.expected_input_tokens < 0:
            raise ValueError("expected_input_tokens must be non-negative")
        if self.output_tokens_max < 0:
            raise ValueError("output_tokens_max must be non-negative")
        object.__setattr__(self, "generation_mode", GenerationMode(self.generation_mode))
        _validate_nonnegative_finite("temperature", self.temperature)
        _validate_nonnegative_finite("deadline_ms", self.deadline_ms)


@dataclass(frozen=True, slots=True)
class ScheduledRequest:
    """A request and its absolute offset from the run's monotonic origin."""

    spec: RequestSpec
    offset_s: float

    def __post_init__(self) -> None:
        _validate_nonnegative_finite("offset_s", self.offset_s)


def poisson_schedule(rate_per_second: float, count: int, seed: int) -> list[float]:
    """Return deterministic cumulative Poisson arrival offsets in seconds."""

    if not isfinite(rate_per_second) or rate_per_second <= 0:
        raise ValueError("rate_per_second must be finite and positive")
    if count < 0:
        raise ValueError("count must be non-negative")

    rng = random.Random(seed)
    offset = 0.0
    offsets: list[float] = []
    for _ in range(count):
        interarrival = rng.expovariate(rate_per_second)
        if not isfinite(interarrival):
            raise ValueError("inter-arrival draw must be finite")
        candidate = offset + interarrival
        if not isfinite(candidate):
            raise ValueError("candidate arrival offset must be finite")
        if candidate <= offset:
            candidate = nextafter(offset, float("inf"))
            if not isfinite(candidate):
                raise ValueError("candidate arrival offset must be finite")
        offset = candidate
        offsets.append(offset)
    return offsets


def build_scheduled_requests(
    specs: Sequence[RequestSpec], offsets_s: Sequence[float]
) -> list[ScheduledRequest]:
    """Pair request specs with precomputed absolute arrival offsets."""

    if len(specs) != len(offsets_s):
        raise ValueError("specs and offsets_s must have equal lengths")
    for index, offset in enumerate(offsets_s):
        _validate_nonnegative_finite("offset_s", offset)
        if index and offset <= offsets_s[index - 1]:
            raise ValueError("offsets_s must be strictly increasing")
    return [ScheduledRequest(spec, offset) for spec, offset in zip(specs, offsets_s)]
