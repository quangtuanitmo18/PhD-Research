from __future__ import annotations

import hashlib
import json
import random
from itertools import combinations
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from analysis.workload.near_dup import _shingle_hashes
from analysis.workload.pool_build import _SCHEMA, PARQUET_WRITE_SETTINGS
from analysis.workload.recall_check import (
    clopper_pearson,
    draw_sample,
    exact_pairs,
    measure_recall,
)
from analysis.workload.records import PromptRecord


def _rec(uid: str, text: str) -> PromptRecord:
    return PromptRecord(
        unit_id=uid, source="wildchat", user_key=f"user-{uid}", text=text, language="English",
        redacted=False, model="m", timestamp="2024-01-01T00:00:00", l_tokens=5,
    )


def _words(rng: random.Random, n: int) -> list[str]:
    return ["".join(rng.choice("abcdefghij") for _ in range(rng.randint(3, 6))) for _ in range(n)]


def _brute(records: list[PromptRecord], t: float) -> set[tuple[str, str]]:
    hs = {r.unit_id: _shingle_hashes(r.text) for r in records}
    out = set()
    for a, b in combinations(sorted(hs), 2):
        inter = len(hs[a] & hs[b])
        if inter / (len(hs[a]) + len(hs[b]) - inter) >= t:
            out.add((a, b))
    return out


def test_planted_pairs_found() -> None:
    rng = random.Random(1)
    base = _words(rng, 60)
    near = list(base)
    near[10] = "zzzzz"
    other = _words(random.Random(2), 60)
    recs = [_rec("b", " ".join(near)), _rec("a", " ".join(base)), _rec("c", " ".join(other))]
    assert exact_pairs(recs, 0.80) == {("a", "b")}
    assert exact_pairs(recs, 0.9999) == set()


def test_pair_tuples_sorted_and_empty_inputs() -> None:
    assert exact_pairs([], 0.8) == set()
    assert exact_pairs([_rec("a", "hello world there")], 0.8) == set()
    r = [_rec("z", "hello world there friend"), _rec("m", "hello world there friend ")]
    assert exact_pairs(r, 0.8) == {("m", "z")}


def test_size_ratio_skip_matches_brute_force() -> None:
    rng = random.Random(42)
    base = _words(rng, 80)
    recs = []
    for i in range(300):
        kind = rng.random()
        if kind < 0.35:  # near-dup variants of base with prefix/suffix length changes
            w = list(base)[: rng.randint(30, 80)]
            for _ in range(rng.randint(0, 3)):
                w[rng.randrange(len(w))] = "".join(rng.choice("klmnop") for _ in range(5))
            recs.append(_rec(f"d{i:03d}", " ".join(w)))
        else:
            recs.append(_rec(f"d{i:03d}", " ".join(_words(rng, rng.randint(3, 90)))))
    for t in (0.5, 0.8):
        fast = exact_pairs(recs, t)
        assert fast == _brute(recs, t)
        assert len(fast) > 0


def test_draw_sample_is_deterministic_smallest_hashes(tmp_path: Path) -> None:
    rows = [
        {
            "unit_id": f"u{i:03d}", "source": "wildchat", "user_key": "k", "text": f"t{i}",
            "language": "English", "redacted": False, "model": "m",
            "timestamp": "2024-01-01T00:00:00", "l_tokens": 3,
        }
        for i in range(200)
    ]
    path = tmp_path / "pool.parquet"
    pq.write_table(pa.Table.from_pylist(rows, schema=_SCHEMA), path, **PARQUET_WRITE_SETTINGS)
    s = draw_sample(path, n=30)
    assert len(s) == 30 and all(isinstance(r, PromptRecord) for r in s)
    key = lambda u: hashlib.sha256(f"paper1-recall-v1\x00{u}".encode()).hexdigest()
    expected = sorted((f"u{i:03d}" for i in range(200)), key=key)[:30]
    assert [r.unit_id for r in s] == expected
    assert [r.unit_id for r in draw_sample(path, n=30)] == expected
    assert {r.unit_id for r in draw_sample(path, n=30, seed="other")} != set(expected)
    assert len(draw_sample(path, n=5000)) == 200


def test_clopper_pearson_known_values() -> None:
    lo, hi = clopper_pearson(0, 10)
    assert lo == 0.0 and hi == pytest.approx(0.3085, abs=1e-4)
    lo, hi = clopper_pearson(10, 10)
    assert hi == 1.0 and lo == pytest.approx(0.6915, abs=1e-4)
    lo, hi = clopper_pearson(5, 10)
    assert lo == pytest.approx(0.1871, abs=1e-4) and hi == pytest.approx(0.8129, abs=1e-4)
    lo, hi = clopper_pearson(81, 100)
    assert lo == pytest.approx(0.7193, abs=1e-4) and hi == pytest.approx(0.8816, abs=1e-4)


def test_measure_recall_with_deliberately_split_pair() -> None:
    rng = random.Random(5)
    recs = []
    for g in range(3):
        base = _words(rng, 60)
        recs.append(_rec(f"g{g}a", " ".join(base)))
        near = list(base)
        near[3] = "qqqqq"
        recs.append(_rec(f"g{g}b", " ".join(near)))
    recs.append(_rec("solo", " ".join(_words(rng, 60))))
    clusters = {r.unit_id: r.unit_id[:2] for r in recs}
    clusters["solo"] = "solo"
    clusters["g2b"] = "split"  # pipeline missed this pair
    out = measure_recall(recs, clusters)
    assert out["true_pairs"] == 3 and out["missed_pairs"] == 1
    assert out["recall"] == pytest.approx(2 / 3)
    lo, hi = out["ci95"]
    assert 0 <= lo < 2 / 3 < hi <= 1
    json.dumps(out)


def test_measure_recall_no_true_pairs() -> None:
    recs = [_rec("a", " ".join(_words(random.Random(8), 40))), _rec("b", " ".join(_words(random.Random(9), 40)))]
    out = measure_recall(recs, {"a": "a", "b": "b"})
    assert out["true_pairs"] == 0 and out["missed_pairs"] == 0
    assert out["recall"] is None and out["ci95"] == [0.0, 1.0]


def test_clopper_pearson_tails_are_exact() -> None:
    from math import comb

    k, n = 81, 100
    lo, hi = clopper_pearson(k, n)
    pmf = lambda i, p: comb(n, i) * p**i * (1 - p) ** (n - i)
    assert sum(pmf(i, lo) for i in range(k, n + 1)) == pytest.approx(0.025, abs=1e-9)
    assert sum(pmf(i, hi) for i in range(k + 1)) == pytest.approx(0.025, abs=1e-9)


def test_clopper_pearson_large_n_near_boundary_is_fast() -> None:
    import time

    t = time.time()
    lo, hi = clopper_pearson(199_990, 200_000)
    assert time.time() - t < 2.0
    assert hi == pytest.approx(0.99998, abs=3e-5) and 0.9999 < lo < hi <= 1.0
    lo0, hi0 = clopper_pearson(10, 200_000)
    assert 0 < lo0 < 10 / 200_000 < hi0 < 1e-4


def test_clopper_pearson_complement_symmetry() -> None:
    lo, hi = clopper_pearson(7, 40)
    lo2, hi2 = clopper_pearson(33, 40)
    assert lo2 == pytest.approx(1 - hi, abs=1e-12) and hi2 == pytest.approx(1 - lo, abs=1e-12)


def test_draw_sample_reads_text_only_for_selected_rows(tmp_path: Path, monkeypatch) -> None:
    rows = [
        {
            "unit_id": f"u{i:03d}", "source": "wildchat", "user_key": "k", "text": f"t{i}",
            "language": "English", "redacted": False, "model": "m",
            "timestamp": "2024-01-01T00:00:00", "l_tokens": 3,
        }
        for i in range(50)
    ]
    path = tmp_path / "pool.parquet"
    pq.write_table(pa.Table.from_pylist(rows, schema=_SCHEMA), path, **PARQUET_WRITE_SETTINGS)
    calls = []
    real = pq.read_table

    def spy(*a, **kw):
        calls.append(kw.get("columns"))
        return real(*a, **kw)

    monkeypatch.setattr(pq, "read_table", spy)
    expected = [r.unit_id for r in draw_sample(path, n=7)]
    assert calls[0] == ["unit_id"]
    assert len(expected) == 7 and [r.text for r in draw_sample(path, n=7)] == [
        f"t{int(u[1:])}" for u in expected
    ]
