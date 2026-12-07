from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from analysis.main.service_model import QueuePolicy


class NoStationaryMean(ValueError):
    """Raised when M/G/1 stationary waiting time does not exist (rho >= 1 or invalid moments)."""


class UnsupportedStateContractError(RuntimeError):
    """Raised when Q1-state simulation is invoked before state support contract is verified."""


class UnsupportedStateError(RuntimeError):
    """Raised when simulated admission state (C_adm, Q_adm) exceeds verified support."""


@dataclass(frozen=True, slots=True)
class StateSimulationContract:
    state_support_verified: bool
    max_supported_c_adm: int = 16
    max_supported_q_adm: int | None = None
    contract_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class PlannedAttempt:
    attempt_index: int
    request_id: str
    phase: str  # "WARMUP" | "MEASUREMENT"
    planned_offset_s: float
    input_tokens: int
    output_max_tokens: int
    task_class: str
    generation_mode: str
    oracle_output_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class QueueScenario:
    run_id: str
    model_id: str
    stage: str
    arrival_mode: str
    generation_mode: str
    rho_target: float | None
    planned_rate_rps: float | None
    schedule_sha256: str
    arrival_source: str  # "FROZEN_CONCRETE_SCHEDULE" | "DIAGNOSTIC_REPLAY"
    initial_condition: str
    warmup_attempts: tuple[PlannedAttempt, ...]
    measurement_attempts: tuple[PlannedAttempt, ...]
    # Gap 8B (option 8B-1, decision record 2026-11-11): whether the run's drain evidence
    # verifies the drained empty state at the measurement origin.
    # "DRAIN_VERIFIED" | "DRAIN_EVIDENCE_MISSING" | "DRAIN_FAILED" | "NOT_APPLICABLE_DIAGNOSTIC"
    initial_condition_evidence: str
    drain_evidence_sha256: str | None = None


UNSUPPORTED_INITIAL_CONDITION = "UNSUPPORTED_INITIAL_CONDITION"
PREDICTION_RULE_PER_REPLICATION = "MEAN_OVER_REPLICATIONS_OF_PER_RUN_METRIC_HF7"
_INITIAL_CONDITION_EVIDENCE_VALUES = frozenset(
    {"DRAIN_VERIFIED", "DRAIN_EVIDENCE_MISSING", "DRAIN_FAILED", "NOT_APPLICABLE_DIAGNOSTIC"}
)


def initial_condition_support(scenario: QueueScenario) -> tuple[bool, str | None]:
    """Return (supported, reason): a FROZEN_CONCRETE_SCHEDULE scenario is an empty-start reference only with verified drain evidence.

    Gap 8B, option 8B-1 (docs/decisions/2026-11-11-paper1-gap8b-measurement-origin-amendment.md §4.2):
    the measurement origin is the drained empty state confirmed by the run's drain evidence
    (``drained=True``, ``active_after_drain=0``, ``waiting_after_drain=0``). Without it the
    stratum gets no Q0/Q1 number. Diagnostic replay is not a predictive reference and is not gated.
    """
    ev = str(scenario.initial_condition_evidence)
    if ev not in _INITIAL_CONDITION_EVIDENCE_VALUES:
        raise ValueError(f"invalid initial_condition_evidence: {ev!r}")
    if scenario.arrival_source != "FROZEN_CONCRETE_SCHEDULE":
        return True, None
    if ev == "DRAIN_VERIFIED":
        return True, None
    reason = (
        f"{UNSUPPORTED_INITIAL_CONDITION}: run_id={scenario.run_id!r} has no verified drained "
        f"empty start ({ev}); Q0/Q1 empty-start predictions are not comparable to this run"
    )
    return False, reason


@dataclass(frozen=True, slots=True)
class Q0Result:
    status: str  # "STATIONARY_MEAN" | "NO_STATIONARY_MEAN" | "NOT_APPLICABLE_ARRIVALS" | "NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL" | "UNSUPPORTED_S0"
    rho0: float | None
    mean_wait_s: float | None
    mean_total_s: float | None
    lambda_rps: float
    es_s: float | None
    es2_s2: float | None
    reason: str | None = None

    @property
    def rho(self) -> float | None:
        return self.rho0

    @property
    def mean_service_s(self) -> float | None:
        return self.es_s

    @property
    def second_moment_s2(self) -> float | None:
        return self.es2_s2

    @property
    def mean_queue_len(self) -> float | None:
        if self.mean_wait_s is None:
            return None
        return float(self.lambda_rps * self.mean_wait_s)

    @property
    def mean_system_len(self) -> float | None:
        if self.mean_total_s is None:
            return None
        return float(self.lambda_rps * self.mean_total_s)

    def to_payload(self) -> dict[str, object]:
        return {
            "status": self.status,
            "rho0": self.rho0,
            "mean_wait_s": self.mean_wait_s,
            "mean_total_s": self.mean_total_s,
            "lambda_rps": self.lambda_rps,
            "es_s": self.es_s,
            "es2_s2": self.es2_s2,
            "mean_queue_len": self.mean_queue_len,
            "mean_system_len": self.mean_system_len,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class QueuePrediction:
    queue_model: str  # "Q1-serial" | "Q1-state"
    status: str  # "SIMULATED" | "UNSUPPORTED_S0" | "UNSUPPORTED_STATE_CONTRACT" | "OUT_OF_SUPPORT_STATE" | "NOT_APPLICABLE"
    regime_label: str
    arrival_source: str
    replications: int
    seed: int
    mean_wait_s: float | None
    p95_wait_s: float | None
    p99_wait_s: float | None
    mean_total_s: float | None
    p95_total_s: float | None
    p99_total_s: float | None
    mean_service_s: float | None
    p50_wait_s: float | None = None
    p50_total_s: float | None = None
    miss_prob_by_deadline: Mapping[str, float] = field(default_factory=dict)
    reason: str | None = None
    mc_se_wait_s: float | None = None
    mc_se_total_s: float | None = None
    mc_quantile_spread: Mapping[str, tuple[float, float]] = field(default_factory=dict)
    # v4 S4 (DR-2 R6.2-R6.5): every simulated prediction is the mean over replications of the
    # per-run metric (Hyndman-Fan type 7 quantiles). Quantiles of the replications pooled
    # together are kept as diagnostics only.
    prediction_rule: str | None = None
    mc_se_by_metric: Mapping[str, float] = field(default_factory=dict)
    unresolved_share: float | None = None
    diagnostics: Mapping[str, object] = field(default_factory=dict)

    def to_payload(self) -> dict[str, object]:
        return {
            "prediction_rule": self.prediction_rule,
            "mc_se_by_metric": {str(k): float(v) for k, v in self.mc_se_by_metric.items()},
            "unresolved_share": self.unresolved_share,
            "diagnostics": dict(self.diagnostics),
            "queue_model": self.queue_model,
            "status": self.status,
            "regime_label": self.regime_label,
            "arrival_source": self.arrival_source,
            "replications": int(self.replications),
            "seed": int(self.seed),
            "mean_wait_s": self.mean_wait_s,
            "p50_wait_s": self.p50_wait_s,
            "p95_wait_s": self.p95_wait_s,
            "p99_wait_s": self.p99_wait_s,
            "mean_total_s": self.mean_total_s,
            "p50_total_s": self.p50_total_s,
            "p95_total_s": self.p95_total_s,
            "p99_total_s": self.p99_total_s,
            "mean_service_s": self.mean_service_s,
            "miss_prob_by_deadline": dict(self.miss_prob_by_deadline),
            "reason": self.reason,
            "mc_se_wait_s": self.mc_se_wait_s,
            "mc_se_total_s": self.mc_se_total_s,
            "mc_quantile_spread": {
                str(k): [float(v[0]), float(v[1])]
                for k, v in self.mc_quantile_spread.items()
            },
        }


@dataclass(frozen=True, slots=True)
class Simulation:
    arrivals: list[float]
    waits: list[float]
    services: list[float]
    departures: list[float]
    responses: list[float]
    admission_states: list[tuple[int, int]]
    regime_label: str = "finite-window empty-start"


def _empirical_quantile(values: Sequence[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(float(v) for v in values)
    idx = min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))
    return float(ordered[idx])


def _sample_se(values: Sequence[float]) -> float:
    n = len(values)
    if n <= 1:
        return 0.0
    mean_v = math.fsum(values) / n
    var_v = math.fsum((v - mean_v) ** 2 for v in values) / (n - 1)
    return float(math.sqrt(var_v / n))


def derive_replication_seed(
    base_seed: int,
    run_id: str,
    model_id: str,
    queue_model: str,
    replication: int,
) -> int:
    """Derive deterministic per-replication seed via SHA256(base_seed|run_id|model_id|queue_model|replication)[:16]."""
    token = f"{int(base_seed)}|{run_id}|{model_id}|{queue_model}|{int(replication)}"
    digest_hex = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return int(digest_hex[:16], 16)


def mg1_mean(lambda_: float, ES: float, ES2: float) -> float:
    """Compute Pollaczek-Khinchine M/G/1 mean waiting time or raise NoStationaryMean."""
    if (
        isinstance(lambda_, bool)
        or isinstance(ES, bool)
        or isinstance(ES2, bool)
        or not math.isfinite(lambda_)
        or not math.isfinite(ES)
        or not math.isfinite(ES2)
        or lambda_ < 0.0
        or ES <= 0.0
        or ES2 < (ES * ES) - 1e-12
    ):
        raise NoStationaryMean("invalid arrival rate or service moments for M/G/1")
    rho = lambda_ * ES
    if rho >= 1.0:
        raise NoStationaryMean(f"M/G/1 unstable: rho={rho:.6f} >= 1.0")
    return (lambda_ * ES2) / (2.0 * (1.0 - rho))


def q0_mg1(
    lambda_: float,
    ES: float | None,
    ES2: float | None,
    *,
    arrival_mode: str = "POISSON_RHO",
    s0_supported: bool = True,
    s0_reason: str | None = None,
) -> Q0Result:
    """Evaluate structured Q0 M/G/1 Pollaczek-Khinchine baseline without fallback on instability."""
    if isinstance(lambda_, bool) or not isinstance(lambda_, (int, float)) or not math.isfinite(float(lambda_)) or float(lambda_) < 0.0:
        raise NoStationaryMean(f"invalid arrival rate lambda_={lambda_!r}")
    lam_val = float(lambda_)

    if not s0_supported:
        return Q0Result(
            status="UNSUPPORTED_S0",
            rho0=None,
            mean_wait_s=None,
            mean_total_s=None,
            lambda_rps=lam_val,
            es_s=None,
            es2_s2=None,
            reason=str(s0_reason or "UNSUPPORTED_S0"),
        )

    arr_mode = str(arrival_mode)
    es_opt = float(ES) if ES is not None and math.isfinite(float(ES)) else None
    es2_opt = float(ES2) if ES2 is not None and math.isfinite(float(ES2)) else None

    if arr_mode in ("SEQUENTIAL", "CONCURRENCY_CAP", "CLOSED_LOOP"):
        return Q0Result(
            status="NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL",
            rho0=None,
            mean_wait_s=None,
            mean_total_s=None,
            lambda_rps=lam_val,
            es_s=es_opt,
            es2_s2=es2_opt,
            reason=f"Q0 M/G/1 stationary formula is not applicable to arrival_mode={arr_mode}",
        )

    if arr_mode != "POISSON_RHO":
        return Q0Result(
            status="NOT_APPLICABLE_ARRIVALS",
            rho0=None,
            mean_wait_s=None,
            mean_total_s=None,
            lambda_rps=lam_val,
            es_s=es_opt,
            es2_s2=es2_opt,
            reason=f"Q0 M/G/1 stationary formula is not applicable to arrival_mode={arr_mode}",
        )

    if (
        ES is None
        or ES2 is None
        or isinstance(ES, bool)
        or isinstance(ES2, bool)
        or not math.isfinite(float(ES))
        or not math.isfinite(float(ES2))
        or float(ES) <= 0.0
        or float(ES2) < (float(ES) * float(ES)) - 1e-12
    ):
        raise NoStationaryMean("invalid service moments for Q0 M/G/1")

    es_f = float(ES)
    es2_f = max(es_f * es_f, float(ES2))
    rho0 = lam_val * es_f
    if rho0 >= 1.0:
        return Q0Result(
            status="NO_STATIONARY_MEAN",
            rho0=float(rho0),
            mean_wait_s=None,
            mean_total_s=None,
            lambda_rps=lam_val,
            es_s=es_f,
            es2_s2=es2_f,
            reason=f"M/G/1 stationary mean does not exist because rho0={rho0:.6f} >= 1.0",
        )

    mean_wait = mg1_mean(lam_val, es_f, es2_f)
    mean_total = mean_wait + es_f
    return Q0Result(
        status="STATIONARY_MEAN",
        rho0=float(rho0),
        mean_wait_s=float(mean_wait),
        mean_total_s=float(mean_total),
        lambda_rps=lam_val,
        es_s=es_f,
        es2_s2=es2_f,
        reason=None,
    )


def simulate_serial(
    arrivals: Sequence[float],
    service_law: Callable[[int, random.Random], float],
    seed: int,
    *,
    regime_label: str = "finite-window empty-start",
    request_ids: Sequence[str] | None = None,
) -> Simulation:
    """Simulate FCFS serial single-server queue from empty initial state."""
    rng = random.Random(seed)
    arr_list = [float(a) for a in arrivals]
    n = len(arr_list)
    if request_ids is not None and len(request_ids) != n:
        raise ValueError("request_ids length must match arrivals length")
    for i in range(1, n):
        if arr_list[i] < arr_list[i - 1]:
            raise ValueError("arrivals must be sorted non-decreasing")

    order = list(range(n))
    if request_ids is not None:
        order.sort(key=lambda idx: (arr_list[idx], str(request_ids[idx]), idx))

    waits = [0.0] * n
    services = [0.0] * n
    departures = [0.0] * n
    responses = [0.0] * n
    admission_states: list[tuple[int, int]] = [(1, 0)] * n
    free_at = 0.0

    for req_idx in order:
        arr_t = arr_list[req_idx]
        start_t = max(arr_t, free_at)
        wait_t = start_t - arr_t
        svc_t = float(service_law(req_idx, rng))
        if svc_t <= 0.0 or not math.isfinite(svc_t):
            raise ValueError(f"non-positive or non-finite service draw at idx={req_idx}: {svc_t}")
        dep_t = start_t + svc_t
        free_at = dep_t
        waits[req_idx] = wait_t
        services[req_idx] = svc_t
        departures[req_idx] = dep_t
        responses[req_idx] = wait_t + svc_t
        admission_states[req_idx] = (1, 0)

    return Simulation(
        arrivals=arr_list,
        waits=waits,
        services=services,
        departures=departures,
        responses=responses,
        admission_states=admission_states,
        regime_label=regime_label,
    )


def simulate_state(
    arrivals: Sequence[float],
    kernel: Callable[[int, int, int, random.Random], float],
    K: int,
    seed: int,
    contract: StateSimulationContract,
    *,
    regime_label: str = "finite-window empty-start",
    request_ids: Sequence[str] | None = None,
) -> Simulation:
    """Simulate K-slot state-dependent queue with departures -> arrivals -> joint admissions."""
    if not contract.state_support_verified:
        raise UnsupportedStateContractError("Q1-state requires state_support_verified=True")
    if K <= 0:
        raise ValueError("K must be positive")
    arr_list = [float(a) for a in arrivals]
    n = len(arr_list)
    if request_ids is not None and len(request_ids) != n:
        raise ValueError("request_ids length must match arrivals length")
    for i in range(1, n):
        if arr_list[i] < arr_list[i - 1]:
            raise ValueError("arrivals must be sorted non-decreasing")

    order = list(range(n))
    if request_ids is not None:
        order.sort(key=lambda idx: (arr_list[idx], str(request_ids[idx]), idx))

    waits = [0.0] * n
    services = [0.0] * n
    departures = [0.0] * n
    responses = [0.0] * n
    admission_states: list[tuple[int, int]] = [(0, 0)] * n

    rng = random.Random(seed)
    next_pos = 0
    waiting_queue: list[int] = []
    active_departures: list[float] = []

    while next_pos < n or waiting_queue or active_departures:
        next_arr_t = arr_list[order[next_pos]] if next_pos < n else math.inf
        next_dep_t = min(active_departures) if active_departures else math.inf
        t = min(next_arr_t, next_dep_t)
        if not math.isfinite(t):
            break

        # 1. Departures at timestamp t
        active_departures = [dep for dep in active_departures if dep > t + 1e-12]

        # 2. Arrivals at timestamp t (ordered by (planned_offset_s, request_id))
        while next_pos < n and abs(arr_list[order[next_pos]] - t) <= 1e-12:
            waiting_queue.append(order[next_pos])
            next_pos += 1

        # 3. Joint admissions at timestamp t
        free_slots = K - len(active_departures)
        if free_slots > 0 and waiting_queue:
            admitted_batch = waiting_queue[:free_slots]
            waiting_queue = waiting_queue[free_slots:]
            c_adm = len(active_departures) + len(admitted_batch)
            q_adm = len(waiting_queue)
            if c_adm > contract.max_supported_c_adm:
                raise UnsupportedStateError(
                    f"post-decision c_adm={c_adm} exceeds max_supported_c_adm={contract.max_supported_c_adm}"
                )
            if contract.max_supported_q_adm is not None and q_adm > contract.max_supported_q_adm:
                raise UnsupportedStateError(
                    f"post-decision q_adm={q_adm} exceeds max_supported_q_adm={contract.max_supported_q_adm}"
                )
            for req_idx in admitted_batch:
                svc_t = float(kernel(req_idx, c_adm, q_adm, rng))
                if svc_t <= 0.0 or not math.isfinite(svc_t):
                    raise ValueError(f"invalid service draw at idx={req_idx}: {svc_t}")
                wait_t = max(0.0, t - arr_list[req_idx])
                dep_t = t + svc_t
                waits[req_idx] = wait_t
                services[req_idx] = svc_t
                departures[req_idx] = dep_t
                responses[req_idx] = wait_t + svc_t
                admission_states[req_idx] = (c_adm, q_adm)
                active_departures.append(dep_t)

    return Simulation(
        arrivals=arr_list,
        waits=waits,
        services=services,
        departures=departures,
        responses=responses,
        admission_states=admission_states,
        regime_label=regime_label,
    )


def _prepare_scenario_attempts(
    scenario: QueueScenario,
    policy: QueuePolicy,
) -> tuple[list[PlannedAttempt], list[PlannedAttempt]]:
    warm = sorted(
        scenario.warmup_attempts,
        key=lambda a: (float(a.planned_offset_s), str(a.request_id), int(a.attempt_index)),
    )
    meas = sorted(
        scenario.measurement_attempts,
        key=lambda a: (float(a.planned_offset_s), str(a.request_id), int(a.attempt_index)),
    )
    if scenario.initial_condition == "FROZEN_WARMUP_PREFIX_MIN" and warm:
        if policy.warmup_min_completions > 0:
            warm = warm[: min(len(warm), int(policy.warmup_min_completions))]
        return warm, meas
    return [], meas


def simulate_scenario_serial(
    scenario: QueueScenario,
    s0_sampler: Callable[[PlannedAttempt, random.Random], float],
    *,
    policy: QueuePolicy,
    deadlines_s: Sequence[float] = (),
    queue_model_name: str = "Q1-serial",
    timeout_s: float | None = None,
) -> QueuePrediction:
    """Run Q1-serial FCFS single-server simulation over a QueueScenario drawing service once per request.

    ``queue_model_name`` labels the prediction and enters the replication seed derivation; a
    variant of the same abstraction with another kernel (D-R3 "Q1-serial-oracle") passes its own
    name so its random streams differ. The default keeps Q1-serial unchanged.
    """
    if scenario.arrival_mode in ("SEQUENTIAL", "CONCURRENCY_CAP", "CLOSED_LOOP"):
        return QueuePrediction(
            queue_model=queue_model_name,
            status="NOT_APPLICABLE",
            regime_label=scenario.initial_condition,
            arrival_source=scenario.arrival_source,
            replications=0,
            seed=policy.base_seed,
            mean_wait_s=None,
            p95_wait_s=None,
            p99_wait_s=None,
            mean_total_s=None,
            p95_total_s=None,
            p99_total_s=None,
            mean_service_s=None,
            p50_wait_s=None,
            p50_total_s=None,
            miss_prob_by_deadline={},
            reason=f"Q1-serial open-loop simulation is not applicable to arrival_mode={scenario.arrival_mode}",
        )

    warm_attempts, meas_attempts = _prepare_scenario_attempts(scenario, policy)
    if not meas_attempts:
        raise ValueError(f"QueueScenario {scenario.run_id!r} has no measurement_attempts")

    per_replication: list[dict[str, object]] = []
    pooled_waits: list[float] = []
    pooled_totals: list[float] = []

    for rep_idx in range(policy.mc_replications):
        rep_seed = derive_replication_seed(
            policy.base_seed,
            scenario.run_id,
            scenario.model_id,
            queue_model_name,
            rep_idx,
        )
        rng = random.Random(rep_seed)
        free_at = 0.0
        meas_origin_s = 0.0

        if warm_attempts:
            for w_att in warm_attempts:
                arr_t = float(w_att.planned_offset_s)
                start_t = max(arr_t, free_at)
                svc_t = float(s0_sampler(w_att, rng))
                if svc_t <= 0.0 or not math.isfinite(svc_t):
                    raise ValueError(f"invalid warmup service draw: {svc_t}")
                free_at = start_t + svc_t
            # Gap 8B §4.4 (diagnostic variant only): the measurement origin follows the last
            # simulated warm-up departure, so the server is idle at the origin as it is after
            # the runner's verified drain. Campaign-valid scenarios never reach this branch.
            meas_origin_s = max(free_at, float(policy.warmup_min_s))

        waits: list[float] = []
        services: list[float] = []
        totals: list[float] = []
        for m_att in meas_attempts:
            arr_t = meas_origin_s + float(m_att.planned_offset_s)
            start_t = max(arr_t, free_at)
            wait_t = start_t - arr_t
            svc_t = float(s0_sampler(m_att, rng))
            if svc_t <= 0.0 or not math.isfinite(svc_t):
                raise ValueError(f"invalid measurement service draw: {svc_t}")
            free_at = start_t + svc_t
            tot_t = wait_t + svc_t
            waits.append(wait_t)
            services.append(svc_t)
            totals.append(tot_t)

        pooled_waits.extend(waits)
        pooled_totals.extend(totals)
        per_replication.append(
            run_metrics(
                totals,
                deadlines_s=deadlines_s,
                waits_s=waits,
                services_s=services,
                timeout_s=timeout_s,
            )
        )

    return _prediction_from_replications(
        scenario, policy, queue_model_name, per_replication, pooled_waits, pooled_totals
    )


def simulate_scenario_state(
    scenario: QueueScenario,
    state_kernel: Callable[[PlannedAttempt, int, int, random.Random], float],
    *,
    policy: QueuePolicy,
    deadlines_s: Sequence[float] = (),
    timeout_s: float | None = None,
    kernel_uses_q_adm: bool = False,
) -> QueuePrediction:
    """Run Q1-state simulation when a FROZEN_WP5 state contract is present, or return UNSUPPORTED_STATE_CONTRACT.

    ``kernel_uses_q_adm`` states whether the frozen service kernel reads Q_adm; such a kernel is
    refused under a contract without ``max_supported_q_adm`` (WP5 F4, F12).
    """
    q1_contract_map = policy.q1_state_contract
    status_str = str(q1_contract_map.get("status", "UNSUPPORTED"))
    if status_str != "FROZEN_WP5":
        return QueuePrediction(
            queue_model="Q1-state",
            status="UNSUPPORTED_STATE_CONTRACT",
            regime_label=scenario.initial_condition,
            arrival_source=scenario.arrival_source,
            replications=0,
            seed=policy.base_seed,
            mean_wait_s=None,
            p95_wait_s=None,
            p99_wait_s=None,
            mean_total_s=None,
            p95_total_s=None,
            p99_total_s=None,
            mean_service_s=None,
            p50_wait_s=None,
            p50_total_s=None,
            miss_prob_by_deadline={},
            reason="Q1-state requires a frozen WP5 admission-state contract (q1_state_contract.status='FROZEN_WP5')",
        )

    if scenario.arrival_mode in ("SEQUENTIAL", "CONCURRENCY_CAP", "CLOSED_LOOP"):
        return QueuePrediction(
            queue_model="Q1-state",
            status="NOT_APPLICABLE",
            regime_label=scenario.initial_condition,
            arrival_source=scenario.arrival_source,
            replications=0,
            seed=policy.base_seed,
            mean_wait_s=None,
            p95_wait_s=None,
            p99_wait_s=None,
            mean_total_s=None,
            p95_total_s=None,
            p99_total_s=None,
            mean_service_s=None,
            p50_wait_s=None,
            p50_total_s=None,
            miss_prob_by_deadline={},
            reason=f"Q1-state open-loop simulation is not applicable to arrival_mode={scenario.arrival_mode}",
        )

    k_slots = int(q1_contract_map["K"])  # type: ignore[arg-type]
    max_c = int(q1_contract_map["max_supported_c_adm"])  # type: ignore[arg-type]
    max_q_raw = q1_contract_map.get("max_supported_q_adm")
    max_q = int(max_q_raw) if isinstance(max_q_raw, int) and not isinstance(max_q_raw, bool) else None
    if kernel_uses_q_adm and max_q is None:
        # WP5 F4 (support bound for every state variable the kernel reads) and F12 (no clamping);
        # reviewer ruling 2026-12-07 C.3: without a q bound the simulated Q_adm would be unchecked.
        raise ValueError(
            "a frozen kernel that uses q_adm needs max_supported_q_adm in the FROZEN_WP5 contract "
            "(WP5 F4, F12); refusing to simulate Q_adm without a support bound"
        )
    contract = StateSimulationContract(
        state_support_verified=True,
        max_supported_c_adm=max_c,
        max_supported_q_adm=max_q,
        contract_sha256=str(q1_contract_map["contract_sha256"])
        if "contract_sha256" in q1_contract_map
        else None,
    )

    warm_attempts, meas_attempts = _prepare_scenario_attempts(scenario, policy)
    if not meas_attempts:
        raise ValueError(f"QueueScenario {scenario.run_id!r} has no measurement_attempts")

    combined_attempts: list[PlannedAttempt] = [*warm_attempts, *meas_attempts]
    warm_arrivals: list[float] = [float(a.planned_offset_s) for a in warm_attempts]

    def _kernel(
        idx: int, c_adm: int, q_adm: int, r: random.Random, _atts=combined_attempts
    ) -> float:
        return state_kernel(_atts[idx], c_adm, q_adm, r)
    # Gap 8A: simulate_state breaks arrival-time ties by request_id. Prefix a phase rank so a
    # measurement arrival that ties a warmup arrival is still admitted after it, matching the
    # warmup-then-measurement order of Q1-serial (otherwise "...-measurement-..." sorts first).
    combined_req_ids: list[str] = [
        *(f"0-WARMUP-{a.request_id}" for a in warm_attempts),
        *(f"1-MEASUREMENT-{a.request_id}" for a in meas_attempts),
    ]
    warm_count = len(warm_attempts)

    per_replication: list[dict[str, object]] = []
    pooled_waits: list[float] = []
    pooled_totals: list[float] = []

    for rep_idx in range(policy.mc_replications):
        rep_seed = derive_replication_seed(
            policy.base_seed,
            scenario.run_id,
            scenario.model_id,
            "Q1-state",
            rep_idx,
        )
        meas_origin_s = 0.0
        if warm_attempts:
            # Gap 8B §4.4 (diagnostic variant only): pre-simulate the warm-up prefix with the same
            # seed and anchor the measurement origin at its last departure. The combined run below
            # replays the identical warm-up draws (same seed, same admission order), so the system
            # is empty at the origin, matching Q1-serial at K=1.
            pre = simulate_state(
                warm_arrivals,
                _kernel,
                k_slots,
                rep_seed,
                contract,
                regime_label=scenario.initial_condition,
                request_ids=combined_req_ids[:warm_count],
            )
            meas_origin_s = max(max(pre.departures), float(policy.warmup_min_s))
        combined_arrivals: list[float] = [
            *warm_arrivals,
            *(meas_origin_s + float(a.planned_offset_s) for a in meas_attempts),
        ]
        sim = simulate_state(
            combined_arrivals,
            _kernel,
            k_slots,
            rep_seed,
            contract,
            regime_label=scenario.initial_condition,
            request_ids=combined_req_ids,
        )
        waits = sim.waits[warm_count:]
        services = sim.services[warm_count:]
        totals = sim.responses[warm_count:]
        pooled_waits.extend(waits)
        pooled_totals.extend(totals)
        per_replication.append(
            run_metrics(
                totals,
                deadlines_s=deadlines_s,
                waits_s=waits,
                services_s=services,
                timeout_s=timeout_s,
            )
        )

    return _prediction_from_replications(
        scenario, policy, "Q1-state", per_replication, pooled_waits, pooled_totals
    )


__all__ = [
    "NoStationaryMean",
    "PlannedAttempt",
    "Q0Result",
    "QueuePrediction",
    "QueueScenario",
    "Simulation",
    "StateSimulationContract",
    "UnsupportedStateContractError",
    "UnsupportedStateError",
    "derive_replication_seed",
    "mg1_mean",
    "q0_mg1",
    "simulate_scenario_serial",
    "simulate_scenario_state",
    "simulate_serial",
    "simulate_state",
]


# ---------------------------------------------------------------------------------------------
# v4 S4 (DR-2 sections 2.2 and 3, signed 2026-11-14): stationary formulas for
# L1 (M/M/1-LPS_K, state-dependent total rate) and L1-const (M/M/K).
#
# Units: seconds and requests per second. ``mu`` is the sequence (mu(1), ..., mu(K)) of TOTAL
# completion rates with c requests in service; the birth-death chain has birth rate ``lam`` and
# death rate mu(min(n, K)). L1-const is the special case mu(c) = c * mu(K) / K. These formulas
# are for presentation and lambda_max only; scoring uses the finite-window simulation.
# ---------------------------------------------------------------------------------------------

LPS_TAIL_EPS = 1e-8
LPS_POISSON_EPS = 1e-10
LPS_BEHIND_EPS = 1e-8  # DR-2 section 2.2: the same truncation applies to b


def _validated_rates(lam: float, mu: Sequence[float]) -> tuple[float, tuple[float, ...]]:
    if isinstance(lam, bool) or not isinstance(lam, (int, float)) or not math.isfinite(lam) or lam <= 0:
        raise ValueError(f"lam must be a finite positive number, got {lam!r}")
    rates = tuple(float(v) for v in mu)
    if not rates:
        raise ValueError("mu must list mu(1), ..., mu(K) with K >= 1")
    for c, value in enumerate(rates, start=1):
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"mu({c}) must be finite and positive, got {value!r}")
    if lam >= rates[-1]:
        raise NoStationaryMean(f"lam={lam!r} is not below mu(K)={rates[-1]!r}")
    return float(lam), rates


def _log_sum_exp(values: Sequence[float]) -> float:
    top = max(values)
    return top + math.log(math.fsum(math.exp(v - top) for v in values))


def l1_const_rates(mu_k: float, k: int) -> tuple[float, ...]:
    """Rates of L1-const: mu(c) = c * mu(K) / K, c = 1..K (M/M/K with per-server rate mu(K)/K)."""
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ValueError(f"K must be a positive int, got {k!r}")
    if not math.isfinite(mu_k) or mu_k <= 0:
        raise ValueError(f"mu(K) must be finite and positive, got {mu_k!r}")
    return tuple(c * float(mu_k) / k for c in range(1, k + 1))


@dataclass(frozen=True, slots=True)
class LpsStationary:
    lam: float
    k: int
    pi: tuple[float, ...]  # pi[0..n_max]; the geometric tail beyond n_max has mass tail_mass
    tail_mass: float
    utilisation: float  # lam / mu(K)
    mean_in_system: float  # exact, tail summed in closed form
    mean_waiting: float  # exact E[(n - K)^+]
    mean_total_s: float  # E[T] = E[n] / lam (Little)
    mean_wait_s: float  # E[W] = E[(n - K)^+] / lam
    p_wait: float  # P(n >= K) seen by an arrival (PASTA)


def lps_stationary(lam: float, mu: Sequence[float], *, tail_eps: float = LPS_TAIL_EPS) -> LpsStationary:
    """Stationary law pi_n = pi_0 lam^n / prod_{j<=n} mu(min(j, K)), computed in log space.

    For n >= K the law is geometric with ratio r = lam / mu(K). pi is truncated at the smallest
    n_max whose remaining tail mass is below ``tail_eps``; the moments use the exact tail.
    """
    lam, rates = _validated_rates(lam, mu)
    if not (0.0 < tail_eps < 1.0):
        raise ValueError("tail_eps must lie in (0, 1)")
    k = len(rates)
    r = lam / rates[-1]
    log_w = [0.0]
    for c in range(1, k + 1):
        log_w.append(log_w[-1] + math.log(lam) - math.log(rates[c - 1]))
    log_z = _log_sum_exp([*log_w[:k], log_w[k] - math.log1p(-r)])
    log_pi_k = log_w[k] - log_z
    pi_k = math.exp(log_pi_k)
    if pi_k / (1.0 - r) < tail_eps:
        extra = 0
    else:
        extra = max(0, math.ceil((math.log(tail_eps) - log_pi_k + math.log1p(-r)) / math.log(r)))
    pi = [math.exp(v - log_z) for v in log_w]
    pi.extend(math.exp(log_pi_k + j * math.log(r)) for j in range(1, extra + 1))
    n_max = k + extra
    tail = pi_k * r ** (n_max + 1 - k) / (1.0 - r)
    mean_n = math.fsum(n * pi[n] for n in range(k)) + pi_k * (k / (1.0 - r) + r / (1.0 - r) ** 2)
    mean_q = pi_k * r / (1.0 - r) ** 2
    return LpsStationary(
        lam=lam,
        k=k,
        pi=tuple(pi),
        tail_mass=tail,
        utilisation=r,
        mean_in_system=mean_n,
        mean_waiting=mean_q,
        mean_total_s=mean_n / lam,
        mean_wait_s=mean_q / lam,
        p_wait=pi_k / (1.0 - r),
    )


def lps_mean_T(lam: float, mu: Sequence[float]) -> float:
    return lps_stationary(lam, mu).mean_total_s


def lps_mean_W(lam: float, mu: Sequence[float]) -> float:
    return lps_stationary(lam, mu).mean_wait_s


def _poisson_cdf(k: int, mean: float) -> float:
    """P(Poisson(mean) <= k), summed in log space term by term."""
    if k < 0:
        return 0.0
    if mean <= 0.0:
        return 1.0
    log_mean = math.log(mean)
    return min(1.0, math.fsum(math.exp(j * log_mean - mean - math.lgamma(j + 1)) for j in range(k + 1)))


def _poisson_upper_index(mean: float, eps: float) -> int:
    """Smallest k with P(Poisson(mean) > k) < eps."""
    if mean <= 0.0:
        return 0
    log_mean = math.log(mean)
    total = 0.0
    k = 0
    while True:
        total += math.exp(k * log_mean - mean - math.lgamma(k + 1))
        if 1.0 - total < eps and k >= mean:
            return k
        k += 1
        if k > mean + 60.0 * math.sqrt(mean) + 200.0:
            return k


def lps_wait_ccdf(
    t: float, lam: float, mu: Sequence[float], *, tail_eps: float = LPS_TAIL_EPS
) -> float:
    """P(W > t) = sum_{n >= K} pi_n P(Erlang(n - K + 1, mu(K)) > t), the truncated Erlang mixture.

    The geometric tail makes this equal to P(n >= K) exp(-(mu(K) - lam) t) up to ``tail_eps``.
    """
    st = lps_stationary(lam, mu, tail_eps=tail_eps)
    if t <= 0:
        return math.fsum(st.pi[st.k :])
    mu_k = float(tuple(mu)[-1])
    mean = mu_k * t
    log_mean = math.log(mean)
    total = 0.0
    cdf = 0.0
    for j, weight in enumerate(st.pi[st.k :]):
        cdf += math.exp(j * log_mean - mean - math.lgamma(j + 1))  # P(Poisson <= j)
        total += weight * min(1.0, cdf)
    return total


def erlang_c(k: int, offered_load: float) -> float:
    """Erlang C probability of waiting for M/M/K with offered load a = lam / mu_server < K."""
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ValueError(f"K must be a positive int, got {k!r}")
    if not (0.0 < offered_load < k):
        raise NoStationaryMean(f"offered load {offered_load!r} is not in (0, K={k})")
    log_a = math.log(offered_load)
    log_terms = [j * log_a - math.lgamma(j + 1) for j in range(k)]
    log_last = k * log_a - math.lgamma(k + 1) - math.log1p(-offered_load / k)
    return math.exp(log_last - _log_sum_exp([*log_terms, log_last]))


def mmk_wait_ccdf(t: float, lam: float, mu_server: float, k: int) -> float:
    """P(W > t) for M/M/K: C(K, a) exp(-(K mu - lam) t)."""
    c = erlang_c(k, lam / mu_server)
    return c if t <= 0 else c * math.exp(-(k * mu_server - lam) * t)


def mmk_sojourn_cdf(d: float, lam: float, mu_server: float, k: int) -> float:
    """P(T <= d) for M/M/K, T = W + S with S ~ Exp(mu) and W ~ (1 - C) delta_0 + C Exp(K mu - lam)."""
    if d <= 0:
        return 0.0
    c = erlang_c(k, lam / mu_server)
    theta = k * mu_server - lam
    service = math.exp(-mu_server * d)
    if abs(theta - mu_server) < 1e-12 * mu_server:
        hypo = (1.0 + mu_server * d) * service
    else:
        hypo = (theta * service - mu_server * math.exp(-theta * d)) / (theta - mu_server)
    return 1.0 - ((1.0 - c) * service + c * hypo)


@dataclass(frozen=True, slots=True)
class LpsSojournCdf:
    deadlines_s: tuple[float, ...]
    cdf: tuple[float, ...]  # P(T <= d); truncated mass is counted as not completed
    initial_tail_mass: float  # stationary mass beyond the truncation of pi
    poisson_truncation: float  # bound on the neglected Poisson mass of the uniformization
    behind_cap: int  # arrivals behind the tagged request are held at this count
    n_states: int
    uniformization_rate: float
    n_terms: int


def lps_sojourn_cdf(
    deadlines_s: Sequence[float],
    lam: float,
    mu: Sequence[float],
    *,
    tail_eps: float = LPS_TAIL_EPS,
    poisson_eps: float = LPS_POISSON_EPS,
    behind_eps: float = LPS_BEHIND_EPS,
) -> LpsSojournCdf:
    """P(T <= d) under L1 by uniformization of the tagged-request CTMC (DR-2 section 2.2).

    Waiting states (p, b): p >= 1 departures are still needed before the tagged request is
    admitted and b requests arrived behind it; departures occur at rate mu(K). Service states
    (m, b): m requests in service including the tagged one and b waiting behind it (b > 0 only
    when m = K). The tagged request completes at rate mu(m)/m, another one in service at rate
    (m - 1) mu(m)/m, and arrivals at rate lam join service if m < K, otherwise the queue behind.
    Initial law (PASTA): an arrival that sees n < K starts in service with m = n + 1; one that
    sees n >= K starts waiting with p = n - K + 1.
    """
    lam, rates = _validated_rates(lam, mu)
    ds = tuple(float(d) for d in deadlines_s)
    if not ds or any(not math.isfinite(d) for d in ds):
        raise ValueError("deadlines_s must be a non-empty sequence of finite numbers")
    st = lps_stationary(lam, rates, tail_eps=tail_eps)
    k = st.k
    mu_k = rates[-1]
    d_max = max(ds)
    if d_max <= 0:
        return LpsSojournCdf(ds, tuple(0.0 for _ in ds), st.tail_mass, 0.0, 0, 0, 0.0, 0)
    p_max = len(st.pi) - k  # waiting depths p = 1..p_max for n = K..n_max
    b_cap = _poisson_upper_index(lam * d_max, behind_eps) + 2
    nb = b_cap + 1

    # Rates out of each state; the uniformization rate bounds all of them.
    wait_out = mu_k + lam
    serve_out = [0.0] * (k + 1)
    for m in range(1, k + 1):
        serve_out[m] = rates[m - 1] + lam  # tagged + others + arrival (capped states leave less)
    big = max(wait_out, max(serve_out[1:])) * 1.0000001

    # State vectors: wait[p-1][b], low[m-1] for m = 1..K-1, full[b] for m = K.
    wait = [[0.0] * nb for _ in range(p_max)]
    low = [0.0] * max(k - 1, 0)
    full = [0.0] * nb
    for n, mass in enumerate(st.pi):
        if n < k - 1:
            low[n] += mass  # m = n + 1 <= K - 1
        elif n == k - 1:
            full[0] += mass  # m = K, nobody behind
        else:
            wait[n - k][0] += mass  # p = n - K + 1

    n_terms = _poisson_upper_index(big * d_max, poisson_eps) + 5
    a_dep = mu_k / big
    a_arr = lam / big
    stay_wait = 1.0 - (mu_k + lam) / big
    stay_wait_cap = 1.0 - mu_k / big
    tagged_full = (mu_k / k) / big
    other_full = ((k - 1) * mu_k / k) / big
    survive = [0.0] * (n_terms + 1)
    for step in range(n_terms + 1):
        survive[step] = math.fsum(math.fsum(row) for row in wait) + math.fsum(low) + math.fsum(full)
        if step == n_terms:
            break
        new_wait = [[0.0] * nb for _ in range(p_max)]
        new_low = [0.0] * len(low)
        new_full = [0.0] * nb
        # waiting block
        for p_index in range(p_max):
            row = wait[p_index]
            target = new_wait[p_index - 1] if p_index > 0 else new_full
            out_row = new_wait[p_index]
            for b in range(nb):
                v = row[b]
                if v == 0.0:
                    continue
                target[b] += a_dep * v
                if b < b_cap:
                    out_row[b + 1] += a_arr * v
                    out_row[b] += stay_wait * v
                else:
                    out_row[b] += stay_wait_cap * v
        # service block, m < K
        for m in range(1, k):
            v = low[m - 1]
            if v == 0.0:
                continue
            rate_m = rates[m - 1]
            other = (m - 1) * rate_m / m
            if m >= 2:
                new_low[m - 2] += other / big * v
            if m + 1 < k:
                new_low[m] += a_arr * v
            else:
                new_full[0] += a_arr * v
            new_low[m - 1] += (1.0 - (rate_m / m + other + lam) / big) * v
        # service block, m = K
        for b in range(nb):
            v = full[b]
            if v == 0.0:
                continue
            out = tagged_full * big
            if k >= 2:
                if b > 0:
                    new_full[b - 1] += other_full * v
                else:
                    new_low[k - 2] += other_full * v
                out += other_full * big
            if b < b_cap:
                new_full[b + 1] += a_arr * v
                out += lam
            new_full[b] += (1.0 - out / big) * v
        wait, low, full = new_wait, new_low, new_full

    values: list[float] = []
    worst_truncation = 0.0
    for d in ds:
        if d <= 0:
            values.append(0.0)
            continue
        mean = big * d
        log_mean = math.log(mean)
        weights = [math.exp(j * log_mean - mean - math.lgamma(j + 1)) for j in range(n_terms + 1)]
        worst_truncation = max(worst_truncation, max(0.0, 1.0 - math.fsum(weights)))
        not_done = math.fsum(w * s for w, s in zip(weights, survive, strict=True))
        values.append(1.0 - (not_done + st.tail_mass))
    n_states = p_max * nb + (k - 1) + nb
    return LpsSojournCdf(ds, tuple(values), st.tail_mass, worst_truncation, b_cap, n_states, big, n_terms)


# ---------------------------------------------------------------------------------------------
# v4 S4 (DR-2 sections 2.3 and 6, DR-5 section 1): finite-window scoring.
# ---------------------------------------------------------------------------------------------

L1_QUEUE_MODELS: frozenset[str] = frozenset({"L1", "L1-const"})
RUN_METRIC_QUANTILES: tuple[tuple[str, float], ...] = (("p50", 0.50), ("p95", 0.95), ("p99", 0.99))


def deadline_key(deadline_s: float) -> str:
    """Key of a deadline in ``miss_prob_by_deadline`` (unchanged legacy format)."""
    return f"{float(deadline_s):g}"


def run_metrics(
    totals_s: Sequence[float],
    *,
    n_attempts: int | None = None,
    deadlines_s: Sequence[float] = (),
    waits_s: Sequence[float] | None = None,
    services_s: Sequence[float] | None = None,
    timeout_s: float | None = None,
) -> dict[str, object]:
    """Metrics of one run, measured or simulated (DR-5 section 1, DR-2 R6.2).

    ``totals_s`` are the total times T of the requests that produced one; ``n_attempts`` is the
    number of measurement attempts A_r (default: ``len(totals_s)``). A request whose T exceeds
    ``timeout_s`` is unresolved: it leaves the completed set C_r and counts as a miss (R6.4).
    Mean and Hyndman-Fan type 7 quantiles are taken over C_r; P(T <= d) has |A_r| as
    denominator. ``waits_s`` and ``services_s`` are aligned with ``totals_s``.
    """
    from analysis.main.uncertainty import hyndman_fan_type7_quantile

    totals = [float(v) for v in totals_s]
    for value in totals:
        if not math.isfinite(value) or value < 0.0:
            raise ValueError(f"invalid total time {value!r}")
    attempts = len(totals) if n_attempts is None else int(n_attempts)
    if attempts < len(totals) or attempts <= 0:
        raise ValueError(f"n_attempts={attempts} is below the number of totals or not positive")
    for name, series in (("waits_s", waits_s), ("services_s", services_s)):
        if series is not None and len(series) != len(totals):
            raise ValueError(f"{name} must be aligned with totals_s")
    if timeout_s is not None and not (math.isfinite(timeout_s) and timeout_s > 0.0):
        raise ValueError(f"invalid timeout_s {timeout_s!r}")
    keep = [timeout_s is None or t <= timeout_s for t in totals]
    done = [t for t, ok in zip(totals, keep, strict=True) if ok]
    n_done = len(done)
    out: dict[str, object] = {
        "n_attempts": attempts,
        "n_completed": n_done,
        "unresolved_share": (attempts - n_done) / attempts,
        "mean_total_s": math.fsum(done) / n_done if n_done else None,
    }
    for label, q in RUN_METRIC_QUANTILES:
        out[f"{label}_total_s"] = hyndman_fan_type7_quantile(done, q) if n_done else None
    for name, series in (("wait", waits_s), ("service", services_s)):
        if series is None:
            continue
        kept = [float(v) for v, ok in zip(series, keep, strict=True) if ok]
        out[f"mean_{name}_s"] = math.fsum(kept) / n_done if n_done else None
        if name == "wait":
            for label, q in RUN_METRIC_QUANTILES:
                out[f"{label}_wait_s"] = hyndman_fan_type7_quantile(kept, q) if n_done else None
    out["deadline_prob"] = {
        deadline_key(d): sum(1 for t in done if t <= float(d)) / attempts for d in deadlines_s
    }
    return out


def summarise_replications(
    per_replication: Sequence[Mapping[str, object]],
) -> tuple[dict[str, float | None], dict[str, float | None], dict[str, float], dict[str, float]]:
    """Point prediction = mean over replications of each run metric (DR-2 R6.3), with MC SE.

    Returns (means, mc_se, deadline_prob_mean, deadline_prob_mc_se). A metric that is undefined
    in any replication (no completed request) is undefined for the prediction.
    """
    if not per_replication:
        raise ValueError("no replications to summarise")
    scalar_keys = [
        k for k, v in per_replication[0].items() if k.endswith("_s") or k == "unresolved_share"
    ]
    means: dict[str, float | None] = {}
    mc_se: dict[str, float | None] = {}
    for key in scalar_keys:
        values = [rep[key] for rep in per_replication]
        if any(v is None for v in values):
            means[key] = None
            mc_se[key] = None
            continue
        floats = [float(v) for v in values]  # type: ignore[arg-type]
        means[key] = math.fsum(floats) / len(floats)
        mc_se[key] = _sample_se(floats)
    prob_mean: dict[str, float] = {}
    prob_se: dict[str, float] = {}
    for d_key in per_replication[0]["deadline_prob"]:  # type: ignore[union-attr]
        floats = [float(rep["deadline_prob"][d_key]) for rep in per_replication]  # type: ignore[index]
        prob_mean[d_key] = math.fsum(floats) / len(floats)
        prob_se[d_key] = _sample_se(floats)
    return means, mc_se, prob_mean, prob_se


def _prediction_from_replications(
    scenario: QueueScenario,
    policy: QueuePolicy,
    queue_model: str,
    per_replication: Sequence[Mapping[str, object]],
    pooled_waits: Sequence[float],
    pooled_totals: Sequence[float],
) -> QueuePrediction:
    """Build the prediction of a simulated model from its per-replication run metrics (DR-2 section 6)."""
    means, mc_se, prob_mean, prob_se = summarise_replications(per_replication)
    spread: dict[str, tuple[float, float]] = {}
    for key in ("p50_wait_s", "p95_wait_s", "p99_wait_s", "p50_total_s", "p95_total_s", "p99_total_s"):
        values = [rep[key] for rep in per_replication]
        if all(v is not None for v in values):
            floats = [float(v) for v in values]  # type: ignore[arg-type]
            spread[key] = (_empirical_quantile(floats, 0.025), _empirical_quantile(floats, 0.975))
    diagnostics: dict[str, object] = {} if not pooled_totals else {
        "pooled_replication_quantiles": {
            "estimator": "INVERSE_ECDF_OF_POOLED_REPLICATIONS",
            "p50_wait_s": _empirical_quantile(pooled_waits, 0.50),
            "p95_wait_s": _empirical_quantile(pooled_waits, 0.95),
            "p99_wait_s": _empirical_quantile(pooled_waits, 0.99),
            "p50_total_s": _empirical_quantile(pooled_totals, 0.50),
            "p95_total_s": _empirical_quantile(pooled_totals, 0.95),
            "p99_total_s": _empirical_quantile(pooled_totals, 0.99),
        }
    }
    return QueuePrediction(
        queue_model=queue_model,
        status="SIMULATED",
        regime_label=scenario.initial_condition,
        arrival_source=scenario.arrival_source,
        replications=len(per_replication),
        seed=policy.base_seed,
        mean_wait_s=means["mean_wait_s"],
        p50_wait_s=means["p50_wait_s"],
        p95_wait_s=means["p95_wait_s"],
        p99_wait_s=means["p99_wait_s"],
        mean_total_s=means["mean_total_s"],
        p50_total_s=means["p50_total_s"],
        p95_total_s=means["p95_total_s"],
        p99_total_s=means["p99_total_s"],
        mean_service_s=means["mean_service_s"],
        miss_prob_by_deadline={k: 1.0 - v for k, v in prob_mean.items()},
        reason=None,
        mc_se_wait_s=mc_se["mean_wait_s"],
        mc_se_total_s=mc_se["mean_total_s"],
        mc_quantile_spread=spread,
        prediction_rule=PREDICTION_RULE_PER_REPLICATION,
        mc_se_by_metric={
            **{k: v for k, v in mc_se.items() if v is not None},
            **{f"deadline_prob_{k}": v for k, v in prob_se.items()},
        },
        unresolved_share=means["unresolved_share"],
        diagnostics=diagnostics,
    )


def simulate_lps_once(
    arrivals_s: Sequence[float],
    mu: Sequence[float],
    rng: random.Random,
) -> tuple[list[float], list[float]]:
    """One empty-start path of the L1 birth-death chain on a fixed arrival schedule.

    ``arrivals_s`` must be non-decreasing. While n requests are present the next departure
    occurs at rate mu(min(n, K)) and removes a request chosen uniformly among the min(n, K) in
    service; admission is FCFS. Returns (waits, totals) aligned with ``arrivals_s``.
    """
    rates = tuple(float(v) for v in mu)
    k = len(rates)
    if k < 1 or any(not math.isfinite(v) or v <= 0.0 for v in rates):
        raise ValueError("mu must list finite positive rates mu(1), ..., mu(K)")
    n_total = len(arrivals_s)
    waits = [0.0] * n_total
    totals = [0.0] * n_total
    in_service: list[int] = []
    queue_head = 0  # requests queue_head .. next_arrival - 1 minus those admitted are waiting
    waiting: list[int] = []
    next_arrival = 0
    now = 0.0
    previous = -math.inf
    while next_arrival < n_total or in_service:
        if in_service:
            candidate = now + rng.expovariate(rates[len(in_service) - 1])
        else:
            candidate = math.inf
        if next_arrival < n_total and float(arrivals_s[next_arrival]) <= candidate:
            # Arrival first. The exponential clock restarts (memoryless), also when the rate changes.
            arrival = float(arrivals_s[next_arrival])
            if arrival < previous:
                raise ValueError("arrivals_s must be non-decreasing")
            previous = arrival
            now = max(now, arrival)
            if len(in_service) < k:
                in_service.append(next_arrival)
            else:
                waiting.append(next_arrival)
            next_arrival += 1
            continue
        now = candidate
        slot = rng.randrange(len(in_service))
        leaving = in_service[slot]
        in_service[slot] = in_service[-1]
        in_service.pop()
        totals[leaving] = now - float(arrivals_s[leaving])
        if queue_head < len(waiting):
            admitted = waiting[queue_head]
            queue_head += 1
            waits[admitted] = now - float(arrivals_s[admitted])
            in_service.append(admitted)
    return waits, totals


def _no_number_prediction(
    scenario: QueueScenario, policy: QueuePolicy, queue_model: str, status: str, reason: str
) -> QueuePrediction:
    return QueuePrediction(
        queue_model=queue_model,
        status=status,
        regime_label=scenario.initial_condition,
        arrival_source=scenario.arrival_source,
        replications=0,
        seed=policy.base_seed,
        mean_wait_s=None,
        p95_wait_s=None,
        p99_wait_s=None,
        mean_total_s=None,
        p95_total_s=None,
        p99_total_s=None,
        mean_service_s=None,
        p50_wait_s=None,
        p50_total_s=None,
        miss_prob_by_deadline={},
        reason=reason,
    )


def simulate_scenario_lps(
    scenario: QueueScenario,
    mu: Sequence[float],
    *,
    policy: QueuePolicy,
    deadlines_s: Sequence[float] = (),
    queue_model: str = "L1",
    timeout_s: float | None = None,
) -> QueuePrediction:
    """Finite-window empty-start prediction of L1 or L1-const for one run (DR-2 sections 2.3, 3, 6).

    ``mu`` is (mu_hat(1), ..., mu_hat(K)). For ``queue_model="L1-const"`` only mu_hat(K) is used:
    the chain runs with mu_n = min(n, K) mu_hat(K) / K. Each replication is summarised by
    ``run_metrics`` and the prediction is the mean over replications.
    """
    if queue_model not in L1_QUEUE_MODELS:
        raise ValueError(f"queue_model must be one of {sorted(L1_QUEUE_MODELS)}, got {queue_model!r}")
    rates = tuple(float(v) for v in mu)
    if not rates or any(not math.isfinite(v) or v <= 0.0 for v in rates):
        raise ValueError("mu must list finite positive rates mu(1), ..., mu(K)")
    if queue_model == "L1-const":
        rates = l1_const_rates(rates[-1], len(rates))
    if scenario.arrival_mode in ("SEQUENTIAL", "CONCURRENCY_CAP", "CLOSED_LOOP"):
        return _no_number_prediction(
            scenario, policy, queue_model, "NOT_APPLICABLE",
            f"{queue_model} open-loop simulation is not applicable to arrival_mode={scenario.arrival_mode}",
        )
    supported, why = initial_condition_support(scenario)
    if not supported:
        return _no_number_prediction(
            scenario, policy, queue_model, UNSUPPORTED_INITIAL_CONDITION, str(why)
        )
    warm_attempts, meas_attempts = _prepare_scenario_attempts(scenario, policy)
    if warm_attempts:
        return _no_number_prediction(
            scenario, policy, queue_model, "NOT_APPLICABLE",
            f"{queue_model} is defined for the empty-start window only (no simulated warm-up prefix)",
        )
    if not meas_attempts:
        raise ValueError(f"QueueScenario {scenario.run_id!r} has no measurement_attempts")
    arrivals = [float(a.planned_offset_s) for a in meas_attempts]
    per_replication: list[dict[str, object]] = []
    for rep_idx in range(policy.mc_replications):
        rng = random.Random(
            derive_replication_seed(
                policy.base_seed, scenario.run_id, scenario.model_id, queue_model, rep_idx
            )
        )
        waits, totals = simulate_lps_once(arrivals, rates, rng)
        services = [t - w for t, w in zip(totals, waits, strict=True)]
        per_replication.append(
            run_metrics(
                totals,
                deadlines_s=deadlines_s,
                waits_s=waits,
                services_s=services,
                timeout_s=timeout_s,
            )
        )
    return _prediction_from_replications(scenario, policy, queue_model, per_replication, (), ())
