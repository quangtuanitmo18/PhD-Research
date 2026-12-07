"""H3 amendment, part (b): calibrate the Monte Carlo worlds from pilot-2 main7b TRAIN rows only.

Usage: python -I -B calibrate_worlds.py <extract_dir> <pilot2_h3_json> <out_json>
Writes numbers only: (L, N) mark pairs, regression weights, medians. No text. SELECTION never read
for calibration (TRAIN bundles only; split checked per run).
- marks: (input tokens L, output tokens N) of completed, state-qualified NATURAL_EOS TRAIN rows;
- Null A: the M3 lognormal kernel fitted by pilot2_check.py (analysis.main.service_model.fit_service);
- Null B: ln TTFT ~ [1, ln(1+L), ln C_adm]; ln TPOT ~ [1, ln C_adm, ln(1+L)], TPOT = decode/(N-1),
  rows with N >= 2; independent normal residuals with the fitted RMS;
- C1/C2: tpot(c) = median per-request TPOT of CL-MIX1 K01/K04/K16 seed-11 (TRAIN) runs, piecewise
  linear in c as in the planning harness; prefill time P(L) = exp(a + b ln(1+L)) fitted on the
  CL-MIX1 K01 seed-11 TTFT (c = 1).
"""
from __future__ import annotations

import json
import math
import os
import statistics as st
import sys

RAW = os.path.join(sys.argv[1], 'raw')
P2 = json.load(open(sys.argv[2]))
PREFIX = 'nvidia-campaign-v4-pilot-main7b-'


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
    w = [v[i] / a[i][i] for i in range(d)]
    res = [t - math.fsum(wi * xi for wi, xi in zip(w, x)) for x, t in zip(X, y)]
    return w, math.sqrt(math.fsum(e * e for e in res) / len(res))


def train_runs():
    for n in sorted(os.listdir(RAW)):
        if not n.startswith(PREFIX):
            continue
        b = json.load(open(os.path.join(RAW, n, 'bundle.json')))
        if b['split'] != 'TRAIN':
            continue
        o = json.load(open(os.path.join(RAW, n, 'observations.json')))
        rows = []
        for r, ob in zip(o['request_rows'], o['observations']):
            if r['state_qualified'] and r['request_status'] == 'COMPLETED' and r['generation_mode'] == 'NATURAL_EOS':
                rows.append({'L': int(ob['input_tokens']), 'N': int(r['output_tokens_actual']), 'c': int(r['C_adm']),
                             'ttft': ob['api_ttft_after_schedule_ms'], 'dec': ob['api_decode_ms']})
        if rows:
            yield n.removeprefix(PREFIX), rows


def main() -> None:
    runs = dict(train_runs())
    allrows = [q for rows in runs.values() for q in rows]
    marks = [[q['L'], q['N']] for q in allrows]
    k = P2['kernels']['main7b']['lognormal']
    b_rows = [q for q in allrows if q['N'] >= 2 and q['ttft'] and q['dec'] and q['ttft'] > 0 and q['dec'] > 0]
    w_tt, s_tt = ols([[1.0, math.log1p(q['L']), math.log(q['c'])] for q in b_rows], [math.log(q['ttft'] / 1e3) for q in b_rows])
    w_tp, s_tp = ols([[1.0, math.log(q['c']), math.log1p(q['L'])] for q in b_rows],
                     [math.log(q['dec'] / 1e3 / (q['N'] - 1)) for q in b_rows])
    tpot = {}
    for c in (1, 4, 16):
        rows = runs[f'CL-MIX1-K{c:02d}-NATURAL_EOS-seed11']
        tpot[c] = st.median(q['dec'] / 1e3 / (q['N'] - 1) for q in rows if q['N'] >= 2 and q['dec'])
    k01 = [q for q in runs['CL-MIX1-K01-NATURAL_EOS-seed11'] if q['ttft']]
    w_pf, s_pf = ols([[1.0, math.log1p(q['L'])] for q in k01], [math.log(q['ttft'] / 1e3) for q in k01])
    out = {'train_runs': sorted(runs), 'n_marks': len(marks), 'marks_L_N': marks,
           'nullA_kernel': {'weights_natural': k['weights_natural'], 'sigma': k['dispersion'],
                            'features': '[1, ln(1+L), ln(1+N), ln C_adm]'},
           'nullB': {'ttft_w': w_tt, 'ttft_sigma': s_tt, 'ttft_features': '[1, ln(1+L), ln C_adm]',
                     'tpot_w': w_tp, 'tpot_sigma': s_tp, 'tpot_features': '[1, ln C_adm, ln(1+L)]', 'n_rows': len(b_rows)},
           'tpot_median_s': {str(c): v for c, v in tpot.items()},
           'prefill': {'w': w_pf, 'resid_sd': s_pf, 'features': '[1, ln(1+L)]', 'n_rows': len(k01)},
           'mean_N': st.fmean(q['N'] for q in allrows), 'mean_L': st.fmean(q['L'] for q in allrows)}
    json.dump(out, open(sys.argv[3], 'w'), sort_keys=True)
    print({k: v for k, v in out.items() if k != 'marks_L_N'})


if __name__ == '__main__':
    main()
