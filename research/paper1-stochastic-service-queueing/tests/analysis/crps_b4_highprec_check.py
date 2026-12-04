"""60-digit Decimal check of b4 at (weibull 0.6413, y=1000) for the reviewer (not collected by pytest).

Run from the Paper 1 dir: PYTHONPATH=src:. python -I tests/analysis/crps_b4_highprec_check.py
Own GK15 in log s (tests/analysis/crps_b4_reference node table), 600 panels over log s in [-60, 80];
value = y - int_0^inf (1 - F^2) ds (S(1000)^2 ~ 1e-50 is dropped).
"""
from __future__ import annotations

import sys
from decimal import Decimal as D
from decimal import getcontext


def main() -> None:
    sys.path[:0] = ["src", "."]
    import analysis.main.probability_scores as ps
    from tests.analysis.crps_b4_reference import _NODES
    from tests.analysis.test_crps_b4 import _scale_mix

    getcontext().prec = 60
    comps, probs = _scale_mix("weibull", 0.6413)
    tot = sum(D(p) for p in probs)
    w = [D(p) / tot for p in probs]
    k = D(0.6413)  # noqa: RUF032 - the exact double that b4 receives
    lam = [D(c.parameters[1]) for c in comps]

    def F(s):
        return sum(wi * (1 - (-(s / la) ** k).exp()) for wi, la in zip(w, lam, strict=True))

    def integ(a, b, n, f):
        h = (b - a) / n
        acc = D(0)
        for j in range(n):
            c = a + (j + D("0.5")) * h
            for x, wk in _NODES:
                s = (c + h / 2 * D(x)).exp()
                acc += h / 2 * D(wk) * s * f(s)
        return acc

    v = D(1000) - integ(D(-60), D(80), 600, lambda s: 1 - F(s) ** 2)
    r = ps.crps_b4(comps, probs, 1000.0)
    print("high-precision value", v)
    print("b4 value             ", repr(r.value_s))
    print("b4 - high-precision  ", D(r.value_s) - v)
    print("b4 error_estimate_s  ", r.error_estimate_s)


if __name__ == "__main__":
    main()
