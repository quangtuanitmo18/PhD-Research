from __future__ import annotations

import hashlib
import inspect
import itertools
import json
import random
from pathlib import Path

import pytest

from analysis.workload.partition import assign_partition, balanced_assign
from analysis.workload.records import PromptRecord
from analysis.workload.slice_p1a import (
    L_BINS,
    MIN_PROMPTS,
    MIX_MARKS,
    SLICE_SEED,
    SPLIT_SEED,
    SPLIT_SHARES,
    assign_split,
    draw_slice,
    l_bin,
    mix1_weights,
    prompts_for,
    write_slice,
)

SPLITS = ("TRAIN", "SELECTION", "FINAL", "WARMUP")
_counter = itertools.count()


def _rec(uid: str, l_tokens: int | None, user: str | None = None) -> PromptRecord:
    return PromptRecord(
        unit_id=uid,
        source="wildchat",
        user_key=user or f"user-{uid}",
        text=f"prompt {uid}",
        language="en",
        redacted=False,
        model="m",
        timestamp="2024-01-01T00:00:00Z",
        l_tokens=l_tokens,
    )


def _small_unit_ids(split: str, n: int, prefix: str) -> list[str]:
    """n fresh partition-unit ids that the hash path sends to ``split``."""
    out: list[str] = []
    while len(out) < n:
        pu = f"{prefix}-{next(_counter)}"
        if assign_split(pu) == split:
            out.append(pu)
    return out


class Pool:
    """Synthetic P1A pool builder: records, labels, unit_map, p1a ids."""

    def __init__(self) -> None:
        self.records: list[PromptRecord] = []
        self.labels: dict[str, str] = {}
        self.unit_map: dict[str, str] = {}

    def add(
        self, uid: str, family: str, l_tokens: int | None, pu: str, user: str | None = None
    ) -> None:
        self.records.append(_rec(uid, l_tokens, user))
        self.labels[uid] = family
        self.unit_map[uid] = pu

    def cell(self, family: str, L: int, counts: dict[str, int]) -> None:
        """Add singleton units (one prompt each) giving exactly ``counts[split]`` prompts."""
        for split, n in counts.items():
            for pu in _small_unit_ids(split, n, f"pu-{family}-{L}-{split}"):
                self.add(f"p-{pu}", family, L, pu)

    def p1a(self) -> frozenset[str]:
        return frozenset(self.unit_map)

    def draw(self, **kw):
        return draw_slice(self.records, self.labels, self.unit_map, self.p1a(), **kw)


FULL = {"TRAIN": 64, "SELECTION": 64, "FINAL": 64, "WARMUP": 3}
BINDINGS = {
    "p1a_sha256": "1" * 64,
    "pool_manifest_sha256": "2" * 64,
    "labels_sha256": "3" * 64,
    "clusters_sha256": "4" * 64,
}


def test_constants_verbatim() -> None:
    assert L_BINS == {
        32: (24, 42),
        64: (48, 85),
        128: (96, 170),
        256: (192, 341),
        1024: (768, 1365),
        2048: (1536, 2730),
        4096: (3072, 5461),
    }
    assert MIN_PROMPTS == 64
    assert SPLIT_SHARES == (("TRAIN", 0.30), ("SELECTION", 0.30), ("FINAL", 0.30), ("WARMUP", 0.10))
    assert MIX_MARKS == ((64, 32), (256, 128), (1024, 256), (4096, 512))
    assert SPLIT_SEED == "paper1-p1a-v1"
    assert SLICE_SEED == "paper1-p1a-slice-v1"


def test_l_bin_edges_inclusive() -> None:
    assert l_bin(24) == 32
    assert l_bin(42) == 32
    assert l_bin(43) is None
    assert l_bin(5461) == 4096
    assert l_bin(5462) is None
    assert l_bin(23) is None
    assert l_bin(48) == 64 and l_bin(85) == 64 and l_bin(86) is None
    assert l_bin(1365) == 1024 and l_bin(1366) is None


def test_assign_split_is_hash_rule() -> None:
    for pu in ("a", "b", "pu-17", "cluster-x"):
        assert assign_split(pu) == assign_partition(pu, SPLIT_SEED, SPLIT_SHARES)
        assert assign_split(pu, seed="other") == assign_partition(pu, "other", SPLIT_SHARES)


def test_split_disjoint_by_user_and_cluster() -> None:
    pool = Pool()
    for fam in ("F1", "F2"):
        for L in (64, 256, 1024):
            pool.cell(fam, L, FULL)
    # One user owns prompts in three bins; the pool's unit map puts them in one partition unit.
    for i, (fam, L) in enumerate([("F1", 64), ("F2", 256), ("F1", 1024), ("F2", 64)]):
        pool.add(f"heavy-{i}", fam, L, "pu-user-heavy", user="u-heavy")
    # One near-dup cluster spans three users: one partition unit.
    for i, user in enumerate(("u-a", "u-b", "u-c")):
        pool.add(f"dup-{i}", "F1" if i % 2 else "F2", 256 + i, "pu-cluster", user=user)
    r = pool.draw()
    users = {rec.unit_id: rec.user_key for rec in pool.records}
    user_splits: dict[str, set[str]] = {}
    pu_splits: dict[str, set[str]] = {}
    for (_, _, split), ids in r.cells.items():
        for uid in ids:
            user_splits.setdefault(users[uid], set()).add(split)
            pu_splits.setdefault(pool.unit_map[uid], set()).add(split)
    assert "u-heavy" in user_splits and {"u-a", "u-b", "u-c"} <= user_splits.keys()
    assert all(len(s) == 1 for s in user_splits.values())
    assert all(len(s) == 1 for s in pu_splits.values())
    assert user_splits["u-a"] == user_splits["u-b"] == user_splits["u-c"]


def test_unit_spanning_bins_stays_in_one_split() -> None:
    pool = Pool()
    for L in (64, 1024):
        pool.cell("F1", L, FULL)
    # A large unit (150 prompts > 100) spanning two L-bins: placed by the balanced path.
    for i in range(150):
        pool.add(f"span-{i}", "F1", 64 if i % 2 else 1024, "pu-span")
    r = pool.draw()
    split = r.split_of_unit["pu-span"]
    where = {
        (L, s) for (fam, L, s), ids in r.cells.items() for uid in ids if uid.startswith("span-")
    }
    assert {L for L, _ in where} == {64, 1024}
    assert {s for _, s in where} == {split}
    assert sum(uid.startswith("span-") for ids in r.cells.values() for uid in ids) == 150


def test_small_units_use_hash_large_units_use_balanced_path() -> None:
    pool = Pool()
    pool.cell("F1", 64, FULL)
    # Two large units only: hand derivation of balanced_assign (S_total includes the small units).
    for i in range(200):
        pool.add(f"big1-{i}", "F1", 64, "pu-big1")
    for i in range(150):
        pool.add(f"big2-{i}", "F1", 1024, "pu-big2")
    r = pool.draw()
    sizes: dict[str, int] = {}
    for uid in pool.unit_map:
        sizes[pool.unit_map[uid]] = sizes.get(pool.unit_map[uid], 0) + 1
    assert r.split_of_unit == balanced_assign(sizes, shares=SPLIT_SHARES, seed=SPLIT_SEED)
    for pu, size in sizes.items():
        if size <= 100:
            assert r.split_of_unit[pu] == assign_split(pu)
    # Hand-derived: smalls are 64/64/64/3 (S=195), S_total=545. pu-big1 (200) goes first:
    # deficits (0.3*545-64)/0.3=331.67 for T/S/F, (0.1*545-3)/0.1=515 for WARMUP -> WARMUP.
    # pu-big2 (150): T/S/F tie at 331.67, WARMUP (54.5-203)/0.1<0 -> TRAIN (earliest on tie).
    assert r.split_of_unit["pu-big1"] == "WARMUP"
    assert r.split_of_unit["pu-big2"] == "TRAIN"
    # The balanced path really differs from the hash path for at least one large unit here.
    assert (assign_split("pu-big1"), assign_split("pu-big2")) != ("WARMUP", "TRAIN")


def test_unit_size_counts_all_p1a_prompts_of_the_unit() -> None:
    pool = Pool()
    pool.cell("F1", 64, FULL)
    # 60 eligible + 50 OTHER/out-of-bin/None prompts: size 110 > 100 -> balanced, not hash.
    for i in range(60):
        pool.add(f"mix-{i}", "F1", 64, "pu-mix")
    for i in range(20):
        pool.add(f"mixo-{i}", "OTHER", 64, "pu-mix")
    for i in range(20):
        pool.add(f"mixb-{i}", "F1", 10, "pu-mix")
    for i in range(10):
        pool.add(f"mixn-{i}", "F1", None, "pu-mix")
    r = pool.draw()
    # Hand-derived: S_total = 195 + 110 = 305; deficits T/S/F (91.5-64)/0.3=91.67, W (30.5-3)/0.1=275.
    assert r.split_of_unit["pu-mix"] == "WARMUP"
    assert len(prompts_for(r, "F1", 64, "WARMUP")) == 3 + 60


def test_every_prompt_resolves_to_p1a() -> None:
    pool = Pool()
    pool.cell("F1", 64, FULL)
    p1a = pool.p1a()
    # Records outside the manifest: eligible-looking, but unlabelled/unclustered; must be ignored.
    outsiders = [_rec(f"vault-{i}", 64) for i in range(100)]
    r = draw_slice(pool.records + outsiders, pool.labels, pool.unit_map, p1a)
    in_cells = {uid for ids in r.cells.values() for uid in ids}
    assert in_cells <= p1a
    assert in_cells == {rec.unit_id for rec in pool.records}
    assert not any(uid.startswith("vault-") for uid in in_cells)


def test_p1a_record_missing_label_or_unit_raises() -> None:
    pool = Pool()
    pool.cell("F1", 64, {"TRAIN": 1})
    uid = pool.records[0].unit_id
    labels = dict(pool.labels)
    del labels[uid]
    with pytest.raises(ValueError, match="label"):
        draw_slice(pool.records, labels, pool.unit_map, pool.p1a())
    unit_map = dict(pool.unit_map)
    del unit_map[uid]
    with pytest.raises(ValueError, match="partition unit"):
        draw_slice(pool.records, pool.labels, unit_map, pool.p1a())


def test_p1a_id_without_record_raises() -> None:
    with pytest.raises(ValueError, match="2 P1A ids have no pool record"):
        draw_slice([], {}, {}, frozenset({"ghost-1", "ghost-2"}))
    pool = Pool()
    pool.cell("F1", 64, {"TRAIN": 2})
    with pytest.raises(ValueError, match="ghost-9"):
        draw_slice(pool.records, pool.labels, pool.unit_map, pool.p1a() | {"ghost-9"})


def test_unknown_family_and_duplicate_unit_raise() -> None:
    pool = Pool()
    pool.cell("F1", 64, {"TRAIN": 2})
    labels = dict(pool.labels)
    labels[pool.records[0].unit_id] = "F9"
    with pytest.raises(ValueError, match="family"):
        draw_slice(pool.records, labels, pool.unit_map, pool.p1a())
    with pytest.raises(ValueError, match="duplicate"):
        draw_slice(pool.records + pool.records[:1], pool.labels, pool.unit_map, pool.p1a())


def test_within_cell_order_is_seeded_hash_prefix() -> None:
    pool = Pool()
    pool.cell("F2", 256, FULL)
    r = pool.draw()
    ids = prompts_for(r, "F2", 256, "TRAIN")
    assert len(ids) == 64
    key = lambda u: hashlib.sha256(f"{SLICE_SEED}\x00{u}".encode()).hexdigest()
    assert ids == sorted(ids, key=key)
    # Adding prompts never reorders the existing ones relative to each other (prefix nesting).
    pool.cell("F2", 256, {"TRAIN": 10})
    bigger = prompts_for(pool.draw(), "F2", 256, "TRAIN")
    assert len(bigger) == 74
    assert [u for u in bigger if u in set(ids)] == ids
    other = prompts_for(pool.draw(seed="another-seed"), "F2", 256, "TRAIN")
    assert sorted(other) == sorted(bigger) and other != bigger


def test_shared_prompts_across_caps() -> None:
    pool = Pool()
    pool.cell("F1", 64, {"TRAIN": 70, "SELECTION": 64, "FINAL": 64})
    r = pool.draw()
    params = list(inspect.signature(prompts_for).parameters)
    assert params == ["slice_result", "family", "l_target", "split"]
    p02 = prompts_for(r, "F1", 64, "TRAIN")  # P02 (64, 32)
    p06 = prompts_for(r, "F1", 64, "TRAIN")  # P06 (64, 1024)
    assert p02 == p06 and len(p02) == 70  # all eligible prompts kept, no cap at 64
    p02.append("mutated")
    assert prompts_for(r, "F1", 64, "TRAIN") == p06  # a copy is returned


def test_empty_cell_declared_not_padded() -> None:
    pool = Pool()
    pool.cell("F1", 64, {"TRAIN": 80, "SELECTION": 80, "FINAL": 63, "WARMUP": 5})
    pool.cell("F2", 64, FULL)
    r = pool.draw()
    assert ("F1", 64) in r.empty
    assert ("F2", 64) not in r.empty
    assert not any((fam, L) == ("F1", 64) for fam, L, _ in r.cells)
    for split in SPLITS:
        with pytest.raises(KeyError):
            prompts_for(r, "F1", 64, split)
        assert (("F2", 64, split)) in r.cells
    assert r.counts[("F1", 64)] == {"TRAIN": 80, "SELECTION": 80, "FINAL": 63, "WARMUP": 5}
    # Every (family, L) without prompts is EMPTY too: 35 - 1 non-EMPTY.
    assert len(r.empty) == 34
    assert r.h1["empty_count"] == 34


def test_warmup_below_minimum_is_not_empty() -> None:
    pool = Pool()
    pool.cell("F3", 128, {"TRAIN": 64, "SELECTION": 64, "FINAL": 64})
    r = pool.draw()
    assert ("F3", 128) not in r.empty
    assert prompts_for(r, "F3", 128, "WARMUP") == []


def test_exclusions_counted_not_errors() -> None:
    pool = Pool()
    pool.cell("F1", 64, FULL)
    pool.add("other-1", "OTHER", 64, "pu-o1")
    pool.add("other-2", "OTHER", None, "pu-o2")
    pool.add("none-1", "F2", None, "pu-n1")
    pool.add("oob-1", "F3", 43, "pu-b1")
    pool.add("oob-2", "F3", 9000, "pu-b2")
    r = pool.draw()
    assert r.excluded == {"other": 2, "l_tokens_none": 2, "out_of_bin": 2}
    in_cells = {uid for ids in r.cells.values() for uid in ids}
    assert not in_cells & {"other-1", "other-2", "none-1", "oob-1", "oob-2"}


def _h1_pool(families_per_mark: dict[int, tuple[str, ...]]) -> Pool:
    pool = Pool()
    for L, fams in families_per_mark.items():
        for fam in fams:
            pool.cell(fam, L, {"TRAIN": 64, "SELECTION": 64, "FINAL": 64})
    return pool


def test_h1_mark_needs_three_families() -> None:
    three = ("F1", "F2", "F3")
    r = _h1_pool({64: three, 256: three, 1024: three, 4096: ("F1", "F2")}).draw()
    assert r.h1["supported"] is False
    assert r.h1["failing_marks"] == [4096]
    assert r.h1["families_per_mark"] == {
        "64": list(three),
        "256": list(three),
        "1024": list(three),
        "4096": ["F1", "F2"],
    }
    assert ["F3", 4096] in r.h1["empty_cells"]
    assert r.h1["empty_count"] == 35 - 11

    ok = _h1_pool({64: three, 256: three, 1024: three, 4096: ("F2", "F4", "F5")}).draw()
    assert ok.h1["supported"] is True
    assert ok.h1["failing_marks"] == []


def test_mix1_weights_sum_to_one_per_mark_and_exclude_other() -> None:
    shares = {"F1": 0.30, "F2": 0.20, "F3": 0.10, "F4": 0.15, "F5": 0.05, "OTHER": 0.20}
    empty = [("F5", 64), ("F3", 4096), ("F4", 4096), ("F1", 32)]
    w = mix1_weights(shares, empty)
    assert list(w) == list(MIX_MARKS)
    for weights in w.values():
        assert "OTHER" not in weights
        assert sum(weights.values()) == pytest.approx(1.0)
        assert all(type(v) is float for v in weights.values())
    assert set(w[(64, 32)]) == {"F1", "F2", "F3", "F4"}
    assert w[(64, 32)]["F1"] == pytest.approx(0.30 / 0.75)
    assert w[(4096, 512)] == pytest.approx(
        {"F1": 0.30 / 0.55, "F2": 0.20 / 0.55, "F5": 0.05 / 0.55}
    )
    assert w[(256, 128)] == pytest.approx(
        {f: shares[f] / 0.80 for f in ("F1", "F2", "F3", "F4", "F5")}
    )
    all_4096 = [(f, 4096) for f in ("F1", "F2", "F3", "F4", "F5")]
    with pytest.raises(ValueError):
        mix1_weights(shares, all_4096)


def _write(pool: Pool, out: Path, shuffle_seed: int | None = None) -> dict[str, str]:
    records = list(pool.records)
    if shuffle_seed is not None:
        random.Random(shuffle_seed).shuffle(records)
    r = draw_slice(records, pool.labels, pool.unit_map, pool.p1a())
    return write_slice(r, out, bindings=BINDINGS, extra={"note": "b" * 64})


def test_reproducible_manifest_bytes(tmp_path: Path) -> None:
    pool = _h1_pool({64: ("F1", "F2", "F3"), 256: ("F1",)})
    pool.add("other-1", "OTHER", 64, "pu-o1")
    a, b = tmp_path / "a", tmp_path / "b"
    sha_a = _write(pool, a)
    sha_b = _write(pool, b, shuffle_seed=7)
    assert sha_a == sha_b
    assert set(sha_a) == {"slice-manifest.json", "coverage-report.json"}
    for name, digest in sha_a.items():
        raw = (a / name).read_bytes()
        assert raw == (b / name).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == digest
        assert raw.endswith(b"\n")
    manifest = json.loads((a / "slice-manifest.json").read_text())
    assert manifest["schema_version"] == "p1a-slice-v1"
    assert manifest["seed"] == SLICE_SEED and manifest["split_seed"] == SPLIT_SEED
    assert manifest["min_prompts"] == 64
    assert manifest["note"] == "b" * 64
    assert manifest["bindings"] == BINDINGS
    assert manifest["cells"]["F1|64|TRAIN"] == prompts_for(
        draw_slice(pool.records, pool.labels, pool.unit_map, pool.p1a()), "F1", 64, "TRAIN"
    )
    assert "F1|256|TRAIN" in manifest["cells"] and "F2|256|TRAIN" not in manifest["cells"]
    assert list(manifest["split_of_unit"]) == sorted(manifest["split_of_unit"])
    report = json.loads((a / "coverage-report.json").read_text())
    assert report["h1"]["supported"] is False
    assert report["excluded"]["other"] == 1
    assert report["distinct_families"] == 3  # F1, F2, F3 have eligible prompts; F4, F5 none
    assert report["p1a_prompts"] == 4 * 192 + 1
    assert report["counts"]["F1|64"] == {"TRAIN": 64, "SELECTION": 64, "FINAL": 64, "WARMUP": 0}
    assert len(report["counts"]) == 35


def test_write_slice_refuses_overwrite_and_extra_collision(tmp_path: Path) -> None:
    pool = _h1_pool({64: ("F1",)})
    r = pool.draw()
    for key in ("cells", "bindings"):
        with pytest.raises(ValueError, match="collide"):
            write_slice(r, tmp_path / "x", bindings=BINDINGS, extra={key: {}})
    assert not (tmp_path / "x").exists() or not any((tmp_path / "x").iterdir())
    write_slice(r, tmp_path / "y", bindings=BINDINGS)
    before = (tmp_path / "y" / "slice-manifest.json").read_bytes()
    (tmp_path / "z").mkdir()
    (tmp_path / "z" / "coverage-report.json").write_bytes(b"old")
    with pytest.raises(FileExistsError):
        write_slice(r, tmp_path / "z", bindings=BINDINGS)
    assert not (tmp_path / "z" / "slice-manifest.json").exists()
    assert (tmp_path / "z" / "coverage-report.json").read_bytes() == b"old"
    with pytest.raises(FileExistsError):
        write_slice(r, tmp_path / "y", bindings=BINDINGS)
    assert (tmp_path / "y" / "slice-manifest.json").read_bytes() == before


# -- F4: B2 reproduction inputs in the coverage report -----------------------------------------
def test_coverage_report_realized_split_shares_and_l_bin_totals(tmp_path: Path) -> None:
    pool = Pool()
    pool.cell("F1", 64, {"TRAIN": 3, "SELECTION": 2, "FINAL": 1})
    # Excluded prompts still count: OTHER in-bin (TRAIN), out-of-bin (FINAL), l_tokens None (WARMUP).
    pool.add("other-1", "OTHER", 256, _small_unit_ids("TRAIN", 1, "pu-o")[0])
    pool.add("oob-1", "F2", 43, _small_unit_ids("FINAL", 1, "pu-b")[0])
    pool.add("none-1", "F3", None, _small_unit_ids("WARMUP", 1, "pu-n")[0])
    write_slice(pool.draw(), tmp_path, bindings=BINDINGS)
    report = json.loads((tmp_path / "coverage-report.json").read_text())
    # Hand derivation (all units singletons, hash path): TRAIN 3+1=4, SELECTION 2, FINAL 1+1=2,
    # WARMUP 0+1=1; n=9. Shares 4/9=0.444444(4), 2/9=0.222222(2), 2/9, 1/9=0.111111(1), 6 places.
    assert report["p1a_prompts"] == 9
    assert report["realized_split_shares"] == {
        "TRAIN": 0.444444,
        "SELECTION": 0.222222,
        "FINAL": 0.222222,
        "WARMUP": 0.111111,
    }
    zero = dict.fromkeys(SPLITS, 0)
    expected = {str(L): dict(zero) for L in L_BINS}
    expected["64"] = {"TRAIN": 3, "SELECTION": 2, "FINAL": 1, "WARMUP": 0}
    expected["256"] = {**zero, "TRAIN": 1}  # the OTHER prompt counts here; oob and None do not
    assert report["l_bin_split_totals"] == expected


def test_realized_split_shares_empty_p1a(tmp_path: Path) -> None:
    write_slice(draw_slice([], {}, {}, frozenset()), tmp_path, bindings=BINDINGS)
    report = json.loads((tmp_path / "coverage-report.json").read_text())
    assert report["realized_split_shares"] == dict.fromkeys(SPLITS, 0.0)


# -- F1: the slice manifest is bound to its inputs ---------------------------------------------
def test_write_slice_requires_bindings(tmp_path: Path) -> None:
    r = _h1_pool({64: ("F1",)}).draw()
    with pytest.raises(TypeError):
        write_slice(r, tmp_path / "a")  # type: ignore[call-arg]
    missing = {k: v for k, v in BINDINGS.items() if k != "labels_sha256"}
    extra_key = {**BINDINGS, "pool_sha256": "5" * 64}
    bad_hex = {**BINDINGS, "clusters_sha256": "G" * 64}
    upper = {**BINDINGS, "p1a_sha256": "A" * 64}
    short = {**BINDINGS, "pool_manifest_sha256": "2" * 63}
    non_str = {**BINDINGS, "labels_sha256": 3}
    for bad in (missing, extra_key, bad_hex, upper, short, non_str):
        with pytest.raises(ValueError, match="bindings"):
            write_slice(r, tmp_path / "b", bindings=bad)  # type: ignore[arg-type]
    assert not (tmp_path / "b").exists() or not any((tmp_path / "b").iterdir())
    write_slice(r, tmp_path / "c", bindings=BINDINGS)
    manifest = json.loads((tmp_path / "c" / "slice-manifest.json").read_text())
    assert manifest["bindings"] == BINDINGS


# -- Effective n per cell (delegated decisions §4: report only, 0.25 trigger) -------------------
def test_coverage_report_effective_n_per_cell(tmp_path: Path) -> None:
    pool = Pool()
    # TRAIN: one big unit of 40 prompts + 24 singletons -> 64 prompts, 25 units, largest 40/64.
    big = _small_unit_ids("TRAIN", 1, "pu-big")[0]
    for i in range(40):
        pool.add(f"big-{i}", "F1", 64, big)
    for pu in _small_unit_ids("TRAIN", 24, "pu-F1-64-TRAIN-s"):
        pool.add(f"p-{pu}", "F1", 64, pu)
    pool.cell("F1", 64, {"SELECTION": 64, "FINAL": 64, "WARMUP": 2})
    result = pool.draw()
    eff = result.effective_n[("F1", 64, "TRAIN")]
    assert eff == {
        "prompts": 64,
        "distinct_units": 25,
        "largest_unit_share": 0.625,
        "prefix_prompts": 64,
        "prefix_distinct_units": 25,
        "prefix_largest_unit_share": 0.625,
    }
    assert result.effective_n[("F1", 64, "SELECTION")]["largest_unit_share"] == round(1 / 64, 6)
    # 0.625 > 0.25 triggers; the 2-prompt WARMUP cell (share 0.5) is reported but never triggers
    assert result.effective_n_flags == [["F1", 64, "TRAIN"]]
    assert result.effective_n[("F1", 64, "WARMUP")]["largest_unit_share"] == 0.5
    write_slice(result, tmp_path, bindings=BINDINGS)
    report = json.loads((tmp_path / "coverage-report.json").read_text())
    assert report["effective_n"]["F1|64|TRAIN"] == eff
    assert report["effective_n_trigger"] == {"threshold": 0.25, "cells_over": [["F1", 64, "TRAIN"]]}
    assert "F1|64|WARMUP" in report["effective_n"]


def test_effective_n_prefix_differs_from_cell_when_cell_is_larger() -> None:
    pool = Pool()
    pool.cell("F1", 64, {"TRAIN": 64, "SELECTION": 64, "FINAL": 64})
    # 100 extra TRAIN prompts in one unit: the cell has 164 prompts but the served prefix has 64.
    big = _small_unit_ids("TRAIN", 1, "pu-big2")[0]
    for i in range(100):
        pool.add(f"big2-{i}", "F1", 64, big)
    r = pool.draw()
    eff = r.effective_n[("F1", 64, "TRAIN")]
    assert eff["prompts"] == 164 and eff["distinct_units"] == 65
    assert eff["largest_unit_share"] == round(100 / 164, 6)
    assert eff["prefix_prompts"] == 64
    prefix = r.cells[("F1", 64, "TRAIN")][:64]
    big_in_prefix = sum(1 for u in prefix if u.startswith("big2-"))
    assert eff["prefix_largest_unit_share"] == round(max(big_in_prefix, 1) / 64, 6)
    assert eff["prefix_distinct_units"] == 64 - big_in_prefix + (1 if big_in_prefix else 0)
    assert (["F1", 64, "TRAIN"] in r.effective_n_flags) == (100 / 164 > 0.25)
