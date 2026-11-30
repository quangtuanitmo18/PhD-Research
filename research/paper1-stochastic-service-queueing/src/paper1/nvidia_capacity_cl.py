"""Pure mu_hat(16) estimator from the vLLM admission trace (signed uniform-cap amendment B2).

lambda_cap := mu_hat(16) = D16 / tau16, read from the admission trace of a closed-loop k = 16
qualification run. D16 counts COMPLETED events whose running count just before their scheduler
step is k; tau16 is the time with exactly k requests running, both inside the window below.

Replay semantics are those of ``analysis.main.service_rate`` (``_replay``, ``running_trajectory``,
``occupancy_counts``): a scheduler step is a maximal run of consecutive events with the same
``monotonic_ns``; FIRST_SCHEDULED and READMITTED add a request to the running set; PREEMPTED,
COMPLETED, CANCELLED and FAILED remove it; only a COMPLETED of a running request is a death; the
``running_ids`` of the last event of a step must equal the replayed set. Times are the engine's
``monotonic_ns`` (the clock that ``occupancy_counts`` uses). The per-request ``native_*_ns`` fields
are not used: they are optional, per kind, and would break the equivalence with ``occupancy_counts``.
That module is not in the release set, so the replay is restated here rather than imported.

A qualification trace must be a complete, drained segment, so this module is stricter than the
reference replay: the segment starts with nothing running, every request is QUEUED (once) before
any other event, nothing follows a request's terminal event (COMPLETED, CANCELLED, FAILED), and the
running count never exceeds k. Any violation raises ``ValueError``. A running count that never
reaches k raises its subclass ``NeverAtKError`` (a capacity shortfall, not an unreplayable trace).
``share_time_at_c`` replays the same trace with no cap on the running count (``sys.maxsize`` as k),
so it still gives the share of time at or above c for a trace that ``mu16_from_trace`` rejects for
a count that never reaches k, a count above k, or a window that cannot be formed.

Window (trace only, no client-side data):

- It opens at the scheduler step of the ``skip_first_completions``-th completion (a COMPLETED of a
  running request). As in ``occupancy_counts``, an event exactly at the window start is outside, so
  that completion, and any other completion in the same step, is excluded. With
  ``skip_first_completions = 0`` the window opens 1 ns before the first event.
- It closes at the last COMPLETED event before the running count drops below k for the last time:
  let s be the last step after which k requests run; the closing time is that of the latest step
  with a completion at or before step s + 1 (in a closed loop, step s + 1 is the completion that
  starts the drain after the client stops refilling). After it the running count stays below k
  until the trace ends. A completion exactly at the window end is inside.

Shares (reviewer amendment R1): ``share_completions_at_k`` = D16 / completions in the window;
``share_time_at_k`` = tau16 / window length. Halves (R2, report only): the window is split at its
time midpoint m = (start + end) // 2 into (start, m] and (m, end]; ``halves_relative_diff`` is
|a - b| / mean(a, b) of the two half rates (0 when both are 0). An empty half never loses the main
estimate: if either half has no time with k running, the two half rates and their relative
difference are ``None`` and ``halves_note`` is ``HALF_WINDOW_EMPTY`` (otherwise ``halves_note`` is
``None``). ``ValueError`` is raised only for an unreplayable trace or an unusable window (including
no time at k in the whole window), never for the halves; ``NeverAtKError`` (a ``ValueError``) when the
running count never reaches k at all.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

_ADMIT_KINDS = frozenset({"FIRST_SCHEDULED", "READMITTED"})
_REMOVE_KINDS = frozenset({"PREEMPTED", "COMPLETED", "CANCELLED", "FAILED"})
_TERMINAL_KINDS = frozenset({"COMPLETED", "CANCELLED", "FAILED"})
_KNOWN_KINDS = _ADMIT_KINDS | _REMOVE_KINDS | {"QUEUED"}

HALF_WINDOW_EMPTY = "HALF_WINDOW_EMPTY"


class NeverAtKError(ValueError):
    """The running count never reaches k: a capacity shortfall, not an unreplayable trace."""


@dataclass(frozen=True)
class Mu16Estimate:
    d16: int
    tau16_s: float
    mu16_rps: float
    completions: int
    window_start_ns: int
    window_end_ns: int
    share_completions_at_k: float
    share_time_at_k: float
    mu16_first_half_rps: float | None
    mu16_second_half_rps: float | None
    halves_relative_diff: float | None
    halves_note: str | None


@dataclass(frozen=True)
class _Step:
    t_ns: int
    before: int
    after: int
    deaths: int


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _field(event: Any, name: str) -> Any:
    if not isinstance(event, Mapping):
        raise ValueError(f"trace event must be a mapping, got {type(event).__name__}")  # noqa: TRY004
    if name not in event:
        raise ValueError(f"trace event has no {name!r}")
    return event[name]


def _replay(events: Sequence[Mapping[str, Any]], k: int) -> list[_Step]:
    """Replay the trace step by step, with the reference checks plus the lifecycle checks."""
    running: set[str] = set()
    queued: set[str] = set()
    ended: set[str] = set()
    steps: list[_Step] = []
    domain: Any = None
    previous_ns: int | None = None
    i, n = 0, len(events)
    while i < n:
        t_ns = _field(events[i], "monotonic_ns")
        if not _is_int(t_ns):
            raise ValueError(f"event {i}: monotonic_ns must be an int, got {t_ns!r}")
        if previous_ns is not None and t_ns < previous_ns:
            raise ValueError(f"event {i}: monotonic_ns goes backwards")
        previous_ns = t_ns
        before = len(running)
        deaths = 0
        j = i
        while j < n and _field(events[j], "monotonic_ns") == t_ns:
            event = events[j]
            kind = _field(event, "event_kind")
            if kind not in _KNOWN_KINDS:
                raise ValueError(f"event {j}: unknown event_kind {kind!r}")
            event_domain = _field(event, "clock_domain_id")
            if domain is None:
                domain = event_domain
            elif event_domain != domain:
                raise ValueError(
                    f"event {j}: second clock domain {event_domain!r} (trace started in {domain!r})"
                )
            rid = _field(event, "engine_request_id")
            if not isinstance(rid, str) or not rid:
                raise ValueError(f"event {j}: missing engine_request_id")
            if rid in ended:
                raise ValueError(f"event {j}: {kind} of {rid!r} after its terminal event")
            if kind == "QUEUED":
                if rid in queued:
                    raise ValueError(f"event {j}: {rid!r} QUEUED twice")
                queued.add(rid)
            elif rid not in queued:
                raise ValueError(f"event {j}: {kind} of {rid!r} without QUEUED")
            if kind in _ADMIT_KINDS:
                if rid in running:
                    raise ValueError(f"event {j}: {rid!r} admitted while running")
                running.add(rid)
            elif kind in _REMOVE_KINDS:
                was_running = rid in running
                if kind == "PREEMPTED" and not was_running:
                    raise ValueError(f"event {j}: {rid!r} preempted while not running")
                running.discard(rid)
                if kind == "COMPLETED" and was_running:
                    deaths += 1
            if kind in _TERMINAL_KINDS:
                ended.add(rid)
            j += 1
        snapshot = _field(events[j - 1], "running_ids")
        if isinstance(snapshot, (str, bytes)) or not isinstance(snapshot, Sequence):
            raise ValueError(f"event {j - 1}: running_ids must be a list")  # noqa: TRY004
        snapshot_set = set(snapshot)
        if len(snapshot_set) != len(snapshot) or snapshot_set != running:
            raise ValueError(
                f"event {j - 1}: rebuilt running count {len(running)} does not match the logged "
                f"running set of size {len(snapshot)}"
            )
        if len(running) > k:
            raise ValueError(f"event {j - 1}: running count {len(running)} exceeds k={k}")
        steps.append(_Step(t_ns, before, len(running), deaths))
        i = j
    return steps


def _window(steps: Sequence[_Step], k: int, skip: int, first_ns: int) -> tuple[int, int]:
    if skip == 0:
        start_ns = first_ns - 1
    else:
        seen = 0
        start_ns = None
        for step in steps:
            seen += step.deaths
            if seen >= skip:
                start_ns = step.t_ns
                break
        if start_ns is None:
            raise ValueError(
                f"the trace has {seen} completions, not more than skip_first_completions={skip}"
            )
    last_at_k = max((idx for idx, step in enumerate(steps) if step.after >= k), default=None)
    if last_at_k is None:
        raise NeverAtKError(f"the running count never reaches k={k}")
    if last_at_k == len(steps) - 1:
        raise ValueError(
            f"the running count does not drop below k={k} before the trace ends (no drain)"
        )
    end_ns = max((step.t_ns for step in steps[: last_at_k + 2] if step.deaths), default=None)
    if end_ns is None or end_ns <= start_ns:
        raise ValueError(
            "no completions between the skipped completions and the final drop below k"
        )
    return start_ns, end_ns


def _counts_at_k(
    steps: Sequence[_Step], k: int, start_ns: int, end_ns: int
) -> tuple[int, int, int]:
    """(D_k, completions, ns with exactly k running) for the window (start_ns, end_ns]."""
    d_k = 0
    completions = 0
    time_ns = 0
    count = 0
    cursor = start_ns
    for step in steps:
        if step.t_ns <= start_ns:
            count = step.after
            continue
        if step.t_ns > end_ns:
            break
        if count == k:
            time_ns += step.t_ns - cursor
        cursor = step.t_ns
        count = step.after
        if step.deaths:
            completions += step.deaths
            if step.before == k:
                d_k += step.deaths
    if count == k:
        time_ns += end_ns - cursor
    return d_k, completions, time_ns


def _halves(
    steps: Sequence[_Step], k: int, start_ns: int, end_ns: int
) -> tuple[float | None, float | None, float | None, str | None]:
    """(first-half rate, second-half rate, relative difference, note); report only (R2)."""
    mid_ns = (start_ns + end_ns) // 2
    d_a, _c_a, t_a = _counts_at_k(steps, k, start_ns, mid_ns)
    d_b, _c_b, t_b = _counts_at_k(steps, k, mid_ns, end_ns)
    if t_a <= 0 or t_b <= 0:
        return None, None, None, HALF_WINDOW_EMPTY
    mu_a = d_a / (t_a * 1e-9)
    mu_b = d_b / (t_b * 1e-9)
    mean = (mu_a + mu_b) / 2
    return mu_a, mu_b, (0.0 if mean == 0 else abs(mu_a - mu_b) / mean), None


def mu16_from_trace(
    events: Sequence[Mapping[str, Any]],
    *,
    k: int = 16,
    skip_first_completions: int = 100,
) -> Mu16Estimate:
    """mu_hat(k) = D_k / tau_k from a closed-loop admission trace; see the module docstring."""
    if not _is_int(k) or k < 1:
        raise ValueError(f"k must be a positive int, got {k!r}")
    if not _is_int(skip_first_completions) or skip_first_completions < 0:
        raise ValueError(
            f"skip_first_completions must be a non-negative int, got {skip_first_completions!r}"
        )
    if not events:
        raise ValueError("the admission trace is empty")
    steps = _replay(events, k)
    start_ns, end_ns = _window(steps, k, skip_first_completions, steps[0].t_ns)
    d_k, completions, time_ns = _counts_at_k(steps, k, start_ns, end_ns)
    if time_ns <= 0:
        raise ValueError(f"no time with k={k} running in the window")
    mu_a, mu_b, diff, note = _halves(steps, k, start_ns, end_ns)
    return Mu16Estimate(
        d16=d_k,
        tau16_s=time_ns * 1e-9,
        mu16_rps=d_k / (time_ns * 1e-9),
        completions=completions,
        window_start_ns=start_ns,
        window_end_ns=end_ns,
        share_completions_at_k=d_k / completions,
        share_time_at_k=time_ns / (end_ns - start_ns),
        mu16_first_half_rps=mu_a,
        mu16_second_half_rps=mu_b,
        halves_relative_diff=diff,
        halves_note=note,
    )


def share_time_at_c(events: Sequence[Mapping[str, Any]], c: int) -> float:
    """Share of the trace span (first to last event time) with running count >= c.

    Uses the same event replay as ``mu16_from_trace``; 0.0 for a span of zero length.
    """
    if not _is_int(c) or c < 1:
        raise ValueError(f"c must be a positive int, got {c!r}")
    if not events:
        raise ValueError("the admission trace is empty")
    steps = _replay(events, sys.maxsize)
    span = steps[-1].t_ns - steps[0].t_ns
    if span <= 0:
        return 0.0
    at_c = 0
    for prev, step in pairwise(steps):
        if prev.after >= c:
            at_c += step.t_ns - prev.t_ns
    return at_c / span
