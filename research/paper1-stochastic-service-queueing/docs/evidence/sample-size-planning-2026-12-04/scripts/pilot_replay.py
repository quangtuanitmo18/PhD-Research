"""Advisor check: 16-slot admission-kernel model replayed on the pilot-2 rho 0.92 long run
(realised arrivals, realised N), per-request waiting-time correlation with the measured W.
PILOT_ONLY, descriptive; numeric fields only."""
import json, sys, math, statistics as st, importlib.util
spec = importlib.util.spec_from_file_location('h', sys.argv[1])
sys.argv = [sys.argv[0], sys.argv[2], '/dev/null', sys.argv[3]]
h = importlib.util.module_from_spec(spec); spec.loader.exec_module(h)
root = '/Users/quangtuan/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001/raw/'
for run in ('nvidia-campaign-v4-pilot-main7b-OPEN-DEV-LONG-RHO092-NATURAL_EOS-seed47',
            'nvidia-campaign-v4-pilot-main7b-OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11'):
    d = json.load(open(root + run + '/observations.json'))
    obs = d['observations']; rows = d['request_rows']
    pairs = [(o, r) for o, r in zip(obs, rows) if o.get('completed')]
    t0 = min(o['arrival_s'] for o, _ in pairs)
    pairs.sort(key=lambda p: p[0]['arrival_s'])
    arr = [o['arrival_s'] - t0 for o, _ in pairs]
    works = [o['output_tokens_actual'] + h.PREFILL_TOK[h.mark(o['input_tokens'])] for o, _ in pairs]
    W = [r['W_ms'] / 1e3 for _, r in pairs]; T = [r['T_ms'] / 1e3 for _, r in pairs]
    w, t = h.m3_run(arr, works)
    wd, td = h.world_run(arr, [(h.mark(o['input_tokens']), o['output_tokens_actual']) for o, _ in pairs])
    print(run.split('pilot-')[1], 'n', len(arr), 'share W>0 measured %.3f' % (sum(1 for x in W if x > 0.001) / len(W)),
          '| corr W (16-slot admission kernel) %.3f' % h.corr(W, w), '| corr W (dynamic world) %.3f' % h.corr(W, wd),
          '| mean W meas %.2f s, kernel %.2f s, world %.2f s' % (st.fmean(W), st.fmean(w), st.fmean(wd)),
          '| mean T meas %.2f, kernel %.2f, world %.2f' % (st.fmean(T), st.fmean(t), st.fmean(td)))
