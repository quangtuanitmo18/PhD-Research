"""MinHash/LSH near-duplicate clustering and leakage-safe partition units (offline, stdlib only)."""

from __future__ import annotations

import hashlib
import json
import os
from array import array
from collections import Counter
from collections.abc import Hashable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from functools import lru_cache
from operator import eq
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final

import pyarrow as pa
import pyarrow.parquet as pq

from analysis.workload.pool_build import PARQUET_WRITE_SETTINGS
from analysis.workload.provenance import require_pinned_pyarrow, sha256_file
from analysis.workload.records import PromptRecord
from analysis.workload.text_norm import normalize_text

_CLUSTER_SCHEMA = pa.schema(
    [
        ("unit_id", pa.string()),
        ("cluster_id", pa.string()),
        ("partition_unit_id", pa.string()),
    ]
)


def shingles(text: str, k: int = 5) -> frozenset[str]:
    """Normalized character k-grams; text shorter than k yields {text}."""
    norm = normalize_text(text)
    if len(norm) < k:
        return frozenset({norm})
    return frozenset(norm[i : i + k] for i in range(len(norm) - k + 1))


def _hash64(shingle: str) -> int:
    digest = hashlib.blake2b(shingle.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big")


def _shingle_hashes(text: str, k: int = 5) -> frozenset[int]:
    return frozenset(_hash64(s) for s in shingles(text, k))


def _signature_from_hashes(hashes: Iterable[int], num_bins: int) -> array:
    """One-permutation hashing with rotation densification (empty bin <- next non-empty right)."""
    bins: list[int | None] = [None] * num_bins
    for h in hashes:
        b = h % num_bins
        cur = bins[b]
        if cur is None or h < cur:
            bins[b] = h
    if all(v is None for v in bins):
        raise ValueError("empty shingle set")
    out = array("Q")
    for i in range(num_bins):
        j = i
        while bins[j % num_bins] is None:
            j += 1
        out.append(bins[j % num_bins])  # type: ignore[arg-type]
    return out


def minhash_signature(sh: frozenset[str], num_bins: int = 128) -> tuple[int, ...]:
    """One-permutation MinHash signature of a shingle set (rotation densification)."""
    if not sh:
        raise ValueError("empty shingle set")
    return tuple(_signature_from_hashes((_hash64(s) for s in sh), num_bins))


@dataclass
class NearDupStats:
    """Work counters of the most recent near_duplicate_clusters call."""

    exact_jaccard: int = 0
    prefilter_rejected: int = 0
    signature_compares: int = 0
    max_bucket_size: int = 0
    unions: int = 0


STATS = NearDupStats()
PREFILTER_AGREEMENT = 0.60
# The signed near-duplicate parameters, recorded in clusters-summary.json and checked by seal.
NEAR_DUP_PARAMS: Final[Mapping[str, Any]] = MappingProxyType(
    {
        "k": 5,
        "num_bins": 128,
        "bands": 32,
        "rows": 4,
        "threshold": 0.8,
        "prefilter_agreement": PREFILTER_AGREEMENT,
    }
)
_PAIR_CACHE_LIMIT = 1_000_000
_SHINGLE_CACHE = 512


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict[Hashable, Hashable] = {}

    def add(self, x: Hashable) -> None:
        self.parent.setdefault(x, x)

    def find(self, x: Hashable) -> Hashable:
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a: Hashable, b: Hashable) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # deterministic: smaller key becomes the root
            if rb < ra:  # type: ignore[operator]
                ra, rb = rb, ra
            self.parent[rb] = ra


def near_duplicate_clusters(
    records: Sequence[PromptRecord],
    threshold: float = 0.80,
    bands: int = 32,
    rows: int = 4,
    num_bins: int = 128,
) -> dict[str, str]:
    """unit_id -> cluster_id (smallest unit_id). Unions only after exact Jaccard >= threshold."""
    if bands < 1 or rows < 1 or bands * rows != num_bins:
        raise ValueError("bands * rows must equal num_bins")
    if not 0.0 < threshold <= 1.0:
        raise ValueError("threshold must be in (0, 1]")
    STATS.exact_jaccard = 0
    STATS.prefilter_rejected = 0
    STATS.signature_compares = 0
    STATS.max_bucket_size = 0
    STATS.unions = 0
    seen_text: set[bytes] = set()
    for r in records:
        norm = hashlib.blake2b(normalize_text(r.text).encode("utf-8"), digest_size=16).digest()
        if norm in seen_text:
            raise ValueError("run dedupe_exact first")
        seen_text.add(norm)
    ordered = sorted(records, key=lambda r: r.unit_id)
    uids = [r.unit_id for r in ordered]
    if len(set(uids)) != len(uids):
        raise ValueError("duplicate unit_id")
    n = len(ordered)
    sigs = [_signature_from_hashes(_shingle_hashes(r.text), num_bins) for r in ordered]

    @lru_cache(maxsize=_SHINGLE_CACHE)
    def hashed(idx: int) -> frozenset[int]:
        return _shingle_hashes(ordered[idx].text)

    min_agree = min(PREFILTER_AGREEMENT, 0.75 * threshold) * num_bins
    uf = _UnionFind()
    for u in uids:
        uf.add(("unit", u))
    checked: set[int] = set()  # bounded cache of already-decided pairs

    def similar(i: int, j: int) -> bool:
        key = i * n + j
        if key in checked:
            return False
        if len(checked) >= _PAIR_CACHE_LIMIT:
            checked.clear()
        checked.add(key)
        STATS.signature_compares += 1
        if sum(map(eq, sigs[i], sigs[j])) < min_agree:
            STATS.prefilter_rejected += 1
            return False
        STATS.exact_jaccard += 1
        a, b = hashed(i), hashed(j)
        inter = len(a & b)
        return inter / (len(a) + len(b) - inter) >= threshold

    for band in range(bands):
        lo = band * rows
        buckets: dict[tuple[int, ...], list[int]] = {}
        for idx in range(n):
            buckets.setdefault(tuple(sigs[idx][lo : lo + rows]), []).append(idx)
        for members in buckets.values():
            if len(members) < 2:
                continue
            STATS.max_bucket_size = max(STATS.max_bucket_size, len(members))
            reps: list[int] = []  # one representative per component seen in this bucket
            for m in members:
                for rep in reps:
                    if uf.find(("unit", uids[rep])) == uf.find(("unit", uids[m])):
                        continue
                    if similar(rep, m):
                        STATS.unions += 1
                        uf.union(("unit", uids[rep]), ("unit", uids[m]))
                root = uf.find(("unit", uids[m]))
                if all(uf.find(("unit", uids[rep])) != root for rep in reps):
                    reps.append(m)
    return {u: uf.find(("unit", u))[1] for u in uids}  # type: ignore[index]


def partition_units(records: Sequence[PromptRecord], clusters: Mapping[str, str]) -> dict[str, str]:
    """unit_id -> partition_unit_id; union of shared user_key or shared near-dup cluster."""
    uf = _UnionFind()
    for r in records:
        unit, user, cluster = (
            ("unit", r.unit_id),
            ("user", r.user_key),
            ("cluster", clusters[r.unit_id]),
        )
        for node in (unit, user, cluster):
            uf.add(node)
        uf.union(unit, user)
        uf.union(unit, cluster)
    members: dict[Hashable, list[str]] = {}
    for r in records:
        members.setdefault(uf.find(("unit", r.unit_id)), []).append(r.unit_id)
    ids = {
        root: "pu:" + hashlib.sha256("\n".join(sorted(m)).encode("utf-8")).hexdigest()[:16]
        for root, m in members.items()
    }
    return {r.unit_id: ids[uf.find(("unit", r.unit_id))] for r in records}


def cluster_size_report(mapping: Mapping[str, str]) -> dict[int, int]:
    """size -> number of groups of that size."""
    sizes = Counter(Counter(mapping.values()).values())
    return dict(sorted(sizes.items()))


def build_clusters(pool_path: Path, out_dir: Path) -> dict[str, Any]:
    require_pinned_pyarrow()
    pool_path, out_dir = Path(pool_path), Path(out_dir)
    clusters_path = out_dir / "clusters.parquet"
    summary_path = out_dir / "clusters-summary.json"
    for existing in (clusters_path, summary_path):
        if existing.exists():
            raise FileExistsError(existing)
    cols = [
        "unit_id",
        "source",
        "user_key",
        "text",
        "language",
        "redacted",
        "model",
        "timestamp",
        "l_tokens",
    ]
    rows = pq.read_table(pool_path, columns=cols).to_pylist()
    pool_sha256 = sha256_file(pool_path)
    records = [PromptRecord(**row) for row in rows]
    clusters = near_duplicate_clusters(records)
    pus = partition_units(records, clusters)
    unit_ids = sorted(clusters)
    table = pa.Table.from_pylist(
        [{"unit_id": u, "cluster_id": clusters[u], "partition_unit_id": pus[u]} for u in unit_ids],
        schema=_CLUSTER_SCHEMA,
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_c = out_dir / "clusters.parquet.tmp"
    tmp_s = out_dir / "clusters-summary.json.tmp"
    pq.write_table(table, tmp_c, **PARQUET_WRITE_SETTINGS)
    clusters_sha256 = sha256_file(tmp_c)
    os.replace(tmp_c, clusters_path)
    summary: dict[str, Any] = {
        "stats": asdict(STATS),
        "n_units": len(unit_ids),
        "n_clusters": len(set(clusters.values())),
        "n_partition_units": len(set(pus.values())),
        "cluster_size_report": {str(k): v for k, v in cluster_size_report(clusters).items()},
        "partition_unit_size_report": {str(k): v for k, v in cluster_size_report(pus).items()},
        "clusters_sha256": clusters_sha256,
        "pool_sha256": pool_sha256,
        "pyarrow_version": pa.__version__,
        "parquet_write_settings": dict(PARQUET_WRITE_SETTINGS),
        "params": dict(NEAR_DUP_PARAMS),
    }
    tmp_s.write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_s, summary_path)
    return summary
