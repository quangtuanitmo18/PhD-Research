# Pricing with the signed cost model's formulas (evidence cost_model.py, ov = 0, which reproduces pilot-2 collect within 0.5 %)
LCAP3 = 2.4228144171366797; RATE = 2.19
def open_run(rho, n, lcap=LCAP3): lam = rho*lcap; return (100/lam+15)+(1.1*n/lam+20)
def closed(spr, n): return 100*spr + 1.1*n*spr
r = {x: open_run(x, 2000) for x in (0.40, 0.75, 0.85)}
for k, v in r.items(): print(f"OPEN-DEV-3B rho {k}: {v:.0f} s/run = {v/60:.1f} min")
expand = 2*(r[0.40]+r[0.85]); split = expand - 2*r[0.75]
for name, s in (("expand (+0.40,+0.85, keep 0.75)", expand), ("split (0.40,0.85 replace 0.75)", split)):
    print(f"{name}: +{s/60:.1f} GPU-min = {s/3600:.3f} h = {s/3600*RATE:.2f} USD; DEV collect {43.6+s/3600:.2f}/56.7 h; rental {120.2+s/3600:.1f}/174.6 h, {263+s/3600*RATE:.1f}/382 USD")
# pilot check of the open formula against the measured OPEN-DEV-3B run (1000 target)
print("pilot OPEN-DEV-3B RHO075 predicted", round(open_run(0.75, 1000)), "s; measured warm+run 59.6+598.4 = 658 s")
# B2: one extra CAP-QUAL replicate per model, measured pilot-2 replicate wall times
q3 = (756.1+742.0)/2; q7 = (1172.9+1163.0)/2
print(f"CAP-QUAL rep: 3B {q3:.0f} s, 7B {q7:.0f} s; both {(q3+q7)/60:.1f} min = {(q3+q7)/3600*RATE:.2f} USD; plan-A1 0.9 h = {0.9*RATE:.2f} USD")
# B3: K16-3B 1000 -> 1500 per seed
for spr, lab in ((0.44, "cost model S3[16]"), (1800 and 749.05/1801, "CAP-QUAL measured")):
    add = 2*(closed(spr, 1500)-closed(spr, 1000)); print(f"K16-3B 1500/seed ({lab} {spr:.3f} s/req): +{add/60:.1f} GPU-min = {add/3600*RATE:.2f} USD")
# B3 D16 projection
for s in (0.90, 0.95, 0.976):
    k16 = 2*s*(1100-15); print(f"share {s}: K16-3B D16 = {k16:.0f}")
for open_share in (0.036, 0.1745, 0.272):
    print(f"OPEN-DEV-3B share {open_share}: D16 per 2200-attempt run = {open_share*2200:.0f}")
# R2.7 gaps
mu_open3 = 2.6286660508200543
for lab, lam in (("mean of 2 reps", LCAP3), ("rep1 seed 1101 only", 2.3936311840396467), ("rep2 only", 2.4519976502337126)):
    print(f"3B pilot gap vs {lab}: {abs(mu_open3-lam)/lam*100:.2f} %")
print("7B pilot pooled gap 1.08 %; K16 seed11 1.4966 vs 1.5254:", round(abs(1.4966-1.5254128)/1.5254128*100, 2), "%")
# projected DEV-3B pooled gap: K16 at lam (gap 0) + open at +8.5 %
for dk, do in ((2062, 160), (2080, 768), (2118, 1200)):
    print(f"projected pooled 3B gap (K16 D {dk} at gap g_cl, open D {do} at +8.5%): {do/(dk+do)*8.5:.1f} % + {dk/(dk+do):.2f} x g_cl")
