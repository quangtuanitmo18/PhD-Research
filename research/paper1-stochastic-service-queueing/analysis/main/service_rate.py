"""Service-rate estimator mu_hat(c) from engine admission-event trajectories (v4 S1, DR-2 section 2.1).

mu_hat(c) = D_c / tau_c, the birth-death maximum-likelihood estimate of the TOTAL completion
rate with c requests running: D_c counts COMPLETED events that occur while c requests are
running and tau_c is the time spent with exactly c running, inside the measurement window.

Event format: mappings (or objects) with the fields of ``paper1.vllm_admission.AdmissionEvent``
that are needed here: ``event_kind``, ``monotonic_ns``, ``clock_domain_id``,
``engine_request_id`` and ``running_ids``. ``running_ids`` holds engine request ids and is the
running set after the scheduler step that produced the event, so all events of one step share a
timestamp and a snapshot. The reconstruction gate (R2.2) replays the event kinds and requires the
replayed set to equal the snapshot at the end of every step.

Estimation accepts TRAIN runs only; SELECTION and FINAL input is refused.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from analysis.main.length_model import require_split

CL_LEVELS: tuple[int, ...] = (1, 2, 4, 8, 12, 16)
MIN_COMPLETIONS_CL_LEVEL = 1600  # 1 / sqrt(D_c) <= 2.5 % (DR-2 R2.6, signed two-tier gate)
MIN_COMPLETIONS_OTHER_LEVEL = 200
CAPACITY_TOLERANCE = 0.10  # DR-2 R2.7

_ADMIT_KINDS = frozenset({"FIRST_SCHEDULED", "READMITTED"})
_REMOVE_KINDS = frozenset({"PREEMPTED", "COMPLETED", "CANCELLED", "FAILED"})
_KNOWN_KINDS = _ADMIT_KINDS | _REMOVE_KINDS | {"QUEUED"}


class TrajectoryIntegrityError(ValueError):
    """The running-count trajectory of a run cannot be reconstructed from its event log (R2.2)."""


@dataclass(frozen=True, slots=True)
class Window:
    """Measurement window of a run on the event log's monotonic clock (R2.3)."""

    start_ns: int
    end_ns: int

    def __post_init__(self) -> None:
        for name in ("start_ns", "end_ns"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{name} must be an int, got {value!r}")  # noqa: TRY004
        if self.end_ns <= self.start_ns:
            raise ValueError("window end_ns must be after start_ns")


def _field(event: Any, name: str) -> Any:
    return event[name] if isinstance(event, Mapping) else getattr(event, name)


def _replay(
    events: Sequence[Any],
    *,
    known_ids: Collection[str] | None,
    initial_running_ids: Collection[str],
) -> list[tuple[int, int, int, int]]:
    """Replay the log step by step. Returns one (time_ns, count_before, count_after, deaths) per step.

    A step is a maximal run of consecutive events with the same timestamp. ``deaths`` counts the
    COMPLETED events of the step whose request was running before the step.
    """
    running = set(initial_running_ids)
    steps: list[tuple[int, int, int, int]] = []
    domain: str | None = None
    previous_ns: int | None = None
    i, n = 0, len(events)
    while i < n:
        t_ns = _field(events[i], "monotonic_ns")
        if isinstance(t_ns, bool) or not isinstance(t_ns, int):
            raise TrajectoryIntegrityError(f"event {i}: monotonic_ns must be an int, got {t_ns!r}")
        if previous_ns is not None and t_ns < previous_ns:
            raise TrajectoryIntegrityError(f"event {i}: monotonic_ns goes backwards")
        previous_ns = t_ns
        before = len(running)
        deaths = 0
        j = i
        while j < n and _field(events[j], "monotonic_ns") == t_ns:
            event = events[j]
            kind = _field(event, "event_kind")
            if kind not in _KNOWN_KINDS:
                raise TrajectoryIntegrityError(f"event {j}: unknown event_kind {kind!r}")
            event_domain = _field(event, "clock_domain_id")
            if domain is None:
                domain = event_domain
            elif event_domain != domain:
                raise TrajectoryIntegrityError(
                    f"event {j}: second clock domain {event_domain!r} (log started in {domain!r})"
                )
            rid = _field(event, "engine_request_id")
            if kind != "QUEUED" or rid is not None:
                if not isinstance(rid, str) or not rid:
                    raise TrajectoryIntegrityError(f"event {j}: missing engine_request_id")
                if known_ids is not None and rid not in known_ids:
                    raise TrajectoryIntegrityError(f"event {j}: unknown request id {rid!r}")
            if kind in _ADMIT_KINDS:
                if rid in running:
                    raise TrajectoryIntegrityError(f"event {j}: {rid!r} admitted while running")
                running.add(rid)
            elif kind in _REMOVE_KINDS:
                was_running = rid in running
                if kind == "PREEMPTED" and not was_running:
                    raise TrajectoryIntegrityError(f"event {j}: {rid!r} preempted while not running")
                running.discard(rid)
                if kind == "COMPLETED" and was_running:
                    deaths += 1
            j += 1
        snapshot = _field(events[j - 1], "running_ids")
        snapshot_set = set(snapshot)
        if known_ids is not None and not snapshot_set <= set(known_ids):
            unknown = min(snapshot_set - set(known_ids))
            raise TrajectoryIntegrityError(f"event {j - 1}: unknown running id {unknown!r}")
        if len(snapshot_set) != len(snapshot) or snapshot_set != running:
            raise TrajectoryIntegrityError(
                f"event {j - 1}: rebuilt running count {len(running)} does not match the logged "
                f"running set of size {len(snapshot)}"
            )
        steps.append((t_ns, before, len(running), deaths))
        i = j
    return steps


def running_trajectory(
    events: Sequence[Any],
    window: Window,
    *,
    known_ids: Collection[str] | None = None,
    initial_running_ids: Collection[str] = (),
) -> list[tuple[float, float, int]]:
    """Piecewise-constant running count inside the window: (t_start_s, t_end_s, c) from the window start."""
    steps = _replay(events, known_ids=known_ids, initial_running_ids=initial_running_ids)
    out: list[tuple[float, float, int]] = []
    count = len(set(initial_running_ids))
    cursor = window.start_ns
    for t_ns, _before, after, _deaths in steps:
        if t_ns <= window.start_ns:
            count = after
            continue
        if t_ns >= window.end_ns:
            break
        if t_ns > cursor:
            out.append(((cursor - window.start_ns) * 1e-9, (t_ns - window.start_ns) * 1e-9, count))
        cursor = t_ns
        count = after
    out.append(((cursor - window.start_ns) * 1e-9, (window.end_ns - window.start_ns) * 1e-9, count))
    return out


def occupancy_counts(
    events: Sequence[Any],
    window: Window,
    k: int,
    *,
    known_ids: Collection[str] | None = None,
    initial_running_ids: Collection[str] = (),
) -> dict[int, tuple[int, float]]:
    """D_c and tau_c (seconds) for c = 1..K inside the window (R2.3-R2.4).

    Deaths are COMPLETED events of running requests with window.start < t <= window.end, attributed
    to the running count just before their scheduler step (several completions of one step all
    belong to that count). CANCELLED, FAILED and PREEMPTED end a residence without a death. Time
    with nothing running is not counted.
    """
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ValueError(f"K must be a positive int, got {k!r}")
    deaths = [0] * (k + 1)
    tau = [0.0] * (k + 1)
    for start_s, end_s, count in running_trajectory(
        events, window, known_ids=known_ids, initial_running_ids=initial_running_ids
    ):
        if count > k:
            raise TrajectoryIntegrityError(f"running count {count} exceeds K={k}")
        tau[count] += end_s - start_s
    for t_ns, before, _after, step_deaths in _replay(
        events, known_ids=known_ids, initial_running_ids=initial_running_ids
    ):
        if step_deaths and window.start_ns < t_ns <= window.end_ns:
            if before > k:
                raise TrajectoryIntegrityError(f"running count {before} exceeds K={k}")
            deaths[before] += step_deaths
    return {c: (deaths[c], tau[c]) for c in range(1, k + 1)}


def pava_non_decreasing(values: Sequence[float], weights: Sequence[float]) -> list[float]:
    """Weighted isotonic (non-decreasing) regression by pool-adjacent-violators (R2.8)."""
    if len(values) != len(weights):
        raise ValueError("values and weights must have the same length")
    blocks: list[list[float]] = []  # [value, weight, size]
    for value, weight in zip(values, weights, strict=True):
        if not (math.isfinite(value) and math.isfinite(weight) and weight > 0.0):
            raise ValueError("PAVA needs finite values and positive finite weights")
        blocks.append([float(value), float(weight), 1.0])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            v2, w2, n2 = blocks.pop()
            v1, w1, n1 = blocks.pop()
            blocks.append([(v1 * w1 + v2 * w2) / (w1 + w2), w1 + w2, n1 + n2])
    out: list[float] = []
    for value, _weight, size in blocks:
        out.extend([value] * int(size))
    return out


@dataclass(frozen=True, slots=True)
class ServiceRateEstimate:
    k: int
    completions: tuple[int, ...]  # D_c, c = 1..K
    time_s: tuple[float, ...]  # tau_c
    raw: tuple[float | None, ...]  # D_c / tau_c, None when tau_c = 0
    rel_se: tuple[float | None, ...]  # 1 / sqrt(D_c), None when D_c = 0
    min_completions: tuple[int, ...]  # the gate that applies at each level
    passes_precision: tuple[bool, ...]
    isotonic: tuple[float | None, ...]  # weighted PAVA of the raw values (levels with D_c > 0)
    isotonic_changed: bool  # the raw values were not non-decreasing
    used: tuple[float | None, ...]  # values for L1 / L1-const; None when not qualified
    interpolated_levels: tuple[int, ...]
    status: str  # "QUALIFIED" | "NOT_QUALIFIED"
    reason: str | None
    capacity_rps: float | None
    capacity_relative_gap: float | None
    capacity_consistent: bool | None
    n_runs: int

    def rates(self) -> tuple[float, ...]:
        """(mu(1), ..., mu(K)) for the queue models; refuses a non-qualified estimate."""
        if self.status != "QUALIFIED" or any(v is None for v in self.used):
            raise ValueError(f"service-rate estimate is not qualified: {self.reason}")
        return tuple(float(v) for v in self.used)  # type: ignore[arg-type]

    def to_payload(self) -> dict[str, object]:
        return {
            "estimator": "BIRTH_DEATH_MLE_D_OVER_TAU",
            "k": self.k,
            "cl_levels": list(CL_LEVELS),
            "levels": [
                {
                    "c": c + 1,
                    "completions": self.completions[c],
                    "time_s": self.time_s[c],
                    "raw": self.raw[c],
                    "rel_se": self.rel_se[c],
                    "min_completions": self.min_completions[c],
                    "passes_precision": self.passes_precision[c],
                    "isotonic": self.isotonic[c],
                    "used": self.used[c],
                    "interpolated": (c + 1) in self.interpolated_levels,
                }
                for c in range(self.k)
            ],
            "isotonic_changed": self.isotonic_changed,
            "status": self.status,
            "reason": self.reason,
            "capacity_rps": self.capacity_rps,
            "capacity_relative_gap": self.capacity_relative_gap,
            "capacity_consistent": self.capacity_consistent,
            "n_runs": self.n_runs,
        }


def estimate_mu(
    runs: Sequence[Mapping[str, Any]],
    k: int,
    *,
    lambda_cap_rps: float | None = None,
) -> ServiceRateEstimate:
    """Pool D_c and tau_c over TRAIN runs and estimate mu(c), c = 1..K (R2.5-R2.9).

    Each run is a mapping with ``run_id``, ``split`` and ``counts`` (the result of
    ``occupancy_counts``). A level that fails the precision gate is replaced by linear
    interpolation between the nearest levels that pass (below the lowest passing level the
    lower anchor is mu(0) = 0) and is flagged; if level K fails, the estimate is not qualified.
    """
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ValueError(f"K must be a positive int, got {k!r}")
    require_split(runs, "TRAIN", caller="estimate_mu")
    if not runs:
        raise ValueError("estimate_mu needs at least one TRAIN run")
    seen: set[str] = set()
    deaths = [0] * (k + 1)
    tau = [0.0] * (k + 1)
    for run in runs:
        run_id = run["run_id"]
        if not isinstance(run_id, str) or not run_id or run_id in seen:
            raise ValueError(f"run ids must be unique non-empty strings, got {run_id!r}")
        seen.add(run_id)
        counts = run["counts"]
        if set(counts) != set(range(1, k + 1)):
            raise ValueError(f"run {run_id!r}: counts must have exactly the levels 1..{k}")
        for c in range(1, k + 1):
            d_c, tau_c = counts[c]
            if isinstance(d_c, bool) or not isinstance(d_c, int) or d_c < 0:
                raise ValueError(f"run {run_id!r}: D_{c} must be a non-negative int")
            if not (math.isfinite(tau_c) and tau_c >= 0.0) or (d_c > 0 and tau_c <= 0.0):
                raise ValueError(f"run {run_id!r}: invalid tau_{c}={tau_c!r} for D_{c}={d_c}")
            deaths[c] += d_c
            tau[c] += float(tau_c)

    levels = range(1, k + 1)
    raw = [deaths[c] / tau[c] if tau[c] > 0.0 else None for c in levels]
    rel_se = [1.0 / math.sqrt(deaths[c]) if deaths[c] > 0 else None for c in levels]
    gate = [MIN_COMPLETIONS_CL_LEVEL if c in CL_LEVELS else MIN_COMPLETIONS_OTHER_LEVEL for c in levels]
    passes = [deaths[c] >= gate[c - 1] for c in levels]

    with_data = [c for c in levels if deaths[c] > 0]
    iso_values = pava_non_decreasing(
        [raw[c - 1] for c in with_data], [tau[c] for c in with_data]  # type: ignore[misc]
    ) if with_data else []
    isotonic: list[float | None] = [None] * k
    for c, value in zip(with_data, iso_values, strict=True):
        isotonic[c - 1] = value
    changed = any(
        abs(isotonic[c - 1] - raw[c - 1]) > 1e-12 * abs(raw[c - 1])  # type: ignore[operator]
        for c in with_data
    )

    status, reason = "QUALIFIED", None
    used: list[float | None] = [None] * k
    interpolated: list[int] = []
    if not passes[k - 1]:
        status = "NOT_QUALIFIED"
        reason = f"level c=K={k} fails the precision gate (D={deaths[k]} < {gate[k - 1]})"
    else:
        passing = [c for c in levels if passes[c - 1]]
        for c in levels:
            if passes[c - 1]:
                used[c - 1] = isotonic[c - 1]
                continue
            interpolated.append(c)
            lower = max((p for p in passing if p < c), default=0)
            upper = min(p for p in passing if p > c)
            lower_value = float(isotonic[lower - 1]) if lower else 0.0  # type: ignore[arg-type]
            upper_value = float(isotonic[upper - 1])  # type: ignore[arg-type]
            used[c - 1] = lower_value + (upper_value - lower_value) * (c - lower) / (upper - lower)

    gap = consistent = None
    if lambda_cap_rps is not None:
        if not (math.isfinite(lambda_cap_rps) and lambda_cap_rps > 0.0):
            raise ValueError(f"lambda_cap_rps must be finite and positive, got {lambda_cap_rps!r}")
        if raw[k - 1] is not None:
            top = used[k - 1] if used[k - 1] is not None else raw[k - 1]
            gap = abs(float(top) - lambda_cap_rps) / lambda_cap_rps  # type: ignore[arg-type]
            consistent = gap <= CAPACITY_TOLERANCE
    return ServiceRateEstimate(
        k=k,
        completions=tuple(deaths[1:]),
        time_s=tuple(tau[1:]),
        raw=tuple(raw),
        rel_se=tuple(rel_se),
        min_completions=tuple(gate),
        passes_precision=tuple(passes),
        isotonic=tuple(isotonic),
        isotonic_changed=changed,
        used=tuple(used),
        interpolated_levels=tuple(interpolated),
        status=status,
        reason=reason,
        capacity_rps=lambda_cap_rps,
        capacity_relative_gap=gap,
        capacity_consistent=consistent,
        n_runs=len(runs),
    )
