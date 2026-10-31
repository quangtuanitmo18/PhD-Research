"""Independent arithmetic/accounting checks; no new model fit."""
import hashlib
import json
import math
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).parent
PROJECT = Path('/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing')
base = PROJECT/'results/reports/2026-09-23-mac-client-fit-spike/checked'
rows = json.loads((base/'evidence.json').read_text())['rows']
old = json.loads((base/'results.json').read_text())
result = json.loads((ROOT/'diagnostics.json').read_text())
close = lambda a,b: math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-10)
for cell in result['cap32_equal_actual_token_comparison']:
    for seed, summary in cell['runs'].items():
        rs = [r for r in rows if r['seed']==int(seed) and r['lin']==cell['lin'] and r['cap']==32]
        assert len(rs)==20 and {r['n'] for r in rs}=={32}
        assert close(mean(r['y_s'] for r in rs), summary['total_mean_s'])
        assert close(mean(r['ttft_s'] for r in rs), summary['ttft_mean_s'])
        assert close(summary['total_mean_s']-summary['ttft_mean_s'], summary['after_first_content_mean_s'])
    for key,v in cell['change47_vs29_pct'].items():
        assert close(v,100*(cell['runs']['47'][key]/cell['runs']['29'][key]-1))
parts = result['parts_same_OLS_design']
total_bias = old['modes']['actual_output_diagnostic']['candidates']['additive']['evaluation47']['bias_s']
assert close(sum(p['evaluations']['47']['bias_pred_minus_observed_s'] for p in parts.values()),total_bias)
for p in parts.values():
    beta=p['coefficients_scaled']
    for seed,summary in p['evaluations'].items():
        rs=[r for r in rows if r['seed']==int(seed)]
        pred=mean(beta[0]+beta[1]*r['lin']/1000+beta[2]*r['n']/100+beta[3]*r['cap']/100 for r in rs)
        assert close(pred,summary['predicted_mean_s'])
for item in result['family_order_confounding']:
    rs=[r for r in rows if r['seed']==item['seed'] and r['family']==item['family']]
    assert (min(r['order'] for r in rs),max(r['order'] for r in rs))==(item['order_min'],item['order_max'])
    assert len(rs)==120
for source,digest in result['inspected_source_sha256'].items():
    assert hashlib.sha256(Path(source).read_bytes()).hexdigest()==digest
print('PASS: 4 matched-token cells across 3 seeds; client interval decomposition; source hashes; family/order confounding.')
