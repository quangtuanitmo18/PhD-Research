import json, bisect, pickle
from common import *
lags=pickle.load(open('lags.pkl','rb'))
md=['| run | event near the send (window = 10 ms before to 2 ms after the planned send) | share of ALL requests with it | share of requests with lag>1 ms | share of requests with lag>2 ms | n(lag>1) | n(lag>2) |','|---|---|---|---|---|---|---|']
for rid in ('nvidia-campaign-v4-pilot-main7b-OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11','nvidia-campaign-v4-pilot-main7b-OPEN-DEV-LONG-RHO092-NATURAL_EOS-seed47'):
    d=load_obs(rid); ob=sorted(d['observations'],key=lambda o:o['request_index'])
    org=json.load(open(CAMP/'raw'/rid/'bundle.json'))['outcome']['measurement_origin_ns']
    L=lags[rid]
    comps=sorted((o['completion_ns']-org)/1e9 for o in ob)
    firsts=sorted((o['first_token_ns']-org)/1e9 for o in ob)
    sends=sorted((o['client_send_ns']-org)/1e9 for o in ob)
    def near(arr,t,a,b,self_exclude=False):
        i=bisect.bisect_left(arr,t-a); j=bisect.bisect_right(arr,t+b)
        n=j-i
        if self_exclude: n-=1
        return n>0
    for name,arr,ex in (('another request COMPLETES',comps,False),('another request first token',firsts,False),('another request SENT',sends,True)):
        flags=[near(arr,o['scheduled_offset_s'],0.010,0.002,ex) for o in ob]
        n1=[f for f,l in zip(flags,L) if l>1]; n2=[f for f,l in zip(flags,L) if l>2]
        md.append(f"| {short(rid).replace('-NATURAL_EOS','')} | {name} | {sum(flags)/len(flags):.3f} | {sum(n1)/len(n1):.3f} | {sum(n2)/len(n2):.3f} | {len(n1)} | {len(n2)} |")
open('d4_enrich.md','w').write('\n'.join(md)); print('\n'.join(md))
