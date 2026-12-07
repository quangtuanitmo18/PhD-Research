"""S7 capacity sensitivity (signed sample-size record 2026-12-04, §5 S5-S7, 6D.9; item 15 of 6D.11).

Part 1: the Wald interval of mu_hat(16), mu_hat(16) (1 +- 1.96 / sqrt(D16)), which ignores serial
dependence and server noise, and the batch-means SE reported beside it (descriptive; method of
``docs/evidence/sample-size-planning-2026-12-04/scripts/mu16_se.py``). mu_hat(16) comes from the
TRAIN runs of the mu stages through ``estimate_mu`` (DR-2 R2.5); nothing here reads SELECTION or
FINAL rows. ``analysis.main.service_rate`` is used read-only.

Part 2: the perturbation. A uniform speed factor f is applied to every model (all mu_hat(c) of L1
and L1-const; every service time drawn from the M3 kernel, online and oracle, divided by f). The
verdicts at E3 0.85 and 0.92 are recomputed at both Wald ends and at the S6 closing-to-opening
capacity ratio, and each is labelled ROBUST or CAPACITY_SENSITIVE. Verdicts from runs after a
host change are marked (6D.9). A-1 is unchanged, the primary verdict is never changed by S7, and
the stationary lambda_max is not recomputed. ``s7_report`` is called by the FINAL evaluation glue
(item 17), which owns ``predict``.
"""

from __future__ import annotations

import argparse
import bisect
import json
import math
import statistics
import sys
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from analysis.main.evaluation_v4 import evaluate_metric, p99_completion_floor
from analysis.main.service_rate import (
    TrajectoryIntegrityError,
    Window,
    _replay,
    estimate_mu,
    occupancy_counts,
    running_trajectory,
)
from analysis.main.uncertainty import V4_CAMPAIGN_CONTRACT, UncertaintyPolicy
from analysis.preregistered import diagnostics_v4

K16: Final = 16
BATCHES_DEFAULT: Final = 20
Z95: Final = 1.96
WALD_NOTE: Final = "Wald; ignores serial dependence and server noise (sample-size record §5 S7)"
COMPUTED, NOT_COMPUTED = "COMPUTED", "NOT_COMPUTED"
SCHEMA_MU16: Final = "paper1-s7-mu16-v1"
SCHEMA_S7: Final = "paper1-s7-capacity-sensitivity-v1"
S7_CELLS: Final = ("E3:0.85", "E3:0.92")
ROBUST: Final = "ROBUST"
CAPACITY_SENSITIVE: Final = "CAPACITY_SENSITIVE"
S6_RATIO_NOT_AVAILABLE: Final = "S6_RATIO_NOT_AVAILABLE"
S7_SENSITIVITY_BLOCK: Final = {"status": "NOT_COMPUTED_S7_PERTURBATION"}
NOT_ASSESSED: Final = "NOT_ASSESSED"
# Blocking flags that come from the measured runs alone, so no speed factor can change them.
F_INDEPENDENT_FLAGS: Final = ("INSUFFICIENT_CLUSTERS", "INSUFFICIENT_COMPLETIONS", "CENSORED_TAIL", "CENSORED_MEAN")
HALF_WIDTH_BASIS: Final = "D16 at c = 16 (sample-size record §5 S7)"


def mu16_wald_interval(d16: int, mu16: float) -> dict[str, Any]:
    """mu_hat(16) (1 +- 1.96 / sqrt(D16)) and the two speed factors of S7 (§5 S5, S7)."""
    if isinstance(d16, bool) or not isinstance(d16, int) or d16 < 1:
        raise ValueError(f"D16 must be a positive int, got {d16!r}")
    if isinstance(mu16, bool) or not isinstance(mu16, (int, float)) or not math.isfinite(mu16) or mu16 <= 0:
        raise ValueError(f"mu_hat(16) must be finite and positive, got {mu16!r}")
    h = Z95 / math.sqrt(d16)
    return {
        "mu_hat": float(mu16),
        "d16": d16,
        "rel_half_width": h,
        "lower": float(mu16) * (1.0 - h),
        "upper": float(mu16) * (1.0 + h),
        "factors": {"wald_lower": 1.0 - h, "wald_upper": 1.0 + h},
        "note": WALD_NOTE,
    }


def _deaths_with_cumulative_time(
    events: Sequence[Mapping[str, Any]], window: Window, initial_ids: Collection[str], k: int
) -> tuple[list[float], float]:
    """Cumulative c = k time (from this run's window start) at each death attributed to c = k,
    attributed exactly as ``occupancy_counts`` does, and the run's total c = k time."""
    segments = running_trajectory(events, window, initial_running_ids=initial_ids)
    starts = [s for s, _e, _c in segments]
    cum_at_start: list[float] = []
    total = 0.0
    for start_s, end_s, count in segments:
        if count > k:
            raise TrajectoryIntegrityError(f"running count {count} exceeds K={k}")
        cum_at_start.append(total)
        if count == k:
            total += end_s - start_s
    times: list[float] = []
    for t_ns, before, _after, step_deaths in _replay(events, known_ids=None, initial_running_ids=initial_ids):
        if not step_deaths or not (window.start_ns < t_ns <= window.end_ns):
            continue
        if before > k:
            raise TrajectoryIntegrityError(f"running count {before} exceeds K={k}")
        if before != k:
            continue
        t_rel = (t_ns - window.start_ns) * 1e-9
        i = max(bisect.bisect_right(starts, t_rel) - 1, 0)
        start_s, end_s, count = segments[i]
        cum = cum_at_start[i] + (min(t_rel, end_s) - start_s if count == k else 0.0)
        times.extend([cum] * step_deaths)
    return times, total


def mu16_batch_means(
    runs: Sequence[tuple[Sequence[Mapping[str, Any]], Window, Collection[str]]],
    *,
    k: int = K16,
    batches: int = BATCHES_DEFAULT,
) -> dict[str, Any]:
    """Batch-means relative SE of mu_hat(k) over equal-time batches of the concatenated c = k time.

    Runs are taken in the given order. Batch b covers cumulative c = k time [b tau/B, (b+1) tau/B);
    a death goes to the batch of its cumulative time, clamped to B - 1.
    rel_se = stdev(D_b / (tau/B)) / sqrt(B) / (D / tau). Descriptive only (§5 S5, S7).
    """
    if isinstance(batches, bool) or not isinstance(batches, int) or batches < 2:
        raise ValueError(f"batches must be an int >= 2, got {batches!r}")
    death_times: list[float] = []
    offset = 0.0
    for events, window, initial_ids in runs:
        times, total = _deaths_with_cumulative_time(events, window, initial_ids, k)
        death_times.extend(offset + t for t in times)
        offset += total
    d, tau = len(death_times), offset
    out: dict[str, Any] = {"d16": d, "tau16_s": tau, "mu_hat_raw": None, "rel_se_batch_means": None,
                           "batch_counts": None, "batches": batches, "k": k, "role": "DESCRIPTIVE"}
    if d == 0 or tau <= 0.0:
        out["reason"] = f"no death or no time at c = {k}"
        return out
    width = tau / batches
    counts = [0] * batches
    for t in death_times:
        counts[min(max(int(t / width), 0), batches - 1)] += 1
    mu = d / tau
    rates = [c / width for c in counts]
    out.update(mu_hat_raw=mu, batch_counts=counts,
               rel_se_batch_means=statistics.stdev(rates) / math.sqrt(batches) / mu)
    return out


def mu16_from_traces(
    traces: Sequence[tuple[str, Sequence[Mapping[str, Any]], Window, Collection[str]]],
    *,
    k: int = K16,
    batches: int = BATCHES_DEFAULT,
) -> dict[str, Any]:
    """Both blocks from TRAIN traces (run_id, events, window, initial running ids), in the given order.

    A run that fails the reconstruction gate (R2.2) contributes nothing and is listed. The Wald
    interval uses ``estimate_mu`` (mu_hat(k) = used[k-1], D_k); it is not computed when the
    estimate is not qualified.
    """
    counted, accepted, rejected = [], [], []
    for run_id, events, window, initial_ids in traces:
        try:
            counts = occupancy_counts(events, window, k, initial_running_ids=initial_ids)
            _deaths_with_cumulative_time(events, window, initial_ids, k)
        except (TrajectoryIntegrityError, KeyError, TypeError, ValueError) as exc:
            rejected.append({"run_id": run_id, "reason": f"reconstruction gate: {exc}"})
            continue
        counted.append({"run_id": run_id, "split": "TRAIN", "counts": counts})
        accepted.append((events, window, initial_ids))
    if not counted:
        reason = "no run passed the reconstruction gate"
        return {"status": NOT_COMPUTED, "reason": reason, "runs": [], "rejected_runs": rejected,
                "wald": {"status": NOT_COMPUTED, "reason": reason},
                "batch_means": {"status": NOT_COMPUTED, "reason": reason, "role": "DESCRIPTIVE"}}
    estimate = estimate_mu(counted, k)
    d_k, mu_k = estimate.completions[k - 1], estimate.used[k - 1]
    if estimate.status != "QUALIFIED" or mu_k is None or d_k < 1:
        wald: dict[str, Any] = {"status": NOT_COMPUTED, "d16": d_k,
                                "reason": f"mu_hat({k}) not qualified: {estimate.reason}"}
    else:
        # Record §5 S7: mu_hat(16) (1 +- 1.96 / sqrt(D16)). The centre is the value used by the
        # queue models (the isotonic one); the half-width uses D16 of level 16 alone, also when
        # PAVA pooled level 16 with lower levels. The raw D16 / tau16 is reported beside it.
        wald = {"status": COMPUTED, **mu16_wald_interval(d_k, float(mu_k)),
                "mu_hat_raw": estimate.raw[k - 1], "isotonic_changed": estimate.isotonic_changed,
                "half_width_basis": HALF_WIDTH_BASIS}
    return {
        "status": COMPUTED,
        "reason": f"{len(counted)} TRAIN run(s); estimate {estimate.status}",
        "runs": [r["run_id"] for r in counted],
        "rejected_runs": rejected,
        "estimate_status": estimate.status,
        "wald": wald,
        "batch_means": mu16_batch_means(accepted, k=k, batches=batches),
    }


def mu16_section(campaign_dir: Path, asset_root: Path, *, model_id: str = "main7b") -> dict[str, Any]:
    """mu_hat(16): Wald interval and batch-means SE from the TRAIN runs of ``diagnostics_v4.MU_STAGES``."""
    from analysis.preregistered.campaign_rows import load_rows
    from analysis.preregistered.raw_bundle_fields_v4 import read_raw_fields

    campaign_dir, asset_root = Path(campaign_dir), Path(asset_root)
    loaded = load_rows(campaign_dir, asset_root, splits=("TRAIN",))
    raws = read_raw_fields(campaign_dir, loaded)
    run_ids = sorted(
        run_id for run_id in loaded.used_runs
        if str(loaded.run_meta[run_id].get("model_id")) == model_id
        and str(loaded.run_meta[run_id].get("stage")).removesuffix("-3B") in diagnostics_v4.MU_STAGES
    )
    traces, missing = [], []
    for run_id in run_ids:
        if run_id not in raws:
            missing.append({"run_id": run_id, "reason": "no raw fields for this run"})
            continue
        raw = raws[run_id]
        if raw.trace_events is None:
            missing.append({"run_id": run_id, "reason": str(raw.trace_problem)})
            continue
        try:
            window = diagnostics_v4.run_window(raw)
        except TrajectoryIntegrityError as exc:
            missing.append({"run_id": run_id, "reason": f"reconstruction gate: {exc}"})
            continue
        traces.append((run_id, raw.trace_events, window, raw.initial_running_ids))
    body = mu16_from_traces(traces)
    body["rejected_runs"] = missing + body["rejected_runs"]
    return {
        "schema_version": SCHEMA_MU16,
        "model_id": model_id,
        "stages": list(diagnostics_v4.MU_STAGES),
        "splits_read": ["TRAIN"],
        "ledger_sha256": loaded.ledger_sha256,
        **body,
    }


def _check_factor(f: float) -> float:
    if isinstance(f, bool) or not isinstance(f, (int, float)) or not math.isfinite(f) or f <= 0:
        raise ValueError(f"speed factor must be finite and positive, got {f!r}")
    return float(f)


def perturbed_rates(rates: Sequence[float], f: float) -> tuple[float, ...]:
    """f * mu_hat(c) for every c (L1; L1-const takes the scaled mu_hat(K) via ``l1_const_rates``)."""
    f = _check_factor(f)
    return tuple(f * float(r) for r in rates)


def perturbed_kernel(kernel: Callable[..., float], f: float) -> Callable[..., float]:
    """The M3 kernel with every drawn duration divided by f; same arguments, same rng stream."""
    f = _check_factor(f)

    def scaled(*args: Any, **kwargs: Any) -> float:
        return float(kernel(*args, **kwargs)) / f

    return scaled


def s6_capacity_ratio(opening_rps: float, closing_rps: float) -> float:
    """S6 closing-to-opening capacity ratio (closing / opening). The caller chooses the pairing."""
    return _check_factor(closing_rps) / _check_factor(opening_rps)


def _verdicts(
    measured: Mapping[str, Mapping[str, Mapping[str, Any]]],
    predicted: Mapping[str, Mapping[str, Mapping[str, Mapping[str, Any]]]],
    shape: Mapping[str, Mapping[str, Mapping[str, str]]],
    policy: UncertaintyPolicy | None,
    flags_out: dict[str, dict[str, dict[str, list[str]]]] | None = None,
) -> dict[str, dict[str, dict[str, str]]]:
    out: dict[str, dict[str, dict[str, str]]] = {}
    for cell in S7_CELLS:
        # v4 FINAL cells: the signed B1 floors (unchanged at 0.85 and 0.92: 2 000 and 10 000)
        floor = p99_completion_floor(cell, policy, campaign_contract=V4_CAMPAIGN_CONTRACT)
        out[cell] = {}
        for model, metrics in shape[cell].items():
            if model not in predicted.get(cell, {}):
                raise ValueError(f"S7: the prediction has no model {model!r} in cell {cell}")
            out[cell][model] = {}
            for metric in metrics:
                row = evaluate_metric(
                    measured[cell], predicted[cell][model], metric, policy=policy, final_cell=True,
                    p99_min_completions=floor, sensitivity=dict(S7_SENSITIVITY_BLOCK),
                )
                out[cell][model][metric] = str(row["verdict"])
                if flags_out is not None:
                    flags_out.setdefault(cell, {}).setdefault(model, {})[metric] = list(row["flags"])
    return out


def s7_report(
    *,
    measured: Mapping[str, Mapping[str, Mapping[str, Any]]],
    predict: Callable[[float], Mapping[str, Mapping[str, Mapping[str, Mapping[str, Any]]]]],
    primary_verdicts: Mapping[str, Mapping[str, Mapping[str, str]]],
    wald: Mapping[str, Any],
    s6_ratio: float | None,
    host_changed_run_ids: Collection[str] = (),
    batch_means: Mapping[str, Any] | None = None,
    policy: UncertaintyPolicy | None = None,
) -> dict[str, Any]:
    """S7 at E3 0.85 and 0.92: verdicts at f = 1 (must equal the primary ones), at both Wald ends
    and at the S6 ratio; labels ROBUST / CAPACITY_SENSITIVE; host-change marks (§5 S7, 6D.9)."""
    for cell in S7_CELLS:
        if cell not in primary_verdicts or cell not in measured:
            raise ValueError(f"S7: cell {cell} is missing from the primary verdicts or the measured runs")
    host_changed = set(host_changed_run_ids)
    host_change = {}
    for cell in S7_CELLS:
        runs = sorted(host_changed & set(measured[cell]))
        host_change[cell] = {"marked": bool(runs), "runs": runs}
    matched = {r for body in host_change.values() for r in body["runs"]}
    primary = {cell: {model: {metric: str(v) for metric, v in metrics.items()}
                      for model, metrics in primary_verdicts[cell].items()} for cell in S7_CELLS}
    common: dict[str, Any] = {
        "schema_version": SCHEMA_S7,
        "cells": list(S7_CELLS),
        "primary_verdicts": primary,
        "host_change": host_change,
        # ids of host-changed runs that are no run of an S7 cell: listed, never marked (6D.9)
        "unmatched_host_changed_run_ids": sorted(host_changed - matched),
        "primary_verdicts_changed": False,
        "a1_unchanged": True,
        "stationary_lambda_max_recomputed": False,
        "wald": dict(wald),
        "batch_means": dict(batch_means) if batch_means is not None else None,
    }
    if wald.get("status", COMPUTED) != COMPUTED or not isinstance(wald.get("factors"), Mapping):
        return {**common, "status": NOT_COMPUTED, "labels": None, "label_qualifiers": None,
                "reason": f"S7 not computed: no Wald interval of mu_hat(16) ({wald.get('reason', 'no factors')})"}
    factors: dict[str, float] = {
        "wald_lower": _check_factor(wald["factors"]["wald_lower"]),
        "wald_upper": _check_factor(wald["factors"]["wald_upper"]),
    }
    if not factors["wald_lower"] < 1.0 < factors["wald_upper"]:
        raise ValueError(f"S7: the Wald factors must satisfy wald_lower < 1 < wald_upper, got {factors}")
    if s6_ratio is not None:
        factors["s6_ratio"] = _check_factor(s6_ratio)
    flags_at_one: dict[str, dict[str, dict[str, list[str]]]] = {}
    reproduced = _verdicts(measured, predict(1.0), primary, policy, flags_at_one)
    if reproduced != primary:
        raise ValueError("S7: f = 1 does not reproduce the primary verdicts")
    by_factor = {name: _verdicts(measured, predict(f), primary, policy) for name, f in factors.items()}
    labels = {
        cell: {
            model: {
                metric: ROBUST if all(by_factor[name][cell][model][metric] == verdict for name in factors)
                else CAPACITY_SENSITIVE
                for metric, verdict in metrics.items()
            }
            for model, metrics in primary[cell].items()
        }
        for cell in S7_CELLS
    }
    # Record §5 S7 defines the two labels only. A verdict that is INCONCLUSIVE at f = 1 because of
    # a flag of the measured runs alone keeps its record label and gets a NOT_ASSESSED qualifier,
    # so that it is never counted as a robust result.
    qualifiers: dict[str, dict[str, dict[str, Any]]] = {}
    for cell in S7_CELLS:
        qualifiers[cell] = {}
        for model, metrics in primary[cell].items():
            qualifiers[cell][model] = {}
            for metric, verdict in metrics.items():
                blocked = [f for f in flags_at_one[cell][model][metric] if f in F_INDEPENDENT_FLAGS]
                qualifiers[cell][model][metric] = (
                    {"qualifier": NOT_ASSESSED, "f_independent_flags": blocked}
                    if verdict == "INCONCLUSIVE" and blocked else None
                )
    report: dict[str, Any] = {
        **common,
        "status": COMPUTED,
        "factors": factors,
        "verdicts_by_factor": by_factor,
        "labels": labels,
        "label_qualifiers": qualifiers,
        "note": "uniform speed factor on every model; labels go to the reproducibility package (§5 S7)",
    }
    if s6_ratio is None:
        report["s6_ratio_status"] = S6_RATIO_NOT_AVAILABLE
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="S7 capacity sensitivity: mu_hat(16) interval and batch-means SE.")
    sub = parser.add_subparsers(dest="command", required=True)
    mu16 = sub.add_parser("mu16", help="Wald interval and batch-means SE of mu_hat(16) (TRAIN runs)")
    mu16.add_argument("--campaign-dir", type=Path, required=True)
    mu16.add_argument("--asset-root", type=Path, required=True)
    mu16.add_argument("--out", type=Path, required=True)
    mu16.add_argument("--model-id", default="main7b")
    args = parser.parse_args(argv)
    if args.out.exists():
        print(f"refusing to overwrite {args.out}", file=sys.stderr)
        return 2
    from analysis.preregistered.campaign_rows import AssetRootMismatchError, check_asset_root
    from paper1.nvidia_rehearsal import RehearsalError, analysis_guard

    try:
        analysis_guard(args.campaign_dir, rehearsal_flag=False, out=args.out)
        check_asset_root(args.campaign_dir, args.asset_root)
    except (RehearsalError, AssetRootMismatchError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    report = mu16_section(args.campaign_dir, args.asset_root, model_id=args.model_id)
    with args.out.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"out": str(args.out), "status": report["status"], "wald": report["wald"].get("status")},
                     sort_keys=True))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
