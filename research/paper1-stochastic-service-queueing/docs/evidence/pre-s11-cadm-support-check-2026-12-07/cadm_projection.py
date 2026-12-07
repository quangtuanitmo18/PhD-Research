"""F3 c_adm support projection to DEV TRAIN (PILOT_ONLY basis). Reads c2/train_rows.json."""
import json, collections, sys
rows = json.load(open(sys.argv[1]))
nat = [x for x in rows if x["model"] == "main7b" and x["status"] == "COMPLETED" and x["gm"] == "NATURAL_EOS"]
def cnt(tag):
    rs = [x for x in nat if tag in x["run_id"] and "LONG" not in x["run_id"]]
    return len(rs), collections.Counter(x["c"] for x in rs)
DEV_ROWS, SEEDS = 2000, 2  # dev.toml: OPEN-DEV RHO040/075/092 completion_target 2000, TRAIN seeds 11, 29
open_proj = collections.Counter()
for tag in ("OPEN-DEV-RHO040", "OPEN-DEV-RHO075", "OPEN-DEV-RHO092"):
    n, c = cnt(tag)
    first = 1  # each run's first request is admitted to an empty system (c_adm = 1) regardless of load
    for lvl in range(1, 17):
        k = c.get(lvl, 0) - (first if lvl == 1 else 0)
        open_proj[lvl] += SEEDS * (k * DEV_ROWS / n + (first if lvl == 1 else 0))
# closed loop CL-MIX1 K01/K02/K04/K08/K16, 1000 rows x 2 TRAIN seeds; steady state at c = K (pilot: K01 220/220, K04 217/220, K16 ~0.98)
cl_proj = collections.Counter({1: 2000, 2: 2000 * 0.99, 4: 2000 * 0.986, 8: 2000 * 0.98, 16: 2000 * 0.978})
def support(p):
    lvl = 1
    while p.get(lvl, 0) >= 100: lvl += 1
    return lvl - 1
both = open_proj + cl_proj
print("level | OPEN-DEV only (train_rho) | CL-MIX1 + OPEN-DEV (train_kernel)")
for lvl in range(1, 17):
    print(f"{lvl:5d} | {open_proj[lvl]:9.0f} | {both[lvl]:9.0f}")
print("max_supported_c_adm: train_rho =", support(open_proj), " train_kernel =", support(both))
