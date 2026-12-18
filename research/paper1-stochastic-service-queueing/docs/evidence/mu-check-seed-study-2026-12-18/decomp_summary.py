"""Round 38 item 3(a): summarise mu_decompose.py outputs (stdlib only). Usage: python3 decomp_summary.py <out_dir> <evidence_dir>

Writes decomp_per_seed.csv (one row per study seed: pooled / CL-MIX1-only / OPEN-DEV-only D_16 and relative error of
D_16 / tau_16, and the same at c = 4) and decomp_summary.json (config vs the study-seed distribution: mean, SD, z,
empirical rank). Relative error is of the raw pooled D_c / tau_c (= mu_hat 'used' at c = 4 and 16 in every fitted run).
"""
import csv
import json
import statistics as st
import sys
from pathlib import Path

out_dir, ev = Path(sys.argv[1]), Path(sys.argv[2])
runs = {}
for p in out_dir.glob("decomp-W1-*.json"):
    d = json.loads(p.read_text())
    runs[d["study_seed"]] = d


def part(d, c, stage=None):
    rs = [r for r in d["runs"] if stage is None or r["stage"] == stage]
    dd = sum(r["D"][c] for r in rs)
    tau = sum(r["tau"][c] for r in rs)
    true = d["true"][c]
    return dd, (dd / tau - true) / true


rows = []
for s, d in runs.items():
    row = {"study_seed": s}
    for c in ("4", "16"):
        for name, stage in (("pooled", None), ("cl", "CL-MIX1"), ("open", "OPEN-DEV")):
            dd, e = part(d, c, stage)
            row[f"D{c}_{name}"], row[f"e{c}_{name}"] = dd, e
    rows.append(row)
rows.sort(key=lambda r: (r["study_seed"] != "config", int(r["study_seed"]) if r["study_seed"] != "config" else 0))
with (ev / "decomp_per_seed.csv").open("w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader()
    for r in rows:
        w.writerow({k: (f"{v:.6g}" if isinstance(v, float) else v) for k, v in r.items()})
cfg = rows[0]
seeds = [r for r in rows if r["study_seed"] != "config"]
summary = {"n_study_seeds": len(seeds), "study_seeds": f"{seeds[0]['study_seed']}..{seeds[-1]['study_seed']}"}
for key in [k for k in cfg if k != "study_seed"]:
    xs = [r[key] for r in seeds]
    m, sd = st.mean(xs), st.stdev(xs)
    summary[key] = {"config": cfg[key], "mean": m, "sd": sd, "z_config": (cfg[key] - m) / sd if sd else None,
                    "n_seeds_at_or_beyond_config": sum(x >= cfg[key] for x in xs) if cfg[key] >= m
                    else sum(x <= cfg[key] for x in xs), "min": min(xs), "max": max(xs)}
(ev / "decomp_summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True))
for k, v in summary.items():
    if isinstance(v, dict):
        fmt = "{:+.2%}" if k.startswith("e") else "{:.0f}"
        print(f"{k:12s} config {fmt.format(v['config']):>8s}  seeds mean {fmt.format(v['mean']):>8s} sd "
              f"{fmt.format(v['sd']).lstrip('+'):>7s}  z {v['z_config']:+.2f}  seeds as extreme {v['n_seeds_at_or_beyond_config']}"
              f"  range [{fmt.format(v['min'])}, {fmt.format(v['max'])}]")
    else:
        print(k, v)
