"""Extract numeric per-request fields from pilot main7b runs. No text fields are read or written."""
import json, os, sys
BASE = os.path.expanduser('~/paper1-results/nvidia-campaign-v4-pilot-rental1/analysis-extract-001/raw')
out = {}
for run in sorted(os.listdir(BASE)):
    if 'main7b' not in run:
        continue
    p = os.path.join(BASE, run, 'observations.json')
    if not os.path.exists(p):
        print('MISSING', run); continue
    d = json.load(open(p))
    rows = {r['request_id']: r for r in d['request_rows']}
    reqs = []
    for o in d['observations']:
        r = rows.get(o['request_id'], {})
        reqs.append(dict(
            idx=o.get('request_index'), off=o.get('scheduled_offset_s'), arr=o.get('arrival_s'),
            ft=o.get('first_token_s'), done=o.get('completion_s'), L=o.get('input_tokens'),
            M=o.get('max_tokens'), N=o.get('output_tokens_actual'), fin=o.get('finish_reason'),
            itl=(o.get('raw_metrics') or {}).get('mean_itl_ms'), qms=o.get('api_queue_ms'),
            ttft_sched=o.get('api_ttft_after_schedule_ms'), dec=o.get('api_decode_ms'),
            T=r.get('T_ms'), W=r.get('W_ms'), S=r.get('S_ms'), C=r.get('C_adm'), Q=r.get('Q_adm'),
            ok=o.get('completed'), status=o.get('request_status'), pre=r.get('preemption_count')))
    out[run] = dict(split=d['split'], stage=d['stage'], cell=d['cell_id'], seed=d['replicate_seed'],
                    status=d['status'], n=len(reqs), reqs=reqs)
json.dump(out, open('pilot_numeric.json', 'w'))
for k, v in out.items():
    print(k.replace('nvidia-campaign-v4-pilot-main7b-', ''), v['split'], v['stage'], v['cell'], v['n'], v['status'])
