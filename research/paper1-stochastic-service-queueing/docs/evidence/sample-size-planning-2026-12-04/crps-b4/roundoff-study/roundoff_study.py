"""60-digit round-off study for the b4 CRPS error estimate (reviewer ruling of 2026-12-05).

Evidence only. Imports analysis.main.probability_scores.crps_b4 read-only from the code worktree
(branch feature/paper1-main-campaign-code, head 24254ec); edits nothing there.

Reference value (Decimal, 60 significant digits), per case:
    CRPS(F, y) = int_0^y F(s)^2 ds + int_y^inf S(s)^2 ds        (S = 1 - F, computed directly)
integrated in t = log s with composite Gauss-Legendre-20 panels (nodes/weights computed here to
80 digits by Newton's method and checked on monomials), a breakpoint at log y (taken in Decimal),
fine panels (width w/8) on the core of the mixture and 0.5-wide panels outside it. This direct
form has no dropped term: the existing check (tests/analysis/crps_b4_highprec_check.py) uses
y - int_0^inf (1 - F^2), which drops + 2 int_y^inf S; that term is reported here per case as
`tail_2intS` (it is part of the reference, not dropped). Truncation outside [e^L, e^U]:
    int_0^{e^L} F^2 <= e^L F(e^L)^2,   int_{e^U}^inf S^2 <= int_{e^U}^inf S <= sum_n p_n E[X_n 1{X_n > e^U}],
both evaluated in float and reported (`trunc_lo_bound`, `trunc_hi_bound`); [L, U] is widened until
each is <= 1e-35. Convergence: a second run with every panel halved (`ref_fine`); reported
`ref_conv` = |ref_fine - ref_coarse|; the fine value is the reference.

Special functions in Decimal: erfc (positive erf series for z <= 3, Lentz continued fraction for
3 < z <= 12, 0 / 2 beyond |z| = 12 where erfc < 1e-64), regularized incomplete gamma (series for
x < k + 1, Legendre continued fraction otherwise), lnGamma (Stirling with shift, exact Bernoulli
numbers), Weibull 1 - exp(-u) by series for small u. Self-checks at start (`selfcheck`).

Run (from anywhere):
    PYTHONDONTWRITEBYTECODE=1 <venv>/bin/python -I -B roundoff_study.py --workers 9
"""
from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import math
import os
import sys
import time
from decimal import Decimal as D
from decimal import getcontext, localcontext
from fractions import Fraction
from pathlib import Path

sys.dont_write_bytecode = True
CODE = Path("/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-main-campaign-code/"
            "research/paper1-stochastic-service-queueing")
for _p in (str(CODE), str(CODE / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import analysis.main.probability_scores as ps  # noqa: E402
from analysis.main.probability_scores import DistributionSpec  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE / "outputs"
PREC = 60
GL_N = 20

FAMILIES = (
    [("token_linear", "lognormal", 0.15)]
    + [("lognormal", "lognormal", s) for s in (0.05, 0.15, 0.5, 2.0)]
    + [("gamma", "gamma", k) for k in (0.25, 1.0, 72.2, 400.0)]
    + [("weibull", "weibull", k) for k in (0.6413, 1.2, 8.3, 25.65)]
)
YS = (1e-9, 1e-6, 1e-3, 0.1, 0.7, 2.0, 10.0, 30.0, 100.0, 300.0, 1000.0, 3000.0, 1e4)
EXTRA_YS = (1e5,)  # beyond the requested grid, below the new fallback y


def scale_mix(kind, shape, n=16, centre=0.0, spread=1.2):
    """Copy of tests/analysis/test_crps_b4.py:39-52 (_scale_mix), construction unchanged."""
    mus = [centre + spread * (j / (n - 1) - 0.5) for j in range(n)]
    raw = [math.exp(-0.15 * j) for j in range(n)]
    tot = math.fsum(raw)
    probs = [w / tot for w in raw]
    if kind == "lognormal":
        comps = [DistributionSpec("lognormal", (mu, shape)) for mu in mus]
    else:
        comps = [DistributionSpec(kind, (shape, math.exp(mu))) for mu in mus]
    return comps, probs


# ------------------------------------------------------------------ Decimal special functions

def _pi():
    with localcontext() as ctx:
        ctx.prec = PREC + 30

        def atan_inv(n):
            x = D(1) / n
            x2 = x * x
            term, acc, k = x, x, 0
            eps = D(10) ** (-(PREC + 28))
            while abs(term) > eps:
                k += 1
                term = -term * x2
                acc += term / (2 * k + 1)
            return acc

        return +(16 * atan_inv(5) - 4 * atan_inv(239))


def _bernoulli(nmax):
    b = [Fraction(0)] * (nmax + 1)
    b[0] = Fraction(1)
    for m in range(1, nmax + 1):
        acc = Fraction(0)
        c = 1
        for j in range(m):
            acc += c * b[j]
            c = c * (m + 1 - j) // (j + 1)
        b[m] = -acc / (m + 1)
    return b


class HP:
    """Decimal constants and functions (built per process)."""

    def __init__(self):
        getcontext().prec = PREC
        self.pi = _pi()
        self.sqrtpi = self.pi.sqrt()
        self.half_ln2pi = (2 * self.pi).ln() / 2
        self.bern = _bernoulli(60)
        self.eps = D(10) ** (-(PREC + 2))
        self.gl = self._gauss_legendre(GL_N)

    def _gauss_legendre(self, n):
        out = []
        with localcontext() as ctx:
            ctx.prec = PREC + 20
            tol = D(10) ** (-(PREC + 15))
            for i in range(1, n + 1):
                x = D(math.cos(math.pi * (i - 0.25) / (n + 0.5)))
                for _ in range(100):
                    p0, p1 = D(1), x
                    for k in range(2, n + 1):
                        p0, p1 = p1, ((2 * k - 1) * x * p1 - (k - 1) * p0) / k
                    dp = n * (x * p1 - p0) / (x * x - 1)
                    dx = p1 / dp
                    x -= dx
                    if abs(dx) < tol:
                        break
                p0, p1 = D(1), x
                for k in range(2, n + 1):
                    p0, p1 = p1, ((2 * k - 1) * x * p1 - (k - 1) * p0) / k
                dp = n * (x * p1 - p0) / (x * x - 1)
                w = 2 / ((1 - x * x) * dp * dp)
                out.append((+x, +w))
        return tuple(out)

    def lngamma(self, z):
        z = D(z)
        with localcontext() as ctx:
            ctx.prec = PREC + 15
            shift = D(0)
            nshift = max(0, 80 - int(z))
            for j in range(nshift):
                shift += (z + j).ln()
            w = z + nshift
            acc = (w - D("0.5")) * w.ln() - w + self.half_ln2pi
            wp = w
            w2 = w * w
            for nn in range(1, 30):
                b = self.bern[2 * nn]
                acc += D(b.numerator) / D(b.denominator) / (2 * nn * (2 * nn - 1)) / wp
                wp *= w2
            return +(acc - shift)

    def erfc(self, z):
        if z < 0:
            return 2 - self._erfc_pos(-z)
        return self._erfc_pos(z)

    def _erfc_pos(self, z):
        if z > 12:
            return D(0)  # erfc(12) < 1.4e-64
        if z <= 3:
            with localcontext() as ctx:
                ctx.prec = PREC + 12
                z2 = z * z
                term = z
                acc = z
                k = 0
                eps = D(10) ** (-(PREC + 14))
                while term > eps * acc:
                    k += 1
                    term = term * 2 * z2 / (2 * k + 1)
                    acc += term
                erf = 2 / self.sqrtpi * (-z2).exp() * acc
                return +(1 - erf)
        # Lentz CF: erfc(z) = exp(-z^2)/sqrt(pi) * 1/(z + (1/2)/(z + 1/(z + (3/2)/(z + ...))))
        with localcontext() as ctx:
            ctx.prec = PREC + 10
            tiny = D("1e-400")
            f = z
            c = z
            d = D(0)
            eps = D(10) ** (-(PREC + 8))
            for k in range(1, 100000):
                a = D(k) / 2
                d = z + a * d
                if d == 0:
                    d = tiny
                c = z + a / c
                if c == 0:
                    c = tiny
                d = 1 / d
                delta = c * d
                f *= delta
                if abs(delta - 1) < eps:
                    break
            else:
                raise RuntimeError("erfc CF did not converge")
            return +((-(z * z)).exp() / self.sqrtpi / f)

    def gamma_pq(self, k, lgk, x):
        """(P(k, x), Q(k, x)) regularized; lgk = lnGamma(k)."""
        if x <= 0:
            return D(0), D(1)
        with localcontext() as ctx:
            ctx.prec = PREC + 10
            lpre = k * x.ln() - x - lgk
            eps = D(10) ** (-(PREC + 8))
            if x < k + 1:
                term = 1 / k
                acc = term
                n = 0
                while term > eps * acc:
                    n += 1
                    term = term * x / (k + n)
                    acc += term
                p = lpre.exp() * acc
                return +p, +(1 - p)
            tiny = D("1e-400")
            b = x + 1 - k
            c = 1 / tiny
            d = 1 / b
            h = d
            for i in range(1, 200000):
                an = -i * (i - k)
                b += 2
                d = an * d + b
                if d == 0:
                    d = tiny
                c = b + an / c
                if c == 0:
                    c = tiny
                d = 1 / d
                delta = d * c
                h *= delta
                if abs(delta - 1) < eps:
                    break
            else:
                raise RuntimeError("gamma CF did not converge")
            q = lpre.exp() * h
            return +(1 - q), +q


# ------------------------------------------------------------------ mixture in Decimal

class MixHP:
    def __init__(self, hp, kind, shape, comps, probs):
        self.hp = hp
        self.kind = kind
        tot = sum(D(p) for p in probs)
        self.w = [D(p) / tot for p in probs]
        self.k = D(shape)
        if kind == "lognormal":
            self.loc = [D(c.parameters[0]) for c in comps]
            self.inv = 1 / (D(shape) * D(2).sqrt())
        elif kind == "weibull":
            self.lnlam = [D(c.parameters[1]).ln() for c in comps]
        else:
            self.theta = [D(c.parameters[1]) for c in comps]
            self.lgk = hp.lngamma(self.k)

    def fs(self, t, upper):
        """F(e^t) (upper=False) or S(e^t) (upper=True), each computed directly."""
        hp = self.hp
        acc = D(0)
        if self.kind == "lognormal":
            for wi, mu in zip(self.w, self.loc):
                z = (t - mu) * self.inv
                acc += wi * (hp.erfc(z) if upper else hp.erfc(-z))
            return acc / 2
        if self.kind == "weibull":
            for wi, ll in zip(self.w, self.lnlam):
                u = (self.k * (t - ll)).exp()
                if upper:
                    g = (-u).exp()
                elif u < D("1e-3"):
                    term, g, n = u, u, 1
                    while abs(term) > hp.eps * g:
                        n += 1
                        term = -term * u / n
                        g += term
                else:
                    g = 1 - (-u).exp()
                acc += wi * g
            return acc
        s = t.exp()
        for wi, th in zip(self.w, self.theta):
            p, q = hp.gamma_pq(self.k, self.lgk, s / th)
            acc += wi * (q if upper else p)
        return acc


# ------------------------------------------------------------------ float layout helpers

def _mix_cdf_f(comps, probs, s):
    return math.fsum(p * ps.distribution_cdf(c, s) for c, p in zip(comps, probs))


def _mix_tail_f(comps, probs, u):
    return math.fsum(p * ps.distribution_tail_first_moment(c, u) for c, p in zip(comps, probs))


def layout(kind, shape, comps, probs, y):
    """Float panel layout: core [a, b] in t, outer ends [L, U], fine width h_f. Uses production
    float CDF / tail moment only to place panels and bound truncation (not for the value)."""
    if kind == "lognormal":
        locs = [c.parameters[0] for c in comps]
        a, b = min(locs) - 10.6 * shape, max(locs) + 10.6 * shape
        w = shape
    elif kind == "weibull":
        locs = [math.log(c.parameters[1]) for c in comps]
        a = min(locs) + math.log(1e-25) / shape
        b = max(locs) + math.log(-math.log(1e-25)) / shape
        w = 1.0 / shape
    else:
        locs = [math.log(c.parameters[1]) for c in comps]
        v = math.log(shape)
        lo = v
        while ps.regularized_gamma_pq(shape, math.exp(lo))[0] > 1e-25:
            lo -= 0.25
        hi = v
        while ps.regularized_gamma_pq(shape, math.exp(hi))[1] > 1e-25:
            hi += 0.05
        a, b = min(locs) + lo, max(locs) + hi
        w = 1.0 / math.sqrt(shape)
    ly = math.log(y)
    L = min(a, ly - 1.0)
    while True:
        lo_b = math.exp(L) * _mix_cdf_f(comps, probs, math.exp(L)) ** 2
        if lo_b <= 1e-35:
            break
        L -= 1.0
    U = max(b, ly + 1.0)
    while True:
        hi_b = _mix_tail_f(comps, probs, math.exp(U))
        if hi_b <= 1e-35:
            break
        U += 0.5
    return {"L": L, "U": U, "core_a": max(a, L), "core_b": min(b, U), "h_fine": w / 8.0,
            "h_out": 0.5, "trunc_lo_bound": lo_b, "trunc_hi_bound": hi_b}


def _segments(lay, ly_d, scale):
    """Decimal segments [(lo, hi, h, upper)] split at core edges and log y."""
    pts = sorted({D(lay["L"]), D(lay["core_a"]), D(lay["core_b"]), D(lay["U"]), ly_d})
    a, b = D(lay["core_a"]), D(lay["core_b"])
    out = []
    for lo, hi in zip(pts[:-1], pts[1:]):
        if hi <= lo:
            continue
        inside = lo >= a and hi <= b
        h = D(lay["h_fine"] if inside else lay["h_out"]) / scale
        out.append((lo, hi, h, lo >= ly_d))
    return out


def reference(hp, mix, lay, y, scale):
    ly_d = D(y).ln()
    f2 = D(0)
    s2 = D(0)
    s1 = D(0)
    panels = 0
    for lo, hi, h, upper in _segments(lay, ly_d, scale):
        npan = max(1, math.ceil(float((hi - lo) / h)))
        hp_ = (hi - lo) / npan
        panels += npan
        for j in range(npan):
            c = lo + (j + D("0.5")) * hp_
            r = hp_ / 2
            for x, wt in hp.gl:
                t = c + r * x
                v = mix.fs(t, upper)
                e = t.exp()
                if upper:
                    s2 += r * wt * e * v * v
                    s1 += r * wt * e * v
                else:
                    f2 += r * wt * e * v * v
    return f2 + s2, 2 * s1, panels


def ref_task(args):
    family, kind, shape, y = args
    t0 = time.time()
    hp = HP()
    comps, probs = scale_mix(kind, shape)
    lay = layout(kind, shape, comps, probs, y)
    mix = MixHP(hp, kind, shape, comps, probs)
    v1, tail1, n1 = reference(hp, mix, lay, y, 1)
    v2, tail2, n2 = reference(hp, mix, lay, y, 2)
    return {"family": family, "kind": kind, "shape": shape, "y": y,
            "ref_coarse": str(v1), "ref_fine": str(v2), "ref_conv": float(abs(v2 - v1)),
            "tail_2intS": str(tail2), "panels_coarse": n1, "panels_fine": n2,
            "layout": lay, "seconds": time.time() - t0}


# ------------------------------------------------------------------ b4 with a variable multiplier

_RO_SRC = "roundoff = 16.0 * math.ulp(max(abs(closed + vk), y, 1.0))"


def make_b4_m():
    """crps_b4 with the round-off multiplier as a keyword (in memory; source untouched)."""
    src = inspect.getsource(ps.crps_b4)
    assert src.count(_RO_SRC) == 1, "round-off line not found exactly once"
    src = src.replace(_RO_SRC, "roundoff = _ro_mult * math.ulp(max(abs(closed + vk), y, 1.0))")
    src = src.replace("panel_c: float = B4_PANEL_C,", "panel_c: float = B4_PANEL_C,\n    _ro_mult: float = 16.0,")
    assert "_ro_mult: float = 16.0" in src
    ns = dict(ps.__dict__)
    exec(compile(src, "<crps_b4_m>", "exec"), ns)  # noqa: S102
    return ns["crps_b4"]


def selfcheck(hp):
    getcontext().prec = PREC
    out = {}
    # GL exactness on t^d, d <= 39
    worst = D(0)
    for d in range(2 * GL_N):
        exact = D(0) if d % 2 else D(2) / (d + 1)
        worst = max(worst, abs(sum(w * x**d for x, w in hp.gl) - exact))
    out["gl20_monomial_max_err"] = float(worst)
    out["lngamma_1"] = float(abs(hp.lngamma(1)))
    out["lngamma_half_minus_ln_sqrtpi"] = float(abs(hp.lngamma(D("0.5")) - hp.sqrtpi.ln()))
    out["lngamma_5_minus_ln24"] = float(abs(hp.lngamma(5) - D(24).ln()))
    out["lngamma_400_vs_math"] = float(abs(float(hp.lngamma(400)) - math.lgamma(400.0)))
    # P(1/2, x) = erf(sqrt x) = 1 - erfc(sqrt x); Q(1, x) = exp(-x): both branches
    lg_half = hp.lngamma(D("0.5"))
    w = D(0)
    for xs in ("0.01", "0.3", "1.2", "1.6", "4", "9", "30", "80"):
        x = D(xs)
        p, q = hp.gamma_pq(D("0.5"), lg_half, x)
        w = max(w, abs(q - hp.erfc(x.sqrt())), abs(p - (1 - hp.erfc(x.sqrt()))))
        p1, q1 = hp.gamma_pq(D(1), D(0), x)
        w = max(w, abs(q1 - (-x).exp()) / (-x).exp())
    out["gamma_pq_identity_max_err"] = float(w)
    # erfc continuity at the series / CF switch and vs math.erfc
    a = hp._erfc_pos(D(3))
    z = D(3) + D("1e-40")
    out["erfc_switch_rel_jump"] = float(abs(hp._erfc_pos(z) - a) / a)
    rel = 0.0
    for zf in (0.1, 1.0, 2.5, 3.5, 6.0, 11.0, -2.0):
        rel = max(rel, abs(float(hp.erfc(D(zf))) - math.erfc(zf)) / math.erfc(zf))
    out["erfc_vs_math_max_rel"] = rel
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--only", default="", help="comma list family:shape (pilot)")
    ap.add_argument("--ys", default="", help="comma list of y (pilot)")
    ap.add_argument("--out", default=str(OUT / "roundoff_study.json"))
    args = ap.parse_args()
    t_start = time.time()
    hp = HP()
    chk = selfcheck(hp)
    print("selfcheck", chk, flush=True)

    fams = FAMILIES
    if args.only:
        sel = {s for s in args.only.split(",")}
        fams = [f for f in FAMILIES if f"{f[0]}:{f[2]}" in sel]
    ys = tuple(float(v) for v in args.ys.split(",")) if args.ys else YS + EXTRA_YS
    tasks = [(fam, kind, shape, y) for fam, kind, shape in fams for y in ys
             if fam != "token_linear"]  # token_linear mixture == lognormal 0.15 (same construction)
    # long tasks first
    tasks.sort(key=lambda t: (t[1] != "gamma", t[1] != "lognormal" or t[2] > 0.1), reverse=False)
    results = []
    if args.workers > 1:
        import multiprocessing as mp
        with mp.get_context("spawn").Pool(args.workers) as pool:
            for i, r in enumerate(pool.imap_unordered(ref_task, tasks)):
                results.append(r)
                print(f"[{i + 1}/{len(tasks)}] {r['family']} {r['shape']} y={r['y']} "
                      f"conv={r['ref_conv']:.2e} {r['seconds']:.0f}s", flush=True)
    else:
        for i, t in enumerate(tasks):
            r = ref_task(t)
            results.append(r)
            print(f"[{i + 1}/{len(tasks)}] {r['family']} {r['shape']} y={r['y']} "
                  f"conv={r['ref_conv']:.2e} {r['seconds']:.0f}s", flush=True)

    # b4 values (production function, untouched) and the patched copy at multipliers
    b4m = make_b4_m()
    getcontext().prec = PREC
    rows = []
    for fam, kind, shape in fams:
        for y in ys:
            src_fam = "lognormal" if fam == "token_linear" else fam
            ref = next(r for r in results if r["family"] == src_fam and r["shape"] == shape and r["y"] == y)
            comps, probs = scale_mix(kind, shape)
            r = ps.crps_b4(comps, probs, y)
            r16 = b4m(comps, probs, y, _ro_mult=16.0)
            same16 = all(getattr(r, f).hex() == getattr(r16, f).hex()
                         for f in ("value_s", "error_estimate_s", "roundoff_s", "quad_err_s"))
            refv = D(ref["ref_fine"])
            err = abs(D(r.value_s) - refv)
            scale_m = max(abs(r.value_s), y, 1.0)
            ulp = math.ulp(scale_m)
            rest = r.error_estimate_s - r.roundoff_s
            errf = float(err)
            rows.append({
                "family": fam, "kind": kind, "shape": shape, "y": y,
                "ref": ref["ref_fine"], "ref_conv": ref["ref_conv"], "tail_2intS": ref["tail_2intS"],
                "trunc_lo_bound": ref["layout"]["trunc_lo_bound"],
                "trunc_hi_bound": ref["layout"]["trunc_hi_bound"],
                "panels_fine": ref["panels_fine"],
                "b4_value": r.value_s, "b4_value_hex": r.value_s.hex(), "abs_err": errf,
                "estimate": r.error_estimate_s, "roundoff16": r.roundoff_s, "rest": rest,
                "quad": r.quad_err_s, "tail": r.tail_bound_s, "trunc": r.trunc_bound_s,
                "table": r.table_bound_s, "refinements": r.refinements,
                "ulp": ulp, "m_req": max(0.0, (errf - rest) / ulp),
                "m_req4": max(0.0, (4.0 * errf - rest) / ulp),
                "ok_now": r.error_estimate_s >= errf, "patched16_bit_identical": same16,
            })
    m_need = max(row["m_req4"] for row in rows)
    m = 1
    while m < m_need:
        m *= 2
    for row in rows:
        row["margin_m"] = (row["rest"] + m * row["ulp"]) / row["abs_err"] if row["abs_err"] > 0 else math.inf
        row["margin_256"] = (row["rest"] + 256 * row["ulp"]) / row["abs_err"] if row["abs_err"] > 0 else math.inf
    worst = min(rows, key=lambda q: q["margin_m"])

    # value invariance under the new multiplier (and under 256)
    inv = []
    for mult in sorted({float(m), 256.0}):
        changed_value = []
        for fam, kind, shape in fams:
            comps, probs = scale_mix(kind, shape)
            for y in ys:
                a = ps.crps_b4(comps, probs, y)
                b = b4m(comps, probs, y, _ro_mult=mult)
                if a.value_s.hex() != b.value_s.hex() or a.refinements != b.refinements:
                    changed_value.append((fam, shape, y))
        inv.append({"mult": mult, "rows": len(rows), "value_or_refinements_changed": changed_value})

    # fallback y scan with the chosen multiplier (and 16 for comparison)
    scan = []
    grid = sorted({10 ** (4 + 5 * i / 400) for i in range(401)} | {2.0 ** j for j in range(13, 31)})
    for fam, kind, shape in fams:
        comps, probs = scale_mix(kind, shape)
        entry = {"family": fam, "shape": shape}
        for mult in (16.0, float(m), 256.0):
            first = None
            prev_ok = None
            for yy in grid:
                try:
                    b4m(comps, probs, yy, _ro_mult=mult)
                    prev_ok = yy
                except ps.B4BudgetExceeded:
                    first = yy
                    break
            if first is not None:  # refine between prev_ok and first by bisection
                lo, hi = prev_ok, first
                for _ in range(200):
                    mid = 0.5 * (lo + hi)
                    if mid in (lo, hi):
                        break
                    try:
                        b4m(comps, probs, mid, _ro_mult=mult)
                        lo = mid
                    except ps.B4BudgetExceeded:
                        hi = mid
                first = hi
            entry[f"fallback_y_m{int(mult)}"] = first
        scan.append(entry)

    code_sha = hashlib.sha256((CODE / "analysis/main/probability_scores.py").read_bytes()).hexdigest()
    payload = {
        "code_worktree": str(CODE), "probability_scores_sha256": code_sha,
        "prec_digits": PREC, "gl_nodes": GL_N, "selfcheck": chk,
        "families": [list(f) for f in fams], "ys": list(ys),
        "chosen_m": m, "m_need_max_m_req4": m_need,
        "worst_case": {k: worst[k] for k in ("family", "shape", "y", "abs_err", "rest", "ulp", "margin_m")},
        "value_invariance": inv, "fallback_scan": scan, "rows": rows,
        "reference_runs": results, "wall_seconds": time.time() - t_start,
        "python": sys.version,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(payload, indent=1, default=str))
    print("chosen m", m, "worst", payload["worst_case"], flush=True)
    print("fallback", json.dumps(scan), flush=True)
    print("invariance", json.dumps(inv), flush=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    main()
