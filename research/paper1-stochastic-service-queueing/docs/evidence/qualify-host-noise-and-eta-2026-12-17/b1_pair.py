import json,sys,statistics as st,math,os
H=os.path.expanduser("~/paper1-results")
def lat(pod,run):
    d=json.load(open(f"{H}/nvidia-campaign-v4-pilot-{pod}/analysis-extract-001/runs/{run}/observations.json"))
    return {x['request_index']:(x['completion_ns']-x['send_start_ns'])/1e6 for x in d['observations'] if x.get('completed') and x.get('completion_ns') and x.get('send_start_ns')}
runs=["nvidia-campaign-v4-pilot-external3b-OPEN-DEV-3B-RHO075-NATURAL_EOS-seed11"]+[f"nvidia-campaign-v4-pilot-main7b-{s}" for s in ("CL-MIX1-K04-NATURAL_EOS-seed11","CL-MIX1-K04-NATURAL_EOS-seed47","CL-MIX1-K01-NATURAL_EOS-seed11","CL-MIX1-K16-NATURAL_EOS-seed11","OPEN-DEV-RHO075-NATURAL_EOS-seed11","OPEN-DEV-RHO040-NATURAL_EOS-seed11")]
for run in runs:
    a=lat("pilot2",run); b=lat("rental1",run)
    idx=sorted(set(a)&set(b))
    ratios=[math.log(a[i]/b[i]) for i in idx]
    print(run.replace("nvidia-campaign-v4-pilot-",""),"n=",len(idx),"median log ratio p2/r1 %.4f"%st.median(ratios),"sd per-request %.3f"%st.stdev(ratios))
    w=64; wl=[]
    for k in range(0,len(idx)-w+1,w):
        ii=idx[k:k+w]; wl.append(math.log(st.mean(a[i] for i in ii)/st.mean(b[i] for i in ii)))
    print("    window(64) log mean-latency ratio p2/r1:",[round(x,3) for x in wl],"sd %.4f"%(st.stdev(wl) if len(wl)>1 else float('nan')))
