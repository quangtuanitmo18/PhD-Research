"""Shared helpers for the R5 checks (reviewer ruling on revision 4, item 6). Synthetic rehearsal data only.

build_v4(rows): the v4 analysis contract exactly as the v4 code builds it (length_model.v4_contract(),
the default of select_service_family_v4, service_model.py:1943), fit_length + fit_service on the
rehearsal E1 TRAIN rows for the 12 DR-2 R4.3/R4.4 kernel candidates and token_linear (B0).
E1 rows carry no nominal load and no queue state, so a synthetic rho_target (0.40/0.75/0.92, the DEV
values) and q_adm (0/1/2) are attached by row index to TRAIN and to the scored rows; the rehearsal truth
does not depend on them, so the fitted gamma / delta are near 0 and the mixtures keep the v4 structure.
Scored rows: as bench_b4.py (random.Random(20261204), L cycling 64/256/1024/4096, F1..F5, M = 1024).
brute / brute2: re-exported from common_r4 (unchanged).
"""
from __future__ import annotations

import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from common_r4 import brute, brute2  # noqa: E402,F401

RHOS = (0.40, 0.75, 0.92)
QS = (0, 1, 2)
KERNEL_FAMILIES = tuple(f"{b}{r}{q}" for b in ("lognormal", "gamma", "weibull") for r in ("", "_rho") for q in ("", "_q"))
FAMILIES_V4 = ("token_linear", *KERNEL_FAMILIES)


def build_v4(repo: str, rows: int = 100, families=FAMILIES_V4) -> dict:
    sys.path.insert(0, repo)
    import analysis.main.service_model as sm
    from analysis.main.length_model import fit_length, v4_contract
    from analysis.rehearsal import pipeline as pl
    cfg = pl.Config()
    c = v4_contract()
    train = [dict(r, rho_target=RHOS[k % 3], q_adm=QS[k % 3]) for k, r in
             enumerate(pl.e1_rows(cfg, "TRAIN", pl.TRAIN_SEEDS))]
    lm = fit_length(train, c)
    models = {f: sm.fit_service(train, f, c) for f in families}
    rng = random.Random(20261204)
    out = []
    for i in range(rows):
        L = (64, 256, 1024, 4096)[i % 4]
        fam = ("F1", "F2", "F3", "F4", "F5")[i % 5]
        n = cfg.truth.sample_length(fam, 1024, rng)
        out.append({"service_s": cfg.truth.sample_service(L, n, rng), "input_tokens": L,
                    "task_class": pl.TASK_CLASS, "generation_mode": "NATURAL_EOS", "c_adm": 1,
                    "q_adm": QS[i % 3], "rho_target": RHOS[i % 3], "output_max_tokens": 1024,
                    "output_tokens": n})
    return {"sm": sm, "lm": lm, "models": models, "rows": out, "contract": c, "train": train}


def mixture(S: dict, model, i: int):
    row = S["rows"][i]
    x = {"input_tokens": row["input_tokens"], "task_class": row["task_class"],
         "generation_mode": row["generation_mode"]}
    if S["sm"].family_parts(model.family)[1]:
        x["rho_target"] = row["rho_target"]
    z = {"c_adm": row["c_adm"], "q_adm": row["q_adm"]}
    specs, probs = S["sm"].online_mixture_components(model, S["lm"], x, z, 1024)
    return specs, probs, row["service_s"]
