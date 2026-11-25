import pickle, json, collections
from common import *
from analysis.preregistered import measurement_report_v4 as rm
from analysis.preregistered.campaign_rows import load_rows
from analysis.preregistered.raw_bundle_fields_v4 import read_raw_fields
from analysis.preregistered import diagnostics_v4 as dg
from analysis.main.service_rate import occupancy_counts, running_trajectory, TrajectoryIntegrityError
loaded = load_rows(CAMP, ASSET, splits=rm.SPLITS)
raws = read_raw_fields(CAMP, loaded)
out={}
for rid, raw in raws.items():
    meta=loaded.run_meta[rid]
    ledger_split=None
    try:
        w=dg.run_window(raw)
        counts=occupancy_counts(raw.trace_events,w,16,initial_running_ids=raw.initial_running_ids)
        traj=running_trajectory(raw.trace_events,w,initial_running_ids=raw.initial_running_ids)
        total=(w.end_ns-w.start_ns)/1e9
        mean_c=sum((b-a)*c for a,b,c in traj)/total
        out[rid]=dict(meta=dict(meta),counts=counts,window_s=total,mean_running=mean_c,start_ns=w.start_ns,end_ns=w.end_ns,
          n_events=len(raw.trace_events),initial_running=len(raw.initial_running_ids),err=None,
          sends=raw.sends and len(raw.sends), completed=raw.completed, origin=raw.measurement_origin_ns, rho=raw.rho_nominal, adapter=raw.adapter_kind)
    except Exception as e:
        out[rid]=dict(meta=dict(meta),err=str(e)[:200])
pickle.dump(out,open('occ.pkl','wb'))
for rid,v in out.items(): print(short(rid), v['meta'].get('stage'), v.get('err') or (round(v['window_s'],1), round(v['mean_running'],2), sum(d for d,t in v['counts'].values()), v['initial_running']))
