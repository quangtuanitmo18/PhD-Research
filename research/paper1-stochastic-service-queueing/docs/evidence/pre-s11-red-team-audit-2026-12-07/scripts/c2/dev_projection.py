import json,collections,sys,math
rows=json.load(open(sys.argv[1]))
nat=[x for x in rows if x["model"]=="main7b" and x["status"]=="COMPLETED" and x["gm"]=="NATURAL_EOS"]
def dist(sub):
    rs=[x for x in nat if sub in x["run_id"]]; n=len(rs); c=collections.Counter(x["q"] for x in rs); return n,c
def clopper_upper(k,n,a=0.05):
    # one-sided 95% upper bound by bisection on binomial cdf
    lo,hi=0.0,1.0
    for _ in range(60):
        p=(lo+hi)/2; cdf=sum(math.exp(math.lgamma(n+1)-math.lgamma(i+1)-math.lgamma(n-i+1)+i*math.log(p)+(n-i)*math.log1p(-p)) for i in range(k+1))
        if cdf>a: lo=p
        else: hi=p
    return hi
n92,c92=dist("OPEN-DEV-RHO092-NATURAL_EOS-seed11")
nL,cL=dist("OPEN-DEV-LONG-RHO075")
n75,c75=dist("OPEN-DEV-RHO075-NATURAL_EOS-seed11")
print("RHO092 seed11 n",n92,dict(sorted(c92.items())))
print("LONG RHO075 n",nL,dict(sorted(cL.items())))
print("RHO075 seed11 n",n75,dict(sorted(c75.items())))
DEV=4000
print("\nlevel | 0.92 central | 0.92 95%-upper | 0.75(LONG) central | 0.75 95%-upper | pooled central | pooled upper")
pc_prev=True; sup_c=None; sup_u=None
for q in range(0,16):
    k=c92.get(q,0); cen=DEV*k/n92; up=DEV*clopper_upper(k,n92)
    kl=cL.get(q,0); cenl=DEV*kl/nL; upl=DEV*clopper_upper(kl,nL)
    pc=cen+cenl; pu=up+upl
    print(f"{q:2d} | {cen:7.0f} | {up:7.0f} | {cenl:7.0f} | {upl:7.0f} | {pc:7.0f} | {pu:7.0f}")
    if sup_c is None and pc<100: sup_c=q-1
    if sup_u is None and pu<100: sup_u=q-1
print("F4 projection (pooled 0.92 + 0.75, q=0 also gets RHO040 and CL-MIX1 rows): central", sup_c, " upper", sup_u)
# 0.92 only
s=None;u=None
for q in range(0,16):
    if s is None and DEV*c92.get(q,0)/n92<100: s=q-1
    if u is None and DEV*clopper_upper(c92.get(q,0),n92)<100: u=q-1
print("0.92-only projection: central",s,"upper",u)
