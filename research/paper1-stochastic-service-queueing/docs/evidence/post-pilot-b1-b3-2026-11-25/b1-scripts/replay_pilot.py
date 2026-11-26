"""Replay the pilot main7b CAP-CAL exactly (seed-101 arrivals, pool order) in worlds A/B/C."""
import json, math, random, sys
from capsim import *

out = {}
u = random.Random(101)
expo = [-math.log(1.0 - u.random()) for _ in range(5000)]
L = [r[0] for r in CAPCAL_SEQ]; N = [r[2] for r in CAPCAL_SEQ]
pilot = {1.75: [0, 0, 0, 0], 3.5: [3.37, 2.97, 0.07, 1.4], 5.25: [25.9, 68.57, 113.47, 161.6],
         4.375: [14.23, 33.17, 46.87, 66.47], 3.9375: [8.03, 17.37, 16.57, 20.4], 3.71875: [6.1, 10.17, 2.8, 3.13]}
for w, sc in WORLDS.items():
    par = world_params(sc)
    p = WorldProbe(par, L, N, expo)
    rep = capacity_search(p, CFG)
    rows = []
    for ev in rep.probes:
        o = ev.observation
        rows.append(dict(rate=ev.rate_rps, passed=ev.passed, reasons=list(ev.reasons), slope=ev.queue_slope_per_s,
                         q=[round(x, 2) for x in o.window_mean_q], n=o.attempted_requests))
    # fixed-rate replay at the pilot rates too (whatever path the world took)
    fixed = {}
    for r in pilot:
        ev = evaluate_probe_pass(p.observe(r))
        fixed[r] = dict(passed=ev.passed, reasons=list(ev.reasons), slope=round(ev.queue_slope_per_s, 4),
                        q=[round(x, 2) for x in ev.observation.window_mean_q], n=ev.observation.attempted_requests)
    out[w] = dict(r0=rep.initial_r0, lam_hat=rep.lambda_cap_hat, bracket=rep.bracket, probes=rows, fixed_rate=fixed)
    print(w, 'r0', round(rep.initial_r0, 4), 'lam_hat', rep.lambda_cap_hat, rep.bracket)
    for r in rows: print('   ', round(r['rate'], 4), r['passed'], r['reasons'], round(r['slope'], 3), r['q'], r['n'])
    for r, v in fixed.items(): print('   fixed', r, v, 'pilot q', pilot[r])
json.dump(out, open('replay_pilot.json', 'w'), indent=1)
