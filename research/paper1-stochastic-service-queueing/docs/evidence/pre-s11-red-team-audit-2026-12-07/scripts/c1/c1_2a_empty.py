import pickle, sys, json
from analysis.main import service_model as sm
from analysis.main.length_model import v4_contract, fit_length
rows = pickle.load(open(sys.argv[1] + "/rows.pkl", "rb"))
x3 = [dict(r, rho_target=r["rho_target_plan"]) for r in rows if r["model_id"] == "external3b"]
sel_stub = [dict(r, split="SELECTION") for r in x3[:50]]
rep, rec = sm.select_service_family_v4([], sel_stub, families=("lognormal", "gamma_rho"), contract=v4_contract())
print("select_v4(train=[]) ->", rep, json.dumps({k: rec[k] for k in ("status", "candidate_failures", "winning_family")}))
try:
    fit_length([], v4_contract()); print("fit_length([]) no error")
except Exception as e: print("fit_length([]) ->", repr(e))
