import json, math, sys
from analysis.main.uncertainty import student_t_quantile
d = json.load(open(sys.argv[1] + "/c1_mean_pres.json"))["main"]
t2, t6, t8 = (student_t_quantile(0.975, k) for k in (2, 6, 8))
print("family | key | pilot pooled hw (q=3,t2) | pilot strat-proxy hw (z, block SE) | inflation | design9 pooled hw | design9 strat hw | design9 per-seed hw (3 clusters,t2) | max |load ratio-1|")
for f, o in d.items():
    for k in ("raw", "smeared"):
        x = o[k]; lo, hi = x["ci95"]; hw_pool = (hi - lo) / 2
        se = list(x["within_run_se_by_load"].values())
        hw_str = 1.959964 * math.sqrt(sum(s * s for s in se)) / 3
        d9 = x["design9"]; sw = d9["sw_per_run_500rows"]
        hw_seed = t2 * math.sqrt(sw * sw / 3 / 3)
        dev = max(abs(v - 1) for v in x["ratio_by_load"].values())
        print(f"{f} | {k} | {hw_pool:.4f} | {hw_str:.4f} | {hw_pool/hw_str:.1f}x | {d9['pooled_hw']:.4f} | {d9['stratified_hw']:.4f} | {hw_seed:.4f} | {dev:.3f}")
