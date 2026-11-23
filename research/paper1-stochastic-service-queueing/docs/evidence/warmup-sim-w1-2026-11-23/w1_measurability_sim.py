"""W-1 (T9 on image 2g, 2026-11-23): measurability rule of the W-e engine-warmth gate.

Read-only study for the amendment note to the signed W-e note (Category B). Nothing here is used by
the harness. The engine model, workload and cells are those of the signed study
(docs/evidence/warmup-sim-2026-11-23/warmup_rule_sim.py, imported unchanged).

Added here: a request may have no per-token time (N < 2 output tokens, or no decode time). Each
request is missing independently with probability q(M) by its mark M. Scenarios:
- mlx-upper: the 95 % upper bound (rule of three) of what the MLX WP2a data shows, per mark: 0 of 880
  requests at M = 32 (3/880), 0 of 240 at M = 128 and at M = 512 (3/240); M = 256 has no data and
  takes the largest bound (3/240). See mlx-per-token-availability.json.
- zero: q = 0 (the signed study's assumption).
- worse-5, worse-10: q = 5 % and 10 % at every mark (sensitivity).
- stress-75: q = 75 % at every mark: about 12 values per 50-window, near the proposed minimum of 10.

Gates (both: median per-token time, first window <= 1.5 x last window, dispatch order among the
warmup_min completed warm-up requests):
- current (as implemented in f0f4b42): the present per-token times in dispatch order; UNMEASURABLE
  unless at least 2 x 50 = 100 are present (and >= 10 among the first 50); windows = first 50 and last
  50 present values.
- proposed: the first 50 and the last 50 dispatched requests; UNMEASURABLE unless each window has at
  least 10 present values; each median over the present values of its window.

Reported per cell: P(NOT_WARM) and P(UNMEASURABLE) on a warm engine (target <= 1 % each, per run), and
the pass rate on a cold engine (cold model of the signed study: per-token time of the j-th warm-up
request x (1 + (f - 1) exp(-j / tau))).
"""

from __future__ import annotations

import json
import math
import random
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIGNED = HERE.parent / "warmup-sim-2026-11-23"
sys.path.insert(0, str(SIGNED))
import warmup_rule_sim as w  # noqa: E402  (the signed study, unchanged)

WINDOW, MIN_PER_WINDOW, RATIO = 50, 10, 1.5
SCENARIOS = {
    "mlx-upper": {32: 3 / 880, 128: 3 / 240, 256: 3 / 240, 512: 3 / 240},
    "zero": {m: 0.0 for m in w.MARKS},
    "worse-5": {m: 0.05 for m in w.MARKS},
    "worse-10": {m: 0.10 for m in w.MARKS},
    "stress-75": {m: 0.75 for m in w.MARKS},
}


class _N(int):
    """An output length that remembers its mark."""

    mark: int


def _draw(rng: random.Random) -> int:
    mark = rng.choice(w.MARKS)
    n = _N(min(mark, rng.choice(w.NAT)))
    n.mark = mark
    return n


w.draw = _draw  # simulate() calls w.draw; only the mark is added, the draw is the same


def per_token(reqs, wmin, q, rng, cold=None):
    """Per-token times of the first wmin completions in dispatch (arrival) order; None = missing."""
    first = reqs[:wmin]
    by_completion = {id(r): j for j, r in enumerate(first)}
    out = []
    for r in sorted(first, key=lambda r: r["arr"]):
        if rng.random() < q[r["n"].mark]:
            out.append(None)
            continue
        t = r["svc"] / max(1, r["n"])
        if cold is not None:
            f, tau = cold
            t *= 1 + (f - 1) * math.exp(-by_completion[id(r)] / tau)
        out.append(t)
    return out


def gate_current(tpt):
    present = [t for t in tpt if t is not None]
    if len(present) < 2 * WINDOW or len(present[:WINDOW]) < MIN_PER_WINDOW:
        return "UNMEASURABLE"
    ratio = statistics.median(present[:WINDOW]) / statistics.median(present[-WINDOW:])
    return "NOT_WARM" if ratio > RATIO else "PASSED"


def gate_proposed(tpt):
    head = [t for t in tpt[:WINDOW] if t is not None]
    tail = [t for t in tpt[-WINDOW:] if t is not None]
    if len(head) < MIN_PER_WINDOW or len(tail) < MIN_PER_WINDOW:
        return "UNMEASURABLE"
    ratio = statistics.median(head) / statistics.median(tail)
    return "NOT_WARM" if ratio > RATIO else "PASSED"


GATES = {"current": gate_current, "proposed": gate_proposed}


def _warm_task(args):
    model, cap, kind, x, size, wmin, trials, seed = args
    rng = random.Random(seed)
    counts = {(s, g, o): 0 for s in SCENARIOS for g in GATES for o in ("NOT_WARM", "UNMEASURABLE")}
    for _ in range(trials):
        reqs = w.simulate(rng, model, wmin, rate=cap * x if kind == "open" else None, k=x if kind == "closed" else None)
        for s, q in SCENARIOS.items():
            tpt = per_token(reqs, wmin, q, rng)
            for g, fn in GATES.items():
                out = fn(tpt)
                if out != "PASSED":
                    counts[(s, g, out)] += 1
    row = {"model": model, "cell": f"{kind} {'rho' if kind == 'open' else 'k'}={x}", "size": size,
           "warmup_min": wmin, "trials": trials, "seed": seed}
    for (s, g, o), c in counts.items():
        row[f"{s}|{g}|{o}"] = round(c / trials, 5)
    return row


def _cold_task(args):
    cell, wmin, f, tau, trials, seed, cap = args
    kind, x = cell
    rng = random.Random(seed)
    passes = {(s, g): 0 for s in ("mlx-upper", "worse-10", "stress-75") for g in GATES}
    for _ in range(trials):
        reqs = w.simulate(rng, "7B", wmin, rate=cap * x if kind == "open" else None, k=x if kind == "closed" else None)
        for s in ("mlx-upper", "worse-10", "stress-75"):
            tpt = per_token(reqs, wmin, SCENARIOS[s], rng, cold=(f, tau))
            for g, fn in GATES.items():
                passes[(s, g)] += fn(tpt) == "PASSED"
    row = {"cell": f"{kind} {x}", "warmup_min": wmin, "f": f, "tau": tau, "trials": trials}
    for (s, g), c in passes.items():
        row[f"{s}|{g}|pass"] = round(c / trials, 4)
    return row


def main(trials: int, cold_trials: int) -> None:
    import multiprocessing as mp

    seed = 20261124
    warm, caps = [], {}
    for model in ("7B", "3B"):
        caps[model] = w.lambda_cap(model, random.Random(seed))
        for kind, x in [("open", r) for r in (0.20, 0.40, 0.60, 0.75, 0.85, 0.92)] + [("closed", k) for k in (1, 2, 4, 8, 12, 16)]:
            for size, (wmin, _wmax) in (("pilot", (100, 200)), ("main", (200, 400))):
                seed += 1
                warm.append((model, caps[model], kind, x, size, wmin, trials, seed))
    cold = []
    for cell in (("open", 0.4), ("open", 0.92), ("closed", 1), ("closed", 16)):
        for wmin in (100, 200):
            for f in (1.5, 2.0, 3.0, 5.0):
                for tau in (10, 30):
                    seed += 1
                    cold.append((cell, wmin, f, tau, cold_trials, seed, caps["7B"]))
    with mp.Pool() as pool:
        warm_rows = []
        for row in pool.imap(_warm_task, warm):
            warm_rows.append(row)
            print(json.dumps(row), flush=True)
        cold_rows = []
        for row in pool.imap(_cold_task, cold):
            cold_rows.append(row)
            print(json.dumps(row), flush=True)
    (HERE / "results.json").write_text(json.dumps({"trials_per_warm_cell": trials, "trials_per_cold_cell": cold_trials,
                                                   "scenarios": {k: {str(m): v for m, v in q.items()} for k, q in SCENARIOS.items()},
                                                   "warm": warm_rows, "cold": cold_rows}, indent=1) + "\n")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 1000, int(sys.argv[2]) if len(sys.argv) > 2 else 500)
