"""Item 6: precision of a closed-loop k = 16 estimate of mu(16), world A (and C), regimes i / ii."""
import json, math, random, statistics as st, sys
from capsim import *
REPS = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
NS = [400, 800, 1200, 1600, 2400, 3200, 4800, 6400]
WARM = 30.0
main = json.load(open('main.json'))


def q(v, p):
    v = sorted(v); pos = p * (len(v) - 1); lo = math.floor(pos); hi = math.ceil(pos)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


out = {}
for w in ('A', 'C'):
    par = world_params(WORLDS[w])
    for regime in ('i', 'ii'):
        mu = main['worlds'][w][regime]['mu16']
        res = {}
        for n in NS:
            tw = n / mu
            rng = random.Random(f'cl|{w}|{regime}|{n}')
            ea, eb = [], []
            for _ in range(REPS):
                ntot = int((WARM + tw) * mu * 1.25) + 64
                L, N = draw_seq(rng, ntot, regime)
                o = simulate(None, L, N, par, closed_k=16, record=True)
                comp = o['completion']
                assert max(o['arrival']) > WARM + tw
                c = sum(1 for t in comp if WARM < t <= WARM + tw)
                ea.append(c / tw / mu - 1.0)
                # D16/tau16 restricted to the same span is not available from counts; use whole-run counts
                d, t = o['counts'][16]
                eb.append(d / t / mu - 1.0)
            def summ(e):
                sd = st.pstdev(e)
                return {'bias': st.mean(e), 'sd': sd, 'q95_abs': q([abs(x) for x in e], .95),
                        'p_within_2pct': sum(abs(x) <= 0.02 for x in e) / len(e),
                        'n_req_for_2pct_by_sd': n * (1.96 * sd / 0.02) ** 2}
            res[str(n)] = {'window_s': tw, 'minutes_incl_30s_warmup': (WARM + tw) / 60,
                           'window_throughput': summ(ea), 'D16_over_tau16_wholerun': summ(eb)}
            r = res[str(n)]
            print(w, regime, n, 'min', round(r['minutes_incl_30s_warmup'], 1),
                  'X: sd', round(r['window_throughput']['sd'], 4), 'q95', round(r['window_throughput']['q95_abs'], 4),
                  'P', r['window_throughput']['p_within_2pct'], 'nreq', round(r['window_throughput']['n_req_for_2pct_by_sd']),
                  '| D/tau: sd', round(r['D16_over_tau16_wholerun']['sd'], 4), 'bias', round(r['D16_over_tau16_wholerun']['bias'], 4),
                  'q95', round(r['D16_over_tau16_wholerun']['q95_abs'], 4), flush=True)
        out[f'{w}_{regime}'] = {'mu16': mu, 'by_n': res}
json.dump(out, open('clprec.json', 'w'), indent=1)
