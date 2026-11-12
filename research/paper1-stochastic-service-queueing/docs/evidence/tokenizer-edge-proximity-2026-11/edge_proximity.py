# Pool-wide L-bin edge proximity from existing l_tokens (no re-tokenization, no partition/split view).
import json, sys, hashlib
from collections import Counter
import pyarrow.parquet as pq
POOL = "/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/data/interim/pool-v1/pool.parquet"
L_BINS = {32: (24, 42), 64: (48, 85), 128: (96, 170), 256: (192, 341), 1024: (768, 1365), 2048: (1536, 2730), 4096: (3072, 5461)}
h = hashlib.sha256(open(POOL, "rb").read()).hexdigest()
lt = pq.read_table(POOL, columns=["l_tokens"]).column("l_tokens").to_pylist()
assert None not in lt
KS = (1, 3, 5)
out = {"pool_sha256": h, "pool_prompts": len(lt), "in_bin_total": 0, "per_bin": {}, "totals": {}}
def bin_of(l):
    for t, (lo, hi) in L_BINS.items():
        if lo <= l <= hi: return t
for t, (lo, hi) in L_BINS.items():
    inb = [l for l in lt if lo <= l <= hi]
    row = {"in_bin": len(inb)}
    for k in KS:
        # in-bin prompts that a count error of at most k tokens could move out of this bin
        row[f"leave_k{k}"] = sum(1 for l in inb if l - lo < k or hi - l < k)
        # out-of-bin prompts that an error of at most k could move into this bin
        row[f"enter_k{k}"] = sum(1 for l in lt if (lo - k <= l < lo) or (hi < l <= hi + k))
    out["per_bin"][str(t)] = row
out["in_bin_total"] = sum(r["in_bin"] for r in out["per_bin"].values())
for k in KS:
    out["totals"][f"leave_k{k}"] = sum(r[f"leave_k{k}"] for r in out["per_bin"].values())
    out["totals"][f"enter_k{k}"] = sum(r[f"enter_k{k}"] for r in out["per_bin"].values())
    # union: prompts whose bin label (incl. None) can change under an error <= k
    out["totals"][f"label_can_change_k{k}"] = sum(1 for l in lt if len({bin_of(l + d) for d in range(-k, k + 1)}) > 1)
out["min_l_tokens"] = min(lt)
json.dump(out, open(sys.argv[1], "w"), indent=2, sort_keys=True)
print(json.dumps(out, indent=1))
