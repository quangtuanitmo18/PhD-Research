"""Summarise bench_b4.py outputs into summary.json and a markdown table (stdout).

Usage: python -I summarize_b4.py <out_dir>
"""
from __future__ import annotations

import json
import os
import statistics as st
import sys

OUT = sys.argv[1]
proto = json.load(open(os.path.join(OUT, "proto_rows.json")))
single = json.load(open(os.path.join(OUT, "current_single_rows.json")))
pooled = [json.loads(line) for line in open(os.path.join(OUT, "current_pool_rows.jsonl"))]
meta = json.load(open(os.path.join(OUT, "meta.json")))

fams = ["token_linear", "lognormal", "weibull", "gamma"]
pmap = {(r["family"], r["row"]): r for r in proto}
summary: dict = {"workers": meta["workers"], "pool_wall_s": meta["pool_wall_s"], "families": {}}
lines = ["| family | rows compared | current s/row, single process (n) | current s/row in pool of 8 | "
         "prototype s/row, single process (steady / first call) | speed-up (single / pool) | "
         "max abs diff (s) | max rel diff | current error_estimate_s max (median) | "
         "prototype error_estimate_s max | rows where abs diff > current error_estimate_s |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
for f in fams:
    cur = [r for r in pooled if r["family"] == f and "value_s" in r]
    failed = [r for r in pooled if r["family"] == f and "value_s" not in r]
    sing = [r["seconds"] for r in single if r["family"] == f and "value_s" in r]
    pr = [pmap[(f, r["row"])] for r in cur]
    pr_all = [r for r in proto if r["family"] == f]
    steady = [r["seconds"] for r in pr_all if not r["first_call_of_family"]]
    first = [r["seconds"] for r in pr_all if r["first_call_of_family"]]
    diffs = [abs(p["value_s"] - c["value_s"]) for p, c in zip(pr, cur)]
    rels = [abs(p["value_s"] - c["value_s"]) / abs(c["value_s"]) for p, c in zip(pr, cur)]
    cerr = [c["error_estimate_s"] for c in cur]
    exceed = sum(1 for d, e in zip(diffs, cerr) if d > e)
    pmean = st.mean(steady)
    smean = st.mean(sing) if sing else float("nan")
    poolmean = st.mean(c["seconds"] for c in cur)
    worst = max(range(len(diffs)), key=lambda k: diffs[k])
    d = {"rows_compared": len(cur), "current_failed": len(failed),
         "current_failures": [r["error"] for r in failed][:5],
         "current_single_s_mean": smean, "current_single_n": len(sing),
         "current_pool_s_mean": poolmean,
         "proto_s_mean_steady": pmean, "proto_s_first_call": first[0] if first else None,
         "proto_s_max": max(steady),
         "speedup_single": smean / pmean, "speedup_pool_vs_proto_single": poolmean / pmean,
         "max_abs_diff_s": max(diffs), "median_abs_diff_s": st.median(diffs),
         "max_rel_diff": max(rels), "worst_row": cur[worst]["row"],
         "current_err_max": max(cerr), "current_err_median": st.median(cerr),
         "proto_err_max": max(p["error_estimate_s"] for p in pr),
         "rows_absdiff_gt_current_err": exceed,
         "proto_refinements_max": max(p["refinements"] for p in pr_all)}
    summary["families"][f] = d
    lines.append(
        f"| {f} | {len(cur)}{' (+%d failed)' % len(failed) if failed else ''} | {smean:.1f} ({len(sing)}) | "
        f"{poolmean:.1f} | {pmean:.3f} / {d['proto_s_first_call']:.3f} | "
        f"{d['speedup_single']:.0f}x / {d['speedup_pool_vs_proto_single']:.0f}x | {d['max_abs_diff_s']:.1e} | "
        f"{d['max_rel_diff']:.1e} | {d['current_err_max']:.1e} ({d['current_err_median']:.1e}) | "
        f"{d['proto_err_max']:.1e} | {exceed} |")
json.dump(summary, open(os.path.join(OUT, "summary.json"), "w"), indent=1)
print("\n".join(lines))
