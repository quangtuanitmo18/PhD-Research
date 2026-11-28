"""N1: persist() calls per request, their durations, and whether they overlap (serialized), from the
run-timings.json of each closed-loop replicate in the T9-on-2j bundle (t9-2j-traces.tgz)."""
import json, sys
from pathlib import Path

def q(xs, f):
    xs = sorted(xs); return xs[int(f * (len(xs) - 1))]

base = Path(sys.argv[1])  # the extracted t3-tmp directory
cases = {
    "chain 7B rep1": "test_full_rental_day_chain_on_0/t3/campaigns/nvidia-campaign-v4-pilot/qualification/capacity-cl/main7b/rep1",
    "scenario UNRESOLVED rep1": "estimate-scenarios0/t3/campaigns/nvidia-campaign-v4-pilot/qualification/capacity-cl/main7b.superseded-1/rep1",
    "scenario DISAGREE rep1": "estimate-scenarios0/t3/campaigns/nvidia-campaign-v4-pilot/qualification/capacity-cl/main7b.superseded-2/rep1",
    "scenario PROBE rep1": "estimate-scenarios0/t3/campaigns/nvidia-campaign-v4-pilot/qualification/capacity-cl/main7b/rep1",
    "in-process forced-error rep1": "test_forced_error_rate_is_unre0/campaigns/nvidia-campaign-v4-dev/qualification/capacity-cl/main7b/rep1",
}
for name, rel in cases.items():
    p = base / rel
    iv = sorted((c[0], c[1]) for c in json.load(open(p / "run-timings.json"))["persist"]["calls"])
    durs = [d for _, d in iv]
    span = iv[-1][0] + iv[-1][1] - iv[0][0]
    overlap = sum(1 for i in range(1, len(iv)) if iv[i][0] < iv[i - 1][0] + iv[i - 1][1])
    obs = json.load(open(p / "observations.json")); obs = obs["observations"] if isinstance(obs, dict) else obs
    n = len(obs)
    print(f"{name}: requests={n} persist_calls={len(iv)} ({len(iv)/n:.2f}/request) median={q(durs,.5)/1e6:.1f} ms "
          f"p90={q(durs,.9)/1e6:.1f} ms max={max(durs)/1e6:.0f} ms busy_share={sum(durs)/span:.2f} "
          f"overlapping={overlap} achieved={n/(span/1e9):.1f} req/s serialized_bound={1e9/(sum(durs)/n):.1f} req/s")
