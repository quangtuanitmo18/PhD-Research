import json, sys
from pathlib import Path
from analysis.preregistered.raw_bundle_fields_v4 import read_run
from analysis.preregistered.diagnostics_v4 import run_window
from analysis.main.service_rate import occupancy_counts
from paper1.nvidia_capacity_cl import mu16_from_trace

C = Path.home() / "paper1-results/nvidia-campaign-v4-pilot-rental1/analysis-extract-001"
ledger = json.loads((C / "manifest/campaign-ledger.json").read_text())["runs"]
out = {"campaign_dir": str(C), "runs": {}}
counted = []
for seed in (11, 47):
    rid = f"nvidia-campaign-v4-pilot-main7b-CL-MIX1-K16-NATURAL_EOS-seed{seed}"
    meta = ledger[rid]
    raw = read_run(C, rid, expected_bundle_sha256=str(meta["bundle_sha256"]))
    ev = raw.trace_events
    r = {"split": meta.get("split"), "events": len(ev), "initial_running_ids": len(raw.initial_running_ids),
         "completed_rows": raw.completed}
    counts = occupancy_counts(ev, run_window(raw), 16, initial_running_ids=raw.initial_running_ids)
    d, t = counts[16]
    r["analysis_full_window"] = {"D16": d, "tau16_s": t, "mu16_rps": d / t}
    for skip in (100, 0):
        try:
            m = mu16_from_trace(list(ev), k=16, skip_first_completions=skip)
            r[f"mu16_from_trace_skip{skip}"] = {k: getattr(m, k) for k in m.__dataclass_fields__}
            # same window through the analysis estimator, for a like-for-like check
            from analysis.main.service_rate import Window
            c2 = occupancy_counts(ev, Window(m.window_start_ns, m.window_end_ns), 16,
                                  initial_running_ids=raw.initial_running_ids)
            d2, t2 = c2[16]
            r[f"analysis_same_window_skip{skip}"] = {"D16": d2, "tau16_s": t2, "mu16_rps": d2 / t2,
                "rel_diff_vs_mu16_from_trace": abs(d2 / t2 - m.mu16_rps) / m.mu16_rps}
            r[f"rel_diff_full_window_vs_skip{skip}"] = abs(d / t - m.mu16_rps) / m.mu16_rps
        except ValueError as exc:
            r[f"mu16_from_trace_skip{skip}"] = {"error": str(exc)}
    # do the traces carry native ns fields at all?
    r["native_fields"] = sorted({k for e in ev for k in e if k.startswith("native")})
    out["runs"][rid] = r
print(json.dumps(out, indent=1, default=str))
