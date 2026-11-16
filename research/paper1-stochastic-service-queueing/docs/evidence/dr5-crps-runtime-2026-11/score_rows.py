"""D-R5 sizing study, step 1: per-row online CRPS of every candidate family on REHEARSAL data.

Synthetic data only (analysis.rehearsal.truth). Calls production code read-only:
fit_length, fit_service, score_service_observation (online mixture, for_selection=True).
Usage: python -I score_rows.py <repo_pkg_dir> <truth_name> <out_json>
"""

from __future__ import annotations

import json
import multiprocessing as mp
import sys
import time

REPO = sys.argv[1]
sys.path.insert(0, REPO)

from analysis.rehearsal import pipeline as pl  # noqa: E402
from analysis.rehearsal.truth import Truth  # noqa: E402

TRUTHS = {
    "lognormal": Truth(),
    "gamma_stall": Truth(family="gamma", sigma=0.25, stall_prob=0.02),
}

_STATE: dict = {}


def _init(truth_name: str) -> None:
    import analysis.main.service_model as sm
    from analysis.main.length_model import AnalysisContract, fit_length

    cfg = pl.Config(truth=TRUTHS[truth_name])
    train = pl.e1_rows(cfg, "TRAIN", pl.TRAIN_SEEDS)
    selection = pl.e1_rows(cfg, "SELECTION", pl.SELECTION_SEEDS)
    contract = AnalysisContract()
    lm = fit_length(train, contract)
    models = {f: sm.fit_service(train, f, contract) for f in cfg.families}
    _STATE.update(sm=sm, lm=lm, models=models, selection=selection)


def _score(task: tuple[str, int]) -> tuple[str, int, float, float, float]:
    fam, i = task
    sm = _STATE["sm"]
    row = _STATE["selection"][i]
    t0 = time.perf_counter()
    res = sm.score_service_observation(_STATE["models"][fam], row, length_model=_STATE["lm"], for_selection=True)
    return fam, i, float(res.value_s), float(res.error_estimate_s), time.perf_counter() - t0


def main() -> None:
    truth_name, out = sys.argv[2], sys.argv[3]
    _init(truth_name)
    sel = _STATE["selection"]
    fams = list(_STATE["models"])
    tasks = [(f, i) for f in fams for i in range(len(sel))]
    t0 = time.time()
    with mp.get_context("fork").Pool(8) as pool:
        results = pool.map(_score, tasks, chunksize=4)
    rows = []
    for i, r in enumerate(sel):
        rows.append({
            "run_id": r["run_id"], "mode": r["generation_mode"], "L": r["input_tokens"],
            "cap": r["output_max_tokens"], "n": r["output_tokens"], "s": r["service_s"],
            "crps": {}, "err": {}, "sec": {},
        })
    for fam, i, c, e, s in results:
        rows[i]["crps"][fam] = c
        rows[i]["err"][fam] = e
        rows[i]["sec"][fam] = s
    json.dump({"truth": truth_name, "families": fams, "wall_s": time.time() - t0, "rows": rows},
              open(out, "w"), indent=0)
    print(truth_name, "rows", len(rows), "wall", round(time.time() - t0, 1), "s")


if __name__ == "__main__":
    main()
