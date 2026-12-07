"""v4 evaluation layer: per-run error estimand, primary per-seed t interval, verdicts, paired
comparisons and report labels (signed DR-5 sections 1-6, DR-1 section 2, DR-4 R4.9b).

Inputs are per-run summaries produced by ``queue_models.run_metrics`` on the measured side and by
the simulated models (mean over replications of the same function, DR-2 section 6) on the
predicted side. Nothing here reads request rows of the FINAL split: the caller builds the per-run
summaries after the freeze receipt has been verified.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping, Sequence
from typing import Any, Final

from analysis.main.queue_models import QueuePrediction, deadline_key, lps_sojourn_cdf
from analysis.main.uncertainty import (
    DEFAULT_CENSORING_POLICY,
    DEFAULT_NEAR_ZERO,
    FROZEN_THRESHOLDS,
    V4_CAMPAIGN_CONTRACT,
    UncertaintyPolicy,
    classify_interval,
    per_seed_t_interval,
    v4_p99_completion_floor,
)

REPORT_SCHEMA_V4: Final = "paper1-final-evaluation-report-v4"
PRIMARY_INTERVAL: Final = "PER_SEED_T"
METRICS: Final = ("mean", "p95", "p99", "deadline")
_RUN_KEY: Final = {"mean": "mean_total_s", "p95": "p95_total_s", "p99": "p99_total_s"}
_NEAR_ZERO_TOL_KEY: Final = {"mean": "mean_s", "p95": "p95_s", "p99": "p99_s"}
ERROR_RELATIVE: Final = "RELATIVE"
ERROR_ABSOLUTE_S: Final = "ABSOLUTE_SECONDS"
ERROR_PROBABILITY: Final = "PROBABILITY_DIFFERENCE"

# DR-1 section 2: labels of Paper 1 and their mapping to the earlier report schema.
RQ_LABELS: Final = {
    "RQ1": "calibration",
    "RQ2": "main",
    "RQ3": "mechanism",
    "RQ4": "external validation",
}
LEGACY_LABEL_MAPPING: Final = {
    "RQ1": "v3 report RQ1, service-distribution part",
    "RQ2": "v3 report RQ2 rows and per-model adequacy labels (v3 RQ4)",
    "RQ3": "v3 report RQ1, oracle-versus-online part",
    "RQ4": "v3 report RQ4a / RQ4b (3B)",
    "REMOVED": "v3 report RQ3 (E4 periodic arrivals) is not part of Paper 1",
}


def prediction_summary(prediction: QueuePrediction, d0_s: float) -> dict[str, object]:
    """Per-run prediction of one simulated model in the shape ``cell_errors`` expects."""
    if prediction.status != "SIMULATED":
        raise ValueError(f"{prediction.queue_model}: no prediction ({prediction.status}: {prediction.reason})")
    key = deadline_key(d0_s)
    if key not in prediction.miss_prob_by_deadline:
        raise ValueError(f"{prediction.queue_model}: the prediction has no deadline {key} s (d0)")
    mc = prediction.mc_se_by_metric or {}
    return {
        "mean_total_s": prediction.mean_total_s,
        "p95_total_s": prediction.p95_total_s,
        "p99_total_s": prediction.p99_total_s,
        "deadline_prob": 1.0 - float(prediction.miss_prob_by_deadline[key]),
        "mc_se": {
            "mean": mc.get("mean_total_s"),
            "p95": mc.get("p95_total_s"),
            "p99": mc.get("p99_total_s"),
            "deadline": mc.get(f"deadline_prob_{key}"),
        },
    }


def measured_summary(run_metrics: Mapping[str, Any], d0_s: float) -> dict[str, object]:
    """Per-run measured metrics (output of ``queue_models.run_metrics``) at the primary deadline."""
    key = deadline_key(d0_s)
    probs = run_metrics["deadline_prob"]
    if key not in probs:
        raise ValueError(f"measured run has no deadline {key} s (d0)")
    return {
        "mean_total_s": run_metrics["mean_total_s"],
        "p95_total_s": run_metrics["p95_total_s"],
        "p99_total_s": run_metrics["p99_total_s"],
        "deadline_prob": float(probs[key]),
        "n_completed": int(run_metrics["n_completed"]),
        "unresolved_share": float(run_metrics["unresolved_share"]),
    }


def cell_errors(
    measured: Mapping[str, Mapping[str, Any]],
    predicted: Mapping[str, Mapping[str, Any]],
    metric: str,
) -> dict[str, object]:
    """Per-run errors of one (cell, metric) (DR-5 R5.1-R5.2).

    Relative error (prediction - measured) / measured for the mean and the quantiles; if the
    across-run mean of the measured value is below the 1 ms cutoff, the whole (cell, metric)
    uses absolute errors in seconds and the absolute tolerance - decided once, not per run.
    For the deadline probability the error is the difference of probabilities.
    """
    if metric not in METRICS:
        raise ValueError(f"unknown metric {metric!r}")
    if set(measured) != set(predicted) or not measured:
        raise ValueError("measured and predicted runs must be the same non-empty set")
    runs = sorted(measured)
    if metric == "deadline":
        errors = {r: float(predicted[r]["deadline_prob"]) - float(measured[r]["deadline_prob"]) for r in runs}
        return {"metric": metric, "error_kind": ERROR_PROBABILITY, "errors_by_run": errors,
                "tolerance": FROZEN_THRESHOLDS["deadline"], "scale_by_run": dict.fromkeys(runs, 1.0)}
    key = _RUN_KEY[metric]
    obs = {r: measured[r][key] for r in runs}
    pred = {r: predicted[r][key] for r in runs}
    if any(v is None for v in (*obs.values(), *pred.values())):
        raise ValueError(f"{metric}: a run has no value (no completed request)")
    reference = math.fsum(float(v) for v in obs.values()) / len(runs)
    if reference < DEFAULT_NEAR_ZERO["reference_cutoff_s"]:
        errors = {r: float(pred[r]) - float(obs[r]) for r in runs}
        return {"metric": metric, "error_kind": ERROR_ABSOLUTE_S, "errors_by_run": errors,
                "tolerance": DEFAULT_NEAR_ZERO[_NEAR_ZERO_TOL_KEY[metric]],
                "scale_by_run": dict.fromkeys(runs, 1.0), "reference_mean_s": reference}
    errors = {r: (float(pred[r]) - float(obs[r])) / float(obs[r]) for r in runs}
    return {"metric": metric, "error_kind": ERROR_RELATIVE, "errors_by_run": errors,
            "tolerance": FROZEN_THRESHOLDS[metric], "scale_by_run": {r: float(obs[r]) for r in runs},
            "reference_mean_s": reference}


def p99_completion_floor(
    cell_key: str, policy: UncertaintyPolicy | None = None, *, campaign_contract: str | None = None
) -> int:
    """Per-run completion floor below which p99 is ``INSUFFICIENT_COMPLETIONS``.

    ``campaign_contract=V4_CAMPAIGN_CONTRACT``: the signed B1 floors (sample-size record 2026-12-04
    §4; record 1 §6.2; ``v4_p99_completion_floor``): 1 000 at E3 0.20/0.40/0.60, 5 000 at E3 0.75, 10 000 at E3 0.92
    and E4, 2 000 elsewhere. ``None`` (earlier behaviour): the frozen uncertainty policy,
    ``tail.min_completions_per_run`` (10 000) for its tail cells (``E3:0.75``, ``E3:0.92``),
    ``ordinary_min_completions`` (2 000) elsewhere.
    """
    if campaign_contract is not None:
        if campaign_contract != V4_CAMPAIGN_CONTRACT:
            raise ValueError(
                f"campaign_contract must be None or {V4_CAMPAIGN_CONTRACT!r}, got {campaign_contract!r}"
            )
        return v4_p99_completion_floor(cell_key)
    pol = policy or UncertaintyPolicy.default()
    if cell_key in tuple(pol.tail["tail_cells"]):
        return int(pol.tail["min_completions_per_run"])
    return int(pol.ordinary_min_completions)


def evaluate_metric(
    measured: Mapping[str, Mapping[str, Any]],
    predicted: Mapping[str, Mapping[str, Any]],
    metric: str,
    *,
    policy: UncertaintyPolicy | None = None,
    final_cell: bool = True,
    p99_min_completions: int | None = None,
    sensitivity: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Verdict of one (cell, model, metric): per-run errors, t interval, D6-A2 classification.

    ``final_cell=True`` (the default) is the FINAL mode and fails closed: ``p99_min_completions``
    is required for p99 and ``sensitivity`` is required for every metric. ``final_cell=False``
    is for rehearsal and for descriptive cells that carry no verdict of record.
    """
    pol = policy or UncertaintyPolicy.default()
    if final_cell:
        # No silent defaults for a FINAL verdict (DR-5 sections 4-5): the tail floor must be
        # stated and the bootstrap sensitivity analysis must accompany every verdict.
        if metric == "p99" and p99_min_completions is None:
            raise ValueError(
                "a FINAL p99 verdict needs p99_min_completions (use p99_completion_floor); "
                "without it INSUFFICIENT_COMPLETIONS could not be raised"
            )
        if sensitivity is None:
            raise ValueError(
                f"a FINAL verdict ({metric}) needs the bootstrap sensitivity block "
                "(DR-5 section 5: reported for every FINAL verdict)"
            )
    err = cell_errors(measured, predicted, metric)
    errors: dict[str, float] = err["errors_by_run"]  # type: ignore[assignment]
    summary = per_seed_t_interval(errors, policy=pol, final_cell=final_cell)
    flags: list[str] = []
    if metric == "p99":
        share_cap = float(DEFAULT_CENSORING_POLICY["mean_max_censored_share"])
        if any(float(measured[r]["unresolved_share"]) > share_cap for r in errors):
            flags.append("CENSORED_TAIL")
        if p99_min_completions is not None and any(
            int(measured[r]["n_completed"]) < p99_min_completions for r in errors
        ):
            flags.append("INSUFFICIENT_COMPLETIONS")
    if metric == "mean" and any(
        float(measured[r]["unresolved_share"]) > float(DEFAULT_CENSORING_POLICY["mean_max_censored_share"])
        for r in errors
    ):
        flags.append("CENSORED_MEAN")
    # R5.5: Monte Carlo error of the mean error against the interval half-width.
    scale: Mapping[str, float] = err["scale_by_run"]  # type: ignore[assignment]
    mc_terms = [(predicted[r].get("mc_se") or {}).get(metric) for r in errors]
    mc_se_mean_error = None
    if all(v is not None for v in mc_terms):
        mc_se_mean_error = math.sqrt(
            math.fsum((float(v) / scale[r]) ** 2 for v, r in zip(mc_terms, errors, strict=True))
        ) / len(errors)
        half = summary.half_width
        if half is not None and mc_se_mean_error > pol.mc_error_fraction * half:
            flags.append("MC_ERROR_NOT_NEGLIGIBLE")
    tol = float(err["tolerance"])  # type: ignore[arg-type]
    verdict, all_flags = classify_interval(summary, lower_bound=-tol, upper_bound=tol, policy=pol,
                                           extra_flags=flags)
    return {
        **err,
        "primary_interval": PRIMARY_INTERVAL,
        "mean_error": summary.point,
        "ci95": None if summary.lower is None else [summary.lower, summary.upper],
        "n_runs": summary.n_clusters,
        "mc_se_mean_error": mc_se_mean_error,
        "verdict": verdict,
        "flags": list(all_flags),
        "sensitivity": (
            dict(sensitivity) if sensitivity is not None else {"status": "NOT_COMPUTED_NON_FINAL"}
        ),
    }


def evaluate_cell(
    measured: Mapping[str, Mapping[str, Any]],
    predicted_by_model: Mapping[str, Mapping[str, Mapping[str, Any]]],
    *,
    metrics: Sequence[str] = METRICS,
    policy: UncertaintyPolicy | None = None,
    final_cell: bool = True,
    p99_min_completions: int | None = None,
    sensitivity_by_model: Mapping[str, Mapping[str, Mapping[str, object]]] | None = None,
) -> dict[str, object]:
    """All models of one cell. A model is adequate at the load when every metric is ``PASS``."""
    out: dict[str, object] = {}
    for model, predicted in predicted_by_model.items():
        rows = {
            metric: evaluate_metric(
                measured, predicted, metric, policy=policy, final_cell=final_cell,
                p99_min_completions=p99_min_completions,
                sensitivity=((sensitivity_by_model or {}).get(model) or {}).get(metric),
            )
            for metric in metrics
        }
        out[model] = {
            "metrics": rows,
            "adequate": set(metrics) == set(METRICS) and all(r["verdict"] == "PASS" for r in rows.values()),
        }
    return out


H3_BOUND: Final = 0.1
H3_HOLDS: Final = "HOLDS"
H3_REJECTED: Final = "REJECTED"
H3_UNDECIDED: Final = "UNDECIDED"


def _average_ranks(values: Sequence[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    pos = 0
    while pos < len(order):
        end = pos
        while end + 1 < len(order) and values[order[end + 1]] == values[order[pos]]:
            end += 1
        rank = 0.5 * (pos + end) + 1.0
        for idx in order[pos:end + 1]:
            ranks[idx] = rank
        pos = end + 1
    return ranks


def spearman_rho(x: Sequence[float], y: Sequence[float]) -> float:
    """Spearman rank correlation with average ranks for ties (Pearson correlation of ranks)."""
    if len(x) != len(y) or len(x) < 3:
        raise ValueError("Spearman correlation needs two aligned series of at least 3 values")
    rx, ry = _average_ranks([float(v) for v in x]), _average_ranks([float(v) for v in y])
    mx, my = math.fsum(rx) / len(rx), math.fsum(ry) / len(ry)
    sxx = math.fsum((a - mx) ** 2 for a in rx)
    syy = math.fsum((b - my) ** 2 for b in ry)
    if sxx == 0.0 or syy == 0.0:
        raise ValueError("Spearman correlation is undefined for a constant series")
    return math.fsum((a - mx) * (b - my) for a, b in zip(rx, ry, strict=True)) / math.sqrt(sxx * syy)


def h3_admission_independence(
    by_seed: Mapping[str, tuple[Sequence[float], Sequence[float]]],
    *,
    policy: UncertaintyPolicy | None = None,
) -> dict[str, object]:
    """H3 (DR-1 section 3, DR-5 R5.7): on SELECTION, is the residual of ln S under the M3 oracle
    kernel uncorrelated with A_i, the number of requests admitted while request i is in service?

    ``by_seed`` maps each SELECTION seed (47, 61, 79) to (residuals, A). One Spearman
    correlation per seed; the interval is the per-seed t interval (2 degrees of freedom with
    three seeds). HOLDS: the interval lies inside (-0.1, 0.1). REJECTED: it lies entirely outside
    [-0.1, 0.1]. Otherwise UNDECIDED. A rejection is reported as a failed assumption; it never
    changes the FINAL evaluation.
    """
    if len(by_seed) < 3:
        raise ValueError(f"H3 needs at least three SELECTION seeds, got {len(by_seed)}")
    rho = {str(seed): spearman_rho(res, adm) for seed, (res, adm) in sorted(by_seed.items())}
    summary = per_seed_t_interval(rho, policy=policy, final_cell=False)
    if summary.lower is None or summary.upper is None:
        status = H3_UNDECIDED
    elif -H3_BOUND < summary.lower and summary.upper < H3_BOUND:
        status = H3_HOLDS
    elif summary.lower > H3_BOUND or summary.upper < -H3_BOUND:
        status = H3_REJECTED
    else:
        status = H3_UNDECIDED
    return {
        "hypothesis": "H3",
        "split": "SELECTION",
        "spearman_by_seed": rho,
        "n_by_seed": {str(seed): len(res) for seed, (res, _) in sorted(by_seed.items())},
        "mean_spearman": summary.point,
        "ci95": None if summary.lower is None else [summary.lower, summary.upper],
        "degrees_of_freedom": summary.n_clusters - 1,
        "bound": H3_BOUND,
        "status": status,
        "flags": list(summary.flags),
        "used_to_change_final": False,
    }


def sign_flip_p_value(differences: Sequence[float]) -> float:
    """Exact two-sided sign-flip randomisation p-value of the mean (DR-5 section 5)."""
    values = [float(v) for v in differences]
    if not values:
        raise ValueError("no differences")
    observed = abs(math.fsum(values))
    hits = 0
    total = 0
    for signs in itertools.product((1.0, -1.0), repeat=len(values)):
        total += 1
        if abs(math.fsum(s * v for s, v in zip(signs, values, strict=True))) >= observed - 1e-15:
            hits += 1
    return hits / total


def paired_difference(
    errors_a: Mapping[str, float],
    errors_b: Mapping[str, float],
    *,
    absolute: bool = True,
    policy: UncertaintyPolicy | None = None,
    final_cell: bool = True,
) -> dict[str, object]:
    """R5.7: per-run difference |e_a| - |e_b| (or e_a - e_b) with the section 3 interval."""
    if set(errors_a) != set(errors_b) or not errors_a:
        raise ValueError("paired runs must be the same non-empty set")
    diff = {
        r: (abs(errors_a[r]) - abs(errors_b[r])) if absolute else (errors_a[r] - errors_b[r])
        for r in sorted(errors_a)
    }
    summary = per_seed_t_interval(diff, policy=policy, final_cell=final_cell)
    if summary.lower is None or summary.upper is None:
        direction = "UNDETERMINED"
    elif summary.upper < 0.0:
        direction = "A_SMALLER"
    elif summary.lower > 0.0:
        direction = "A_LARGER"
    else:
        direction = "UNDETERMINED"
    return {
        "difference_by_run": diff,
        "mean_difference": summary.point,
        "ci95": None if summary.lower is None else [summary.lower, summary.upper],
        "n_runs": summary.n_clusters,
        "flags": list(summary.flags),
        "direction": direction,
        "sign_flip_p_value": sign_flip_p_value(list(diff.values())),
    }


def first_n_by_arrival_index(rows: Sequence[Mapping[str, Any]], n: int = 2000) -> list[Mapping[str, Any]]:
    """E3<=2000 of DR-4 R4.9b: the first ``n`` measured requests by arrival index (never by
    completion order, which would favour short requests)."""
    ordered = sorted(rows, key=lambda r: int(r["attempt_index"]))
    return ordered[:n]


def e6_contrast(
    e6: Mapping[str, Mapping[str, Any]],
    e3_first_2000: Mapping[str, Mapping[str, Any]],
    *,
    policy: UncertaintyPolicy | None = None,
) -> dict[str, object]:
    """Measured burstiness effect per seed (DR-4 R4.9b), descriptive: Delta R(d0) and the relative
    change of mean T between E6 and the same seed's E3 run at 0.75 cut to its first 2 000
    requests. Both arguments map seed -> ``measured_summary``."""
    if set(e6) != set(e3_first_2000) or not e6:
        raise ValueError("E6 and E3<=2000 must cover the same seeds")
    seeds = sorted(e6)
    delta_r = {s: float(e6[s]["deadline_prob"]) - float(e3_first_2000[s]["deadline_prob"]) for s in seeds}
    rel_mean = {
        s: (float(e6[s]["mean_total_s"]) - float(e3_first_2000[s]["mean_total_s"]))
        / float(e3_first_2000[s]["mean_total_s"])
        for s in seeds
    }
    out: dict[str, object] = {"descriptive": True, "seeds": seeds}
    for name, values in (("delta_deadline_prob", delta_r), ("relative_change_mean_total", rel_mean)):
        summary = per_seed_t_interval(values, policy=policy, final_cell=True)
        out[name] = {
            "by_seed": values, "mean": summary.point,
            "ci95": None if summary.lower is None else [summary.lower, summary.upper],
            "flags": list(summary.flags),
        }
    return out


def lambda_max(
    d0_s: float,
    p_star: float,
    mu: Sequence[float],
    *,
    lam_low: float,
    lam_high: float,
    tol: float = 1e-6,
) -> dict[str, object]:
    """R5.8: largest arrival rate in [lam_low, lam_high] with stationary P(T <= d0) >= P*.

    Bisection on the stationary L1 chain (pass the L1-const rates for L1-const). The caller gives
    the range of rates whose P(T <= d0) verdict is PASS; outside it no value is reported.
    """
    if not 0.0 < lam_low < lam_high < float(mu[-1]):
        raise ValueError("need 0 < lam_low < lam_high < mu(K)")
    if not 0.0 < p_star < 1.0:
        raise ValueError("P* must be in (0, 1)")

    def prob(lam: float) -> float:
        return lps_sojourn_cdf((d0_s,), lam, mu).cdf[0]

    p_low, p_high = prob(lam_low), prob(lam_high)
    base = {"d0_s": d0_s, "p_star": p_star, "range_rps": [lam_low, lam_high], "descriptive": True}
    if p_low < p_star:
        return {**base, "lambda_max_rps": None, "status": "TARGET_NOT_MET_IN_RANGE"}
    if p_high >= p_star:
        return {**base, "lambda_max_rps": lam_high, "status": "AT_UPPER_END_OF_RANGE"}
    lo, hi = lam_low, lam_high
    while hi - lo > tol * lam_high:
        mid = 0.5 * (lo + hi)
        if prob(mid) >= p_star:
            lo = mid
        else:
            hi = mid
    return {**base, "lambda_max_rps": lo, "status": "INTERIOR"}


def build_report(
    cells: Mapping[str, Mapping[str, object]],
    *,
    d0_s: float,
    d0_definition: str,
    comparisons: Mapping[str, object] | None = None,
    descriptive: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Assemble the v4 report body: RQ labels of DR-1, verdicts from the per-seed t interval."""
    return {
        "schema_version": REPORT_SCHEMA_V4,
        "primary_interval": PRIMARY_INTERVAL,
        "sensitivity_role": "REPORTED_NOT_USED_FOR_VERDICTS",
        "rq_labels": dict(RQ_LABELS),
        "legacy_label_mapping": dict(LEGACY_LABEL_MAPPING),
        "d0_s": d0_s,
        "d0_definition": d0_definition,
        "tolerances": dict(FROZEN_THRESHOLDS),
        "rq2_cells": {cell: dict(models) for cell, models in cells.items()},
        "comparisons": dict(comparisons or {}),
        "descriptive": dict(descriptive or {}),
    }
