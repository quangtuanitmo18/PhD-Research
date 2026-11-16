"""Second audit of the real label-free slice (2026-11-16), after ``audit_slice`` learned the
exact-fit layout ``p1a-fixed-length-v2``. Writes ``audit-2/`` next to the first bundle
(``audit/``, in which ``fixed_length`` audited 0 entries). Counts only.

    PYTHONPATH=src:. .venv-workload/bin/python docs/evidence/label-free-slice-pass1-2026-11/run_audit_2.py <build dir>
"""

from __future__ import annotations

import sys
from pathlib import Path

from analysis.workload.audit_slice import audit_slice
from analysis.workload.pool_build import qwen_count_tokens

HERE = Path(__file__).resolve().parent
SNAPSHOT = Path("inputs/upstream/qwen2.5-7b-instruct-a09a3545-tokenizer")


def main(build_dir: Path) -> int:
    recount = build_dir / "recount" / "run1"
    report = audit_slice(
        build_dir / "slice-v4-label-free",
        Path("data/processed/pool-v1/partitions"),
        Path("data/interim/pool-v1/pool.parquet"),
        Path("data/interim/pool-v1/clusters.parquet"),
        qwen_count_tokens(SNAPSHOT),
        HERE / "audit-2",
        count_tokens_id=f"host transformers, qwen chat template, snapshot {SNAPSHOT}",
        allow_unanchored=True,
        engine_lengths_path=recount / "engine-lengths.jsonl",
        recount_manifest_path=recount / "recount-pool-manifest.json",
    )
    print("audit passed:", report["passed"], "failures:", report["failures"])
    fixed = report["checks"]["fixed_length"]
    print({k: v for k, v in fixed.items() if k != "entries_per_block"})
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
