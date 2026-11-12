from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from analysis.workload.exact_fit import FIXED_LENGTH_SCHEMA_V2, fixed_length_reserve
from analysis.workload.fixed_length_run import (
    FIXED_SEED,
    NEEDED,
    TARGETS,
    WINDOW,
    build_candidates,
    run_fixed_length,
    seeded_sources,
)
from analysis.workload.slice_p1a import SLICE_SCHEMA, SPLITS


def fake_count(text: str) -> int:
    """Fake chat-template counter: 7 overhead tokens + whitespace-separated words."""
    return 7 + len(text.split())


class Recorder:
    def __init__(self, fn):
        self.fn = fn
        self.calls: list[str] = []

    def __call__(self, text: str) -> int:
        self.calls.append(text)
        return self.fn(text)


def _words(uid: str, n: int) -> str:
    return " ".join(f"{uid}w{i}" for i in range(n))


def _split_texts(n_per_split: int, words: int = 10) -> dict[str, list[tuple[str, str]]]:
    return {
        split: [(f"{split}-{i:03d}", _words(f"{split}-{i:03d}", words)) for i in range(n_per_split)]
        for split in SPLITS
    }


def test_constants() -> None:
    assert FIXED_SEED == "paper1-p1a-fixed-v1"
    assert NEEDED == {"TRAIN": 64, "SELECTION": 64, "FINAL": 64, "WARMUP": 8}
    assert TARGETS == (32, 64, 128, 256, 1024, 2048, 4096)
    assert WINDOW == 4


def test_seeded_order_is_sha256_of_seed_and_id() -> None:
    ids = [f"u{i}" for i in range(30)]
    got = seeded_sources({"TRAIN": ids, "FINAL": list(reversed(ids[:5]))}, "s-1")
    expected = sorted(ids, key=lambda u: hashlib.sha256(f"s-1\x00{u}".encode()).hexdigest())
    assert got["TRAIN"] == expected
    assert got["FINAL"] == [u for u in expected if u in set(ids[:5])]
    # input order never matters
    assert seeded_sources({"TRAIN": list(reversed(ids))}, "s-1")["TRAIN"] == expected
    assert seeded_sources({"TRAIN": ids}, "other")["TRAIN"] != expected


def test_windows_are_disjoint_and_sources_within_split() -> None:
    split_texts = _split_texts(40)
    needed = {s: 2 for s in SPLITS}
    cands, fails = build_candidates((12, 20), split_texts, fake_count, needed=needed)
    assert set(cands) == {(L, s) for L in (12, 20) for s in SPLITS}
    assert all(not v for v in fails.values())
    for (L, split), entries in cands.items():
        order = [u for u, _ in split_texts[split]]
        windows = [order[i : i + WINDOW] for i in range(0, len(order), WINDOW)]
        seen: set[str] = set()
        for j, entry in enumerate(entries):
            assert entry.status == "EXACT_FIT" and entry.target == L
            assert fake_count(entry.prompt) == L
            ids = entry.source_unit_ids
            # consumed sources of entry j are a prefix of window j (every window succeeds here)
            assert list(ids) == windows[j][: len(ids)]
            assert all(u.startswith(f"{split}-") for u in ids)
            assert seen.isdisjoint(ids)
            seen.update(ids)
    # L = 20 needs 13 words: two 10-word sources consumed
    assert all(len(e.source_unit_ids) == 2 for e in cands[(20, "TRAIN")])
    assert all(len(e.source_unit_ids) == 1 for e in cands[(12, "TRAIN")])


def test_collects_needed_plus_reserve_and_stops() -> None:
    texts = [(f"t{i:03d}", _words(f"t{i:03d}", 10)) for i in range(80)]
    # windows 1 and 3 are whitespace only -> no exact fit, recorded as failures
    for i in (4, 5, 6, 7, 12, 13, 14, 15):
        texts[i] = (texts[i][0], "   \n ")
    rec = Recorder(fake_count)
    needed = {"TRAIN": 3}
    want = 3 + fixed_length_reserve(3)
    assert want == 8
    cands, fails = build_candidates((12,), {"TRAIN": texts}, rec, needed=needed)
    entries = cands[(12, "TRAIN")]
    assert len(entries) == want
    assert [e.status for e in fails[(12, "TRAIN")]] == ["SEARCH_BUDGET_EXHAUSTED"] * 2
    # 8 exact windows + 2 failed windows = windows 0..9; nothing after source 39 is touched
    assert entries[-1].source_unit_ids == ("t036",)
    untouched = {u for u, _ in texts[40:]}
    assert not any(u in call for call in rec.calls for u in untouched)
    # a split absent from split_texts is an empty source list: short, not an error here
    cands2, _ = build_candidates((12,), {}, fake_count, needed={"WARMUP": 1})
    assert cands2[(12, "WARMUP")] == []


def test_build_candidates_rejects_bad_arguments() -> None:
    with pytest.raises(ValueError, match="window"):
        build_candidates((12,), _split_texts(4), fake_count, needed={"TRAIN": 1}, window=0)
    with pytest.raises(ValueError, match="split"):
        build_candidates((12,), _split_texts(4), fake_count, needed={"BOGUS": 1})
    dup = {"TRAIN": [("a", "x y"), ("a", "x y")]}
    with pytest.raises(ValueError, match="duplicate"):
        build_candidates((12,), dup, fake_count, needed={"TRAIN": 1})


# ---------------------------------------------------------------- runner (synthetic files)


def _write_inputs(tmp_path: Path, n_per_split: int, words: int = 10) -> tuple[Path, Path, Path]:
    """Synthetic pool / clusters / slice manifest. Units are pairs of prompts per partition unit;
    vault units (partition units absent from split_of_unit) are present in pool and clusters."""
    pool_rows: list[dict] = []
    cluster_rows: list[dict] = []
    split_of_unit: dict[str, str] = {}
    cells: dict[str, list[str]] = {}
    for split in SPLITS:
        for i in range(n_per_split):
            pu = f"pu-{split}-{i // 2}"
            uid = f"p-{split}-{i:03d}"
            split_of_unit[pu] = split
            pool_rows.append({"unit_id": uid, "text": _words(uid, words)})
            cluster_rows.append({"unit_id": uid, "cluster_id": uid, "partition_unit_id": pu})
        cells[f"F1|64|{split}"] = [f"p-{split}-000"]
    for i in range(6):
        uid = f"v-{i}"
        pool_rows.append({"unit_id": uid, "text": "VAULT " + _words(uid, words)})
        cluster_rows.append({"unit_id": uid, "cluster_id": uid, "partition_unit_id": f"vpu-{i}"})
    # a P1A clusters row whose prompt is not in the pool: dropped, never read
    cluster_rows.append({"unit_id": "p-gone", "cluster_id": "p-gone", "partition_unit_id": "pu-TRAIN-0"})
    pool = tmp_path / "pool.parquet"
    clusters = tmp_path / "clusters.parquet"
    pq.write_table(pa.Table.from_pylist(pool_rows), pool)
    pq.write_table(pa.Table.from_pylist(cluster_rows), clusters)
    manifest = tmp_path / "slice-manifest.json"
    manifest.write_text(
        json.dumps({"schema_version": SLICE_SCHEMA, "split_of_unit": split_of_unit, "cells": cells})
    )
    return manifest, pool, clusters


def test_runner_reports_infeasible_blocks(tmp_path: Path) -> None:
    manifest, pool, clusters = _write_inputs(tmp_path, 40)

    def coarse(text: str) -> int:  # 29 template tokens, every word 4 tokens: 32 is unreachable
        return 29 + 4 * len(text.split())

    out = tmp_path / "fixed-length.json"
    needed = {s: 2 for s in SPLITS}
    with pytest.raises(ValueError) as err:
        run_fixed_length(
            manifest, pool, clusters, out, count_tokens=coarse, targets=(32, 37), needed=needed
        )
    msg = str(err.value)
    for split in SPLITS:
        assert f"(32, {split!r}, 0, 7)" in msg
    assert "(37," not in msg
    assert "p-" not in msg and "v-" not in msg
    assert not out.exists()


def test_runner_write_once_and_schema_v2(tmp_path: Path) -> None:
    manifest, pool, clusters = _write_inputs(tmp_path, 40)
    out = tmp_path / "fixed-length.json"
    needed = {s: (2 if s == "WARMUP" else 3) for s in SPLITS}
    sha = run_fixed_length(
        manifest,
        pool,
        clusters,
        out,
        count_tokens=fake_count,
        targets=(12, 20),
        needed=needed,
        extra={"code_state": {"commit": "abc"}},
    )
    raw = out.read_bytes()
    assert sha == hashlib.sha256(raw).hexdigest()
    body = json.loads(raw)
    assert body["schema_version"] == FIXED_LENGTH_SCHEMA_V2
    assert body["seed"] == FIXED_SEED
    assert body["window"] == WINDOW
    assert body["fixed_targets"] == [12, 20]
    assert body["needed"] == needed
    assert body["code_state"] == {"commit": "abc"}
    assert body["failures"] == []
    assert "VAULT" not in raw.decode() and "v-" not in raw.decode()
    for L in ("12", "20"):
        for split in SPLITS:
            block = body["targets"][L][split]
            n = needed[split]
            assert block["needed"] == n and block["reserve"] == fixed_length_reserve(n)
            assert len(block["entries"]) == n + block["reserve"]
            ids = [u for e in block["entries"] for u in e["source_unit_ids"]]
            assert len(ids) == len(set(ids))
            assert all(u.startswith(f"p-{split}-") for u in ids)
            order = seeded_sources({split: [f"p-{split}-{i:03d}" for i in range(40)]}, FIXED_SEED)
            assert block["entries"][0]["source_unit_ids"][0] == order[split][0]
    with pytest.raises(FileExistsError):
        run_fixed_length(
            manifest, pool, clusters, out, count_tokens=fake_count, targets=(12, 20), needed=needed
        )
    assert out.read_bytes() == raw


def test_runner_refuses_cell_ids_outside_split_map(tmp_path: Path) -> None:
    manifest, pool, clusters = _write_inputs(tmp_path, 8)
    body = json.loads(manifest.read_text())
    body["cells"]["F2|64|TRAIN"] = ["v-1", "v-2"]
    manifest.write_text(json.dumps(body))
    out = tmp_path / "fixed-length.json"
    with pytest.raises(ValueError, match="2 cell prompt") as err:
        run_fixed_length(
            manifest, pool, clusters, out, count_tokens=fake_count, targets=(12,),
            needed={s: 1 for s in SPLITS},
        )
    assert "v-" not in str(err.value)
    assert not out.exists()


def test_runner_rejects_extra_collisions(tmp_path: Path) -> None:
    manifest, pool, clusters = _write_inputs(tmp_path, 8)
    out = tmp_path / "fixed-length.json"
    with pytest.raises(ValueError, match="collide"):
        run_fixed_length(
            manifest, pool, clusters, out, count_tokens=fake_count, targets=(12,),
            needed={s: 1 for s in SPLITS}, extra={"seed": "x"},
        )
    assert not out.exists()
