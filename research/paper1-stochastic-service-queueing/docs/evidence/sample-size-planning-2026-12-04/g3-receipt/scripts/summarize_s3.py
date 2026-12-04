"""Summarize outputs/s3-signal-experiment.jsonl: one row per scenario, value tallies per field."""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict

FIELDS = [
    "server_returncode", "harness_escalated_to_sigkill", "log_force_kill", "log_engine_busy_loop_exit",
    "log_scheduler_shutdown_start", "log_scheduler_shutdown_complete", "receipt_flush_status",
    "receipt_captured_count", "receipt_trace_sha256_set", "receipt_sha_equals_file_sha",
    "confirm_marker_bytes", "abort_marker_exists", "tmp_leftovers", "trace_lines",
    "trace_event_seq_contiguous", "trace_events_per_request", "trace_requests",
    "harness_receipt_is_final", "verify_collector_trace_success",
]


def main(path: str) -> int:
    by: dict[str, list[dict]] = defaultdict(list)
    with open(path, encoding="utf-8") as fh:
        lines = fh.readlines()
    for line in lines:
        row = json.loads(line)
        by[row["scenario"]].append(row)
    for sc, rows in by.items():
        print(f"== {sc} (reps={len(rows)})")
        for f in FIELDS:
            c = Counter(json.dumps(r[f]) for r in rows)
            print(f"   {f}: " + ", ".join(f"{k} x{v}" for k, v in sorted(c.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
