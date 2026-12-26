"""Diagnostic (after the main run): is b4's error quadrature error or float round-off?

(1) b4 signed error vs the 60-digit reference at panel_c = 0.5 (default), 0.25, 0.125, 0.0625 for
the rows where the current estimate fails (weibull 0.6413, 1.2): if the error were quadrature
error it would shrink with panel_c; if it is round-off it jitters at the same size.
(2) for every row, the error in ulps of the current scale max(|value|, y, 1) and of the
alternative scale max(|value|, y, e^B, 1) (e^B = b4 upper_s).
Reads outputs/roundoff_study.json; writes outputs/diagnose_panelc.json and prints a summary.
"""
from __future__ import annotations

import json
import math
import sys
from decimal import Decimal as D
from decimal import getcontext
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from roundoff_study import ps, scale_mix  # noqa: E402

getcontext().prec = 60


def main() -> None:
    p = json.loads((HERE / "outputs/roundoff_study.json").read_text())
    ref = {(r["family"], r["shape"], r["y"]): D(r["ref"]) for r in p["rows"]}
    panel = []
    for fam, sh in (("weibull", 0.6413), ("weibull", 1.2)):
        comps, probs = scale_mix(fam, sh)
        for y in (0.7, 10.0, 30.0, 100.0, 1000.0, 3000.0, 1e4):
            errs = {}
            for pc in (0.5, 0.25, 0.125, 0.0625):
                r = ps.crps_b4(comps, probs, y, panel_c=pc)
                errs[str(pc)] = float(D(r.value_s) - ref[(fam, sh, y)])
            panel.append({"family": fam, "shape": sh, "y": y, "signed_err_by_panel_c": errs})
            print(fam, sh, y, {k: f"{v:.2e}" for k, v in errs.items()})
    alt = []
    for row in p["rows"]:
        comps, probs = scale_mix(row["kind"], row["shape"])
        r = ps.crps_b4(comps, probs, row["y"])
        ulp_alt = math.ulp(max(abs(r.value_s), row["y"], r.upper_s, 1.0))
        alt.append({"family": row["family"], "shape": row["shape"], "y": row["y"], "upper_s": r.upper_s,
                    "err_in_ulp_current_scale": row["abs_err"] / row["ulp"],
                    "err_in_ulp_alt_scale": row["abs_err"] / ulp_alt})
    worst_cur = max(alt, key=lambda a: a["err_in_ulp_current_scale"])
    worst_alt = max(alt, key=lambda a: a["err_in_ulp_alt_scale"])
    print("max |err|/ulp(max(|v|,y,1))    ", worst_cur)
    print("max |err|/ulp(max(|v|,y,e^B,1))", worst_alt)
    (HERE / "outputs/diagnose_panelc.json").write_text(json.dumps(
        {"panel_c": panel, "alt_scale": alt, "worst_current_scale": worst_cur,
         "worst_alt_scale": worst_alt}, indent=1))


if __name__ == "__main__":
    main()
