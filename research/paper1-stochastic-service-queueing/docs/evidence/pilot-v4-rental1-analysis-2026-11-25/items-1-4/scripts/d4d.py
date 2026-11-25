import json, bisect, pickle
from common import *
rid='nvidia-campaign-v4-pilot-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11'
p=CAMP/'raw'/rid
ev=[json.loads(l) for l in open(p/'evidence'/'admission-trace.jsonl')]
# running count after each step: use snapshot running_ids len at event time
steps=[]; 
for e in ev: steps.append((e['monotonic_ns']/1e9,len(e['running_ids'])))
steps.sort(); ts=[s[0] for s in steps]
def c_at(t):
    i=bisect.bisect_right(ts,t)-1
    return steps[i][1] if i>=0 else 0
ks=[json.loads(l) for l in open(CAMP/'logs'/'kv-sampler'/(rid+'.jsonl'))]
t0=ks[0]['t_unix_ns']/1e9
print('n samples',len(ks),'sampler span',ks[-1]['t_unix_ns']/1e9-t0)
print('first event mono',ts[0],'last',ts[-1])
best=None
base=t0-ts[0]
import math
res=[]
for k in range(-8000,8001):
    off=base+k*0.001   # wall = mono + off
    err=0
    for s in ks:
        t=s['t_unix_ns']/1e9-off
        err+=abs(c_at(t)-s['running'])
    res.append((err,off))
res.sort(); print('best offsets (err,off):',res[:5]); print('median-ish err', res[len(res)//2][0])
off=res[0][1]
json.dump({'off':off,'err':res[0][0],'n':len(ks)},open('d4_off.json','w'))
# wall time of key mono instants
import datetime
def wall(mono): return datetime.datetime.utcfromtimestamp(mono+off).strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]+'Z'
print('stall start (idx176 send mono 675170.0?)')
for m in (675057.2, 675090.126,675142.917,675164.517,675170.083,675170.155,675187.811,675202.88):
    print(m, wall(m))
