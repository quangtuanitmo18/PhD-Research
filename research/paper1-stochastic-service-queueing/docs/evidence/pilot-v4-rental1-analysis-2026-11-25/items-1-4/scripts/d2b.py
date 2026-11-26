import pickle, json, collections, math
from common import *
from analysis.main.service_rate import estimate_mu
occ=pickle.load(open('occ.pkl','rb'))
SPL={r['run_id']:r['split'] for r in pickle.load(open('rows.pkl','rb'))['rows']}
LAM={'main7b':3.71875,'external3b':6.041666666666667}
def sets():
    A={'main7b':[],'external3b':[]}; B={'main7b':[],'external3b':[]}
    for rid,v in occ.items():
        m=v['meta']; 
        if SPL.get(rid)!='TRAIN' or v.get('err'): continue
        base=m['stage'].removesuffix('-3B')
        entry={'run_id':rid,'split':'TRAIN','counts':v['counts']}
        model=m['model_id']
        if base in ('CL-MIX1','OPEN-DEV'): A[model].append(entry)
        if m.get('stage') and v['meta'].get('stage') and base in ('CL-MIX1','OPEN-DEV','OPEN-DEV-LONG','PILOT-E6'): B[model].append(entry)
    return A,B
A,B=sets()
res={}; md=[]
for label,S in (('A (diagnostics set: TRAIN, stages CL-MIX1+OPEN-DEV)',A),('B (all TRAIN NATURAL_EOS runs: A + OPEN-DEV-LONG rho .75 + PILOT-E6 burst .75)',B)):
    for model in ('main7b','external3b'):
        runs_=S[model]
        est=estimate_mu(runs_,16,lambda_cap_rps=LAM[model])
        p=est.to_payload()
        res[(label[0],model)]=p
        md.append(f"\n**Set {label} — {model}** — runs: {', '.join(short(r['run_id']) for r in runs_)}\n")
        md.append('| c | D_c | tau_c (s) | raw mu (1/s) | isotonic mu (1/s) | 1/sqrt(D_c) | runs with D_c>0: (D) |')
        md.append('|---|---|---|---|---|---|---|')
        for l in p['levels']:
            c=l['c']
            src=[f"{short(r['run_id']).replace('-NATURAL_EOS','').replace('main7b-','').replace('external3b-','').replace('-seed11','')}:{r['counts'][c][0]}" for r in runs_ if r['counts'][c][0]>0]
            md.append(f"| {c} | {l['completions']} | {l['time_s']:.2f} | {l['raw']:.3f} | {l['isotonic']:.3f} | {l['rel_se']:.3f} | {'; '.join(src)} |")
        top_raw=p['levels'][-1]['raw']; top_iso=p['levels'][-1]['isotonic']
        md.append(f"\nmu(16): raw {top_raw:.4f}, isotonic {top_iso:.4f}; lambda_cap_hat {LAM[model]:.5f}; gap(raw top, as the code computes) = {abs(top_raw-LAM[model])/LAM[model]:.4f} ({'below' if top_raw<LAM[model] else 'above'}); gap(iso) = {abs(top_iso-LAM[model])/LAM[model]:.4f} ({'below' if top_iso<LAM[model] else 'above'}); status {p['status']}: {p['reason']}\n")
open('d2_mu.md','w').write('\n'.join(md)); print('\n'.join(md))
json.dump({f'{k[0]}/{k[1]}':v for k,v in res.items()},open('d2_mu.json','w'),default=str)
# E3 loads
md=['| rho_nom | lambda (7B) = rho*3.71875 | /mu(16) raw A | /mu(16) iso A | /mu(16) raw B | /mu(16) iso B | lambda (3B)=rho*6.04167 | /mu(16) raw 3B | /mu(16) iso 3B |','|---|---|---|---|---|---|---|---|---|']
def top(set_,model,key):
    p=estimate_mu(set_[model],16,lambda_cap_rps=LAM[model]).to_payload()['levels'][-1]; return p[key]
for rho in (0.20,0.40,0.60,0.75,0.85,0.92):
    l7=rho*LAM['main7b']; l3=rho*LAM['external3b']
    md.append(f"| {rho:.2f} | {l7:.4f} | {l7/top(A,'main7b','raw'):.3f} | {l7/top(A,'main7b','isotonic'):.3f} | {l7/top(B,'main7b','raw'):.3f} | {l7/top(B,'main7b','isotonic'):.3f} | {l3:.4f} | {l3/top(A,'external3b','raw'):.3f} | {l3/top(A,'external3b','isotonic'):.3f} |")
open('d2_e3.md','w').write('\n'.join(md)); print('\n'.join(md))
