"""Provisional counts of the label-free slice on the real P1A pool (spec v4 S7, step 7).

Reads only ``unit_id`` and ``l_tokens`` of the pool (no prompt text, no label), the partition
units of the clusters file and the P1A id list; runs ``draw_slice_label_free`` and prints counts.
No prompt id is written. The lengths are the pool's ``l_tokens`` (Mac-side counts), not the
engine recount that DR-3 R3.2 requires, so every number is provisional.

Usage (from the project directory):
    PYTHONPATH=src .venv/bin/python docs/evidence/label-free-slice-provisional-counts-2026-11/count_label_free_slice.py OUT.json
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq

from analysis.workload import slice_label_free as lf
from analysis.workload.records import PromptRecord

POOL = Path("data/interim/pool-v1/pool.parquet")
CLUSTERS = Path("data/interim/pool-v1/clusters.parquet")
P1A = Path("data/processed/pool-v1/partitions/P1A.json")
POOL_MANIFEST = Path("data/processed/pool-v1/partitions/pool-manifest.json")


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main(out_path: str) -> int:
    p1a_ids = frozenset(json.loads(P1A.read_text(encoding="utf-8"))["unit_ids"])
    wanted = sorted(p1a_ids)
    pool = pq.read_table(POOL, columns=["unit_id", "l_tokens"], filters=[("unit_id", "in", wanted)]).to_pydict()
    records = [
        PromptRecord(unit_id=u, source="", user_key="", text="", language="", redacted=False,
                     model="", timestamp="", l_tokens=n)
        for u, n in zip(pool["unit_id"], pool["l_tokens"], strict=True)
    ]
    units = pq.read_table(CLUSTERS, columns=["unit_id", "partition_unit_id"],
                          filters=[("unit_id", "in", wanted)]).to_pydict()
    unit_map = dict(zip(units["unit_id"], units["partition_unit_id"], strict=True))
    result = lf.draw_slice_label_free(records, unit_map, p1a_ids)
    report = lf.coverage_report_body_v2(result)
    manifest = json.loads(POOL_MANIFEST.read_text(encoding="utf-8"))
    body = {
        "schema": "p1-label-free-slice-provisional-counts-v1",
        "provisional": "lengths are the pool's l_tokens (Mac-side), not the engine recount of DR-3 R3.2",
        "inputs": {
            "pool_sha256": _sha(POOL),
            "clusters_sha256": _sha(CLUSTERS),
            "p1a_sha256": _sha(P1A),
            "pool_manifest_sha256": _sha(POOL_MANIFEST),
            "pool_sha256_in_manifest": manifest.get("pool_sha256"),
            "clusters_sha256_in_manifest": manifest.get("clusters_sha256"),
        },
        "p1a_prompts": report["p1a_prompts"],
        "eligible_prompts": report["eligible_prompts"],
        "excluded": report["excluded"],
        "counts": report["counts"],
        "empty_bins": report["empty_bins"],
        "gates": report["gates"],
        "realized_split_shares": report["realized_split_shares"],
        "repeat_subset_sizes": report["repeat_subset_sizes"],
        "effective_n": report["effective_n"],
        "effective_n_trigger": report["effective_n_trigger"],
        "partition_units": len(set(unit_map.values())),
    }
    Path(out_path).write_text(json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
