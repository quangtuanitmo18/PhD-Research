"""Which world scale reproduces the pilot's six CAP-CAL probe outcomes (exact sequence and seed-101 arrivals)?"""
import json, math, random
from capsim import *
u = random.Random(101)
expo = [-math.log(1.0 - u.random()) for _ in range(5000)]
L = [r[0] for r in CAPCAL_SEQ]; N = [r[2] for r in CAPCAL_SEQ]
pilot = {1.75: (True, [0, 0, 0, 0]), 3.5: (True, [3.37, 2.97, 0.07, 1.4]), 5.25: (False, [25.9, 68.57, 113.47, 161.6]),
         4.375: (False, [14.23, 33.17, 46.87, 66.47]), 3.9375: (False, [8.03, 17.37, 16.57, 20.4]),
         3.71875: (True, [6.1, 10.17, 2.8, 3.13])}
pilot_slope = {1.75: 0.0, 3.5: -0.0293, 5.25: 1.5067, 4.375: 0.568, 3.9375: 0.121, 3.71875: -0.0542}
rows = []
for k in range(0, 31):
    sc = 0.88 + 0.01 * k
    par = world_params(sc)
    mu = mu16(par, 'i', 100000, seed=0)
    p = WorldProbe(par, L, N, expo)
    r0 = p.measure_closed_loop_r0()
    match = 0; sse = 0.0; det = {}
    for r, (pp, pq) in pilot.items():
        ev = evaluate_probe_pass(p.observe(r))
        match += ev.passed == pp
        sse += (ev.queue_slope_per_s - pilot_slope[r]) ** 2
        det[r] = (ev.passed, round(ev.queue_slope_per_s, 3))
    rep = capacity_search(WorldProbe(par, L, N, expo), CFG)
    rows.append(dict(scale=sc, mu16=mu, r0=r0, lam_hat=rep.lambda_cap_hat, outcomes_matched=match, slope_sse=sse, detail={str(k): v for k, v in det.items()}))
    print(round(sc, 2), 'mu', round(mu, 3), 'r0', round(r0, 3), 'lam', round(rep.lambda_cap_hat, 4), 'match', match, 'sse', round(sse, 4), det)
json.dump(rows, open('scan.json', 'w'), indent=1)
