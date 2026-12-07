"""H3 amendment - DESCRIPTIVE slope diagnostic (reviewer ruling 2026-12-07). Not used for any verdict.

For each run: b = OLS slope of r_i on dA_i over the interior (kept) requests, i.e. the change in the
ln S residual per admission above nominal (reported also as 100 (exp(b) - 1) % per admission).
The rule is unchanged: `rule_run_slope` is h3_common.rule_run line for line plus the slope; it is
installed in place of h3_common.rule_run at run time (existing files are not edited), so R must
reproduce the earlier outputs exactly (checked).

Usage:
  python -I -B slope_diag.py pilot <extract_dir> <code_repo> <out_json>
  python -I -B slope_diag.py mc <code_repo> <world_cal_json> <out_json> <world> <level|base> <reps> <workers> <old_json>
"""
from __future__ import annotations

import importlib.util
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

_ORIG = hc.rule_run


def ols_slope(y: list[float], x: list[float]) -> float:
    mx, my = math.fsum(x) / len(x), math.fsum(y) / len(y)
    sxx = math.fsum((a - mx) ** 2 for a in x)
    return math.fsum((a - mx) * (b - my) for a, b in zip(x, y)) / sxx if sxx > 0 else float('nan')


def rule_run_slope(trace, reqs, lam):
    t_sorted, members, t_max = trace
    r_k, dA, A_k, sh_k = [], [], [], []
    excluded = 0
    for t_i, d_i, s_hat, r in reqs:
        end = t_i + s_hat
        if end > t_max:
            excluded += 1
            continue
        a = hc.window_counts(t_sorted, members, t_i, d_i, end)
        r_k.append(r)
        A_k.append(a)
        sh_k.append(s_hat)
        dA.append(a - lam * s_hat)
    b = ols_slope(r_k, dA)
    return {'n_kept': len(r_k), 'n_excluded': excluded, 'R': hc.spearman(r_k, dA),
            'uncentred_rho_r_Apred': hc.spearman(r_k, A_k), 'rho_r_Shat': hc.spearman(r_k, sh_k),
            'slope_b': b, 'slope_pct_per_admission': 100.0 * (math.exp(b) - 1.0)}


def install() -> None:
    hc.rule_run = rule_run_slope


# ------------------------------------------------------------------ pilot 2
def pilot(extract, code, out):
    install()
    spec = importlib.util.spec_from_file_location('pilot2_check', os.path.join(HERE, 'pilot2_check.py'))
    sys.argv = [sys.argv[0], extract, code, out, '200']
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.main()


# ------------------------------------------------------------------ Monte Carlo
def winit(code_repo, cal_path, world, level):
    install()
    if level == 'base':
        import mc_h3
        mc_h3.init(code_repo, cal_path, world)
    else:
        import mc_h3_sweep
        mc_h3_sweep.init(code_repo, cal_path, world, float(level))


def wrep(rep):
    import mc_h3
    return mc_h3.replication(rep)


def mc(code_repo, cal_path, out, world, level, reps, workers, old_json):
    import mc_h3
    t0 = time.time()
    ctx = mp.get_context('spawn')
    with ctx.Pool(workers, initializer=winit, initargs=(code_repo, cal_path, world, level)) as pool:
        results = list(pool.imap(wrep, range(reps), chunksize=2))
    pool.join()
    old = {r['rep']: r for r in json.load(open(old_json))['replications']}
    maxd, compared = 0.0, 0
    for r in results:
        if r['rep'] in old:
            for k, v in r['runs'].items():
                maxd = max(maxd, abs(v['R'] - old[r['rep']]['runs'][k]['R']))
                compared += 1
    per_load = {}
    for rho in mc_h3.LOADS:
        key = f'{rho:.2f}'
        b_runs = [r['runs'][f'{s}:{key}']['slope_b'] for r in results for s in mc_h3.SEL_SEEDS]
        # per replication: mean over the three seeds and its t interval (df = 2)
        means, hws = [], []
        for r in results:
            m, lo, hi = hc.t_interval_df2([r['runs'][f'{s}:{key}']['slope_b'] for s in mc_h3.SEL_SEEDS])
            means.append(m)
            hws.append((hi - lo) / 2)
        per_load[key] = {'mean_b': st.fmean(b_runs), 'sd_b_per_run': st.stdev(b_runs),
                         'sd_b_seedmean': st.stdev(means), 'mean_t_halfwidth_df2': st.fmean(hws),
                         'mean_pct_per_admission': 100.0 * (math.exp(st.fmean(b_runs)) - 1.0),
                         'mean_R': st.fmean(r['runs'][f'{s}:{key}']['R'] for r in results for s in mc_h3.SEL_SEEDS)}
    overall = [st.fmean(r['runs'][f'{s}:{rho:.2f}']['slope_b'] for s in mc_h3.SEL_SEEDS for rho in mc_h3.LOADS)
               for r in results]
    summary = {'world': world, 'level': level, 'reps': reps, 'master_seed': mc_h3.MASTER,
               'mean_b_overall': st.fmean(overall), 'sd_b_overall': st.stdev(overall),
               'mean_pct_overall': 100.0 * (math.exp(st.fmean(overall)) - 1.0), 'per_load': per_load,
               'R_reproduction': {'old_file': os.path.basename(old_json), 'runs_compared': compared, 'max_abs_dR': maxd},
               'runtime_s': time.time() - t0}
    slim = [{'rep': r['rep'], 'runs': {k: {'R': v['R'], 'slope_b': v['slope_b'], 'n_kept': v['n_kept']}
                                       for k, v in r['runs'].items()}} for r in results]
    json.dump({'summary': summary, 'replications': slim}, open(out, 'w'), sort_keys=True)
    print(json.dumps(summary, sort_keys=True))


if __name__ == '__main__':
    if sys.argv[1] == 'pilot':
        pilot(sys.argv[2], sys.argv[3], sys.argv[4])
    else:
        a = sys.argv
        mc(a[2], a[3], a[4], a[5], a[6], int(a[7]), int(a[8]), a[9])
