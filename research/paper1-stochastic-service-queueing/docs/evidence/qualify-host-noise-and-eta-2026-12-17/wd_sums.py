"""Sum of expected warm-up and drain (L6 inputs) per campaign with the pilot-2 prior and pilot-2 lambda_cap. Read only."""
import json, math, sys
from pathlib import Path
from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_feasibility import compute_warmup_timeouts, load_timing_prior_file, build_feasibility_report
EX = Path.home() / "paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001"
est = json.loads((EX / "estimate.json").read_text())
caps = {m: float(c["lambda_cap_hat_rps"]) for m, c in est["capacities"].items()}
prior, sha = load_timing_prior_file(Path("tests/data/pilot2-timing-prior.json"))
print("prior sha", sha)
for p in sys.argv[1:]:
    runs = list(expand_runs(load_campaign(Path(p))))
    try:
        t = compute_warmup_timeouts(runs, timing_prior=prior, lambda_cap_by_model=caps, gpu_name="NVIDIA A100-SXM4-80GB")
    except ValueError as e:
        print(p, "REFUSED", e); continue
    rep = build_feasibility_report(runs, t, eta_upper_seconds=None, max_seconds=1e9, max_usd=1e9, hourly_rate_usd=2.19)
    w, d = rep["sum_expected_warmup_s"], rep["sum_expected_drain_s"]
    minw = min((r["warmup_ratio"] for r in rep["runs"].values() if r["warmup_ratio"] is not None), default=None)
    mind = min((r["drain_ratio"] for r in rep["runs"].values() if r["drain_ratio"] is not None), default=None)
    print(p, "runs", len(runs), "warmup_s", round(w, 1), "drain_s", round(d, 1), "sum_h", round((w + d) / 3600, 3),
          "min warmup ratio", minw and round(minw, 2), "min drain ratio", mind and round(mind, 2))
