"""Round 28 A: B/A + C/B overhead gate on pilot-2 (and rental-1) qualification rows, with the release function.
Read only. Seed fixed. Bootstrap unit = the block (A, B, C of one block resampled together, as the gate pairs them)."""
import json, math, random, sys, tarfile
from paper1.nvidia_qualification import _paired_log_ratio_bounds as plr, _T_CRIT_DF5_90_TWO_SIDED as T
SEED = 20261217; B = 20000
def rows(tar):
    with tarfile.open(tar) as t:
        return json.load(t.extractfile("qualification/qualification-report.json"))["measurements"]
def cells(rs):
    g = {}
    for r in rs:
        g.setdefault((r["model_id"], r["regime_id"]), {})[(r["block_index"], r["condition"])] = r
    out = {}
    for k, c in g.items():
        s = {}
        for cond in "ABC":
            s[cond+"l"] = [float(c[(b, cond)]["mean_client_latency_ms"]) for b in range(6)]
            s[cond+"m"] = [float(c[(b, cond)]["measured_makespan_ms"]) for b in range(6)]
        out[k] = s
    return out
def gate(s, idx):
    p = lambda key: [s[key][i] for i in idx]
    _, cbl = plr(p("Cl"), p("Bl")); _, cbm = plr(p("Cm"), p("Bm"))
    bll, blu = plr(p("Bl"), p("Al")); bml, bmu = plr(p("Bm"), p("Am"))
    vals = (cbl, cbm, bll, blu, bml, bmu)
    fail = (not all(math.isfinite(v) for v in vals)) or cbl >= 1.05 or cbm >= 1.05 or bll < 0.95 or blu > 1.05 or bml < 0.95 or bmu > 1.05
    return fail, dict(cb_lat_up=cbl, cb_mk_up=cbm, ba_lat=(bll, blu), ba_mk=(bml, bmu))
def logs(s, num, den):
    return [math.log(a / b) for a, b in zip(s[num], s[den])]
def run(name, tar):
    cs = cells(rows(tar)); rng = random.Random(SEED)
    print(f"== {name}: {sum(1 for _ in cs)} cells x 6 blocks x 3 conditions")
    for k, s in sorted(cs.items()):
        f, d = gate(s, range(6))
        pt = lambda n, dd: math.exp(sum(logs(s, n, dd)) / 6)
        sd = lambda n, dd: (lambda x: math.sqrt(sum((v - sum(x)/6)**2 for v in x) / 5))(logs(s, n, dd))
        print(f"  {k[0]}/{k[1]} n=6 blocks | B/A lat point {pt('Bl','Al'):.4f} [{d['ba_lat'][0]:.4f},{d['ba_lat'][1]:.4f}] sd_log {sd('Bl','Al'):.4f}"
              f" | B/A mk point {pt('Bm','Am'):.4f} [{d['ba_mk'][0]:.4f},{d['ba_mk'][1]:.4f}] sd_log {sd('Bm','Am'):.4f}"
              f" | C/B up lat {d['cb_lat_up']:.4f} mk {d['cb_mk_up']:.4f} | gate {'FAIL' if f else 'pass'}")
    # (1) nonparametric block bootstrap of one qualify
    keys = sorted(cs); per = {k: 0 for k in keys}; anyf = 0
    for _ in range(B):
        bad = False
        for k in keys:
            idx = [rng.randrange(6) for _ in range(6)]
            f, _ = gate(cs[k], idx)
            if f: per[k] += 1; bad = True
        anyf += bad
    p1 = anyf / B
    print(f"  block bootstrap (seed {SEED}, B={B}): P(fail) per cell " + ", ".join(f"{k[0]}/{k[1]} {per[k]/B:.4f}" for k in keys) + f"; P(any cell fails, one qualify) {p1:.4f}")
    # (2) parametric: each block's log-ratios ~ normal with the cell's mean and the cell's covariance-free sd (per ratio, from A,B,C jointly via block residuals)
    rng2 = random.Random(SEED + 1); anyf2 = 0
    for _ in range(B):
        bad = False
        for k in keys:
            s = cs[k]; new = {}
            # simulate A,B,C per block on the log scale: A from its own mean/sd; B-A and C-B from their log-ratio mean/sd
            la = [math.log(v) for v in s["Al"]]; lam = [math.log(v) for v in s["Am"]]
            def draw(xs):
                m = sum(xs)/6; sdv = math.sqrt(sum((x-m)**2 for x in xs)/5); return [rng2.gauss(m, sdv) for _ in range(6)]
            al = draw(la); am = draw(lam)
            bal = draw(logs(s, "Bl", "Al")); bam = draw(logs(s, "Bm", "Am"))
            cbl = draw(logs(s, "Cl", "Bl")); cbm = draw(logs(s, "Cm", "Bm"))
            new["Al"] = [math.exp(x) for x in al]; new["Am"] = [math.exp(x) for x in am]
            new["Bl"] = [math.exp(x + y) for x, y in zip(al, bal)]; new["Bm"] = [math.exp(x + y) for x, y in zip(am, bam)]
            new["Cl"] = [math.exp(math.log(b) + y) for b, y in zip(new["Bl"], cbl)]; new["Cm"] = [math.exp(math.log(b) + y) for b, y in zip(new["Bm"], cbm)]
            f, _ = gate(new, range(6)); bad = bad or f
        anyf2 += bad
    p2 = anyf2 / B
    print(f"  parametric normal-on-log (seed {SEED+1}, B={B}): P(any cell fails, one qualify) {p2:.4f}")
    for N in (2, 3, 4, 5):
        print(f"    N={N} qualifies: bootstrap {1-(1-p1)**N:.4f}, parametric {1-(1-p2)**N:.4f}")
run("pilot 2", sys.argv[1]); run("rental 1", sys.argv[2])
