from __future__ import annotations

import hashlib
import json
import random
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import analysis.workload.seal as seal_mod
from analysis.workload.near_dup import _CLUSTER_SCHEMA, build_clusters
from analysis.workload.partition import (
    ASSIGNMENT_METHOD,
    BALANCE_SMALL_MAX,
    PARTITION_SEED,
    PARTITION_SHARES,
    POOL_MANIFEST_NAME,
    assign_partition,
    balanced_assign,
    load_partition_ids,
)
from analysis.workload.pool_build import _SCHEMA, PARQUET_WRITE_SETTINGS
from analysis.workload.provenance import WILDCHAT_REVISION, sha256_file
from analysis.workload.seal import (
    ACCEPTANCE_REPORT_SCHEMA,
    CAP_RULE,
    P1A_UNIT_CAP_FRACTION,
    SHARE_TOLERANCE,
    AcceptanceError,
    AcceptanceReport,
    check_acceptance,
    fixed_point_cap,
    pool_content_digest,
    seal_partitions,
)

NAMES = [n for n, _ in PARTITION_SHARES]
# Final review M1: seal_partitions now rejects any other source_revision, so the fixture uses the
# signed WildChat revision (was "rev-test-123", which the new validation refuses by design).
REVISION = WILDCHAT_REVISION
# The signed near-duplicate parameters, as literals (seal validates clusters-summary params).
SIGNED_PARAMS = {
    "k": 5,
    "num_bins": 128,
    "bands": 32,
    "rows": 4,
    "threshold": 0.8,
    "prefilter_agreement": 0.6,
}
CLEAN_COMMIT = "c0de" * 10


@pytest.fixture(autouse=True)
def _pin_pyarrow_to_installed(monkeypatch):
    monkeypatch.setattr("analysis.workload.provenance.PINNED_PYARROW", pa.__version__)


@pytest.fixture(autouse=True)
def _clean_code_state(monkeypatch):
    """Never consult the real checkout's git state: seal sees a fixed, clean commit."""
    monkeypatch.setattr(seal_mod, "code_state", lambda *a, **k: {"commit": CLEAN_COMMIT, "dirty": []})


def _write_pool(
    d: Path,
    rows: list[dict],
    *,
    summary: bool = True,
    name: str = "pool.parquet",
    summary_sha: str | None = None,
) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist(rows, schema=_SCHEMA)
    path = d / name
    pq.write_table(table, path, **PARQUET_WRITE_SETTINGS)
    if summary:
        (d / "pool-summary.json").write_text(
            json.dumps(
                {"source_revision": REVISION, "pool_sha256": summary_sha or sha256_file(path)}
            ),
            encoding="utf-8",
        )
    return path


def _row(uid: str, user: str | None = None, text: str | None = None, l_tokens: int = 10) -> dict:
    return {
        "unit_id": uid,
        "source": "wildchat",
        "user_key": user if user is not None else f"user-{uid}",
        "text": text if text is not None else f"text of {uid}",
        "language": "English",
        "redacted": False,
        "model": "m",
        "timestamp": "2024-01-01T00:00:00",
        "l_tokens": l_tokens,
    }


def _write_clusters(
    d: Path,
    pool_path: Path,
    mapping: dict[str, tuple[str, str]],
    *,
    pool_sha: str | None = None,
    clusters_sha: str | None = "auto",
) -> Path:
    """mapping: unit_id -> (cluster_id, partition_unit_id)."""
    rows = [
        {"unit_id": u, "cluster_id": c, "partition_unit_id": p}
        for u, (c, p) in sorted(mapping.items())
    ]
    path = d / "clusters.parquet"
    pq.write_table(pa.Table.from_pylist(rows, schema=_CLUSTER_SCHEMA), path, **PARQUET_WRITE_SETTINGS)
    summary = {
        "pool_sha256": pool_sha or sha256_file(pool_path),
        "params": dict(SIGNED_PARAMS),
    }
    if clusters_sha == "auto":
        summary["clusters_sha256"] = sha256_file(path)
    elif clusters_sha is not None:
        summary["clusters_sha256"] = clusters_sha
    (d / "clusters-summary.json").write_text(json.dumps(summary), encoding="utf-8")
    return path


def _singletons(n: int) -> list[dict]:
    return [_row(f"u{i:05d}") for i in range(n)]


def _identity_map(rows: list[dict]) -> dict[str, tuple[str, str]]:
    return {r["unit_id"]: (r["unit_id"], f"pu:{r['unit_id']}") for r in rows}


def _all_manifest_ids(out: Path) -> dict[str, list[str]]:
    return {n: sorted(load_partition_ids(out, n)) for n in NAMES}


# ---------- constants / check_acceptance ----------
# The R-a tests that lived here encoded the superseded 1 %-of-pool cap. They are rewritten to the B2
# rule (fixed-point cap c*, hybrid balanced assignment, A3 unit-cap guard) signed in
# docs/decisions/2026-11-10-paper1-partition-balance-amendment.md ("Ky B2"). Expected values below
# are computed by hand from that rule.


def test_constants() -> None:
    assert P1A_UNIT_CAP_FRACTION == 0.01
    assert SHARE_TOLERANCE == 0.02
    assert ACCEPTANCE_REPORT_SCHEMA == "pool-acceptance-v2"
    assert CAP_RULE == "fixed-point: c <= floor(0.01*0.40*kept(c))"
    assert not hasattr(seal_mod, "UNIT_CAP_FRACTION")  # R-a constant removed by B2


def _balanced_map(total: int) -> dict[str, str]:
    """total singleton partition units spread so realized shares are very close to target."""
    return {f"u{i}": f"pu{i}" for i in range(total)}


def _brute_cap(sizes: list[int]) -> int:
    best = 0
    for c in range(max(sizes, default=0) + 1):
        kept = sum(s for s in sizes if s <= c)
        if c * 250 <= kept:  # c <= floor(kept / 250)  <=>  250 c <= kept (integers)
            best = c
    return best


def test_fixed_point_cap_hand_example() -> None:
    # 1000 singletons + one unit of 5 + 100 units of 6.
    # c in 1..4: kept = 1000 -> floor(4.0) = 4 -> c = 4 holds.
    # c = 5: kept = 1005 -> floor(4.02) = 4 < 5 fails.
    # c = 6: kept = 1605 -> floor(6.42) = 6 -> holds; 6 = max size, so c* = 6 (not the first failure).
    sizes = [1] * 1000 + [5] + [6] * 100
    assert fixed_point_cap(sizes) == 6
    assert fixed_point_cap([1] * 1000 + [3, 4, 5, 10]) == 4


def test_fixed_point_cap_edge_cases() -> None:
    assert fixed_point_cap([]) == 0
    assert fixed_point_cap([1] * 249) == 0  # floor(249/250) = 0 < 1
    assert fixed_point_cap([1] * 250) == 1
    assert fixed_point_cap([1] * 1000 + [10**6]) == 4  # one giant
    assert fixed_point_cap([10**6]) == 0
    assert fixed_point_cap(iter([1] * 500)) == 1  # any iterable


def test_fixed_point_cap_equals_brute_force() -> None:
    rng = random.Random(20261111)
    cases: list[list[int]] = [[], [1] * 300, [1] * 2000 + [50_000]]
    while len(cases) < 200:
        n_single = rng.choice([0, 10, 250, 1000, 5000])
        n_heavy = rng.randint(0, 40)
        heavy = [min(20_000, int(rng.paretovariate(rng.uniform(0.8, 2.0)))) for _ in range(n_heavy)]
        cases.append([1] * n_single + heavy)
    for sizes in cases:
        assert fixed_point_cap(sizes) == _brute_cap(sizes), sizes[-40:]


def test_check_acceptance_no_exclusions_on_singletons() -> None:
    rep, kept, assignment = check_acceptance(_balanced_map(5000))
    assert isinstance(rep, AcceptanceReport)
    assert rep.total_units == 5000
    assert rep.cap_units == 1  # B2: all sizes are 1 and 1 <= floor(5000/250); c* is bounded by max size
    assert rep.cap_rule == CAP_RULE
    assert rep.assignment_method == ASSIGNMENT_METHOD
    assert rep.small_max == BALANCE_SMALL_MAX
    assert rep.excluded_partition_units == {}
    assert rep.excluded_prompt_units == 0
    assert kept == _balanced_map(5000)
    assert assignment == {pu: assign_partition(pu) for pu in kept.values()}  # all small: hash path
    assert rep.share_ok and rep.failures == []
    assert set(rep.realized_shares) == set(NAMES)
    assert sum(rep.realized_shares.values()) == pytest.approx(1.0)


def test_check_acceptance_excludes_over_cap_unit_only() -> None:
    # B2 edge: 4000 singletons + unit of 16 + unit of 17.
    # c = 16: kept = 4016 -> floor(16.064) = 16 holds; c = 17: kept = 4033 -> floor(16.132) = 16 fails.
    # c* = 16: the unit of exactly c* is KEPT, the unit of c* + 1 is excluded.
    m = _balanced_map(4000)
    for i in range(17):
        m[f"big{i}"] = "pu-big"
    for i in range(16):
        m[f"edge{i}"] = "pu-edge"
    rep, kept, assignment = check_acceptance(m)
    assert rep.total_units == 4033
    assert rep.cap_units == 16
    assert rep.excluded_partition_units == {"pu-big": 17}
    assert rep.excluded_prompt_units == 17
    assert "big0" not in kept and all(u in kept for u in (f"edge{i}" for i in range(16)))
    assert len(kept) == 4016
    assert "pu-big" not in assignment and "pu-edge" in assignment


def test_check_acceptance_cap_is_strictly_more_than() -> None:
    # B2: 500 singletons + a unit of 3. c = 2: kept = 500 -> floor(2.0) = 2 holds;
    # c = 3: kept = 503 -> floor(2.012) = 2 fails. c* = 2 and size 3 > 2 is excluded.
    m = {f"u{i}": f"pu{i}" for i in range(500)}
    m.update({"a": "pu-three", "b": "pu-three", "c": "pu-three"})
    rep, _, _ = check_acceptance(m)
    assert rep.cap_units == 2
    assert rep.excluded_partition_units == {"pu-three": 3}


def test_check_acceptance_share_failure_lists_each_bad_partition(monkeypatch) -> None:
    monkeypatch.setattr(seal_mod, "SHARE_TOLERANCE", 0.0001)
    rep, _, _ = check_acceptance(_balanced_map(5000))
    assert not rep.share_ok
    assert rep.failures and all(isinstance(f, str) for f in rep.failures)
    for f in rep.failures:
        assert any(n in f for n in NAMES)


def test_check_acceptance_empty_after_exclusion_fails() -> None:
    rep, kept, assignment = check_acceptance({"a": "pu", "b": "pu"})  # c* = 0 -> excluded
    assert rep.cap_units == 0
    assert kept == {} and assignment == {}
    assert not rep.share_ok and rep.failures


def test_check_acceptance_shares_match_assignment() -> None:
    m = _balanced_map(1000)
    rep, kept, assignment = check_acceptance(m)
    counts = dict.fromkeys(NAMES, 0)
    for pu in kept.values():
        counts[assignment[pu]] += 1
        assert assignment[pu] == assign_partition(pu)  # singletons are small units: hash path
    for n in NAMES:
        assert rep.realized_shares[n] == pytest.approx(counts[n] / len(kept))


def _heavy_tailed_map(seed: int = 2) -> dict[str, str]:
    """30,000 singleton units + 150 Pareto-sized units (101..3000 prompts)."""
    rng = random.Random(seed)
    m = {f"s{i}": f"pu-s{i}" for i in range(30_000)}
    for j in range(150):
        size = min(3000, int(101 * rng.paretovariate(1.1)))
        m.update({f"L{j}-{k}": f"pu-L{j}" for k in range(size)})
    return m


def test_check_acceptance_excluded_set_is_units_above_cap() -> None:
    m = _heavy_tailed_map()
    sizes = Counter(m.values())
    rep, kept, assignment = check_acceptance(m)
    c_star = fixed_point_cap(sizes.values())
    assert rep.cap_units == c_star
    assert c_star > BALANCE_SMALL_MAX  # the fixture exercises the balanced (large-unit) path
    assert rep.excluded_partition_units == {pu: s for pu, s in sorted(sizes.items()) if s > c_star}
    assert rep.excluded_prompt_units == sum(s for s in sizes.values() if s > c_star)
    assert set(kept.values()) == {pu for pu, s in sizes.items() if s <= c_star}
    assert kept == {u: pu for u, pu in m.items() if sizes[pu] <= c_star}
    kept_sizes = {pu: s for pu, s in sizes.items() if s <= c_star}
    assert assignment == balanced_assign(kept_sizes)


def test_check_acceptance_b2_passes_where_r_a_plus_hash_fails() -> None:
    m = _heavy_tailed_map()
    sizes = Counter(m.values())
    # Superseded R-a + hash path on the same fixture: 1 %-of-pool cap, whole-unit hash assignment.
    r_a_cap = len(m) // 100
    r_a_kept = {pu: s for pu, s in sizes.items() if s <= r_a_cap}
    r_a_total = sum(r_a_kept.values())
    r_a_counts = dict.fromkeys(NAMES, 0)
    for pu, s in r_a_kept.items():
        r_a_counts[assign_partition(pu)] += s
    r_a_fails = [n for n, t in PARTITION_SHARES if abs(r_a_counts[n] / r_a_total - t) > SHARE_TOLERANCE]
    assert r_a_fails, "fixture must make the superseded R-a + hash path fail A2"
    rep, _, _ = check_acceptance(m)
    # A2 (shares) passes under B2. A3 is a separate check; on this fixture it fires, see the next test.
    assert [f for f in rep.failures if not f.startswith("A3:")] == [], rep.failures
    for name, target in PARTITION_SHARES:
        assert abs(rep.realized_shares[name] - target) <= SHARE_TOLERANCE


def test_a3_guard_fires_after_b2_when_p1a_lands_below_target() -> None:
    # Documents a property of the signed B2 rule, not a tuned outcome: c* <= floor(0.004 * kept(c*)),
    # but A3 caps units at floor(0.01 * REALIZED P1A count). When balancing leaves P1A even slightly
    # below 40 % (here 14,096 < 0.40 * 35,299 = 14,119.6), the A3 cap drops to c* - 1 and any P1A
    # unit of size c* fails A3. The amendment's "A3 holds by construction" is therefore approximate;
    # reported to the researcher (Category B), rule left as signed.
    m = _heavy_tailed_map()
    rep, kept, assignment = check_acceptance(m)
    sizes = Counter(kept.values())
    p1a_count = sum(n for pu, n in sizes.items() if assignment[pu] == "P1A")
    assert rep.cap_units == 141 and len(kept) == 35_299 and p1a_count == 14_096
    assert p1a_count * 10 < 4 * len(kept)  # P1A below its 40 % target
    assert sorted((n for pu, n in sizes.items() if assignment[pu] == "P1A"), reverse=True)[:2] == [141, 141]
    assert rep.failures == [
        (
            "A3: 2 partition unit(s) assigned to P1A exceed the unit cap 140 "
            "= floor(0.01 * 14096 realized P1A prompt units)"
        )
    ]
    assert not rep.share_ok


def _a3_violation_map() -> dict[str, str]:
    """996 singletons ("x{i}") + one unit of 4 ("pu-heavy0"); c* = floor(1000/250) = 4 keeps it.

    All units are small (hash path). P1A realizes 392 prompts (share 0.392, A2 passes), so the
    A3 cap is floor(0.01 * 392) = 3 and the P1A unit of 4 exceeds it. A3 is not automatic when
    P1A falls below its target share.
    """
    m = {f"x{i}": f"x{i}" for i in range(996)}
    m.update({f"h{k}": "pu-heavy0" for k in range(4)})
    return m


def test_check_acceptance_a3_guard_triggers() -> None:
    m = _a3_violation_map()
    assert assign_partition("pu-heavy0") == "P1A"  # precondition of the constructed case
    rep, kept, assignment = check_acceptance(m)
    assert rep.cap_units == 4 and rep.excluded_partition_units == {} and len(kept) == 1000
    assert assignment["pu-heavy0"] == "P1A"
    p1a_count = sum(1 for pu in kept.values() if assignment[pu] == "P1A")
    assert p1a_count == 392
    assert rep.realized_shares["P1A"] == pytest.approx(0.392)
    assert not rep.share_ok
    assert len(rep.failures) == 1, rep.failures  # A2 passes; only the A3 guard fails
    assert rep.failures == [
        (
            "A3: 1 partition unit(s) assigned to P1A exceed the unit cap 3 "
            "= floor(0.01 * 392 realized P1A prompt units)"
        )
    ]


def test_check_acceptance_a3_guard_counts_units(monkeypatch) -> None:
    # Constructed case: c* pinned to max size (nothing excluded) and every unit forced into P1A.
    # P1A then holds 3450 prompts, A3 cap = floor(0.01 * 3450) = 34, and all 3 units of 150 exceed it.
    m = _balanced_map(3000)
    for j in range(3):
        m.update({f"g{j}-{k}": f"pu-g{j}" for k in range(150)})
    monkeypatch.setattr(seal_mod, "fixed_point_cap", lambda sizes: max(sizes))
    monkeypatch.setattr(seal_mod, "balanced_assign", lambda sizes, **_: dict.fromkeys(sizes, "P1A"))
    rep, _, _ = check_acceptance(m)
    a3 = [f for f in rep.failures if f.startswith("A3:")]
    assert a3 == [
        (
            "A3: 3 partition unit(s) assigned to P1A exceed the unit cap 34 "
            "= floor(0.01 * 3450 realized P1A prompt units)"
        )
    ]
    assert not rep.share_ok


# ---------- pool_content_digest ----------


def test_digest_matches_spec_and_ignores_l_tokens(tmp_path: Path) -> None:
    rows = [_row("b", text="beta"), _row("a", text="alpha ü"), _row("c", text="gamma")]
    p1 = _write_pool(tmp_path / "x", rows)
    expected = hashlib.sha256()
    for uid, text in (("a", "alpha ü"), ("b", "beta"), ("c", "gamma")):
        ub, tb = uid.encode(), text.encode("utf-8")
        expected.update(len(ub).to_bytes(8, "big") + ub + len(tb).to_bytes(8, "big") + tb)
    assert pool_content_digest(p1) == expected.hexdigest()
    rows2 = [dict(r, l_tokens=999) for r in rows]
    p2 = _write_pool(tmp_path / "y", rows2)
    assert sha256_file(p1) != sha256_file(p2)
    assert pool_content_digest(p1) == pool_content_digest(p2)
    rows3 = [dict(r) for r in rows]
    rows3[0]["text"] = "betA"
    p3 = _write_pool(tmp_path / "z", rows3)
    assert pool_content_digest(p3) != pool_content_digest(p1)


# ---------- seal_partitions ----------


def test_seal_happy_path_with_real_build_clusters(tmp_path: Path) -> None:
    rng = random.Random(11)
    vocab = ["".join(rng.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(7)) for _ in range(3000)]
    rows = [
        _row(f"u{i:05d}", text=" ".join(rng.choice(vocab) for _ in range(25))) for i in range(5000)
    ]
    pool = _write_pool(tmp_path / "pool", rows)
    summary = build_clusters(pool, tmp_path / "pool")
    out = tmp_path / "sealed"
    rep = seal_partitions(pool, tmp_path / "pool" / "clusters.parquet", out)
    assert rep.share_ok and rep.excluded_partition_units == {}
    assert (out / "acceptance-report.json").exists()
    assert json.loads((out / "excluded-units.json").read_text()) == {
        "schema_version": "pool-excluded-v1",
        "unit_ids": [],
    }
    ids = _all_manifest_ids(out)
    assert sum(len(v) for v in ids.values()) == 5000
    manifest = json.loads((out / POOL_MANIFEST_NAME).read_text())
    assert manifest["pool_sha256"] == sha256_file(pool)
    assert manifest["pool_content_digest"] == pool_content_digest(pool)
    assert manifest["clusters_sha256"] == sha256_file(tmp_path / "pool" / "clusters.parquet")
    assert manifest["near_dup_params"] == summary["params"]
    assert manifest["source_revision"] == REVISION
    assert manifest["pyarrow_version"] == pa.__version__
    # B2 (docs/decisions/2026-11-10-paper1-partition-balance-amendment.md) replaces the R-a block.
    assert manifest["acceptance"] == _expected_acceptance(cap_units=1, excluded=0)
    report = json.loads((out / "acceptance-report.json").read_text())
    assert report["total_units"] == 5000 and report["share_ok"] is True
    assert report["schema_version"] == "pool-acceptance-v2"


def _expected_acceptance(*, cap_units: int, excluded: int) -> dict:
    return {
        "remedy": "B2",
        "cap_rule": "fixed-point: c <= floor(0.01*0.40*kept(c))",
        "cap_units": cap_units,
        "p1a_unit_cap_fraction": 0.01,
        "share_tolerance": 0.02,
        "excluded_prompt_units": excluded,
        "assignment": {"method": "hybrid-balanced-v1", "small_max": 100, "seed": PARTITION_SEED},
    }


def test_seal_excludes_giant_unit(tmp_path: Path) -> None:
    rows = _singletons(5000) + [_row(f"big{i:03d}", user="botnet") for i in range(200)]
    pool = _write_pool(tmp_path / "pool", rows)
    mapping = _identity_map(rows)
    for r in rows[5000:]:
        mapping[r["unit_id"]] = ("template", "pu:giant")
    clusters = _write_clusters(tmp_path / "pool", pool, mapping)
    out = tmp_path / "sealed"
    rep = seal_partitions(pool, clusters, out)
    assert rep.excluded_partition_units == {"pu:giant": 200}
    assert rep.excluded_prompt_units == 200
    # B2: kept(c) = 5000 for c < 200 -> c* = floor(5000/250) = 20 (R-a gave 52); 200 > 20 is excluded.
    assert rep.total_units == 5200 and rep.cap_units == 20
    excluded = json.loads((out / "excluded-units.json").read_text())
    assert excluded["unit_ids"] == sorted(f"big{i:03d}" for i in range(200))
    ids = _all_manifest_ids(out)
    members = {u for v in ids.values() for u in v}
    assert len(members) == 5000 and not members & set(excluded["unit_ids"])
    manifest = json.loads((out / POOL_MANIFEST_NAME).read_text())
    assert manifest["acceptance"]["excluded_prompt_units"] == 200
    assert manifest["acceptance"] == _expected_acceptance(cap_units=20, excluded=200)
    report = json.loads((out / "acceptance-report.json").read_text())
    assert report["excluded_partition_units"] == {"pu:giant": 200}
    assert report["excluded_prompt_units"] == 200
    assert report["cap_units"] == 20 and report["schema_version"] == "pool-acceptance-v2"


def test_seal_balanced_end_to_end(tmp_path: Path) -> None:
    # 26,000 singletons + units of 101, 102 and 150 prompts (one user each).
    # c in [102, 149]: kept = 26,203 -> floor(104.8) = 104 -> c* = 104; c = 150: kept 26,353 -> 105 < 150.
    # So 101 and 102 are kept and go through the balanced (large-unit) path; 150 is excluded.
    rows = _singletons(26_000)
    groups = {"pu:L101": 101, "pu:L102": 102, "pu:L150": 150}
    for pu, size in groups.items():
        rows += [_row(f"{pu[3:]}-{k:03d}", user=f"user-{pu}") for k in range(size)]
    pool = _write_pool(tmp_path / "pool", rows)
    mapping = _identity_map(rows)
    for r in rows[26_000:]:
        mapping[r["unit_id"]] = (r["unit_id"], r["user_key"][5:])
    clusters = _write_clusters(tmp_path / "pool", pool, mapping)
    out = tmp_path / "sealed"
    rep = seal_partitions(pool, clusters, out)
    pu_of = {u: pu for u, (_, pu) in mapping.items()}
    expected_rep, kept, assignment = check_acceptance(pu_of)
    assert rep == expected_rep
    assert rep.cap_units == 104 and rep.excluded_partition_units == {"pu:L150": 150}
    assert rep.share_ok and rep.failures == []
    assert set(assignment) == set(kept.values()) and {"pu:L101", "pu:L102"} <= set(assignment)
    ids = _all_manifest_ids(out)
    for name in NAMES:
        assert ids[name] == sorted(u for u, pu in kept.items() if assignment[pu] == name)
    manifest = json.loads((out / POOL_MANIFEST_NAME).read_text())
    assert manifest["acceptance"] == _expected_acceptance(cap_units=104, excluded=150)
    assert manifest["prompt_unit_counts"] == {n: len(ids[n]) for n in NAMES}
    report = json.loads((out / "acceptance-report.json").read_text())
    assert report["schema_version"] == ACCEPTANCE_REPORT_SCHEMA == "pool-acceptance-v2"
    assert report["cap_units"] == 104
    assert report["cap_rule"] == CAP_RULE
    assert report["assignment_method"] == ASSIGNMENT_METHOD
    assert report["small_max"] == BALANCE_SMALL_MAX
    excluded = json.loads((out / "excluded-units.json").read_text())
    assert excluded["unit_ids"] == sorted(f"L150-{k:03d}" for k in range(150))


def test_seal_a3_failure_writes_reports_but_no_manifests(tmp_path: Path) -> None:
    m = _a3_violation_map()
    rows = [_row(u, user=f"user-{pu}") for u, pu in sorted(m.items())]
    pool = _write_pool(tmp_path / "pool", rows)
    clusters = _write_clusters(tmp_path / "pool", pool, {u: (u, pu) for u, pu in m.items()})
    out = tmp_path / "sealed"
    with pytest.raises(AcceptanceError, match="A3"):
        seal_partitions(pool, clusters, out)
    assert sorted(p.name for p in out.iterdir()) == ["acceptance-report.json", "excluded-units.json"]
    report = json.loads((out / "acceptance-report.json").read_text())
    assert report["share_ok"] is False and report["failures"][0].startswith("A3: 1 ")


def test_seal_share_failure_writes_reports_but_no_manifests(tmp_path: Path, monkeypatch) -> None:
    rows = _singletons(5000)
    pool = _write_pool(tmp_path / "pool", rows)
    clusters = _write_clusters(tmp_path / "pool", pool, _identity_map(rows))
    monkeypatch.setattr(seal_mod, "SHARE_TOLERANCE", 0.0001)
    out = tmp_path / "sealed"
    with pytest.raises(AcceptanceError) as ei:
        seal_partitions(pool, clusters, out)
    assert isinstance(ei.value, ValueError)
    assert sorted(p.name for p in out.iterdir()) == ["acceptance-report.json", "excluded-units.json"]
    report = json.loads((out / "acceptance-report.json").read_text())
    assert report["share_ok"] is False and report["failures"]


def test_seal_pool_sha_mismatch(tmp_path: Path) -> None:
    rows = _singletons(300)
    pool = _write_pool(tmp_path / "pool", rows)
    clusters = _write_clusters(tmp_path / "pool", pool, _identity_map(rows), pool_sha="0" * 64)
    out = tmp_path / "sealed"
    with pytest.raises(ValueError, match="pool_sha256"):
        seal_partitions(pool, clusters, out)
    assert not out.exists() or not any(out.iterdir())


def test_seal_unit_id_set_mismatch(tmp_path: Path) -> None:
    rows = _singletons(300)
    pool = _write_pool(tmp_path / "pool", rows)
    mapping = _identity_map(rows)
    del mapping["u00007"]
    mapping["ghost"] = ("ghost", "pu:ghost")
    clusters = _write_clusters(tmp_path / "pool", pool, mapping)
    out = tmp_path / "sealed"
    with pytest.raises(ValueError, match="unit_id"):
        seal_partitions(pool, clusters, out)
    assert not out.exists() or not any(out.iterdir())


def test_seal_user_key_split_across_partition_units(tmp_path: Path) -> None:
    rows = _singletons(300)
    rows[1]["user_key"] = rows[0]["user_key"]
    pool = _write_pool(tmp_path / "pool", rows)
    clusters = _write_clusters(tmp_path / "pool", pool, _identity_map(rows))
    out = tmp_path / "sealed"
    with pytest.raises(ValueError, match=r"1 user_key"):
        seal_partitions(pool, clusters, out)
    assert not out.exists() or not any(out.iterdir())


def test_seal_cluster_id_split_across_partition_units(tmp_path: Path) -> None:
    rows = _singletons(300)
    pool = _write_pool(tmp_path / "pool", rows)
    mapping = _identity_map(rows)
    mapping["u00001"] = ("u00000", "pu:u00001")  # same cluster_id, different partition unit
    clusters = _write_clusters(tmp_path / "pool", pool, mapping)
    out = tmp_path / "sealed"
    with pytest.raises(ValueError, match=r"1 cluster_id"):
        seal_partitions(pool, clusters, out)
    assert not out.exists() or not any(out.iterdir())


def test_seal_refuses_non_empty_out_dir(tmp_path: Path) -> None:
    rows = _singletons(300)
    pool = _write_pool(tmp_path / "pool", rows)
    clusters = _write_clusters(tmp_path / "pool", pool, _identity_map(rows))
    out = tmp_path / "sealed"
    out.mkdir()
    (out / "stray.txt").write_text("x")
    with pytest.raises(FileExistsError):
        seal_partitions(pool, clusters, out)
    assert [p.name for p in out.iterdir()] == ["stray.txt"]


def test_seal_requires_pinned_pyarrow(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("analysis.workload.provenance.PINNED_PYARROW", "0.0.0")
    rows = _singletons(300)
    pool = _write_pool(tmp_path / "pool", rows)
    clusters = _write_clusters(tmp_path / "pool", pool, _identity_map(rows))
    with pytest.raises(RuntimeError, match="pyarrow"):
        seal_partitions(pool, clusters, tmp_path / "sealed")


def test_digest_framing_is_injective(tmp_path: Path) -> None:
    p1 = _write_pool(tmp_path / "x", [_row("a", text="x\nb\x00y")])
    p2 = _write_pool(tmp_path / "y", [_row("a", text="x"), _row("b", text="y")])
    assert pool_content_digest(p1) != pool_content_digest(p2)


# ---------- sibling summaries are verified against the files ----------


def _expect_empty(out: Path) -> None:
    assert not out.exists() or not any(out.iterdir())


def test_seal_clusters_sha_mismatch(tmp_path: Path) -> None:
    rows = _singletons(300)
    pool = _write_pool(tmp_path / "pool", rows)
    clusters = _write_clusters(tmp_path / "pool", pool, _identity_map(rows), clusters_sha="0" * 64)
    with pytest.raises(ValueError, match="clusters_sha256"):
        seal_partitions(pool, clusters, tmp_path / "sealed")
    _expect_empty(tmp_path / "sealed")


def test_seal_clusters_summary_missing_clusters_sha(tmp_path: Path) -> None:
    rows = _singletons(300)
    pool = _write_pool(tmp_path / "pool", rows)
    clusters = _write_clusters(tmp_path / "pool", pool, _identity_map(rows), clusters_sha=None)
    with pytest.raises(ValueError, match="clusters_sha256"):
        seal_partitions(pool, clusters, tmp_path / "sealed")
    _expect_empty(tmp_path / "sealed")


def test_seal_pool_summary_sha_mismatch(tmp_path: Path) -> None:
    rows = _singletons(300)
    pool = _write_pool(tmp_path / "pool", rows, summary_sha="0" * 64)
    clusters = _write_clusters(tmp_path / "pool", pool, _identity_map(rows))
    with pytest.raises(ValueError, match="pool-summary"):
        seal_partitions(pool, clusters, tmp_path / "sealed")
    _expect_empty(tmp_path / "sealed")


def test_seal_pool_summary_missing_pool_sha(tmp_path: Path) -> None:
    rows = _singletons(300)
    pool = _write_pool(tmp_path / "pool", rows)
    (tmp_path / "pool" / "pool-summary.json").write_text(json.dumps({"source_revision": REVISION}))
    clusters = _write_clusters(tmp_path / "pool", pool, _identity_map(rows))
    with pytest.raises(ValueError, match="pool-summary"):
        seal_partitions(pool, clusters, tmp_path / "sealed")
    _expect_empty(tmp_path / "sealed")


# ---------- code provenance guard (final review I1) ----------


def _small_inputs(tmp_path: Path) -> tuple[Path, Path]:
    rows = _singletons(5000)
    pool = _write_pool(tmp_path / "pool", rows)
    return pool, _write_clusters(tmp_path / "pool", pool, _identity_map(rows))


def test_seal_refuses_dirty_code_state(tmp_path: Path, monkeypatch) -> None:
    pool, clusters = _small_inputs(tmp_path)
    dirty = {"commit": CLEAN_COMMIT, "dirty": ["?? analysis/workload/seal.py", " M analysis/workload/x.py"]}
    monkeypatch.setattr(seal_mod, "code_state", lambda *a, **k: dirty)
    out = tmp_path / "sealed"
    out.mkdir()
    with pytest.raises(RuntimeError, match=r"\b2 dirty"):
        seal_partitions(pool, clusters, out)
    assert list(out.iterdir()) == []


def test_seal_checks_code_state_before_anything_else(tmp_path: Path, monkeypatch) -> None:
    # Called right after the pyarrow pin: a dirty tree wins over a non-empty out_dir.
    pool, clusters = _small_inputs(tmp_path)
    monkeypatch.setattr(seal_mod, "code_state", lambda *a, **k: {"commit": "x", "dirty": ["?? a"]})
    out = tmp_path / "sealed"
    out.mkdir()
    (out / "stray.txt").write_text("x")
    with pytest.raises(RuntimeError, match="dirty"):
        seal_partitions(pool, clusters, out)
    assert [p.name for p in out.iterdir()] == ["stray.txt"]


def test_seal_default_repo_root_is_project_root(tmp_path: Path, monkeypatch) -> None:
    calls: list[tuple] = []

    def fake(*args, **kwargs):
        calls.append((args, kwargs))
        return {"commit": CLEAN_COMMIT, "dirty": []}

    monkeypatch.setattr(seal_mod, "code_state", fake)
    pool, clusters = _small_inputs(tmp_path)
    seal_partitions(pool, clusters, tmp_path / "a")
    seal_partitions(pool, clusters, tmp_path / "b", repo_root=tmp_path / "elsewhere")
    project_root = Path(seal_mod.__file__).resolve().parents[2]
    assert (project_root / "analysis" / "workload" / "seal.py").is_file()
    assert [c[0][0] for c in calls] == [project_root, tmp_path / "elsewhere"]
    assert all(len(c[0]) == 1 and not c[1] for c in calls)  # default paths: analysis/workload


def test_seal_records_code_commit(tmp_path: Path) -> None:
    pool, clusters = _small_inputs(tmp_path)
    out = tmp_path / "sealed"
    seal_partitions(pool, clusters, out)
    manifest = json.loads((out / POOL_MANIFEST_NAME).read_text())
    assert manifest["code_commit"] == CLEAN_COMMIT


def test_seal_code_commit_does_not_change_other_outputs(tmp_path: Path, monkeypatch) -> None:
    # Only pool-manifest.json depends on the commit; partitions and both reports do not.
    pool, clusters = _small_inputs(tmp_path)
    seal_partitions(pool, clusters, tmp_path / "a")
    monkeypatch.setattr(seal_mod, "code_state", lambda *a, **k: {"commit": "f" * 40, "dirty": []})
    seal_partitions(pool, clusters, tmp_path / "b")
    names = sorted(p.name for p in (tmp_path / "a").iterdir())
    assert names == sorted(p.name for p in (tmp_path / "b").iterdir())
    for name in names:
        same = (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()
        assert same is (name != POOL_MANIFEST_NAME), name


# ---------- summary metadata validated before the first write (final review M1) ----------


def _clusters_with_params(tmp_path: Path, params) -> tuple[Path, Path]:
    pool, clusters = _small_inputs(tmp_path)
    summary_path = clusters.parent / "clusters-summary.json"
    summary = json.loads(summary_path.read_text())
    if params is None:
        del summary["params"]
    else:
        summary["params"] = params
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    return pool, clusters


@pytest.mark.parametrize(
    "params",
    [
        None,
        {"k": 5, "threshold": 0.8, "bands": 32, "rows": 4},  # the old partial fixture: incomplete
        {**SIGNED_PARAMS, "threshold": 0.7},
        {**SIGNED_PARAMS, "prefilter_agreement": 0.5},
        {**SIGNED_PARAMS, "k": 5.0},  # exact JSON values: 5.0 is not the signed integer 5
        {**SIGNED_PARAMS, "extra": 1},
    ],
)
def test_seal_rejects_unsigned_near_dup_params(tmp_path: Path, params) -> None:
    pool, clusters = _clusters_with_params(tmp_path, params)
    out = tmp_path / "sealed"
    with pytest.raises(ValueError, match="params"):
        seal_partitions(pool, clusters, out)
    _expect_empty(out)


@pytest.mark.parametrize("revision", [None, "rev-test-123", WILDCHAT_REVISION.upper()])
def test_seal_rejects_wrong_source_revision(tmp_path: Path, revision) -> None:
    pool, clusters = _small_inputs(tmp_path)
    summary_path = pool.parent / "pool-summary.json"
    summary = json.loads(summary_path.read_text())
    if revision is None:
        del summary["source_revision"]
    else:
        summary["source_revision"] = revision
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    out = tmp_path / "sealed"
    with pytest.raises(ValueError, match="source_revision"):
        seal_partitions(pool, clusters, out)
    _expect_empty(out)
