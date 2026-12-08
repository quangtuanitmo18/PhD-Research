"""Plan D Task 13: synthetic worlds W1-W3, the planning world WP and the missing D-G2 checks.

The other D-G2 rows exist and are cited, not duplicated: CTMC
(tests/analysis/test_queue_models_finite_window.py:234), Erlang C (:246), M/M/1 (:256), P-K (:263),
M3 K = 1 vs serial (tests/analysis/test_queue_models.py:40, :234;
tests/analysis/test_measurement_integrity_reproducers.py:514).

Batch plan A8 (record 1 of 2026-12-07 §8 last bullet; reviewer ruling 2026-12-08): WP's DEV cell list
carries the record 1 TRAIN cells (7B RHO020; 3B RHO020/040/085 and K12-3B), pinned here against the
configs of N1 (80db754).
"""

from __future__ import annotations

import math
import random
import statistics
from pathlib import Path

import pytest

from analysis.main.queue_models import (
    StateSimulationContract,
    lps_mean_T,
    lps_stationary,
    simulate_lps_once,
    simulate_state,
)
from analysis.rehearsal import worlds_v4 as wv

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def ref_worlds() -> dict[str, wv.World]:
    return wv.make_reference_worlds(moment_sample=200_000)


@pytest.fixture(scope="module")
def wp() -> wv.World:
    return wv.make_wp(ROOT)


def _batch_mean_se(values: list[float], batches: int = 20) -> tuple[float, float]:
    size = len(values) // batches
    means = [statistics.fmean(values[b * size:(b + 1) * size]) for b in range(batches)]
    return statistics.fmean(means), statistics.stdev(means) / math.sqrt(batches)


def test_m0_gives_mean_075M() -> None:
    assert abs(wv.expected_capped_fraction(wv.M0) - 0.75) < 1e-9
    rng = random.Random(7)
    reqs = [wv.draw_mix1(rng) for _ in range(200_000)]
    assert abs(statistics.fmean(r.output_tokens / r.max_tokens for r in reqs) - 0.75) < 0.005
    assert all(1 <= r.output_tokens <= r.max_tokens for r in reqs)


def test_tau_and_kappa() -> None:
    assert wv.tau(1) == pytest.approx(0.012)
    assert wv.tau(16) == pytest.approx(0.018)
    assert wv.KAPPA == pytest.approx((1 / 10_000) / 0.012)
    assert wv.W2_B3 == pytest.approx(math.log(1.5) / math.log(16))


def test_w1_is_birth_death_with_true_mu(ref_worlds: dict[str, wv.World]) -> None:
    w1 = ref_worlds["W1"]
    assert wv.true_mu(w1) is not None and wv.true_mu(ref_worlds["W2"]) is None
    rho, n = 0.75, 60_000
    run = w1.open_run(rho, n, seed=3)
    totals = run.totals[n // 10:]  # drop the empty-start transient
    mean_t, se = _batch_mean_se(totals)
    assert abs(mean_t - lps_mean_T(rho * w1.lambda_cap_rps, w1.mu)) < 2 * se


def test_w3_exponential_work_equals_w1(ref_worlds: dict[str, wv.World]) -> None:
    """D-G2: dynamic LPS with exponential work is the birth-death chain of W1."""
    w1, w3 = ref_worlds["W1"], ref_worlds["W3"]
    rho, n = 0.85, 60_000
    rng = random.Random(11)
    arrivals = wv.poisson_schedule(rng, rho * w1.lambda_cap_rps, n)
    reqs = w3.draw_requests(rng, n)
    works = [rng.expovariate(1.0 / w3.mean_work) for _ in range(n)]
    run = wv.simulate_k_slots(wv._Dynamic(wv.tau), reqs, works, random.Random(1), arrivals=arrivals)
    mean_t, se = _batch_mean_se(run.totals[n // 10:])
    assert abs(mean_t - lps_mean_T(rho * w1.lambda_cap_rps, w1.mu)) < 2 * se


def _time_average_in_system(arrival: list[float], finish: list[float], horizon: float) -> float:
    marks = sorted([(a, 1) for a in arrival] + [(f, -1) for f in finish])
    area, n, last = 0.0, 0, 0.0
    for t, d in marks:
        t = min(t, horizon)
        area += n * (t - last)
        last = t
        n += d
    return area / horizon


def test_little_law_on_world_simulators(ref_worlds: dict[str, wv.World], wp: wv.World) -> None:
    """D-G2 row "Little's law on every simulator": the time-average number in system over the whole
    path equals the arrival rate times the mean sojourn (a sample-path identity), for every world."""
    for world in (*ref_worlds.values(), wp):
        run = world.open_run(0.75, 3000, seed=5, record_events=True)
        horizon = max(run.finish)
        lhs = _time_average_in_system(run.arrival, run.finish, horizon)
        rhs = len(run.arrival) / horizon * statistics.fmean(run.totals)
        assert lhs == pytest.approx(rhs, rel=1e-9), world.name
        # the event list agrees with the times and with C_adm / Q_adm
        kinds = [e[1] for e in run.events]
        assert kinds.count(wv.QUEUED) == kinds.count(wv.FIRST_SCHEDULED) == kinds.count(wv.COMPLETED) == 3000
        assert max(run.c_adm) <= wv.K and min(run.c_adm) >= 1 and run.c_adm[0] == 1
        assert all(s > 0 for s in run.services) and all(w >= 0 for w in run.waits)


def test_little_law_simulate_lps_once_and_state() -> None:
    """D-G2 row "Little's law on every simulator" for the production simulators, 2 MC SE: lambda E[T]
    against the stationary mean number in system (L1 chain; M/M/K for simulate_state)."""
    mu = tuple(c / (wv.tau(c) * 600.0) for c in range(1, 17))
    lam = 0.8 * mu[-1]
    n = 60_000
    arrivals = wv.poisson_schedule(random.Random(21), lam, n)
    _, totals = simulate_lps_once(arrivals, mu, random.Random(22))
    mean_t, se = _batch_mean_se(totals[n // 10:])
    assert abs(lam * mean_t - lps_stationary(lam, mu).mean_in_system) < 2 * lam * se

    k, rate = 4, 1.0
    lam = 0.8 * k * rate
    arrivals = wv.poisson_schedule(random.Random(23), lam, n)
    sim = simulate_state(arrivals, lambda _i, _c, _q, r: r.expovariate(rate), k, 24,
                         StateSimulationContract(state_support_verified=True, max_supported_c_adm=k))
    mean_t, se = _batch_mean_se(sim.responses[n // 10:])
    mmk_mu = tuple(min(c, k) * rate for c in range(1, k + 1))
    assert abs(lam * mean_t - lps_stationary(lam, mmk_mu).mean_in_system) < 2 * lam * se


def test_closed_loop_never_queues_below_k(ref_worlds: dict[str, wv.World]) -> None:
    run = ref_worlds["W3"].closed_run(8, 2000, seed=9)
    assert max(run.c_adm) <= 8 and max(run.q_adm) == 0
    assert all(w == 0.0 for w in run.waits)


def test_w2_mean_service_at_c1(ref_worlds: dict[str, wv.World]) -> None:
    w2 = ref_worlds["W2"]
    run = w2.closed_run(1, 40_000, seed=4)
    assert statistics.fmean(run.services) == pytest.approx(wv.TAU1 * w2.mean_work, rel=0.02)


def test_wp_matches_planning_world_means(wp: wv.World) -> None:
    """WP against the signed planning output (s11-planning-full.json world.mu) within 1 %."""
    planned = wv.read_planning_full(ROOT)["world"]
    assert len(wp.mu) == 16
    for got, want in zip(wp.mu, planned["mu"], strict=True):
        assert got == pytest.approx(want, rel=0.01)
    assert wp.lambda_cap_rps == pytest.approx(planned["lambda_cap_rps"], rel=0.01)
    assert wp.mean_work == pytest.approx(planned["E_work_tokens"], rel=0.01)
    assert len(wp.marks) == planned["rows"]


def test_wp_calibration_digest_is_pinned(tmp_path: Path) -> None:
    target = tmp_path / wv.WP_CAL_PATH
    target.parent.mkdir(parents=True)
    target.write_text('{"rows": [[64, 10]]}', encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256"):
        wv.load_wp_calibration(tmp_path)


def test_wp_dev_runs_follow_the_record1_configs() -> None:
    """WP's DEV cells = the NATURAL_EOS TRAIN runs of the v4 DEV and DEV-3B configs plus the 9 OPEN-DEV
    SELECTION runs (record 1 of 2026-12-07 §1, §4, §5, §7; configs N1 80db754)."""
    from paper1.nvidia_contract import expand_runs, load_campaign

    want = set()
    for name in ("nvidia-campaign-v4-dev.toml", "nvidia-campaign-v4-dev-3b.toml"):
        for plan in expand_runs(load_campaign(ROOT / "configs" / name)):
            if plan.generation_mode.value != "NATURAL_EOS":
                continue
            split = plan.split.value
            if split == "SELECTION" and plan.stage != "OPEN-DEV":
                continue
            closed = None if plan.rho_nominal is not None else int(plan.client_concurrency)
            rho = None if plan.rho_nominal is None else round(float(plan.rho_nominal), 6)
            want.add((plan.model_id, plan.stage, plan.cell_id, split, plan.replicate_seed,
                      plan.completion_target, rho, closed))
    got = {(r.model_id, r.stage, r.cell_id, r.split, r.seed, r.n, None if r.rho is None else round(r.rho, 6),
            r.closed_k) for r in wv.WP_DEV_RUNS}
    assert got == want
    new_cells = {("main7b", "RHO020"), ("external3b", "RHO020"), ("external3b", "RHO040"),
                 ("external3b", "RHO085"), ("external3b", "K12")}
    assert new_cells <= {(r.model_id, r.cell_id) for r in wv.WP_DEV_RUNS}


def test_dev_rows_fields(wp: wv.World) -> None:
    run = next(r for r in wv.WP_DEV_RUNS if r.cell_id == "RHO020" and r.model_id == "main7b")
    rows = wv.dev_rows(wp, run, replication=0)
    assert len(rows) == run.n
    assert {r["split"] for r in rows} == {"TRAIN"} and {r["rho_target"] for r in rows} == {0.20}
    assert rows[0]["c_adm"] == 1 and all(r["service_s"] > 0 for r in rows)
    assert rows == wv.dev_rows(wp, run, replication=0)  # deterministic
