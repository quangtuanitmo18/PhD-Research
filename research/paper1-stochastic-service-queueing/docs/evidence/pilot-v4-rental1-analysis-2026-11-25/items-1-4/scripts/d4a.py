import json, statistics as st, pickle
from common import *
from analysis.preregistered.measurement_checks_v4 import quantile_higher as qh
md=['| run | split | rho | n | median lag ms | p90 | p99 | max | n>5ms | n>50ms | late_at_gate | min_gate_slack_s | origin->first planned (s) | CPU quota | nr_throttled delta | throttled_time delta (s) | cpu use / quota-time |','|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|']
SPL={r['run_id']:r['split'] for r in pickle.load(open('rows.pkl','rb'))['rows']}
out={}
for rid,p in runs():
    if not (p/'observations.json').exists(): continue
    b=json.load(open(p/'bundle.json')); oc=b['outcome']
    if not str(oc.get('adapter_kind','')).startswith('open_loop'): continue
    d=load_obs(rid); org=oc['measurement_origin_ns']
    ob=sorted(d['observations'],key=lambda o:o['request_index'])
    lags=[1000*((o['client_send_ns']-org)/1e9-o['scheduled_offset_s']) for o in ob]
    ca=json.load(open(p/'cpu-accounting.json'))
    sp=oc['send_pacing']
    dur=(ca['end']['monotonic_ns']-ca['start']['monotonic_ns'])/1e9
    cpu=ca['delta']['cpuacct_usage_ns']/1e9
    out[rid]=lags
    md.append(f"| {short(rid).replace('-NATURAL_EOS','')} | {SPL[rid]} | {b['warmup_plan'].get('rho_nominal')} | {len(lags)} | {st.median(lags):.3f} | {qh(lags,.9):.3f} | {qh(lags,.99):.3f} | {max(lags):.1f} | {sum(1 for x in lags if x>5)} | {sum(1 for x in lags if x>50)} | {sp.get('late_at_gate')} | {sp.get('min_gate_slack_s'):.3f} | {ob[0]['scheduled_offset_s']:.3f} | {ca['start']['quota_cpus']} | {ca['delta']['nr_throttled']} | {ca['delta']['throttled_time']/1e9:.3f} | {cpu/dur/ca['start']['quota_cpus']:.3f} (={cpu/dur:.1f} cpu) |")
open('d4_lagtable.md','w').write('\n'.join(md)); print('\n'.join(md))
pickle.dump(out,open('lags.pkl','wb'))
