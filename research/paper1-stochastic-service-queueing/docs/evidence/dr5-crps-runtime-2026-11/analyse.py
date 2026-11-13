"""D-R5 sizing study, step 2: runtime by cap, and how selection behaves on per-run subsamples.

Reads the JSON written by score_rows.py (synthetic rehearsal data only).
Selection rule mirrored from service_model.select_service_family: mean over runs of the per-run
mean CRPS, winner by (round(mean, 6), complexity rank, candidate order).
"""

from __future__ import annotations

import json
import math
import random
import statistics as st
import sys
from collections import defaultdict

RANK = {"empirical": 0, "token_linear": 1, "lognormal": 2, "gamma": 3, "weibull": 4}


def winner(rows_by_run: dict[str, list[dict]], fams: list[str]) -> str:
    means = {}
    for f in fams:
        per_run = [math.fsum(r["crps"][f] for r in rs) / len(rs) for rs in rows_by_run.values() if rs]
        means[f] = math.fsum(per_run) / len(per_run)
    return min(fams, key=lambda f: (round(means[f], 6), RANK.get(f, 99), fams.index(f))), means


def main(path: str) -> None:
    d = json.load(open(path))
    fams, rows = d["families"], d["rows"]
    print(f"== {d['truth']}: {len(rows)} SELECTION rows, wall {d['wall_s']:.0f} s on 8 processes")

    # runtime by (mode, cap): mean seconds per row per family evaluation
    by = defaultdict(list)
    for r in rows:
        for f in fams:
            by[(r["mode"], r["cap"])].append(r["sec"][f])
    print("runtime per row per family (s): mode cap -> mean / p95")
    for k in sorted(by):
        v = sorted(by[k])
        print(f"  {k[0]:13s} M={k[1]:4d}: {st.mean(v):.3f} / {v[int(0.95 * (len(v) - 1))]:.3f}")
    print(f"  max CRPS error estimate: {max(max(r['err'].values()) for r in rows):.2e} s")

    by_run = defaultdict(list)
    for r in rows:
        by_run[r["run_id"]].append(r)
    w, means = winner(by_run, fams)
    print("full-data mean CRPS (s):", {f: round(m, 6) for f, m in means.items()}, "-> winner", w)

    # paired per-row differences against the winner (NATURAL_EOS rows carry the length uncertainty)
    print("paired difference d = CRPS(f) - CRPS(winner): mean, sd, n for P(correct order) ~0.99 (normal approx)")
    for f in fams:
        if f == w:
            continue
        dd = [r["crps"][f] - r["crps"][w] for r in rows]
        m, s = st.mean(dd), st.stdev(dd)
        n99 = math.inf if m <= 0 else (2.326 * s / m) ** 2
        print(f"  {f:12s} mean {m:+.5f}  sd {s:.5f}  rel.gap {m / means[w]:+.3%}  n99 ~ {n99:,.0f}")

    # empirical subsampling: same fraction from every run, seeded, 2000 repeats
    rng = random.Random(20261113)
    print("stratified subsample (fraction of each run) -> P(same winner), 2000 repeats")
    for frac in (0.05, 0.1, 0.2, 0.3, 0.5):
        hit, regrets = 0, []
        for _ in range(2000):
            sub = {k: rng.sample(v, max(1, round(frac * len(v)))) for k, v in by_run.items()}
            ws = winner(sub, fams)[0]
            hit += ws == w
            regrets.append((means[ws] - means[w]) / means[w])
        regrets.sort()
        n_rows = sum(max(1, round(frac * len(v))) for v in by_run.values())
        print(f"  {frac:4.0%} ({n_rows:4d} rows): P(same) {hit / 2000:.3f}  "
              f"regret mean {st.mean(regrets):.4%}  p95 {regrets[1899]:.4%}  max {regrets[-1]:.4%}")


if __name__ == "__main__":
    for p in sys.argv[1:]:
        main(p)
