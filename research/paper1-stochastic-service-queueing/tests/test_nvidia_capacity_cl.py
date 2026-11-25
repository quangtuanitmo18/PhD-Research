"""Pure mu_hat(16) estimator from the vLLM admission trace (signed uniform-cap amendment B2).

lambda_cap := mu_hat(16) = D16 / tau16 from a closed-loop k = 16 qualification run. The estimator
must give the same D16 and tau16 as ``analysis.main.service_rate.occupancy_counts`` at c = 16 over
the same window; the test may import ``analysis`` but ``src`` must not.
"""

from __future__ import annotations

import heapq
import random
from collections import defaultdict
from collections.abc import Sequence
from typing import Any

import pytest

from analysis.main import service_rate as sr
from paper1.nvidia_capacity_cl import Mu16Estimate, mu16_from_trace

S = 1_000_000_000
MS = 1_000_000
K = 16

_REMOVALS = ("PREEMPTED", "COMPLETED", "CANCELLED", "FAILED")


def _events_from_steps(steps: dict[int, list[tuple[str, str]]]) -> list[dict[str, Any]]:
    """AdmissionEvent-shaped rows; one timestamp is one scheduler step with one running snapshot."""
    running: list[str] = []
    events: list[dict[str, Any]] = []
    for t_ns in sorted(steps):
        # Removals first, then QUEUED, then admissions, as one scheduler step applies them.
        changes = sorted(
            steps[t_ns],
            key=lambda c: 0 if c[0] in _REMOVALS else (1 if c[0] == "QUEUED" else 2),
        )
        for kind, rid in changes:
            if kind in ("FIRST_SCHEDULED", "READMITTED"):
                running.append(rid)
            elif kind != "QUEUED" and rid in running:
                running.remove(rid)
        snapshot = list(running)
        for kind, rid in changes:
            events.append(
                {
                    "event_kind": kind,
                    "monotonic_ns": t_ns,
                    "clock_domain_id": "clock-a",
                    "engine_request_id": rid,
                    "running_ids": snapshot,
                    "native_queued_ns": None,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": None,
                }
            )
    return events


def _random_closed_loop(n_requests: int, *, seed: int) -> list[dict[str, Any]]:
    """Closed loop at k = 16 with random service times and a random client refill delay.

    The refill delay makes the running count dip to 15 (or lower) between a completion and the next
    admission, so not every completion happens at 16. Some completions share a scheduler step.
    """
    rng = random.Random(seed)
    steps: dict[int, list[tuple[str, str]]] = defaultdict(list)
    heap: list[tuple[int, str]] = []
    issued = 0

    def issue(t_ns: int) -> None:
        nonlocal issued
        rid = f"req-{issued:05d}"
        issued += 1
        steps[t_ns].append(("QUEUED", rid))
        start = t_ns + 1 + rng.randrange(2 * MS)
        steps[start].append(("FIRST_SCHEDULED", rid))
        # Service time on a 10 ms grid so that some completions share a step.
        finish = start + 10 * MS * max(1, round(rng.expovariate(1 / 400)))
        heapq.heappush(heap, (finish, rid))

    for _ in range(K):
        issue(0)
    while heap:
        finish, rid = heapq.heappop(heap)
        steps[finish].append(("COMPLETED", rid))
        if issued < n_requests:
            issue(finish + 1 + rng.randrange(50 * MS))
    return _events_from_steps(steps)


def _cycle_trace(
    phases: Sequence[tuple[int, float, float]],
    *,
    ends: dict[int, str] | None = None,
) -> tuple[list[dict[str, Any]], list[int]]:
    """Deterministic closed loop at k = 16 made of cycles.

    Each phase is (cycles, seconds at 16, seconds at 15). A cycle is: the client refills after the
    'seconds at 15' (15 -> 16; the first cycle starts at 16 with no refill), then after the
    'seconds at 16' the oldest running request ends (16 -> 15). Cycle j ends with
    ``ends.get(j, "COMPLETED")``. After the last cycle the client stops refilling and the 15 others
    complete one per second. Returns the events and the end time of every cycle.
    """
    ends = ends or {}
    steps: dict[int, list[tuple[str, str]]] = defaultdict(list)
    running: list[str] = []
    issued = 0

    def admit(t_q: int, t_s: int) -> None:
        nonlocal issued
        rid = f"req-{issued:05d}"
        issued += 1
        steps[t_q].append(("QUEUED", rid))
        steps[t_s].append(("FIRST_SCHEDULED", rid))
        running.append(rid)

    for _ in range(K):
        admit(0, MS)
    t = MS
    cycle_ends: list[int] = []
    cycle = 0
    for n, at16, at15 in phases:
        for _ in range(n):
            cycle += 1
            if cycle > 1:
                admit(t + round(at15 * S / 2), t + round(at15 * S))
                t += round(at15 * S)
            t += round(at16 * S)
            steps[t].append((ends.get(cycle, "COMPLETED"), running.pop(0)))
            cycle_ends.append(t)
    for rid in running:
        t += S
        steps[t].append(("COMPLETED", rid))
    return _events_from_steps(steps), cycle_ends


def test_mu16_matches_analysis_occupancy_counts() -> None:
    events = _random_closed_loop(2000, seed=20261125)
    est = mu16_from_trace(events, k=16, skip_first_completions=100)
    assert isinstance(est, Mu16Estimate)
    window = sr.Window(est.window_start_ns, est.window_end_ns)
    d16, tau16 = sr.occupancy_counts(events, window, 16)[16]
    assert est.d16 == d16
    assert est.tau16_s == pytest.approx(tau16, rel=1e-9, abs=1e-9)
    assert est.mu16_rps == pytest.approx(d16 / tau16, rel=1e-9)
    # The trace dips below 16 between a completion and the refill, so the shares are below 1.
    assert 0.0 < est.share_completions_at_k < 1.0
    assert 0.0 < est.share_time_at_k < 1.0
    assert est.d16 > 1000
    # The window opens at the 100th completion and closes at the final drop from 16.
    completions = [e["monotonic_ns"] for e in events if e["event_kind"] == "COMPLETED"]
    assert est.window_start_ns == completions[99]
    assert est.completions == sum(
        1 for t in completions if est.window_start_ns < t <= est.window_end_ns
    )


def test_mu16_counts_only_completed() -> None:
    phases = [(100, 0.8, 0.2), (300, 0.8, 0.2)]
    ends = {150: "CANCELLED", 250: "FAILED", 350: "CANCELLED"}
    events, _ends = _cycle_trace(phases, ends=ends)
    est = mu16_from_trace(events, k=16, skip_first_completions=100)
    clean = mu16_from_trace(_cycle_trace(phases)[0], k=16, skip_first_completions=100)
    assert clean.d16 == 300 and clean.completions == 300
    # CANCELLED and FAILED end a residence at 16 without a death: three fewer deaths, same time.
    assert est.d16 == 297
    assert est.completions == 297
    assert est.tau16_s == pytest.approx(clean.tau16_s)
    assert est.mu16_rps == pytest.approx(297 / 240.0)


def test_mu16_window_skips_warmup() -> None:
    # Warm-up completions come at a different rate: if they leaked in, mu16 would move.
    phases = [(100, 0.2, 0.2), (200, 0.8, 0.2)]
    events, cycle_ends = _cycle_trace(phases)
    est = mu16_from_trace(events, k=16, skip_first_completions=100)
    assert est.window_start_ns == cycle_ends[99]
    assert est.window_end_ns == cycle_ends[-1]
    assert est.completions == 200
    assert est.d16 == 200
    assert est.tau16_s == pytest.approx(200 * 0.8)
    assert est.mu16_rps == pytest.approx(1.25)
    # With no skip, the warm-up is in the window.
    est0 = mu16_from_trace(events, k=16, skip_first_completions=0)
    assert est0.completions == 300 and est0.mu16_rps > 1.3


def _drop_event(events: list[dict[str, Any]], kind: str, rid: str) -> list[dict[str, Any]]:
    return [e for e in events if not (e["event_kind"] == kind and e["engine_request_id"] == rid)]


def _broken_traces() -> dict[str, list[dict[str, Any]]]:
    events, _ends = _cycle_trace([(100, 0.8, 0.2), (100, 0.8, 0.2)])
    rid = "req-00150"
    cases: dict[str, list[dict[str, Any]]] = {}
    cases["completed without queued"] = _drop_event(events, "QUEUED", rid)
    # A COMPLETED of a request the trace never saw. The reference replay accepts it (no death, the
    # snapshot is unchanged); a qualification trace must not.
    stray = dict(events[-1])
    stray.update(engine_request_id="req-99999", monotonic_ns=events[-1]["monotonic_ns"] + S)
    cases["completed of an unknown request"] = [*events, stray]
    backwards = [dict(e) for e in events]
    backwards[400]["monotonic_ns"] = 0
    cases["time goes backwards"] = backwards
    snapshot = [dict(e) for e in events]
    snapshot[400]["running_ids"] = []
    cases["snapshot mismatch"] = snapshot
    domain = [dict(e) for e in events]
    domain[-1]["clock_domain_id"] = "clock-b"
    cases["second clock domain"] = domain
    unknown = [dict(e) for e in events]
    unknown[10]["event_kind"] = "MYSTERY"
    cases["unknown event kind"] = unknown
    idx = next(
        i
        for i, e in enumerate(events)
        if e["engine_request_id"] == "req-00151" and e["event_kind"] == "COMPLETED"
    )
    again = dict(events[idx])
    again.update(monotonic_ns=events[idx]["monotonic_ns"] + 1)
    cases["event after a terminal event"] = [*events[: idx + 1], again, *events[idx + 1 :]]
    over: dict[int, list[tuple[str, str]]] = defaultdict(list)
    for i in range(K + 1):
        over[0].append(("QUEUED", f"req-{i}"))
        over[MS].append(("FIRST_SCHEDULED", f"req-{i}"))
        over[(i + 1) * S].append(("COMPLETED", f"req-{i}"))
    cases["running count above k"] = _events_from_steps(over)
    cases["empty trace"] = []
    return cases


@pytest.mark.parametrize("case", sorted(_broken_traces()))
def test_mu16_refuses_broken_trace(case: str) -> None:
    with pytest.raises(ValueError):
        mu16_from_trace(_broken_traces()[case], k=16, skip_first_completions=100)


def test_mu16_refuses_unusable_window() -> None:
    events, _ends = _cycle_trace([(100, 0.8, 0.2), (20, 0.8, 0.2)])
    # Fewer completions than the skip: no window.
    with pytest.raises(ValueError, match="completions"):
        mu16_from_trace(events, k=16, skip_first_completions=500)
    # The trace never leaves 16 (cut before the drain): no closing drop.
    last_admit = max(e["monotonic_ns"] for e in events if e["event_kind"] == "FIRST_SCHEDULED")
    cut = [e for e in events if e["monotonic_ns"] <= last_admit]
    with pytest.raises(ValueError, match="below k"):
        mu16_from_trace(cut, k=16, skip_first_completions=10)
    # Never reaches k.
    with pytest.raises(ValueError, match="never reaches"):
        mu16_from_trace(events, k=17, skip_first_completions=100)
    for bad in (0, -1, True, 2.0):
        with pytest.raises(ValueError):
            mu16_from_trace(events, k=bad, skip_first_completions=100)  # type: ignore[arg-type]
    for bad_skip in (-1, True, 1.5):
        with pytest.raises(ValueError):
            mu16_from_trace(events, k=16, skip_first_completions=bad_skip)  # type: ignore[arg-type]


def test_mu16_shares_and_halves() -> None:
    # R1: 20 % of the window at 15 running, every completion at 16.
    events, _ends = _cycle_trace([(100, 0.8, 0.2), (300, 0.8, 0.2)])
    est = mu16_from_trace(events, k=16, skip_first_completions=100)
    assert est.share_time_at_k == pytest.approx(0.80, abs=1e-9)
    assert est.share_completions_at_k == pytest.approx(1.0)
    assert est.mu16_first_half_rps == pytest.approx(1.25)
    assert est.mu16_second_half_rps == pytest.approx(1.25)
    assert est.halves_relative_diff == pytest.approx(0.0, abs=1e-12)
    # R2: a rate step at the time midpoint. Both halves last 100 s and keep 80 % at 16.
    stepped, cycle_ends = _cycle_trace([(100, 0.8, 0.2), (100, 0.8, 0.2), (200, 0.4, 0.1)])
    est2 = mu16_from_trace(stepped, k=16, skip_first_completions=100)
    assert (est2.window_start_ns + est2.window_end_ns) // 2 == cycle_ends[199]
    assert est2.share_time_at_k == pytest.approx(0.80, abs=1e-9)
    assert est2.d16 == 300
    assert est2.tau16_s == pytest.approx(160.0)
    assert est2.mu16_rps == pytest.approx(300 / 160.0)
    assert est2.mu16_first_half_rps == pytest.approx(1.25)
    assert est2.mu16_second_half_rps == pytest.approx(2.5)
    assert est2.halves_relative_diff == pytest.approx(1.25 / 1.875)
    # A share of completions below 1: a second end at 15 (before the refill) in some cycles.
    mixed = _random_closed_loop(400, seed=7)
    est3 = mu16_from_trace(mixed, k=16, skip_first_completions=100)
    assert est3.share_completions_at_k == pytest.approx(est3.d16 / est3.completions)
