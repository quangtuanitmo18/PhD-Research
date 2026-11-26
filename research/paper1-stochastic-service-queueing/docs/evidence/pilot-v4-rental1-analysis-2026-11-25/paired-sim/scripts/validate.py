"""World validation: Poisson runs of 5 500 completions at rho_nom 0.75 and 0.92 (pilot long-run length)."""
import json, random, statistics as st, sys
from common import LAMBDA_CAP, schedule, world_params, completion_order
from world import simulate
from analysis.main.uncertainty import hyndman_fan_type7_quantile as hf
from analysis.preregistered.sample_size_open_loop import iact_batch_means

phi = float(sys.argv[1]); scale = float(sys.argv[2]); reps = int(sys.argv[3])
par = world_params(phi, scale)
out = {}
for rho in (0.40, 0.75, 0.85, 0.92):
    rows = []
    for s in range(reps):
        rng = random.Random(f'val|{rho}|{s}')
        arr, L, M, N = schedule(rng, rho * LAMBDA_CAP, 5500)
        T = simulate(arr, L, N, par)['T']
        it = iact_batch_means(completion_order(arr, T))
        rows.append(dict(p99=hf(T, .99), p95=hf(T, .95), p90=hf(T, .90), mean=st.mean(T), tau=it['tau'], tau_short=it['tau_short_batch']))
    summ = {k: (st.median(r[k] for r in rows), min(r[k] for r in rows), max(r[k] for r in rows)) for k in rows[0]}
    out[rho] = dict(rows=rows, summary=summ)
    print(rho, {k: tuple(round(x, 2) for x in v) for k, v in summ.items()}, flush=True)
json.dump(out, open(f'validate_{phi}_{scale}.json', 'w'), indent=1)
