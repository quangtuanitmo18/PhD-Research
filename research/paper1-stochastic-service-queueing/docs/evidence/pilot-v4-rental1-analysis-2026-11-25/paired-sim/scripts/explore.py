import json, math, statistics as st
from collections import Counter, defaultdict
D = json.load(open('pilot_numeric.json'))
P = 'nvidia-campaign-v4-pilot-main7b-'
def q(v, p):
    v = sorted(v); h = (len(v)-1)*p; lo = math.floor(h); return v[lo] + (h-lo)*((v[min(lo+1,len(v)-1)]) - v[lo])
for name in ['CL-MIX1-K01-NATURAL_EOS-seed11','CL-MIX1-K04-NATURAL_EOS-seed11','CL-MIX1-K16-NATURAL_EOS-seed11','OPEN-DEV-RHO040-NATURAL_EOS-seed11','OPEN-DEV-RHO075-NATURAL_EOS-seed11','OPEN-DEV-RHO092-NATURAL_EOS-seed11','OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11','E1-P02-FIXED_LENGTH-seed11','E1-P03-FIXED_LENGTH-seed11','E1-P04-FIXED_LENGTH-seed11','PILOT-E6-BURST075-NATURAL_EOS-seed11']:
    r = D[P+name]['reqs']
    T = [x['T']/1000 for x in r if x['T'] is not None]
    Ms = Counter(x['M'] for x in r)
    cap = sum(1 for x in r if x['N']==x['M'])/len(r)
    dur = max(x['done'] for x in r) - min(x['arr'] for x in r)
    itl = [x['itl'] for x in r if x['itl']]
    C = [x['C'] for x in r if x['C'] is not None]
    print(f"{name:40s} n={len(r)} rate={len(r)/dur:.3f} T mean={st.mean(T):.2f} p50={q(T,.5):.2f} p90={q(T,.9):.2f} p95={q(T,.95):.2f} p99={q(T,.99):.2f} capshare={cap:.3f} M={dict(sorted(Ms.items()))} itl_med={q(itl,.5):.1f} Cmean={st.mean(C):.1f}")
