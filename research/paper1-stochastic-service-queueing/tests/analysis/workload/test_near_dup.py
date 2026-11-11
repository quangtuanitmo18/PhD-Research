from __future__ import annotations

import hashlib
import json
import random
import time

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from analysis.workload.near_dup import (
    NEAR_DUP_PARAMS,
    PREFILTER_AGREEMENT,
    STATS,
    _shingle_hashes,
    _signature_from_hashes,
    build_clusters,
    cluster_size_report,
    minhash_signature,
    near_duplicate_clusters,
    partition_units,
    shingles,
)
from analysis.workload.pool_build import _SCHEMA, PARQUET_WRITE_SETTINGS
from analysis.workload.provenance import PINNED_PYARROW, sha256_file
from analysis.workload.records import PromptRecord
from analysis.workload.text_norm import normalize_text


@pytest.fixture(autouse=True)
def _pin_pyarrow_to_installed(monkeypatch, request):
    """.venv has pyarrow 25.x; the real pin is exercised only by the *_real_pin test."""
    if "real_pin" not in request.node.name:
        monkeypatch.setattr("analysis.workload.provenance.PINNED_PYARROW", pa.__version__)


_RNG = random.Random(7)
_VOCAB = [
    "".join(_RNG.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(_RNG.randint(4, 9)))
    for _ in range(400)
]
_WORDS = _VOCAB[:60]


def _mutate(n_changed: int) -> str:
    words = list(_WORDS)
    for i in range(n_changed):
        words[i * 5] = _VOCAB[100 + i]
    return " ".join(words)


BASE = " ".join(_WORDS)
OTHER = " ".join(_VOCAB[200:260])


def _jaccard(a: str, b: str) -> float:
    sa, sb = shingles(a), shingles(b)
    return len(sa & sb) / len(sa | sb)


def _rec(uid: str, text: str, user: str | None = None) -> PromptRecord:
    return PromptRecord(
        unit_id=uid,
        source="wildchat",
        user_key=user if user is not None else f"user-{uid}",
        text=text,
        language="English",
        redacted=False,
        model="m",
        timestamp="2024-01-01T00:00:00",
        l_tokens=10,
    )


def test_short_text_has_one_shingle() -> None:
    assert shingles("hi") == frozenset({"hi"})


def test_shingles_are_normalized_char_kgrams() -> None:
    assert shingles("  ABCDEF ") == frozenset({"abcde", "bcdef"})


def test_signature_length_and_determinism() -> None:
    sig = minhash_signature(shingles(BASE))
    assert len(sig) == 128
    assert sig == minhash_signature(shingles(BASE))
    assert all(isinstance(v, int) for v in sig)


def test_signature_densifies_single_shingle() -> None:
    sig = minhash_signature(frozenset({"hi"}))
    assert len(sig) == 128 and len(set(sig)) == 1


def test_known_near_duplicates_cluster() -> None:
    near = _mutate(2)
    assert _jaccard(BASE, near) >= 0.80
    out = near_duplicate_clusters([_rec("a", BASE), _rec("b", near), _rec("c", OTHER)])
    assert out["a"] == out["b"] == "a"
    assert out["c"] == "c"
    assert set(out) == {"a", "b", "c"}


def test_below_threshold_not_merged() -> None:
    far = _mutate(7)
    assert 0.65 < _jaccard(BASE, far) < 0.80
    out = near_duplicate_clusters([_rec("a", BASE), _rec("b", far)])
    assert out["a"] != out["b"]


def test_cluster_id_is_smallest_unit_id() -> None:
    out = near_duplicate_clusters([_rec("z", BASE), _rec("m", _mutate(1)), _rec("q", _mutate(2))])
    assert set(out.values()) == {"m"}


def test_exact_duplicates_rejected() -> None:
    with pytest.raises(ValueError, match="run dedupe_exact first"):
        near_duplicate_clusters([_rec("a", BASE), _rec("b", "  " + BASE.upper())])


def test_identical_texts_rejected_fast_before_pairwise_work() -> None:
    recs = [_rec(f"u{i:05d}", BASE) for i in range(10_000)]
    t0 = time.perf_counter()
    with pytest.raises(ValueError, match="run dedupe_exact first"):
        near_duplicate_clusters(recs)
    assert time.perf_counter() - t0 < 5.0


def test_many_near_duplicates_cluster_with_linear_exact_work() -> None:
    m = 3000
    recs = [_rec(f"u{i:05d}", f"{BASE} ref{i:05d}") for i in range(m)]
    t0 = time.perf_counter()
    out = near_duplicate_clusters(recs)
    assert time.perf_counter() - t0 < 20.0
    assert set(out.values()) == {"u00000"}
    assert 0 < STATS.exact_jaccard < 10 * m
    assert STATS.max_bucket_size >= 2 and STATS.unions == m - 1


def test_prefilter_bounds_exact_work_for_colliding_dissimilar_docs() -> None:
    rng = random.Random(11)
    common = " ".join(_VOCAB[:50])
    m = 800
    recs = []
    for i in range(m):
        uniq = "".join(rng.choice("abcdefghijklmnopqrstuvwxyz ") for _ in range(160))
        recs.append(_rec(f"u{i:05d}", f"{common} {uniq}"))
    # Jaccard between any two is roughly 0.5: they collide in many LSH buckets.
    assert 0.35 < _jaccard(recs[0].text, recs[1].text) < 0.65
    out = near_duplicate_clusters(recs)
    assert len(set(out.values())) == m
    assert STATS.prefilter_rejected > 0
    assert STATS.signature_compares >= STATS.prefilter_rejected
    assert STATS.exact_jaccard < 0.05 * m * (m - 1) / 2


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_order_independent(seed: int) -> None:
    recs = [
        _rec("a", BASE, "u1"),
        _rec("b", _mutate(2), "u2"),
        _rec("c", OTHER, "u2"),
        _rec("d", " ".join(_VOCAB[300:360]), "u3"),
        _rec("e", _mutate(1), "u4"),
        _rec("f", " ".join(_VOCAB[340:400]), "u5"),
    ]
    base_c = near_duplicate_clusters(recs)
    base_p = partition_units(recs, base_c)
    shuffled = list(recs)
    random.Random(seed).shuffle(shuffled)
    c = near_duplicate_clusters(shuffled)
    assert c == base_c
    assert partition_units(shuffled, c) == base_p


def test_parameter_validation() -> None:
    recs = [_rec("a", BASE)]
    with pytest.raises(ValueError):
        near_duplicate_clusters(recs, bands=30, rows=4)
    with pytest.raises(ValueError):
        near_duplicate_clusters(recs, threshold=0.0)
    with pytest.raises(ValueError):
        near_duplicate_clusters(recs, threshold=1.5)


def test_transitive_merge_user_and_cluster() -> None:
    p1, p2, p3 = BASE, _mutate(2), OTHER
    recs = [
        _rec("p1", p1, "u1"),
        _rec("p2", p2, "u2"),
        _rec("p3", p3, "u2"),
        _rec("p4", " ".join(_VOCAB[300:360]), "u3"),
    ]
    clusters = near_duplicate_clusters(recs)
    pu = partition_units(recs, clusters)
    assert set(pu) == {"p1", "p2", "p3", "p4"}
    assert pu["p1"] == pu["p2"] == pu["p3"]
    assert pu["p4"] != pu["p1"]
    assert pu["p1"].startswith("pu:") and len(pu["p1"]) == 3 + 16


def test_partition_units_singletons_present_and_stable_ids() -> None:
    recs = [_rec("a", BASE), _rec("b", OTHER)]
    pu = partition_units(recs, near_duplicate_clusters(recs))
    assert pu["a"] != pu["b"]
    assert pu == partition_units(list(reversed(recs)), near_duplicate_clusters(recs))


def test_deterministic() -> None:
    recs = [_rec("a", BASE), _rec("b", _mutate(2)), _rec("c", OTHER)]
    assert near_duplicate_clusters(recs) == near_duplicate_clusters(recs)
    c = near_duplicate_clusters(recs)
    assert partition_units(recs, c) == partition_units(recs, c)


def test_cluster_size_report() -> None:
    assert cluster_size_report({"a": "x", "b": "x", "c": "y"}) == {2: 1, 1: 1}


def _write_pool(path, recs) -> None:
    rows = [
        {
            "unit_id": r.unit_id,
            "source": r.source,
            "user_key": r.user_key,
            "text": r.text,
            "language": r.language,
            "redacted": r.redacted,
            "model": r.model,
            "timestamp": r.timestamp,
            "l_tokens": r.l_tokens,
        }
        for r in recs
    ]
    pq.write_table(pa.Table.from_pylist(rows, schema=_SCHEMA), path, **PARQUET_WRITE_SETTINGS)


def test_build_clusters_roundtrip_and_refuses_existing(tmp_path) -> None:
    recs = [_rec("a", BASE, "u1"), _rec("b", _mutate(2), "u2"), _rec("c", OTHER, "u3")]
    pool = tmp_path / "pool.parquet"
    _write_pool(pool, recs)
    out = tmp_path / "out"
    summary = build_clusters(pool, out)
    table = pq.read_table(out / "clusters.parquet")
    assert table.column_names == ["unit_id", "cluster_id", "partition_unit_id"]
    assert table.column("unit_id").to_pylist() == ["a", "b", "c"]
    cl = table.column("cluster_id").to_pylist()
    assert cl[0] == cl[1] == "a" and cl[2] == "c"
    report = json.loads((out / "clusters-summary.json").read_text())
    assert report["n_units"] == 3 and report["n_clusters"] == 2
    assert report["cluster_size_report"] == {"1": 1, "2": 1}
    assert summary["n_partition_units"] == 2
    for key in (
        "exact_jaccard",
        "prefilter_rejected",
        "signature_compares",
        "max_bucket_size",
        "unions",
    ):
        assert isinstance(report["stats"][key], int)
    assert report["stats"]["unions"] == 1 and report["stats"]["exact_jaccard"] >= 1
    with pytest.raises(FileExistsError):
        build_clusters(pool, out)
    assert not list(out.glob("*.tmp"))


def test_build_clusters_bytes_deterministic(tmp_path) -> None:
    recs = [_rec("a", BASE, "u1"), _rec("b", _mutate(2), "u2"), _rec("c", OTHER, "u3")]
    pool = tmp_path / "pool.parquet"
    _write_pool(pool, recs)
    build_clusters(pool, tmp_path / "o1")
    build_clusters(pool, tmp_path / "o2")
    assert (tmp_path / "o1/clusters.parquet").read_bytes() == (
        tmp_path / "o2/clusters.parquet"
    ).read_bytes()


def test_build_clusters_summary_provenance(tmp_path) -> None:
    recs = [_rec("a", BASE, "u1"), _rec("b", _mutate(2), "u2"), _rec("c", OTHER, "u3")]
    pool = tmp_path / "pool.parquet"
    _write_pool(pool, recs)
    summary = build_clusters(pool, tmp_path / "out")
    on_disk = json.loads((tmp_path / "out" / "clusters-summary.json").read_text())
    for rep in (summary, on_disk):
        assert rep["pool_sha256"] == sha256_file(pool)
        assert rep["pyarrow_version"] == pa.__version__
        assert rep["params"] == {
            "k": 5,
            "num_bins": 128,
            "bands": 32,
            "rows": 4,
            "threshold": 0.8,
            "prefilter_agreement": PREFILTER_AGREEMENT,
        }


def test_build_clusters_rejects_wrong_pyarrow(tmp_path, monkeypatch) -> None:
    pool = tmp_path / "pool.parquet"
    _write_pool(pool, [_rec("a", BASE, "u1")])
    monkeypatch.setattr("analysis.workload.provenance.PINNED_PYARROW", "0.0.0")
    with pytest.raises(RuntimeError):
        build_clusters(pool, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_build_clusters_real_pin(tmp_path) -> None:
    """Under the pinned pyarrow the build records the pin; under any other version it refuses
    before writing (no skip: both branches assert real behaviour, T12 policy)."""
    pool = tmp_path / "pool.parquet"
    _write_pool(pool, [_rec("a", BASE, "u1")])
    if pa.__version__ == PINNED_PYARROW:
        assert build_clusters(pool, tmp_path / "out")["pyarrow_version"] == PINNED_PYARROW
    else:
        with pytest.raises(RuntimeError):
            build_clusters(pool, tmp_path / "out")
        assert not (tmp_path / "out").exists()


# ---------- golden values (final review I1) ----------
# These literals pin the code that produced seal pool-v1 (2026-11-11). They were computed once from
# that code (identical under pyarrow 25.0.1 and 26.0.1) and pasted here. A failure means the
# shingling, hashing, binning, densification, clustering or partition-unit id rule has changed, so
# a re-derivation would no longer reproduce the sealed clusters_sha256. Do not update the literals
# to make a test pass; a deliberate change needs a decision record and a new seal.

_GOLDEN_SIGNATURES = (
    (
        "Explain queueing theory in simple terms, with one worked example.",
        (3827182625114365312, 3310973890632138757, 3310973890632138757),
        "7754f7d978dfcc6876acb98f462decfc23a89d56edcff509d6632e6fd907bebb",
    ),
    (
        "hi",  # shorter than k: one shingle, fully densified
        (1183266118589023254, 1183266118589023254, 1183266118589023254),
        "f164a12b4037fad5297418a8567faf27133526120936c2931f22cbe0ab3c80fd",
    ),
    (
        "ＡＢＣ  Café\tnaïve ﬁle   ROUTING",  # NFKC, casefold, whitespace
        (1553739353937622656, 11374437846277559940, 11374437846277559940),
        "c2c10ddfa2769010c6b6efbe63eed852d27793d3eaa23f61df1a10b13a0dd5fd",
    ),
)

_G1 = (
    "the quick brown fox jumps over the lazy dog while the cat sleeps on the warm windowsill "
    "all afternoon long"
)
_G1_NEAR = (
    "the quick brown fox jumps over the lazy dog while the cat sleeps on the warm windowsill "
    "all afternoon too"
)
_GOLDEN_RECORDS = (
    ("wc:1", _G1, "ipA"),
    ("wc:2", _G1_NEAR, "ipB"),  # planted near-duplicate of wc:1, different user
    ("wc:3", "write a haiku about distributed systems and the pain of eventual consistency in production", "ipB"),
    ("wc:4", "list five prime numbers greater than one hundred and explain how you checked each of them", "ipC"),
    ("wc:5", "translate good morning into french, german, spanish and vietnamese please", "ipD"),
    ("wc:6", "what is the time complexity of merge sort compared with quicksort on nearly sorted input", "ipC"),
)
_GOLDEN_CLUSTERS = {"wc:1": "wc:1", "wc:2": "wc:1", "wc:3": "wc:3", "wc:4": "wc:4", "wc:5": "wc:5", "wc:6": "wc:6"}
_GOLDEN_PARTITION_UNITS = {
    "wc:1": "pu:79ac72681dc9e52e",  # near-dup cluster {1, 2} joined with wc:3 through user ipB
    "wc:2": "pu:79ac72681dc9e52e",
    "wc:3": "pu:79ac72681dc9e52e",
    "wc:4": "pu:c490b5438beb4989",  # shared user ipC
    "wc:5": "pu:fe485565bf3858b2",
    "wc:6": "pu:c490b5438beb4989",
}


@pytest.mark.parametrize(("text", "head", "sha"), _GOLDEN_SIGNATURES)
def test_golden_minhash_signature(text: str, head: tuple[int, ...], sha: str) -> None:
    sig = minhash_signature(shingles(normalize_text(text)))
    assert len(sig) == 128
    assert sig[:3] == head
    assert hashlib.sha256(repr(sig).encode("utf-8")).hexdigest() == sha
    # The production path (build_clusters) uses _signature_from_hashes; keep the two in lockstep.
    assert tuple(_signature_from_hashes(_shingle_hashes(text), 128)) == sig


def test_golden_clusters_and_partition_units() -> None:
    recs = [_rec(uid, text, user) for uid, text, user in _GOLDEN_RECORDS]
    assert _jaccard(_G1, _G1_NEAR) >= 0.80
    for order in (recs, list(reversed(recs))):
        clusters = near_duplicate_clusters(order)
        assert clusters == _GOLDEN_CLUSTERS
        assert partition_units(order, clusters) == _GOLDEN_PARTITION_UNITS


def test_near_dup_params_constant_is_signed_and_read_only() -> None:
    assert dict(NEAR_DUP_PARAMS) == {
        "k": 5,
        "num_bins": 128,
        "bands": 32,
        "rows": 4,
        "threshold": 0.8,
        "prefilter_agreement": 0.6,
    }
    with pytest.raises(TypeError):
        NEAR_DUP_PARAMS["k"] = 6  # type: ignore[index]
