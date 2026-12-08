"""PILOT_ONLY: pilot-2 TRAIN + SELECTION rows (c_adm, status) for the c-distribution cross-check. No FINAL exists in pilot 2."""
import sys, json
from pathlib import Path
from analysis.preregistered.campaign_rows import load_rows
P = Path("/Users/quangtuan/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001")
L = load_rows(P, P / "workload", splits=["TRAIN", "SELECTION"])
print("used", len(L.used_runs), "excluded", L.excluded)
out = [dict(run_id=r.run_id, split=r.split, model=L.run_meta.get(r.run_id, {}).get("model_id"), status=r.request_status,
            gm=r.generation_mode, c=r.c_adm, lin=r.input_tokens, n=r.output_tokens_actual, m=r.output_tokens_max, att=r.attempt_index)
       for r in L.rows]
json.dump(out, open(sys.argv[1], "w"))
