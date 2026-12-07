import json, os, sys, math, statistics
EX=sys.argv[1]; RAW=os.path.join(EX,'raw'); P='nvidia-campaign-v4-pilot-main7b-'
inv={}
for f in ('measurement-closed-inventory.jsonl','measurement-open-skeleton.jsonl'):
    for line in open(os.path.join(EX,'workload','workloads',f)):
        r=json.loads(line); inv[r['request_id']]=r['prompt_id']
def rows(t):
    o=json.load(open(os.path.join(RAW,P+t,'observations.json'))); d={}
    for r in o['request_rows']:
        if r['request_status']=='COMPLETED': d.setdefault(inv[r['request_id']],(int(r['output_tokens_actual']),float(r['S_ms'])))
    return d
def ranks(v):
    s=sorted(range(len(v)),key=lambda i:v[i]); r=[0]*len(v); i=0
    while i<len(s):
        j=i
        while j+1<len(s) and v[s[j+1]]==v[s[i]]: j+=1
        for k in range(i,j+1): r[s[k]]=(i+j)/2
        i=j+1
    return r
for a,b in (('CL-MIX1-K01-NATURAL_EOS-seed11','CL-MIX1-K04-NATURAL_EOS-seed11'),('CL-MIX1-K01-NATURAL_EOS-seed11','OPEN-DEV-RHO040-NATURAL_EOS-seed11'),('CL-MIX1-K01-NATURAL_EOS-seed47','CL-MIX1-K04-NATURAL_EOS-seed47')):
    A,B=rows(a),rows(b); sh=sorted(set(A)&set(B))
    na=[A[p][0] for p in sh]; nb=[B[p][0] for p in sh]
    within5=sum(abs(x-y)<=0.05*max(x,y) for x,y in zip(na,nb))/len(sh)
    print(a,'vs',b,'n',len(sh),'spearman_N',round(statistics.correlation(ranks(na),ranks(nb)),3),'pearson_logN',round(statistics.correlation([math.log(x) for x in na],[math.log(x) for x in nb]),3),'within5pct',round(within5,3))
