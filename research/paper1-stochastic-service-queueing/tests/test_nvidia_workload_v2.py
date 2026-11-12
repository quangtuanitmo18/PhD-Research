"""Offline checks for the v3 slice-asset readers and the prompt bank v2 builder (Task 12)."""

from __future__ import annotations

import hashlib
import json
import os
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

ROOT = Path(__file__).resolve().parents[1]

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
            lo, hi = L_BINS[target]
            for split in SPLITS:
                ids = [f"P1A-{family}-{target}-{split}-{i:02d}" for i in range(per_split)]
                cells[f"{family}|{target}|{split}"] = ids
                for i, unit_id in enumerate(ids):
                    texts.append(
                        {
                            "unit_id": unit_id,
                            "text": f"Prompt {unit_id} body.",
                            "l_tokens": lo + i % (hi - lo + 1),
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
    p1a_ids: Iterable[str] | None = None,
) -> Path:
    """Write the six slice files with their exact schemas; return the slice directory.

    ``cells`` uses the manifest key format ``family|L|split``; (family, L) pairs with no cell
    are declared EMPTY in the coverage report. ``fixed`` is the ``targets`` mapping of
    ``fixed-length.json`` (default: none). ``weights`` is the ``marks`` mapping of
    ``mix1-weights.json`` (default: equal weights over the non-EMPTY families of each mark).
    ``p1a_ids`` are the ``P1A.json`` unit ids (default: every cell id and exact-fit source);
    the manifest's ``p1a_sha256`` binding is the sha256 of the written ``P1A.json``.
    """
    slice_dir = tmp_path / "slice"
    slice_dir.mkdir(parents=True)
    present = {(key.split("|")[0], int(key.split("|")[1])) for key in cells}
    empty = [[f, t] for f in SLICE_FAMILIES for t in L_BINS if (f, t) not in present]
    if p1a_ids is None:
        sources = [
            u
            for by_split in (fixed or {}).values()
            for block in by_split.values()
            for entry in block["entries"]
            for u in entry["source_unit_ids"]
        ]
        p1a_ids = {u for ids in cells.values() for u in ids} | set(sources)
    p1a_bytes = canonical_json_bytes(
        {"partition": "P1A", "schema_version": "pool-partition-v1", "unit_ids": sorted(p1a_ids)}
    )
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
        "bindings": {"p1a_sha256": hashlib.sha256(p1a_bytes).hexdigest(), **_SHA},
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
    (slice_dir / "P1A.json").write_bytes(p1a_bytes)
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
                               "entries": exact_fit_entries(64, "TRAIN", 7)}}}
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

    # A partition label inside a cell id (defence-in-depth scan; real vault ids are caught by
    # the P1A membership checks in test_load_slice_assets_refusals).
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
    entries = exact_fit_entries(64, "TRAIN", 6)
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
    cross = exact_fit_entries(64, "TRAIN", 6)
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
    entries = exact_fit_entries(64, "TRAIN", 6)
    entries[2]["source_unit_ids"] = list(entries[0]["source_unit_ids"])
    fixed = {"64": {"TRAIN": {"needed": 1, "reserve": 5, "source_split": "TRAIN", "entries": entries}}}
    with pytest.raises(ValueError, match="duplicate"):
        load_slice_assets(make_slice_dir(tmp_path / "dupfix", cells=cells, texts=texts, fixed=fixed))
    # An exact-fit entry whose l_tokens differs from its target.
    entries = exact_fit_entries(64, "TRAIN", 6)
    entries[0]["l_tokens"] = 63
    fixed = {"64": {"TRAIN": {"needed": 1, "reserve": 5, "source_split": "TRAIN", "entries": entries}}}
    with pytest.raises(ValueError, match="EXACT_FIT"):
        load_slice_assets(make_slice_dir(tmp_path / "xfl", cells=cells, texts=texts, fixed=fixed))


def test_build_prompt_bank_v2_rows_and_sha(tmp_path):
    cells, texts = synthetic_cells_and_texts()
    # More entries than needed + reserve are kept, in stored order (ruling R7).
    fixed = {
        "64": {
            "TRAIN": {"needed": 1, "reserve": 5, "source_split": "TRAIN",
                      "entries": exact_fit_entries(64, "TRAIN", 7)},
            "FINAL": {"needed": 1, "reserve": 5, "source_split": "FINAL",
                      "entries": exact_fit_entries(64, "FINAL", 6)},
        }
    }
    assets = load_slice_assets(make_slice_dir(tmp_path, cells=cells, texts=texts, fixed=fixed))
    rows = build_prompt_bank_v2(assets, output_max_by_l=_output_max())
    assert len(rows) == len(texts) + 13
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


# ---- refusal table (review round 1, I1-I3): each row is one small mutation of a valid dir ----


def _valid_slice_dir(tmp_path: Path) -> Path:
    cells, texts = synthetic_cells_and_texts()
    fixed = {"64": {"TRAIN": {"needed": 2, "reserve": 5, "source_split": "TRAIN",
                              "entries": exact_fit_entries(64, "TRAIN", 7)}}}
    return make_slice_dir(tmp_path, cells=cells, texts=texts, fixed=fixed)


def _json(name: str, mutate):
    def apply(d: Path) -> None:
        _rewrite(d / name, mutate)
    return apply


def _texts(mutate):
    def apply(d: Path) -> None:
        path = d / "pool-texts.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        lines = mutate(rows)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return apply


def _set_texts_l_tokens(unit_id: str, value: int):
    def mutate(rows):
        for row in rows:
            if row["unit_id"] == unit_id:
                row["l_tokens"] = value
        return [json.dumps(r) for r in rows]
    return _texts(mutate)


def _rebind_p1a(d: Path, body: dict) -> None:
    """Rewrite P1A.json and keep the manifest and mix1 bindings consistent with it."""
    p1a_bytes = canonical_json_bytes(body)
    (d / "P1A.json").write_bytes(p1a_bytes)
    _rewrite(d / "slice-manifest.json",
             lambda b: b["bindings"].update({"p1a_sha256": hashlib.sha256(p1a_bytes).hexdigest()}))
    manifest_sha = hashlib.sha256((d / "slice-manifest.json").read_bytes()).hexdigest()
    _rewrite(d / "mix1-weights.json",
             lambda b: b["bindings"].update({"slice_manifest_sha256": manifest_sha}))


def _p1a(mutate):
    def apply(d: Path) -> None:
        body = json.loads((d / "P1A.json").read_bytes())
        mutate(body)
        _rebind_p1a(d, body)
    return apply


def _drop_p1a_id(unit_id: str):
    return _p1a(lambda b: b.update({"unit_ids": [u for u in b["unit_ids"] if u != unit_id]}))


def _block(mutate):
    return _json("fixed-length.json", lambda b: mutate(b["targets"]["64"]["TRAIN"]))


def _mark(mark: str, weights: dict):
    return _json("mix1-weights.json", lambda b: b["marks"].update({mark: weights}))


_REFUSALS = [
    # P1A membership (ruling R10)
    ("p1a_missing_file", lambda d: (d / "P1A.json").unlink(), "P1A.json: missing"),
    ("p1a_sha_mismatch", lambda d: (d / "P1A.json").write_bytes(b'{"x":1}\n'), "p1a_sha256"),
    ("p1a_wrong_partition", _p1a(lambda b: b.update({"partition": "OPEN"})), "P1A partition"),
    ("p1a_wrong_schema", _p1a(lambda b: b.update({"schema_version": "x"})), "schema"),
    ("cell_id_not_in_p1a", _drop_p1a_id("P1A-F2-1024-SELECTION-01"), "P1A-F2-1024-SELECTION-01"),
    ("source_not_in_p1a", _drop_p1a_id("P1A-SRC-TRAIN-03"), "P1A-SRC-TRAIN-03"),
    # manifest
    ("manifest_missing_key", _json("slice-manifest.json", lambda b: b.pop("seed")), "missing keys"),
    ("manifest_extra_binding",
     _json("slice-manifest.json", lambda b: b["bindings"].update({"x_sha256": "5" * 64})),
     "bindings must be exactly"),
    ("manifest_bad_binding_hex",
     _json("slice-manifest.json", lambda b: b["bindings"].update({"clusters_sha256": "Z" * 64})),
     "bindings must be exactly"),
    ("manifest_l_bins_differ",
     _json("slice-manifest.json", lambda b: b["l_bins"].update({"64": [48, 86]})), "l_bins"),
    ("manifest_bad_split_value",
     _json("slice-manifest.json", lambda b: b["split_of_unit"].update({"PU-x": "TEST"})),
     "has split"),
    ("manifest_bad_cell_family",
     _json("slice-manifest.json", lambda b: b["cells"].update({"F9|64|TRAIN": []})),
     "family\\|L\\|split"),
    ("manifest_bad_cell_bin",
     _json("slice-manifest.json", lambda b: b["cells"].update({"F1|65|TRAIN": []})),
     "unknown L bin"),
    ("manifest_cell_not_strings",
     _json("slice-manifest.json", lambda b: b["cells"].update({"F1|64|TRAIN": [1]})),
     "prompt id strings"),
    # coverage
    ("coverage_empty_not_list",
     _json("coverage-report.json", lambda b: b.update({"empty": {}})), "'empty' must be a list"),
    ("coverage_malformed_pair",
     _json("coverage-report.json", lambda b: b["empty"].append(["F9", 64])), "malformed EMPTY"),
    ("coverage_empty_with_cells",
     _json("coverage-report.json", lambda b: b["empty"].append(["F1", 64])), "declared EMPTY"),
    ("coverage_nonempty_missing_split",
     _json("slice-manifest.json", lambda b: b["cells"].pop("F1|64|WARMUP")), "lacks splits"),
    ("coverage_nested_text_not_exempt",
     _json("coverage-report.json", lambda b: b.update({"extra": {"text": "VAULT-B"}})), "VAULT"),
    # pool texts
    ("texts_duplicate_row", _texts(lambda rows: [json.dumps(r) for r in [*rows, rows[0]]]),
     "duplicate row"),
    ("texts_not_json", _texts(lambda rows: [*(json.dumps(r) for r in rows), "{"]), "not JSON"),
    ("texts_below_lower_edge", _set_texts_l_tokens("P1A-F1-256-TRAIN-00", 191), "outside the bin"),
    ("texts_above_upper_edge", _set_texts_l_tokens("P1A-F1-256-TRAIN-00", 342), "outside the bin"),
    # fixed length v2
    ("fixed_target_not_bin",
     _json("fixed-length.json", lambda b: b["targets"].update({"65": b["targets"].pop("64")})),
     "not a slice L bin"),
    ("fixed_unknown_split",
     _json("fixed-length.json",
           lambda b: b["targets"]["64"].update({"TEST": b["targets"]["64"].pop("TRAIN")})),
     "unknown split"),
    ("fixed_needed_zero", _block(lambda blk: blk.update({"needed": 0})), "needed >= 1"),
    ("fixed_source_split_mismatch", _block(lambda blk: blk.update({"source_split": "FINAL"})),
     "needed >= 1"),
    ("fixed_entries_not_list", _block(lambda blk: blk.update({"entries": {}})), "needed >= 1"),
    ("fixed_reserve_formula", _block(lambda blk: blk.update({"reserve": 6})), "reserve 6"),
    ("fixed_short_block", _block(lambda blk: blk["entries"].pop()), "entries < needed 2"),
    ("fixed_bad_status", _block(lambda blk: blk["entries"][0].update({"status": "NEAR_FIT"})),
     "EXACT_FIT"),
    ("fixed_nested_text_not_exempt",
     _block(lambda blk: blk.update({"note": {"prompt": "VAULT-P2"}})), "VAULT"),
    # mix1 weights
    ("mix1_labels_binding",
     _json("mix1-weights.json", lambda b: b["bindings"].update({"labels_sha256": "9" * 64})),
     "labels_sha256"),
    ("mix1_family_shares_missing",
     _json("mix1-weights.json", lambda b: b.pop("family_shares_pool")), "family_shares_pool"),
    ("mix1_nonempty_family_missing", _mark("64|32", {"F1": 1.0}), "lacks non-EMPTY"),
    ("mix1_unknown_family", _mark("64|32", {"F1": 0.5, "F2": 0.5, "F9": 0.0}), "EMPTY or unknown"),
    ("mix1_negative_weight", _mark("64|32", {"F1": 1.5, "F2": -0.5}), "finite and >= 0"),
]


@pytest.mark.parametrize(("mutate", "match"), [r[1:] for r in _REFUSALS], ids=[r[0] for r in _REFUSALS])
def test_load_slice_assets_refusals(tmp_path, mutate, match):
    slice_dir = _valid_slice_dir(tmp_path)
    load_slice_assets(slice_dir)  # the unmutated directory is accepted
    mutate(slice_dir)
    with pytest.raises(ValueError, match=match):
        load_slice_assets(slice_dir)


def test_load_slice_assets_accepts_bin_edges(tmp_path):
    slice_dir = _valid_slice_dir(tmp_path)
    _set_texts_l_tokens("P1A-F1-256-TRAIN-00", 192)(slice_dir)
    _set_texts_l_tokens("P1A-F1-256-TRAIN-01", 341)(slice_dir)
    texts = load_slice_assets(slice_dir).texts
    assert (texts["P1A-F1-256-TRAIN-00"]["l_tokens"], texts["P1A-F1-256-TRAIN-01"]["l_tokens"]) == (192, 341)


# ---- Task 5: v3 prompt assignment in build_assets ----

V3_PILOT_PATH = ROOT / "configs" / "nvidia-campaign-v3-pilot.toml"
V1_CAMPAIGN_PATH = ROOT / "configs" / "nvidia-campaign-v1.toml"
V2_PILOT_PATH = ROOT / "configs" / "nvidia-campaign-v2-pilot.toml"
# Manifest sha256 of the synthetic-fixture builds below, pinned at 06a16cb (before Task 5).
# They hold only while FixtureTokenizer is imported as tests.test_nvidia_workload: the
# manifest records adapter_provenance.library = type(tokenizer).__module__.
# The release-assets-v1 manifest (ae468d4d...) cannot be rebuilt here: it needs the real
# Qwen tokenizer through transformers, which the test runtime does not install.
V1_FIXTURE_MANIFEST_SHA256 = "cd24a15af5dbe2a544f142b05074477c7dc5799001364c2b6daacf6634a3e7a7"
V2_PILOT_FIXTURE_MANIFEST_SHA256 = "99a02d9899020eab0f22e6387b76599a1817912bb8ae37a956ab8f005cda346c"
V3_FAMILIES = ("F1", "F2", "F3")
V3_BINS = (64, 256, 1024, 4096)
V3_PER_SPLIT = 64  # MIN_PROMPTS: the R4(c) floor applies to every served TRAIN/SELECTION cell
V3_OUTPUT_MAX_BY_L = {32: 16, 64: 1024, 128: 64, 256: 128, 1024: 256, 2048: 512, 4096: 512}
V3_ROW_KEYS = {
    "phase", "run_id", "attempt_index", "request_id", "split", "input_tokens", "l_bin",
    "family", "output_tokens_max", "prompt_id", "prompt_source", "arrival_mode",
    "schedule_mapping",
}
V3_OPEN_KEYS = {"unit_rate_exponential_increment", "integrated_intensity_draw"}
INVENTORY_NAMES = (
    "measurement-closed-inventory.jsonl",
    "measurement-open-skeleton.jsonl",
    "warmup-closed-inventory.jsonl",
    "warmup-open-skeleton.jsonl",
)
SLICE_FILE_NAMES = (
    "P1A.json", "coverage-report.json", "fixed-length.json", "mix1-weights.json",
    "pool-texts.jsonl", "slice-manifest.json",
)


def _v3_slice(
    tmp_path: Path, *, weights=None, bins=V3_BINS, per_split: int = V3_PER_SPLIT
) -> Path:
    """Three families over ``bins``, F3 EMPTY at 4096; fixed blocks needed 3 + reserve 5."""
    cells, texts = synthetic_cells_and_texts(
        families=V3_FAMILIES, bins=bins, per_split=per_split
    )
    cells = {k: v for k, v in cells.items() if not k.startswith("F3|4096|")}
    texts = [r for r in texts if not str(r["unit_id"]).startswith("P1A-F3-4096-")]
    fixed = {
        str(target): {
            split: {"needed": 3, "reserve": 5, "source_split": split,
                    "entries": exact_fit_entries(target, split, 8)}
            for split in SPLITS
        }
        for target in bins
    }
    return make_slice_dir(tmp_path, cells=cells, texts=texts, fixed=fixed, weights=weights)


def _v3_build(
    tmp_path: Path, *, campaign=None, slice_dir=None, dropped=None, name="assets", snapshots=None
):
    from paper1.nvidia_contract import load_campaign
    from paper1.nvidia_workload import AssetBuildConfig, build_assets
    from tests.test_nvidia_workload import _synthetic_snapshot

    tmp_path = Path(os.path.realpath(tmp_path))
    work = tmp_path / f"{name}-work"
    work.mkdir(parents=True)
    source = work / "source"
    source.mkdir()
    (source / "harness.py").write_text("VALUE = 1\n", encoding="utf-8")
    config = AssetBuildConfig(
        campaign=campaign if campaign is not None else load_campaign(V3_PILOT_PATH),
        source_root=source,
        source_allowlist=("harness.py",),
        tokenizer_label="synthetic-test-fixture-not-qwen-evidence",
        slice_dir=slice_dir if slice_dir is not None else _v3_slice(work),
    )
    if snapshots is None:
        snapshots = {
            m: _synthetic_snapshot(work / "snapshots", m) for m in ("main7b", "external3b")
        }
    kwargs = {} if dropped is None else {"dropped_prompt_ids": frozenset(dropped)}
    return build_assets(config, snapshots, tmp_path / name, **kwargs)


def _rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _run_rows(manifest, run_id: str, phase: str = "MEASUREMENT") -> list[dict]:
    workloads = manifest.root / "workloads"
    names = [n for n in INVENTORY_NAMES if n.startswith(phase.lower())]
    return [r for n in names for r in _rows(workloads / n) if r["run_id"] == run_id]


def _bank(manifest) -> dict[str, dict]:
    return {r["prompt_id"]: r for r in _rows(manifest.root / "workloads" / "prompt-bank-v2.jsonl")}


def _run_id(cell: str, mode: str, seed: int) -> str:
    stage = {"P": "E1", "Q": "E2", "R": "OPEN-DEV", "D": "PILOT"}[cell[0]]
    return f"nvidia-campaign-v3-pilot-main7b-{stage}-{cell}-{mode}-seed{seed}"


def test_build_assets_v3_writes_bank_and_inventories(tmp_path):
    from paper1.nvidia_contract import expand_runs, load_campaign

    manifest = _v3_build(tmp_path)
    workloads = manifest.root / "workloads"
    slice_src = Path(os.path.realpath(tmp_path)) / "assets-work" / "slice"
    # bank: exactly build_prompt_bank_v2 over the slice, canonical JSONL
    assets = load_slice_assets(slice_src)
    expected_bank = build_prompt_bank_v2(assets, output_max_by_l=V3_OUTPUT_MAX_BY_L)
    bank_bytes = (workloads / "prompt-bank-v2.jsonl").read_bytes()
    assert bank_bytes == b"".join(canonical_json_bytes(r) for r in expected_bank)
    assert not (workloads / "prompt-bank.json").exists()
    assert manifest.prompt_bank_path == workloads / "prompt-bank-v2.jsonl"
    # slice copied verbatim
    assert sorted(p.name for p in (workloads / "slice").iterdir()) == sorted(SLICE_FILE_NAMES)
    for name in SLICE_FILE_NAMES:
        assert (workloads / "slice" / name).read_bytes() == (slice_src / name).read_bytes()
    for name in ("campaign.json", "tokenizer-input-receipt.json"):
        assert (workloads / name).is_file()
    assert (manifest.root / "snapshots" / "main7b").is_dir()
    assert (manifest.root / "source" / "harness.py").is_file()
    # manifest keys
    raw = json.loads(manifest.manifest_path.read_bytes())
    assert raw["prompt_bank_policy"] == {
        "version": "nvidia-prompt-bank-v3-p1a",
        "selection": "seeded_prefix_per_family_bin_split",
        "family_mix_isolated": "ALL_NON_EMPTY_EQUAL",
    }
    assert raw["prompt_bank_v2_sha256"] == prompt_bank_v2_sha256(expected_bank)
    assert raw["slice_bindings"]["p1a_sha256"] == assets.manifest["bindings"]["p1a_sha256"]
    assert raw["mix1_weights_sha256"] == hashlib.sha256(
        (slice_src / "mix1-weights.json").read_bytes()
    ).hexdigest()
    assert raw["mix2_weights_sha256"] is None
    assert raw["empty_cells"] == [list(e) for e in assets.coverage["empty"]]
    assert raw["tokenizer_equivalent"] is True
    assert raw["exact_fit_replacements"] == []
    assert raw["dropped_prompt_ids"] == [] and raw["dropped_prompts"] == {}
    # inventories
    runs = expand_runs(load_campaign(V3_PILOT_PATH))
    bank = _bank(manifest)
    counts = {}
    for name in INVENTORY_NAMES:
        rows = _rows(workloads / name)
        counts[name] = len(rows)
        for row in rows:
            open_loop = "open" in name
            assert set(row) == (V3_ROW_KEYS | V3_OPEN_KEYS if open_loop else V3_ROW_KEYS)
            prompt = bank[row["prompt_id"]]
            assert row["split"] == prompt["split"]
            assert (row["input_tokens"], row["l_bin"], row["family"], row["prompt_source"]) == (
                prompt["input_tokens"], prompt["l_bin"], prompt["family"], prompt["prompt_source"]
            )
            assert row["phase"] == ("WARMUP" if name.startswith("warmup") else "MEASUREMENT")
            if row["phase"] == "WARMUP":
                assert row["split"] == "WARMUP"
    assert counts[INVENTORY_NAMES[0]] + counts[INVENTORY_NAMES[1]] == sum(
        r.attempt_budget for r in runs
    )
    assert counts[INVENTORY_NAMES[2]] + counts[INVENTORY_NAMES[3]] == sum(
        r.warmup_attempt_ceiling for r in runs
    )
    for run in runs:
        rows = _run_rows(manifest, run.run_id)
        assert len(rows) == run.attempt_budget
        assert {r["split"] for r in rows} == {run.split.value}
        if run.input_tokens is not None:
            assert {r["l_bin"] for r in rows} == {run.input_tokens}
            assert {r["output_tokens_max"] for r in rows} == {run.output_max_tokens}
            source = "exact-fit" if run.generation_mode.value == "FIXED_LENGTH" else "p1a-v1"
            assert {r["prompt_source"] for r in rows} == {source}
            if source == "exact-fit":
                assert {r["input_tokens"] for r in rows} == {run.input_tokens}
        else:
            assert {r["prompt_source"] for r in rows} == {"p1a-v1"}


def test_natural_eos_cycles_prefix_order_without_crossing_splits(tmp_path):
    manifest = _v3_build(tmp_path)
    assets = load_slice_assets(Path(os.path.realpath(tmp_path)) / "assets-work" / "slice")
    cells = assets.cells()
    for cell, target, families in (("P02", 64, V3_FAMILIES), ("P05", 4096, ("F1", "F2"))):
        run_id = _run_id(cell, "NATURAL_EOS", 11)
        for phase, split in (("MEASUREMENT", "TRAIN"), ("WARMUP", "WARMUP")):
            rows = _run_rows(manifest, run_id, phase)
            assert len(rows) == 220  # far more than 5 prompts per (family, bin, split) cell
            k = len(families)
            cycle = [r["family"] for r in rows[:k]]
            assert sorted(cycle) == sorted(families)  # EMPTY family F3 never used at 4096
            assert [r["family"] for r in rows] == [cycle[i % k] for i in range(len(rows))]
            for family in families:
                ids = cells[(family, target, split)]
                used = [r["prompt_id"] for r in rows if r["family"] == family]
                assert used == [ids[j % len(ids)] for j in range(len(used))]
            assert {r["split"] for r in rows} == {split}
    # SELECTION run draws only SELECTION prompts, in the same prefix order
    rows = _run_rows(manifest, _run_id("P02", "NATURAL_EOS", 47))
    assert {r["split"] for r in rows} == {"SELECTION"}
    first = [r for r in rows if r["family"] == "F1"][:V3_PER_SPLIT]
    assert [r["prompt_id"] for r in first] == list(cells[("F1", 64, "SELECTION")])
    # Q01 (no family_mix in the config) behaves as ALL_NON_EMPTY
    rows = _run_rows(manifest, _run_id("Q01", "NATURAL_EOS", 11))
    assert {r["family"] for r in rows} == set(V3_FAMILIES)


def test_fixed_length_reserve_replacement_and_exhaustion(tmp_path):
    manifest = _v3_build(tmp_path, dropped={"xf-64-TRAIN-001"})
    rows = _run_rows(manifest, _run_id("P02", "FIXED_LENGTH", 11))
    active = ["xf-64-TRAIN-000", "xf-64-TRAIN-002", "xf-64-TRAIN-003"]
    assert [r["prompt_id"] for r in rows] == [active[i % 3] for i in range(len(rows))]
    assert {r["input_tokens"] for r in rows} == {64}
    # the SELECTION block is untouched: the first `needed` entries, cycling
    rows = _run_rows(manifest, _run_id("P02", "FIXED_LENGTH", 47))
    assert [r["prompt_id"] for r in rows[:6]] == [f"xf-64-SELECTION-{i % 3:03d}" for i in range(6)]
    raw = json.loads(manifest.manifest_path.read_bytes())
    assert raw["exact_fit_replacements"] == [
        {"block": "64|TRAIN", "prompt_id_dropped": "xf-64-TRAIN-001",
         "prompt_id_used": "xf-64-TRAIN-003"}
    ]
    assert raw["dropped_prompt_ids"] == ["xf-64-TRAIN-001"]
    assert raw["dropped_prompts"] == {}
    assert "xf-64-TRAIN-001" not in _bank(manifest)
    # 8 entries, needed 3: dropping 6 leaves 2 -> exhausted, nothing written
    dropped = {f"xf-256-WARMUP-{i:03d}" for i in range(6)}
    with pytest.raises(ValueError, match="exhausted"):
        _v3_build(tmp_path, dropped=dropped, name="exhausted")
    assert not (Path(os.path.realpath(tmp_path)) / "exhausted").exists()
    assert not list(Path(os.path.realpath(tmp_path)).glob(".exhausted.staging-*"))
    with pytest.raises(ValueError, match="unknown"):
        _v3_build(tmp_path, dropped={"xf-64-TRAIN-999"}, name="unknown")


def test_mix1_uses_frozen_weights_per_mark(tmp_path):
    import random

    from paper1.nvidia_workload import _seed

    weights = {
        "64|32": {"F1": 1.0, "F2": 0.0, "F3": 0.0},
        "256|128": {"F1": 0.0, "F2": 1.0, "F3": 0.0},
        "1024|256": {"F1": 0.0, "F2": 0.0, "F3": 1.0},
        "4096|512": {"F1": 0.5, "F2": 0.5},
    }
    work = Path(os.path.realpath(tmp_path)) / "slice-src"
    slice_dir = _v3_slice(work, weights=weights)
    manifest = _v3_build(tmp_path, slice_dir=slice_dir)
    cells = load_slice_assets(slice_dir).cells()
    only = {64: "F1", 256: "F2", 1024: "F3"}
    for cell in ("RHO040", "RHO075", "RHO092"):
        for seed, split in ((11, "TRAIN"), (47, "SELECTION")):
            run_id = _run_id(cell, "NATURAL_EOS", seed)
            for phase in ("MEASUREMENT", "WARMUP"):
                rows = _run_rows(manifest, run_id, phase)
                want_split = split if phase == "MEASUREMENT" else "WARMUP"
                mark_rng = random.Random(_seed(run_id, phase, "mix-marks"))
                marks = [MIX_MARKS[mark_rng.randrange(4)] for _ in rows]
                assert [(r["l_bin"], r["output_tokens_max"]) for r in rows] == marks
                assert {r["split"] for r in rows} == {want_split}
                for row in rows:
                    if row["l_bin"] in only:
                        assert row["family"] == only[row["l_bin"]]
                    else:
                        assert row["family"] in {"F1", "F2"}
                for target in V3_BINS:
                    for family in V3_FAMILIES:
                        used = [r["prompt_id"] for r in rows
                                if r["l_bin"] == target and r["family"] == family]
                        if used:
                            ids = cells[(family, target, want_split)]
                            assert used == [ids[j % len(ids)] for j in range(len(used))]
    rows = _run_rows(manifest, _run_id("RHO092", "NATURAL_EOS", 47))
    assert {r["family"] for r in rows if r["l_bin"] == 4096} == {"F1", "F2"}


def _mix2_campaign():
    from dataclasses import replace

    from paper1.nvidia_contract import load_campaign

    campaign = load_campaign(V3_PILOT_PATH)
    cells = tuple(
        replace(c, workload_id="MIX2", weights_required="mix2-weights.json")
        if c.cell_id == "RHO040" else c
        for c in campaign.cells
    )
    return replace(campaign, cells=cells)


def _mix2_weights_file(slice_dir: Path) -> Path:
    mix2 = json.loads((slice_dir / "mix1-weights.json").read_bytes())
    mix2["marks"] = {
        "64|32": {"F1": 0.0, "F2": 0.0, "F3": 1.0},
        "256|128": {"F1": 0.0, "F2": 0.0, "F3": 1.0},
        "1024|256": {"F1": 0.0, "F2": 0.0, "F3": 1.0},
        "4096|512": {"F1": 0.0, "F2": 1.0},
    }
    path = slice_dir / "mix2-weights.json"
    path.write_bytes(canonical_json_bytes(mix2))
    return path


def _mix2_run_ids(campaign) -> list[str]:
    from paper1.nvidia_contract import expand_runs

    return sorted(r.run_id for r in expand_runs(campaign) if r.weights_required)


def _mix2_tokenizers(slice_dir: Path) -> dict[str, SliceCountTokenizer]:
    return dict.fromkeys(("main7b", "external3b"), SliceCountTokenizer(_slice_counts(slice_dir)))


def _mix2_snapshots(base: Path, slice_dir: Path):
    import dataclasses

    from tests.test_nvidia_workload import _synthetic_snapshot

    tokenizer = SliceCountTokenizer(_slice_counts(slice_dir))
    return {
        m: dataclasses.replace(_synthetic_snapshot(base, m), tokenizer=tokenizer)
        for m in ("main7b", "external3b")
    }


# Consequence of ruling R26 (spec section 2.4 over plan Review Focus 4): the former
# test_mix2_cell_refused_without_weights expected a build refusal; MIX2 cells are now
# BLOCKED_UNTIL_WEIGHTS (build succeeds, their runs are skipped and listed).
def test_mix2_cells_blocked_without_weights(tmp_path):
    from paper1.nvidia_contract import expand_runs

    campaign = _mix2_campaign()
    base = Path(os.path.realpath(tmp_path))
    slice_dir = _v3_slice(base / "blocked-src")
    blocked_ids = _mix2_run_ids(campaign)
    assert blocked_ids
    manifest = _v3_build(
        tmp_path, campaign=campaign, slice_dir=slice_dir, name="blocked",
        snapshots=_mix2_snapshots(base / "blocked-snaps", slice_dir),
    )
    raw = json.loads(manifest.manifest_path.read_bytes())
    assert raw["mix2_status"] == "BLOCKED_UNTIL_WEIGHTS"
    assert raw["mix2_blocked_run_ids"] == blocked_ids
    assert raw["mix2_weights_sha256"] is None
    assert not (manifest.root / "workloads" / "slice" / "mix2-weights.json").exists()
    for run_id in blocked_ids:
        assert _run_rows(manifest, run_id) == []
        assert _run_rows(manifest, run_id, "WARMUP") == []
        assert run_id not in raw["run_inventory_sha256"]["MEASUREMENT"]
    built = [r for r in expand_runs(campaign) if not r.weights_required]
    assert raw["attempt_counts"]["MEASUREMENT"] == sum(r.attempt_budget for r in built)
    assert raw["attempt_counts"]["WARMUP_POTENTIAL"] == sum(
        r.warmup_attempt_ceiling for r in built
    )
    report = _verify(manifest, _mix2_tokenizers(slice_dir))
    assert report.ok, report.errors
    # the verifier re-derives the gate: a tampered status or list is reported
    for key, value in (("mix2_status", "ENABLED"), ("mix2_blocked_run_ids", [])):
        tampered = dict(raw, **{key: value})
        os.chmod(manifest.manifest_path, 0o644)
        manifest.manifest_path.write_bytes(canonical_json_bytes(tampered))
        from paper1.nvidia_workload import _load_manifest

        report = _verify(_load_manifest(manifest.root), _mix2_tokenizers(slice_dir))
        assert not report.ok and _has(report.errors, key), report.errors
    manifest.manifest_path.write_bytes(canonical_json_bytes(raw))


def test_mix2_cells_built_with_weights(tmp_path):
    campaign = _mix2_campaign()
    base = Path(os.path.realpath(tmp_path))
    slice_dir = _v3_slice(base / "with-mix2")
    weights = _mix2_weights_file(slice_dir)
    manifest = _v3_build(
        tmp_path, campaign=campaign, slice_dir=slice_dir, name="mix2",
        snapshots=_mix2_snapshots(base / "mix2-snaps", slice_dir),
    )
    raw = json.loads(manifest.manifest_path.read_bytes())
    assert raw["mix2_status"] == "ENABLED"
    assert raw["mix2_blocked_run_ids"] == []
    assert raw["mix2_weights_sha256"] == hashlib.sha256(weights.read_bytes()).hexdigest()
    assert (manifest.root / "workloads" / "slice" / "mix2-weights.json").is_file()
    # MIX2 cells draw like MIX1 with the MIX2 weights
    rows = _run_rows(manifest, _run_id("RHO040", "NATURAL_EOS", 11))
    assert rows
    assert {(r["l_bin"], r["family"]) for r in rows} <= {
        (64, "F3"), (256, "F3"), (1024, "F3"), (4096, "F2")
    }
    mix1_rows = _run_rows(manifest, _run_id("RHO075", "NATURAL_EOS", 11))
    assert {r["family"] for r in mix1_rows} == set(V3_FAMILIES)
    report = _verify(manifest, _mix2_tokenizers(slice_dir))
    assert report.ok, report.errors


def test_campaign_without_mix2_cells_is_not_required(tmp_path):
    manifest = _v3_build(tmp_path)
    raw = json.loads(manifest.manifest_path.read_bytes())
    assert raw["mix2_status"] == "NOT_REQUIRED"
    assert raw["mix2_blocked_run_ids"] == []


def _collect_refusal(campaign_dir: Path, campaign, run_ids=None):
    from paper1.nvidia_commands import mix2_blocked_collect_refusal
    from paper1.nvidia_contract import expand_runs

    runs = [r for r in expand_runs(campaign) if run_ids is None or r.run_id in run_ids]
    hooks = {"synthetic_tokenizers": {"main7b": object(), "external3b": object()}}
    return mix2_blocked_collect_refusal(campaign_dir, runs, hooks, {})


def test_collect_refuses_blocked_mix2_runs(tmp_path):
    from paper1.nvidia_contract import expand_runs

    campaign = _mix2_campaign()
    base = Path(os.path.realpath(tmp_path))
    _v3_build(tmp_path, campaign=campaign, slice_dir=_v3_slice(base / "src"), name="workload")
    blocked = _mix2_run_ids(campaign)
    message = _collect_refusal(base, campaign)
    assert message is not None
    assert "BLOCKED_UNTIL_WEIGHTS" in message and "MIX2 freeze record" in message
    assert all(run_id in message for run_id in blocked)
    # the operator may still collect the non-MIX2 runs by listing them
    others = {_run_id("RHO075", "NATURAL_EOS", 11), _run_id("P02", "NATURAL_EOS", 11)}
    others &= {r.run_id for r in expand_runs(campaign)}
    assert others
    assert _collect_refusal(base, campaign, others) is None
    # no workload manifest at all: refused too
    assert "none is configured" in _collect_refusal(base / "empty", campaign)


def test_collect_accepts_mix2_runs_with_weights(tmp_path):
    campaign = _mix2_campaign()
    base = Path(os.path.realpath(tmp_path))
    slice_dir = _v3_slice(base / "src")
    _mix2_weights_file(slice_dir)
    _v3_build(tmp_path, campaign=campaign, slice_dir=slice_dir, name="workload")
    assert _collect_refusal(base, campaign) is None


def test_freeze_schedules_refuses_a_blocked_mix2_row(tmp_path, monkeypatch):
    import paper1.nvidia_workload as workload

    campaign = _mix2_campaign()
    base = Path(os.path.realpath(tmp_path))
    manifest = _v3_build(tmp_path, campaign=campaign, slice_dir=_v3_slice(base / "src"))
    blocked = json.loads(manifest.manifest_path.read_bytes())["mix2_blocked_run_ids"]
    skeleton = manifest.root / "workloads" / "measurement-open-skeleton.jsonl"
    rows = _rows(skeleton)
    rows[0]["run_id"] = blocked[0]
    os.chmod(skeleton, 0o644)
    skeleton.write_bytes(b"".join(canonical_json_bytes(r) for r in rows))
    monkeypatch.setattr(
        workload, "verify_assets", lambda *a, **k: workload.VerificationReport(True, ())
    )
    with pytest.raises(ValueError, match="BLOCKED_UNTIL_WEIGHTS.*MIX2 freeze record"):
        workload.freeze_schedules(
            manifest, {"main7b": 1.0, "external3b": 1.0}, base / "sched"
        )


@pytest.mark.parametrize(
    ("config_path", "expected"),
    [
        (V1_CAMPAIGN_PATH, V1_FIXTURE_MANIFEST_SHA256),
        (V2_PILOT_PATH, V2_PILOT_FIXTURE_MANIFEST_SHA256),
    ],
    ids=["v1", "v2-pilot"],
)
def test_v1_assets_byte_identical(tmp_path, config_path, expected):
    from paper1.nvidia_contract import load_campaign
    from paper1.nvidia_workload import AssetBuildConfig, build_assets
    from tests.test_nvidia_workload import _synthetic_snapshot

    root = Path(os.path.realpath(tmp_path))
    source = root / "source"
    source.mkdir()
    (source / "harness.py").write_text("VALUE = 1\n", encoding="utf-8")
    config = AssetBuildConfig(
        campaign=load_campaign(config_path),
        source_root=source,
        source_allowlist=("harness.py",),
        tokenizer_label="synthetic-test-fixture-not-qwen-evidence",
    )
    manifest = build_assets(
        config,
        {m: _synthetic_snapshot(root / "snapshots", m) for m in ("main7b", "external3b")},
        root / "published-assets",
    )
    assert manifest.manifest_sha256 == expected
    assert manifest.prompt_bank_path == root / "published-assets" / "workloads" / "prompt-bank.json"
    with pytest.raises(ValueError, match="slice_dir"):
        build_assets(
            AssetBuildConfig(
                campaign=config.campaign,
                source_root=source,
                source_allowlist=("harness.py",),
                tokenizer_label="synthetic-test-fixture-not-qwen-evidence",
                slice_dir=root,
            ),
            {m: _synthetic_snapshot(root / "snapshots-2", m) for m in ("main7b", "external3b")},
            root / "refused",
        )


def test_build_assets_v3_requires_slice_dir(tmp_path):
    from paper1.nvidia_contract import load_campaign
    from paper1.nvidia_workload import AssetBuildConfig, build_assets
    from tests.test_nvidia_workload import _synthetic_snapshot

    root = Path(os.path.realpath(tmp_path))
    (root / "source").mkdir()
    (root / "source" / "harness.py").write_text("VALUE = 1\n", encoding="utf-8")
    config = AssetBuildConfig(
        campaign=load_campaign(V3_PILOT_PATH),
        source_root=root / "source",
        source_allowlist=("harness.py",),
        tokenizer_label="synthetic-test-fixture-not-qwen-evidence",
    )
    with pytest.raises(ValueError, match="slice_dir"):
        build_assets(
            config,
            {m: _synthetic_snapshot(root / "snapshots", m) for m in ("main7b", "external3b")},
            root / "assets",
        )
    assert not (root / "assets").exists()


def test_build_assets_v3_is_deterministic(tmp_path):
    first = _v3_build(tmp_path / "a")
    second = _v3_build(tmp_path / "b")
    assert first.manifest_sha256 == second.manifest_sha256
    for name in (*INVENTORY_NAMES, "prompt-bank-v2.jsonl"):
        assert (first.root / "workloads" / name).read_bytes() == (
            second.root / "workloads" / name
        ).read_bytes()
    assert dict(first.file_hashes) == dict(second.file_hashes)


def test_v3_output_max_table_matches_main_config():
    """R12: the fixed table equals the MAIN v3 cell table merged with the MIX marks."""
    from paper1.nvidia_contract import expand_runs, load_campaign
    from paper1.nvidia_workload import _V3_OUTPUT_MAX_BY_L

    derived: dict[int, int] = {}
    for run in expand_runs(load_campaign(ROOT / "configs" / "nvidia-campaign-v3-main.toml")):
        if run.input_tokens is not None and run.output_max_tokens is not None:
            derived[run.input_tokens] = max(derived.get(run.input_tokens, 0), run.output_max_tokens)
    for target, output in MIX_MARKS:
        derived[target] = max(derived.get(target, 0), output)
    assert derived == dict(_V3_OUTPUT_MAX_BY_L) == V3_OUTPUT_MAX_BY_L
    assert set(derived) == set(L_BINS)


def test_v3_pilot_builds_full_bank_from_seven_bin_slice(tmp_path):
    base = Path(os.path.realpath(tmp_path))
    slice_dir = _v3_slice(base / "src", bins=tuple(L_BINS))
    manifest = _v3_build(tmp_path, slice_dir=slice_dir)
    bank = _bank(manifest)
    by_bin = {}
    for row in bank.values():
        by_bin.setdefault(row["l_bin"], set()).add(row["output_tokens_max"])
    assert by_bin == {target: {out} for target, out in V3_OUTPUT_MAX_BY_L.items()}
    served = {r["l_bin"] for n in INVENTORY_NAMES for r in _rows(manifest.root / "workloads" / n)}
    assert served == set(V3_BINS)  # the pilot serves four bins; the bank carries all seven


def test_bin_prompt_drop_skips_in_seeded_order(tmp_path):
    base = Path(os.path.realpath(tmp_path))
    slice_dir = _v3_slice(base / "src", per_split=70)  # 70 - 2 drops stays >= 64
    cells = load_slice_assets(slice_dir).cells()
    dropped_train = {"P1A-F1-64-TRAIN-00", "P1A-F1-64-TRAIN-05"}
    dropped_final = set(cells[("F2", 64, "FINAL")])  # FINAL is not served by the pilot
    manifest = _v3_build(tmp_path, slice_dir=slice_dir, dropped=dropped_train | dropped_final)
    rows = _run_rows(manifest, _run_id("P02", "NATURAL_EOS", 11))
    kept = [i for i in cells[("F1", 64, "TRAIN")] if i not in dropped_train]
    used = [r["prompt_id"] for r in rows if r["family"] == "F1"]
    assert len(used) > len(kept)  # wraps around
    assert used == [kept[j % len(kept)] for j in range(len(used))]
    everything = {r["prompt_id"] for n in INVENTORY_NAMES
                  for r in _rows(manifest.root / "workloads" / n)}
    assert not everything & (dropped_train | dropped_final)
    assert not set(_bank(manifest)) & (dropped_train | dropped_final)
    raw = json.loads(manifest.manifest_path.read_bytes())
    assert raw["dropped_prompts"] == {"F1|64|TRAIN": 2, "F2|64|FINAL": 70}
    # R25: FINAL drops are listed apart from the TRAIN/SELECTION/WARMUP drops
    assert raw["dropped_prompt_ids"] == sorted(dropped_train)
    assert raw["dropped_prompt_ids_final"] == sorted(dropped_final)
    assert raw["exact_fit_replacements"] == []


@pytest.mark.parametrize(
    ("dropped", "match"),
    [
        ({"P1A-F2-256-SELECTION-17"}, r"F2\|256\|SELECTION keeps 63 prompts"),
        ({f"P1A-F1-64-WARMUP-{i:02d}" for i in range(64)}, r"F1\|64\|WARMUP keeps 0"),
        ({"P1A-F9-64-TRAIN-00"}, "unknown"),
    ],
    ids=["selection-below-64", "warmup-empty", "unknown-bin-id"],
)
def test_bin_prompt_drop_refusals(tmp_path, dropped, match):
    base = Path(os.path.realpath(tmp_path))
    with pytest.raises(ValueError, match=match):
        _v3_build(tmp_path, dropped=dropped, name="refused")
    assert not (base / "refused").exists()
    assert not list(base.glob(".refused.staging-*"))


def test_tokenizer_files_must_match_across_models(tmp_path):
    from paper1.nvidia_workload import SnapshotFile, SnapshotPath
    from tests.test_nvidia_workload import _synthetic_snapshot

    base = Path(os.path.realpath(tmp_path))
    snapshots = {m: _synthetic_snapshot(base / "snaps", m) for m in ("main7b", "external3b")}
    other = snapshots["external3b"]
    (other.path / "tokenizer.json").write_bytes(b'{"fixture":"different"}\n')
    snapshots["external3b"] = SnapshotPath(
        path=other.path,
        tokenizer=other.tokenizer,
        provenance_kind=other.provenance_kind,
        revision=other.revision,
        files=tuple(
            SnapshotFile(f.path, f.role, hashlib.sha256((other.path / f.path).read_bytes()).hexdigest())
            for f in other.files
        ),
    )
    with pytest.raises(ValueError, match="identical across models"):
        _v3_build(tmp_path, snapshots=snapshots, name="refused")
    assert not (base / "refused").exists()


# Pinned once from the deterministic seeds (computed with the code at the fix-round-1 commit and
# checked by hand for plausibility): a wrong seed label, an unshuffled cycle, a skipped draw or a
# changed open-loop stream changes these values.
PINNED_FAMILY_CYCLES = {
    ("P02", "MEASUREMENT"): ["F3", "F1", "F2"],
    ("P02", "WARMUP"): ["F2", "F1", "F3"],
    ("P05", "MEASUREMENT"): ["F2", "F1"],
    ("P05", "WARMUP"): ["F2", "F1"],
}
PINNED_MIX1_HEAD = [
    [4096, "F2", "P1A-F2-4096-TRAIN-00"],
    [1024, "F2", "P1A-F2-1024-TRAIN-00"],
    [4096, "F2", "P1A-F2-4096-TRAIN-01"],
    [1024, "F1", "P1A-F1-1024-TRAIN-00"],
    [256, "F2", "P1A-F2-256-TRAIN-00"],
    [64, "F2", "P1A-F2-64-TRAIN-00"],
    [1024, "F3", "P1A-F3-1024-TRAIN-00"],
    [1024, "F3", "P1A-F3-1024-TRAIN-01"],
    [1024, "F1", "P1A-F1-1024-TRAIN-01"],
    [4096, "F2", "P1A-F2-4096-TRAIN-02"],
    [256, "F3", "P1A-F3-256-TRAIN-00"],
    [64, "F2", "P1A-F2-64-TRAIN-01"],
]
PINNED_OPEN_LOOP_HEAD = [
    [2.3147320223591423, 2.3147320223591423, "RHO_LAMBDA_CAP"],
    [0.9620187419740818, 3.276750764333224, "RHO_LAMBDA_CAP"],
    [0.852390808821656, 4.12914157315488, "RHO_LAMBDA_CAP"],
]
PINNED_V3_FILE_SHA256 = {
    "workloads/prompt-bank-v2.jsonl": "75b4b814aab3d4aff47421a13a9b5afa5bc945951b9c18e803ea17832aba710e",
    "workloads/measurement-closed-inventory.jsonl": (
        "97f3be01f3821fb9f8d44d3d4988bd552360029a347a4e0635c33d9ba0963253"
    ),
    "workloads/measurement-open-skeleton.jsonl": (
        "318fffd971de25965066f638b1be65603aa15be8e2eccccab3903f122ac14e34"
    ),
    "workloads/warmup-closed-inventory.jsonl": (
        "6240fe5c3e152e5566f3b8605754f8c776e05545c20626c4f3aeecf2f98c95fb"
    ),
    "workloads/warmup-open-skeleton.jsonl": (
        "75b1d5424309f42a1f375ad8ec861ce7858bd904373a2f2f3ba3439591308f53"
    ),
    "workloads/slice/P1A.json": "eeca1ed6ae4c8ab1062889614ed20e229ad3ca833d9ccf12864860e3b8cd7b03",
    "workloads/slice/coverage-report.json": (
        "2d62763e2ec32213fcb5d3a204de0040c8e922c5ddf502ff6e7371c171f7b2e8"
    ),
    "workloads/slice/fixed-length.json": (
        "d24e93d09aa0880d40b8767dde6702522082a36ac41b3580743302909e550a58"
    ),
    "workloads/slice/mix1-weights.json": (
        "31834807fd01b9fc09f5e4011c02eee62fd0fe9a21c7b0f7699a353007a5ae0d"
    ),
    "workloads/slice/pool-texts.jsonl": (
        "49af922ebdf2d5b74adfc9b7050b55379e1544dc2971e8da5f23f091ffa314e3"
    ),
    "workloads/slice/slice-manifest.json": (
        "1ba442b68465e1d9a82222190d3daabac18128d00779f2c3f34f3c6d87375db6"
    ),
}


def test_v3_seeded_sequences_are_pinned(tmp_path):
    import random

    from paper1.nvidia_workload import _seed

    manifest = _v3_build(tmp_path)
    for (cell, phase), expected in PINNED_FAMILY_CYCLES.items():
        run_id = _run_id(cell, "NATURAL_EOS", 11)
        rows = _run_rows(manifest, run_id, phase)
        families = [f for f in SLICE_FAMILIES if f in {r["family"] for r in rows}]
        random.Random(_seed(run_id, phase, "family-cycle")).shuffle(families)
        assert families == expected
        assert [r["family"] for r in rows[: len(expected)]] == expected
    # MIX1 with the default equal weights: replay the mark and family streams per attempt
    run_id = _run_id("RHO075", "NATURAL_EOS", 11)
    rows = _run_rows(manifest, run_id)
    mark_rng = random.Random(_seed(run_id, "MEASUREMENT", "mix-marks"))
    family_rng = random.Random(_seed(run_id, "MEASUREMENT", "mix-family"))
    weights = json.loads((manifest.root / "workloads" / "slice" / "mix1-weights.json").read_bytes())
    replay = []
    for _ in rows:
        target, out = MIX_MARKS[mark_rng.randrange(4)]
        mark = weights["marks"][f"{target}|{out}"]
        fams = sorted(mark)
        replay.append((target, family_rng.choices(fams, weights=[mark[f] for f in fams], k=1)[0]))
    assert [(r["l_bin"], r["family"]) for r in rows] == replay
    assert [[r["l_bin"], r["family"], r["prompt_id"]] for r in rows[:12]] == PINNED_MIX1_HEAD
    # open-loop unit-rate stream (same seed label as v1)
    run_id = _run_id("RHO040", "NATURAL_EOS", 11)
    rows = _run_rows(manifest, run_id)
    rng = random.Random(_seed(run_id, "MEASUREMENT", "unit-exponential"))
    assert [r["unit_rate_exponential_increment"] for r in rows[:3]] == [
        rng.expovariate(1.0) for _ in range(3)
    ]
    assert [
        [r["unit_rate_exponential_increment"], r["integrated_intensity_draw"], r["schedule_mapping"]]
        for r in rows[:3]
    ] == PINNED_OPEN_LOOP_HEAD
    # whole-build pins: bank, inventories and every slice copy (P1A.json included)
    hashes = dict(manifest.file_hashes)
    assert {k: hashes[k] for k in PINNED_V3_FILE_SHA256} == PINNED_V3_FILE_SHA256


# ---- Task 6: verify_assets v2 and the bundle loader for prompt bank v2 ----

V3_MANIFEST_FIELDS = {
    "schema_version", "campaign_sha256", "tokenizer_validation", "tokenizer_label",
    "tokenizer_input_receipt", "full_weights_verified", "production_main_assets",
    "repeated_prompts_within_split", "prompt_bank_policy", "attempt_counts",
    "run_inventory_sha256", "snapshot_inputs", "source_inventory", "source_inventory_digest",
    "lock_inventory", "known_limitations", "files",
    "slice_bindings", "prompt_bank_v2_sha256", "mix1_weights_sha256", "mix2_weights_sha256",
    "tokenizer_equivalent", "empty_cells", "dropped_prompt_ids", "dropped_prompts",
    "exact_fit_replacements",
    "dropped_prompt_ids_final",  # R25: FINAL drops kept apart
    "mix2_status", "mix2_blocked_run_ids",  # consequence of ruling R26
}


class SliceCountTokenizer:
    """Synthetic tokenizer returning the sealed slice count of a known text (not Qwen evidence)."""

    def __init__(self, counts: Mapping[str, int]):
        self.counts = dict(counts)

    def apply_chat_template(self, messages, **kwargs):
        assert kwargs["tools"] is None
        assert kwargs["add_generation_prompt"] is True
        text = messages[0]["content"]
        return list(range(self.counts.get(text, 4 + len(text.split()))))


def _slice_counts(slice_dir: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    for line in (slice_dir / "pool-texts.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        counts[row["text"]] = row["l_tokens"]
    fixed = json.loads((slice_dir / "fixed-length.json").read_bytes())
    for by_split in fixed["targets"].values():
        for block in by_split.values():
            for entry in block["entries"]:
                counts[entry["prompt"]] = entry["target"]
    return counts


def _v3_verified_build(tmp_path, *, slice_dir=None, dropped=None, name="assets"):
    """A v3 build whose snapshots carry a SliceCountTokenizer; returns (manifest, tokenizers)."""
    import dataclasses

    from tests.test_nvidia_workload import _synthetic_snapshot

    base = Path(os.path.realpath(tmp_path))
    if slice_dir is None:
        slice_dir = _v3_slice(base / f"{name}-src")
    tokenizer = SliceCountTokenizer(_slice_counts(slice_dir))
    models = ("main7b", "external3b")
    snapshots = {
        m: dataclasses.replace(_synthetic_snapshot(base / f"{name}-snaps", m), tokenizer=tokenizer)
        for m in models
    }
    manifest = _v3_build(
        tmp_path, slice_dir=slice_dir, dropped=dropped, name=name, snapshots=snapshots
    )
    return manifest, dict.fromkeys(models, tokenizer)


def _rewrite_jsonl(path: Path, edit) -> None:
    rows = _rows(path)
    for index, row in enumerate(rows):
        edit(index, row)
    os.chmod(path, 0o644)
    path.write_bytes(b"".join(canonical_json_bytes(r) for r in rows))


def _set_field(prompt_id: str, **values):
    def edit(_index, row):
        if row["prompt_id"] == prompt_id:
            row.update(values)

    return edit


def _leak_first_row(run_id: str, prompt_id: str, phase: str = "MEASUREMENT"):
    done = []

    def edit(_index, row):
        if not done and row["run_id"] == run_id and row["phase"] == phase:
            row["prompt_id"] = prompt_id
            done.append(True)

    return edit


def _verify(manifest, tokenizers):
    from paper1.nvidia_workload import verify_assets

    return verify_assets(manifest, synthetic_tokenizers=tokenizers)


def _has(errors, *parts: str) -> bool:
    return any(all(part in error for part in parts) for error in errors)


def test_verify_assets_v2_passes_on_fresh_build(tmp_path):
    manifest, tokenizers = _v3_verified_build(tmp_path)
    raw = json.loads(manifest.manifest_path.read_bytes())
    assert raw["schema_version"] == "2.1.0"
    assert set(raw) == V3_MANIFEST_FIELDS
    report = _verify(manifest, tokenizers)
    assert report.ok, report.errors
    # drops (an exact-fit replacement and an unserved FINAL bin prompt) replay too
    dropped = {"xf-64-TRAIN-001", "P1A-F2-64-FINAL-03"}
    manifest, tokenizers = _v3_verified_build(tmp_path, dropped=dropped, name="dropped")
    report = _verify(manifest, tokenizers)
    assert report.ok, report.errors


def test_verify_assets_rejects_prompt_outside_its_bin(tmp_path):
    manifest, tokenizers = _v3_verified_build(tmp_path)
    bank_path = manifest.root / "workloads" / "prompt-bank-v2.jsonl"
    _rewrite_jsonl(bank_path, _set_field("P1A-F1-256-TRAIN-00", input_tokens=500))
    _rewrite_jsonl(bank_path, _set_field("xf-64-TRAIN-000", input_tokens=65))
    report = _verify(manifest, tokenizers)
    assert not report.ok
    assert _has(report.errors, "P1A-F1-256-TRAIN-00", "outside the bin [192, 341]", "500")
    assert _has(report.errors, "xf-64-TRAIN-000", "65", "target_l 64")


def test_verify_assets_rejects_split_leak(tmp_path):
    manifest, tokenizers = _v3_verified_build(tmp_path)
    workloads = manifest.root / "workloads"
    train_run = _run_id("P02", "NATURAL_EOS", 11)
    _rewrite_jsonl(
        workloads / "measurement-closed-inventory.jsonl",
        _leak_first_row(train_run, "P1A-F1-64-FINAL-00"),
    )
    _rewrite_jsonl(
        workloads / "warmup-closed-inventory.jsonl",
        _leak_first_row(train_run, "P1A-F1-64-TRAIN-00", phase="WARMUP"),
    )
    report = _verify(manifest, tokenizers)
    assert not report.ok
    assert _has(report.errors, "split leak", train_run, "P1A-F1-64-FINAL-00", "FINAL")
    assert _has(report.errors, "split leak", train_run, "P1A-F1-64-TRAIN-00", "WARMUP")


def test_verify_assets_rejects_token_recount_mismatch(tmp_path):
    manifest, tokenizers = _v3_verified_build(tmp_path)
    bank = _bank(manifest)
    target = bank["P1A-F2-1024-TRAIN-03"]
    tokenizer = next(iter(tokenizers.values()))
    tokenizer.counts[target["prompt_text"]] = target["input_tokens"] + 1
    report = _verify(manifest, tokenizers)
    assert not report.ok
    expected, observed = str(target["input_tokens"]), str(target["input_tokens"] + 1)
    for model in ("main7b", "external3b"):
        assert _has(report.errors, "token recount", "P1A-F2-1024-TRAIN-03", model, expected, observed)


def test_verify_assets_rejects_bindings_mismatch(tmp_path):
    manifest, tokenizers = _v3_verified_build(tmp_path)
    p1a = manifest.root / "workloads" / "slice" / "P1A.json"
    os.chmod(p1a, 0o644)
    p1a.write_bytes(p1a.read_bytes() + b"\n")
    raw = json.loads(manifest.manifest_path.read_bytes())
    raw["mix2_weights_sha256"] = "0" * 64
    raw["slice_bindings"]["slice_manifest_sha256"] = "1" * 64
    os.chmod(manifest.manifest_path, 0o644)
    manifest.manifest_path.write_bytes(canonical_json_bytes(raw))
    report = _verify(manifest, tokenizers)
    assert not report.ok
    assert _has(report.errors, "p1a_sha256", "P1A.json")
    assert _has(report.errors, "slice_manifest_sha256", "slice-manifest.json")
    assert _has(report.errors, "mix2_weights_sha256")


def test_verify_assets_accumulates_errors(tmp_path):
    manifest, tokenizers = _v3_verified_build(tmp_path)
    workloads = manifest.root / "workloads"
    _rewrite_jsonl(
        workloads / "prompt-bank-v2.jsonl", _set_field("P1A-F1-256-TRAIN-00", input_tokens=500)
    )
    _rewrite_jsonl(
        workloads / "measurement-closed-inventory.jsonl",
        _leak_first_row(_run_id("P02", "NATURAL_EOS", 11), "P1A-F1-64-FINAL-00"),
    )
    _rewrite_jsonl(
        workloads / "measurement-open-skeleton.jsonl",
        _leak_first_row(_run_id("RHO040", "NATURAL_EOS", 11), "P1A-VAULT-0001"),
    )
    p1a = workloads / "slice" / "P1A.json"
    os.chmod(p1a, 0o644)
    p1a.write_bytes(p1a.read_bytes() + b"\n")
    report = _verify(manifest, tokenizers)
    assert not report.ok
    assert _has(report.errors, "P1A-F1-256-TRAIN-00", "outside the bin")
    assert _has(report.errors, "split leak", "P1A-F1-64-FINAL-00")
    assert _has(report.errors, "VAULT", "P1A-VAULT-0001")
    assert _has(report.errors, "p1a_sha256", "P1A.json")
    assert _has(report.errors, "hash mismatch: workloads/slice/P1A.json")
    assert _has(report.errors, "token recount", "P1A-F1-256-TRAIN-00")


def test_load_bundles_v2_fills_new_fields(tmp_path):
    from paper1.nvidia_calibration import select_cap_cal_prompt_pool
    from paper1.nvidia_workload import load_workload_bundles_from_dir

    manifest, _tokenizers = _v3_verified_build(tmp_path)
    bundles = load_workload_bundles_from_dir(manifest.root)
    bank = _bank(manifest)
    for run_id, cell in (
        (_run_id("P02", "NATURAL_EOS", 11), "P02"),
        (_run_id("P02", "FIXED_LENGTH", 11), "P02"),
        (_run_id("RHO075", "NATURAL_EOS", 11), "RHO075"),
    ):
        bundle = bundles[run_id]
        assert bundle.cell_id == cell and bundle.model_id == "main7b"
        rows = _run_rows(manifest, run_id)
        assert len(bundle.prompts) == len(rows)
        for prompt, row in zip(bundle.prompts, rows, strict=True):
            assert isinstance(prompt, PromptSpecRecord)
            source = bank[row["prompt_id"]]
            assert (prompt.prompt_id, prompt.request_id) == (row["prompt_id"], row["request_id"])
            assert prompt.prompt_text == source["prompt_text"]
            assert prompt.input_tokens == source["input_tokens"]
            assert prompt.output_tokens_max == row["output_tokens_max"]
            assert (prompt.l_bin, prompt.family, prompt.prompt_source) == (
                source["l_bin"], source["family"], source["prompt_source"]
            )
            assert prompt.task_class is None and prompt.split == "TRAIN"
        warm = _run_rows(manifest, run_id, phase="WARMUP")
        assert [p.prompt_id for p in bundle.warmup_prompts] == [r["prompt_id"] for r in warm]
        assert {p.split for p in bundle.warmup_prompts} <= {"WARMUP"}
    fixed = bundles[_run_id("P02", "FIXED_LENGTH", 11)].prompts
    assert {(p.prompt_source, p.family, p.input_tokens) for p in fixed} == {("exact-fit", None, 64)}
    weights = json.loads((manifest.root / "workloads" / "slice" / "mix1-weights.json").read_bytes())
    pool, fingerprint = select_cap_cal_prompt_pool(bundles, "main7b", mix1_weights=weights)
    assert pool and all(p["l_bin"] is not None and p["family"] for p in pool)
    assert {p["split"] for p in pool} == {"TRAIN"}
    assert fingerprint


def test_exact_fit_exhaustion_in_unserved_split_is_logged(tmp_path):
    # FINAL is not served by the pilot: exhausting its 64 block logs instead of raising (N2)
    dropped = {f"xf-64-FINAL-{i:03d}" for i in range(6)}
    manifest, tokenizers = _v3_verified_build(tmp_path, dropped=dropped)
    raw = json.loads(manifest.manifest_path.read_bytes())
    assert raw["exact_fit_replacements"] == [
        {"block": "64|FINAL", "prompt_id_dropped": "xf-64-FINAL-000",
         "prompt_id_used": "xf-64-FINAL-006"},
        {"block": "64|FINAL", "prompt_id_dropped": "xf-64-FINAL-001",
         "prompt_id_used": "xf-64-FINAL-007"},
        {"block": "64|FINAL", "prompt_id_dropped": "xf-64-FINAL-002", "prompt_id_used": None},
    ]
    report = _verify(manifest, tokenizers)
    assert report.ok, report.errors


def test_bin_floor_error_names_every_bin_of_a_served_split(tmp_path):
    with pytest.raises(ValueError, match="every bin of a served split"):
        _v3_build(tmp_path, dropped={"P1A-F2-256-SELECTION-17"}, name="refused")


def _first_run_of_split(manifest, split: str, filename: str = "measurement-closed-inventory.jsonl"):
    for row in _rows(manifest.root / "workloads" / filename):
        if row["split"] == split:
            return row["run_id"]
    raise AssertionError(f"no {split} run in {filename}")


def test_verify_assets_rejects_dropped_id_still_in_bank(tmp_path):
    # Task 6 review gap: a manifest naming a dropped id that the bank still serves
    from paper1.nvidia_workload import _load_manifest

    manifest, tokenizers = _v3_verified_build(tmp_path)
    raw = json.loads(manifest.manifest_path.read_bytes())
    assert "P1A-F2-64-FINAL-03" in _bank(manifest)
    raw["dropped_prompt_ids"] = ["P1A-F2-64-FINAL-03"]
    os.chmod(manifest.manifest_path, 0o644)
    manifest.manifest_path.write_bytes(canonical_json_bytes(raw))
    report = _verify(_load_manifest(manifest.root), tokenizers)
    assert not report.ok
    assert _has(report.errors, "dropped prompt ids present in the prompt bank", "P1A-F2-64-FINAL-03")


def test_verify_assets_rejects_train_prompt_in_selection_run(tmp_path):
    # Task 6 review gap: a SELECTION run serving a TRAIN id is a split leak
    manifest, tokenizers = _v3_verified_build(tmp_path)
    run_id = _first_run_of_split(manifest, "SELECTION")
    _rewrite_jsonl(
        manifest.root / "workloads" / "measurement-closed-inventory.jsonl",
        _leak_first_row(run_id, "P1A-F1-64-TRAIN-00"),
    )
    report = _verify(manifest, tokenizers)
    assert not report.ok
    assert _has(report.errors, "split leak", run_id, "split SELECTION", "P1A-F1-64-TRAIN-00", "TRAIN")


def test_verify_assets_caps_recount_and_scan_errors(tmp_path):
    # R17: at most 50 listed errors per model (recount) and per scan, plus one summary each
    manifest, tokenizers = _v3_verified_build(tmp_path)
    bank = _bank(manifest)
    tokenizer = next(iter(tokenizers.values()))
    for row in bank.values():
        tokenizer.counts[row["prompt_text"]] = row["input_tokens"] + 1
    run_id = _first_run_of_split(manifest, "SELECTION")

    def leak_all(_index, row):
        if row["run_id"] == run_id:
            row["prompt_id"] = "P1A-F1-64-TRAIN-00"

    path = manifest.root / "workloads" / "measurement-closed-inventory.jsonl"
    leaked = sum(1 for r in _rows(path) if r["run_id"] == run_id)
    assert leaked > 50
    _rewrite_jsonl(path, leak_all)
    report = _verify(manifest, tokenizers)
    assert not report.ok
    for model in ("main7b", "external3b"):
        listed = [e for e in report.errors if e.startswith("token recount mismatch") and f"the {model} tokenizer" in e]
        assert len(listed) == 50
        assert f"token recount: {len(bank)} mismatches with the {model} tokenizer, first 50 listed" in report.errors
    leaks = [e for e in report.errors if e.startswith("split leak")]
    assert len(leaks) == 50
    assert f"inventory scan: {leaked} errors, first 50 listed" in report.errors
