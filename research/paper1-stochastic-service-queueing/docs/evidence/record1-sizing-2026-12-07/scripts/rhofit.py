"""Which effective load makes the world's low-c shares at nominal 0.40 match pilot 2 (seeds 11, 47; 440 rows)?"""
import sys, collections, statistics as st
REC = sys.argv[1]
src = open(sys.argv[0].replace("rhofit.py", "cadm_world.py")).read().split("import os\nRHO_NEW")[0]
sys.argv = ["cadm_world.py", REC, "/dev/null", "1", "base"]; g = {"__name__": "w"}; exec(compile(src, "w", "exec"), g)
for rho in (0.40, 0.42, 0.434, 0.45, 0.47):
    a = collections.Counter(); R = 2000
    for r in range(R):
        for sd in (11, 47):
            c = g["counts"](rho, 2000, ("fit", rho, sd, r)); c[1] -= 1; a += c
    tot = 2 * 2000 * R
    print(f"rho {rho}: per 440 rows c1 {440*a[1]/tot:.2f} c<=2 {440*(a[1]+a[2])/tot:.2f} c<=4 {440*sum(a[L] for L in range(1,5))/tot:.1f} mean c {sum(L*v for L,v in a.items())/sum(a.values()):.2f}", flush=True)
print("observed: c1 1, c<=2 15, c<=4 101, mean c 6.27")
