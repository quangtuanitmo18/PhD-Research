"""Read-only verifier of a sealed partition set (final review M3) and an end-to-end seal (M4)."""

from __future__ import annotations

import hashlib
import json
import random
import shutil
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import analysis.workload.seal as seal_mod
from analysis.workload.near_dup import _CLUSTER_SCHEMA, build_clusters
from analysis.workload.partition import PARTITION_SHARES, POOL_MANIFEST_NAME
from analysis.workload.pool_build import PARQUET_WRITE_SETTINGS, build_pool
from analysis.workload.provenance import sha256_file
from analysis.workload.seal import seal_partitions
from analysis.workload.verify_sealed import verify_sealed
from tests.analysis.workload.test_seal import (
    CLEAN_COMMIT,
    _identity_map,
    _row,
    _singletons,
    _write_clusters,
    _write_pool,
)

NAMES = [n for n, _ in PARTITION_SHARES]


@pytest.fixture(autouse=True)
def _pin_pyarrow_and_clean_code(monkeypatch):
    monkeypatch.setattr("analysis.workload.provenance.PINNED_PYARROW", pa.__version__)
    monkeypatch.setattr(seal_mod, "code_state", lambda *a, **k: {"commit": CLEAN_COMMIT, "dirty": []})


def _canonical(obj) -> bytes:
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode()


def _ids(out: Path, name: str) -> list[str]:
    return json.loads((out / f"{name}.json").read_text(encoding="utf-8"))["unit_ids"]


def _part_of(out: Path) -> dict[str, str]:
    return {u: n for n in NAMES for u in _ids(out, n)}


class Sealed:
    def __init__(self, root: Path) -> None:
        rows = _singletons(5000)
        rows += [_row(f"grp{k}", user="shared-user") for k in range(3)]  # one user, 3 prompts
        rows += [_row(f"big{i:03d}", user="botnet") for i in range(200)]  # excluded (c* = 20)
        self.pool = _write_pool(root / "pool", rows)
        mapping = _identity_map(rows)
        mapping.update({"grp0": ("grp0", "pu:grp"), "grp1": ("grp0", "pu:grp"), "grp2": ("grp2", "pu:grp")})
        for i in range(200):
            mapping[f"big{i:03d}"] = ("template", "pu:giant")
        self.mapping = mapping
        self.clusters = _write_clusters(root / "pool", self.pool, mapping)
        self.out = root / "sealed"
        seal_partitions(self.pool, self.clusters, self.out)
        self.sha = sha256_file(self.out / POOL_MANIFEST_NAME)


@pytest.fixture
def sealed(tmp_path: Path) -> Sealed:
    return Sealed(tmp_path)


def _tamper(src: Path, dst: Path, edits: dict[str, list[str]], **manifest_updates) -> str:
    """Copy src, rewrite partition manifests (and pool-manifest SHA entries); return the new SHA.

    The rewritten manifests are self-consistent, so ``load_partition_ids`` accepts them and only
    the verifier's own set checks can catch the tampering.
    """
    shutil.copytree(src, dst)
    pm = json.loads((dst / POOL_MANIFEST_NAME).read_text(encoding="utf-8"))
    for name, ids in edits.items():
        raw = _canonical({"schema_version": "pool-partition-v1", "partition": name, "unit_ids": sorted(ids)})
        (dst / f"{name}.json").write_bytes(raw)
        pm["partition_sha256"][f"{name}.json"] = hashlib.sha256(raw).hexdigest()
    pm.update(manifest_updates)
    raw_pm = _canonical(pm)
    (dst / POOL_MANIFEST_NAME).write_bytes(raw_pm)
    return hashlib.sha256(raw_pm).hexdigest()


# ---------- happy path ----------


def test_verify_sealed_passes_and_returns_counts_only(sealed: Sealed) -> None:
    result = verify_sealed(
        sealed.out, sealed.pool, sealed.clusters, expected_pool_manifest_sha256=sealed.sha
    )
    manifest = json.loads((sealed.out / POOL_MANIFEST_NAME).read_text(encoding="utf-8"))
    assert result == {
        "prompt_unit_counts": manifest["prompt_unit_counts"],
        "excluded_count": 200,
        "user_key_span": 0,
        "cluster_id_span": 0,
    }
    assert sum(result["prompt_unit_counts"].values()) == 5003
    text = json.dumps(result)
    assert not any(marker in text for marker in ("u0", "grp", "big", "pu:"))  # no ids leak


def test_verify_sealed_is_read_only(sealed: Sealed) -> None:
    files = [*sealed.out.iterdir(), *sealed.pool.parent.iterdir()]
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in files}
    verify_sealed(sealed.out, sealed.pool, sealed.clusters, expected_pool_manifest_sha256=sealed.sha)
    after = [*sealed.out.iterdir(), *sealed.pool.parent.iterdir()]
    assert sorted(after) == sorted(files)
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in files} == before


# ---------- tampering ----------


def test_verify_sealed_rejects_wrong_expected_sha(sealed: Sealed) -> None:
    with pytest.raises(ValueError, match="pool-manifest"):
        verify_sealed(sealed.out, sealed.pool, sealed.clusters, expected_pool_manifest_sha256="0" * 64)


def test_verify_sealed_rejects_id_in_two_partitions(sealed: Sealed, tmp_path: Path) -> None:
    a, b = NAMES[0], NAMES[1]
    moved = _ids(sealed.out, a)[0]
    dst = tmp_path / "dup"
    sha = _tamper(sealed.out, dst, {b: [*_ids(sealed.out, b), moved]})
    with pytest.raises(ValueError, match="overlap"):
        verify_sealed(dst, sealed.pool, sealed.clusters, expected_pool_manifest_sha256=sha)


def test_verify_sealed_rejects_missing_pool_id(sealed: Sealed, tmp_path: Path) -> None:
    a = NAMES[0]
    dst = tmp_path / "missing"
    sha = _tamper(sealed.out, dst, {a: _ids(sealed.out, a)[1:]})
    with pytest.raises(ValueError, match="1 pool unit id"):
        verify_sealed(dst, sealed.pool, sealed.clusters, expected_pool_manifest_sha256=sha)


def test_verify_sealed_rejects_excluded_id_in_partition(sealed: Sealed, tmp_path: Path) -> None:
    a = NAMES[0]
    dst = tmp_path / "excl"
    sha = _tamper(sealed.out, dst, {a: [*_ids(sealed.out, a), "big000"]})
    with pytest.raises(ValueError, match="excluded"):
        verify_sealed(dst, sealed.pool, sealed.clusters, expected_pool_manifest_sha256=sha)


def test_verify_sealed_rejects_user_spanning_partitions(sealed: Sealed, tmp_path: Path) -> None:
    part_of = _part_of(sealed.out)
    home = part_of["grp2"]
    other = next(n for n in NAMES if n != home)
    edits = {
        home: [u for u in _ids(sealed.out, home) if u != "grp2"],
        other: [*_ids(sealed.out, other), "grp2"],
    }
    dst = tmp_path / "user"
    sha = _tamper(sealed.out, dst, edits)
    with pytest.raises(ValueError, match="1 user_key"):
        verify_sealed(dst, sealed.pool, sealed.clusters, expected_pool_manifest_sha256=sha)


def test_verify_sealed_rejects_cluster_spanning_partitions(sealed: Sealed, tmp_path: Path) -> None:
    part_of = _part_of(sealed.out)
    first = next(u for u in sorted(part_of) if u.startswith("u"))
    second = next(u for u in sorted(part_of) if u.startswith("u") and part_of[u] != part_of[first])
    dst = tmp_path / "cluster"
    clusters = tmp_path / "cl" / "clusters.parquet"
    clusters.parent.mkdir()
    mapping = dict(sealed.mapping)
    mapping[second] = (first, mapping[second][1])  # same cluster_id, different partitions
    rows = [{"unit_id": u, "cluster_id": c, "partition_unit_id": p} for u, (c, p) in sorted(mapping.items())]
    pq.write_table(pa.Table.from_pylist(rows, schema=_CLUSTER_SCHEMA), clusters, **PARQUET_WRITE_SETTINGS)
    sha = _tamper(sealed.out, dst, {}, clusters_sha256=sha256_file(clusters))
    with pytest.raises(ValueError, match="1 cluster_id"):
        verify_sealed(dst, sealed.pool, clusters, expected_pool_manifest_sha256=sha)


def test_verify_sealed_rejects_other_pool_or_clusters_file(sealed: Sealed, tmp_path: Path) -> None:
    other_pool = _write_pool(tmp_path / "other", _singletons(10))
    with pytest.raises(ValueError, match="pool_sha256"):
        verify_sealed(sealed.out, other_pool, sealed.clusters, expected_pool_manifest_sha256=sealed.sha)
    other_clusters = _write_clusters(tmp_path / "other", other_pool, _identity_map(_singletons(10)))
    with pytest.raises(ValueError, match="clusters_sha256"):
        verify_sealed(sealed.out, sealed.pool, other_clusters, expected_pool_manifest_sha256=sealed.sha)


def test_verify_sealed_rejects_tampered_partition_bytes(sealed: Sealed, tmp_path: Path) -> None:
    # A manifest edited without updating pool-manifest.json fails in load_partition_ids.
    dst = tmp_path / "bytes"
    shutil.copytree(sealed.out, dst)
    name = NAMES[2]
    body = json.loads((dst / f"{name}.json").read_text(encoding="utf-8"))
    body["unit_ids"] = body["unit_ids"][1:]
    (dst / f"{name}.json").write_bytes(_canonical(body))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        verify_sealed(dst, sealed.pool, sealed.clusters, expected_pool_manifest_sha256=sealed.sha)


# ---------- round 2: excluded set as a span bucket (m2), untested checks (m1) ----------


def _write_cluster_file(path: Path, mapping: dict[str, tuple[str, str]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"unit_id": u, "cluster_id": c, "partition_unit_id": p} for u, (c, p) in sorted(mapping.items())]
    pq.write_table(pa.Table.from_pylist(rows, schema=_CLUSTER_SCHEMA), path, **PARQUET_WRITE_SETTINGS)
    return path


def _write_excluded(out: Path, unit_ids: list[str], schema: str = "pool-excluded-v1") -> None:
    (out / "excluded-units.json").write_bytes(_canonical({"schema_version": schema, "unit_ids": unit_ids}))


def _excluded(out: Path) -> list[str]:
    return json.loads((out / "excluded-units.json").read_text(encoding="utf-8"))["unit_ids"]


def test_verify_sealed_rejects_user_split_between_partition_and_excluded(
    sealed: Sealed, tmp_path: Path
) -> None:
    # big000 (user "botnet") leaves the excluded set for a partition; the rest of botnet stays
    # excluded. Coverage and disjointness still hold; only the EXCLUDED-bucket span catches it.
    a = NAMES[0]
    pm = json.loads((sealed.out / POOL_MANIFEST_NAME).read_text(encoding="utf-8"))
    counts = {**pm["prompt_unit_counts"], a: pm["prompt_unit_counts"][a] + 1}  # keep counts consistent
    dst = tmp_path / "split-user"
    sha = _tamper(sealed.out, dst, {a: [*_ids(sealed.out, a), "big000"]}, prompt_unit_counts=counts)
    _write_excluded(dst, [u for u in _excluded(sealed.out) if u != "big000"])
    with pytest.raises(ValueError, match="1 user_key"):
        verify_sealed(dst, sealed.pool, sealed.clusters, expected_pool_manifest_sha256=sha)


def test_verify_sealed_rejects_cluster_split_between_partition_and_excluded(
    sealed: Sealed, tmp_path: Path
) -> None:
    # A kept singleton is rewritten into the excluded giant's cluster ("template").
    kept = min(_part_of(sealed.out))
    mapping = dict(sealed.mapping)
    mapping[kept] = ("template", mapping[kept][1])
    clusters = _write_cluster_file(tmp_path / "cl" / "clusters.parquet", mapping)
    dst = tmp_path / "split-cluster"
    sha = _tamper(sealed.out, dst, {}, clusters_sha256=sha256_file(clusters))
    with pytest.raises(ValueError, match="1 cluster_id"):
        verify_sealed(dst, sealed.pool, clusters, expected_pool_manifest_sha256=sha)


@pytest.mark.parametrize("change", ["missing", "extra"])
def test_verify_sealed_rejects_partition_key_set(sealed: Sealed, tmp_path: Path, change: str) -> None:
    pm = json.loads((sealed.out / POOL_MANIFEST_NAME).read_text(encoding="utf-8"))
    keys = dict(pm["partition_sha256"])
    if change == "missing":
        del keys[f"{NAMES[-1]}.json"]
    else:
        keys["TRAIN.json"] = "0" * 64
    dst = tmp_path / f"keys-{change}"
    sha = _tamper(sealed.out, dst, {}, partition_sha256=keys)
    with pytest.raises(ValueError, match="exactly the signed partitions"):
        verify_sealed(dst, sealed.pool, sealed.clusters, expected_pool_manifest_sha256=sha)


def test_verify_sealed_rejects_excluded_schema(sealed: Sealed, tmp_path: Path) -> None:
    dst = tmp_path / "excl-schema"
    shutil.copytree(sealed.out, dst)
    _write_excluded(dst, _excluded(sealed.out), schema="pool-excluded-v0")
    with pytest.raises(ValueError, match="schema_version"):
        verify_sealed(dst, sealed.pool, sealed.clusters, expected_pool_manifest_sha256=sealed.sha)


def test_verify_sealed_rejects_duplicate_excluded_ids(sealed: Sealed, tmp_path: Path) -> None:
    dst = tmp_path / "excl-dup"
    shutil.copytree(sealed.out, dst)
    ids = _excluded(sealed.out)
    _write_excluded(dst, [*ids, ids[0]])
    with pytest.raises(ValueError, match="1 duplicate"):
        verify_sealed(dst, sealed.pool, sealed.clusters, expected_pool_manifest_sha256=sealed.sha)


def test_verify_sealed_rejects_clusters_id_set_mismatch(sealed: Sealed, tmp_path: Path) -> None:
    mapping = dict(sealed.mapping)
    del mapping[min(_part_of(sealed.out))]
    clusters = _write_cluster_file(tmp_path / "cl" / "clusters.parquet", mapping)
    dst = tmp_path / "cl-set"
    sha = _tamper(sealed.out, dst, {}, clusters_sha256=sha256_file(clusters))
    with pytest.raises(ValueError, match="clusters unit_id set"):
        verify_sealed(dst, sealed.pool, clusters, expected_pool_manifest_sha256=sha)


def test_verify_sealed_rejects_prompt_unit_counts_mismatch(sealed: Sealed, tmp_path: Path) -> None:
    pm = json.loads((sealed.out / POOL_MANIFEST_NAME).read_text(encoding="utf-8"))
    counts = dict(pm["prompt_unit_counts"])
    counts[NAMES[0]] += 1
    dst = tmp_path / "counts"
    sha = _tamper(sealed.out, dst, {}, prompt_unit_counts=counts)
    with pytest.raises(ValueError, match="prompt_unit_counts"):
        verify_sealed(dst, sealed.pool, sealed.clusters, expected_pool_manifest_sha256=sha)


# ---------- end to end with real units (final review M4) ----------


_CONV_TYPE = pa.list_(
    pa.struct(
        [
            ("content", pa.string()),
            ("language", pa.string()),
            ("role", pa.string()),
            ("redacted", pa.bool_()),
            ("toxic", pa.bool_()),
            ("turn_identifier", pa.int64()),
        ]
    )
)


def _write_wildchat(path: Path, texts: list[str], users: list[str]) -> None:
    t0 = datetime(2023, 5, 1, tzinfo=UTC)
    convs = [
        [{"content": t, "language": "English", "role": "user", "redacted": False, "toxic": False,
          "turn_identifier": i}]
        for i, t in enumerate(texts)
    ]
    table = pa.table(
        {
            "model": ["gpt-4"] * len(texts),
            "timestamp": pa.array([t0 + timedelta(seconds=i) for i in range(len(texts))],
                                  type=pa.timestamp("us", tz="UTC")),
            "toxic": [False] * len(texts),
            "hashed_ip": users,
            "conversation": pa.array(convs, type=_CONV_TYPE),
        }
    )
    pq.write_table(table, path)


def test_end_to_end_multi_member_units_land_whole(tmp_path: Path) -> None:
    rng = random.Random(29)
    vocab = ["".join(rng.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(7)) for _ in range(3000)]
    n = 5000
    texts = [" ".join(rng.choice(vocab) for _ in range(25)) for _ in range(n)]
    users = [f"ip{i}" for i in range(n)]
    for i in range(4):
        users[i] = "ipS0"  # one user, four prompts
    for i in range(4, 7):
        users[i] = "ipS1"  # one user, three prompts
    users[7] = users[8] = "ipS2"
    # Planted near-duplicates (one word changed, different users).
    texts[20] = texts[10].rsplit(" ", 1)[0] + " zzzzzzz"
    texts[30] = texts[7].rsplit(" ", 1)[0] + " yyyyyyy"  # chains wc:30 into user ipS2's unit
    texts[41] = texts[40].rsplit(" ", 1)[0] + " xxxxxxx"
    src = tmp_path / "wildchat.parquet"
    _write_wildchat(src, texts, users)

    pool_dir = tmp_path / "pool"
    pool_summary = build_pool([src], lambda t: len(t.split()), pool_dir)
    assert pool_summary.rows_kept == n
    pool = pool_dir / "pool.parquet"
    build_clusters(pool, pool_dir)
    clusters = pool_dir / "clusters.parquet"
    out = tmp_path / "sealed"
    rep = seal_partitions(pool, clusters, out)
    assert rep.share_ok and rep.excluded_prompt_units == 0

    table = pq.read_table(clusters).to_pydict()
    cluster_of = dict(zip(table["unit_id"], table["cluster_id"], strict=True))
    pu_of = dict(zip(table["unit_id"], table["partition_unit_id"], strict=True))
    for a, b in (("wc:10", "wc:20"), ("wc:7", "wc:30"), ("wc:40", "wc:41")):
        assert cluster_of[a] == cluster_of[b], (a, b)  # the near-duplicate was detected
    planted = [
        {"wc:0", "wc:1", "wc:2", "wc:3"},
        {"wc:4", "wc:5", "wc:6"},
        {"wc:7", "wc:8", "wc:30"},  # user ipS2 joined with a near-duplicate from another user
        {"wc:10", "wc:20"},
        {"wc:40", "wc:41"},
    ]
    members: dict[str, set[str]] = defaultdict(set)
    for u, pu in pu_of.items():
        members[pu].add(u)
    multi = {pu: m for pu, m in members.items() if len(m) > 1}
    assert sorted(map(sorted, multi.values())) == sorted(map(sorted, planted))

    manifests = {name: set(_ids(out, name)) for name in NAMES}
    for unit in multi.values():
        holders = [name for name, ids in manifests.items() if unit & ids]
        assert len(holders) == 1, (sorted(unit), holders)
        assert unit <= manifests[holders[0]]

    result = verify_sealed(
        out, pool, clusters, expected_pool_manifest_sha256=sha256_file(out / POOL_MANIFEST_NAME)
    )
    assert result["user_key_span"] == 0 and result["cluster_id_span"] == 0
    assert result["excluded_count"] == 0
    assert sum(result["prompt_unit_counts"].values()) == n
