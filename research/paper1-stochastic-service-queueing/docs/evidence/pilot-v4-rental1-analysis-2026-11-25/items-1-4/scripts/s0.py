import json,sys
d=json.load(open('/Users/quangtuan/paper1-results/nvidia-campaign-v4-pilot-rental1/reports-001/diagnostics_v4.json'))
print(list(d.keys())); s=d['sections']; print(list(s.keys()))
for k in ('mu_hat','batching_gain','tau_hat'): print(k, json.dumps(s[k],indent=1)[:4000])
