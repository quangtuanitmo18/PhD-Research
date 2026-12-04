"""G3 test S2: for every result set with admission receipts, classify the servers that wrote them.

For each logs/admission directory, looks at the sibling logs/vllm/*-C-*.log files (Condition C
servers, the ones that host the collector) and counts fixed marker strings only (no log lines
are printed, so no request or prompt text can leak):

  real        '(EngineCore pid='                               -> real vLLM (API server + engine-core child)
  abort0      'stopping engine client mode=abort timeout=0s'   -> vLLM API server shutdown with 0 s timeout
  forcekill   'Process manager: force killing remaining processes'
  ec_sigterm  'EngineCore: trigger received signal=SIGTERM'
  ec_busy     'EngineCore: exiting busy loop'
  ec_done     '[shutdown] EngineCore: complete' or 'Scheduler: complete'  (never seen = teardown cut)

Prints one row per result set together with the receipt tally (same rule as S1).
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

MARKERS = {
    "real": "(EngineCore pid=",
    "abort0": "stopping engine client mode=abort timeout=0s",
    "forcekill": "Process manager: force killing remaining processes",
    "ec_sigterm": "EngineCore: trigger received signal=SIGTERM",
    "ec_busy": "EngineCore: exiting busy loop",
    "ec_done": "[shutdown] EngineCore: complete",
    "sched_done": "[shutdown] Scheduler: complete",
}


def main(roots: list[str]) -> int:
    adm_dirs = set()
    for root in roots:
        for p in Path(root).expanduser().rglob("*.jsonl.receipt.json"):
            if "sealed-final" in p.parts:
                continue
            adm_dirs.add(p.parent)
    cols = ["receipts", "C_logs", *MARKERS]
    print("dir\t" + "\t".join(cols))
    for d in sorted(adm_dirs):
        st: Counter[str] = Counter()
        for r in d.glob("*.jsonl.receipt.json"):
            try:
                st[str(json.loads(r.read_bytes()).get("flush_status"))] += 1
            except (OSError, ValueError):
                st["UNREADABLE"] += 1
        vdir = d.parent / "vllm"
        logs = sorted(vdir.glob("*-C-*.log")) if vdir.is_dir() else []
        counts = {k: 0 for k in MARKERS}  # number of C logs containing the marker
        for lf in logs:
            text = lf.read_text(encoding="utf-8", errors="replace")
            for k, m in MARKERS.items():
                counts[k] += m in text
        label = str(d).replace(str(Path.home()), "~")
        print(label + "\t" + "\t".join([str(dict(st)), str(len(logs))] + [str(counts[k]) for k in MARKERS]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
