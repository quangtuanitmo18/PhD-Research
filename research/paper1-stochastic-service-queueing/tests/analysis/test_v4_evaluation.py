"""v4 S10: per-run error estimand, per-seed t verdicts, paired comparisons, labels (DR-5, DR-1)."""

from __future__ import annotations

import json
import math

import pytest

from analysis.main import evaluation_v4 as ev
from analysis.main.queue_models import l1_const_rates, lps_sojourn_cdf, run_metrics

T5 = 2.5705818356363146
T2 = 4.302652729749462
D0 = 0.5
SENS = {"method": "HIERARCHICAL_BOOTSTRAP_T10", "verdict": "PASS"}
SENS_ALL = dict.fromkeys(ev.METRICS, SENS)


def _m(mean: float, p95: float, p99: float, prob: float, *, n: int = 10000, unresolved: float = 0.0) -> dict:
    return {"mean_total_s": mean, "p95_total_s": p95, "p99_total_s": p99, "deadline_prob": prob,
            "n_completed": n, "unresolved_share": unresolved}


def _p(mean: float, p95: float, p99: float, prob: float, mc: float | None = 0.0) -> dict:
    return {"mean_total_s": mean, "p95_total_s": p95, "p99_total_s": p99, "deadline_prob": prob,
            "mc_se": dict.fromkeys(ev.METRICS, mc)}


def test_per_run_errors_by_hand_two_runs() -> None:
    measured = {"a": _m(1.0, 2.0, 4.0, 0.90), "b": _m(2.0, 4.0, 5.0, 0.80)}
    predicted = {"a": _p(1.1, 1.9, 4.4, 0.93), "b": _p(1.9, 4.4, 4.5, 0.78)}
    mean = ev.cell_errors(measured, predicted, "mean")
    assert mean["error_kind"] == ev.ERROR_RELATIVE and mean["tolerance"] == 0.10
    assert mean["errors_by_run"] == pytest.approx({"a": 0.1, "b": -0.05})
    assert ev.cell_errors(measured, predicted, "p95")["errors_by_run"] == pytest.approx({"a": -0.05, "b": 0.1})
    assert ev.cell_errors(measured, predicted, "p99")["errors_by_run"] == pytest.approx({"a": 0.1, "b": -0.1})
    dl = ev.cell_errors(measured, predicted, "deadline")
    assert dl["error_kind"] == ev.ERROR_PROBABILITY and dl["tolerance"] == 0.05
    assert dl["errors_by_run"] == pytest.approx({"a": 0.03, "b": -0.02})
    # two runs: no interval, INCONCLUSIVE
    row = ev.evaluate_metric(measured, predicted, "mean", sensitivity=SENS)
    assert row["verdict"] == "INCONCLUSIVE" and row["ci95"] is None
    assert "INSUFFICIENT_CLUSTERS" in row["flags"]
    with pytest.raises(ValueError, match="same non-empty set"):
        ev.cell_errors(measured, {"a": predicted["a"]}, "mean")


def test_near_zero_rule_is_decided_once_per_cell_and_metric() -> None:
    # across-run mean of the measured mean = 0.9 ms < 1 ms although run c alone is above the cutoff
    measured = {"a": _m(0.0006, 0.01, 0.02, 0.9), "b": _m(0.0007, 0.01, 0.02, 0.9), "c": _m(0.0014, 0.01, 0.02, 0.9)}
    predicted = {r: _p(m["mean_total_s"] + 0.0002, 0.01, 0.02, 0.9) for r, m in measured.items()}
    err = ev.cell_errors(measured, predicted, "mean")
    assert err["error_kind"] == ev.ERROR_ABSOLUTE_S and err["tolerance"] == 0.001
    assert err["errors_by_run"] == pytest.approx(dict.fromkeys("abc", 0.0002))
    assert err["reference_mean_s"] == pytest.approx(0.0009)
    assert ev.cell_errors(measured, predicted, "p95")["error_kind"] == ev.ERROR_RELATIVE
    assert ev.cell_errors({r: _m(1.0, 1.0, 0.0015, 0.9) for r in "abc"},
                          {r: _p(1.0, 1.0, 0.0030, 0.9) for r in "abc"}, "p99")["error_kind"] == ev.ERROR_RELATIVE
    tiny = ev.cell_errors({r: _m(1.0, 1.0, 0.0005, 0.9) for r in "abc"},
                          {r: _p(1.0, 1.0, 0.0030, 0.9) for r in "abc"}, "p99")
    assert tiny["error_kind"] == ev.ERROR_ABSOLUTE_S and tiny["tolerance"] == 0.002


def _six(errors: list[float], metric_value: float = 1.0) -> tuple[dict, dict]:
    measured = {f"s{i}": _m(metric_value, metric_value, metric_value, 0.9) for i in range(6)}
    predicted = {f"s{i}": _p(*(metric_value * (1.0 + e),) * 3, 0.9 + e / 10) for i, e in enumerate(errors)}
    return measured, predicted


def test_verdicts_pass_fail_inconclusive_by_hand() -> None:
    errors = [0.01, 0.02, 0.03, 0.04, 0.05, 0.06]
    measured, predicted = _six(errors)
    row = ev.evaluate_metric(measured, predicted, "mean", sensitivity=SENS)
    centre = 0.035
    sd = math.sqrt(sum((e - centre) ** 2 for e in errors) / 5)
    half = T5 * sd / math.sqrt(6)
    assert row["mean_error"] == pytest.approx(centre, rel=1e-9)
    assert row["ci95"] == pytest.approx([centre - half, centre + half], rel=1e-9)
    assert row["verdict"] == "PASS" and row["n_runs"] == 6 and row["primary_interval"] == "PER_SEED_T"
    assert row["sensitivity"] == SENS
    recomputed = {r: (predicted[r]["mean_total_s"] - measured[r]["mean_total_s"]) / measured[r]["mean_total_s"]
                  for r in measured}
    assert row["errors_by_run"] == recomputed

    fail = ev.evaluate_metric(*_six([0.30, 0.31, 0.32, 0.33, 0.34, 0.35]), "p99",
                              p99_min_completions=10000, sensitivity=SENS)
    assert fail["verdict"] == "FAIL"
    straddle = ev.evaluate_metric(*_six([0.02, 0.06, 0.10, 0.14, 0.18, 0.22]), "mean", sensitivity=SENS)
    assert straddle["verdict"] == "INCONCLUSIVE"
    kept = ev.evaluate_metric(measured, predicted, "mean", sensitivity={"bootstrap_verdict": "INCONCLUSIVE"})
    assert kept["verdict"] == "PASS" and kept["sensitivity"] == {"bootstrap_verdict": "INCONCLUSIVE"}


def test_blocking_flags_force_inconclusive() -> None:
    errors = [0.01, 0.02, 0.03, 0.04, 0.05, 0.06]
    measured, predicted = _six(errors)
    short = ev.evaluate_metric(measured, predicted, "p99", p99_min_completions=10001, sensitivity=SENS)
    assert short["verdict"] == "INCONCLUSIVE" and "INSUFFICIENT_COMPLETIONS" in short["flags"]
    assert ev.evaluate_metric(measured, predicted, "p99", p99_min_completions=10000,
                              sensitivity=SENS)["verdict"] == "PASS"
    censored = {**measured, "s0": _m(1.0, 1.0, 1.0, 0.9, unresolved=0.011)}
    row = ev.evaluate_metric(censored, predicted, "p99", p99_min_completions=10000, sensitivity=SENS)
    assert row["verdict"] == "INCONCLUSIVE" and "CENSORED_TAIL" in row["flags"]
    noisy = {r: {**p, "mc_se": dict.fromkeys(ev.METRICS, 0.05)} for r, p in predicted.items()}
    mc = ev.evaluate_metric(measured, noisy, "mean", sensitivity=SENS)
    assert mc["mc_se_mean_error"] == pytest.approx(0.05 / math.sqrt(6), rel=1e-9)
    assert mc["verdict"] == "INCONCLUSIVE" and "MC_ERROR_NOT_NEGLIGIBLE" in mc["flags"]
    quiet = {r: {**p, "mc_se": dict.fromkeys(ev.METRICS, 1e-5)} for r, p in predicted.items()}
    assert ev.evaluate_metric(measured, quiet, "mean", sensitivity=SENS)["verdict"] == "PASS"


def test_cell_adequacy_needs_all_four_metrics() -> None:
    measured, good = _six([0.01, 0.02, 0.03, 0.04, 0.05, 0.06])
    _, bad = _six([0.30, 0.31, 0.32, 0.33, 0.34, 0.35])
    cell = ev.evaluate_cell(measured, {"L1": good, "L1-const": bad}, p99_min_completions=10000,
                            sensitivity_by_model={"L1": SENS_ALL, "L1-const": SENS_ALL})
    assert cell["L1"]["adequate"] is True
    assert cell["L1-const"]["adequate"] is False
    assert {m: r["verdict"] for m, r in cell["L1-const"]["metrics"].items()} == {
        "mean": "FAIL", "p95": "FAIL", "p99": "FAIL", "deadline": "PASS"
    }
    e6 = ev.evaluate_cell(measured, {"L1": good}, metrics=("mean", "p95", "deadline"), final_cell=False)
    assert set(e6["L1"]["metrics"]) == {"mean", "p95", "deadline"} and e6["L1"]["adequate"] is False


def test_paired_difference_and_sign_flip() -> None:
    a = {f"s{i}": e for i, e in enumerate([0.02, -0.03, 0.04, 0.05, -0.06, 0.07])}
    b = {f"s{i}": e for i, e in enumerate([0.12, 0.13, -0.14, 0.15, 0.16, -0.17])}
    res = ev.paired_difference(a, b)
    assert res["difference_by_run"]["s1"] == pytest.approx(0.03 - 0.13)
    assert res["mean_difference"] == pytest.approx(-0.10, rel=1e-9)
    assert res["direction"] == "A_SMALLER"
    assert res["sign_flip_p_value"] == pytest.approx(2 / 64)  # all six differences share a sign
    assert ev.sign_flip_p_value([1.0, 1.0, 1.0]) == pytest.approx(0.25)
    assert ev.sign_flip_p_value([1.0, -1.0]) == 1.0
    signed = ev.paired_difference(a, b, absolute=False)
    assert signed["difference_by_run"]["s2"] == pytest.approx(0.04 + 0.14)
    assert signed["direction"] == "UNDETERMINED"


def test_e6_contrast_and_truncation_by_arrival_index() -> None:
    rows = [{"attempt_index": i, "total_s": 1.0} for i in (5, 3, 1, 4, 2, 0)]
    assert [r["attempt_index"] for r in ev.first_n_by_arrival_index(rows, 3)] == [0, 1, 2]
    e6 = {s: _m(1.2 + 0.01 * i, 1, 1, 0.70 - 0.01 * i) for i, s in enumerate(("11", "29", "47"))}
    e3 = {s: _m(1.0, 1, 1, 0.80) for s in ("11", "29", "47")}
    out = ev.e6_contrast(e6, e3)
    assert out["descriptive"] is True
    assert out["delta_deadline_prob"]["by_seed"] == pytest.approx({"11": -0.10, "29": -0.11, "47": -0.12})
    assert out["relative_change_mean_total"]["mean"] == pytest.approx(0.21, rel=1e-9)
    assert out["delta_deadline_prob"]["ci95"][1] < 0.0
    with pytest.raises(ValueError, match="same seeds"):
        ev.e6_contrast(e6, {"11": e3["11"]})


def test_measured_and_prediction_summaries_use_d0() -> None:
    totals = [0.1 * i for i in range(1, 11)]
    metrics = run_metrics(totals, n_attempts=12, deadlines_s=(0.5, 1.0))
    summary = ev.measured_summary(metrics, D0)
    assert summary["deadline_prob"] == 5 / 12 and summary["n_completed"] == 10
    assert summary["unresolved_share"] == pytest.approx(2 / 12)
    with pytest.raises(ValueError, match="no deadline"):
        ev.measured_summary(metrics, 0.7)


def test_lambda_max_bisection_matches_the_stationary_cdf() -> None:
    mu = l1_const_rates(8.0, 4)
    d0 = 1.0
    p_mid = lps_sojourn_cdf((d0,), 5.0, mu).cdf[0]
    res = ev.lambda_max(d0, p_mid, mu, lam_low=1.0, lam_high=7.5)
    assert res["status"] == "INTERIOR"
    assert res["lambda_max_rps"] == pytest.approx(5.0, abs=1e-4)
    assert ev.lambda_max(d0, 0.999999, mu, lam_low=1.0, lam_high=7.5)["lambda_max_rps"] is None
    low_target = ev.lambda_max(d0, 0.01, mu, lam_low=1.0, lam_high=7.5)
    assert low_target["status"] == "AT_UPPER_END_OF_RANGE" and low_target["lambda_max_rps"] == 7.5
    with pytest.raises(ValueError, match="mu"):
        ev.lambda_max(d0, 0.5, mu, lam_low=1.0, lam_high=8.0)


def test_report_uses_the_dr1_labels_and_no_old_mapping() -> None:
    measured, good = _six([0.01, 0.02, 0.03, 0.04, 0.05, 0.06])
    cells = {"E3:0.75": ev.evaluate_cell(measured, {"L1": good}, p99_min_completions=10000,
                                         sensitivity_by_model={"L1": SENS_ALL})}
    report = ev.build_report(cells, d0_s=D0, d0_definition="DEADLINE_CAL_Q0_90")
    assert report["schema_version"] == "paper1-final-evaluation-report-v4"
    assert report["rq_labels"] == {"RQ1": "calibration", "RQ2": "main", "RQ3": "mechanism",
                                   "RQ4": "external validation"}
    body = {k: v for k, v in report.items() if k != "legacy_label_mapping"}
    text = json.dumps(body)
    for old in ("RQ4a", "RQ4b", "E4", "PERIODIC", "deadline_d1", "adequacy regions"):
        assert old not in text
    assert "REMOVED" in report["legacy_label_mapping"]
    assert report["sensitivity_role"] == "REPORTED_NOT_USED_FOR_VERDICTS"
    for model in report["rq2_cells"]["E3:0.75"].values():
        for row in model["metrics"].values():
            assert {"verdict", "ci95", "sensitivity", "errors_by_run"} <= set(row)


def test_final_mode_fails_closed_without_tail_floor_or_sensitivity() -> None:
    measured, predicted = _six([0.01, 0.02, 0.03, 0.04, 0.05, 0.06])
    with pytest.raises(ValueError, match="needs p99_min_completions"):
        ev.evaluate_metric(measured, predicted, "p99", sensitivity=SENS)
    with pytest.raises(ValueError, match="needs the bootstrap sensitivity block"):
        ev.evaluate_metric(measured, predicted, "mean")
    with pytest.raises(ValueError, match="needs the bootstrap sensitivity block"):
        ev.evaluate_cell(measured, {"L1": predicted}, p99_min_completions=10000)
    loose = ev.evaluate_metric(measured, predicted, "p99", final_cell=False)
    assert loose["sensitivity"] == {"status": "NOT_COMPUTED_NON_FINAL"}
    assert ev.p99_completion_floor("E3:0.75") == ev.p99_completion_floor("E3:0.92") == 10000
    assert ev.p99_completion_floor("E3:0.85") == ev.p99_completion_floor("E5:0.40") == 2000


def test_spearman_by_hand_with_ties() -> None:
    assert ev.spearman_rho([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert ev.spearman_rho([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    # ranks x = (1, 2, 3, 4, 5), y = (2, 1, 4, 3, 5): 1 - 6 * 4 / (5 * 24) = 0.8
    assert ev.spearman_rho([1, 2, 3, 4, 5], [2, 1, 4, 3, 5]) == pytest.approx(0.8)
    # ties: x ranks (1.5, 1.5, 3, 4), y ranks (1, 2, 3, 4) -> covariance 4.5, sxx 4.5, syy 5
    assert ev.spearman_rho([1, 1, 2, 3], [1, 2, 3, 4]) == pytest.approx(4.5 / math.sqrt(4.5 * 5.0))
    with pytest.raises(ValueError, match="constant"):
        ev.spearman_rho([1, 1, 1], [1, 2, 3])


def _pairs_with_rho(target: float) -> tuple[list[float], list[float]]:
    # ranks 1..5 against a permutation; rho = 1 - sum(d^2) / 20, with sum(d^2) =
    # 4 (0.8), 20 (0.0), 18 (0.1), 22 (-0.1), 2 (0.9), 6 (0.7)
    perms = {0.8: [2, 1, 4, 3, 5], 0.0: [1, 5, 4, 3, 2], 0.1: [1, 4, 5, 3, 2], -0.1: [2, 3, 5, 4, 1],
             0.9: [1, 2, 3, 5, 4], 0.7: [1, 2, 4, 5, 3]}
    return [1.0, 2.0, 3.0, 4.0, 5.0], [float(v) for v in perms[target]]


def _h3_series(pairs: tuple[list[float], list[float]]) -> dict:
    """A run series as h3_run_series returns it, with (r, Delta A) = pairs (aggregation tests)."""
    res, da = pairs
    return {"R": ev.spearman_rho(res, da), "residuals": list(res), "delta_a": list(da), "n_kept": len(res),
            "n_excluded_interior": 0, "uncentred_spearman_r_a_pred": None, "spearman_r_s_hat": None,
            "slope_b": None, "slope_pct_per_admission": None, "realised_window": {}, "admission_state_strata": {}}


def _signed_pairs(target: float) -> tuple[list[float], list[float]]:
    if target in (-0.8, -0.9, -0.7):  # negated residuals reverse the ranks: rho -> -rho
        res, da = _pairs_with_rho(-target)
        return [-v for v in res], da
    return _pairs_with_rho(target)


def _h3_runs(r_by_seed: dict) -> dict:
    """Nine OPEN-DEV SELECTION runs; r_by_seed[seed] is one target R for every load or a 3-tuple."""
    runs = {}
    for seed, targets in r_by_seed.items():
        per_load = targets if isinstance(targets, tuple) else (targets,) * 3
        for load, target in zip(ev.H3_LOADS, per_load, strict=True):
            runs[f"s{seed}-rho{load:.2f}"] = {"seed": seed, "rho_nom": load,
                                              "series": _h3_series(_signed_pairs(target))}
    return runs


def test_h3_by_hand_three_seeds_two_degrees_of_freedom() -> None:
    """H3 amendment 2026-12-07 §3 (signed): R_{s,l} per run, R-bar_s = mean over the loads 0.40, 0.75,
    0.92, per-seed t interval over {R-bar_47, R-bar_61, R-bar_79} with 2 df (t = 4.302653), bound 0.10,
    verdict with the sign of the mean (§3 item 6) and the kernel's dispersion (§6). The expected values
    are those of DR-5 R5.7 with each seed's R equal at its three loads, so R-bar_s = R_s."""
    for target in (0.8, 0.0, 0.1, -0.1, 0.9, 0.7):
        assert ev.spearman_rho(*_pairs_with_rho(target)) == pytest.approx(target)
    res = ev.h3_admission_independence(_h3_runs({47: 0.0, 61: 0.1, 79: -0.1}), kernel_family="lognormal",
                                       kernel_dispersion=0.077)
    half = T2 * 0.1 / math.sqrt(3)  # sample sd of (0, 0.1, -0.1) is 0.1
    assert res["mean_R_bar"] == pytest.approx(0.0, abs=1e-12)
    assert res["ci95"] == pytest.approx([-half, half], rel=1e-9)
    assert res["degrees_of_freedom"] == 2 and res["status"] == "UNDECIDED"  # half-width 0.248 > 0.1
    assert res["R_bar_by_seed"] == pytest.approx({"47": 0.0, "61": 0.1, "79": -0.1})
    assert res["used_to_change_final"] is False
    assert res["kernel"]["dispersion"] == 0.077 and res["kernel"]["family"] == "lognormal"
    assert res["diagnostics"]["gating"] is False
    assert res["diagnostics"]["per_load"]["0.92"]["null_biased"] is True
    assert res["diagnostics"]["per_load"]["0.40"]["null_biased"] is False

    strong = ev.h3_admission_independence(_h3_runs({47: 0.8, 61: 0.9, 79: 0.7}), kernel_family="gamma",
                                          kernel_dispersion=0.1)
    assert strong["mean_R_bar"] == pytest.approx(0.8)
    assert strong["ci95"][0] == pytest.approx(0.8 - half, rel=1e-9)
    assert strong["status"] == "REJECTED" and strong["sign_of_mean"] == "POSITIVE"
    assert strong["negative_rejection_reading"] is None

    negative = ev.h3_admission_independence(_h3_runs({47: -0.8, 61: -0.9, 79: -0.7}), kernel_family="gamma",
                                            kernel_dispersion=0.1)
    assert negative["status"] == "REJECTED" and negative["sign_of_mean"] == "NEGATIVE"
    assert "not read as evidence of batch interference" in negative["negative_rejection_reading"]

    # §3 item 2: equal weight to the three loads; seed 47 has R = (0.8, 0.0, 0.1) -> R-bar 0.3
    mixed = ev.h3_admission_independence(_h3_runs({47: (0.8, 0.0, 0.1), 61: 0.1, 79: -0.1}),
                                         kernel_family="lognormal", kernel_dispersion=0.077)
    assert mixed["R_bar_by_seed"]["47"] == pytest.approx(0.3)
    assert mixed["R_by_seed_and_load"]["47"] == pytest.approx({"0.40": 0.8, "0.75": 0.0, "0.92": 0.1})
    assert mixed["diagnostics"]["per_load"]["0.40"]["R_by_seed"] == pytest.approx({"47": 0.8, "61": 0.1, "79": -0.1})

    flat = [(i % 7, (i * 3) % 5) for i in range(1, 2000)]
    xs, ys = [float(a) for a, _ in flat], [float(b) for _, b in flat]
    runs = {}
    for seed, cut in ((47, 2000), (61, 1500), (79, 1000)):
        for load in ev.H3_LOADS:
            runs[f"s{seed}-{load}"] = {"seed": seed, "rho_nom": load, "series": _h3_series((xs[:cut], ys[:cut]))}
    holds = ev.h3_admission_independence(runs, kernel_family="lognormal", kernel_dispersion=0.077)
    assert abs(holds["mean_R_bar"]) < 0.01 and holds["status"] == "HOLDS"

    two_seeds = {k: v for k, v in _h3_runs({47: 0.0, 61: 0.1, 79: -0.1}).items() if not k.startswith("s79")}
    with pytest.raises(ValueError, match="one run per seed"):
        ev.h3_admission_independence(two_seeds, kernel_family="lognormal", kernel_dispersion=0.077)
    one_load_missing = {k: v for k, v in _h3_runs({47: 0.0, 61: 0.1, 79: -0.1}).items() if k != "s61-rho0.75"}
    with pytest.raises(ValueError, match="missing"):
        ev.h3_admission_independence(one_load_missing, kernel_family="lognormal", kernel_dispersion=0.077)
    # signed note of 2026-12-08 line 1: a replacement run enters only labelled with the run it replaces
    # (the labelled case: test_v4_replacement_runs.py, batch plan I3)
    replaced = {**one_load_missing, "s127-rho0.75": {"seed": 127, "rho_nom": 0.75,
                                                     "series": _h3_series(_pairs_with_rho(0.1))}}
    with pytest.raises(ValueError, match="REPLACEMENT_RUN_UNLABELLED"):
        ev.h3_admission_independence(replaced, kernel_family="lognormal", kernel_dispersion=0.077)
    assert ev.h3_not_evaluated(ev.H3_NO_QUALIFIED_KERNEL) == {
        "hypothesis": "H3", "split": "SELECTION", "status": "NOT_EVALUATED", "reason": "NO_QUALIFIED_KERNEL",
        "used_to_change_final": False}
