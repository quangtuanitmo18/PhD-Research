"""Summarise the R4 outputs (items 1 and 5) into outputs-r4/summary_r4.json and markdown tables (stdout).

For item 1 the b4 error estimate WITH the round-off term is reconstructed as
proto error_estimate_s + 16*ulp(max(|value|, y, 1)), which is exactly what crps_b4_r4 adds
(determinism_r4 shows the r4 value is bitwise the b4 value).
Usage: python -I -B summarize_r4.py <out_r4_dir>
"""
from __future__ import annotations

import json
import math
import os
import statistics as st
import sys

OUT = sys.argv[1]
summary: dict = {}
lines: list[str] = []

with open(os.path.join(OUT, "brute_compare_r4.json")) as fh:
    bc = json.load(fh)
lines += ["### Item 1", "",
          "| family | rows (top10 + random5) | max \\|b4-brute\\| | max \\|current-brute\\| | rows b4 closer | "
          "rows \\|current-brute\\| > current est | rows \\|b4-brute\\| > b4 est (r4) | max brute res_diff | sides with |",
          "|---|---|---|---|---|---|---|---|---|"]
for fam in ("token_linear", "lognormal", "weibull", "gamma"):
    rr = [r for r in bc if r["family"] == fam]
    est_r4 = [r["b4_error_estimate_s"] + 16.0 * math.ulp(max(abs(r["b4"]), r["y"], 1.0)) for r in rr]
    d = {
        "n": len(rr),
        "max_abs_b4_minus_brute": max(abs(r["b4_minus_brute"]) for r in rr),
        "max_abs_current_minus_brute": max(abs(r["current_minus_brute"]) for r in rr),
        "median_abs_current_minus_brute": st.median(abs(r["current_minus_brute"]) for r in rr),
        "rows_b4_closer": sum(abs(r["b4_minus_brute"]) < abs(r["current_minus_brute"]) for r in rr),
        "rows_current_outside_own_estimate": sum(abs(r["current_minus_brute"]) > r["current_error_estimate_s"] for r in rr),
        "rows_b4_outside_r4_estimate": sum(abs(r["b4_minus_brute"]) > e for r, e in zip(rr, est_r4)),
        "rows_b4_outside_old_estimate": sum(abs(r["b4_minus_brute"]) > r["b4_error_estimate_s"] for r in rr),
        "max_brute_res_diff": max(r["res_diff"] for r in rr),
        "max_brute_outer_bound": max(r["outer_bound"] for r in rr),
        "current_minus_brute_sign": sorted({math.copysign(1, r["current_minus_brute"]) for r in rr}),
    }
    summary[f"item1_{fam}"] = d
    lines.append(f"| {fam} | {d['n']} | {d['max_abs_b4_minus_brute']:.1e} | {d['max_abs_current_minus_brute']:.1e} | "
                 f"{d['rows_b4_closer']}/{d['n']} | {d['rows_current_outside_own_estimate']} | "
                 f"{d['rows_b4_outside_r4_estimate']} (old est: {d['rows_b4_outside_old_estimate']}) | "
                 f"{d['max_brute_res_diff']:.0e} | {'b4' if d['rows_b4_closer'] == d['n'] else 'mixed'} |")

pp = os.path.join(OUT, "small_shape_proto_r4.json")
if os.path.exists(pp):
    with open(pp) as fh:
        sp = json.load(fh)
    cur = {}
    with open(os.path.join(OUT, "small_shape_current_r4.jsonl")) as fh:
        for line in fh:
            r = json.loads(line)
            cur[(r["family"], r["k"], r["row"])] = r
    with open(os.path.join(OUT, "small_shape_brute_r4.json")) as fh:
        sb = json.load(fh)
    br = {(r["family"], r["k"], r["row"]): r for r in sb["rows"]}
    summary["item5_shapes"] = sp["shapes"]
    summary["item5_gamma_tables"] = sp["gamma_tables"]
    summary["item5_pool_wall_current_s"] = sb["pool_wall_current_s"]
    lines += ["", "### Item 5", "",
              "| family | k | rows | b4 s/row single (mean; max) | current s/row in pool of 8 (mean) | current failures | "
              "max \\|b4-brute\\| | max \\|current-brute\\| | rows \\|b4-brute\\| > b4 est | rows \\|cur-brute\\| > cur est | "
              "b4 est max | current est max | brute res_diff max |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for fam in ("weibull", "gamma"):
        for k in (1.2, 2.0, 4.0):
            pr = [r for r in sp["rows"] if r["family"] == fam and r["k"] == k]
            keys = [(fam, k, r["row"]) for r in pr]
            ok_p = [r for r in pr if "value_s" in r]
            cu = [cur[key] for key in keys]
            ok_c = [c for c in cu if "value_s" in c]
            fails = [c["error"] for c in cu if "value_s" not in c]
            db = [abs(r["value_s"] - br[(fam, k, r["row"])]["value"]) for r in ok_p]
            dc = [abs(c["value_s"] - br[(fam, k, c["row"])]["value"]) for c in ok_c]
            d = {
                "rows": len(pr), "b4_failures": [r["error"] for r in pr if "value_s" not in r],
                "b4_s_mean": st.mean(r["seconds"] for r in pr), "b4_s_max": max(r["seconds"] for r in pr),
                "current_s_mean_in_pool": st.mean(c["seconds"] for c in cu),
                "current_failures": fails,
                "max_abs_b4_minus_brute": max(db) if db else None,
                "max_abs_current_minus_brute": max(dc) if dc else None,
                "rows_b4_outside_estimate": sum(x > r["error_estimate_s"] for x, r in zip(db, ok_p)),
                "rows_current_outside_estimate": sum(x > c["error_estimate_s"] for x, c in zip(dc, ok_c)),
                "b4_err_max": max(r["error_estimate_s"] for r in ok_p) if ok_p else None,
                "current_err_max": max(c["error_estimate_s"] for c in ok_c) if ok_c else None,
                "brute_res_diff_max": max(br[key]["res_diff"] for key in keys),
                "b4_refinements_max": max((r.get("refinements", 0) for r in ok_p), default=None),
            }
            summary[f"item5_{fam}_{k}"] = d

            def f(v):
                return "n/a" if v is None else f"{v:.1e}"
            lines.append(
                f"| {fam} | {k} | {d['rows']} | {d['b4_s_mean']:.3f}; {d['b4_s_max']:.3f} | {d['current_s_mean_in_pool']:.1f} | "
                f"{len(fails)} | {f(d['max_abs_b4_minus_brute'])} | {f(d['max_abs_current_minus_brute'])} | "
                f"{d['rows_b4_outside_estimate']} | {d['rows_current_outside_estimate']} | {f(d['b4_err_max'])} | "
                f"{f(d['current_err_max'])} | {d['brute_res_diff_max']:.0e} |")
with open(os.path.join(OUT, "summary_r4.json"), "w") as fh:
    json.dump(summary, fh, indent=1)
print("\n".join(lines))
