"""R4 item 2: determinism of b4 (crps_b4.py as benchmarked, and crps_b4_r4.py).

Modes:
  seq <tag>   rows 0..24 of every family, in order, in this process -> outputs-r4/det_<tag>.json
  pool <tag>  same 100 tasks in REVERSED order in a fork pool of 4 processes, chunksize 1
  compare     compares every det_*.json with each other and with outputs/proto_rows.json
              (the original benchmark run), bitwise via float.hex
Usage: python -I -B determinism_r4.py <paper1_dir> <mode> [tag]
"""
from __future__ import annotations

import glob
import json
import multiprocessing as mp
import os
import sys

REPO, MODE = sys.argv[1], sys.argv[2]
TAG = sys.argv[3] if len(sys.argv) > 3 else ""
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "outputs-r4")
sys.path.insert(0, HERE)
FAMS = ("token_linear", "lognormal", "weibull", "gamma")
N = 25
_S: dict = {}


def _one(task):
    import crps_b4
    import crps_b4_r4
    import common_r4 as cm
    fam, i = task
    specs, probs, y = cm.mixture(_S, _S["models"][fam], i)
    a = crps_b4.crps_b4(specs, probs, y)
    b = crps_b4_r4.crps_b4(specs, probs, y)
    return {"family": fam, "row": i, "b4": a.value_s.hex(), "b4_err": a.error_estimate_s.hex(),
            "b4_r4": b.value_s.hex(), "b4_r4_err": b.error_estimate_s.hex(), "pid": os.getpid()}


def main() -> None:
    import common_r4 as cm
    if MODE in ("seq", "pool"):
        _S.update(cm.build(REPO, N))
        tasks = [(f, i) for f in FAMS for i in range(N)]
        if MODE == "seq":
            res = [_one(t) for t in tasks]
        else:
            with mp.get_context("fork").Pool(4) as pool:
                res = pool.map(_one, list(reversed(tasks)), chunksize=1)
        with open(os.path.join(OUT, f"det_{TAG}.json"), "w") as fh:
            json.dump({"mode": MODE, "pids": sorted({r["pid"] for r in res}), "rows": res}, fh, indent=0)
        print(MODE, TAG, len(res), "rows, pids", len({r["pid"] for r in res}))
        return
    runs = {}
    for path in sorted(glob.glob(os.path.join(OUT, "det_*.json"))):
        with open(path) as fh:
            d = json.load(fh)
        runs[os.path.basename(path)] = {(r["family"], r["row"]): r for r in d["rows"]}
    with open(os.path.join(HERE, "outputs", "proto_rows.json")) as fh:
        proto = {(r["family"], r["row"]): float(r["value_s"]).hex() for r in json.load(fh)}
    names = list(runs)
    ref = runs[names[0]]
    report = {"runs": names, "tasks": len(ref)}
    for field in ("b4", "b4_err", "b4_r4", "b4_r4_err"):
        report[f"{field}_identical_across_runs"] = all(runs[n][k][field] == ref[k][field] for n in names for k in ref)
    report["b4_equals_original_benchmark"] = all(ref[k]["b4"] == proto[k] for k in ref)
    report["b4_r4_value_equals_b4_value"] = all(ref[k]["b4_r4"] == ref[k]["b4"] for k in ref)
    with open(os.path.join(OUT, "determinism_r4.json"), "w") as fh:
        json.dump(report, fh, indent=1)
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
