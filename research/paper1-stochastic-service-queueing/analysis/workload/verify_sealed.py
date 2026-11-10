"""Read-only verifier of a sealed workload-pool partition set (offline; final review M3).

Re-runs, as code, the post-seal checks of the sealing record: the pool-manifest SHA-256, the
manifest SHAs, pairwise disjointness, disjointness from the excluded set, exact coverage of the
pool, and no ``user_key`` or ``cluster_id`` spanning two buckets (the partitions plus the
excluded set). It reads unit ids, user keys and cluster ids only, never prompt text, writes
nothing, and reports counts only: no id is ever returned or put in an error message.
"""

from __future__ import annotations

import json
from itertools import combinations
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from analysis.workload.partition import PARTITION_SHARES, POOL_MANIFEST_NAME, load_partition_ids
from analysis.workload.provenance import sha256_file
from analysis.workload.seal import EXCLUDED_SCHEMA, EXCLUDED_UNITS_NAME

EXCLUDED_BUCKET = "EXCLUDED"  # the excluded set counts as a sixth bucket for the span checks


def _span(keys: list[str], unit_ids: list[str], part_of: dict[str, str]) -> int:
    """Number of keys whose units lie in more than one bucket (partitions plus EXCLUDED)."""
    seen: dict[str, set[str]] = {}
    for key, unit in zip(keys, unit_ids, strict=True):
        part = part_of.get(unit)
        if part is not None:
            seen.setdefault(key, set()).add(part)
    return sum(1 for parts in seen.values() if len(parts) > 1)


def verify_sealed(
    out_dir: Path,
    pool_path: Path,
    clusters_path: Path,
    *,
    expected_pool_manifest_sha256: str,
) -> dict[str, Any]:
    """Verify a sealed directory against its pool and clusters; raise ``ValueError`` on failure.

    Returns ``{"prompt_unit_counts": {partition: n}, "excluded_count": n, "user_key_span": 0,
    "cluster_id_span": 0}``.
    """
    out_dir, pool_path, clusters_path = Path(out_dir), Path(pool_path), Path(clusters_path)
    names = [name for name, _ in PARTITION_SHARES]

    # 1. The pool manifest is the recorded one.
    actual = sha256_file(out_dir / POOL_MANIFEST_NAME)
    if actual != expected_pool_manifest_sha256:
        raise ValueError(
            f"pool-manifest.json SHA-256 {actual} != expected {expected_pool_manifest_sha256}"
        )
    manifest = json.loads((out_dir / POOL_MANIFEST_NAME).read_text(encoding="utf-8"))

    # 7. The pool and clusters files are the ones the seal was made from.
    if manifest.get("pool_sha256") != sha256_file(pool_path):
        raise ValueError("pool-manifest pool_sha256 does not match the pool file")
    if manifest.get("clusters_sha256") != sha256_file(clusters_path):
        raise ValueError("pool-manifest clusters_sha256 does not match the clusters file")

    # 2. Every partition loads with its SHA-256 verified.
    expected_keys = {f"{name}.json" for name in names}
    if set(manifest.get("partition_sha256") or {}) != expected_keys:
        raise ValueError("pool-manifest partition_sha256 does not list exactly the signed partitions")
    parts = {name: load_partition_ids(out_dir, name) for name in names}

    # 3. Pairwise disjoint.
    for a, b in combinations(names, 2):
        common = len(parts[a] & parts[b])
        if common:
            raise ValueError(f"partitions {a} and {b} overlap in {common} unit id(s)")

    # 4. Disjoint from the excluded set.
    excluded_doc = json.loads((out_dir / EXCLUDED_UNITS_NAME).read_text(encoding="utf-8"))
    excluded_list = excluded_doc.get("unit_ids")
    if excluded_doc.get("schema_version") != EXCLUDED_SCHEMA or not isinstance(excluded_list, list):
        raise ValueError(f"{EXCLUDED_UNITS_NAME} has an unexpected schema_version or no unit_ids list")
    excluded = set(excluded_list)
    if len(excluded) != len(excluded_list):
        raise ValueError(f"{EXCLUDED_UNITS_NAME} lists {len(excluded_list) - len(excluded)} duplicate id(s)")
    for name in names:
        common = len(parts[name] & excluded)
        if common:
            raise ValueError(f"partition {name} contains {common} excluded unit id(s)")

    # 5. Partitions plus excluded cover the pool exactly.
    pool = pq.read_table(pool_path, columns=["unit_id", "user_key"]).to_pydict()
    pool_ids = set(pool["unit_id"])
    if len(pool_ids) != len(pool["unit_id"]):
        raise ValueError("duplicate unit_id in the pool")
    covered = set(excluded).union(*parts.values())
    missing, foreign = len(pool_ids - covered), len(covered - pool_ids)
    if missing or foreign:
        raise ValueError(
            f"{missing} pool unit id(s) missing from partitions and excluded set; "
            f"{foreign} id(s) not in the pool"
        )

    # 6. No user_key and no cluster_id spans two buckets: the five partitions plus EXCLUDED, so a
    #    user or cluster split between a partition and the excluded set is caught too.
    clusters = pq.read_table(clusters_path, columns=["unit_id", "cluster_id"]).to_pydict()
    if len(set(clusters["unit_id"])) != len(clusters["unit_id"]) or set(clusters["unit_id"]) != pool_ids:
        raise ValueError("clusters unit_id set differs from the pool")
    part_of = {unit: name for name in names for unit in parts[name]}
    part_of.update(dict.fromkeys(excluded, EXCLUDED_BUCKET))
    user_span = _span(pool["user_key"], pool["unit_id"], part_of)
    if user_span:
        raise ValueError(
            f"{user_span} user_key value(s) span more than one partition (EXCLUDED counts as one)"
        )
    cluster_span = _span(clusters["cluster_id"], clusters["unit_id"], part_of)
    if cluster_span:
        raise ValueError(
            f"{cluster_span} cluster_id value(s) span more than one partition (EXCLUDED counts as one)"
        )

    counts = {name: len(parts[name]) for name in names}
    if manifest.get("prompt_unit_counts") != counts:
        raise ValueError("pool-manifest prompt_unit_counts do not match the partition manifests")
    return {
        "prompt_unit_counts": counts,
        "excluded_count": len(excluded),
        "user_key_span": user_span,
        "cluster_id_span": cluster_span,
    }
