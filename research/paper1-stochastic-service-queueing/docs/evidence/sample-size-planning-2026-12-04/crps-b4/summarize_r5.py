"""Summarise the R5 outputs: item a (timing + projections with arithmetic), item b (tiny shapes),
item d (fallback counts under "b4 if covered and its estimate <= 1e-8, else current").

Projection rules (same method as the 91 h figure of the sample-size draft section 6: mean seconds per
row measured INSIDE a pool of 8, summed over the families scored, times rows, divided by 8 workers):
  freeze, current = sum_f t_sel(f) * 10 000 / 8      (t_sel: for_selection=True, in pool)
  FINAL,  current = (t_fin(W) + t_fin(B0)) * 29 000 / 8  (t_fin: for_selection=False, in pool)
  b4 = sum of single-process seconds * rows, on ONE process (no division by workers).
Usage: python -I -B summarize_r5.py <out_r5_dir>
"""
from __future__ import annotations

import json
import os
import statistics as st
import sys

OUT = sys.argv[1]
SEL_ROWS, FIN_ROWS, W = 10_000, 29_000, 8
summary: dict = {}
L: list[str] = []


def jl(path):
    with open(path) as fh:
        return [json.loads(x) for x in fh]


def jload(path):
    with open(path) as fh:
        return json.load(fh)


# ---------------------------------------------------------------- item a
b4 = jload(os.path.join(OUT, "timing_b4_r5.json"))
sel = jl(os.path.join(OUT, "timing_current_sel_r5.jsonl"))
fin = jl(os.path.join(OUT, "timing_current_final_r5.jsonl"))
meta = jload(os.path.join(OUT, "timing_meta_r5.json"))
fams = list(dict.fromkeys(r["family"] for r in b4))
bmap = {(r["family"], r["row"]): r for r in b4}
fa: dict = {}
L += ["### a. Per-family timing (v4 contract, fitted shapes, M = 1024)", "",
      "| family | shape (row 0) | b4 s/row single (n) | b4 failures / est > 1e-8 | current sel s/row in pool (n) | "
      "current final s/row in pool (n) | current failures sel/final | max \\|b4 - current\\| sel | current est max sel | speed-up sel (in-pool / b4) |",
      "|---|---|---|---|---|---|---|---|---|---|"]
for f in fams:
    bb = [r for r in b4 if r["family"] == f]
    cs = [r for r in sel if r["family"] == f]
    cf = [r for r in fin if r["family"] == f]
    ok_s = [r for r in cs if "value_s" in r]
    d = {
        "b4_n": len(bb), "b4_s": st.mean(r["seconds"] for r in bb),
        "b4_fail": sum("error" in r for r in bb),
        "b4_est_gt_cap": sum(r.get("error_estimate_s", 0) > 1e-8 for r in bb),
        "cur_sel_n": len(cs), "cur_sel_s": st.mean(r["seconds"] for r in cs),
        "cur_fin_n": len(cf), "cur_fin_s": st.mean(r["seconds"] for r in cf),
        "cur_sel_fail": sum("error" in r for r in cs), "cur_fin_fail": sum("error" in r for r in cf),
        "max_abs_b4_minus_cur_sel": max(abs(bmap[(f, r["row"])]["value_s"] - r["value_s"]) for r in ok_s),
        "cur_sel_err_max": max(r["error_estimate_s"] for r in ok_s),
        "shape": meta["shapes"][f]["parameters_row0_comp0"][1 if meta["shapes"][f]["kind"] == "lognormal" else 0],
    }
    d["speedup_sel_inpool"] = d["cur_sel_s"] / d["b4_s"]
    fa[f] = d
    L.append(f"| {f} | {d['shape']:.4g} | {d['b4_s']:.3f} ({d['b4_n']}) | {d['b4_fail']} / {d['b4_est_gt_cap']} | "
             f"{d['cur_sel_s']:.1f} ({d['cur_sel_n']}) | {d['cur_fin_s']:.1f} ({d['cur_fin_n']}) | "
             f"{d['cur_sel_fail']}/{d['cur_fin_fail']} | {d['max_abs_b4_minus_cur_sel']:.1e} | {d['cur_sel_err_max']:.1e} | "
             f"{d['speedup_sel_inpool']:.0f}x |")
summary["a_per_family"] = fa
summary["a_meta"] = {k: meta[k] for k in ("pool_wall_selection_s", "pool_wall_final_s", "contract", "gamma_tables")}

KERNELS = [f for f in fams if f != "token_linear"]
BASE4 = ["token_linear", "lognormal", "gamma", "weibull"]
sets = {"12 kernel candidates (DR-2 R4.3/R4.4)": KERNELS,
        "12 kernel candidates + token_linear": fams,
        "4 base families (set of the old 91 h figure)": BASE4}
L += ["", "### a(i). Freeze family selection, 10 000 SELECTION rows", "",
      "| candidate set | sum of current s/row in pool | current wall, 8 workers | sum of b4 s/row | b4 wall, 1 process |",
      "|---|---|---|---|---|"]
summary["a_freeze"] = {}
for name, fs in sets.items():
    cs = sum(fa[f]["cur_sel_s"] for f in fs)
    bs = sum(fa[f]["b4_s"] for f in fs)
    cur_h = cs * SEL_ROWS / W / 3600
    b4_h = bs * SEL_ROWS / 3600
    summary["a_freeze"][name] = {"sum_cur_s": cs, "cur_h": cur_h, "sum_b4_s": bs, "b4_h": b4_h}
    L.append(f"| {name} | {cs:.1f} s | {cs:.1f} × 10 000 / 8 / 3600 = **{cur_h:.0f} h** | {bs:.3f} s | "
             f"{bs:.3f} × 10 000 / 3600 = **{b4_h:.2f} h** |")
L += ["", "### a(ii). FINAL scoring, 29 000 rows, winner + B0 (token_linear), for_selection=False", "",
      "| winner | current s/row in pool (W + B0) | current wall, 8 workers | b4 s/row (W + B0) | b4 wall, 1 process |",
      "|---|---|---|---|---|"]
summary["a_final"] = {}
for w in fams:
    pair = [w] if w == "token_linear" else [w, "token_linear"]
    cs = sum(fa[f]["cur_fin_s"] for f in pair)
    bs = sum(fa[f]["b4_s"] for f in pair)
    cur_h = cs * FIN_ROWS / W / 3600
    b4_h = bs * FIN_ROWS / 3600
    summary["a_final"][w] = {"cur_h": cur_h, "b4_h": b4_h}
    L.append(f"| {w} | {cs:.1f} s | {cs:.1f} × 29 000 / 8 / 3600 = **{cur_h:.0f} h** | {bs:.3f} s | "
             f"{bs:.3f} × 29 000 / 3600 = **{b4_h:.2f} h** |")

# ---------------------------------------------------------------- item b
tp = os.path.join(OUT, "tiny_shape_b4_r5.json")
if os.path.exists(tp):
    tb = jload(tp)
    tc = {(r["family"], r["k"], r["row"]): r for r in jl(os.path.join(OUT, "tiny_shape_current_r5.jsonl"))}
    ba = jload(os.path.join(OUT, "tiny_shape_brute_arbiter_r5.json"))
    tbr = {(r["family"], r["k"], r["row"]): r for r in ba["brute"]}
    L += ["", "### b. Tiny shapes (v4 contract, forced shape)", "",
          "| family | k | rows | b4 s/row (mean; max) | b4 raises / refines / est > 1e-8 | max \\|b4-brute\\| | rows \\|b4-brute\\| > b4 est | b4 est max | "
          "current s/row in pool | current raises | max \\|cur-brute\\| | rows \\|cur-brute\\| > cur est | brute res_diff max |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    summary["b"] = {}
    keys = sorted({(r["family"], r["k"]) for r in tb["rows"]})
    for fam, k in keys:
        pr = [r for r in tb["rows"] if r["family"] == fam and r["k"] == k]
        okp = [r for r in pr if "value_s" in r]
        cu = [tc[(fam, k, r["row"])] for r in pr if (fam, k, r["row"]) in tc]
        okc = [c for c in cu if "value_s" in c]
        db = [abs(r["value_s"] - tbr[(fam, k, r["row"])]["value"]) for r in okp]
        dc = [abs(c["value_s"] - tbr[(fam, k, c["row"])]["value"]) for c in okc]
        d = {"rows": len(pr), "b4_s": st.mean(r["seconds"] for r in pr), "b4_s_max": max(r["seconds"] for r in pr),
             "b4_raises": sum("error" in r for r in pr), "b4_refines": sum(r.get("refinements", 0) > 0 for r in okp),
             "b4_est_gt_cap": sum(r["error_estimate_s"] > 1e-8 for r in okp),
             "max_b4_brute": max(db) if db else None,
             "b4_outside_est": sum(x > r["error_estimate_s"] for x, r in zip(db, okp)),
             "b4_est_max": max((r["error_estimate_s"] for r in okp), default=None),
             "cur_n": len(cu), "cur_s": st.mean(c["seconds"] for c in cu) if cu else None,
             "cur_raises": sum("error" in c for c in cu),
             "cur_errors": sorted({c["error"][:90] for c in cu if "error" in c}),
             "max_cur_brute": max(dc) if dc else None,
             "cur_outside_est": sum(x > c["error_estimate_s"] for x, c in zip(dc, okc)),
             "brute_res_max": max(tbr[(fam, k, r["row"])]["res_diff"] for r in pr)}
        summary["b"][f"{fam}:{k}"] = d

        def g(v, fmt=".1e"):
            return "n/a" if v is None else format(v, fmt)
        L.append(f"| {fam} | {k:.4g} | {d['rows']} | {d['b4_s']:.3f}; {d['b4_s_max']:.3f} | {d['b4_raises']} / {d['b4_refines']} / {d['b4_est_gt_cap']} | "
                 f"{g(d['max_b4_brute'])} | {d['b4_outside_est']} | {g(d['b4_est_max'])} | {g(d['cur_s'], '.1f')} | "
                 f"{d['cur_raises']} | {g(d['max_cur_brute'])} | {d['cur_outside_est']} | {d['brute_res_max']:.0e} |")
    summary["b_tables"] = tb["gamma_tables"]
    summary["b_arbiter"] = ba["arbiter"]
    summary["b_pool_wall_current_s"] = ba["pool_wall_current_s"]
    L += ["", "Closed-form arbiter (two identical components):", "",
          "| family | k | max \\|current - closed\\| | current est there | current raises | max \\|b4 - closed\\| | b4 est max | b4 raises |",
          "|---|---|---|---|---|---|---|---|"]
    for fam, k in keys:
        aa = [a for a in ba["arbiter"] if a["family"] == fam and a["k"] == k]
        cc = [a for a in aa if "current_minus_closed" in a]
        bb = [a for a in aa if "b4_minus_closed" in a]
        worst = max(cc, key=lambda a: abs(a["current_minus_closed"])) if cc else None
        L.append(f"| {fam} | {k:.4g} | {abs(worst['current_minus_closed']):.1e} | {worst['current_err']:.1e} | "
                 f"{sum('current_error' in a for a in aa)} | "
                 f"{max(abs(a['b4_minus_closed']) for a in bb):.1e} | {max(a['b4_err'] for a in bb):.1e} | "
                 f"{sum('b4_error' in a for a in aa)} |" if cc and bb else f"| {fam} | {k:.4g} | see json | | | | | |")

# ---------------------------------------------------------------- item d
fb_path = os.path.join(OUT, "fallback_r5.json")
if os.path.exists(fb_path):
    fb = jload(fb_path)
    summary["d"] = fb
    L += ["", "### d. Fallback counts (b4_r5; rule: b4 if covered and estimate <= 1e-8, else current)", "",
          "| run | family | rows | not covered / raises | estimate > 1e-8 | fall back |", "|---|---|---|---|---|---|"]
    for run, per in fb.items():
        if run.endswith("bitwise_equal_to_r4"):
            L.append(f"| {run} | values bitwise equal to the r4 run: {per['equal']} of {per['of']} | | | | |")
            continue
        for fam, d in per.items():
            L.append(f"| {run} | {fam} | {d['rows']} | {d['raises']} | {d['est_gt_cap']} | **{d['fallback']}** |")

with open(os.path.join(OUT, "summary_r5.json"), "w") as fh:
    json.dump(summary, fh, indent=1)
print("\n".join(L))
