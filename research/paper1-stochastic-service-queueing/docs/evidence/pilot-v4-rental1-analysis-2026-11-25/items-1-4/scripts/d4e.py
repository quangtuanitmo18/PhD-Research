import json, statistics as st
from common import *
rid='nvidia-campaign-v4-pilot-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11'
p=CAMP/'raw'/rid
org=json.load(open(p/'bundle.json'))['outcome']['measurement_origin_ns']
d=load_obs(rid); rr0={r['request_id']:r for r in d['request_rows']}
q={}
for l in open(p/'evidence'/'admission-trace.jsonl'):
    e=json.loads(l)
    if e['event_kind']=='QUEUED': q[e['engine_request_id']]=e
rows=[]
for o in sorted(d['observations'],key=lambda o:o['request_index']):
    e=q[rr0[o['request_id']]['engine_request_id']]
    rows.append((o['request_index'],(o['client_send_ns']-org)/1e9,(e['native_queued_ns']-o['client_send_ns'])/1e6,o['max_tokens'],o['input_tokens']))
big=[r for r in rows if r[2]>60]
print('n gap>60ms',len(big),'of',len(rows))
for r in big: print(' idx %d sent_off %.3f gap %.1f ms max_tokens %d input %d'%r)
print('gap by max_tokens medians', {m:round(st.median([r[2] for r in rows if r[3]==m]),1) for m in (32,128,256,512)})
