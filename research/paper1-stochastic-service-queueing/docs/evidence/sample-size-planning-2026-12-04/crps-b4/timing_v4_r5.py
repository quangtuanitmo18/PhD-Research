"""R5 item a: timing under the v4 analysis contract at the fitted shapes, M = 1024.

Families: the 12 DR-2 R4.3/R4.4 kernel candidates ({lognormal, gamma, weibull} x [ln rho_nom] x
[ln(1+Q_adm)]) and token_linear (B0), fitted by common_r5.build_v4 (length_model.v4_contract()).
Phases, never overlapping:
  1  crps_b4_r5, single process, rows 0..ROWS_B4-1 of every family (b4 does not depend on
     for_selection; it always targets 1e-8 s absolute)
  2  current crps_mixture(for_selection=True)  in a fork pool of WORKERS, rows 0..ROWS_CUR-1
  3  current crps_mixture(for_selection=False) in a fork pool of WORKERS, rows 0..ROWS_CUR-1
Usage: python -I -B timing_v4_r5.py <paper1_dir> <out_dir> [workers=8] [rows_b4=100] [rows_cur=16]
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import platform
import sys
import time

REPO, OUT = sys.argv[1], sys.argv[2]
WORKERS = int(sys.argv[3]) if len(sys.argv) > 3 else 8
ROWS_B4 = int(sys.argv[4]) if len(sys.argv) > 4 else 100
ROWS_CUR = int(sys.argv[5]) if len(sys.argv) > 5 else 16
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common_r5 as c5  # noqa: E402

_S: dict = {}


def _current(task):
    from analysis.main.probability_scores import crps_mixture
    fam, i, sel = task
    specs, probs, y = c5.mixture(_S, _S["models"][fam], i)
    t0 = time.perf_counter()
    try:
        r = crps_mixture(specs, probs, y, for_selection=sel)
        out = {"value_s": r.value_s, "error_estimate_s": r.error_estimate_s, "evaluations": r.evaluations}
    except Exception as exc:  # noqa: BLE001 - recorded
        out = {"error": f"{type(exc).__name__}: {exc}"}
    out.update(family=fam, row=i, for_selection=sel, seconds=time.perf_counter() - t0)
    return out


def _pool(sel: bool, path: str) -> float:
    fams = sorted(c5.FAMILIES_V4, key=lambda f: (not f.startswith("gamma"), f))  # slow ones first
    tasks = [(f, i, sel) for f in fams for i in range(ROWS_CUR)]
    t0 = time.time()
    with open(path, "w") as fh:
        with mp.get_context("fork").Pool(WORKERS) as pool:
            for res in pool.imap_unordered(_current, tasks, chunksize=1):
                fh.write(json.dumps(res) + "\n")
                fh.flush()
    return time.time() - t0


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    meta = {"workers": WORKERS, "rows_b4": ROWS_B4, "rows_current": ROWS_CUR, "python": sys.version,
            "platform": platform.platform(), "cpu_count": os.cpu_count(),
            "started": time.strftime("%Y-%m-%dT%H:%M:%S")}
    _S.update(c5.build_v4(REPO, max(ROWS_B4, ROWS_CUR)))
    import crps_b4_r5
    meta["contract"] = {"schema_version": _S["contract"].schema_version,
                        "task_classes": list(_S["contract"].task_classes)}
    meta["shapes"] = {}
    for f, m in _S["models"].items():
        sp = c5.mixture(_S, m, 0)[0][0]
        meta["shapes"][f] = {"kind": sp.kind, "parameters_row0_comp0": list(sp.parameters), "dispersion": m.dispersion}
    proto = []
    for fam in c5.FAMILIES_V4:
        for i in range(ROWS_B4):
            specs, probs, y = c5.mixture(_S, _S["models"][fam], i)
            t0 = time.perf_counter()
            try:
                r = crps_b4_r5.crps_b4(specs, probs, y)
                rec = {"value_s": r.value_s, "error_estimate_s": r.error_estimate_s, "refinements": r.refinements}
            except Exception as exc:  # noqa: BLE001 - recorded
                rec = {"error": f"{type(exc).__name__}: {exc}"}
            rec.update(family=fam, row=i, y=y, components=len(specs), seconds=time.perf_counter() - t0)
            proto.append(rec)
    meta["gamma_tables"] = {str(k): {"h": t.h, "cells": len(t.vals) - 1, "max_mid_err": t.max_mid_err,
                                     "build_s": t.build_s} for k, t in crps_b4_r5._GAMMA_CACHE.items()}
    with open(os.path.join(OUT, "timing_b4_r5.json"), "w") as fh:
        json.dump(proto, fh, indent=0)
    print("phase 1 done", flush=True)
    meta["pool_wall_selection_s"] = _pool(True, os.path.join(OUT, "timing_current_sel_r5.jsonl"))
    print("phase 2 done", meta["pool_wall_selection_s"], flush=True)
    meta["pool_wall_final_s"] = _pool(False, os.path.join(OUT, "timing_current_final_r5.jsonl"))
    print("phase 3 done", meta["pool_wall_final_s"], flush=True)
    meta["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    with open(os.path.join(OUT, "timing_meta_r5.json"), "w") as fh:
        json.dump(meta, fh, indent=1)


if __name__ == "__main__":
    main()
