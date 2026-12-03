"""Comprehensive test suite for analysis.datasets.cli."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

import analysis.datasets.cli as cli_module
from analysis.datasets.cli import (
    ALL_ARTIFACT_NAMES,
    BANK_INVENTORY_CSV,
    DUPLICATE_REVIEW_CSV,
    EXIT_AUDIT_FAILED,
    EXIT_CLI_ERROR,
    EXIT_SUCCESS,
    LINEAGE_SUMMARY_CSV,
    PROVENANCE_JSON,
    REPORT_JSON,
    REPORT_MD,
    STATUS_FAIL_STR,
    STATUS_INCONCLUSIVE_STR,
    STATUS_PASS,
    build_parser,
    main,
    run_v2_dataset_audit,
)
from analysis.datasets.v2_cardinality import (
    AttemptLineageSummaryRecord,
    CampaignScheduleAuditResult,
    CardinalityAuditResult,
    LineageAuditResult,
)
from analysis.datasets.v2_duplicates import (
    DuplicateAuditResult,
    JaccardPairRecord,
)
from analysis.datasets.v2_tokenizer import (
    STATUS_FAIL,
    STATUS_INCONCLUSIVE,
    STATUS_VERIFIED,
    ContextLengthViolationRecord,
    TokenizerAuditResult,
)

CLI_MODULE_NAME = cli_module.__name__
REPO_ROOT = Path(__file__).resolve().parents[3]
REAL_ASSET_ROOT = REPO_ROOT / "environment" / "nvidia" / "release-assets-v1"
REAL_PILOT_CONFIG = REPO_ROOT / "configs" / "nvidia-campaign-v2-pilot.toml"


# ==============================================================================
# Fixtures
# ==============================================================================


@pytest.fixture(scope="session")
def real_asset_root() -> Path:
    """Provides path to real frozen release assets; skips test if absent."""
    if not REAL_ASSET_ROOT.is_dir():
        pytest.skip(f"Real asset root not found at {REAL_ASSET_ROOT}")
    return REAL_ASSET_ROOT


@pytest.fixture(scope="session")
def real_pilot_config_path() -> Path:
    """Provides path to active pilot campaign TOML; skips test if absent."""
    if not REAL_PILOT_CONFIG.is_file():
        pytest.skip(f"Pilot campaign config not found at {REAL_PILOT_CONFIG}")
    return REAL_PILOT_CONFIG


@pytest.fixture
def synthetic_mock_bundle(tmp_path: Path) -> tuple[Path, Path]:
    """Creates a minimal valid asset bundle and campaign config in tmp_path."""
    asset_dir = tmp_path / "mock_assets"
    workloads = asset_dir / "workloads"
    workloads.mkdir(parents=True)

    # 1. Prompt bank (2 valid prompts)
    prompts = [
        {
            "prompt_id": "test-main7b-train-retrieval-32-v0",
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "expected_input_tokens": 32,
            "output_tokens_max": 16,
            "variant_index": 0,
            "variant_id": "var-00",
            "prompt_group_id": "grp-00",
            "messages": [{"role": "user", "content": "Sample prompt content 1"}],
        },
        {
            "prompt_id": "test-main7b-train-retrieval-64-v0",
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "expected_input_tokens": 64,
            "output_tokens_max": 32,
            "variant_index": 0,
            "variant_id": "var-00",
            "prompt_group_id": "grp-00",
            "messages": [{"role": "user", "content": "Sample prompt content 2"}],
        },
    ]
    (workloads / "prompt-bank.json").write_text(json.dumps(prompts), encoding="utf-8")

    # 2. Campaign config
    campaign_dict = {
        "campaign_id": "mock-pilot-campaign",
        "schema_version": "1.0.0",
        "seeds": [11],
        "models": [{"model_id": "main7b", "repository_id": "Qwen/Qwen2.5-7B-Instruct", "revision": "rev1"}],
        "cells": [
            {
                "cell_id": "P02",
                "model_id": "main7b",
                "stage": "E1",
                "arrival_mode": "SEQUENTIAL",
                "input_tokens": 64,
                "output_max_tokens": 32,
                "sampling_class": "ORDINARY",
                "client_concurrency": 1,
                "generation_modes": ["FIXED_LENGTH"],
                "seed_splits": [{"seed": 11, "split": "TRAIN"}],
            }
        ],
        "limits": {"drain_timeout_s": 300, "outstanding_cap": 512, "request_timeout_s": 300},
        "serving": {"max_model_len": 8192, "engine": "vLLM"},
    }
    (workloads / "campaign.json").write_text(json.dumps(campaign_dict), encoding="utf-8")

    # 3. Closed measurement inventory
    inventory_row = {
        "run_id": "mock-run-001",
        "phase": "MEASUREMENT",
        "attempt_index": 0,
        "request_id": "req-mock-00000",
        "prompt_id": "test-main7b-train-retrieval-64-v0",
        "model_id": "main7b",
        "split": "TRAIN",
        "task_class": "SYNTHETIC_RETRIEVAL",
        "input_tokens": 64,
        "output_tokens_max": 32,
    }
    # 3. Mandatory inventory files
    inv_row_str = json.dumps(inventory_row) + "\n"
    (workloads / "measurement-closed-inventory.jsonl").write_text(inv_row_str, encoding="utf-8")
    (workloads / "measurement-open-skeleton.jsonl").write_text(inv_row_str, encoding="utf-8")
    (workloads / "warmup-closed-inventory.jsonl").write_text(inv_row_str, encoding="utf-8")
    (workloads / "warmup-open-skeleton.jsonl").write_text(inv_row_str, encoding="utf-8")

    # 4. Tokenizer receipt
    receipt = {
        "receipt_version": "1.0.0",
        "chat_template_sha256": "cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f",
        "models": {
            "main7b": {"revision": "rev1", "repository_id": "Qwen/Qwen2.5-7B-Instruct"},
        },
    }
    (workloads / "tokenizer-input-receipt.json").write_text(json.dumps(receipt), encoding="utf-8")

    # 5. External campaign config file (TOML format)
    campaign_file = tmp_path / "mock-campaign.toml"
    campaign_file.write_text(
        'campaign_id = "mock-pilot-campaign"\nschema_version = "1.0.0"\nseeds = [11]\n',
        encoding="utf-8",
    )

    return asset_dir, campaign_file


@pytest.fixture
def sample_mock_subaudit_results() -> dict[str, Any]:
    """Provides a consistent set of mock sub-audit result objects."""
    cardinality = CardinalityAuditResult(
        total_bank_prompts=1344,
        is_valid_bank_cardinality=True,
        model_counts={"main7b": 672, "external3b": 672},
        split_counts={"TRAIN": 336, "SELECTION": 336, "FINAL": 336, "WARMUP": 336},
        task_counts={"SYNTHETIC_RETRIEVAL": 448, "BOUNDED_SUMMARIZATION": 448, "TEXT_CONTINUATION": 448},
        target_counts={32: 192, 64: 192, 128: 192, 256: 192, 1024: 192, 2048: 192, 4096: 192},
        variant_counts={i: 168 for i in range(8)},
        unexercised_in_pilot=[],
    )

    lineage_summary = AttemptLineageSummaryRecord(
        run_id="run-01",
        phase="MEASUREMENT",
        total_attempts=100,
        resolved_attempts=100,
        identity_agreements=100,
        dual_cap_matches=80,
        dual_cap_envelopes=20,
        dual_cap_violations=0,
        is_valid=True,
    )
    lineage = LineageAuditResult(
        total_attempts_checked=100,
        unresolved_prompt_ids=[],
        identity_mismatches=[],
        dual_cap_violations=[],
        duplicate_request_ids=[],
        is_lineage_valid=True,
        dual_cap_matches=80,
        dual_cap_envelopes=20,
        summaries=[lineage_summary],
    )

    jaccard_pair = JaccardPairRecord(
        pair_id="prompt-a:prompt-b",
        prompt_id_a="prompt-a",
        prompt_id_b="prompt-b",
        split_a="TRAIN",
        split_b="TRAIN",
        task_class_a="SYNTHETIC_RETRIEVAL",
        task_class_b="SYNTHETIC_RETRIEVAL",
        target_a=64,
        target_b=64,
        jaccard_5gram=0.88,
        threshold_band="0.85",
        classification="SYNTHETIC_TEMPLATE_DESIGN_LIMITATION",
    )
    duplicates = DuplicateAuditResult(
        unique_utf8_texts=672,
        unique_hashes_global=672,
        unique_hashes_per_model={"main7b": 672, "external3b": 672},
        cross_split_duplicates=[],
        high_similarity_pairs=[jaccard_pair],
        is_duplicate_clean=True,
    )

    tokenization = TokenizerAuditResult(
        status=STATUS_VERIFIED,
        mismatches=[],
        template_sha256_verified=True,
        revision_verified=True,
        context_length_violations=[],
        details="Verified via local offline snapshots",
        total_prompts_checked=1344,
        provenance_verified=True,
    )

    schedule_lineage = CampaignScheduleAuditResult(
        campaign_id="mock-pilot-campaign",
        schema_version="1.1.0",
        total_runs=30,
        total_streams=60,
        measurement_attempts=6930,
        warmup_attempts=6600,
        total_attempts=13530,
        exercised_prompts_count=288,
        exercised_measurement_prompts_count=192,
        exercised_warmup_prompts_count=96,
        exercised_models=("main7b",),
        exercised_splits=("SELECTION", "TRAIN", "WARMUP"),
        exercised_input_tokens=(64, 256, 1024, 4096),
        exercised_length_pairs=((64, 32), (256, 128), (1024, 256), (4096, 512)),
        lineage=lineage,
        planned_attempt_slots=13530,
        measurement_attempt_budget=6930,
        warmup_attempt_ceiling=6600,
        target_post_trim_completions=6300,
        ordinary_runs_count=29,
        tail_runs_count=1,
        ordinary_completion_target=200,
        tail_completion_target=500,
        closed_loop_runs_count=24,
        open_loop_runs_count=6,
    )

    return {
        "cardinality": cardinality,
        "lineage": lineage,
        "duplicates": duplicates,
        "tokenization": tokenization,
        "schedule_lineage": schedule_lineage,
    }


# ==============================================================================
# Category 1: CLI Argument Parsing & Validation
# ==============================================================================


def test_cli_missing_all_arguments_fails() -> None:
    """Verifies executing CLI without arguments exits with code 2 and usage message."""
    rc = main([])
    assert rc == EXIT_CLI_ERROR


def test_cli_missing_required_asset_root(tmp_path: Path) -> None:
    """Verifies missing --asset-root flag causes argument parsing failure."""
    config_file = tmp_path / "c.toml"
    config_file.write_text("dummy")
    out_dir = tmp_path / "out"

    rc = main(["--campaign-config", str(config_file), "--output-dir", str(out_dir)])
    assert rc == EXIT_CLI_ERROR


def test_cli_missing_required_campaign_config(tmp_path: Path) -> None:
    """Verifies missing --campaign-config flag causes argument parsing failure."""
    asset_dir = tmp_path / "assets"
    asset_dir.mkdir()
    out_dir = tmp_path / "out"

    rc = main(["--asset-root", str(asset_dir), "--output-dir", str(out_dir)])
    assert rc == EXIT_CLI_ERROR


def test_cli_missing_required_output_dir(tmp_path: Path) -> None:
    """Verifies missing --output-dir flag causes argument parsing failure."""
    asset_dir = tmp_path / "assets"
    asset_dir.mkdir()
    config_file = tmp_path / "c.toml"
    config_file.write_text("dummy")

    rc = main(["--asset-root", str(asset_dir), "--campaign-config", str(config_file)])
    assert rc == EXIT_CLI_ERROR


def test_cli_nonexistent_asset_root_fails(tmp_path: Path) -> None:
    """Verifies non-existent asset root directory yields non-zero exit code."""
    nonexistent_assets = tmp_path / "does_not_exist_assets"
    config_file = tmp_path / "c.toml"
    config_file.write_text("dummy")
    out_dir = tmp_path / "out"

    rc = main([
        "--asset-root", str(nonexistent_assets),
        "--campaign-config", str(config_file),
        "--output-dir", str(out_dir),
    ])
    assert rc == EXIT_CLI_ERROR


def test_cli_nonexistent_campaign_config_fails(tmp_path: Path) -> None:
    """Verifies non-existent campaign config file yields non-zero exit code."""
    asset_dir = tmp_path / "assets"
    asset_dir.mkdir()
    nonexistent_config = tmp_path / "does_not_exist_config.toml"
    out_dir = tmp_path / "out"

    rc = main([
        "--asset-root", str(asset_dir),
        "--campaign-config", str(nonexistent_config),
        "--output-dir", str(out_dir),
    ])
    assert rc == EXIT_CLI_ERROR


def test_cli_unrecognized_argument_fails(synthetic_mock_bundle: tuple[Path, Path], tmp_path: Path) -> None:
    """Verifies providing unknown CLI flag exits with code 2."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "out"

    rc = main([
        "--asset-root", str(asset_dir),
        "--campaign-config", str(config_file),
        "--output-dir", str(out_dir),
        "--unrecognized-flag-xyz",
    ])
    assert rc == EXIT_CLI_ERROR


def test_cli_help_flag_displays_usage_and_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    """Verifies --help prints usage containing required options and exits cleanly with 0."""
    rc = main(["--help"])
    assert rc == 0
    captured = capsys.readouterr()
    assert "--asset-root" in captured.out
    assert "--campaign-config" in captured.out
    assert "--output-dir" in captured.out
    assert "--allow-inconclusive-tokenizer" in captured.out
    assert "--overwrite" in captured.out


def test_cli_flag_defaults() -> None:
    """Verifies default values of optional CLI arguments."""
    parser = build_parser()
    args = parser.parse_args([
        "--asset-root", "mock_assets",
        "--campaign-config", "mock_config.toml",
        "--output-dir", "mock_out",
    ])
    assert args.allow_inconclusive_tokenizer is True
    assert args.overwrite is False
    assert args.snapshot_root is None


def test_cli_boolean_flag_inconclusive_tokenizer() -> None:
    """Verifies --allow-inconclusive-tokenizer and --no-allow-inconclusive-tokenizer flags."""
    parser = build_parser()

    args_true = parser.parse_args([
        "--asset-root", "a", "--campaign-config", "c", "--output-dir", "o",
        "--allow-inconclusive-tokenizer",
    ])
    assert args_true.allow_inconclusive_tokenizer is True

    args_false = parser.parse_args([
        "--asset-root", "a", "--campaign-config", "c", "--output-dir", "o",
        "--no-allow-inconclusive-tokenizer",
    ])
    assert args_false.allow_inconclusive_tokenizer is False


# ==============================================================================
# Category 2: Collision & No-Overwrite Protection
# ==============================================================================


def test_cli_creates_new_output_dir_if_not_exists(
    synthetic_mock_bundle: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    """Verifies CLI automatically creates destination directory if it does not exist."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "deep" / "nested" / "output_dir"
    assert not out_dir.exists()

    rc = main([
        "--asset-root", str(asset_dir),
        "--campaign-config", str(config_file),
        "--output-dir", str(out_dir),
    ])
    assert rc in (EXIT_SUCCESS, EXIT_AUDIT_FAILED)
    assert out_dir.is_dir()
    for name in ALL_ARTIFACT_NAMES:
        assert (out_dir / name).is_file()


def test_cli_fails_closed_when_output_artifact_already_exists(
    synthetic_mock_bundle: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    """Verifies that pre-existing target file causes clean abort without touching any file."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "audit_output"
    out_dir.mkdir()

    # Create pre-existing report with sentinel content
    sentinel_text = "PRE_EXISTING_CONFIDENTIAL_AUDIT_DATA"
    target_file = out_dir / REPORT_JSON
    target_file.write_text(sentinel_text, encoding="utf-8")

    # Run without --overwrite
    rc = main([
        "--asset-root", str(asset_dir),
        "--campaign-config", str(config_file),
        "--output-dir", str(out_dir),
    ])
    assert rc == EXIT_CLI_ERROR

    # Crucial assertions:
    # 1. Pre-existing file remains completely intact
    assert target_file.read_text(encoding="utf-8") == sentinel_text
    # 2. No other artifacts were created in output directory
    created_artifacts = [f.name for f in out_dir.iterdir() if f.name != REPORT_JSON]
    assert created_artifacts == []


@pytest.mark.parametrize("artifact_name", ALL_ARTIFACT_NAMES)
def test_cli_fails_closed_parameterized_all_six_artifacts(
    synthetic_mock_bundle: tuple[Path, Path],
    tmp_path: Path,
    artifact_name: str,
) -> None:
    """Parameterized test verifying collision protection for each of the 6 artifacts individually."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / f"collide_{artifact_name}"
    out_dir.mkdir()

    sentinel_text = f"SENTINEL_FOR_{artifact_name}"
    colliding_file = out_dir / artifact_name
    colliding_file.write_text(sentinel_text, encoding="utf-8")

    rc = main([
        "--asset-root", str(asset_dir),
        "--campaign-config", str(config_file),
        "--output-dir", str(out_dir),
    ])
    assert rc == EXIT_CLI_ERROR
    assert colliding_file.read_text(encoding="utf-8") == sentinel_text


def test_cli_overwrite_flag_replaces_existing_artifacts(
    synthetic_mock_bundle: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    """Verifies --overwrite cleanly updates all 6 pre-existing artifacts."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "overwrite_output"
    out_dir.mkdir()

    # Pre-populate all 6 artifacts with stale dummy data
    for name in ALL_ARTIFACT_NAMES:
        (out_dir / name).write_text("STALE_DATA_TO_BE_OVERWRITTEN", encoding="utf-8")

    rc = main([
        "--asset-root", str(asset_dir),
        "--campaign-config", str(config_file),
        "--output-dir", str(out_dir),
        "--overwrite",
    ])
    assert rc in (EXIT_SUCCESS, EXIT_AUDIT_FAILED)

    for name in ALL_ARTIFACT_NAMES:
        content = (out_dir / name).read_text(encoding="utf-8")
        assert "STALE_DATA_TO_BE_OVERWRITTEN" not in content
        assert len(content) > 0


def test_cli_allows_unrelated_files_in_output_dir(
    synthetic_mock_bundle: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    """Verifies existing unrelated files in output_dir do not block audit execution."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "mixed_output"
    out_dir.mkdir()

    unrelated_file = out_dir / "user_notes.txt"
    unrelated_file.write_text("DO_NOT_TOUCH_THIS_NOTE", encoding="utf-8")

    rc = main([
        "--asset-root", str(asset_dir),
        "--campaign-config", str(config_file),
        "--output-dir", str(out_dir),
    ])
    assert rc in (EXIT_SUCCESS, EXIT_AUDIT_FAILED)
    assert unrelated_file.read_text(encoding="utf-8") == "DO_NOT_TOUCH_THIS_NOTE"
    for name in ALL_ARTIFACT_NAMES:
        assert (out_dir / name).is_file()


# ==============================================================================
# Category 3: Atomic File Writing Protocol
# ==============================================================================


def test_atomic_write_leaves_no_partial_files_on_failure(
    synthetic_mock_bundle: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    """Verifies that an error during artifact generation writes 0 partial files to destination."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "fail_output"

    # Inject an unexpected failure during duplicate formatting
    with patch(
        f"{CLI_MODULE_NAME}.format_duplicate_review_csv",
        side_effect=RuntimeError("Simulated disk serialization failure"),
    ):
        rc = main([
            "--asset-root", str(asset_dir),
            "--campaign-config", str(config_file),
            "--output-dir", str(out_dir),
        ])
        assert rc == EXIT_CLI_ERROR

    # Crucial assertion: Destination directory must contain ZERO target artifacts
    if out_dir.exists():
        existing_targets = [f.name for f in out_dir.iterdir() if f.name in ALL_ARTIFACT_NAMES]
        assert existing_targets == [], f"Found partial artifacts: {existing_targets}"
        # Also ensure no dangling temporary files
        tmp_files = [f.name for f in out_dir.iterdir() if f.name.endswith(".tmp") or f.name.startswith("_staging")]
        assert tmp_files == []


def test_atomic_write_all_or_nothing_integrity(
    synthetic_mock_bundle: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    """Verifies all-or-nothing guarantee: either all 6 files appear or none do."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "atomic_integrity_output"

    rc = run_v2_dataset_audit(
        asset_root=asset_dir,
        campaign_config=config_file,
        output_dir=out_dir,
    )
    assert rc in (EXIT_SUCCESS, EXIT_AUDIT_FAILED)

    files_present = [name for name in ALL_ARTIFACT_NAMES if (out_dir / name).is_file()]
    assert len(files_present) == 6, f"Expected exactly 6 artifacts, found {len(files_present)}"


# ==============================================================================
# Category 4: Return Codes & Overall Status
# ==============================================================================


def test_cli_return_code_zero_on_pass(
    synthetic_mock_bundle: tuple[Path, Path],
    sample_mock_subaudit_results: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Verifies return code is 0 and status is PASS when all sub-audits pass."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "pass_out"

    with (
        patch(f"{CLI_MODULE_NAME}.audit_cardinality", return_value=sample_mock_subaudit_results["cardinality"]),
        patch(f"{CLI_MODULE_NAME}.audit_pilot_lineage", return_value=sample_mock_subaudit_results["lineage"]),
        patch(
            f"{CLI_MODULE_NAME}.audit_campaign_schedule_lineage",
            return_value=sample_mock_subaudit_results["schedule_lineage"],
        ),
        patch(f"{CLI_MODULE_NAME}.audit_duplicates", return_value=sample_mock_subaudit_results["duplicates"]),
        patch(f"{CLI_MODULE_NAME}.audit_tokenization", return_value=sample_mock_subaudit_results["tokenization"]),
    ):
        rc = main([
            "--asset-root", str(asset_dir),
            "--campaign-config", str(config_file),
            "--output-dir", str(out_dir),
        ])
        assert rc == EXIT_SUCCESS

    report_json = json.loads((out_dir / REPORT_JSON).read_text(encoding="utf-8"))
    assert report_json["overall_status"] == STATUS_PASS


def test_cli_return_code_nonzero_on_cardinality_failure(
    synthetic_mock_bundle: tuple[Path, Path],
    sample_mock_subaudit_results: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Verifies non-zero exit code (1) when cardinality audit fails."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "fail_cardinality_out"

    failed_cardinality = CardinalityAuditResult(
        total_bank_prompts=1000,
        is_valid_bank_cardinality=False,
        model_counts={},
        split_counts={},
        task_counts={},
        target_counts={},
        variant_counts={},
        unexercised_in_pilot=[],
    )

    with (
        patch(f"{CLI_MODULE_NAME}.audit_cardinality", return_value=failed_cardinality),
        patch(f"{CLI_MODULE_NAME}.audit_pilot_lineage", return_value=sample_mock_subaudit_results["lineage"]),
        patch(f"{CLI_MODULE_NAME}.audit_duplicates", return_value=sample_mock_subaudit_results["duplicates"]),
        patch(f"{CLI_MODULE_NAME}.audit_tokenization", return_value=sample_mock_subaudit_results["tokenization"]),
    ):
        rc = main([
            "--asset-root", str(asset_dir),
            "--campaign-config", str(config_file),
            "--output-dir", str(out_dir),
        ])
        assert rc == EXIT_AUDIT_FAILED

    report_json = json.loads((out_dir / REPORT_JSON).read_text(encoding="utf-8"))
    assert report_json["overall_status"] == STATUS_FAIL_STR


def test_cli_return_code_nonzero_on_lineage_failure(
    synthetic_mock_bundle: tuple[Path, Path],
    sample_mock_subaudit_results: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Verifies non-zero exit code (1) when attempt lineage audit fails."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "fail_lineage_out"

    failed_lineage = LineageAuditResult(
        total_attempts_checked=10,
        unresolved_prompt_ids=["unresolved-001"],
        identity_mismatches=[],
        dual_cap_violations=[{"request_id": "r1", "attempt_output_tokens_max": 1024, "bank_output_tokens_max": 32}],
        duplicate_request_ids=[],
        is_lineage_valid=False,
    )

    with (
        patch(f"{CLI_MODULE_NAME}.audit_cardinality", return_value=sample_mock_subaudit_results["cardinality"]),
        patch(f"{CLI_MODULE_NAME}.audit_pilot_lineage", return_value=failed_lineage),
        patch(f"{CLI_MODULE_NAME}.audit_duplicates", return_value=sample_mock_subaudit_results["duplicates"]),
        patch(f"{CLI_MODULE_NAME}.audit_tokenization", return_value=sample_mock_subaudit_results["tokenization"]),
    ):
        rc = main([
            "--asset-root", str(asset_dir),
            "--campaign-config", str(config_file),
            "--output-dir", str(out_dir),
        ])
        assert rc == EXIT_AUDIT_FAILED

    report_json = json.loads((out_dir / REPORT_JSON).read_text(encoding="utf-8"))
    assert report_json["overall_status"] == STATUS_FAIL_STR


def test_cli_return_code_nonzero_on_duplicate_failure(
    synthetic_mock_bundle: tuple[Path, Path],
    sample_mock_subaudit_results: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Verifies non-zero exit code (1) when duplicate audit reports cross-split leakage."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "fail_duplicate_out"

    failed_duplicates = DuplicateAuditResult(
        unique_utf8_texts=670,
        unique_hashes_global=670,
        unique_hashes_per_model={"main7b": 670},
        cross_split_duplicates=[{"prompt_id_a": "p1", "prompt_id_b": "p2"}],
        high_similarity_pairs=[],
        is_duplicate_clean=False,
    )

    with (
        patch(f"{CLI_MODULE_NAME}.audit_cardinality", return_value=sample_mock_subaudit_results["cardinality"]),
        patch(f"{CLI_MODULE_NAME}.audit_pilot_lineage", return_value=sample_mock_subaudit_results["lineage"]),
        patch(f"{CLI_MODULE_NAME}.audit_duplicates", return_value=failed_duplicates),
        patch(f"{CLI_MODULE_NAME}.audit_tokenization", return_value=sample_mock_subaudit_results["tokenization"]),
    ):
        rc = main([
            "--asset-root", str(asset_dir),
            "--campaign-config", str(config_file),
            "--output-dir", str(out_dir),
        ])
        assert rc == EXIT_AUDIT_FAILED

    report_json = json.loads((out_dir / REPORT_JSON).read_text(encoding="utf-8"))
    assert report_json["overall_status"] == STATUS_FAIL_STR


def test_cli_return_code_nonzero_on_tokenizer_failure(
    synthetic_mock_bundle: tuple[Path, Path],
    sample_mock_subaudit_results: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Verifies non-zero exit code (1) when tokenizer qualification fails."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "fail_tokenizer_out"

    failed_tokenizer = TokenizerAuditResult(
        status=STATUS_FAIL,
        mismatches=[],
        template_sha256_verified=False,
        revision_verified=False,
        context_length_violations=[
            ContextLengthViolationRecord(
                prompt_id="p1",
                model_id="main7b",
                split="TRAIN",
                input_tokens=8000,
                output_tokens_max=500,
                total_context_tokens=8500,
                context_limit=8192,
                excess_tokens=308,
            )
        ],
        details="Tampered chat template and context violation detected",
    )

    with (
        patch(f"{CLI_MODULE_NAME}.audit_cardinality", return_value=sample_mock_subaudit_results["cardinality"]),
        patch(f"{CLI_MODULE_NAME}.audit_pilot_lineage", return_value=sample_mock_subaudit_results["lineage"]),
        patch(f"{CLI_MODULE_NAME}.audit_duplicates", return_value=sample_mock_subaudit_results["duplicates"]),
        patch(f"{CLI_MODULE_NAME}.audit_tokenization", return_value=failed_tokenizer),
    ):
        rc = main([
            "--asset-root", str(asset_dir),
            "--campaign-config", str(config_file),
            "--output-dir", str(out_dir),
        ])
        assert rc == EXIT_AUDIT_FAILED

    report_json = json.loads((out_dir / REPORT_JSON).read_text(encoding="utf-8"))
    assert report_json["overall_status"] == STATUS_FAIL_STR
    assert report_json["verification_matrix"]["pinned_chat_template_and_revision_provenance"] == "FAIL"


def test_cli_tokenizer_inconclusive_allowed_returns_zero(
    synthetic_mock_bundle: tuple[Path, Path],
    sample_mock_subaudit_results: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Verifies inconclusive tokenizer with --allow-inconclusive-tokenizer exits with 0."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "inconclusive_allowed_out"

    inconclusive_tokenizer = TokenizerAuditResult(
        status=STATUS_INCONCLUSIVE,
        mismatches=[],
        template_sha256_verified=False,
        revision_verified=False,
        context_length_violations=[],
        details="Local snapshot weights unavailable offline",
    )

    with (
        patch(f"{CLI_MODULE_NAME}.audit_cardinality", return_value=sample_mock_subaudit_results["cardinality"]),
        patch(f"{CLI_MODULE_NAME}.audit_pilot_lineage", return_value=sample_mock_subaudit_results["lineage"]),
        patch(
            f"{CLI_MODULE_NAME}.audit_campaign_schedule_lineage",
            return_value=sample_mock_subaudit_results["schedule_lineage"],
        ),
        patch(f"{CLI_MODULE_NAME}.audit_duplicates", return_value=sample_mock_subaudit_results["duplicates"]),
        patch(f"{CLI_MODULE_NAME}.audit_tokenization", return_value=inconclusive_tokenizer),
    ):
        rc = main([
            "--asset-root", str(asset_dir),
            "--campaign-config", str(config_file),
            "--output-dir", str(out_dir),
            "--allow-inconclusive-tokenizer",
        ])
        assert rc == EXIT_SUCCESS

    report_json = json.loads((out_dir / REPORT_JSON).read_text(encoding="utf-8"))
    assert report_json["overall_status"] == STATUS_INCONCLUSIVE_STR


def test_cli_tokenizer_inconclusive_not_allowed_returns_nonzero(
    synthetic_mock_bundle: tuple[Path, Path],
    sample_mock_subaudit_results: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Verifies inconclusive tokenizer with --no-allow-inconclusive-tokenizer exits with code 1."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "inconclusive_disallowed_out"

    inconclusive_tokenizer = TokenizerAuditResult(
        status=STATUS_INCONCLUSIVE,
        mismatches=[],
        template_sha256_verified=False,
        revision_verified=False,
        context_length_violations=[],
        details="Local snapshot weights unavailable offline",
    )

    with (
        patch(f"{CLI_MODULE_NAME}.audit_cardinality", return_value=sample_mock_subaudit_results["cardinality"]),
        patch(f"{CLI_MODULE_NAME}.audit_pilot_lineage", return_value=sample_mock_subaudit_results["lineage"]),
        patch(
            f"{CLI_MODULE_NAME}.audit_campaign_schedule_lineage",
            return_value=sample_mock_subaudit_results["schedule_lineage"],
        ),
        patch(f"{CLI_MODULE_NAME}.audit_duplicates", return_value=sample_mock_subaudit_results["duplicates"]),
        patch(f"{CLI_MODULE_NAME}.audit_tokenization", return_value=inconclusive_tokenizer),
    ):
        rc = main([
            "--asset-root", str(asset_dir),
            "--campaign-config", str(config_file),
            "--output-dir", str(out_dir),
            "--no-allow-inconclusive-tokenizer",
        ])
        assert rc == EXIT_AUDIT_FAILED

    report_json = json.loads((out_dir / REPORT_JSON).read_text(encoding="utf-8"))
    assert report_json["overall_status"] == STATUS_INCONCLUSIVE_STR


# ==============================================================================
# Category 5: Artifact Content & Schema Validation
# ==============================================================================


def test_artifacts_all_six_created_and_nonempty(
    synthetic_mock_bundle: tuple[Path, Path],
    sample_mock_subaudit_results: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Verifies all 6 artifacts exist and have non-zero size."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "artifacts_out"

    with (
        patch(f"{CLI_MODULE_NAME}.audit_cardinality", return_value=sample_mock_subaudit_results["cardinality"]),
        patch(f"{CLI_MODULE_NAME}.audit_pilot_lineage", return_value=sample_mock_subaudit_results["lineage"]),
        patch(
            f"{CLI_MODULE_NAME}.audit_campaign_schedule_lineage",
            return_value=sample_mock_subaudit_results["schedule_lineage"],
        ),
        patch(f"{CLI_MODULE_NAME}.audit_duplicates", return_value=sample_mock_subaudit_results["duplicates"]),
        patch(f"{CLI_MODULE_NAME}.audit_tokenization", return_value=sample_mock_subaudit_results["tokenization"]),
    ):
        rc = run_v2_dataset_audit(
            asset_root=asset_dir,
            campaign_config=config_file,
            output_dir=out_dir,
        )
        assert rc == EXIT_SUCCESS

    for name in ALL_ARTIFACT_NAMES:
        p = out_dir / name
        assert p.is_file(), f"Missing artifact: {name}"
        assert p.stat().st_size > 0, f"Empty artifact: {name}"


def test_audit_report_json_schema(
    synthetic_mock_bundle: tuple[Path, Path],
    sample_mock_subaudit_results: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Validates top-level and nested structure of v2-audit-report.json."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "json_schema_out"

    with (
        patch(f"{CLI_MODULE_NAME}.audit_cardinality", return_value=sample_mock_subaudit_results["cardinality"]),
        patch(f"{CLI_MODULE_NAME}.audit_pilot_lineage", return_value=sample_mock_subaudit_results["lineage"]),
        patch(f"{CLI_MODULE_NAME}.audit_duplicates", return_value=sample_mock_subaudit_results["duplicates"]),
        patch(f"{CLI_MODULE_NAME}.audit_tokenization", return_value=sample_mock_subaudit_results["tokenization"]),
    ):
        run_v2_dataset_audit(asset_dir, config_file, out_dir)

    data = json.loads((out_dir / REPORT_JSON).read_text(encoding="utf-8"))

    # Required top-level keys
    assert "overall_status" in data
    assert "execution_timestamp_utc" in data
    assert "asset_root" in data
    assert "campaign_config" in data
    assert "summary" in data
    assert "cardinality" in data
    assert "pilot_lineage" in data
    assert "duplicates" in data
    assert "tokenization" in data

    # Summary section metrics
    s = data["summary"]
    assert s["total_bank_prompts"] == 1344
    assert s["is_valid_bank_cardinality"] is True
    assert s["is_lineage_valid"] is True
    assert s["is_duplicate_clean"] is True
    assert s["tokenizer_status"] == STATUS_VERIFIED


def test_audit_report_md_structure(
    synthetic_mock_bundle: tuple[Path, Path],
    sample_mock_subaudit_results: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Validates markdown headers and table syntax in v2-audit-report.md."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "md_schema_out"

    with (
        patch(f"{CLI_MODULE_NAME}.audit_cardinality", return_value=sample_mock_subaudit_results["cardinality"]),
        patch(f"{CLI_MODULE_NAME}.audit_pilot_lineage", return_value=sample_mock_subaudit_results["lineage"]),
        patch(f"{CLI_MODULE_NAME}.audit_duplicates", return_value=sample_mock_subaudit_results["duplicates"]),
        patch(f"{CLI_MODULE_NAME}.audit_tokenization", return_value=sample_mock_subaudit_results["tokenization"]),
    ):
        run_v2_dataset_audit(asset_dir, config_file, out_dir)

    md_text = (out_dir / REPORT_MD).read_text(encoding="utf-8")

    assert "# Paper 1 V2 Dataset Audit Report" in md_text
    assert "## Executive Summary" in md_text
    assert "## Prompt Bank Cardinality Audit" in md_text
    assert "## Active Pilot Lineage & Coverage" in md_text
    assert "## Duplicate & Similarity Review" in md_text
    assert "## Tokenizer Qualification" in md_text
    # Table syntax checks
    assert "|---" in md_text


def test_bank_inventory_csv_schema(
    synthetic_mock_bundle: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    """Validates header columns and row formats of v2-bank-inventory.csv."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "csv_bank_out"

    run_v2_dataset_audit(asset_dir, config_file, out_dir)

    csv_path = out_dir / BANK_INVENTORY_CSV
    with csv_path.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        expected_cols = {
            "prompt_id",
            "model_id",
            "split",
            "task_class",
            "target_tokens",
            "variant_id",
            "prompt_text_sha256",
            "expected_input_tokens",
            "output_tokens_max",
            "content_group_id",
        }
        assert expected_cols.issubset(set(reader.fieldnames or []))
        rows = list(reader)
        assert len(rows) == 2
        for r in rows:
            assert r["prompt_id"] != ""
            assert r["model_id"] == "main7b"
            assert len(r["prompt_text_sha256"]) == 64


def test_attempt_lineage_summary_csv_schema(
    synthetic_mock_bundle: tuple[Path, Path],
    sample_mock_subaudit_results: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Validates header columns and row values of v2-attempt-lineage-summary.csv."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "csv_lineage_out"

    with (
        patch(f"{CLI_MODULE_NAME}.audit_cardinality", return_value=sample_mock_subaudit_results["cardinality"]),
        patch(f"{CLI_MODULE_NAME}.audit_pilot_lineage", return_value=sample_mock_subaudit_results["lineage"]),
        patch(f"{CLI_MODULE_NAME}.audit_duplicates", return_value=sample_mock_subaudit_results["duplicates"]),
        patch(f"{CLI_MODULE_NAME}.audit_tokenization", return_value=sample_mock_subaudit_results["tokenization"]),
    ):
        run_v2_dataset_audit(asset_dir, config_file, out_dir)

    csv_path = out_dir / LINEAGE_SUMMARY_CSV
    with csv_path.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        expected_cols = {
            "run_id",
            "phase",
            "total_attempts",
            "unique_prompts_exercised",
            "dual_cap_valid",
            "resolution_ok",
        }
        assert expected_cols.issubset(set(reader.fieldnames or []))
        rows = list(reader)
        assert len(rows) == 1
        assert rows[0]["run_id"] == "run-01"
        assert rows[0]["dual_cap_valid"] == "True"


def test_duplicate_review_csv_schema(
    synthetic_mock_bundle: tuple[Path, Path],
    sample_mock_subaudit_results: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Validates header columns and values of v2-duplicate-review.csv."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "csv_dup_out"

    with (
        patch(f"{CLI_MODULE_NAME}.audit_cardinality", return_value=sample_mock_subaudit_results["cardinality"]),
        patch(f"{CLI_MODULE_NAME}.audit_pilot_lineage", return_value=sample_mock_subaudit_results["lineage"]),
        patch(f"{CLI_MODULE_NAME}.audit_duplicates", return_value=sample_mock_subaudit_results["duplicates"]),
        patch(f"{CLI_MODULE_NAME}.audit_tokenization", return_value=sample_mock_subaudit_results["tokenization"]),
    ):
        run_v2_dataset_audit(asset_dir, config_file, out_dir)

    csv_path = out_dir / DUPLICATE_REVIEW_CSV
    with csv_path.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        expected_cols = {
            "pair_id",
            "prompt_id_a",
            "prompt_id_b",
            "split_a",
            "split_b",
            "task_class_a",
            "task_class_b",
            "target_a",
            "target_b",
            "jaccard_5gram",
            "threshold_band",
            "classification",
        }
        assert expected_cols.issubset(set(reader.fieldnames or []))
        rows = list(reader)
        assert len(rows) == 1
        assert rows[0]["pair_id"] == "prompt-a:prompt-b"
        assert rows[0]["classification"] == "SYNTHETIC_TEMPLATE_DESIGN_LIMITATION"


def test_provenance_json_schema(
    synthetic_mock_bundle: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    """Validates top-level keys and source file hashes in v2-audit-provenance.json."""
    asset_dir, config_file = synthetic_mock_bundle
    out_dir = tmp_path / "provenance_out"

    run_v2_dataset_audit(asset_dir, config_file, out_dir)

    prov_data = json.loads((out_dir / PROVENANCE_JSON).read_text(encoding="utf-8"))
    assert "git_commit" in prov_data
    assert "python_version" in prov_data
    assert "platform" in prov_data
    assert "arguments" in prov_data
    assert "source_file_hashes" in prov_data
    assert "execution_timestamp_utc" in prov_data

    hashes = prov_data["source_file_hashes"]
    assert isinstance(hashes, dict)
    assert any("prompt-bank.json" in k for k in hashes)
    assert any("campaign.json" in k for k in hashes)


# ==============================================================================
# Category 6: Real Frozen Asset End-to-End Test
# ==============================================================================


def test_cli_real_frozen_assets_e2e_run(
    real_asset_root: Path,
    real_pilot_config_path: Path,
    tmp_path: Path,
) -> None:
    """Executes full audit pipeline against real release-assets-v1 and pilot TOML."""
    out_dir = tmp_path / "real_audit_e2e_output"

    rc = main([
        "--asset-root", str(real_asset_root),
        "--campaign-config", str(real_pilot_config_path),
        "--output-dir", str(out_dir),
        "--allow-inconclusive-tokenizer",
    ])
    assert rc == EXIT_SUCCESS

    # Verify all 6 artifacts exist
    for name in ALL_ARTIFACT_NAMES:
        p = out_dir / name
        assert p.is_file(), f"Real asset E2E missing artifact: {name}"
        assert p.stat().st_size > 0

    # Parse and verify v2-audit-report.json
    report_data = json.loads((out_dir / REPORT_JSON).read_text(encoding="utf-8"))
    assert report_data["overall_status"] == STATUS_INCONCLUSIVE_STR
    assert report_data["cardinality"]["total_bank_prompts"] == 1344
    assert report_data["cardinality"]["is_valid_bank_cardinality"] is True
    assert report_data["cardinality"]["exercised_in_pilot_count"] == 288
    assert report_data["cardinality"]["unexercised_in_pilot_count"] == 1056
    assert report_data["cardinality"]["pilot_targets"] == [64, 256, 1024, 4096]
    assert report_data["cardinality"]["unexercised_targets_in_pilot"] == [32, 128, 2048]
    assert report_data["summary"]["observed_executed_requests"] == 0
    assert report_data["summary"]["retained_v1_planned_attempt_slots"] == 427680
    assert report_data["summary"]["retained_v1_measurement_attempt_budget"] == 369600
    assert report_data["summary"]["retained_v1_warmup_attempt_ceiling"] == 58080
    assert report_data["summary"]["active_campaign_planned_attempt_slots"] == 13530
    assert report_data["summary"]["active_campaign_measurement_attempt_budget"] == 6930
    assert report_data["summary"]["active_campaign_warmup_attempt_ceiling"] == 6600
    assert report_data["summary"]["active_campaign_target_post_trim_completions"] == 6300
    assert report_data["summary"]["v2_main_planned_attempt_slots"] == 623040
    assert report_data["summary"]["v2_main_measurement_attempt_budget"] == 541200
    assert report_data["summary"]["v2_main_warmup_attempt_ceiling"] == 81840
    assert report_data["summary"]["v2_main_target_post_trim_completions"] == 492000
    assert report_data["pilot_lineage"]["is_lineage_valid"] is True
    assert report_data["pilot_lineage"]["total_attempts_checked"] == 427680
    assert report_data["pilot_lineage"]["planned_attempt_slots"] == 427680
    assert report_data["pilot_lineage"]["closed_loop_attempt_slots"] == 253440
    assert report_data["pilot_lineage"]["open_loop_unit_rate_skeleton_slots"] == 174240
    assert report_data["pilot_lineage"]["observed_executed_requests"] == 0
    assert report_data["active_campaign_schedule_lineage"]["total_runs"] == 30
    assert report_data["active_campaign_schedule_lineage"]["total_attempts"] == 13530
    assert report_data["active_campaign_schedule_lineage"]["planned_attempt_slots"] == 13530
    assert report_data["active_campaign_schedule_lineage"]["measurement_attempt_budget"] == 6930
    assert report_data["active_campaign_schedule_lineage"]["warmup_attempt_ceiling"] == 6600
    assert report_data["active_campaign_schedule_lineage"]["target_post_trim_completions"] == 6300
    assert report_data["active_campaign_schedule_lineage"]["closed_loop_attempt_slots"] == 10560
    assert report_data["active_campaign_schedule_lineage"]["open_loop_unit_rate_skeleton_slots"] == 2970
    assert report_data["active_campaign_schedule_lineage"]["observed_executed_requests"] == 0
    assert report_data["active_campaign_schedule_lineage"]["exercised_prompts_count"] == 288
    assert report_data["active_campaign_schedule_lineage"]["exercised_input_tokens"] == [64, 256, 1024, 4096]
    assert report_data["v2_main_schedule_lineage"]["planned_attempt_slots"] == 623040
    assert report_data["v2_main_schedule_lineage"]["target_post_trim_completions"] == 492000
    assert report_data["duplicates"]["unique_utf8_texts"] == 672
    assert report_data["duplicates"]["is_duplicate_clean"] is True
    assert report_data["duplicates"]["high_similarity_pairs_count"] == 1440
    assert report_data["tokenization"]["context_length_violations_count"] == 0
    assert report_data["tokenization"]["retained_snapshot_bpe_verified"] is True
    assert report_data["tokenization"]["retained_snapshot_bpe_prompts_checked"] == 1344
    assert (
        report_data["tokenization"]["autotokenizer_loader_status"]
        == "INCONCLUSIVE_TOKENIZER_UNAVAILABLE"
    )
    assert (
        report_data["tokenization"]["bpe_autotokenizer_equivalence_status"]
        == "INCONCLUSIVE_TOKENIZER_UNAVAILABLE"
    )
    assert report_data["tokenization"]["bpe_autotokenizer_equivalence_verified"] is False
    assert (
        report_data["verification_matrix"]["retained_local_snapshot_qwen2_bpe_recount_1344"]
        == "RETAINED_SNAPSHOT_BPE_VERIFIED"
    )
    assert (
        report_data["verification_matrix"]["bpe_vs_autotokenizer_equivalence_cross_check"]
        == "INCONCLUSIVE_TOKENIZER_UNAVAILABLE"
    )
    assert (
        report_data["verification_matrix"]["external_transformers_autotokenizer_loader_replay"]
        == "INCONCLUSIVE_TOKENIZER_UNAVAILABLE"
    )
    assert (
        report_data["tokenization"]["chat_template_sha256"]
        == "cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f"
    )
    import hashlib

    prov_data = json.loads((out_dir / PROVENANCE_JSON).read_text(encoding="utf-8"))
    assert prov_data["arguments"]["overwrite"] == "False"
    assert len(prov_data["output_artifact_hashes"]) == 5
    for sibling_name, expected_sha in prov_data["output_artifact_hashes"].items():
        actual_sha = hashlib.sha256((out_dir / sibling_name).read_bytes()).hexdigest()
        assert actual_sha == expected_sha


def test_cli_real_frozen_assets_inventory_csv_row_count(
    real_asset_root: Path,
    real_pilot_config_path: Path,
    tmp_path: Path,
) -> None:
    """Verifies real asset execution generates exactly 1,344 bank inventory rows."""
    out_dir = tmp_path / "real_inventory_out"
    main([
        "--asset-root", str(real_asset_root),
        "--campaign-config", str(real_pilot_config_path),
        "--output-dir", str(out_dir),
    ])

    csv_path = out_dir / BANK_INVENTORY_CSV
    with csv_path.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        assert len(rows) == 1344


def test_cli_real_frozen_assets_duplicate_review_csv_row_count(
    real_asset_root: Path,
    real_pilot_config_path: Path,
    tmp_path: Path,
) -> None:
    """Verifies real asset execution generates exactly 1,440 template limitation pairs."""
    out_dir = tmp_path / "real_duplicate_out"
    main([
        "--asset-root", str(real_asset_root),
        "--campaign-config", str(real_pilot_config_path),
        "--output-dir", str(out_dir),
    ])

    csv_path = out_dir / DUPLICATE_REVIEW_CSV
    with csv_path.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        assert len(rows) == 1440
        assert all(r["classification"] == "SYNTHETIC_TEMPLATE_DESIGN_LIMITATION" for r in rows)


def test_cli_real_frozen_assets_lineage_summary_csv_pilot_runs(
    real_asset_root: Path,
    real_pilot_config_path: Path,
    tmp_path: Path,
) -> None:
    """Verifies lineage summary CSV reflects the active pilot runs without cap violations."""
    out_dir = tmp_path / "real_lineage_out"
    main([
        "--asset-root", str(real_asset_root),
        "--campaign-config", str(real_pilot_config_path),
        "--output-dir", str(out_dir),
    ])

    csv_path = out_dir / LINEAGE_SUMMARY_CSV
    with csv_path.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        assert len(rows) > 0
        assert all(r["dual_cap_valid"] == "True" for r in rows)
        assert all(r["resolution_ok"] == "True" for r in rows)


def test_cli_real_frozen_assets_no_overwrite_guard(
    real_asset_root: Path,
    real_pilot_config_path: Path,
    tmp_path: Path,
) -> None:
    """Verifies running against pre-populated output directory without --overwrite fails closed."""
    out_dir = tmp_path / "real_guard_out"

    # First run succeeds
    rc1 = main([
        "--asset-root", str(real_asset_root),
        "--campaign-config", str(real_pilot_config_path),
        "--output-dir", str(out_dir),
    ])
    assert rc1 == EXIT_SUCCESS

    # Second run without --overwrite fails closed
    rc2 = main([
        "--asset-root", str(real_asset_root),
        "--campaign-config", str(real_pilot_config_path),
        "--output-dir", str(out_dir),
    ])
    assert rc2 == EXIT_CLI_ERROR


def test_format_attempt_lineage_summary_csv_fallbacks_and_identity_agreements() -> None:
    """Verifies unique_prompts_exercised=None falls back to resolved_attempts and identity_agreements is checked."""
    s_default_none = AttemptLineageSummaryRecord(
        run_id="run-001",
        phase="MEASUREMENT",
        total_attempts=100,
        resolved_attempts=100,
        identity_agreements=100,
        dual_cap_matches=100,
        dual_cap_envelopes=0,
        dual_cap_violations=0,
        is_valid=True,
        unique_prompts_exercised=None,
    )
    s_identity_mismatch = AttemptLineageSummaryRecord(
        run_id="run-002",
        phase="MEASUREMENT",
        total_attempts=100,
        resolved_attempts=100,
        identity_agreements=99,
        dual_cap_matches=100,
        dual_cap_envelopes=0,
        dual_cap_violations=0,
        is_valid=False,
        unique_prompts_exercised=24,
    )
    csv_text = cli_module.format_attempt_lineage_summary_csv(
        [s_default_none, s_identity_mismatch]
    )
    rows = list(csv.DictReader(csv_text.splitlines()))
    assert len(rows) == 2
    assert rows[0]["unique_prompts_exercised"] == "100"
    assert rows[0]["resolution_ok"] == "True"
    assert rows[1]["unique_prompts_exercised"] == "24"
    assert rows[1]["resolution_ok"] == "False"


def test_cli_fails_closed_on_invalid_or_corrupt_required_campaign_toml(
    real_asset_root: Path,
    tmp_path: Path,
) -> None:
    """Regression test for P1 Item 1: passing a syntax-broken or schema-invalid campaign TOML
    to --campaign-config must fail closed (overall_status=FAIL, exit code 1,
    active_v2_pilot_schedule_lineage_13530=FAIL, never NOT_EVALUATED).
    """
    corrupt_toml = tmp_path / "corrupt-campaign.toml"
    corrupt_toml.write_text(
        'campaign_id = "nvidia-campaign-v2-pilot"\nschema_version = "1.1.0"\nseeds = [11, 47]\n',
        encoding="utf-8",
    )
    out_dir = tmp_path / "corrupt_campaign_out"

    rc = main([
        "--asset-root", str(real_asset_root),
        "--campaign-config", str(corrupt_toml),
        "--output-dir", str(out_dir),
        "--allow-inconclusive-tokenizer",
    ])
    assert rc == EXIT_AUDIT_FAILED

    report_data = json.loads((out_dir / REPORT_JSON).read_text(encoding="utf-8"))
    assert report_data["overall_status"] == STATUS_FAIL_STR
    assert report_data["verification_matrix"]["active_v2_pilot_schedule_lineage_13530"] == "FAIL"
    assert report_data["active_campaign_schedule_lineage"] is not None
    assert report_data["active_campaign_schedule_lineage"]["is_lineage_valid"] is False
    assert report_data["active_campaign_schedule_lineage"]["identity_mismatches_count"] == 1


def test_cli_optional_v2_main_not_evaluated_when_absent_vs_fail_when_corrupt(
    real_asset_root: Path,
    real_pilot_config_path: Path,
    tmp_path: Path,
) -> None:
    """Regression test for P1 Item 1:
    - When optional sibling nvidia-campaign-v2-main.toml is absent, v2_main_schedule_lineage_623040
      is NOT_EVALUATED and does not fail the audit.
    - When sibling nvidia-campaign-v2-main.toml is present but corrupt, v2_main_schedule_lineage_623040
      is FAIL and fails the audit.
    """
    isolated_cfg_dir = tmp_path / "isolated_configs"
    isolated_cfg_dir.mkdir()
    isolated_pilot = isolated_cfg_dir / "nvidia-campaign-v2-pilot.toml"
    isolated_pilot.write_bytes(real_pilot_config_path.read_bytes())

    # Case A: optional nvidia-campaign-v2-main.toml is absent -> NOT_EVALUATED
    out_absent = tmp_path / "out_v2_main_absent"
    rc_absent = main([
        "--asset-root", str(real_asset_root),
        "--campaign-config", str(isolated_pilot),
        "--output-dir", str(out_absent),
        "--allow-inconclusive-tokenizer",
    ])
    assert rc_absent == EXIT_SUCCESS
    rep_absent = json.loads((out_absent / REPORT_JSON).read_text(encoding="utf-8"))
    assert rep_absent["verification_matrix"]["active_v2_pilot_schedule_lineage_13530"] == "VERIFIED"
    assert rep_absent["verification_matrix"]["v2_main_schedule_lineage_623040"] == "NOT_EVALUATED"
    assert rep_absent["v2_main_schedule_lineage"] is None

    # Case B: sibling nvidia-campaign-v2-main.toml is present but corrupt -> FAIL
    corrupt_v2_main = isolated_cfg_dir / "nvidia-campaign-v2-main.toml"
    corrupt_v2_main.write_text("broken = [toml_syntax\n", encoding="utf-8")
    out_corrupt = tmp_path / "out_v2_main_corrupt"
    rc_corrupt = main([
        "--asset-root", str(real_asset_root),
        "--campaign-config", str(isolated_pilot),
        "--output-dir", str(out_corrupt),
        "--allow-inconclusive-tokenizer",
    ])
    assert rc_corrupt == EXIT_AUDIT_FAILED
    rep_corrupt = json.loads((out_corrupt / REPORT_JSON).read_text(encoding="utf-8"))
    assert rep_corrupt["overall_status"] == STATUS_FAIL_STR
    assert rep_corrupt["verification_matrix"]["v2_main_schedule_lineage_623040"] == "FAIL"
    assert rep_corrupt["v2_main_schedule_lineage"] is not None
    assert rep_corrupt["v2_main_schedule_lineage"]["is_lineage_valid"] is False


def test_atomic_directory_publication_fault_injection_mid_staging_and_swap(
    synthetic_mock_bundle: tuple[Path, Path],
    sample_mock_subaudit_results: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Regression test for P1 Item 2: staged directory publication semantics.
    1. Single-rename publication (`os.replace(stage_dir, output_dir)`, no `fsync`) when
       `output_dir` does not exist (`overwrite=False`): fault during staging/rename leaves
       `output_dir` non-existent and leaves zero `.staging-*` or `.backup-*` directories behind.
    2. Best-effort two-step replacement (`output_dir -> backup_dir`, then `stage_dir -> output_dir`)
       when `--overwrite` is used on an existing directory: fault caught in Python on the second
       `os.replace` rolls back the backup directory so all 6 pre-existing files remain intact
       (note: this two-step overwrite path is best-effort Python-exception rollback, not an
       atomic crash-safe transaction across SIGKILL or power loss).
    """
    import os

    asset_dir, config_file = synthetic_mock_bundle

    # Case 1: New non-existent output_dir (overwrite=False), fault injected on single os.replace
    fresh_out = tmp_path / "atomic_fresh_out"
    with (
        patch(f"{CLI_MODULE_NAME}.audit_cardinality", return_value=sample_mock_subaudit_results["cardinality"]),
        patch(f"{CLI_MODULE_NAME}.audit_pilot_lineage", return_value=sample_mock_subaudit_results["lineage"]),
        patch(
            f"{CLI_MODULE_NAME}.audit_campaign_schedule_lineage",
            return_value=sample_mock_subaudit_results["schedule_lineage"],
        ),
        patch(f"{CLI_MODULE_NAME}.audit_duplicates", return_value=sample_mock_subaudit_results["duplicates"]),
        patch(f"{CLI_MODULE_NAME}.audit_tokenization", return_value=sample_mock_subaudit_results["tokenization"]),
        patch(f"{CLI_MODULE_NAME}.os.replace", side_effect=OSError("Simulated atomic rename failure")),
    ):
        rc = main([
            "--asset-root", str(asset_dir),
            "--campaign-config", str(config_file),
            "--output-dir", str(fresh_out),
        ])
        assert rc == EXIT_CLI_ERROR

    assert not fresh_out.exists(), "Failed publication must not leave an empty or partial output_dir"
    leftover_temps = [
        p.name for p in tmp_path.iterdir()
        if ".staging-" in p.name or ".backup-" in p.name
    ]
    assert leftover_temps == []

    # Case 2: Existing output_dir with --overwrite, best-effort Python-exception rollback on second os.replace
    overwrite_out = tmp_path / "atomic_overwrite_out"
    overwrite_out.mkdir()
    for name in ALL_ARTIFACT_NAMES:
        (overwrite_out / name).write_text(f"ORIGINAL_INTACT_{name}", encoding="utf-8")

    real_os_replace = os.replace
    replace_call_count = 0

    def fail_on_second_replace(src: Any, dst: Any) -> None:
        nonlocal replace_call_count
        replace_call_count += 1
        if replace_call_count == 2:
            raise OSError("Simulated failure swapping stage_dir into output_dir")
        real_os_replace(src, dst)

    with (
        patch(f"{CLI_MODULE_NAME}.audit_cardinality", return_value=sample_mock_subaudit_results["cardinality"]),
        patch(f"{CLI_MODULE_NAME}.audit_pilot_lineage", return_value=sample_mock_subaudit_results["lineage"]),
        patch(
            f"{CLI_MODULE_NAME}.audit_campaign_schedule_lineage",
            return_value=sample_mock_subaudit_results["schedule_lineage"],
        ),
        patch(f"{CLI_MODULE_NAME}.audit_duplicates", return_value=sample_mock_subaudit_results["duplicates"]),
        patch(f"{CLI_MODULE_NAME}.audit_tokenization", return_value=sample_mock_subaudit_results["tokenization"]),
        patch(f"{CLI_MODULE_NAME}.os.replace", side_effect=fail_on_second_replace),
    ):
        rc_ov = main([
            "--asset-root", str(asset_dir),
            "--campaign-config", str(config_file),
            "--output-dir", str(overwrite_out),
            "--overwrite",
        ])
        assert rc_ov == EXIT_CLI_ERROR

    # Original directory and all 6 original files must be rolled back intact on caught Python exception
    assert overwrite_out.is_dir()
    for name in ALL_ARTIFACT_NAMES:
        assert (overwrite_out / name).read_text(encoding="utf-8") == f"ORIGINAL_INTACT_{name}"
    leftover_temps_ov = [
        p.name for p in tmp_path.iterdir()
        if ".staging-" in p.name or ".backup-" in p.name
    ]
    assert leftover_temps_ov == []


def test_provenance_json_records_git_head_and_worktree_state_and_real_timestamp(
    real_asset_root: Path,
    real_pilot_config_path: Path,
    tmp_path: Path,
) -> None:
    """Regression test for P1 Item 3: provenance JSON records git_head_at_execution,
    git_worktree_dirty, git_commit_note, and genuine wall-clock execution_timestamp_utc.
    """
    out_dir = tmp_path / "prov_reconcile_out"
    rc = main([
        "--asset-root", str(real_asset_root),
        "--campaign-config", str(real_pilot_config_path),
        "--output-dir", str(out_dir),
        "--allow-inconclusive-tokenizer",
    ])
    assert rc == EXIT_SUCCESS

    prov = json.loads((out_dir / PROVENANCE_JSON).read_text(encoding="utf-8"))
    rep = json.loads((out_dir / REPORT_JSON).read_text(encoding="utf-8"))

    assert prov["execution_timestamp_utc"] == rep["execution_timestamp_utc"]
    assert not prov["execution_timestamp_utc"].endswith("T00:00:00+00:00")
    assert "git_commit" in prov
    assert "git_head_at_execution" in prov
    assert prov["git_commit"] == prov["git_head_at_execution"]
    assert isinstance(prov.get("git_worktree_dirty"), bool)
    assert "git_commit_note" in prov


def test_report_md_and_json_no_hardcoded_27x200_or_false_duplicate_claims(
    real_asset_root: Path,
    real_pilot_config_path: Path,
    sample_mock_subaudit_results: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Regression test for P2 Item 4:
    1. Neither v2-audit-report.md nor v2-audit-report.json contains the misleading
       '27 x 200' / '3 x 300' decomposition.
    2. Retained v1 target_post_trim_completions (336,000 = 123 x 2,000 + 9 x 10,000) is dynamically
       derived from lineage rather than hardcoded when a custom lineage object is formatted.
    3. When duplicates.is_duplicate_clean is False, format_audit_report_md does NOT claim
       'zero cross-split data leakage'.
    """
    out_dir = tmp_path / "no_hardcoded_out"
    rc = main([
        "--asset-root", str(real_asset_root),
        "--campaign-config", str(real_pilot_config_path),
        "--output-dir", str(out_dir),
        "--allow-inconclusive-tokenizer",
    ])
    assert rc == EXIT_SUCCESS

    md_text = (out_dir / REPORT_MD).read_text(encoding="utf-8")
    json_text = (out_dir / REPORT_JSON).read_text(encoding="utf-8")

    assert "27" not in md_text or ("27 x 200" not in md_text and "27 ordinary" not in md_text)
    assert "3 x 300" not in md_text
    assert "27 x 200" not in json_text

    # Test dynamic formatting with a custom LineageAuditResult and failing DuplicateAuditResult
    custom_lineage = LineageAuditResult(
        total_attempts_checked=440,
        unresolved_prompt_ids=[],
        identity_mismatches=[],
        dual_cap_violations=[],
        duplicate_request_ids=[],
        is_lineage_valid=True,
        campaign_id="custom-campaign-v1",
        total_runs=2,
        closed_loop_runs_count=2,
        open_loop_runs_count=0,
        planned_attempt_slots=440,
        measurement_attempt_budget=220,
        warmup_attempt_ceiling=220,
        target_post_trim_completions=400,
        ordinary_runs_count=2,
        tail_runs_count=0,
        ordinary_completion_target=200,
        tail_completion_target=500,
    )
    failing_duplicates = DuplicateAuditResult(
        unique_utf8_texts=670,
        unique_hashes_global=670,
        unique_hashes_per_model={"main7b": 670},
        cross_split_duplicates=[{"prompt_id_a": "p1", "prompt_id_b": "p2"}],
        high_similarity_pairs=[],
        is_duplicate_clean=False,
    )
    custom_md = cli_module.format_audit_report_md(
        overall_status="FAIL",
        timestamp_utc="2026-11-06T12:34:56+00:00",
        asset_root=real_asset_root,
        campaign_config_path=real_pilot_config_path,
        cardinality=sample_mock_subaudit_results["cardinality"],
        lineage=custom_lineage,
        duplicates=failing_duplicates,
        tokenization=sample_mock_subaudit_results["tokenization"],
        active_schedule=sample_mock_subaudit_results["schedule_lineage"],
        v2_main_schedule=None,
    )
    custom_json = json.loads(
        cli_module.format_audit_report_json(
            overall_status="FAIL",
            timestamp_utc="2026-11-06T12:34:56+00:00",
            asset_root=real_asset_root,
            campaign_config_path=real_pilot_config_path,
            cardinality=sample_mock_subaudit_results["cardinality"],
            lineage=custom_lineage,
            duplicates=failing_duplicates,
            tokenization=sample_mock_subaudit_results["tokenization"],
            active_schedule=sample_mock_subaudit_results["schedule_lineage"],
            v2_main_schedule=None,
        )
    )
    assert "336,000" not in custom_md
    assert "336000" not in json.dumps(custom_json)
    assert custom_json["summary"]["retained_v1_target_post_trim_completions"] == 400
    assert custom_json["pilot_lineage"]["target_post_trim_completions"] == 400
    assert "zero cross-split data leakage" not in custom_md
    assert "1 cross-split leaks" in custom_md



