"""C2 PROBE (scratch, not production): fit *_q kernel on Pilot 2 main7b TRAIN with existing code,
run analysis.main.queue_models.simulate_state on synthetic Poisson schedules at 0.85 / 0.92.
Scratch clamp of q_adm is a PROBE ONLY (F12 forbids clamping in production)."""
import json, math, random, sys, time, dataclasses, hashlib, statistics
from analysis.main import service_model as sm
from analysis.main.length_model import fit_length, pmf, v4_contract
from analysis.main.queue_models import simulate_state, StateSimulationContract, UnsupportedStateError

S = sys.argv[1]; REPS = int(sys.argv[2]); N_REQ = int(sys.argv[3])
rows = json.load(open(f"{S}/train_rows.json"))
RHO = {"RHO040": 0.40, "RHO075": 0.75, "RHO092": 0.92}
def short(r): return r.replace("nvidia-campaign-v4-pilot-", "")
nat = [x for x in rows if x["model"] == "main7b" and x["status"] == "COMPLETED" and x["gm"] == "NATURAL_EOS" and x["s_ms"]]
def to_fit(x):
    rid = short(x["run_id"]); rho = None
    for k, v in RHO.items():
        if k in rid and "OPEN-DEV" in rid: rho = v
    return {"split": "TRAIN", "request_id": f'{x["run_id"]}-{x["att"]}', "generation_mode": "NATURAL_EOS",
            "input_tokens": x["lin"], "output_tokens": x["n"], "output_max_tokens": x["m"],
            "c_adm": x["c"], "q_adm": x["q"], "service_s": x["s_ms"] / 1000.0, "rho_target": rho,
            "task_class": "X"}
train_kernel = [to_fit(x) for x in nat if "CL-MIX1" in x["run_id"] or "OPEN-DEV" in x["run_id"]]
train_rho = [r for r in train_kernel if r["rho_target"] is not None]
for r in train_kernel: r.pop("task_class")
for r in train_rho: r.pop("task_class", None)
cfg = v4_contract()
out = {"n_train_kernel": len(train_kernel), "n_train_rho": len(train_rho)}
fits = {}
for fam, tr in (("lognormal_q", train_kernel), ("lognormal_rho_q", train_rho), ("gamma_rho_q", train_rho), ("lognormal_rho", train_rho)):
    m = sm.fit_service(tr, fam, cfg); fits[fam] = m
    out[f"fit_{fam}"] = {"weights_natural": list(m.weights_natural), "dispersion": m.dispersion}
print(json.dumps(out, indent=1), flush=True)
t0 = time.time(); lm = fit_length(train_kernel, cfg); print("length fit s", round(time.time() - t0, 1), flush=True)

KERNEL = fits["lognormal_rho_q"]
w = list(KERNEL.weights_natural); w0 = w[:-1] + [0.0]
KERNEL0 = dataclasses.replace(KERNEL, weights_natural=tuple(w0))
LAM_CAP = 1.5254128320078224  # Pilot 2 estimate.json capacities.main7b.lambda_cap_hat_rps
pool = [(r["input_tokens"], r["output_max_tokens"], r["output_tokens"]) for r in train_rho]
pmf_cache = {}
def draw_n(lin, M, rng):
    key = (lin, M)
    if key not in pmf_cache:
        d = pmf(lm, {"input_tokens": lin, "generation_mode": "NATURAL_EOS"}, {}, M)
        cum = []; c = 0.0
        for p in d: c += p; cum.append(c)
        pmf_cache[key] = cum
    cum = pmf_cache[key]; u = rng.random()
    import bisect
    return min(bisect.bisect_left(cum, u), M)

def run(rho, mode, model, reps, max_q, clamp_at):
    srng = random.Random(1000 + int(rho * 100))
    t = 0.0; arr = []; req = []
    for i in range(N_REQ):
        t += srng.expovariate(rho * LAM_CAP); arr.append(t); req.append(pool[srng.randrange(len(pool))])
    res = []; qmax_seen = []; err = None; frac_clamped = []
    for rep in range(reps):
        nclamp = [0]
        def kernel(idx, c_adm, q_adm, _rng, rep=rep):
            lin, M, n_real = req[idx]
            erng = random.Random(int.from_bytes(hashlib.sha256(f"{rep}|{idx}".encode()).digest()[:8], "big"))
            n = n_real if mode == "oracle" else draw_n(lin, M, random.Random(int.from_bytes(hashlib.sha256(f"N|{rep}|{idx}".encode()).digest()[:8], "big")))
            n = max(1, n)
            q = q_adm
            if clamp_at is not None and q > clamp_at: q = clamp_at; nclamp[0] += 1
            return sm.sample_service(model, {"input_tokens": lin, "generation_mode": "NATURAL_EOS", "rho_target": rho},
                                     {"c_adm": c_adm, "q_adm": q}, n, erng)
        contract = StateSimulationContract(state_support_verified=True, max_supported_c_adm=16, max_supported_q_adm=max_q)
        try:
            sim = simulate_state(arr, kernel, 16, rep, contract)
        except UnsupportedStateError as e:
            return {"raised": str(e), "rep": rep}
        T = sorted(sim.responses); W = sorted(sim.waits); Q = [q for _, q in sim.admission_states]
        res.append((statistics.fmean(T), T[int(0.99 * len(T)) - 1], statistics.fmean(W), W[int(0.99 * len(W)) - 1]))
        qmax_seen.append(max(Q)); frac_clamped.append(nclamp[0] / N_REQ)
    agg = lambda j: (statistics.fmean(r[j] for r in res), statistics.stdev(r[j] for r in res) / math.sqrt(len(res)) if len(res) > 1 else float("nan"))
    return {"reps": reps, "mean_T": agg(0), "p99_T": agg(1), "mean_W": agg(2), "p99_W": agg(3),
            "max_q_adm_mean": statistics.fmean(qmax_seen), "max_q_adm_max": max(qmax_seen),
            "frac_admissions_clamped": statistics.fmean(frac_clamped)}

results = {}
F4_Q = int(sys.argv[4])
for rho in (0.85, 0.92):
    # (a) production behaviour with F4 support from Pilot 2 TRAIN
    t0 = time.time()
    results[f"{rho}|raise_check|online|max_q={F4_Q}"] = run(rho, "online", KERNEL, 1, F4_Q, None)
    results[f"{rho}|raise_check|oracle|max_q={F4_Q}"] = run(rho, "oracle", KERNEL, 1, F4_Q, None)
    print(rho, "raise check", round(time.time() - t0, 1), results[f"{rho}|raise_check|online|max_q={F4_Q}"], flush=True)
    for mode in ("oracle", "online"):
        for lab, model, clamp in (("delta_fit_unclamped", KERNEL, None), (f"delta_fit_clamp{F4_Q}", KERNEL, F4_Q), ("delta0", KERNEL0, None)):
            t0 = time.time()
            r = run(rho, mode, model, REPS, None, clamp)
            results[f"{rho}|{mode}|{lab}"] = r
            print(rho, mode, lab, round(time.time() - t0, 1), json.dumps(r), flush=True)
json.dump({"fits": out, "results": results, "reps": REPS, "n_req": N_REQ, "lam_cap": LAM_CAP}, open(f"{S}/probe_results.json", "w"), indent=1)
