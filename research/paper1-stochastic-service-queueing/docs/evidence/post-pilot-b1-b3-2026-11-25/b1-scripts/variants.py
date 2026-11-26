"""Diagnostics (NOT the coded rule): (a) stratified marks in closed loop; (b) probe with 120 s pre-warm;
(c) coded rule with the existing config knobs window 480 s / subwindow 120 s."""
import json, math, random, statistics as st, sys, collections
from capsim import *
main = json.load(open('main.json'))
REPS = 1000
out = {}


def q(v, p):
    v = sorted(v); pos = p * (len(v) - 1); lo = math.floor(pos); hi = math.ceil(pos)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


par = world_params(1.0)
BYM = collections.defaultdict(list)
for r in POOL:
    BYM[r[1]].append(r)
# (a) stratified closed loop: marks cycle 32,128,256,512 in shuffled blocks of 4
for regime in ('i', 'ii'):
    mu = main['worlds']['A'][regime]['mu16']
    for n in (1600, 3200, 6400):
        tw = n / mu; rng = random.Random(f'strat|{regime}|{n}'); e = []
        for _ in range(REPS):
            ntot = int((30 + tw) * mu * 1.25) + 64
            rows = []
            while len(rows) < ntot:
                blk = [32, 128, 256, 512]; rng.shuffle(blk)
                rows += [BYM[m][rng.randrange(len(BYM[m]))] for m in blk]
            L, N = regime_marks(rows, regime, rng)
            o = simulate(None, L, N, par, closed_k=16, record=True)
            c = sum(1 for t in o['completion'] if 30 < t <= 30 + tw)
            e.append(c / tw / mu - 1)
        sd = st.pstdev(e)
        out[f'strat_{regime}_{n}'] = {'sd': sd, 'q95_abs': q([abs(x) for x in e], .95), 'n_req': n * (1.96 * sd / .02) ** 2}
        print('strat', regime, n, out[f'strat_{regime}_{n}'], flush=True)
# (b) pre-warm and (c) long window, single-probe pass probabilities
for regime in ('i', 'ii'):
    mu = main['worlds']['A'][regime]['mu16']
    for lab, kw in (('prewarm120', dict(prewarm=120.0)), ('window480', dict(window=480.0, subwindow=120.0))):
        for load in (0.85, 0.90, 0.95, 1.00, 1.05, 1.10):
            rng = random.Random(f'var|{lab}|{regime}|{load}'); k = 0
            for _ in range(REPS):
                k += single_probe_pass(par, regime, load * mu, rng, 4000, **kw).passed
            out[f'{lab}_{regime}_{load}'] = k / REPS
            print(lab, regime, load, k / REPS, flush=True)
    # coded search with window 480/120 (existing CalibrationConfig and runtime keys)
    cfg = CalibrationConfig(model_id='world', operator_cost_approved=True, window_seconds=480.0, subwindow_seconds=120.0)
    rng = random.Random(f'search480|{regime}'); lam = []
    for _ in range(REPS):
        rep = capacity_search(make_probe(par, regime, rng, 5000, window=480.0, subwindow=120.0), cfg)
        if rep.lambda_cap_hat is not None:
            lam.append(rep.lambda_cap_hat / mu)
    out[f'search480_{regime}'] = {'n': len(lam), 'p10': q(lam, .1), 'p50': q(lam, .5), 'p90': q(lam, .9), 'mean': st.mean(lam),
                                  'p_gt_1': sum(x > 1 for x in lam) / len(lam)}
    print('search480', regime, out[f'search480_{regime}'], flush=True)
json.dump(out, open('variants.json', 'w'), indent=1)
