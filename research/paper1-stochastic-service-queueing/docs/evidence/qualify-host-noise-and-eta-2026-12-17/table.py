import math
c01 = lambda x: math.ceil(round(x * 10, 6)) / 10
c01usd = lambda x: math.ceil(round(x * 10, 6)) / 10
R2 = 15274.603073816761 / 29329.6  # pilot-2 probe variable / main collect elapsed (round 25 (ii))
F = 1200 / 3600
rows = {  # name: (table cap h, collect expected h, W+D h (pilot-2 prior, pilot-2 lambda), ETA(iii) upper h or None)
    "DEV": (56.0, 37.33, 10.515, 113143.7 / 3600),
    "DEV-3B": (19.3, 12.82, 1.692, 33730.2 / 3600),
    "FINAL": (101.6, 67.7, 3.770, 359899.1 / 3600),
    "top-up (pre-auth. max)": (6.0, 4.0, 3.147, 50078.2 / 3600),
    "replacement": (10.0, 6.63, 0.540, 35675.0 / 3600),
}
for n, (cap, E, WD, e3) in rows.items():
    e1 = F + 1.5 * (E - WD)
    e2 = F + 1.5 * R2 * E
    lim = 0.70 * cap - WD
    ceil_ = c01((1.25 * e1 + WD) / 0.70)
    print(f"{n}: cap {cap} E {E} WD {WD} limit {lim:.2f} | ETA i {e1:.2f} ii {e2:.2f} iii {e3:.2f} | ratio i {e1/lim:.2f} ii {e2/lim:.2f} iii {e3/lim:.2f}")
    for lab, e in (("i", e1), ("ii", e2), ("iii", e3), ("none(0)", 0.0)):
        f = 1.02 * (e + WD) / 0.70
        newcap = max(cap, c01(f))
        print(f"    C.1 with ETA {lab}: formula {f:.3f} -> cap {newcap}  {'OK' if newcap <= ceil_ else 'ABOVE'} (ceiling {ceil_}); share at cap {(e+WD)/newcap:.3f}")
    print(f"    ceiling {ceil_} h = {ceil_*3600:.0f} s, USD {c01usd(ceil_*2.19)}; share of (ETA i + WD) at ceiling {(e1+WD)/ceil_:.3f}; L6 code share now (ETA 0 for no-estimate) {WD/cap:.3f}")
print("R2", R2)
