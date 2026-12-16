"""Round 31 A.1: the B/A + C/B overhead gate at n = 6, 12, 18 blocks per cell, on pilot-2 and rental-1 qualify rows.
Read only. Gate as in the release (nvidia_qualification.py:2841-2858, :3066-3088): 90 % two-sided interval
exp(mean +- t(0.95, n-1) * sd / sqrt(n)) of the per-block log ratio; C/B upper < 1.05; B/A interval inside [0.95, 1.05].
At n = 6 the bounds are checked against the release function. t quantiles: t(0.95,5) = 2.0150483733 (release constant),
t(0.95,11) = 1.7958848187, t(0.95,17) = 1.7396067260."""
import json, math, random, sys
from paper1.nvidia_qualification import _paired_log_ratio_bounds as release_plr, _T_CRIT_DF5_90_TWO_SIDED as T5
TQ = {6: T5, 12: 1.7958848187040437, 18: 1.7396067260750732}
SEED = 20261217; B = 20000
def plr(num, den):
    x = [math.log(a / b) for a, b in zip(num, den)]; n = len(x); m = sum(x) / n
    sd = math.sqrt(sum((v - m) ** 2 for v in x) / (n - 1)); h = TQ[n] * sd / math.sqrt(n)
    return math.exp(m - h), math.exp(m + h)
def cells(path):
    rs = json.load(open(path))["measurements"]; g = {}
    for r in rs: g.setdefault((r["model_id"], r["regime_id"]), {})[(r["block_index"], r["condition"])] = r
    out = {}
    for k, c in g.items():
        s = {}
        for cond in "ABC":
            s[cond + "l"] = [float(c[(b, cond)]["mean_client_latency_ms"]) for b in range(6)]
            s[cond + "m"] = [float(c[(b, cond)]["measured_makespan_ms"]) for b in range(6)]
        out[k] = s
    return out
def fails(s):
    _, cbl = plr(s["Cl"], s["Bl"]); _, cbm = plr(s["Cm"], s["Bm"])
    bll, blu = plr(s["Bl"], s["Al"]); bml, bmu = plr(s["Bm"], s["Am"])
    v = (cbl, cbm, bll, blu, bml, bmu)
    return (not all(math.isfinite(x) for x in v)) or cbl >= 1.05 or cbm >= 1.05 or bll < 0.95 or blu > 1.05 or bml < 0.95 or bmu > 1.05
def lg(s, a, b): return [math.log(x / y) for x, y in zip(s[a], s[b])]
def msd(x): m = sum(x) / len(x); return m, math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1))
def run(name, path):
    cs = cells(path); keys = sorted(cs)
    for k in keys:  # self-check against the release at n = 6
        s = cs[k]
        for a, b in (("Bl", "Al"), ("Bm", "Am"), ("Cl", "Bl"), ("Cm", "Bm")):
            r = release_plr(s[a], s[b]); o = plr(s[a], s[b])
            assert all(abs(p - q) < 1e-12 for p, q in zip(r, o)), (k, a, r, o)
    print(f"== {name}: {len(keys)} cells; n = 6 bounds identical to the release function")
    for n in (6, 12, 18):
        rng = random.Random(SEED + n); rng2 = random.Random(SEED + 100 + n); per = {k: 0 for k in keys}; any1 = 0; any2 = 0
        for _ in range(B):
            bad1 = bad2 = False
            for k in keys:
                s = cs[k]
                idx = [rng.randrange(6) for _ in range(n)]  # (1) block bootstrap: n blocks drawn from the 6 measured
                if fails({c: [s[c][i] for i in idx] for c in s}): per[k] += 1; bad1 = True
                new = {}  # (2) normal on the log scale with each cell's measured mean and sd, n blocks
                for t in "lm":
                    a = msd([math.log(v) for v in s["A" + t]]); ba = msd(lg(s, "B" + t, "A" + t)); cb = msd(lg(s, "C" + t, "B" + t))
                    al = [rng2.gauss(*a) for _ in range(n)]; bl = [x + rng2.gauss(*ba) for x in al]; cl = [x + rng2.gauss(*cb) for x in bl]
                    new["A" + t] = [math.exp(x) for x in al]; new["B" + t] = [math.exp(x) for x in bl]; new["C" + t] = [math.exp(x) for x in cl]
                bad2 = fails(new) or bad2
            any1 += bad1; any2 += bad2
        p1, p2 = any1 / B, any2 / B
        print(f"  n={n:2d}: P(refuse, one qualify) bootstrap {p1:.4f} / normal {p2:.4f}; per cell (bootstrap) "
              + ", ".join(f"{k[0]}/{k[1]} {per[k]/B:.4f}" for k in keys)
              + "; N=3/5 qualifies: bootstrap " + f"{1-(1-p1)**3:.4f}/{1-(1-p1)**5:.4f}, normal {1-(1-p2)**3:.4f}/{1-(1-p2)**5:.4f}")
# (3) power: a cell whose true B/A is 1.05 (instrumentation slows serving by 5 %), sd_log 0.0457 and 0.0125
def power():
    for sdl in (0.0457, 0.0125):
        for true in (1.00, 1.05):
            for n in (6, 12, 18):
                rng = random.Random(SEED + 7); rej = 0
                for _ in range(B):
                    x = [rng.gauss(math.log(true), sdl) for _ in range(n)]; m, sd = msd(x); h = TQ[n] * sd / math.sqrt(n)
                    lo, hi = math.exp(m - h), math.exp(m + h); rej += (lo < 0.95 or hi > 1.05)
                print(f"  one cell, sd_log {sdl}, true B/A {true:.2f}, n={n:2d}: P(refuse) {rej/B:.4f}")
run("pilot 2", sys.argv[1]); run("rental 1", sys.argv[2]); print("== power (one B/A ratio, normal on log)"); power()
