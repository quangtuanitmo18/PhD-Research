"""Detection power of the W-e gate (first-window per-token time <= 1.5 x last window) on a COLD engine.

Cold model (assumed, not measured): the per-token time of the j-th completed warm-up request is
multiplied by 1 + (f - 1) * exp(-j / tau), f in {1.5, 2, 3, 5}, tau in {10, 30} completions.
Requests come from warmup_rule_sim.simulate (warm engine) and only their per-token times are scaled,
so this measures the gate's statistics, not a real vLLM cold start (whose size is unknown).
"""
import json, math, random, statistics, sys
sys.path.insert(0, ".")
import warmup_rule_sim as w

def gate(reqs, wmin, f, tau):
    tpt = [r["svc"] / max(1, r["n"]) * (1 + (f - 1) * math.exp(-j / tau)) for j, r in enumerate(reqs[:wmin])]
    first, last = statistics.median(tpt[:50]), statistics.median(tpt[wmin - 50:wmin])
    return first <= 1.5 * last

rng = random.Random(7); rows = []
for model in ("7B",):
    cap = w.lambda_cap(model, rng)
    for kind, x in (("open", 0.4), ("open", 0.92), ("closed", 1), ("closed", 16)):
        for wmin in (100, 200):
            for f in (1.5, 2.0, 3.0, 5.0):
                for tau in (10, 30):
                    passes = sum(gate(w.simulate(rng, model, wmin, rate=cap * x if kind == "open" else None,
                                                 k=x if kind == "closed" else None), wmin, f, tau) for _ in range(500))
                    rows.append({"cell": f"{kind} {x}", "warmup_min": wmin, "f": f, "tau": tau, "gate_pass_rate": passes / 500})
json.dump(rows, open("cold-power.json", "w"), indent=1)
for r in rows: print(r)
