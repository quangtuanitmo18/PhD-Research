"""Load Pilot 2 TRAIN+SELECTION model rows (read-only), add rho_target from plan.rho_nominal."""
import json, pickle, sys
from pathlib import Path
from analysis.adapter.model_rows import model_rows
from analysis.adapter.common import run_plans
P2 = Path("/Users/quangtuan/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001")
OUT = Path(sys.argv[1])

def load():
    plans = run_plans(P2 / "manifest/nvidia-campaign-v4-pilot.toml")
    rows, rep = model_rows(P2, P2 / "workload", splits=["TRAIN", "SELECTION"], plans=plans)
    for r in rows:
        r["rho_target_plan"] = plans[r["run_id"]].rho_nominal  # Task-1 semantics: plan's rho_nominal
    return rows, rep, plans

if __name__ == "__main__":
    rows, rep, plans = load()
    pickle.dump(rows, open(OUT, "wb"))
    from collections import Counter
    c = Counter((r["model_id"], r["stage"], r["cell_id"], r["seed"], r["split"], r["generation_mode"], r["rho_target_plan"]) for r in rows)
    for k, v in sorted(c.items()): print(k, v)
    print(json.dumps({k: rep[k] for k in ("rows_returned", "gap1_support_violations", "usage_input_tokens_mismatch")}))
    print("rows_dropped", sum(rep["rows_dropped"].values()))
