"""Shared pieces: mark pool (TRAIN only), world parameters, schedules."""
import json, math, os, random, sys

REPO = '/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-v14-b3/research/paper1-stochastic-service-queueing'
sys.path.insert(0, REPO)
HERE = os.path.dirname(os.path.abspath(__file__))
from world import WorldParams  # noqa: E402

LAMBDA_CAP = 3.71875
D = json.load(open(os.path.join(HERE, 'pilot_numeric.json')))
TRAIN_RUNS = sorted(k for k, v in D.items() if v['split'] == 'TRAIN' and 'FIXED' not in k)
POOL = [(x['L'], x['M'], x['N']) for k in TRAIN_RUNS for x in D[k]['reqs']]


def world_params(phi=1.0, scale=1.0):
    c = json.load(open(os.path.join(HERE, f'calib_3.265_{phi}.json')))['params']
    return WorldParams(c['a_p'] * scale, c['b_p'] * scale, c['s1'] * scale, c['theta'], phi=c['phi'])


def schedule(rng: random.Random, lam: float, n: int):
    """Poisson arrivals and marks resampled from the TRAIN pool: (arr, L, M, N)."""
    t = 0.0
    arr, L, M, N = [], [], [], []
    for _ in range(n):
        t += rng.expovariate(lam)
        l, m, nn = POOL[rng.randrange(len(POOL))]
        arr.append(t); L.append(l); M.append(m); N.append(nn)
    return arr, L, M, N


def completion_order(arr, T):
    return [t for _, t in sorted(zip((a + t for a, t in zip(arr, T)), T))]
