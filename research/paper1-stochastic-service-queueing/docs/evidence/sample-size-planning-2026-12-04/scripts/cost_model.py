"""Revision 2 (reviewer ruling 2026-12-04): K01 TRAIN 11, 29 x 1 000 + SELECTION 47 x 800; K16 TRAIN 11, 29 x 10 000, SELECTION 47, 61 x 1 000.
Bottom-up time/cost model for the Paper 1 main campaign, calibrated on pilot-2 per-run wall times.
Planning arithmetic only; reads PILOT_ONLY timing, fits nothing frozen."""
import json, sys
LCAP = {'7b': 1.5254128320078224, '3b': 2.4228144171366797}
ATT = 1.1          # attempts per planned completion (pilot: 220 for 200, 5500 for 5000)
WARM_N = 100       # warmup requests per run (rule W-e warmup_min)
# closed-loop seconds per request at concurrency c, measured in pilot 2 (measurement phase)
S7 = {1: 7.65, 2: 3.90, 4: 2.02, 8: 1.14, 12: 0.85, 16: 0.70}
S3 = {1: 5.83, 2: 2.97, 4: 1.54, 8: 0.80, 16: 0.44}
E1 = {'P02': 0.38, 'P03': 1.66, 'P04': 2.97, 'P05': 12.1}
def open_run(model, rho, n, ov):
    lam = rho * LCAP[model]
    return (WARM_N / lam + 15) + (ATT * n / lam + 20) + ov
def closed_run(spr, n, ov):
    return WARM_N * spr + ATT * n * spr + ov
def table(ov, design):
    rows = []
    for (stage, kind, model, par, seeds, n) in design:
        for _ in range(seeds):
            if kind == 'open':
                t = open_run(model, par, n, ov)
            elif kind == 'closed':
                t = closed_run((S7 if model == '7b' else S3)[par], n, ov)
            else:
                t = closed_run(E1[par], n, ov)
            rows.append((stage, t, n))
    return rows
# pilot-2 run table (26 runs) to calibrate per-run overhead ov
pilot = [
 ('E1','e1','7b','P02',2,200),('E1','e1','7b','P03',2,200),('E1','e1','7b','P04',2,200),('E1','e1','7b','P05',2,100),
 ('CL','closed','7b',1,2,200),('CL','closed','7b',4,2,200),('CL','closed','7b',16,2,200),
 ('OD','open','7b',0.40,2,200),('OD','open','7b',0.75,2,200),('OD','open','7b',0.92,1,200),('OD','open','7b',0.92,1,500),
 ('LONG','open','7b',0.75,1,5000),('LONG','open','7b',0.92,1,5000),('NOS','open','7b',0.92,1,1000),
 ('E6','open','7b',0.75,1,1000),('3B','closed','3b',4,1,200),('3B','open','3b',0.75,1,1000)]
for ov in (0, 20, 40):
    print('pilot-2 predicted collect s, ov', ov, round(sum(t for _, t, _ in table(ov, pilot))), 'measured 29411')
OV = float(sys.argv[1]) if len(sys.argv) > 1 else 20.0
main = [
 ('E1-min','e1','7b','P02',1,500),('E1-min','e1','7b','P03',1,500),('E1-min','e1','7b','P04',1,500),('E1-min','e1','7b','P05',1,250),
 ('CL-MIX1 K01 (S1 rev 2)','closed','7b',1,2,1000),('CL-MIX1 K01 (S1 rev 2)','closed','7b',1,1,800),
 ('CL-MIX1 K02-K12','closed','7b',2,4,1000),('CL-MIX1 K02-K12','closed','7b',4,4,1000),('CL-MIX1 K02-K12','closed','7b',8,4,1000),('CL-MIX1 K02-K12','closed','7b',12,4,1000),
 ('CL-MIX1 K16 (S5 rev 2)','closed','7b',16,2,10000),('CL-MIX1 K16 (S5 rev 2)','closed','7b',16,2,1000),
 ('OPEN-DEV','open','7b',0.40,5,2000),('OPEN-DEV','open','7b',0.75,5,2000),('OPEN-DEV','open','7b',0.92,5,2000),
 ('CL-MIX1-3B','closed','3b',1,2,1000),('CL-MIX1-3B','closed','3b',2,2,1000),('CL-MIX1-3B','closed','3b',4,2,1000),('CL-MIX1-3B','closed','3b',8,2,1000),('CL-MIX1-3B','closed','3b',16,2,1000),
 ('OPEN-DEV-3B','open','3b',0.75,2,2000),
 ('E3 0.20-0.60 (S2)','open','7b',0.20,6,1000),('E3 0.20-0.60 (S2)','open','7b',0.40,6,1000),('E3 0.20-0.60 (S2)','open','7b',0.60,6,1000),
 ('E3 0.75 (S3)','open','7b',0.75,6,5000),
 ('E3 0.85/0.92 (S4)','open','7b',0.85,8,10333),('E3 0.85/0.92 (S4)','open','7b',0.92,8,10333),
 ('E5 3B','open','3b',0.40,6,2000),('E5 3B','open','3b',0.85,6,2000),
 ('E6 burst','open','7b',0.75,6,2000),
 ('S6 closing cap','closed','7b',16,2,1636),('S6 closing cap','closed','3b',16,2,1636)]
rows = table(OV, main)
agg = {}
for st, t, n in rows:
    a = agg.setdefault(st, [0, 0, 0]); a[0] += 1; a[1] += t; a[2] += n
tot_t = sum(a[1] for a in agg.values()); tot_n = sum(a[2] for a in agg.values()); tot_r = sum(a[0] for a in agg.values())
print(f"\nper-run overhead {OV} s")
for st, (r, t, n) in agg.items():
    print(f"{st:22s} runs {r:3d} completions {n:7d} hours {t/3600:6.2f}")
print(f"{'collect total':22s} runs {tot_r:3d} completions {tot_n:7d} hours {tot_t/3600:6.2f}")
json.dump({k: v for k, v in agg.items()}, open(sys.argv[2] if len(sys.argv) > 2 else '/dev/null', 'w'))
