"""v4 S10: per-run error estimand, per-seed t verdicts, paired comparisons, labels (DR-5, DR-1)."""

from __future__ import annotations

import json
import math

import pytest

from analysis.main import evaluation_v4 as ev
from analysis.main.queue_models import l1_const_rates, lps_sojourn_cdf, run_metrics

T5 = 2.5705818356363146
D0 = 0.5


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
    row = ev.evaluate_metric(measured, predicted, "mean")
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
    row = ev.evaluate_metric(measured, predicted, "mean")
    centre = 0.035
    sd = math.sqrt(sum((e - centre) ** 2 for e in errors) / 5)
    half = T5 * sd / math.sqrt(6)
    assert row["mean_error"] == pytest.approx(centre, rel=1e-9)
    assert row["ci95"] == pytest.approx([centre - half, centre + half], rel=1e-9)
    assert row["verdict"] == "PASS" and row["n_runs"] == 6 and row["primary_interval"] == "PER_SEED_T"
    assert row["sensitivity"] == {"status": "NOT_COMPUTED"}
    recomputed = {r: (predicted[r]["mean_total_s"] - measured[r]["mean_total_s"]) / measured[r]["mean_total_s"]
                  for r in measured}
    assert row["errors_by_run"] == recomputed

    fail = ev.evaluate_metric(*_six([0.30, 0.31, 0.32, 0.33, 0.34, 0.35]), "p99")
    assert fail["verdict"] == "FAIL"
    straddle = ev.evaluate_metric(*_six([0.02, 0.06, 0.10, 0.14, 0.18, 0.22]), "mean")
    assert straddle["verdict"] == "INCONCLUSIVE"
    kept = ev.evaluate_metric(measured, predicted, "mean", sensitivity={"bootstrap_verdict": "INCONCLUSIVE"})
    assert kept["verdict"] == "PASS" and kept["sensitivity"] == {"bootstrap_verdict": "INCONCLUSIVE"}


def test_blocking_flags_force_inconclusive() -> None:
    errors = [0.01, 0.02, 0.03, 0.04, 0.05, 0.06]
    measured, predicted = _six(errors)
    short = ev.evaluate_metric(measured, predicted, "p99", p99_min_completions=10001)
    assert short["verdict"] == "INCONCLUSIVE" and "INSUFFICIENT_COMPLETIONS" in short["flags"]
    assert ev.evaluate_metric(measured, predicted, "p99", p99_min_completions=10000)["verdict"] == "PASS"
    censored = {**measured, "s0": _m(1.0, 1.0, 1.0, 0.9, unresolved=0.011)}
    row = ev.evaluate_metric(censored, predicted, "p99")
    assert row["verdict"] == "INCONCLUSIVE" and "CENSORED_TAIL" in row["flags"]
    noisy = {r: {**p, "mc_se": dict.fromkeys(ev.METRICS, 0.05)} for r, p in predicted.items()}
    mc = ev.evaluate_metric(measured, noisy, "mean")
    assert mc["mc_se_mean_error"] == pytest.approx(0.05 / math.sqrt(6), rel=1e-9)
    assert mc["verdict"] == "INCONCLUSIVE" and "MC_ERROR_NOT_NEGLIGIBLE" in mc["flags"]
    quiet = {r: {**p, "mc_se": dict.fromkeys(ev.METRICS, 1e-5)} for r, p in predicted.items()}
    assert ev.evaluate_metric(measured, quiet, "mean")["verdict"] == "PASS"


def test_cell_adequacy_needs_all_four_metrics() -> None:
    measured, good = _six([0.01, 0.02, 0.03, 0.04, 0.05, 0.06])
    _, bad = _six([0.30, 0.31, 0.32, 0.33, 0.34, 0.35])
    cell = ev.evaluate_cell(measured, {"L1": good, "L1-const": bad})
    assert cell["L1"]["adequate"] is True
    assert cell["L1-const"]["adequate"] is False
    assert {m: r["verdict"] for m, r in cell["L1-const"]["metrics"].items()} == {
        "mean": "FAIL", "p95": "FAIL", "p99": "FAIL", "deadline": "PASS"
    }
    e6 = ev.evaluate_cell(measured, {"L1": good}, metrics=("mean", "p95", "deadline"))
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
    cells = {"E3:0.75": ev.evaluate_cell(measured, {"L1": good})}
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
