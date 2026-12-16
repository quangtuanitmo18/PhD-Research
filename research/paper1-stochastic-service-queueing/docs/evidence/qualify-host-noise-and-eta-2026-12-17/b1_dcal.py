import json,sys,statistics as st,math
S=sys.argv[1]
for m in ("external3b","main7b"):
    A=json.load(open(f"{S}/p2/qualification/deadline-cal-{m}.json")); B=json.load(open(f"{S}/r1/qualification/deadline-cal-{m}.json"))
    a=A['engine_total_ms']; b=B['engine_total_ms']
    print(m,"seeds",A['seed'],B['seed'],"n",len(a),len(b),"source_sha same",A['source_sha256']==B['source_sha256'])
    for name,x in (("p2",a),("r1",b)):
        w=[st.mean(x[i:i+64]) for i in range(0,len(x)-63,64)]
        print("  ",name,"median %.1f p99 %.1f"%(st.median(x),sorted(x)[int(.99*len(x))]),"window64 means ms:",[round(v) for v in w],"cv %.4f"%(st.stdev(w)/st.mean(w)))
    n=min(len(a),len(b)); 
    lr=[math.log(a[i]/b[i]) for i in range(n)]
    print("   per-index corr of log values:", round(st.correlation([math.log(v) for v in a[:n]],[math.log(v) for v in b[:n]]),3), "median log p2/r1 %.4f"%st.median(lr))
