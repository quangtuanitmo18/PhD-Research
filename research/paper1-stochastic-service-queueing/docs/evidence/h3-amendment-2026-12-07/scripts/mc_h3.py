"""H3 amendment, part (b): Monte Carlo characterisation of the FIXED rule (nothing tuned here).

Usage: python -I -B mc_h3.py <code_repo> <world_cal_json> <out_json> <world> <reps> <workers>
  world in {nullA, nullB, altC1, altC2}

One replication = DEV-like design: SELECTION-like seeds 47, 61, 79 x loads 0.40, 0.75, 0.92, each an
open-loop Poisson run of 2 000 requests (the signed OPEN-DEV completion_target, configs/
nvidia-campaign-v4-dev.toml), empty start, K = 16 FCFS slots, all requests complete. For worlds whose
analysis kernel is fitted (nullB, altC1, altC2) each replication also simulates synthetic TRAIN runs
(seeds 11, 29 x the three loads, 2 000 each = the DEV OPEN-DEV TRAIN design) and fits the M3
lognormal kernel on them with analysis.main.service_model.fit_service (v4 contract; features
[1, ln(1+L), ln(1+N), ln C_adm]). lambda_cap_hat of each world = its closed-loop K = 16 throughput
(all requests present at t = 0, 22 000 requests, completions 2 000..20 000), fixed seed.

Worlds (marks (L, N) resampled from pilot-2 main7b TRAIN rows):
  nullA: S = exp(x'w + sigma Z) drawn once at admission (pilot-2 TRAIN M3 lognormal kernel);
         analysis kernel = the true one.
  nullB: S = TTFT + (N - 1) TPOT drawn once at admission, ln TTFT and ln TPOT log-linear in
         (ln(1+L), ln C_adm) with independent normal noise (pilot-2 TRAIN fit); kernel misspecified.
  altC1: planning-harness smooth LPS world (docs/evidence/sample-size-planning-2026-12-04/scripts/
         s11_planning.py world_run, adapted to record admission time and C_adm): work = N + P(L)/tpot(1)
         tokens, all in service progress at 1/tpot(n); tpot(c) piecewise linear through pilot-2 TRAIN
         closed-loop medians at c = 1, 4, 16.
  altC2: prefill-pause + decode sharing: an admitted request first needs a prefill of P(L) seconds
         (FIFO); while any prefill is pending all running decodes are paused; otherwise the
         decoding requests share at 1/tpot(n_decoding) per token; N - 1 decode tokens per request.
"""
from __future__ import annotations

import heapq
import json
import math
import multiprocessing as mp
import os
import random
import statistics as st
import sys
import time
from collections import deque

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import h3_common as hc  # noqa: E402

K = 16
N_RUN = 2000
LOADS = (0.40, 0.75, 0.92)
SEL_SEEDS = (47, 61, 79)
TRAIN_SEEDS = (11, 29)
MASTER = 20261207
G: dict = {}


def init(code_repo: str, cal_path: str, world: str) -> None:
    sys.path.insert(0, code_repo)
    from analysis.main import service_model as sm
    from analysis.main.length_model import v4_contract
    cal = json.load(open(cal_path))
    G.update(sm=sm, contract=v4_contract(), cal=cal, world=world, marks=[tuple(m) for m in cal['marks_L_N']])
    tp = {int(k): v for k, v in cal['tpot_median_s'].items()}
    G['tpot_tab'] = tp
    w = cal['prefill']['w']
    G['P'] = lambda L: math.exp(w[0] + w[1] * math.log1p(L))
    G['lcap'] = capacity()


def tpot(n: int) -> float:
    T = G['tpot_tab']
    if n <= 1:
        return T[1]
    if n <= 4:
        return T[1] + (T[4] - T[1]) * (n - 1) / 3
    return T[4] + (T[16] - T[4]) * (min(n, 16) - 4) / 12


# ------------------------------------------------------------------ simulators
def sim_fixed(arr, svc):
    """K-slot FCFS; service drawn once at admission: svc(i, c_adm) -> S."""
    n = len(arr)
    t_adm, S, C, comp = [0.0] * n, [0.0] * n, [0] * n, [0.0] * n
    heap, wait = [], deque()
    i = 0
    while i < n or heap:
        t_dep = heap[0][0] if heap else math.inf
        if i < n and arr[i] <= t_dep:
            if len(heap) < K:
                c = len(heap) + 1
                s = svc(i, c)
                t_adm[i], S[i], C[i] = arr[i], s, c
                heapq.heappush(heap, (arr[i] + s, i))
            else:
                wait.append(i)
            i += 1
            continue
        now, j = heapq.heappop(heap)
        comp[j] = now
        if wait:
            a = wait.popleft()
            c = len(heap) + 1
            s = svc(a, c)
            t_adm[a], S[a], C[a] = now, s, c
            heapq.heappush(heap, (now + s, a))
    return t_adm, S, C, comp


def sim_lps(arr, work):
    """Planning-harness world_run (smooth LPS, K slots), recording admission time and C_adm."""
    n = len(arr)
    t_adm, C, comp = [0.0] * n, [0] * n, [0.0] * n
    heap, wait = [], deque()
    V = now = 0.0
    i = 0
    while i < n or heap:
        m = len(heap)
        if m:
            rate = 1.0 / tpot(m)
            t_dep = now + (heap[0][0] - V) / rate
        else:
            rate, t_dep = 0.0, math.inf
        if i < n and arr[i] <= t_dep:
            V += (arr[i] - now) * rate
            now = arr[i]
            if m < K:
                t_adm[i], C[i] = now, m + 1
                heapq.heappush(heap, (V + work[i], i))
            else:
                wait.append(i)
            i += 1
            continue
        V = heap[0][0]
        now = t_dep
        _, j = heapq.heappop(heap)
        comp[j] = now
        if wait:
            a = wait.popleft()
            t_adm[a], C[a] = now, len(heap) + 1
            heapq.heappush(heap, (V + work[a], a))
    return t_adm, [c - t for c, t in zip(comp, t_adm)], C, comp


def sim_pause(arr, pf, dec):
    """Prefill-pause + decode sharing, K slots (prefilling + decoding), FCFS waiting queue."""
    n = len(arr)
    t_adm, C, comp = [0.0] * n, [0] * n, [0.0] * n
    heap, pfq, wait = [], deque(), deque()
    pf_rem = 0.0
    V = now = 0.0
    i = 0
    done = 0

    def admit(a, t):
        nonlocal pf_rem
        t_adm[a], C[a] = t, len(heap) + len(pfq) + 1
        if not pfq:
            pf_rem = pf[a]
        pfq.append(a)

    while done < n:
        t_arr = arr[i] if i < n else math.inf
        if pfq:
            t_pf, t_dep, rate = now + pf_rem, math.inf, 0.0
        elif heap:
            rate = 1.0 / tpot(len(heap))
            t_pf, t_dep = math.inf, now + (heap[0][0] - V) / rate
        else:
            t_pf, t_dep, rate = math.inf, math.inf, 0.0
        t_next = min(t_arr, t_pf, t_dep)
        dt = t_next - now
        if pfq:
            pf_rem -= dt
        elif heap:
            V += dt * rate
        now = t_next
        if t_arr == t_next:
            if len(heap) + len(pfq) < K:
                admit(i, now)
            else:
                wait.append(i)
            i += 1
        elif t_pf == t_next:
            j = pfq.popleft()
            if pfq:
                pf_rem = pf[pfq[0]]
            if dec[j] <= 0:
                comp[j] = now
                done += 1
                if wait:
                    admit(wait.popleft(), now)
            else:
                heapq.heappush(heap, (V + dec[j], j))
        else:
            V = heap[0][0]
            _, j = heapq.heappop(heap)
            comp[j] = now
            done += 1
            if wait:
                admit(wait.popleft(), now)
    return t_adm, [c - t for c, t in zip(comp, t_adm)], C, comp


def simulate(arr, idx, rng):
    """Run the configured world on arrivals arr with marks idx; returns t_adm, S, C_adm."""
    w, cal, marks = G['world'], G['cal'], G['marks']
    LN = [marks[k] for k in idx]
    if w == 'nullA':
        kw, sg = cal['nullA_kernel']['weights_natural'], cal['nullA_kernel']['sigma']
        z = [rng.gauss(0.0, 1.0) for _ in idx]

        def svc(j, c):
            L, N = LN[j]
            return math.exp(kw[0] + kw[1] * math.log1p(L) + kw[2] * math.log1p(N) + kw[3] * math.log(c) + sg * z[j])
        t, S, C, _ = sim_fixed(arr, svc)
    elif w == 'nullB':
        b = cal['nullB']
        z1 = [rng.gauss(0.0, 1.0) for _ in idx]
        z2 = [rng.gauss(0.0, 1.0) for _ in idx]
        a, s1, d, s2 = b['ttft_w'], b['ttft_sigma'], b['tpot_w'], b['tpot_sigma']

        def svc(j, c):
            L, N = LN[j]
            lc, ll = math.log(c), math.log1p(L)
            ttft = math.exp(a[0] + a[1] * ll + a[2] * lc + s1 * z1[j])
            tp = math.exp(d[0] + d[1] * lc + d[2] * ll + s2 * z2[j])
            return ttft + max(N - 1, 0) * tp
        t, S, C, _ = sim_fixed(arr, svc)
    elif w == 'altC1':
        t1 = tpot(1)
        t, S, C, _ = sim_lps(arr, [N + G['P'](L) / t1 for L, N in LN])
    elif w == 'altC2':
        t, S, C, _ = sim_pause(arr, [G['P'](L) for L, _ in LN], [N - 1 for _, N in LN])
    else:
        raise ValueError(w)
    return t, S, C, LN


def capacity() -> float:
    rng = random.Random(hc.seed_of(MASTER, G['world'], 'capacity'))
    M = 22000
    idx = [rng.randrange(len(G['marks'])) for _ in range(M)]
    t, S, _, _ = simulate([0.0] * M, idx, rng)
    comp = sorted(a + b for a, b in zip(t, S))  # completion = t_adm + S
    return (20000 - 2000) / (comp[19999] - comp[1999])


def one_run(rep, seed_label, rho):
    rng = random.Random(hc.seed_of(MASTER, G['world'], rep, seed_label, rho))
    lam = rho * G['lcap']
    tt, arr = 0.0, []
    for _ in range(N_RUN):
        tt += rng.expovariate(lam)
        arr.append(tt)
    idx = [rng.randrange(len(G['marks'])) for _ in range(N_RUN)]
    t, S, C, LN = simulate(arr, idx, rng)
    return t, S, C, LN, lam


def kernel_true():
    k = G['cal']['nullA_kernel']
    return k['weights_natural'], max(0.05, k['sigma'])


def kernel_fit(rep):
    rows = []
    for s in TRAIN_SEEDS:
        for rho in LOADS:
            t, S, C, LN, _ = one_run(rep, s, rho)
            rows += [{'split': 'TRAIN', 'generation_mode': 'NATURAL_EOS', 'input_tokens': L, 'output_tokens': N,
                      'c_adm': c, 'q_adm': 0, 'service_s': x} for (L, N), c, x in zip(LN, C, S)]
    m = G['sm'].fit_service(rows, 'lognormal', G['contract'])
    return m


def predict_closed(w, sigma, L, N, c):
    eta = w[0] + w[1] * math.log1p(max(1, L)) + w[2] * math.log1p(max(0, N)) + w[3] * math.log(max(1, c))
    eta = max(-20.0, min(20.0, eta))
    return math.exp(eta + 0.5 * sigma * sigma), eta


def replication(rep):
    model = None
    if G['world'] == 'nullA':
        w, sigma = kernel_true()
    else:
        model = kernel_fit(rep)
        w, sigma = list(model.weights_natural), max(0.05, model.dispersion)
    out = {'rep': rep, 'kernel_w': list(w), 'kernel_sigma': sigma, 'runs': {}}
    check = 0.0
    for s in SEL_SEEDS:
        for rho in LOADS:
            t, S, C, LN, lam = one_run(rep, s, rho)
            reqs = []
            for k, ((L, N), c, x, ta) in enumerate(zip(LN, C, S, t)):
                es, elns = predict_closed(w, sigma, L, N, c)
                if model is not None and rep == 0 and k < 20:
                    spec = G['sm'].service_distribution_spec(model, {'input_tokens': L, 'generation_mode': 'NATURAL_EOS'},
                                                             {'c_adm': c, 'q_adm': 0}, N)
                    e2, l2 = hc.spec_moments(spec.kind, tuple(spec.parameters))
                    check = max(check, abs(e2 / es - 1), abs(l2 - elns))
                reqs.append((ta, None, es, math.log(x) - elns))
            trace = hc.build_trace(t, [None] * len(t))
            res = hc.rule_run(trace, reqs, lam)
            res['mean_S'] = st.fmean(S)
            out['runs'][f'{s}:{rho:.2f}'] = res
    rb = [st.fmean(out['runs'][f'{s}:{rho:.2f}']['R'] for rho in LOADS) for s in SEL_SEEDS]
    m, lo, hi = hc.t_interval_df2(rb)
    out.update(Rbar_seeds=rb, Rbar=m, ci=[lo, hi], verdict=hc.verdict(lo, hi), spec_check_max_diff=check)
    return out


def main() -> None:
    code_repo, cal_path, out_path, world, reps, workers = sys.argv[1:7]
    reps, workers = int(reps), int(workers)
    t0 = time.time()
    init(code_repo, cal_path, world)
    ctx = mp.get_context('spawn')
    with ctx.Pool(workers, initializer=init, initargs=(code_repo, cal_path, world)) as pool:
        results = list(pool.imap(replication, range(reps), chunksize=2))
    pool.join()
    cnt = {v: sum(1 for r in results if r['verdict'] == v) for v in ('HOLDS', 'UNDECIDED', 'REJECTED')}
    freq = {v: {'count': c, 'freq': c / reps, 'cp95': list(hc.clopper_pearson(c, reps))} for v, c in cnt.items()}
    per_load = {}
    for rho in LOADS:
        vals = sorted(r['runs'][f'{s}:{rho:.2f}']['R'] for r in results for s in SEL_SEEDS)
        per_load[f'{rho:.2f}'] = {'mean_R': st.fmean(vals), 'sd_R_per_run': st.stdev(vals),
                                  'q025': vals[int(0.025 * len(vals))], 'q975': vals[int(0.975 * len(vals)) - 1],
                                  'mean_excluded': st.fmean(r['runs'][f'{s}:{rho:.2f}']['n_excluded'] for r in results for s in SEL_SEEDS),
                                  'mean_uncentred_rho_r_Apred': st.fmean(r['runs'][f'{s}:{rho:.2f}']['uncentred_rho_r_Apred'] for r in results for s in SEL_SEEDS),
                                  'mean_rho_r_Shat': st.fmean(r['runs'][f'{s}:{rho:.2f}']['rho_r_Shat'] for r in results for s in SEL_SEEDS),
                                  'mean_S_s': st.fmean(r['runs'][f'{s}:{rho:.2f}']['mean_S'] for r in results for s in SEL_SEEDS)}
    rbars = sorted(r['Rbar'] for r in results)
    hws = [(r['ci'][1] - r['ci'][0]) / 2 for r in results]
    summary = {'world': world, 'reps': reps, 'master_seed': MASTER, 'lambda_cap_world_rps': G['lcap'],
               'n_per_run': N_RUN, 'K': K, 'loads': LOADS, 'sel_seeds': SEL_SEEDS, 'train_seeds': TRAIN_SEEDS,
               'verdicts': freq, 'mean_Rbar': st.fmean(rbars), 'sd_Rbar': st.stdev(rbars),
               'Rbar_q025': rbars[int(0.025 * reps)], 'Rbar_q975': rbars[int(0.975 * reps) - 1],
               'mean_ci_halfwidth': st.fmean(hws), 'per_load': per_load,
               'spec_check_max_diff': max(r['spec_check_max_diff'] for r in results),
               'mean_kernel_w': [st.fmean(r['kernel_w'][k] for r in results) for k in range(4)],
               'mean_kernel_sigma': st.fmean(r['kernel_sigma'] for r in results),
               'runtime_s': time.time() - t0}
    json.dump({'summary': summary, 'replications': results}, open(out_path, 'w'), sort_keys=True)
    print(json.dumps(summary, indent=1, sort_keys=True))


if __name__ == '__main__':
    main()
