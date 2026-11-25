import json, math, statistics as st
from collections import Counter, defaultdict
D = json.load(open('pilot_numeric.json'))
P = 'nvidia-campaign-v4-pilot-main7b-'
def q(v, p):
    v = sorted(v); h = (len(v)-1)*p; lo = math.floor(h); return v[lo] + (h-lo)*((v[min(lo+1,len(v)-1)]) - v[lo])
train = [k for k,v in D.items() if v['split']=='TRAIN' and 'FIXED' not in k]
pool = [x for k in train for x in D[k]['reqs']]
L = [x['L'] for x in pool]
print('TRAIN NATURAL_EOS rows', len(pool), 'L quantiles', [q(L,p) for p in (0,.1,.25,.5,.75,.9,.99,1)], 'mean', st.mean(L))
for M in (32,128,256,512):
    sub=[x for x in pool if x['M']==M]
    Ns=[x['N'] for x in sub]
    lt=[n for n in Ns if n<M]
    print(M, len(sub), 'cap share', round(sum(1 for n in Ns if n==M)/len(sub),3), 'N<M quantiles', [q(lt,p) for p in (.1,.5,.9)] if lt else None, 'meanN', round(st.mean(Ns),1), 'meanL', round(st.mean(x['L'] for x in sub)))
# prefill: ttft after schedule vs L at C=1 runs (K01)
for name in ['CL-MIX1-K01-NATURAL_EOS-seed11','E1-P02-FIXED_LENGTH-seed11','E1-P03-FIXED_LENGTH-seed11','E1-P04-FIXED_LENGTH-seed11']:
    r = D[P+name]['reqs']
    xs=[x['L'] for x in r]; ys=[x['ttft_sched'] for x in r]
    mx=st.mean(xs); my=st.mean(ys)
    den=sum((a-mx)**2 for a in xs) or 1; b=sum((a-mx)*(c-my) for a,c in zip(xs,ys))/den; a0=my-b*mx
    # per request T vs N*itl
    Tm=[x['T'] for x in r]; dec=[x['dec'] for x in r]; itl=[x['itl'] for x in r if x['itl']]
    resid=[x['T']-x['ttft_sched']-x['dec']-x['qms'] for x in r]
    print(name,'ttft ms = %.1f + %.4f L'%(a0,b),'L range',min(xs),max(xs),'itl mean %.2f'%st.mean(itl),'T-ttft-dec-q mean %.1f ms'%st.mean(resid), 'dec/(N-1) %.2f'%st.mean(x['dec']/max(1,x['N']-1) for x in r))
# step time vs concurrency: per request dec/(N-1) vs C_adm in CL and open runs
by=defaultdict(list)
for k in train:
    for x in D[k]['reqs']:
        if x['N']>8 and x['C'] is not None:
            by[x['C']].append(x['dec']/(x['N']-1))
print('ITL (ms) by C_adm:', {c:(len(v),round(st.mean(v),2)) for c,v in sorted(by.items())})
