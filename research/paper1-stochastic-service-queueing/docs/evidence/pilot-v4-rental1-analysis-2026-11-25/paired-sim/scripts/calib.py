"""Calibrate the truth world on seed-11 (TRAIN) pilot runs only; replay the TRAIN long 0.75 run."""
import json, math, sys, random, statistics as st
sys.path.insert(0, '/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-v14-b3/research/paper1-stochastic-service-queueing')
from world import WorldParams, simulate
from analysis.main.uncertainty import hyndman_fan_type7_quantile as hf
from analysis.preregistered.sample_size_open_loop import iact_batch_means

D = json.load(open('pilot_numeric.json'))
P = 'nvidia-campaign-v4-pilot-main7b-'


def run(name):
    assert D[P + name]['split'] == 'TRAIN', name
    return sorted(D[P + name]['reqs'], key=lambda x: x['idx'])


k01 = run('CL-MIX1-K01-NATURAL_EOS-seed11')
xs = [x['L'] for x in k01]
ys = [x['ttft_sched'] / 1000 for x in k01]
mx, my = st.mean(xs), st.mean(ys)
b_p = sum((a - mx) * (c - my) for a, c in zip(xs, ys)) / sum((a - mx) ** 2 for a in xs)
a_p = my - b_p * mx
s1 = st.mean(x['dec'] / max(1, x['N'] - 1) for x in k01 if x['N'] > 1) / 1000
print('a_p', a_p, 'b_p', b_p, 's1', s1)
k16 = run('CL-MIX1-K16-NATURAL_EOS-seed11')
k04 = run('CL-MIX1-K04-NATURAL_EOS-seed11')


def cl(rows, K, par):
    o = simulate(None, [x['L'] for x in rows], [x['N'] for x in rows], par, closed_k=K, record=True)
    d, t = o['counts'][K]
    return (d / t if t else None), st.mean(o['T']), o


target = float(sys.argv[1]) if len(sys.argv) > 1 else 3.265
phi = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
lo, hi = 0.0, 1.5
for _ in range(40):
    th = 0.5 * (lo + hi)
    mu16 = cl(k16, 16, WorldParams(a_p, b_p, s1, th, phi=phi))[0]
    if mu16 > target:
        lo = th
    else:
        hi = th
theta = 0.5 * (lo + hi)
par = WorldParams(a_p, b_p, s1, theta, phi=phi)
print('theta', round(theta, 4), 'step ms', [round(1000 * s, 2) for s in par.step[1:]])
res = {}
for name, rows, K in [('K01', k01, 1), ('K04', k04, 4), ('K16', k16, 16)]:
    mu, mt, o = cl(rows, K, par)
    obs = st.mean(x['T'] / 1000 for x in rows)
    span = max(o['completion']) - min(o['arrival'])
    pspan = max(x['done'] for x in rows) - min(x['arr'] for x in rows)
    print(name, 'world D/tau at c=K', round(mu, 3), 'world mean T', round(mt, 3), 'pilot mean T', round(obs, 3),
          'world thr', round(len(rows) / span, 3), 'pilot thr', round(len(rows) / pspan, 3))
    res[name] = dict(world_mu_at_K=mu, world_mean_T=mt, pilot_mean_T=obs, world_thr=len(rows) / span, pilot_thr=len(rows) / pspan)
lr = sorted(run('OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11'), key=lambda x: x['off'])
o = simulate([x['off'] for x in lr], [x['L'] for x in lr], [x['N'] for x in lr], par)
Tw = o['T']
Tp = [x['T'] / 1000 for x in lr]
comp_w = [t for _, t in sorted(zip([x['off'] + t for x, t in zip(lr, Tw)], Tw))]
comp_p = [x['T'] / 1000 for x in sorted(lr, key=lambda x: x['done'])]
for lab, T, c in [('world-replay', Tw, comp_w), ('pilot', Tp, comp_p)]:
    row = dict(mean=st.mean(T), p50=hf(T, .5), p90=hf(T, .9), p95=hf(T, .95), p99=hf(T, .99), tau=iact_batch_means(c)['tau'])
    res['replay075_' + lab] = row
    print(lab, {k: round(v, 2) for k, v in row.items()})
train = [k for k, v in D.items() if v['split'] == 'TRAIN' and 'FIXED' not in k]
pool = [x for k in train for x in D[k]['reqs']]
rng = random.Random(1)
sample = [pool[rng.randrange(len(pool))] for _ in range(20000)]
mu = cl(sample, 16, par)[0]
print('population-mix closed-loop K16 D/tau', round(mu, 3))
res['pop_mix_mu16'] = mu
res['params'] = dict(a_p=a_p, b_p=b_p, s1=s1, theta=theta, phi=phi, K=16, target_mu16_on_K16_run_marks=target)
json.dump(res, open(f'calib_{target}_{phi}.json', 'w'), indent=1)
