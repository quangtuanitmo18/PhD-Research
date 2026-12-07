"""C4: per-L_bin specification check of fit_length(v4_contract()) on Pilot 2 main7b (PILOT_ONLY).

Reads only numeric/structural fields (token counts, S_ms, C_adm, Q_adm, ids, l_bin). No prompt text.
Fits on main7b TRAIN NATURAL_EOS rows only; SELECTION rows are only scored.
Usage: python -B c4_length_bias.py <extract_dir> <out_json>
"""
from __future__ import annotations

import json
import math
import os
import sys
from collections import defaultdict

from analysis.main import service_model as sm
from analysis.main.length_model import fit_length, pmf, v4_contract

EXTRACT, OUT = sys.argv[1], sys.argv[2]
RAW = os.path.join(EXTRACT, "raw")
BINS = (64, 256, 1024, 4096)


def load_inventory() -> dict[str, dict]:
    inv = {}
    for f in ("measurement-closed-inventory.jsonl", "measurement-open-skeleton.jsonl"):
        with open(os.path.join(EXTRACT, "workload", "workloads", f)) as fh:
            for line in fh:
                r = json.loads(line)
                inv[r["request_id"]] = {"l_bin": int(r["l_bin"]), "prompt_id": r["prompt_id"],
                                        "split": r["split"], "cap": int(r["output_tokens_max"])}
    return inv


def load_rows(inv) -> list[dict]:
    out = []
    for name in sorted(os.listdir(RAW)):
        d = os.path.join(RAW, name)
        b = json.load(open(os.path.join(d, "bundle.json")))
        if b["model_id"] != "main7b":
            continue
        obs = json.load(open(os.path.join(d, "observations.json")))
        for r, o in zip(obs["request_rows"], obs["observations"], strict=True):
            assert r["request_id"] == o["request_id"]
            if r["generation_mode"] != "NATURAL_EOS" or r["request_status"] != "COMPLETED":
                continue
            meta = inv[r["request_id"]]
            assert meta["split"] == b["split"]
            out.append({
                "run": name, "stage": b["stage"], "split": b["split"], "seed": b["replicate_seed"],
                "request_id": r["request_id"], "prompt_id": meta["prompt_id"], "l_bin": meta["l_bin"],
                "generation_mode": "NATURAL_EOS", "completed": True,
                "state_qualified": bool(r["state_qualified"]),
                "input_tokens": int(o["input_tokens"]), "output_max_tokens": int(r["output_tokens_max"]),
                "output_tokens": int(r["output_tokens_actual"]), "c_adm": int(r["C_adm"]),
                "q_adm": int(r["Q_adm"]), "service_s": float(r["S_ms"]) / 1e3,
            })
    return out


def emp_pmf(rows, M):
    cnt = defaultdict(int)
    for r in rows:
        cnt[r["output_tokens"]] += 1
    n = len(rows)
    return {k: v / n for k, v in cnt.items()}


_cache: dict = {}


def mean_S(model, x, z, n):
    key = (id(model), x["input_tokens"], z["c_adm"], z["q_adm"], n)
    if key not in _cache:
        _cache[key] = sm.service_moments(model, x, z, n).mean_s
    return _cache[key]


def main():
    inv = load_inventory()
    rows = load_rows(inv)
    train = [r for r in rows if r["split"] == "TRAIN"]
    contract = v4_contract()
    lm = fit_length(train, contract)
    svc_train = [r for r in train if r["state_qualified"] and r["service_s"] > 0]
    services = {fam: sm.fit_service(svc_train, fam, contract) for fam in ("lognormal", "gamma")}
    # empirical PMF per L_bin from TRAIN (all caps are checked equal per bin)
    caps = {(r["l_bin"], r["output_max_tokens"]) for r in train}
    emp = {b: emp_pmf([r for r in train if r["l_bin"] == b], 1024) for b in BINS}
    pmf_cache: dict = {}

    def hazard_pmf(L, M):
        if (L, M) not in pmf_cache:
            pmf_cache[(L, M)] = pmf(lm, {"input_tokens": L, "generation_mode": "NATURAL_EOS"}, {}, M)
        return pmf_cache[(L, M)]

    online_cache: dict = {}

    def online_mean(model, L, c, q, M, kind, lbin):
        key = (id(model), L, c, q, M, kind, lbin)
        if key in online_cache:
            return online_cache[key]
        x = {"input_tokens": L, "generation_mode": "NATURAL_EOS"}
        z = {"c_adm": c, "q_adm": q}
        if kind == "hazard":
            p = hazard_pmf(L, M)
            items = [(n, pr) for n, pr in enumerate(p) if pr > 0]
            v = sm.online_service_moments(model, lm, x, z, M).mean_s
            # cross-check: manual mixture mean equals online_service_moments
            v2 = math.fsum(pr * mean_S(model, x, z, n) for n, pr in items)
            assert abs(v / v2 - 1) < 1e-9, (v, v2)
        else:
            v = math.fsum(pr * mean_S(model, x, z, min(n, M)) for n, pr in emp[lbin].items())
        online_cache[key] = v
        return v

    def table(subset, label):
        res = {}
        groups = {b: [r for r in subset if r["l_bin"] == b] for b in BINS}
        groups["ALL"] = subset
        for g, rs in groups.items():
            if not rs:
                continue
            n = len(rs)
            obs_mean = sum(r["output_tokens"] for r in rs) / n
            obs_cap = sum(r["output_tokens"] == r["output_max_tokens"] for r in rs) / n
            hz_mean = hz_cap = em_mean = em_cap = 0.0
            for r in rs:
                p = hazard_pmf(r["input_tokens"], r["output_max_tokens"])
                hz_mean += sum(k * pr for k, pr in enumerate(p))
                hz_cap += p[r["output_max_tokens"]]
                e = emp[r["l_bin"]]
                em_mean += sum(min(k, r["output_max_tokens"]) * pr for k, pr in e.items())
                em_cap += sum(pr for k, pr in e.items() if k >= r["output_max_tokens"])
            ent = {"n": n, "n_prompts": len({r["prompt_id"] for r in rs}),
                   "obs_EN": obs_mean, "hazard_EN": hz_mean / n, "emp_EN": em_mean / n,
                   "obs_Pcap": obs_cap, "hazard_Pcap": hz_cap / n, "emp_Pcap": em_cap / n}
            qrs = [r for r in rs if r["state_qualified"] and r["service_s"] > 0]
            for fam, model in services.items():
                orc = onl_h = onl_e = 0.0
                for r in qrs:
                    x = {"input_tokens": r["input_tokens"], "generation_mode": "NATURAL_EOS"}
                    z = {"c_adm": r["c_adm"], "q_adm": r["q_adm"]}
                    orc += mean_S(model, x, z, r["output_tokens"])
                    onl_h += online_mean(model, r["input_tokens"], r["c_adm"], r["q_adm"],
                                         r["output_max_tokens"], "hazard", r["l_bin"])
                    onl_e += online_mean(model, r["input_tokens"], r["c_adm"], r["q_adm"],
                                         r["output_max_tokens"], "emp", r["l_bin"])
                m = len(qrs)
                ent[fam] = {"n_qualified": m, "obs_ES": sum(r["service_s"] for r in qrs) / m,
                            "oracle_ES": orc / m, "online_hazard_ES": onl_h / m, "online_emp_ES": onl_e / m,
                            "relbias_hazard_vs_oracle": onl_h / orc - 1, "relbias_emp_vs_oracle": onl_e / orc - 1}
            res[str(g)] = ent
        return {"label": label, "bins": res}

    sel = [r for r in rows if r["split"] == "SELECTION"]
    out = {
        "fit": {"n_train_rows": len(train), "train_runs": sorted({r["run"] for r in train}),
                "weights": lm.weights, "feature_means": lm.feature_means, "feature_stds": lm.feature_stds,
                "converged": lm.converged, "iterations": lm.iterations,
                "caps_by_bin_train": sorted(caps), "n_service_train_rows": len(svc_train)},
        "TRAIN_all": table(train, "TRAIN main7b NATURAL_EOS (in-sample)"),
        "SEL_OPEN_DEV": table([r for r in sel if r["stage"] == "OPEN-DEV"], "SELECTION OPEN-DEV (RHO040/075/092-S seed47)"),
        "SEL_CL_MIX1": table([r for r in sel if r["stage"] == "CL-MIX1"], "SELECTION CL-MIX1 seed47"),
        "SEL_all": table(sel, "SELECTION all main7b NATURAL_EOS"),
        "sel_runs": sorted({r["run"] for r in sel}),
    }
    json.dump(out, open(OUT, "w"), indent=1, default=str)
    for k in ("TRAIN_all", "SEL_OPEN_DEV", "SEL_CL_MIX1", "SEL_all"):
        print("==", out[k]["label"])
        print(f"{'bin':>5} {'n':>5} {'np':>4} | {'EN obs':>7} {'haz':>7} {'emp':>7} | {'Pcap obs':>8} {'haz':>6} {'emp':>6} | "
              f"{'ES obs':>7} {'oracle':>7} {'on_haz':>7} {'on_emp':>7} {'bias_h':>7} {'bias_e':>7}")
        for g, e in out[k]["bins"].items():
            ln = e["lognormal"]
            print(f"{g:>5} {e['n']:>5} {e['n_prompts']:>4} | {e['obs_EN']:7.1f} {e['hazard_EN']:7.1f} {e['emp_EN']:7.1f} | "
                  f"{e['obs_Pcap']:8.3f} {e['hazard_Pcap']:6.3f} {e['emp_Pcap']:6.3f} | {ln['obs_ES']:7.3f} {ln['oracle_ES']:7.3f} "
                  f"{ln['online_hazard_ES']:7.3f} {ln['online_emp_ES']:7.3f} {ln['relbias_hazard_vs_oracle']:+7.3f} "
                  f"{ln['relbias_emp_vs_oracle']:+7.3f}  gamma bias_h {e['gamma']['relbias_hazard_vs_oracle']:+.3f} "
                  f"bias_e {e['gamma']['relbias_emp_vs_oracle']:+.3f}")
    print("fit", out["fit"]["weights"], out["fit"]["converged"], out["fit"]["n_train_rows"], out["fit"]["caps_by_bin_train"])


if __name__ == "__main__":
    main()
