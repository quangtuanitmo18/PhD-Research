from __future__ import annotations

import hashlib
import json
import random
import shutil
from pathlib import Path

import pytest

from analysis.workload.partition import (
    ASSIGNMENT_METHOD,
    BALANCE_SMALL_MAX,
    PARTITION_SEED,
    PARTITION_SHARES,
    POOL_MANIFEST_NAME,
    POOL_MANIFEST_SCHEMA,
    assign_partition,
    balanced_assign,
    load_partition_ids,
    write_partition_manifests,
)

POOL_SHA = "a" * 64
NAMES = [name for name, _ in PARTITION_SHARES]


def _unit_map(n_clusters: int = 300, per_cluster: int = 3) -> dict[str, str]:
    return {
        f"p{c}-{i}": f"pu{c}" for c in range(n_clusters) for i in range(per_cluster)
    }


def _read_all(out: Path) -> dict[str, list[str]]:
    return {
        name: json.loads((out / f"{name}.json").read_text(encoding="utf-8"))["unit_ids"]
        for name in NAMES
    }


def test_shares_sum_to_one_and_order() -> None:
    assert [n for n, _ in PARTITION_SHARES] == ["P1A", "VAULT-B", "VAULT-P2", "VAULT-P3", "OPEN"]
    assert sum(s for _, s in PARTITION_SHARES) == pytest.approx(1.0)
    assert PARTITION_SEED == "paper1-pool-v1"


def test_assign_partition_formula() -> None:
    uid = "abc"
    u = int(hashlib.sha256(f"{PARTITION_SEED}\x00{uid}".encode()).hexdigest()[:16], 16) / 2**64
    cum = 0.0
    expected = PARTITION_SHARES[-1][0]
    for name, share in PARTITION_SHARES:
        cum += share
        if cum > u:
            expected = name
            break
    assert assign_partition(uid) == expected


def test_disjoint_unit_ids(tmp_path: Path) -> None:
    um = _unit_map()
    write_partition_manifests(um, tmp_path, pool_sha256=POOL_SHA)
    seen: list[str] = []
    for ids in _read_all(tmp_path).values():
        assert ids == sorted(ids)
        seen.extend(ids)
    assert sorted(seen) == sorted(um)
    assert len(seen) == len(set(seen))


def test_cluster_never_spans_partitions(tmp_path: Path) -> None:
    um = _unit_map()
    write_partition_manifests(um, tmp_path, pool_sha256=POOL_SHA)
    where = {pid: name for name, ids in _read_all(tmp_path).items() for pid in ids}
    by_cluster: dict[str, set[str]] = {}
    for pid, cid in um.items():
        by_cluster.setdefault(cid, set()).add(where[pid])
    assert all(len(v) == 1 for v in by_cluster.values())
    assert all(where[pid] == assign_partition(cid) for pid, cid in um.items())


def test_reproducible_bytes(tmp_path: Path) -> None:
    um = _unit_map()
    a, b = tmp_path / "a", tmp_path / "b"
    ra = write_partition_manifests(um, a, pool_sha256=POOL_SHA)
    rb = write_partition_manifests(dict(reversed(list(um.items()))), b, pool_sha256=POOL_SHA)
    assert ra == rb
    names = sorted(p.name for p in a.iterdir())
    assert names == sorted(p.name for p in b.iterdir())
    for name in names:
        assert (a / name).read_bytes() == (b / name).read_bytes()
    for name, sha in ra.items():
        assert hashlib.sha256((a / f"{name}.json").read_bytes()).hexdigest() == sha


def test_empirical_shares_close() -> None:
    n = 20_000
    counts = dict.fromkeys(NAMES, 0)
    for i in range(n):
        counts[assign_partition(f"synthetic-{i}")] += 1
    for name, share in PARTITION_SHARES:
        assert abs(counts[name] / n - share) <= 0.01


def test_vault_manifest_has_ids_only(tmp_path: Path) -> None:
    write_partition_manifests(_unit_map(), tmp_path, pool_sha256=POOL_SHA)
    for name in NAMES:
        raw = (tmp_path / f"{name}.json").read_bytes()
        assert raw.endswith(b"\n")
        data = json.loads(raw)
        assert set(data) == {"schema_version", "partition", "unit_ids"}
        assert data["schema_version"] == "pool-partition-v1"
        assert data["partition"] == name
        assert raw == (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()


def test_pool_manifest_contents(tmp_path: Path) -> None:
    um = _unit_map()
    shas = write_partition_manifests(um, tmp_path, pool_sha256=POOL_SHA)
    raw = (tmp_path / "pool-manifest.json").read_bytes()
    pm = json.loads(raw)
    assert raw == (json.dumps(pm, sort_keys=True, separators=(",", ":")) + "\n").encode()
    assert pm["pool_sha256"] == POOL_SHA
    assert pm["seed"] == PARTITION_SEED
    assert pm["partition_sha256"] == {f"{n}.json": shas[n] for n in NAMES}
    assert pm["shares"] == {n: s for n, s in PARTITION_SHARES}
    ids = _read_all(tmp_path)
    assert pm["prompt_unit_counts"] == {n: len(ids[n]) for n in NAMES}
    assert sum(pm["partition_unit_counts"].values()) == len(set(um.values()))
    text = raw.decode()
    assert str(tmp_path) not in text
    assert "time" not in text


def test_refuses_overwrite(tmp_path: Path) -> None:
    um = _unit_map()
    write_partition_manifests(um, tmp_path, pool_sha256=POOL_SHA)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises(FileExistsError):
        write_partition_manifests(um, tmp_path, pool_sha256=POOL_SHA)
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


def test_preexisting_target_leaves_no_partial_set(tmp_path: Path) -> None:
    (tmp_path / "OPEN.json").write_text("x", encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_partition_manifests(_unit_map(), tmp_path, pool_sha256=POOL_SHA)
    assert [p.name for p in tmp_path.iterdir()] == ["OPEN.json"]


def test_load_partition_ids_roundtrip_and_tamper(tmp_path: Path) -> None:
    um = _unit_map()
    write_partition_manifests(um, tmp_path, pool_sha256=POOL_SHA)
    ids = load_partition_ids(tmp_path, "P1A")
    assert isinstance(ids, frozenset)
    assert ids == frozenset(_read_all(tmp_path)["P1A"])
    (tmp_path / "VAULT-B.json").write_bytes(b'{"tampered":1}\n')
    with pytest.raises(ValueError):
        load_partition_ids(tmp_path, "VAULT-B")
    with pytest.raises(ValueError):
        load_partition_ids(tmp_path, "NOPE")


@pytest.mark.parametrize(
    ("field", "value"), [("seed", "other-seed"), ("schema_version", "pool-manifest-v0")]
)
def test_load_partition_ids_rejects_tampered_header(tmp_path: Path, field: str, value: str) -> None:
    src = tmp_path / "src"
    write_partition_manifests(_unit_map(), src, pool_sha256=POOL_SHA)
    assert POOL_MANIFEST_SCHEMA == "pool-manifest-v1"
    copy = tmp_path / "copy"
    shutil.copytree(src, copy)
    (copy / POOL_MANIFEST_NAME).unlink()
    pm = json.loads((src / POOL_MANIFEST_NAME).read_text(encoding="utf-8"))
    pm[field] = value
    (copy / POOL_MANIFEST_NAME).write_text(json.dumps(pm), encoding="utf-8")
    with pytest.raises(ValueError, match=field):
        load_partition_ids(copy, "P1A")
    assert load_partition_ids(src, "P1A")


def test_non_ascii_unit_id_roundtrip(tmp_path: Path) -> None:
    um = {"wc:Привет-é-1": "pu:ж", "wc:plain": "pu:ж", "wc:日本": "pu:z"}
    write_partition_manifests(um, tmp_path, pool_sha256=POOL_SHA)
    got: set[str] = set()
    for name in NAMES:
        raw = (tmp_path / f"{name}.json").read_bytes()
        assert raw.isascii()  # ensure_ascii=True byte form
        got |= load_partition_ids(tmp_path, name)
    assert got == set(um)
    assert b"\\u041f" in (tmp_path / f"{assign_partition('pu:ж')}.json").read_bytes()


def test_extra_is_merged_into_pool_manifest(tmp_path: Path) -> None:
    out = tmp_path / "m"
    write_partition_manifests(
        _unit_map(), out, pool_sha256=POOL_SHA, extra={"clusters_sha256": "c" * 64, "n": {"a": 1}}
    )
    manifest = json.loads((out / POOL_MANIFEST_NAME).read_text(encoding="utf-8"))
    assert manifest["clusters_sha256"] == "c" * 64 and manifest["n"] == {"a": 1}
    assert manifest["schema_version"] == POOL_MANIFEST_SCHEMA


def test_extra_none_or_empty_keeps_bytes_identical(tmp_path: Path) -> None:
    write_partition_manifests(_unit_map(), tmp_path / "a", pool_sha256=POOL_SHA)
    write_partition_manifests(_unit_map(), tmp_path / "b", pool_sha256=POOL_SHA, extra={})
    assert (tmp_path / "a" / POOL_MANIFEST_NAME).read_bytes() == (
        tmp_path / "b" / POOL_MANIFEST_NAME
    ).read_bytes()


def test_extra_key_collision_raises_before_writing(tmp_path: Path) -> None:
    out = tmp_path / "m"
    with pytest.raises(ValueError, match="pool_sha256"):
        write_partition_manifests(_unit_map(), out, pool_sha256=POOL_SHA, extra={"pool_sha256": "x"})
    assert not out.exists() or not any(out.iterdir())


# ---------- Task 4d: hybrid balanced assignment (amendment B2) ----------
# Authority: docs/decisions/2026-11-10-paper1-partition-balance-amendment.md (signed "Ký B2").

# Pinned from the pre-Task-4d implementation: the default hash path must not move.
_PINNED_ASSIGN = {"abc": "OPEN", "pu:u00000": "VAULT-P3", "pu-big": "VAULT-P2", "wc:x": "P1A"}
# SHA-256 of the manifests written for _unit_map() by the pre-Task-4d implementation.
_PINNED_PARTITION_SHA = {
    "P1A": "5eb4fdeff245709df1ec8a43a7e3b113a1ba97ba42ffd32b2b54696a01ddc428",
    "VAULT-B": "9bfc3b1aad9ff498747117bd2bbc48303b3d9ad54e3177eae102123b53a7368f",
    "VAULT-P2": "0545467669f240a5bca324fa1279de90ff0d0a2db494f04e4e6c89af6f60c62c",
    "VAULT-P3": "4d07a7b6062d212fa3964928066bc3ab46dfd10711412303cc575d9c8e6a849f",
    "OPEN": "78ee6d3651ea0e42f75383f4a173023c4330bd87f24b46693e35048c1f4cd8bc",
}
_PINNED_POOL_MANIFEST_SHA = "6efeaf338745e523d6589d92641d5235b6b04d300b2c0419a338f43f377e3fcf"


def _hash_formula(uid: str, seed: str, shares) -> str:
    u = int(hashlib.sha256(f"{seed}\x00{uid}".encode()).hexdigest()[:16], 16) / 2**64
    cum = 0.0
    for name, share in shares:
        cum += share
        if cum > u:
            return name
    return shares[-1][0]


def _heavy_tailed(seed: int = 7) -> dict[str, int]:
    rng = random.Random(seed)
    sizes = {f"pu-s{i}": 1 for i in range(5000)}
    sizes.update({f"pu-L{j}": rng.randint(101, 3000) for j in range(60)})
    return sizes


def _realized(sizes: dict[str, int], assignment: dict[str, str]) -> dict[str, float]:
    total = sum(sizes.values())
    counts = dict.fromkeys(NAMES, 0)
    for pu, part in assignment.items():
        counts[part] += sizes[pu]
    return {n: counts[n] / total for n in NAMES}


def _max_dev(shares: dict[str, float]) -> float:
    return max(abs(shares[n] - t) for n, t in PARTITION_SHARES)


def test_balance_constants() -> None:
    assert BALANCE_SMALL_MAX == 100
    assert ASSIGNMENT_METHOD == "hybrid-balanced-v1"


def test_assign_partition_default_results_pinned() -> None:
    for uid, name in _PINNED_ASSIGN.items():
        assert assign_partition(uid) == name
        assert assign_partition(uid, PARTITION_SEED, PARTITION_SHARES) == name


def test_assign_partition_shares_parameter() -> None:
    shares = (("TRAIN", 0.30), ("SELECTION", 0.30), ("FINAL", 0.30), ("WARMUP", 0.10))
    got = {assign_partition(f"id{i}", "s", shares) for i in range(200)}
    assert got == {"TRAIN", "SELECTION", "FINAL", "WARMUP"}
    for i in range(200):
        assert assign_partition(f"id{i}", "s", shares) == _hash_formula(f"id{i}", "s", shares)
        assert assign_partition(f"id{i}", seed="s", shares=shares) == _hash_formula(f"id{i}", "s", shares)


def test_default_manifest_bytes_unchanged_from_pre_4d(tmp_path: Path) -> None:
    shas = write_partition_manifests(_unit_map(), tmp_path, pool_sha256=POOL_SHA)
    assert shas == _PINNED_PARTITION_SHA
    raw = (tmp_path / POOL_MANIFEST_NAME).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == _PINNED_POOL_MANIFEST_SHA


def test_balanced_small_units_use_hash_path() -> None:
    sizes = {f"small{i}": 1 + (i % 100) for i in range(400)}  # sizes 1..100 (100 == small_max: small)
    sizes.update({"big-a": 101, "big-b": 5000})
    got = balanced_assign(sizes)
    for pu, size in sizes.items():
        if size <= BALANCE_SMALL_MAX:
            assert got[pu] == assign_partition(pu)
    shares = (("A", 0.5), ("B", 0.5))
    got2 = balanced_assign(sizes, shares=shares, seed="other-seed", small_max=10)
    for pu, size in sizes.items():
        if size <= 10:
            assert got2[pu] == assign_partition(pu, "other-seed", shares)
    assert set(got2.values()) <= {"A", "B"}


def test_balanced_every_unit_exactly_once() -> None:
    sizes = _heavy_tailed()
    got = balanced_assign(sizes)
    assert set(got) == set(sizes) and len(got) == len(sizes)
    assert set(got.values()) <= set(NAMES)


def test_balanced_is_order_independent() -> None:
    sizes = _heavy_tailed()
    reference = balanced_assign(sizes)
    rng = random.Random(3)
    for _ in range(5):
        items = list(sizes.items())
        rng.shuffle(items)
        assert balanced_assign(dict(items)) == reference


def test_balanced_heavy_tailed_within_tolerance_and_beats_hash() -> None:
    sizes = _heavy_tailed()
    balanced = _realized(sizes, balanced_assign(sizes))
    hashed = _realized(sizes, {pu: assign_partition(pu) for pu in sizes})
    for name, target in PARTITION_SHARES:
        assert abs(balanced[name] - target) <= 0.02, (name, balanced[name])
    assert _max_dev(hashed) > _max_dev(balanced)


def test_balanced_large_units_follow_relative_deficit_by_hand() -> None:
    # No small units; S = 1670. Hand-computed with deficit (t*S - cur)/t, ties -> earlier partition:
    # 500: all tie at S -> P1A. 400: P1A 420, vaults 1670 -> VAULT-B. 300 -> VAULT-P2. 200 -> VAULT-P3.
    # 150 -> OPEN. 120: P1A 420, VAULT-B -996.7, VAULT-P2 -330, VAULT-P3 336.7, OPEN 670 -> OPEN.
    sizes = {"L500": 500, "L400": 400, "L300": 300, "L200": 200, "L150": 150, "L120": 120}
    assert balanced_assign(sizes) == {
        "L500": "P1A",
        "L400": "VAULT-B",
        "L300": "VAULT-P2",
        "L200": "VAULT-P3",
        "L150": "OPEN",
        "L120": "OPEN",
    }


def test_balanced_equal_sizes_ordered_by_seeded_hash() -> None:
    sizes = {"a": 200, "b": 200}
    first, second = sorted(sizes, key=lambda u: hashlib.sha256(f"{PARTITION_SEED}\x00{u}".encode()).hexdigest())
    # first unit: all deficits tie -> P1A; second: P1A deficit 400 - 200/0.4 = -100, others 400 -> VAULT-B.
    assert balanced_assign(sizes) == {first: "P1A", second: "VAULT-B"}


def test_balanced_deficit_counts_small_units() -> None:
    # 300 singletons go first by hash; the large unit then fills the partition with the largest
    # relative deficit computed over ALL sizes (S = 300 + 150).
    sizes = {f"s{i}": 1 for i in range(300)}
    sizes["L"] = 150
    got = balanced_assign(sizes)
    total = sum(sizes.values())
    current = dict.fromkeys(NAMES, 0)
    for i in range(300):
        current[assign_partition(f"s{i}")] += 1
    deficits = [((t * total - current[n]) / t, -k, n) for k, (n, t) in enumerate(PARTITION_SHARES)]
    assert got["L"] == max(deficits)[2]


@pytest.mark.parametrize("bad", [0, -1])
def test_balanced_rejects_nonpositive_size(bad: int) -> None:
    with pytest.raises(ValueError):
        balanced_assign({"ok": 3, "bad": bad})


def test_balanced_empty_input() -> None:
    assert balanced_assign({}) == {}


def test_write_with_assignment_uses_it(tmp_path: Path) -> None:
    um = _unit_map()
    assignment = {f"pu{c}": ("VAULT-B" if c % 2 else "OPEN") for c in range(300)}
    write_partition_manifests(um, tmp_path, pool_sha256=POOL_SHA, assignment=assignment)
    ids = _read_all(tmp_path)
    for pid, pu in um.items():
        assert pid in ids[assignment[pu]]
    assert ids["P1A"] == [] and ids["VAULT-P2"] == [] and ids["VAULT-P3"] == []
    pm = json.loads((tmp_path / POOL_MANIFEST_NAME).read_text(encoding="utf-8"))
    assert pm["partition_unit_counts"] == {"P1A": 0, "VAULT-B": 150, "VAULT-P2": 0, "VAULT-P3": 0, "OPEN": 150}


def test_write_with_assignment_rejects_missing_unit(tmp_path: Path) -> None:
    assignment = {f"pu{c}": "OPEN" for c in range(299)}  # pu299 missing
    out = tmp_path / "m"
    with pytest.raises(ValueError, match="pu299"):
        write_partition_manifests(_unit_map(), out, pool_sha256=POOL_SHA, assignment=assignment)
    assert not out.exists() or not any(out.iterdir())


def test_write_with_assignment_rejects_unknown_partition(tmp_path: Path) -> None:
    assignment = {f"pu{c}": "OPEN" for c in range(300)}
    assignment["pu5"] = "TRAIN"
    out = tmp_path / "m"
    with pytest.raises(ValueError, match="TRAIN"):
        write_partition_manifests(_unit_map(), out, pool_sha256=POOL_SHA, assignment=assignment)
    assert not out.exists() or not any(out.iterdir())


def test_write_with_hash_assignment_equals_default_bytes(tmp_path: Path) -> None:
    um = _unit_map()
    hashed = {pu: assign_partition(pu) for pu in set(um.values())}
    a = write_partition_manifests(um, tmp_path / "a", pool_sha256=POOL_SHA)
    b = write_partition_manifests(um, tmp_path / "b", pool_sha256=POOL_SHA, assignment=hashed)
    assert a == b
    assert (tmp_path / "a" / POOL_MANIFEST_NAME).read_bytes() == (tmp_path / "b" / POOL_MANIFEST_NAME).read_bytes()


# ---------- golden value (final review I1) ----------
# Pins the code that produced seal pool-v1 (2026-11-11): SHA-256 of the canonical JSON of
# balanced_assign(_heavy_tailed()), computed once from that code and pasted here. Do not update it to
# make a test pass; a deliberate change to the B2 assignment needs a decision record and a new seal.
_GOLDEN_BALANCED_SHA = "71a37dbf99ae4e30c15ec0bb1b601f182b76e5b4ecbd72ce0a1bd99c012a7219"


def test_golden_balanced_assign_heavy_tailed() -> None:
    got = balanced_assign(_heavy_tailed())
    canonical = (json.dumps(got, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode()
    assert hashlib.sha256(canonical).hexdigest() == _GOLDEN_BALANCED_SHA
