import math, os, time, sys
from analysis.main.probability_scores import DistributionSpec, crps_mixture_many
def main():
    K=513; N=int(sys.argv[1]) if len(sys.argv)>1 else 16
    tasks=[]
    for i in range(N):
        comps=tuple(DistributionSpec(kind="lognormal",parameters=(-2.0+0.004*j+0.01*i,0.08)) for j in range(K))
        w=[math.exp(-0.01*j) for j in range(K)]; s=sum(w)
        tasks.append((comps,tuple(x/s for x in w),0.5+0.05*i))
    t=time.perf_counter(); ser=crps_mixture_many(tasks,workers=1); ts=time.perf_counter()-t
    print(f"serial {N} rows: {ts:.1f}s ({ts/N:.2f}s/row)",flush=True)
    for w in (4,8,10):
        t=time.perf_counter(); par=crps_mixture_many(tasks,workers=w); tp=time.perf_counter()-t
        print(f"workers={w}: {tp:.1f}s speedup {ts/tp:.2f}x identical={par==ser}",flush=True)
    print("cpu_count",os.cpu_count())
if __name__ == "__main__":
    main()
