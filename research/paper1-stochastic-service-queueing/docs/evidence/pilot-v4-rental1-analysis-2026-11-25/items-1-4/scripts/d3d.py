import json, statistics as st
from common import *
from analysis.preregistered.measurement_checks_v4 import quantile_higher as qh
md=['| run | max_tokens | n | median T ms | median gap ms | p99 gap ms | median gap/median T | share of requests with gap > 100 ms | mean gap/mean T |','|---|---|---|---|---|---|---|---|---|']
for rid in ('nvidia-campaign-v4-pilot-main7b-OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11','nvidia-campaign-v4-pilot-main7b-OPEN-DEV-LONG-RHO092-NATURAL_EOS-seed47'):
    p=CAMP/'raw'/rid; d=load_obs(rid); rr0={r['request_id']:r for r in d['request_rows']}
    q={}
    for l in open(p/'evidence'/'admission-trace.jsonl'):
        e=json.loads(l)
        if e['event_kind']=='QUEUED': q[e['engine_request_id']]=e
    by={}
    for o in d['observations']:
        r=rr0[o['request_id']]; e=q[r['engine_request_id']]
        by.setdefault(o['max_tokens'],[]).append(((e['native_queued_ns']-o['client_send_ns'])/1e6,r['T_ms']))
    for mt in (32,128,256,512):
        g=[x[0] for x in by[mt]]; t=[x[1] for x in by[mt]]
        md.append(f"| {short(rid).replace('-NATURAL_EOS','')} | {mt} | {len(g)} | {st.median(t):.0f} | {st.median(g):.1f} | {qh(g,.99):.0f} | {st.median(g)/st.median(t):.3f} | {sum(1 for x in g if x>100)/len(g):.3f} | {sum(g)/sum(t):.4f} |")
open('d3_bymark_ratio.md','w').write('\n'.join(md)); print('\n'.join(md))
