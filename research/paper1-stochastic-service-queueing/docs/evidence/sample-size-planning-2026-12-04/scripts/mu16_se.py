"""mu_hat(16) precision on the planning world: closed loop k = 16, 10 000 completions per run.
Compares the Wald relative SE 1/sqrt(D16) (exponential birth-death MLE) with a batch-means SE
(20 equal-time batches) and with the true spread over 40 independent runs. Planning only.
Usage: python -I mu16_se.py <s11_planning.py> <paper1_dir> <world-cal.json>"""
import heapq, importlib.util, math, random, statistics as st, sys
spec = importlib.util.spec_from_file_location('h', sys.argv[1])
sys.argv = [sys.argv[0], sys.argv[2], '/dev/null', sys.argv[3]]
h = importlib.util.module_from_spec(spec); spec.loader.exec_module(h)

def closed_run(rng, n_done, k=16):
    """All k always in service (client resubmits at once); returns departure times."""
    V, now, heap, deps, i = 0.0, 0.0, [], [], 0
    for _ in range(k):
        m, nt = h.ROWS[rng.randrange(len(h.ROWS))]
        heapq.heappush(heap, (V + nt + h.PREFILL_TOK[m], i)); i += 1
    rate = 1.0 / h.tpot(k)
    while len(deps) < n_done:
        lv, _ = heapq.heappop(heap)
        now += (lv - V) / rate; V = lv; deps.append(now)
        m, nt = h.ROWS[rng.randrange(len(h.ROWS))]
        heapq.heappush(heap, (V + nt + h.PREFILL_TOK[m], i)); i += 1
    return deps

def estimate(deps, batches=20):
    T = deps[-1]; D = len(deps); mu = D / T
    edges = [T * b / batches for b in range(batches + 1)]
    counts = [0] * batches
    for t in deps:
        counts[min(int(t / T * batches), batches - 1)] += 1
    rates = [c / (T / batches) for c in counts]
    se_bm = st.stdev(rates) / math.sqrt(batches) / mu
    return mu, 1 / math.sqrt(D), se_bm

res = [estimate(closed_run(random.Random(500 + r), 10000)) for r in range(40)]
mus = [r[0] for r in res]
print(f"true mu(16) {h.MU[-1]:.4f} rps; runs 40 x 10 000 completions at c = 16")
print(f"mean mu_hat {st.fmean(mus):.4f}; true relative SD per run {st.stdev(mus)/st.fmean(mus):.4%}")
print(f"Wald relative SE per run 1/sqrt(D) {st.fmean(r[1] for r in res):.4%}; batch-means relative SE per run {st.fmean(r[2] for r in res):.4%}")
print(f"two TRAIN runs pooled (D about 2 x 10 000 here; about 16 000 with real ramp and gaps): Wald {1/math.sqrt(20000):.4%}, at D = 16 000 {1/math.sqrt(16000):.4%}, 95 % half-width {1.96/math.sqrt(16000):.4%}")
print(f"pooled true relative SD of two runs {st.stdev(mus)/st.fmean(mus)/math.sqrt(2):.4%}")
