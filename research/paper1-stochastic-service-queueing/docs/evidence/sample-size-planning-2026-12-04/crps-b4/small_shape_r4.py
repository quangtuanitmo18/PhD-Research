"""R4 item 5: small-shape check, b4 (crps_b4_r4) vs current crps_mixture vs brute force.

Weibull and gamma models are fitted on the rehearsal TRAIN rows under length_model.v4_contract()
(length model and service model), then the shape is FORCED with dataclasses.replace on the model's
dispersion: gamma k = 1/dispersion^2 -> dispersion = k^-1/2; weibull k = 1/dispersion -> dispersion = 1/k.
Location weights stay as fitted. k in {1.2, 2, 4}; synthetic rows 0..19 (built as bench_b4.py), M = 1024.
Phases, never overlapping:
  A  b4_r4, single process, all 120 tasks (seconds per call; first call per k includes the gamma table)
  B  current crps_mixture(for_selection=True), fork pool of WORKERS, all 120 tasks (seconds in pool)
  C  brute force (common_r4.brute2), fork pool of WORKERS
Usage: python -I -B small_shape_r4.py <paper1_dir> <out_dir> [workers=8] [rows=20]
"""
from __future__ import annotations

import dataclasses
import json
import multiprocessing as mp
import os
import sys
import time

REPO, OUT = sys.argv[1], sys.argv[2]
WORKERS = int(sys.argv[3]) if len(sys.argv) > 3 else 8
ROWS = int(sys.argv[4]) if len(sys.argv) > 4 else 20
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common_r4 as cm  # noqa: E402

KS = (1.2, 2.0, 4.0)
_S: dict = {}


def _forced(fam: str, k: float):
    disp = k ** -0.5 if fam == "gamma" else 1.0 / k
    return dataclasses.replace(_S["models"][fam], dispersion=disp)


def _mix(task):
    fam, k, i = task
    return cm.mixture(_S, _S["forced"][(fam, k)], i)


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
    b = cm.brute2(specs, probs, y)
    b.update(family=task[0], k=task[1], row=task[2], seconds=time.perf_counter() - t0)
    return b


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    _S.update(cm.build(REPO, ROWS, v4=True))  # puts REPO on sys.path
    import crps_b4_r4
    _S["forced"] = {(f, k): _forced(f, k) for f in ("weibull", "gamma") for k in KS}
    tasks = [(f, k, i) for f in ("weibull", "gamma") for k in KS for i in range(ROWS)]
    shapes = {}
    for f, k in _S["forced"]:
        sp = _mix((f, k, 0))[0][0]
        shapes[f"{f}:{k}"] = {"kind": sp.kind, "shape_param": sp.parameters[0],
                              "dispersion": _S["forced"][(f, k)].dispersion}
    # A: prototype, single process
    proto = []
    for t in tasks:
        specs, probs, y = _mix(t)
        t0 = time.perf_counter()
        try:
            r = crps_b4_r4.crps_b4(specs, probs, y)
            rec = {"value_s": r.value_s, "error_estimate_s": r.error_estimate_s, "refinements": r.refinements,
                   "panels": r.panels, "component_evals": r.component_evals, "table_bound_s": r.table_bound_s}
        except Exception as exc:  # noqa: BLE001 - recorded
            rec = {"error": f"{type(exc).__name__}: {exc}"}
        rec.update(family=t[0], k=t[1], row=t[2], y=y, seconds=time.perf_counter() - t0)
        proto.append(rec)
    tables = {str(k): {"h": t.h, "cells": len(t.vals) - 1, "max_mid_err": t.max_mid_err, "build_s": t.build_s}
              for k, t in crps_b4_r4._GAMMA_CACHE.items()}
    with open(os.path.join(OUT, "small_shape_proto_r4.json"), "w") as fh:
        json.dump({"shapes": shapes, "gamma_tables": tables, "rows": proto}, fh, indent=0)
    print("phase A done", flush=True)
    # B: current routine, pool
    t0 = time.time()
    cur = []
    with open(os.path.join(OUT, "small_shape_current_r4.jsonl"), "w") as fh:
        with mp.get_context("fork").Pool(WORKERS) as pool:
            for res in pool.imap_unordered(_current, tasks, chunksize=1):
                cur.append(res)
                fh.write(json.dumps(res) + "\n")
                fh.flush()
    wall_b = time.time() - t0
    print("phase B done", wall_b, flush=True)
    # C: brute, pool
    with mp.get_context("fork").Pool(WORKERS) as pool:
        br = pool.map(_brute, tasks, chunksize=1)
    with open(os.path.join(OUT, "small_shape_brute_r4.json"), "w") as fh:
        json.dump({"pool_wall_current_s": wall_b, "rows": br}, fh, indent=0)
    print("phase C done", flush=True)


if __name__ == "__main__":
    main()
