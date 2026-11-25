import pickle, collections, json, math
from common import *
D=pickle.load(open('rows.pkl','rb')); rows=D['rows']
nat=[r for r in rows if r['generation_mode']=='NATURAL_EOS' and r['request_status']=='COMPLETED']
def scv(v):
    if len(v)<2: return None
    m=sum(v)/len(v); var=sum((x-m)**2 for x in v)/(len(v)-1)
    return var/m**2, m, math.sqrt(var)
# client-side completion-send per request from observations
# need request id: rows lack request_id; join via attempt_index
byidx={}
for rid,p in runs():
    if not (p/'observations.json').exists(): continue
    d=load_obs(rid)
    for o in d['observations']: byidx[(rid,o['request_index'])]=o
def getobs(r): return byidx[(r['run_id'],r['attempt_index'])]
print('idx join check',sum(1 for r in nat if getobs(r)['output_tokens_actual']!=r['output_tokens_actual']),'mismatches; ',sum(1 for r in nat[:1] if 0)); print('x', sum(1 for r in nat[:200] if getobs(r)['engine_request_id'] is None))
md=['| subset | mark | n | mean S (s) | SD S (s) | SCV S (s_ms) | SCV T=W+S | SCV client completion-send | SCV N (output tokens) | mean N |','|---|---|---|---|---|---|---|---|---|---|']
res={}
def emit(label,rs,mark):
    s=[r['s_ms']/1000 for r in rs]; t=[r['t_ms']/1000 for r in rs]; c=[(getobs(r)['completion_ns']-getobs(r)['client_send_ns'])/1e9 for r in rs]; n=[float(r['output_tokens_actual']) for r in rs]
    a,b,c2,d=scv(s),scv(t),scv(c),scv(n)
    md.append(f"| {label} | {mark} | {len(rs)} | {a[1]:.4f} | {a[2]:.4f} | {a[0]:.4f} | {b[0]:.4f} | {c2[0]:.4f} | {d[0]:.4f} | {d[1]:.1f} |")
    res[f'{label}|{mark}']=dict(n=len(rs),mean_s=a[1],scv_s=a[0],scv_t=b[0],scv_c=c2[0],scv_n=d[0])
sets={
 'K01 TRAIN seed11': lambda r: r['stage']=='CL-MIX1' and r['cell_id']=='K01' and r['split']=='TRAIN' and r['model_id']=='main7b',
 'K01 SELECTION seed47': lambda r: r['stage']=='CL-MIX1' and r['cell_id']=='K01' and r['split']=='SELECTION' and r['model_id']=='main7b',
 'K01 both': lambda r: r['stage']=='CL-MIX1' and r['cell_id']=='K01' and r['model_id']=='main7b',
}
for lab,fn in sets.items():
    sub=[r for r in nat if fn(r)]
    for mark in (64,256,1024,4096): emit(lab,[r for r in sub if r['l_bin']==mark],mark)
    emit(lab,sub,'ALL (as sampled, MIX1 composition)')
# overall natural
for lab,fn in {
 '7B NATURAL_EOS all stages TRAIN': lambda r: r['model_id']=='main7b' and r['split']=='TRAIN',
 '7B NATURAL_EOS all stages SELECTION': lambda r: r['model_id']=='main7b' and r['split']=='SELECTION',
 '3B NATURAL_EOS (OPEN-DEV-3B rho .75) TRAIN': lambda r: r['model_id']=='external3b',
 '7B OPEN-DEV-LONG rho.75 TRAIN': lambda r: r['stage']=='OPEN-DEV-LONG' and r['split']=='TRAIN',
 '7B OPEN-DEV-LONG rho.92 SELECTION': lambda r: r['stage']=='OPEN-DEV-LONG' and r['split']=='SELECTION',
}.items():
    sub=[r for r in nat if fn(r)]
    for mark in (64,256,1024,4096): emit(lab,[r for r in sub if r['l_bin']==mark],mark)
    emit(lab,sub,'ALL')
# equal-weight mixture SCV for K01 (both): use pooled marks equal weights
sub=[r for r in nat if r['stage']=='CL-MIX1' and r['cell_id']=='K01']
ms={m:[r['s_ms']/1000 for r in sub if r['l_bin']==m] for m in (64,256,1024,4096)}
mean=sum(sum(v)/len(v) for v in ms.values())/4
m2=sum(sum(x*x for x in v)/len(v) for v in ms.values())/4
print('equal-weight mixture K01 both: E[S]',mean,'E[S2]',m2,'SCV',(m2-mean**2)/mean**2)
res['equal_weight_mix_K01_both']=dict(ES=mean,ES2=m2,SCV=(m2-mean**2)/mean**2)
sub=[r for r in nat if r['stage']=='CL-MIX1' and r['cell_id']=='K01' and r['split']=='TRAIN']
ms={m:[r['s_ms']/1000 for r in sub if r['l_bin']==m] for m in (64,256,1024,4096)}
mean=sum(sum(v)/len(v) for v in ms.values())/4
m2=sum(sum(x*x for x in v)/len(v) for v in ms.values())/4
print('equal-weight mixture K01 TRAIN: E[S]',mean,'E[S2]',m2,'SCV',(m2-mean**2)/mean**2)
res['equal_weight_mix_K01_train']=dict(ES=mean,ES2=m2,SCV=(m2-mean**2)/mean**2)
open('d1_scv.md','w').write('\n'.join(md)); json.dump(res,open('d1_scv.json','w'),indent=1)
print('\n'.join(md))
# S vs c_adm for K01 check: C_adm
print(collections.Counter(r['c_adm'] for r in nat if r['stage']=='CL-MIX1' and r['cell_id']=='K01'))
