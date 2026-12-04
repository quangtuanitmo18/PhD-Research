"""G3 test S4 (H3): in one process, record when the real collector (re)writes its receipt and confirm marker.

Snapshots (sha256 of receipt bytes, receipt mtime_ns, confirm-marker size, receipt fields) at:
  t0 after start_writer() + check_health()       (the patch's Scheduler.__init__ hook)
  t1 after 20 synthetic requests (60 events) and wait_for_writer()
  t2 after flush()
  t3 after 1.5 s idle with the writer thread alive
  t4 after close()                               (the patch's Scheduler.shutdown hook)
Usage: python -P -B s4_receipt_lifecycle.py <scratch_dir>
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

SRC = Path(__file__).resolve().parents[5] / "src"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from g3_signal_experiment import _Req, _Status

from paper1.vllm_admission import (
    VllmAdmissionCollector,
    collector_confirm_marker_path,
    collector_receipt_path,
)


def snap(tag: str, log_path: Path) -> dict:
    rp = collector_receipt_path(log_path)
    cp = collector_confirm_marker_path(log_path)
    b = rp.read_bytes()
    d = json.loads(b)
    return {
        "at": tag,
        "receipt_sha256_12": hashlib.sha256(b).hexdigest()[:12],
        "receipt_mtime_ns": rp.stat().st_mtime_ns,
        "flush_status": d["flush_status"],
        "captured_count": d["captured_count"],
        "persisted_count": d["persisted_count"],
        "trace_sha256_set": d["trace_sha256"] is not None,
        "confirm_bytes": cp.stat().st_size if cp.exists() else None,
        "trace_lines": sum(1 for x in log_path.read_bytes().splitlines() if x.strip()) if log_path.exists() else 0,
    }


def main(scratch: str) -> int:
    d = Path(scratch) / "s4" / "logs" / "admission"
    d.mkdir(parents=True, exist_ok=False)
    log_path = d / "admission-g3test-c.jsonl"
    os.environ.update({"PAPER1_ADMISSION_ENABLED": "1", "PAPER1_ADMISSION_LOG_PATH": str(log_path),
                       "PAPER1_CLOCK_DOMAIN_ID": "paper1-host-monotonic"})
    c = VllmAdmissionCollector.from_env()
    c.start_writer()
    c.check_health()
    rows = [snap("t0_after_start_writer", log_path)]
    for i in range(20):
        r = _Req(i)
        c.record_enqueued_request(request=r, running_reqs=[], waiting_reqs=[r], skipped_waiting_reqs=(),
                                  log_stats_enabled=True)
        r.status = _Status("RUNNING")
        c.record_schedule_decision(scheduled_new_reqs=[r], scheduled_resumed_reqs=(), running_reqs=[r],
                                   waiting_reqs=[], skipped_waiting_reqs=(), preempted_req_ids=(),
                                   scheduled_timestamp=time.monotonic(), log_stats_enabled=True)
        r.status = _Status("FINISHED_LENGTH_CAPPED")
        c.record_natural_completions(stopped_running_reqs=[r], stopped_preempted_reqs=(),
                                     engine_core_outputs={0: SimpleNamespace(timestamp=time.monotonic())},
                                     running_reqs=[], waiting_reqs=[], skipped_waiting_reqs=(),
                                     log_stats_enabled=True)
    c.wait_for_writer(timeout_s=5.0)
    rows.append(snap("t1_after_60_events_written", log_path))
    c.flush()
    rows.append(snap("t2_after_flush", log_path))
    time.sleep(1.5)
    rows.append(snap("t3_after_1.5s_idle", log_path))
    rec = c.close()
    rows.append(snap("t4_after_close", log_path))
    for r in rows:
        print(json.dumps(r, sort_keys=True))
    print(json.dumps({"close_returned_flush_status": rec.flush_status, "in_memory_captured_before_close": rows[-2]["trace_lines"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
