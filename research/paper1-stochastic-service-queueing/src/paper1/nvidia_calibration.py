"""Bounded capacity calibration, DEADLINE-CAL quantiles, and pre-main schedule freeze."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
LADDER_MULTIPLIERS: tuple[float, ...] = (0.5, 1.0, 1.5, 2.0)


@dataclass(frozen=True, slots=True)
class CalibrationConfig:
    model_id: str
    window_seconds: float = 120.0
    subwindow_seconds: float = 30.0
    bisection_steps: int = 3
    operator_cost_approved: bool = False
    source_sha256: str = ""
    config_sha256: str = ""
    runtime_sha256: str = ""
    raw_file_inventory: Mapping[str, str] | None = None


@dataclass(frozen=True, slots=True)
class ProbeObservation:
    rate_rps: float
    attempted_requests: int
    completed_requests: int
    model_or_server_errors: int
    safety_cap_reached: bool
    dispatch_lag_p99_s: float
    window_mean_q: tuple[float, float, float, float]
    resource_samples_count: int


@dataclass(frozen=True, slots=True)
class ProbeEvaluation:
    rate_rps: float
    passed: bool
    completion_ratio: float
    queue_slope_per_s: float
    reasons: tuple[str, ...]
    observation: ProbeObservation


CAPACITY_SCHEMA_V2 = "paper1-nvidia-capacity-v2"
CAPACITY_SCHEMA_V3 = "paper1-nvidia-capacity-v3"


@dataclass(frozen=True, slots=True)
class CapacityReport:
    model_id: str
    status: str
    initial_r0: float
    lambda_cap_hat: float | None
    bracket: tuple[float, float] | None
    probe_count: int
    probes: tuple[ProbeEvaluation, ...]
    evidence_sha256: str
    source_sha256: str = ""
    config_sha256: str = ""
    runtime_sha256: str = ""
    raw_file_inventory: Mapping[str, str] | None = None
    # Schema paper1-nvidia-capacity-v3 (signed uniform-cap amendment B2, 2026-11-25): closed-loop
    # mu_hat(16) qualification. A v2 report keeps the defaults below and its bytes; a v3 report has
    # no R0 step (``initial_r0`` 0.0, not serialised) and no bracket.
    schema_version: str = CAPACITY_SCHEMA_V2
    method: str | None = None
    replicates: tuple[Mapping[str, Any], ...] = ()
    replicate_relative_diff: float | None = None
    qualification_completions: int | None = None
    next_qualification_completions: int | None = None


@dataclass(frozen=True, slots=True)
class DeadlineCalibrationRun:
    model_id: str
    stage: str
    seed: int
    attempted_requests: int
    completed_requests: int
    engine_total_ms: tuple[float, ...]
    source_sha256: str


@dataclass(frozen=True, slots=True)
class SkeletonSchedule:
    run_id: str
    model_id: str
    stage: str
    rho_nominal: float | None
    unit_arrival_offsets_s: tuple[float, ...]
    skeleton_sha256: str


@dataclass(frozen=True, slots=True)
class ConcreteSchedule:
    run_id: str
    model_id: str
    stage: str
    rho_nominal: float | None
    actual_lambda: float
    arrival_offsets_s: tuple[float, ...]
    schedule_sha256: str
    skeleton_sha256: str = ""


@dataclass(frozen=True, slots=True)
class ScenarioFreeze:
    capacities: Mapping[str, float]
    deadline_grids: Mapping[str, tuple[float, ...]]
    concrete_schedules: Mapping[str, ConcreteSchedule]
    freeze_sha256: str
    capacity_evidence_sha256: Mapping[str, str] = ()  # type: ignore[assignment]
    deadline_source_sha256: Mapping[str, str] = ()  # type: ignore[assignment]
    source_sha256: str = ""
    config_sha256: str = ""
    runtime_sha256: str = ""
    raw_file_inventory: Mapping[str, str] | None = None
    # Campaign v4 only (DR-5 R5.6): which grid value is which DEADLINE-CAL quantile, per model.
    # None for earlier campaigns, whose freeze payload and digest are unchanged.
    deadline_quantiles_ms: Mapping[str, Mapping[str, float]] | None = None
    # Run-limits record L2 (T-b, signed 2026-11-25): per-run warm-up timeout, keyed by run_id.
    # None for campaigns frozen without a timing prior, whose freeze payload and digest are unchanged.
    warmup_timeouts: Mapping[str, Mapping[str, Any]] | None = None
    # Ruling R9: SHA-256 of the timing-prior file's bytes; set only when a prior was used.
    timing_prior_sha256: str | None = None
    # Run-limits record L6 (ruling R13): SHA-256 of qualification/feasibility-report.json; set only
    # when a timing prior was used, so a no-prior freeze keeps its payload and digest.
    feasibility_report_sha256: str | None = None
    # Config-digest note option A' (signed 2026-12-07): the provenance of each capacity report when
    # the two models were calibrated by two campaign v4 DEV campaigns (source campaign, its signed
    # contract digest, its runtime digest). None for every other freeze, whose payload is unchanged.
    capacity_provenance: Mapping[str, Mapping[str, str]] | None = None



class CapacityProbeRunner(Protocol):
    def measure_closed_loop_r0(self) -> float: ...
    def run_poisson_probe(self, rate_rps: float) -> ProbeObservation: ...


def _queue_slope_per_second(
    window_mean_q: tuple[float, float, float, float],
    subwindow_seconds: float = 30.0,
) -> float:
    """Ordinary least squares slope of mean queue length across four 30s subwindows."""
    times = tuple((i + 0.5) * subwindow_seconds for i in range(4))
    t_bar = sum(times) / 4.0
    q_bar = sum(window_mean_q) / 4.0
    num = sum((t - t_bar) * (q - q_bar) for t, q in zip(times, window_mean_q, strict=True))
    den = sum((t - t_bar) ** 2 for t in times)
    return num / den


# The probe reasons that mean overload or failure, not a queue trend: shared by evaluate_probe_pass
# and the X1 stop rule of the check probe (check_probe_hard_reasons), so the two cannot drift apart.
HARD_OVERLOAD_REASONS = frozenset({"COMPLETION_RATIO_BELOW_099", "MODEL_OR_SERVER_ERROR", "SAFETY_CAP_REACHED"})
PROBE_COMPLETION_RATIO_FLOOR = 0.99


def _hard_overload_reasons(obs: ProbeObservation) -> tuple[str, ...]:
    """Completion ratio below 0.99, any model/server error (timeouts included), outstanding cap reached."""
    ratio = obs.completed_requests / obs.attempted_requests if obs.attempted_requests > 0 else 0.0
    reasons: list[str] = []
    if ratio < PROBE_COMPLETION_RATIO_FLOOR:
        reasons.append("COMPLETION_RATIO_BELOW_099")
    if obs.model_or_server_errors > 0:
        reasons.append("MODEL_OR_SERVER_ERROR")
    if obs.safety_cap_reached:
        reasons.append("SAFETY_CAP_REACHED")
    return tuple(reasons)


def evaluate_probe_pass(
    obs: ProbeObservation,
    *,
    window_seconds: float = 120.0,
    subwindow_seconds: float = 30.0,
) -> ProbeEvaluation:
    """Evaluate the runbook Section 9 technical pass inequalities for a single probe."""
    reasons: list[str] = []
    lam = obs.rate_rps
    if not math.isfinite(lam) or lam <= 0:
        raise ValueError("probe rate_rps must be positive and finite")
    if obs.attempted_requests < 0:
        raise ValueError("attempted_requests must be non-negative")
    if len(obs.window_mean_q) != 4:
        raise ValueError("window_mean_q must have 4 subwindows")

    comp_ratio = (
        obs.completed_requests / obs.attempted_requests
        if obs.attempted_requests > 0
        else 0.0
    )
    if obs.attempted_requests < 4:
        reasons.append("INSUFFICIENT_PROBE_ARRIVALS")
    if not math.isfinite(obs.dispatch_lag_p99_s) or any(
        not math.isfinite(q) for q in obs.window_mean_q
    ):
        reasons.append("NONFINITE_METRIC")
        return ProbeEvaluation(
            rate_rps=lam,
            passed=False,
            completion_ratio=comp_ratio,
            queue_slope_per_s=float("nan"),
            reasons=tuple(reasons),
            observation=obs,
        )

    reasons.extend(_hard_overload_reasons(obs))
    if obs.resource_samples_count < int(window_seconds):
        reasons.append("INSUFFICIENT_RESOURCE_SAMPLES")

    max_lag_s = max(0.005, 0.05 / lam)
    if obs.dispatch_lag_p99_s > max_lag_s:
        reasons.append("DISPATCH_LAG_EXCEEDED")

    slope = _queue_slope_per_second(obs.window_mean_q, subwindow_seconds)
    if not math.isfinite(slope):
        reasons.append("NONFINITE_METRIC")
    elif slope > 0.01 * lam:
        reasons.append("QUEUE_SLOPE_EXCEEDED")

    q_first, _, _, q_last = obs.window_mean_q
    if q_last > q_first + max(2.0, 0.02 * lam * window_seconds):
        reasons.append("QUEUE_DRIFT_EXCEEDED")

    return ProbeEvaluation(
        rate_rps=lam,
        passed=len(reasons) == 0,
        completion_ratio=comp_ratio,
        queue_slope_per_s=slope,
        reasons=tuple(reasons),
        observation=obs,
    )


# Signed uniform-cap amendment B2 / X1 (2026-11-25): after a RESOLVED closed-loop mu_hat(16)
# qualification, one Poisson check probe at 0.80 x lambda_cap_hat, with a 480 s window and 120 s
# sub-windows. A fail is always recorded; it stops the stage only on these reasons (a timeout is a
# MODEL_OR_SERVER_ERROR and also lowers the completion ratio). It never refuses the qualification.
CHECK_PROBE_RATE_FRACTION = 0.80
CHECK_PROBE_WINDOW_S = 480.0
CHECK_PROBE_SUBWINDOW_S = 120.0
# Ruling P19: a check probe that raises is recorded with this reason (``CHECK_PROBE_EXCEPTION: <type>``)
# and is a hard stop, like the HARD_OVERLOAD_REASONS (defined above evaluate_probe_pass).
CHECK_PROBE_EXCEPTION_REASON = "CHECK_PROBE_EXCEPTION"


def evaluate_check_probe(obs: ProbeObservation) -> ProbeEvaluation:
    """The section 9 pass rule on the check probe's 480 s window and 120 s sub-windows (X1)."""
    return evaluate_probe_pass(obs, window_seconds=CHECK_PROBE_WINDOW_S, subwindow_seconds=CHECK_PROBE_SUBWINDOW_S)


def check_probe_hard_reasons(evaluation: ProbeEvaluation) -> tuple[str, ...]:
    """The X1 stop reasons of a check probe: an exception reason first, then the hard reasons in the
    order evaluate_probe_pass reports them.

    ``evaluate_probe_pass`` returns early on NONFINITE_METRIC, before its hard checks, so they are
    also read from the observation (the same ``_hard_overload_reasons``): a missing telemetry
    sub-window cannot hide a timeout or the outstanding cap.
    """
    exceptions = tuple(
        r for r in evaluation.reasons
        if r == CHECK_PROBE_EXCEPTION_REASON or r.startswith(CHECK_PROBE_EXCEPTION_REASON + ":")
    )
    found = {r for r in evaluation.reasons if r in HARD_OVERLOAD_REASONS}
    found.update(_hard_overload_reasons(evaluation.observation))
    order = ("COMPLETION_RATIO_BELOW_099", "MODEL_OR_SERVER_ERROR", "SAFETY_CAP_REACHED")
    return exceptions + tuple(r for r in order if r in found)


def check_probe_exception_evaluation(
    rate_rps: float, exc: BaseException, observation: ProbeObservation | None = None
) -> ProbeEvaluation:
    """Ruling P19: the record of a check probe that raised, with whatever observation exists.

    Without one, the observation is empty (0 attempts, non-finite lag and queue, 0 samples). The
    reasons are ``CHECK_PROBE_EXCEPTION: <type>`` followed by the pass rule's reasons on that
    observation; the outcome is always HARD_OVERLOAD.
    """
    nan = float("nan")
    obs = observation or ProbeObservation(
        rate_rps=float(rate_rps), attempted_requests=0, completed_requests=0, model_or_server_errors=0,
        safety_cap_reached=False, dispatch_lag_p99_s=nan, window_mean_q=(nan, nan, nan, nan),
        resource_samples_count=0,
    )
    base = evaluate_check_probe(obs)
    reasons = (f"{CHECK_PROBE_EXCEPTION_REASON}: {type(exc).__name__}", *base.reasons)
    return ProbeEvaluation(
        rate_rps=base.rate_rps, passed=False, completion_ratio=base.completion_ratio,
        queue_slope_per_s=base.queue_slope_per_s, reasons=reasons, observation=obs,
    )


def check_probe_outcome(evaluation: ProbeEvaluation) -> Literal["PASS", "FAIL_RECORDED", "HARD_OVERLOAD"]:
    """X1: HARD_OVERLOAD stops the stage; FAIL_RECORDED (e.g. slope- or drift-only) continues."""
    if check_probe_hard_reasons(evaluation):
        return "HARD_OVERLOAD"
    if evaluation.reasons or not evaluation.passed:
        return "FAIL_RECORDED"
    return "PASS"


def _sha_json(payload: object) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def capacity_search(
    probe: CapacityProbeRunner,
    config: CalibrationConfig,
) -> CapacityReport:
    """Run bounded 4-step ladder + 3-step bisection capacity calibration (max 7 Poisson probes)."""
    from paper1.nvidia_evidence import canonical_sha256, capacity_report_payload

    if type(config.operator_cost_approved) is not bool or config.operator_cost_approved is not True:
        raise ValueError("operator_cost_approved is required before running capacity_search")
    r0 = float(probe.measure_closed_loop_r0())
    if not math.isfinite(r0) or r0 <= 0:
        raise ValueError("closed-loop initial rate r0 must be positive and finite")

    evaluations: list[ProbeEvaluation] = []
    last_pass_rate: float | None = None
    first_fail_rate: float | None = None

    for mult in LADDER_MULTIPLIERS:
        rate = mult * r0
        obs = probe.run_poisson_probe(rate)
        ev = evaluate_probe_pass(
            obs,
            window_seconds=config.window_seconds,
            subwindow_seconds=config.subwindow_seconds,
        )
        evaluations.append(ev)
        if ev.passed:
            last_pass_rate = rate
        else:
            first_fail_rate = rate
            break

    if last_pass_rate is None or first_fail_rate is None:
        return CapacityReport(
            model_id=config.model_id,
            status="CAPACITY_UNRESOLVED",
            initial_r0=r0,
            lambda_cap_hat=None,
            bracket=None,
            probe_count=len(evaluations),
            probes=tuple(evaluations),
            evidence_sha256="",
        )

    low = last_pass_rate
    high = first_fail_rate
    for _ in range(config.bisection_steps):
        mid = 0.5 * (low + high)
        obs = probe.run_poisson_probe(mid)
        ev = evaluate_probe_pass(
            obs,
            window_seconds=config.window_seconds,
            subwindow_seconds=config.subwindow_seconds,
        )
        evaluations.append(ev)
        if ev.passed:
            low = mid
        else:
            high = mid

    raw_inv = dict(config.raw_file_inventory) if config.raw_file_inventory is not None else None
    provisional = CapacityReport(
        model_id=config.model_id,
        status="RESOLVED",
        initial_r0=r0,
        lambda_cap_hat=low,
        bracket=(low, high),
        probe_count=len(evaluations),
        probes=tuple(evaluations),
        evidence_sha256="",
        source_sha256=config.source_sha256,
        config_sha256=config.config_sha256,
        runtime_sha256=config.runtime_sha256,
        raw_file_inventory=raw_inv,
    )
    digest = canonical_sha256(capacity_report_payload(provisional))
    return CapacityReport(
        model_id=config.model_id,
        status="RESOLVED",
        initial_r0=r0,
        lambda_cap_hat=low,
        bracket=(low, high),
        probe_count=len(evaluations),
        probes=tuple(evaluations),
        evidence_sha256=digest,
        source_sha256=config.source_sha256,
        config_sha256=config.config_sha256,
        runtime_sha256=config.runtime_sha256,
        raw_file_inventory=raw_inv,
    )


def _quantile(sorted_vals: Sequence[float], q: float) -> float:
    n = len(sorted_vals)
    pos = q * (n - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(sorted_vals[lo])
    frac = pos - lo
    return float(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac)


def _compute_deadline_grid(dl_run: DeadlineCalibrationRun) -> tuple[float, ...]:
    if dl_run.stage != "DEADLINE-CAL":
        raise ValueError("deadline grid must come exclusively from stage DEADLINE-CAL")
    if dl_run.seed != 101:
        raise ValueError("DEADLINE-CAL requires seed 101")
    if dl_run.attempted_requests != 1100 or dl_run.completed_requests < 1000:
        raise ValueError("DEADLINE-CAL requires 1100 attempts and >= 1000 completions")
    if len(dl_run.engine_total_ms) != dl_run.completed_requests:
        raise ValueError("DEADLINE-CAL engine_total_ms length must match completed_requests")
    if not _SHA256_RE.fullmatch(dl_run.source_sha256):
        raise ValueError("DEADLINE-CAL source_sha256 must be a valid SHA-256 hex digest")

    vals = sorted(float(x) for x in dl_run.engine_total_ms)
    if any(not math.isfinite(v) or v <= 0 for v in vals):
        raise ValueError("DEADLINE-CAL durations must be positive and finite")
    q50 = _quantile(vals, 0.50)
    q90 = _quantile(vals, 0.90)
    q95 = _quantile(vals, 0.95)
    grid = tuple(sorted({round(q50, 6), round(q90, 6), round(q95, 6), round(2.0 * q95, 6)}))
    return grid


HOST_IDENTITY_SCHEMA = "paper1-nvidia-host-identity-v1"
HOST_IDENTITY_TOLERANCE = 0.05


def host_identity_evidence(
    model_id: str, frozen_lambda_cap_rps: float, new_lambda_cap_rps: float
) -> dict[str, object]:
    """DR-4 R4.12: evidence that a new host reproduces the frozen capacity within 5 %.

    When the host changes between DEV and FINAL, CAP-CAL is run again on the new host. Its
    result is a check, not a calibration: FINAL may start only if
    |lambda_cap(new) - lambda_cap(DEV)| / lambda_cap(DEV) <= 5 %, and the frozen DEV value keeps
    defining rho_nom and the schedules. This payload is written to its own qualification file;
    it is never an input of a scenario freeze.
    """
    values = (frozen_lambda_cap_rps, new_lambda_cap_rps)
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in values) or any(
        not math.isfinite(float(v)) or float(v) <= 0.0 for v in values
    ):
        raise ValueError("lambda_cap values must be positive finite numbers")
    gap = abs(float(new_lambda_cap_rps) - float(frozen_lambda_cap_rps)) / float(frozen_lambda_cap_rps)
    return {
        "schema_version": HOST_IDENTITY_SCHEMA,
        "model_id": str(model_id),
        "frozen_lambda_cap_rps": float(frozen_lambda_cap_rps),
        "new_host_lambda_cap_rps": float(new_lambda_cap_rps),
        "relative_difference": gap,
        "tolerance": HOST_IDENTITY_TOLERANCE,
        "final_may_start": gap <= HOST_IDENTITY_TOLERANCE,
        "enters_scenario_freeze": False,
    }


DEADLINE_QUANTILE_LABELS: tuple[str, ...] = ("q0.50", "q0.90", "q0.95", "2xq0.95")
PRIMARY_DEADLINE_LABEL = "q0.90"


def compute_deadline_quantiles_ms(dl_run: DeadlineCalibrationRun) -> dict[str, float]:
    """Labelled DEADLINE-CAL quantiles in ms (DR-5 R5.6): which grid value is which quantile.

    The values are rounded exactly as in ``_compute_deadline_grid``, so every labelled value is
    a member of the grid; the grid itself (the sorted set) is unchanged. The primary deadline
    d0 is the value labelled ``q0.90``, selected by this label and never by grid position.
    """
    grid = _compute_deadline_grid(dl_run)  # same validation as the grid
    vals = sorted(float(x) for x in dl_run.engine_total_ms)
    q95 = _quantile(vals, 0.95)
    labelled = {
        "q0.50": round(_quantile(vals, 0.50), 6),
        "q0.90": round(_quantile(vals, 0.90), 6),
        "q0.95": round(q95, 6),
        "2xq0.95": round(2.0 * q95, 6),
    }
    if any(value not in grid for value in labelled.values()):
        raise ValueError("labelled deadline quantiles must be members of the deadline grid")
    return labelled


def freeze_rates_and_deadlines(
    capacities: Mapping[str, CapacityReport],
    deadline_calibrations: Mapping[str, DeadlineCalibrationRun],
    skeletons: Sequence[SkeletonSchedule],
    *,
    operator_cost_approved: bool = False,
    source_sha256: str = "",
    config_sha256: str = "",
    runtime_sha256: str = "",
    raw_file_inventory: Mapping[str, str] | None = None,
    include_deadline_quantiles: bool = False,
    warmup_timeouts: Mapping[str, Mapping[str, Any]] | None = None,
    timing_prior_sha256: str | None = None,
    feasibility_report_sha256: str | None = None,
    calibration_config_sha256: Mapping[str, str] | None = None,
) -> ScenarioFreeze:
    """Bind both-model capacity calibrations, DEADLINE-CAL grids, and concrete schedules.

    ``include_deadline_quantiles`` (campaign v4) also stores the labelled DEADLINE-CAL quantiles,
    so that the primary deadline d0 can be selected by its label q0.90.
    ``warmup_timeouts`` (run-limits record L2) is stored in canonical form; None keeps the old payload.

    ``calibration_config_sha256`` (config-digest note option A', signed 2026-12-07): the two signed
    contract digests per model (7B <- nvidia-campaign-v4-dev, 3B <- nvidia-campaign-v4-dev-3b),
    read by the caller from the release descriptor. When given, each capacity report must carry
    exactly its model's digest; ``runtime_sha256`` is not compared between the two reports (the
    caller checks the stable preflight fields instead); ``source_sha256`` must still be equal; each
    report's raw-file inventory is namespaced by its source campaign; and the freeze records the
    per-model provenance. When None the single-campaign rule is unchanged.
    """
    from paper1.nvidia_evidence import (
        canonical_sha256,
        normalize_warmup_timeouts,
        scenario_freeze_payload,
        verify_capacity_report,
    )
    from paper1.nvidia_workload import map_e4_integrated_intensity

    if type(operator_cost_approved) is not bool or operator_cost_approved is not True:
        raise ValueError("operator_cost_approved is required before freezing main schedules")
    allowed_model_sets = ({"main7b", "external3b"}, {"main7b"})
    if set(capacities) not in allowed_model_sets or set(deadline_calibrations) != set(capacities):
        raise ValueError("both main7b and external3b calibrations are required")
    active_models = tuple(m for m in ("main7b", "external3b") if m in capacities)

    cap_map: dict[str, float] = {}
    cap_sha_map: dict[str, str] = {}
    grid_map: dict[str, tuple[float, ...]] = {}
    quantile_map: dict[str, dict[str, float]] = {}
    dl_sha_map: dict[str, str] = {}
    for model_id in active_models:
        cap = capacities[model_id]
        if (
            cap.model_id != model_id
            or cap.status != "RESOLVED"
            or cap.lambda_cap_hat is None
            or cap.lambda_cap_hat <= 0
        ):
            raise ValueError(f"capacity is unresolved for {model_id}")
        cap_sha_map[model_id] = verify_capacity_report(cap)
        dl = deadline_calibrations[model_id]
        if dl.model_id != model_id:
            raise ValueError(f"deadline calibration model_id mismatch for {model_id}")
        cap_map[model_id] = float(cap.lambda_cap_hat)
        grid_map[model_id] = _compute_deadline_grid(dl)
        if include_deadline_quantiles:
            quantile_map[model_id] = compute_deadline_quantiles_ms(dl)
        dl_sha_map[model_id] = canonical_sha256(
            {
                "model_id": dl.model_id,
                "stage": dl.stage,
                "seed": dl.seed,
                "attempted_requests": dl.attempted_requests,
                "completed_requests": dl.completed_requests,
                "engine_total_ms": [float(x) for x in dl.engine_total_ms],
                "source_sha256": dl.source_sha256,
            }
        )

    c7 = capacities["main7b"]
    c3 = capacities.get("external3b")
    capacity_provenance: dict[str, dict[str, str]] | None = None
    if calibration_config_sha256 is not None:
        if set(calibration_config_sha256) != {"main7b", "external3b"} or c3 is None:
            raise ValueError("per-model calibration digests need both main7b and external3b reports")
        if len(set(calibration_config_sha256.values())) != 2:
            raise ValueError("the two calibrating contracts must have two different digests")
        compared: tuple[str, ...] = ("source_sha256",)
        capacity_provenance = {}
        for model_id in active_models:
            cap = capacities[model_id]
            expected = str(calibration_config_sha256[model_id])
            source = V4_CALIBRATING_CAMPAIGNS[model_id]
            if getattr(cap, "config_sha256", "") != expected:
                raise ValueError(
                    f"{model_id} capacity report config_sha256 is not the signed contract digest of {source}"
                )
            capacity_provenance[model_id] = {
                "source_campaign_id": source,
                "config_sha256": expected,
                "runtime_sha256": str(getattr(cap, "runtime_sha256", "")),
            }
    else:
        compared = ("source_sha256", "config_sha256", "runtime_sha256")
    for attr in compared:
        v7 = getattr(c7, attr, "")
        v3 = getattr(c3, attr, "") if c3 is not None else ""
        if v7 and v3 and v7 != v3:
            raise ValueError(f"conflicting {attr} between main7b and external3b capacity reports")

    eff_src = source_sha256 or getattr(c7, "source_sha256", "") or (getattr(c3, "source_sha256", "") if c3 is not None else "")
    eff_cfg = config_sha256 or getattr(c7, "config_sha256", "") or (getattr(c3, "config_sha256", "") if c3 is not None else "")
    eff_rt = runtime_sha256 or getattr(c7, "runtime_sha256", "") or (getattr(c3, "runtime_sha256", "") if c3 is not None else "")
    cap_inventories: list[Mapping[str, str] | None] = [
        getattr(c7, "raw_file_inventory", None),
        getattr(c3, "raw_file_inventory", None) if c3 is not None else None,
    ]
    if capacity_provenance is not None:
        cap_inventories = [
            namespaced_capacity_inventory(m, getattr(capacities[m], "raw_file_inventory", None))
            for m in active_models
        ]
    merged_inv: dict[str, str] = {}
    for inv in (*cap_inventories, raw_file_inventory):
        if isinstance(inv, Mapping):
            for k, v in inv.items():
                if k in merged_inv and merged_inv[k] != v:
                    raise ValueError(f"conflicting raw_file_inventory digest for {k!r}")
                merged_inv[str(k)] = str(v)
    eff_inv = merged_inv if merged_inv else None

    concrete: dict[str, ConcreteSchedule] = {}
    for skel in skeletons:
        if skel.model_id not in cap_map:
            raise ValueError(f"unknown model_id on skeleton: {skel.model_id}")
        if not _SHA256_RE.fullmatch(skel.skeleton_sha256):
            raise ValueError("skeleton_sha256 must be a valid SHA-256 digest")
        if skel.stage == "E4" or skel.rho_nominal is None:
            lam = cap_map[skel.model_id]
            offsets = tuple(
                map_e4_integrated_intensity(u, lambda_cap=lam)
                for u in skel.unit_arrival_offsets_s
            )
        else:
            lam = skel.rho_nominal * cap_map[skel.model_id]
            if lam <= 0:
                raise ValueError("derived actual_lambda must be positive")
            offsets = tuple(u / lam for u in skel.unit_arrival_offsets_s)
        sched_sha = canonical_sha256(
            {
                "run_id": skel.run_id,
                "model_id": skel.model_id,
                "stage": skel.stage,
                "rho_nominal": float(skel.rho_nominal) if skel.rho_nominal is not None else None,
                "actual_lambda_rps": lam,
                "offsets_s": [float(x) for x in offsets],
                "skeleton_sha256": skel.skeleton_sha256,
            }
        )
        concrete[skel.run_id] = ConcreteSchedule(
            run_id=skel.run_id,
            model_id=skel.model_id,
            stage=skel.stage,
            rho_nominal=skel.rho_nominal,
            actual_lambda=lam,
            arrival_offsets_s=offsets,
            schedule_sha256=sched_sha,
            skeleton_sha256=skel.skeleton_sha256,
        )

    frozen_timeouts = (
        normalize_warmup_timeouts(warmup_timeouts) if warmup_timeouts is not None else None
    )
    provisional_freeze = ScenarioFreeze(
        capacities=cap_map,
        deadline_grids=grid_map,
        concrete_schedules=concrete,
        freeze_sha256="",
        capacity_evidence_sha256=cap_sha_map,
        deadline_source_sha256=dl_sha_map,
        source_sha256=eff_src,
        config_sha256=eff_cfg,
        runtime_sha256=eff_rt,
        raw_file_inventory=eff_inv,
        deadline_quantiles_ms=quantile_map if include_deadline_quantiles else None,
        warmup_timeouts=frozen_timeouts,
        timing_prior_sha256=timing_prior_sha256,
        feasibility_report_sha256=feasibility_report_sha256,
        capacity_provenance=capacity_provenance,
    )
    freeze_sha = canonical_sha256(scenario_freeze_payload(provisional_freeze))
    return ScenarioFreeze(
        capacities=cap_map,
        deadline_grids=grid_map,
        concrete_schedules=concrete,
        freeze_sha256=freeze_sha,
        capacity_evidence_sha256=cap_sha_map,
        deadline_source_sha256=dl_sha_map,
        source_sha256=eff_src,
        config_sha256=eff_cfg,
        runtime_sha256=eff_rt,
        raw_file_inventory=eff_inv,
        deadline_quantiles_ms=quantile_map if include_deadline_quantiles else None,
        warmup_timeouts=frozen_timeouts,
        timing_prior_sha256=timing_prior_sha256,
        feasibility_report_sha256=feasibility_report_sha256,
        capacity_provenance=capacity_provenance,
    )


def estimate_campaign_eta_from_probes(
    probe_rates_rps: Mapping[str, float] | None = None,
    *,
    cell_probe_rps: Mapping[str, float] | None = None,
    attempt_budgets: Mapping[str, int] | None = None,
    open_loop_last_offsets_s: Mapping[str, float] | None = None,
    total_requests_by_model: Mapping[str, int] | None = None,
    drain_s: float = 60.0,
    fixed_overhead_s: float = 1200.0,
    hourly_rate_usd: float = 1.79,
    max_seconds: float | None = None,
    max_usd: float | None = None,
) -> dict[str, Any]:
    """Compute wall-clock ETA and upper planning cost from 32-request cell probes and frozen offsets."""
    rates = cell_probe_rps if cell_probe_rps is not None else (probe_rates_rps or {})
    if attempt_budgets is not None:
        budgets: Mapping[str, int] = attempt_budgets
    elif total_requests_by_model is not None:
        budgets = total_requests_by_model
    else:
        budgets = {k: 1000 for k in rates}

    closed_s = 0.0
    for cell, n_attempts in budgets.items():
        rps = float(rates[cell])
        if not math.isfinite(rps) or rps <= 0:
            raise ValueError(f"invalid probe throughput for {cell}")
        closed_s += float(n_attempts) / rps

    open_s = 0.0
    for last_offset_s in (open_loop_last_offsets_s or {}).values():
        if not math.isfinite(last_offset_s) or last_offset_s < 0:
            raise ValueError("open_loop_last_offsets_s must be non-negative and finite")
        open_s += float(last_offset_s) + float(drain_s)

    variable_seconds = closed_s + open_s
    base_seconds = float(fixed_overhead_s) + variable_seconds
    upper_planning_seconds = float(fixed_overhead_s) + 1.5 * variable_seconds
    base_usd = (base_seconds / 3600.0) * float(hourly_rate_usd)
    upper_planning_usd = (upper_planning_seconds / 3600.0) * float(hourly_rate_usd)
    within_budget = (
        max_seconds is None or upper_planning_seconds <= float(max_seconds)
    ) and (
        max_usd is None or upper_planning_usd <= float(max_usd)
    )
    return {
        "fixed_seconds": float(fixed_overhead_s),
        "fixed_overhead_s": float(fixed_overhead_s),
        "variable_seconds": variable_seconds,
        "base_seconds": base_seconds,
        "upper_planning_seconds": upper_planning_seconds,
        "base_usd": base_usd,
        "upper_planning_usd": upper_planning_usd,
        "within_budget": within_budget,
    }


def capacity_report_to_dict(report: CapacityReport) -> dict[str, Any]:
    """Serialize a CapacityReport to a canonical JSON-compatible dictionary."""
    from paper1.nvidia_evidence import capacity_report_payload

    payload = capacity_report_payload(report)
    payload["evidence_sha256"] = report.evidence_sha256
    return payload


def capacity_report_from_dict(payload: Mapping[str, Any]) -> CapacityReport:
    """Deserialize and verify a CapacityReport from a dictionary."""
    from paper1.nvidia_evidence import verify_capacity_report

    probes_raw = payload.get("probes")
    if not isinstance(probes_raw, Sequence):
        raise ValueError("capacity report missing 'probes' sequence")  # noqa: TRY004
    def _f(value: Any) -> float:
        # null is a non-finite value recorded by capacity_report_payload (listed in nonfinite_fields)
        return float("nan") if value is None else float(value)

    probes: list[ProbeEvaluation] = []
    for p in probes_raw:
        obs_raw = p["observation"]
        wq = tuple(_f(q) for q in obs_raw["window_mean_q"])
        if len(wq) != 4:
            raise ValueError("window_mean_q must have 4 elements")
        obs = ProbeObservation(
            rate_rps=_f(obs_raw["rate_rps"]),
            attempted_requests=int(obs_raw["attempted_requests"]),
            completed_requests=int(obs_raw["completed_requests"]),
            model_or_server_errors=int(obs_raw["model_or_server_errors"]),
            safety_cap_reached=bool(obs_raw["safety_cap_reached"]),
            dispatch_lag_p99_s=_f(obs_raw["dispatch_lag_p99_s"]),
            window_mean_q=(wq[0], wq[1], wq[2], wq[3]),
            resource_samples_count=int(obs_raw["resource_samples_count"]),
        )
        probes.append(
            ProbeEvaluation(
                rate_rps=_f(p["rate_rps"]),
                passed=bool(p["passed"]),
                completion_ratio=_f(p["completion_ratio"]),
                queue_slope_per_s=_f(p["queue_slope_per_s"]),
                reasons=tuple(str(r) for r in p.get("reasons", ())),
                observation=obs,
            )
        )
    bracket_raw = payload.get("bracket_rps")
    bracket = (
        (float(bracket_raw[0]), float(bracket_raw[1]))
        if isinstance(bracket_raw, Sequence) and len(bracket_raw) == 2
        else None
    )
    raw_inv_obj = payload.get("raw_file_inventory")
    raw_inv = (
        {str(k): str(v) for k, v in raw_inv_obj.items()}
        if isinstance(raw_inv_obj, Mapping)
        else None
    )
    lam_hat = payload.get("lambda_cap_hat_rps")
    schema = str(payload.get("schema_version", CAPACITY_SCHEMA_V2))
    if schema == CAPACITY_SCHEMA_V3:
        return _capacity_report_v3_from_dict(payload, probes=tuple(probes), raw_inv=raw_inv)
    if schema != CAPACITY_SCHEMA_V2:
        raise ValueError(f"unknown capacity report schema_version {schema!r}")
    report = CapacityReport(
        model_id=str(payload["model_id"]),
        status=str(payload["status"]),
        initial_r0=float(payload["initial_r0_rps"]),
        lambda_cap_hat=float(lam_hat) if lam_hat is not None else None,
        bracket=bracket,
        probe_count=int(payload["probe_count"]),
        probes=tuple(probes),
        evidence_sha256=str(payload.get("evidence_sha256", "")),
        source_sha256=str(payload.get("source_sha256", "")),
        config_sha256=str(payload.get("config_sha256", "")),
        runtime_sha256=str(payload.get("runtime_sha256", "")),
        raw_file_inventory=raw_inv,
    )
    if report.status == "RESOLVED":
        verify_capacity_report(report)
    return report


def _capacity_report_v3_from_dict(
    payload: Mapping[str, Any],
    *,
    probes: tuple[ProbeEvaluation, ...],
    raw_inv: Mapping[str, str] | None,
) -> CapacityReport:
    """A closed-loop mu_hat(16) report (B2); the digest is verified for every status."""
    from paper1.nvidia_evidence import verify_capacity_report

    reps_raw = payload.get("replicates")
    if not isinstance(reps_raw, Sequence) or isinstance(reps_raw, (str, bytes)):
        raise ValueError("capacity report v3 missing 'replicates' sequence")  # noqa: TRY004
    lam_hat = payload.get("lambda_cap_hat_rps")
    diff = payload.get("replicate_relative_diff")
    q_n = payload.get("qualification_completions")
    next_n = payload.get("next_qualification_completions")
    if payload.get("bracket_rps") is not None:
        raise ValueError("capacity report v3 has no bracket (bracket_rps must be null)")
    report = CapacityReport(
        model_id=str(payload["model_id"]),
        status=str(payload["status"]),
        initial_r0=0.0,
        lambda_cap_hat=float(lam_hat) if lam_hat is not None else None,
        bracket=None,
        probe_count=int(payload["probe_count"]),
        probes=probes,
        evidence_sha256=str(payload.get("evidence_sha256", "")),
        source_sha256=str(payload.get("source_sha256", "")),
        config_sha256=str(payload.get("config_sha256", "")),
        runtime_sha256=str(payload.get("runtime_sha256", "")),
        raw_file_inventory=raw_inv,
        schema_version=CAPACITY_SCHEMA_V3,
        method=str(payload["method"]),
        replicates=tuple(dict(r) for r in reps_raw),
        replicate_relative_diff=float(diff) if diff is not None else None,
        qualification_completions=int(q_n) if q_n is not None else None,
        next_qualification_completions=int(next_n) if next_n is not None else None,
    )
    verify_capacity_report(report, require_resolved=False)
    return report


def scenario_freeze_to_dict(freeze: ScenarioFreeze) -> dict[str, Any]:
    """Serialize a ScenarioFreeze to a canonical JSON-compatible dictionary."""
    from paper1.nvidia_evidence import scenario_freeze_payload

    payload = scenario_freeze_payload(freeze)
    payload["freeze_sha256"] = freeze.freeze_sha256
    return payload


def scenario_freeze_from_dict(payload: Mapping[str, Any]) -> ScenarioFreeze:
    """Deserialize and verify a ScenarioFreeze from a dictionary."""
    from paper1.nvidia_evidence import normalize_warmup_timeouts, verify_scenario_freeze

    schedules_raw = payload.get("schedules")
    if not isinstance(schedules_raw, Mapping):
        raise ValueError("scenario freeze missing 'schedules' mapping")  # noqa: TRY004
    schedules: dict[str, ConcreteSchedule] = {}
    for run_id, s in schedules_raw.items():
        rho = s.get("rho_nominal")
        schedules[str(run_id)] = ConcreteSchedule(
            run_id=str(s["run_id"]),
            model_id=str(s["model_id"]),
            stage=str(s["stage"]),
            rho_nominal=float(rho) if rho is not None else None,
            actual_lambda=float(s["actual_lambda_rps"]),
            arrival_offsets_s=tuple(float(x) for x in s["arrival_offsets_s"]),
            schedule_sha256=str(s["schedule_sha256"]),
            skeleton_sha256=str(s.get("skeleton_sha256", "")),
        )
    raw_inv_obj = payload.get("raw_file_inventory")
    raw_inv = (
        {str(k): str(v) for k, v in raw_inv_obj.items()}
        if isinstance(raw_inv_obj, Mapping)
        else None
    )
    freeze = ScenarioFreeze(
        capacities={str(k): float(v) for k, v in payload["capacities_rps"].items()},
        deadline_grids={
            str(k): tuple(float(x) for x in v)
            for k, v in payload["deadline_grids_ms"].items()
        },
        concrete_schedules=schedules,
        freeze_sha256=str(payload["freeze_sha256"]),
        capacity_evidence_sha256={
            str(k): str(v) for k, v in payload.get("capacity_evidence_sha256", {}).items()
        },
        deadline_source_sha256={
            str(k): str(v) for k, v in payload.get("deadline_source_sha256", {}).items()
        },
        source_sha256=str(payload.get("source_sha256", "")),
        config_sha256=str(payload.get("config_sha256", "")),
        runtime_sha256=str(payload.get("runtime_sha256", "")),
        raw_file_inventory=raw_inv,
        deadline_quantiles_ms=(
            {
                str(model): {str(label): float(value) for label, value in labels.items()}
                for model, labels in payload["deadline_quantiles_ms"].items()
            }
            if isinstance(payload.get("deadline_quantiles_ms"), Mapping)
            else None
        ),
        warmup_timeouts=(
            normalize_warmup_timeouts(payload["warmup_timeouts"])
            if payload.get("warmup_timeouts") is not None
            else None
        ),
        timing_prior_sha256=(
            str(payload["timing_prior_sha256"]) if payload.get("timing_prior_sha256") is not None else None
        ),
        feasibility_report_sha256=(
            str(payload["feasibility_report_sha256"])
            if payload.get("feasibility_report_sha256") is not None
            else None
        ),
        capacity_provenance=(
            {
                str(model): {str(k): str(v) for k, v in entry.items()}
                for model, entry in payload["capacity_provenance"].items()
            }
            if isinstance(payload.get("capacity_provenance"), Mapping)
            else None
        ),
    )
    verify_scenario_freeze(freeze)
    return freeze


def deadline_calibration_to_dict(cal: DeadlineCalibrationRun) -> dict[str, Any]:
    """Serialize a DeadlineCalibrationRun to a JSON-compatible dictionary."""
    return {
        "model_id": cal.model_id,
        "stage": cal.stage,
        "seed": cal.seed,
        "attempted_requests": cal.attempted_requests,
        "completed_requests": cal.completed_requests,
        "engine_total_ms": [float(x) for x in cal.engine_total_ms],
        "source_sha256": cal.source_sha256,
    }


def deadline_calibration_from_dict(payload: Mapping[str, Any]) -> DeadlineCalibrationRun:
    """Deserialize a DeadlineCalibrationRun from a dictionary."""
    return DeadlineCalibrationRun(
        model_id=str(payload["model_id"]),
        stage=str(payload["stage"]),
        seed=int(payload["seed"]),
        attempted_requests=int(payload["attempted_requests"]),
        completed_requests=int(payload["completed_requests"]),
        engine_total_ms=tuple(float(x) for x in payload["engine_total_ms"]),
        source_sha256=str(payload["source_sha256"]),
    )


def skeleton_schedule_from_dict(payload: Mapping[str, Any]) -> SkeletonSchedule:
    """Deserialize a SkeletonSchedule from a dictionary."""
    rho = payload.get("rho_nominal")
    return SkeletonSchedule(
        run_id=str(payload["run_id"]),
        model_id=str(payload["model_id"]),
        stage=str(payload["stage"]),
        rho_nominal=float(rho) if rho is not None else None,
        unit_arrival_offsets_s=tuple(float(x) for x in payload["unit_arrival_offsets_s"]),
        skeleton_sha256=str(payload["skeleton_sha256"]),
    )


class RuntimeCapacityProbe:
    """Adapter bridging CapacityProbeRunner to runtime closed-loop R0 and Poisson probe callbacks."""

    def __init__(
        self,
        *,
        r0_probe: Callable[[], float] | None = None,
        poisson_probe: Callable[[float], ProbeObservation] | None = None,
        closed_loop_runner: Callable[[], Mapping[str, Any] | float] | None = None,
        poisson_window_runner: Callable[..., Mapping[str, Any] | ProbeObservation] | None = None,
        window_seconds: float = 120.0,
        subwindow_seconds: float = 30.0,
    ) -> None:
        if r0_probe is None and closed_loop_runner is None:
            raise ValueError("RuntimeCapacityProbe requires r0_probe or closed_loop_runner")
        if poisson_probe is None and poisson_window_runner is None:
            raise ValueError(
                "RuntimeCapacityProbe requires poisson_probe or poisson_window_runner"
            )
        self._r0_probe = r0_probe
        self._poisson_probe = poisson_probe
        self._closed_loop_runner = closed_loop_runner
        self._poisson_window_runner = poisson_window_runner
        self._window_seconds = float(window_seconds)
        self._subwindow_seconds = float(subwindow_seconds)

    def measure_closed_loop_r0(self) -> float:
        if self._r0_probe is not None:
            r0 = float(self._r0_probe())
        else:
            assert self._closed_loop_runner is not None
            raw = self._closed_loop_runner()
            if isinstance(raw, Mapping):
                comp = float(raw["completed_requests"])
                el = float(raw["elapsed_seconds"])
                if not math.isfinite(el) or el <= 0.0:
                    raise ValueError("closed_loop_runner elapsed_seconds must be > 0")
                r0 = comp / el
            else:
                r0 = float(raw)
        if not math.isfinite(r0) or r0 <= 0.0:
            raise ValueError(f"closed-loop R0 must be finite and > 0 (got {r0!r})")
        return r0

    def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
        lam = float(rate_rps)
        if self._poisson_probe is not None:
            return self._poisson_probe(lam)
        assert self._poisson_window_runner is not None
        raw = self._poisson_window_runner(
            lam, self._window_seconds, self._subwindow_seconds
        )
        if isinstance(raw, ProbeObservation):
            return raw
        if not isinstance(raw, Mapping):
            raise ValueError("poisson_window_runner must return a Mapping or ProbeObservation")  # noqa: TRY004
        if "window_mean_q" in raw and "dispatch_lag_p99_s" in raw:
            wq = tuple(float(q) for q in raw["window_mean_q"])
            if len(wq) != 4:
                raise ValueError("window_mean_q must have 4 subwindows")
            return ProbeObservation(
                rate_rps=lam,
                attempted_requests=int(raw["attempted_requests"]),
                completed_requests=int(raw["completed_requests"]),
                model_or_server_errors=int(raw.get("model_or_server_errors", 0)),
                safety_cap_reached=bool(raw.get("safety_cap_reached", False)),
                dispatch_lag_p99_s=float(raw["dispatch_lag_p99_s"]),
                window_mean_q=(wq[0], wq[1], wq[2], wq[3]),
                resource_samples_count=int(raw["resource_samples_count"]),
            )
        return _probe_observation_from_raw_evidence(
            rate_rps=lam,
            raw=raw,
            window_seconds=self._window_seconds,
            subwindow_seconds=self._subwindow_seconds,
        )


@dataclass(frozen=True, slots=True)
class PilotRunEvidence:
    """Raw pilot run observations and telemetry for capacity search or deadline calibration."""

    stage: str = "CAP-CAL"
    model_id: str = "main7b"
    requests: Sequence[Mapping[str, Any]] = ()
    telemetry_samples: Sequence[Mapping[str, Any]] = ()
    elapsed_seconds: float = 0.0
    rate_rps: float | None = None
    seed: int = 101
    safety_cap_reached: bool = False


def _probe_observation_from_raw_evidence(
    *,
    rate_rps: float,
    raw: Mapping[str, Any] | PilotRunEvidence,
    window_seconds: float = 120.0,
    subwindow_seconds: float = 30.0,
) -> ProbeObservation:
    reqs = (
        raw.requests
        if isinstance(raw, PilotRunEvidence)
        else tuple(raw.get("requests", raw.get("observations", ())))
    )
    tels = (
        raw.telemetry_samples
        if isinstance(raw, PilotRunEvidence)
        else tuple(raw.get("telemetry_samples", ()))
    )
    cap_hit = (
        raw.safety_cap_reached
        if isinstance(raw, PilotRunEvidence)
        else bool(raw.get("safety_cap_reached", False))
    )
    attempted = len(reqs)
    completed = 0
    errors = 0
    lags: list[float] = []
    for r in reqs:
        if bool(r.get("http_error", False)) or str(r.get("status", "ok")).lower() in {
            "error",
            "http_error",
            "connection_error",
            "failed",
        }:
            errors += 1
        elif bool(r.get("completed", True)):
            completed += 1
        if int(r.get("outstanding_requests", 0)) > 512:
            cap_hit = True
        sched_s = float(r.get("scheduled_offset_s", 0.0))
        send_s = float(r.get("send_start_s", r.get("arrival_s", sched_s)))
        lags.append(max(0.0, send_s - sched_s))

    if lags:
        sorted_lags = sorted(lags)
        p99_idx = min(len(sorted_lags) - 1, max(0, math.ceil(0.99 * len(sorted_lags)) - 1))
        lag_p99 = sorted_lags[p99_idx]
    else:
        lag_p99 = 0.0

    sub_qs: list[list[float]] = [[], [], [], []]
    for s in tels:
        t_s = float(s.get("elapsed_s", s.get("timestamp_s", 0.0)))
        if 0.0 <= t_s < window_seconds:
            w_idx = min(3, max(0, int(t_s // subwindow_seconds)))
            raw_q = s.get(
                "queue_depth",
                s.get("waiting", s.get("waiting_count", s.get("Q_adm"))),
            )
            q_val = float(raw_q) if raw_q is not None else float("nan")
            sub_qs[w_idx].append(q_val)
    wq = tuple(
        (sum(bucket) / len(bucket)) if bucket else float("nan") for bucket in sub_qs
    )
    return ProbeObservation(
        rate_rps=float(rate_rps),
        attempted_requests=attempted,
        completed_requests=completed,
        model_or_server_errors=errors,
        safety_cap_reached=cap_hit,
        dispatch_lag_p99_s=lag_p99,
        window_mean_q=(wq[0], wq[1], wq[2], wq[3]),
        resource_samples_count=len(tels),
    )


def run_pilot_calibration(
    *,
    config: CalibrationConfig,
    r0_runner: Callable[[], PilotRunEvidence | Mapping[str, Any] | float],
    poisson_runner: Callable[[float], PilotRunEvidence | Mapping[str, Any] | ProbeObservation],
    deadline_runner: Callable[[str, int, int], PilotRunEvidence | Mapping[str, Any]],
) -> tuple[CapacityReport, DeadlineCalibrationRun]:
    """Run bounded capacity calibration and DEADLINE-CAL from raw PilotRunEvidence."""

    def _r0_cb() -> float:
        res = r0_runner()
        if isinstance(res, PilotRunEvidence):
            if res.stage != "CAP-CAL":
                raise ValueError(f"r0_runner PilotRunEvidence stage must be 'CAP-CAL', got {res.stage!r}")
            if res.model_id != config.model_id:
                raise ValueError(
                    f"r0_runner PilotRunEvidence model_id {res.model_id!r} != {config.model_id!r}"
                )
            comp = sum(1 for r in res.requests if bool(r.get("completed", True)))
            if not math.isfinite(res.elapsed_seconds) or res.elapsed_seconds <= 0.0:
                raise ValueError("PilotRunEvidence elapsed_seconds must be > 0")
            return float(comp) / float(res.elapsed_seconds)
        if isinstance(res, Mapping):
            comp = float(res["completed_requests"])
            el = float(res["elapsed_seconds"])
            if not math.isfinite(el) or el <= 0.0:
                raise ValueError("elapsed_seconds must be > 0")
            return comp / el
        return float(res)

    def _poisson_cb(rate_rps: float) -> ProbeObservation:
        res = poisson_runner(rate_rps)
        if isinstance(res, ProbeObservation):
            return res
        if isinstance(res, PilotRunEvidence):
            if res.stage != "CAP-CAL":
                raise ValueError(
                    f"poisson_runner PilotRunEvidence stage must be 'CAP-CAL', got {res.stage!r}"
                )
            if res.model_id != config.model_id:
                raise ValueError(
                    f"poisson_runner PilotRunEvidence model_id {res.model_id!r} != {config.model_id!r}"
                )
        return _probe_observation_from_raw_evidence(
            rate_rps=rate_rps,
            raw=res,
            window_seconds=config.window_seconds,
            subwindow_seconds=config.subwindow_seconds,
        )

    probe = RuntimeCapacityProbe(
        r0_probe=_r0_cb,
        poisson_probe=_poisson_cb,
        window_seconds=config.window_seconds,
        subwindow_seconds=config.subwindow_seconds,
    )
    cap_report = capacity_search(probe, config)

    dl_run = run_deadline_calibration(
        model_id=config.model_id,
        runner=deadline_runner,
        source_sha256=config.source_sha256,
        seed=101,
        attempted_requests=1100,
    )
    return cap_report, dl_run


def run_deadline_calibration(
    *,
    model_id: str,
    runner: Callable[..., Any] | None = None,
    probe_runner: Callable[..., Any] | None = None,
    source_sha256: str = "",
    seed: int = 101,
    attempted_requests: int = 1100,
) -> DeadlineCalibrationRun:
    """Execute DEADLINE-CAL (seed=101, 1100 attempts, >=1000 completions) for a model."""
    import hashlib
    import inspect
    import json

    if int(seed) != 101:
        raise ValueError(f"DEADLINE-CAL requires seed=101, got {seed!r}")
    if int(attempted_requests) != 1100:
        raise ValueError(f"DEADLINE-CAL requires attempted_requests=1100, got {attempted_requests!r}")

    cb = runner or probe_runner
    if not callable(cb):
        raise ValueError("run_deadline_calibration requires runner or probe_runner")  # noqa: TRY004
    n_params = len(inspect.signature(cb).parameters)
    if n_params >= 3:
        raw = cb(model_id, seed, attempted_requests)
    else:
        raw = cb(model_id)

    if isinstance(raw, PilotRunEvidence):
        if raw.stage != "DEADLINE-CAL":
            raise ValueError(
                f"PilotRunEvidence stage must be 'DEADLINE-CAL', got {raw.stage!r}"
            )
        if raw.model_id != model_id:
            raise ValueError(
                f"PilotRunEvidence model_id {raw.model_id!r} does not match expected {model_id!r}"
            )
        if int(raw.seed) != int(seed) or int(raw.seed) != 101:
            raise ValueError(
                f"PilotRunEvidence seed {raw.seed!r} does not match expected seed {seed!r} (101)"
            )
        if raw.safety_cap_reached:
            raise ValueError(
                "DEADLINE-CAL hit the generator outstanding cap; the deadline grid would be built "
                "from a truncated, non-Poisson sample"
            )
        if len(raw.requests) != int(attempted_requests) or len(raw.requests) != 1100:
            raise ValueError(
                f"PilotRunEvidence len(requests)={len(raw.requests)} does not match attempted_requests={attempted_requests} (1100)"
            )
        samples_list: list[float] = []
        for idx, r in enumerate(raw.requests):
            if not isinstance(r, Mapping) or "completed" not in r or type(r["completed"]) is not bool:
                raise ValueError(
                    f"PilotRunEvidence requests[{idx}] must be a Mapping with explicit bool 'completed'"
                )
            if r["completed"] and not bool(r.get("http_error", False)):
                if r.get("status") == "missing_engine_telemetry":
                    raise ValueError(
                        f"PilotRunEvidence completed request[{idx}] is missing valid engine telemetry"
                    )
                has_phases = (
                    r.get("api_queue_ms") is not None
                    and r.get("api_ttft_after_schedule_ms") is not None
                    and r.get("api_decode_ms") is not None
                )
                phase_sum: float | None = None
                if has_phases:
                    q_ms = float(r["api_queue_ms"])
                    ttft_ms = float(r["api_ttft_after_schedule_ms"])
                    dec_ms = float(r["api_decode_ms"])
                    if (
                        not (math.isfinite(q_ms) and math.isfinite(ttft_ms) and math.isfinite(dec_ms))
                        or q_ms < 0.0
                        or ttft_ms < 0.0
                        or dec_ms < 0.0
                    ):
                        raise ValueError(
                            f"PilotRunEvidence request[{idx}] has invalid API phase durations: "
                            f"queue={q_ms!r}, ttft={ttft_ms!r}, decode={dec_ms!r}"
                        )
                    phase_sum = q_ms + ttft_ms + dec_ms
                if "engine_total_ms" in r and r["engine_total_ms"] is not None:
                    val = float(r["engine_total_ms"])
                    if phase_sum is not None and abs(val - phase_sum) > 1e-6:
                        raise ValueError(
                            f"PilotRunEvidence request[{idx}] engine_total_ms={val!r} disagrees with "
                            f"API phase sum={phase_sum!r}"
                        )
                elif phase_sum is not None:
                    val = phase_sum
                else:
                    raise ValueError(
                        f"PilotRunEvidence completed request[{idx}] missing engine_total_ms or API phase breakdown"
                    )
                if not math.isfinite(val) or val <= 0.0:
                    raise ValueError(
                        f"PilotRunEvidence request[{idx}] has non-positive or non-finite engine_total_ms={val!r}"
                    )
                samples_list.append(val)
        samples = tuple(samples_list)
        completed = len(samples)
        obs_stage = raw.stage
        obs_model_id = raw.model_id
        obs_seed = int(raw.seed)
        obs_attempted = len(raw.requests)
    elif isinstance(raw, Mapping):
        for req_key in (
            "stage",
            "model_id",
            "seed",
            "attempted_requests",
            "completed_requests",
            "engine_total_ms",
        ):
            if req_key not in raw:
                raise ValueError(
                    f"deadline calibration mapping missing required field {req_key!r}"
                )
        if str(raw["stage"]) != "DEADLINE-CAL":
            raise ValueError(
                f"deadline calibration stage must be 'DEADLINE-CAL', got {raw['stage']!r}"
            )
        if str(raw["model_id"]) != model_id:
            raise ValueError(
                f"deadline calibration model_id {raw['model_id']!r} != expected {model_id!r}"
            )
        if (
            type(raw["seed"]) is not int
            or int(raw["seed"]) != int(seed)
            or int(raw["seed"]) != 101
        ):
            raise ValueError(
                f"deadline calibration seed {raw['seed']!r} != expected {seed!r} (101)"
            )
        if (
            type(raw["attempted_requests"]) is not int
            or int(raw["attempted_requests"]) != int(attempted_requests)
            or int(raw["attempted_requests"]) != 1100
        ):
            raise ValueError(
                f"deadline calibration attempted_requests {raw['attempted_requests']!r} != expected {attempted_requests!r} (1100)"
            )
        raw_samples = raw["engine_total_ms"]
        if not isinstance(raw_samples, Sequence) or isinstance(raw_samples, (str, bytes)):
            raise ValueError("deadline calibration engine_total_ms must be a sequence")  # noqa: TRY004
        samples = tuple(float(x) for x in raw_samples)
        if any(not math.isfinite(v) or v <= 0.0 for v in samples):
            raise ValueError("deadline calibration engine_total_ms must contain finite positive values")
        if type(raw["completed_requests"]) is not int or int(raw["completed_requests"]) != len(samples):
            raise ValueError(
                f"deadline calibration completed_requests {raw['completed_requests']!r} != len(engine_total_ms)={len(samples)}"
            )
        if "requests" in raw:
            if (
                not isinstance(raw["requests"], Sequence)
                or isinstance(raw["requests"], (str, bytes))
                or len(raw["requests"]) != int(attempted_requests)
            ):
                raise ValueError(
                    f"deadline calibration len(requests) != attempted_requests={attempted_requests}"
                )
            req_completed_cnt = 0
            for idx, r in enumerate(raw["requests"]):
                if (
                    isinstance(r, Mapping)
                    and bool(r.get("completed", False))
                    and not bool(r.get("http_error", False))
                ):
                    if r.get("status") == "missing_engine_telemetry" or (
                        "engine_total_ms" in r and r["engine_total_ms"] is None
                    ):
                        raise ValueError(
                            f"deadline calibration requests[{idx}] is missing valid engine telemetry"
                        )
                    req_completed_cnt += 1
            if req_completed_cnt != int(raw["completed_requests"]):
                raise ValueError(
                    f"deadline calibration requests completed count {req_completed_cnt} != completed_requests={raw['completed_requests']}"
                )
        completed = int(raw["completed_requests"])
        obs_stage = str(raw["stage"])
        obs_model_id = str(raw["model_id"])
        obs_seed = int(raw["seed"])
        obs_attempted = int(raw["attempted_requests"])
    else:
        raise ValueError(  # noqa: TRY004
            "deadline calibration runner must return PilotRunEvidence or a Mapping with "
            "explicit stage, model_id, seed, attempted_requests, completed_requests, and engine_total_ms"
        )

    effective_sha = source_sha256
    if not effective_sha and isinstance(raw, Mapping) and isinstance(raw.get("source_sha256"), str):
        effective_sha = str(raw["source_sha256"]).strip()
    if not effective_sha:
        effective_sha = hashlib.sha256(
            json.dumps(
                {
                    "model_id": obs_model_id,
                    "seed": obs_seed,
                    "attempted_requests": obs_attempted,
                    "engine_total_ms": list(samples),
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()

    cal = DeadlineCalibrationRun(
        model_id=obs_model_id,
        stage=obs_stage,
        seed=obs_seed,
        attempted_requests=obs_attempted,
        completed_requests=completed,
        engine_total_ms=samples,
        source_sha256=effective_sha,
    )
    _compute_deadline_grid(cal)
    return cal


def load_open_loop_skeletons_from_workload(
    campaign_dir: Any,
    *,
    rt_cfg: Mapping[str, Any] | None = None,
    as_records: bool = True,
) -> list[Any] | None:
    """Helper delegating to paper1.nvidia_commands._load_open_loop_skeletons_from_workload."""
    from paper1.nvidia_commands import _load_open_loop_skeletons_from_workload

    return _load_open_loop_skeletons_from_workload(
        campaign_dir, rt_cfg=rt_cfg, as_records=as_records
    )


# ---------------------------------------------------------------------------
# CAP-CAL / DEADLINE-CAL workload identity and load generation.
#
# Construct-validity contract (methodology revision 2026-11-01): the capacity that
# normalises rho_nom = lambda / lambda_cap_hat and the deadline grid must be measured on
# the same workload that the open-loop cells execute, i.e. MIX1 prompts in NATURAL_EOS
# mode, drawn only from non-FINAL (TRAIN/SELECTION) inventories. R0 is a genuine
# closed-loop C16 throughput measurement after warm-up, and Poisson probes dispatch
# open-loop up to the campaign outstanding cap instead of a small blocking thread pool.
# ---------------------------------------------------------------------------

CAP_CAL_WORKLOAD_ID = "MIX1"
CAP_CAL_GENERATION_MODE = "NATURAL_EOS"
CAP_CAL_WORKLOAD_SCHEMA = "paper1-cap-cal-workload-v1"
# Real-prompt (p1a-v1) pools checked against the frozen MIX1 family weights (Task 12).
CAP_CAL_WORKLOAD_SCHEMA_WEIGHTED = "paper1-cap-cal-workload-v2"
_MIX1_WEIGHTS_FILE_LABEL = "workloads/slice/mix1-weights.json"
R0_CLOSED_LOOP_CONCURRENCY = 16
R0_WARMUP_SECONDS = 30.0
R0_WINDOW_SECONDS = 120.0
DEADLINE_CAL_RHO = 0.40
DEFAULT_CALIBRATION_REQUEST_TIMEOUT_S = 300.0
DEFAULT_CALIBRATION_OUTSTANDING_CAP = 512
_ELIGIBLE_CAP_CAL_SPLITS = ("TRAIN", "SELECTION")
_TOKENIZER_IDENTITY_FILES = ("tokenizer.json", "vocab.json", "merges.txt", "tokenizer_config.json")


class CapCalWorkloadError(ValueError):
    """Raised when no construct-valid CAP-CAL/DEADLINE-CAL prompt pool can be resolved."""


def _cfg_lookup(runtime_cfg: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in runtime_cfg and runtime_cfg[key] is not None:
            return runtime_cfg[key]
    limits = runtime_cfg.get("limits")
    if isinstance(limits, Mapping):
        for key in keys:
            if key in limits and limits[key] is not None:
                return limits[key]
    return None


def resolve_calibration_request_timeout_s(runtime_cfg: Mapping[str, Any]) -> float:
    """Return the per-request timeout for calibration traffic (campaign limit, default 300 s)."""
    raw = _cfg_lookup(runtime_cfg, "request_timeout_s")
    value = DEFAULT_CALIBRATION_REQUEST_TIMEOUT_S if raw is None else float(raw)
    if not math.isfinite(value) or value <= 0.0:
        raise ValueError(f"calibration request_timeout_s must be finite and > 0, got {raw!r}")
    return value


def resolve_calibration_outstanding_cap(runtime_cfg: Mapping[str, Any]) -> int:
    """Return the open-loop generator outstanding cap (campaign limit, default 512)."""
    raw = _cfg_lookup(runtime_cfg, "outstanding_cap", "max_outstanding_requests")
    value = DEFAULT_CALIBRATION_OUTSTANDING_CAP if raw is None else raw
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"calibration outstanding_cap must be a positive integer, got {raw!r}")
    return value


def _item_field(obj: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(obj, Mapping):
            if name in obj and obj[name] is not None:
                return obj[name]
        else:
            val = getattr(obj, name, None)
            if val is not None:
                return val
    return default


def _normalise_cap_cal_prompt(obj: Any, *, default_mode: str) -> dict[str, Any]:
    text = _item_field(obj, "prompt_text", "prompt")
    if not isinstance(text, str) or not text.strip():
        raise CapCalWorkloadError("CAP-CAL prompt item has empty prompt_text")
    mode = _item_field(obj, "generation_mode", default=default_mode)
    return {
        "prompt_id": str(_item_field(obj, "prompt_id", "id", default="")),
        "prompt_text": text,
        "input_tokens": int(_item_field(obj, "input_tokens", "expected_input_tokens")),
        "output_tokens_max": int(_item_field(obj, "output_tokens_max", "output_max_tokens")),
        "generation_mode": str(getattr(mode, "value", mode)),
        "split": str(_item_field(obj, "split", default="")).upper(),
        "l_bin": _optional_int(_item_field(obj, "l_bin")),
        "family": _optional_str(_item_field(obj, "family")),
        "prompt_source": _optional_str(_item_field(obj, "prompt_source")),
    }


def _optional_int(value: Any) -> int | None:
    return None if value is None else int(value)


def _optional_str(value: Any) -> str | None:
    return None if value is None else str(value)


def _cap_cal_mark_kind(pool: Sequence[Mapping[str, Any]], *, source_label: str) -> bool:
    """Return True when every prompt carries ``l_bin`` (real pool), False when none does.

    A real-prompt pool is marked by ``(l_bin, output_tokens_max)``; a synthetic v2 pool by the
    exact ``(input_tokens, output_tokens_max)``. A pool mixing both kinds is refused.
    """
    with_bin = {item.get("l_bin") is not None for item in pool}
    if len(with_bin) > 1:
        raise CapCalWorkloadError(
            f"{source_label} mixes L-bin marked prompts and exact-token marked prompts"
        )
    return bool(with_bin) and next(iter(with_bin))


def _cap_cal_mark(item: Mapping[str, Any], *, by_bin: bool) -> tuple[int, int]:
    first = item["l_bin"] if by_bin else item["input_tokens"]
    return (int(first), int(item["output_tokens_max"]))


def _validate_mix1_pool_composition(
    pool: Sequence[Mapping[str, Any]],
    *,
    source_label: str,
) -> dict[str, int]:
    """Verify that ``pool`` satisfies the campaign MIX1 4-mark composition and balance rule.

    A prompt pool is construct-valid as ``MIX1`` only if:
    0. Either every prompt carries ``l_bin`` (real-prompt pool, mark ``(l_bin,
       output_tokens_max)``) or none does (synthetic pool, mark ``(input_tokens,
       output_tokens_max)``); a pool mixing both kinds is refused.
    1. Every prompt mark is in ``V3_MIX1_MARKS``.
    2. All 4 canonical MIX1 marks of campaigns v1-v3 (``V3_MIX1_MARKS``) are present. This generic
       pool serves campaigns v1-v3 only, which keep their marks under the uniform-cap amendment A1
       (ruling P4, 2026-11-25); campaign v4 uses ``select_cap_cal_prompt_pool_label_free``.
    3. The empirical mark distribution matches the campaign's uniform 4-mark MIX1 law
       (target share ``0.25`` per mark):
       - For ``N < 32``, counts across the 4 marks differ by at most 1 (``max(c) - min(c) <= 1``).
       - For ``N >= 32``, each mark share ``p_m = c_m / N`` lies within the 4-sigma binomial band
         ``|p_m - 0.25| <= 4 * sqrt(0.25 * 0.75 / N)``.
    """
    from paper1.nvidia_contract import V3_MIX1_MARKS

    if not pool:
        raise CapCalWorkloadError(f"{source_label} has no prompts")
    by_bin = _cap_cal_mark_kind(pool, source_label=source_label)
    required_marks = tuple(V3_MIX1_MARKS)
    required_set = set(required_marks)
    counts: dict[tuple[int, int], int] = {m: 0 for m in required_marks}
    outside: set[tuple[int, int]] = set()
    for item in pool:
        mark = _cap_cal_mark(item, by_bin=by_bin)
        if mark not in required_set:
            outside.add(mark)
        else:
            counts[mark] = counts.get(mark, 0) + 1
    if outside:
        raise CapCalWorkloadError(
            f"{source_label} contains prompts outside the MIX1 marks: {sorted(outside)}"
        )
    missing = [f"{a}x{b}" for (a, b) in required_marks if counts[(a, b)] == 0]
    if missing:
        raise CapCalWorkloadError(
            f"{source_label} cannot be labelled {CAP_CAL_WORKLOAD_ID}: missing required MIX1 marks {missing}"
        )
    n = len(pool)
    c_vals = list(counts.values())
    if n < 32:
        if max(c_vals) - min(c_vals) > 1:
            raise CapCalWorkloadError(
                f"{source_label} violates MIX1 uniform 4-mark balance for N={n}: counts={counts}"
            )
    else:
        tol = 4.0 * math.sqrt(0.25 * 0.75 / float(n))
        for (a, b), c in counts.items():
            share = float(c) / float(n)
            if abs(share - 0.25) > tol + 1e-12:
                raise CapCalWorkloadError(
                    f"{source_label} violates MIX1 uniform 4-mark distribution on mark {a}x{b}: "
                    f"share={share:.4f} outside 0.25 +/- {tol:.4f} (N={n})"
                )
    return {f"{a}x{b}": int(counts[(a, b)]) for (a, b) in sorted(required_marks)}


def _validate_mix1_family_weights(
    pool: Sequence[Mapping[str, Any]],
    mix1_weights: Mapping[str, Any],
    *,
    source_label: str,
) -> dict[str, dict[str, int]]:
    """Check per-mark family proportions of a real-prompt pool against the MIX1 weights.

    ``mix1_weights`` is the ``p1a-mix1-weights-v1`` body (``marks: {"L|M": {family: w}}``).
    For each MIX1 mark with ``n`` prompts and each family ``f`` of weight ``w``:

    - a pool family absent from the mark's weights is refused; a weighted family absent from
      the mark is judged by the tolerance rule alone (``c_f = 0``);
    - for ``n < 32`` the count must satisfy ``|c_f - n * w| < 1`` (for equal weights this is
      exactly the ``max(c) - min(c) <= 1`` spread rule of the mark check);
    - for ``n >= 32`` the share must lie in ``|c_f / n - w| <= 4 * sqrt(w * (1 - w) / n)``.
    """
    from paper1.nvidia_contract import V3_MIX1_MARKS

    if not pool or not all(item.get("l_bin") is not None for item in pool):
        raise CapCalWorkloadError(
            f"{source_label}: MIX1 family weights require every prompt to carry l_bin"
        )
    if any(item.get("family") is None for item in pool):
        raise CapCalWorkloadError(
            f"{source_label}: MIX1 family weights require every prompt to carry family"
        )
    marks = mix1_weights.get("marks") if isinstance(mix1_weights, Mapping) else None
    if not isinstance(marks, Mapping):
        raise CapCalWorkloadError(f"{source_label}: MIX1 weights have no 'marks' mapping")
    result: dict[str, dict[str, int]] = {}
    for l_bin, out_max in sorted(V3_MIX1_MARKS):
        key = f"{l_bin}|{out_max}"
        weights = marks.get(key)
        if not isinstance(weights, Mapping):
            raise CapCalWorkloadError(f"{source_label}: MIX1 weights lack mark {key}")
        counts: dict[str, int] = {}
        for item in pool:
            if _cap_cal_mark(item, by_bin=True) == (l_bin, out_max):
                fam = str(item["family"])
                counts[fam] = counts.get(fam, 0) + 1
        unweighted = sorted(set(counts) - set(weights))
        if unweighted:
            raise CapCalWorkloadError(
                f"{source_label}: mark {key} has family {unweighted} absent from the MIX1 weights"
            )
        n = sum(counts.values())
        for fam in sorted(weights):
            w = float(weights[fam])
            c = counts.get(str(fam), 0)
            if n < 32:
                if abs(float(c) - float(n) * w) >= 1.0:
                    raise CapCalWorkloadError(
                        f"{source_label} violates MIX1 family weights on mark {key} for N={n}: "
                        f"family {fam} count={c}, expected {float(n) * w:.4f} (weight {w})"
                    )
            else:
                tol = 4.0 * math.sqrt(w * (1.0 - w) / float(n))
                share = float(c) / float(n)
                if abs(share - w) > tol + 1e-12:
                    raise CapCalWorkloadError(
                        f"{source_label} violates MIX1 family weights on mark {key}: family {fam} "
                        f"share={share:.4f} outside {w:.4f} +/- {tol:.4f} (N={n})"
                    )
        result[f"{l_bin}x{out_max}"] = dict(sorted(counts.items()))
    return result


class _MissingMix1WeightsError(CapCalWorkloadError):
    """An L-bin marked (real-prompt) pool was offered without the MIX1 family weights."""


def _cap_cal_family_check(
    pool: Sequence[Mapping[str, Any]],
    mix1_weights: Mapping[str, Any] | None,
    *,
    source_label: str,
) -> dict[str, dict[str, int]] | None:
    """Run the MIX1 family check once for a pool that already passed the mark check.

    An L-bin marked pool must come with the weights (never fail open to the exact-token v1
    fingerprint); an exact-token pool without weights returns None (v1 behaviour unchanged).
    """
    by_bin = _cap_cal_mark_kind(pool, source_label=source_label)
    if mix1_weights is None:
        if by_bin:
            raise _MissingMix1WeightsError(
                f"{source_label} is L-bin marked (real prompts) but no MIX1 family weights "
                f"({_MIX1_WEIGHTS_FILE_LABEL}) were supplied"
            )
        return None
    return _validate_mix1_family_weights(pool, mix1_weights, source_label=source_label)


def _cap_cal_pool_fingerprint(
    pool: Sequence[Mapping[str, Any]],
    *,
    target_model_id: str,
    source_model_id: str,
    source: str,
    source_ref: str,
    source_split: str,
    cross_model_tokenizer_equivalent: bool,
    mix1_weights: Mapping[str, Any] | None = None,
    family_counts: Mapping[str, Mapping[str, int]] | None = None,
) -> dict[str, Any]:
    source_label = f"CAP-CAL pool ({source}:{source_ref})"
    mark_counts = _validate_mix1_pool_composition(pool, source_label=source_label)
    # Fail closed: an L-bin pool never takes the v1 (exact-token) fingerprint shape.
    if (family_counts is None or mix1_weights is None) and _cap_cal_mark_kind(
        pool, source_label=source_label
    ):
        raise _MissingMix1WeightsError(
            f"{source_label} is L-bin marked (real prompts) but has no checked MIX1 family "
            f"weights ({_MIX1_WEIGHTS_FILE_LABEL})"
        )
    content: list[list[object]] = []
    for item in pool:
        row: list[object] = [
            str(item["prompt_id"]),
            int(item["input_tokens"]),
            int(item["output_tokens_max"]),
            hashlib.sha256(str(item["prompt_text"]).encode("utf-8")).hexdigest(),
        ]
        if family_counts is not None:
            row.extend([int(item["l_bin"]), str(item["family"]), item.get("prompt_source")])
        content.append(row)
    n = len(pool)
    mark_proportions = {k: round(float(v) / float(n), 6) for k, v in sorted(mark_counts.items())}
    if family_counts is not None:
        return {
            "schema_version": CAP_CAL_WORKLOAD_SCHEMA_WEIGHTED,
            "workload_id": CAP_CAL_WORKLOAD_ID,
            "distribution_rule": "UNIFORM_4_MARK_MIX1_FAMILY_WEIGHTED",
            "generation_mode": CAP_CAL_GENERATION_MODE,
            "target_model_id": target_model_id,
            "source_model_id": source_model_id,
            "cross_model_tokenizer_equivalent": bool(cross_model_tokenizer_equivalent),
            "source": source,
            "source_ref": source_ref,
            "source_split": source_split,
            "prompt_count": len(pool),
            "mark_counts": dict(sorted(mark_counts.items())),
            "mark_proportions": mark_proportions,
            "family_counts_by_mark": dict(sorted(family_counts.items())),
            "mix1_weights_sha256": _sha_json(mix1_weights),
            "prompt_pool_sha256": _sha_json(content),
        }
    return {
        "schema_version": CAP_CAL_WORKLOAD_SCHEMA,
        "workload_id": CAP_CAL_WORKLOAD_ID,
        "distribution_rule": "UNIFORM_4_MARK_MIX1",
        "generation_mode": CAP_CAL_GENERATION_MODE,
        "target_model_id": target_model_id,
        "source_model_id": source_model_id,
        "cross_model_tokenizer_equivalent": bool(cross_model_tokenizer_equivalent),
        "source": source,
        "source_ref": source_ref,
        "source_split": source_split,
        "prompt_count": len(pool),
        "mark_counts": dict(sorted(mark_counts.items())),
        "mark_proportions": mark_proportions,
        "prompt_pool_sha256": _sha_json(content),
    }


def select_cap_cal_prompt_pool(
    bundles: Mapping[str, Any],
    model_id: str,
    *,
    tokenizer_equivalent: Callable[[str, str], bool] | None = None,
    mix1_weights: Mapping[str, Any] | None = None,
) -> tuple[tuple[dict[str, Any], ...], dict[str, Any]]:
    """Resolve the MIX1 / NATURAL_EOS / non-FINAL prompt pool used by CAP-CAL and DEADLINE-CAL.

    Resolution order (fail closed, never falls back to an arbitrary bundle):

    1. An explicit ``cap_cal:<model_id>`` or ``cap_cal`` entry (prompt rows or a bundle).
    2. The lexicographically first TRAIN (then SELECTION) prepared bundle of ``model_id``
       whose generation mode is NATURAL_EOS and whose prompts satisfy the full 4-mark
       MIX1 composition and uniform balance rule and one non-FINAL split label.
    3. The same search over other models, only if ``tokenizer_equivalent(source, target)``
       confirms identical tokenizer inputs, so that token marks carry over exactly.

    Real-prompt pools (every prompt carries ``l_bin``) are marked by ``(l_bin,
    output_tokens_max)``. With ``mix1_weights`` (the frozen ``p1a-mix1-weights-v1`` body) the
    pool must be such a pool and its per-mark family proportions must match the weights
    (``_validate_mix1_family_weights``); prepared bundles failing that check are not eligible.
    An L-bin pool without ``mix1_weights`` is refused (explicit bundle) or not eligible
    (prepared bundle). Exact-token pools without weights keep the unchanged v1 fingerprint.
    """
    for key in (f"cap_cal:{model_id}", "cap_cal"):
        if key not in bundles:
            continue
        raw = bundles[key]
        if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
            items = list(raw)
        else:
            items = list(_item_field(raw, "prompts", default=()) or ())
        pool = tuple(
            _normalise_cap_cal_prompt(it, default_mode=CAP_CAL_GENERATION_MODE) for it in items
        )
        if not pool:
            raise CapCalWorkloadError(f"explicit CAP-CAL bundle {key!r} has no prompts")
        bundle_split = str(_item_field(raw, "split", default="")).upper()
        if bundle_split == "FINAL" or any(p["split"] == "FINAL" for p in pool):
            raise CapCalWorkloadError(f"explicit CAP-CAL bundle {key!r} contains FINAL prompts")
        if any(p["generation_mode"] != CAP_CAL_GENERATION_MODE for p in pool):
            raise CapCalWorkloadError(
                f"explicit CAP-CAL bundle {key!r} must use {CAP_CAL_GENERATION_MODE} only"
            )
        _validate_mix1_pool_composition(pool, source_label=f"explicit CAP-CAL bundle {key!r}")
        explicit_family_counts = _cap_cal_family_check(
            pool, mix1_weights, source_label=f"explicit CAP-CAL bundle {key!r}"
        )
        splits = sorted({p["split"] for p in pool})
        return pool, _cap_cal_pool_fingerprint(
            pool,
            target_model_id=model_id,
            source_model_id=str(_item_field(raw, "model_id", default=model_id)),
            source="EXPLICIT_CAP_CAL_BUNDLE",
            source_ref=key,
            source_split=",".join(s or "UNLABELLED" for s in splits),
            cross_model_tokenizer_equivalent=False,
            mix1_weights=mix1_weights,
            family_counts=explicit_family_counts,
        )

    candidates: list[
        tuple[str, int, str, str, tuple[dict[str, Any], ...], dict[str, dict[str, int]] | None]
    ] = []
    skipped_for_missing_weights: list[str] = []
    for key in sorted(bundles):
        bundle = bundles[key]
        if isinstance(bundle, Sequence) and not isinstance(bundle, (str, bytes)):
            continue  # bare prompt-row lists carry no workload identity
        prompts = _item_field(bundle, "prompts")
        if not isinstance(prompts, Sequence) or isinstance(prompts, (str, bytes)) or not prompts:
            continue
        gen_mode = _item_field(bundle, "generation_mode", default="")
        if str(getattr(gen_mode, "value", gen_mode)) != CAP_CAL_GENERATION_MODE:
            continue
        try:
            pool = tuple(_normalise_cap_cal_prompt(p, default_mode=str(gen_mode)) for p in prompts)
        except (CapCalWorkloadError, TypeError, ValueError):
            continue
        if any(p["generation_mode"] != CAP_CAL_GENERATION_MODE for p in pool):
            continue
        try:
            _validate_mix1_pool_composition(pool, source_label=f"bundle {key!r}")
            family_counts = _cap_cal_family_check(
                pool, mix1_weights, source_label=f"bundle {key!r}"
            )
        except _MissingMix1WeightsError:
            skipped_for_missing_weights.append(key)
            continue
        except CapCalWorkloadError:
            continue
        splits = {p["split"] for p in pool}
        if len(splits) != 1:
            continue
        split = next(iter(splits))
        if split not in _ELIGIBLE_CAP_CAL_SPLITS:
            continue
        run_id = str(_item_field(bundle, "run_id", default=key))
        src_model = str(_item_field(bundle, "model_id", default=""))
        candidates.append(
            (src_model, _ELIGIBLE_CAP_CAL_SPLITS.index(split), run_id, split, pool, family_counts)
        )

    same_model = [c for c in candidates if c[0] == model_id]
    cross_model = False
    chosen_from = same_model
    if not chosen_from and tokenizer_equivalent is not None:
        chosen_from = [c for c in candidates if c[0] and tokenizer_equivalent(c[0], model_id)]
        cross_model = bool(chosen_from)
    if not chosen_from:
        raise CapCalWorkloadError(
            f"no construct-valid CAP-CAL prompt pool for {model_id!r}: need a non-FINAL "
            f"{CAP_CAL_WORKLOAD_ID}/{CAP_CAL_GENERATION_MODE} prepared bundle for this model "
            "(or a tokenizer-equivalent model), or an explicit 'cap_cal' bundle"
            + (
                "; with MIX1 family weights the pool must carry l_bin/family within the weights"
                if mix1_weights is not None
                else ""
            )
            + (
                f"; L-bin marked bundles {sorted(skipped_for_missing_weights)} were skipped "
                f"because no MIX1 family weights ({_MIX1_WEIGHTS_FILE_LABEL}) were supplied"
                if skipped_for_missing_weights
                else ""
            )
        )
    src_model, _rank, run_id, split, pool, chosen_family_counts = min(
        chosen_from, key=lambda c: (c[0] != model_id, c[1], c[2])
    )
    return pool, _cap_cal_pool_fingerprint(
        pool,
        target_model_id=model_id,
        source_model_id=src_model,
        source="WORKLOAD_BUNDLE",
        source_ref=run_id,
        source_split=split,
        cross_model_tokenizer_equivalent=cross_model,
        mix1_weights=mix1_weights,
        family_counts=chosen_family_counts,
    )


# ---------------------------------------------------------------------------
# CAP-CAL / DEADLINE-CAL workload of a campaign v4 (schema 1.3.0), label-free MIX1.
# Signed decisions C1-C7 of 2026-11-15 (docs/plans/2026-11-15-paper1-v4-s7-cap-cal-reading.md,
# section 6). The v2/v3 selection above is not used and not changed by these functions.
# ---------------------------------------------------------------------------

CAP_CAL_WORKLOAD_SCHEMA_LABEL_FREE = "paper1-cap-cal-workload-v3"
CAP_CAL_LABEL_FREE_RULE = "UNIFORM_4_MARK_MIX1_LABEL_FREE"
# C2: the pool is the MEASUREMENT row sequence of a named run, not the first run by name.
CAP_CAL_SOURCE_CELL = {
    "main7b": ("OPEN-DEV", "RHO075"),
    "external3b": ("OPEN-DEV-3B", "RHO075"),
}
CAP_CAL_SOURCE_SEEDS = (11, 29)  # seed 29 only if seed 11 fails the mark-share check (C3)
CAP_CAL_SOURCE_SPLIT = "TRAIN"
# C3: each mark's share within +/- 3 percentage points of the MIX1 weight 0.25.
CAP_CAL_MARK_SHARE_TOLERANCE = 0.03
DEADLINE_CAL_SEGMENT_ROWS = 1100


# Pilot v4 only (signed 2026-11-16, S8 Q11): the pilot's OPEN-DEV rho 0.75 run has 220 rows,
# fewer than the DEADLINE-CAL segment, so the pilot names its long run (7B) and its 1 100-row
# 3B run. The pilot has seeds 11 and 47 only: there is no fallback seed. CAP-CAL replays the
# pre-generated rows of the source, never its measurements. The pilot's lambda_cap is a pilot
# number and is never used for DEV or FINAL.
CAP_CAL_PILOT_CAMPAIGN_ID = "nvidia-campaign-v4-pilot"
CAP_CAL_PILOT_SOURCE_CELL = {
    "main7b": ("OPEN-DEV-LONG", "RHO075"),
    "external3b": ("OPEN-DEV-3B", "RHO075"),
}
CAP_CAL_PILOT_SOURCE_SEEDS = (11,)


def cap_cal_source_cells(campaign_id: str) -> Mapping[str, tuple[str, str]]:
    """Named CAP-CAL source cell per model for ``campaign_id``."""
    return CAP_CAL_PILOT_SOURCE_CELL if campaign_id == CAP_CAL_PILOT_CAMPAIGN_ID else CAP_CAL_SOURCE_CELL


def cap_cal_source_seeds(campaign_id: str) -> tuple[int, ...]:
    """Seeds tried in order for the named source (the pilot has no fallback seed)."""
    return CAP_CAL_PILOT_SOURCE_SEEDS if campaign_id == CAP_CAL_PILOT_CAMPAIGN_ID else CAP_CAL_SOURCE_SEEDS


def cap_cal_source_run_id(campaign_id: str, model_id: str, seed: int) -> str:
    """Run id of the named CAP-CAL source of ``model_id`` in a campaign v4."""
    cells = cap_cal_source_cells(campaign_id)
    if model_id not in cells:
        raise CapCalWorkloadError(f"no named CAP-CAL source for model {model_id!r}")
    stage, cell = cells[model_id]
    return f"{campaign_id}-{model_id}-{stage}-{cell}-{CAP_CAL_GENERATION_MODE}-seed{int(seed)}"


def replayed_mark_counts(pool: Sequence[Mapping[str, Any]], requests: int) -> dict[str, int]:
    """Mark counts of the first ``requests`` calibration requests (request i is pool row
    ``i mod len(pool)``), keyed ``"<L bin>x<output cap>"`` over the four MIX1 marks."""
    from paper1.nvidia_contract import MIX1_REQUIRED_MARKS

    counts = {f"{a}x{b}": 0 for (a, b) in sorted(MIX1_REQUIRED_MARKS)}
    if not pool or requests <= 0:
        return counts
    for index in range(int(requests)):
        item = pool[index % len(pool)]
        counts[f"{int(item['l_bin'])}x{int(item['output_tokens_max'])}"] += 1
    return counts


def _label_free_share_failures(counts: Mapping[str, int], *, segment: str) -> list[str]:
    total = sum(counts.values())
    failures = []
    for mark, count in sorted(counts.items()):
        share = float(count) / float(total) if total else 0.0
        if abs(share - 0.25) > CAP_CAL_MARK_SHARE_TOLERANCE + 1e-12:
            failures.append(
                f"{segment}: mark {mark} share {share:.4f} outside 0.25 +/- "
                f"{CAP_CAL_MARK_SHARE_TOLERANCE:.2f} ({count} of {total})"
            )
    return failures


def _label_free_pool_rows(
    prompts: Sequence[Any],
    *,
    source_label: str,
    bank_split: Mapping[str, str] | None,
) -> tuple[dict[str, Any], ...]:
    """Normalise and check one pool: NATURAL_EOS, TRAIN (also in the bank), L bin, no family,
    MIX1 marks only. Every refusal is a :class:`CapCalWorkloadError`."""
    from paper1.nvidia_contract import MIX1_REQUIRED_MARKS

    pool = tuple(
        _normalise_cap_cal_prompt(item, default_mode=CAP_CAL_GENERATION_MODE) for item in prompts
    )
    if not pool:
        raise CapCalWorkloadError(f"{source_label} has no prompts")
    if any(p["generation_mode"] != CAP_CAL_GENERATION_MODE for p in pool):
        raise CapCalWorkloadError(f"{source_label} must use {CAP_CAL_GENERATION_MODE} only")
    unlabelled = sum(1 for p in pool if not p["split"])
    if unlabelled:
        raise CapCalWorkloadError(
            f"{source_label}: {unlabelled} prompt rows carry no split label; a campaign v4 "
            "calibration pool must be labelled TRAIN"
        )
    other = sorted({p["split"] for p in pool} - {CAP_CAL_SOURCE_SPLIT})
    if other:
        raise CapCalWorkloadError(
            f"{source_label} contains prompts of split {other}; calibration uses "
            f"{CAP_CAL_SOURCE_SPLIT} prompts only"
        )
    if bank_split is not None:
        mismatched = sum(1 for p in pool if bank_split.get(p["prompt_id"]) != CAP_CAL_SOURCE_SPLIT)
        if mismatched:
            raise CapCalWorkloadError(
                f"{source_label}: {mismatched} prompt rows are not {CAP_CAL_SOURCE_SPLIT} "
                "prompts of the prompt bank"
            )
    if any(p["l_bin"] is None for p in pool):
        raise CapCalWorkloadError(f"{source_label}: a label-free pool must carry l_bin on every row")
    with_family = sum(1 for p in pool if p["family"] is not None)
    if with_family:
        raise CapCalWorkloadError(
            f"{source_label}: {with_family} rows carry a family; a label-free pool has none"
        )
    marks = set(MIX1_REQUIRED_MARKS)
    outside = sorted({(p["l_bin"], p["output_tokens_max"]) for p in pool} - marks)
    if outside:
        raise CapCalWorkloadError(f"{source_label} contains prompts outside the MIX1 marks: {outside}")
    return pool


def label_free_mark_share_check(
    pool: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], list[str]]:
    """C3: mark counts of the DEADLINE-CAL segment (first 1 100 requests) and of the whole
    pool, with the list of shares outside the tolerance (empty when the pool passes)."""
    segment = replayed_mark_counts(pool, DEADLINE_CAL_SEGMENT_ROWS)
    whole = replayed_mark_counts(pool, len(pool))
    failures = _label_free_share_failures(
        segment, segment=f"DEADLINE-CAL segment (first {DEADLINE_CAL_SEGMENT_ROWS} requests)"
    ) + _label_free_share_failures(whole, segment="whole pool")
    return {
        "tolerance": CAP_CAL_MARK_SHARE_TOLERANCE,
        "deadline_cal_segment_requests": DEADLINE_CAL_SEGMENT_ROWS,
        "deadline_cal_segment_mark_counts": segment,
        "pool_mark_counts": whole,
    }, failures


def select_cap_cal_prompt_pool_label_free(
    bundles: Mapping[str, Any],
    model_id: str,
    *,
    campaign_id: str,
    bank_split: Mapping[str, str] | None = None,
) -> tuple[tuple[dict[str, Any], ...], dict[str, Any]]:
    """CAP-CAL / DEADLINE-CAL pool of a campaign v4 (label-free MIX1); fails closed.

    1. An explicit ``cap_cal:<model_id>`` / ``cap_cal`` entry is refused (researcher's decision
       of 2026-11-15 on the S7 report: the named run is the only source).
    2. The pool is the MEASUREMENT rows, in order, of the named source run (C2):
       OPEN-DEV rho 0.75 seed 11 of this model in this campaign. If that run fails the
       mark-share check (C3), the same cell with seed 29 is used; if it fails too the pool is
       refused and both results are reported. No other run is ever considered.

    Checks: NATURAL_EOS; TRAIN on every row and in the prompt bank (``bank_split``); ``l_bin``
    on every row and no ``family``; MIX1 marks only; each mark's share within +/- 3 points of
    0.25 in the first 1 100 requests and in the whole pool. There is no cross-model source.
    """
    attempts: list[dict[str, Any]] = []

    def fingerprint(pool, *, source, source_ref, source_model_id, check):
        content = [
            [
                str(item["prompt_id"]),
                int(item["input_tokens"]),
                int(item["output_tokens_max"]),
                hashlib.sha256(str(item["prompt_text"]).encode("utf-8")).hexdigest(),
                int(item["l_bin"]),
                item.get("prompt_source"),
            ]
            for item in pool
        ]
        counts = check["pool_mark_counts"]
        return {
            "schema_version": CAP_CAL_WORKLOAD_SCHEMA_LABEL_FREE,
            "workload_id": CAP_CAL_WORKLOAD_ID,
            "distribution_rule": CAP_CAL_LABEL_FREE_RULE,
            "generation_mode": CAP_CAL_GENERATION_MODE,
            "target_model_id": model_id,
            "source_model_id": source_model_id,
            "cross_model_tokenizer_equivalent": False,
            "source": source,
            "source_ref": source_ref,
            "source_split": CAP_CAL_SOURCE_SPLIT,
            "source_rule": {
                "cell": list(cap_cal_source_cells(campaign_id).get(model_id, ())),
                "seeds_in_order": list(cap_cal_source_seeds(campaign_id)),
            },
            "prompt_count": len(pool),
            "mark_counts": dict(counts),
            "mark_proportions": {k: round(v / len(pool), 6) for k, v in counts.items()},
            "mark_share_check": check,
            "rejected_sources": list(attempts),
            "prompt_pool_sha256": _sha_json(content),
        }

    for key in (f"cap_cal:{model_id}", "cap_cal"):
        if key in bundles:
            raise CapCalWorkloadError(
                f"explicit CAP-CAL bundle {key!r} is not accepted for a campaign v4: the named "
                "source run is the only source of the calibration pool"
            )

    for seed in cap_cal_source_seeds(campaign_id):
        run_id = cap_cal_source_run_id(campaign_id, model_id, seed)
        bundle = bundles.get(run_id)
        if bundle is None:
            raise CapCalWorkloadError(
                f"named CAP-CAL source run {run_id!r} is not among the prepared bundles"
            )
        if str(_item_field(bundle, "model_id", default=model_id)) != model_id:
            raise CapCalWorkloadError(f"named CAP-CAL source run {run_id!r} is of another model")
        gen_mode = _item_field(bundle, "generation_mode", default="")
        if str(getattr(gen_mode, "value", gen_mode)) != CAP_CAL_GENERATION_MODE:
            raise CapCalWorkloadError(
                f"named CAP-CAL source run {run_id!r} is not {CAP_CAL_GENERATION_MODE}"
            )
        prompts = _item_field(bundle, "prompts")
        if not isinstance(prompts, Sequence) or isinstance(prompts, (str, bytes)):
            raise CapCalWorkloadError(f"named CAP-CAL source run {run_id!r} has no prompt rows")
        pool = _label_free_pool_rows(
            prompts, source_label=f"CAP-CAL source run {run_id!r}", bank_split=bank_split
        )
        check, failures = label_free_mark_share_check(pool)
        if not failures:
            return pool, fingerprint(
                pool,
                source="NAMED_WORKLOAD_RUN",
                source_ref=run_id,
                source_model_id=model_id,
                check=check,
            )
        attempts.append({"source_ref": run_id, "mark_share_check": check, "failures": failures})
    raise CapCalWorkloadError(
        f"no CAP-CAL prompt pool for {model_id!r}: every named source fails "
        "the MIX1 mark-share check: "
        + " | ".join(f"{a['source_ref']}: {'; '.join(a['failures'])}" for a in attempts)
    )


def tokenizer_identity_from_receipt(
    receipt: Mapping[str, Any], model_id: str
) -> tuple[tuple[str, ...], str] | None:
    """Return the tokenizer-input file digests plus chat-template digest for a model, if complete."""
    snapshots = receipt.get("snapshot_inputs")
    if not isinstance(snapshots, Mapping):
        return None
    snap = snapshots.get(model_id)
    if not isinstance(snap, Mapping):
        return None
    digests: dict[str, str] = {}
    for f in snap.get("files", ()) or ():
        if isinstance(f, Mapping) and f.get("role") == "TOKENIZER_INPUT":
            digests[str(f.get("path"))] = str(f.get("sha256", ""))
    if any(not _SHA256_RE.match(digests.get(name, "")) for name in _TOKENIZER_IDENTITY_FILES):
        return None
    provenance = snap.get("adapter_provenance")
    chat = str(provenance.get("chat_template_sha256", "")) if isinstance(provenance, Mapping) else ""
    if not _SHA256_RE.match(chat):
        return None
    return tuple(digests[name] for name in _TOKENIZER_IDENTITY_FILES), chat


def tokenizers_equivalent_by_receipt(
    receipt: Mapping[str, Any], source_model_id: str, target_model_id: str
) -> bool:
    """True only when both models have complete and identical tokenizer identities."""
    src = tokenizer_identity_from_receipt(receipt, source_model_id)
    dst = tokenizer_identity_from_receipt(receipt, target_model_id)
    return src is not None and dst is not None and src == dst


@dataclass(frozen=True, slots=True)
class DispatchOutcome:
    """Result of an open-loop dispatch; ``results[i] is None`` means request i was never sent."""

    results: tuple[Any, ...]
    actual_send_offsets_s: tuple[float | None, ...]
    raw_wall_offsets_s: tuple[float | None, ...]
    safety_cap_reached: bool
    peak_in_flight: int
    submit_wall_offsets_s: tuple[float | None, ...] = ()


def dispatch_scheduled_requests(
    run_one: Callable[[Any], Any],
    items: Sequence[tuple[Any, float]],
    *,
    time_scale: float,
    outstanding_cap: int,
) -> DispatchOutcome:
    """Dispatch ``items`` open-loop at their scheduled offsets with an explicit in-flight cap.

    The dispatcher never blocks on request completion: every request runs on its own worker,
    and the pool is sized to ``outstanding_cap``. If the in-flight count reaches the cap at a
    scheduled send time, dispatch stops (generator safety cap) and the remaining requests are
    reported as never sent, so the offered load is never silently converted to closed-loop.

    Send timestamps (``raw_wall_offsets_s`` and ``actual_send_offsets_s``) are recorded on the
    worker thread immediately before ``run_one`` executes on the same ``perf_counter`` clock
    anchored at ``t0``, so any thread-startup or worker-scheduling delay is captured in
    dispatch-lag checks. Submission timestamps before ``pool.submit`` are retained separately
    in ``submit_wall_offsets_s`` for diagnostics.
    """
    import concurrent.futures
    import threading
    import time

    if isinstance(outstanding_cap, bool) or not isinstance(outstanding_cap, int) or outstanding_cap <= 0:
        raise ValueError("outstanding_cap must be a positive integer")
    n = len(items)
    actual: list[float | None] = [None] * n
    raw: list[float | None] = [None] * n
    submit_raw: list[float | None] = [None] * n
    results: list[Any] = [None] * n
    lock = threading.Lock()
    state = {"in_flight": 0, "peak": 0}
    cap_hit = False
    t0 = time.perf_counter()

    def _task(idx: int, spec: Any, sched_s: float, target_s: float, submit_s: float) -> Any:
        try:
            send_wall_s = time.perf_counter() - t0
            raw[idx] = send_wall_s
            baseline_s = target_s if time_scale > 0.0 else submit_s
            actual[idx] = float(sched_s) + max(0.0, send_wall_s - baseline_s)
            return run_one(spec)
        finally:
            with lock:
                state["in_flight"] -= 1

    futures: dict[int, Any] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=outstanding_cap) as pool:
        t0 = time.perf_counter()
        for idx, (spec, sched_s) in enumerate(items):
            target_s = float(sched_s) * time_scale if time_scale > 0.0 else 0.0
            if time_scale > 0.0:
                rem = (t0 + target_s) - time.perf_counter()
                if rem > 0.0:
                    time.sleep(rem)
            with lock:
                if state["in_flight"] >= outstanding_cap:
                    cap_hit = True
                    break
                state["in_flight"] += 1
                state["peak"] = max(state["peak"], state["in_flight"])
            submit_wall_s = time.perf_counter() - t0
            submit_raw[idx] = submit_wall_s
            futures[idx] = pool.submit(_task, idx, spec, float(sched_s), target_s, submit_wall_s)
        for idx, fut in futures.items():
            results[idx] = fut.result()
    return DispatchOutcome(
        results=tuple(results),
        actual_send_offsets_s=tuple(actual),
        raw_wall_offsets_s=tuple(raw),
        safety_cap_reached=cap_hit,
        peak_in_flight=int(state["peak"]),
        submit_wall_offsets_s=tuple(submit_raw),
    )


@dataclass(frozen=True, slots=True)
class ClosedLoopThroughput:
    """Closed-loop throughput evidence for the CAP-CAL initial rate R0."""

    concurrency: int
    warmup_seconds: float
    window_seconds: float
    issued_requests: int
    completed_requests: int
    completed_in_window: int
    measured_seconds: float
    throughput_rps: float
    peak_in_flight: int
    truncated_by_max_requests: bool = False


def measure_closed_loop_throughput(
    run_one: Callable[[int], bool],
    *,
    concurrency: int,
    warmup_seconds: float,
    window_seconds: float,
    max_requests: int | None = None,
) -> ClosedLoopThroughput:
    """Run a closed-loop population of ``concurrency`` clients and measure completions/s.

    Each client issues its next request as soon as the previous one returns. Completions in
    ``(warmup, warmup + window]`` define the throughput. ``max_requests`` is an optional hard
    ceiling (smoke tests); if it truncates the run before the window opens, throughput is the
    completion rate over the whole run. ``run_one`` returns True for a completed request and
    may raise to abort the measurement.
    """
    import threading
    import time

    if isinstance(concurrency, bool) or not isinstance(concurrency, int) or concurrency <= 0:
        raise ValueError("closed-loop concurrency must be a positive integer")
    if not (math.isfinite(warmup_seconds) and warmup_seconds >= 0.0):
        raise ValueError("warmup_seconds must be finite and >= 0")
    if not (math.isfinite(window_seconds) and window_seconds > 0.0):
        raise ValueError("window_seconds must be finite and > 0")
    if max_requests is not None and (isinstance(max_requests, bool) or int(max_requests) <= 0):
        raise ValueError("max_requests must be a positive integer when provided")

    lock = threading.Lock()
    state = {"next": 0, "in_flight": 0, "peak": 0, "cap_stop": 0}
    done_offsets: list[float] = []
    errors: list[BaseException] = []
    t0 = time.perf_counter()
    stop_at = t0 + warmup_seconds + window_seconds

    def _client() -> None:
        while True:
            with lock:
                if errors or time.perf_counter() >= stop_at:
                    return
                if max_requests is not None and state["next"] >= int(max_requests):
                    state["cap_stop"] = 1  # stopped by the ceiling before the window closed
                    return
                idx = state["next"]
                state["next"] += 1
                state["in_flight"] += 1
                state["peak"] = max(state["peak"], state["in_flight"])
            try:
                ok = bool(run_one(idx))
            except BaseException as exc:  # noqa: BLE001 - re-raised in the caller thread
                with lock:
                    state["in_flight"] -= 1
                    errors.append(exc)
                return
            done_s = time.perf_counter() - t0
            with lock:
                state["in_flight"] -= 1
                if ok:
                    done_offsets.append(done_s)

    clients = [threading.Thread(target=_client, daemon=True) for _ in range(concurrency)]
    for th in clients:
        th.start()
    for th in clients:
        th.join()
    if errors:
        raise errors[0]
    if not done_offsets:
        raise ValueError("closed-loop R0 measurement observed no completed requests")

    last_done = max(done_offsets)
    if last_done <= warmup_seconds:
        measured = last_done
        in_window = len(done_offsets)
    else:
        end = min(warmup_seconds + window_seconds, last_done)
        measured = end - warmup_seconds
        in_window = sum(1 for t in done_offsets if warmup_seconds < t <= end)
    if not math.isfinite(measured) or measured <= 0.0 or in_window <= 0:
        raise ValueError("closed-loop R0 measurement window has no completions")
    return ClosedLoopThroughput(
        concurrency=concurrency,
        warmup_seconds=float(warmup_seconds),
        window_seconds=float(window_seconds),
        issued_requests=int(state["next"]),
        completed_requests=len(done_offsets),
        completed_in_window=in_window,
        measured_seconds=float(measured),
        throughput_rps=float(in_window) / float(measured),
        peak_in_flight=int(state["peak"]),
        truncated_by_max_requests=bool(state["cap_stop"]),
    )


# ---------------------------------------------------------------------------------------------
# Campaign v4: one freeze over capacity reports from two DEV campaigns.
#
# Config-digest note ``docs/decisions/2026-12-05-paper1-dev3b-config-digest-note.md``, option A'
# with the conditions of 2026-12-07 (signed 2026-12-07, Category B). In campaign v4 the 7B capacity
# report is made by ``nvidia-campaign-v4-dev`` and the 3B report by ``nvidia-campaign-v4-dev-3b``;
# the DEV-3B and FINAL scenario freezes hold verbatim copies of both. The rules here:
# * config: each report's ``config_sha256`` equals the signed contract digest of its calibrating
#   campaign, read from ``phase_campaigns_v4`` of the release descriptor (exactly two digests);
# * runtime: ``runtime_sha256`` is not compared across campaigns. The STABLE preflight payload
#   fields (§6.2) must be equal across the DEV, DEV-3B and FINAL preflights; per-capture fields are
#   ignored; a payload field in neither list refuses; a missing ``host_cpu`` refuses;
# * same host: a ``gpu_uuid`` or ``host_cpu`` difference is accepted only with two R4.12 records
#   (7B and 3B), each recomputed by ``host_identity_evidence`` and allowing FINAL to start;
# * the raw-file inventory of each capacity report is namespaced by its source campaign.
# Pure functions only; the commands read the files (``paper1.nvidia_commands``). Kept in this
# release-tracked module so that the release file list does not change.
# ---------------------------------------------------------------------------------------------

V4_DEV = "nvidia-campaign-v4-dev"
V4_DEV_3B = "nvidia-campaign-v4-dev-3b"
# Which campaign calibrates which model (DR-4 campaign split; note §1).
V4_CALIBRATING_CAMPAIGNS: Mapping[str, str] = {"main7b": V4_DEV, "external3b": V4_DEV_3B}

# Where the verified copy of a calibrating campaign's qualification/preflight-report.json lives in
# a later campaign directory (follows the existing source-preflight-report.json convention).
SOURCE_PREFLIGHT_COPY_TEMPLATE = "source-preflight-report-{campaign_id}.json"
# R4.12 host evidence, one file per model, in the campaign's qualification directory.
HOST_IDENTITY_RECORD_TEMPLATE = "host-identity-{model_id}.json"

# Note §6.2: the 28 keys of ``preflight_report_payload``, in two closed lists.
PREFLIGHT_STABLE_FIELDS: frozenset[str] = frozenset({
    "schema_version", "captured_on_gpu_host", "gpu_health_checked", "release_id", "image_digest",
    "gpu_count", "gpu_name", "gpu_uuid", "gpu_total_memory_mib", "mig_mode", "driver_version",
    "cuda_runtime_version", "torch_version", "vllm_version", "harness_python_version",
    "vllm_cli_help_sha256", "effective_serving_config_sha256", "observed_model_revisions",
    "vcpu_count", "ram_total_gb", "host_cpu",
})
PREFLIGHT_PER_CAPTURE_FIELDS: frozenset[str] = frozenset({
    "workspace_free_disk_gb", "listening_ports", "listening_sockets", "foreign_gpu_pids",
    "gpu_temperature_c", "nvidia_smi_sha256", "sanitized_log_sha256",
})
# Note §6.3-§6.4: the fields that identify the host.
HOST_IDENTITY_FIELDS: frozenset[str] = frozenset({"gpu_uuid", "host_cpu"})

_HEX = frozenset("0123456789abcdef")


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and set(value) <= _HEX


def v4_calibration_config_digests(release: Mapping[str, Any], *, source_sha256: str) -> dict[str, str]:
    """The two signed contract digests, per model, from ``phase_campaigns_v4`` (note §6, condition 2).

    The descriptor is bound to the release the reports name: its ``file_digests`` must hash to
    ``source_sha256`` (``build_code_sha256``), and each entry's ``contract_sha256`` must equal the
    ``file_digests`` digest of its contract. Raises ``ValueError``.
    """
    from paper1.nvidia_release import compute_build_code_sha256

    if not isinstance(release, Mapping):
        raise ValueError("release descriptor must be a JSON object")  # noqa: TRY004
    file_digests = release.get("file_digests")
    if not isinstance(file_digests, Mapping) or not file_digests:
        raise ValueError("release descriptor has no file_digests")
    if compute_build_code_sha256({str(k): str(v) for k, v in file_digests.items()}) != source_sha256:
        raise ValueError(
            "release descriptor build_code_sha256 does not equal the capacity reports' source_sha256"
        )
    phase = release.get("phase_campaigns_v4")
    if not isinstance(phase, Mapping):
        raise ValueError("release descriptor has no phase_campaigns_v4 block")  # noqa: TRY004
    digests: dict[str, str] = {}
    for model_id, campaign_id in V4_CALIBRATING_CAMPAIGNS.items():
        entry = phase.get(campaign_id)
        contract_path = f"configs/{campaign_id}.toml"
        if (
            not isinstance(entry, Mapping)
            or entry.get("campaign_id") != campaign_id
            or entry.get("contract_path") != contract_path
            or not _is_sha256(entry.get("contract_sha256"))
        ):
            raise ValueError(f"phase_campaigns_v4[{campaign_id!r}] is missing or malformed")
        if file_digests.get(contract_path) != entry["contract_sha256"]:
            raise ValueError(f"phase_campaigns_v4[{campaign_id!r}].contract_sha256 disagrees with file_digests")
        digests[model_id] = str(entry["contract_sha256"])
    if digests["main7b"] == digests["external3b"]:
        raise ValueError("the two calibrating contracts must have two different digests")
    return digests


@dataclass(frozen=True)
class StableFieldComparison:
    """Result of the §6.2 comparison: the stable fields that differ, all of them host fields."""

    differing: tuple[str, ...]

    @property
    def host_change(self) -> bool:
        return bool(self.differing)


def compare_preflight_stable_fields(payloads: Mapping[str, Mapping[str, Any]]) -> StableFieldComparison:
    """Compare the STABLE fields of preflight payloads (labelled by campaign), note §6.1-§6.2.

    Per-capture fields are ignored. A payload key in neither list, or a missing ``host_cpu``,
    refuses. A differing stable field other than ``gpu_uuid``/``host_cpu`` refuses; a difference in
    those two only is returned as a host change (accepted only with R4.12 records). Raises ``ValueError``.
    """
    if len(payloads) < 2:
        raise ValueError("the stable-field check needs at least two preflights")
    known = PREFLIGHT_STABLE_FIELDS | PREFLIGHT_PER_CAPTURE_FIELDS
    for label, payload in payloads.items():
        unknown = sorted(set(payload) - known)
        if unknown:
            raise ValueError(
                f"preflight of {label} has payload field(s) in neither list of the config-digest note: {unknown}"
            )
        if not payload.get("host_cpu"):
            raise ValueError(f"preflight of {label} has no host_cpu (config-digest note §6.2)")
    labels = sorted(payloads)
    first = payloads[labels[0]]
    differing = sorted(
        name for name in PREFLIGHT_STABLE_FIELDS
        if any(payloads[label].get(name) != first.get(name) for label in labels[1:])
    )
    refused = [name for name in differing if name not in HOST_IDENTITY_FIELDS]
    if refused:
        raise ValueError(
            f"stable preflight field(s) differ across {', '.join(labels)}: {refused} (config-digest note §6.2)"
        )
    return StableFieldComparison(differing=tuple(differing))


def verify_host_identity_records(
    records: Mapping[str, Mapping[str, Any]], *, frozen_lambda_caps: Mapping[str, float]
) -> dict[str, dict[str, Any]]:
    """Two R4.12 host records (7B and 3B), each recomputed by ``host_identity_evidence`` (§6.4).

    Each record must be for its model, carry the frozen DEV lambda_cap of that model, equal the
    record recomputed from its two lambda values, and allow FINAL to start. Raises ``ValueError``.
    """
    checked: dict[str, dict[str, Any]] = {}
    for model_id in V4_CALIBRATING_CAMPAIGNS:
        record = records.get(model_id)
        if not isinstance(record, Mapping):
            raise ValueError(f"host change without the R4.12 host record of {model_id}")  # noqa: TRY004
        frozen = record.get("frozen_lambda_cap_rps")
        if record.get("model_id") != model_id:
            raise ValueError(f"R4.12 host record of {model_id} names model {record.get('model_id')!r}")
        if (
            not isinstance(frozen, (int, float))
            or isinstance(frozen, bool)
            or float(frozen) != float(frozen_lambda_caps[model_id])
        ):
            raise ValueError(f"R4.12 host record of {model_id} does not carry the frozen DEV lambda_cap")
        recomputed = host_identity_evidence(model_id, frozen, record.get("new_host_lambda_cap_rps"))  # type: ignore[arg-type]
        if dict(record) != recomputed:
            raise ValueError(f"R4.12 host record of {model_id} does not recompute with host_identity_evidence")
        if recomputed["final_may_start"] is not True:
            raise ValueError(f"R4.12 host record of {model_id}: final_may_start is false")
        checked[model_id] = recomputed
    return checked


def namespaced_capacity_inventory(model_id: str, inventory: Mapping[str, str] | None) -> dict[str, str]:
    """A capacity report's raw-file inventory, keyed under its source campaign (note §6.1, condition 5)."""
    source = V4_CALIBRATING_CAMPAIGNS[model_id]
    return {f"{source}/{key}": str(value) for key, value in (inventory or {}).items()}
