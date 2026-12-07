import sys, json, collections
from pathlib import Path
from analysis.preregistered.campaign_rows import load_rows
P=Path("/Users/quangtuan/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001")
loaded=load_rows(P, P/"workload", splits=["TRAIN"])
print("used", len(loaded.used_runs), "excluded", loaded.excluded)
rows=[]
for r in loaded.rows:
    meta=loaded.run_meta.get(r.run_id,{})
    rows.append(dict(run_id=r.run_id, split=r.split, stage=r.stage, cell=r.cell_id, seed=r.seed,
      model=meta.get("model_id"), status=r.request_status, gm=r.generation_mode, c=r.c_adm, q=r.q_adm,
      lin=r.input_tokens, n=r.output_tokens_actual, m=r.output_tokens_max, s_ms=r.s_ms, w_ms=r.w_ms,
      sq=getattr(r,"state_qualified",None), lbin=r.l_bin, att=r.attempt_index))
json.dump(rows, open(sys.argv[1],"w"))
c=collections.Counter((x["model"],x["cell"],x["split"]) for x in rows)
for k,v in sorted(c.items(), key=str): print(k,v)
