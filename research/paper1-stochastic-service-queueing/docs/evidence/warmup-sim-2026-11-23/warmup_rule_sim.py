"""False-failure rate of warm-up convergence rules on an engine that is ALREADY warm (W1, 2026-11-23).

Read-only study for the warm-up note (Category B). Nothing here is used by the harness.

Engine model (vLLM-like, stationary, no warm-up transient):
- up to 16 running sequences (signed max_num_seqs); waiting requests are admitted FCFS;
- prefill P per request (7B 30 ms, 3B 15 ms), then one token per iteration; an iteration with n
  running sequences takes t1 * (1 + 0.03 * (n - 1)) (7B t1 = 12 ms, 3B t1 = 7 ms), every running
  sequence advances one token per iteration (event-driven, exact for this model).
Workload MIX1: four marks M in {32, 128, 256, 512} with equal weight; N = min(M, X) where X is drawn
from 240 natural-EOS output lengths of the WP2a MLX Qwen2.5-7B runs at M = 512 (synthetic filler
prompts; see natural-lengths-wp2a.json). The model reproduces the observed share of N capped at
M = 128 (0.596 modelled vs 0.596 observed).
Cells: open loop Poisson at rho in {0.20, 0.40, 0.60, 0.75, 0.85, 0.92} of a simulated lambda_cap
(throughput of a saturated closed loop at k = 16); closed loop k in {1, 2, 4, 8, 12, 16}.
Warm-up sizes: pilot (min 100, max 200) and main (min 200, max 400). Window = 50 completions
ordered by completion time. Latency = completion - arrival (as the harness: client latency);
queue depth = number waiting at the request's arrival; window rps = 49 / span.

Rules (pass = at least one check passes, checks as listed):
- W0 current: at completions 200, 250, ... <= max (>= 4 windows), last two windows: latency-median
  drift <= 5 %, rps drift <= 5 %, queue drift <= 2.
- W-a: W0 without the rps term for open loop (closed loop keeps rps with the W-b bound).
- W-b(k=2): each term bounded by k times its sampling SE (bootstrap of the two windows), checks as W0.
- W-c: W0 terms, checked at every completion from max(min, 200) on, over the last two 50-windows.
- W-a-tpt / W-b-tpt: as W-a / W-b with median per-token time (S/N, S = service without queue) in
  place of the latency median.
- W-e: fixed warm-up of warmup_min completions; one coarse gate: median per-token time of the first
  50-window <= 1.5 x that of the last 50-window (an engine that is still cold fails it).
"""

from __future__ import annotations

import heapq
import json
import math
import random
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAT = json.loads((HERE / "natural-lengths-wp2a.json").read_text())["natural_lengths"]
MARKS = (32, 128, 256, 512)
MODELS = {"7B": (0.030, 0.012), "3B": (0.015, 0.007)}


def draw(rng: random.Random) -> int:
    return min(rng.choice(MARKS), rng.choice(NAT))


def simulate(rng: random.Random, model: str, n_req: int, *, rate: float | None = None, k: int | None = None):
    """Return per-request dicts (arrival, completion, service, tokens, queue_at_arrival), stationary:
    a burn-in of 300 completions is discarded so that the engine and queue start in steady state."""
    prefill, t1 = MODELS[model]
    burn = 300
    total = burn + n_req
    t = 0.0
    waiting: list[dict] = []
    running: list[dict] = []
    done: list[dict] = []
    next_arrival = rng.expovariate(rate) if rate else math.inf
    issued = 0

    def new(at: float) -> dict:
        n = draw(rng)
        return {"arr": at, "n": n, "left": n, "pre": prefill, "start": None}

    if k:
        for _ in range(k):
            waiting.append(new(0.0))
            issued += 1
    while len(done) < total:
        while waiting and len(running) < 16:
            r = waiting.pop(0)
            r["start"] = t
            running.append(r)
        it = t1 * (1 + 0.03 * (len(running) - 1)) if running else math.inf
        # time to next completion: prefill first, then tokens
        t_done = min((r["pre"] + r["left"] * it) for r in running) if running else math.inf
        dt = min(t_done, next_arrival - t)
        # advance
        for r in running:
            spend = dt
            if r["pre"] > 0:
                use = min(r["pre"], spend)
                r["pre"] -= use
                spend -= use
            if spend > 0 and it < math.inf:
                r["left"] -= spend / it
        t += dt
        if next_arrival <= t + 1e-12 and rate:
            a = new(t)
            a["q"] = len(waiting)
            waiting.append(a)
            next_arrival = t + rng.expovariate(rate)
        still = []
        for r in running:
            if r["pre"] <= 1e-12 and r["left"] <= 1e-9:
                r["done"] = t
                done.append(r)
                if k:
                    nr = new(t)
                    nr["q"] = len(waiting)
                    waiting.append(nr)
            else:
                still.append(r)
        running = still
    out = sorted(done[burn:], key=lambda r: r["done"])
    t0 = out[0]["arr"]
    return [{"c": r["done"] - t0, "lat": r["done"] - r["arr"], "svc": r["done"] - r["start"], "n": r["n"],
             "q": r.get("q", 0), "arr": r["arr"]} for r in out]


def windows(reqs, upto):
    ws = []
    for i in range(upto // 50):
        ch = reqs[i * 50:(i + 1) * 50]
        span = ch[-1]["c"] - ch[0]["c"]
        ws.append({"lat": [x["lat"] for x in ch], "tpt": [x["svc"] / max(1, x["n"]) for x in ch],
                   "q": [x["q"] for x in ch], "rps": 49 / span if span > 0 else 0.0})
    return ws


def _boot_se(a, b, stat, rng, reps=60):
    vals = []
    for _ in range(reps):
        sa = [rng.choice(a) for _ in a]
        sb = [rng.choice(b) for _ in b]
        m = stat(sa)
        vals.append((stat(sb) - m) / max(abs(m), 1e-9))
    return statistics.pstdev(vals)


def check(prev, curr, *, lat_key, use_rps, rps_bound, lat_bound, q_bound, rng=None, kb=None, rps_kb=None):
    pl, cl = statistics.median(prev[lat_key]), statistics.median(curr[lat_key])
    lat_d = abs(cl - pl) / max(pl, 1e-9)
    q_d = abs(statistics.fmean(curr["q"]) - statistics.fmean(prev["q"]))
    rps_d = abs(curr["rps"] - prev["rps"]) / max(prev["rps"], 1e-9)
    if kb is not None:  # sampling-aware bounds
        lat_bound = kb * _boot_se(prev[lat_key], curr[lat_key], statistics.median, rng)
        q_se = math.sqrt((statistics.pvariance(prev["q"]) + statistics.pvariance(curr["q"])) / 50)
        q_bound = max(2.0, kb * q_se)
        rps_bound = kb * math.sqrt(2 / 49)
    if rps_kb is not None:  # W-a closed loop: only the rps term gets the sampling-aware bound
        rps_bound = rps_kb * math.sqrt(2 / 49)
    ok = lat_d <= lat_bound and q_d <= q_bound
    if use_rps:
        ok = ok and rps_d <= rps_bound
    return ok


def evaluate(reqs, wmin, wmax, open_loop, rng):
    res = {}
    ws_full = windows(reqs, wmax)
    points = [c for c in range(max(wmin, 200), wmax + 1, 50) if c // 50 >= 4]
    sliding = list(range(max(wmin, 200), wmax + 1))

    def any_pass(pts, **kw):
        for c in pts:
            ws = windows(reqs[:c], c) if c % 50 == 0 else windows(reqs[c - 100:c], 100)
            if len(ws) < 2:
                continue
            if check(ws[-2], ws[-1], **kw):
                return True
        return False

    base = dict(lat_bound=0.05, q_bound=2.0, rps_bound=0.05)
    res["W0"] = any_pass(points, lat_key="lat", use_rps=True, **base)
    res["W-a"] = any_pass(points, lat_key="lat", use_rps=not open_loop, rps_kb=None if open_loop else 2.0, **base)
    res["W-b"] = any_pass(points, lat_key="lat", use_rps=True, rng=rng, kb=2.0, **base)
    res["W-c"] = any_pass(sliding, lat_key="lat", use_rps=True, **base)
    res["W-a-tpt"] = any_pass(points, lat_key="tpt", use_rps=not open_loop, rps_kb=None if open_loop else 2.0, **base)
    res["W-b-tpt"] = any_pass(points, lat_key="tpt", use_rps=True, rng=rng, kb=2.0, **base)
    wsm = windows(reqs, wmin)
    res["W-e"] = statistics.median(wsm[0]["tpt"]) <= 1.5 * statistics.median(wsm[-1]["tpt"])
    # As implemented (2026-11-23): first vs last 50 requests in dispatch (arrival) order, among the
    # first warmup_min completions.
    by_arr = sorted(reqs[:wmin], key=lambda r: r["arr"])
    tpt = [r["svc"] / max(1, r["n"]) for r in by_arr]
    res["W-e-dispatch"] = statistics.median(tpt[:50]) <= 1.5 * statistics.median(tpt[-50:])
    del ws_full
    return res


def lambda_cap(model, rng):
    reqs = simulate(rng, model, 2000, k=16)
    return (len(reqs) - 1) / (reqs[-1]["c"] - reqs[0]["c"])


def _task(args):
    model, cap, kind, x, size, wmin, wmax, trials, seed = args
    rng = random.Random(seed)
    counts: dict[str, int] = {}
    for _ in range(trials):
        reqs = simulate(rng, model, wmax, rate=cap * x if kind == "open" else None, k=x if kind == "closed" else None)
        for opt, ok in evaluate(reqs, wmin, wmax, kind == "open", rng).items():
            counts[opt] = counts.get(opt, 0) + int(ok)
    return {"model": model, "lambda_cap_rps": round(cap, 3), "cell": f"{kind} {'rho' if kind == 'open' else 'k'}={x}",
            "size": size, "seed": seed, **{o: round(c / trials, 4) for o, c in counts.items()}}


def main(trials: int) -> None:
    import multiprocessing as mp

    tasks = []
    seed = 20261123
    for model in ("7B", "3B"):
        cap = lambda_cap(model, random.Random(seed))
        for kind, x in [("open", r) for r in (0.20, 0.40, 0.60, 0.75, 0.85, 0.92)] + [("closed", k) for k in (1, 2, 4, 8, 12, 16)]:
            for size, (wmin, wmax) in (("pilot", (100, 200)), ("main", (200, 400))):
                seed += 1
                tasks.append((model, cap, kind, x, size, wmin, wmax, trials, seed))
    with mp.Pool() as pool:
        rows = []
        for row in pool.imap(_task, tasks):
            rows.append(row)
            print(json.dumps(row), flush=True)
    (HERE / "results.json").write_text(json.dumps({"trials_per_cell": trials, "rows": rows}, indent=1) + "\n")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 400)
