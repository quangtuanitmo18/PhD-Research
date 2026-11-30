"""Reviewer M2 (2026-11-30): closed-loop ceiling, network volume against container disk.

Reads ``ceiling-<disk>-<i>.json`` (client_ceiling output, three interleaved runs per disk) and prints,
per token count, each disk's runs, median and spread (max - min, and relative to the median), and the
relative difference of the network volume's median from the container disk's. Acceptance (signed, D4
note §9 item 2): the medians within 5 %. Also the persist() statistics per run and disk (M6).
Standard library only. Usage: python ceiling_compare.py <step1-dir> > ceiling-compare.json
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

DISKS = ("network-volume", "container-disk")
LIMIT = 0.05


def _runs(folder: Path, disk: str) -> list[dict]:
    out = []
    for path in sorted(folder.glob(f"ceiling-{disk}-*.json")):
        try:
            out.append({"file": path.name, **json.loads(path.read_text(encoding="utf-8"))})
        except (OSError, ValueError) as exc:
            out.append({"file": path.name, "_unreadable": f"{type(exc).__name__}: {exc}"})
    return out


def main(argv: list[str]) -> int:
    folder = Path(argv[0]) if argv else Path(".")
    runs = {disk: _runs(folder, disk) for disk in DISKS}
    result: dict = {"limit_relative": LIMIT, "runs_per_disk": {d: len(r) for d, r in runs.items()}, "closed_loop": {}, "persist": {}}
    tokens = sorted({row["tokens"] for rs in runs.values() for r in rs for row in r.get("client", [])
                     if row.get("mode") == "closed_loop"})
    for tok in tokens:
        entry: dict = {}
        for disk, rs in runs.items():
            vals = [row["requests_per_s"] for r in rs for row in r.get("client", [])
                    if row.get("mode") == "closed_loop" and row.get("tokens") == tok]
            med = statistics.median(vals) if vals else None
            entry[disk] = {
                "requests_per_s": vals, "median": med,
                "spread": (max(vals) - min(vals)) if vals else None,
                "spread_relative": ((max(vals) - min(vals)) / med) if vals and med else None,
            }
        net, cont = entry["network-volume"]["median"], entry["container-disk"]["median"]
        rel = (net - cont) / cont if net is not None and cont else None
        entry["network_vs_container_relative"] = rel
        entry["within_limit"] = None if rel is None else abs(rel) <= LIMIT
        result["closed_loop"][str(tok)] = entry
    for disk, rs in runs.items():
        result["persist"][disk] = [{"file": r.get("file"), **(r.get("persist") or {})} for r in rs]
    checks = [e["within_limit"] for e in result["closed_loop"].values()]
    result["verdict"] = ("NO_DATA" if not checks or any(c is None for c in checks)
                         else "WITHIN_5_PERCENT" if all(checks) else "OUTSIDE_5_PERCENT")
    json.dump(result, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
