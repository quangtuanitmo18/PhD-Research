import json, pickle, statistics as st, collections, math
from common import *
from analysis.preregistered.measurement_checks_v4 import quantile_higher as qh
SPL={r['run_id']:r['split'] for r in pickle.load(open('rows.pkl','rb'))['rows']}
res={}; md=['| run | split | n | median gap ms | p99 gap ms | min | max | median T ms | median gap / median T | p99 gap / median T | median gap(monotonic_ns of QUEUED event) ms |','|---|---|---|---|---|---|---|---|---|---|---|']
allgaps=[]; marks=collections.defaultdict(list)
for rid,p in runs():
    if not (p/'observations.json').exists(): continue
    d=load_obs(rid); rr0={r['request_id']:r for r in d['request_rows']}
    obs={rr0[o['request_id']]['engine_request_id']:o for o in d['observations']}
    rr={r['engine_request_id']:r for r in d['request_rows']}
    q={}
    with open(p/'evidence'/'admission-trace.jsonl') as f:
        for line in f:
            e=json.loads(line)
            if e['event_kind']=='QUEUED' and e.get('engine_request_id') in obs: q[e['engine_request_id']]=e
    g=[];g2=[];Ts=[]
    for eid,e in q.items():
        o=obs[eid]; g.append((e['native_queued_ns']-o['client_send_ns'])/1e6); g2.append((e['monotonic_ns']-o['client_send_ns'])/1e6)
        Ts.append(rr[eid]['T_ms'])
        marks[(rid,o['max_tokens'])].append((e['native_queued_ns']-o['client_send_ns'])/1e6)
    if not g: print('no queued',rid); continue
    mt=st.median(Ts)
    res[rid]=dict(n=len(g),med=st.median(g),p99=qh(g,.99),mn=min(g),mx=max(g),medT=mt)
    md.append(f"| {short(rid).replace('-NATURAL_EOS','')} | {SPL[rid]} | {len(g)}/{len(obs)} | {st.median(g):.2f} | {qh(g,.99):.2f} | {min(g):.2f} | {max(g):.2f} | {mt:.0f} | {st.median(g)/mt:.4f} | {qh(g,.99)/mt:.4f} | {st.median(g2):.2f} |")
    allgaps+= [(rid,x) for x in g]
open('d3_gap.md','w').write('\n'.join(md)); print('\n'.join(md))
json.dump(res,open('d3.json','w'))
pickle.dump(dict(marks),open('d3marks.pkl','wb'))
