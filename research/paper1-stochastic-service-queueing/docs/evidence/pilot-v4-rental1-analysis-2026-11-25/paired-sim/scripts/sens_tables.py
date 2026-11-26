import json
lines = []
for v, title in (('B', 'World B (capacity -3 %, rho_true 0.91 / 0.99)'), ('C', 'World C (saturation 3.27 = literal pilot mu_hat(16); rho_true 0.97 / 1.05, 0.92 supercritical)')):
    a = json.load(open(f'analysis_{v}.json'))[v]
    lines.append(f'\n**{title}.** hw median [p10, p90]; bias = mean e; ratio = paired/unpaired (ratio of medians).\n')
    lines.append('| rho | n | metric | measured mean | measured-only hw | L1 hw (bias) | M3-oracle hw (bias) | M3-online hw (bias) | M3-online ratio |')
    lines.append('|---|---|---|---|---|---|---|---|---|')
    for key in sorted(a):
        rho, n = key.split('|')
        c = a[key]
        for m in ('p99', 'p95', 'P'):
            mo = c['measured_only'][m]
            f = lambda mod: f"{c[mod][m]['hw_median']:.3f} [{c[mod][m]['hw_p10']:.3f}, {c[mod][m]['hw_p90']:.3f}] ({c[mod][m]['bias_mean_e']:+.2f})"
            lines.append(f"| {rho} | {int(n)//1000}k | {m} | {mo['truth_mean']:.3f} | {mo['hw_median']:.3f} [{mo['hw_p10']:.3f}, {mo['hw_p90']:.3f}] | {f('L1')} | {f('M3-oracle')} | {f('M3-online')} | {c['M3-online'][m]['ratio_of_medians']:.2f} |")
open('tables_BC.md', 'w').write('\n'.join(lines) + '\n')
