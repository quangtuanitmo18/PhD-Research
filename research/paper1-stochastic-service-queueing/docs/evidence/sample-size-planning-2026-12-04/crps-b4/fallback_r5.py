"""R5 item d: fallback counts under the dispatch rule
    "crps_b4_r5 if it accepts the mixture (no exception) and its error_estimate_s <= 1e-8, else the
     current crps_mixture".
Runs counted (all with crps_b4_r5):
  v1_100rows   outputs-r5/bitwise_v1_100rows_r5.json      (edge_r5.py part 2; 4 families x 100 rows)
  v4_100rows   outputs-r5/timing_b4_r5.json               (timing_v4_r5.py phase 1; 13 families x 100 rows)
  small_r4     recomputed here: the rows of small_shape_r4.py (common_r4.build(v4=True), forced k 1.2/2/4)
  tiny_r5      outputs-r5/tiny_shape_b4_r5.json           (tiny_shape_r5.py phase A)
  edge_r5      outputs-r5/edge_r5.json                    (edge_r5.py part 1, the r5 column)
Usage: python -I -B fallback_r5.py <paper1_dir> <out_r5_dir>
"""
from __future__ import annotations

import dataclasses
import json
import os
import sys

REPO, OUT = sys.argv[1], sys.argv[2]
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
CAP = 1e-8


def _count(recs, key_fam, ok, est):
    per: dict = {}
    for r in recs:
        f = key_fam(r)
        d = per.setdefault(f, {"rows": 0, "raises": 0, "est_gt_cap": 0, "fallback": 0})
        d["rows"] += 1
        if not ok(r):
            d["raises"] += 1
            d["fallback"] += 1
        elif est(r) > CAP:
            d["est_gt_cap"] += 1
            d["fallback"] += 1
    return per


def main() -> None:
    def jload(p):
        with open(os.path.join(OUT, p)) as fh:
            return json.load(fh)
    res: dict = {}
    res["v1_100rows"] = _count(jload("bitwise_v1_100rows_r5.json"), lambda r: r["family"],
                               lambda r: True, lambda r: r["est_r5"])
    res["v4_100rows"] = _count(jload("timing_b4_r5.json"), lambda r: r["family"],
                               lambda r: "error" not in r, lambda r: r["error_estimate_s"])
    # small shapes of r4, recomputed with r5
    import common_r4 as c4
    S = c4.build(REPO, 20, v4=True)
    import crps_b4_r5
    small = []
    for fam in ("weibull", "gamma"):
        for k in (1.2, 2.0, 4.0):
            m = dataclasses.replace(S["models"][fam], dispersion=(k ** -0.5 if fam == "gamma" else 1.0 / k))
            for i in range(20):
                specs, probs, y = c4.mixture(S, m, i)
                try:
                    r = crps_b4_r5.crps_b4(specs, probs, y)
                    small.append({"family": f"{fam}:{k}", "est": r.error_estimate_s, "value": r.value_s})
                except Exception as exc:  # noqa: BLE001 - recorded
                    small.append({"family": f"{fam}:{k}", "error": str(exc)})
    with open(os.path.join(HERE, "outputs", "..", "outputs-r4", "small_shape_proto_r4.json")) as fh:
        r4rows = json.load(fh)["rows"]
    same = [s["value"] == p["value_s"] for s, p in zip(small, r4rows, strict=True) if "value" in s]
    res["small_r4"] = _count(small, lambda r: r["family"], lambda r: "error" not in r, lambda r: r["est"])
    res["small_r4_values_bitwise_equal_to_r4"] = {"equal": sum(same), "of": len(same)}
    tp = os.path.join(OUT, "tiny_shape_b4_r5.json")
    if os.path.exists(tp):
        res["tiny_r5"] = _count(jload("tiny_shape_b4_r5.json")["rows"], lambda r: f"{r['family']}:{r['k']:.4g}",
                                lambda r: "error" not in r, lambda r: r["error_estimate_s"])
    res["edge_r5"] = _count(jload("edge_r5.json"), lambda r: r["family"],
                            lambda r: "error" not in r["r5"], lambda r: r["r5"]["est"])
    with open(os.path.join(OUT, "fallback_r5.json"), "w") as fh:
        json.dump(res, fh, indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
