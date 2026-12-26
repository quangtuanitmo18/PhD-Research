"""Edge-case check of the b4 prototype: y = 0, y far below / far above the mixture support.

Reference = brute force: the production distribution_cdf / distribution_sf on every component
(no windowing, no gamma table), composite Gauss-Kronrod 15 in log s on a fine fixed grid, with the
exactly-known outer pieces added analytically. Not the current crps_mixture (too slow for a sweep).
Synthetic rehearsal row 0 (L = 64) mixture only.
Usage: python -I edge_b4.py <paper1_dir> <out_json>
"""
from __future__ import annotations

import json
import math
import os
import random
import sys
import time

REPO = sys.argv[1]
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analysis.main.service_model as sm  # noqa: E402
import crps_b4  # noqa: E402
from analysis.main.length_model import AnalysisContract, fit_length  # noqa: E402
from analysis.main.probability_scores import distribution_cdf, distribution_sf  # noqa: E402
from analysis.rehearsal import pipeline as pl  # noqa: E402

LO, HI, NPAN = 1e-6, 400.0, 240


def brute(specs, probs, y):
    tot = math.fsum(probs)
    pairs = [(c, p / tot) for c, p in zip(specs, probs)]

    def val(s, up):
        if up:
            v = math.fsum(p * distribution_sf(c, s) for c, p in pairs)
        else:
            v = math.fsum(p * distribution_cdf(c, s) for c, p in pairs)
        return v * v

    def integ(a, b, up):
        if b <= a:
            return 0.0
        h = (b - a) / NPAN
        acc = 0.0
        for j in range(NPAN):
            cc = a + (j + 0.5) * h
            for x, wk, _ in crps_b4._NODES:
                t = cc + 0.5 * h * x
                acc += 0.5 * h * wk * math.exp(t) * val(math.exp(t), up)
        return acc
    # F(LO) and S(HI) are checked to be < 1e-17 below, so outer pieces are exact to that level
    assert math.fsum(p * distribution_cdf(c, LO) for c, p in pairs) < 1e-17
    assert math.fsum(p * distribution_sf(c, HI) for c, p in pairs) < 1e-17
    a, b = math.log(LO), math.log(HI)
    if y <= LO:
        return (LO - y) + integ(a, b, True)
    if y >= HI:
        return integ(a, b, False) + (y - HI)
    ly = math.log(y)
    return integ(a, ly, False) + integ(ly, b, True)


def main() -> None:
    cfg = pl.Config()
    train = pl.e1_rows(cfg, "TRAIN", pl.TRAIN_SEEDS)
    c = AnalysisContract()
    lm = fit_length(train, c)
    rng = random.Random(20261204)
    n = cfg.truth.sample_length("F1", 1024, rng)
    y_row = cfg.truth.sample_service(64, n, rng)
    x = {"input_tokens": 64, "task_class": pl.TASK_CLASS, "generation_mode": "NATURAL_EOS"}
    z = {"c_adm": 1, "q_adm": 0}
    ys = [0.0, 1e-9, 1e-3, y_row, 2.0, 30.0, 1000.0]
    out = []
    for fam in cfg.families:
        model = sm.fit_service(train, fam, c)
        specs, probs = sm.online_mixture_components(model, lm, x, z, 1024)
        for y in ys:
            t0 = time.perf_counter()
            r = crps_b4.crps_b4(specs, probs, y)
            tb = time.perf_counter() - t0
            ref = brute(specs, probs, y)
            rec = {"family": fam, "y": y, "b4": r.value_s, "brute": ref, "abs_diff": abs(r.value_s - ref),
                   "b4_error_estimate_s": r.error_estimate_s, "b4_s": tb}
            out.append(rec)
            print(rec, flush=True)
    json.dump(out, open(sys.argv[2], "w"), indent=1)


if __name__ == "__main__":
    main()
