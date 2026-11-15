"""Campaign v4 (schema 1.3.0, label-free slice) through the local build command, the tokenizer
gate ``recount-slice`` and the release status (review of the S7 report, 2026-11-15).

Offline, synthetic slice and tokenizer. The v3 behaviour of the same commands stays covered by
tests/test_nvidia_release_v2.py.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from paper1.nvidia_commands import build_release_assets_v3, recount_slice
from paper1.nvidia_release import _verify_built_assets_v2_tree, workload_assets_v2_status
from paper1.nvidia_workload import _load_manifest, verify_assets
from tests.test_nvidia_release_v2 import (
    PLACEHOLDER,
    ROOT,
    TOKENIZER_DIRS,
    OffByOne,
    _expectations,
    _fake_recount,
    _snapshot_dir,
)
from tests.test_nvidia_workload_v2 import SliceCountTokenizer, _slice_counts
from tests.test_nvidia_workload_v4 import label_free_slice

DEV_3B = "nvidia-campaign-v4-dev-3b"


def _bundle(tmp_path: Path, *, per_cell: int = 70) -> tuple[Path, dict, dict]:
    """A minimal bundle with a v4 config, locks, tokenizer dirs, the placeholder and a
    label-free slice; returns (bundle, slice token counts, build kwargs)."""
    bundle = Path(os.path.realpath(tmp_path)) / "bundle"
    (bundle / "configs").mkdir(parents=True)
    shutil.copy2(ROOT / f"configs/{DEV_3B}.toml", bundle / "configs")
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copy2(ROOT / name, bundle / name)
    for name in TOKENIZER_DIRS:
        tok = bundle / "inputs/upstream" / name
        tok.mkdir(parents=True)
        (tok / "tokenizer.json").write_bytes(b'{"fixture":true}\n')
        (tok / "LICENSE").write_bytes(b"Synthetic fixture license; not a model license.\n")
        shutil.copy2(ROOT / "inputs/upstream" / name / "REVISION", tok / "REVISION")
    assets = bundle / "environment/nvidia/release-assets-v2"
    assets.mkdir(parents=True)
    (assets / "manifest.json").write_text(json.dumps(PLACEHOLDER), encoding="utf-8")
    slice_dir = label_free_slice(bundle / "slices", per_cell=per_cell)
    counts = _slice_counts(slice_dir)
    tokenizer = SliceCountTokenizer(counts)
    kwargs = {
        "config_path": bundle / f"configs/{DEV_3B}.toml",
        "slice_dir": slice_dir,
        "snapshot_dirs": {
            "main7b": bundle / "inputs/upstream" / TOKENIZER_DIRS[0],
            "external3b": bundle / "inputs/upstream" / TOKENIZER_DIRS[1],
        },
        "out_dir": assets,
        "synthetic_tokenizers": {"main7b": tokenizer, "external3b": tokenizer},
        "source_root": bundle,
    }
    return bundle, counts, kwargs


def _recount(assets: Path, tokenizer, snap: Path, out: Path, **kwargs):
    return recount_slice(
        assets_dir=assets, snapshot_dir=snap, out_path=out, tokenizer=tokenizer,
        probe_expectations=_expectations(snap), **kwargs,
    )


def test_build_command_builds_a_v4_tree_and_the_release_status_accepts_it(tmp_path):
    _bundle_dir, counts, kwargs = _bundle(tmp_path)
    assets = kwargs["out_dir"]
    assert workload_assets_v2_status(assets / "manifest.json") == "AWAITING_SLICE"
    manifest = build_release_assets_v3(**kwargs)
    raw = json.loads((assets / "manifest.json").read_bytes())
    assert raw["schema_version"] == "2.2.0" and raw["slice_mode"] == "LABEL_FREE"
    assert workload_assets_v2_status(assets / "manifest.json") == "ASSETS_BUILT"
    assert _verify_built_assets_v2_tree(assets) == []
    shipped = sorted(p.name for p in (assets / "slice").iterdir())
    assert shipped == sorted(p.name for p in (assets / "workloads/slice").iterdir())
    assert "mix1-weights.json" not in shipped and len(shipped) == 5
    # The shipped tree carries the extra top-level slice/ copy, so it is checked by the release
    # verifier above (as for v3); verify_assets runs on the tree without that copy.
    plain = tmp_path / "plain"
    shutil.copytree(assets, plain, ignore=lambda d, names: ["slice"] if Path(d) == assets else [])
    tokenizer = SliceCountTokenizer(counts)
    report = verify_assets(
        _load_manifest(plain),
        synthetic_tokenizers=dict.fromkeys(("main7b", "external3b"), tokenizer),
    )
    assert report.ok, report.errors
    assert manifest.root == assets
    # a built tree is replaced only through --dropped-from, as for v3
    with pytest.raises(FileExistsError, match="refusing to replace"):
        build_release_assets_v3(**kwargs)
    # a manifest 2.2.0 with a foreign field set is INVALID, not BUILT
    os.chmod(assets / "manifest.json", 0o644)
    (assets / "manifest.json").write_text(json.dumps({**raw, "mix1_weights_sha256": "0" * 64}))
    assert workload_assets_v2_status(assets / "manifest.json") == "INVALID"


def test_recount_gate_on_a_v4_tree_pass_rebuild_and_pass_again(tmp_path):
    _bundle_dir, counts, kwargs = _bundle(tmp_path)
    assets = kwargs["out_dir"]
    build_release_assets_v3(**kwargs)
    tokenizer = SliceCountTokenizer(counts)
    snap = _snapshot_dir(tmp_path)
    code, body = _recount(assets, tokenizer, snap, tmp_path / "r0.json")
    assert code == 0 and body["verdict"] == "PASS"
    assert body["slice_manifest_sha256"] == json.loads((assets / "manifest.json").read_bytes())[
        "slice_bindings"
    ]["slice_manifest_sha256"]

    bank = {
        json.loads(line)["prompt_id"]: json.loads(line)
        for line in (assets / "workloads/prompt-bank-v2.jsonl").read_text().splitlines()
    }
    warm = next(r for r in bank.values() if r["split"] == "WARMUP" and r["input_tokens"] == 85)
    final_xf = bank["xf-64-FINAL-000"]
    shifted = OffByOne(tokenizer, {warm["prompt_text"], final_xf["prompt_text"]})
    first = tmp_path / "r1.json"
    code, body = _recount(assets, shifted, snap, first, image_id="sha256:" + "e" * 64)
    assert code == 3 and body["verdict"] == "REBUILD_REQUIRED"
    assert body["recount"]["leaves_bin_per_cell"] == {"64|WARMUP": 1}  # label-free key: L|split
    assert body["recount"]["dropped_prompt_ids"] == [warm["prompt_id"]]
    assert body["recount"]["dropped_prompt_ids_final"] == ["xf-64-FINAL-000"]
    assert body["thresholds"]["r4c_cells_below_floor"] == []
    build_release_assets_v3(**kwargs, dropped_from=first)
    raw = json.loads((assets / "manifest.json").read_bytes())
    assert raw["dropped_prompt_ids"] == [warm["prompt_id"]]
    assert raw["dropped_prompts"] == {"64|WARMUP": 1}
    assert _verify_built_assets_v2_tree(assets) == []
    code, body = _recount(assets, shifted, snap, tmp_path / "r2.json")
    assert code == 0 and body["verdict"] == "PASS" and body["recount"]["pending_drop_count"] == 0


def test_recount_floor_is_decided_on_the_mix1_bins_of_a_label_free_tree(tmp_path):
    """Decision of 2026-11-15: the 64-prompt floor applies to the four MIX1 bins. Bin 2048 of
    the fixture holds 2 prompts per split and is never reported; a MIX1 cell that falls to 63
    stops the gate (STOP_R5)."""
    _bundle_dir, counts, kwargs = _bundle(tmp_path, per_cell=64)
    assets = kwargs["out_dir"]
    build_release_assets_v3(**kwargs)
    tokenizer = SliceCountTokenizer(counts)
    snap = _snapshot_dir(tmp_path)
    code, body = _recount(assets, tokenizer, snap, tmp_path / "ok.json")
    assert code == 0 and body["thresholds"]["r4c_cells_below_floor"] == []
    bank = [
        json.loads(line)
        for line in (assets / "workloads/prompt-bank-v2.jsonl").read_text().splitlines()
    ]
    edge = next(
        r for r in bank
        if r["split"] == "TRAIN" and r["l_bin"] == 64 and r["input_tokens"] == 85
        and r["prompt_source"] != "exact-fit"
    )
    code, body = _recount(assets, OffByOne(tokenizer, {edge["prompt_text"]}), snap, tmp_path / "stop.json")
    assert code == 2 and body["verdict"] == "STOP_R5"
    assert body["thresholds"]["r4c_cells_below_floor"] == [
        {"cell": "64|TRAIN", "kept": 63, "floor": 64}
    ]


def test_dropped_from_binds_the_label_free_slice_manifest(tmp_path):
    _bundle_dir, _counts, kwargs = _bundle(tmp_path)
    build_release_assets_v3(**kwargs)
    other = _fake_recount(kwargs["slice_dir"], tmp_path / "o.json")
    body = json.loads(other.read_bytes())
    body["slice_manifest_sha256"] = "2" * 64
    other.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(ValueError, match="another slice"):
        build_release_assets_v3(**kwargs, dropped_from=other)
