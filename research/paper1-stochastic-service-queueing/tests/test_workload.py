from dataclasses import FrozenInstanceError
from itertools import pairwise

import pytest

from paper1 import workload
from paper1.records import GenerationMode
from paper1.workload import (
    RequestSpec,
    ScheduledRequest,
    build_scheduled_requests,
    poisson_schedule,
)


def make_spec(request_id: str = "req-1") -> RequestSpec:
    return RequestSpec(request_id, "prompt", 8, 16, GenerationMode.FIXED_LENGTH, 0.0, 1000.0)


def test_poisson_schedule_is_seeded_and_open_loop() -> None:
    first = poisson_schedule(rate_per_second=5.0, count=5, seed=11)
    second = poisson_schedule(rate_per_second=5.0, count=5, seed=11)
    assert first == second
    assert first[0] >= 0
    assert all(a < b for a, b in pairwise(first))


def test_poisson_schedule_rejects_nonpositive_rate() -> None:
    with pytest.raises(ValueError, match="rate_per_second"):
        poisson_schedule(0.0, 5, 11)


@pytest.mark.parametrize("rate", [float("nan"), float("inf"), float("-inf"), -1.0])
def test_poisson_schedule_rejects_nonfinite_or_negative_rate(rate: float) -> None:
    with pytest.raises(ValueError, match="rate_per_second"):
        poisson_schedule(rate, 5, 11)


def test_poisson_schedule_zero_count_returns_empty() -> None:
    assert poisson_schedule(5.0, 0, 11) == []


def test_poisson_schedule_repairs_zero_interarrival(monkeypatch) -> None:
    class ZeroIntervalRandom:
        def __init__(self, seed: int) -> None:
            self.seed = seed

        def expovariate(self, rate: float) -> float:
            return 0.0

    monkeypatch.setattr(workload.random, "Random", ZeroIntervalRandom)
    offsets = poisson_schedule(5.0, 3, 11)
    assert all(a < b for a, b in pairwise(offsets))


def test_poisson_schedule_rejects_nonfinite_interarrival(monkeypatch) -> None:
    class InfiniteIntervalRandom:
        def __init__(self, seed: int) -> None:
            self.seed = seed

        def expovariate(self, rate: float) -> float:
            return float("inf")

    monkeypatch.setattr(workload.random, "Random", InfiniteIntervalRandom)
    with pytest.raises(ValueError, match="inter-arrival"):
        poisson_schedule(5.0, 1, 11)


def test_build_scheduled_requests_preserves_specs_and_offsets() -> None:
    specs = [make_spec("req-a"), make_spec("req-b")]
    scheduled = build_scheduled_requests(specs, [0.0, 0.25])
    assert scheduled == [ScheduledRequest(specs[0], 0.0), ScheduledRequest(specs[1], 0.25)]
    assert [item.spec.request_id for item in scheduled] == ["req-a", "req-b"]


def test_build_scheduled_requests_rejects_bad_lengths_or_order() -> None:
    spec = make_spec()
    with pytest.raises(ValueError, match="equal"):
        build_scheduled_requests([spec], [])
    with pytest.raises(ValueError, match="strictly increasing"):
        build_scheduled_requests([spec, make_spec("req-2")], [0.0, 0.0])


def test_workload_dataclasses_are_immutable() -> None:
    spec = make_spec()
    with pytest.raises(FrozenInstanceError):
        spec.prompt = "changed"
    with pytest.raises(FrozenInstanceError):
        ScheduledRequest(spec, 0.0).offset_s = 1.0
