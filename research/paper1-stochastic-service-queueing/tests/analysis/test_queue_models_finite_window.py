"""v4 S4 (finite window): L1 / L1-const simulator and per-replication scoring (DR-2 sections 2.3, 3, 6).

Statistical checks use fixed seeds, so they are deterministic. DR-2 section 8 states the
verification criterion as two Monte Carlo standard errors per check; the formal D-G2 run belongs
to the W1-W3 verification suite (spec S11). These unit tests guard against bias, and with about
ten partly correlated comparisons a 2 SE bound would fail by chance in a large share of seed
choices, so they use 3 SE. Observed on 2026-11-15 with the seeds below: every comparison is within
2 SE except the three L1-const ones, which share the same 40 paths (z = -1.8, -1.7, +2.3); on 640
further independent paths the same three give z = +0.4, -0.7, +0.4, i.e. no bias.
"""

from __future__ import annotations

import math
import random

import pytest

from analysis.main import queue_models as qm
from analysis.main import service_model as sm
from analysis.main.uncertainty import hyndman_fan_type7_quantile

MU = (1.0, 1.8, 2.4, 2.8)


def _scenario(
    offsets: list[float],
    *,
    run_id: str = "e3-lps",
    arrival_mode: str = "POISSON_RHO",
    evidence: str = "DRAIN_VERIFIED",
) -> qm.QueueScenario:
    attempts = tuple(
        qm.PlannedAttempt(
            attempt_index=i,
            request_id=f"{run_id}-measurement-{i:06d}",
            phase="MEASUREMENT",
            planned_offset_s=offset,
            input_tokens=256,
            output_max_tokens=128,
            task_class="MIX1",
            generation_mode="NATURAL_EOS",
        )
        for i, offset in enumerate(offsets)
    )
    return qm.QueueScenario(
        run_id=run_id,
        model_id="main7b",
        stage="E3",
        arrival_mode=arrival_mode,
        generation_mode="NATURAL_EOS",
        rho_target=0.5,
        planned_rate_rps=1.4,
        schedule_sha256="a" * 64,
        arrival_source="FROZEN_CONCRETE_SCHEDULE",
        initial_condition="FINITE_WINDOW_EMPTY_START",
        warmup_attempts=(),
        measurement_attempts=attempts,
        initial_condition_evidence=evidence,
    )


def _policy(run_id: str, replications: int) -> sm.QueuePolicy:
    return sm.QueuePolicy(
        mc_replications=replications,
        base_seed=20261013,
        final_schedule_sha256_by_run={run_id: "a" * 64},
    )


def _poisson_offsets(rate: float, n: int, seed: int) -> list[float]:
    rng = random.Random(seed)
    t = 0.0
    out = []
    for _ in range(n):
        t += rng.expovariate(rate)
        out.append(t)
    return out


def test_run_metrics_by_hand() -> None:
    m = qm.run_metrics(
        [1.0, 2.0, 3.0, 4.0],
        n_attempts=5,
        deadlines_s=(2.5,),
        waits_s=[0.0, 0.5, 1.0, 1.5],
        services_s=[1.0, 1.5, 2.0, 2.5],
    )
    assert m["n_attempts"] == 5 and m["n_completed"] == 4
    assert m["mean_total_s"] == pytest.approx(2.5)
    assert m["p95_total_s"] == pytest.approx(3.85)  # HF7: 3 + 0.85 * (4 - 3)
    assert m["p99_total_s"] == pytest.approx(3.97)
    assert m["mean_wait_s"] == pytest.approx(0.75)
    assert m["mean_service_s"] == pytest.approx(1.75)
    assert m["deadline_prob"] == {"2.5": pytest.approx(2 / 5)}  # attempts in the denominator
    assert m["unresolved_share"] == pytest.approx(1 / 5)

    # A total above the timeout is unresolved: out of the quantiles, and a miss.
    t = qm.run_metrics([1.0, 2.0, 3.0, 400.0], deadlines_s=(500.0,), timeout_s=300.0)
    assert t["n_completed"] == 3
    assert t["mean_total_s"] == pytest.approx(2.0)
    assert t["p99_total_s"] == pytest.approx(hyndman_fan_type7_quantile([1.0, 2.0, 3.0], 0.99))
    assert t["deadline_prob"] == {"500": pytest.approx(3 / 4)}
    assert t["unresolved_share"] == pytest.approx(1 / 4)

    empty = qm.run_metrics([400.0], timeout_s=300.0, deadlines_s=(1.0,))
    assert empty["mean_total_s"] is None and empty["p99_total_s"] is None
    assert empty["deadline_prob"] == {"1": 0.0}

    for bad in ({"totals_s": [1.0], "n_attempts": 0}, {"totals_s": [1.0, 2.0], "n_attempts": 1},
                {"totals_s": [float("nan")]}, {"totals_s": [-1.0]},
                {"totals_s": [1.0], "waits_s": [0.0, 0.0]}, {"totals_s": [1.0], "timeout_s": 0.0}):
        with pytest.raises(ValueError):
            qm.run_metrics(**bad)  # type: ignore[arg-type]


def test_point_prediction_is_the_mean_of_per_replication_metrics() -> None:
    reps = [
        qm.run_metrics([1.0, 2.0, 3.0], deadlines_s=(2.0,), waits_s=[0, 0, 0], services_s=[1, 2, 3]),
        qm.run_metrics([2.0, 4.0, 9.0], deadlines_s=(2.0,), waits_s=[0, 1, 2], services_s=[2, 3, 7]),
        qm.run_metrics([1.0, 1.0, 1.0], deadlines_s=(2.0,), waits_s=[0, 0, 0], services_s=[1, 1, 1]),
    ]
    means, mc_se, prob, prob_se = qm.summarise_replications(reps)
    p99 = [hyndman_fan_type7_quantile(x, 0.99) for x in ([1.0, 2.0, 3.0], [2.0, 4.0, 9.0], [1.0, 1.0, 1.0])]
    assert means["p99_total_s"] == pytest.approx(sum(p99) / 3)
    assert means["mean_total_s"] == pytest.approx((2.0 + 5.0 + 1.0) / 3)
    assert prob == {"2": pytest.approx((2 / 3 + 1 / 3 + 1.0) / 3)}
    sd = math.sqrt(sum((v - sum(p99) / 3) ** 2 for v in p99) / 2)
    assert mc_se["p99_total_s"] == pytest.approx(sd / math.sqrt(3))
    assert prob_se["2"] > 0.0
    # The pooled inverse-ECDF p99 of the same nine values is 9.0: a different number.
    assert means["p99_total_s"] < 9.0


def test_legacy_simulators_report_per_replication_predictions_and_pooled_diagnostics() -> None:
    offsets = [0.5 * i for i in range(60)]
    scenario = _scenario(offsets, run_id="e3-serial")
    policy = _policy("e3-serial", 5)

    def sampler(_att: qm.PlannedAttempt, rng: random.Random) -> float:
        return rng.expovariate(2.5)

    pred = qm.simulate_scenario_serial(scenario, sampler, policy=policy, deadlines_s=(1.0,))
    assert pred.status == "SIMULATED"
    assert pred.prediction_rule == qm.PREDICTION_RULE_PER_REPLICATION
    assert pred.replications == 5 and pred.unresolved_share == 0.0

    # Recompute independently: same seeds, Lindley recursion, HF7 per replication.
    per_rep_p99, per_rep_mean, per_rep_hit = [], [], []
    for rep in range(5):
        rng = random.Random(
            qm.derive_replication_seed(policy.base_seed, "e3-serial", "main7b", "Q1-serial", rep)
        )
        free_at, totals = 0.0, []
        for arrival in offsets:
            start = max(arrival, free_at)
            service = rng.expovariate(2.5)
            free_at = start + service
            totals.append(free_at - arrival)
        per_rep_p99.append(hyndman_fan_type7_quantile(totals, 0.99))
        per_rep_mean.append(sum(totals) / len(totals))
        per_rep_hit.append(sum(1 for t in totals if t <= 1.0) / len(totals))
    assert pred.p99_total_s == pytest.approx(sum(per_rep_p99) / 5, rel=1e-12)
    assert pred.mean_total_s == pytest.approx(sum(per_rep_mean) / 5, rel=1e-12)
    assert pred.miss_prob_by_deadline["1"] == pytest.approx(1.0 - sum(per_rep_hit) / 5, abs=1e-12)
    pooled = pred.diagnostics["pooled_replication_quantiles"]
    assert pooled["estimator"] == "INVERSE_ECDF_OF_POOLED_REPLICATIONS"  # type: ignore[index]
    assert pooled["p99_total_s"] != pred.p99_total_s  # type: ignore[index]
    assert set(pred.mc_se_by_metric) >= {"mean_total_s", "p95_total_s", "p99_total_s", "deadline_prob_1"}
    payload = pred.to_payload()
    assert payload["prediction_rule"] == qm.PREDICTION_RULE_PER_REPLICATION
    assert "pooled_replication_quantiles" in payload["diagnostics"]  # type: ignore[operator]

    # R6.4: a total above the timeout is unresolved and a miss.
    slow = qm.simulate_scenario_serial(
        scenario, lambda _a, _r: 50.0, policy=policy, deadlines_s=(1e6,), timeout_s=300.0
    )
    assert 0.0 < slow.unresolved_share < 1.0  # type: ignore[operator]
    assert slow.miss_prob_by_deadline["1e+06"] == pytest.approx(slow.unresolved_share)


def test_lps_path_is_deterministic_and_conserves_requests() -> None:
    offsets = _poisson_offsets(1.4, 400, seed=3)
    w1, t1 = qm.simulate_lps_once(offsets, MU, random.Random(7))
    w2, t2 = qm.simulate_lps_once(offsets, MU, random.Random(7))
    assert (w1, t1) == (w2, t2)
    assert all(t > 0.0 for t in t1) and all(0.0 <= w < t for w, t in zip(w1, t1, strict=True))
    _, t3 = qm.simulate_lps_once(offsets, MU, random.Random(8))
    assert t3 != t1
    with pytest.raises(ValueError):
        qm.simulate_lps_once([1.0, 0.5], MU, random.Random(1))
    with pytest.raises(ValueError):
        qm.simulate_lps_once([1.0], (1.0, 0.0), random.Random(1))


N_PATHS = 40
N_ARRIVALS = 6000


def _independent_paths(
    rates: tuple[float, ...], lam: float, deadline: float
) -> dict[str, tuple[float, float]]:
    """Mean and standard error over independent (schedule, service) paths of the LPS chain."""
    rows = []
    for path in range(N_PATHS):
        offsets = _poisson_offsets(lam, N_ARRIVALS, seed=20261114 + path)
        waits, totals = qm.simulate_lps_once(offsets, rates, random.Random(977 + path))
        services = [t - w for t, w in zip(totals, waits, strict=True)]
        m = qm.run_metrics(totals, deadlines_s=(deadline,), waits_s=waits, services_s=services)
        rows.append(
            {
                "mean_total_s": m["mean_total_s"],
                "mean_wait_s": m["mean_wait_s"],
                "mean_service_s": m["mean_service_s"],
                "hit": next(iter(m["deadline_prob"].values())),  # type: ignore[union-attr]
            }
        )
    out = {}
    for key in rows[0]:
        values = [float(r[key]) for r in rows]  # type: ignore[arg-type]
        mean = sum(values) / len(values)
        sd = math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))
        out[key] = (mean, sd / math.sqrt(len(values)))
    return out


SE_BOUND = 3.0


def _within_bound(estimate: tuple[float, float], exact: float) -> bool:
    return abs(estimate[0] - exact) <= SE_BOUND * estimate[1]


def test_exponential_simulation_agrees_with_the_ctmc_on_a_long_horizon() -> None:
    lam, d = 1.4, 3.0
    sim = _independent_paths(MU, lam, d)
    st = qm.lps_stationary(lam, MU)
    assert _within_bound(sim["mean_total_s"], st.mean_total_s)
    assert _within_bound(sim["mean_wait_s"], st.mean_wait_s)
    assert _within_bound(sim["hit"], qm.lps_sojourn_cdf((d,), lam, MU).cdf[0])
    # Little's law: E[n] = lam * E[T].
    mean_t, se_t = sim["mean_total_s"]
    assert abs(lam * mean_t - st.mean_in_system) <= SE_BOUND * lam * se_t


def test_l1_const_simulation_is_erlang_c() -> None:
    lam, d = 1.4, 3.0
    k, mu_server = len(MU), MU[-1] / len(MU)
    sim = _independent_paths(qm.l1_const_rates(MU[-1], k), lam, d)
    c = qm.erlang_c(k, lam / mu_server)
    assert _within_bound(sim["mean_wait_s"], c / (k * mu_server - lam))
    assert _within_bound(sim["mean_service_s"], 1.0 / mu_server)
    assert _within_bound(sim["hit"], qm.mmk_sojourn_cdf(d, lam, mu_server, k))


def test_l1_with_one_slot_is_mm1() -> None:
    lam, mu = 0.6, 1.0
    sim = _independent_paths((mu,), lam, 2.0)
    assert _within_bound(sim["mean_total_s"], 1.0 / (mu - lam))
    assert _within_bound(sim["hit"], 1.0 - math.exp(-(mu - lam) * 2.0))


def test_serial_simulation_agrees_with_pollaczek_khinchine() -> None:
    lam, rate = 0.6, 1.0
    waits = []
    for path in range(N_PATHS):
        run_id = f"e3-pk-{path}"
        scenario = _scenario(_poisson_offsets(lam, N_ARRIVALS, seed=20261114 + path), run_id=run_id)
        pred = qm.simulate_scenario_serial(
            scenario, lambda _a, rng: rng.expovariate(rate), policy=_policy(run_id, 1)
        )
        waits.append(float(pred.mean_wait_s))  # type: ignore[arg-type]
    mean = sum(waits) / len(waits)
    se = math.sqrt(sum((w - mean) ** 2 for w in waits) / (len(waits) - 1) / len(waits))
    assert abs(mean - qm.mg1_mean(lam, 1.0 / rate, 2.0 / rate**2)) <= SE_BOUND * se


def test_l1_const_scenario_uses_only_mu_k_and_differs_from_l1() -> None:
    offsets = _poisson_offsets(1.4, 800, seed=5)
    policy = _policy("e3-l1c", 6)
    scenario = _scenario(offsets, run_id="e3-l1c")
    const = qm.simulate_scenario_lps(scenario, MU, policy=policy, queue_model="L1-const")
    other = qm.simulate_scenario_lps(
        scenario, (9.0, 9.0, 9.0, MU[-1]), policy=policy, queue_model="L1-const"
    )
    l1 = qm.simulate_scenario_lps(scenario, MU, policy=policy, queue_model="L1")
    assert const.status == "SIMULATED" and const.replications == 6
    assert const.prediction_rule == qm.PREDICTION_RULE_PER_REPLICATION and const.diagnostics == {}
    assert other.mean_total_s == const.mean_total_s  # rates below K do not enter L1-const
    assert l1.mean_total_s != const.mean_total_s
    assert l1.mean_total_s == pytest.approx(l1.mean_wait_s + l1.mean_service_s, rel=1e-12)


def test_lps_scenario_gives_no_number_without_a_supported_window() -> None:
    offsets = [0.5 * i for i in range(20)]
    policy = _policy("e3-lps", 3)
    undrained = qm.simulate_scenario_lps(
        _scenario(offsets, evidence="DRAIN_EVIDENCE_MISSING"), MU, policy=policy
    )
    assert undrained.status == qm.UNSUPPORTED_INITIAL_CONDITION
    assert undrained.mean_total_s is None and undrained.p99_total_s is None
    assert undrained.miss_prob_by_deadline == {} and undrained.replications == 0
    closed = qm.simulate_scenario_lps(
        _scenario(offsets, arrival_mode="CLOSED_LOOP"), MU, policy=policy, queue_model="L1-const"
    )
    assert closed.status == "NOT_APPLICABLE" and closed.mean_total_s is None
    with pytest.raises(ValueError):
        qm.simulate_scenario_lps(_scenario(offsets), MU, policy=policy, queue_model="Q1-state")
    with pytest.raises(ValueError):
        qm.simulate_scenario_lps(_scenario(offsets), (), policy=policy)
    ok = qm.simulate_scenario_lps(_scenario(offsets), MU, policy=policy, deadlines_s=(1.0,))
    again = qm.simulate_scenario_lps(_scenario(offsets), MU, policy=policy, deadlines_s=(1.0,))
    assert ok.status == "SIMULATED" and ok == again
