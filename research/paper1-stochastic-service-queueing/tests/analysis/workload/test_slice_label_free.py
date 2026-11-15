"""Spec v4 S7 step 1: the label-free slice (signed DR-3 R3.1-R3.4, R3.12; R3.11 note)."""

from __future__ import annotations

import inspect
import json
import random
from pathlib import Path

import pytest

from analysis.workload import slice_label_free as lf
from analysis.workload.slice_p1a import L_BINS, MIN_PROMPTS, SLICE_FAMILIES, draw_slice
from tests.analysis.workload.test_slice_p1a import FULL, Pool, _rec, _small_unit_ids

BINDINGS = {
    "p1a_sha256": "1" * 64, "pool_manifest_sha256": "2" * 64, "clusters_sha256": "4" * 64,
    "engine_lengths_sha256": "6" * 64, "recount_manifest_sha256": "7" * 64,
}
H1 = ("TRAIN", "SELECTION", "FINAL")


def _draw(pool: Pool, **kw) -> lf.LabelFreeSlice:
    return lf.draw_slice_label_free(pool.records, pool.unit_map, pool.p1a(), **kw)


def _mix_pool(train: int = 210) -> Pool:
    """A pool that passes both gates: the four MIX1 bins, two families plus OTHER in each."""
    pool = Pool()
    for target in (64, 256, 1024, 4096):
        pool.cell("F1", target, {**FULL, "TRAIN": train - 70})
        pool.cell("F2", target, {"TRAIN": 40, "SELECTION": 10, "FINAL": 10, "WARMUP": 2})
        pool.cell("OTHER", target, {"TRAIN": 30, "SELECTION": 5, "FINAL": 5, "WARMUP": 1})
    return pool


def test_no_label_is_read_and_other_and_unlabelled_prompts_are_included() -> None:
    assert "labels" not in inspect.signature(lf.draw_slice_label_free).parameters
    assert "labels_sha256" not in lf.BINDING_KEYS_V2
    pool = Pool()
    pool.cell("F1", 256, FULL)
    pool.cell("OTHER", 256, {"TRAIN": 5, "SELECTION": 4, "FINAL": 3, "WARMUP": 1})
    # prompts that never had a label: present in the pool, absent from every labels mapping
    for split in H1:
        for pu in _small_unit_ids(split, 2, f"pu-unlabelled-{split}"):
            pool.records.append(_rec(f"p-{pu}", 256))
            pool.unit_map[f"p-{pu}"] = pu
    res = _draw(pool)
    assert res.counts[256] == {"TRAIN": 71, "SELECTION": 70, "FINAL": 69, "WARMUP": 4}
    members = {u for ids in res.cells.values() for u in ids}
    assert sum(1 for u in members if pool.labels.get(u) == "OTHER") == 13
    assert sum(1 for u in members if u not in pool.labels) == 6
    assert res.excluded == {"l_tokens_none": 0, "out_of_bin": 0}
    assert res.eligible_prompts == res.p1a_prompts == 214
    with pytest.raises(ValueError, match="has no family label"):
        pool.draw()  # the labelled slice still refuses an unlabelled prompt


def test_excluded_counts_only_missing_length_and_out_of_bin() -> None:
    pool = Pool()
    pool.cell("F1", 64, FULL)
    pool.add("p-none-1", "F1", None, "pu-none-1")
    pool.add("p-none-2", "OTHER", None, "pu-none-2")
    pool.add("p-128", "F2", 100, "pu-128")  # in the 128 bin (96-170)
    pool.add("p-out-1", "F2", 90, "pu-out-1")  # 86-95: outside every bin
    pool.add("p-out-2", "OTHER", 6000, "pu-out-2")
    res = _draw(pool)
    assert res.excluded == {"l_tokens_none": 2, "out_of_bin": 2}
    assert set(res.excluded) == {"l_tokens_none", "out_of_bin"}
    assert res.p1a_prompts == 195 + 5 and res.eligible_prompts == 195 + 1
    assert 128 in res.empty_bins and (128, "TRAIN") not in res.cells  # one prompt: below the floor


def test_label_free_cell_is_the_order_preserving_merge_of_the_labelled_cells_plus_other() -> None:
    pool = _mix_pool()
    labelled = pool.draw()
    free = _draw(pool)
    assert free.split_of_unit == labelled.split_of_unit  # splits do not depend on labels
    for (target, split), ids in free.cells.items():
        assert len(set(ids)) == len(ids)
        for family in SLICE_FAMILIES:
            sub = labelled.cells.get((family, target, split))
            if sub is not None:
                assert [u for u in ids if pool.labels[u] == family] == sub
        in_labelled = {u for f in SLICE_FAMILIES for u in labelled.cells.get((f, target, split), [])}
        extra = set(ids) - in_labelled
        # everything else is OTHER, or a family whose labelled cell was EMPTY (fewer than 64)
        assert all(pool.labels[u] == "OTHER" or (pool.labels[u], target) in set(labelled.empty) for u in extra)
        assert any(pool.labels[u] == "OTHER" for u in ids)
    assert free.counts[4096]["TRAIN"] == 210 and labelled.counts[("F2", 4096)]["TRAIN"] == 40


def test_gates_pass_and_each_failure_is_reported_with_its_action() -> None:
    gates = lf.coverage_gates(_draw(_mix_pool()))
    assert all(g["passed"] for g in gates.values())
    assert gates["r3_12_train_prompts_per_mark"]["distinct_train_prompts"] == {
        "64": 210, "256": 210, "1024": 210, "4096": 210
    }
    thin = lf.coverage_gates(_draw(_mix_pool(train=199)))
    r312 = thin["r3_12_train_prompts_per_mark"]
    assert r312["passed"] is False and r312["failing"] == [64, 256, 1024, 4096] and r312["threshold"] == 200
    assert r312["action"] == "limitation stated in the paper; no prompts can be added"
    # bins that campaign v4 does not serve from are reported, not failed
    assert thin["r3_3_cell_floor"]["passed"] is True and thin["r3_3_cell_floor"]["failing"] == []
    assert thin["r3_3_cell_floor"]["below_floor_other_bins"] == [[t, s] for t in (32, 128, 2048) for s in H1]
    assert thin["r3_3_cell_floor"]["mix1_bins"] == [64, 256, 1024, 4096]

    pool = _mix_pool()
    short = Pool()
    short.records = [r for r in pool.records if not (r.l_tokens == 4096 and "FINAL" in r.unit_id)]
    short.unit_map = {r.unit_id: pool.unit_map[r.unit_id] for r in short.records}
    res = _draw(short)
    assert res.counts[4096]["FINAL"] == 0 and 4096 in res.empty_bins
    assert all(key[0] != 4096 for key in res.cells)
    gates = lf.coverage_gates(res)
    floor = gates["r3_3_cell_floor"]
    assert floor["failing"] == [[4096, "FINAL"]] and floor["passed"] is False
    assert floor["action"] == "the L-bin is EMPTY (declared, not padded); MIX1 cannot be served as designed"
    assert MIN_PROMPTS == 64 and set(L_BINS) == {32, 64, 128, 256, 1024, 2048, 4096}


@pytest.mark.parametrize(("n", "k"), [(0, 0), (1, 1), (9, 1), (10, 1), (11, 2), (64, 7), (258, 26),
                                      (966, 97), (1000, 100), (1001, 100), (7309, 100)])
def test_repeat_subset_size(n: int, k: int) -> None:
    assert lf.repeat_count(n) == k


def test_repeat_subset_is_the_first_k_prompts_in_the_seeded_order() -> None:
    res = _draw(_mix_pool())
    for key, ids in res.cells.items():
        assert res.repeat_subset[key] == ids[: lf.repeat_count(len(ids))]
    assert len(res.repeat_subset[(64, "TRAIN")]) == 21  # ceil(0.10 * 210)
    assert len(res.repeat_subset[(64, "WARMUP")]) == 1
    assert (lf.REPEAT_SHARE, lf.REPEAT_CAP) == (0.10, 100)


def test_deterministic_under_record_shuffle_and_seed_changes_only_the_order(tmp_path: Path) -> None:
    pool = _mix_pool()
    first = _draw(pool)
    shuffled = Pool()
    shuffled.records = list(pool.records)
    random.Random(7).shuffle(shuffled.records)
    shuffled.unit_map = dict(pool.unit_map)
    again = _draw(shuffled)
    assert lf.slice_manifest_body_v2(first, BINDINGS) == lf.slice_manifest_body_v2(again, BINDINGS)
    other_seed = _draw(pool, seed="another-seed")
    assert other_seed.split_of_unit == first.split_of_unit
    assert {k: sorted(v) for k, v in other_seed.cells.items()} == {k: sorted(v) for k, v in first.cells.items()}
    assert other_seed.cells[(64, "TRAIN")] != first.cells[(64, "TRAIN")]
    a = lf.write_slice_label_free(first, tmp_path / "a", bindings=BINDINGS)
    b = lf.write_slice_label_free(again, tmp_path / "b", bindings=BINDINGS)
    assert a == b  # same bytes


def test_manifest_and_coverage_bodies(tmp_path: Path) -> None:
    res = _draw(_mix_pool())
    shas = lf.write_slice_label_free(res, tmp_path, bindings=BINDINGS, extra={"code_state": {"commit": "x"}})
    manifest = json.loads((tmp_path / "slice-manifest.json").read_text(encoding="utf-8"))
    report = json.loads((tmp_path / "coverage-report.json").read_text(encoding="utf-8"))
    assert set(shas) == {"slice-manifest.json", "coverage-report.json"}
    assert manifest["schema_version"] == "p1a-slice-v2" and manifest["mode"] == "LABEL_FREE"
    assert set(manifest) == set(lf._MANIFEST_KEYS_V2) | {"code_state"}
    assert set(manifest["cells"]) == {f"{t}|{s}" for t in (64, 256, 1024, 4096)
                                      for s in ("TRAIN", "SELECTION", "FINAL", "WARMUP")}
    assert set(manifest["bindings"]) == set(lf.BINDING_KEYS_V2)
    assert manifest["repeat_rule"] == {"rule": lf.REPEAT_RULE, "share": 0.10, "cap": 100}
    assert manifest["repeat_subset"]["64|TRAIN"] == manifest["cells"]["64|TRAIN"][:21]
    assert report["schema_version"] == "p1a-coverage-v2"
    assert report["empty_bins"] == [32, 128, 2048]
    assert report["gates"]["r3_12_train_prompts_per_mark"]["passed"] is True
    assert "h1" not in report and "distinct_families" not in report
    assert not any("F1" in key or "OTHER" in key for key in (*manifest["cells"], *report["counts"]))
    assert sum(report["realized_split_shares"].values()) == pytest.approx(1.0, abs=1e-5)


def test_write_refusals(tmp_path: Path) -> None:
    res = _draw(_mix_pool())
    with pytest.raises(ValueError, match="exactly the keys"):
        lf.write_slice_label_free(res, tmp_path, bindings={**BINDINGS, "labels_sha256": "3" * 64})
    with pytest.raises(ValueError, match="64-character lower-case hex"):
        lf.write_slice_label_free(res, tmp_path, bindings={**BINDINGS, "p1a_sha256": "XYZ"})
    with pytest.raises(ValueError, match="collide"):
        lf.write_slice_label_free(res, tmp_path, bindings=BINDINGS, extra={"cells": {}})
    assert not any(tmp_path.iterdir())
    lf.write_slice_label_free(res, tmp_path, bindings=BINDINGS)
    with pytest.raises(FileExistsError):
        lf.write_slice_label_free(res, tmp_path, bindings=BINDINGS)


def test_input_errors() -> None:
    pool = _mix_pool()
    with pytest.raises(ValueError, match="duplicate P1A unit id"):
        lf.draw_slice_label_free([*pool.records, pool.records[0]], pool.unit_map, pool.p1a())
    with pytest.raises(ValueError, match="has no partition unit"):
        lf.draw_slice_label_free(pool.records, {}, pool.p1a())
    with pytest.raises(ValueError, match="have no pool record"):
        lf.draw_slice_label_free(pool.records, pool.unit_map, pool.p1a() | {"ghost"})
    # a record outside P1A is ignored, whatever its length
    extra = [*pool.records, _rec("not-p1a", 64)]
    assert _draw(pool).p1a_prompts == lf.draw_slice_label_free(extra, pool.unit_map, pool.p1a()).p1a_prompts


def test_labelled_slice_is_unchanged_by_this_module() -> None:
    pool = _mix_pool()
    labelled = draw_slice(pool.records, pool.labels, pool.unit_map, pool.p1a())
    assert labelled.excluded["other"] == 4 * 41 and set(labelled.excluded) == {"other", "l_tokens_none", "out_of_bin"}
    assert all(len(key) == 3 for key in labelled.cells)
