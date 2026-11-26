"""Time and cost per option. Run time = n / (rho * lambda_cap) + overhead (warm-up ~41 s in the pilot long
runs + drain and end-of-run tail, taken as 90 s in total). Rate from analysis-extract-001/main.json."""
import json, os
main = json.load(open(os.path.expanduser('~/paper1-results/nvidia-campaign-v4-pilot-rental1/analysis-extract-001/main.json')))
RATE = float(main['hourly_rate_usd'])
LCAP = 3.71875
OVER = 90.0
SEEDS = 6
BASE_OTHER = SEEDS * (2000 * 3 + 10000)  # 0.20/0.40/0.60 at 2 000 and 0.75 at 10 000 (floors)
CAP = 220000
rows = []
for rho in (0.85, 0.92):
    for n in (10000, 20000, 40000):
        run_s = n / (rho * LCAP) + OVER
        rows.append(dict(rho=rho, n=n, run_h=run_s / 3600, six_h=SEEDS * run_s / 3600, six_usd=SEEDS * run_s / 3600 * RATE))
options = []
for n85 in (2000, 10000, 20000, 40000):
    for n92 in (10000, 20000, 40000):
        tot = BASE_OTHER + SEEDS * (n85 + n92)
        h = SEEDS * ((n85 / (0.85 * LCAP) + OVER) + (n92 / (0.92 * LCAP) + OVER)) / 3600
        options.append(dict(n_085=n85, n_092=n92, e3_total_completions=tot, under_cap=tot <= CAP,
                             gpu_h_085_092=h, usd_085_092=h * RATE))
out = dict(hourly_rate_usd=RATE, overhead_s_per_run=OVER, lambda_cap=LCAP, per_cell=rows, options=options,
           base_other_loads_completions=BASE_OTHER, cap=CAP)
json.dump(out, open('cost.json', 'w'), indent=1)
for r in rows:
    print(r)
for o in options:
    print(o)
