"""Shared helpers for the R4 validation scripts (reviewer ruling on revision 4, item 4).

build(): rehearsal TRAIN fit + the SAME synthetic SELECTION-style rows as bench_b4.py / freeze_bench.py
(random.Random(20261204), L cycling 64/256/1024/4096, length family F1..F5, M = 1024). No pilot,
SELECTION-split or FINAL row is read.
brute(): independent reference CRPS. The production distribution_cdf / distribution_sf on EVERY
component (no windowing, no table, no closed-form outer pieces inside the grid), composite
Gauss-Kronrod 15 in log s on [LO, HI] with a breakpoint at log y, at two resolutions. LO is chosen
so that F(LO) <= 1e-13, HI so that the mixture tail first moment E[X 1{X > HI}] <= 1e-16.
"""
from __future__ import annotations

import math
import random
import sys

XKEYS = ("input_tokens", "task_class", "generation_mode")
_GK = None


def build(repo: str, rows: int = 100, v4: bool = False) -> dict:
    """v4=False: AnalysisContract() as freeze_bench.py / bench_b4.py; v4=True: length_model.v4_contract()."""
    sys.path.insert(0, repo)
    import analysis.main.service_model as sm
    from analysis.main.length_model import AnalysisContract, fit_length, v4_contract
    from analysis.rehearsal import pipeline as pl
    cfg = pl.Config()
    train = pl.e1_rows(cfg, "TRAIN", pl.TRAIN_SEEDS)
    c = v4_contract() if v4 else AnalysisContract()
    lm = fit_length(train, c)
    models = {f: sm.fit_service(train, f, c) for f in cfg.families}
    rng = random.Random(20261204)
    out = []
    for i in range(rows):
        L = (64, 256, 1024, 4096)[i % 4]
        fam = ("F1", "F2", "F3", "F4", "F5")[i % 5]
        n = cfg.truth.sample_length(fam, 1024, rng)
        out.append({"service_s": cfg.truth.sample_service(L, n, rng), "input_tokens": L,
                     "task_class": pl.TASK_CLASS, "generation_mode": "NATURAL_EOS", "c_adm": 1,
                     "q_adm": 0, "output_max_tokens": 1024, "output_tokens": n})
    return {"sm": sm, "lm": lm, "models": models, "rows": out, "families": list(cfg.families),
            "train": train, "contract": c, "pl": pl, "cfg": cfg}


def mixture(S: dict, model, i: int):
    row = S["rows"][i]
    x = {k: row[k] for k in XKEYS}
    z = {"c_adm": row["c_adm"], "q_adm": row["q_adm"]}
    specs, probs = S["sm"].online_mixture_components(model, S["lm"], x, z, 1024)
    return specs, probs, row["service_s"]


def _nodes():
    global _GK
    if _GK is None:
        import os
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import crps_b4_r4
        _GK = crps_b4_r4._NODES
    return _GK


def brute(specs, probs, y: float, npan: int) -> dict:
    """Return {'value', 'outer_bound', 'lo', 'hi'} for one resolution (npan panels per segment)."""
    from analysis.main.probability_scores import (
        distribution_cdf,
        distribution_sf,
        distribution_tail_first_moment,
    )
    tot = math.fsum(probs)
    pairs = [(c, p / tot) for c, p in zip(specs, probs, strict=True) if p > 0.0]

    def F(s):
        return math.fsum(p * distribution_cdf(c, s) for c, p in pairs)

    def S(s):
        return math.fsum(p * distribution_sf(c, s) for c, p in pairs)

    def tail(u):
        return math.fsum(p * distribution_tail_first_moment(c, u) for c, p in pairs)

    lo = 1e-6
    while F(lo) > 1e-13:
        lo *= 0.5
    hi = 10.0
    while tail(hi) > 1e-16:
        hi *= 2.0
    nodes = _nodes()

    def integ(a, b, up):
        if b <= a:
            return 0.0
        h = (b - a) / npan
        acc = []
        for j in range(npan):
            cc = a + (j + 0.5) * h
            for x, wk, _ in nodes:
                t = cc + 0.5 * h * x
                s = math.exp(t)
                v = S(s) if up else F(s)
                acc.append(0.5 * h * wk * s * v * v)
        return math.fsum(acc)

    la, lb = math.log(lo), math.log(hi)
    f_lo = F(lo)
    t_hi = tail(hi)
    outer = lo * f_lo * f_lo + t_hi  # int_0^lo F^2 <= lo F(lo)^2 ; int_hi^inf S^2 <= E[X 1{X>hi}]
    if y <= lo:
        val = (lo - y) + integ(la, lb, True)  # on (y, lo): S^2 = 1 - O(F(lo))
        outer += 2.0 * (lo - y) * f_lo
    elif y >= hi:
        val = integ(la, lb, False) + (y - hi)  # on (hi, y): F^2 = 1 - O(S)
        outer += 2.0 * t_hi
    else:
        ly = math.log(y)
        val = integ(la, ly, False) + integ(ly, lb, True)
    return {"value": val, "outer_bound": outer, "lo": lo, "hi": hi}


def brute2(specs, probs, y: float, npan: int = 240) -> dict:
    """Brute at npan and 2*npan panels per segment; 'value' is the fine one, 'res_diff' = |fine - coarse|."""
    a = brute(specs, probs, y, npan)
    b = brute(specs, probs, y, 2 * npan)
    return {"value": b["value"], "coarse": a["value"], "res_diff": abs(b["value"] - a["value"]),
            "outer_bound": b["outer_bound"], "lo": b["lo"], "hi": b["hi"]}
