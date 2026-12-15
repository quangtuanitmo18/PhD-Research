"""T9 must-show extraction (sheet §16; reviewer 2026-11-30), read-only, standard library only.

Walks the given roots and prints one JSON document with:
- ``capacity``: every ``qualification/capacity-<model>.json`` (not ``capacity-workload-*``):
  status, reason(s), lambda_cap_hat_rps, replicate_relative_diff, and per replicate the run id,
  status, reason, ``share_time_at_k`` (time share at c = 16; the 2j chain read 0.62), stopped_early;
- ``live_stop``: every ``qualification/capacity-cl/<model>/rep*/bundle.json``: the
  ``warmup_plan.live_stop`` block (``d16_at_stop``, ``read_errors``, ``poller_join_timed_out`` when
  set). No poller read count: dropped for this T9 by the reviewer (2026-11-30), recorded for the DEV image;
- ``run_timings``: every ``run-timings.json``: schema and ``record_age_max_ms`` plus the writer's
  other counters (D4 note §9 item 3).

Usage: python t9_d4_extract.py <root> [<root> ...] > d4-extract.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

WRITER_KEYS = ("record_age_max_ms", "writes_coalesced", "writer_errors", "writer_error_first")


def _load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"_unreadable": f"{type(exc).__name__}: {exc}"}


def _find_key(obj: Any, key: str) -> Any:
    """The first value stored under ``key`` anywhere in ``obj`` (depth first), or None."""
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for value in obj.values():
            found = _find_key(value, key)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = _find_key(value, key)
            if found is not None:
                return found
    return None


def _capacity(path: Path) -> dict[str, Any]:
    doc = _load(path)
    reps = []
    for rep in doc.get("replicates") or [] if isinstance(doc, dict) else []:
        reps.append({k: rep.get(k) for k in (
            "replicate", "run_id", "status", "reason", "run_status", "run_reason",
            "share_time_at_k", "share_completions_at_k", "stopped_early", "completion_ratio",
            "attempted_requests", "completed_requests", "mu16_rps", "attempt_budget",
            "qualification_completions", "d16", "completions",
        )})
    keep = ("status", "reason", "reasons", "lambda_cap_hat_rps", "replicate_relative_diff", "_unreadable")
    out = {k: doc.get(k) for k in keep if isinstance(doc, dict) and k in doc}
    out["replicates"] = reps
    return out


def main(argv: list[str]) -> int:
    roots = [Path(a) for a in argv] or [Path(".")]
    result: dict[str, Any] = {"roots": [str(r) for r in roots], "capacity": {}, "live_stop": {}, "run_timings": {}}
    for root in roots:
        if not root.exists():
            result.setdefault("missing_roots", []).append(str(root))
            continue
        for path in sorted(root.rglob("capacity-*.json")):
            if path.parent.name == "qualification" and not path.name.startswith("capacity-workload-"):
                result["capacity"][str(path)] = _capacity(path)
        for path in sorted(root.rglob("bundle.json")):
            if "capacity-cl" in path.parts:
                live = _find_key(_load(path), "live_stop")
                result["live_stop"][str(path)] = live if live is not None else "NO_LIVE_STOP_BLOCK"
        for path in sorted(root.rglob("run-timings.json")):
            doc = _load(path)
            entry = {"schema": _find_key(doc, "schema_version") or _find_key(doc, "schema")}
            for key in WRITER_KEYS:
                entry[key] = _find_key(doc, key)
            result["run_timings"][str(path)] = entry
    # Reviewer ruling 2026-11-30 (poller read count dropped for this T9): per replicate, live_stop's
    # read_errors, poller_join_timed_out (absent = did not time out), d16_at_stop against the target,
    # attempts used against the attempts needed, and the share of time at c = 16.
    per_replicate = []
    for cap_path, cap in result["capacity"].items():
        qual = Path(cap_path).parent
        model = Path(cap_path).stem.removeprefix("capacity-")
        for rep in cap.get("replicates") or []:
            bundle = qual / "capacity-cl" / model / f"rep{rep.get('replicate')}" / "bundle.json"
            live = result["live_stop"].get(str(bundle))
            live = live if isinstance(live, dict) else {}
            per_replicate.append({
                "capacity": cap_path, "replicate": rep.get("replicate"), "status": rep.get("status"),
                "reason": rep.get("reason"),
                "read_errors": live.get("read_errors"),
                "poller_join_timed_out": bool(live.get("poller_join_timed_out", False)),
                "d16_at_stop": live.get("d16_at_stop"), "target": rep.get("qualification_completions"),
                "attempts_used": rep.get("attempted_requests"), "attempt_budget": rep.get("attempt_budget"),
                "completions": rep.get("completions"), "stopped_early": rep.get("stopped_early"),
                "share_time_at_k": rep.get("share_time_at_k"),
            })
    result["per_replicate"] = per_replicate
    ages = [e["record_age_max_ms"] for e in result["run_timings"].values() if isinstance(e.get("record_age_max_ms"), (int, float))]
    result["summary"] = {
        "capacity_files": len(result["capacity"]),
        "live_stop_bundles": len(result["live_stop"]),
        "read_errors_total": sum(
            int(v.get("read_errors", 0)) for v in result["live_stop"].values() if isinstance(v, dict)
        ),
        "poller_join_timed_out": sorted(
            p for p, v in result["live_stop"].items() if isinstance(v, dict) and v.get("poller_join_timed_out")
        ),
        "run_timings_files": len(result["run_timings"]),
        "run_timings_without_record_age": sorted(
            p for p, e in result["run_timings"].items() if e.get("record_age_max_ms") is None
        ),
        "record_age_max_ms_max": max(ages) if ages else None,
        "record_age_over_30s": sorted(
            p for p, e in result["run_timings"].items()
            if isinstance(e.get("record_age_max_ms"), (int, float)) and e["record_age_max_ms"] > 30_000
        ),
    }
    json.dump(result, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
