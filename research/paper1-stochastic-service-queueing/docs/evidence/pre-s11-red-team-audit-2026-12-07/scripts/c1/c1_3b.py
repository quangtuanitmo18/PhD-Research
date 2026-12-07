"""C1.2: DEV-3B traps on Pilot 2 external3b TRAIN rows (read-only)."""
import json, math, pickle, sys
from analysis.main import service_model as sm
from analysis.main.length_model import v4_contract
D = sys.argv[1]
rows = pickle.load(open(f"{D}/rows.pkl", "rb"))
cfg = v4_contract()
x3 = [r for r in rows if r["model_id"] == "external3b"]
print("external3b stages:", sorted({(r['stage'], r['split'], r['rho_target_plan']) for r in x3}, key=str))
out = {}
# 2a: Plan D Task 1 literal filters (stage == "CL-MIX1" / "OPEN-DEV") applied to 3B rows
tk = [r for r in x3 if r["split"] == "TRAIN" and r["generation_mode"] == "NATURAL_EOS" and r["stage"] in ("CL-MIX1", "OPEN-DEV")]
tr = [r for r in x3 if r["split"] == "TRAIN" and r["stage"] == "OPEN-DEV"]
out["2a_literal_filter_rows"] = {"train_kernel": len(tk), "train_rho": len(tr)}
try:
    sm.fit_service(tk, "lognormal", cfg)
except ValueError as e:
    out["2a_fit_on_empty"] = repr(e)
try:
    rep, rec = sm.select_service_family_v4(tk, [dict(r, split="SELECTION") for r in x3[:3]], families=("lognormal",), contract=cfg)
except ValueError as e:
    out["2a_select_on_empty"] = repr(e)
# 2b(i): rows as model_rows emits them today (no rho_target key at all)
odx = [r for r in x3 if r["stage"] == "OPEN-DEV-3B"]
clx = [r for r in x3 if r["stage"] == "CL-MIX1-3B"]
for fam in ("lognormal_rho", "gamma_rho_q", "weibull_rho"):
    try:
        sm.fit_service([{k: v for k, v in r.items() if k != "rho_target_plan"} for r in odx], fam, cfg)
        out[f"2b_today_{fam}"] = "no error"
    except ValueError as e:
        out[f"2b_today_{fam}"] = repr(e)
# 2b(ii): Task-1 rows (rho_target = plan rho_nominal): CL-MIX1-3B + OPEN-DEV-3B together
both = [dict(r, rho_target=r["rho_target_plan"]) for r in clx + odx]
for fam in ("lognormal_rho", "gamma_rho", "weibull_rho_q"):
    try:
        sm.fit_service(both, fam, cfg); out[f"2b_task1_{fam}"] = "no error"
    except ValueError as e:
        out[f"2b_task1_{fam}"] = repr(e)
# 2b(iii): the same via select_service_family_v4 (catches ValueError -> candidate_failures, silent)
sel_stub = [dict(r, split="SELECTION") for r in both[-50:]]  # synthetic relabel ONLY to reach the code path; 3B has no SELECTION
_, rec = sm.select_service_family_v4(both, sel_stub, families=("lognormal", "lognormal_rho"), contract=cfg)
out["2b_select_v4_candidate_failures"] = rec["candidate_failures"]
out["2b_select_v4_checked"] = sorted(rec["checks"])
# 2c: *_rho fit on OPEN-DEV-3B only (the R4.4 pt1 path): CL-MIX1-3B discarded, ln rho constant
od = [dict(r, rho_target=r["rho_target_plan"]) for r in odx]
out["2c_open_dev_3b_rows"] = len(od); out["2c_loads"] = sorted({r["rho_target"] for r in od})
out["2c_cl_mix1_3b_rows_discarded"] = len(clx)
res = {}
for base in ("lognormal", "gamma", "weibull"):
    for q in ("", "_q"):
        m0 = sm.fit_service(od, base + q, cfg)
        m1 = sm.fit_service(od, base + "_rho" + q, cfg)
        gi = 4  # feature order: 1, ln(1+L), ln(1+N), ln C_adm, ln rho, [ln(1+Q)]
        g = m1.weights_natural[gi]
        res[base + "_rho" + q] = {
            "gamma_rho": g, "intercept_rho": m1.weights_natural[0],
            "intercept_plus_gamma_ln075": m1.weights_natural[0] + g * math.log(0.75),
            "intercept_nonrho": m0.weights_natural[0],
            "max_abs_other_coef_diff": max(abs(a - b) for a, b in zip(m1.weights_natural[1:4], m0.weights_natural[1:4])),
            "sigma_rho": m1.dispersion, "sigma_nonrho": m0.dispersion,
            "pred_ratio_085_vs_040_3B_refit": math.exp(g * (math.log(0.85) - math.log(0.40))),
        }
out["2c_fits"] = res
# 7B gamma for comparison (Pilot 2 OPEN-DEV TRAIN, 3 loads) -> Option B carry
m7 = [dict(r, rho_target=r["rho_target_plan"]) for r in rows if r["model_id"] == "main7b" and r["split"] == "TRAIN" and r["stage"] == "OPEN-DEV"]
g7 = {}
for fam in ("lognormal_rho", "gamma_rho", "weibull_rho", "lognormal_rho_q", "gamma_rho_q", "weibull_rho_q"):
    g = sm.fit_service(m7, fam, cfg).weights_natural[4]
    g7[fam] = {"gamma_rho_7b": g, "pred_ratio_085_vs_040": math.exp(g * (math.log(0.85) - math.log(0.40)))}
out["7b_gamma_pilot2"] = g7
# ridge algebra check: penalty on intercept 1e-8, on gamma l2*n = 1e-3*n
out["ridge"] = {"intercept_penalty": 1e-8, "gamma_penalty": cfg.l2_penalty * len(od), "l2_penalty": cfg.l2_penalty}
print(json.dumps(out, indent=1, default=str))
json.dump(out, open(f"{D}/c1_3b.json", "w"), indent=1, default=str)
