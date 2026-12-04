"""Independent brute-force CRPS reference for the b4 tests (b4 record section 7).

Port of docs/evidence/sample-size-planning-2026-12-04/crps-b4/common_r4.py:63-117. It shares no
code with analysis.main.probability_scores.crps_b4: it has its own Gauss-Kronrod 15 node table
(typed in from QUADPACK qk15) and no windowing; it only uses the production component
distribution_cdf / distribution_sf / distribution_tail_first_moment.
"""
from __future__ import annotations

import math

from analysis.main.probability_scores import (
    distribution_cdf,
    distribution_sf,
    distribution_tail_first_moment,
)

# QUADPACK qk15: abscissae of the 15-point Kronrod rule (positive half, last is 0) and weights.
_XGK = (
    0.991455371120812639206854697526329,
    0.949107912342758524526189684047851,
    0.864864423359769072789712788640926,
    0.741531185599394439863864773280788,
    0.586087235467691130294144838258730,
    0.405845151377397166906606412076961,
    0.207784955007898467600689403773245,
    0.000000000000000000000000000000000,
)
_WGK = (
    0.022935322010529224963732008058970,
    0.063092092629978553290700663189204,
    0.104790010322250183839876322541518,
    0.140653259715525918745189590510238,
    0.169004726639267902826583426598550,
    0.190350578064785409913256402421014,
    0.204432940075298892414161999234649,
    0.209482141084727828012999174891714,
)
_NODES = tuple(
    [(-x, w) for x, w in zip(_XGK[:-1], _WGK[:-1], strict=True)]
    + [(0.0, _WGK[-1])]
    + [(x, w) for x, w in zip(_XGK[-2::-1], _WGK[-2::-1], strict=True)]
)


def brute_crps(components, probabilities, y: float, npan: int) -> dict:
    """{'value', 'outer_bound', 'lo', 'hi'} at npan composite GK15 panels per segment in log s."""
    tot = math.fsum(probabilities)
    pairs = [(c, p / tot) for c, p in zip(components, probabilities, strict=True) if p > 0.0]

    def F(s):
        return math.fsum(p * distribution_cdf(c, s) for c, p in pairs)

    def S(s):
        return math.fsum(p * distribution_sf(c, s) for c, p in pairs)

    def tail(u):
        return math.fsum(p * distribution_tail_first_moment(c, u) for c, p in pairs)

    lo = 1e-6
    while F(lo) > 1e-13:
        lo *= 0.5
    hi = 10.0
    while tail(hi) > 1e-16:
        hi *= 2.0

    def integ(a, b, up):
        if b <= a:
            return 0.0
        h = (b - a) / npan
        acc = []
        for j in range(npan):
            cc = a + (j + 0.5) * h
            for x, wk in _NODES:
                s = math.exp(cc + 0.5 * h * x)
                v = S(s) if up else F(s)
                acc.append(0.5 * h * wk * s * v * v)
        return math.fsum(acc)

    la, lb = math.log(lo), math.log(hi)
    f_lo = F(lo)
    t_hi = tail(hi)
    outer = lo * f_lo * f_lo + t_hi
    if y <= lo:
        val = (lo - y) + integ(la, lb, True)
        outer += 2.0 * (lo - y) * f_lo
    elif y >= hi:
        val = integ(la, lb, False) + (y - hi)
        outer += 2.0 * t_hi
    else:
        ly = math.log(y)
        val = integ(la, ly, False) + integ(ly, lb, True)
    return {"value": val, "outer_bound": outer, "lo": lo, "hi": hi}


def brute2(components, probabilities, y: float, npan: int = 120) -> dict:
    """Value at 2*npan panels; 'res_diff' = |fine - coarse|."""
    a = brute_crps(components, probabilities, y, npan)
    b = brute_crps(components, probabilities, y, 2 * npan)
    return {"value": b["value"], "coarse": a["value"], "res_diff": abs(b["value"] - a["value"]),
            "outer_bound": b["outer_bound"], "lo": b["lo"], "hi": b["hi"]}
