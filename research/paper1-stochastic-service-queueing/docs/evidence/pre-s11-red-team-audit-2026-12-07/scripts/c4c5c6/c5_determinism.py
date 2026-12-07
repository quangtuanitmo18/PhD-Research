"""C5 part 3 add-on (PILOT_ONLY): is N (and S at k=1) reproducible for the same prompt_id at temperature 0?
Compares output_tokens_actual for prompt_ids served in two TRAIN runs (K01 s11 vs K04/K16/OPEN-DEV s11) and
two SELECTION runs. Then a what-if: K01 s11 rows each duplicated (perfect-duplicate upper bound for the
seeds-11+29 design) -> iid vs prompt-cluster SCV1 interval. No prompt text read.
"""
import json
import os
import random
import sys
from collections import defaultdict

from analysis.main.uncertainty import hyndman_fan_type7_quantile
from analysis.preregistered.h1b_scv1 import SEED_LABEL, scv, scv1_interval

EXTRACT = sys.argv[1]
RAW = os.path.join(EXTRACT, "raw")
PFX = "nvidia-campaign-v4-pilot-main7b-"
inv = {}
for f in ("measurement-closed-inventory.jsonl", "measurement-open-skeleton.jsonl"):
    for line in open(os.path.join(EXTRACT, "workload", "workloads", f)):
        r = json.loads(line)
        inv[r["request_id"]] = (r["prompt_id"], int(r["l_bin"]))


def run_rows(tag):
    obs = json.load(open(os.path.join(RAW, PFX + tag, "observations.json")))
    out = {}
    for r in obs["request_rows"]:
        if r["request_status"] == "COMPLETED":
            pid, lb = inv[r["request_id"]]
            out.setdefault(pid, []).append((int(r["output_tokens_actual"]), float(r["S_ms"]) / 1e3, lb))
    return out


res = {}
for a, b in (("CL-MIX1-K01-NATURAL_EOS-seed11", "CL-MIX1-K04-NATURAL_EOS-seed11"),
             ("CL-MIX1-K01-NATURAL_EOS-seed11", "CL-MIX1-K16-NATURAL_EOS-seed11"),
             ("CL-MIX1-K01-NATURAL_EOS-seed11", "OPEN-DEV-RHO040-NATURAL_EOS-seed11"),
             ("CL-MIX1-K01-NATURAL_EOS-seed47", "CL-MIX1-K04-NATURAL_EOS-seed47")):
    ra, rb = run_rows(a), run_rows(b)
    shared = sorted(set(ra) & set(rb))
    same = sum(ra[p][0][0] == rb[p][0][0] for p in shared)
    byb = defaultdict(lambda: [0, 0])
    for p in shared:
        byb[ra[p][0][2]][0] += 1
        byb[ra[p][0][2]][1] += ra[p][0][0] == rb[p][0][0]
    res[f"{a} vs {b}"] = {"shared": len(shared), "N_identical": same, "rate": same / len(shared),
                          "by_bin": {k: v for k, v in sorted(byb.items())}}
print(json.dumps(res, indent=1))

k01 = run_rows("CL-MIX1-K01-NATURAL_EOS-seed11")
rows = [(p, s) for p, v in k01.items() for (_, s, _) in v]
dup = rows + rows
iid = scv1_interval([s for _, s in dup])
groups = defaultdict(list)
for p, s in dup:
    groups[p].append(s)
keys = sorted(groups)
rng = random.Random(SEED_LABEL + "|cluster")
draws = []
for _ in range(2000):
    vals = []
    for k in rng.choices(keys, k=len(keys)):
        vals.extend(groups[k])
    draws.append(scv(vals))
cl = [hyndman_fan_type7_quantile(draws, 0.025), hyndman_fan_type7_quantile(draws, 0.975)]
print(json.dumps({"what_if_perfect_duplicate_K01_s11": {"n": iid["n"], "scv1": iid["scv1"], "iid_ci95": iid["ci95"],
                  "cluster_ci95": cl, "width_ratio_cluster_over_iid": (cl[1] - cl[0]) / (iid["ci95"][1] - iid["ci95"][0])}},
                 indent=1))
