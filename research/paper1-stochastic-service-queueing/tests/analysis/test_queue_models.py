from __future__ import annotations

import random
from collections.abc import Callable, Sequence

import pytest

from analysis.main.queue_models import (
    NoStationaryMean,
    StateSimulationContract,
    UnsupportedStateContractError,
    UnsupportedStateError,
    mg1_mean,
    simulate_serial,
    simulate_state,
)


def fixed_services(values: Sequence[float]) -> Callable[[int, random.Random], float]:
    vals = list(values)

    def _law(idx: int, _rng: random.Random) -> float:
        return float(vals[idx])

    return _law


def test_mg1_reference_and_instability() -> None:
    assert mg1_mean(0.2, 2.0, 8.0) == pytest.approx(4.0 / 3.0)
    with pytest.raises(NoStationaryMean):
        mg1_mean(0.5, 2.0, 8.0)


def test_serial_fcfs_timeline() -> None:
    result = simulate_serial([0.0, 1.0, 5.0], fixed_services([2.0, 3.0, 1.0]), 11)
    assert result.waits == [0.0, 1.0, 0.0]
    assert result.departures == [2.0, 5.0, 6.0]


def test_simulate_state_k1_reduction_and_joint_admission_order() -> None:
    contract = StateSimulationContract(state_support_verified=True, max_supported_c_adm=16)
    arrivals = [0.0, 1.0, 5.0]
    services = [2.0, 3.0, 1.0]

    serial_res = simulate_serial(arrivals, fixed_services(services), 11)
    state_k1_res = simulate_state(
        arrivals,
        lambda idx, _c, _q, _rng: services[idx],
        1,
        11,
        contract,
    )
    assert state_k1_res.waits == serial_res.waits
    assert state_k1_res.departures == serial_res.departures

    # Simultaneous arrivals at t=0.0 with K=2 and 3 arrivals:
    # First 2 admitted jointly at t=0.0 must both see C_adm=2, Q_adm=1
    sim_joint = simulate_state(
        [0.0, 0.0, 0.0],
        lambda _idx, _c, _q, _rng: 2.0,
        2,
        11,
        contract,
    )
    assert sim_joint.admission_states[0] == (2, 1)
    assert sim_joint.admission_states[1] == (2, 1)
    assert sim_joint.waits == [0.0, 0.0, 2.0]
    assert sim_joint.departures == [2.0, 2.0, 4.0]


def test_simulate_state_rejects_unsigned_contract_and_unsupported_state() -> None:
    unsigned = StateSimulationContract(state_support_verified=False, max_supported_c_adm=16)
    with pytest.raises(UnsupportedStateContractError):
        simulate_state([0.0], lambda _i, _c, _q, _r: 1.0, 2, 11, unsigned)

    narrow = StateSimulationContract(state_support_verified=True, max_supported_c_adm=1)
    with pytest.raises(UnsupportedStateError):
        simulate_state([0.0, 0.0], lambda _i, _c, _q, _r: 1.0, 2, 11, narrow)


def test_t9_q0_unstable_has_no_mean_and_no_fallback() -> None:
    import math

    import analysis.main.queue_models as qm
    from tests.analysis import t9_fixtures as fx

    # 1. Exact Pollaczek-Khinchine analytical oracles
    res_md1 = qm.q0_mg1(0.3, 1.0, 1.0, arrival_mode="POISSON_RHO")
    assert res_md1.status == "STATIONARY_MEAN"
    assert res_md1.rho0 == pytest.approx(0.3, rel=0.0, abs=1e-12)
    assert res_md1.mean_wait_s == pytest.approx(fx.PK_MD1_WAIT_S, rel=0.0, abs=1e-12)
    assert res_md1.mean_total_s == pytest.approx(fx.PK_MD1_TOTAL_S, rel=0.0, abs=1e-12)

    res_mm1 = qm.q0_mg1(0.3, 1.0, 2.0, arrival_mode="POISSON_RHO")
    assert res_mm1.status == "STATIONARY_MEAN"
    assert res_mm1.mean_wait_s == pytest.approx(fx.PK_MM1_WAIT_S, rel=0.0, abs=1e-12)
    assert res_mm1.mean_total_s == pytest.approx(fx.PK_MM1_TOTAL_S, rel=0.0, abs=1e-12)

    res_mg1 = qm.q0_mg1(0.2, 2.0, 8.0, arrival_mode="POISSON_RHO")
    assert res_mg1.status == "STATIONARY_MEAN"
    assert res_mg1.mean_wait_s == pytest.approx(fx.PK_MG1_WAIT_S, rel=0.0, abs=1e-12)
    assert res_mg1.mean_total_s == pytest.approx(fx.PK_MG1_TOTAL_S, rel=0.0, abs=1e-12)

    # 2. Boundary and overloaded rho >= 1 -> NO_STATIONARY_MEAN (never max(services) fallback)
    for lam in (0.5, 0.75):
        res_over = qm.q0_mg1(lam, 2.0, 8.0, arrival_mode="POISSON_RHO")
        assert res_over.status == "NO_STATIONARY_MEAN"
        assert res_over.rho0 == pytest.approx(lam * 2.0)
        assert res_over.mean_wait_s is None
        assert res_over.mean_total_s is None
        assert res_over.reason is not None and "rho0=" in res_over.reason

    # 3. Non-stationary / closed-loop / unsupported S0 statuses
    res_per = qm.q0_mg1(0.2, 2.0, 8.0, arrival_mode="PERIODIC_POISSON")
    assert res_per.status == "NOT_APPLICABLE_ARRIVALS"
    assert res_per.mean_wait_s is None and res_per.mean_total_s is None

    for closed_mode in ("SEQUENTIAL", "CONCURRENCY_CAP", "CLOSED_LOOP"):
        res_cl = qm.q0_mg1(0.2, 2.0, 8.0, arrival_mode=closed_mode)
        assert res_cl.status == "NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL"
        assert res_cl.mean_wait_s is None and res_cl.mean_total_s is None

    res_unsupp = qm.q0_mg1(0.2, 2.0, 8.0, arrival_mode="POISSON_RHO", s0_supported=False, s0_reason="MISSING_S0")
    assert res_unsupp.status == "UNSUPPORTED_S0"
    assert res_unsupp.mean_wait_s is None and res_unsupp.mean_total_s is None
    assert res_unsupp.reason == "MISSING_S0"

    # 4. Impossible moments (ES2 < ES^2) or negative lambda -> NoStationaryMean
    with pytest.raises(NoStationaryMean):
        qm.q0_mg1(0.2, 2.0, 3.9, arrival_mode="POISSON_RHO")
    with pytest.raises(NoStationaryMean):
        qm.q0_mg1(-0.1, 2.0, 8.0, arrival_mode="POISSON_RHO")
    with pytest.raises(NoStationaryMean):
        qm.q0_mg1(math.nan, 2.0, 8.0, arrival_mode="POISSON_RHO")


def test_t9_q1_serial_draws_once_and_agrees_with_mm1_and_md1() -> None:
    import math

    import analysis.main.queue_models as qm
    import analysis.main.service_model as sm
    from tests.analysis import t9_fixtures as fx

    # 1. Draw-once verification: n requests across R replications -> exactly n * R calls
    attempts = tuple(
        qm.PlannedAttempt(
            attempt_index=i,
            request_id=f"req-{i:04d}",
            phase="MEASUREMENT",
            planned_offset_s=float(i) * 0.5,
            input_tokens=128,
            output_max_tokens=32,
            task_class="SYNTHETIC_RETRIEVAL",
            generation_mode="FIXED_LENGTH",
            oracle_output_tokens=32,
        )
        for i in range(25)
    )
    scenario = qm.QueueScenario(
        run_id="e3-test-draw-once",
        model_id="main7b",
        stage="E3",
        arrival_mode="POISSON_RHO",
        generation_mode="FIXED_LENGTH",
        rho_target=0.5,
        planned_rate_rps=2.0,
        schedule_sha256="a" * 64,
        arrival_source="FROZEN_CONCRETE_SCHEDULE",
        initial_condition="FINITE_WINDOW_EMPTY_START",
        warmup_attempts=(),
        measurement_attempts=attempts,
        initial_condition_evidence="DRAIN_VERIFIED",
    )
    policy = sm.QueuePolicy(
        mc_replications=4,
        base_seed=20261013,
        final_schedule_sha256_by_run={"e3-test-draw-once": "a" * 64},
    )
    call_count = 0

    def _counting_sampler(att: qm.PlannedAttempt, rng: random.Random) -> float:
        nonlocal call_count
        call_count += 1
        _ = att
        return rng.expovariate(4.0)

    pred = qm.simulate_scenario_serial(
        scenario,
        _counting_sampler,
        policy=policy,
        deadlines_s=(0.5, 1.0, 2.0),
    )
    assert pred.status == "SIMULATED"
    assert call_count == len(attempts) * policy.mc_replications
    assert pred.mean_total_s == pytest.approx((pred.mean_wait_s or 0.0) + (pred.mean_service_s or 0.0), abs=1e-12)
    assert pred.p50_wait_s is not None and pred.p95_wait_s is not None and pred.p99_wait_s is not None
    assert pred.p50_total_s is not None and pred.p95_total_s is not None and pred.p99_total_s is not None
    assert pred.p50_wait_s <= pred.p95_wait_s <= pred.p99_wait_s
    assert pred.p50_total_s <= pred.p95_total_s <= pred.p99_total_s
    assert set(pred.mc_quantile_spread.keys()) == {
        "p50_wait_s",
        "p95_wait_s",
        "p99_wait_s",
        "p50_total_s",
        "p95_total_s",
        "p99_total_s",
    }
    for lo_q, hi_q in pred.mc_quantile_spread.values():
        assert lo_q <= hi_q

    # 2. Long stationary M/M/1 (lambda=0.5, mu=1.0 -> E[W]=1.0, E[T]=2.0) and M/D/1 (lambda=0.5, D=1.0 -> E[W]=0.5, E[T]=1.5)
    n_long = 12_000
    rng_arr = random.Random(20261013)
    arr_t = 0.0
    arr_mm1: list[float] = []
    for _ in range(n_long):
        arr_t += rng_arr.expovariate(0.5)
        arr_mm1.append(arr_t)

    sim_mm1 = simulate_serial(arr_mm1, lambda _idx, r: r.expovariate(1.0), 20261014)
    steady_waits_mm1 = sim_mm1.waits[2_000:]
    steady_totals_mm1 = sim_mm1.responses[2_000:]
    se_w_mm1 = fx.batch_means_se(steady_waits_mm1, n_batches=25)
    se_t_mm1 = fx.batch_means_se(steady_totals_mm1, n_batches=25)
    assert abs((math.fsum(steady_waits_mm1) / len(steady_waits_mm1)) - fx.MM1_RHO05_MEAN_WAIT_S) <= 4.0 * se_w_mm1 + 0.02
    assert abs((math.fsum(steady_totals_mm1) / len(steady_totals_mm1)) - fx.MM1_RHO05_MEAN_TOTAL_S) <= 4.0 * se_t_mm1 + 0.02

    sim_md1 = simulate_serial(arr_mm1, lambda _idx, _r: 1.0, 20261015)
    steady_waits_md1 = sim_md1.waits[2_000:]
    se_w_md1 = fx.batch_means_se(steady_waits_md1, n_batches=25)
    assert abs((math.fsum(steady_waits_md1) / len(steady_waits_md1)) - 0.5) <= 4.0 * se_w_md1 + 0.02


def test_t9_q1_state_k1_equivalence_mm2_erlang_c_and_tie_breaking() -> None:
    import math

    import analysis.main.queue_models as qm
    import analysis.main.service_model as sm
    from tests.analysis import t9_fixtures as fx

    # 1. K=1 with state-independent kernel and identical seed matches simulate_serial path-by-path
    contract_k1 = StateSimulationContract(state_support_verified=True, max_supported_c_adm=1, max_supported_q_adm=50)
    rng_arr = random.Random(77)
    t_cur = 0.0
    arrs = []
    for _ in range(100):
        t_cur += rng_arr.expovariate(0.6)
        arrs.append(t_cur)
    s_serial = simulate_serial(arrs, lambda _i, r: r.expovariate(1.0), 999)
    s_state_k1 = simulate_state(arrs, lambda _i, _c, _q, r: r.expovariate(1.0), 1, 999, contract_k1)
    assert s_state_k1.waits == pytest.approx(s_serial.waits, abs=1e-12)
    assert s_state_k1.services == pytest.approx(s_serial.services, abs=1e-12)
    assert s_state_k1.departures == pytest.approx(s_serial.departures, abs=1e-12)
    assert s_state_k1.responses == pytest.approx(s_serial.responses, abs=1e-12)

    # 2. K=2 M/M/2 Erlang-C oracle (lambda=1.0, mu=1.0 -> E[W]=1/3, E[T]=4/3)
    contract_k2 = StateSimulationContract(state_support_verified=True, max_supported_c_adm=2, max_supported_q_adm=500)
    rng_mm2 = random.Random(20261016)
    t_mm2 = 0.0
    arrs_mm2 = []
    for _ in range(16_000):
        t_mm2 += rng_mm2.expovariate(1.0)
        arrs_mm2.append(t_mm2)
    sim_mm2 = simulate_state(arrs_mm2, lambda _i, _c, _q, r: r.expovariate(1.0), 2, 20261017, contract_k2)
    steady_w_mm2 = sim_mm2.waits[3_000:]
    se_mm2 = fx.batch_means_se(steady_w_mm2, n_batches=25)
    assert abs((math.fsum(steady_w_mm2) / len(steady_w_mm2)) - fx.MM2_RHO05_MEAN_WAIT_S) <= 4.0 * se_mm2 + 0.02

    # 3. Simultaneous arrival tie-breaking by (planned_offset_s, request_id)
    # Pass unsorted request_ids at identical offset t=0.0; req-a must be admitted before req-b
    sim_tie = simulate_state(
        [0.0, 0.0],
        lambda idx, _c, _q, _r: 2.0 if idx == 1 else 5.0,
        1,
        42,
        StateSimulationContract(state_support_verified=True, max_supported_c_adm=2),
        request_ids=["req-b", "req-a"],
    )
    # Index 1 ("req-a", service=2.0) admitted at t=0 -> wait=0.0, dep=2.0
    # Index 0 ("req-b", service=5.0) waits for req-a -> wait=2.0, dep=7.0
    assert sim_tie.waits[1] == pytest.approx(0.0)
    assert sim_tie.waits[0] == pytest.approx(2.0)
    assert sim_tie.departures[1] == pytest.approx(2.0)
    assert sim_tie.departures[0] == pytest.approx(7.0)

    # 4. Default QueuePolicy has q1_state_contract={"status": "UNSUPPORTED"} -> UNSUPPORTED_STATE_CONTRACT
    attempts = (
        qm.PlannedAttempt(
            attempt_index=0,
            request_id="req-0",
            phase="MEASUREMENT",
            planned_offset_s=0.0,
            input_tokens=128,
            output_max_tokens=32,
            task_class="SYNTHETIC_RETRIEVAL",
            generation_mode="FIXED_LENGTH",
        ),
    )
    scenario = qm.QueueScenario(
        run_id="e3-state-check",
        model_id="main7b",
        stage="E3",
        arrival_mode="POISSON_RHO",
        generation_mode="FIXED_LENGTH",
        rho_target=0.5,
        planned_rate_rps=2.0,
        schedule_sha256="b" * 64,
        arrival_source="FROZEN_CONCRETE_SCHEDULE",
        initial_condition="FINITE_WINDOW_EMPTY_START",
        warmup_attempts=(),
        measurement_attempts=attempts,
        initial_condition_evidence="DRAIN_VERIFIED",
    )
    default_pol = sm.QueuePolicy(final_schedule_sha256_by_run={"e3-state-check": "b" * 64})
    state_pred = qm.simulate_scenario_state(
        scenario,
        lambda _att, _c, _q, _rng: 1.0,
        policy=default_pol,
        deadlines_s=(1.0,),
    )
    assert state_pred.status == "UNSUPPORTED_STATE_CONTRACT"
    assert state_pred.mean_wait_s is None

    # 5. Exceeding max_supported_q_adm raises UnsupportedStateError
    narrow_q = StateSimulationContract(state_support_verified=True, max_supported_c_adm=2, max_supported_q_adm=0)
    with pytest.raises(UnsupportedStateError):
        simulate_state([0.0, 0.0, 0.0], lambda _i, _c, _q, _r: 1.0, 2, 11, narrow_q)


def test_q_adm_kernel_without_q_bound_is_refused() -> None:
    """WP5 F4/F12 (reviewer ruling 2026-12-07 C.3 a): a frozen kernel that reads Q_adm needs
    max_supported_q_adm; a FROZEN_WP5 contract without it would simulate q with no bound."""
    import analysis.main.queue_models as qm
    import analysis.main.service_model as sm

    att = qm.PlannedAttempt(attempt_index=0, request_id="req-0", phase="MEASUREMENT", planned_offset_s=0.0,
                            input_tokens=128, output_max_tokens=32, task_class="SYNTHETIC_RETRIEVAL",
                            generation_mode="FIXED_LENGTH")
    scenario = qm.QueueScenario(
        run_id="e3-q-bound", model_id="main7b", stage="E3", arrival_mode="POISSON_RHO",
        generation_mode="FIXED_LENGTH", rho_target=0.5, planned_rate_rps=2.0, schedule_sha256="b" * 64,
        arrival_source="FROZEN_CONCRETE_SCHEDULE", initial_condition="FINITE_WINDOW_EMPTY_START",
        warmup_attempts=(), measurement_attempts=(att,), initial_condition_evidence="DRAIN_VERIFIED")
    unbounded = sm.QueuePolicy(final_schedule_sha256_by_run={"e3-q-bound": "b" * 64}, mc_replications=2,
                               q1_state_contract={"status": "FROZEN_WP5", "K": 4, "max_supported_c_adm": 4})
    with pytest.raises(ValueError, match="max_supported_q_adm"):
        qm.simulate_scenario_state(scenario, lambda _a, _c, _q, _r: 1.0, policy=unbounded, deadlines_s=(1.0,),
                                   kernel_uses_q_adm=True)
    # A kernel without Q_adm keeps today's behaviour; so does a bounded contract.
    ok = qm.simulate_scenario_state(scenario, lambda _a, _c, _q, _r: 1.0, policy=unbounded, deadlines_s=(1.0,),
                                    kernel_uses_q_adm=False)
    assert ok.status == "SIMULATED"
    bounded = sm.QueuePolicy(final_schedule_sha256_by_run={"e3-q-bound": "b" * 64}, mc_replications=2,
                             q1_state_contract={"status": "FROZEN_WP5", "K": 4, "max_supported_c_adm": 4,
                                                "max_supported_q_adm": 6})
    assert qm.simulate_scenario_state(scenario, lambda _a, _c, _q, _r: 1.0, policy=bounded, deadlines_s=(1.0,),
                                      kernel_uses_q_adm=True).status == "SIMULATED"
