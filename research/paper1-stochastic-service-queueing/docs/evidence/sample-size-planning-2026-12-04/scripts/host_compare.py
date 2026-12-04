"""Host comparison at c = 1: per-token decode time from E1 FIXED_LENGTH cells (pilot 1, pilot 2) and the
step-2 probe phase b (c = 1). Numeric fields only; no prompt text is read or printed."""
import json, glob, statistics as st, sys, random
def e1(root):
    out = {}
    for f in sorted(glob.glob(root + '/raw/*E1-P0*-FIXED_LENGTH-seed*/observations.json')):
        d = json.load(open(f)); cell = d['cell_id']; seed = d['replicate_seed']
        per_tok = [o['api_decode_ms'] / (o['output_tokens_actual'] - 1) for o in d['observations']
                   if o.get('completed') and o.get('output_tokens_actual', 0) > 1 and o.get('api_decode_ms') is not None]
        ttft = [o['api_ttft_after_schedule_ms'] for o in d['observations'] if o.get('completed') and o.get('api_ttft_after_schedule_ms') is not None]
        out[(cell, seed)] = dict(n=len(per_tok), tpot_med=st.median(per_tok), tpot_mean=st.fmean(per_tok), ttft_med=st.median(ttft),
                                 out=d['observations'][0]['output_tokens_max'], inp=d['observations'][0]['input_tokens'])
    return out
def boot_ci(xs, reps=2000, seed=7):
    r = random.Random(seed); m = []
    for _ in range(reps):
        s = [xs[r.randrange(len(xs))] for _ in xs]; m.append(st.median(s))
    m.sort(); return m[int(0.025 * reps)], m[int(0.975 * reps)]
p1 = e1('/Users/quangtuan/paper1-results/nvidia-campaign-v4-pilot-rental1/analysis-extract-001')
p2 = e1('/Users/quangtuan/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001')
print('cell seed | input output | pilot1 n tpot_med ms ttft_med ms | pilot2 n tpot_med ms ttft_med ms | ratio p2/p1 tpot')
for k in sorted(set(p1) | set(p2)):
    a, b = p1.get(k), p2.get(k)
    fa = f"{a['n']:4d} {a['tpot_med']:7.3f} {a['ttft_med']:7.1f}" if a else '   -       -       -'
    fb = f"{b['n']:4d} {b['tpot_med']:7.3f} {b['ttft_med']:7.1f}" if b else '   -       -       -'
    io = (a or b)
    ratio = f"{b['tpot_med']/a['tpot_med']:.3f}" if a and b else '-'
    print(f"{k[0]} {k[1]:3d} | {io['inp']:5d} {io['out']:5d} | {fa} | {fb} | {ratio}")
# step-2 probe phase b, c = 1: slope of latency on output tokens (decode time per token), and latency/n
rows = [json.loads(l) for l in open('/Users/quangtuan/paper1-results/step2-probe-2026-11-25/results/results-main7b.jsonl')]
b = [r for r in rows if r['phase'] == 'b' and r['concurrency'] == 1 and r['http_error'] is None and r['n'] > 1]
x = [r['n'] for r in b]; y = [(r['t_finish'] - r['t_send']) * 1000 for r in b]
mx, my = st.fmean(x), st.fmean(y)
slope = sum((xi - mx) * (yi - my) for xi, yi in zip(x, y)) / sum((xi - mx) ** 2 for xi in x)
print(f"\nstep-2 probe (pod of 2026-11-25), phase b c=1: n={len(b)} slope latency~n = {slope:.3f} ms/token, intercept {my - slope*mx:.1f} ms; median latency/n {st.median([yi/xi for xi,yi in zip(x,y)]):.3f} ms")
