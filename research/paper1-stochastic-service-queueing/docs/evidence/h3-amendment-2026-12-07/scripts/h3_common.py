"""H3 amendment (draft, pre-DEV, Category B, NOT signed) - the fixed rule and shared helpers.

The rule is implemented exactly as written in the brief of 2026-12-07; nothing here is tuned.
Pure Python (the project venv has no numpy). Numbers only; no prompt or output text is read.

Rule, per run r (K = 16):
  S_hat_i = E[S_i | x_i, z_i, N_i] under the kernel; r_i = ln S_i - E[ln S_i | x_i, z_i, N_i];
  t_adm,i = time of i's FIRST_SCHEDULED event; decision_id from that event;
  A_pred_i = #{j != i : t_adm,i < t_adm,j <= t_adm,i + S_hat_i, decision_id_j != decision_id_i};
  interior filter: keep i iff t_adm,i + S_hat_i <= max_j t_adm,j;
  dA_i = A_pred_i - lambda_r * S_hat_i, lambda_r = rho_nom,r * lambda_cap_hat;
  R = Spearman(r_i, dA_i) over kept i (average ranks for ties).
Across runs: Rbar_s = mean over the three loads; 95 % t interval (df = 2) over the three seeds;
HOLDS if the CI is strictly inside (-0.10, +0.10), REJECTED if strictly outside [-0.10, +0.10],
UNDECIDED otherwise.
"""
from __future__ import annotations

import bisect
import hashlib
import math
import statistics as st

EULER_GAMMA = 0.5772156649015329
T975_DF2 = 4.302652729911275  # t_{0.975, 2}
MARGIN = 0.10


def seed_of(*parts) -> int:
    return int.from_bytes(hashlib.sha256(repr(parts).encode()).digest()[:8], 'big')


# ---------------------------------------------------------------- kernel moments (closed forms)
def digamma(x: float) -> float:
    acc = 0.0
    while x < 6.0:
        acc -= 1.0 / x
        x += 1.0
    f = 1.0 / (x * x)
    return acc + math.log(x) - 0.5 / x - f * (1.0 / 12 - f * (1.0 / 120 - f * (1.0 / 252 - f * (1.0 / 240 - f / 132))))


def spec_moments(kind: str, params: tuple[float, float]) -> tuple[float, float]:
    """(E[S], E[ln S]) for the DistributionSpec parametrisations of analysis/main/service_model.py:
    lognormal (mu, sigma); gamma (shape k, scale theta); weibull (shape k, scale lambda)."""
    a, b = params
    if kind == 'lognormal':
        return math.exp(a + 0.5 * b * b), a
    if kind == 'gamma':
        return a * b, digamma(a) + math.log(b)
    if kind == 'weibull':
        return b * math.gamma(1.0 + 1.0 / a), math.log(b) - EULER_GAMMA / a
    raise ValueError(kind)


# ---------------------------------------------------------------- statistics
def avg_ranks(v: list[float]) -> list[float]:
    order = sorted(range(len(v)), key=v.__getitem__)
    ranks = [0.0] * len(v)
    i = 0
    n = len(v)
    while i < n:
        j = i
        while j + 1 < n and v[order[j + 1]] == v[order[i]]:
            j += 1
        r = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = r
        i = j + 1
    return ranks


def pearson(a: list[float], b: list[float]) -> float:
    ma, mb = math.fsum(a) / len(a), math.fsum(b) / len(b)
    sab = math.fsum((x - ma) * (y - mb) for x, y in zip(a, b))
    saa = math.fsum((x - ma) ** 2 for x in a)
    sbb = math.fsum((y - mb) ** 2 for y in b)
    return sab / math.sqrt(saa * sbb) if saa > 0 and sbb > 0 else float('nan')


def spearman(a: list[float], b: list[float]) -> float:
    if len(a) < 3:
        return float('nan')
    return pearson(avg_ranks(a), avg_ranks(b))


def t_interval_df2(vals: list[float]) -> tuple[float, float, float]:
    assert len(vals) == 3
    m = math.fsum(vals) / 3
    hw = T975_DF2 * st.stdev(vals) / math.sqrt(3)
    return m, m - hw, m + hw


def verdict(lo: float, hi: float) -> str:
    if -MARGIN < lo and hi < MARGIN:
        return 'HOLDS'
    if hi < -MARGIN or lo > MARGIN:
        return 'REJECTED'
    return 'UNDECIDED'


def _binom_cdf(x: int, n: int, p: float) -> float:
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 1.0 if x >= n else 0.0
    lp, lq = math.log(p), math.log1p(-p)
    return min(1.0, math.fsum(math.exp(math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
                                       + k * lp + (n - k) * lq) for k in range(0, x + 1)))


def clopper_pearson(x: int, n: int, alpha: float = 0.05) -> tuple[float, float]:
    # lower: p with P(X >= x | p) = alpha/2; upper: p with P(X <= x | p) = alpha/2 (bisection)
    lower = 0.0
    if x > 0:
        lo, hi = 0.0, 1.0
        for _ in range(100):
            mid = (lo + hi) / 2
            if 1.0 - _binom_cdf(x - 1, n, mid) < alpha / 2:
                lo = mid
            else:
                hi = mid
        lower = (lo + hi) / 2
    upper = 1.0
    if x < n:
        lo, hi = 0.0, 1.0
        for _ in range(100):
            mid = (lo + hi) / 2
            if _binom_cdf(x, n, mid) > alpha / 2:
                lo = mid
            else:
                hi = mid
        upper = (lo + hi) / 2
    return lower, upper


# ---------------------------------------------------------------- the rule
def window_counts(t_sorted: list[float], dec_members: dict, t_i: float, dec_i, end: float) -> int:
    """#{j : t_i < t_j <= end} minus same-decision members in that window (j != i by t_j > t_i)."""
    lo = bisect.bisect_right(t_sorted, t_i)
    hi = bisect.bisect_right(t_sorted, end)
    c = hi - lo
    if dec_i is not None:
        grp = dec_members.get(dec_i)
        if grp is not None and len(grp) > 1:
            c -= sum(1 for tj in grp if t_i < tj <= end)
    return c


def build_trace(t_all: list[float], dec_all: list) -> tuple[list[float], dict, float]:
    t_sorted = sorted(t_all)
    members: dict = {}
    for t, d in zip(t_all, dec_all):
        if d is not None:
            members.setdefault(d, []).append(t)
    return t_sorted, members, t_sorted[-1]


def rule_run(trace, reqs: list[tuple[float, object, float, float]], lam: float) -> dict:
    """reqs: (t_adm, decision_id, S_hat, r) for completed, state-qualified requests (seconds)."""
    t_sorted, members, t_max = trace
    r_k, dA, A_k, sh_k = [], [], [], []
    excluded = 0
    for t_i, d_i, s_hat, r in reqs:
        end = t_i + s_hat
        if end > t_max:
            excluded += 1
            continue
        a = window_counts(t_sorted, members, t_i, d_i, end)
        r_k.append(r)
        A_k.append(a)
        sh_k.append(s_hat)
        dA.append(a - lam * s_hat)
    return {'n_kept': len(r_k), 'n_excluded': excluded, 'R': spearman(r_k, dA),
            'uncentred_rho_r_Apred': spearman(r_k, A_k), 'rho_r_Shat': spearman(r_k, sh_k)}
