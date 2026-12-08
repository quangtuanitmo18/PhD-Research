"""Plan D Task 9 (+ batch plan A5, per-run part): per-run measured metrics and the finite-window
predictions of L1-const, L1, M3-online, M3-oracle and the diagnostic M3-empPMF, and the per-run
e_spec / e_cond decomposition of H2's Delta_r.

Record 2 of 2026-12-07 §4 (M3-empPMF: same frozen kernel and random numbers as M3-online, N from the
TRAIN empirical capped PMF per L_bin, fitted on the length-fit TRAIN rows only; e_spec,r + e_cond,r =
Delta_r exactly); DR-2 R4.5 (online / oracle), R6.2-R6.4 (run metrics, 300 s timeout); record 1 §5b
(per-model clamp, 7B 0.20 inside); reviewer ruling 2026-12-08 Q7/Q26 (second ruling Q27: a `_rho`
winner predicts each run at that run's rho_target). Synthetic rows and scenarios only; no FINAL data.
"""

from __future__ import annotations

import dataclasses
import math
import random
from collections.abc import Iterator, Mapping

import pytest

import analysis.main.probability_scores as ps
import analysis.main.service_model as sm
from analysis.adapter.model_rows import split_sha256
from analysis.main import evaluate
from analysis.main import pipeline_v4 as pv4
from analysis.main.evaluation_v4 import (
    cell_errors,
    measured_summary,
    paired_difference,
    prediction_summary,
)
from analysis.main.length_model import (
    FinalSplitLeakageError,
    SplitIsolationError,
    fit_length,
    pmf,
    v4_contract,
)
from analysis.main.queue_models import (
    PlannedAttempt,
    QueueScenario,
    run_metrics,
    simulate_scenario_lps,
    simulate_scenario_state,
)
from analysis.main.uncertainty import UncertaintyPolicy

LOADS = (0.20, 0.40, 0.75, 0.92)
DL = (0.5, 1.0, 2.0)
MU = (2.0, 3.5, 4.5, 5.0)
CONTRACT = {"status": "FROZEN_WP5", "K": 4, "max_supported_c_adm": 16, "max_supported_q_adm": None,
            "contract_sha256": "a" * 64}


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
                        "task_class": "SYNTHETIC_RETRIEVAL", "rho_target": rho, "model_id": "main7b",
                        "stage": "OPEN-DEV"})
    return out


@pytest.fixture(autouse=True)
def _serial_crps(monkeypatch):
    monkeypatch.delenv(ps.CRPS_WORKERS_ENV, raising=False)
    monkeypatch.delenv(ps.CRPS_CACHE_DIR_ENV, raising=False)


def _context(train, sel, cfg, contract, lm):
    src, lock = sm.compute_analysis_source_digests()
    qp = sm.QueuePolicy(mc_replications=5, q1_state_contract=contract)
    return sm.FreezeContext(
        feature_policy=sm.build_default_feature_policy(cfg, cfg),
        selection_provenance={"train_split_sha256": split_sha256(train), "selection_split_sha256": split_sha256(sel),
                              "train_run_ids": sorted({r["run_id"] for r in train}),
                              "selection_run_ids": sorted({r["run_id"] for r in sel}),
                              "evidence_kind": "OFFLINE_SYNTHETIC"},
        source_file_digests=src, dependency_lock_sha256=lock,
        evaluation_policy=sm.build_t10_evaluation_policy(deadlines_s=DL, queue_policy=qp,
                                                         uncertainty_policy=UncertaintyPolicy()),
        s0_identity=sm.s0_identity_payload(sm.fit_s0(train, winning_family="lognormal_rho", contract=cfg,
                                                     length_model=lm)),
        crps_policy=sm.CrpsPolicy(),
    )


@pytest.fixture(scope="module")
def world():
    train, sel = _rows("TRAIN", 1), _rows("SELECTION", 2)
    cfg = v4_contract()
    lm = fit_length(train, cfg)
    rep = sm.select_service_family(train, sel, families=("lognormal_rho",), contract=cfg, length_model=lm,
                                   train_rho=train)
    frozen = sm.freeze_models({"length": lm, "service": rep.winning_model}, rep,
                              freeze_context=_context(train, sel, cfg, CONTRACT, lm), train_rho_rows=train)
    unsupported = sm.freeze_models({"length": lm, "service": rep.winning_model}, rep,
                                   freeze_context=_context(train, sel, cfg, {"status": "UNSUPPORTED"}, lm),
                                   train_rho_rows=train)
    return {"train": train, "sel": sel, "man": frozen, "man_unsupported": unsupported, "lm": lm}


def _atts(n: int, *, lin: int = 200, rate: float = 4.0, oracle=None) -> tuple[PlannedAttempt, ...]:
    return tuple(
        PlannedAttempt(attempt_index=i, request_id=f"run-measurement-{i:05d}", phase="MEASUREMENT",
                       planned_offset_s=i / rate, input_tokens=lin, output_max_tokens=8,
                       task_class="SYNTHETIC_RETRIEVAL", generation_mode="NATURAL_EOS",
                       oracle_output_tokens=None if oracle is None else oracle[i])
        for i in range(n))


def _scenario(rho: float | None, *, run_id: str = "final-e3-s11", n: int = 40, lin: int = 200,
              oracle=None, evidence: str = "DRAIN_VERIFIED") -> QueueScenario:
    return QueueScenario(
        run_id=run_id, model_id="main7b", stage="E3", arrival_mode="POISSON_RHO", generation_mode="NATURAL_EOS",
        rho_target=rho, planned_rate_rps=4.0, schedule_sha256="0" * 64, arrival_source="FROZEN_CONCRETE_SCHEDULE",
        initial_condition="FINITE_WINDOW_EMPTY_START", warmup_attempts=(),
        measurement_attempts=_atts(n, lin=lin, oracle=oracle), initial_condition_evidence=evidence)


def _bundle(run_id: str, totals: list[float | None], *, lin: int = 200, ns=None) -> dict:
    sched = [{"attempt_index": i, "request_id": f"run-measurement-{i:05d}", "phase": "MEASUREMENT",
              "planned_offset_s": i / 4.0, "input_tokens": lin, "output_max_tokens": 8,
              "generation_mode": "NATURAL_EOS", "task_class": "SYNTHETIC_RETRIEVAL"} for i in range(len(totals))]
    recs = []
    for i, t in enumerate(totals):
        done = t is not None
        recs.append({"request_id": sched[i]["request_id"], "attempt_index": i, "completed": done,
                     "wait_s": 0.1 * t if done else None, "service_s": 0.9 * t if done else None,
                     "total_s": t, "input_tokens": lin, "output_max_tokens": 8,
                     "output_tokens": (None if not done else (ns[i] if ns else 5)),
                     "generation_mode": "NATURAL_EOS", "task_class": "SYNTHETIC_RETRIEVAL"})
    return {"run_id": run_id, "model_id": "main7b", "stage": "E3", "split": "FINAL", "rho_target": 0.92,
            "planned_schedule": sched, "records": recs}


# --------------------------------------------------------------------------- measured side


def test_measured_run_matches_run_metrics_by_hand():
    a = pv4.measured_run(_bundle("r1", [1.0, 2.0, 3.0, None]), deadlines_s=(2.0,))
    assert a["n_attempts"] == 4 and a["n_completed"] == 3 and a["unresolved_share"] == 0.25
    assert a["mean_total_s"] == 2.0
    assert a["p95_total_s"] == pytest.approx(2.9) and a["p50_total_s"] == 2.0
    assert a["deadline_prob"] == {"2": 0.5}  # denominator = scheduled attempts (R6.4)
    assert a["mean_wait_s"] == pytest.approx(0.2) and a["mean_service_s"] == pytest.approx(1.8)
    b = pv4.measured_run(_bundle("r2", [4.0, 4.0]), deadlines_s=(2.0, 5.0))
    assert b["mean_total_s"] == 4.0 and b["deadline_prob"] == {"2": 0.0, "5": 1.0} and b["n_attempts"] == 2
    assert a == run_metrics([1.0, 2.0, 3.0], n_attempts=4, deadlines_s=(2.0,), waits_s=[0.1, 0.2, 0.30000000000000004],
                            services_s=[0.9, 1.8, 2.7], timeout_s=300.0)


def test_measured_run_refuses_unscheduled_or_duplicate_records():
    b = _bundle("r1", [1.0, 2.0])
    b["records"].append(dict(b["records"][0]))
    with pytest.raises(ValueError, match="duplicate"):
        pv4.measured_run(b, deadlines_s=(1.0,))
    b = _bundle("r1", [1.0, 2.0])
    b["records"][1]["request_id"] = "elsewhere"
    with pytest.raises(ValueError, match="not a scheduled measurement attempt"):
        pv4.measured_run(b, deadlines_s=(1.0,))


def test_timeout_counts_as_unresolved():
    # R6.4: T above 300 s leaves the completed set and counts as a miss; the attempt stays in |A_r|
    m = pv4.measured_run(_bundle("r1", [1.0, 301.0, 2.0]), deadlines_s=(500.0,))
    assert m["n_attempts"] == 3 and m["n_completed"] == 2 and m["unresolved_share"] == pytest.approx(1 / 3)
    assert m["mean_total_s"] == 1.5 and m["deadline_prob"] == {"500": pytest.approx(2 / 3)}


# --------------------------------------------------------------------------- predictions


def test_l1_prediction_equals_simulate_scenario_lps(world):
    man = world["man"]
    sc = _scenario(0.92)
    qp = sm.QueuePolicy.from_payload(man.freeze_context.evaluation_policy["queue_policy"])
    for model in ("L1", "L1-const"):
        p = pv4.predict_run(sc, man, model=model, mu=MU, deadlines_s=DL)
        want = simulate_scenario_lps(sc, MU, policy=qp, deadlines_s=DL, queue_model=model, timeout_s=300.0)
        assert p == want and p.status == "SIMULATED" and p.replications == 5
    with pytest.raises(ValueError, match="mu"):
        pv4.predict_run(sc, man, model="L1", mu=None, deadlines_s=DL)
    with pytest.raises(ValueError, match="unknown model"):
        pv4.predict_run(sc, man, model="M2", mu=MU, deadlines_s=DL)


def test_m3_rho_kernel_runs_at_rho_020(world):
    # lognormal_rho 7B winner; 0.20 is inside 7B's [0.20, 0.92] (record 1 §5b), not clamped
    man = world["man"]
    assert man.service_model.rho_nom_clamp == (0.20, 0.92)
    p = pv4.predict_run(_scenario(0.20), man, model="M3-online", mu=MU, deadlines_s=DL)
    assert p.status == "SIMULATED" and p.queue_model == "Q1-state"


def test_rho_winner_predicts_each_run_at_its_own_rho_target(world):
    # reviewer ruling 2026-12-08 (second) Q27 / Q14: the run's planned load, never a default
    man, lm = world["man"], world["lm"]
    qp = sm.QueuePolicy.from_payload(man.freeze_context.evaluation_policy["queue_policy"])
    lo = pv4.predict_run(_scenario(0.40), man, model="M3-online", mu=MU, deadlines_s=DL)
    hi = pv4.predict_run(_scenario(0.92), man, model="M3-online", mu=MU, deadlines_s=DL)
    assert lo.mean_total_s != hi.mean_total_s
    smp = evaluate.CachedServiceSampler(man.service_model, lm, rho_target=0.92)
    want = simulate_scenario_state(_scenario(0.92), lambda a, c, q, r: smp.online(a, c, q, r), policy=qp,
                                   deadlines_s=DL, timeout_s=300.0)
    assert hi == want
    with pytest.raises(ValueError, match="rho_target"):
        pv4.predict_run(_scenario(None), man, model="M3-online", mu=MU, deadlines_s=DL)


def test_m3_not_frozen_gives_no_number(world):
    for model in ("M3-online", "M3-oracle", "M3-empPMF"):
        emp = pv4.fit_emp_pmf_v4(world["train"])
        sc = pv4.oracle_scenario(_scenario(0.92), _bundle("final-e3-s11", [1.0] * 40))
        p = pv4.predict_run(sc, world["man_unsupported"], model=model, mu=MU, deadlines_s=DL, emp_pmf=emp)
        assert p.status == "UNSUPPORTED_STATE_CONTRACT" and p.mean_total_s is None


def test_unverified_drain_gives_no_m3_number(world):
    p = pv4.predict_run(_scenario(0.92, evidence="DRAIN_EVIDENCE_MISSING"), world["man"], model="M3-online",
                        mu=MU, deadlines_s=DL)
    assert p.status == "UNSUPPORTED_INITIAL_CONDITION" and p.mean_total_s is None


def test_oracle_uses_realised_n_and_the_online_random_numbers(world):
    man, lm = world["man"], world["lm"]
    qp = sm.QueuePolicy.from_payload(man.freeze_context.evaluation_policy["queue_policy"])
    ns = [3 + i % 6 for i in range(40)]
    sc = pv4.oracle_scenario(_scenario(0.92), _bundle("final-e3-s11", [1.0] * 40, ns=ns))
    assert [a.oracle_output_tokens for a in sc.measurement_attempts] == ns
    p = pv4.predict_run(sc, man, model="M3-oracle", mu=MU, deadlines_s=DL)
    smp = evaluate.CachedServiceSampler(man.service_model, lm, rho_target=0.92)

    def kernel(a, c, q, r):
        r.random()  # the uniform M3-online spends on N (DR-2 R4.5 common random numbers)
        return smp.oracle(a, c, q, r, a.oracle_output_tokens)

    want = simulate_scenario_state(sc, kernel, policy=qp, deadlines_s=DL, timeout_s=300.0)
    assert p.status == "SIMULATED" and p.mean_total_s == want.mean_total_s
    assert p.diagnostics["oracle_fallback_attempts"] == 0
    # an attempt without a realised N (unresolved) draws N as M3-online does, and is counted
    sc2 = pv4.oracle_scenario(_scenario(0.92), _bundle("final-e3-s11", [None] + [1.0] * 39, ns=ns))
    p2 = pv4.predict_run(sc2, man, model="M3-oracle", mu=MU, deadlines_s=DL)
    assert sc2.measurement_attempts[0].oracle_output_tokens is None
    assert p2.diagnostics["oracle_fallback_attempts"] == 1


def test_cdf_grid_run_is_the_mean_on_time_share(world):
    man = world["man"]
    grid = (0.25, 0.5, 1.0, 4.0)
    cdf = pv4.cdf_grid_run(_scenario(0.75), man, model="M3-online", grid_s=grid, replications=3)
    assert len(cdf) == 4 and all(0.0 <= v <= 1.0 for v in cdf) and cdf == sorted(cdf)
    qp = dataclasses.replace(sm.QueuePolicy.from_payload(man.freeze_context.evaluation_policy["queue_policy"]),
                             mc_replications=3)
    p = simulate_scenario_state(_scenario(0.75), lambda a, c, q, r: evaluate.CachedServiceSampler(
        man.service_model, world["lm"], rho_target=0.75).online(a, c, q, r), policy=qp, deadlines_s=grid,
        timeout_s=300.0)
    assert cdf == [1.0 - p.miss_prob_by_deadline[f"{d:g}"] for d in grid]


# --------------------------------------------------------------------------- M3-empPMF (record 2 §4)


class _Spy(Mapping):
    """A row that fails the test if anything reads it."""

    def __getitem__(self, key):
        raise AssertionError(f"a non-TRAIN row was read ({key!r})")

    def __iter__(self) -> Iterator:
        raise AssertionError("a non-TRAIN row was iterated")

    def __len__(self) -> int:
        raise AssertionError("a non-TRAIN row was measured")


def test_emp_pmf_is_fitted_on_train_rows_only(world):
    train = world["train"]
    dev = pv4.DevRows(model_id="main7b", train_kernel=tuple(train), train_rho=tuple(train),
                      train_length=tuple(train), s0_rows=tuple(train), selection_family=(_Spy(),),
                      selection_other=(_Spy(), _Spy()))
    emp = pv4.fit_emp_pmf_from_dev(dev)  # the spies prove no SELECTION row reaches the fit
    assert emp == pv4.fit_emp_pmf_v4(train)
    assert emp.train_split_sha256 == split_sha256(train) == world["man"].freeze_context.selection_provenance[
        "train_split_sha256"]
    # FINAL spy: a FINAL row is refused before any count; a SELECTION row too
    final_row = {**train[0], "split": "FINAL"}
    with pytest.raises(FinalSplitLeakageError):
        pv4.fit_emp_pmf_v4([*train, final_row])
    with pytest.raises(SplitIsolationError):
        pv4.fit_emp_pmf_v4([*train, world["sel"][0]])
    # the PMF is the TRAIN frequency of N per L_bin, capped at M
    by_bin: dict[int, list[int]] = {}
    for r in train:
        by_bin.setdefault(pv4.l_bin_of(r["input_tokens"]), []).append(r["output_tokens"])
    assert sorted(emp.pmf_by_l_bin) == sorted(by_bin) == [64, 256]
    for b, ns in by_bin.items():
        probs = emp.pmf_by_l_bin[b]
        assert len(probs) == emp.cap_m + 1 == 9 and probs[0] == 0.0
        assert all(probs[n] == ns.count(n) / len(ns) for n in range(1, 9))


def test_emp_pmf_refuses_rows_it_cannot_bin_or_cap(world):
    train = world["train"]
    with pytest.raises(ValueError, match="L_bin"):
        pv4.fit_emp_pmf_v4([*train, {**train[0], "request_id": "x", "input_tokens": 10}])
    with pytest.raises(ValueError, match="NATURAL_EOS"):
        pv4.fit_emp_pmf_v4([*train, {**train[0], "request_id": "x", "generation_mode": "FIXED_LENGTH"}])
    with pytest.raises(ValueError, match="cap"):
        pv4.fit_emp_pmf_v4([*train, {**train[0], "request_id": "x", "output_max_tokens": 16}])


def test_l_bin_ranges_are_the_signed_slice_bins():
    from analysis.workload.slice_p1a import L_BINS

    assert pv4.L_BIN_RANGES_V4 == L_BINS
    assert pv4.l_bin_of(48) == 64 and pv4.l_bin_of(341) == 256
    with pytest.raises(ValueError, match="L_bin"):
        pv4.l_bin_of(100_000)


def test_emp_pmf_uses_the_online_random_numbers(world):
    # With the empirical PMF set to the hazard PMF of the scenario's one L, M3-empPMF equals M3-online
    # draw for draw: same kernel, same seeds ("Q1-state"), same uniform for N.
    man, lm = world["man"], world["lm"]
    hazard = pmf(lm, {"input_tokens": 200, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "NATURAL_EOS"},
                 {"c_adm": 1, "q_adm": 0}, 8)
    emp = dataclasses.replace(pv4.fit_emp_pmf_v4(world["train"]), pmf_by_l_bin={256: tuple(hazard)})
    sc = _scenario(0.92)
    on = pv4.predict_run(sc, man, model="M3-online", mu=MU, deadlines_s=DL)
    ep = pv4.predict_run(sc, man, model="M3-empPMF", mu=MU, deadlines_s=DL, emp_pmf=emp)
    assert dataclasses.replace(ep, diagnostics={}) == dataclasses.replace(on, diagnostics={})
    # with the TRAIN PMF it is a different prediction
    ep2 = pv4.predict_run(sc, man, model="M3-empPMF", mu=MU, deadlines_s=DL, emp_pmf=pv4.fit_emp_pmf_v4(world["train"]))
    assert ep2.status == "SIMULATED" and ep2.mean_total_s != on.mean_total_s


def test_emp_pmf_must_bind_to_the_frozen_train_rows(world):
    other = pv4.fit_emp_pmf_v4(world["train"][:-1])
    with pytest.raises(ValueError, match="train_split_sha256"):
        pv4.predict_run(_scenario(0.92), world["man"], model="M3-empPMF", mu=MU, deadlines_s=DL, emp_pmf=other)
    with pytest.raises(ValueError, match="emp_pmf"):
        pv4.predict_run(_scenario(0.92), world["man"], model="M3-empPMF", mu=MU, deadlines_s=DL)


# --------------------------------------------------------------------------- decomposition


def test_decomposition_identity_on_a_synthetic_world(world):
    man = world["man"]
    emp = pv4.fit_emp_pmf_v4(world["train"])
    rng = random.Random(7)
    measured, preds = {}, {m: {} for m in pv4.DECOMPOSITION_MODELS}
    for seed in (11, 29, 47, 83):
        rid = f"final-e3-092-s{seed}"
        ns = [rng.randint(3, 8) for _ in range(40)]
        totals = [rng.uniform(0.2, 1.5) for _ in range(40)]
        bundle = _bundle(rid, totals, ns=ns)
        sc = pv4.oracle_scenario(_scenario(0.92, run_id=rid), bundle)
        measured[rid] = measured_summary(pv4.measured_run(bundle, deadlines_s=DL), DL[0])
        for m in pv4.DECOMPOSITION_MODELS:
            p = pv4.predict_run(sc, man, model=m, mu=MU, deadlines_s=DL, emp_pmf=emp)
            preds[m][rid] = prediction_summary(p, DL[0])
    dec = pv4.h2_decomposition_v4("E3:0.92", measured, preds)
    errs = {m: cell_errors(measured, preds[m], "p99")["errors_by_run"] for m in pv4.DECOMPOSITION_MODELS}
    h2 = paired_difference(errs["M3-online"], errs["M3-oracle"])["difference_by_run"]
    assert sorted(dec["by_run"]) == sorted(measured)
    for rid, row in dec["by_run"].items():
        assert abs(row["e_spec"] + row["e_cond"] - row["delta"]) <= 1e-12
        assert row["delta"] == h2[rid]  # exactly H2's Delta_r (DR-5 R5.7)
        assert row["e_spec"] == abs(errs["M3-online"][rid]) - abs(errs["M3-empPMF"][rid])
        assert row["e_cond"] == abs(errs["M3-empPMF"][rid]) - abs(errs["M3-oracle"][rid])
    assert dec["max_identity_residual"] <= 1e-12 and dec["cell_key"] == "E3:0.92"
    assert dec["error_kind"] == cell_errors(measured, preds["M3-online"], "p99")["error_kind"]
    assert dec["verdict"] is None  # diagnostic: no verdict of its own (record 2 §4.2)
    with pytest.raises(ValueError, match="E3:0.85"):
        pv4.h2_decomposition_v4("E3:0.75", measured, preds)
    with pytest.raises(ValueError, match="M3-empPMF"):
        pv4.h2_decomposition_v4("E3:0.92", measured, {k: v for k, v in preds.items() if k != "M3-empPMF"})


def test_models_v4_has_no_emp_pmf_column():
    assert pv4.MODELS_V4 == ("L1-const", "L1", "M3-online", "M3-oracle")
    assert pv4.DECOMPOSITION_MODELS == ("M3-online", "M3-empPMF", "M3-oracle")


# --------------------------------------------------------------------------- F8 (reviewer ruling 2026-12-08 Q32 b)


def test_emppmf_cases_raise_their_own_exception_type(world):
    """Q32 (b) point 1: the three M3-empPMF cases raise ``EmpPmfUnsupportedError`` (M above the TRAIN cap,
    an L_bin without TRAIN rows, an attempt outside every bin); nothing else is that type."""
    emp = pv4.fit_emp_pmf_v4(world["train"])
    att = _atts(1)[0]
    rng = random.Random(1)
    with pytest.raises(pv4.EmpPmfUnsupportedError, match="TRAIN cap"):
        pv4._emp_n(emp, att, emp.cap_m + 1, rng)
    with pytest.raises(pv4.EmpPmfUnsupportedError, match="no TRAIN rows"):
        pv4._emp_n(emp, dataclasses.replace(att, input_tokens=1024), 8, rng)
    with pytest.raises(pv4.EmpPmfUnsupportedError, match="outside every signed L_bin"):
        pv4.l_bin_of(100_000)
    assert not issubclass(pv4.EmpPmfUnsupportedError, pv4.EmpPmfFitError)
    with pytest.raises(pv4.EmpPmfFitError, match="L_bin"):
        pv4.fit_emp_pmf_v4([*world["train"], {**world["train"][0], "request_id": "x", "input_tokens": 10}])


def test_emppmf_pre_check_counts_attempts_before_simulating(world, monkeypatch):
    """Q32 (b) point 2: the run's attempt list is checked before any simulation; the reason and the
    number of attempts without an M3-empPMF prediction are reported."""
    man = world["man"]
    emp = pv4.fit_emp_pmf_v4(world["train"])
    qp = sm.QueuePolicy.from_payload(man.freeze_context.evaluation_policy["queue_policy"])
    atts = tuple(dataclasses.replace(a, input_tokens=1024) if i % 4 == 0 else a for i, a in enumerate(_atts(40)))
    sc = dataclasses.replace(_scenario(0.92), measurement_attempts=atts)
    support = pv4.emp_pmf_support(emp, sc)
    assert support["n_attempts"] == 10 and "no TRAIN rows in L_bin 1024" in support["reason"]
    assert support["reasons_by_kind"] == {"L_BIN_WITHOUT_TRAIN_ROWS": 10}
    simulated = []
    real = pv4._predict
    monkeypatch.setattr(pv4, "_predict", lambda *a, **k: (simulated.append(k["model"]), real(*a, **k))[1])
    out = pv4._predictions_of_run(sc, man, qp, models=("M3-empPMF",), mu=MU, deadlines_s=DL, d0_s=DL[0],
                                  timeout_s=300.0, emp_pmf=emp)
    assert simulated == []  # nothing simulated
    body = out["M3-empPMF"]
    assert body["status"] == "NOT_EVALUATED" and body["n_attempts_without_prediction"] == 10
    assert body["reasons_by_kind"] == {"L_BIN_WITHOUT_TRAIN_ROWS": 10}


def test_only_the_emppmf_exception_becomes_not_evaluated(world, monkeypatch):
    """Q32 (b) point 1: no generic ValueError catch; a raise of the dedicated type inside the simulation
    (a case the pre-check missed) is NOT_EVALUATED, any other error stops."""
    man = world["man"]
    emp = pv4.fit_emp_pmf_v4(world["train"])
    qp = sm.QueuePolicy.from_payload(man.freeze_context.evaluation_policy["queue_policy"])
    sc = _scenario(0.92)
    kw = {"models": ("M3-empPMF",), "mu": MU, "deadlines_s": DL, "d0_s": DL[0], "timeout_s": 300.0, "emp_pmf": emp}

    def own(*_a, **_k):
        raise pv4.EmpPmfUnsupportedError("M3-empPMF: synthetic case")

    monkeypatch.setattr(pv4, "_emp_n", own)
    out = pv4._predictions_of_run(sc, man, qp, **kw)
    assert out["M3-empPMF"]["status"] == "NOT_EVALUATED" and "synthetic case" in out["M3-empPMF"]["reason"]

    def generic(*_a, **_k):
        raise ValueError("some other defect")

    monkeypatch.setattr(pv4, "_emp_n", generic)
    with pytest.raises(ValueError, match="some other defect"):
        pv4._predictions_of_run(sc, man, qp, **kw)
