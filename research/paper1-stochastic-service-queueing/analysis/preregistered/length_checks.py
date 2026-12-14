"""Pre-registered TRAIN-only checks of the length model (Gap 1 record 2026-11-09, §1.4 and §1.5).

Values fixed on 2026-11-11 by delegation (record §4a): ``TOST_DELTA = 0.05`` (hazard odds ratio
per doubling of ``c_adm``), ``TOST_ALPHA = 0.05`` (central 90 % interval), ``TOST_B = 2000``
cluster-bootstrap resamples over runs, ``CAP_INVARIANCE_THRESHOLD = 0.95`` on P02/P06 prompt
pairs. Both procedures read TRAIN rows only and only report; neither changes the model
(§1.4 item 6). Changing a constant after TRAIN data exist requires a versioned amendment.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from analysis.main.length_model import (
    AnalysisContract,
    LengthModel,
    fit_length,
    pmf,
    require_split,
)

TOST_DELTA = 0.05
TOST_ALPHA = 0.05
TOST_B = 2000
TOST_SEED = 20261013
CAP_INVARIANCE_THRESHOLD = 0.95
CAP_INVARIANCE_LOW_CELL = "P02"
CAP_INVARIANCE_HIGH_CELL = "P06"
CAP_INVARIANCE_LOW_CAP = 32
CAP_INVARIANCE_HIGH_CAP = 1024
CAP_INVARIANCE_INPUT = 64
TOST_REFERENCE_X: dict[str, Any] = {
    "input_tokens": 256,
    "output_max_tokens": 128,
    "task_class": "SYNTHETIC_RETRIEVAL",
}
MIN_USABLE_FRACTION = 0.95

# Index of log(c_adm) in the raw hazard feature vector of analysis.main.length_model
# (log1p(step_n), log1p(input_tokens), log(c_adm), task one-hots); +1 for the intercept.
_C_ADM_RAW_INDEX = 2


def _natural_eos_completed(rows: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [
        r
        for r in rows
        if str(r.get("generation_mode", "NATURAL_EOS")) == "NATURAL_EOS"
        and bool(r.get("completed", True))
    ]


def cap_invariance_check(
    train_rows: Sequence[Mapping[str, Any]],
    *,
    threshold: float = CAP_INVARIANCE_THRESHOLD,
) -> dict[str, Any]:
    """§1.5: share of P02/P06 prompt pairs (same prompt_id, same seed) with N(cap 32) == min(N(cap 1024), 32).

    Reports per seed and overall; ``decision`` is PASS when the overall match rate is at least
    ``threshold``, FAIL below it, and INSUFFICIENT_PAIRS when no pair can be formed. A FAIL means
    ``max_tokens`` influences decoding on this stack and record §1.2 must be revisited before the
    length-model freeze; it never changes the model by itself.
    """
    require_split(train_rows, "TRAIN", caller="cap_invariance_check")
    rows = _natural_eos_completed(train_rows)
    low: dict[tuple[Any, str], int] = {}
    high: dict[tuple[Any, str], int] = {}
    for r in rows:
        if int(r.get("input_tokens", -1)) != CAP_INVARIANCE_INPUT:
            continue
        key = (r.get("replicate_seed"), str(r.get("prompt_id")))
        cap = int(r["output_max_tokens"])
        cell = str(r.get("cell_id", ""))
        if cell == CAP_INVARIANCE_LOW_CELL and cap == CAP_INVARIANCE_LOW_CAP:
            low[key] = int(r["output_tokens"])
        elif cell == CAP_INVARIANCE_HIGH_CELL and cap == CAP_INVARIANCE_HIGH_CAP:
            high[key] = int(r["output_tokens"])
    pairs = sorted(set(low) & set(high), key=lambda k: (str(k[0]), k[1]))
    per_seed: dict[Any, dict[str, Any]] = {}
    mismatched: list[str] = []
    matches = 0
    for seed, pid in pairs:
        ok = low[(seed, pid)] == min(high[(seed, pid)], CAP_INVARIANCE_LOW_CAP)
        entry = per_seed.setdefault(seed, {"n_pairs": 0, "matches": 0})
        entry["n_pairs"] += 1
        if ok:
            matches += 1
            entry["matches"] += 1
        else:
            mismatched.append(pid)
    for entry in per_seed.values():
        entry["match_rate"] = entry["matches"] / entry["n_pairs"]
    n_pairs = len(pairs)
    rate = matches / n_pairs if n_pairs else None
    if n_pairs == 0:
        decision = "INSUFFICIENT_PAIRS"
    else:
        decision = "PASS" if rate >= threshold else "FAIL"
    return {
        "procedure": "cap_invariance_check",
        "record": "docs/decisions/2026-11-09-paper1-gap1-gap6b-methodology-amendment.md §1.5",
        "rule": (
            f"N(cap {CAP_INVARIANCE_LOW_CAP}) == min(N(cap {CAP_INVARIANCE_HIGH_CAP}), "
            f"{CAP_INVARIANCE_LOW_CAP}) on {CAP_INVARIANCE_LOW_CELL}/{CAP_INVARIANCE_HIGH_CELL} "
            f"TRAIN pairs at input {CAP_INVARIANCE_INPUT}, matched by (replicate_seed, prompt_id)"
        ),
        "threshold": float(threshold),
        "n_pairs": n_pairs,
        "matches": matches,
        "match_rate": rate,
        "per_seed": per_seed,
        "mismatched_prompt_ids": sorted(set(mismatched)),
        "decision": decision,
        "decision_is_reporting_only": True,
    }


def _beta_c_adm(model: LengthModel) -> float:
    """Coefficient of log(c_adm) on the raw (unstandardised) scale."""
    w = model.weights[1 + _C_ADM_RAW_INDEX]
    sd = model.feature_stds[_C_ADM_RAW_INDEX]
    return float(w) / float(sd)


def _expected_n(model: LengthModel, x: Mapping[str, Any], c_adm: int) -> float:
    dist = pmf(
        model,
        {
            "input_tokens": int(x["input_tokens"]),
            "task_class": str(x["task_class"]),
            "generation_mode": "NATURAL_EOS",
        },
        {"c_adm": int(c_adm), "q_adm": 0},
        int(x["output_max_tokens"]),
    )
    return float(math.fsum(n * p for n, p in enumerate(dist)))


def _percentile(sorted_vals: Sequence[float], q: float) -> float:
    if not sorted_vals:
        return math.nan
    pos = q * (len(sorted_vals) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def bootstrap_index_sets(run_ids: Sequence[str], *, B: int, seed: int) -> list[list[str]]:
    """The B cluster-bootstrap index sets, drawn in the order the sequential loop drew them (one
    ``random.Random(seed)``, ``len(run_ids)`` ``randrange`` draws per resample). Drawing them all first and
    refitting afterwards consumes the RNG identically, because the refit never touches it (reviewer ruling
    2026-12-14 item 51)."""
    rng = random.Random(seed)
    return [[run_ids[rng.randrange(len(run_ids))] for _ in run_ids] for _ in range(B)]


# Worker state of the process pool (set once per worker by ``_init_refit_worker``; the parent never uses it).
_REFIT_STATE: dict[str, Any] = {}


def _refit_one(
    picked: Sequence[str],
    by_run: Mapping[str, Sequence[Mapping[str, Any]]],
    cfg: AnalysisContract,
    ref: Mapping[str, Any],
) -> tuple[bool, float, float]:
    """One bootstrap refit: (converged, OR_2, E[N | c_adm 16] - E[N | c_adm 1]); no warm start."""
    sample: list[Mapping[str, Any]] = []
    for rid in picked:
        sample.extend(by_run[rid])
    m = fit_length(sample, cfg)
    if not m.converged:
        return False, math.nan, math.nan
    return (True, math.exp(_beta_c_adm(m) * math.log(2.0)),
            _expected_n(m, ref, 16) - _expected_n(m, ref, 1))


def _init_refit_worker(by_run: Mapping[str, Sequence[Mapping[str, Any]]], cfg: AnalysisContract,
                       ref: Mapping[str, Any]) -> None:
    _REFIT_STATE.update(by_run=by_run, cfg=cfg, ref=ref)


def _refit_in_worker(picked: Sequence[str]) -> tuple[bool, float, float]:
    return _refit_one(picked, _REFIT_STATE["by_run"], _REFIT_STATE["cfg"], _REFIT_STATE["ref"])


def _bootstrap_refits(index_sets: Sequence[Sequence[str]], by_run: Mapping[str, Sequence[Mapping[str, Any]]],
                      cfg: AnalysisContract, ref: Mapping[str, Any], workers: int) -> list[tuple[bool, float, float]]:
    """The refits of ``index_sets``, returned in index order. ``workers`` 1 runs them in this process;
    more uses a spawn process pool whose ``map`` yields results in submission order. Each refit is the
    same pure-Python fit of the same rows, so the results do not depend on ``workers``."""
    if workers == 1 or len(index_sets) < 2:
        return [_refit_one(p, by_run, cfg, ref) for p in index_sets]
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor

    with ProcessPoolExecutor(max_workers=min(workers, len(index_sets)),
                             mp_context=multiprocessing.get_context("spawn"),
                             initializer=_init_refit_worker, initargs=(dict(by_run), cfg, dict(ref))) as pool:
        return list(pool.map(_refit_in_worker, index_sets))


def c_adm_equivalence_tost(
    train_rows: Sequence[Mapping[str, Any]],
    *,
    delta: float = TOST_DELTA,
    alpha: float = TOST_ALPHA,
    B: int = TOST_B,
    seed: int = TOST_SEED,
    contract: AnalysisContract | None = None,
    reference_x: Mapping[str, Any] | None = None,
    workers: int = 1,
) -> dict[str, Any]:
    """§1.4: TOST on the hazard odds ratio per doubling of c_adm, OR_2 = exp(beta * ln 2).

    The hazard model of Gap 1 (Option 1-A) is refitted to convergence without L2 penalty unless a
    ``contract`` is supplied (its ``l2_penalty`` is then reported). Uncertainty: cluster bootstrap
    resampling whole runs (``run_id``) with replacement, ``B`` refits, percentile interval at
    ``(alpha, 1 - alpha)``, i.e. the central ``1 - 2 alpha`` interval. Equivalence is declared iff
    that interval lies inside ``[1 / (1 + delta), 1 + delta]``. A non-converged point fit, fewer than
    ``MIN_USABLE_FRACTION * B`` converged resamples, or fewer than two runs make the result
    INCONCLUSIVE. Secondary (not a decision criterion): E[N] at the reference covariate for
    ``c_adm`` 1 vs 16 with its interval. The result is reported only (record §1.4 item 6).

    ``workers`` (reviewer ruling 2026-12-14 item 51, Category A): all B index sets are drawn first
    (``bootstrap_index_sets``), then the refits run in ``workers`` processes and are gathered in index
    order; the report is identical for every ``workers`` and does not record it.
    """
    require_split(train_rows, "TRAIN", caller="c_adm_equivalence_tost")
    if not (0.0 < alpha < 0.5):
        raise ValueError("alpha must be in (0, 0.5)")
    if delta <= 0.0:
        raise ValueError("delta must be positive")
    if B < 1:
        raise ValueError("B must be positive")
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise ValueError("workers must be a positive integer")
    cfg = contract or AnalysisContract(l2_penalty=0.0, max_iter=5000)
    ref = dict(reference_x or TOST_REFERENCE_X)
    rows = _natural_eos_completed(train_rows)
    if not rows:
        raise ValueError("no completed NATURAL_EOS TRAIN rows")
    by_run: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for r in rows:
        by_run[str(r.get("run_id", "default"))].append(r)
    run_ids = sorted(by_run)
    flags: list[str] = []

    point_model = fit_length(rows, cfg)
    if not point_model.converged:
        flags.append("NOT_CONVERGED")
    beta = _beta_c_adm(point_model)
    or2_point = math.exp(beta * math.log(2.0))
    en1 = _expected_n(point_model, ref, 1)
    en16 = _expected_n(point_model, ref, 16)

    or2_samples: list[float] = []
    diff_samples: list[float] = []
    n_failed = 0
    if len(run_ids) < 2:
        flags.append("FEWER_THAN_TWO_RUNS")
    else:
        index_sets = bootstrap_index_sets(run_ids, B=B, seed=seed)
        for converged, or2, diff in _bootstrap_refits(index_sets, by_run, cfg, ref, workers):
            if not converged:
                n_failed += 1
                continue
            or2_samples.append(or2)
            diff_samples.append(diff)
    n_usable = len(or2_samples)
    if len(run_ids) >= 2 and n_usable < MIN_USABLE_FRACTION * B:
        flags.append("LOW_USABLE_RESAMPLES")
    lower_bound = 1.0 / (1.0 + delta)
    upper_bound = 1.0 + delta
    if n_usable:
        s_or = sorted(or2_samples)
        ci = (_percentile(s_or, alpha), _percentile(s_or, 1.0 - alpha))
        s_d = sorted(diff_samples)
        diff_ci = (_percentile(s_d, alpha), _percentile(s_d, 1.0 - alpha))
    else:
        ci = (math.nan, math.nan)
        diff_ci = (math.nan, math.nan)
    if flags:
        decision = "INCONCLUSIVE"
    elif lower_bound <= ci[0] and ci[1] <= upper_bound:
        decision = "EQUIVALENT"
    elif ci[1] < lower_bound or ci[0] > upper_bound:
        decision = "NOT_EQUIVALENT"
    else:
        decision = "INCONCLUSIVE"
        flags.append("CI_STRADDLES_EQUIVALENCE_BOUND")
    return {
        "procedure": "c_adm_equivalence_tost",
        "record": "docs/decisions/2026-11-09-paper1-gap1-gap6b-methodology-amendment.md §1.4, §4a",
        "estimand": "hazard odds ratio per doubling of c_adm, OR_2 = exp(beta_c_adm * ln 2)",
        "delta": float(delta),
        "alpha": float(alpha),
        "ci_level": 1.0 - 2.0 * alpha,
        "B": int(B),
        "seed": int(seed),
        "estimator": {
            "l2_penalty": float(cfg.l2_penalty),
            "max_iter": int(cfg.max_iter),
            "learning_rate": float(cfg.learning_rate),
            "tol": float(cfg.tol),
        },
        "n_runs": len(run_ids),
        "n_rows": len(rows),
        "point_converged": bool(point_model.converged),
        "point_iterations": int(point_model.iterations),
        "beta_c_adm": beta,
        "or2_point": or2_point,
        "or2_ci": ci,
        "equivalence_bounds": (lower_bound, upper_bound),
        "n_usable": n_usable,
        "n_failed_resamples": n_failed,
        "secondary_expected_n": {
            "reference": ref,
            "c_adm_1": {"point": en1},
            "c_adm_16": {"point": en16},
            "difference_point": en16 - en1,
            "difference_ci": diff_ci,
        },
        "flags": flags,
        "decision": decision,
        "decision_is_reporting_only": True,
    }


__all__ = [
    "CAP_INVARIANCE_THRESHOLD",
    "TOST_ALPHA",
    "TOST_B",
    "TOST_DELTA",
    "TOST_SEED",
    "bootstrap_index_sets",
    "c_adm_equivalence_tost",
    "cap_invariance_check",
]
