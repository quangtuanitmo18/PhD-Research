import json, pickle
from common import *
lags=pickle.load(open('lags.pkl','rb')); md=['| run | request idx | planned offset (s) | lag (ms) |','|---|---|---|---|']
for rid,L in lags.items():
    d=load_obs(rid); ob=sorted(d['observations'],key=lambda o:o['request_index'])
    for i,l in enumerate(L):
        if l>10: md.append(f"| {short(rid).replace('-NATURAL_EOS','')} | {i} | {ob[i]['scheduled_offset_s']:.3f} | {l:.1f} |")
open('d4_big_all.md','w').write('\n'.join(md)); print('\n'.join(md))
