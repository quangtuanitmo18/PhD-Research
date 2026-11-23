"""Diagnostic part of the campaign v4 analysis chain (needed before the pilot, G-pilot).

Reads a campaign v4 tree and computes what the pilot is rented to measure (DR-4 section 7):
the service-rate estimate mu_hat(c), the batching gain G, the integrated autocorrelation time
tau_hat of the long open-loop runs, and the measurement checks M1-M9. No model is fitted,
scored or selected here; the model part of the chain (S10) is separate.

| Section | Rule | Input |
|---|---|---|
| ``mu_hat`` | DR-2 R2.1-R2.9: D_c / tau_c from the admission trajectories, pooled over the TRAIN runs of CL-MIX1 and OPEN-DEV, per model | trace sidecars, ``qualification/capacity-<model>.json`` |
| ``batching_gain`` | DR-2 R5.1-R5.2: G = lambda_cap_hat * E[S0], E[S0] the equal-weight mean over the four MIX1 marks of the mean S of the CL-MIX1 k = 1 TRAIN runs | request rows |
| ``tau_hat`` | DR-4 R4.6: batch-means IACT of the completion-ordered series T of each long open-loop run | request rows |
| ``measurement_checks`` | DR-4 section 4 | ``measurement_report_v4`` |

Every section has ``status`` ``COMPUTED`` or ``NOT_COMPUTED`` with a ``reason``; nothing is
left out silently. Rows are read through ``campaign_rows.load_rows`` (TRAIN and SELECTION, never
``sealed-final/``); mu_hat and G use TRAIN runs only (``estimate_mu`` refuses anything else).
tau_hat is computed for every long run, whatever its split: it is a property of the measured
series used to choose sample sizes, not a fitted model quantity.

In a ``PILOT_ONLY`` campaign every number is a pilot number: never used to fit or select a
model, and the pilot's lambda_cap is never used for DEV or FINAL (signed 2026-11-16).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from analysis.main.service_rate import (
    TrajectoryIntegrityError,
    Window,
    estimate_mu,
    occupancy_counts,
)
from analysis.main.uncertainty import student_t_quantile
from analysis.preregistered import measurement_report_v4 as report_mod
from analysis.preregistered import sample_size_open_loop as sizes
from analysis.preregistered.campaign_rows import MeasurementRow, load_rows
from analysis.preregistered.raw_bundle_fields_v4 import RunRawFields, read_raw_fields

SCHEMA: Final = "paper1-diagnostics-v4"
COMPUTED, NOT_COMPUTED = "COMPUTED", "NOT_COMPUTED"
K_DEFAULT: Final = 16
MIX1_MARKS: Final = (64, 256, 1024, 4096)
MU_STAGES: Final = ("CL-MIX1", "OPEN-DEV")  # DR-2 R2.5; the 3B stages carry the suffix -3B
G_STAGE: Final = "CL-MIX1"
G_CELL: Final = "K01"
LONG_STAGE: Final = "OPEN-DEV-LONG"
PILOT_CAMPAIGN: Final = "nvidia-campaign-v4-pilot"
PILOT_LABEL: Final = (
    "PILOT: diagnostic only; never used to fit or select a model; the pilot's lambda_cap is "
    "never used for DEV or FINAL"
)
_TERMINAL: Final = frozenset({"COMPLETED", "CANCELLED", "FAILED"})


def _base_stage(stage: str) -> str:
    return stage.removesuffix("-3B")


def _not_computed(reason: str, **extra: Any) -> dict[str, Any]:
    return {"status": NOT_COMPUTED, "reason": reason, **extra}


def _capacity(campaign_dir: Path, model_id: str) -> tuple[float | None, list[float] | None, str | None]:
    path = Path(campaign_dir) / "qualification" / f"capacity-{model_id}.json"
    if not path.is_file():
        return None, None, f"no qualification/capacity-{model_id}.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    value = body.get("lambda_cap_hat_rps", body.get("lambda_cap_hat"))
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not value > 0:
        return None, None, f"capacity-{model_id}.json has no resolved lambda_cap_hat (status {body.get('status')})"
    bracket = body.get("bracket_rps")
    return float(value), [float(x) for x in bracket] if isinstance(bracket, list) else None, None


def run_window(raw: RunRawFields) -> Window:
    """R2.3: from the first event of the run's trace segment (the drained, empty origin: no
    running time precedes it) to its last terminal event."""
    events = raw.trace_events or ()
    times = [int(e["monotonic_ns"]) for e in events]
    terminal = [int(e["monotonic_ns"]) for e in events if e.get("event_kind") in _TERMINAL]
    if not times or not terminal:
        raise TrajectoryIntegrityError("the trace segment has no terminal event")
    return Window(start_ns=min(times) - 1, end_ns=max(terminal))


def mu_hat_section(campaign_dir: Path, runs: Mapping[str, Mapping[str, Any]],
                   raws: Mapping[str, RunRawFields], *, k: int = K_DEFAULT) -> dict[str, Any]:
    """mu_hat(c) per model from the TRAIN runs of CL-MIX1 and OPEN-DEV (R2.5)."""
    by_model: dict[str, list[str]] = {}
    for run_id, meta in sorted(runs.items()):
        if meta["split"] == "TRAIN" and _base_stage(str(meta["stage"])) in MU_STAGES and run_id in raws:
            by_model.setdefault(str(meta["model_id"]), []).append(run_id)
    if not by_model:
        return _not_computed(f"no usable TRAIN run of the stages {list(MU_STAGES)}")
    models: dict[str, Any] = {}
    for model_id, run_ids in sorted(by_model.items()):
        counted, rejected = [], []
        for run_id in run_ids:
            raw = raws[run_id]
            if raw.trace_events is None:
                rejected.append({"run_id": run_id, "reason": str(raw.trace_problem)})
                continue
            try:
                counts = occupancy_counts(raw.trace_events, run_window(raw), k,
                                          initial_running_ids=raw.initial_running_ids)
            except (TrajectoryIntegrityError, KeyError, TypeError, ValueError) as exc:
                # R2.2: a run that fails the gate contributes nothing and is listed
                rejected.append({"run_id": run_id, "reason": f"reconstruction gate: {exc}"})
                continue
            counted.append({"run_id": run_id, "split": "TRAIN", "counts": counts})
        capacity, bracket, capacity_problem = _capacity(campaign_dir, model_id)
        if not counted:
            models[model_id] = _not_computed("every run failed the reconstruction gate", rejected_runs=rejected)
            continue
        estimate = estimate_mu(counted, k, lambda_cap_rps=capacity)
        models[model_id] = {
            "status": COMPUTED,
            "reason": f"pooled over {len(counted)} TRAIN runs; estimate {estimate.status}"
                      + (f" ({estimate.reason})" if estimate.reason else ""),
            "runs": [r["run_id"] for r in counted],
            "rejected_runs": rejected,
            "lambda_cap_hat_rps": capacity,
            "lambda_cap_bracket_rps": bracket,
            "lambda_cap_problem": capacity_problem,
            "estimate": estimate.to_payload(),
        }
    return {"status": COMPUTED, "reason": f"{len(models)} model(s)", "stages": list(MU_STAGES), "k": k, "models": models}


def batching_gain_section(campaign_dir: Path, runs: Mapping[str, Mapping[str, Any]],
                          rows_by_run: Mapping[str, Sequence[MeasurementRow]]) -> dict[str, Any]:
    """G = lambda_cap_hat * E[S0] per model (R5.1-R5.2 with the erratum of 2026-11-16)."""
    by_model: dict[str, list[str]] = {}
    for run_id, meta in sorted(runs.items()):
        if (meta["split"] == "TRAIN" and _base_stage(str(meta["stage"])) == G_STAGE
                and meta.get("cell_id") == G_CELL and run_id in rows_by_run):
            by_model.setdefault(str(meta["model_id"]), []).append(run_id)
    if not by_model:
        return _not_computed(f"no usable TRAIN run of {G_STAGE}/{G_CELL} (sequential natural-length MIX1)")
    models: dict[str, Any] = {}
    for model_id, run_ids in sorted(by_model.items()):
        per_mark: dict[int, list[float]] = {mark: [] for mark in MIX1_MARKS}
        for run_id in run_ids:
            for row in rows_by_run[run_id]:
                if row.request_status == "COMPLETED" and row.s_ms is not None and row.l_bin in per_mark:
                    per_mark[int(row.l_bin)].append(float(row.s_ms) / 1000.0)
        thin = [mark for mark, values in per_mark.items() if len(values) < 2]
        if thin:
            models[model_id] = _not_computed(f"fewer than 2 completed requests at the MIX1 marks {thin}", runs=run_ids)
            continue
        capacity, bracket, capacity_problem = _capacity(campaign_dir, model_id)
        means = {mark: math.fsum(v) / len(v) for mark, v in per_mark.items()}
        variances = {mark: math.fsum((x - means[mark]) ** 2 for x in v) / (len(v) - 1) for mark, v in per_mark.items()}
        e_s0 = math.fsum(means.values()) / len(MIX1_MARKS)
        e_s0_sq = math.fsum(math.fsum(x * x for x in v) / len(v) for v in per_mark.values()) / len(MIX1_MARKS)
        se_s0 = math.sqrt(math.fsum(variances[m] / len(per_mark[m]) for m in MIX1_MARKS)) / len(MIX1_MARKS)
        body: dict[str, Any] = {
            "runs": run_ids,
            "requests_per_mark": {str(m): len(per_mark[m]) for m in MIX1_MARKS},
            "mean_s_per_mark_s": {str(m): means[m] for m in MIX1_MARKS},
            "e_s0_s": e_s0, "e_s0_squared_s2": e_s0_sq, "se_e_s0_s": se_s0,
            "lambda_cap_hat_rps": capacity, "lambda_cap_bracket_rps": bracket,
        }
        if capacity is None:
            models[model_id] = _not_computed(str(capacity_problem), **body)
            continue
        gain = capacity * e_s0
        # Welch-Satterthwaite degrees of freedom of the equal-weight mean of the four mark means
        terms = [variances[m] / len(per_mark[m]) for m in MIX1_MARKS]
        denominator = math.fsum(term**2 / (len(per_mark[m]) - 1) for term, m in zip(terms, MIX1_MARKS, strict=True))
        df = max(1, math.floor(math.fsum(terms) ** 2 / denominator)) if denominator > 0 else None
        half = None if df is None else student_t_quantile(0.975, df) * capacity * se_s0
        models[model_id] = {
            "status": COMPUTED,
            "reason": f"G = {gain:.4g} from {sum(len(v) for v in per_mark.values())} sequential requests",
            **body,
            "g": gain,
            # Two separate components (erratum to DR-2 R5.2, signed 2026-11-16); no standard
            # error is attributed to lambda_cap_hat, which is the lower end of a bisection bracket.
            "g_interval_95_s0_variability": None if half is None else [gain - half, gain + half],
            "s0_interval_degrees_of_freedom": df,
            "g_at_capacity_bracket": None if bracket is None else [b * e_s0 for b in bracket],
            "interval_note": (
                "two components, not one confidence interval: the t interval of the per-mark "
                "means (delta method; variability of S0) and G at the two ends of the CAP-CAL "
                "bracket (resolution of CAP-CAL). lambda_cap_hat has no standard error."
            ),
            "mg1_stationary_below_rho_nom": 1.0 / gain if gain > 0 else None,
        }
    return {"status": COMPUTED, "reason": f"{len(models)} model(s)", "models": models}


def tau_hat_section(runs: Mapping[str, Mapping[str, Any]],
                    rows_by_run: Mapping[str, Sequence[MeasurementRow]],
                    raws: Mapping[str, RunRawFields]) -> dict[str, Any]:
    """tau_hat of the completion-ordered T of every long open-loop run (R4.6)."""
    long_runs = [r for r, meta in sorted(runs.items()) if _base_stage(str(meta["stage"])) == LONG_STAGE]
    if not long_runs:
        return _not_computed(f"the campaign has no {LONG_STAGE} run")
    out: dict[str, Any] = {}
    series_by_load: dict[float, list[float]] = {}
    for run_id in long_runs:
        if run_id not in rows_by_run or run_id not in raws:
            out[run_id] = _not_computed("run not usable")
            continue
        rows = [r for r in rows_by_run[run_id] if r.request_status == "COMPLETED" and r.t_ms is not None
                and r.arrival_s is not None]
        # completion order on the client clock: arrival (send) time plus T
        ordered = [r.t_ms / 1000.0 for r in sorted(rows, key=lambda r: r.arrival_s + r.t_ms / 1000.0)]
        load = raws[run_id].rho_nominal
        try:
            result = sizes.iact_batch_means(ordered)
        except ValueError as exc:
            out[run_id] = _not_computed(str(exc), completed=len(ordered), rho_nominal=load)
            continue
        out[run_id] = {"status": COMPUTED, "reason": f"tau_hat {result['tau']:.3g} over {len(ordered)} completions",
                       "rho_nominal": load, "split": runs[run_id]["split"], **result}
        if load is not None:
            series_by_load[float(load)] = ordered
    computed = sum(1 for v in out.values() if v["status"] == COMPUTED)
    section: dict[str, Any] = {
        "status": COMPUTED if computed else NOT_COMPUTED,
        "reason": f"{computed} of {len(long_runs)} long runs" if computed else "no long run has enough completions",
        "runs": out,
    }
    # The sample-size projection of DR-4 R4.6-R4.8 needs both pilot loads.
    if len(series_by_load) >= 2:
        try:
            section["sample_size_projection"] = {"status": COMPUTED, "reason": "DR-4 R4.6-R4.8",
                                                 **sizes.compute(series_by_load)}
        except (ValueError, OSError) as exc:
            section["sample_size_projection"] = _not_computed(str(exc))
    else:
        section["sample_size_projection"] = _not_computed(
            f"needs tau_hat at both pilot loads; computed at {sorted(series_by_load)}")
    return section


def build_diagnostics(campaign_dir: Path, asset_root: Path, *, k: int = K_DEFAULT) -> dict[str, Any]:
    """The diagnostic report of a campaign v4 tree (TRAIN and SELECTION runs)."""
    campaign_dir, asset_root = Path(campaign_dir), Path(asset_root)
    loaded = load_rows(campaign_dir, asset_root, splits=report_mod.SPLITS)
    raws = read_raw_fields(campaign_dir, loaded)
    rows_by_run: dict[str, list[MeasurementRow]] = {run_id: [] for run_id in loaded.used_runs}
    for row in loaded.rows:
        rows_by_run[row.run_id].append(row)
    runs = {run_id: {"split": rows_by_run[run_id][0].split if rows_by_run[run_id] else None,
                     "stage": meta.get("stage"), "cell_id": meta.get("cell_id"), "model_id": meta.get("model_id")}
            for run_id, meta in loaded.run_meta.items()}
    ledger = json.loads((campaign_dir / "manifest" / "campaign-ledger.json").read_text(encoding="utf-8"))
    for run_id, meta in runs.items():  # the split of a run without rows comes from the ledger
        if meta["split"] is None:
            meta["split"] = str(ledger["runs"][run_id].get("split")).upper()
    campaign_id = str(ledger.get("campaign_id"))
    sections = {
        "mu_hat": mu_hat_section(campaign_dir, runs, raws, k=k),
        "batching_gain": batching_gain_section(campaign_dir, runs, rows_by_run),
        "tau_hat": tau_hat_section(runs, rows_by_run, raws),
    }
    checks = report_mod.build_report(campaign_dir, asset_root)
    sections["measurement_checks"] = {
        "status": COMPUTED,
        "reason": f"{checks['summary']['rows']} rows; blocking failures: {len(checks['summary']['blocking_failures'])}",
        "summary": checks["summary"],
        "report": checks,
    }
    return {
        "schema_version": SCHEMA,
        "campaign_id": campaign_id,
        "label": PILOT_LABEL if campaign_id == PILOT_CAMPAIGN else None,
        "ledger_sha256": loaded.ledger_sha256,
        "asset_manifest_sha256": loaded.asset_manifest_sha256,
        "splits_read": list(report_mod.SPLITS),
        "runs_used": sorted(loaded.used_runs),
        "runs_excluded": list(loaded.excluded),
        "sections": sections,
        "summary": {name: {"status": body["status"], "reason": body["reason"]} for name, body in sections.items()},
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Diagnostic part of the campaign v4 analysis chain.")
    parser.add_argument("--campaign-dir", type=Path, required=True)
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--rehearsal", action="store_true",
        help="read a rehearsal campaign (output must be under ~/paper1-results/rehearsal/)",
    )
    args = parser.parse_args(argv)
    if args.out.exists():
        print(f"refusing to overwrite {args.out}", file=sys.stderr)
        return 2
    from analysis.preregistered.campaign_rows import AssetRootMismatchError, check_asset_root
    from paper1.nvidia_rehearsal import RehearsalError, analysis_guard

    try:
        analysis_guard(args.campaign_dir, rehearsal_flag=args.rehearsal, out=args.out)
        check_asset_root(args.campaign_dir, args.asset_root)
    except (RehearsalError, AssetRootMismatchError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    from analysis.preregistered.campaign_rows import allow_rehearsal_data

    if args.rehearsal:
        with allow_rehearsal_data():
            report = build_diagnostics(args.campaign_dir, args.asset_root)
        report["rehearsal"] = True
        report["rehearsal_note"] = "REHEARSAL_NOT_EVIDENCE: never cited, never used for any decision"
    else:
        report = build_diagnostics(args.campaign_dir, args.asset_root)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"out": str(args.out), **{k: v["status"] for k, v in report["summary"].items()}}, sort_keys=True))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
