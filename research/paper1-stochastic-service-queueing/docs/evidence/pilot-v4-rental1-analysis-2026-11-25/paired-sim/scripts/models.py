"""Fast equivalents of the pipeline's per-run metric and the M3 state simulator (checked against the repo)."""
import heapq, math, random

from analysis.main.queue_models import simulate_lps_once, derive_replication_seed  # noqa: F401  (L1 uses the repo function)

BASE_SEED = 20261013  # QueuePolicy.base_seed


def metrics(T, d0):
    """p95, p99 (Hyndman-Fan type 7), mean and P(T <= d0) with |A_r| = len(T) (no timeouts)."""
    s = sorted(T)
    n = len(s)
    out = {}
    for lab, q in (('p95', 0.95), ('p99', 0.99)):
        pos = q * (n - 1)
        lo = math.floor(pos)
        hi = math.ceil(pos)
        out[lab] = s[lo] if lo == hi else s[lo] + (pos - lo) * (s[hi] - s[lo])
    out['mean'] = math.fsum(s) / n
    # count T <= d0
    import bisect
    out['P'] = bisect.bisect_right(s, d0) / n
    return out


def state_sim(arr, draw, K, rng):
    """Same semantics as queue_models.simulate_state for distinct arrival times: departures at t,
    then arrivals at t, then joint FCFS admission; service drawn at admission with the post-decision
    (c_adm, q_adm). Returns totals T."""
    n = len(arr)
    T = [0.0] * n
    deps = []
    waiting = []
    wpos = 0
    nxt = 0
    while nxt < n or wpos < len(waiting) or deps:
        ta = arr[nxt] if nxt < n else math.inf
        td = deps[0] if deps else math.inf
        t = ta if ta < td else td
        while deps and deps[0] <= t + 1e-12:
            heapq.heappop(deps)
        while nxt < n and abs(arr[nxt] - t) <= 1e-12:
            waiting.append(nxt)
            nxt += 1
        free = K - len(deps)
        if free > 0 and wpos < len(waiting):
            batch = waiting[wpos:wpos + free]
            wpos += len(batch)
            c_adm = len(deps) + len(batch)
            q_adm = len(waiting) - wpos
            for i in batch:
                svc = draw(i, c_adm, q_adm, rng)
                T[i] = (t - arr[i]) + svc
                heapq.heappush(deps, t + svc)
    return T


def m3_draw_factory(kernel, L, N_oracle, M, n_given_m, online):
    b0, b1, b2, b3 = kernel['beta']
    sig = kernel['sigma']
    lnc = [0.0] + [math.log(c) for c in range(1, 65)]
    base = [b0 + b1 * math.log1p(l) for l in L]
    if not online:
        lin = [base[i] + b2 * math.log1p(N_oracle[i]) for i in range(len(L))]

        def draw(i, c, q, r):
            return r.lognormvariate(lin[i] + b3 * lnc[c], sig)
    else:
        pools = {int(k): v for k, v in n_given_m.items()}

        def draw(i, c, q, r):
            p = pools[M[i]]
            nn = p[int(r.random() * len(p))]
            return r.lognormvariate(base[i] + b2 * math.log1p(nn) + b3 * lnc[c], sig)
    return draw
