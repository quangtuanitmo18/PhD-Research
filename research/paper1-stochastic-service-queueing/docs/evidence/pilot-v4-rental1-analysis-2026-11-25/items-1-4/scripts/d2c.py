import pickle, json
from common import *
occ=pickle.load(open('occ.pkl','rb'))
SPL={r['run_id']:r['split'] for r in pickle.load(open('rows.pkl','rb'))['rows']}
md=['| run | split | k | N completed | X client = N/(last completion - first send) | X trace = N/window | mean running (time-avg) | share of time at c=k | mu_hat-set contribution: D_k/tau_k |','|---|---|---|---|---|---|---|---|---|']
for rid,v in sorted(occ.items()):
    st=v['meta'].get('stage')
    if st!='CL-MIX1': continue
    d=load_obs(rid); o=d['observations']
    k=int(v['meta']['cell_id'][1:])
    t0=min(x['client_send_ns'] for x in o); t1=max(x['completion_ns'] for x in o)
    N=len(o); Xc=N/((t1-t0)/1e9); Xt=N/v['window_s']
    dk,tk=v['counts'][k]
    md.append(f"| {short(rid).replace('-NATURAL_EOS','')} | {SPL[rid]}{' (descriptive only)' if SPL[rid]!='TRAIN' else ''} | {k} | {N} | {Xc:.4f} | {Xt:.4f} | {v['mean_running']:.2f} | {tk/v['window_s']:.3f} | {dk}/{tk:.2f} = {dk/tk if tk else float('nan'):.3f} |")
open('d2_X.md','w').write('\n'.join(md)); print('\n'.join(md))
