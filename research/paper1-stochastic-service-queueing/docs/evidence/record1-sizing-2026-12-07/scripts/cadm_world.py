"""Record 1 items 1-2: per-level c_adm row counts in the SIGNED planning world (s11_planning.py, world-cal-pilot2.json).
Planning only. The world (rows, PREFILL_TOK, tpot(n), K = 16, Poisson schedule at rho * lambda_cap, empty start) is imported
unchanged from the planning script; world_run_c is world_run with one added line that records c_adm (number in service after
admission, the admitted request included). Equality with world_run's totals is asserted on test runs.
Usage: python cadm_world.py <REC_dir> <out_json> <reps> [variant]   variant: base (default) | shape3b
"""
import sys, json, math, heapq, random, importlib.util, collections, statistics as st, time
REC, OUT, REPS = sys.argv[1], sys.argv[2], int(sys.argv[3])
VARIANT = sys.argv[4] if len(sys.argv) > 4 else "base"
EV = REC + "/docs/evidence/sample-size-planning-2026-12-04"
sys.argv = ["s11_planning.py", REC, "/dev/null", EV + "/outputs/world-cal-pilot2.json"]
spec = importlib.util.spec_from_file_location("s11", EV + "/scripts/s11_planning.py")
W = importlib.util.module_from_spec(spec); spec.loader.exec_module(W)
K, PREFILL_TOK = W.K, W.PREFILL_TOK
tpot, ROWS = W.tpot, W.ROWS
if VARIANT == "shape3b":
    # sensitivity: 3B per-request time shape from pilot-2 3B closed loop (cost_model.py S3: s/request at c -> c*S3[c])
    S3 = {1: 5.83, 2: 2.97, 4: 1.54, 8: 0.80, 16: 0.44}
    rel = {c: c * v / S3[1] for c, v in S3.items()}            # 1, 1.019, 1.057, 1.098, 1.208
    pts = sorted(rel)
    def tpot(n, _b=W.TPOT[1]):
        n = max(1, min(n, 16))
        for a, b in zip(pts, pts[1:]):
            if a <= n <= b:
                return _b * (rel[a] + (rel[b] - rel[a]) * (n - a) / (b - a))
        return _b
    P3 = json.load(open(__import__("os").environ["PILOT_ROWS"]))
    ROWS = [(W.mark(x["lin"]), x["n"]) for x in P3 if x["model"] == "external3b" and x["status"] == "COMPLETED"
            and x["gm"] == "NATURAL_EOS" and x["split"] == "TRAIN"]
EWORK = st.fmean(n + PREFILL_TOK[m] for m, n in ROWS)
MU = [c / (EWORK * tpot(c)) for c in range(1, K + 1)]
LCAP = MU[-1]

def world_run_c(arr, reqs):
    n_tot = len(arr); waits = [0.0] * n_tot; totals = [0.0] * n_tot; cadm = [0] * n_tot
    heap = []; queue = []; qh = 0; V = 0.0; now = 0.0; i = 0
    while i < n_tot or heap:
        n = len(heap)
        if n:
            rate = 1.0 / tpot(n); t_dep = now + (heap[0][0] - V) / rate
        else:
            rate = 0.0; t_dep = math.inf
        if i < n_tot and arr[i] <= t_dep:
            V += (arr[i] - now) * rate; now = arr[i]
            if n < K:
                m, nt = reqs[i]; heapq.heappush(heap, (V + nt + PREFILL_TOK[m], i)); cadm[i] = n + 1
            else:
                queue.append(i)
            i += 1; continue
        V = heap[0][0]; now = t_dep
        _, j = heapq.heappop(heap); totals[j] = now - arr[j]
        if qh < len(queue):
            a = queue[qh]; qh += 1; waits[a] = now - arr[a]
            m, nt = reqs[a]; heapq.heappush(heap, (V + nt + PREFILL_TOK[m], a)); cadm[a] = len(heap)
    return waits, totals, cadm

def one_run(rho, n, seed_tuple):
    rng = random.Random(W._seed(*seed_tuple))
    arr = W.schedule(rng, rho * LCAP, n)
    reqs = [ROWS[rng.randrange(len(ROWS))] for _ in range(n)]
    return arr, reqs

# check: identical totals to the planning world_run (base variant only)
if VARIANT == "base":
    for rho in (0.2, 0.92):
        arr, reqs = one_run(rho, 1500, ("check", rho))
        w0, t0 = W.world_run(arr, reqs); w1, t1, _ = world_run_c(arr, reqs)
        assert w0 == w1 and t0 == t1, "instrumented world differs"

def counts(rho, n, tag):
    arr, reqs = one_run(rho, n, tag)
    _, _, c = world_run_c(arr, reqs)
    assert c[0] == 1
    return collections.Counter(c)

import os
RHO_NEW = float(os.environ.get("RHO_NEW", "0.20"))  # effective load of the new cell (sensitivity: 0.217 = mean S +8.5 %)
FIXED = {"7b": (0.40, 0.75, 0.92), "3b": (0.40, 0.75, 0.85)}
SIZES = [500, 1000, 1500, 2000, 2500, 3000, 3500, 4000]
out = {"rho_new_effective": RHO_NEW, "variant": VARIANT, "reps": REPS, "lambda_cap_world": LCAP, "E_work": EWORK, "mean_S_c1_s": EWORK * tpot(1),
       "rows_basis": "completion target n per run (attempt budget 1.1 n not counted)", "models": {}}
t0 = time.time()
for model, fixed in FIXED.items():
    fixed_tot = []                      # per rep: Counter over the 3 x 2 signed/new 2 000 cells
    per_cell_mean = collections.defaultdict(lambda: collections.Counter())
    for r in range(REPS):
        tot = collections.Counter()
        for rho in fixed:
            for sd in (11, 29):
                c = counts(rho, 2000, (VARIANT, model, rho, 2000, sd, r))
                tot += c; per_cell_mean[f"{rho}"] += c
        fixed_tot.append(tot)
    s020 = {}
    for n in SIZES:
        tots = []; c020 = collections.Counter()
        for r in range(REPS):
            c = collections.Counter()
            for sd in (11, 29):
                c += counts(RHO_NEW, n, (VARIANT, model, 0.20, n, sd, r))
            c020 += c
            tots.append(fixed_tot[r] + c)
        lv = {}
        for L in range(1, 17):
            v = sorted(t.get(L, 0) for t in tots)
            lv[L] = {"mean": st.fmean(v), "q05": v[int(0.05 * len(v))], "mean_020_cell_2runs": c020.get(L, 0) / REPS}
        ok_all = sum(1 for t in tots if t.get(1, 0) >= 150 and all(t.get(L, 0) >= 100 for L in range(1, 17))) / REPS
        s020[n] = {"levels": lv, "P_all_conditions": ok_all,
                   "rule_q05": lv[1]["q05"] >= 150 and all(lv[L]["q05"] >= 100 for L in range(1, 17))}
        print(model, n, "c1 mean", round(lv[1]["mean"], 1), "q05", lv[1]["q05"], "min-level q05",
              min(lv[L]["q05"] for L in range(1, 17)), "P(all)", ok_all, f"{time.time() - t0:.0f}s", flush=True)
    out["models"][model] = {"by_size_020": s020,
                            "fixed_cells_mean_per_level": {k: {L: v.get(L, 0) / REPS for L in range(1, 17)} for k, v in per_cell_mean.items()},
                            "fixed_only_q05": {L: sorted(t.get(L, 0) for t in fixed_tot)[int(0.05 * REPS)] for L in range(1, 17)}}
json.dump(out, open(OUT, "w"), indent=1)
