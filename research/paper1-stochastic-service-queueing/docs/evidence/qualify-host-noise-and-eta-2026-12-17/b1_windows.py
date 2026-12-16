import json,sys,statistics as st,math
S=sys.argv[1]; home=sys.argv[2]
def load(p):
    d=json.load(open(p)); o=[x for x in d['observations'] if x.get('completed')]
    return d,o
def windows(o,w=64,skip=0):
    c=sorted(x['completion_ns'] for x in o)[skip:]
    out=[]
    for i in range(0,len(c)-w+1,w): out.append((c[i+w-1]-c[i])/1e9 if i else (c[w-1]-c[0])/1e9)
    return out
def desc(a): 
    a=sorted(a); return "n=%d min=%.2f med=%.2f max=%.2f cv=%.3f"%(len(a),a[0],st.median(a),a[-1],st.stdev(a)/st.mean(a))
print("== capacity-cl K=16, completion-window (64 completions) durations s, p2")
for m in ("external3b","main7b"):
    for r in ("rep1","rep2"):
        d,o=load(f"{S}/p2/capcl/{m}/{r}/observations.json")
        w=windows(o,64,skip=100)  # skip first 100 completions (ramp)
        print(m,r,desc(w)); print("   ",[round(x,1) for x in w])
