"""Reviewer round 40 A.4 (a): largest expected warm-up of a FINAL cell (pilot-2 timing prior) vs the nominal
warm-up timeout. Read-only use of production code (no change): nvidia_feasibility.compute_warmup_timeouts, the
same call that freeze makes with --timing-prior (nvidia_commands.py:8574-8579). Replacement and top-up are printed
too (same question for the three campaigns that run without the prior).

Usage (cwd = research/paper1-stochastic-service-queueing, PYTHONPATH=src):
  python final_warmup_vs_timeout.py <pilot2 estimate.json> <prior.json> <out.json> <config.toml> ...
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_feasibility import compute_warmup_timeouts, load_timing_prior_file

est_path, prior_path, out_path, *configs = sys.argv[1:]
est = json.loads(Path(est_path).read_text(encoding="utf-8"))
caps = {m: float(c["lambda_cap_hat_rps"]) for m, c in est["capacities"].items()}
prior, prior_sha = load_timing_prior_file(Path(prior_path))
out = {"prior_sha256": prior_sha, "lambda_cap_hat_rps": caps, "gpu_name": prior["gpu_name"], "campaigns": {}}
for cfg in configs:
    runs = list(expand_runs(load_campaign(Path(cfg))))
    t = compute_warmup_timeouts(runs, timing_prior=prior, lambda_cap_by_model=caps, gpu_name=prior["gpu_name"])
    cells = defaultdict(lambda: {"n_runs": 0, "max_expected_warmup_s": 0.0})
    for r in runs:
        e = t[r.run_id]
        key = f"{r.model_id}/{r.stage}/{r.cell_id}"
        c = cells[key]
        c["n_runs"] += 1
        c["arrival_mode"] = r.arrival_mode.value
        c["warmup_min"] = int(r.warmup_min)
        c["source"] = e["source"]
        c["nominal_timeout_s"] = int(r.warmup_timeout_s)
        c["timeout_with_prior_s"] = max(c.get("timeout_with_prior_s", 0), int(e["timeout_s"]))
        c["max_expected_warmup_s"] = max(c["max_expected_warmup_s"], float(e["expected_warmup_s"]))
    for c in cells.values():
        c["ratio_nominal_over_expected"] = c["nominal_timeout_s"] / c["max_expected_warmup_s"]
    worst = min(cells.items(), key=lambda kv: kv[1]["ratio_nominal_over_expected"])
    out["campaigns"][cfg] = {"cells": dict(sorted(cells.items())), "worst_cell": worst[0],
                             "min_ratio": worst[1]["ratio_nominal_over_expected"],
                             "any_ratio_below_1_5": any(c["ratio_nominal_over_expected"] < 1.5 for c in cells.values())}
    print(f"== {cfg}")
    for k, c in sorted(cells.items()):
        print(f"  {k:45s} {c['arrival_mode']:14s} runs={c['n_runs']:3d} src={c['source']:18s} "
              f"exp_max={c['max_expected_warmup_s']:9.1f} s nominal={c['nominal_timeout_s']} "
              f"ratio={c['ratio_nominal_over_expected']:7.2f}")
    print(f"  worst: {worst[0]} ratio {worst[1]['ratio_nominal_over_expected']:.2f}")
Path(out_path).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n", encoding="utf-8")
