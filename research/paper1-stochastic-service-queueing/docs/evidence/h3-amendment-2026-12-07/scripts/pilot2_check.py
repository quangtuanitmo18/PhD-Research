"""H3 amendment, part (a): the fixed rule applied to the pilot-2 open-loop runs (PILOT_ONLY, descriptive).

Usage: python -I -B pilot2_check.py <extract_dir> <code_repo> <out_json> [n_perm]
  extract_dir = ~/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001 (read only)
  code_repo   = .../paper1-main-campaign-code/research/paper1-stochastic-service-queueing (read only;
                analysis.main.service_model.fit_service and service_distribution_spec are imported)
Reads only numeric/structural fields (token counts, timings, ids, decision ids). No prompt/output text.
Kernels are fitted on pilot-2 TRAIN rows only (per model); SELECTION rows are never used for fitting.
"""
from __future__ import annotations

import json
import math
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import h3_common as hc  # noqa: E402

EXTRACT, CODE, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
N_PERM = int(sys.argv[4]) if len(sys.argv) > 4 else 200
sys.path.insert(0, CODE)
from analysis.main import service_model as sm  # noqa: E402
from analysis.main.length_model import v4_contract  # noqa: E402

RAW = os.path.join(EXTRACT, 'raw')
PERM_SEED = 20261207
FAMILIES = ('lognormal', 'gamma', 'weibull')
OPEN_LOOP = [
    'main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11', 'main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed47',
    'main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed11', 'main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed47',
    'main7b-OPEN-DEV-RHO092-NATURAL_EOS-seed11', 'main7b-OPEN-DEV-RHO092-S-NATURAL_EOS-seed47',
    'main7b-OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11', 'main7b-OPEN-DEV-LONG-RHO092-NATURAL_EOS-seed47',
    'main7b-OPEN-DEV-NOSAMPLER-RHO092-NATURAL_EOS-seed47', 'external3b-OPEN-DEV-3B-RHO075-NATURAL_EOS-seed11',
    'main7b-PILOT-E6-BURST075-NATURAL_EOS-seed11',
]
PREFIX = 'nvidia-campaign-v4-pilot-'


def load_run(name: str) -> dict:
    d = os.path.join(RAW, name)
    obs = json.load(open(os.path.join(d, 'observations.json')))
    bundle = json.load(open(os.path.join(d, 'bundle.json')))
    rows, ob = obs['request_rows'], obs['observations']
    assert [r['request_id'] for r in rows] == [o['request_id'] for o in ob]
    trace, trace_native, fin_native = {}, {}, {}
    kinds, domains, foreign = {}, set(), 0
    run_id = bundle['run_id']
    with open(os.path.join(d, 'evidence', 'admission-trace.jsonl')) as fh:
        for line in fh:
            e = json.loads(line)
            kinds[e['event_kind']] = kinds.get(e['event_kind'], 0) + 1
            domains.add(e.get('clock_domain_id'))
            ext = e.get('external_request_id') or ''
            if not ext.startswith('chatcmpl-' + run_id + '-measurement-'):
                foreign += 1
            if e['event_kind'] == 'FIRST_SCHEDULED':  # READMITTED or other kinds never count
                assert e['engine_request_id'] not in trace
                trace[e['engine_request_id']] = (e['monotonic_ns'], e['decision_id'])
                trace_native[e['engine_request_id']] = (e['native_scheduled_ns'], e['decision_id'])
            elif e['event_kind'] == 'COMPLETED':
                fin_native[e['engine_request_id']] = e['native_output_envelope_ns']
    row_eids = {r['engine_request_id'] for r in rows}
    reqs = []
    for r, o in zip(rows, ob):
        eid = r['engine_request_id']
        s_native = (fin_native[eid] - trace_native[eid][0]) / 1e9 if eid in fin_native and eid in trace_native else None
        reqs.append({
            's_native': s_native,
            'eid': r['engine_request_id'], 'L': int(o['input_tokens']), 'N': int(r['output_tokens_actual']),
            'c_adm': int(r['C_adm']), 'q_adm': int(r['Q_adm']), 'S': float(r['S_ms']) / 1e3,
            'ok': bool(r['state_qualified']) and r['request_status'] == 'COMPLETED',
            'mode': r['generation_mode'],
            'ttft_ms': o.get('api_ttft_after_schedule_ms'), 'decode_ms': o.get('api_decode_ms'),
        })
    wp = bundle.get('warmup_plan') or {}
    return {'name': name, 'model': bundle['model_id'], 'split': bundle['split'], 'stage': bundle['stage'],
            'cell': bundle['cell_id'], 'seed': bundle['replicate_seed'], 'rho': wp.get('rho_nominal'),
            'lambda_cap': wp.get('lambda_cap'), 'rate': wp.get('arrival_rate_rps'), 'reqs': reqs, 'trace': trace,
            'trace_native': trace_native,
            'trace_audit': {'event_kinds': kinds, 'clock_domain_ids': sorted(str(x) for x in domains),
                            'events_not_of_this_run_measurement': foreign,
                            'first_scheduled_not_in_request_rows': len(set(trace) - row_eids),
                            'request_rows_without_first_scheduled': len(row_eids - set(trace)),
                            'max_abs_S_native_minus_S_ms_ms': max(abs(q['s_native'] * 1e3 - q['S'] * 1e3)
                                                                  for q in reqs if q['s_native'] is not None)}}


def kernel_rows(runs: list[dict], model: str) -> list[dict]:
    out = []
    for run in runs:
        if run['model'] != model or run['split'] != 'TRAIN':
            continue
        for q in run['reqs']:
            if q['ok'] and q['mode'] == 'NATURAL_EOS' and q['S'] > 0:
                out.append({'split': 'TRAIN', 'generation_mode': 'NATURAL_EOS', 'input_tokens': q['L'],
                            'output_tokens': q['N'], 'c_adm': q['c_adm'], 'q_adm': q['q_adm'], 'service_s': q['S']})
    return out


def predict(model, q) -> tuple[float, float, str, tuple]:
    spec = sm.service_distribution_spec(model, {'input_tokens': q['L'], 'generation_mode': 'NATURAL_EOS'},
                                        {'c_adm': q['c_adm'], 'q_adm': q['q_adm']}, q['N'])
    es, elns = hc.spec_moments(spec.kind, tuple(spec.parameters))
    return es, elns, spec.kind, tuple(spec.parameters)


def param_check(model, sample) -> dict:
    """Closed-form E[S] vs sm.distribution_moments; closed-form E[ln S] vs a quantile integral
    (mean of ln Q(p) over a 4 000-point midpoint grid, sm.distribution_quantile)."""
    worst_es, worst_elns = 0.0, 0.0
    for q in sample:
        spec = sm.service_distribution_spec(model, {'input_tokens': q['L'], 'generation_mode': 'NATURAL_EOS'},
                                            {'c_adm': q['c_adm'], 'q_adm': q['q_adm']}, q['N'])
        es, elns = hc.spec_moments(spec.kind, tuple(spec.parameters))
        es_code = sm.distribution_moments(spec)[0]
        m = 4000
        elns_num = math.fsum(math.log(sm.distribution_quantile(spec, (k + 0.5) / m)) for k in range(m)) / m
        worst_es = max(worst_es, abs(es / es_code - 1))
        worst_elns = max(worst_elns, abs(elns - elns_num))
    return {'max_rel_diff_ES_vs_distribution_moments': worst_es,
            'max_abs_diff_ElnS_vs_quantile_integral': worst_elns, 'n_checked': len(sample)}


def analyse(run: dict, model, lam: float, rng: random.Random) -> dict:
    eids = list(run['trace'])
    t0 = min(v[0] for v in run['trace'].values())
    t_all = [(run['trace'][e][0] - t0) / 1e9 for e in eids]
    d_all = [run['trace'][e][1] for e in eids]
    trace = hc.build_trace(t_all, d_all)
    t_sorted, members, t_max = trace
    reqs, elns_l, s_l = [], [], []
    for q in run['reqs']:
        if not q['ok']:
            continue
        es, elns, _, _ = predict(model, q)
        t_ns, dec = run['trace'][q['eid']]
        t = (t_ns - t0) / 1e9
        r = math.log(q['S']) - elns
        reqs.append((t, dec, es, r))
        elns_l.append(elns)
        s_l.append(q['S'])
    res = hc.rule_run(trace, reqs, lam)
    # reviewer-comparable: uncentred predicted window, no interior filter
    a_all = [hc.window_counts(t_sorted, members, t, d, t + sh) for t, d, sh, _ in reqs]
    r_all = [x[3] for x in reqs]
    res['uncentred_rho_r_Apred_nofilter'] = hc.spearman(r_all, a_all)
    # realised window (descriptive): j first scheduled in (t_i, t_i + S_i]
    a_real_all = [hc.window_counts(t_sorted, members, t, d, t + s) for (t, d, _, _), s in zip(reqs, s_l)]
    res['realised_rho_r_A_nofilter'] = hc.spearman(r_all, a_real_all)
    keep = [k for k, (t, _, sh, _) in enumerate(reqs) if t + sh <= t_max]
    r_k = [reqs[k][3] for k in keep]
    res['realised_rho_r_A_kept'] = hc.spearman(r_k, [a_real_all[k] for k in keep])
    # fixed-trace permutation diagnostic reference: trace held fixed; residuals permuted among kept
    # requests; S_perm,i = exp(E[ln S_i] + r_perm,i); realised window recomputed with S_perm.
    perm = []
    for _ in range(N_PERM):
        rp = r_k[:]
        rng.shuffle(rp)
        a_p = []
        for k, rr in zip(keep, rp):
            t, d, _, _ = reqs[k]
            a_p.append(hc.window_counts(t_sorted, members, t, d, t + math.exp(elns_l[k] + rr)))
        perm.append(hc.spearman(rp, a_p))
    perm.sort()
    res['perm_ref_realised'] = {'n_perm': N_PERM, 'mean': math.fsum(perm) / len(perm),
                                'q025': perm[int(0.025 * len(perm))], 'q975': perm[int(0.975 * len(perm)) - 1]}
    # same rule with t_adm from native_scheduled_ns (engine-native, R4.4) instead of monotonic_ns
    tn = run['trace_native']
    t0n = min(v[0] for v in tn.values())
    trace_n = hc.build_trace([(tn[e][0] - t0n) / 1e9 for e in eids], [tn[e][1] for e in eids])
    reqs_n = []
    for q, (_, dec, es, r) in zip([q for q in run['reqs'] if q['ok']], reqs):
        reqs_n.append(((tn[q['eid']][0] - t0n) / 1e9, dec, es, r))
    res['native_clock'] = hc.rule_run(trace_n, reqs_n, lam)
    res['n_trace'] = len(t_all)
    res['n_requests_i'] = len(reqs)
    res['multi_decision_groups'] = sum(1 for v in members.values() if len(v) > 1)
    return res


def main() -> None:
    t_start = time.time()
    names = sorted(os.listdir(RAW))
    runs = [load_run(n) for n in names]
    cap = {}
    for m in ('main7b', 'external3b'):
        cap[m] = json.load(open(os.path.join(EXTRACT, 'qualification', f'capacity-{m}.json')))['lambda_cap_hat_rps']
    out: dict = {'lambda_cap_hat_rps': cap, 'perm_seed': PERM_SEED, 'kernels': {}, 'runs': {}}
    models = {}
    for m in ('main7b', 'external3b'):
        rows = kernel_rows(runs, m)
        out['kernels'][m] = {'n_train_rows': len(rows),
                             'train_runs': sorted(r['name'].removeprefix(PREFIX) for r in runs
                                                  if r['model'] == m and r['split'] == 'TRAIN' and
                                                  any(q['mode'] == 'NATURAL_EOS' for q in r['reqs'])),
                             'features': 'v4_contract(): [1, ln(1+L), ln(1+N), ln C_adm] (no task class, no rho, no Q)'}
        for fam in FAMILIES:
            k = sm.fit_service(rows, fam, v4_contract())
            models[(m, fam)] = k
            out['kernels'][m][fam] = {'weights_natural': list(k.weights_natural), 'dispersion': k.dispersion}
            sample = [q for r in runs if r['model'] == m and r['split'] == 'TRAIN' for q in r['reqs'] if q['ok']][:40:4]
            out['kernels'][m][fam]['param_check'] = param_check(k, sample)
    for name in OPEN_LOOP:
        run = next(r for r in runs if r['name'] == PREFIX + name)
        assert abs(run['lambda_cap'] - cap[run['model']]) < 1e-12, name
        lam = run['rho'] * cap[run['model']]
        rec = {'trace_audit': run['trace_audit'], 'split': run['split'], 'stage': run['stage'], 'cell': run['cell'], 'seed': run['seed'],
               'rho_nom': run['rho'], 'lambda_r': lam, 'planned_rate_rps': run['rate'], 'families': {}}
        for fam in FAMILIES:
            rng = random.Random(hc.seed_of(PERM_SEED, name, fam))
            rec['families'][fam] = analyse(run, models[(run['model'], fam)], lam, rng)
        out['runs'][name] = rec
        print(f'{name}: R(lognormal) = {rec["families"]["lognormal"]["R"]:+.4f} ({time.time() - t_start:.0f}s)', flush=True)
    out['runtime_s'] = time.time() - t_start
    json.dump(out, open(OUT, 'w'), indent=1, sort_keys=True)


if __name__ == '__main__':
    main()
