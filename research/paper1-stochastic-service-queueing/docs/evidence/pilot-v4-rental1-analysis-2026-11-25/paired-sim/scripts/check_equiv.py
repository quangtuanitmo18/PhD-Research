"""Check fast equivalents against the repository functions."""
import json, random
from common import LAMBDA_CAP, schedule
from models import metrics, state_sim, m3_draw_factory
from analysis.main.queue_models import simulate_state, StateSimulationContract, run_metrics

prep = json.load(open('prep_A.json'))
rng = random.Random(5)
arr, L, M, N = schedule(rng, 0.92 * LAMBDA_CAP, 3000)
for online in (False, True):
    draw = m3_draw_factory(prep['m3_kernel'], L, N, M, prep['n_given_m'], online)
    mine = state_sim(arr, draw, 16, random.Random(99))
    ref = simulate_state(arr, lambda i, c, q, r: draw(i, c, q, r), 16, 99,
                         StateSimulationContract(state_support_verified=True, max_supported_c_adm=16))
    print('online' if online else 'oracle', 'max |dT|', max(abs(a - b) for a, b in zip(mine, ref.responses)))
    m = metrics(mine, prep['d0_s'])
    r = run_metrics(ref.responses, deadlines_s=(prep['d0_s'],))
    print(' p95', m['p95'] - r['p95_total_s'], 'p99', m['p99'] - r['p99_total_s'], 'P', m['P'] - list(r['deadline_prob'].values())[0])
