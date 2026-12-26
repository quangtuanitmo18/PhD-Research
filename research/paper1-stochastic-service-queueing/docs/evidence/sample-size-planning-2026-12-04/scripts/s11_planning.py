"""Paper 1 - sample-size planning rehearsal (Part 4 of the reviewer brief of 2026-12-04).

PLANNING ONLY. The world is calibrated to pilot-2 data (PILOT_ONLY, TRAIN + SELECTION rows); nothing
frozen is fitted or tuned here. This is NOT the S11 chain of the model-layer spec: that chain
(worlds_v4 / pipeline_v4) does not exist in the repository. The harness uses the frozen
`analysis.main.queue_models.simulate_lps_once` (L1) and `run_metrics` (all per-run metrics), the
frozen tolerances in `analysis.main.uncertainty.FROZEN_THRESHOLDS`, and re-implements the M3
K-slot admission-kernel simulation (`simulate_scenario_state` needs a frozen WP5 contract object).

World (calibrated to pilot 2, main7b):
- requests are (input length, output tokens N) pairs resampled from pilot-2 NATURAL_EOS rows;
- work = N + prefill token-equivalent of the input-length mark (TTFT at c = 1 of E1 / 11.34 ms);
- K = 16 slots, FCFS queue; while n requests are in service each progresses at 1 / tpot(n)
  tokens per second, tpot(n) piecewise linear through the pilot-2 closed-loop medians
  (c = 1: 11.34, 4: 11.80, 16: 15.34 ms per token). lambda_cap of the world = mu(16).
Models (each simulated on the run's own planned schedule, R4.5, empty start):
- L1: birth-death chain with mu(c) = c / (E[work] tpot(c)) (frozen simulate_lps_once);
- M3-online: K slots, service fixed at admission S = work * tpot(C_adm), N drawn from the
  pilot rows of the same input-length mark (a correctly calibrated length model);
- M3-oracle: the same with the realised N.
Usage: python -I s11_planning.py <repo_dir> <out_json> [quick]
"""
from __future__ import annotations

import hashlib
import heapq
import json
import math
import random
import statistics as st
import sys
import time

REPO = sys.argv[1]
sys.path.insert(0, REPO)
from analysis.main.queue_models import run_metrics, simulate_lps_once  # noqa: E402
from analysis.main.uncertainty import FROZEN_THRESHOLDS  # noqa: E402

CAL = json.load(open(sys.argv[3] if len(sys.argv) > 3 and sys.argv[3].endswith('.json') else
                     '/private/tmp/claude-502/-Users-quangtuan-Workspace-University-PhD/4d5de379-1355-41f8-b2fe-e0a8a4a5a076/scratchpad/world-cal.json'))
QUICK = 'quick' in sys.argv
K = 16
TPOT = {1: 11.34e-3, 4: 11.80e-3, 16: 15.34e-3}
PREFILL_TOK = {64: 16.1 / 11.34, 256: 20.5 / 11.34, 1024: 64.6 / 11.34, 4096: 252.5 / 11.34}


def _seed(*parts) -> int:
    return int.from_bytes(hashlib.sha256(repr(parts).encode()).digest()[:8], 'big')


def tpot(n: int) -> float:
    if n <= 1:
        return TPOT[1]
    if n <= 4:
        return TPOT[1] + (TPOT[4] - TPOT[1]) * (n - 1) / 3
    return TPOT[4] + (TPOT[16] - TPOT[4]) * (min(n, 16) - 4) / 12


def mark(L: int) -> int:
    return 64 if L <= 128 else 256 if L <= 512 else 1024 if L <= 2048 else 4096


ROWS = [(mark(L), n) for L, n in CAL['rows']]
BY_MARK: dict[int, list[int]] = {}
for m, n in ROWS:
    BY_MARK.setdefault(m, []).append(n)
EWORK = st.fmean(n + PREFILL_TOK[m] for m, n in ROWS)
MU = [c / (EWORK * tpot(c)) for c in range(1, K + 1)]
LCAP = MU[-1]


def schedule(rng: random.Random, lam: float, n: int) -> list[float]:
    t, out = 0.0, []
    for _ in range(n):
        t += rng.expovariate(lam)
        out.append(t)
    return out


def draw_requests(rng: random.Random, n: int) -> list[tuple[int, int]]:
    return [ROWS[rng.randrange(len(ROWS))] for _ in range(n)]


def world_run(arr: list[float], reqs: list[tuple[int, int]]) -> tuple[list[float], list[float]]:
    """Dynamic processor sharing with K slots: all in service progress at 1 / tpot(n)."""
    n_tot = len(arr)
    waits = [0.0] * n_tot
    totals = [0.0] * n_tot
    heap: list[tuple[float, int]] = []  # (virtual finish level, request)
    queue: list[int] = []
    qh = 0
    V = 0.0
    now = 0.0
    i = 0
    while i < n_tot or heap:
        n = len(heap)
        if n:
            rate = 1.0 / tpot(n)
            t_dep = now + (heap[0][0] - V) / rate
        else:
            rate = 0.0
            t_dep = math.inf
        if i < n_tot and arr[i] <= t_dep:
            V += (arr[i] - now) * rate
            now = arr[i]
            if n < K:
                m, nt = reqs[i]
                heapq.heappush(heap, (V + nt + PREFILL_TOK[m], i))
            else:
                queue.append(i)
            i += 1
            continue
        V = heap[0][0]
        now = t_dep
        _, j = heapq.heappop(heap)
        totals[j] = now - arr[j]
        if qh < len(queue):
            a = queue[qh]
            qh += 1
            waits[a] = now - arr[a]
            m, nt = reqs[a]
            heapq.heappush(heap, (V + nt + PREFILL_TOK[m], a))
    return waits, totals


def m3_run(arr: list[float], works: list[float], speed: float = 1.0) -> tuple[list[float], list[float]]:
    """K-slot FCFS; service fixed at admission: S = work * tpot(C_adm) / speed."""
    n_tot = len(arr)
    waits = [0.0] * n_tot
    totals = [0.0] * n_tot
    heap: list[tuple[float, int]] = []
    queue: list[int] = []
    qh = 0
    i = 0
    while i < n_tot or heap:
        t_dep = heap[0][0] if heap else math.inf
        if i < n_tot and arr[i] <= t_dep:
            if len(heap) < K:
                c = len(heap) + 1
                heapq.heappush(heap, (arr[i] + works[i] * tpot(c) / speed, i))
            else:
                queue.append(i)
            i += 1
            continue
        now, j = heapq.heappop(heap)
        totals[j] = now - arr[j]
        if qh < len(queue):
            a = queue[qh]
            qh += 1
            waits[a] = now - arr[a]
            c = len(heap) + 1
            heapq.heappush(heap, (now + works[a] * tpot(c) / speed, a))
    return waits, totals


def summary(m: dict, d0: float) -> dict:
    return {'mean': m['mean_total_s'], 'p95': m['p95_total_s'], 'p99': m['p99_total_s'],
            'deadline': m['deadline_prob'][next(iter(m['deadline_prob']))]}


def mean_pred(per_rep: list[dict]) -> dict:
    return {k: st.fmean(r[k] for r in per_rep) for k in per_rep[0]}


def errors(meas: dict, pred: dict) -> dict:
    out = {k: (pred[k] - meas[k]) / meas[k] for k in ('mean', 'p95', 'p99')}
    out['deadline'] = pred['deadline'] - meas['deadline']
    return out


def one_seed(rho: float, n: int, seed: int, d0: float, reps: int, speeds=(1.0,), fixed=True) -> dict:
    rng = random.Random(1_000_003 * seed + int(rho * 1000) * 7 + n)
    lam = rho * LCAP
    arr = schedule(rng, lam, n)
    reqs = draw_requests(rng, n)
    w, t = world_run(arr, reqs)
    meas = summary(run_metrics(t, deadlines_s=[d0], waits_s=w), d0)
    arr_m = arr if fixed else schedule(random.Random(rng.random()), lam, n)
    res = {'meas': meas, 'meas_wait': w}
    for sp in speeds:
        tag = '' if sp == 1.0 else f'@{sp:.3f}'
        mu = [x * sp for x in MU]
        l1 = []
        for r in range(reps):
            ww, tt = simulate_lps_once(arr_m, mu, random.Random(_seed(seed, rho, n, 'L1', r, sp)))
            l1.append(summary(run_metrics(tt, deadlines_s=[d0]), d0))
        on = []
        for r in range(reps):
            rr = random.Random(_seed(seed, rho, n, 'M3on', r))
            works = [BY_MARK[m][rr.randrange(len(BY_MARK[m]))] + PREFILL_TOK[m] for m, _ in reqs]
            ww, tt = m3_run(arr_m, works, sp)
            on.append(summary(run_metrics(tt, deadlines_s=[d0]), d0))
        works_o = [nt + PREFILL_TOK[m] for m, nt in reqs]
        ww_o, tt_o = m3_run(arr_m, works_o, sp)
        orc = summary(run_metrics(tt_o, deadlines_s=[d0]), d0)
        res['L1' + tag] = errors(meas, mean_pred(l1))
        res['M3-online' + tag] = errors(meas, mean_pred(on))
        res['M3-oracle' + tag] = errors(meas, orc)
        if sp == 1.0:
            res['oracle_wait'] = ww_o
    return res


T975 = {5: 2.5706, 7: 2.3646, 11: 2.2010, 15: 2.1314}


def half_width(values: list[float], s: int) -> float:
    return T975[s - 1] * st.stdev(values) / math.sqrt(s)


def corr(a: list[float], b: list[float]) -> float:
    ma, mb = st.fmean(a), st.fmean(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
    return num / den if den else float('nan')


def main() -> None:
    out = {'world': {'E_work_tokens': EWORK, 'mu': MU, 'lambda_cap_rps': LCAP, 'K': K,
                     'tpot_ms': {k: v * 1e3 for k, v in TPOT.items()}, 'rows': len(ROWS)},
           'tolerances': dict(FROZEN_THRESHOLDS)}
    t0 = time.time()
    # d0: 0.90 quantile of T in the DEADLINE-CAL run (rho 0.40, seed 101, 2 000 requests)
    rng = random.Random(101)
    arr = schedule(rng, 0.40 * LCAP, 2000)
    _, tt = world_run(arr, draw_requests(rng, 2000))
    d0 = sorted(tt)[int(0.9 * len(tt))]
    out['d0_s'] = d0
    S = 6 if QUICK else 16      # simulated seeds per configuration (SD estimate)
    R = 8 if QUICK else 40      # Monte Carlo replications per model prediction
    out['simulated_seeds_per_config'] = S
    out['mc_replications'] = R
    configs = [(0.20, 1000), (0.20, 2000), (0.40, 1000), (0.40, 2000), (0.60, 1000), (0.60, 2000),
               (0.75, 5000), (0.75, 10000), (0.85, 10333), (0.85, 20000), (0.92, 10333), (0.92, 20000)]
    if QUICK:
        configs = [(0.40, 1000), (0.92, 2000)]
    res: dict = {}
    for rho, n in configs:
        runs = [one_seed(rho, n, s, d0, R) for s in range(1, S + 1)]
        cell = {}
        for model in ('L1', 'M3-online', 'M3-oracle'):
            for metric in ('mean', 'p95', 'p99', 'deadline'):
                vals = [r[model][metric] for r in runs]
                cell[f'{model}:{metric}'] = {'mean_error': st.fmean(vals), 'sd_per_run': st.stdev(vals),
                                             'hw6': half_width(vals, 6), 'hw8': half_width(vals, 8)}
        d = [abs(r['M3-online']['p99']) - abs(r['M3-oracle']['p99']) for r in runs]
        cell['H2:p99'] = {'mean': st.fmean(d), 'sd_per_run': st.stdev(d), 'hw6': half_width(d, 6), 'hw8': half_width(d, 8)}
        cell['wait_corr_oracle_vs_measured'] = st.fmean(corr(r['meas_wait'], r['oracle_wait']) for r in runs)
        if rho >= 0.85:
            runs_nf = [one_seed(rho, n, s, d0, R, fixed=False) for s in range(1, S + 1)]
            for model in ('L1', 'M3-online', 'M3-oracle'):
                for metric in ('mean', 'p99'):
                    vals = [r[model][metric] for r in runs_nf]
                    cell[f'NOT_FIXED {model}:{metric}'] = {'mean_error': st.fmean(vals), 'sd_per_run': st.stdev(vals),
                                                           'hw6': half_width(vals, 6), 'hw8': half_width(vals, 8)}
            d = [abs(r['M3-online']['p99']) - abs(r['M3-oracle']['p99']) for r in runs_nf]
            cell['NOT_FIXED H2:p99'] = {'mean': st.fmean(d), 'sd_per_run': st.stdev(d), 'hw6': half_width(d, 6), 'hw8': half_width(d, 8)}
        res[f'{rho:.2f}:{n}'] = cell
        print(f'done {rho} {n} in {time.time() - t0:.0f}s', flush=True)
    out['cells'] = res
    # Part d: mu(16) misestimated by -3.5 .. +3.5 %: model rates scaled, world unchanged (common seeds)
    if not QUICK:
        speeds = (1.0, 0.965, 0.98, 0.99, 1.01, 1.02, 1.035)
        shift = {}
        for rho in (0.85, 0.92):
            runs = [one_seed(rho, 10333, s, d0, max(R // 4, 8), speeds=speeds) for s in range(1, 9)]
            for model in ('L1', 'M3-online', 'M3-oracle'):
                for metric in ('mean', 'p99'):
                    base = st.fmean(r[model][metric] for r in runs)
                    for sp in speeds[1:]:
                        v = st.fmean(r[f'{model}@{sp:.3f}'][metric] for r in runs)
                        shift[f'{rho:.2f} {model}:{metric} mu{(sp - 1) * 100:+.1f}%'] = v - base
            print(f'shift done {rho} in {time.time() - t0:.0f}s', flush=True)
        out['mu16_shift'] = shift
    out['runtime_s'] = time.time() - t0
    json.dump(out, open(sys.argv[2], 'w'), indent=1, sort_keys=True)


if __name__ == '__main__':
    main()
