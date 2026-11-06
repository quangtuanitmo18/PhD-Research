"""Comprehensive test suite for analysis.datasets.v2_loader.

Verifies happy paths against real frozen assets and synthetic bundles,
error handling for malformed and truncated JSON, missing mandatory files,
duplicate prompt IDs, symlink rejection across files and directories,
source byte SHA-256 integrity, and streaming inventory generator behavior.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest

from analysis.datasets.v2_loader import (
    AssetFileRecord,
    AssetLoaderError,
    CorruptedJsonlLineError,
    DigestMismatchError,
    DuplicatePromptIdError,
    FileMutatedDuringReadError,
    MalformedJsonError,
    MissingAssetFileError,
    NonRegularFileError,
    SymlinkSecurityError,
    V2AssetBundle,
    canonical_json_bytes,
    read_v2_assets,
    stream_inventory_records,
)

ROOT = Path(__file__).resolve().parents[3]
REAL_ASSET_ROOT = ROOT / "environment" / "nvidia" / "release-assets-v1"


@pytest.fixture
def real_asset_root() -> Path:
    """Provides path to real frozen assets; skips test if directory is absent."""
    if not REAL_ASSET_ROOT.is_dir():
        pytest.skip(f"Real asset root not found at {REAL_ASSET_ROOT}")
    return REAL_ASSET_ROOT


@pytest.fixture
def sample_prompt_bank_rows() -> list[dict[str, Any]]:
    """Minimal valid prompt bank rows with unique prompt IDs and required dimensions."""
    return [
        {
            "prompt_id": "test-prompt-001",
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "BOUNDED_SUMMARIZATION",
            "expected_input_tokens": 32,
            "output_tokens_max": 16,
            "variant_id": "var-01",
            "prompt_group_id": "group-01",
            "messages": [{"role": "user", "content": "Sample prompt content 1"}],
            "content_repetitions": 1,
            "content_unit": "word",
            "max_content_repetitions": 8192,
            "template_identity": "amber",
            "variant_index": 0,
            "prompt_sha256": hashlib.sha256(b"Sample prompt content 1").hexdigest(),
        },
        {
            "prompt_id": "test-prompt-002",
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "expected_input_tokens": 64,
            "output_tokens_max": 32,
            "variant_id": "var-02",
            "prompt_group_id": "group-02",
            "messages": [{"role": "user", "content": "Sample prompt content 2"}],
            "content_repetitions": 1,
            "content_unit": "word",
            "max_content_repetitions": 8192,
            "template_identity": "amber",
            "variant_index": 1,
            "prompt_sha256": hashlib.sha256(b"Sample prompt content 2").hexdigest(),
        },
    ]


@pytest.fixture
def sample_campaign_dict() -> dict[str, Any]:
    """Minimal valid campaign dict conforming to canonical JSON structure."""
    return {
        "campaign_id": "synthetic-test-campaign-v1",
        "schema_version": "1.0.0",
        "seeds": [11, 29],
        "models": [
            {
                "model_id": "main7b",
                "repository_id": "Qwen/Qwen2.5-7B-Instruct",
                "revision": "rev1",
            }
        ],
        "cells": [
            {
                "cell_id": "P01",
                "model_id": "main7b",
                "stage": "E1",
                "arrival_mode": "SEQUENTIAL",
                "input_tokens": 32,
                "output_max_tokens": 16,
                "sampling_class": "ORDINARY",
                "client_concurrency": 1,
                "generation_modes": ["FIXED_LENGTH"],
                "seed_splits": [{"seed": 11, "split": "TRAIN"}],
            }
        ],
        "limits": {"drain_timeout_s": 600, "outstanding_cap": 512, "request_timeout_s": 300},
        "serving": {"max_model_len": 8192, "engine": "vLLM"},
    }


@pytest.fixture
def minimal_valid_bundle(
    tmp_path: Path,
    sample_prompt_bank_rows: list[dict[str, Any]],
    sample_campaign_dict: dict[str, Any],
) -> Path:
    """Constructs a clean, minimal valid asset tree in tmp_path."""
    bundle_root = tmp_path / "asset_bundle"
    workloads = bundle_root / "workloads"
    workloads.mkdir(parents=True)

    # Write campaign.json (canonical format)
    campaign_bytes = canonical_json_bytes(sample_campaign_dict)
    (workloads / "campaign.json").write_bytes(campaign_bytes)

    # Write prompt-bank.json
    prompt_bytes = json.dumps(sample_prompt_bank_rows, indent=2).encode("utf-8")
    (workloads / "prompt-bank.json").write_bytes(prompt_bytes)

    # Write tokenizer-input-receipt.json
    receipt = {
        "schema_version": "nvidia-tokenizer-input-receipt-v1",
        "label": "synthetic-test-receipt",
        "snapshot_inputs": {},
    }
    receipt_bytes = json.dumps(receipt).encode("utf-8")
    (workloads / "tokenizer-input-receipt.json").write_bytes(receipt_bytes)

    # Write inventory .jsonl files
    inventory_lines = [
        json.dumps({"request_id": "req-001", "prompt_id": "test-prompt-001", "attempt_index": 0})
        + "\n",
        json.dumps({"request_id": "req-002", "prompt_id": "test-prompt-002", "attempt_index": 1})
        + "\n",
    ]
    inv_content = "".join(inventory_lines)
    for inv_name in (
        "measurement-closed-inventory.jsonl",
        "measurement-open-skeleton.jsonl",
        "warmup-closed-inventory.jsonl",
        "warmup-open-skeleton.jsonl",
    ):
        (workloads / inv_name).write_text(inv_content, encoding="utf-8")

    # Write manifest.json
    manifest = {
        "schema_version": "2.0.0",
        "campaign_sha256": hashlib.sha256(campaign_bytes).hexdigest(),
        "files": {
            "workloads/campaign.json": hashlib.sha256(campaign_bytes).hexdigest(),
            "workloads/prompt-bank.json": hashlib.sha256(prompt_bytes).hexdigest(),
            "workloads/tokenizer-input-receipt.json": hashlib.sha256(receipt_bytes).hexdigest(),
            "workloads/measurement-closed-inventory.jsonl": hashlib.sha256(
                inv_content.encode("utf-8")
            ).hexdigest(),
            "workloads/measurement-open-skeleton.jsonl": hashlib.sha256(
                inv_content.encode("utf-8")
            ).hexdigest(),
            "workloads/warmup-closed-inventory.jsonl": hashlib.sha256(
                inv_content.encode("utf-8")
            ).hexdigest(),
            "workloads/warmup-open-skeleton.jsonl": hashlib.sha256(
                inv_content.encode("utf-8")
            ).hexdigest(),
        },
    }
    (bundle_root / "manifest.json").write_bytes(json.dumps(manifest).encode("utf-8"))

    return bundle_root


# ---------------------------------------------------------------------------
# Exception Hierarchy Verification
# ---------------------------------------------------------------------------


def test_exception_hierarchy() -> None:
    """Verifies complete dual-inheritance exception hierarchy contracts."""
    assert issubclass(SymlinkSecurityError, (AssetLoaderError, OSError, ValueError))
    assert issubclass(
        MissingAssetFileError, (AssetLoaderError, FileNotFoundError, OSError, ValueError)
    )
    assert issubclass(MalformedJsonError, (AssetLoaderError, ValueError))
    assert issubclass(DuplicatePromptIdError, (AssetLoaderError, ValueError))
    assert issubclass(FileMutatedDuringReadError, (AssetLoaderError, OSError, ValueError))
    assert issubclass(NonRegularFileError, (AssetLoaderError, OSError, ValueError))
    assert issubclass(DigestMismatchError, (AssetLoaderError, ValueError))


# ---------------------------------------------------------------------------
# Category 1: Happy Path Tests
# ---------------------------------------------------------------------------


def test_read_v2_assets_real_frozen_workload(real_asset_root: Path) -> None:
    """Verifies that real frozen release assets load strictly and accurately."""
    bundle = read_v2_assets(real_asset_root)
    assert isinstance(bundle, V2AssetBundle)
    assert bundle.root == real_asset_root.resolve()
    assert len(bundle.prompt_bank) == 1344
    assert bundle.campaign_raw["campaign_id"] == "nvidia-campaign-v1"
    assert bundle.manifest_raw is not None
    assert bundle.manifest_raw["schema_version"] == "2.0.0"
    assert bundle.tokenizer_receipt_raw is not None
    assert bundle.tokenizer_receipt_raw["label"] == "qwen2.5-7b-3b-pinned-hf-snapshots-v1"

    # Verify tracked file presence
    expected_files = (
        "workloads/campaign.json",
        "workloads/prompt-bank.json",
        "workloads/tokenizer-input-receipt.json",
        "manifest.json",
        "workloads/measurement-closed-inventory.jsonl",
        "workloads/measurement-open-skeleton.jsonl",
        "workloads/warmup-closed-inventory.jsonl",
        "workloads/warmup-open-skeleton.jsonl",
    )
    for expected in expected_files:
        assert expected in bundle.files
        assert isinstance(bundle.files[expected], AssetFileRecord)

    # Verify frozen SHA-256 digests
    assert (
        bundle.files["workloads/campaign.json"].sha256
        == "c14cff61c8193d80e76bf797cdb962edf6e8ebe4b07c81ed970f862b10645097"
    )
    assert (
        bundle.files["workloads/prompt-bank.json"].sha256
        == "196c11d3fd4abd315eeeab065e17e37f3337f79ac6de26cda492e69b04a9e0a4"
    )
    assert (
        bundle.files["workloads/tokenizer-input-receipt.json"].sha256
        == "a3ec698449fc4bfff78d4901827e2bae9b52026e65f0accabdd728299ffec4ba"
    )


def test_read_v2_assets_synthetic_bundle(minimal_valid_bundle: Path) -> None:
    """Verifies that a synthetic asset bundle loads cleanly with all fields populated."""
    bundle = read_v2_assets(minimal_valid_bundle)
    assert isinstance(bundle, V2AssetBundle)
    assert len(bundle.prompt_bank) == 2
    assert bundle.campaign_raw["campaign_id"] == "synthetic-test-campaign-v1"
    assert bundle.manifest_raw is not None
    assert bundle.tokenizer_receipt_raw is not None
    assert "workloads/campaign.json" in bundle.files


def test_stream_inventory_records_real_asset(real_asset_root: Path) -> None:
    """Verifies streaming inventory rows from real frozen assets without OOM."""
    inv_path = real_asset_root / "workloads" / "warmup-open-skeleton.jsonl"
    count = 0
    required_keys = {"request_id", "run_id", "prompt_id", "phase", "arrival_mode", "attempt_index"}
    for record in stream_inventory_records(inv_path):
        assert isinstance(record, dict)
        assert required_keys.issubset(record.keys())
        count += 1
        if count >= 50:
            break
    assert count == 50


def test_stream_inventory_records_synthetic_file(minimal_valid_bundle: Path) -> None:
    """Verifies streaming inventory rows from a synthetic file matches rows exactly."""
    inv_path = minimal_valid_bundle / "workloads" / "measurement-closed-inventory.jsonl"
    records = list(stream_inventory_records(inv_path))
    assert len(records) == 2
    assert records[0]["request_id"] == "req-001"
    assert records[0]["prompt_id"] == "test-prompt-001"
    assert records[1]["request_id"] == "req-002"
    assert records[1]["prompt_id"] == "test-prompt-002"


def test_read_v2_assets_memory_safety_on_large_files(real_asset_root: Path) -> None:
    """Verifies raw_bytes suppression for .jsonl inventory files to protect memory."""
    bundle = read_v2_assets(real_asset_root)
    # Metadata files retain raw bytes
    assert bundle.files["workloads/campaign.json"].raw_bytes is not None
    assert len(bundle.files["workloads/campaign.json"].raw_bytes) == 14876
    assert bundle.files["workloads/prompt-bank.json"].raw_bytes is not None

    # Inventory .jsonl files suppress raw bytes
    inv_record = bundle.files["workloads/measurement-closed-inventory.jsonl"]
    assert inv_record.raw_bytes is None
    assert inv_record.size_bytes == 100860576


# ---------------------------------------------------------------------------
# Category 2: Error Cases (Malformed, Truncated, Missing, Duplicate IDs)
# ---------------------------------------------------------------------------


def test_read_v2_assets_malformed_json_in_campaign(minimal_valid_bundle: Path) -> None:
    """Verifies syntax error in campaign.json fails closed with MalformedJsonError."""
    campaign_file = minimal_valid_bundle / "workloads" / "campaign.json"
    campaign_file.write_bytes(b'{"campaign_id": unquoted_value')
    with pytest.raises((ValueError, json.JSONDecodeError)) as exc_info:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info.value, MalformedJsonError)


def test_read_v2_assets_malformed_json_in_prompt_bank(minimal_valid_bundle: Path) -> None:
    """Verifies syntax error in prompt-bank.json fails closed with MalformedJsonError."""
    prompt_file = minimal_valid_bundle / "workloads" / "prompt-bank.json"
    prompt_file.write_bytes(b'[{"prompt_id": 1, }]')
    with pytest.raises((ValueError, json.JSONDecodeError)) as exc_info:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info.value, MalformedJsonError)


def test_read_v2_assets_truncated_json(minimal_valid_bundle: Path) -> None:
    """Verifies truncated JSON in campaign.json fails closed."""
    campaign_file = minimal_valid_bundle / "workloads" / "campaign.json"
    campaign_file.write_bytes(b'{"campaign_id": "test"')
    with pytest.raises((ValueError, json.JSONDecodeError)) as exc_info:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info.value, MalformedJsonError)


def test_read_v2_assets_missing_campaign_file(minimal_valid_bundle: Path) -> None:
    """Verifies missing campaign.json raises MissingAssetFileError / FileNotFoundError."""
    (minimal_valid_bundle / "workloads" / "campaign.json").unlink()
    with pytest.raises(FileNotFoundError, match="campaign.json") as exc_info:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info.value, MissingAssetFileError)


def test_read_v2_assets_missing_prompt_bank_file(minimal_valid_bundle: Path) -> None:
    """Verifies missing prompt-bank.json raises MissingAssetFileError / FileNotFoundError."""
    (minimal_valid_bundle / "workloads" / "prompt-bank.json").unlink()
    with pytest.raises(FileNotFoundError, match="prompt-bank.json") as exc_info:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info.value, MissingAssetFileError)


def test_read_v2_assets_missing_workloads_directory(minimal_valid_bundle: Path) -> None:
    """Verifies missing workloads directory raises MissingAssetFileError / FileNotFoundError."""
    import shutil

    shutil.rmtree(minimal_valid_bundle / "workloads")
    with pytest.raises(FileNotFoundError) as exc_info:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info.value, MissingAssetFileError)


def test_read_v2_assets_duplicate_prompt_ids_rejected(
    minimal_valid_bundle: Path, sample_prompt_bank_rows: list[dict[str, Any]]
) -> None:
    """Verifies duplicate prompt IDs in prompt-bank.json fail closed."""
    dupe_rows = [sample_prompt_bank_rows[0], sample_prompt_bank_rows[0]]
    prompt_file = minimal_valid_bundle / "workloads" / "prompt-bank.json"
    prompt_file.write_text(json.dumps(dupe_rows), encoding="utf-8")

    with pytest.raises(ValueError, match="duplicate.*prompt.*id|test-prompt-001") as exc_info:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info.value, DuplicatePromptIdError)
    assert "test-prompt-001" in exc_info.value.duplicate_ids


def test_read_v2_assets_prompt_bank_not_a_list(minimal_valid_bundle: Path) -> None:
    """Verifies object top-level structure in prompt bank raises error."""
    prompt_file = minimal_valid_bundle / "workloads" / "prompt-bank.json"
    prompt_file.write_text(json.dumps({"prompt_id": "single"}), encoding="utf-8")
    with pytest.raises((TypeError, ValueError), match="prompt bank.*must be a list") as exc_info:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info.value, MalformedJsonError)


def test_read_v2_assets_prompt_bank_missing_required_fields(
    minimal_valid_bundle: Path, sample_prompt_bank_rows: list[dict[str, Any]]
) -> None:
    """Verifies missing required fields in prompt bank row raises MalformedJsonError."""
    broken_rows = [dict(sample_prompt_bank_rows[0])]
    del broken_rows[0]["expected_input_tokens"]
    del broken_rows[0]["messages"]
    prompt_file = minimal_valid_bundle / "workloads" / "prompt-bank.json"
    prompt_file.write_text(json.dumps(broken_rows), encoding="utf-8")

    with pytest.raises(ValueError, match="missing required.*field") as exc_info:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info.value, MalformedJsonError)


def test_read_v2_assets_distinguishes_optional_missing_historical_artifacts(
    minimal_valid_bundle: Path,
) -> None:
    """Verifies missing manifest and receipt are treated as optional None rather than error."""
    (minimal_valid_bundle / "manifest.json").unlink()
    (minimal_valid_bundle / "workloads" / "tokenizer-input-receipt.json").unlink()

    bundle = read_v2_assets(minimal_valid_bundle)
    assert bundle.manifest_raw is None
    assert bundle.tokenizer_receipt_raw is None
    assert bundle.campaign_raw is not None
    assert len(bundle.prompt_bank) == 2


# ---------------------------------------------------------------------------
# Category 3: Security Cases (Symlinks & Path Traversal)
# ---------------------------------------------------------------------------


def test_read_v2_assets_rejects_symlink_to_outside_file(
    minimal_valid_bundle: Path, tmp_path: Path
) -> None:
    """Verifies symlink targeting outside file is rejected."""
    campaign_file = minimal_valid_bundle / "workloads" / "campaign.json"
    campaign_file.unlink()
    outside_file = tmp_path / "outside_secret.txt"
    outside_file.write_text("secret", encoding="utf-8")
    campaign_file.symlink_to(outside_file)

    with pytest.raises((ValueError, OSError), match="symlink|regular|no-follow") as exc_info:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info.value, SymlinkSecurityError)


def test_read_v2_assets_rejects_symlink_to_inside_file(minimal_valid_bundle: Path) -> None:
    """Verifies internal symlink is rejected."""
    campaign_file = minimal_valid_bundle / "workloads" / "campaign.json"
    campaign_file.unlink()
    campaign_file.symlink_to(minimal_valid_bundle / "workloads" / "prompt-bank.json")

    with pytest.raises((ValueError, OSError), match="symlink|regular|no-follow") as exc_info:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info.value, SymlinkSecurityError)


def test_read_v2_assets_rejects_symlinked_workloads_directory(
    minimal_valid_bundle: Path, tmp_path: Path
) -> None:
    """Verifies symlinked workloads directory is rejected."""
    import shutil

    displaced = tmp_path / "displaced_workloads"
    shutil.move(str(minimal_valid_bundle / "workloads"), str(displaced))
    (minimal_valid_bundle / "workloads").symlink_to(displaced)

    with pytest.raises((ValueError, OSError), match="symlink|directory|no-follow") as exc_info:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info.value, SymlinkSecurityError)


def test_read_v2_assets_rejects_symlinked_asset_root(
    minimal_valid_bundle: Path, tmp_path: Path
) -> None:
    """Verifies symlinked asset root path is rejected."""
    linked_root = tmp_path / "linked_root"
    linked_root.symlink_to(minimal_valid_bundle)

    with pytest.raises((ValueError, OSError)) as exc_info:
        read_v2_assets(linked_root)
    assert isinstance(exc_info.value, SymlinkSecurityError)


def test_read_v2_assets_rejects_path_traversal_attempts(minimal_valid_bundle: Path) -> None:
    """Verifies parent traversal attempts in path raise AssetLoaderError."""
    traversal_path = minimal_valid_bundle / "workloads" / ".." / "workloads"
    with pytest.raises(ValueError, match="parent traversal|traversal|escape") as exc_info:
        read_v2_assets(traversal_path)
    assert isinstance(exc_info.value, AssetLoaderError)


def test_read_v2_assets_rejects_fifo_or_special_file(minimal_valid_bundle: Path) -> None:
    """Verifies non-regular file (FIFO) is rejected."""
    campaign_file = minimal_valid_bundle / "workloads" / "campaign.json"
    campaign_file.unlink()
    try:
        os.mkfifo(str(campaign_file))
    except (AttributeError, OSError):
        pytest.skip("mkfifo not supported in this environment")

    with pytest.raises(ValueError, match="regular file") as exc_info:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info.value, NonRegularFileError)


# ---------------------------------------------------------------------------
# Category 4: Integrity Cases (SHA-256 & Canonical Formatting)
# ---------------------------------------------------------------------------


def test_read_v2_assets_sha256_verifies_against_source_bytes(
    minimal_valid_bundle: Path,
) -> None:
    """Verifies catalogued SHA-256 matches exact source bytes."""
    bundle = read_v2_assets(minimal_valid_bundle)
    campaign_record = bundle.files["workloads/campaign.json"]
    disk_bytes = (minimal_valid_bundle / "workloads" / "campaign.json").read_bytes()
    expected_sha = hashlib.sha256(disk_bytes).hexdigest()
    assert campaign_record.sha256 == expected_sha


def test_read_v2_assets_detects_tampered_content(minimal_valid_bundle: Path) -> None:
    """Verifies tampering with an asset file triggers DigestMismatchError."""
    campaign_file = minimal_valid_bundle / "workloads" / "campaign.json"
    current_content = campaign_file.read_bytes()
    # Append a trailing space to alter digest without breaking JSON syntax
    campaign_file.write_bytes(current_content + b" ")

    with pytest.raises((ValueError, DigestMismatchError)) as exc_info:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info.value, DigestMismatchError)


def test_read_v2_assets_leaves_source_files_strictly_unaltered(real_asset_root: Path) -> None:
    """Verifies loading assets performs no write operations on source files."""
    workloads_dir = real_asset_root / "workloads"
    before_stats = {}
    for p in workloads_dir.iterdir():
        if p.is_file():
            st = p.stat()
            before_stats[p.name] = (st.st_size, st.st_mtime_ns)

    _ = read_v2_assets(real_asset_root)

    for p in workloads_dir.iterdir():
        if p.is_file():
            st = p.stat()
            assert before_stats[p.name] == (st.st_size, st.st_mtime_ns)


def test_read_v2_assets_canonical_json_validation(
    minimal_valid_bundle: Path, sample_campaign_dict: dict[str, Any]
) -> None:
    """Verifies canonical JSON serialization matches disk bytes identically."""
    bundle = read_v2_assets(minimal_valid_bundle)
    canonical = canonical_json_bytes(bundle.campaign_raw)
    disk_bytes = (minimal_valid_bundle / "workloads" / "campaign.json").read_bytes()
    assert canonical == disk_bytes


# ---------------------------------------------------------------------------
# Category 5: Generator Cases (stream_inventory_records)
# ---------------------------------------------------------------------------


def test_stream_inventory_records_corrupted_line_fails_closed(tmp_path: Path) -> None:
    """Verifies corrupted line in JSONL halts iteration immediately with line number."""
    corrupted_file = tmp_path / "corrupted.jsonl"
    lines = [
        '{"request_id": "r1", "valid": true}\n',
        '{"request_id": "r2", corrupted syntax\n',
        '{"request_id": "r3", "valid": true}\n',
    ]
    corrupted_file.write_text("".join(lines), encoding="utf-8")

    generator = stream_inventory_records(corrupted_file)
    first_row = next(generator)
    assert first_row["request_id"] == "r1"

    with pytest.raises((ValueError, json.JSONDecodeError)) as exc_info:
        next(generator)
    assert isinstance(exc_info.value, CorruptedJsonlLineError)
    assert exc_info.value.line_number == 2


def test_stream_inventory_records_detects_mutation_during_stream(tmp_path: Path) -> None:
    """Verifies appending bytes to file during generator stream raises FileMutatedDuringReadError."""
    test_file = tmp_path / "mutating.jsonl"
    test_file.write_text('{"line": 1}\n{"line": 2}\n', encoding="utf-8")

    generator = stream_inventory_records(test_file)
    first_row = next(generator)
    assert first_row["line"] == 1

    # Mutate the file on disk before generator reaches EOF
    with test_file.open("a", encoding="utf-8") as f:
        f.write('{"line": 3}\n')
        f.flush()

    assert next(generator)["line"] == 2
    assert next(generator)["line"] == 3
    with pytest.raises(FileMutatedDuringReadError):
        next(generator)


# ---------------------------------------------------------------------------
# Additional Edge Cases & Robustness Tests
# ---------------------------------------------------------------------------


def test_stream_inventory_records_missing_file_raises(tmp_path: Path) -> None:
    """Verifies streaming nonexistent file raises MissingAssetFileError."""
    with pytest.raises(FileNotFoundError) as exc_info:
        list(stream_inventory_records(tmp_path / "nonexistent.jsonl"))
    assert isinstance(exc_info.value, MissingAssetFileError)


def test_stream_inventory_records_symlink_raises(tmp_path: Path) -> None:
    """Verifies streaming symlinked inventory file raises SymlinkSecurityError."""
    target = tmp_path / "target.jsonl"
    target.write_text('{"valid": true}\n', encoding="utf-8")
    link = tmp_path / "link.jsonl"
    link.symlink_to(target)

    with pytest.raises((ValueError, OSError), match="symlink") as exc_info:
        list(stream_inventory_records(link))
    assert isinstance(exc_info.value, SymlinkSecurityError)


def test_stream_inventory_records_non_dict_record_fails_closed(tmp_path: Path) -> None:
    """Verifies non-dict JSON records (array or scalar) raise CorruptedJsonlLineError."""
    bad_file = tmp_path / "array.jsonl"
    bad_file.write_text("[1, 2, 3]\n", encoding="utf-8")

    with pytest.raises((ValueError, CorruptedJsonlLineError), match="expected JSON object"):
        list(stream_inventory_records(bad_file))


def test_stream_inventory_records_empty_line_fails_closed(tmp_path: Path) -> None:
    """Verifies empty line within JSONL raises CorruptedJsonlLineError."""
    empty_file = tmp_path / "empty_line.jsonl"
    empty_file.write_text('{"r": 1}\n\n{"r": 2}\n', encoding="utf-8")

    generator = stream_inventory_records(empty_file)
    assert next(generator)["r"] == 1
    with pytest.raises((ValueError, CorruptedJsonlLineError), match="empty line"):
        next(generator)


def test_read_v2_assets_nonexistent_root_raises_filenotfound(tmp_path: Path) -> None:
    """Verifies non-existent root raises MissingAssetFileError / FileNotFoundError."""
    with pytest.raises(FileNotFoundError) as exc_info:
        read_v2_assets(tmp_path / "does_not_exist")
    assert isinstance(exc_info.value, MissingAssetFileError)


def test_read_v2_assets_file_as_root_raises_error(tmp_path: Path) -> None:
    """Verifies file path passed as root raises NonRegularFileError / OSError."""
    file_path = tmp_path / "not_a_dir.txt"
    file_path.write_text("hello", encoding="utf-8")
    with pytest.raises((ValueError, OSError)) as exc_info:
        read_v2_assets(file_path)
    assert isinstance(exc_info.value, NonRegularFileError)


def test_read_v2_assets_empty_prompt_bank_raises_error(minimal_valid_bundle: Path) -> None:
    """Verifies empty prompt bank list [] raises MalformedJsonError."""
    prompt_file = minimal_valid_bundle / "workloads" / "prompt-bank.json"
    prompt_file.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="must not be empty") as exc_info:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info.value, MalformedJsonError)


def test_read_v2_assets_missing_mandatory_inventory_raises(minimal_valid_bundle: Path) -> None:
    """Verifies missing mandatory inventory file raises MissingAssetFileError."""
    (minimal_valid_bundle / "workloads" / "warmup-closed-inventory.jsonl").unlink()
    with pytest.raises(FileNotFoundError, match="warmup-closed-inventory.jsonl") as exc_info:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info.value, MissingAssetFileError)


def test_stream_inventory_records_parent_traversal(tmp_path: Path) -> None:
    """Verifies stream_inventory_records rejects parent traversal in path."""
    with pytest.raises(ValueError, match="parent traversal") as exc_info:
        list(stream_inventory_records(tmp_path / ".." / "test.jsonl"))
    assert isinstance(exc_info.value, AssetLoaderError)


def test_read_v2_assets_missing_manifest_declared_file_raises(
    minimal_valid_bundle: Path,
) -> None:
    """Verifies deleting a manifest-declared non-workloads file raises MissingAssetFileError."""
    manifest_path = minimal_valid_bundle / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"]["snapshots/main7b/vocab.json"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(FileNotFoundError, match="snapshots/main7b/vocab.json") as exc_info:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info.value, MissingAssetFileError)

    # Non-dict 'files' in manifest.json must raise MalformedJsonError, not silently skip hash checks
    manifest["files"] = ["not-a-dict"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="must be a JSON object") as exc_info2:
        read_v2_assets(minimal_valid_bundle)
    assert isinstance(exc_info2.value, MalformedJsonError)

