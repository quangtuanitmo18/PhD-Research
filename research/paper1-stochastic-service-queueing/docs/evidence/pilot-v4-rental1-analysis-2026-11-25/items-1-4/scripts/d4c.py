import json, statistics as st
from common import *
rid='nvidia-campaign-v4-pilot-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11'
p=CAMP/'raw'/rid
b=json.load(open(p/'bundle.json')); oc=b['outcome']; org=oc['measurement_origin_ns']
d=load_obs(rid); rr0={r['request_id']:r for r in d['request_rows']}
obs=sorted(d['observations'],key=lambda o:o['request_index'])
ev={}
for line in open(p/'evidence'/'admission-trace.jsonl'):
    e=json.loads(line); ev.setdefault(e.get('engine_request_id'),{})[e['event_kind']]=e
rows=[]
for o in obs:
    eid=rr0[o['request_id']]['engine_request_id']; e=ev[eid]
    comp=e['COMPLETED']
    rows.append(dict(i=o['request_index'],sent=(o['client_send_ns']-org)/1e9,
       queued=(e['QUEUED']['native_queued_ns']-org)/1e9, sched=(e['FIRST_SCHEDULED']['native_scheduled_ns']-org)/1e9,
       eng_done=(comp['native_output_envelope_ns']-org)/1e9, cli_done=(o['completion_ns']-org)/1e9,
       cli_first=(o['first_token_ns']-org)/1e9, comp_log=(comp['monotonic_ns']-org)/1e9))
tail=[(r['cli_done']-r['eng_done'])*1000 for r in rows]
print('client completion - engine output envelope ms: median %.2f p99 %.2f max %.1f'%(st.median(tail),sorted(tail)[int(.99*len(tail))],max(tail)))
print('Requests overlapping stall window 112.0-113.0 (client side):')
for r in rows:
    if r['sent']<113.2 and r['cli_done']>112.0:
        print(' idx %3d sent %.3f queued %.3f first_tok_cli %.3f eng_done %.3f cli_done %.3f (cli-eng %.1f ms) queued-sent %.1f ms'%(r['i'],r['sent'],r['queued'],r['cli_first'],r['eng_done'],r['cli_done'],(r['cli_done']-r['eng_done'])*1000,(r['queued']-r['sent'])*1000))
