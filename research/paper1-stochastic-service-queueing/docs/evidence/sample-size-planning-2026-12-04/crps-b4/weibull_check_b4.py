"""Arbiter for the weibull disagreement: brute-force reference (edge_b4.brute: production CDF/SF on
every component, no windowing, fine fixed GK15 grid) vs b4 and vs the current routine's stored
values, on the 10 weibull rows with the largest |b4 - current|. Usage: python -I weibull_check_b4.py <paper1_dir> <out_dir>
"""
from __future__ import annotations

import json
import os
import sys

REPO, OUT = sys.argv[1], sys.argv[2]
sys.argv = [sys.argv[0], REPO, "100"]
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bench_b4 as bb  # noqa: E402
import crps_b4  # noqa: E402
from edge_b4 import brute  # noqa: E402

bb.ROWS = 100
bb._S.update(bb._build())
cur = {r["row"]: r for r in map(json.loads, open(os.path.join(OUT, "current_pool_rows.jsonl"))) if r["family"] == "weibull"}
proto = {r["row"]: r for r in json.load(open(os.path.join(OUT, "proto_rows.json"))) if r["family"] == "weibull"}
rows = sorted(cur, key=lambda i: -abs(proto[i]["value_s"] - cur[i]["value_s"]))[:10]
res = []
for i in rows:
    specs, probs, y = bb._mixture("weibull", i)
    ref = brute(specs, probs, y)
    b4 = crps_b4.crps_b4(specs, probs, y).value_s
    rec = {"row": i, "y": y, "brute": ref, "b4_minus_brute": b4 - ref, "current_minus_brute": cur[i]["value_s"] - ref,
           "current_error_estimate_s": cur[i]["error_estimate_s"]}
    res.append(rec)
    print(rec, flush=True)
json.dump(res, open(os.path.join(OUT, "weibull_arbiter.json"), "w"), indent=1)
