import json, datetime, statistics as st
from common import *
rid='nvidia-campaign-v4-pilot-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11'
off=json.load(open('d4_off.json'))['off']
org=json.load(open(CAMP/'raw'/rid/'bundle.json'))['outcome']['measurement_origin_ns']/1e9
ks=[json.loads(l) for l in open(CAMP/'logs'/'kv-sampler'/(rid+'.jsonl'))]
t=[k['t_unix_ns']/1e9 for k in ks]
dt=[b-a for a,b in zip(t,t[1:])]
print('sampler interval median %.4f max %.4f min %.4f'%(st.median(dt),max(dt),min(dt)))
print('intervals >1.05s:',[(i,round(x,3)) for i,x in enumerate(dt) if x>1.05])
for i,k in enumerate(ks):
    mo=t[i]-off-org
    if 108<=mo<=118: print('sample %d  measurement offset %.2f s  running %.0f waiting %.0f kv %.4f'%(i,mo,k['running'],k['waiting'],k['kv_cache_usage_perc']))
print('peak kv', max(k['kv_cache_usage_perc'] for k in ks))
print('measurement origin wall', datetime.datetime.fromtimestamp(org+off,datetime.UTC))
