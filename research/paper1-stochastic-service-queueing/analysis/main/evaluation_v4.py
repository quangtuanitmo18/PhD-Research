"""v4 evaluation layer: per-run error estimand, primary per-seed t interval, verdicts, paired
comparisons and report labels (signed DR-5 sections 1-6, DR-1 section 2, DR-4 R4.9b).

Inputs are per-run summaries produced by ``queue_models.run_metrics`` on the measured side and by
the simulated models (mean over replications of the same function, DR-2 section 6) on the
predicted side. Nothing here reads request rows of the FINAL split: the caller builds the per-run
summaries after the freeze receipt has been verified.
"""

from __future__ import annotations

import bisect
import hashlib
import itertools
import math
import random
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


# ------------------------------------------------------------------------------------------------
# H3 as amended (signed H3 amendment 2026-12-07, §2-§3, §5, §6, §9). Fixed before DEV.

H3_SEEDS: Final = (47, 61, 79)
H3_LOADS: Final = (0.40, 0.75, 0.92)
H3_NULL_BIASED_LOAD: Final = 0.92  # §4: under no interference the per-run R centres near -0.11 here
H3_REPLACEMENT_SEEDS: Final = (127, 131, 137)
H3_NOT_EVALUATED: Final = "NOT_EVALUATED"
H3_NO_QUALIFIED_KERNEL: Final = "NO_QUALIFIED_KERNEL"
H3_PERMUTATIONS: Final = 200  # §5: at least 200, fixed deterministic seed
# §5 fixes "a fixed deterministic seed" without a value; this is the seed of the signed evidence
# bundle docs/evidence/h3-amendment-2026-12-07/scripts/pilot2_check.py (PERM_SEED).
H3_PERMUTATION_SEED: Final = 20261207
H3_K: Final = 16
H3_STATISTIC: Final = "nominal-arrival-exposure-centred predicted-window admission count"
# Signed clarification note of 2026-12-08 line 1 (record 1 of 2026-12-07 §6.1 a): a replacement run (seeds
# 127/131/137) takes the lost run's place; its R replaces the lost run's R_{s,l}, and it is labelled as such.
H3_REPLACEMENT_UNLABELLED: Final = (
    "REPLACEMENT_RUN_UNLABELLED: a replacement run (seeds 127/131/137) enters H3 only in the place of the run it "
    "replaces, given as replacement_of (lost run id) and replaces_seed (signed note of 2026-12-08 line 1)"
)


def _spearman_or_none(x: Sequence[float], y: Sequence[float]) -> float | None:
    try:
        return spearman_rho(x, y)
    except ValueError:
        return None


def _ols_slope(y: Sequence[float], x: Sequence[float]) -> float | None:
    if len(x) < 2:
        return None
    mx, my = math.fsum(x) / len(x), math.fsum(y) / len(y)
    sxx = math.fsum((a - mx) ** 2 for a in x)
    if sxx == 0.0:
        return None
    return math.fsum((a - mx) * (b - my) for a, b in zip(x, y, strict=True)) / sxx


class _AdmissionIndex:
    """The run's FIRST_SCHEDULED admission times (ns, relative to the run's first admission), with
    the members of each decision_id, for the window counts of H3 §2.4."""

    def __init__(self, admissions: Sequence[tuple[int, str | None]]) -> None:
        if not admissions:
            raise ValueError("H3: a run without FIRST_SCHEDULED admissions")
        self.t0 = min(int(t) for t, _d in admissions)
        self.times = sorted(int(t) - self.t0 for t, _d in admissions)
        self.members: dict[str, list[int]] = {}
        for t, d in admissions:
            if d is not None:
                self.members.setdefault(str(d), []).append(int(t) - self.t0)
        self.t_max = self.times[-1]

    def count(self, t_i: int, decision_id: str | None, end: float) -> int:
        """#{j : t_i < t_j <= end, decision_id_j != decision_id_i} (j != i since t_j > t_i)."""
        lo = bisect.bisect_right(self.times, t_i)
        hi = bisect.bisect_right(self.times, end)
        count = hi - lo
        if decision_id is not None:
            group = self.members.get(str(decision_id), ())
            count -= sum(1 for t in group if t_i < t <= end)
        return count


def h3_run_series(
    requests: Sequence[Mapping[str, Any]],
    admissions: Sequence[tuple[int, str | None]],
    *,
    lambda_r_rps: float,
    run_id: str,
    n_permutations: int = H3_PERMUTATIONS,
    permutation_seed: int = H3_PERMUTATION_SEED,
    k: int = H3_K,
) -> dict[str, Any]:
    """H3 for one OPEN-DEV SELECTION run (H3 amendment §2, §3 item 1, §5 per-run diagnostics).

    ``requests``: the completed, state-qualified NATURAL_EOS requests i of the run, each with
    ``native_scheduled_ns`` (t_adm,i), ``decision_id``, ``s_hat_s`` (E[S_i | x, z, N] under the frozen
    winning kernel), ``e_log_s`` (E[ln S_i | x, z, N]), ``service_s`` (S_i), ``c_adm``, ``q_adm``.
    ``admissions``: (native_scheduled_ns, decision_id) of every FIRST_SCHEDULED admission of the run's
    measurement requests (the j of §2.4). ``lambda_r_rps`` = rho_nom,r x lambda_cap (§2.6).

    Returns the kept series (r_i, Delta A_i), R = Spearman(r, Delta A) over the interior requests
    (§2.5, excluded count reported) and the per-run diagnostics of §5.
    """
    if not (isinstance(lambda_r_rps, (int, float)) and math.isfinite(lambda_r_rps) and lambda_r_rps > 0):
        raise ValueError(f"H3: {run_id}: lambda_r must be a positive finite rate, got {lambda_r_rps!r}")
    index = _AdmissionIndex(admissions)
    kept: list[dict[str, float | int | str | None]] = []
    excluded = 0
    for req in requests:
        t_i = int(req["native_scheduled_ns"]) - index.t0
        s_hat = float(req["s_hat_s"])
        end = t_i + s_hat * 1e9
        if end > index.t_max:  # §2.5 interior filter (right-censoring)
            excluded += 1
            continue
        a_pred = index.count(t_i, req.get("decision_id"), end)
        r = math.log(float(req["service_s"])) - float(req["e_log_s"])
        kept.append({"t": t_i, "decision_id": req.get("decision_id"), "s_hat": s_hat, "r": r, "a_pred": a_pred,
                     "delta_a": a_pred - float(lambda_r_rps) * s_hat, "e_log_s": float(req["e_log_s"]),
                     "s_obs": float(req["service_s"]), "c_adm": int(req["c_adm"]), "q_adm": int(req["q_adm"])})
    residuals = [float(x["r"]) for x in kept]
    delta_a = [float(x["delta_a"]) for x in kept]
    try:
        r_value = spearman_rho(residuals, delta_a)
    except ValueError as exc:
        raise ValueError(f"H3: {run_id}: R is undefined over {len(kept)} interior requests ({exc})") from exc
    slope = _ols_slope(residuals, delta_a)
    # realised window (the originally signed A_i) and its fixed-trace permutation reference (§5)
    realised = [index.count(int(x["t"]), x["decision_id"], int(x["t"]) + float(x["s_obs"]) * 1e9) for x in kept]
    rng = random.Random(int.from_bytes(hashlib.sha256(f"{permutation_seed}|{run_id}".encode()).digest()[:8], "big"))
    perm: list[float] = []
    for _ in range(n_permutations):
        shuffled = residuals[:]
        rng.shuffle(shuffled)
        a_perm = [index.count(int(x["t"]), x["decision_id"], int(x["t"]) + math.exp(float(x["e_log_s"]) + rp) * 1e9)
                  for x, rp in zip(kept, shuffled, strict=True)]
        value = _spearman_or_none(shuffled, a_perm)
        if value is not None:
            perm.append(value)
    perm.sort()
    strata: dict[str, dict[str, Any]] = {}
    for name, test in (("C_adm<K", lambda c, q: c < k), ("C_adm=K,Q_adm=0", lambda c, q: c == k and q == 0),
                       ("C_adm=K,Q_adm>0", lambda c, q: c == k and q > 0)):
        idx = [i for i, x in enumerate(kept) if test(int(x["c_adm"]), int(x["q_adm"]))]
        strata[name] = {"n": len(idx), "R": _spearman_or_none([residuals[i] for i in idx], [delta_a[i] for i in idx])
                        if len(idx) >= 3 else None}
    return {
        "run_id": run_id,
        "lambda_r_rps": float(lambda_r_rps),
        "n_kept": len(kept),
        "n_excluded_interior": excluded,
        "residuals": residuals,
        "delta_a": delta_a,
        "R": r_value,
        "uncentred_spearman_r_a_pred": _spearman_or_none(residuals, [float(x["a_pred"]) for x in kept]),
        "spearman_r_s_hat": _spearman_or_none(residuals, [float(x["s_hat"]) for x in kept]),
        "slope_b": slope,
        "slope_pct_per_admission": None if slope is None else 100.0 * (math.exp(slope) - 1.0),
        "realised_window": {
            "spearman_r_a_realised": _spearman_or_none(residuals, [float(a) for a in realised]),
            "permutation_reference": {
                "n_permutations": len(perm), "seed": permutation_seed,
                "mean": math.fsum(perm) / len(perm) if perm else None,
                "q025": perm[int(0.025 * len(perm))] if perm else None,
                "q975": perm[max(0, int(0.975 * len(perm)) - 1)] if perm else None,
                "reading": "diagnostic reference with the trace fixed, not an exact causal null (H3 §5)",
            },
        },
        "admission_state_strata": strata,
    }


def h3_not_evaluated(reason: str) -> dict[str, object]:
    """H3 recorded NOT_EVALUATED (§2.7: no qualified kernel)."""
    return {"hypothesis": "H3", "split": "SELECTION", "status": H3_NOT_EVALUATED, "reason": reason,
            "used_to_change_final": False}


def _interval(values: Mapping[str, float], policy: UncertaintyPolicy | None) -> dict[str, object]:
    summary = per_seed_t_interval(dict(values), policy=policy, final_cell=False)
    return {"mean": summary.point, "ci95": None if summary.lower is None else [summary.lower, summary.upper],
            "degrees_of_freedom": summary.n_clusters - 1, "flags": list(summary.flags)}


def _h3_status(summary: Any) -> str:
    """§3 item 4: HOLDS inside (-0.1, 0.1); REJECTED entirely outside [-0.1, 0.1]; otherwise UNDECIDED."""
    if summary.lower is None or summary.upper is None:
        return H3_UNDECIDED
    if -H3_BOUND < summary.lower and summary.upper < H3_BOUND:
        return H3_HOLDS
    if summary.lower > H3_BOUND or summary.upper < -H3_BOUND:
        return H3_REJECTED
    return H3_UNDECIDED


def h3_admission_independence(
    runs: Mapping[str, Mapping[str, Any]],
    *,
    kernel_family: str,
    kernel_dispersion: float,
    policy: UncertaintyPolicy | None = None,
    fewer_selection_runs: Mapping[str, Any] | None = None,
) -> dict[str, object]:
    """H3 (DR-1 section 3 as amended by the signed H3 amendment of 2026-12-07, DR-5 R5.7).

    ``runs`` maps each OPEN-DEV SELECTION run of main7b to ``{"seed", "rho_nom", "series"}``, where
    ``series`` is ``h3_run_series``. The nine runs must be exactly one per seed {47, 61, 79} and load
    {0.40, 0.75, 0.92} (§2, §3). A replacement run (seed 127/131/137) also carries ``replacement_of`` (the lost
    run's id) and ``replaces_seed`` (its seed): its R is the lost run's R_{s,l}, and the result labels it under
    ``replacements`` and in its ``per_run`` entry (signed note of 2026-12-08 line 1); without replacements the
    result has neither key. R_{s,l} is the run's Spearman(r, Delta A); R-bar_s the mean over the
    three loads (§3 item 2); the 95 % t interval over the three R-bar_s has 2 degrees of freedom
    (§3 item 3). HOLDS: inside (-0.1, 0.1); REJECTED: entirely outside [-0.1, 0.1]; otherwise UNDECIDED
    (§3 item 4). The verdict carries the sign of the mean (§3 item 6) and the winning kernel's
    dispersion (§6). The §5 diagnostics are reported beside it and gate nothing. H3 never changes
    the FINAL evaluation (§3 item 5).

    ``fewer_selection_runs`` (signed FEWER_SELECTION_RUNS record of 2026-12-09 §2, H3 row; §3): the flag block
    of the runs still lost after the replacement rule. Those runs are absent; R-bar_s of a seed that lost a run
    is the mean of R over its remaining loads; the interval over the three seeds is unchanged; a reference-only
    result with every such seed dropped is reported under ``seed_dropped_reference`` and never decides H3.
    Without the block the result is unchanged (none of the keys ``fewer_selection_runs``,
    ``R_bar_n_loads_by_seed``, ``seed_dropped_reference``).
    """
    lost_slots: set[tuple[int, float]] = set()
    if fewer_selection_runs is not None:
        from analysis.main.pipeline_v4 import fewer_runs_lost_slots, fewer_runs_scope_check

        lost_slots = {(s, round(x, 6)) for s, x in fewer_runs_lost_slots(fewer_selection_runs)}
        fewer_runs_scope_check(sorted(lost_slots))
    cells: dict[tuple[int, float], str] = {}
    replacements: dict[str, dict[str, Any]] = {}
    for run_id, run in sorted(runs.items()):
        seed, load = int(run["seed"]), round(float(run["rho_nom"]), 6)
        if seed in H3_REPLACEMENT_SEEDS:
            lost, slot = run.get("replacement_of"), run.get("replaces_seed")
            if not isinstance(lost, str) or not lost or type(slot) is not int:
                raise ValueError(f"H3: run {run_id}: {H3_REPLACEMENT_UNLABELLED}")
            replacements[run_id] = {"replacement_of": lost, "replacement_seed": seed, "slot_seed": slot,
                                    "load": f"{load:.2f}"}
            seed = slot
        elif "replacement_of" in run or "replaces_seed" in run:
            raise ValueError(f"H3: run {run_id} (seed {seed}) is labelled as a replacement but has no replacement seed")
        if seed not in H3_SEEDS or load not in {round(x, 6) for x in H3_LOADS}:
            raise ValueError(f"H3: run {run_id} (seed {seed}, load {load}) is not an OPEN-DEV SELECTION run of H3")
        if (seed, load) in cells:
            raise ValueError(f"H3: seed {seed} load {load} has two runs ({cells[(seed, load)]}, {run_id})")
        cells[(seed, load)] = run_id
    want = {(s, round(x, 6)) for s in H3_SEEDS for x in H3_LOADS} - lost_slots
    if set(cells) != want:
        tail = f", unexpected {sorted(set(cells) - want)} (FEWER_SELECTION_RUNS lost runs)" if lost_slots else ""
        raise ValueError(f"H3 needs one run per seed {list(H3_SEEDS)} and load {list(H3_LOADS)}; "
                         f"missing {sorted(want - set(cells))}{tail}")

    def loads_of(s: int) -> list[float]:
        return [x for x in H3_LOADS if (s, round(x, 6)) in cells]

    def seeds_at(x: float) -> list[int]:
        return [s for s in H3_SEEDS if (s, round(x, 6)) in cells]

    r_by_seed_load = {s: {x: float(runs[cells[(s, round(x, 6))]]["series"]["R"]) for x in loads_of(s)} for s in H3_SEEDS}
    r_bar = {str(s): math.fsum(r_by_seed_load[s].values()) / len(r_by_seed_load[s]) for s in H3_SEEDS}
    summary = per_seed_t_interval(r_bar, policy=policy, final_cell=False)
    status = _h3_status(summary)
    mean = float(summary.point) if summary.point is not None else math.nan
    sign = "POSITIVE" if mean > 0 else "NEGATIVE" if mean < 0 else "ZERO"
    series = {run_id: runs[run_id]["series"] for run_id in cells.values()}
    per_load: dict[str, Any] = {}
    for x in H3_LOADS:
        runs_at = {str(s): series[cells[(s, round(x, 6))]] for s in seeds_at(x)}
        slopes = {s: v["slope_b"] for s, v in runs_at.items()}
        slope_block: dict[str, Any] = {"b_by_seed": slopes}
        if all(b is not None for b in slopes.values()):
            slope_block.update(_interval({s: float(b) for s, b in slopes.items()}, policy))
            slope_block["pct_by_seed"] = {s: 100.0 * (math.exp(float(b)) - 1.0) for s, b in slopes.items()}
        per_load[f"{x:.2f}"] = {
            "R_by_seed": {s: float(v["R"]) for s, v in runs_at.items()},
            **_interval({s: float(v["R"]) for s, v in runs_at.items()}, policy),
            "null_biased": x == H3_NULL_BIASED_LOAD,
            "slope": slope_block,
        }
    pooled = {}
    for s in H3_SEEDS:
        rs = [v for x in loads_of(s) for v in series[cells[(s, round(x, 6))]]["residuals"]]
        da = [v for x in loads_of(s) for v in series[cells[(s, round(x, 6))]]["delta_a"]]
        pooled[str(s)] = _spearman_or_none(rs, da)
    per_run = {
        run_id: {
            "seed": int(runs[run_id]["seed"]), "rho_nom": x, "R": float(v["R"]), "n_kept": v["n_kept"],
            "n_excluded_interior": v["n_excluded_interior"],
            **{key: v[key] for key in ("uncentred_spearman_r_a_pred", "spearman_r_s_hat", "slope_b",
                                       "slope_pct_per_admission", "realised_window", "admission_state_strata")},
            **({"replacement_of": replacements[run_id]["replacement_of"]} if run_id in replacements else {}),
        }
        for (_s, x), run_id in sorted(cells.items()) for v in (series[run_id],)
    }
    result: dict[str, Any] = {
        "hypothesis": "H3",
        "split": "SELECTION",
        "statistic": H3_STATISTIC,
        "R_by_seed_and_load": {str(s): {f"{x:.2f}": r for x, r in loads.items()} for s, loads in r_by_seed_load.items()},
        "R_bar_by_seed": r_bar,
        "mean_R_bar": summary.point,
        "sign_of_mean": sign,
        "ci95": None if summary.lower is None else [summary.lower, summary.upper],
        "degrees_of_freedom": summary.n_clusters - 1,
        "bound": H3_BOUND,
        "status": status,
        "flags": list(summary.flags),
        "negative_rejection_reading": (
            "consistent with a request freeing its own slot inside its own window (H3 §3 item 6, §4); not "
            "read as evidence of batch interference" if status == H3_REJECTED and sign == "NEGATIVE" else None
        ),
        "kernel": {
            "family": kernel_family,
            "dispersion": float(kernel_dispersion),
            "reading": "a HOLDS reads as no detectable association at this residual width (H3 §6, §4 sweep)",
        },
        "diagnostics": {
            "per_load": per_load,
            "pooled_across_loads_spearman_by_seed": pooled,
            "per_run": per_run,
            "gating": False,
        },
        "used_to_change_final": False,
    }
    if replacements:
        # signed note of 2026-12-08 line 1: the replacement is labelled as such
        result["replacements"] = replacements
    if fewer_selection_runs is not None:
        # signed FEWER_SELECTION_RUNS record §2 (H3 row) and §3
        dropped = sorted({s for s, _x in lost_slots})
        ref = per_seed_t_interval({k: v for k, v in r_bar.items() if int(k) not in dropped}, policy=policy,
                                  final_cell=False)
        result["fewer_selection_runs"] = dict(fewer_selection_runs)
        result["R_bar_n_loads_by_seed"] = {str(s): len(r_by_seed_load[s]) for s in H3_SEEDS}
        result["seed_dropped_reference"] = {
            "decides_h3": False,
            "seeds_dropped": dropped,
            "R_bar_by_seed": {k: v for k, v in r_bar.items() if int(k) not in dropped},
            "mean_R_bar": ref.point,
            "ci95": None if ref.lower is None else [ref.lower, ref.upper],
            "degrees_of_freedom": ref.n_clusters - 1,
            "flags": list(ref.flags),
            "status_if_read_alone": _h3_status(ref),
            "reading": "reference only (FEWER_SELECTION_RUNS record of 2026-12-09 §2): every seed that lost a run "
                       "is dropped; it never decides H3",
        }
    return result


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
