"""C3 probe, step 2 (PILOT_ONLY, descriptive): G5 sub-gate quantities for the mean-eligible 7B kernels on
pilot-2 OPEN-DEV SELECTION seed 47, computed with the same primitives evaluate_selection_adequacy uses:
online_service_moments, _online_mixture_quantile (coverage 80/90), c_adm residual pairs (s_obs, online E[S]),
evaluate_residual_pattern_rule, and simulate_state (Q1-state, K = 16) with the length PMF + kernel draw of
_draw_cached_service. Point estimates per run; the code's own interval needs >= 3 runs per cell
(INSUFFICIENT_CLUSTERS otherwise) and >= 2 000 completions per run, so every pilot label would be INCONCLUSIVE.

Usage: python -I -B g5_probe_eval.py <code_repo> <fit_pickle> <out_json> <families,comma> <mc_reps> [runs,comma]
"""
from __future__ import annotations

import json
import math
import pickle
import random
import sys
import time
from collections import defaultdict

CODE, FIT, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
FAMS = sys.argv[4].split(",")
REPS = int(sys.argv[5])
RUNS = sys.argv[6].split(",") if len(sys.argv) > 6 else [
    "main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed47", "main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed47",
    "main7b-OPEN-DEV-RHO092-S-NATURAL_EOS-seed47"]
sys.path.insert(0, CODE)
sys.path.insert(0, CODE + "/src")
from analysis.main import service_model as sm  # noqa: E402
from analysis.main.evaluate import _online_mixture_quantile  # noqa: E402
from analysis.main.length_model import pmf  # noqa: E402
from analysis.main.queue_models import StateSimulationContract, simulate_state  # noqa: E402
from analysis.main.uncertainty import UncertaintyPolicy, evaluate_residual_pattern_rule  # noqa: E402

import os
SIM_ONLY = bool(os.environ.get("SIM_ONLY"))
fit = pickle.load(open(FIT, "rb"))
LEN = fit["length"]
POL = UncertaintyPolicy.default()


def block_ci(vals: list[float], block: int = 100, reps: int = 2000, seed: int = 20261013) -> list[float] | None:
    """Auxiliary (NOT the code's interval): within-run percentile bootstrap of the mean over 100-request blocks."""
    blocks = [vals[i:i + block] for i in range(0, len(vals), block)]
    if len(blocks) < 2:
        return None
    rng = random.Random(seed)
    means = []
    for _ in range(reps):
        pick = [blocks[rng.randrange(len(blocks))] for _ in blocks]
        flat = [v for b in pick for v in b]
        means.append(math.fsum(flat) / len(flat))
    means.sort()
    return [means[int(0.025 * reps)], means[int(0.975 * reps) - 1]]


def main() -> None:
    out = {"families": {}, "mc_reps": REPS, "runs": RUNS, "note": __doc__}
    t_start = time.time()
    pmf_cache: dict[int, list[float]] = {}
    for fam in FAMS:
        model = fit["models"][fam]
        uses_q = sm.family_parts(model.family)[2]
        fam_out = {}
        for rname in RUNS:
            run = fit["runs"][rname]
            rows = [q for q in run["rows"] if q["ok"]]
            rho = run["rho"]
            cache: dict = {}
            s_obs, om, c80, c90, o80 = [], [], [], [], []
            pairs: dict[int, list[tuple[float, float]]] = defaultdict(list)
            t0 = time.time()
            for q in ([] if SIM_ONLY else rows):
                key = (q["input_tokens"], q["c_adm"], q["q_adm"] if uses_q else 0)
                x = {"input_tokens": q["input_tokens"], "generation_mode": "NATURAL_EOS", "rho_target": rho}
                z = {"c_adm": q["c_adm"], "q_adm": q["q_adm"]}
                m = q["output_max_tokens"]
                if key not in cache:
                    mom = sm.online_service_moments(model, LEN, x, z, m)
                    cache[key] = (float(mom[0]),) + tuple(
                        _online_mixture_quantile(model, LEN, x, z, m, p) for p in (0.05, 0.10, 0.90, 0.95))
                e_s, q05, q10, q90, q95 = cache[key]
                s = q["service_s"]
                s_obs.append(s)
                om.append(e_s)
                c80.append(1.0 if q10 - 1e-12 <= s <= q90 + 1e-12 else 0.0)
                c90.append(1.0 if q05 - 1e-12 <= s <= q95 + 1e-12 else 0.0)
                spec = sm.service_distribution_spec(model, x, z, q["output_tokens"])
                o80.append(1.0 if sm.distribution_quantile(spec, 0.10) <= s <= sm.distribution_quantile(spec, 0.90) else 0.0)
                pairs[q["c_adm"]].append((s, e_s))
            t_online = time.time() - t0
            n = len(rows)
            if SIM_ONLY:
                s_obs, om, c80, c90, o80 = [0.0], [0.0], [0.0], [0.0], [0.0]
                s_obs[0] = om[0] = 1.0
            mean_s, mean_om = math.fsum(s_obs) / len(s_obs), math.fsum(om) / len(om)
            levels = {}
            for c in sorted(pairs):
                ps = pairs[c]
                o = math.fsum(p[0] for p in ps) / len(ps)
                pr = math.fsum(p[1] for p in ps) / len(ps)
                levels[c] = {"n": len(ps), "obs_mean_s": o, "online_mean_s": pr, "rel_bias": (pr - o) / o,
                             "n_ge_100": len(ps) >= 100, "abs_bias_gt_0_10": abs((pr - o) / o) > 0.10}
            # the code's rule on this single run (min_replicates = 2 cannot be met by one run)
            rule_one_run = evaluate_residual_pattern_rule(
                [(f"c_adm={c}", [(levels[c]["rel_bias"], levels[c]["n"])]) for c in sorted(levels)], policy=POL)
            # rule if this run counted twice (shows which adjacent level pairs WOULD flag with 2 like replicates)
            rule_dup = evaluate_residual_pattern_rule(
                [(f"c_adm={c}", [(levels[c]["rel_bias"], levels[c]["n"])] * 2) for c in sorted(levels)], policy=POL)
            # Q1-state (K = 16) on the frozen schedule offsets, empty start; online draw as _draw_cached_service
            order = sorted(range(n), key=lambda i: (rows[i]["offset_s"], rows[i]["request_id"]))
            arr = [rows[i]["offset_s"] for i in order]
            ids = [rows[i]["request_id"] for i in order]
            spec_cache: dict = {}

            def kernel(idx: int, c: int, qa: int, rng: random.Random, _o=order, _rows=rows, _rho=rho,
                       _model=model, _sc=spec_cache) -> float:
                q = _rows[_o[idx]]
                lin, m = q["input_tokens"], q["output_max_tokens"]
                dist = pmf_cache.get(lin)
                if dist is None:
                    dist = pmf(LEN, {"input_tokens": lin, "generation_mode": "NATURAL_EOS"}, {"c_adm": c, "q_adm": qa}, m)
                    pmf_cache[lin] = dist
                u = rng.random()
                cum, n_draw = 0.0, m
                for n_tok, p in enumerate(dist):
                    if p > 0.0:
                        cum += p
                        if u <= cum:
                            n_draw = n_tok
                            break
                k = (lin, c, qa if sm.family_parts(_model.family)[2] else 0, n_draw)
                sp = _sc.get(k)
                if sp is None:
                    sp = sm.service_distribution_spec(_model, {"input_tokens": lin, "generation_mode": "NATURAL_EOS",
                                                              "rho_target": _rho}, {"c_adm": c, "q_adm": qa}, n_draw)
                    _sc[k] = sp
                return float(sm.sample_distribution(sp, rng))

            contract = StateSimulationContract(state_support_verified=True, max_supported_c_adm=16)
            w_means, t_means, s_means = [], [], []
            t1 = time.time()
            for r in range(REPS):
                sim = simulate_state(arr, kernel, 16, 20261013 + 7919 * r, contract, request_ids=ids)
                w_means.append(math.fsum(sim.waits) / n)
                t_means.append(math.fsum(sim.responses) / n)
                s_means.append(math.fsum(sim.services) / n)
            obs_w = math.fsum(q["wait_s"] for q in rows) / n
            obs_t = math.fsum(q["total_s"] for q in rows) / n
            pw, pt = math.fsum(w_means) / REPS, math.fsum(t_means) / REPS
            se_w = (math.fsum((v - pw) ** 2 for v in w_means) / max(1, REPS - 1)) ** 0.5 / math.sqrt(REPS)
            fam_out[rname] = {
                "rho": rho, "n": n, "obs_mean_s": mean_s, "online_mean_s": mean_om,
                "service_mean_rel_err": (mean_om - mean_s) / mean_s,
                "sim_only": SIM_ONLY, "coverage_80": math.fsum(c80) / len(c80), "coverage_90": math.fsum(c90) / len(c90),
                "coverage_80_aux_block_ci": block_ci(c80), "coverage_90_aux_block_ci": block_ci(c90),
                "oracle_coverage_80": math.fsum(o80) / len(o80),
                "c_adm_levels": levels, "c_adm_rule_single_run": rule_one_run, "c_adm_rule_if_two_like_runs": rule_dup,
                "q1_state": {"obs_mean_wait_s": obs_w, "pred_mean_wait_s": pw, "mc_se_wait_s": se_w,
                             "wait_rel_bias": (pw - obs_w) / obs_w if obs_w >= 0.001 else None,
                             "obs_mean_total_s": obs_t, "pred_mean_total_s": pt,
                             "total_rel_bias": (pt - obs_t) / obs_t,
                             "pred_mean_service_s": math.fsum(s_means) / REPS},
                "timing_s": {"online": t_online, "sim": time.time() - t1},
            }
            print(f"{fam} {rname}: n={n} cov80={fam_out[rname]['coverage_80']:.3f} cov90={fam_out[rname]['coverage_90']:.3f} "
                  f"ES_err={fam_out[rname]['service_mean_rel_err']:+.3f} W obs={obs_w:.3f} pred={pw:.3f} "
                  f"T_err={(pt - obs_t) / obs_t:+.3f} ({time.time() - t_start:.0f}s)", flush=True)
        out["families"][fam] = fam_out
    out["runtime_s"] = time.time() - t_start
    json.dump(out, open(OUT, "w"), indent=1, sort_keys=True, default=str)


if __name__ == "__main__":
    main()
