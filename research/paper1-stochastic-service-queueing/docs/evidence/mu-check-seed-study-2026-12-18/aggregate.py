"""Aggregate mu_seed_run.py outputs into per-seed CSV + summary JSON (stdlib only, numbers only).

Usage: python3 aggregate.py <out_dir> <evidence_dir>
Per (world, c): mean and SD over study seeds 1..n of e = (used - true) / true; mean SE = SD / sqrt(n);
|mean| / mean-SE (the 2-SE stop rule of reviewer round 37 item 2(b)); the same for the raw D_c / tau_c (diagnostic); mean of the recorded rel_se
(mu_hat.estimate.levels[c].rel_se = 1/sqrt(D_c)); share of seeds with |used - true| > 3 * used * rel_se
(s11_v4.mu_check's 3-SE test with SE = used * rel_se, as Task 16's compare.py); share with |e| >= 3 %;
share failing s11_v4.mu_check as a whole. The 'config' runs (no seed override) are listed, not pooled.
"""
import csv
import json
import math
import sys
from pathlib import Path

CL = (1, 2, 4, 8, 12, 16)
out_dir, ev = Path(sys.argv[1]), Path(sys.argv[2])
runs = [json.loads(p.read_text()) for p in sorted(out_dir.glob("*.json"))]
rows = []
for r in runs:
    for lv in r.get("levels") or []:
        e = (lv["used"] - lv["true"]) / lv["true"]
        se = lv["used"] * lv["rel_se"]
        rows.append({"world": r["world"], "design": r["design"], "study_seed": r["study_seed"], "c": lv["c"],
                     "used": lv["used"], "raw": lv["raw"], "true": lv["true"], "rel_err": e,
                     "rel_err_raw": (lv["raw"] - lv["true"]) / lv["true"], "rel_se": lv["rel_se"],
                     "completions": lv["completions"], "interpolated": lv["interpolated"],
                     "over_3se": abs(lv["used"] - lv["true"]) > 3 * se, "over_3pct": abs(e) >= 0.03,
                     "seconds_fit": r["seconds_fit"]})
with (ev / "per_seed.csv").open("w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader()
    for row in rows:
        w.writerow({k: (f"{v:.6g}" if isinstance(v, float) else v) for k, v in row.items()})

summary = {"failed_runs": [(r["world"], r["design"], r["study_seed"]) for r in runs if r.get("fit_exit_code") != 0]}
for world in ("W1", "W3"):
    sel = [x for x in rows if x["world"] == world and x["design"] == "reference" and x["study_seed"] != "config"]
    seeds = sorted({x["study_seed"] for x in sel}, key=int)
    n = len(seeds)
    by_c = {}
    if n < 2:
        summary[world] = {"seeds": seeds, "n": n}
        continue
    for c in range(1, 17):
        xs = [x for x in sel if x["c"] == c]
        es = [x["rel_err"] for x in xs]
        m = sum(es) / len(es)
        sd = math.sqrt(sum((e - m) ** 2 for e in es) / (len(es) - 1))
        sem = sd / math.sqrt(len(es))
        er = [x["rel_err_raw"] for x in xs]
        mr = sum(er) / len(er)
        sdr = math.sqrt(sum((e - mr) ** 2 for e in er) / (len(er) - 1))
        by_c[c] = {"n": len(es), "raw_mean_rel_err": mr, "raw_sd_rel_err": sdr,
                   "raw_mean_over_se_of_mean": mr / (sdr / math.sqrt(len(er))), "mean_rel_err": m, "sd_rel_err": sd, "se_of_mean": sem,
                   "mean_over_se_of_mean": m / sem, "stop_2se": abs(m) > 2 * sem,
                   "mean_rel_se_recorded": sum(x["rel_se"] for x in xs) / len(xs),
                   "share_over_3se": sum(x["over_3se"] for x in xs) / len(xs),
                   "share_over_3pct": sum(x["over_3pct"] for x in xs) / len(xs), "cl_level": c in CL,
                   "share_interpolated": sum(bool(x["interpolated"]) for x in xs) / len(xs)}
    fails = 0
    for s in seeds:
        xs = {x["c"]: x for x in sel if x["study_seed"] == s}
        fails += any(xs[c]["over_3se"] or (c in CL and xs[c]["over_3pct"]) for c in xs)
    summary[world] = {"seeds": seeds, "n": n, "share_mu_check_fail": fails / n if n else None, "by_c": by_c,
                      "stop_levels": [c for c, v in by_c.items() if v["stop_2se"]],
                      "mean_fit_seconds": sum(x["seconds_fit"] for x in sel if x["c"] == 16) / max(n, 1)}
summary["config_runs"] = {f'{r["world"]}-{r["design"]}': {
    "c16_used": next(lv["used"] for lv in r["levels"] if lv["c"] == 16),
    "c16_rel_se": next(lv["rel_se"] for lv in r["levels"] if lv["c"] == 16),
    "c16_completions": next(lv["completions"] for lv in r["levels"] if lv["c"] == 16),
    "rel_err_cl": {lv["c"]: (lv["used"] - lv["true"]) / lv["true"] for lv in r["levels"] if lv["c"] in CL},
    "seconds_fit": r["seconds_fit"]} for r in runs if r["study_seed"] == "config" and r.get("levels")}
(ev / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True))
for world in ("W1", "W3"):
    s = summary[world]
    if "by_c" not in s:
        continue
    print(world, "n", s["n"], "mu_check FAIL share", s["share_mu_check_fail"], "stop levels", s["stop_levels"])
    print(" c  mean%   sd%   sem%  mean/sem  relse%  >3SE  >=3%  | raw mean% raw/sem")
    for c, v in s["by_c"].items():
        print(f"{c:2d} {100*v['mean_rel_err']:6.2f} {100*v['sd_rel_err']:5.2f} {100*v['se_of_mean']:5.2f} "
              f"{v['mean_over_se_of_mean']:7.2f} {100*v['mean_rel_se_recorded']:6.2f} {v['share_over_3se']:.2f} "
              f"{v['share_over_3pct']:.2f}  | {100*v['raw_mean_rel_err']:6.2f} {v['raw_mean_over_se_of_mean']:6.2f}"
              f"{' CL' if v['cl_level'] else ''}")
print(json.dumps(summary["config_runs"], indent=1))
