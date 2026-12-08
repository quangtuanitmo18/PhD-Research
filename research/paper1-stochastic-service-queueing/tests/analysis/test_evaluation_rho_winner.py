"""Plan D Task 3: rho_nom through every winner-model evaluation in ``evaluate.py`` (Category A, defect
against signed DR-2 R4.4; record 1 §5b per-model clamp stored on the ServiceModel, reviewer ruling
2026-12-08 Q13 option A; reviewer ruling 2026-12-08 (second) Q27).

A *_rho winner gets the run's planned ``rho_target`` at every prediction and cache key of the
FINAL loops, the online-CRPS prefill, the SELECTION coverage caches and the G5 (Q1-state) sampler;
a *_rho winner without ``rho_target`` is refused, never defaulted. Non-rho families get exactly the
x and the cache keys they had before. Synthetic rows only; no FINAL data is read.
"""

from __future__ import annotations

import math
import random

import pytest

import analysis.main.probability_scores as ps
import analysis.main.service_model as sm
from analysis.main import evaluate
from analysis.main.length_model import fit_length, v4_contract
from analysis.main.queue_models import PlannedAttempt
from tests.analysis.t8_fixtures import make_t8_freeze_context

LOADS = (0.20, 0.40, 0.75, 0.92)
X = {"input_tokens": 200, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "NATURAL_EOS"}


def _rows(split: str, seed: int) -> list[dict]:
    rng = random.Random(seed)
    out = []
    for r in range(8):
        rho = LOADS[r % len(LOADS)]
        for i in range(30):
            lin, n, c = rng.choice((50, 200)), rng.randint(3, 8), rng.choice((1, 2, 4))
            eta = -3.0 + 0.1 * math.log1p(lin) + 0.9 * math.log1p(n) + 0.3 * math.log(c) + 0.6 * math.log(rho)
            out.append({"split": split, "run_id": f"{split}-{r}", "request_id": f"{split}-{r}-{i}",
                        "input_tokens": lin, "output_tokens": n, "output_max_tokens": 8, "c_adm": c, "q_adm": 0,
                        "service_s": math.exp(eta + 0.2 * rng.gauss(0.0, 1.0)), "generation_mode": "NATURAL_EOS",
                        "task_class": "SYNTHETIC_RETRIEVAL", "rho_target": rho, "model_id": "main7b"})
    return out


@pytest.fixture(autouse=True)
def _serial_crps(monkeypatch):
    monkeypatch.delenv(ps.CRPS_WORKERS_ENV, raising=False)
    monkeypatch.delenv(ps.CRPS_CACHE_DIR_ENV, raising=False)


@pytest.fixture(scope="module")
def world():
    train, sel = _rows("TRAIN", 1), _rows("SELECTION", 2)
    cfg = v4_contract()
    lm = fit_length(train, cfg)
    rep = sm.select_service_family(train, sel, families=("lognormal_rho",), contract=cfg, length_model=lm,
                                   train_rho=train)
    ctx = make_t8_freeze_context(train, sel, service_contract=cfg, length_contract=cfg)
    man = sm.freeze_models({"length": lm, "service": rep.winning_model}, rep, freeze_context=ctx,
                           train_rho_rows=train)
    plain = sm.fit_service(train, "lognormal", cfg)
    return man, plain, lm


def _final_bundle(rho: float) -> dict:
    recs = [{"wait_s": 0.0, "service_s": 0.05 + 0.01 * i, "input_tokens": 200, "output_tokens": 5,
             "output_max_tokens": 8, "c_adm": 1 + i % 2, "q_adm": 0, "generation_mode": "NATURAL_EOS",
             "task_class": "SYNTHETIC_RETRIEVAL", "completed": True, "request_id": f"q{i}", "arrival_s": float(i)}
            for i in range(6)]
    return {"run_id": f"run-{round(rho * 100):03d}", "stage": "E3", "split": "FINAL", "rho_target": rho,
            "records": recs}


def _att(gm: str = "NATURAL_EOS") -> PlannedAttempt:
    return PlannedAttempt(attempt_index=0, request_id="r-measurement-00000", phase="MEASUREMENT",
                          planned_offset_s=0.0, input_tokens=200, output_max_tokens=8,
                          task_class="SYNTHETIC_RETRIEVAL", generation_mode=gm)


# ------------------------------------------------------------------------------------- helpers


def test_x_with_rho_and_rho_key(world):
    man, plain, _lm = world
    rho_m = man.service_model
    assert rho_m.family == "lognormal_rho" and rho_m.rho_nom_clamp == (0.20, 0.92)
    assert evaluate._x_with_rho(rho_m, X, 0.40) == {**X, "rho_target": 0.40}
    assert evaluate._rho_key(rho_m, 0.40) == (math.log(0.40),)
    assert evaluate._rho_key(rho_m, 0.99) == (math.log(0.92),)  # the stored per-model clamp
    # non-rho: x and keys exactly as before, whatever the load
    for rho in (None, 0.40):
        assert evaluate._x_with_rho(plain, X, rho) == X
        assert evaluate._rho_key(plain, rho) == ()
    # a *_rho model without rho_target is refused, never defaulted
    for bad in (None, float("nan"), 0.0):
        with pytest.raises(ValueError, match="rho_target"):
            evaluate._rho_key(rho_m, bad)
        with pytest.raises(ValueError, match="rho_target"):
            evaluate._x_with_rho(rho_m, X, bad)


def test_sampler_draws_equal_sample_online_service(world):
    man, plain, lm = world
    svc = man.service_model
    for gm in ("NATURAL_EOS", "FIXED_LENGTH"):
        att = _att(gm)
        x = {**X, "generation_mode": gm}
        s = evaluate.CachedServiceSampler(svc, lm, rho_target=0.75)
        p = evaluate.CachedServiceSampler(plain, lm, rho_target=None)
        for seed in range(200):
            want = sm.sample_online_service(svc, lm, {**x, "rho_target": 0.75}, {"c_adm": 3, "q_adm": 0},
                                            att.output_max_tokens, random.Random(seed))[1]
            assert s.online(att, 3, 0, random.Random(seed)) == want
            assert p.online(att, 3, 0, random.Random(seed)) == sm.sample_online_service(
                plain, lm, x, {"c_adm": 3, "q_adm": 0}, att.output_max_tokens, random.Random(seed))[1]
            assert s.oracle(att, 3, 0, random.Random(seed), 5) == sm.sample_service(
                svc, {**x, "rho_target": 0.75}, {"c_adm": 3, "q_adm": 0}, 5, random.Random(seed))
    lo = evaluate.CachedServiceSampler(svc, lm, rho_target=0.40).online(_att(), 2, 0, random.Random(5))
    hi = evaluate.CachedServiceSampler(svc, lm, rho_target=0.92).online(_att(), 2, 0, random.Random(5))
    assert lo != hi
    with pytest.raises(ValueError, match="rho_target"):
        evaluate.CachedServiceSampler(svc, lm, rho_target=None)


def test_coverage_quantiles_use_the_load(world):
    man, plain, lm = world
    svc = man.service_model
    z = {"c_adm": 2, "q_adm": 0}
    cache: dict = {}
    a = evaluate._online_coverage_quantiles(svc, lm, cache, X, z, 8, 0.40)
    b = evaluate._online_coverage_quantiles(svc, lm, cache, X, z, 8, 0.92)
    assert a != b and len(cache) == 2
    xr = {**X, "rho_target": 0.40}
    assert a == (float(sm.online_service_moments(svc, lm, xr, z, 8)[0]),
                 *(evaluate._online_mixture_quantile(svc, lm, xr, z, 8, q) for q in (0.05, 0.10, 0.90, 0.95)))
    with pytest.raises(ValueError, match="rho_target"):
        evaluate._online_coverage_quantiles(svc, lm, {}, X, z, 8, None)
    pc: dict = {}
    assert evaluate._online_coverage_quantiles(plain, lm, pc, X, z, 8, 0.40) == (
        evaluate._online_coverage_quantiles(plain, lm, pc, X, z, 8, 0.92))
    assert list(pc) == [(200, "SYNTHETIC_RETRIEVAL", "NATURAL_EOS", 2, 0, 8)]  # the key it had before


# ------------------------------------------------------------------------------------- FINAL loops


def test_rho_winner_final_scoring_two_loads(world):
    man, _plain, _lm = world
    rep = evaluate.evaluate_final(man, [_final_bundle(0.40), _final_bundle(0.92)],
                                  expected_manifest_sha256=man.manifest_sha256)
    ev = rep.service_evaluation
    (k40,) = [k for k in ev if "rho0.40" in k]
    (k92,) = [k for k in ev if "rho0.92" in k]
    # identical records, different rho -> different predictions and different scores
    for field in ("mean_online_crps_s", "mean_oracle_crps_s", "online_predicted_mean_s",
                  "oracle_predicted_mean_s", "online_predicted_median_s"):
        assert ev[k40][field] != ev[k92][field], field


def test_rho_winner_without_rho_target_is_refused_at_final(world):
    man, _plain, _lm = world
    b = _final_bundle(0.40)
    del b["rho_target"]
    with pytest.raises(ValueError, match="rho_target"):
        evaluate.evaluate_final(man, [b], expected_manifest_sha256=man.manifest_sha256)


def test_rho_winner_prefill_matches_serial(world, monkeypatch, tmp_path):
    man, _plain, lm = world
    bundles = [_final_bundle(0.40), _final_bundle(0.92)]
    serial = evaluate.evaluate_final(man, bundles, expected_manifest_sha256=man.manifest_sha256)
    # the prefill fills exactly the keys and values the serial loop scores
    cache: dict = {}
    routines: dict = {}
    evaluate._prefill_online_crps(bundles, man.service_model, lm, man.freeze_context.crps_policy, cache,
                                  implementation=man.selection_report.crps_implementation_version,
                                  routines=routines)
    assert len(cache) == 12
    for b in bundles:
        rk = evaluate._rho_key(man.service_model, b["rho_target"])
        for rec in b["records"]:
            key = (200, "SYNTHETIC_RETRIEVAL", "NATURAL_EOS", rec["c_adm"], 0, 8, rec["service_s"], *rk)
            row = {**rec, "rho_target": b["rho_target"]}
            assert cache[key] == sm.score_service_observation(
                man.service_model, row, length_model=lm, policy=man.freeze_context.crps_policy,
                crps_implementation=man.selection_report.crps_implementation_version).value_s
    monkeypatch.setenv(ps.CRPS_CACHE_DIR_ENV, str(tmp_path / "crps"))
    assert ps.crps_parallel_enabled()
    prefilled = evaluate.evaluate_final(man, bundles, expected_manifest_sha256=man.manifest_sha256)
    assert prefilled.service_evaluation == serial.service_evaluation
    assert prefilled.metrics == serial.metrics
