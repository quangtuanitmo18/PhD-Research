"""Round 38 item 2(a)-(c): aggregate the W1 signed-design runs (w1-signed-<s>.json, numbers only).

Usage: python3 aggregate.py <out_dir> <dest_dir>  -> <dest_dir>/summary.json, per-run-cells.csv, mu-hat.csv, tables.md
Pre-set rule (round 38 item 2(c)): STOP if L1 p99 at 0.92 is FAIL in >= 2/10 runs, or L1 mean at any load <= 0.75 is
FAIL in >= 2/10 runs. INCONCLUSIVE is counted separately, never as FAIL.
"""
import csv
import json
import math
import sys
from collections import Counter
from pathlib import Path

src, dest = Path(sys.argv[1]), Path(sys.argv[2])
dest.mkdir(parents=True, exist_ok=True)
runs = sorted((json.loads(p.read_text()) for p in src.glob("w1-signed-*.json")), key=lambda r: r["world_seed"])
LOADS = ("0.20", "0.40", "0.60", "0.75", "0.85", "0.92")
CL = (1, 2, 4, 8, 12, 16)


def pearson(x, y):
    n = len(x)
    if n < 3:
        return None
    mx, my = sum(x) / n, sum(y) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    return sxy / math.sqrt(sxx * syy) if sxx > 0 and syy > 0 else None


def count(key):
    c = Counter((r.get("cells") or {}).get(key, {}).get("verdict", "MISSING") for r in runs)
    return {v: c.get(v, 0) for v in ("PASS", "INCONCLUSIVE", "FAIL", "MISSING")}


ok = [r for r in runs if r["status"] == "OK"]
summary = {"n_runs": len(runs), "n_ok": len(ok), "seeds": [r["world_seed"] for r in runs],
           "status_by_seed": {r["world_seed"]: r["status"] for r in runs},
           "wall_s_by_seed": {r["world_seed"]: r["wall_s"] for r in runs}}
summary["H1_key_cell_L1_p99_0.92"] = count("L1|0.92|p99")
summary["L1_mean_by_load"] = {ld: count(f"L1|{ld}|mean") for ld in LOADS}
summary["L1-const_mean_by_load"] = {ld: count(f"L1-const|{ld}|mean") for ld in LOADS}
summary["H1_status"] = dict(Counter((r.get("H1") or {}).get("status") for r in runs))
fail_p99 = summary["H1_key_cell_L1_p99_0.92"]["FAIL"]
fail_mean = {ld: summary["L1_mean_by_load"][ld]["FAIL"] for ld in LOADS[:4]}
stop = fail_p99 >= 2 or any(v >= 2 for v in fail_mean.values())
summary["rule_2c"] = {"L1_p99_0.92_FAIL": fail_p99, "L1_mean_FAIL_by_load_le_0.75": fail_mean,
                      "status": "STOP" if stop else "CONTINUE"}
x, ym, yp = [], [], []
for r in ok:
    m16 = [m for m in r.get("mu_hat", []) if m["c"] == 16]
    cm, cp = r["cells"].get("L1|0.92|mean"), r["cells"].get("L1|0.92|p99")
    if m16 and cm and cp:
        x.append((m16[0]["used"] - m16[0]["true"]) / m16[0]["true"])
        ym.append(cm["e_bar"])
        yp.append(cp["e_bar"])
summary["correlation"] = {"n": len(x), "x": "(mu_hat(16) - mu(16)) / mu(16)",
                          "r_with_L1_mean_ebar_0.92": pearson(x, ym), "r_with_L1_p99_ebar_0.92": pearson(x, yp),
                          "points": [{"rel_err_mu16": a, "L1_mean_0.92": b, "L1_p99_0.92": c}
                                     for a, b, c in zip(x, ym, yp)]}
(dest / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True))

with (dest / "per-run-cells.csv").open("w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["world_seed", "model", "load", "metric", "e_bar", "ci_lo", "ci_hi", "verdict", "n_runs", "flags"])
    for r in ok:
        for key, c in sorted(r["cells"].items()):
            model, load, met = key.split("|")
            lo, hi = (c.get("ci95") or [None, None])
            w.writerow([r["world_seed"], model, load, "P_d0" if met == "deadline" else met, c["e_bar"], lo, hi,
                        c["verdict"], c["n_runs"], ";".join(c.get("flags") or [])])
with (dest / "mu-hat.csv").open("w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["world_seed", "c", "used", "true", "rel_err", "rel_se", "completions", "cl_level"])
    for r in ok:
        for m in r.get("mu_hat", []):
            w.writerow([r["world_seed"], m["c"], m["used"], m["true"], (m["used"] - m["true"]) / m["true"],
                        m["rel_se"], m["completions"], m["c"] in CL])

lines = ["| Cell | PASS | INCONCLUSIVE | FAIL |", "|---|---|---|---|"]
h = summary["H1_key_cell_L1_p99_0.92"]
lines.append(f"| H1 key cell L1 p99 0.92 | {h['PASS']} | {h['INCONCLUSIVE']} | {h['FAIL']} |")
for ld in LOADS:
    v = summary["L1_mean_by_load"][ld]
    lines.append(f"| L1 mean {ld} | {v['PASS']} | {v['INCONCLUSIVE']} | {v['FAIL']} |")
for ld in LOADS:
    v = summary["L1-const_mean_by_load"][ld]
    lines.append(f"| L1-const mean {ld} | {v['PASS']} | {v['INCONCLUSIVE']} | {v['FAIL']} |")
lines += ["", "| seed | mu16 rel err % | L1 mean 0.92 e_bar [CI] verdict | L1 p99 0.92 e_bar [CI] verdict |",
          "|---|---|---|---|"]
for r in ok:
    m16 = [m for m in r["mu_hat"] if m["c"] == 16][0]
    cm, cp = r["cells"]["L1|0.92|mean"], r["cells"]["L1|0.92|p99"]
    lines.append(f"| {r['world_seed']} | {100 * (m16['used'] - m16['true']) / m16['true']:+.2f} | "
                 f"{cm['e_bar']:+.3f} [{cm['ci95'][0]:+.3f}, {cm['ci95'][1]:+.3f}] {cm['verdict']} | "
                 f"{cp['e_bar']:+.3f} [{cp['ci95'][0]:+.3f}, {cp['ci95'][1]:+.3f}] {cp['verdict']} |")
(dest / "tables.md").write_text("\n".join(lines) + "\n")
print(json.dumps({k: summary[k] for k in ("n_runs", "n_ok", "H1_key_cell_L1_p99_0.92", "rule_2c", "correlation")
                  if k != "correlation"} | {"r": [summary["correlation"]["r_with_L1_mean_ebar_0.92"],
                                                  summary["correlation"]["r_with_L1_p99_ebar_0.92"]]}, indent=1))
