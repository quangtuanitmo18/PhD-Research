"""Distribution of the pipeline's raw mu_hat(16) on pilot-shaped TRAIN sets drawn from world A."""
import json, random, statistics as st, sys
from common import LAMBDA_CAP, schedule, world_params
from world import simulate

variant, scale, reps = sys.argv[1], float(sys.argv[2]), int(sys.argv[3])
par = world_params(1.0, scale)
vals, d16s = [], []
for r in range(reps):
    D = tau = 0
    for k in (1, 4, 16):
        _, L, M, N = schedule(random.Random(f'pl|{variant}|{r}|cl{k}'), 1.0, 220)
        o = simulate(None, L, N, par, closed_k=k, record=True)
        D += o['counts'][16][0]; tau += o['counts'][16][1]
    for rho in (0.40, 0.75, 0.92):
        arr, L, M, N = schedule(random.Random(f'pl|{variant}|{r}|op{rho}'), rho * LAMBDA_CAP, 220)
        o = simulate(arr, L, N, par, record=True)
        D += o['counts'][16][0]; tau += o['counts'][16][1]
    vals.append(D / tau); d16s.append(D)
vals.sort()
out = dict(reps=reps, median=st.median(vals), p05=vals[int(0.05 * reps)], p95=vals[int(0.95 * reps)],
           share_at_or_below_pilot_3_265=sum(v <= 3.265 for v in vals) / reps, median_D16=st.median(d16s))
print(out)
json.dump(out, open(f'pilot_like_mu_{variant}.json', 'w'))
