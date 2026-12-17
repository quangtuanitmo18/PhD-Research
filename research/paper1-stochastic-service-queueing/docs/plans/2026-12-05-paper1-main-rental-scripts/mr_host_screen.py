"""Main-rental host-noise screen (reviewer round 30, item B.2). Runs on the Mac, outside the release.

Input: a campaign's qualification/qualification-report.json (the ``measurements`` rows with model_id, regime_id,
block_index, condition A/B/C, mean_client_latency_ms, measured_makespan_ms). For each cell (model x regime) the
sample sd (ddof 1) of the per-block log(B/A) is computed for latency and for makespan. Any cell with an sd above
THRESHOLD (strictly) gives HOST_NOISY. Every block present is read (6 in the pilots, 12 since the addendum of
2026-12-17); the count is printed per cell as n_blocks. A cell gives INCOMPLETE unless A and B have the same integer
block indices, contiguous 0..n-1 with n >= 2, each with a positive finite value in both metrics. Only HOST_OK exits
0; HOST_NOISY and INCOMPLETE exit 3 (mr-mac.sh host-screen treats the verdict as description only).

Usage: python mr_host_screen.py <qualification-report.json>
"""
from __future__ import annotations

import hashlib
import json
import math
import statistics
import sys
from pathlib import Path

THRESHOLD = 0.025
MIN_BLOCKS = 2  # a sample sd needs two blocks
METRICS = (("latency", "mean_client_latency_ms"), ("makespan", "measured_makespan_ms"))


def sd_log_ratio(a: list[float], b: list[float]) -> float:
    """Sample sd (ddof 1) of log(b_i / a_i)."""
    return statistics.stdev([math.log(y / x) for x, y in zip(a, b, strict=True)])


def verdict_for(sds: list[float]) -> str:
    return "HOST_NOISY" if any(s > THRESHOLD for s in sds) else "HOST_OK"


def _positive(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0


def screen(report: dict) -> dict:
    rows = report.get("measurements") if isinstance(report, dict) else None
    problems: list[str] = []
    table: dict[tuple[str, str], dict[tuple[str, int], dict]] = {}
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            problems.append("measurement row is not an object")
            continue
        key = (str(r.get("model_id")), str(r.get("regime_id")))
        slot = (str(r.get("condition")), r.get("block_index"))
        if slot in table.setdefault(key, {}):
            problems.append(f"{key[0]}/{key[1]}: duplicate row {slot[0]} block {slot[1]}")
        table[key][slot] = r
    if not table:
        problems.append("no measurements")
    cells = []
    for (model, regime), slots in sorted(table.items()):
        cell = {"model_id": model, "regime_id": regime, "n_blocks": 0}
        ok = True
        blocks_by_cond = {
            cond: sorted(blk for (c, blk) in slots if c == cond and type(blk) is int) for cond in ("A", "B")
        }
        bad_index = [blk for (c, blk) in slots if c in ("A", "B") and type(blk) is not int]
        n = len(blocks_by_cond["A"])
        if bad_index:
            problems.append(f"{model}/{regime}: non-integer block index {bad_index!r}")
            ok = False
        for cond in ("A", "B"):
            if blocks_by_cond[cond] != list(range(len(blocks_by_cond[cond]))):
                problems.append(f"{model}/{regime}: condition {cond} blocks {blocks_by_cond[cond]} are not 0..n-1")
                ok = False
        if blocks_by_cond["A"] != blocks_by_cond["B"]:
            problems.append(f"{model}/{regime}: A blocks {blocks_by_cond['A']} != B blocks {blocks_by_cond['B']}")
            ok = False
        if n < MIN_BLOCKS:
            problems.append(f"{model}/{regime}: {n} block(s), at least {MIN_BLOCKS} needed")
            ok = False
        blocks = range(n) if ok else ()
        for name, field in METRICS:
            a, b = [], []
            for blk in blocks:
                for cond, dest in (("A", a), ("B", b)):
                    row = slots.get((cond, blk))
                    if row is None or not _positive(row.get(field)):
                        problems.append(f"{model}/{regime}: condition {cond} block {blk} has no usable {field}")
                        ok = False
                    else:
                        dest.append(float(row[field]))
            if ok and len(a) == len(b) == n:
                cell[f"sd_log_ba_{name}"] = sd_log_ratio(a, b)
                cell["n_blocks"] = len(a)
            else:
                cell[f"sd_log_ba_{name}"] = None
        sds = [cell[f"sd_log_ba_{n}"] for n, _ in METRICS]
        cell["noisy"] = any(s is not None and s > THRESHOLD for s in sds)
        cells.append(cell)
    if problems:
        verdict = "INCOMPLETE"
    else:
        verdict = verdict_for([c[f"sd_log_ba_{n}"] for c in cells for n, _ in METRICS])
    return {"verdict": verdict, "threshold": THRESHOLD, "cells": cells, "problems": problems}


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    path = Path(argv[0])
    try:
        raw = path.read_bytes()
        out = screen(json.loads(raw))
        out["report_sha256"] = hashlib.sha256(raw).hexdigest()
    except (OSError, ValueError) as exc:
        out = {"verdict": "INCOMPLETE", "threshold": THRESHOLD, "cells": [], "problems": [f"cannot read report: {exc}"],
               "report_sha256": None}
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0 if out["verdict"] == "HOST_OK" else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
