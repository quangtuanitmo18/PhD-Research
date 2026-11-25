"""B1 main: true mu(16), single-probe pass probabilities, bisection outcome distribution."""
import json, math, random, statistics as st, sys, collections
from capsim import *

REPS_PASS = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
REPS_SEARCH = int(sys.argv[2]) if len(sys.argv) > 2 else 2000
LOADS = [0.80, 0.85, 0.90, 0.95, 1.00, 1.025, 1.05, 1.075, 1.10, 1.15, 1.20, 1.25]
N_SEQ = 1600


def q(v, p):
    v = sorted(v); pos = p * (len(v) - 1); lo = math.floor(pos); hi = math.ceil(pos)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


def wilson(k, n, z=1.96):
    p = k / n; d = 1 + z * z / n; c = (p + z * z / (2 * n)) / d; h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [c - h, c + h]


out = {'reps_pass': REPS_PASS, 'reps_search': REPS_SEARCH, 'worlds': {}}
for w, sc in WORLDS.items():
    par = world_params(sc)
    W = out['worlds'][w] = {'scale': sc, 'params': par.as_dict()}
    for regime in ('i', 'ii'):
        n_mu = 200000 if regime == 'i' else 100000
        mus = [mu16(par, regime, n_mu, seed=s) for s in range(3)]
        mu = st.mean(mus)
        R = W[regime] = {'mu16': mu, 'mu16_seeds': mus}
        # mean S at K=16 and E[N]
        rng = random.Random(f'EN|{regime}')
        L, N = draw_seq(rng, 50000, regime)
        R['E_N'] = st.mean(N)
        # single-probe pass probability
        tab = {}
        for load in LOADS:
            rng = random.Random(f'pass|{w}|{regime}|{load}')
            k = 0; reasons = collections.Counter(); slopes = []
            for _ in range(REPS_PASS):
                ev = single_probe_pass(par, regime, load * mu, rng, N_SEQ)
                k += ev.passed
                reasons.update(ev.reasons)
                slopes.append(ev.queue_slope_per_s)
            tab[str(load)] = {'load': load, 'rate': load * mu, 'p_pass': k / REPS_PASS, 'ci95': wilson(k, REPS_PASS),
                              'reasons': dict(reasons), 'slope_median': q(slopes, .5),
                              'slope_threshold': 0.01 * load * mu}
            print(w, regime, load, round(k / REPS_PASS, 3), dict(reasons), flush=True)
        R['pass_table'] = tab
        # full capacity_search
        rng = random.Random(f'search|{w}|{regime}')
        lam, r0s, ratio_r0, unresolved, nprobe = [], [], [], 0, []
        grid = collections.Counter()
        for _ in range(REPS_SEARCH):
            p = make_probe(par, regime, rng, N_SEQ)
            rep = capacity_search(p, CFG)
            r0s.append(rep.initial_r0 / mu)
            nprobe.append(rep.probe_count)
            if rep.lambda_cap_hat is None:
                unresolved += 1; continue
            lam.append(rep.lambda_cap_hat / mu)
            ratio_r0.append(rep.lambda_cap_hat / rep.initial_r0)
            grid[round(16 * rep.lambda_cap_hat / rep.initial_r0) / 16] += 1
        S = R['search'] = {
            'n': REPS_SEARCH, 'unresolved': unresolved,
            'lam_over_mu': {'p10': q(lam, .1), 'p50': q(lam, .5), 'p90': q(lam, .9), 'mean': st.mean(lam),
                            'min': min(lam), 'max': max(lam), 'p_gt_1': sum(x > 1 for x in lam) / len(lam),
                            'p_ge_1.03': sum(x >= 1.03 for x in lam) / len(lam),
                            'p_ge_1.043': sum(x >= 1.043 for x in lam) / len(lam),
                            'p_ge_1.05': sum(x >= 1.05 for x in lam) / len(lam),
                            'p_lt_0.95': sum(x < 0.95 for x in lam) / len(lam)},
            'r0_over_mu': {'p10': q(r0s, .1), 'p50': q(r0s, .5), 'p90': q(r0s, .9), 'mean': st.mean(r0s)},
            'lam_over_r0_grid': {str(k): v / len(lam) for k, v in sorted(grid.items())},
            'probe_count': dict(collections.Counter(nprobe)),
            'p_lam_ge_pilot_3.71875': sum(x * mu >= 3.71875 - 1e-9 for x in lam) / len(lam),
        }
        print(w, regime, 'mu', round(mu, 4), 'EN', round(R['E_N'], 1), json.dumps(S)[:600], flush=True)
json.dump(out, open('main.json', 'w'), indent=1)
