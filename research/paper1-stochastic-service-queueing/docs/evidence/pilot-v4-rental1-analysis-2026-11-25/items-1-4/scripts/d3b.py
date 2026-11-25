import json, pickle, statistics as st, collections, bisect
from common import *
from analysis.preregistered.measurement_checks_v4 import quantile_higher as qh
marks=pickle.load(open('d3marks.pkl','rb'))
md=['| run | max_tokens (mark) | n | median gap ms | p99 gap ms |','|---|---|---|---|---|']
for rid in ('nvidia-campaign-v4-pilot-main7b-CL-MIX1-K01-NATURAL_EOS-seed11','nvidia-campaign-v4-pilot-main7b-OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11'):
    for mt in (32,128,256,512):
        g=marks[(rid,mt)]
        md.append(f"| {short(rid).replace('-NATURAL_EOS','')} | {mt} | {len(g)} | {st.median(g):.2f} | {qh(g,.99):.2f} |")
# gap vs outstanding at send (client side), LONG RHO075 and RHO092 seed47
def outst(rid):
    d=load_obs(rid); rr0={r['request_id']:r for r in d['request_rows']}
    obs=d['observations']
    sends=sorted(o['client_send_ns'] for o in obs); comps=sorted(o['completion_ns'] for o in obs)
    q={}
    with open(CAMP/'raw'/rid/'evidence'/'admission-trace.jsonl') as f:
        for line in f:
            e=json.loads(line)
            if e['event_kind']=='QUEUED': q[e.get('engine_request_id')]=e
    out=[]
    for o in obs:
        e=q[rr0[o['request_id']]['engine_request_id']]
        n=bisect.bisect_left(sends,o['client_send_ns'])-bisect.bisect_left(comps,o['client_send_ns'])
        out.append((n,(e['native_queued_ns']-o['client_send_ns'])/1e6))
    return out
md2=['| run | outstanding at send (client) | n | median gap ms | p99 gap ms |','|---|---|---|---|---|']
for rid in ('nvidia-campaign-v4-pilot-main7b-OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11',):
    o=outst(rid)
    for lo,hi in ((0,0),(1,4),(5,9),(10,13),(14,16),(17,99)):
        g=[x for n,x in o if lo<=n<=hi]
        if g: md2.append(f"| {short(rid).replace('-NATURAL_EOS','')} | {lo}-{hi} | {len(g)} | {st.median(g):.2f} | {qh(g,.99):.2f} |")
open('d3_marks.md','w').write('\n'.join(md)+'\n\n'+'\n'.join(md2)); print('\n'.join(md)); print('\n'.join(md2))
