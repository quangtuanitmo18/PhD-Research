# Per-L-bin feasibility dry run for options B1 / B2 (decision record §5a). Counts only; writes no manifests.
import hashlib, json, sys
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

ROOT = Path("/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing")
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from analysis.workload.provenance import require_pinned_pyarrow, sha256_file

require_pinned_pyarrow()
import pyarrow.parquet as pq

PARTS = (("P1A", 0.40), ("VAULT-B", 0.15), ("VAULT-P2", 0.15), ("VAULT-P3", 0.15), ("OPEN", 0.15))
SPLITS = (("TRAIN", 0.30), ("SELECTION", 0.30), ("FINAL", 0.30), ("WARMUP", 0.10))
L_BINS = {32: (24, 42), 64: (48, 85), 128: (96, 170), 256: (192, 341), 1024: (768, 1365), 2048: (1536, 2730), 4096: (3072, 5461)}
MIN_PROMPTS, SMALL_MAX = 64, 100


def h(seed, uid):
    return hashlib.sha256(f"{seed}\x00{uid}".encode()).hexdigest()


def hash_assign(uid, seed, shares):
    u = int(h(seed, uid)[:16], 16) / 2**64
    c = 0.0
    for n, s in shares:
        c += s
        if c > u:
            return n
    return shares[-1][0]


def balanced(sizes, shares, seed, ineligible=frozenset()):
    total = sum(sizes.values())
    cur = dict.fromkeys((n for n, _ in shares), 0)
    out = {}
    for uid, s in sizes.items():
        if s <= SMALL_MAX:
            out[uid] = p = hash_assign(uid, seed, shares)
            cur[p] += s
    large = sorted(((s, uid) for uid, s in sizes.items() if s > SMALL_MAX), key=lambda x: (-x[0], h(seed, x[1])))
    for s, uid in large:
        best = None
        for n, t in shares:
            if n in ineligible and uid in ineligible[n]:
                continue
            d = (t * total - cur[n]) / t
            if best is None or d > best[0]:
                best = (d, n)
        out[uid] = best[1]
        cur[best[1]] += s
    return out


def lbin(l):
    for k, (a, b) in L_BINS.items():
        if a <= l <= b:
            return k
    return None


pool_path = ROOT / "data/interim/pool-v1/pool.parquet"
cl_path = ROOT / "data/interim/pool-v1/clusters.parquet"
pool = pq.read_table(pool_path, columns=["unit_id", "l_tokens"]).to_pydict()
cl = pq.read_table(cl_path, columns=["unit_id", "partition_unit_id"]).to_pydict()
pu_of = dict(zip(cl["unit_id"], cl["partition_unit_id"]))
lt = dict(zip(pool["unit_id"], pool["l_tokens"]))
sizes = Counter(pu_of.values())
N = len(pu_of)

# c* (exact)
fac = Fraction("0.01") * Fraction("0.40")
srt = sorted(sizes.values())
cstar, kept_c = 0, 0
best = 0
for c in range(0, max(srt) + 1):
    pass
# brute force is cheap enough in sorted form
import bisect
pref = [0]
for s in srt:
    pref.append(pref[-1] + s)
for c in range(0, max(srt) + 1):
    k = pref[bisect.bisect_right(srt, c)]
    if c <= (fac * k).numerator // (fac * k).denominator:
        best = c
cstar = best
cap1 = int(Fraction("0.01") * N)

results = {}
for opt, cap in (("B1", cap1), ("B2", cstar)):
    kept_sizes = {pu: s for pu, s in sizes.items() if s <= cap}
    excluded = {pu for pu in sizes if sizes[pu] > cap}
    S = sum(kept_sizes.values())
    inel = {}
    if opt == "B1":
        lim = int(Fraction("0.004") * S)
        inel = {"P1A": frozenset(pu for pu, s in kept_sizes.items() if s > lim)}
    part = balanced(kept_sizes, PARTS, "paper1-pool-v1", inel)
    p1a_sizes = {pu: s for pu, s in kept_sizes.items() if part[pu] == "P1A"}
    split = balanced(p1a_sizes, SPLITS, "paper1-p1a-v1")
    pshare = Counter()
    for pu, s in kept_sizes.items():
        pshare[part[pu]] += s
    sshare = Counter()
    for pu, s in p1a_sizes.items():
        sshare[split[pu]] += s
    cells = defaultdict(Counter)
    excl_bins = Counter()
    for uid, pu in pu_of.items():
        b = lbin(lt[uid])
        if pu in excluded:
            excl_bins[b] += 1
        elif part[pu] == "P1A":
            cells[b][split[pu]] += 1
    p1a_total = sum(p1a_sizes.values())
    max_p1a_unit = max(p1a_sizes.values())
    results[opt] = {
        "cap": cap,
        "excluded_prompts": N - S,
        "kept_prompts": S,
        "partition_shares": {k: round(v / S, 4) for k, v in pshare.items()},
        "split_shares_in_p1a": {k: round(v / p1a_total, 4) for k, v in sshare.items()},
        "p1a_prompts": p1a_total,
        "max_p1a_unit": max_p1a_unit,
        "a3_unit_cap_ok": max_p1a_unit <= p1a_total // 100,
        "ineligible_for_p1a_units": len(inel.get("P1A", ())),
        "ineligible_for_p1a_prompts": sum(kept_sizes[pu] for pu in inel.get("P1A", ())),
        "per_bin": {
            str(b): {**{s: cells[b][s] for s in ("TRAIN", "SELECTION", "FINAL", "WARMUP")},
                     "feasible": all(cells[b][s] >= MIN_PROMPTS for s in ("TRAIN", "SELECTION", "FINAL")),
                     "excluded_prompts_in_bin": excl_bins[b]}
            for b in L_BINS
        },
        "excluded_out_of_bins": excl_bins[None],
    }

f1 = {b for b in L_BINS if results["B1"]["per_bin"][str(b)]["feasible"]}
f2 = {b for b in L_BINS if results["B2"]["per_bin"][str(b)]["feasible"]}
sel = "B1" if (f1 - f2) else "B2"
out = {"inputs": {"pool_sha256": sha256_file(pool_path), "clusters_sha256": sha256_file(cl_path)},
       "c_star": cstar, "cap_1pct_pool": cap1, "results": results,
       "feasible_B1": sorted(f1), "feasible_B2": sorted(f2), "selected_by_rule": sel}
Path(sys.argv[1]).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
print(json.dumps({"selected": sel, "f1": sorted(f1), "f2": sorted(f2), "cstar": cstar}))
