"""Descriptive cross-check only (NOT the rule): try to reproduce the reviewer's replay numbers with
simpler kernels, to locate why they differ from the rule's values. Kernels fitted on main7b pilot-2
TRAIN NATURAL_EOS rows only. Uncentred, no interior filter, t_adm = monotonic_ns.
  K-lin : S = b0 + b1 N + b2 L (OLS on S),      residual e = S - S_hat
  K-logN: ln S = b0 + b1 ln(1+N) + b2 ln(1+L)  (no ln C_adm), residual e = ln S - fit
Usage: python -I -B reviewer_style.py <extract_dir> <out_json>
"""
from __future__ import annotations

import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import h3_common as hc  # noqa: E402

RAW = os.path.join(sys.argv[1], 'raw')
P = 'nvidia-campaign-v4-pilot-main7b-'
RUNS = ['OPEN-DEV-RHO040-NATURAL_EOS-seed11', 'OPEN-DEV-RHO040-NATURAL_EOS-seed47', 'OPEN-DEV-RHO075-NATURAL_EOS-seed11',
        'OPEN-DEV-RHO075-NATURAL_EOS-seed47', 'OPEN-DEV-RHO092-NATURAL_EOS-seed11', 'OPEN-DEV-RHO092-S-NATURAL_EOS-seed47',
        'OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11', 'OPEN-DEV-LONG-RHO092-NATURAL_EOS-seed47',
        'OPEN-DEV-NOSAMPLER-RHO092-NATURAL_EOS-seed47']


def rows_of(name):
    o = json.load(open(os.path.join(RAW, P + name, 'observations.json')))
    b = json.load(open(os.path.join(RAW, P + name, 'bundle.json')))
    out = [(int(ob['input_tokens']), int(r['output_tokens_actual']), float(r['S_ms']) / 1e3, r['engine_request_id'])
           for r, ob in zip(o['request_rows'], o['observations'])
           if r['state_qualified'] and r['request_status'] == 'COMPLETED' and r['generation_mode'] == 'NATURAL_EOS']
    return out, b['split']


def ols(X, y):
    d = len(X[0])
    a = [[math.fsum(x[i] * x[j] for x in X) for j in range(d)] for i in range(d)]
    v = [math.fsum(x[i] * t for x, t in zip(X, y)) for i in range(d)]
    for c in range(d):
        p = max(range(c, d), key=lambda r: abs(a[r][c]))
        a[c], a[p], v[c], v[p] = a[p], a[c], v[p], v[c]
        for r in range(d):
            if r != c:
                f = a[r][c] / a[c][c]
                a[r] = [x - f * y for x, y in zip(a[r], a[c])]
                v[r] -= f * v[c]
    return [v[i] / a[i][i] for i in range(d)]


train = []
for n in sorted(os.listdir(RAW)):
    if not n.startswith(P):
        continue
    b = json.load(open(os.path.join(RAW, n, 'bundle.json')))
    if b['split'] != 'TRAIN':
        continue
    o = json.load(open(os.path.join(RAW, n, 'observations.json')))
    for r, ob in zip(o['request_rows'], o['observations']):
        if r['state_qualified'] and r['request_status'] == 'COMPLETED' and r['generation_mode'] == 'NATURAL_EOS':
            train.append((int(ob['input_tokens']), int(r['output_tokens_actual']), float(r['S_ms']) / 1e3))
w_lin = ols([[1.0, n, L] for L, n, _ in train], [s for _, _, s in train])
w_log = ols([[1.0, math.log1p(n), math.log1p(L)] for L, n, _ in train], [math.log(s) for _, _, s in train])
out = {'w_lin': w_lin, 'w_logN': w_log, 'n_train': len(train), 'runs': {}}
for name in RUNS:
    rows, split = rows_of(name)
    tr = {}
    for line in open(os.path.join(RAW, P + name, 'evidence', 'admission-trace.jsonl')):
        e = json.loads(line)
        if e['event_kind'] == 'FIRST_SCHEDULED':
            tr[e['engine_request_id']] = (e['monotonic_ns'] / 1e9, e['decision_id'])
    trace = hc.build_trace([v[0] for v in tr.values()], [v[1] for v in tr.values()])
    rec = {'split': split}
    for tag in ('K-lin', 'K-logN'):
        r_l, a_l, ar_l = [], [], []
        for L, n, s, eid in rows:
            t, d = tr[eid]
            if tag == 'K-lin':
                sh = w_lin[0] + w_lin[1] * n + w_lin[2] * L
                e = s - sh
            else:
                mu = w_log[0] + w_log[1] * math.log1p(n) + w_log[2] * math.log1p(L)
                sh = math.exp(mu)
                e = math.log(s) - mu
            r_l.append(e)
            a_l.append(hc.window_counts(trace[0], trace[1], t, d, t + max(sh, 0.0)))
            ar_l.append(hc.window_counts(trace[0], trace[1], t, d, t + s))
        rec[tag] = {'pred_uncentred': hc.spearman(r_l, a_l), 'realised': hc.spearman(r_l, ar_l), 'n': len(r_l)}
    out['runs'][name] = rec
    print(name, split, {k: (round(v['pred_uncentred'], 3), round(v['realised'], 3)) for k, v in rec.items() if k != 'split'})
json.dump(out, open(sys.argv[2], 'w'), indent=1, sort_keys=True)
