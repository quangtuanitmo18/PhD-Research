"""R4 item 3: edge cases for crps_b4_r4 (round-off term added) against brute force (common_r4.brute2).

Row-0 mixture (L = 64) of every family, y in {0, 1e-9, 1e-3, y_row, 2, 30, 1000}. Checks
|b4_r4 - brute| <= b4_r4 error_estimate_s, and that the b4_r4 value equals the crps_b4 value bitwise.
Usage: python -I -B edge_r4.py <paper1_dir> <out_json> [workers=8]
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import sys

REPO, OUT_JSON = sys.argv[1], sys.argv[2]
WORKERS = int(sys.argv[3]) if len(sys.argv) > 3 else 8
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common_r4 as cm  # noqa: E402

_S: dict = {}


def _work(task):
    import crps_b4
    import crps_b4_r4
    fam, y = task
    specs, probs, y_row = cm.mixture(_S, _S["models"][fam], 0)
    yy = y_row if y is None else y
    r4 = crps_b4_r4.crps_b4(specs, probs, yy)
    old = crps_b4.crps_b4(specs, probs, yy)
    b = cm.brute2(specs, probs, yy)
    diff = abs(r4.value_s - b["value"])
    return {"family": fam, "y": yy, "b4_r4": r4.value_s, "brute": b["value"], "abs_diff": diff,
            "b4_r4_error_estimate_s": r4.error_estimate_s, "roundoff_s": r4.roundoff_s,
            "old_b4_error_estimate_s": old.error_estimate_s, "value_bitwise_equal_old": r4.value_s == old.value_s,
            "bounded": diff <= r4.error_estimate_s, "old_bounded": diff <= old.error_estimate_s,
            "brute_res_diff": b["res_diff"], "brute_outer_bound": b["outer_bound"]}


def main() -> None:
    _S.update(cm.build(REPO, 1))
    tasks = [(f, y) for f in ("token_linear", "lognormal", "weibull", "gamma")
             for y in (0.0, 1e-9, 1e-3, None, 2.0, 30.0, 1000.0)]
    with mp.get_context("fork").Pool(WORKERS) as pool:
        res = pool.map(_work, tasks, chunksize=1)
    with open(OUT_JSON, "w") as fh:
        json.dump(res, fh, indent=1)
    for r in res:
        print(f"{r['family']:12s} y={r['y']:<10.4g} |b4-brute|={r['abs_diff']:.1e} est_r4={r['b4_r4_error_estimate_s']:.1e} "
              f"est_old={r['old_b4_error_estimate_s']:.1e} bounded={r['bounded']} old_bounded={r['old_bounded']} "
              f"same_value={r['value_bitwise_equal_old']} brute_res={r['brute_res_diff']:.0e}", flush=True)
    print("ALL BOUNDED (r4):", all(r["bounded"] for r in res), "| old bounded:", sum(r["old_bounded"] for r in res), "/", len(res))


if __name__ == "__main__":
    main()
