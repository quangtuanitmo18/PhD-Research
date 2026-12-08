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

import json
import math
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
