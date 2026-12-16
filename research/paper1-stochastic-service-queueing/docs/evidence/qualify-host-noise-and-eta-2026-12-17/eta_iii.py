"""Reading (iii): variable_seconds of a campaign via estimate_campaign_eta_from_probes, inputs as the estimate
command builds them (nvidia_commands.py:5093-5143), with pilot-2 lambda_cap per model. Read only."""
import json
import sys
from pathlib import Path

from paper1.nvidia_calibration import estimate_campaign_eta_from_probes
from paper1.nvidia_contract import ArrivalMode, expand_runs, load_campaign
from paper1.nvidia_workload import (
    map_e4_integrated_intensity,
    request_sequence_sources,
    reuses_arrival_schedule,
    unit_increments,
)

OPEN = {ArrivalMode.POISSON_RHO, ArrivalMode.PERIODIC_POISSON, ArrivalMode.GAMMA_RENEWAL}
EXTRACT = Path.home() / "paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001"


def lam_caps():
    est = json.loads((EXTRACT / "estimate.json").read_text())
    return {m: float(c["lambda_cap_hat_rps"]) for m, c in est["capacities"].items()}, est["eta_estimate"]


def last_unit(run, sources):
    src = sources.get(run.run_id, run)
    arr = src if (src is not run and reuses_arrival_schedule(run, src)) else run
    it = unit_increments(arr.run_id, "MEASUREMENT", arr.arrival_mode, arr.interarrival_shape)
    cum = 0.0
    for _ in range(int(run.attempt_budget)):
        cum += next(it)
    return cum


def campaign_eta(cfg_path, rates):
    cfg = load_campaign(Path(cfg_path))
    runs = list(expand_runs(cfg))
    sources = request_sequence_sources(runs)
    budgets, offsets, detail = {}, {}, []
    for r in runs:
        if r.model_id not in rates:
            raise SystemExit(f"NO RATE for model {r.model_id} (run {r.run_id})")
        lam = rates[r.model_id]
        if r.arrival_mode not in OPEN:
            budgets[r.model_id] = budgets.get(r.model_id, 0) + int(r.attempt_budget)
            detail.append((r.run_id, "closed", int(r.attempt_budget), int(r.attempt_budget) / lam))
        else:
            u = last_unit(r, sources)
            if str(r.stage) == "E4":
                off = map_e4_integrated_intensity(u, lambda_cap=lam)
            else:
                rho = float(r.rho_nominal or 0.4)
                off = u / (rho * lam)
            offsets[r.run_id] = off
            detail.append((r.run_id, "open", int(r.attempt_budget), off + 60.0))
    eta = estimate_campaign_eta_from_probes(rates, attempt_budgets=budgets or None,
                                            open_loop_last_offsets_s=offsets, hourly_rate_usd=2.19)
    return eta, budgets, offsets, detail


if __name__ == "__main__":
    rates, pilot_eta = lam_caps()
    print("lambda_cap pilot 2:", rates)
    for p in sys.argv[1:]:
        eta, budgets, offsets, detail = campaign_eta(p, rates)
        print("==", p)
        print(" closed budgets by model:", budgets)
        print(" open runs:", len(offsets), "sum(offset+60) s:", round(sum(o + 60 for o in offsets.values()), 1))
        print(" variable_seconds:", round(eta["variable_seconds"], 1), "h", round(eta["variable_seconds"] / 3600, 3))
        print(" upper_planning_seconds:", round(eta["upper_planning_seconds"], 1), "h",
              round(eta["upper_planning_seconds"] / 3600, 3))
        if "--detail" in sys.argv[0:1] or True:
            pass
    print("pilot-2 recorded eta:", pilot_eta["variable_seconds"], pilot_eta["upper_planning_seconds"])
