"""Markdown tables from analysis JSON. Usage: tables.py analysis_X.json VARIANT"""
import json, sys
res = json.load(open(sys.argv[1]))[sys.argv[2]]
MODELS = ('L1', 'M3-oracle', 'M3-online')
NAMES = {'p99': 'p99(T), relative error', 'p95': 'p95(T), relative error', 'P': 'P(T <= d0), absolute difference'}
for m in ('p99', 'p95', 'P'):
    print(f'\n#### {NAMES[m]}\n')
    print('| rho | n | model | hw median [p10, p90] | MC SE of median | bias = mean e (MC SE) | measured-only hw median [p10, p90] | ratio paired/unpaired (of medians; median of per-campaign ratios) | corr(pred, meas) | verdicts PASS/FAIL/INC |')
    print('|---|---|---|---|---|---|---|---|---|---|')
    for key in sorted(res):
        rho, n = key.split('|')
        cell = res[key]
        mo = cell['measured_only'][m]
        for model in MODELS:
            r = cell[model][m]
            v = r['verdict_share']
            print(f"| {rho} | {int(n)//1000}k | {model} | {r['hw_median']:.3f} [{r['hw_p10']:.3f}, {r['hw_p90']:.3f}] | {r['hw_median_mc_se']:.3f} | "
                  f"{r['bias_mean_e']:+.3f} ({r['bias_mc_se']:.3f}) | {mo['hw_median']:.3f} [{mo['hw_p10']:.3f}, {mo['hw_p90']:.3f}] | "
                  f"{r['ratio_of_medians']:.2f}; {r['ratio_paired_to_unpaired_median_of_ratios']:.2f} | {r['corr_pred_meas']:.2f} | "
                  f"{v['PASS']:.2f}/{v['FAIL']:.2f}/{v['INCONCLUSIVE']:.2f} |")
print('\nCampaigns per configuration:', sorted({c['n_campaigns'] for c in res.values()}))
print('\nMeasured value across seeds (mean, SD):')
for key in sorted(res):
    c = res[key]['measured_only']
    print(key, {m: (round(c[m]['truth_mean'], 3), round(c[m]['truth_sd_across_seeds'], 3)) for m in ('p99', 'p95', 'P', 'mean')})
