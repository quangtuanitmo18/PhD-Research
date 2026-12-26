"""R5 item b: shapes below k = 1.2 down to the fit bounds.

v4 contract (common_r5.build_v4), weibull and gamma fitted, then the shape FORCED as in small_shape_r4.py
(dataclasses.replace on dispersion; gamma dispersion = k^-1/2, weibull dispersion = 1/k):
  gamma   k in {0.25, 0.4, 0.6, 0.8, 1.0}  (0.25 = fit clamp: CV <= 2.0, service_model.py:862-872)
  weibull k in {k_min, 0.8, 1.0}, k_min = 1 / (2.0 / (pi / sqrt 6)) = 0.64128 (the fit clamp on b;
          k = 0.64 itself is just outside it)
20 synthetic rows each, M = 1024. Phases, never overlapping:
  A  crps_b4_r5 single process (value, estimate, refinements, exception, seconds; gamma table stats)
  B  current crps_mixture(for_selection=True), fork pool of WORKERS (value, estimate, exception, seconds)
  C  brute force (common_r4.brute2), fork pool
  D  closed-form arbiter: (comp, comp) with p = (0.5, 0.5), comp = heaviest component of row 0, y in
     {0.5, 1, 2} x its scale and y_row: crps_distribution (exact) vs current crps_mixture vs crps_b4_r5
Usage: python -I -B tiny_shape_r5.py <paper1_dir> <out_dir> [workers=8] [rows=20] [rows_current=rows]
(phase B runs the current routine on rows 0..rows_current-1 only; it is slow at small shapes)
"""
from __future__ import annotations

import dataclasses
import json
import math
import multiprocessing as mp
import os
import sys
import time

REPO, OUT = sys.argv[1], sys.argv[2]
WORKERS = int(sys.argv[3]) if len(sys.argv) > 3 else 8
ROWS = int(sys.argv[4]) if len(sys.argv) > 4 else 20
ROWS_CUR = int(sys.argv[5]) if len(sys.argv) > 5 else ROWS
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common_r5 as c5  # noqa: E402

K_WEIBULL_MIN = 1.0 / (2.0 / (math.pi / math.sqrt(6.0)))
KS = {"gamma": (0.25, 0.4, 0.6, 0.8, 1.0), "weibull": (K_WEIBULL_MIN, 0.8, 1.0)}
_S: dict = {}


def _forced(fam, k):
    disp = k ** -0.5 if fam == "gamma" else 1.0 / k
    return dataclasses.replace(_S["models"][fam], dispersion=disp)


def _mix(task):
    fam, k, i = task[:3]
    return c5.mixture(_S, _S["forced"][(fam, k)], i)


def _current(task):
    from analysis.main.probability_scores import crps_mixture
    specs, probs, y = _mix(task)
    t0 = time.perf_counter()
    try:
        r = crps_mixture(specs, probs, y, for_selection=True)
        out = {"value_s": r.value_s, "error_estimate_s": r.error_estimate_s, "evaluations": r.evaluations}
    except Exception as exc:  # noqa: BLE001 - recorded
        out = {"error": f"{type(exc).__name__}: {exc}"}
    out.update(family=task[0], k=task[1], row=task[2], seconds=time.perf_counter() - t0)
    return out


def _brute(task):
    specs, probs, y = _mix(task)
    t0 = time.perf_counter()
    b = c5.brute2(specs, probs, y)
    b.update(family=task[0], k=task[1], row=task[2], seconds=time.perf_counter() - t0)
    return b


def _arbiter(task):
    import crps_b4_r5
    from analysis.main.probability_scores import crps_distribution, crps_mixture
    fam, k, yi = task
    specs, probs, y_row = _mix((fam, k, 0))
    j = max(range(len(probs)), key=lambda i: probs[i])
    comp = specs[j]
    scale = comp.parameters[1] * (comp.parameters[0] if fam == "gamma" else 1.0)
    y = (0.5 * scale, scale, 2.0 * scale, y_row)[yi]
    exact = crps_distribution(comp, y).value_s
    rec = {"family": fam, "k": k, "y": y, "closed_form": exact}
    t0 = time.perf_counter()
    try:
        c = crps_mixture((comp, comp), (0.5, 0.5), y, for_selection=True)
        rec.update(current_minus_closed=c.value_s - exact, current_err=c.error_estimate_s)
    except Exception as exc:  # noqa: BLE001 - recorded
        rec["current_error"] = f"{type(exc).__name__}: {exc}"
    rec["current_s"] = time.perf_counter() - t0
    try:
        b = crps_b4_r5.crps_b4((comp, comp), (0.5, 0.5), y)
        rec.update(b4_minus_closed=b.value_s - exact, b4_err=b.error_estimate_s)
    except Exception as exc:  # noqa: BLE001 - recorded
        rec["b4_error"] = f"{type(exc).__name__}: {exc}"
    return rec


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    _S.update(c5.build_v4(REPO, ROWS, families=("gamma", "weibull")))
    import crps_b4_r5
    _S["forced"] = {(f, k): _forced(f, k) for f, ks in KS.items() for k in ks}
    tasks = [(f, k, i) for f, ks in KS.items() for k in ks for i in range(ROWS)]
    shapes = {f"{f}:{k}": {"shape_param": _mix((f, k, 0))[0][0].parameters[0], "dispersion": m.dispersion}
              for (f, k), m in _S["forced"].items()}
    proto = []
    for t in tasks:
        specs, probs, y = _mix(t)
        t0 = time.perf_counter()
        try:
            r = crps_b4_r5.crps_b4(specs, probs, y)
            rec = {"value_s": r.value_s, "error_estimate_s": r.error_estimate_s, "refinements": r.refinements,
                   "quad_err_s": r.quad_err_s, "table_bound_s": r.table_bound_s, "tail_bound_s": r.tail_bound_s,
                   "panels": r.panels}
        except Exception as exc:  # noqa: BLE001 - recorded
            rec = {"error": f"{type(exc).__name__}: {exc}"}
        rec.update(family=t[0], k=t[1], row=t[2], y=y, seconds=time.perf_counter() - t0)
        proto.append(rec)
    tables = {str(k): {"h": tb.h, "cells": len(tb.vals) - 1, "max_mid_err": tb.max_mid_err,
                       "met_1e-13": tb.max_mid_err <= crps_b4_r5.TABLE_TOL, "build_s": tb.build_s,
                       "v_lo": tb.v_lo, "v_hi": tb.v_hi, "halfwidth": tb.halfwidth}
              for k, tb in crps_b4_r5._GAMMA_CACHE.items()}
    with open(os.path.join(OUT, "tiny_shape_b4_r5.json"), "w") as fh:
        json.dump({"shapes": shapes, "gamma_tables": tables, "rows": proto}, fh, indent=0)
    print("phase A done", flush=True)
    t0 = time.time()
    with open(os.path.join(OUT, "tiny_shape_current_r5.jsonl"), "w") as fh:
        with mp.get_context("fork").Pool(WORKERS) as pool:
            cur_tasks = sorted((t for t in tasks if t[2] < ROWS_CUR), key=lambda t: t[0] != "gamma")
            for res in pool.imap_unordered(_current, cur_tasks, chunksize=1):
                fh.write(json.dumps(res) + "\n")
                fh.flush()
    wall_b = time.time() - t0
    print("phase B done", wall_b, flush=True)
    with mp.get_context("fork").Pool(WORKERS) as pool:
        br = pool.map(_brute, tasks, chunksize=1)
    print("phase C done", flush=True)
    arb_tasks = [(f, k, yi) for f, ks in KS.items() for k in ks for yi in range(4)]
    with mp.get_context("fork").Pool(WORKERS) as pool:
        arb = pool.map(_arbiter, arb_tasks, chunksize=1)
    with open(os.path.join(OUT, "tiny_shape_brute_arbiter_r5.json"), "w") as fh:
        json.dump({"pool_wall_current_s": wall_b, "brute": br, "arbiter": arb}, fh, indent=0)
    print("phase D done", flush=True)


if __name__ == "__main__":
    main()
