"""Apply S9 (iact_batch_means + projected_half_width, the repo functions) to world pilot-length runs
(5 500 completions) and compare with the world's actual between-seed SD of the measured p99."""
import json, math, random, statistics as st, sys
from common import LAMBDA_CAP, schedule, world_params, completion_order
from world import simulate
from analysis.preregistered.sample_size_open_loop import iact_batch_means, projected_half_width
from analysis.main.uncertainty import student_t_quantile

variant, scale, n_pilots = sys.argv[1], float(sys.argv[2]), int(sys.argv[3])
par = world_params(1.0, scale)
t5 = student_t_quantile(0.975, 5)
out = {}
for rho in (0.85, 0.92):
    rows = []
    for s in range(n_pilots):
        arr, L, M, N = schedule(random.Random(f's9|{variant}|{rho}|{s}'), rho * LAMBDA_CAP, 5500)
        T = simulate(arr, L, N, par)['T']
        series = completion_order(arr, T)
        tau = iact_batch_means(series)['tau']
        row = {'tau': tau}
        for n in (10000, 20000):
            p = projected_half_width(series, n, tau, draws=300, label=f'{rho}')
            row[str(n)] = {'rel_hw_within_run': p['relative_half_width'], 'rel_se_run': p['relative_se_run'],
                           'per_seed_t_hw_6': t5 * p['relative_se_run'] / math.sqrt(6)}
        rows.append(row)
    out[str(rho)] = {
        'n_pilot_runs': n_pilots,
        'tau_median': st.median(r['tau'] for r in rows),
        **{n: {k: (st.median(r[n][k] for r in rows), min(r[n][k] for r in rows), max(r[n][k] for r in rows))
               for k in ('rel_hw_within_run', 'rel_se_run', 'per_seed_t_hw_6')} for n in ('10000', '20000')}}
    print(rho, json.dumps(out[str(rho)]), flush=True)
json.dump(out, open(f's9_in_world_{variant}.json', 'w'), indent=1)
