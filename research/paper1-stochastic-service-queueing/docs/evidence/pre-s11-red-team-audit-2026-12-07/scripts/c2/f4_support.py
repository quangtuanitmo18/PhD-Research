import json,collections,sys
rows=json.load(open(sys.argv[1]))
N_MIN=100
def short(r): return r.replace("nvidia-campaign-v4-pilot-","")
def sup(rs, key):
    cnt=collections.Counter(x[key] for x in rs)
    lvl=0 if key=="q" else 1
    while cnt.get(lvl,0)>=N_MIN: lvl+=1
    return (lvl-1 if key=="q" else lvl-1), cnt
nat=[x for x in rows if x["model"]=="main7b" and x["status"]=="COMPLETED" and x["gm"]=="NATURAL_EOS"]
def runs(pred): return [x for x in nat if pred(short(x["run_id"]))]
sets={
 "A: CL-MIX1 + OPEN-DEV (incl LONG) [Plan D train_kernel reading]": runs(lambda r: "CL-MIX1" in r or "OPEN-DEV" in r),
 "B: CL-MIX1 + OPEN-DEV excl LONG": runs(lambda r: "CL-MIX1" in r or ("OPEN-DEV" in r and "LONG" not in r)),
 "C: OPEN-DEV only incl LONG [*_rho_q train_rho]": runs(lambda r: "OPEN-DEV" in r),
 "D: OPEN-DEV excl LONG": runs(lambda r: "OPEN-DEV" in r and "LONG" not in r),
 "E: all main7b NATURAL_EOS TRAIN incl BURST": nat,
 "F: OPEN-DEV-RHO092 seed11 only": runs(lambda r: "OPEN-DEV-RHO092" in r),
}
for name,rs in sets.items():
    mq,cq=sup(rs,"q"); mc,cc=sup(rs,"c")
    print(f"{name}: n={len(rs)} max_supported_q_adm={mq} max_supported_c_adm={mc}")
    print("   q counts:", dict(sorted(cq.items())))
    print("   c counts:", dict(sorted(cc.items())))
# per-run q distribution
for r in sorted({x["run_id"] for x in nat}):
    qs=sorted(x["q"] for x in nat if x["run_id"]==r)
    n=len(qs); 
    print(short(r), "n",n,"q>0 frac %.3f"%(sum(q>0 for q in qs)/n),"max",qs[-1],"p50",qs[n//2],"p90",qs[int(.9*n)],"p99",qs[min(n-1,int(.99*n))])
