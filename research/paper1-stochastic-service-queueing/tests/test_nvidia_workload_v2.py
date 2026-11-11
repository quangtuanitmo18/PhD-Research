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
