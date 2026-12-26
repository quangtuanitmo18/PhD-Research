"""R4 item 1: brute-force arbiter on all four families at M = 1024.

Per family: the 10 rows with the largest |b4 - current| (outputs/proto_rows.json vs
outputs/current_pool_rows.jsonl, both from the original benchmark, read-only) plus 5 further rows
drawn with random.Random(20261205) from the remaining 90. Brute force (common_r4.brute2, fork pool)
is compared with both stored values.
Usage: python -I -B brute_compare_r4.py <paper1_dir> <out_json> [workers=8]
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import random
import sys
import time

REPO, OUT_JSON = sys.argv[1], sys.argv[2]
WORKERS = int(sys.argv[3]) if len(sys.argv) > 3 else 8
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common_r4 as cm  # noqa: E402

_S: dict = {}


def _work(task):
    fam, i = task
    specs, probs, y = cm.mixture(_S, _S["models"][fam], i)
    t0 = time.perf_counter()
    b = cm.brute2(specs, probs, y)
    b.update(family=fam, row=i, y=y, brute_s=time.perf_counter() - t0)
    return b


def main() -> None:
    proto = {(r["family"], r["row"]): r for r in json.load(open(os.path.join(HERE, "outputs", "proto_rows.json")))}
    cur = {}
    with open(os.path.join(HERE, "outputs", "current_pool_rows.jsonl")) as fh:
        for line in fh:
            r = json.loads(line)
            cur[(r["family"], r["row"])] = r
    _S.update(cm.build(REPO, 100))
    rng = random.Random(20261205)
    tasks, kind = [], {}
    for fam in ("token_linear", "lognormal", "weibull", "gamma"):
        rows = sorted(range(100), key=lambda i: -abs(proto[(fam, i)]["value_s"] - cur[(fam, i)]["value_s"]))
        top = rows[:10]
        rnd = sorted(rng.sample(sorted(rows[10:]), 5))
        for i in top:
            tasks.append((fam, i)); kind[(fam, i)] = "top10"
        for i in rnd:
            tasks.append((fam, i)); kind[(fam, i)] = "random5"
    with mp.get_context("fork").Pool(WORKERS) as pool:
        res = pool.map(_work, tasks, chunksize=1)
    out = []
    for b in res:
        k = (b["family"], b["row"])
        b4v, cv = proto[k]["value_s"], cur[k]["value_s"]
        b.update(selection=kind[k], b4=b4v, current=cv, b4_minus_brute=b4v - b["value"],
                 current_minus_brute=cv - b["value"], current_error_estimate_s=cur[k]["error_estimate_s"],
                 b4_error_estimate_s=proto[k]["error_estimate_s"])
        out.append(b)
    with open(OUT_JSON, "w") as fh:
        json.dump(out, fh, indent=1)
    for fam in ("token_linear", "lognormal", "weibull", "gamma"):
        rr = [r for r in out if r["family"] == fam]
        mb = max(abs(r["b4_minus_brute"]) for r in rr)
        mc = max(abs(r["current_minus_brute"]) for r in rr)
        closer = sum(abs(r["b4_minus_brute"]) < abs(r["current_minus_brute"]) for r in rr)
        print(fam, "n", len(rr), "max|b4-brute|", f"{mb:.2e}", "max|cur-brute|", f"{mc:.2e}",
              "b4 closer on", closer, "max res_diff", f"{max(r['res_diff'] for r in rr):.1e}",
              "max outer", f"{max(r['outer_bound'] for r in rr):.1e}",
              "cur err max", f"{max(r['current_error_estimate_s'] for r in rr):.1e}", flush=True)


if __name__ == "__main__":
    main()
