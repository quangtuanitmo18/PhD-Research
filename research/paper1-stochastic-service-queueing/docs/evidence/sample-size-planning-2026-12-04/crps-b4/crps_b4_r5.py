"""R5 COPY of crps_b4_r4.py (reviewer ruling on revision 4, item 6c). Changes against crps_b4_r4.py,
error terms only (the integration and therefore the value are unchanged):
  * the table and truncation terms are scaled by e^B, not max(e^B, y): the table and the window
    truncation are used only on [e^A, e^B] (and the closed piece (y, e^A) is bounded by e^A <= e^B);
    on (e^B, y) the integrand is taken as 1 and its error is bounded through the tail term:
    int_{e^B}^y (1 - F^2) + int_y^inf S^2 <= 2 int_{e^B}^inf S <= 2 * tail, so
        trunc = 4e-17 * e^B,  table = 2 * eps_tab * e^B,  tail term = tail (y < e^B) or 2 * tail (y >= e^B);
  * if the non-quadrature part of the budget alone exceeds the target, the routine raises at once
    instead of halving h (halving cannot reduce it).

R4 COPY of crps_b4.py (reviewer ruling on revision 4, item 4): identical except that the error
estimate adds a floating-point round-off term, roundoff = 16 * ulp(max(|value|, y, 1)), exactly as
the current crps_mixture does (analysis/main/probability_scores.py, "roundoff_floor"). Values are
unchanged unless the extra term forces a refinement (it cannot at target 1e-8 for value, y < 1e6).

PROTOTYPE of option b4 (docs/decisions/2026-11-13-paper1-crps-runtime.md section 3): fast online CRPS.

Not adopted, not wired into analysis/main. Pure standard library. Evidence only.

Method
------
CRPS(F, y) = int_0^y F(s)^2 ds + int_y^inf S(s)^2 ds, S = 1 - F, with the mixture
F(s) = sum_n p_n F_n(s).  In every online mixture the production code builds
(analysis.main.service_model.service_distribution_spec) all components share the family and the
shape parameter; only the scale moves with N.  So in t = log s every component is the same base
CDF shifted: F_n(e^t) = G(t - m_n), with
  lognormal (mu_n, sigma):  m_n = mu_n,          G(v) = Phi(v / sigma)
  gamma (k, theta_n):       m_n = log theta_n,   G(v) = P(k, e^v)       (regularised lower gamma)
  weibull (k, lambda_n):    m_n = log lambda_n,  G(v) = 1 - exp(-e^{k v})
The integral is taken in t (ds = e^t dt) by a FIXED composite Gauss-Kronrod 7/15 rule:
uniform panels of width h = c * w_G (w_G = half the 16%-84% width of G in v, c = 0.5 default),
with an extra breakpoint at log y.

Speed comes from three exact-or-bounded devices:
1. Windowing.  Outside [v_lo, v_hi] G is 0 or 1 to within 1e-17 (Phi(-8.5) < 1e-17 etc.), so at
   a node only components with t - m_n inside the window are evaluated; the rest contribute
   their prefix / suffix mass exactly (components sorted by m_n, bisect + prefix sums).
2. Closed-form outer pieces.  Beyond the support [A, B] = [min m + v_lo, max m + v_hi] the
   integrand is exactly e^t (or 0) up to the 1e-17 truncation, integrated analytically.
3. Gamma only: G is read from a cubic-Hermite table in v (values from the production
   regularized_gamma_pq, slopes from the exact log-scale density), built once per shape k and
   cached; its interpolation error is measured at every cell midpoint at build time.

Error budget (absolute, seconds), returned as error_estimate_s:
  quad  = sum over panels |K15 - G7|   (conservative: bounds the G7 error, K15 is used)
  tail  = sum_n p_n E[X_n 1{X_n > e^B}] (production distribution_tail_first_moment; same bound as
          the current routine)
  trunc = 2 * 1e-17 * max(e^B, y)      (window truncation)
  table = 2 * eps_tab * max(e^B, y)    (gamma only; eps_tab = measured max midpoint error, x 4
          as a safety factor for non-midpoint points)
If the total exceeds the target (default 1e-8, the current selection_abs_cap_s) h is halved and
the integral recomputed (at most MAX_REFINE times); otherwise a RuntimeError is raised.
"""
from __future__ import annotations

import bisect
import math
from collections.abc import Sequence
from dataclasses import dataclass

from analysis.main.probability_scores import (
    DistributionSpec,
    distribution_tail_first_moment,
    regularized_gamma_pq,
)

TRUNC_EPS = 1e-17
TARGET_ABS_S = 1e-8
PANEL_C = 0.5
MAX_REFINE = 4
TABLE_TOL = 1e-13
_SQRT2 = math.sqrt(2.0)

# Gauss-Kronrod 7/15 on [-1, 1] (QUADPACK qk15). Kronrod abscissae xgk[0..7] (xgk[7] = 0),
# Kronrod weights wgk, Gauss-7 weights wg for xgk[1], xgk[3], xgk[5], xgk[7].
_XGK = (0.991455371120812639206854697526329, 0.949107912342758524526189684047851,
        0.864864423359769072789712788640926, 0.741531185599394439863864773280788,
        0.586087235467691130294144845693013, 0.405845151377397166906606412076961,
        0.207784955007898467600689403773245, 0.000000000000000000000000000000000)
_WGK = (0.022935322010529224963732008058970, 0.063092092629978553290700663189204,
        0.104790010322250183839876322541518, 0.140653259715525918745189590510238,
        0.169004726639267902826583426598550, 0.190350578064785409913256402421014,
        0.204432940075298892414161999234649, 0.209482141084727828012999174891714)
_WG = (0.129484966168869693270611432679082, 0.279705391489276667901467771423780,
       0.381830050505118944950369775488975, 0.417959183673469387755102040816327)
# node list on [-1,1] with (kronrod weight, gauss weight)
_NODES: tuple[tuple[float, float, float], ...] = tuple(
    [(-_XGK[i], _WGK[i], (_WG[i // 2] if i % 2 == 1 else 0.0)) for i in range(7)]
    + [(0.0, _WGK[7], _WG[3])]
    + [(_XGK[i], _WGK[i], (_WG[i // 2] if i % 2 == 1 else 0.0)) for i in range(6, -1, -1)]
)


def gk15_selfcheck() -> float:
    """Max abs error of K15 on x^d (d <= 22) and G7 on x^d (d <= 13) over [-1, 1]."""
    worst = 0.0
    for d in range(23):
        exact = 0.0 if d % 2 else 2.0 / (d + 1)
        k = math.fsum(wk * x**d for x, wk, _ in _NODES)
        worst = max(worst, abs(k - exact))
        if d <= 13:
            g = math.fsum(wg * x**d for x, _, wg in _NODES)
            worst = max(worst, abs(g - exact))
    return worst


# ------------------------------------------------------------------------------- gamma table
@dataclass(frozen=True)
class _GammaTable:
    k: float
    v0: float
    h: float
    vals: tuple[float, ...]
    slopes: tuple[float, ...]  # dG/dv * h
    v_lo: float
    v_hi: float
    max_mid_err: float
    halfwidth: float
    build_s: float


_GAMMA_CACHE: dict[float, _GammaTable] = {}


def _gamma_dens_v(k: float, v: float, lg: float) -> float:
    # dG/dv = x^k e^{-x} / Gamma(k), x = e^v
    x = math.exp(v)
    a = k * v - x - lg
    return math.exp(a) if a > -745.0 else 0.0


def _gamma_table(k: float) -> _GammaTable:
    tab = _GAMMA_CACHE.get(k)
    if tab is not None:
        return tab
    import time

    t0 = time.perf_counter()
    lg = math.lgamma(k)
    # window in v = log(x): find where P < eps (left) and Q < eps (right)
    v_med = math.log(max(k - 1.0 / 3.0, 1e-3))
    step = 0.05
    v_lo = v_med
    while regularized_gamma_pq(k, math.exp(v_lo))[0] > TRUNC_EPS:
        v_lo -= step
    v_hi = v_med
    while regularized_gamma_pq(k, math.exp(v_hi))[1] > TRUNC_EPS:
        v_hi += step
    w = _quantile_halfwidth(lambda v: regularized_gamma_pq(k, math.exp(v))[0], v_lo, v_hi)
    h = w / 256.0
    while True:
        n = int(math.ceil((v_hi - v_lo) / h)) + 1
        vs = [v_lo + i * h for i in range(n)]
        vals = [regularized_gamma_pq(k, math.exp(v))[0] for v in vs]
        slopes = [_gamma_dens_v(k, v, lg) * h for v in vs]
        worst = 0.0
        for i in range(n - 1):
            vm = vs[i] + 0.5 * h
            exact = regularized_gamma_pq(k, math.exp(vm))[0]
            approx = 0.5 * (vals[i] + vals[i + 1]) + 0.125 * (slopes[i] - slopes[i + 1])
            worst = max(worst, abs(approx - exact))
        if worst <= TABLE_TOL or h < w / 8192.0:
            break
        h *= 0.5
    tab = _GammaTable(k, v_lo, h, tuple(vals), tuple(slopes), v_lo, vs[-1], worst, w,
                      time.perf_counter() - t0)
    _GAMMA_CACHE[k] = tab
    return tab


def _quantile_halfwidth(cdf, lo: float, hi: float) -> float:
    def q(p: float) -> float:
        a, b = lo, hi
        for _ in range(80):
            m = 0.5 * (a + b)
            if cdf(m) < p:
                a = m
            else:
                b = m
        return 0.5 * (a + b)

    return 0.5 * (q(0.8413447460685429) - q(0.15865525393145707))


# ------------------------------------------------------------------------------- main routine
@dataclass(frozen=True)
class B4Result:
    value_s: float
    error_estimate_s: float
    quad_err_s: float
    tail_bound_s: float
    trunc_bound_s: float
    table_bound_s: float
    panels: int
    nodes: int
    component_evals: int
    refinements: int
    h: float
    roundoff_s: float = 0.0


def _prepare(components: Sequence[DistributionSpec], probabilities: Sequence[float]):
    pairs = [(c, float(p)) for c, p in zip(components, probabilities, strict=True) if p > 0.0]
    if not pairs:
        raise ValueError("no positive weight")
    tot = math.fsum(p for _, p in pairs)
    if abs(tot - 1.0) > 1e-12:
        raise ValueError(f"probabilities must sum to 1 within 1e-12, got {tot!r}")
    kind = pairs[0][0].kind
    if kind not in ("lognormal", "gamma", "weibull"):
        raise NotImplementedError(f"prototype covers lognormal/gamma/weibull, got {kind}")
    shape_idx = 1 if kind == "lognormal" else 0
    shape = pairs[0][0].parameters[shape_idx]
    for c, _ in pairs:
        if c.kind != kind or c.parameters[shape_idx] != shape:
            raise NotImplementedError("prototype requires a common family and shape (scale mixture)")
    if kind == "lognormal":
        if shape <= 0.0:
            raise NotImplementedError("sigma = 0 not covered")
        locs = [c.parameters[0] for c, _ in pairs]
    else:
        locs = [math.log(c.parameters[1]) for c, _ in pairs]
    order = sorted(range(len(pairs)), key=lambda i: locs[i])
    m = [locs[i] for i in order]
    p = [pairs[i][1] / tot for i in order]
    comps = [pairs[i][0] for i in order]
    prefix = [0.0]
    for pv in p:
        prefix.append(prefix[-1] + pv)
    # exact-ish suffix masses (avoid 1 - prefix cancellation)
    suffix = [0.0] * (len(p) + 1)
    for i in range(len(p) - 1, -1, -1):
        suffix[i] = suffix[i + 1] + p[i]
    return kind, shape, m, p, comps, prefix, suffix


def crps_b4(
    components: Sequence[DistributionSpec],
    probabilities: Sequence[float],
    y_obs: float,
    *,
    target_abs_s: float = TARGET_ABS_S,
    panel_c: float = PANEL_C,
) -> B4Result:
    y = float(y_obs)
    if not math.isfinite(y) or y < 0.0:
        raise ValueError(f"y_obs must be finite and >= 0, got {y_obs!r}")
    kind, shape, m, p, comps, prefix, suffix = _prepare(components, probabilities)
    nc = len(m)

    table_eps = 0.0
    if kind == "lognormal":
        sig = shape
        v_lo, v_hi = -8.5 * sig, 8.5 * sig  # 0.5 erfc(8.5 / sqrt2) = 9.5e-18
        w = sig
        inv = 1.0 / (sig * _SQRT2)

        def window_sum(t: float, i0: int, i1: int, upper: bool) -> float:
            erfc = math.erfc
            acc = 0.0
            if upper:  # sum p (1 - G)
                for i in range(i0, i1):
                    acc += p[i] * erfc((t - m[i]) * inv)
            else:
                for i in range(i0, i1):
                    acc += p[i] * erfc((m[i] - t) * inv)
            return 0.5 * acc
    elif kind == "weibull":
        kw = shape
        v_lo = math.log(TRUNC_EPS) / kw  # 1 - exp(-e^{kv}) <= e^{kv} <= 1e-17
        v_hi = math.log(-math.log(TRUNC_EPS)) / kw  # exp(-e^{kv}) <= 1e-17
        w = _quantile_halfwidth(lambda v: -math.expm1(-math.exp(kw * v)), v_lo, v_hi)

        def window_sum(t: float, i0: int, i1: int, upper: bool) -> float:
            exp, expm1 = math.exp, math.expm1
            acc = 0.0
            if upper:
                for i in range(i0, i1):
                    acc += p[i] * exp(-exp(kw * (t - m[i])))
            else:
                for i in range(i0, i1):
                    acc += p[i] * -expm1(-exp(kw * (t - m[i])))
            return acc
    else:  # gamma
        tab = _gamma_table(shape)
        v_lo, v_hi, w = tab.v_lo, tab.v_hi, tab.halfwidth
        table_eps = 4.0 * tab.max_mid_err
        v0, hinv, vals, sl = tab.v0, 1.0 / tab.h, tab.vals, tab.slopes
        nlast = len(vals) - 1

        def window_sum(t: float, i0: int, i1: int, upper: bool) -> float:
            acc = 0.0
            for i in range(i0, i1):
                u = (t - m[i] - v0) * hinv
                j = int(u)
                if j >= nlast:
                    g = 1.0
                elif j < 0:
                    g = 0.0
                else:
                    s_ = u - j
                    s2 = s_ * s_
                    s3 = s2 * s_
                    g = ((2 * s3 - 3 * s2 + 1) * vals[j] + (s3 - 2 * s2 + s_) * sl[j]
                         + (-2 * s3 + 3 * s2) * vals[j + 1] + (s3 - s2) * sl[j + 1])
                acc += p[i] * g
            if upper:
                return (suffix[i0] - suffix[i1]) - acc
            return acc

    a_sup = m[0] + v_lo
    b_sup = m[-1] + v_hi
    e_a, e_b = math.exp(a_sup), math.exp(b_sup)

    evals = 0

    def integrand(t: float, upper: bool) -> float:
        nonlocal evals
        # components with t - m_i > v_hi -> G = 1 ; t - m_i < v_lo -> G = 0
        i0 = bisect.bisect_left(m, t - v_hi)  # m[i] < t - v_hi for i < i0
        i1 = bisect.bisect_right(m, t - v_lo)  # m[i] > t - v_lo for i >= i1
        evals += i1 - i0
        if upper:
            sf = suffix[i1] + window_sum(t, i0, i1, True)
            sf = min(1.0, max(0.0, sf))
            return math.exp(t) * sf * sf
        cdf = prefix[i0] + window_sum(t, i0, i1, False)
        cdf = min(1.0, max(0.0, cdf))
        return math.exp(t) * cdf * cdf

    def integrate(lo: float, hi: float, upper: bool, h: float) -> tuple[float, float, int]:
        if hi <= lo:
            return 0.0, 0.0, 0
        npan = max(1, int(math.ceil((hi - lo) / h)))
        hp = (hi - lo) / npan
        tot_k = 0.0
        tot_e = 0.0
        for j in range(npan):
            a = lo + j * hp
            c = a + 0.5 * hp
            r = 0.5 * hp
            sk = 0.0
            sg = 0.0
            for x, wk, wg in _NODES:
                f = integrand(c + r * x, upper)
                sk += wk * f
                sg += wg * f
            tot_k += r * sk
            tot_e += r * abs(sk - sg)
        return tot_k, tot_e, npan

    tail_raw = math.fsum(pv * distribution_tail_first_moment(c, e_b) for c, pv in zip(comps, p))
    tail = tail_raw if y < e_b else 2.0 * tail_raw
    trunc = 4.0 * TRUNC_EPS * e_b  # F error <= 1e-17 per point on [e^A, e^B] and on (y, e^A)
    table_b = 2.0 * table_eps * e_b  # table used only on [e^A, e^B]

    h = panel_c * w
    for refine in range(MAX_REFINE + 1):
        evals = 0
        if y <= e_a:
            closed = e_a - y
            vk, ve, np_ = integrate(a_sup, b_sup, True, h)
        elif y >= e_b:
            closed = y - e_b
            vk, ve, np_ = integrate(a_sup, b_sup, False, h)
        else:
            ly = math.log(y)
            closed = 0.0
            v1, e1, n1 = integrate(a_sup, ly, False, h)
            v2, e2, n2 = integrate(ly, b_sup, True, h)
            vk, ve, np_ = v1 + v2, e1 + e2, n1 + n2
        roundoff = 16.0 * math.ulp(max(abs(closed + vk), y, 1.0))
        fixed_err = tail + trunc + table_b + roundoff
        total_err = ve + fixed_err
        if total_err <= target_abs_s:
            break
        if fixed_err > target_abs_s:
            raise RuntimeError(f"b4 non-quadrature budget {fixed_err:.3e} > target {target_abs_s:.3e}")
        h *= 0.5
    else:
        raise RuntimeError(f"b4 error budget {total_err:.3e} > target {target_abs_s:.3e} after refinement")
    return B4Result(value_s=closed + vk, error_estimate_s=total_err, quad_err_s=ve, tail_bound_s=tail,
                    trunc_bound_s=trunc, table_bound_s=table_b, panels=np_, nodes=15 * np_,
                    component_evals=evals, refinements=refine, h=h, roundoff_s=roundoff)


def crps_b4_value(components, probabilities, y_obs) -> float:
    """Same call shape as crps_mixture(components, probabilities, y_obs); returns the CRPS value."""
    return crps_b4(components, probabilities, y_obs).value_s
