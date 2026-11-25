import random, time, math
from common import LAMBDA_CAP, schedule, world_params
from world import simulate
from analysis.main.queue_models import simulate_lps_once, simulate_state, StateSimulationContract, run_metrics

n = 40000
rng = random.Random(1)
arr, L, M, N = schedule(rng, 0.92 * LAMBDA_CAP, n)
par = world_params(1.0, 1.0)
t0 = time.time(); T = simulate(arr, L, N, par)['T']; t1 = time.time()
print('world', round(t1 - t0, 3))
mu = [min(c, 16) * 3.55 / 16 * (0.6 + 0.4 * c / 16) for c in range(1, 17)]
mu[-1] = 3.55
t0 = time.time(); w, tot = simulate_lps_once(arr, mu, random.Random(2)); t1 = time.time()
print('lps', round(t1 - t0, 3))
t0 = time.time(); rm = run_metrics(tot, deadlines_s=(8.0,), waits_s=w); t1 = time.time()
print('run_metrics', round(t1 - t0, 3))
contract = StateSimulationContract(state_support_verified=True, max_supported_c_adm=16)
def kern(i, c, q, r):
    return math.exp(-3.5 + 0.02 * math.log1p(L[i]) + 0.95 * math.log1p(N[i]) + 0.1 * math.log(c) + 0.2 * r.gauss(0, 1))
t0 = time.time(); sim = simulate_state(arr, kern, 16, 3, contract); t1 = time.time()
print('state', round(t1 - t0, 3), 'mean resp', sum(sim.responses) / n)
