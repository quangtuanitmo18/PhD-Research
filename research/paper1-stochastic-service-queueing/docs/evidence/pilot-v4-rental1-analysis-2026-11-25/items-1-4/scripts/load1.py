import sys, pickle
sys.path.insert(0,'/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-v14-b3/research/paper1-stochastic-service-queueing')
from common import *
from analysis.preregistered import measurement_report_v4 as rm
from analysis.preregistered.campaign_rows import load_rows
loaded = load_rows(CAMP, ASSET, splits=rm.SPLITS)
print(len(loaded.rows), loaded.used_runs[:2], loaded.excluded)
rows=[r.__dict__ if hasattr(r,'__dict__') else None for r in loaded.rows]
import dataclasses
rows=[dataclasses.asdict(r) for r in loaded.rows]
pickle.dump({'rows':rows,'run_meta':loaded.run_meta},open('rows.pkl','wb'))
print(rows[0].keys())
