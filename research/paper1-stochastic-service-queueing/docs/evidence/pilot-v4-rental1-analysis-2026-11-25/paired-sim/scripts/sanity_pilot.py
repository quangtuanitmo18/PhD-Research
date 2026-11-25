# Sanity-only numbers of the two pilot long runs (p99, tau via S9 code, realised rate). Not used for fitting.
import json, sys
sys.path.insert(0, '/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-v14-b3/research/paper1-stochastic-service-queueing')
from analysis.preregistered.sample_size_open_loop import iact_batch_means
from analysis.main.uncertainty import hyndman_fan_type7_quantile as hf
D = json.load(open('pilot_numeric.json'))
for name in ['OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11', 'OPEN-DEV-LONG-RHO092-NATURAL_EOS-seed47']:
    r = D['nvidia-campaign-v4-pilot-main7b-' + name]['reqs']
    rr = sorted(r, key=lambda x: x['done'])
    T = [x['T']/1000 for x in rr]
    it = iact_batch_means(T)
    span = max(x['arr'] for x in r) - min(x['arr'] for x in r)
    print(name, 'n', len(T), 'arr rate', round((len(r)-1)/span, 3), 'p99', round(hf(T, .99), 2), 'p95', round(hf(T, .95), 2), 'mean', round(sum(T)/len(T), 2), 'tau', round(it['tau'], 2), round(it['tau_short_batch'], 2))
