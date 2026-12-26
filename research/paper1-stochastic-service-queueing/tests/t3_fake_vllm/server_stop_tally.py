"""T9 must-show T6 (reviewer 2026-11-27): the fake servers' stop log for a whole T3 run.

For every record directory under the given roots: servers launched (``launch-<pid>.json``), servers
that received a terminating signal and reached ``finally_end`` (``server-events.jsonl``, written by
the fake server), servers that never reached ``finally_end`` (killed before cleanup: SIGKILL after the
lifecycle's timeout, or OOM), and stale ``server-<pid>.pid`` files. Reads only. Prints JSON.
Usage: python -m tests.t3_fake_vllm.server_stop_tally <root> [<root> ...]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def tally(record_dir: Path) -> dict[str, Any]:
    launched = sorted(int(p.stem.split("-")[1]) for p in record_dir.glob("launch-*.json"))
    events: list[dict[str, Any]] = []
    log = record_dir / "server-events.jsonl"
    if log.is_file():
        events = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
    signalled = {e["pid"] for e in events if str(e.get("event", "")).startswith("signal_")}
    finished = {e["pid"] for e in events if e.get("event") == "finally_end"}
    stale = sorted(int(p.stem.split("-")[1]) for p in record_dir.glob("server-*.pid"))
    return {
        "record_dir": str(record_dir),
        "launched": len(launched),
        "signalled": len(signalled),
        "finally_end": len(finished),
        "signalled_and_finally_end": len(signalled & finished),
        "not_finished_pids": [p for p in launched if p not in finished],
        "signalled_not_finished_pids": sorted(signalled - finished),
        "stale_pid_files": stale,
    }


def main(argv: list[str]) -> int:
    rows = [tally(d) for root in argv for d in sorted(Path(root).rglob("record")) if d.is_dir()]
    total = {k: sum(r[k] for r in rows) for k in ("launched", "signalled", "finally_end", "signalled_and_finally_end")}
    total["not_finished"] = sum(len(r["not_finished_pids"]) for r in rows)
    total["stale_pid_files"] = sum(len(r["stale_pid_files"]) for r in rows)
    print(json.dumps({"total": total, "record_dirs": rows}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
