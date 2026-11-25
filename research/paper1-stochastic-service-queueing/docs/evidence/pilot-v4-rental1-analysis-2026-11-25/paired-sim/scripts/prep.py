"""Per world variant: d0, world-TRAIN data, mu_hat(c) by the pipeline estimator, M3 kernel fit."""
import json, math, random, statistics as st, sys
from common import LAMBDA_CAP, schedule, world_params, POOL
from world import simulate
from analysis.main.service_rate import estimate_mu
from analysis.main.uncertainty import hyndman_fan_type7_quantile as hf

variant, phi, scale = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
par = world_params(phi, scale)
out = {'variant': variant, 'world': par.as_dict(), 'scale': scale}

# d0: 0.90 quantile of T in a DEADLINE-CAL-like run (rho 0.40); a long run so d0 is essentially fixed.
rng = random.Random(f'{variant}|deadline-cal')
arr, L, M, N = schedule(rng, 0.40 * LAMBDA_CAP, 100000)
out['d0_s'] = hf(simulate(arr, L, N, par)['T'], 0.90)

# population-mix saturation (closed loop K = 16, long)
rng = random.Random(f'{variant}|sat')
_, L, M, N = schedule(rng, 1.0, 40000)
o = simulate(None, L, N, par, closed_k=16, record=True)
d, t = o['counts'][16]
out['saturation_mu16_popmix'] = d / t

# world TRAIN set (stand-in for DEV TRAIN): CL k in {1,2,4,8,12,16} x 2000, OPEN 0.40/0.75/0.92 x 2000
runs, rows = [], []
for k in (1, 2, 4, 8, 12, 16):
    rng = random.Random(f'{variant}|train-cl|{k}')
    _, L, M, N = schedule(rng, 1.0, 2000)
    o = simulate(None, L, N, par, closed_k=k, record=True)
    runs.append({'run_id': f'w-CL-K{k:02d}', 'split': 'TRAIN', 'counts': o['counts']})
    rows += [(L[i], M[i], N[i], o['S'][i], o['C_adm'][i]) for i in range(len(L))]
for rho in (0.40, 0.75, 0.92):
    rng = random.Random(f'{variant}|train-open|{rho}')
    arr, L, M, N = schedule(rng, rho * LAMBDA_CAP, 2000)
    o = simulate(arr, L, N, par, record=True)
    runs.append({'run_id': f'w-OPEN-{rho}', 'split': 'TRAIN', 'counts': o['counts']})
    rows += [(L[i], M[i], N[i], o['S'][i], o['C_adm'][i]) for i in range(len(L))]
est = estimate_mu(runs, 16, lambda_cap_rps=LAMBDA_CAP)
out['mu_hat'] = est.to_payload()
print('mu_hat status', est.status, est.reason, 'gap', est.capacity_relative_gap)
print('mu used', [round(v, 3) if v is not None else None for v in est.used])

# M3 kernel: lognormal, ln S = b0 + b1 ln(1+L) + b2 ln(1+N) + b3 ln C_adm + sigma eps (OLS = Gaussian MLE)
X = [[1.0, math.log1p(r[0]), math.log1p(r[2]), math.log(r[4])] for r in rows]
y = [math.log(r[3]) for r in rows]
p = 4
A = [[sum(X[i][a] * X[i][b] for i in range(len(X))) for b in range(p)] for a in range(p)]
bv = [sum(X[i][a] * y[i] for i in range(len(X))) for a in range(p)]
# solve
for c in range(p):
    piv = max(range(c, p), key=lambda r: abs(A[r][c]))
    A[c], A[piv] = A[piv], A[c]
    bv[c], bv[piv] = bv[piv], bv[c]
    for r in range(p):
        if r != c:
            f = A[r][c] / A[c][c]
            for k in range(c, p):
                A[r][k] -= f * A[c][k]
            bv[r] -= f * bv[c]
beta = [bv[c] / A[c][c] for c in range(p)]
res = [y[i] - sum(beta[a] * X[i][a] for a in range(p)) for i in range(len(X))]
sigma = math.sqrt(sum(r * r for r in res) / len(res))
out['m3_kernel'] = {'family': 'lognormal', 'beta': beta, 'sigma': sigma, 'features': ['1', 'ln(1+L)', 'ln(1+N)', 'ln C_adm'],
                    'n_rows': len(rows)}
pred_mean = st.mean(math.exp(sum(beta[a] * X[i][a] for a in range(p)) + sigma ** 2 / 2) for i in range(len(X)))
out['m3_kernel']['mean_preservation_train'] = pred_mean / st.mean(r[3] for r in rows)
# empirical N | M from world TRAIN rows (stand-in for the frozen hazard of M3-online)
nm = {}
for r in rows:
    nm.setdefault(r[1], []).append(r[2])
out['n_given_m'] = {str(k): v for k, v in nm.items()}
print('d0', out['d0_s'], 'sat', out['saturation_mu16_popmix'], 'beta', beta, 'sigma', sigma,
      'mean pres', out['m3_kernel']['mean_preservation_train'])
json.dump(out, open(f'prep_{variant}.json', 'w'))
