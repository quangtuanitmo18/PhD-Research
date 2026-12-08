"""S11 on the v4 chain: comparators (Plan D Task 15) and the planning probabilities (Plan D Task 16 additions).

Not part of the analysis code hash. Pure Python.

**Task 15, built here:** the near-threshold rule and the reference-verdict comparison
(``compare_reference``), the mu-hat check (``mu_check``) and gate A3 (``a3_compare``). The world runner
``run_world`` drives the production chain through the v4 tree writer of Plan D Task 14, which does not
exist yet; it is not built here.

**Task 16 additions** (record 2 of 2026-12-07 §1.6, ruling part D; batch plan A8; reviewer ruling
2026-12-08): the S11 stop rule on P(G5 = PASS) lapses. From the planning world WP with the record 1
TRAIN cells (``worlds_v4.WP_DEV_RUNS``) S11 reports **P(at least one eligible kernel)**
(``select_service_family_v4`` step 1 or the Duan step 2) and **P(all TSV gates pass, including c support
to 16)**, each against the stop line 0.8. ``planning_replication`` simulates the DEV design once and
evaluates, with the production functions:

- the eligible-kernel step: ``fit_service`` on TRAIN (``*_rho`` on OPEN-DEV TRAIN, DR-2 R4.4 point 1),
  ``mean_preservation_check`` on the 9 OPEN-DEV SELECTION runs, then the Duan step
  (``duan_mean_scale`` / ``apply_mean_scale``), as ``select_service_family_v4`` does (pinned by a test);
- G3 support (``wp5_gates.g3_support``, rule F3, n_min 100) on the rows that fit the winning kernel.
  The winner is chosen by CRPS among the eligible kernels; the CRPS step is not run here (it needs the
  length model and changes nothing but the winner). So support is read two ways: **conservative**
  (if any eligible kernel is ``*_rho``, the winner may be one, so support must reach 16 on the OPEN-DEV
  TRAIN rows) and **optimistic** (16 on the rows of at least one eligible kernel). The true value lies
  between them.

Not modelled in WP (stated in the output): G1 (telemetry qualification), G4 (K = 1 reduction test),
G7 (decision records) are not world quantities; G2 holds by construction (the world's ceiling is K = 16
with no other blocking and no preemption); the G3 dry run cannot leave the support once support is 16
= K; G6 (simulated drift) is not simulated. The 3B support count is reported beside (WP5's G3 is
main7b's; ``dev_wp5_inputs`` adds the 3B count without a gate). G5 is not computed here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

# --- Task 15: comparators -------------------------------------------------------------------------

EQUAL: Final = "EQUAL"
NEAR_THRESHOLD_ACCEPTED: Final = "NEAR_THRESHOLD_ACCEPTED"
MISMATCH: Final = "MISMATCH"
REPORT_TO_RESEARCHER: Final = "REPORT_TO_RESEARCHER"
INCONCLUSIVE: Final = "INCONCLUSIVE"
NOT_COMPARED_MODELS: Final = ("L1(mu true)",)
REFERENCE_VERDICTS: Final = Path(__file__).resolve().parents[2] / "tests/analysis/fixtures/v4_reference/verdicts.json"
H4_LOADS: Final = (0.20, 0.40, 0.60, 0.75)
CL_LEVELS: Final = (1, 2, 4, 8, 12, 16)
A3_RATIO: Final = 1.5
SIGNED_E3_N: Final = {"0.20": 1000, "0.40": 1000, "0.60": 1000, "0.75": 5000, "0.85": 10333, "0.92": 10333}
EIGHT_SEED_LOADS: Final = ("0.85", "0.92")
PLANNING_METRIC: Final = {"P_d0": "deadline"}


def mc_se(runs: Sequence[tuple[float, float]], *, metric: str) -> float:
    """MC SE of a cell from per-run (pred_mcse_r, measured_r): sqrt(sum_r (pred_mcse_r / measured_r)^2) / q,
    absolute (no division) for P_d0."""
    q = len(runs)
    if q == 0:
        raise ValueError("no runs")
    if metric == "P_d0":
        return math.sqrt(math.fsum(m * m for m, _ in runs)) / q
    return math.sqrt(math.fsum((m / v) ** 2 for m, v in runs)) / q


def is_near_threshold(*, ci_lo: float, ci_hi: float, tol: float, mc_se: float) -> bool:
    """Near-threshold iff min over {ci_lo, ci_hi} x {-tol, +tol} of |endpoint - bound| < 2 MC SE."""
    gap = min(abs(e - b) for e in (ci_lo, ci_hi) for b in (-tol, tol))
    return gap < 2.0 * mc_se


def is_key_cell(world: str, model: str, rho_nom: float, metric: str) -> bool:
    """H1 (L1, p99, 0.92) in W1-W3; H4 (mean, loads 0.20-0.75, L1 and L1-const)."""
    rho = round(float(rho_nom), 6)
    if world in ("W1", "W2", "W3") and model == "L1" and metric == "p99" and rho == 0.92:
        return True
    return model in ("L1", "L1-const") and metric == "mean" and rho in {round(x, 6) for x in H4_LOADS}


def load_reference_verdicts(path: Path = REFERENCE_VERDICTS) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def compare_reference(
    verdicts: Mapping[tuple[str, float, str], str],
    world: str,
    *,
    reference: Mapping[str, Any] | None = None,
    mc_se_by_cell: Mapping[tuple[str, float, str], float],
) -> dict[str, Any]:
    """Compare the chain's verdicts ``{(model, rho_nom, metric): verdict}`` of one world with the reference.

    A near-threshold cell (``is_near_threshold`` with the cell's MC SE from ``mc_se_by_cell``) accepts
    {reference, INCONCLUSIVE}; every other cell must be equal. A key cell must be equal; a key cell
    that is near-threshold is returned as REPORT_TO_RESEARCHER, never accepted. ``L1(mu true)`` is
    listed as not compared. A reference cell without a chain verdict is a mismatch.
    """
    ref = reference if reference is not None else load_reference_verdicts()
    cols = list(ref["columns"])
    cells: list[dict[str, Any]] = []
    not_compared: list[dict[str, Any]] = []
    for raw in ref["rows"]:
        row = dict(zip(cols, raw, strict=True))
        if row["world"] != world:
            continue
        model, rho, metric = str(row["model"]), float(row["rho_nom"]), str(row["metric"])
        if model in NOT_COMPARED_MODELS:
            not_compared.append({"model": model, "rho_nom": rho, "metric": metric})
            continue
        key = (model, rho, metric)
        got = verdicts.get(key)
        se = mc_se_by_cell.get(key)
        near = se is not None and is_near_threshold(ci_lo=float(row["ci_lo"]), ci_hi=float(row["ci_hi"]),
                                                    tol=float(row["tol"]), mc_se=float(se))
        key_cell = is_key_cell(world, model, rho, metric)
        if key_cell and near:
            status = REPORT_TO_RESEARCHER
        elif got == row["verdict"]:
            status = EQUAL
        elif near and got == INCONCLUSIVE:
            status = NEAR_THRESHOLD_ACCEPTED
        else:
            status = MISMATCH
        cells.append({"model": model, "rho_nom": rho, "metric": metric, "reference": row["verdict"], "got": got,
                      "near_threshold": near, "mc_se": se, "key_cell": key_cell, "status": status})
    reported = [c for c in cells if c["status"] == REPORT_TO_RESEARCHER]
    accepted = all(c["status"] in (EQUAL, NEAR_THRESHOLD_ACCEPTED) for c in cells)
    return {"world": world, "cells": cells, "not_compared": not_compared, "report_to_researcher": reported,
            "mismatches": [c for c in cells if c["status"] == MISMATCH], "accepted": accepted}


def mu_check(estimates: Mapping[int, tuple[float, float]], mu: Sequence[float]) -> dict[str, Any]:
    """|mu-hat(c) - mu(c)| <= 3 SE at every c, and < 3 % at the CL levels (W1, W3)."""
    failing: list[int] = []
    rows = {}
    for c in range(1, len(mu) + 1):
        if c not in estimates:
            failing.append(c)
            rows[c] = {"estimate": None}
            continue
        est, se = estimates[c]
        true = float(mu[c - 1])
        rel = abs(est - true) / true
        ok = abs(est - true) <= 3.0 * se and (c not in CL_LEVELS or rel < 0.03)
        rows[c] = {"estimate": est, "se": se, "true": true, "relative_error": rel, "ok": ok}
        if not ok:
            failing.append(c)
    return {"status": "PASS" if not failing else "FAIL", "failing": failing, "by_c": rows}


def _interval(value: Any) -> tuple[float, float]:
    if isinstance(value, Mapping):
        return float(value["ci_lo"]), float(value["ci_hi"])
    lo, hi = value
    return float(lo), float(hi)


def a3_compare(report: Mapping[str, Any], planning: Mapping[str, Any]) -> dict[str, Any]:
    """Gate A3 (sample-size record §3): every S11 half-width against 1.5 x the planning half-width of the
    same cell ``"<load>:<n>"`` of the signed design; ``hw8`` at 0.85 and 0.92 (8 seeds), else ``hw6``.

    ``report["cells"]`` maps ``"E3:<load>"`` to ``{model: {metric: (ci_lo, ci_hi)}}``; H2 is the model
    ``"H2"`` with metric ``"p99"`` (its paired-difference interval). P_d0 is the planning ``deadline``.
    Keys without a planning counterpart (L1-const, absolute-error cells, loads absent from the file)
    are listed under ``not_gated``. STOP iff any ratio > 1.5.
    """
    plan_cells = planning.get("cells", {})
    rows: list[dict[str, Any]] = []
    not_gated: list[dict[str, str]] = []
    for cell_key, models in sorted(report.get("cells", {}).items()):
        load = cell_key.split(":", 1)[1]
        load = f"{float(load):.2f}"
        if load not in SIGNED_E3_N:
            raise ValueError(f"A3: {cell_key} is not a load of the signed E3 design")
        cell = f"{load}:{SIGNED_E3_N[load]}"
        planned = plan_cells.get(cell, {})
        for model, metrics in sorted(models.items()):
            for metric, value in sorted(metrics.items()):
                key = f"{model}:{PLANNING_METRIC.get(metric, metric)}"
                if key not in planned:
                    not_gated.append({"cell": cell, "key": key})
                    continue
                lo, hi = _interval(value)
                hw = (hi - lo) / 2.0
                plan_hw = float(planned[key]["hw8" if load in EIGHT_SEED_LOADS else "hw6"])
                ratio = hw / plan_hw
                rows.append({"cell": cell, "key": key, "s11_hw": hw, "planning_hw": plan_hw, "ratio": ratio,
                             "stop": ratio > A3_RATIO})
    return {"status": "STOP" if any(r["stop"] for r in rows) else "PASS", "threshold": A3_RATIO, "rows": rows,
            "not_gated": not_gated}


# --- Task 16 additions: the planning probabilities ---------------------------------------------------

FAMILIES: Final = ("lognormal", "lognormal_rho", "gamma", "gamma_rho", "weibull", "weibull_rho")  # = FAMILIES_V4
STOP_LINE: Final = 0.8
RECORD_2: Final = "docs/decisions/2026-12-07-paper1-pre-dev-analysis-amendment.md §1.6 (ruling part D)"
NOT_MODELLED: Final = {
    "G1": "not a world quantity (telemetry qualification); attested on the pod",
    "G2": "PASS by construction in WP: ceiling K = 16, no other blocking, no preemption",
    "G3_dry_run": "cannot leave the support once max_supported_c_adm = 16 = K",
    "G4": "not a world quantity (K = 1 reduction test on the frozen code)",
    "G6": "not simulated (simulated drift / completion accounting of the frozen M3 on SELECTION)",
    "G7": "not a world quantity (decision records)",
    "G5": "not computed here (a diagnostic, record 2 §1.2; computed in the S11 world runs of Plan D Task 16)",
    "lambda_cap": "arrival rates use the world's true lambda_cap; the two-replicate estimate's error is not "
                  "modelled (the signed planning bundle's part d covers a mu(16) shift)",
}


def eligible_kernels(
    train: Sequence[Mapping[str, Any]], train_rho: Sequence[Mapping[str, Any]], selection: Sequence[Mapping[str, Any]],
    *, families: Sequence[str] = FAMILIES,
) -> dict[str, Any]:
    """Steps 1-2 of ``select_service_family_v4`` without the CRPS ranking: the eligible kernels and the
    step that found them (1, 2, or 3 = none). Same production calls, same order, same rows."""
    from analysis.main.length_model import v4_contract
    from analysis.main.service_model import (
        apply_mean_scale,
        duan_mean_scale,
        family_parts,
        fit_service,
        mean_preservation_check,
    )

    cfg = v4_contract()

    def fit_rows(fam: str) -> Sequence[Mapping[str, Any]]:
        return train_rho if family_parts(fam)[1] else train

    models: dict[str, Any] = {}
    checks: dict[str, dict[str, Any]] = {}
    failures: dict[str, str] = {}
    for fam in families:
        try:
            models[fam] = fit_service(fit_rows(fam), fam, cfg)
            checks[fam] = mean_preservation_check(models[fam], selection)
        except (ValueError, ZeroDivisionError, OverflowError) as exc:
            failures[fam] = str(exc)
            models.pop(fam, None)
    summary = {f: {"ratio": c["ratio"], "ci95": c["ci95"]} for f, c in checks.items()}
    eligible = [f for f in families if f in checks and checks[f]["eligible"]]
    if eligible:
        return {"eligible": eligible, "step": 1, "checks": summary, "failures": failures}
    after: dict[str, dict[str, Any]] = {}
    for fam, model in models.items():
        corrected = apply_mean_scale(model, duan_mean_scale(model, fit_rows(fam)))
        chk = mean_preservation_check(corrected, selection)
        after[fam] = {"ratio": chk["ratio"], "ci95": chk["ci95"], "eligible": chk["eligible"]}
    eligible = [f for f in families if f in after and after[f]["eligible"]]
    return {"eligible": eligible, "step": 2 if eligible else 3, "checks": summary, "checks_after_smearing": after,
            "failures": failures}


def support_by_basis(train_rows: Sequence[Mapping[str, Any]], *, model_id: str) -> dict[str, int]:
    """F3 support (``wp5_gates.g3_support``) on the fit rows of a ``*_rho`` kernel and of a non-rho kernel."""
    from analysis.preregistered.wp5_gates import g3_support

    return {"rho": int(g3_support(train_rows, winning_family="lognormal_rho", model_id=model_id)["max_supported_c_adm"]),
            "non_rho": int(g3_support(train_rows, winning_family="lognormal", model_id=model_id)["max_supported_c_adm"])}


def tsv_outcome(eligible: Sequence[str], support: Mapping[str, int]) -> dict[str, bool]:
    """Eligible kernel and c support to 16 on the winner's fit rows, read conservatively (any eligible
    ``*_rho`` kernel may win) and optimistically (some eligible kernel's rows reach 16)."""
    from analysis.main.service_model import family_parts

    if not eligible:
        return {"eligible_kernel": False, "support16_conservative": False, "support16_optimistic": False}
    needs = [support["rho"] if family_parts(f)[1] else support["non_rho"] for f in eligible]
    return {"eligible_kernel": True, "support16_conservative": min(needs) >= 16,
            "support16_optimistic": max(needs) >= 16}


def planning_replication(world: Any, replication: int) -> dict[str, Any]:
    """One simulated DEV design in WP and its eligible-kernel / support outcomes."""
    from analysis.rehearsal.worlds_v4 import WP_DEV_RUNS, dev_rows

    t0 = time.perf_counter()
    rows_by_model: dict[str, list[dict[str, Any]]] = {"main7b": [], "external3b": []}
    for run in WP_DEV_RUNS:
        rows_by_model[run.model_id].extend(dev_rows(world, run, replication=replication))
    seven = rows_by_model["main7b"]
    train = [r for r in seven if r["split"] == "TRAIN"]
    train_rho = [r for r in train if r["stage"] == "OPEN-DEV"]
    selection = [r for r in seven if r["split"] == "SELECTION"]
    t_sim = time.perf_counter() - t0
    elig = eligible_kernels(train, train_rho, selection)
    support = support_by_basis(train, model_id="main7b")
    support_3b = support_by_basis(rows_by_model["external3b"], model_id="external3b")
    out = tsv_outcome(elig["eligible"], support)
    return {"replication": replication, **out, "eligible": elig["eligible"], "step": elig["step"],
            "checks": elig["checks"], "checks_after_smearing": elig.get("checks_after_smearing"),
            "fit_failures": elig["failures"], "support_7b": support, "support_3b": support_3b,
            "c1_rows_7b_rho": sum(1 for r in train_rho if r["c_adm"] == 1),
            "c1_rows_3b_rho": sum(1 for r in rows_by_model["external3b"]
                                  if r["stage"] == "OPEN-DEV-3B" and r["c_adm"] == 1),
            "seconds": {"simulate": t_sim, "total": time.perf_counter() - t0}}


def _wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, mid - half), min(1.0, mid + half))


def summarise_probabilities(reps: Sequence[Mapping[str, Any]], *, stop_line: float = STOP_LINE) -> dict[str, Any]:
    n = len(reps)

    def prob(pred: Any) -> dict[str, Any]:
        k = sum(1 for r in reps if pred(r))
        p = k / n if n else float("nan")
        return {"k": k, "n": n, "p": p, "wilson95": list(_wilson(k, n)), "stop_line": stop_line,
                "below_stop_line": p < stop_line}

    def s3b(r: Mapping[str, Any]) -> bool:
        return r["support_3b"]["rho"] >= 16

    return {
        "replications": n,
        "P_eligible_kernel": prob(lambda r: r["eligible_kernel"]),
        "P_all_tsv_conservative": prob(lambda r: r["support16_conservative"]),
        "P_all_tsv_optimistic": prob(lambda r: r["support16_optimistic"]),
        "P_support16_3b_rho_rows": prob(s3b),
        "P_all_tsv_conservative_and_3b_rho_rows": prob(lambda r: r["support16_conservative"] and s3b(r)),
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_planning(repo_dir: Path, out_path: Path, *, replications: int, start: int = 0) -> dict[str, Any]:
    from analysis.rehearsal.worlds_v4 import (
        WP_CAL_PATH,
        WP_DEV_RUNS,
        make_wp,
        planning_world_summary,
    )

    world = make_wp(repo_dir)
    t0 = time.time()
    reps = []
    for r in range(start, start + replications):
        reps.append(planning_replication(world, r))
        last = reps[-1]
        print(f"rep {r}: eligible {last['eligible']} step {last['step']} support7b {last['support_7b']} "
              f"support3b {last['support_3b']} {time.time() - t0:.0f}s", flush=True)
    out = {
        "schema": "paper1-s11-planning-probabilities-v1",
        "record": RECORD_2,
        "world": planning_world_summary(world),
        "world_calibration": {"path": str(WP_CAL_PATH), "sha256": _sha256(Path(repo_dir) / WP_CAL_PATH)},
        "dev_runs": [{"run_id": r.run_id, "model_id": r.model_id, "stage": r.stage, "cell_id": r.cell_id,
                      "split": r.split, "seed": r.seed, "n": r.n, "rho": r.rho, "closed_k": r.closed_k}
                     for r in WP_DEV_RUNS],
        "families": list(FAMILIES),
        "not_modelled": NOT_MODELLED,
        "probabilities": summarise_probabilities(reps),
        "replications": reps,
        "runtime_s": time.time() - t0,
    }
    Path(out_path).write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return out


def merge_planning(parts: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Merge planning outputs of disjoint replication ranges (run in parallel) into one."""
    if not parts:
        raise ValueError("nothing to merge")
    same = ("schema", "world", "world_calibration", "dev_runs", "families", "not_modelled")
    for part in parts[1:]:
        for key in same:
            if part[key] != parts[0][key]:
                raise ValueError(f"planning parts differ in {key!r}")
    reps = sorted((r for p in parts for r in p["replications"]), key=lambda r: r["replication"])
    ids = [r["replication"] for r in reps]
    if len(set(ids)) != len(ids):
        raise ValueError("planning parts overlap in replications")
    out = {key: parts[0][key] for key in (*same, "record")}
    out.update(probabilities=summarise_probabilities(reps), replications=reps,
               runtime_s_by_part=[p["runtime_s"] for p in parts])
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("planning", help="P(eligible kernel) and P(all TSV gates) in WP (Plan D Task 16)")
    plan.add_argument("--repo-dir", type=Path, default=Path.cwd())
    plan.add_argument("--replications", type=int, required=True)
    plan.add_argument("--start", type=int, default=0)
    plan.add_argument("--out", type=Path, required=True)
    merge = sub.add_parser("merge", help="merge planning outputs of disjoint replication ranges")
    merge.add_argument("parts", type=Path, nargs="+")
    merge.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "merge":
        out = merge_planning([json.loads(p.read_text(encoding="utf-8")) for p in args.parts])
        args.out.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    else:
        out = run_planning(args.repo_dir, args.out, replications=args.replications, start=args.start)
    json.dump(out["probabilities"], sys.stdout, indent=1, sort_keys=True)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
