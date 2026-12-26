"""R5 item c: the gamma large-y fix (crps_b4_r5) re-validated.

Part 1 (edge): row-0 mixture (L = 64) of token_linear, lognormal, weibull, gamma under the v4 contract
(common_r5.build_v4), y in {0, 1e-9, 1e-3, 2, 30, 1000, 1e4, 3.6e4, 1e5, 1e6}: crps_b4_r4 and crps_b4_r5
against brute force (common_r4.brute2), fork pool. Records value, estimate, |b4 - brute|, whether the
estimate bounds it, whether the estimate is <= 1e-8, and any exception.
Part 2 (bitwise): crps_b4_r5 on the 100-row v1 benchmark set (common_r4.build, as bench_b4.py) for the
four families, values compared bitwise with outputs/proto_rows.json (original crps_b4 run).
Usage: python -I -B edge_r5.py <paper1_dir> <out_dir> [workers=8]
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import sys

REPO, OUT = sys.argv[1], sys.argv[2]
WORKERS = int(sys.argv[3]) if len(sys.argv) > 3 else 8
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common_r5 as c5  # noqa: E402

YS = (0.0, 1e-9, 1e-3, 2.0, 30.0, 1000.0, 1e4, 3.6e4, 1e5, 1e6)
FAMS = ("token_linear", "lognormal", "weibull", "gamma")
_S: dict = {}


def _run(mod, specs, probs, y):
    try:
        r = mod.crps_b4(specs, probs, y)
        return {"value": r.value_s, "est": r.error_estimate_s, "refinements": r.refinements}
    except Exception as exc:  # noqa: BLE001 - recorded
        return {"error": f"{type(exc).__name__}: {exc}"}


def _edge(task):
    import crps_b4_r4
    import crps_b4_r5
    fam, y = task
    specs, probs, _ = c5.mixture(_S, _S["models"][fam], 0)
    b = c5.brute2(specs, probs, y)
    rec = {"family": fam, "y": y, "brute": b["value"], "brute_res_diff": b["res_diff"],
           "brute_outer_bound": b["outer_bound"]}
    for tag, mod in (("r4", crps_b4_r4), ("r5", crps_b4_r5)):
        r = _run(mod, specs, probs, y)
        rec[tag] = r
        if "value" in r:
            d = abs(r["value"] - b["value"])
            r.update(abs_diff=d, bounded=d <= r["est"], est_le_cap=r["est"] <= 1e-8)
    return rec


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    _S.update(c5.build_v4(REPO, 1, families=FAMS))
    tasks = [(f, y) for f in FAMS for y in YS]
    with mp.get_context("fork").Pool(WORKERS) as pool:
        edge = pool.map(_edge, tasks, chunksize=1)
    with open(os.path.join(OUT, "edge_r5.json"), "w") as fh:
        json.dump(edge, fh, indent=1)
    for r in edge:
        def fmt(x):
            if "error" in x:
                return "RAISES " + x["error"][:70]
            return f"diff={x['abs_diff']:.1e} est={x['est']:.1e} bounded={x['bounded']} est<=1e-8={x['est_le_cap']}"
        print(f"{r['family']:12s} y={r['y']:<8.3g} r4: {fmt(r['r4'])} | r5: {fmt(r['r5'])}", flush=True)

    # part 2: bitwise on the v1 100-row set
    import common_r4 as c4
    import crps_b4_r5
    S4 = c4.build(REPO, 100)
    with open(os.path.join(HERE, "outputs", "proto_rows.json")) as fh:
        proto = {(r["family"], r["row"]): r for r in json.load(fh)}
    rows = []
    for fam in FAMS:
        for i in range(100):
            specs, probs, y = c4.mixture(S4, S4["models"][fam], i)
            r = crps_b4_r5.crps_b4(specs, probs, y)
            rows.append({"family": fam, "row": i, "value_r5": r.value_s, "est_r5": r.error_estimate_s,
                         "value_orig": proto[(fam, i)]["value_s"],
                         "bitwise_equal": r.value_s == proto[(fam, i)]["value_s"]})
    with open(os.path.join(OUT, "bitwise_v1_100rows_r5.json"), "w") as fh:
        json.dump(rows, fh, indent=0)
    for fam in FAMS:
        rr = [r for r in rows if r["family"] == fam]
        print(fam, "bitwise equal", sum(r["bitwise_equal"] for r in rr), "/", len(rr),
              "| est_r5 max", f"{max(r['est_r5'] for r in rr):.2e}",
              "| rows est_r5 > 1e-8:", sum(r["est_r5"] > 1e-8 for r in rr), flush=True)


if __name__ == "__main__":
    main()
