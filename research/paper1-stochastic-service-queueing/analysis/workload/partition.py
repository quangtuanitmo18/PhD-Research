"""Deterministic partition assignment and manifest writing for the workload pool.

Partitions are chosen per partition unit (near-duplicate cluster), so a cluster never spans
partitions. ``assign_partition`` is the seeded-hash rule; ``balanced_assign`` is the hybrid rule of
amendment B2 (docs/decisions/2026-11-10-paper1-partition-balance-amendment.md): small units by the
hash, large units largest-first into the partition with the largest relative deficit. Manifests
contain prompt unit ids only (never prompt text) and are written with ``write_once`` (never
overwritten).
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from fractions import Fraction
from pathlib import Path
from typing import Any, Final

from paper1.nvidia_raw_evidence import write_once

PARTITION_SHARES: Final = (
    ("P1A", 0.40),
    ("VAULT-B", 0.15),
    ("VAULT-P2", 0.15),
    ("VAULT-P3", 0.15),
    ("OPEN", 0.15),
)
PARTITION_SEED: Final = "paper1-pool-v1"
PARTITION_SCHEMA: Final = "pool-partition-v1"
POOL_MANIFEST_SCHEMA: Final = "pool-manifest-v1"
POOL_MANIFEST_NAME: Final = "pool-manifest.json"
BALANCE_SMALL_MAX: Final = 100  # units with <= 100 prompt units are "small" (hash path); amendment B2
ASSIGNMENT_METHOD: Final = "hybrid-balanced-v1"
_POOL_MANIFEST_KEYS: Final = frozenset(
    {
        "schema_version",
        "seed",
        "pool_sha256",
        "shares",
        "partition_sha256",
        "prompt_unit_counts",
        "partition_unit_counts",
    }
)


def _canonical(obj: Any) -> bytes:
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("utf-8")


def assign_partition(
    partition_unit_id: str,
    seed: str = PARTITION_SEED,
    shares: Sequence[tuple[str, float]] = PARTITION_SHARES,
) -> str:
    digest = hashlib.sha256(f"{seed}\x00{partition_unit_id}".encode()).hexdigest()
    u = int(digest[:16], 16) / 2**64
    cumulative = 0.0
    for name, share in shares:
        cumulative += share
        if cumulative > u:
            return name
    return shares[-1][0]  # float rounding guard (cumulative may end at 0.9999...)


def balanced_assign(
    unit_sizes: Mapping[str, int],
    *,
    shares: Sequence[tuple[str, float]] = PARTITION_SHARES,
    seed: str = PARTITION_SEED,
    small_max: int = BALANCE_SMALL_MAX,
) -> dict[str, str]:
    """Hybrid balanced assignment (amendment B2): partition_unit_id -> partition name.

    1. Units of size <= ``small_max`` go to ``assign_partition(id, seed, shares)`` (the hash path).
    2. Larger units, sorted by (-size, sha256(f"{seed}\\x00{id}")), each go to the partition with the
       largest relative deficit ``(target * S_total - current) / target``; S_total is the sum of ALL
       sizes and ``current`` already includes the small units. Ties go to the earlier partition in
       ``shares`` order. Deficits use exact ``Fraction`` arithmetic (targets via ``Fraction(str(t))``).

    A pure function of (the set of (id, size) pairs, shares, seed, small_max): iteration order of
    ``unit_sizes`` does not matter. Units are never split.
    """
    for pu_id, size in unit_sizes.items():
        if size < 1:
            raise ValueError(f"partition unit {pu_id!r} has size {size} < 1")
    targets = [(name, Fraction(str(share))) for name, share in shares]
    if any(t <= 0 for _, t in targets):
        raise ValueError("every target share must be positive")
    total = sum(unit_sizes.values())
    current = {name: 0 for name, _ in targets}
    out: dict[str, str] = {}
    large: list[str] = []
    for pu_id in sorted(unit_sizes):
        if unit_sizes[pu_id] <= small_max:
            name = assign_partition(pu_id, seed, shares)
            out[pu_id] = name
            current[name] += unit_sizes[pu_id]
        else:
            large.append(pu_id)
    large.sort(key=lambda u: (-unit_sizes[u], hashlib.sha256(f"{seed}\x00{u}".encode()).hexdigest()))
    for pu_id in large:
        best_name, best_deficit = targets[0][0], None
        for name, target in targets:
            deficit = (target * total - current[name]) / target
            if best_deficit is None or deficit > best_deficit:  # strict: ties keep the earlier one
                best_name, best_deficit = name, deficit
        out[pu_id] = best_name
        current[best_name] += unit_sizes[pu_id]
    return dict(sorted(out.items()))


def write_partition_manifests(
    unit_map: Mapping[str, str],
    out_dir: Path,
    *,
    pool_sha256: str,
    extra: Mapping[str, Any] | None = None,
    assignment: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Write one manifest per partition plus ``pool-manifest.json``; return partition -> SHA-256.

    ``unit_map`` maps prompt unit_id -> partition_unit_id. All target paths are checked first, so
    a pre-existing file aborts with ``FileExistsError`` before anything is written. If a later
    ``write_once`` still fails mid-way, earlier files remain (write_once refuses re-runs, so the
    operator must inspect and remove the incomplete set deliberately).

    ``extra`` keys are merged into ``pool-manifest.json``; a key that collides with a built-in
    key raises ``ValueError`` before anything is written.

    ``assignment`` (partition_unit_id -> partition name), when given, replaces ``assign_partition``
    (amendment B2: ``seal`` passes the balanced assignment). A partition unit of ``unit_map``
    missing from it, or mapped to an unknown partition, raises ``ValueError`` before anything is
    written. With ``assignment=None`` the output bytes are those of the hash path.
    """
    out_dir = Path(out_dir)
    extra_items = dict(extra) if extra else {}
    clash = sorted(_POOL_MANIFEST_KEYS & extra_items.keys())
    if clash:
        raise ValueError(f"extra keys collide with pool-manifest keys: {clash}")
    names = [name for name, _ in PARTITION_SHARES]
    if assignment is not None:
        unit_ids = set(unit_map.values())
        missing = sorted(unit_ids - assignment.keys())
        if missing:
            raise ValueError(f"{len(missing)} partition units missing from assignment, e.g. {missing[:5]}")
        unknown = sorted({assignment[pu] for pu in unit_ids} - set(names))
        if unknown:
            raise ValueError(f"assignment uses unknown partitions: {unknown}")
    targets = [out_dir / f"{n}.json" for n in names] + [out_dir / POOL_MANIFEST_NAME]
    for target in targets:
        if os.path.lexists(target):
            raise FileExistsError(f"refusing to overwrite existing manifest: {target}")

    members: dict[str, list[str]] = {n: [] for n in names}
    cluster_ids: dict[str, set[str]] = {n: set() for n in names}
    for prompt_id, pu_id in unit_map.items():
        part = assign_partition(pu_id) if assignment is None else assignment[pu_id]
        members[part].append(prompt_id)
        cluster_ids[part].add(pu_id)

    shas: dict[str, str] = {}
    for name in names:
        body = {
            "schema_version": PARTITION_SCHEMA,
            "partition": name,
            "unit_ids": sorted(members[name]),
        }
        shas[name] = write_once(out_dir / f"{name}.json", _canonical(body))

    pool_manifest: dict[str, Any] = {
        "schema_version": POOL_MANIFEST_SCHEMA,
        "seed": PARTITION_SEED,
        "pool_sha256": pool_sha256,
        "shares": dict(PARTITION_SHARES),
        "partition_sha256": {f"{n}.json": shas[n] for n in names},
        "prompt_unit_counts": {n: len(members[n]) for n in names},
        "partition_unit_counts": {n: len(cluster_ids[n]) for n in names},
    }
    pool_manifest.update(extra_items)
    write_once(out_dir / POOL_MANIFEST_NAME, _canonical(pool_manifest))
    return shas


def load_partition_ids(out_dir: Path, partition: str) -> frozenset[str]:
    """Read ONE partition manifest, verify its SHA-256 against pool-manifest.json, return ids."""
    out_dir = Path(out_dir)
    pool_manifest = json.loads((out_dir / POOL_MANIFEST_NAME).read_text(encoding="utf-8"))
    if pool_manifest.get("schema_version") != POOL_MANIFEST_SCHEMA:
        raise ValueError(f"unexpected pool-manifest schema_version: {pool_manifest.get('schema_version')!r}")
    if pool_manifest.get("seed") != PARTITION_SEED:
        raise ValueError(f"unexpected pool-manifest seed: {pool_manifest.get('seed')!r}")
    key = f"{partition}.json"
    expected = pool_manifest["partition_sha256"].get(key)
    if expected is None:
        raise ValueError(f"unknown partition: {partition!r}")
    raw = (out_dir / key).read_bytes()
    actual = hashlib.sha256(raw).hexdigest()
    if actual != expected:
        raise ValueError(f"manifest {key} SHA-256 mismatch: {actual} != {expected}")
    data = json.loads(raw)
    if data.get("partition") != partition or data.get("schema_version") != PARTITION_SCHEMA:
        raise ValueError(f"manifest {key} has unexpected header")
    return frozenset(data["unit_ids"])
