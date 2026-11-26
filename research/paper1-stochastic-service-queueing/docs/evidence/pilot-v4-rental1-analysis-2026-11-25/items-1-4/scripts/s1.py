import json
d=json.load(open('/Users/quangtuan/paper1-results/nvidia-campaign-v4-pilot-rental1/reports-001/diagnostics_v4.json'))
m=d['sections']['mu_hat']['models']
for k,v in m.items():
    print(k,v['status'],v['reason'],v['lambda_cap_hat_rps'],v['lambda_cap_bracket_rps']); print([r.split('pilot-')[1] for r in v['runs']]); print(v['rejected_runs'])
    e=v['estimate']; print({x:e[x] for x in e if x!='levels'})
    for l in e['levels']: print(l['c'],l['completions'],round(l['time_s'],2),l['raw'] and round(l['raw'],3),l['isotonic'] and round(l['isotonic'],3),l['used'] and round(l['used'],3),l['rel_se'] and round(l['rel_se'],3),l['interpolated'])
print(d['runs_used']); print(d['runs_excluded'])
