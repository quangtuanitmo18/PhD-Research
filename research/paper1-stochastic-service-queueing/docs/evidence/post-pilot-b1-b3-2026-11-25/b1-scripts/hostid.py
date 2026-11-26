"""Share of pairs of independent coded CAP-CALs (same world) whose lambda_hat differ by > 5 % (DR-4 R4.12)."""
import json, random
from capsim import *
out = {}
for regime in ('i', 'ii'):
    par = world_params(1.0); rng = random.Random(f'hostid|{regime}'); lam = []
    while len(lam) < 2000:
        rep = capacity_search(make_probe(par, regime, rng, 1600), CFG)
        if rep.lambda_cap_hat is not None:
            lam.append(rep.lambda_cap_hat)
    pairs = [(lam[2 * k], lam[2 * k + 1]) for k in range(1000)]
    out[regime] = sum(abs(b - a) / a > 0.05 for a, b in pairs) / len(pairs)
    print(regime, out[regime])
json.dump(out, open('hostid.json', 'w'))
