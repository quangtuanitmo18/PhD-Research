import json, bisect, statistics as st
from common import *
def load(rid):
    p=CAMP/'raw'/rid; d=load_obs(rid); rr0={r['request_id']:r for r in d['request_rows']}
    ev={}
    for l in open(p/'evidence'/'admission-trace.jsonl'):
        e=json.loads(l); ev.setdefault(e.get('engine_request_id'),{})[e['event_kind']]=e
    rows=[]
    for o in d['observations']:
        e=ev[rr0[o['request_id']]['engine_request_id']]
        rows.append(dict(send=o['client_send_ns']/1e9,q=e['QUEUED']['native_queued_ns']/1e9,sch=e['FIRST_SCHEDULED']['native_scheduled_ns']/1e9,
            ttft=o['api_ttft_after_schedule_ms']/1e3,inp=o['input_tokens'],mt=o['max_tokens']))
    return rows
md=['| run | gap class | n | share overlapping the prefill window of some other request with >=3000 input tokens | share overlapping any other request prefill window (>=1 token) |','|---|---|---|---|---|']
for rid in ('nvidia-campaign-v4-pilot-main7b-OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11','nvidia-campaign-v4-pilot-main7b-CL-MIX1-K04-NATURAL_EOS-seed11','nvidia-campaign-v4-pilot-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11'):
    R=load(rid)
    big_pref=sorted((r['sch'],r['sch']+r['ttft']) for r in R if r['inp']>=3000)
    def ov(i,pref,excl_self_key):
        s,q=R[i]['send'],R[i]['q']
        for a,b in pref:
            if a<q and b>s and not (abs(a-R[i]['sch'])<1e-9): return True
        return False
    allp=sorted((r['sch'],r['sch']+r['ttft']) for r in R)
    for lab,cond in (('gap < 30 ms',lambda g:g<0.03),('30-100 ms',lambda g:0.03<=g<0.1),('gap >= 100 ms',lambda g:g>=0.1)):
        idx=[i for i,r in enumerate(R) if cond(r['q']-r['send'])]
        if not idx: continue
        a=sum(ov(i,big_pref,None) for i in idx)/len(idx); b=sum(ov(i,allp,None) for i in idx)/len(idx)
        md.append(f"| {short(rid).replace('-NATURAL_EOS','')} | {lab} | {len(idx)} | {a:.3f} | {b:.3f} |")
print('\n'.join(md)); open('d3_overlap.md','w').write('\n'.join(md))
