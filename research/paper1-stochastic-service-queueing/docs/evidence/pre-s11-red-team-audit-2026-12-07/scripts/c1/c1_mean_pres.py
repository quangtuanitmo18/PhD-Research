"""C1.1: mean_preservation_check on Pilot 2 main7b, 12 DR-2 kernels; TRAIN fit, SELECTION check.
Read-only. Pilot 2 is PILOT_ONLY: numbers are diagnostic, never for model choice."""
import json, math, pickle, sys, statistics as st
from collections import defaultdict
from analysis.main import service_model as sm
from analysis.main.length_model import v4_contract
from analysis.main.uncertainty import per_seed_t_interval, student_t_quantile

D = sys.argv[1]
rows = pickle.load(open(f"{D}/rows.pkl", "rb"))
for r in rows:
    r["rho_target"] = r.pop("rho_target_plan")  # Plan D Task 1 semantics
FAM = tuple(f"{b}{s}" for b in ("lognormal", "gamma", "weibull") for s in ("", "_q", "_rho", "_rho_q"))
cfg = v4_contract()
m7 = [r for r in rows if r["model_id"] == "main7b" and r["generation_mode"] == "NATURAL_EOS"]
train_kernel = [r for r in m7 if r["split"] == "TRAIN" and r["stage"] in ("CL-MIX1", "OPEN-DEV")]
train_rho = [r for r in m7 if r["split"] == "TRAIN" and r["stage"] == "OPEN-DEV"]
sel = [r for r in m7 if r["split"] == "SELECTION" and r["stage"] == "OPEN-DEV"]
sel_ext = [r for r in m7 if r["split"] == "SELECTION" and r["stage"].startswith("OPEN-DEV")]
print("TRAIN kernel rows", len(train_kernel), "runs", len({r['run_id'] for r in train_kernel}))
print("TRAIN rho rows", len(train_rho), "SELECTION rows", len(sel), "runs", sorted({r['cell_id'] for r in sel}))

def idx(r): return int(r["request_id"].rsplit("-", 1)[1])
def load_of(r): return r["rho_target"]

def ratios_blocks(model, srows, B):
    """Per (run, block) predicted/observed mean ratio, contiguous blocks by attempt index."""
    by = defaultdict(list)
    for r in srows: by[r["run_id"]].append(r)
    out = {}
    for run, rs in by.items():
        rs.sort(key=idx)
        n = len(rs)
        for b in range(B):
            blk = rs[b * n // B:(b + 1) * n // B]
            p = math.fsum(sm._oracle_mean_s(model, r) for r in blk); o = math.fsum(r["service_s"] for r in blk)
            out[(run, b)] = p / o
    return out

def stratified(model, srows):
    """Pooled (code) vs between-load decomposition. Within-load sd per run from 4 contiguous blocks."""
    chk = sm.mean_preservation_check(model, srows)
    rr = chk["ratio_by_run"]
    load = {r["run_id"]: r["rho_target"] for r in srows}
    nrows = defaultdict(int)
    for r in srows: nrows[r["run_id"]] += 1
    B = 4
    blk = ratios_blocks(model, srows, B)
    # sampling var of a run-level ratio ~ var(block ratios)/B
    wv = {}
    for run in rr:
        v = [blk[(run, b)] for b in range(B)]
        wv[run] = st.variance(v) / B
    return chk, rr, load, nrows, wv

def design9(per_load_mean, sw2):
    """Expected half-widths in the main design: 3 loads x 3 seeds (47,61,79) = 9 runs.
    pooled: E[s^2] = sw2 + n*SSb/(N-1) with SSb = sum (m_l - mbar)^2; t_{0.975,8}.
    stratified (equal-weight mean of per-load means, pooled within-load var): t_{0.975,6}*sqrt(sw2/9)."""
    m = list(per_load_mean.values()); mbar = sum(m) / 3
    ssb = sum((x - mbar) ** 2 for x in m)
    s2_pooled = sw2 + 3 * ssb / 8
    hw_p = student_t_quantile(0.975, 8) * math.sqrt(s2_pooled / 9)
    hw_s = student_t_quantile(0.975, 6) * math.sqrt(sw2 / 9)
    return mbar, hw_p, hw_s

res = {}
for fam in FAM:
    uses_rho = sm.family_parts(fam)[1]
    tr = train_rho if uses_rho else train_kernel
    try:
        model = sm.fit_service(tr, fam, cfg)
    except Exception as e:
        res[fam] = {"fit_error": repr(e)}; continue
    out = {"train_rows": len(tr)}
    for tag, mdl in (("raw", model),):
        chk, rr, load, nrows, wv = stratified(mdl, sel)
        out["raw"] = {"ratio_by_load": {load[k]: rr[k] for k in rr}, "ratio": chk["ratio"], "ci95": chk["ci95"], "eligible": chk["eligible"],
                      "within_run_se_by_load": {load[k]: math.sqrt(wv[k]) for k in wv}, "nrows": {load[k]: nrows[k] for k in nrows}}
    scale = sm.duan_mean_scale(model, tr)
    sm_model = sm.apply_mean_scale(model, scale)
    chk2, rr2, load2, nrows2, wv2 = stratified(sm_model, sel)
    out["duan_scale"] = scale
    out["smeared"] = {"ratio_by_load": {load2[k]: rr2[k] for k in rr2}, "ratio": chk2["ratio"], "ci95": chk2["ci95"], "eligible": chk2["eligible"],
                      "within_run_se_by_load": {load2[k]: math.sqrt(wv2[k]) for k in wv2}}
    # main-design projection (9 runs, <=500 rows): within-load run-level var scaled from pilot rows to 500 rows
    for key in ("raw", "smeared"):
        o = out[key]
        sw2_pilot = st.mean([se ** 2 * out["raw"]["nrows"][l] / 500 for l, se in o["within_run_se_by_load"].items()])
        mbar, hwp, hws = design9(o["ratio_by_load"], sw2_pilot)
        o["design9"] = {"sw_per_run_500rows": math.sqrt(sw2_pilot), "point": mbar, "pooled_hw": hwp, "stratified_hw": hws,
                        "pooled_ci": [mbar - hwp, mbar + hwp], "strat_ci": [mbar - hws, mbar + hws],
                        "pooled_inside": 0.97 <= mbar - hwp and mbar + hwp <= 1.03, "strat_inside": 0.97 <= mbar - hws and mbar + hws <= 1.03}
    if uses_rho:
        out["gamma_rho_natural"] = model.weights_natural[-2 if fam.endswith("_q") else -1]
    out["weights_natural"] = list(model.weights_natural)
    res[fam] = out
    r, s = out["raw"], out["smeared"]
    print(f"{fam:18s} raw {r['ratio']:.4f} ci {['%.4f'%x for x in r['ci95']]} elig {r['eligible']} | byload {['%.3f'%v for v in r['ratio_by_load'].values()]} "
          f"| duan {scale:.4f} sm {s['ratio']:.4f} ci {['%.4f'%x for x in s['ci95']]} elig {s['eligible']} byload {['%.3f'%v for v in s['ratio_by_load'].values()]}")
    for key in ("raw", "smeared"):
        d9 = out[key]["design9"]
        print(f"   {key:8s} design9: sw/run={d9['sw_per_run_500rows']:.4f} pooled_hw={d9['pooled_hw']:.4f} strat_hw={d9['stratified_hw']:.4f} pooled_in={d9['pooled_inside']} strat_in={d9['strat_inside']}")

# sensitivity: SELECTION incl. LONG-RHO092 and NOSAMPLER-RHO092 (stage names differ; code-intended set excludes them)
sens = {}
for fam in FAM:
    if "fit_error" in res[fam]: continue
    uses_rho = sm.family_parts(fam)[1]
    tr = train_rho if uses_rho else train_kernel
    chk = sm.mean_preservation_check(sm.fit_service(tr, fam, cfg), sel_ext)
    sens[fam] = {"ratio": chk["ratio"], "ci95": chk["ci95"], "eligible": chk["eligible"], "n_runs": chk["n_runs"]}
print("sensitivity (5 SELECTION runs incl LONG/NOSAMPLER at 0.92):")
for f, v in sens.items(): print(f"  {f:18s} {v['ratio']:.4f} {['%.4f'%x for x in v['ci95']]} {v['eligible']}")
json.dump({"main": res, "sensitivity_5runs": sens}, open(f"{D}/c1_mean_pres.json", "w"), indent=1, default=str)
