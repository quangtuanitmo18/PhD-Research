"""Benchmark the b4 prototype (crps_b4.py) against the current crps_mixture at the v4 cap M = 1024.

Synthetic rehearsal data only (analysis.rehearsal truth; TRAIN rows for fitting, SELECTION-style
rows built exactly as scripts/freeze_bench.py builds them). No pilot or FINAL row is read.

Phases (run one after the other, never overlapping):
  1. prototype, single process, every (family, row)  -> per-row seconds
  2. current crps_mixture(for_selection=True), single process, on rows 0..SUB-1 per family
  3. current crps_mixture(for_selection=True) on every (family, row) in a fork pool of WORKERS
     processes (value, error_estimate_s, seconds inside the pool)
Usage: python -I bench_b4.py <paper1_dir> <out_dir> [rows=100] [workers=8] [single_sub=4]
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import platform
import random
import sys
import time

REPO = sys.argv[1]
OUT = sys.argv[2]
ROWS = int(sys.argv[3]) if len(sys.argv) > 3 else 100
WORKERS = int(sys.argv[4]) if len(sys.argv) > 4 else 8
SUB = int(sys.argv[5]) if len(sys.argv) > 5 else 4
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analysis.rehearsal import pipeline as pl  # noqa: E402

_S: dict = {}
XKEYS = ("input_tokens", "task_class", "generation_mode")


def _build() -> dict:
    import analysis.main.service_model as sm
    from analysis.main.length_model import AnalysisContract, fit_length
    cfg = pl.Config()
    train = pl.e1_rows(cfg, "TRAIN", pl.TRAIN_SEEDS)
    c = AnalysisContract()
    lm = fit_length(train, c)
    models = {f: sm.fit_service(train, f, c) for f in cfg.families}
    rng = random.Random(20261204)  # same generator and order as freeze_bench.py
    rows = []
    for i in range(ROWS):
        L = (64, 256, 1024, 4096)[i % 4]
        fam = ("F1", "F2", "F3", "F4", "F5")[i % 5]
        n = cfg.truth.sample_length(fam, 1024, rng)
        rows.append({"service_s": cfg.truth.sample_service(L, n, rng), "input_tokens": L,
                     "task_class": pl.TASK_CLASS, "generation_mode": "NATURAL_EOS", "c_adm": 1,
                     "q_adm": 0, "output_max_tokens": 1024, "output_tokens": n})
    return {"sm": sm, "lm": lm, "models": models, "rows": rows, "families": list(cfg.families)}


def _mixture(fam: str, i: int):
    row = _S["rows"][i]
    x = {k: row[k] for k in XKEYS}
    z = {"c_adm": row["c_adm"], "q_adm": row["q_adm"]}
    specs, probs = _S["sm"].online_mixture_components(_S["models"][fam], _S["lm"], x, z, 1024)
    return specs, probs, row["service_s"]


def _init() -> None:
    _S.update(_build())


def _current(task: tuple[str, int]) -> dict:
    from analysis.main.probability_scores import crps_mixture
    fam, i = task
    specs, probs, y = _mixture(fam, i)
    t0 = time.perf_counter()
    try:
        r = crps_mixture(specs, probs, y, for_selection=True)
        out = {"value_s": r.value_s, "error_estimate_s": r.error_estimate_s, "evaluations": r.evaluations}
    except Exception as exc:  # noqa: BLE001 - recorded, not hidden
        out = {"error": f"{type(exc).__name__}: {exc}"}
    out.update(family=fam, row=i, seconds=time.perf_counter() - t0)
    return out


def main() -> None:
    import crps_b4
    os.makedirs(OUT, exist_ok=True)
    meta = {"rows_per_family": ROWS, "workers": WORKERS, "single_process_subsample": SUB, "cap": 1024,
            "python": sys.version, "platform": platform.platform(), "cpu_count": os.cpu_count(),
            "gk15_selfcheck_max_abs_err": crps_b4.gk15_selfcheck(),
            "started": time.strftime("%Y-%m-%dT%H:%M:%S")}
    _S.update(_build())
    fams = _S["families"]
    meta["row_inputs"] = [{k: r[k] for k in ("input_tokens", "output_tokens", "service_s")} for r in _S["rows"]]

    # phase 1: prototype, single process
    proto: list[dict] = []
    for fam in fams:
        first = True
        for i in range(ROWS):
            specs, probs, y = _mixture(fam, i)
            t0 = time.perf_counter()
            r = crps_b4.crps_b4(specs, probs, y)
            dt = time.perf_counter() - t0
            proto.append({"family": fam, "row": i, "value_s": r.value_s, "error_estimate_s": r.error_estimate_s,
                          "quad_err_s": r.quad_err_s, "tail_bound_s": r.tail_bound_s,
                          "table_bound_s": r.table_bound_s, "panels": r.panels,
                          "component_evals": r.component_evals, "refinements": r.refinements,
                          "seconds": dt, "first_call_of_family": first})
            first = False
    meta["gamma_tables"] = {str(k): {"h": t.h, "cells": len(t.vals) - 1, "max_mid_err": t.max_mid_err,
                                     "build_s": t.build_s, "v_lo": t.v_lo, "v_hi": t.v_hi}
                            for k, t in crps_b4._GAMMA_CACHE.items()}
    json.dump(proto, open(os.path.join(OUT, "proto_rows.json"), "w"), indent=0)
    print("phase 1 done", flush=True)

    # phase 2: current routine, single process, subsample
    single = []
    for fam in fams:
        for i in range(SUB):
            single.append(_current((fam, i)))
            print("single", single[-1], flush=True)
    json.dump(single, open(os.path.join(OUT, "current_single_rows.json"), "w"), indent=0)

    # phase 3: current routine, fork pool (longest family first for load balance)
    order = ["gamma"] + [f for f in fams if f != "gamma"]
    tasks = [(f, i) for f in order for i in range(ROWS)]
    t0 = time.time()
    pooled = []
    with open(os.path.join(OUT, "current_pool_rows.jsonl"), "w") as fh:
        with mp.get_context("fork").Pool(WORKERS, initializer=_init) as pool:
            for res in pool.imap_unordered(_current, tasks, chunksize=1):
                pooled.append(res)
                fh.write(json.dumps(res) + "\n")
                fh.flush()
    meta["pool_wall_s"] = time.time() - t0
    meta["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    json.dump(meta, open(os.path.join(OUT, "meta.json"), "w"), indent=1)
    print("done", meta["pool_wall_s"], flush=True)


if __name__ == "__main__":
    main()
