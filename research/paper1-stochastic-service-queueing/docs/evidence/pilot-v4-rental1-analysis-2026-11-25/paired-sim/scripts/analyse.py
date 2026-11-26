"""Campaign-level half-widths of the paired per-seed error e and of the measured metric alone."""
import json, math, random, statistics as st, sys
from analysis.main.uncertainty import student_t_quantile, FROZEN_THRESHOLDS

R_TARGET = 200
SEEDS_PER_CAMPAIGN = 6
T5 = student_t_quantile(0.975, SEEDS_PER_CAMPAIGN - 1)
MODELS = ('L1', 'M3-oracle', 'M3-online')
METRICS = ('p99', 'p95', 'P', 'mean')
TOL = {'p99': FROZEN_THRESHOLDS['p99'], 'p95': FROZEN_THRESHOLDS['p95'], 'P': FROZEN_THRESHOLDS['deadline'],
       'mean': FROZEN_THRESHOLDS['mean']}


def q(v, p):
    s = sorted(v)
    pos = p * (len(s) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    return s[lo] + (pos - lo) * (s[hi] - s[lo])


def analyse(variant):
    rows = [json.loads(l) for l in open(f'results_{variant}.jsonl')]
    out = {}
    for rho in sorted({r['rho'] for r in rows}):
        seeds = sorted((r for r in rows if r['rho'] == rho), key=lambda r: r['seed'])
        n_camp = len(seeds) // SEEDS_PER_CAMPAIGN
        seeds = seeds[: n_camp * SEEDS_PER_CAMPAIGN]
        for n in ('10000', '20000', '40000'):
            key = f'{rho:g}|{n}'
            cell = {'n_campaigns': n_camp, 'n_seeds': len(seeds)}
            truth = {m: [s['n'][n]['truth'][m] for s in seeds] for m in METRICS}
            # unpaired: measured metric alone (relative for quantiles and mean, absolute for P)
            meas = {}
            for m in METRICS:
                hws = []
                for c in range(n_camp):
                    v = truth[m][c * 6:(c + 1) * 6]
                    hw = T5 * st.stdev(v) / math.sqrt(6)
                    hws.append(hw / st.mean(v) if m != 'P' else hw)
                meas[m] = {'hw_median': st.median(hws), 'hw_p10': q(hws, .1), 'hw_p90': q(hws, .9),
                           'truth_mean': st.mean(truth[m]), 'truth_sd_across_seeds': st.stdev(truth[m]),
                           'hw_list': hws}
            cell['measured_only'] = meas
            for model in MODELS:
                mres = {}
                for m in METRICS:
                    e, v_r, v_t, R = [], [], [], None
                    for s, tv in zip(seeds, truth[m]):
                        reps = [x[m] for x in s['n'][n][model]]
                        R = len(reps)
                        xbar = st.mean(reps)
                        s2 = st.variance(reps)
                        scale = tv if m != 'P' else 1.0
                        e.append((xbar - tv) / scale if m != 'P' else xbar - tv)
                        v_r.append(s2 / (R * scale ** 2))
                        v_t.append(s2 / (R_TARGET * scale ** 2))
                    hw_raw, hw_corr, ebar, verdicts, ratio = [], [], [], [], []
                    for c in range(n_camp):
                        sl = slice(c * 6, (c + 1) * 6)
                        ec = e[sl]
                        s2e = st.variance(ec)
                        excess = st.mean(v_r[sl]) - st.mean(v_t[sl])
                        hr = T5 * math.sqrt(s2e / 6)
                        hc = T5 * math.sqrt(max(0.0, s2e - excess) / 6)
                        hw_raw.append(hr)
                        hw_corr.append(hc)
                        eb = st.mean(ec)
                        ebar.append(eb)
                        lo, hi = eb - hc, eb + hc
                        tol = TOL[m]
                        verdicts.append('PASS' if (lo >= -tol and hi <= tol) else 'FAIL' if (hi < -tol or lo > tol) else 'INCONCLUSIVE')
                        mh = meas[m]['hw_list'][c]
                        ratio.append(hc / mh if mh > 0 else float('nan'))
                    rng = random.Random(1)
                    boot = [st.median(rng.choices(hw_corr, k=n_camp)) for _ in range(400)]
                    sd_e = st.stdev(e)
                    corr_var = max(0.0, sd_e ** 2 - (st.mean(v_r) - st.mean(v_t)))
                    # paired vs unpaired decomposition (relative scale): Var(e) vs Var(meas/mean)
                    mres[m] = {
                        'R_sim': R,
                        'bias_mean_e': st.mean(e),
                        'bias_mc_se': sd_e / math.sqrt(len(e)),
                        'sd_e_raw': sd_e,
                        'sd_e_corrected_R200': math.sqrt(corr_var),
                        'mc_sd_e_at_R200_mean': math.sqrt(st.mean(v_t)),
                        'hw_median': st.median(hw_corr), 'hw_p10': q(hw_corr, .1), 'hw_p90': q(hw_corr, .9),
                        'hw_median_mc_se': st.stdev(boot),
                        'hw_raw_median': st.median(hw_raw),
                        'hw_from_pooled_sd': T5 * math.sqrt(corr_var / 6),
                        'ratio_paired_to_unpaired_median_of_ratios': st.median([r for r in ratio if r == r]),
                        'ratio_of_medians': st.median(hw_corr) / meas[m]['hw_median'],
                        'verdict_share': {k: verdicts.count(k) / n_camp for k in ('PASS', 'FAIL', 'INCONCLUSIVE')},
                    }
                    if m != 'P':
                        rel = [tv / st.mean(truth[m]) for tv in truth[m]]
                        pr = [st.mean(x[m] for x in s['n'][n][model]) / st.mean(truth[m]) for s in seeds]
                        mres[m]['corr_pred_meas'] = st.correlation(rel, pr)
                    else:
                        pr = [st.mean(x[m] for x in s['n'][n][model]) for s in seeds]
                        mres[m]['corr_pred_meas'] = st.correlation(truth[m], pr)
                cell[model] = mres
            for m in METRICS:
                del meas[m]['hw_list']
            out[key] = cell
    return out


if __name__ == '__main__':
    res = {v: analyse(v) for v in sys.argv[1:]}
    json.dump(res, open('analysis_' + '_'.join(sys.argv[1:]) + '.json', 'w'), indent=1)
    for v, cells in res.items():
        for key, cell in cells.items():
            print(f'== {v} {key} campaigns={cell["n_campaigns"]}')
            for m in ('p99', 'p95', 'P'):
                mo = cell['measured_only'][m]
                line = f'  {m:4s} meas-only hw {mo["hw_median"]:.3f} [{mo["hw_p10"]:.3f},{mo["hw_p90"]:.3f}]'
                for model in MODELS:
                    r = cell[model][m]
                    line += f' | {model} hw {r["hw_median"]:.3f} [{r["hw_p10"]:.3f},{r["hw_p90"]:.3f}] bias {r["bias_mean_e"]:+.3f} ratio {r["ratio_of_medians"]:.2f} corr {r["corr_pred_meas"]:.2f}'
                print(line)
