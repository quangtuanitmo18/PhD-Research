"""F8 (c1): the common-random-number alignment of M3-oracle with M3-online (DR-2 R4.5; reviewer ruling
2026-12-08 (fourth) Q32 (c) point 1).

Property: when M3-oracle is given, for every attempt, exactly the N that M3-online drew, each attempt's
S equals M3-online's S exactly. Checked through ``pipeline_v4._predict`` (the production kernels, the
production ``simulate_scenario_state``) for the three base families and their ``_rho`` forms, with
NATURAL_EOS and FIXED_LENGTH attempts and a queue that builds up (admission states above 1). It relies
on what the reviewer read in the code: FCFS admission in arrival order, and a number of uniforms per S
draw that does not depend on N (lognormvariate / weibullvariate parameter-free; gammavariate's shape
1/sigma^2 is a model constant). Synthetic rows and scenarios only; no FINAL data.
"""

from __future__ import annotations

import math
import random
from types import SimpleNamespace

import pytest

import analysis.main.service_model as sm
from analysis.main import evaluate
from analysis.main import pipeline_v4 as pv4
from analysis.main.length_model import fit_length, v4_contract
from analysis.main.queue_models import PlannedAttempt, QueueScenario

LOADS = (0.20, 0.40, 0.75, 0.92)
CONTRACT = {"status": "FROZEN_WP5", "K": 4, "max_supported_c_adm": 16, "max_supported_q_adm": None,
            "contract_sha256": "a" * 64}
FAMILIES = ("lognormal", "lognormal_rho", "gamma", "gamma_rho", "weibull", "weibull_rho")


def _rows(seed: int) -> list[dict]:
    rng = random.Random(seed)
    out = []
    for r in range(8):
        rho = LOADS[r % len(LOADS)]
        for i in range(40):
            lin, n, c = rng.choice((50, 200)), rng.randint(2, 12), rng.choice((1, 2, 3, 4))
            eta = -3.0 + 0.1 * math.log1p(lin) + 0.9 * math.log1p(n) + 0.3 * math.log(c) + 0.6 * math.log(rho)
            out.append({"split": "TRAIN", "run_id": f"TRAIN-{r}", "request_id": f"TRAIN-{r}-{i}",
                        "input_tokens": lin, "output_tokens": n, "output_max_tokens": 12, "c_adm": c, "q_adm": 0,
                        "service_s": math.exp(eta + 0.25 * rng.gauss(0.0, 1.0)), "generation_mode": "NATURAL_EOS",
                        "task_class": "SYNTHETIC_RETRIEVAL", "rho_target": rho, "model_id": "main7b",
                        "stage": "OPEN-DEV"})
    return out


@pytest.fixture(scope="module")
def fitted():
    train = _rows(7)
    cfg = v4_contract()
    lm = fit_length(train, cfg)
    return lm, {fam: sm.fit_service(train, fam, cfg) for fam in FAMILIES}


def _scenario(oracle: dict[str, int] | None = None) -> QueueScenario:
    rng = random.Random(3)
    atts, t = [], 0.0
    for i in range(60):
        t += rng.expovariate(9.0)  # arrivals faster than service: the queue builds up
        rid = f"run-measurement-{i:05d}"
        gm = "FIXED_LENGTH" if i % 7 == 3 else "NATURAL_EOS"
        atts.append(PlannedAttempt(attempt_index=i, request_id=rid, phase="MEASUREMENT", planned_offset_s=t,
                                   input_tokens=rng.choice((50, 200)), output_max_tokens=12,
                                   task_class="SYNTHETIC_RETRIEVAL", generation_mode=gm,
                                   oracle_output_tokens=None if oracle is None else oracle[rid]))
    return QueueScenario(run_id="final-e3-s11", model_id="main7b", stage="E3", arrival_mode="POISSON_RHO",
                         generation_mode="NATURAL_EOS", rho_target=0.85, planned_rate_rps=9.0,
                         schedule_sha256="0" * 64, arrival_source="FROZEN_CONCRETE_SCHEDULE",
                         initial_condition="FINITE_WINDOW_EMPTY_START", warmup_attempts=(),
                         measurement_attempts=tuple(atts), initial_condition_evidence="DRAIN_VERIFIED")


@pytest.mark.parametrize("family", FAMILIES)
def test_oracle_given_online_n_reproduces_online_s_per_attempt(family, fitted, monkeypatch):
    lm, models = fitted
    log: list[tuple[str, str, int, int, float]] = []

    class Recording(evaluate.CachedServiceSampler):
        last_n = -1

        def _spec(self, lin, tc, gm, c_adm, q_adm, n_tok):
            Recording.last_n = n_tok
            return super()._spec(lin, tc, gm, c_adm, q_adm, n_tok)

        def online(self, att, c_adm, q_adm, rng):
            s = super().online(att, c_adm, q_adm, rng)
            log.append(("online", att.request_id, Recording.last_n, c_adm, s))
            return s

        def oracle(self, att, c_adm, q_adm, rng, n_real):
            s = super().oracle(att, c_adm, q_adm, rng, n_real)
            log.append(("oracle", att.request_id, int(n_real), c_adm, s))
            return s

    monkeypatch.setattr(evaluate, "CachedServiceSampler", Recording)
    manifest = SimpleNamespace(service_model=models[family], length_model=lm)
    policy = sm.QueuePolicy(mc_replications=1, q1_state_contract=CONTRACT)  # one replication: one N per attempt
    online = pv4._predict(_scenario(), manifest, policy, model="M3-online", mu=None, deadlines_s=(1.0,),
                          timeout_s=300.0, emp_pmf=None)
    assert online.status == "SIMULATED", online.reason
    on = {rid: (n, c, s) for kind, rid, n, c, s in log if kind == "online"}
    assert len(on) == 60 and max(c for _n, c, _s in on.values()) > 1  # every attempt drawn; states above 1
    log.clear()
    oracle_sc = _scenario({rid: n for rid, (n, _c, _s) in on.items()})
    oracle = pv4._predict(oracle_sc, manifest, policy, model="M3-oracle", mu=None, deadlines_s=(1.0,),
                          timeout_s=300.0, emp_pmf=None)
    assert oracle.status == "SIMULATED" and oracle.diagnostics["oracle_fallback_attempts"] == 0
    orc = {rid: (n, c, s) for kind, rid, n, c, s in log if kind == "oracle"}
    assert not [e for e in log if e[0] == "online"]  # no fallback draw
    assert set(orc) == set(on)
    for rid, (n, c, s) in on.items():
        assert orc[rid] == (n, c, s), rid  # same N, same admission state, the same S bit for bit
    assert oracle.mean_total_s == online.mean_total_s and oracle.p99_total_s == online.p99_total_s
