"""Reviewer ruling 2026-12-08 Q14: the FINAL M3-online (Q1-state) kernel passes the scenario's
rho_target to a *_rho winner, with the clamp stored on the frozen ServiceModel (Q13 option A).

``evaluate_final_v4`` (Plan D Task 10) is not built yet; the FINAL M3-online prediction of the
current chain is the Q1-state kernel of ``evaluate_final``, now ``evaluate.q1_state_kernel``.
Synthetic rows only.
"""

from __future__ import annotations

import math
import random

import pytest

import analysis.main.service_model as sm
from analysis.main import evaluate
from analysis.main.length_model import fit_length, v4_contract
from analysis.main.queue_models import PlannedAttempt, QueueScenario, simulate_scenario_state

LOADS = (0.20, 0.40, 0.60, 0.75, 0.85, 0.92)


def _rows(seed: int = 7, rho_effect: float = 0.6) -> list[dict]:
    rng = random.Random(seed)
    rows = []
    for r in range(12):
        rho = LOADS[r % len(LOADS)]
        for idx in range(60):
            lin, n, c = rng.choice((50, 200, 800)), rng.randint(5, 60), rng.choice((1, 4, 16))
            eta = -3.0 + 0.1 * math.log1p(lin) + 0.9 * math.log1p(n) + 0.3 * math.log(c) + rho_effect * math.log(rho)
            rows.append({"split": "TRAIN", "run_id": f"r{r}", "request_id": f"r{r}-{idx}", "input_tokens": lin,
                         "output_tokens": n, "output_max_tokens": 64, "c_adm": c, "q_adm": 0,
                         "service_s": math.exp(eta + 0.2 * rng.gauss(0.0, 1.0)), "generation_mode": "NATURAL_EOS",
                         "rho_target": rho, "model_id": "main7b"})
    return rows


@pytest.fixture(scope="module")
def models():
    cfg = v4_contract()
    train = _rows()
    return sm.fit_service(train, "lognormal_rho", cfg), sm.fit_service(train, "lognormal", cfg), fit_length(train, cfg)


def _att(i: int, offset: float = 0.0) -> PlannedAttempt:
    return PlannedAttempt(attempt_index=i, request_id=f"run-measurement-{i:05d}", phase="MEASUREMENT",
                          planned_offset_s=offset, input_tokens=200, output_max_tokens=64,
                          task_class="SYNTHETIC_RETRIEVAL", generation_mode="NATURAL_EOS")


def test_rho_winner_kernel_draws_at_the_scenario_load(models):
    rho_model, _plain, lm = models
    assert rho_model.rho_nom_clamp == (0.20, 0.92)
    att = _att(0)
    x = {"input_tokens": 200, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "NATURAL_EOS"}
    # the kernel without the load (what the FINAL state kernel built before Q14) cannot predict
    with pytest.raises(ValueError, match="rho_target"):
        sm.sample_online_service(rho_model, lm, x, {"c_adm": 4, "q_adm": 0}, 64, random.Random(1))
    for rho in (0.40, 0.92, 0.99):  # 0.99 is clamped to 0.92 by the stored interval
        k = evaluate.q1_state_kernel(rho_model, lm, rho_target=rho)
        for seed in range(50):
            want = sm.sample_online_service(rho_model, lm, {**x, "rho_target": rho}, {"c_adm": 4, "q_adm": 0},
                                            64, random.Random(seed))[1]
            assert k(att, 4, 0, random.Random(seed)) == want
    lo = evaluate.q1_state_kernel(rho_model, lm, rho_target=0.40)(att, 4, 0, random.Random(3))
    hi = evaluate.q1_state_kernel(rho_model, lm, rho_target=0.92)(att, 4, 0, random.Random(3))
    hi_clamped = evaluate.q1_state_kernel(rho_model, lm, rho_target=0.99)(att, 4, 0, random.Random(3))
    assert lo != hi and hi == hi_clamped


def test_non_rho_kernel_unchanged(models):
    _rho, plain, lm = models
    x = {"input_tokens": 200, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "NATURAL_EOS"}
    for rho in (None, 0.40, 0.92):
        k = evaluate.q1_state_kernel(plain, lm, rho_target=rho)
        for seed in range(50):
            assert k(_att(0), 16, 2, random.Random(seed)) == sm.sample_online_service(
                plain, lm, x, {"c_adm": 16, "q_adm": 2}, 64, random.Random(seed))[1]


def _scenario(rho: float) -> QueueScenario:
    atts = tuple(_att(i, 0.05 * i) for i in range(40))
    return QueueScenario(run_id=f"final-rho{rho:.2f}", model_id="main7b", stage="E3", arrival_mode="POISSON_RHO",
                         generation_mode="NATURAL_EOS", rho_target=rho, planned_rate_rps=20.0,
                         schedule_sha256="0" * 64, arrival_source="FROZEN_CONCRETE_SCHEDULE",
                         initial_condition="EMPTY", warmup_attempts=(), measurement_attempts=atts,
                         initial_condition_evidence="DRAIN_VERIFIED")


def test_rho_winner_predicts_on_final_scenarios_at_two_loads(models):
    rho_model, _plain, lm = models
    policy = sm.QueuePolicy(mc_replications=5,
                            q1_state_contract={"status": "FROZEN_WP5", "K": 16, "max_supported_c_adm": 16})
    means = {}
    for rho in (0.40, 0.92):
        sc = _scenario(rho)
        pred = simulate_scenario_state(sc, evaluate.q1_state_kernel(rho_model, lm, rho_target=sc.rho_target),
                                       policy=policy, deadlines_s=(1.0,))
        assert pred.status == "SIMULATED", pred
        means[rho] = pred.mean_total_s
    assert all(math.isfinite(v) and v > 0 for v in means.values())
    assert means[0.92] > means[0.40]  # rho_effect > 0: a higher planned load gives longer service
