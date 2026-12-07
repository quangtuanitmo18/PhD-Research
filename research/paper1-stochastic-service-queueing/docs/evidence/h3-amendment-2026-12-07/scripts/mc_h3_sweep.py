"""H3 amendment - sensitivity sweep requested by the reviewer ruling of 2026-12-07.

The rule is unchanged (h3_common.rule_run, mc_h3.replication). Same master seed 20261207, same
per-run seeds as mc_h3.py (world names 'altC1' / 'nullA' are kept, so arrivals and marks are the
same random numbers as the base runs; only the service noise changes).

Usage:
  python -I -B mc_h3_sweep.py calibrate <code_repo> <world_cal_json> <out_json> <targets_csv> <workers>
  python -I -B mc_h3_sweep.py run <code_repo> <world_cal_json> <out_json> <world> <level> <reps> <workers>

altC1 + noise s: each request's work (N + P(L)/tpot(1) tokens) is multiplied by exp(s Z - s^2/2)
  (mean-one lognormal), Z ~ N(0, 1) drawn from the run's own RNG right after the marks. The analysis
  kernel is refitted per replication on synthetic TRAIN runs (as in mc_h3.py); s is calibrated so
  that the FITTED kernel sigma lands at the target ('calibrate' mode, separate calibration reps).
nullA + level sigma: the true kernel's sigma is set to the level (analysis kernel = true kernel).
lambda_cap_hat is recomputed per world and level (closed-loop K = 16, as in mc_h3.py).
"""
from __future__ import annotations

import json
import math
import multiprocessing as mp
import os
import statistics as st
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import h3_common as hc  # noqa: E402
import mc_h3  # noqa: E402

CALIB_REP0 = 1_000_000  # calibration replications use rep indices >= this (disjoint from the runs)


def init(code_repo: str, cal_path: str, world: str, level: float) -> None:
    sys.path.insert(0, code_repo)
    from analysis.main import service_model as sm
    from analysis.main.length_model import v4_contract
    cal = json.load(open(cal_path))
    G = mc_h3.G
    G.update(sm=sm, contract=v4_contract(), cal=cal, world=world, marks=[tuple(m) for m in cal['marks_L_N']])
    G['tpot_tab'] = {int(k): v for k, v in cal['tpot_median_s'].items()}
    w = cal['prefill']['w']
    G['P'] = lambda L: math.exp(w[0] + w[1] * math.log1p(L))
    if world == 'nullA':
        cal['nullA_kernel']['sigma'] = level
    elif world == 'altC1':
        base = mc_h3.simulate.__wrapped__ if hasattr(mc_h3.simulate, '__wrapped__') else mc_h3.simulate

        def simulate(arr, idx, rng, _s=level):
            if G['world'] != 'altC1':
                return base(arr, idx, rng)
            LN = [G['marks'][k] for k in idx]
            t1 = mc_h3.tpot(1)
            work = [(N + G['P'](L) / t1) * math.exp(_s * rng.gauss(0.0, 1.0) - 0.5 * _s * _s) for L, N in LN]
            t, S, C, _ = mc_h3.sim_lps(arr, work)
            return t, S, C, LN
        simulate.__wrapped__ = base
        mc_h3.simulate = simulate
    else:
        raise ValueError(world)
    G['level'] = level
    G['lcap'] = mc_h3.capacity()


def fitted_sigma(rep: int) -> float:
    return mc_h3.kernel_fit(rep).dispersion


def calibrate(code_repo, cal_path, out_path, targets, workers):
    """Find s per target fitted sigma by bisection on the mean fitted sigma of 8 calibration reps."""
    res = {}
    ctx = mp.get_context('spawn')
    cache = {}

    def mean_sig(s):
        if s not in cache:
            with ctx.Pool(workers, initializer=init, initargs=(code_repo, cal_path, 'altC1', s)) as pool:
                v = pool.map(fitted_sigma, range(CALIB_REP0, CALIB_REP0 + 8))
            pool.join()
            cache[s] = st.fmean(v)
        return cache[s]
    for tgt in targets:
        lo, hi = 0.0, 1.0
        for _ in range(14):
            mid = (lo + hi) / 2
            if mean_sig(mid) < tgt:
                lo = mid
            else:
                hi = mid
        s = round((lo + hi) / 2, 4)
        res[f'{tgt}'] = {'noise_s': s, 'mean_fitted_sigma_calib': mean_sig(s)}
        print(tgt, res[f'{tgt}'], flush=True)
    res['sigma_at_s0'] = mean_sig(0.0)
    json.dump(res, open(out_path, 'w'), indent=1, sort_keys=True)


def run(code_repo, cal_path, out_path, world, level, reps, workers):
    t0 = time.time()
    ctx = mp.get_context('spawn')
    init(code_repo, cal_path, world, level)
    with ctx.Pool(workers, initializer=init, initargs=(code_repo, cal_path, world, level)) as pool:
        results = list(pool.imap(mc_h3.replication, range(reps), chunksize=2))
    pool.join()
    cnt = {v: sum(1 for r in results if r['verdict'] == v) for v in ('HOLDS', 'UNDECIDED', 'REJECTED')}
    freq = {v: {'count': c, 'freq': c / reps, 'cp95': list(hc.clopper_pearson(c, reps))} for v, c in cnt.items()}
    per_load = {}
    for rho in mc_h3.LOADS:
        vals = sorted(r['runs'][f'{s}:{rho:.2f}']['R'] for r in results for s in mc_h3.SEL_SEEDS)
        per_load[f'{rho:.2f}'] = {'mean_R': st.fmean(vals), 'sd_R_per_run': st.stdev(vals)}
    rb = [r['Rbar'] for r in results]
    sig = [r['kernel_sigma'] for r in results]
    summary = {'world': world, 'level': level, 'reps': reps, 'master_seed': mc_h3.MASTER,
               'lambda_cap_world_rps': mc_h3.G['lcap'], 'verdicts': freq, 'mean_Rbar': st.fmean(rb),
               'sd_Rbar': st.stdev(rb), 'per_load': per_load, 'fitted_sigma_mean': st.fmean(sig),
               'fitted_sigma_sd': st.stdev(sig), 'runtime_s': time.time() - t0}
    json.dump({'summary': summary, 'replications': results}, open(out_path, 'w'), sort_keys=True)
    print(json.dumps(summary, sort_keys=True))


if __name__ == '__main__':
    mode = sys.argv[1]
    if mode == 'calibrate':
        calibrate(sys.argv[2], sys.argv[3], sys.argv[4], [float(x) for x in sys.argv[5].split(',')], int(sys.argv[6]))
    else:
        run(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], float(sys.argv[6]), int(sys.argv[7]), int(sys.argv[8]))
