"""Unit tests for the lock-weights helper in prepare-operator-inputs.py."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from paper1.nvidia_release import (
    PINNED_MODEL_ASSET_DESCRIPTORS,
    prepare_release_assets,
)
from tests.operator_workflow_fixtures import PREPARE_INPUTS_SCRIPT, REPO_ROOT


def _make_safetensors_shard(tensor_name: str, payload: bytes) -> bytes:
    import struct

    header = {
        "__metadata__": {"format": "pt"},
        tensor_name: {
            "dtype": "F32",
            "shape": [len(payload) // 4] if len(payload) >= 4 else [1],
            "data_offsets": [0, len(payload)],
        },
    }
    header_json = json.dumps(header, separators=(",", ":")).encode("utf-8")
    header_len = len(header_json)
    return struct.pack("<Q", header_len) + header_json + payload


def _populate_model_dir(model_dir: Path, model_key: str, payload_bytes: bytes = b"\x00" * 64) -> None:
    model_dir.mkdir(parents=True, exist_ok=True)
    desc = PINNED_MODEL_ASSET_DESCRIPTORS[model_key]

    # Required metadata from local tokenizer dir
    src_tok = REPO_ROOT / desc.local_tokenizer_dir
    for item in src_tok.iterdir():
        if item.is_file():
            shutil.copy2(item, model_dir / item.name)

    # Required weights
    shards = [w for w in desc.required_weight_files if w != "model.safetensors.index.json"]
    weight_map = {f"layers.{idx}.weight": shard for idx, shard in enumerate(shards)}
    index_payload = {
        "metadata": {"total_size": len(shards) * len(payload_bytes)},
        "weight_map": weight_map,
    }
    (model_dir / "model.safetensors.index.json").write_text(
        json.dumps(index_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    for idx, shard in enumerate(shards):
        shard_data = _make_safetensors_shard(f"layers.{idx}.weight", payload_bytes)
        (model_dir / shard).write_bytes(shard_data)


def test_lock_weights_subcommand_parser() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    parser = mod.build_parser()
    args = parser.parse_args([
        "lock-weights",
        "--release", "environment/nvidia/release.json",
        "--assets-root", "/workspace/models",
        "--output", "/tmp/locked-release.json",
        "--download",
    ])
    assert args.mode == "lock-weights"
    assert args.release == Path("environment/nvidia/release.json")
    assert args.assets_root == Path("/workspace/models")
    assert args.output == Path("/tmp/locked-release.json")
    assert args.download is True


def test_lock_weights_requires_assets_root_or_hf_cache(tmp_path: Path) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    dummy_rel = tmp_path / "release.json"
    dummy_rel.write_text("{}", encoding="utf-8")

    with pytest.raises(ValueError, match="Either --assets-root or --hf-cache"):
        mod.lock_weights(release_path=dummy_rel)


def test_lock_weights_synthetic_assets_locks_all_8_files(tmp_path: Path) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # 1. Setup synthetic model directories
    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    _populate_model_dir(models_root / "external3b", "external3b")
    _populate_model_dir(models_root / "main7b", "main7b")

    # 2. Copy base release descriptor
    orig_rel = REPO_ROOT / "environment" / "nvidia" / "release.json"
    rel_copy = tmp_path / "release-staging.json"
    rel_copy.write_bytes(orig_rel.read_bytes())

    # Precondition: weight_file_digests are empty. The committed descriptor may already have
    # them pinned (PP-2, done on 2026-11-17), so the unpinned state is built on the copy; the
    # tool is then checked as before (signed 2026-11-17).
    initial_data = json.loads(rel_copy.read_text(encoding="utf-8"))
    for model_key in ("external3b", "main7b"):
        initial_data["models"][model_key]["weight_file_digests"] = {}
    rel_copy.write_text(json.dumps(initial_data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    initial_data = json.loads(rel_copy.read_text(encoding="utf-8"))
    assert initial_data["models"]["external3b"]["weight_file_digests"] == {}
    assert initial_data["models"]["main7b"]["weight_file_digests"] == {}

    # 3. Execute lock-weights
    res = mod.lock_weights(
        release_path=rel_copy,
        assets_root=assets_root,
    )

    assert res["status"] == "LOCKED"
    assert res["total_locked_files"] == 8
    assert len(res["model_digests"]["external3b"]) == 3
    assert len(res["model_digests"]["main7b"]) == 5

    # 4. Verify all 8 files on disk match the locked digests
    locked_data = json.loads(rel_copy.read_text(encoding="utf-8"))
    for mkey, mdir in [("external3b", models_root / "external3b"), ("main7b", models_root / "main7b")]:
        digests = locked_data["models"][mkey]["weight_file_digests"]
        for fname, expected_sha in digests.items():
            assert len(expected_sha) == 64
            actual_sha = hashlib.sha256((mdir / fname).read_bytes()).hexdigest()
            assert actual_sha == expected_sha

    # 5. Verify prepare_release_assets accepts the locked release descriptor
    report = prepare_release_assets(
        release_json_path=rel_copy,
        asset_root=models_root,
        require_full_weights=True,
    )
    assert report.verified is True
    assert report.full_weights_ready is True
    assert (models_root / "prepared-assets-receipt.json").is_file()


def test_lock_weights_output_flag_preserves_input(tmp_path: Path) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    _populate_model_dir(models_root / "external3b", "external3b")
    _populate_model_dir(models_root / "main7b", "main7b")

    input_rel = tmp_path / "release-input.json"
    output_rel = tmp_path / "release-locked.json"
    orig_bytes = (REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes()
    input_rel.write_bytes(orig_bytes)

    mod.lock_weights(
        release_path=input_rel,
        assets_root=assets_root,
        output_path=output_rel,
    )

    # Input file is byte-for-byte preserved
    assert input_rel.read_bytes() == orig_bytes
    # Output file contains locked digests
    locked = json.loads(output_rel.read_text(encoding="utf-8"))
    assert len(locked["models"]["external3b"]["weight_file_digests"]) == 3
    assert len(locked["models"]["main7b"]["weight_file_digests"]) == 5


def test_lock_weights_missing_shard_fails_closed(tmp_path: Path) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    _populate_model_dir(models_root / "external3b", "external3b")
    _populate_model_dir(models_root / "main7b", "main7b")

    # Remove one shard from main7b
    (models_root / "main7b" / "model-00004-of-00004.safetensors").unlink()

    rel_copy = tmp_path / "release.json"
    rel_copy.write_bytes((REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes())

    with pytest.raises(FileNotFoundError, match="Cannot locate all required weight files"):
        mod.lock_weights(release_path=rel_copy, assets_root=assets_root)


def test_lock_weights_hf_cache_layout(tmp_path: Path) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    hf_cache = tmp_path / "hf_cache"
    snap3b = (
        hf_cache
        / "models--Qwen--Qwen2.5-3B-Instruct"
        / "snapshots"
        / PINNED_MODEL_ASSET_DESCRIPTORS["external3b"].revision
    )
    snap7b = (
        hf_cache
        / "models--Qwen--Qwen2.5-7B-Instruct"
        / "snapshots"
        / PINNED_MODEL_ASSET_DESCRIPTORS["main7b"].revision
    )
    _populate_model_dir(snap3b, "external3b")
    _populate_model_dir(snap7b, "main7b")

    rel_copy = tmp_path / "release.json"
    rel_copy.write_bytes((REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes())

    res = mod.lock_weights(
        release_path=rel_copy,
        hf_cache=hf_cache,
    )
    assert res["status"] == "LOCKED"
    assert res["total_locked_files"] == 8


def test_lock_weights_missing_huggingface_hub_raises_runtime_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    rel_copy = tmp_path / "release.json"
    rel_copy.write_bytes((REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes())

    monkeypatch.setitem(sys.modules, "huggingface_hub", None)

    with pytest.raises(
        RuntimeError, match="huggingface_hub package is required when --download is specified."
    ):
        mod.lock_weights(
            release_path=rel_copy,
            assets_root=tmp_path / "nonexistent",
            download=True,
        )


def test_lock_weights_atomic_write_preserves_destination_on_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.util
    import re

    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    _populate_model_dir(models_root / "external3b", "external3b")
    _populate_model_dir(models_root / "main7b", "main7b")

    dest_file = tmp_path / "locked_output.json"
    initial_bytes = b'{"sentinel": "original_content"}\n'
    dest_file.write_bytes(initial_bytes)

    monkeypatch.setattr(mod, "_HEX64_PATTERN", re.compile(r"^NOMATCH$"))

    rel_copy = tmp_path / "release.json"
    rel_copy.write_bytes((REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes())

    with pytest.raises(ValueError, match="Computed invalid SHA-256 digest"):
        mod.lock_weights(
            release_path=rel_copy,
            assets_root=assets_root,
            output_path=dest_file,
        )

    assert dest_file.read_bytes() == initial_bytes
    temp_files = [p for p in tmp_path.iterdir() if p.name.startswith(".locked_output.json.")]
    assert temp_files == []


def test_release_descriptor_read_only_verification() -> None:
    from paper1.nvidia_release import verify_release_descriptor

    rel_path = REPO_ROOT / "environment" / "nvidia" / "release.json"
    report = verify_release_descriptor(rel_path, repo_root=REPO_ROOT)
    assert report.descriptor_verified is True
    assert report.verified_file_count == 104  # INTERIM (Q9) 2026-12-09: 104 = 102 + nvidia_spool.py and nvidia_replacement.py (batch plan Q43 finding 1); was 102: 102 with the replacement and top-up configs and the E3 sizes record (I3 ff639a9, I4 8a08c77); release re-cut for the signed D4 note (2026-11-30): 99 with budget_writer.py (2026-11-25: 98; 2026-11-20: 93; P5 2026-11-16: 92; R18: 87)
    assert len(report.errors) == 0
    assert len(report.missing_files) == 0
    assert len(report.mismatched_files) == 0

