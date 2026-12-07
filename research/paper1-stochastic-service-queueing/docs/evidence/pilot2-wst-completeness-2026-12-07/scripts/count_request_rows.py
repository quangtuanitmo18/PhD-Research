"""Pilot-2 W/S/T completeness recount (reviewer note 2026-12-07). PILOT_ONLY, read-only.

Reads <extract>/runs/<run_id>/observations.json for every run of the pilot-2 analysis extract and
counts its ``request_rows``: total rows, rows missing W_ms, S_ms or T_ms (absent, null or not a finite
number), rows with ``state_qualified`` not true, and rows by ``request_status``. The same counts are
taken over <extract>/raw/<run_id>/observations.json as a cross-check. Prints counts only, never prompt
or output text. Writes nothing into the extract.

Usage: python3 -I count_request_rows.py <analysis-extract-dir> > outputs/counts.json
"""

from __future__ import annotations

import json
import math
import sys
from collections import Counter
from pathlib import Path

TIMES = ("W_ms", "S_ms", "T_ms")


def _finite(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def count(root: Path, sub: str) -> dict[str, object]:
    files = sorted((root / sub).glob("*/observations.json"))
    per_run: dict[str, dict[str, object]] = {}
    totals: Counter[str] = Counter()
    status: Counter[str] = Counter()
    for path in files:
        body = json.loads(path.read_text(encoding="utf-8"))
        rows = body["request_rows"]
        missing = {t: sum(1 for r in rows if not _finite(r.get(t))) for t in TIMES}
        any_missing = sum(1 for r in rows if not all(_finite(r.get(t)) for t in TIMES))
        not_qualified = sum(1 for r in rows if r.get("state_qualified") is not True)
        qualified_false = sum(1 for r in rows if r.get("state_qualified") is False)
        by_status = Counter(str(r.get("request_status")) for r in rows)
        per_run[path.parent.name] = {
            "run_status": body.get("status"),
            "rows": len(rows),
            "completed_count": body.get("completed_count"),
            "missing": missing,
            "rows_missing_any_of_W_S_T": any_missing,
            "state_qualified_not_true": not_qualified,
            "state_qualified_false": qualified_false,
            "request_status": dict(sorted(by_status.items())),
        }
        totals["rows"] += len(rows)
        totals["rows_missing_any_of_W_S_T"] += any_missing
        totals["state_qualified_not_true"] += not_qualified
        totals["state_qualified_false"] += qualified_false
        for t in TIMES:
            totals[f"missing_{t}"] += missing[t]
        status.update(by_status)
    return {
        "source": f"{sub}/*/observations.json",
        "runs": len(files),
        "run_status": dict(sorted(Counter(str(v["run_status"]) for v in per_run.values()).items())),
        "totals": dict(totals),
        "request_status": dict(sorted(status.items())),
        "per_run": per_run,
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    root = Path(argv[1])
    out = {
        "schema": "p1-pilot2-wst-completeness-v1",
        "extract": root.name,
        "classification": "PILOT_ONLY",
        "runs_dir": count(root, "runs"),
        "raw_dir": count(root, "raw"),
    }
    out["runs_and_raw_counts_equal"] = {
        k: v for k, v in out["runs_dir"].items() if k != "source"
    } == {k: v for k, v in out["raw_dir"].items() if k != "source"}
    json.dump(out, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
