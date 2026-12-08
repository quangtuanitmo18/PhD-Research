"""Schema 1.3.0 asset build: label-free slice, mark-uniform selector, E6 request reuse (S7).

Offline only; synthetic slice and synthetic tokenizer (not Qwen evidence). The v3 path keeps its
own pinned digests in tests/test_nvidia_workload_v2.py, which this file does not change.
"""

from __future__ import annotations

import dataclasses
import hashlib
import itertools
import json
import os
from collections import Counter
from pathlib import Path

import pytest

from paper1.nvidia_contract import ArrivalMode, expand_runs, load_campaign
from paper1.nvidia_workload import (
    PROMPT_SOURCE_EXACT_FIT,
    PROMPT_SOURCE_SLICE,
    AssetBuildConfig,
    build_assets,
    load_slice_assets_v4,
    request_sequence_sources,
    unit_increments,
    verify_assets,
)
from paper1.pilot_workload import canonical_json_bytes
from tests.test_nvidia_workload_v2 import (
    INVENTORY_NAMES,
    L_BINS,
    SPLITS,
    SliceCountTokenizer,
    _has,
    _rewrite_jsonl,
    _rows,
    _slice_counts,
    exact_fit_entries,
)
from tests.test_nvidia_workload_v2 import (
    MIX_MARKS as SLICE_MIX_MARKS,  # the sealed slice's historical mix_marks field (v1-v3 caps)
)

ROOT = Path(__file__).resolve().parents[1]
# by the signed uniform-cap amendment A1 (2026-11-25): campaign v4 MIX1 marks share one cap, 1024
MIX_MARKS = ((64, 1024), (256, 1024), (1024, 1024), (4096, 1024))
MIX_BINS = tuple(target for target, _out in MIX_MARKS)
OUTPUT_OF = dict(MIX_MARKS)
PER_CELL = 70  # above the floor of 64 prompts per MIX1 bin of a served split
SEQUENCE_KEYS = (
    "prompt_id", "input_tokens", "l_bin", "output_tokens_max", "split", "prompt_source",
    "attempt_index",
)
FINAL_SEEDS = (11, 29, 47, 83, 89, 97)


def _campaign(name: str):
    return load_campaign(ROOT / "configs" / f"nvidia-campaign-v4-{name}.toml")


def label_free_slice(base: Path, *, extra_bins=(2048,), per_cell: int = PER_CELL) -> Path:
    """Five files of a label-free slice: four MIX1 bins full, ``extra_bins`` with 2 prompts."""
    slice_dir = base / "slice"
    slice_dir.mkdir(parents=True)
    cells: dict[str, list[str]] = {}
    texts: list[dict[str, object]] = []
    for target in (*MIX_BINS, *extra_bins):
        lo, hi = L_BINS[target]
        count = per_cell if target in MIX_BINS else 2
        for split in SPLITS:
            ids = [f"P1A-{target}-{split}-{i:03d}" for i in range(count)]
            cells[f"{target}|{split}"] = ids
            texts.extend(
                {"unit_id": u, "text": f"Prompt {u} body.", "l_tokens": lo + i % (hi - lo + 1)}
                for i, u in enumerate(ids)
            )
    fixed = {
        str(target): {
            split: {"needed": 3, "reserve": 5, "source_split": split,
                    "entries": exact_fit_entries(target, split, 8)}
            for split in SPLITS
        }
        for target in MIX_BINS
    }
    sources = [
        u for by_split in fixed.values() for block in by_split.values()
        for entry in block["entries"] for u in entry["source_unit_ids"]
    ]
    p1a = canonical_json_bytes(
        {"partition": "P1A", "schema_version": "pool-partition-v1",
         "unit_ids": sorted({u for ids in cells.values() for u in ids} | set(sources))}
    )
    manifest = {
        "schema_version": "p1a-slice-v2",
        "mode": "LABEL_FREE",
        "lengths_source": "ENGINE",
        "seed": "paper1-p1a-slice-v1",
        "split_seed": "paper1-p1a-v1",
        "split_shares": {"TRAIN": 0.3, "SELECTION": 0.3, "FINAL": 0.3, "WARMUP": 0.1},
        "l_bins": {str(t): list(b) for t, b in L_BINS.items()},
        "min_prompts": 64,
        "mix_marks": [list(m) for m in SLICE_MIX_MARKS],
        "split_of_unit": {f"PU-{u}": k.split("|")[1] for k, ids in cells.items() for u in ids},
        "cells": cells,
        "repeat_subset": {k: ids[: min(-(-len(ids) // 10), 100)] for k, ids in cells.items()},
        "repeat_rule": {"rule": "first-K-in-cell-order", "share": 0.1, "cap": 100},
        "bindings": {
            "p1a_sha256": hashlib.sha256(p1a).hexdigest(),
            "pool_manifest_sha256": "2" * 64,
            "clusters_sha256": "4" * 64,
            "engine_lengths_sha256": "6" * 64,
            "recount_manifest_sha256": "7" * 64,
        },
    }
    present = {int(k.split("|")[0]) for k in cells}
    coverage = {
        "schema_version": "p1a-coverage-v2",
        "mode": "LABEL_FREE",
        "empty_bins": [t for t in L_BINS if t not in present],
    }
    fixed_length = {"schema_version": "p1a-fixed-length-v2", "targets": fixed, "failures": []}
    (slice_dir / "P1A.json").write_bytes(p1a)
    (slice_dir / "slice-manifest.json").write_bytes(canonical_json_bytes(manifest))
    (slice_dir / "coverage-report.json").write_bytes(canonical_json_bytes(coverage))
    (slice_dir / "fixed-length.json").write_bytes(canonical_json_bytes(fixed_length))
    (slice_dir / "pool-texts.jsonl").write_bytes(b"".join(canonical_json_bytes(r) for r in texts))
    return slice_dir


def _edit_json(path: Path, mutate) -> None:
    body = json.loads(path.read_bytes())
    mutate(body)
    path.write_bytes(canonical_json_bytes(body))


def build_v4(
    tmp_path: Path, name: str, *, campaign=None, slice_dir=None, dropped=None, counts=None,
    capacity_sources=None,
):
    """Build (manifest, tokenizers) for a v4 campaign with a slice-count synthetic tokenizer."""
    from tests.test_nvidia_workload import _synthetic_snapshot

    base = Path(os.path.realpath(tmp_path)) / name
    work = base / "work"
    work.mkdir(parents=True)
    source = work / "source"
    source.mkdir()
    (source / "harness.py").write_text("VALUE = 1\n", encoding="utf-8")
    if slice_dir is None:
        slice_dir = label_free_slice(work)
    campaign = campaign if campaign is not None else _campaign(name)
    tokenizer = SliceCountTokenizer(counts if counts is not None else _slice_counts(slice_dir))
    models = sorted(model.model_id for model in campaign.models)
    snapshots = {
        m: dataclasses.replace(_synthetic_snapshot(work / "snapshots", m), tokenizer=tokenizer)
        for m in models
    }
    config = AssetBuildConfig(
        campaign=campaign,
        source_root=source,
        source_allowlist=("harness.py",),
        tokenizer_label="synthetic-test-fixture-not-qwen-evidence",
        slice_dir=slice_dir,
        # record 1 of 2026-12-07 §9.1: a FINAL-only campaign is built with its DEV opening campaigns
        capacity_sources=(
            capacity_sources if capacity_sources is not None
            else (_campaign("dev"), _campaign("dev-3b")) if all(
                r.split.value == "FINAL" for r in expand_runs(campaign)) else ()
        ),
    )
    kwargs = {} if dropped is None else {"dropped_prompt_ids": frozenset(dropped)}
    manifest = build_assets(config, snapshots, base / "assets", **kwargs)
    return manifest, dict.fromkeys(models, tokenizer), slice_dir


def _all_rows(manifest, phase: str) -> dict[str, list[dict]]:
    by_run: dict[str, list[dict]] = {}
    for name in INVENTORY_NAMES:
        if name.startswith(phase.lower()):
            for row in _rows(manifest.root / "workloads" / name):
                by_run.setdefault(row["run_id"], []).append(row)
    return by_run


def _cells(slice_dir: Path) -> dict[tuple[int, str], list[str]]:
    raw = json.loads((slice_dir / "slice-manifest.json").read_bytes())["cells"]
    return {(int(k.split("|")[0]), k.split("|")[1]): v for k, v in raw.items()}


@pytest.fixture(scope="module")
def dev(tmp_path_factory):
    return build_v4(tmp_path_factory.mktemp("v4dev"), "dev")


@pytest.fixture(scope="module")
def final(tmp_path_factory):
    return build_v4(tmp_path_factory.mktemp("v4final"), "final")


# ---- loader ---------------------------------------------------------------------------------


def test_loader_reads_a_label_free_slice(tmp_path):
    assets = load_slice_assets_v4(label_free_slice(tmp_path))
    cells = assets.cells()
    assert set(cells) == {(t, s) for t in (*MIX_BINS, 2048) for s in SPLITS}
    assert len(cells[(64, "TRAIN")]) == PER_CELL
    assert all(set(row) == {"unit_id", "text", "l_tokens"} for row in assets.texts.values())
    assert assets.coverage["empty_bins"] == [32, 128]


def _add_weights(d: Path) -> None:
    (d / "mix1-weights.json").write_bytes(b"{}")


def _add_family_column(d: Path) -> None:
    rows = _rows(d / "pool-texts.jsonl")
    rows[0]["family"] = "F1"
    (d / "pool-texts.jsonl").write_bytes(b"".join(canonical_json_bytes(r) for r in rows))


def _manifest_edit(mutate):
    return lambda d: _edit_json(d / "slice-manifest.json", mutate)


def _labels_binding(body: dict) -> None:
    body["bindings"]["labels_sha256"] = "3" * 64


def _reorder_repeat(body: dict) -> None:
    body["repeat_subset"]["64|TRAIN"] = body["cells"]["64|TRAIN"][1:3]


def _family_key(body: dict) -> None:
    body["cells"]["F1|64|TRAIN"] = body["cells"].pop("64|TRAIN")


def _duplicate(body: dict) -> None:
    body["cells"]["256|TRAIN"][0] = body["cells"]["64|TRAIN"][0]


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (_add_weights, "holds no mix1-weights.json"),
        (_add_family_column, "keys must be exactly"),
        (_manifest_edit(_labels_binding), "binds no labels file"),
        (_manifest_edit(lambda b: b.update(schema_version="p1a-slice-v1")), "schema_version"),
        (_manifest_edit(lambda b: b.update(mode="FAMILY")), "mode must be LABEL_FREE"),
        (_manifest_edit(lambda b: b.update(lengths_source="POOL")), "lengths_source must be ENGINE"),
        (_manifest_edit(lambda b: b["bindings"].pop("engine_lengths_sha256")), "bindings must be exactly"),
        (_manifest_edit(_reorder_repeat), "not a prefix of the cell"),
        (_manifest_edit(_family_key), "is not 'L|split'"),
        (_manifest_edit(_duplicate), "listed in cells"),
        (
            lambda d: _edit_json(d / "coverage-report.json", lambda b: b["empty_bins"].append(64)),
            "declared EMPTY but has prompts",
        ),
    ],
)
def test_loader_refusals(tmp_path, mutate, match):
    slice_dir = label_free_slice(tmp_path)
    mutate(slice_dir)
    with pytest.raises(ValueError, match=match):
        load_slice_assets_v4(slice_dir)


# ---- build and verify -----------------------------------------------------------------------


def test_dev_build_has_no_family_anywhere_and_verifies(dev):
    manifest, tokenizers, _slice = dev
    raw = json.loads((manifest.root / "manifest.json").read_bytes())
    assert raw["schema_version"] == "2.2.0"
    assert raw["slice_mode"] == "LABEL_FREE"
    assert raw["request_sequence_sources"] == {}
    assert raw["empty_bins"] == [32, 128]
    assert not {"mix1_weights_sha256", "mix2_status", "empty_cells"} & raw.keys()
    assert set(raw["slice_bindings"]) == {
        "p1a_sha256", "pool_manifest_sha256", "clusters_sha256", "engine_lengths_sha256",
        "recount_manifest_sha256", "slice_manifest_sha256",
    }
    assert sorted(p.name for p in (manifest.root / "workloads" / "slice").iterdir()) == [
        "P1A.json", "coverage-report.json", "fixed-length.json", "pool-texts.jsonl",
        "slice-manifest.json",
    ]
    bank = _rows(manifest.root / "workloads" / "prompt-bank-v2.jsonl")
    assert bank and all("family" not in row for row in bank)
    for phase in ("MEASUREMENT", "WARMUP"):
        for rows in _all_rows(manifest, phase).values():
            assert all("family" not in row for row in rows)
    runs = expand_runs(_campaign("dev"))
    assert raw["attempt_counts"]["MEASUREMENT"] == sum(r.attempt_budget for r in runs) == 82005  # sample-size record 2026-12-04 §2 (K01/K16 cells); P05 by amendment A4; OPEN-DEV RHO020 by record 1 of 2026-12-07 §7
    report = verify_assets(manifest, synthetic_tokenizers=tokenizers)
    assert report.ok, report.errors


def test_mix_runs_take_each_bin_cell_in_stored_order(dev):
    """R3.4: within a mark the prompts are the (L bin, split) cell in order, cycling; the mark
    decides the output cap; no prompt of another split is served."""
    manifest, _tok, slice_dir = dev
    cells = _cells(slice_dir)
    runs = {r.run_id: r for r in expand_runs(_campaign("dev"))}
    checked = 0
    for phase in ("MEASUREMENT", "WARMUP"):
        for run_id, rows in _all_rows(manifest, phase).items():
            run = runs[run_id]
            if run.input_tokens is not None:
                continue
            split = run.split.value if phase == "MEASUREMENT" else "WARMUP"
            assert [r["attempt_index"] for r in rows] == list(range(len(rows)))
            for target in MIX_BINS:
                got = [r["prompt_id"] for r in rows if r["l_bin"] == target]
                want = list(itertools.islice(itertools.cycle(cells[(target, split)]), len(got)))
                assert got == want, (run_id, phase, target)
            assert all(r["output_tokens_max"] == OUTPUT_OF[r["l_bin"]] for r in rows)
            assert all(r["split"] == split and r["prompt_source"] == PROMPT_SOURCE_SLICE for r in rows)
            checked += 1
    assert checked == 2 * 40  # 40 MIX runs in dev: sample-size record 2026-12-04 §2 (K01 seed 61 removed); +2 OPEN-DEV RHO020, record 1 of 2026-12-07 §7


def test_mix_marks_are_near_uniform_and_differ_between_runs(dev):
    manifest, _tok, _slice = dev
    by_run = _all_rows(manifest, "MEASUREMENT")
    a = by_run["nvidia-campaign-v4-dev-main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed11"]
    b = by_run["nvidia-campaign-v4-dev-main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed29"]
    assert len(a) == 2200
    shares = Counter(r["l_bin"] for r in a)
    assert set(shares) == set(MIX_BINS)
    assert all(abs(n / len(a) - 0.25) < 0.04 for n in shares.values()), shares
    assert [r["l_bin"] for r in a] != [r["l_bin"] for r in b]


def test_every_mix_run_reaches_the_repeat_positions_of_each_cell(dev, final):
    """R3.11 (signed Q6): the repeat set of a cell is its first K <= 100 positions. Every MIX run
    draws each mark at least 100 times, so it serves those positions whatever the cell size."""
    minimum = None
    for manifest, _tok, slice_dir in (dev, final):
        repeat = json.loads((slice_dir / "slice-manifest.json").read_bytes())["repeat_subset"]
        for rows in _all_rows(manifest, "MEASUREMENT").values():
            marks = Counter(r["l_bin"] for r in rows)
            if set(marks) != set(MIX_BINS):
                continue  # E1 exact-fit cell
            minimum = min(marks.values()) if minimum is None else min(minimum, *marks.values())
            served = {r["prompt_id"] for r in rows}
            split = rows[0]["split"]
            for target in MIX_BINS:
                assert set(repeat[f"{target}|{split}"]) <= served
    assert minimum is not None and minimum >= 100


def test_e1_runs_cycle_the_exact_fit_block(dev):
    manifest, _tok, _slice = dev
    rows = _all_rows(manifest, "MEASUREMENT")["nvidia-campaign-v4-dev-main7b-E1-P03-FIXED_LENGTH-seed11"]
    assert len(rows) == 550
    assert {r["prompt_source"] for r in rows} == {PROMPT_SOURCE_EXACT_FIT}
    assert {(r["input_tokens"], r["output_tokens_max"], r["split"]) for r in rows} == {
        (256, 128, "TRAIN")
    }
    assert len({r["prompt_id"] for r in rows}) == 3


def test_first_rows_do_not_depend_on_the_attempt_budget(tmp_path):
    """The selector is a stream: changing a run's budget (the signed E3 sizes replace the
    provisional ones) leaves the rows it shares with the shorter run unchanged."""
    from paper1 import nvidia_workload as w

    campaign = _campaign("final")
    runs = expand_runs(campaign)
    assets = load_slice_assets_v4(label_free_slice(tmp_path))
    ctx = w._context_v4(campaign, assets, runs, frozenset())[0]
    run = next(r for r in runs if r.stage == "E3" and r.cell_id == "RHO092")
    short = dataclasses.replace(run, attempt_budget=700)

    def rows(plan, phase):
        return list(w._iter_attempt_rows_v2([plan], ctx, phase=phase, open_loop=True))

    long_rows = rows(run, "MEASUREMENT")
    assert len(long_rows) == run.attempt_budget > 700
    assert rows(short, "MEASUREMENT") == long_rows[:700]
    assert rows(short, "WARMUP") == rows(run, "WARMUP")


# ---- E6 reuses the E3 rho = 0.75 request sequence of the same seed ----------------------------


def _e6(seed: int) -> str:
    return f"nvidia-campaign-v4-final-main7b-E6-BURST075-NATURAL_EOS-seed{seed}"


def _e3(seed: int, cell: str = "RHO075") -> str:
    return f"nvidia-campaign-v4-final-main7b-E3-{cell}-NATURAL_EOS-seed{seed}"


def test_e6_sends_the_e3_rho075_sequence_for_all_six_seeds(final):
    manifest, tokenizers, _slice = final
    raw = json.loads((manifest.root / "manifest.json").read_bytes())
    assert raw["request_sequence_sources"] == {_e6(s): _e3(s) for s in FINAL_SEEDS}
    runs = {r.run_id: r for r in expand_runs(_campaign("final"))}
    for phase in ("MEASUREMENT", "WARMUP"):
        by_run = _all_rows(manifest, phase)
        for seed in FINAL_SEEDS:
            e6, e3 = by_run[_e6(seed)], by_run[_e3(seed)]
            budget = (
                runs[_e6(seed)].attempt_budget
                if phase == "MEASUREMENT"
                else runs[_e6(seed)].warmup_attempt_ceiling
            )
            assert len(e6) == budget <= len(e3)
            assert [[r[k] for k in SEQUENCE_KEYS] for r in e6] == [
                [r[k] for k in SEQUENCE_KEYS] for r in e3[:budget]
            ], (phase, seed)
            # The rows are the E6 run's own rows, not copies of E3 rows.
            assert all(r["run_id"] == _e6(seed) and r["request_id"].startswith(_e6(seed)) for r in e6)
            assert {r["arrival_mode"] for r in e6} == {"GAMMA_RENEWAL"}
    # Sequences differ between seeds and from another E3 load of the same seed.
    m = _all_rows(manifest, "MEASUREMENT")
    ids = lambda run_id: [r["prompt_id"] for r in m[run_id][:2200]]
    assert ids(_e6(11)) != ids(_e6(29))
    assert ids(_e6(11)) != ids(_e3(11, "RHO085"))
    report = verify_assets(manifest, synthetic_tokenizers=tokenizers)
    assert report.ok, report.errors


def test_e6_arrivals_own_gamma_stream_in_measurement_and_source_stream_in_warmup(final):
    manifest, _tok, _slice = final
    key = "unit_rate_exponential_increment"
    m, wu = _all_rows(manifest, "MEASUREMENT"), _all_rows(manifest, "WARMUP")
    for seed in (11, 97):
        own = unit_increments(_e6(seed), "MEASUREMENT", ArrivalMode.GAMMA_RENEWAL, 0.5)
        got = [r["unit_rate_gamma_increment"] for r in m[_e6(seed)]]
        assert got == list(itertools.islice(own, len(got)))
        assert {r["interarrival_shape"] for r in m[_e6(seed)]} == {0.5}
        assert got != [r[key] for r in m[_e3(seed)][: len(got)]]
        assert [r[key] for r in wu[_e6(seed)]] == [r[key] for r in wu[_e3(seed)]]
        assert [r["integrated_intensity_draw"] for r in wu[_e6(seed)]] == [
            r["integrated_intensity_draw"] for r in wu[_e3(seed)]
        ]


def test_request_sequence_source_refusals():
    runs = list(expand_runs(_campaign("final")))
    e6 = next(r for r in runs if r.stage == "E6")
    others = [r for r in runs if r is not e6]
    source = next(r for r in runs if r.run_id == _e3(e6.replicate_seed))

    def swap(new_source):
        return [new_source if r is source else r for r in others] + [e6]

    cases = [
        ([*others, dataclasses.replace(e6, request_sequence_from="E3/RHO999")], "no run E3/RHO999"),
        ([*others, dataclasses.replace(e6, request_sequence_from="E3")], "must be 'STAGE/CELL'"),
        ([r for r in others if r is not source] + [e6], "same model, generation mode and seed"),
        (swap(dataclasses.replace(source, attempt_budget=e6.attempt_budget - 1)), "shorter than"),
        (swap(dataclasses.replace(source, model_id="external3b")), "same model"),
        (swap(dataclasses.replace(source, request_sequence_from="E3/RHO092")), "same arrival mode but another load"),
    ]
    for plan, match in cases:
        with pytest.raises(ValueError, match=match):
            request_sequence_sources(plan)
    assert request_sequence_sources(runs)[e6.run_id] is source


# ---- verifier refusals and drops ------------------------------------------------------------


def test_verify_detects_a_changed_e6_row_a_family_key_and_a_changed_source_map(tmp_path):
    manifest, tokenizers, _slice = build_v4(tmp_path, "final")
    workloads = manifest.root / "workloads"
    done: list[bool] = []

    def swap_e6(_index, row):
        if not done and row["run_id"] == _e6(11) and row["l_bin"] == 64:
            row["prompt_id"] = "P1A-64-FINAL-069"
            done.append(True)

    _rewrite_jsonl(workloads / "measurement-open-skeleton.jsonl", swap_e6)
    _rewrite_jsonl(
        workloads / "prompt-bank-v2.jsonl",
        lambda index, row: row.update(family="F1") if index == 0 else None,
    )
    os.chmod(manifest.root / "manifest.json", 0o644)
    _edit_json(
        manifest.root / "manifest.json",
        lambda body: body["request_sequence_sources"].pop(_e6(11)),
    )
    errors = verify_assets(manifest, synthetic_tokenizers=tokenizers).errors
    assert _has(errors, "bank row schema mismatch")
    assert _has(errors, "request_sequence_sources are not re-derived")
    assert _has(errors, "semantic replay row mismatch", _e6(11))


def test_dropped_bin_prompt_is_skipped_in_order_and_floor_is_on_mix_bins_only(tmp_path):
    dropped = {"P1A-64-TRAIN-001"}
    manifest, tokenizers, slice_dir = build_v4(tmp_path, "dev-3b", dropped=dropped)
    raw = json.loads((manifest.root / "manifest.json").read_bytes())
    assert raw["dropped_prompt_ids"] == sorted(dropped)
    assert raw["dropped_prompts"] == {"64|TRAIN": 1}
    kept = [u for u in _cells(slice_dir)[(64, "TRAIN")] if u not in dropped]
    for rows in _all_rows(manifest, "MEASUREMENT").values():
        got = [r["prompt_id"] for r in rows if r["l_bin"] == 64]
        assert got == list(itertools.islice(itertools.cycle(kept), len(got)))
    assert verify_assets(manifest, synthetic_tokenizers=tokenizers).ok
    # Bin 2048 holds 2 prompts per split and is not a MIX1 bin: the build above accepted it.
    # A MIX1 bin below the floor in a served split is refused.
    short = label_free_slice(tmp_path / "short", per_cell=64)
    with pytest.raises(ValueError, match="floor applies to every MIX1 bin"):
        build_v4(tmp_path, "dev-3b-short", campaign=_campaign("dev-3b"), slice_dir=short,
                 dropped={"P1A-256-TRAIN-000"})


def test_v4_campaign_requires_a_slice_dir_and_is_deterministic(tmp_path):
    a, _tok, slice_dir = build_v4(tmp_path, "dev-3b")
    b, _tok2, _ = build_v4(tmp_path / "again", "dev-3b", slice_dir=slice_dir)
    for name in (*INVENTORY_NAMES, "prompt-bank-v2.jsonl"):
        assert (a.root / "workloads" / name).read_bytes() == (b.root / "workloads" / name).read_bytes()
    from tests.test_nvidia_workload import _synthetic_snapshot

    source = tmp_path / "src"
    source.mkdir()
    (source / "harness.py").write_text("VALUE = 1\n", encoding="utf-8")
    config = AssetBuildConfig(
        campaign=_campaign("dev-3b"), source_root=source, source_allowlist=("harness.py",),
        tokenizer_label="synthetic-test-fixture-not-qwen-evidence",
    )
    with pytest.raises(ValueError, match="require AssetBuildConfig.slice_dir"):
        build_assets(
            config,
            {m: _synthetic_snapshot(tmp_path / "s", m) for m in ("main7b", "external3b")},
            tmp_path / "out",
        )


def test_prompt_texts_with_unicode_line_separators_survive_build_verify_and_bank_split(tmp_path):
    """Real prompts contain U+2028 / U+0085 / form feeds; the bank is written raw (not
    ASCII-escaped), so every reader must split lines on "\\n" only (found on the real slice)."""
    from paper1.nvidia_commands import _load_bank_split

    slice_dir = label_free_slice(Path(os.path.realpath(tmp_path)) / "src")
    path = slice_dir / "pool-texts.jsonl"
    rows = _rows(path)
    odd = "line one\u2028line two\u0085line three\x0cend"
    rows[0]["text"] = odd
    path.write_bytes(b"".join(canonical_json_bytes(r) for r in rows))
    assert "\u2028".encode("utf-8") in path.read_bytes()
    # the v2 test helper _slice_counts splits with str.splitlines(); count here on "\n" only
    counts = {row["text"]: row["l_tokens"] for row in _rows_newline(path)}
    fixed = json.loads((slice_dir / "fixed-length.json").read_bytes())
    for by_split in fixed["targets"].values():
        for block in by_split.values():
            counts.update({entry["prompt"]: entry["target"] for entry in block["entries"]})
    manifest, tokenizers, _ = build_v4(tmp_path, "dev-3b", slice_dir=slice_dir, counts=counts)
    report = verify_assets(manifest, synthetic_tokenizers=tokenizers)
    assert report.ok, report.errors
    bank = _rows_newline(manifest.root / "workloads" / "prompt-bank-v2.jsonl")
    assert sum(1 for row in bank if row["prompt_text"] == odd) == 1
    split = _load_bank_split(manifest.root)
    assert len(split) == len(bank) and set(split.values()) == set(SPLITS)


def _rows_newline(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line]

