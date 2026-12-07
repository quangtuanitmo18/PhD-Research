"""C3 probe, step 1 (PILOT_ONLY, descriptive): fit on pilot-2 7B TRAIN rows with existing code, then the
signed mean-preservation check (select_service_family_v4 step 1) on OPEN-DEV SELECTION seed 47.

Reads numeric fields only (no prompt/output text). Fits TRAIN only. SELECTION is used only for the checks.
Usage: python -I -B g5_probe_fit.py <extract_dir> <code_repo> <out_pickle>
"""
from __future__ import annotations

import json
import os
import pickle
import sys
import time

EXTRACT, CODE, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, CODE)
sys.path.insert(0, os.path.join(CODE, "src"))
from analysis.main import service_model as sm  # noqa: E402
from analysis.main.length_model import fit_length, v4_contract  # noqa: E402

RAW = os.path.join(EXTRACT, "raw")
PREFIX = "nvidia-campaign-v4-pilot-"
NON_RHO = ("lognormal", "gamma", "weibull", "lognormal_q", "gamma_q", "weibull_q")
RHO = ("lognormal_rho", "gamma_rho", "weibull_rho", "lognormal_rho_q", "gamma_rho_q", "weibull_rho_q")
# G5 cells = OPEN-DEV SELECTION (pilot: seed 47 only)
G5_RUNS = ("main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed47", "main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed47",
           "main7b-OPEN-DEV-RHO092-S-NATURAL_EOS-seed47")
SUPP_RUNS = ("main7b-OPEN-DEV-LONG-RHO092-NATURAL_EOS-seed47",)


def load(name: str) -> dict:
    d = os.path.join(RAW, PREFIX + name) if not name.startswith(PREFIX) else os.path.join(RAW, name)
    obs = json.load(open(os.path.join(d, "observations.json")))
    b = json.load(open(os.path.join(d, "bundle.json")))
    rows = []
    for r, o in zip(obs["request_rows"], obs["observations"], strict=True):
        assert r["request_id"] == o["request_id"]
        rows.append({
            "run_id": b["run_id"], "split": b["split"], "generation_mode": r["generation_mode"],
            "input_tokens": int(o["input_tokens"]), "output_tokens": int(r["output_tokens_actual"]),
            "output_max_tokens": int(r["output_tokens_max"]), "c_adm": int(r["C_adm"]), "q_adm": int(r["Q_adm"]),
            "service_s": float(r["S_ms"]) / 1e3, "wait_s": float(r["W_ms"]) / 1e3, "total_s": float(r["T_ms"]) / 1e3,
            "offset_s": float(o["scheduled_offset_s"]), "request_id": r["request_id"],
            "ok": bool(r["state_qualified"]) and r["request_status"] == "COMPLETED",
            "rho_target": (b.get("warmup_plan") or {}).get("rho_nominal"),
        })
    return {"name": name, "split": b["split"], "stage": b["stage"], "cell": b["cell_id"], "seed": b["replicate_seed"],
            "model": b["model_id"], "rho": (b.get("warmup_plan") or {}).get("rho_nominal"), "rows": rows}


def main() -> None:
    t0 = time.time()
    runs = [load(n) for n in sorted(os.listdir(RAW))]
    by = {r["name"].removeprefix(PREFIX): r for r in runs}
    train_kernel, train_rho = [], []
    for r in runs:
        if r["model"] != "main7b" or r["split"] != "TRAIN":
            continue
        if not (r["stage"].startswith("CL-MIX1") or r["stage"].startswith("OPEN-DEV")):
            continue  # Plan D open question 1: CL-MIX1 + OPEN-DEV; E1 FIXED and PILOT-E6 excluded
        for q in r["rows"]:
            if q["ok"] and q["generation_mode"] == "NATURAL_EOS":
                train_kernel.append(q)
                if r["stage"].startswith("OPEN-DEV"):
                    train_rho.append(q)
    sel = [q for n in G5_RUNS for q in by[n]["rows"] if q["ok"]]
    info = {"n_train_kernel": len(train_kernel), "n_train_rho": len(train_rho), "n_selection_g5": len(sel),
            "train_runs": sorted({q["run_id"].removeprefix(PREFIX) for q in train_kernel})}
    t1 = time.time()
    length = fit_length(train_kernel, v4_contract())
    info["fit_length_s"] = time.time() - t1
    models, checks, failures = {}, {}, {}
    for fam in NON_RHO + RHO:
        tr = train_rho if fam in RHO else train_kernel
        try:
            m = sm.fit_service(tr, fam, v4_contract())
            models[fam] = m
            checks[fam] = sm.mean_preservation_check(m, sel)
        except (ValueError, ZeroDivisionError, OverflowError) as exc:
            failures[fam] = str(exc)
    smear = {}
    if not any(c["eligible"] for c in checks.values()):
        for fam, m in models.items():
            tr = train_rho if fam in RHO else train_kernel
            s = sm.duan_mean_scale(m, tr)
            mc = sm.apply_mean_scale(m, s)
            smear[fam] = {"scale": s, "check": sm.mean_preservation_check(mc, sel)}
            models[fam + "+duan"] = mc
    info.update(checks=checks, failures=failures, smearing=smear, runtime_s=time.time() - t0)
    print(json.dumps(info, indent=1, default=str))
    pickle.dump({"info": info, "length": length, "models": models, "runs": by}, open(OUT, "wb"))


if __name__ == "__main__":
    main()
