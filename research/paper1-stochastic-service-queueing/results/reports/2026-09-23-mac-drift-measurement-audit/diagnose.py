"""Read-only, post-evaluation diagnostics; no predictor selection or refit promotion."""
import hashlib
import json
from pathlib import Path
from statistics import mean, median

import numpy as np

PROJECT = Path('/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing')
PREVIOUS = PROJECT / 'results/reports/2026-09-23-mac-client-fit-spike/checked'
evidence = json.loads((PREVIOUS/'evidence.json').read_text())
fit_result = json.loads((PREVIOUS/'results.json').read_text())
rows = evidence['rows']
for prov in evidence['provenance'].values():
    for name, digest in prov['checksums'].items():
        assert hashlib.sha256((Path(prov['raw'])/name).read_bytes()).hexdigest() == digest

def design(rs):
    return np.array([[1,r['lin']/1000,r['n']/100,r['cap']/100] for r in rs])

train = [r for r in rows if r['seed']==29]
X = design(train)
beta = np.array(fit_result['modes']['actual_output_diagnostic']['candidates']['additive']['model']['beta'])
parts = {}
for label in ['ttft_s','after_first_content_s']:
    def value(r):
        return r['ttft_s'] if label=='ttft_s' else r['y_s']-r['ttft_s']
    y = np.array([value(r) for r in train])
    b = np.linalg.lstsq(X,y,rcond=None)[0]
    parts[label] = {'coefficients_scaled':b.tolist(), 'evaluations':{}}
    for seed in [11,29,47]:
        rs=[r for r in rows if r['seed']==seed]
        observed=np.array([value(r) for r in rs])
        pred=design(rs)@b
        parts[label]['evaluations'][str(seed)] = {'observed_mean_s':float(observed.mean()),'predicted_mean_s':float(pred.mean()),'bias_pred_minus_observed_s':float((pred-observed).mean())}
assert np.allclose(np.array(parts['ttft_s']['coefficients_scaled'])+parts['after_first_content_s']['coefficients_scaled'], beta,atol=1e-12)

cap32=[]
for lin in [64,256,1024,4096]:
    item={'lin':lin,'cap':32,'runs':{}}
    for seed in [11,29,47]:
        rs=[r for r in rows if r['seed']==seed and r['lin']==lin and r['cap']==32]
        assert len(rs)==20 and all(r['n']==32 for r in rs)
        item['runs'][str(seed)] = {'n':len(rs),'total_mean_s':mean(r['y_s'] for r in rs),'ttft_mean_s':mean(r['ttft_s'] for r in rs),'after_first_content_mean_s':mean(r['y_s']-r['ttft_s'] for r in rs)}
    a,b=item['runs']['29'],item['runs']['47']
    item['change47_vs29_pct']={key:100*(b[key]/a[key]-1) for key in ['total_mean_s','ttft_mean_s','after_first_content_mean_s']}
    cap32.append(item)

family_order=[]
for seed in [11,29,47]:
    for family in ['SUMMARIZE_NOTES','LIST_PROPERTIES']:
        rs=[r for r in rows if r['seed']==seed and r['family']==family]
        pred=design(rs)@beta
        family_order.append({'seed':seed,'family':family,'order_min':min(r['order'] for r in rs),'order_max':max(r['order'] for r in rs),'n':len(rs),'bias_pred_minus_observed_s':float((pred-np.array([r['y_s'] for r in rs])).mean())})

# Display-only rounding; do not change archived coefficients or predictor.
all_X=design(rows)
rounded = np.array([-0.045,2.10,2.06,0.00083])
rounding={'display_formula_seconds':'-0.045 + 0.00210*Lin + 0.0206*Nactual + 0.00000830*Mcap','max_abs_difference_seconds_on_720_rows':float(np.max(abs(all_X@rounded-all_X@beta)))}

envs={}
for seed,prov in evidence['provenance'].items():
    env=json.loads((Path(prov['raw'])/'evidence/environment.json').read_text())
    # Inspect only structured non-secret configuration for comparability.
    envs[seed]={k:env.get(k) for k in ['model_snapshot','model_revision','engine_version','os_version','hardware_json','serving_config_json']}
differences={k:{s:v[k] for s,v in envs.items()} for k in envs['29'] if any(v[k]!=envs['29'][k] for v in envs.values())}

files=[PROJECT/'.venv-mlx/lib/python3.12/site-packages/mlx_lm/server.py',PROJECT/'.venv-mlx/lib/python3.12/site-packages/mlx_lm/generate.py',PROJECT/'src/paper1/backends/openai_stream.py']
result={'scope':'POST_EVALUATION_CLIENT_DIAGNOSTICS_ONLY','parts_same_OLS_design':parts,'cap32_equal_actual_token_comparison':cap32,'family_order_confounding':family_order,'display_rounding':rounding,'structured_configuration_differences':differences,'inspected_source_sha256':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files},'raw_checksums_verified':30}
with (Path(__file__).parent/'diagnostics.json').open('x') as f:
    json.dump(result,f,indent=2,allow_nan=False)
print(json.dumps(result,indent=2))
