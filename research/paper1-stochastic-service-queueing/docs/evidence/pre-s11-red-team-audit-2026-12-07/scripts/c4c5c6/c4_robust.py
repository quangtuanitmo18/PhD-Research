"""C4 robustness: hazard fitted on CL-MIX1 + OPEN-DEV TRAIN only (Plan D open question 1 proposal). E[N], P(N=M) only."""
import sys
sys.argv = [sys.argv[0], sys.argv[1], '/dev/null']
import importlib.util
spec = importlib.util.spec_from_file_location('c4', sys.argv[0].replace('c4_robust.py', 'c4_length_bias.py'))
c4 = importlib.util.module_from_spec(spec); spec.loader.exec_module(c4)
from analysis.main.length_model import fit_length, pmf, v4_contract
rows = c4.load_rows(c4.load_inventory())
train = [r for r in rows if r['split'] == 'TRAIN' and r['stage'] in ('CL-MIX1', 'OPEN-DEV')]
lm = fit_length(train, v4_contract())
print('fit rows', len(train), 'weights', lm.weights)
for lab, sub in (('TRAIN fit set', train), ('SEL OPEN-DEV', [r for r in rows if r['split']=='SELECTION' and r['stage']=='OPEN-DEV'])):
    for b in (64, 256, 1024, 4096):
        rs = [r for r in sub if r['l_bin'] == b]
        en = sum(r['output_tokens'] for r in rs)/len(rs); pc = sum(r['output_tokens']==1024 for r in rs)/len(rs)
        h = [pmf(lm, {'input_tokens': r['input_tokens']}, {}, 1024) for r in rs]
        print(lab, b, len(rs), 'EN obs %.1f haz %.1f' % (en, sum(sum(k*p for k,p in enumerate(q)) for q in h)/len(rs)), 'Pcap obs %.3f haz %.3f' % (pc, sum(q[1024] for q in h)/len(rs)))
