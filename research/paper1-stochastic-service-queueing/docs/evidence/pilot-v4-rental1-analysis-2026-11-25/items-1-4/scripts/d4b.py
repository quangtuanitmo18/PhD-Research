import json, statistics as st, pickle, bisect
from common import *
rid='nvidia-campaign-v4-pilot-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11'
p=CAMP/'raw'/rid
b=json.load(open(p/'bundle.json')); oc=b['outcome']; org=oc['measurement_origin_ns']
d=load_obs(rid); ob=sorted(d['observations'],key=lambda o:o['request_index'])
print('origin ns',org,'origin mono s',org/1e9, 'schedule sha', oc['measurement_schedule']['sha256'][:12])
rows=[]
for o in ob:
    sent=(o['client_send_ns']-org)/1e9
    rows.append((o['request_index'],o['scheduled_offset_s'],sent,1000*(sent-o['scheduled_offset_s']),o['client_send_ns'],o['completion_ns']))
big=[r for r in rows if r[3]>1.0]
print('lag>1ms:',len(big))
for r in big: print(' idx %d sched %.3f sent %.3f lag %.2f ms  mono_s %.3f'%(r[0],r[1],r[2],r[3],r[4]/1e9))
# lags in time buckets of 10 s of scheduled offset
import collections
bk=collections.defaultdict(list)
for r in rows: bk[int(r[1]//10)*10].append(r[3])
for k in sorted(bk): print('offset %3d-%3d s: n=%d  median %.3f  max %.1f'%(k,k+10,len(bk[k]),st.median(bk[k]),max(bk[k])))
# in-flight at each request (client side) for the 4 big ones, and gaps between consecutive schedule offsets near them
sends=sorted(r[4] for r in rows); comps=sorted(r[5] for r in rows)
for r in big:
    n=bisect.bisect_left(sends,r[4])-bisect.bisect_left(comps,r[4])
    print('idx',r[0],'outstanding at actual send',n)
# neighbours
for r in big:
    i=r[0]
    print('neighbors of',i,[(x[0],round(x[1],3),round(x[3],2)) for x in rows[max(0,i-3):i+4]])
# M4 definition check: p99 higher
import math
lags=sorted(r[3] for r in rows); print('p99 higher rule', lags[min(len(lags)-1,max(0,math.ceil(.99*len(lags))-1))], 'top5', lags[-5:])
w=b['warmup_evidence']; print('warmup max abs dispatch lag', w['max_abs_dispatch_lag_s'], 'warm dispatch count', len(w['dispatch_observations']))
