"""C5 part 3/4: prompt overlap and cluster bootstrap for SCV1 (PILOT_ONLY), plus a stub replay of the
real _select_mix_label_free for the main-campaign K01 seeds 11/29 and the E3 FINAL 4096 mark.

Reads only prompt_id / l_bin / split / S_ms / status fields. Never reads prompt text, never reads
release-assets-v2 *.jsonl. Cell sizes for the replay come from slice/coverage-report.json counts
(metadata) and are passed as integers; the replay uses fake ids 0..n-1.
Usage: python -B c5_overlap_boot.py <extract_dir> <out_json>
"""
from __future__ import annotations

import json
import os
import random
import sys
from collections import Counter, defaultdict
from types import SimpleNamespace

from analysis.main.uncertainty import hyndman_fan_type7_quantile
from analysis.preregistered.h1b_scv1 import REPETITIONS, SEED_LABEL, scv, scv1_interval
from paper1 import nvidia_workload as nw

EXTRACT, OUT = sys.argv[1], sys.argv[2]
RAW = os.path.join(EXTRACT, "raw")
PFX = "nvidia-campaign-v4-pilot-main7b-"

inv = {}
for f in ("measurement-closed-inventory.jsonl", "measurement-open-skeleton.jsonl"):
    with open(os.path.join(EXTRACT, "workload", "workloads", f)) as fh:
        for line in fh:
            r = json.loads(line)
            inv[r["request_id"]] = (r["prompt_id"], int(r["l_bin"]), r["split"], r["run_id"])

by_run = defaultdict(list)
for rid, (pid, lb, sp, run) in inv.items():
    by_run[run].append((rid, pid, lb, sp))
for v in by_run.values():
    v.sort()

out: dict = {"pilot_overlap": {}, "pilot_bootstrap": {}, "replay": {}}

# ---- pilot overlap: prompt_id sets per bin between main7b CL-MIX1 runs (and OPEN-DEV TRAIN)
runs = sorted(r for r in by_run if r.startswith(PFX) and ("CL-MIX1" in r or "OPEN-DEV-RHO" in r))
sets = {r: {b: [p for _, p, lb, _ in by_run[r] if lb == b] for b in (64, 256, 1024, 4096)} for r in runs}
pairs = [("CL-MIX1-K01-NATURAL_EOS-seed11", "CL-MIX1-K01-NATURAL_EOS-seed47"),
         ("CL-MIX1-K01-NATURAL_EOS-seed11", "CL-MIX1-K04-NATURAL_EOS-seed11"),
         ("CL-MIX1-K01-NATURAL_EOS-seed11", "CL-MIX1-K16-NATURAL_EOS-seed11"),
         ("CL-MIX1-K01-NATURAL_EOS-seed47", "CL-MIX1-K04-NATURAL_EOS-seed47"),
         ("CL-MIX1-K01-NATURAL_EOS-seed11", "OPEN-DEV-RHO040-NATURAL_EOS-seed11")]
for a, b in pairs:
    ra, rb = PFX + a, PFX + b
    ent = {"split_a": by_run[ra][0][3], "split_b": by_run[rb][0][3]}
    for lb in (64, 256, 1024, 4096):
        la, lbb = sets[ra][lb], sets[rb][lb]
        sa, sb = set(la), set(lbb)
        k = min(len(la), len(lbb))
        ent[str(lb)] = {"n_a": len(la), "n_b": len(lbb), "distinct_a": len(sa), "distinct_b": len(sb),
                        "shared_distinct": len(sa & sb),
                        "same_order_prefix": sum(1 for i in range(k) if la[i] == lbb[i]), "prefix_len": k}
    out["pilot_overlap"][f"{a} vs {b}"] = ent

# ---- pilot SCV1 bootstrap: iid request vs prompt_id cluster, on K01
def k01_rows(seed):
    name = PFX + f"CL-MIX1-K01-NATURAL_EOS-seed{seed}"
    obs = json.load(open(os.path.join(RAW, name, "observations.json")))
    rows = []
    for r in obs["request_rows"]:
        if r["request_status"] == "COMPLETED" and r.get("S_ms") is not None:
            rows.append((inv[r["request_id"]][0], float(r["S_ms"]) / 1e3, inv[r["request_id"]][2]))
    return rows


def cluster_ci(rows, reps=REPETITIONS, label=SEED_LABEL + "|cluster"):
    groups = defaultdict(list)
    for pid, s, _ in rows:
        groups[pid].append(s)
    keys = sorted(groups)
    rng = random.Random(label)
    draws = []
    for _ in range(reps):
        vals = []
        for k in rng.choices(keys, k=len(keys)):
            vals.extend(groups[k])
        draws.append(scv(vals))
    return {"n_clusters": len(keys), "cluster_size_max": max(len(v) for v in groups.values()),
            "ci95": [hyndman_fan_type7_quantile(draws, 0.025), hyndman_fan_type7_quantile(draws, 0.975)]}


def stratified_cluster_ci(rows, reps=REPETITIONS):
    """Cluster bootstrap within L_bin strata (keeps the mark mix fixed)."""
    byb = defaultdict(lambda: defaultdict(list))
    for pid, s, _ in rows:
        byb[inv_bin[pid]][pid].append(s)
    rng = random.Random(SEED_LABEL + "|strat-cluster")
    draws = []
    for _ in range(reps):
        vals = []
        for b in sorted(byb):
            keys = sorted(byb[b])
            for k in rng.choices(keys, k=len(keys)):
                vals.extend(byb[b][k])
        draws.append(scv(vals))
    return [hyndman_fan_type7_quantile(draws, 0.025), hyndman_fan_type7_quantile(draws, 0.975)]


inv_bin = {pid: lb for pid, lb, _, _ in inv.values()}
for label, seeds in (("K01 seed11 (TRAIN)", (11,)), ("K01 seed47 (SELECTION)", (47,)),
                     ("K01 seeds 11+47 pooled (TRAIN+SELECTION, PILOT_ONLY descriptive)", (11, 47))):
    rows = [x for s in seeds for x in k01_rows(s)]
    iid = scv1_interval([s for _, s, _ in rows])
    cl = cluster_ci(rows)
    out["pilot_bootstrap"][label] = {"n": iid["n"], "scv1": iid["scv1"], "iid_ci95": iid["ci95"],
                                     "cluster_ci95": cl["ci95"], "n_clusters": cl["n_clusters"],
                                     "cluster_size_max": cl["cluster_size_max"],
                                     "strat_cluster_ci95": stratified_cluster_ci(rows),
                                     "rows_per_bin": dict(Counter(inv_bin[p] for p, _, _ in rows))}

# ---- replay of the real selector with stub run/ctx (fake integer ids), main campaign run ids
TRAIN = {64: 7309, 256: 2158, 1024: 1086, 4096: 258}
FINAL = {64: 6915, 256: 2233, 1024: 1179, 4096: 292}


def replay(run_id, sizes, split, attempts):
    run = SimpleNamespace(run_id=run_id, input_tokens=None, output_max_tokens=None)
    cells = {(nw._LABEL_FREE_KEY, b, split): tuple(f"{b}-{i}" for i in range(n)) for b, n in sizes.items()}
    ctx = SimpleNamespace(cells=cells)
    it = nw._select_mix_label_free(run, ctx, phase="MEASUREMENT", split=split)
    return [next(it)[0] for _ in range(attempts)]


main = "nvidia-campaign-v4-main-main7b-"
a = replay(main + "CL-MIX1-K01-NATURAL_EOS-seed11", TRAIN, "TRAIN", 1100)
b = replay(main + "CL-MIX1-K01-NATURAL_EOS-seed29", TRAIN, "TRAIN", 1100)
rep = {}
for lb in TRAIN:
    pa = [x for x in a if x.startswith(f"{lb}-")]
    pb = [x for x in b if x.startswith(f"{lb}-")]
    rep[str(lb)] = {"n_seed11": len(pa), "n_seed29": len(pb), "distinct_11": len(set(pa)), "distinct_29": len(set(pb)),
                    "shared_distinct": len(set(pa) & set(pb)),
                    "share_of_seed29_requests_whose_prompt_seed11_also_served": sum(x in set(pa) for x in pb) / len(pb)}
out["replay"]["K01 seed11 vs seed29 (TRAIN, 1100 attempts each = attempt_budget)"] = rep
allp = set(a) | set(b)
out["replay"]["K01 union distinct prompts / requests"] = [len(allp), len(a) + len(b)]
fin = {}
for cell, att, seeds in (("RHO092", 11366, (11, 29, 47, 83, 89, 97, 103, 107)), ("RHO020", 1100, (11, 29, 47, 83, 89, 97))):
    seqs = [replay(main + f"E3-{cell}-NATURAL_EOS-seed{s}", FINAL, "FINAL", att) for s in seeds]
    s4 = [[x for x in q if x.startswith("4096-")] for q in seqs]
    pos_same = sum(1 for q in s4 if q[: len(s4[0])] == s4[0][: len(q)] or True)
    fin[cell] = {"attempts_per_run": att, "n_4096_per_run": [len(q) for q in s4],
                 "cycles_per_run": [round(len(q) / FINAL[4096], 2) for q in s4],
                 "distinct_4096_all_runs": len(set().union(*map(set, s4))),
                 "runs_whose_4096_sequence_is_prefix_of_longest": sum(
                     1 for q in s4 if q == max(s4, key=len)[: len(q)]),
                 "n_runs": len(s4)}
out["replay"]["E3 FINAL 4096 mark (stub replay, fake ids)"] = fin
json.dump(out, open(OUT, "w"), indent=1)
print(json.dumps(out, indent=1))
