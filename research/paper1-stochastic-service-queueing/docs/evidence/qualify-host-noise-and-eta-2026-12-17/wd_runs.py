import json, sys
from pathlib import Path
from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_feasibility import compute_warmup_timeouts, load_timing_prior_file
EX = Path.home() / "paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001"
est = json.loads((EX / "estimate.json").read_text())
caps = {m: float(c["lambda_cap_hat_rps"]) for m, c in est["capacities"].items()}
prior, _ = load_timing_prior_file(Path("tests/data/pilot2-timing-prior.json"))
for p in sys.argv[1:]:
    runs = list(expand_runs(load_campaign(Path(p))))
    t = compute_warmup_timeouts(runs, timing_prior=prior, lambda_cap_by_model=caps, gpu_name="NVIDIA A100-SXM4-80GB")
    print("==", p)
    for r in runs:
        e = t[r.run_id]
        print(f"  {r.run_id[len('nvidia-campaign-v4-'):]:70s} {r.arrival_mode.value:14s} n={r.attempt_budget:5d} W+D h {(e['expected_warmup_s']+e['expected_drain_s'])/3600:.3f} src {e['source']}")
