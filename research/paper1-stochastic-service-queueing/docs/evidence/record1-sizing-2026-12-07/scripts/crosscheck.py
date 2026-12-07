"""Pilot-2 cross-check (PILOT_ONLY) of the planning world's c_adm distribution at the pilot run sizes.
Usage: python crosscheck.py <REC> <pilot_rows_json> <reps> [variant]"""
import sys, json, collections, statistics as st
REC, PR, REPS = sys.argv[1], sys.argv[2], int(sys.argv[3]); VAR = sys.argv[4] if len(sys.argv) > 4 else "base"
src = open(sys.argv[0].replace("crosscheck.py", "cadm_world.py")).read().split("import os\nRHO_NEW")[0]
sys.argv = ["cadm_world.py", REC, "/dev/null", "1", VAR]
g = {"__name__": "w"}; exec(compile(src, "cadm_world.py", "exec"), g)
rows = json.load(open(PR))
cells = {("main7b", 0.40): ["OPEN-DEV-RHO040-NATURAL_EOS-seed11", "OPEN-DEV-RHO040-NATURAL_EOS-seed47"],
         ("main7b", 0.75): ["OPEN-DEV-RHO075-NATURAL_EOS-seed11", "OPEN-DEV-RHO075-NATURAL_EOS-seed47", "OPEN-DEV-LONG-RHO075"],
         ("main7b", 0.92): ["OPEN-DEV-RHO092-NATURAL_EOS-seed11", "OPEN-DEV-RHO092-S-", "OPEN-DEV-LONG-RHO092", "OPEN-DEV-NOSAMPLER-RHO092"],
         ("external3b", 0.75): ["OPEN-DEV-3B-RHO075"]}
def summ(cs, n_runs):
    tot = sum(cs.values()); return {"n": tot, "c1_nonfirst": cs.get(1, 0) - n_runs, "c<=2_nonfirst": cs.get(1, 0) + cs.get(2, 0) - n_runs,
                                    "c<=4_nonfirst": sum(cs.get(L, 0) for L in range(1, 5)) - n_runs,
                                    "mean_c": sum(L * v for L, v in cs.items()) / tot, "c16": cs.get(16, 0)}
res = {}
for (model, rho), tags in cells.items():
    if VAR == "shape3b" and model != "external3b":
        continue
    obs = collections.Counter(); sizes = []
    for t in tags:
        rs = [x for x in rows if x["model"] == model and t in x["run_id"] and x["status"] == "COMPLETED" and x["gm"] == "NATURAL_EOS"]
        assert rs, t
        runs = sorted({x["run_id"] for x in rs})
        for rid in runs:
            rr = [x for x in rs if x["run_id"] == rid]; sizes.append(len(rr)); obs += collections.Counter(x["c"] for x in rr)
    o = summ(obs, len(sizes))
    sims = []
    for r in range(REPS):
        cs = collections.Counter()
        for k, n in enumerate(sizes):
            cs += g["counts"](rho, n, ("xc", VAR, model, rho, k, n, r))
        sims.append(summ(cs, len(sizes)))
    w = {k: {"mean": st.fmean(s[k] for s in sims), "q05": sorted(s[k] for s in sims)[int(.05 * REPS)],
             "q95": sorted(s[k] for s in sims)[int(.95 * REPS)]} for k in o if k != "n"}
    res[f"{model}@{rho}"] = {"run_sizes": sizes, "observed": o, "world": w}
    print(model, rho, "sizes", sizes, "\n  observed", {k: round(v, 2) for k, v in o.items()},
          "\n  world   ", {k: (round(v["mean"], 2), v["q05"] if k != "mean_c" else round(v["q05"], 2), v["q95"] if k != "mean_c" else round(v["q95"], 2)) for k, v in w.items()})
json.dump(res, open(sys.argv[2].replace("pilot_rows_ts.json", f"crosscheck_{VAR}.json"), "w"), indent=1)
