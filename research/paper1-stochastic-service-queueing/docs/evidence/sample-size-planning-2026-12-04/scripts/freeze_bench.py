"""Freeze-step rehearsal on the Mac (reviewer ruling of 2026-12-04, "freeze wait").

Times the parts of the DEV -> FINAL model freeze that exist as frozen code, on synthetic planning
data (analysis.rehearsal truth; no pilot or FINAL row is read):
1. fit_length and fit_service for the four candidate families on a TRAIN set;
2. online CRPS (score_service_observation, for_selection=True) per SELECTION row at the v4 output
   cap M* = 1024, for each family, in a pool of WORKERS processes (b1-style parallelism over rows).
The v4 chain that strings these together (S10 wiring) does not exist, so its glue is not timed.
Usage: python -I freeze_bench.py <paper1_dir> <out_json> [rows_per_family] [workers]
"""
from __future__ import annotations

import json
import multiprocessing as mp
import random
import sys
import time

REPO = sys.argv[1]
sys.path.insert(0, REPO)
from analysis.rehearsal import pipeline as pl  # noqa: E402

ROWS = int(sys.argv[3]) if len(sys.argv) > 3 else 16
WORKERS = int(sys.argv[4]) if len(sys.argv) > 4 else 8
_S: dict = {}


def _init() -> None:
    import analysis.main.service_model as sm
    from analysis.main.length_model import AnalysisContract, fit_length
    cfg = pl.Config()
    train = pl.e1_rows(cfg, "TRAIN", pl.TRAIN_SEEDS)
    c = AnalysisContract()
    lm = fit_length(train, c)
    models = {f: sm.fit_service(train, f, c) for f in cfg.families}
    rng = random.Random(20261204)
    rows = []
    for i in range(ROWS):
        L = (64, 256, 1024, 4096)[i % 4]
        fam = ("F1", "F2", "F3", "F4", "F5")[i % 5]
        n = cfg.truth.sample_length(fam, 1024, rng)
        rows.append({"service_s": cfg.truth.sample_service(L, n, rng), "input_tokens": L,
                     "task_class": pl.TASK_CLASS, "generation_mode": "NATURAL_EOS", "c_adm": 1,
                     "q_adm": 0, "output_max_tokens": 1024, "output_tokens": n})
    _S.update(sm=sm, lm=lm, models=models, rows=rows)


def _score(task: tuple[str, int]) -> tuple[str, int, float]:
    fam, i = task
    t0 = time.perf_counter()
    _S["sm"].score_service_observation(_S["models"][fam], _S["rows"][i], length_model=_S["lm"], for_selection=True)
    return fam, i, time.perf_counter() - t0


def main() -> None:
    import analysis.main.service_model as sm
    from analysis.main.length_model import AnalysisContract, fit_length
    out: dict = {"rows_per_family": ROWS, "workers": WORKERS, "cap": 1024}
    cfg = pl.Config()
    train = pl.e1_rows(cfg, "TRAIN", pl.TRAIN_SEEDS)
    out["train_rows"] = len(train)
    c = AnalysisContract()
    t0 = time.perf_counter(); lm = fit_length(train, c); out["fit_length_s"] = time.perf_counter() - t0
    fits = {}
    for f in cfg.families:
        t0 = time.perf_counter(); sm.fit_service(train, f, c); fits[f] = time.perf_counter() - t0
    out["fit_service_s"] = fits
    fams = list(cfg.families)
    tasks = [(f, i) for f in fams for i in range(ROWS)]
    t0 = time.time()
    with mp.get_context("fork").Pool(WORKERS, initializer=_init) as pool:
        res = pool.map(_score, tasks, chunksize=1)
    out["pool_wall_s"] = time.time() - t0
    per = {f: [s for ff, _, s in res if ff == f] for f in fams}
    out["per_row_in_pool_s"] = {f: sum(v) / len(v) for f, v in per.items()}
    out["pool_wall_per_row_all_families_s"] = out["pool_wall_s"] / ROWS
    json.dump(out, open(sys.argv[2], "w"), indent=1, sort_keys=True)
    print(json.dumps(out, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
