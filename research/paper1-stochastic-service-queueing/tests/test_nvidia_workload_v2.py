"""Offline checks for the v3 slice-asset readers and the prompt bank v2 builder (Task 12)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

import pytest

from paper1.nvidia_workload import (
    PromptSpecRecord,
    SliceAssets,
    build_prompt_bank_v2,
    load_slice_assets,
    prompt_bank_v2_sha256,
)
from paper1.pilot_workload import canonical_json_bytes

# Copies of the slice constants (analysis/workload/slice_p1a.py); tests only.
L_BINS = {
    32: (24, 42),
    64: (48, 85),
    128: (96, 170),
    256: (192, 341),
    1024: (768, 1365),
    2048: (1536, 2730),
    4096: (3072, 5461),
}
SLICE_FAMILIES = ("F1", "F2", "F3", "F4", "F5")
SPLITS = ("TRAIN", "SELECTION", "FINAL", "WARMUP")
MIX_MARKS = ((64, 32), (256, 128), (1024, 256), (4096, 512))
_SHA = {
    "p1a_sha256": "1" * 64,
    "pool_manifest_sha256": "2" * 64,
    "labels_sha256": "3" * 64,
    "clusters_sha256": "4" * 64,
}


def synthetic_cells_and_texts(
    *,
    families: Sequence[str] = ("F1", "F2"),
    bins: Iterable[int] = (64, 256, 1024, 4096),
    per_split: int = 2,
) -> tuple[dict[str, list[str]], list[dict[str, object]]]:
    """Cells (manifest key format ``family|L|split``) and matching text rows, all four splits."""
    cells: dict[str, list[str]] = {}
    texts: list[dict[str, object]] = []
    for family in families:
        for target in bins:
            lo, _hi = L_BINS[target]
            for split in SPLITS:
                ids = [f"P1A-{family}-{target}-{split}-{i:02d}" for i in range(per_split)]
                cells[f"{family}|{target}|{split}"] = ids
                for i, unit_id in enumerate(ids):
                    texts.append(
                        {
                            "unit_id": unit_id,
                            "text": f"Prompt {unit_id} body.",
                            "l_tokens": lo + i,
                            "family": family,
                        }
                    )
    return cells, texts


def exact_fit_entries(target: int, split: str, count: int) -> list[dict[str, object]]:
    return [
        {
            "status": "EXACT_FIT",
            "target": target,
            "l_tokens": target,
            "prompt": f"Exact fit {target} {split} {i}.",
            "source_unit_ids": [f"P1A-SRC-{split}-{i:02d}"],
            "candidates_evaluated": 1 + i,
        }
        for i in range(count)
    ]


def make_slice_dir(
    tmp_path: Path,
    *,
    cells: Mapping[str, Sequence[str]],
    texts: Sequence[Mapping[str, object]],
    fixed: Mapping[str, object] | None = None,
    weights: Mapping[str, Mapping[str, float]] | None = None,
) -> Path:
    """Write the five slice files with their exact schemas; return the slice directory.

    ``cells`` uses the manifest key format ``family|L|split``; (family, L) pairs with no cell
    are declared EMPTY in the coverage report. ``fixed`` is the ``targets`` mapping of
    ``fixed-length.json`` (default: none). ``weights`` is the ``marks`` mapping of
    ``mix1-weights.json`` (default: equal weights over the non-EMPTY families of each mark).
    """
    slice_dir = tmp_path / "slice"
    slice_dir.mkdir(parents=True)
    present = {(key.split("|")[0], int(key.split("|")[1])) for key in cells}
    empty = [[f, t] for f in SLICE_FAMILIES for t in L_BINS if (f, t) not in present]
    split_of_unit = {
        f"PU-{unit_id}": key.split("|")[2] for key, ids in cells.items() for unit_id in ids
    }
    manifest = {
        "schema_version": "p1a-slice-v1",
        "seed": "paper1-p1a-slice-v1",
        "split_seed": "paper1-p1a-v1",
        "split_shares": {"TRAIN": 0.3, "SELECTION": 0.3, "FINAL": 0.3, "WARMUP": 0.1},
        "l_bins": {str(t): list(b) for t, b in L_BINS.items()},
        "min_prompts": 64,
        "mix_marks": [list(m) for m in MIX_MARKS],
        "split_of_unit": dict(sorted(split_of_unit.items())),
        "cells": {key: list(ids) for key, ids in cells.items()},
        "bindings": dict(_SHA),
    }
    coverage = {
        "schema_version": "p1a-coverage-v1",
        "seed": "paper1-p1a-slice-v1",
        "min_prompts": 64,
        "counts": {},
        "empty": empty,
    }
    fixed_length = {
        "schema_version": "p1a-fixed-length-v2",
        "targets": dict(fixed) if fixed is not None else {},
        "failures": [],
    }
    if weights is None:
        weights = {}
        for target, out in MIX_MARKS:
            fams = [f for f in SLICE_FAMILIES if (f, target) in present]
            weights[f"{target}|{out}"] = {f: 1.0 / len(fams) for f in fams}
    manifest_bytes = canonical_json_bytes(manifest)
    mix1 = {
        "schema_version": "p1a-mix1-weights-v1",
        "marks": {mark: dict(w) for mark, w in weights.items()},
        "family_shares_pool": {f: 0.2 for f in SLICE_FAMILIES},
        "bindings": {
            "labels_sha256": _SHA["labels_sha256"],
            "slice_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        },
    }
    (slice_dir / "slice-manifest.json").write_bytes(manifest_bytes)
    (slice_dir / "coverage-report.json").write_bytes(canonical_json_bytes(coverage))
    (slice_dir / "fixed-length.json").write_bytes(canonical_json_bytes(fixed_length))
    (slice_dir / "mix1-weights.json").write_bytes(canonical_json_bytes(mix1))
    (slice_dir / "pool-texts.jsonl").write_bytes(b"".join(canonical_json_bytes(dict(r)) for r in texts))
    return slice_dir


def _rewrite(path: Path, mutate) -> None:
    body = json.loads(path.read_bytes())
    mutate(body)
    path.write_bytes(canonical_json_bytes(body))


def _output_max() -> dict[int, int]:
    return {32: 16, 64: 32, 128: 64, 256: 128, 1024: 256, 2048: 1024, 4096: 512}


def test_prompt_spec_record_new_fields_default_none():
    rec = PromptSpecRecord(
        request_id="r", prompt_id="p", prompt_text="t", input_tokens=5, output_tokens_max=3
    )
    assert (rec.l_bin, rec.family, rec.prompt_source) == (None, None, None)
    assert rec.generation_mode == "FIXED_LENGTH" and rec.split is None
    full = PromptSpecRecord("r", "p", "t", 5, 3, "NATURAL_EOS", None, None, None, "TRAIN", 64, "F1", "p1a-v1")
    assert (full.l_bin, full.family, full.prompt_source) == (64, "F1", "p1a-v1")


def test_load_slice_assets_roundtrip(tmp_path):
    cells, texts = synthetic_cells_and_texts()
    fixed = {"64": {"TRAIN": {"needed": 2, "reserve": 5, "source_split": "TRAIN",
                               "entries": exact_fit_entries(64, "TRAIN", 3)}}}
    slice_dir = make_slice_dir(tmp_path, cells=cells, texts=texts, fixed=fixed)
    assets = load_slice_assets(slice_dir)
    assert isinstance(assets, SliceAssets)
    assert assets.manifest == json.loads((slice_dir / "slice-manifest.json").read_bytes())
    assert assets.coverage["schema_version"] == "p1a-coverage-v1"
    assert assets.fixed_length["targets"]["64"]["TRAIN"]["needed"] == 2
    assert assets.mix1_weights["schema_version"] == "p1a-mix1-weights-v1"
    assert set(assets.texts) == {r["unit_id"] for r in texts}
    assert assets.texts["P1A-F1-64-FINAL-01"]["l_tokens"] == 49
    parsed = assets.cells()
    assert parsed[("F2", 4096, "WARMUP")] == ("P1A-F2-4096-WARMUP-00", "P1A-F2-4096-WARMUP-01")
    assert len(parsed) == 2 * 4 * 4


def test_load_slice_assets_rejects_vault_or_unknown_id(tmp_path):
    cells, texts = synthetic_cells_and_texts()

    def fresh(name: str, cells=cells, texts=texts, fixed=None) -> Path:
        return make_slice_dir(tmp_path / name, cells=cells, texts=texts, fixed=fixed)

    # A vault id inside a cell (and its text row).
    vault_cells = {k: list(v) for k, v in cells.items()}
    vault_cells["F1|64|TRAIN"][0] = "VAULT-B-0001"
    vault_texts = [dict(r) for r in texts]
    vault_texts[0]["unit_id"] = "VAULT-B-0001"
    with pytest.raises(ValueError, match="VAULT"):
        load_slice_assets(fresh("vault-cell", cells=vault_cells, texts=vault_texts))
    # A vault partition string in split_of_unit.
    d = fresh("vault-partition")
    _rewrite(d / "slice-manifest.json", lambda b: b["split_of_unit"].update({"VAULT-P2-u9": "TRAIN"}))
    with pytest.raises(ValueError, match="VAULT"):
        load_slice_assets(d)
    # A vault source in an exact-fit entry.
    entries = exact_fit_entries(64, "TRAIN", 2)
    entries[1]["source_unit_ids"] = ["VAULT-P3-7"]
    with pytest.raises(ValueError, match="VAULT"):
        load_slice_assets(fresh("vault-fixed", fixed={"64": {"TRAIN": {
            "needed": 1, "reserve": 5, "source_split": "TRAIN", "entries": entries}}}))
    # A cell id with no text row.
    with pytest.raises(ValueError, match="P1A-F2-256-FINAL-01"):
        load_slice_assets(fresh("missing-text", texts=[r for r in texts if r["unit_id"] != "P1A-F2-256-FINAL-01"]))
    # A text row for an id that no cell lists.
    extra = [*texts, {"unit_id": "P1A-UNLISTED", "text": "x", "l_tokens": 50, "family": "F1"}]
    with pytest.raises(ValueError, match="P1A-UNLISTED"):
        load_slice_assets(fresh("unknown-text", texts=extra))
    # The same id in two cells.
    dup_cells = {k: list(v) for k, v in cells.items()}
    dup_cells["F1|64|SELECTION"].append("P1A-F1-64-TRAIN-00")
    with pytest.raises(ValueError, match="P1A-F1-64-TRAIN-00"):
        load_slice_assets(fresh("dup-cell", cells=dup_cells))
    # An exact-fit source that a cell of another split lists.
    cross = exact_fit_entries(64, "TRAIN", 1)
    cross[0]["source_unit_ids"] = ["P1A-F1-64-FINAL-00"]
    with pytest.raises(ValueError, match="P1A-F1-64-FINAL-00"):
        load_slice_assets(fresh("cross-split", fixed={"64": {"TRAIN": {
            "needed": 1, "reserve": 5, "source_split": "TRAIN", "entries": cross}}}))
    # A schema mismatch in each of the five files.
    for name, key, value in (
        ("slice-manifest.json", "schema_version", "p1a-slice-v0"),
        ("coverage-report.json", "schema_version", "p1a-coverage-v0"),
        ("fixed-length.json", "schema_version", "p1a-fixed-length-v1"),
        ("mix1-weights.json", "schema_version", "p1a-mix1-weights-v0"),
    ):
        d = fresh(f"schema-{name}")
        _rewrite(d / name, lambda b, key=key, value=value: b.update({key: value}))
        with pytest.raises(ValueError, match="schema"):
            load_slice_assets(d)
    d = fresh("schema-texts")
    lines = (d / "pool-texts.jsonl").read_text(encoding="utf-8").splitlines()
    row = json.loads(lines[0])
    row["extra"] = 1
    lines[0] = json.dumps(row)
    (d / "pool-texts.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="pool-texts"):
        load_slice_assets(d)


def test_load_slice_assets_rejects_out_of_bin_and_bad_weights(tmp_path):
    cells, texts = synthetic_cells_and_texts()
    # A text row outside the bin of its cell (64 bin is 48..85).
    bad = [dict(r) for r in texts]
    idx = next(i for i, r in enumerate(bad) if r["unit_id"] == "P1A-F2-64-SELECTION-01")
    bad[idx]["l_tokens"] = 86
    with pytest.raises(ValueError, match="P1A-F2-64-SELECTION-01"):
        load_slice_assets(make_slice_dir(tmp_path / "oob", cells=cells, texts=bad))
    # A text row whose family is not its cell's family.
    fam = [dict(r) for r in texts]
    fam[0]["family"] = "F3"
    with pytest.raises(ValueError, match=str(fam[0]["unit_id"])):
        load_slice_assets(make_slice_dir(tmp_path / "fam", cells=cells, texts=fam))
    good = {f"{t}|{o}": {"F1": 0.5, "F2": 0.5} for t, o in MIX_MARKS}
    # Weights that do not sum to 1 over the non-EMPTY families.
    off = {k: dict(v) for k, v in good.items()}
    off["256|128"] = {"F1": 0.5, "F2": 0.4999}
    with pytest.raises(ValueError, match="256\\|128"):
        load_slice_assets(make_slice_dir(tmp_path / "sum", cells=cells, texts=texts, weights=off))
    # Within tolerance passes.
    near = {k: dict(v) for k, v in good.items()}
    near["64|32"] = {"F1": 0.5, "F2": 0.5 + 5e-10}
    load_slice_assets(make_slice_dir(tmp_path / "near", cells=cells, texts=texts, weights=near))
    # Weight on a family whose cell is EMPTY at that mark (F3 has no cell at L = 1024).
    empty_fam = {k: dict(v) for k, v in good.items()}
    empty_fam["1024|256"] = {"F1": 0.4, "F2": 0.4, "F3": 0.2}
    with pytest.raises(ValueError, match="F3"):
        load_slice_assets(make_slice_dir(tmp_path / "empty", cells=cells, texts=texts, weights=empty_fam))
    # A missing mark.
    missing = {k: v for k, v in good.items() if k != "4096|512"}
    with pytest.raises(ValueError, match="marks"):
        load_slice_assets(make_slice_dir(tmp_path / "mark", cells=cells, texts=texts, weights=missing))
    # A slice-manifest binding that does not match the manifest file.
    d = make_slice_dir(tmp_path / "binding", cells=cells, texts=texts)
    _rewrite(d / "mix1-weights.json", lambda b: b["bindings"].update({"slice_manifest_sha256": "0" * 64}))
    with pytest.raises(ValueError, match="slice_manifest_sha256"):
        load_slice_assets(d)
    # Duplicate source_unit_ids tuples inside one (L, split) block of fixed-length.json.
    entries = exact_fit_entries(64, "TRAIN", 3)
    entries[2]["source_unit_ids"] = list(entries[0]["source_unit_ids"])
    fixed = {"64": {"TRAIN": {"needed": 1, "reserve": 5, "source_split": "TRAIN", "entries": entries}}}
    with pytest.raises(ValueError, match="duplicate"):
        load_slice_assets(make_slice_dir(tmp_path / "dupfix", cells=cells, texts=texts, fixed=fixed))
    # An exact-fit entry whose l_tokens differs from its target.
    entries = exact_fit_entries(64, "TRAIN", 1)
    entries[0]["l_tokens"] = 63
    fixed = {"64": {"TRAIN": {"needed": 1, "reserve": 5, "source_split": "TRAIN", "entries": entries}}}
    with pytest.raises(ValueError, match="EXACT_FIT"):
        load_slice_assets(make_slice_dir(tmp_path / "xfl", cells=cells, texts=texts, fixed=fixed))


def test_build_prompt_bank_v2_rows_and_sha(tmp_path):
    cells, texts = synthetic_cells_and_texts()
    # More entries than needed + reserve are kept, in stored order (ruling R7).
    fixed = {
        "64": {
            "TRAIN": {"needed": 1, "reserve": 1, "source_split": "TRAIN",
                      "entries": exact_fit_entries(64, "TRAIN", 3)},
            "FINAL": {"needed": 1, "reserve": 5, "source_split": "FINAL",
                      "entries": exact_fit_entries(64, "FINAL", 1)},
        }
    }
    assets = load_slice_assets(make_slice_dir(tmp_path, cells=cells, texts=texts, fixed=fixed))
    rows = build_prompt_bank_v2(assets, output_max_by_l=_output_max())
    assert len(rows) == len(texts) + 4
    keys = {
        "prompt_id", "prompt_text", "input_tokens", "l_bin", "family", "split", "prompt_source",
        "output_tokens_max", "target_l", "source_unit_ids", "prompt_sha256",
    }
    assert all(set(r) == keys for r in rows)
    assert [r["prompt_id"] for r in rows] == sorted(r["prompt_id"] for r in rows)
    by_id = {r["prompt_id"]: r for r in rows}
    text_by_id = {r["unit_id"]: r for r in texts}
    for unit_id, src in text_by_id.items():
        row = by_id[unit_id]
        assert row["input_tokens"] == src["l_tokens"] and row["prompt_text"] == src["text"]
        assert row["family"] == src["family"] and row["prompt_source"] == "p1a-v1"
        assert row["target_l"] is None and row["source_unit_ids"] is None
        assert row["prompt_sha256"] == hashlib.sha256(str(src["text"]).encode("utf-8")).hexdigest()
    final = by_id["P1A-F1-1024-FINAL-01"]
    assert (final["split"], final["l_bin"], final["output_tokens_max"]) == ("FINAL", 1024, 256)
    assert final["input_tokens"] == 769
    assert sum(r["split"] == "FINAL" and r["prompt_source"] == "p1a-v1" for r in rows) == 16
    xf = by_id["xf-64-TRAIN-002"]
    assert xf == {
        "prompt_id": "xf-64-TRAIN-002",
        "prompt_text": "Exact fit 64 TRAIN 2.",
        "input_tokens": 64,
        "l_bin": 64,
        "family": None,
        "split": "TRAIN",
        "prompt_source": "exact-fit",
        "output_tokens_max": 32,
        "target_l": 64,
        "source_unit_ids": ["P1A-SRC-TRAIN-02"],
        "prompt_sha256": hashlib.sha256(b"Exact fit 64 TRAIN 2.").hexdigest(),
    }
    assert by_id["xf-64-FINAL-000"]["split"] == "FINAL"
    expected = b"".join(
        json.dumps(r, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode() + b"\n"
        for r in rows
    )
    assert prompt_bank_v2_sha256(rows) == hashlib.sha256(expected).hexdigest()
    assert build_prompt_bank_v2(assets, output_max_by_l=_output_max()) == rows
    partial = {k: v for k, v in _output_max().items() if k != 4096}
    with pytest.raises(ValueError, match="4096"):
        build_prompt_bank_v2(assets, output_max_by_l=partial)
