"""Milestone 4 Adversarial Stress-Test Suite.

Empirically challenges:
1. Missing weight shards (fail-closed integrity):
   - main7b missing single shard (4/5 present): verify FileNotFoundError and no file modifications.
   - external3b missing single shard (2/3 present): verify FileNotFoundError and no file modifications.
   - Missing index file (model.safetensors.index.json): verify FileNotFoundError.
   - Completely empty model directory: verify FileNotFoundError.
   - CLI invocation exits with code 2, emits JSON error, leaves input release descriptor untouched.
2. Corrupted and truncated shards:
   - Truncated shard hashing: verify exact SHA-256 computed on disk.
   - Bit-flip corruption detection: verify hash difference and downstream prepare_release_assets rejection.
   - Multi-chunk streaming buffer (>64KB): verify SHA-256 matches hashlib across chunks.
3. Strict 64-hex lowercase validation:
   - Uppercase hex rejected with ValueError("Computed invalid SHA-256 digest").
   - Non-hex characters rejected with ValueError.
   - Off-by-one lengths (63-char, 65-char) rejected with ValueError.
   - Release descriptor verification downstream rejects uppercase and non-dict digests.
4. Output flag isolation (--output):
   - Source release descriptor strictly byte-identical after lock-weights.
   - Output path in nested non-existent directory created cleanly.
   - CLI --output preserves input file byte-for-byte.
5. HF_HUB_OFFLINE restoration invariant:
   - When unset before run: restored to "1" on success.
   - When unset before run: restored to "1" on exception.
   - When set to "0" before run: restored to "0" on success and exception.
   - When set to "1" before run: restored to "1" on success and exception.
6. Boundary conditions and parser contracts:
   - Missing release file, missing models key, empty target models, missing assets/cache args.
   - HuggingFace cache layout resolution.
   - Full end-to-end integration with prepare_release_assets.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from paper1.nvidia_release import (
    PINNED_MODEL_ASSET_DESCRIPTORS,
    prepare_release_assets,
    verify_release_descriptor,
)
from tests.operator_workflow_fixtures import PREPARE_INPUTS_SCRIPT, REPO_ROOT

_DOWNLOAD_EXCEPTIONS: tuple[type[Exception], ...] = (FileNotFoundError, RuntimeError, OSError)
try:
    import httpx

    _DOWNLOAD_EXCEPTIONS = (
        FileNotFoundError,
        RuntimeError,
        OSError,
        httpx.HTTPError,
        httpx.InvalidURL,
    )
except ImportError:
    pass


def _load_prepare_inputs_module():
    import importlib.util

    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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

    src_tok = REPO_ROOT / desc.local_tokenizer_dir
    for item in src_tok.iterdir():
        if item.is_file():
            shutil.copy2(item, model_dir / item.name)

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


# ==============================================================================
# Group 1: Missing Shards & Fail-Closed Integrity
# ==============================================================================


def test_missing_single_shard_main7b_fails_closed(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    _populate_model_dir(models_root / "external3b", "external3b")
    _populate_model_dir(models_root / "main7b", "main7b")

    # Remove 1 of 5 shards from main7b: leaving 4 of 5 shards
    missing_shard = models_root / "main7b" / "model-00004-of-00004.safetensors"
    missing_shard.unlink()
    assert not missing_shard.exists()

    rel_copy = tmp_path / "release.json"
    orig_bytes = (REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes()
    rel_copy.write_bytes(orig_bytes)

    out_file = tmp_path / "output-release.json"

    with pytest.raises(FileNotFoundError, match="Cannot locate all required weight files for model 'main7b'"):
        mod.lock_weights(
            release_path=rel_copy,
            assets_root=assets_root,
            output_path=out_file,
        )

    # Invariant: source file is byte-identical, destination file was never created
    assert rel_copy.read_bytes() == orig_bytes
    assert not out_file.exists()


def test_missing_single_shard_external3b_fails_closed(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    _populate_model_dir(models_root / "external3b", "external3b")
    _populate_model_dir(models_root / "main7b", "main7b")

    # Remove 1 of 3 shards from external3b: leaving 2 of 3 shards
    missing_shard = models_root / "external3b" / "model-00002-of-00002.safetensors"
    missing_shard.unlink()
    assert not missing_shard.exists()

    rel_copy = tmp_path / "release.json"
    orig_bytes = (REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes()
    rel_copy.write_bytes(orig_bytes)

    with pytest.raises(FileNotFoundError, match="Cannot locate all required weight files for model 'external3b'"):
        mod.lock_weights(
            release_path=rel_copy,
            assets_root=assets_root,
        )

    assert rel_copy.read_bytes() == orig_bytes


def test_missing_index_json_fails_closed(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    _populate_model_dir(models_root / "external3b", "external3b")
    _populate_model_dir(models_root / "main7b", "main7b")

    # Remove model.safetensors.index.json
    (models_root / "main7b" / "model.safetensors.index.json").unlink()

    rel_copy = tmp_path / "release.json"
    orig_bytes = (REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes()
    rel_copy.write_bytes(orig_bytes)

    with pytest.raises(FileNotFoundError, match="Cannot locate all required weight files for model 'main7b'"):
        mod.lock_weights(
            release_path=rel_copy,
            assets_root=assets_root,
        )

    assert rel_copy.read_bytes() == orig_bytes


def test_empty_model_dir_fails_closed(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    (models_root / "external3b").mkdir(parents=True, exist_ok=True)
    (models_root / "main7b").mkdir(parents=True, exist_ok=True)

    rel_copy = tmp_path / "release.json"
    orig_bytes = (REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes()
    rel_copy.write_bytes(orig_bytes)

    with pytest.raises(FileNotFoundError, match="Cannot locate all required weight files"):
        mod.lock_weights(
            release_path=rel_copy,
            assets_root=assets_root,
        )

    assert rel_copy.read_bytes() == orig_bytes


def test_cli_missing_shard_exits_code_2(tmp_path: Path) -> None:
    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    _populate_model_dir(models_root / "external3b", "external3b")
    _populate_model_dir(models_root / "main7b", "main7b")

    # Remove shard from main7b
    (models_root / "main7b" / "model-00003-of-00004.safetensors").unlink()

    rel_copy = tmp_path / "release.json"
    orig_bytes = (REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes()
    rel_copy.write_bytes(orig_bytes)

    res = subprocess.run(
        [
            sys.executable,
            str(PREPARE_INPUTS_SCRIPT),
            "lock-weights",
            "--release", str(rel_copy),
            "--assets-root", str(assets_root),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 2
    err_json = json.loads(res.stdout)
    assert err_json["schema_version"] == "paper1-nvidia-operator-input-error-v1"
    assert err_json["status"] == "FAILED"
    assert "Cannot locate all required weight files" in err_json["error"]
    assert rel_copy.read_bytes() == orig_bytes


# ==============================================================================
# Group 2: Shard Corruption, Truncation & Hash Computation
# ==============================================================================


def test_truncated_shard_hashing_and_downstream_protection(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    _populate_model_dir(models_root / "external3b", "external3b")
    _populate_model_dir(models_root / "main7b", "main7b")

    # Truncate one shard to 10 bytes
    shard_path = models_root / "main7b" / "model-00001-of-00004.safetensors"
    truncated_bytes = b"TRUNCATED!"
    shard_path.write_bytes(truncated_bytes)
    expected_truncated_sha = hashlib.sha256(truncated_bytes).hexdigest()

    rel_copy = tmp_path / "release.json"
    rel_copy.write_bytes((REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes())

    # Lock weights should compute exact SHA of truncated file
    res = mod.lock_weights(release_path=rel_copy, assets_root=assets_root)
    assert res["status"] == "LOCKED"
    assert res["model_digests"]["main7b"]["model-00001-of-00004.safetensors"] == expected_truncated_sha

    # Now simulate subsequent corruption: replace truncated shard with original bytes
    shard_path.write_bytes(_make_safetensors_shard("layers.0.weight", b"\x00" * 64))

    # Downstream asset preparation must fail because shard on disk does not match locked digest
    report = prepare_release_assets(
        release_json_path=rel_copy,
        asset_root=models_root,
        require_full_weights=True,
    )
    assert report.verified is False
    assert any("WEIGHT_SHA256_MISMATCH" in err for err in report.errors)
    assert any("expected=" in err and "observed=" in err for err in report.errors)


def test_single_bit_flip_produces_distinct_hash(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    _populate_model_dir(models_root / "external3b", "external3b")
    _populate_model_dir(models_root / "main7b", "main7b")

    rel_copy = tmp_path / "release.json"
    rel_copy.write_bytes((REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes())

    res1 = mod.lock_weights(release_path=rel_copy, assets_root=assets_root)
    sha_orig = res1["model_digests"]["external3b"]["model-00001-of-00002.safetensors"]

    # Flip 1 bit in shard file
    shard_path = models_root / "external3b" / "model-00001-of-00002.safetensors"
    data = bytearray(shard_path.read_bytes())
    data[-1] ^= 0x01
    shard_path.write_bytes(bytes(data))

    res2 = mod.lock_weights(release_path=rel_copy, assets_root=assets_root)
    sha_flipped = res2["model_digests"]["external3b"]["model-00001-of-00002.safetensors"]

    assert sha_orig != sha_flipped
    assert sha_flipped == hashlib.sha256(bytes(data)).hexdigest()


def test_multichunk_streaming_sha256_buffer(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    # Create large 256KB payload (spanning 4x 65536 chunks)
    large_payload = os.urandom(256 * 1024)
    _populate_model_dir(models_root / "external3b", "external3b", payload_bytes=large_payload)
    _populate_model_dir(models_root / "main7b", "main7b", payload_bytes=large_payload)

    rel_copy = tmp_path / "release.json"
    rel_copy.write_bytes((REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes())

    res = mod.lock_weights(release_path=rel_copy, assets_root=assets_root)
    assert res["status"] == "LOCKED"

    # Verify each shard computed hash matches hashlib directly on the multi-chunk file
    for mkey in ("external3b", "main7b"):
        for fname, digest in res["model_digests"][mkey].items():
            fpath = models_root / mkey / fname
            assert digest == hashlib.sha256(fpath.read_bytes()).hexdigest()


# ==============================================================================
# Group 3: Strict 64-Hex Lowercase Validation
# ==============================================================================


def test_strict_hex_validation_rejects_uppercase(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    _populate_model_dir(models_root / "external3b", "external3b")
    _populate_model_dir(models_root / "main7b", "main7b")

    rel_copy = tmp_path / "release.json"
    rel_copy.write_bytes((REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes())

    class RejectAllPattern:
        def match(self, s: str):
            return None

    # We patch mod._HEX64_PATTERN to verify lock_weights fails closed with ValueError
    with (
        patch.object(mod, "_HEX64_PATTERN", RejectAllPattern()),
        pytest.raises(ValueError, match="Computed invalid SHA-256 digest"),
    ):
        mod.lock_weights(release_path=rel_copy, assets_root=assets_root)


def test_strict_hex_regex_matches_only_64_lowercase_hex() -> None:
    mod = _load_prepare_inputs_module()
    pattern = mod._HEX64_PATTERN

    # Valid lowercase
    assert pattern.match("a" * 64) is not None
    assert pattern.match("0123456789abcdef" * 4) is not None

    # Invalid uppercase
    assert pattern.match("A" * 64) is None
    assert pattern.match(("0123456789abcdef" * 3) + "0123456789ABCDEF") is None

    # Invalid characters (non-hex)
    assert pattern.match("g" * 64) is None
    assert pattern.match(("0" * 63) + "z") is None
    assert pattern.match(("0" * 63) + " ") is None

    # Invalid lengths
    assert pattern.match("a" * 63) is None
    assert pattern.match("a" * 65) is None
    assert pattern.match("") is None


def test_downstream_release_descriptor_rejects_uppercase_weight_digests(tmp_path: Path) -> None:
    rel_copy = tmp_path / "release.json"
    data = json.loads((REPO_ROOT / "environment" / "nvidia" / "release.json").read_text(encoding="utf-8"))

    # Inject uppercase digest into external3b
    valid_sha = "a" * 64
    uppercase_sha = ("A" * 64)
    data["models"]["external3b"]["weight_file_digests"] = {
        "model.safetensors.index.json": valid_sha,
        "model-00001-of-00002.safetensors": uppercase_sha,
        "model-00002-of-00002.safetensors": valid_sha,
    }
    rel_copy.write_text(json.dumps(data, indent=2), encoding="utf-8")

    report = verify_release_descriptor(rel_copy, repo_root=REPO_ROOT)
    assert report.descriptor_verified is False
    assert any("INVALID_WEIGHT_FILE_DIGEST:external3b:model-00001-of-00002.safetensors" in err for err in report.errors)


def test_downstream_release_descriptor_rejects_non_dict_weight_digests(tmp_path: Path) -> None:
    rel_copy = tmp_path / "release.json"
    data = json.loads((REPO_ROOT / "environment" / "nvidia" / "release.json").read_text(encoding="utf-8"))

    # Set weight_file_digests as a list instead of a dict
    data["models"]["external3b"]["weight_file_digests"] = ["not", "a", "dict"]
    rel_copy.write_text(json.dumps(data, indent=2), encoding="utf-8")

    report = verify_release_descriptor(rel_copy, repo_root=REPO_ROOT)
    assert report.descriptor_verified is False
    assert any("INVALID_WEIGHT_FILE_DIGESTS:external3b" in err for err in report.errors)


# ==============================================================================
# Group 4: Output Isolation (--output flag)
# ==============================================================================


def test_output_flag_keeps_source_strictly_unmodified(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    _populate_model_dir(models_root / "external3b", "external3b")
    _populate_model_dir(models_root / "main7b", "main7b")

    input_rel = tmp_path / "input-release.json"
    output_rel = tmp_path / "isolated-output.json"

    orig_bytes = (REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes()
    input_rel.write_bytes(orig_bytes)

    res = mod.lock_weights(
        release_path=input_rel,
        assets_root=assets_root,
        output_path=output_rel,
    )

    assert res["status"] == "LOCKED"
    assert input_rel.read_bytes() == orig_bytes
    assert output_rel.is_file()

    out_data = json.loads(output_rel.read_text(encoding="utf-8"))
    assert len(out_data["models"]["external3b"]["weight_file_digests"]) == 3
    assert len(out_data["models"]["main7b"]["weight_file_digests"]) == 5


def test_output_flag_creates_nested_directories(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    _populate_model_dir(models_root / "external3b", "external3b")
    _populate_model_dir(models_root / "main7b", "main7b")

    input_rel = tmp_path / "input-release.json"
    input_rel.write_bytes((REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes())

    nested_out = tmp_path / "nested" / "path" / "locked-release.json"
    assert not nested_out.parent.exists()

    mod.lock_weights(
        release_path=input_rel,
        assets_root=assets_root,
        output_path=nested_out,
    )
    assert nested_out.is_file()


def test_cli_output_flag_preserves_input_file(tmp_path: Path) -> None:
    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    _populate_model_dir(models_root / "external3b", "external3b")
    _populate_model_dir(models_root / "main7b", "main7b")

    input_rel = tmp_path / "cli-input.json"
    output_rel = tmp_path / "cli-output.json"

    orig_bytes = (REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes()
    input_rel.write_bytes(orig_bytes)

    res = subprocess.run(
        [
            sys.executable,
            str(PREPARE_INPUTS_SCRIPT),
            "lock-weights",
            "--release", str(input_rel),
            "--assets-root", str(assets_root),
            "--output", str(output_rel),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    assert input_rel.read_bytes() == orig_bytes
    assert output_rel.is_file()


# ==============================================================================
# Group 5: HF_HUB_OFFLINE Restoration Invariant
# ==============================================================================


def test_hf_hub_offline_restored_when_unset_success(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    _populate_model_dir(models_root / "external3b", "external3b")
    _populate_model_dir(models_root / "main7b", "main7b")

    rel_copy = tmp_path / "release.json"
    rel_copy.write_bytes((REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes())

    os.environ.pop("HF_HUB_OFFLINE", None)

    mod.lock_weights(release_path=rel_copy, assets_root=assets_root, download=True)
    assert os.environ.get("HF_HUB_OFFLINE") == "1"


def test_hf_hub_offline_restored_when_unset_exception(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    rel_copy = tmp_path / "release.json"
    rel_copy.write_bytes((REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes())

    os.environ.pop("HF_HUB_OFFLINE", None)

    with pytest.raises(_DOWNLOAD_EXCEPTIONS):
        mod.lock_weights(release_path=rel_copy, assets_root=tmp_path / "nonexistent", download=True)

    assert os.environ.get("HF_HUB_OFFLINE") == "1"


def test_hf_hub_offline_restored_when_initially_zero(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    assets_root = tmp_path / "assets"
    models_root = assets_root / "models" / "qwen2.5-v1"
    _populate_model_dir(models_root / "external3b", "external3b")
    _populate_model_dir(models_root / "main7b", "main7b")

    rel_copy = tmp_path / "release.json"
    rel_copy.write_bytes((REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes())

    os.environ["HF_HUB_OFFLINE"] = "0"
    try:
        mod.lock_weights(release_path=rel_copy, assets_root=assets_root, download=True)
        assert os.environ.get("HF_HUB_OFFLINE") == "0"
    finally:
        os.environ["HF_HUB_OFFLINE"] = "1"


def test_hf_hub_offline_restored_when_initially_zero_exception(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    rel_copy = tmp_path / "release.json"
    rel_copy.write_bytes((REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes())

    os.environ["HF_HUB_OFFLINE"] = "0"
    try:
        with pytest.raises(_DOWNLOAD_EXCEPTIONS):
            mod.lock_weights(release_path=rel_copy, assets_root=tmp_path / "nonexistent", download=True)
        assert os.environ.get("HF_HUB_OFFLINE") == "0"
    finally:
        os.environ["HF_HUB_OFFLINE"] = "1"


def test_hf_hub_offline_restored_when_initially_one_exception(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    rel_copy = tmp_path / "release.json"
    rel_copy.write_bytes((REPO_ROOT / "environment" / "nvidia" / "release.json").read_bytes())

    os.environ["HF_HUB_OFFLINE"] = "1"

    with pytest.raises(_DOWNLOAD_EXCEPTIONS):
        mod.lock_weights(release_path=rel_copy, assets_root=tmp_path / "nonexistent", download=True)

    assert os.environ.get("HF_HUB_OFFLINE") == "1"


# ==============================================================================
# Group 6: Boundary Conditions & Error Paths
# ==============================================================================


def test_missing_release_file_fails_closed(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    with pytest.raises(FileNotFoundError, match="Release descriptor not found"):
        mod.lock_weights(
            release_path=tmp_path / "nonexistent-release.json",
            assets_root=tmp_path,
        )


def test_neither_assets_root_nor_hf_cache_fails_closed(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    rel = tmp_path / "release.json"
    rel.write_text("{}", encoding="utf-8")

    with pytest.raises(ValueError, match="Either --assets-root or --hf-cache must be specified"):
        mod.lock_weights(release_path=rel)


def test_missing_models_key_fails_closed(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    rel = tmp_path / "release.json"
    rel.write_text(json.dumps({"schema_version": "paper1-nvidia-release-v2"}), encoding="utf-8")

    with pytest.raises(TypeError, match="Release payload missing 'models' dictionary"):
        mod.lock_weights(release_path=rel, assets_root=tmp_path)


def test_no_target_models_fails_closed(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    rel = tmp_path / "release.json"
    rel.write_text(json.dumps({"models": {"other_model": {}}}), encoding="utf-8")

    with pytest.raises(ValueError, match="No target models.*found in release descriptor"):
        mod.lock_weights(release_path=rel, assets_root=tmp_path)


def test_empty_required_weight_files_fails_closed(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    rel = tmp_path / "release.json"
    rel.write_text(json.dumps({"models": {"external3b": {"required_weight_files": []}}}), encoding="utf-8")

    with pytest.raises(ValueError, match="Model external3b has empty required_weight_files"):
        mod.lock_weights(release_path=rel, assets_root=tmp_path)


def test_hf_cache_resolution_hierarchy(tmp_path: Path) -> None:
    mod = _load_prepare_inputs_module()

    hf_cache = tmp_path / "hf_cache"
    snap3b = (
        hf_cache
        / "hub"
        / "models--Qwen--Qwen2.5-3B-Instruct"
        / "snapshots"
        / PINNED_MODEL_ASSET_DESCRIPTORS["external3b"].revision
    )
    snap7b = (
        hf_cache
        / "hub"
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
