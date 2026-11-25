"""Paired campaign simulation. Usage: campaign.py VARIANT N_SEEDS R_L1 R_M3 [rho ...]

One seed = one Poisson schedule A_s of 40 000 planned attempts (marks resampled from the TRAIN pool);
runs of n in {10k, 20k, 40k} use the first n attempts. Truth T from the world; L1 (repo
simulate_lps_once with mu_hat from world TRAIN), M3-oracle and M3-online (state simulator with the
fitted kernel) on the same planned attempts, R replications each with seeds from
derive_replication_seed. Results append to results_<variant>.jsonl (resumable).
"""
import json, os, random, sys, time
from multiprocessing import Pool

from common import LAMBDA_CAP, schedule, world_params
from world import simulate
from models import metrics, state_sim, m3_draw_factory, simulate_lps_once, derive_replication_seed, BASE_SEED

NS = (10000, 20000, 40000)
G = {}


def init(variant, r_l1, r_m3):
    prep = json.load(open(f'prep_{variant}.json'))
    G.update(variant=variant, prep=prep, r_l1=r_l1, r_m3=r_m3,
             par=world_params(1.0, prep['scale']),
             mu=[lv['used'] for lv in prep['mu_hat']['levels']])


def one(task):
    rho, seed = task
    v, prep, par, mu, d0 = G['variant'], G['prep'], G['par'], G['mu'], G['prep']['d0_s']
    rng = random.Random(f'{v}|E3|{rho}|{seed}')
    arr, L, M, N = schedule(rng, rho * LAMBDA_CAP, max(NS))
    out = {'rho': rho, 'seed': seed, 'n': {}}
    for n in NS:
        a, l, m, nn = arr[:n], L[:n], M[:n], N[:n]
        T = simulate(a, l, nn, par)['T']
        rec = {'truth': metrics(T, d0)}
        run_id = f'sim-{v}-E3-RHO{round(rho * 100):03d}-n{n}-s{seed}'
        reps = []
        for r in range(G['r_l1']):
            rr = random.Random(derive_replication_seed(BASE_SEED, run_id, 'main7b', 'L1', r))
            _, tot = simulate_lps_once(a, mu, rr)
            reps.append(metrics(tot, d0))
        rec['L1'] = reps
        for name, online in (('M3-oracle', False), ('M3-online', True)):
            draw = m3_draw_factory(prep['m3_kernel'], l, nn, m, prep['n_given_m'], online)
            reps = []
            for r in range(G['r_m3']):
                rr = random.Random(derive_replication_seed(BASE_SEED, run_id, 'main7b', 'Q1-state', r))
                reps.append(metrics(state_sim(a, draw, 16, rr), d0))
            rec[name] = reps
        out['n'][str(n)] = rec
    return out


if __name__ == '__main__':
    variant, n_seeds, r_l1, r_m3 = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
    rhos = [float(x) for x in sys.argv[5:]] or [0.85, 0.92]
    path = f'results_{variant}.jsonl'
    done = set()
    if os.path.exists(path):
        for line in open(path):
            try:
                o = json.loads(line)
                done.add((o['rho'], o['seed']))
            except Exception:
                pass
    tasks = [(rho, s) for s in range(n_seeds) for rho in rhos if (rho, s) not in done]
    print(f'{len(tasks)} tasks to run, {len(done)} already done', flush=True)
    t0 = time.time()
    with Pool(9, initializer=init, initargs=(variant, r_l1, r_m3)) as pool, open(path, 'a') as f:
        for k, res in enumerate(pool.imap_unordered(one, tasks, chunksize=1), 1):
            f.write(json.dumps(res) + '\n')
            f.flush()
            if k % 20 == 0 or k == len(tasks):
                el = time.time() - t0
                print(f'{k}/{len(tasks)} done, {el:.0f}s elapsed, eta {el / k * (len(tasks) - k):.0f}s', flush=True)
