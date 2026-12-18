"""Gate A3 analysis for reviewer round 38 item 4 (a), (c), (d), (e) cost arithmetic. Read-only, descriptive.

Inputs (existing outputs only; no chain run, no FINAL real data -- all S11 data are synthetic):
- docs/evidence/s11-frozen-chain-2026-12/outputs/WP/compare.json            (a3.rows, 74 rows)
- docs/evidence/s11-frozen-chain-2026-12/outputs/WP/chain/evaluate/final-evaluation-v4.json
- docs/evidence/sample-size-planning-2026-12-04/outputs/s11-planning-full.json
Imports (read-only constants): analysis.main.uncertainty.BLOCKING_INTERVAL_FLAGS,
NON_DEGENERATE_BLOCKING_FLAGS, UncertaintyPolicy, student_t_quantile.

Usage (cwd = research/paper1-stochastic-service-queueing):
    python -I -B docs/evidence/a3-gate-analysis-2026-12-19/a3_analysis.py . <out.json>
"""
from __future__ import annotations

import json
import math
import random
import statistics as st
import sys
from pathlib import Path

REPO = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2])
sys.path.insert(0, str(REPO))
from analysis.main.uncertainty import (
    BLOCKING_INTERVAL_FLAGS,
    NON_DEGENERATE_BLOCKING_FLAGS,
    UncertaintyPolicy,
    student_t_quantile,
)

S11 = REPO / "docs/evidence/s11-frozen-chain-2026-12/outputs/WP"
PLAN = REPO / "docs/evidence/sample-size-planning-2026-12-04/outputs/s11-planning-full.json"
cmp_ = json.loads((S11 / "compare.json").read_text())
rep = json.loads((S11 / "chain/evaluate/final-evaluation-v4.json").read_text())
plan = json.loads(PLAN.read_text())
POL = UncertaintyPolicy.default()
SIGNED_N = {"0.20": 1000, "0.40": 1000, "0.60": 1000, "0.75": 5000, "0.85": 10333, "0.92": 10333}
SEEDS = {"0.20": 6, "0.40": 6, "0.60": 6, "0.75": 6, "0.85": 8, "0.92": 8}
PLAN_SEEDS = int(plan["simulated_seeds_per_config"])  # 16
out: dict = {"inputs": {"compare": str(S11 / "compare.json"), "final_report": str(S11 / "chain/evaluate/final-evaluation-v4.json"),
                        "planning": str(PLAN)}}


def q(v: list[float]) -> tuple[float, float, float]:
    a, b, c = st.quantiles(v, n=4, method="inclusive")
    return a, b, c


# ---------------- (a) 74 rows by model x metric ----------------
rows = cmp_["a3"]["rows"]
assert len(rows) == 74, len(rows)
groups: dict[tuple[str, str], list[dict]] = {}
for r in rows:
    model, metric = r["key"].split(":")
    groups.setdefault((model, metric), []).append(r)
table_a = []
for (model, metric), rs in sorted(groups.items()):
    v = [r["ratio"] for r in rs]
    q1, med, q3 = q(v) if len(v) >= 2 else (v[0], v[0], v[0])
    table_a.append({"model": model, "metric": metric, "n": len(v), "median": med, "q1": q1, "q3": q3, "min": min(v),
                    "max": max(v), "n_gt_1_5": sum(x > 1.5 for x in v),
                    "by_load": {r["cell"].split(":")[0]: r["ratio"] for r in rs}})
out["a_table"] = table_a
out["a_total_gt_1_5"] = sum(r["ratio"] > 1.5 for r in rows)
# by model (all metrics)
out["a_by_model"] = {}
for model in sorted({k[0] for k in groups}):
    v = [r["ratio"] for (m, _), rs in groups.items() if m == model for r in rs]
    q1, med, q3 = q(v) if len(v) >= 2 else (v[0], v[0], v[0])
    out["a_by_model"][model] = {"n": len(v), "median": med, "q1": q1, "q3": q3, "max": max(v), "n_gt_1_5": sum(x > 1.5 for x in v)}

# ---------------- (c) verdicts ----------------
cells = rep["rq2_cells"]
counts: dict = {}
cell_rows = []
for ck in sorted(cells):
    if not ck.startswith("E3:"):
        continue
    load = ck.split(":")[1]
    pcell = plan["cells"][f"{load}:{SIGNED_N[load]}"]
    hwkey = "hw8" if SEEDS[load] == 8 else "hw6"
    for model, body in sorted(cells[ck].items()):
        for metric, m in sorted((body.get("metrics") or {}).items()):
            v = m["verdict"]
            counts.setdefault(model, {}).setdefault(load, {"PASS": 0, "FAIL": 0, "INCONCLUSIVE": 0})[v] += 1
            lo, hi = m["ci95"]
            e = m["mean_error"]
            hw = (hi - lo) / 2
            tol = float(m["tolerance"])
            row = {"load": load, "model": model, "metric": metric, "verdict": v, "flags": m["flags"], "e_bar": e,
                   "hw_chain": hw, "tol": tol, "n_runs": m["n_runs"]}
            pk = f"{model}:{metric}"
            if pk in pcell:
                p = pcell[pk]
                phw = float(p[hwkey])
                row["hw_plan"] = phw
                row["ratio"] = hw / phw
                pm = float(p["mean_error"])
                row["plan_mean_error"] = pm
                # planning expectation: planning world's mean error +- planning half-width (geometric)
                row["plan_expected"] = ("PASS" if pm - phw >= -tol and pm + phw <= tol else
                                        "FAIL" if pm + phw < -tol or pm - phw > tol else "INCONCLUSIVE")
                # counterfactual: the chain's own e_bar with the planned half-width, same classify_interval rule,
                # MC flag recomputed against the planned half-width, other non-geometric flags kept
                keep = [f for f in m["flags"] if f not in ("INTERVAL_WITHIN_THRESHOLD", "INTERVAL_OUTSIDE_THRESHOLD",
                                                           "STRADDLES_THRESHOLD", "MC_ERROR_NOT_NEGLIGIBLE")]
                mc = m.get("mc_se_mean_error")
                if mc is not None and mc > POL.mc_error_fraction * phw:
                    keep.append("MC_ERROR_NOT_NEGLIGIBLE")
                clo, chi = e - phw, e + phw
                geo = ("PASS" if clo >= -tol and chi <= tol else "FAIL" if chi < -tol or clo > tol else "INCONCLUSIVE")
                if geo == "FAIL" and not any(f in NON_DEGENERATE_BLOCKING_FLAGS for f in keep):
                    cf = "FAIL"
                elif any(f in BLOCKING_INTERVAL_FLAGS for f in keep):
                    cf = "INCONCLUSIVE"
                else:
                    cf = geo
                row["counterfactual_plan_hw"] = cf
                row["counterfactual_flags"] = keep
                # chain verdict without the MC flag (pure geometry of the chain interval)
                row["chain_geometric"] = ("PASS" if lo >= -tol and hi <= tol else
                                          "FAIL" if hi < -tol or lo > tol else "INCONCLUSIVE")
            cell_rows.append(row)
out["c_counts"] = counts
out["c_cells"] = cell_rows
out["c_width_changed"] = [r for r in cell_rows if "counterfactual_plan_hw" in r and r["counterfactual_plan_hw"] != r["verdict"]]
out["c_plan_vs_chain_diff"] = [r for r in cell_rows if "plan_expected" in r and r["plan_expected"] != r["verdict"]]
comp = rep["comparisons"]
out["c_claims"] = {
    "H1": {"status": comp["H1"]["status"], "mean_verdicts": comp["H1"]["mean_verdicts"],
           "p99_verdict_at_092": comp["H1"]["p99_verdict_at_092"]},
    "H2": {"status": comp["H2"]["status"], "by_load": {k: {"ci95": b["ci95"], "mean": b["mean_difference"]}
                                                     for k, b in comp["H2"]["by_load"].items()}},
    "H4": {"status": comp["H4"]["status"], "loads_a_smaller": comp["H4"]["loads_a_smaller"],
           "by_load": {k: b["ci95"] for k, b in comp["H4"]["by_load"].items()}},
    "RQ3": {"status": comp["RQ3"]["status"], "descriptive": comp["RQ3"].get("descriptive")},
}
# H2 counterfactual with the planned half-width
h2cf = {}
for k, b in comp["H2"]["by_load"].items():
    load = k.split(":")[1]
    phw = float(plan["cells"][f"{load}:{SIGNED_N[load]}"]["H2:p99"]["hw8"])
    lo = b["mean_difference"] - phw
    h2cf[k] = {"plan_hw": phw, "chain_hw": (b["ci95"][1] - b["ci95"][0]) / 2, "cf_interval": [lo, b["mean_difference"] + phw],
               "above_zero": lo > 0}
out["c_h2_counterfactual"] = h2cf


# ---------------- (d) sampling spread of the ratio when the true ratio is 1 ----------------
def _betacf(a: float, b: float, x: float) -> float:
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1, a - 1
    c, d = 1.0, 1 - qab * x / qap
    d = 1 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 400):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c if abs(1 + aa / c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c if abs(1 + aa / c) > tiny else tiny
        de = d * c
        h *= de
        if abs(de - 1) < 1e-14:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1 - math.exp(lbt) * _betacf(b, a, 1 - x) / b


def gammainc_p(a: float, x: float) -> float:
    """Regularized lower incomplete gamma (series)."""
    if x <= 0:
        return 0.0
    s, term, k = 1 / a, 1 / a, 0
    while True:
        k += 1
        term *= x / (a + k)
        s += term
        if term < s * 1e-15 or k > 10000:
            break
    return s * math.exp(-x + a * math.log(x) - math.lgamma(a))


def f_cdf(x: float, d1: int, d2: int) -> float:
    return betainc(d1 / 2, d2 / 2, d1 * x / (d1 * x + d2))


def chi2_over_df_cdf(x: float, df: int) -> float:
    return gammainc_p(df / 2, df * x / 2)


def invert(cdf, p: float) -> float:
    lo, hi = 1e-9, 1e3
    for _ in range(200):
        mid = (lo + hi) / 2
        if cdf(mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


spread = {}
rng = random.Random(20261219)
for n in (6, 8):
    # Variant A: planning sigma known exactly; R = S_n / sigma; R^2 ~ chi2_{n-1}/(n-1)
    a_cdf = lambda r2, n=n: chi2_over_df_cdf(r2, n - 1)
    # Variant B: planning sigma estimated from 16 seeds; R = S_n / S_16; R^2 ~ F(n-1, 15)
    b_cdf = lambda r2, n=n: f_cdf(r2, n - 1, PLAN_SEEDS - 1)
    res = {}
    for name, cdf in (("A_plan_sigma_exact", a_cdf), ("B_plan_sigma_from_16_seeds", b_cdf)):
        res[name] = {"q025": math.sqrt(invert(cdf, 0.025)), "q50": math.sqrt(invert(cdf, 0.5)),
                     "q975": math.sqrt(invert(cdf, 0.975)), "P_gt_1_5": 1 - cdf(2.25), "P_gt_2_0": 1 - cdf(4.0)}
    # Monte Carlo cross-check of variant B (normal per-seed errors)
    hits, draws = 0, 200_000
    for _ in range(draws):
        s1 = sum(rng.gauss(0, 1) ** 2 for _ in range(n - 1)) / (n - 1)
        s2 = rng.gammavariate((PLAN_SEEDS - 1) / 2, 2.0) / (PLAN_SEEDS - 1)
        hits += s1 / s2 > 2.25
    res["B_mc_check_P_gt_1_5"] = hits / draws
    res["t_factor_chain_over_plan"] = student_t_quantile(0.975, n - 1) / {6: 2.5706, 8: 2.3646}[n]
    spread[str(n)] = res
# expected count among the 24 L1 rows (16 at n = 6, 8 at n = 8), independence assumed;
# the same null applies to any 24-row model block (M3-online: 10 rows > 1.5; M3-oracle: 17)
for name in ("A_plan_sigma_exact", "B_plan_sigma_from_16_seeds"):
    p6, p8 = spread["6"][name]["P_gt_1_5"], spread["8"][name]["P_gt_1_5"]
    exp_l1 = 16 * p6 + 8 * p8
    # P(>= 4) for the sum of Bin(16, p6) + Bin(8, p8)
    dist = [1.0]
    for p, k in ((p6, 16), (p8, 8)):
        for _ in range(k):
            new = [0.0] * (len(dist) + 1)
            for i, w in enumerate(dist):
                new[i] += w * (1 - p)
                new[i + 1] += w * p
            dist = new
    spread[f"L1_rows_{name}"] = {"expected_gt_1_5": exp_l1, "P_at_least_4": sum(dist[4:]), "P_at_least_10": sum(dist[10:]),
                                 "P_at_least_17": sum(dist[17:])}
out["d_spread"] = spread
out["d_l1_load_seeds"] = {r["cell"]: SEEDS[r["cell"].split(":")[0]] for r in rows if r["key"].startswith("L1:")}

# ---------------- (e) cost of option (ii): seeds needed for chain hw <= 1.5 x planned hw ----------------
LCAP7 = 1.5254128320078224  # cost_model.py LCAP['7b']
RATE = 2.19


def open_run_s(rho: float, n: int) -> float:  # cost_model.open_run with ov = 0
    lam = rho * LCAP7
    return (100 / lam + 15) + (1.1 * n / lam + 20)


def k_of(s: int) -> float:
    return student_t_quantile(0.975, s - 1) / math.sqrt(s)


opt = {}
for scope in ("L1+M3-online+H2", "M3-online only"):
    per_load = {}
    tot_h = 0.0
    for load, s0 in SEEDS.items():
        rs = [r for r in rows if r["cell"].startswith(load + ":") and
              (r["key"].startswith("M3-online:") or (scope != "M3-online only" and (r["key"].startswith("L1:") or r["key"].startswith("H2:"))))]
        rmax = max(r["ratio"] for r in rs)
        # chain SD taken as observed: hw(s) = hw_obs * k(s)/k(s0); need hw(s) <= 1.5 * plan_hw
        need = s0
        while rmax * k_of(need) / k_of(s0) > 1.5:
            need += 1
            if need > 400:
                break
        extra = need - s0
        h = extra * open_run_s(float(load), SIGNED_N[load]) / 3600
        tot_h += h
        per_load[load] = {"max_ratio": rmax, "seeds_signed": s0, "seeds_needed": need, "extra_runs": extra, "extra_h": h}
    opt[scope] = {"per_load": per_load, "extra_gpu_h": tot_h, "extra_usd_at_2_19": tot_h * RATE}
out["e_option_ii"] = opt
OUT.write_text(json.dumps(out, indent=1, sort_keys=True))
print(json.dumps({"a_by_model": out["a_by_model"], "d": spread, "e": {k: (v["extra_gpu_h"], v["extra_usd_at_2_19"]) for k, v in opt.items()}},
                 indent=1))
