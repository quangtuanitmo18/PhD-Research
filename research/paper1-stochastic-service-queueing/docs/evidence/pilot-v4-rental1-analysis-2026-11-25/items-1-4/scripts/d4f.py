import json, statistics as st, bisect, pickle, collections
from common import *
from analysis.preregistered.measurement_checks_v4 import quantile_higher as qh
lags=pickle.load(open('lags.pkl','rb'))
md=['| run | outstanding at send (client, excl. self) | n | median lag ms | p99 lag ms | share lag>1 ms | share lag>2 ms |','|---|---|---|---|---|---|---|']
tot=collections.defaultdict(list)
for rid in ('nvidia-campaign-v4-pilot-main7b-OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11','nvidia-campaign-v4-pilot-main7b-OPEN-DEV-LONG-RHO092-NATURAL_EOS-seed47'):
    d=load_obs(rid); ob=sorted(d['observations'],key=lambda o:o['request_index'])
    sends=sorted(o['client_send_ns'] for o in ob); comps=sorted(o['completion_ns'] for o in ob)
    L=lags[rid]
    for o,l in zip(ob,L):
        n=bisect.bisect_left(sends,o['client_send_ns'])-bisect.bisect_left(comps,o['client_send_ns'])
        b=(0,3) if n<=3 else (4,7) if n<=7 else (8,11) if n<=11 else (12,15) if n<=15 else (16,99)
        tot[(rid,b)].append(l)
for (rid,b),v in sorted(tot.items()):
    md.append(f"| {short(rid).replace('-NATURAL_EOS','')} | {b[0]}-{b[1]} | {len(v)} | {st.median(v):.3f} | {qh(v,.99):.3f} | {sum(1 for x in v if x>1)/len(v):.3f} | {sum(1 for x in v if x>2)/len(v):.3f} |")
open('d4_lag_by_inflight.md','w').write('\n'.join(md)); print('\n'.join(md))
# histogram of lags in LONG075
v=lags['nvidia-campaign-v4-pilot-main7b-OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11']
import math
bins=[0,0.05,0.1,0.2,0.5,1,2,3,4,5,6,8,10,100]
c=collections.Counter()
for x in v:
    for i in range(len(bins)-1):
        if bins[i]<=x<bins[i+1]: c[(bins[i],bins[i+1])]+=1
print([(k,c[k]) for k in sorted(c)])
# sampler pair
rep=json.load(open(OUT/'reports-001'/'measurement_report_v4.json'))
print(list(rep.keys()))
for k,v in rep.items():
    if 'pair' in k.lower() or 'sampler' in k.lower(): print(k,json.dumps(v)[:800])
