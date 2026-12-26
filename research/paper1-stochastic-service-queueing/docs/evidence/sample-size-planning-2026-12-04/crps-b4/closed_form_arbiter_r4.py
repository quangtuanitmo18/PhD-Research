"""R4 supporting check: an arbiter that shares no code path with b4 or with the brute force.

A "mixture" of two IDENTICAL components (p = 0.5 each) has the CRPS of the single component, which
the production crps_distribution gives in closed form (no quadrature). crps_mixture (2 active pairs ->
its adaptive-Simpson path) and crps_b4_r4 are both compared with it. Components: the component with
the largest weight of the row-0 online mixture (v4 contract) for weibull and gamma at the fitted shape
and at forced k in {1.2, 2, 4}; y in {0.5x, 1x, 2x} of that component's median-ish scale and y_row.
Usage: python -I -B closed_form_arbiter_r4.py <paper1_dir> <out_json>
"""
from __future__ import annotations

import dataclasses
import json
import os
import sys

REPO, OUT_JSON = sys.argv[1], sys.argv[2]
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common_r4 as cm  # noqa: E402


def main() -> None:
    S = cm.build(REPO, 1, v4=True)
    import crps_b4_r4
    from analysis.main.probability_scores import crps_distribution, crps_mixture
    out = []
    for fam in ("weibull", "gamma"):
        base = S["models"][fam]
        for k in (None, 1.2, 2.0, 4.0):
            model = base if k is None else dataclasses.replace(
                base, dispersion=(k ** -0.5 if fam == "gamma" else 1.0 / k))
            specs, probs, y_row = cm.mixture(S, model, 0)
            j = max(range(len(probs)), key=lambda i: probs[i])
            comp = specs[j]
            scale = comp.parameters[1] * (comp.parameters[0] if fam == "gamma" else 1.0)
            for y in (0.5 * scale, scale, 2.0 * scale, y_row):
                exact = crps_distribution(comp, y)
                cur = crps_mixture((comp, comp), (0.5, 0.5), y, for_selection=True)
                b4 = crps_b4_r4.crps_b4((comp, comp), (0.5, 0.5), y)
                rec = {"family": fam, "k": comp.parameters[0], "forced": k is not None, "y": y,
                       "closed_form": exact.value_s, "closed_form_err": exact.error_estimate_s,
                       "current_minus_closed": cur.value_s - exact.value_s, "current_err": cur.error_estimate_s,
                       "b4_minus_closed": b4.value_s - exact.value_s, "b4_err": b4.error_estimate_s}
                out.append(rec)
                print({a: (f"{v:.3e}" if isinstance(v, float) else v) for a, v in rec.items()}, flush=True)
    with open(OUT_JSON, "w") as fh:
        json.dump(out, fh, indent=1)


if __name__ == "__main__":
    main()
