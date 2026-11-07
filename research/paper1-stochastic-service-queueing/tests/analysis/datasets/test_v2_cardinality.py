"""Comprehensive test suite for analysis.datasets.v2_cardinality.

Verifies:
1. Full-study bank cardinality (1,344 rows, 2 models, 4 splits, 3 tasks, 7 targets, 8 variants).
2. Active pilot scope isolation (30 runs, 288 exercised, 1,056 unexercised scoping).
3. Single resolution of scheduled attempts to bank prompts.
4. Regression error handling (mismatched model, split, task, input_tokens, unknown prompt_id).
5. Uniqueness validation (request_id, (run_id, phase, attempt_index)).
6. Dual-cap envelope rule (bank_cap >= attempt_cap, envelope ceiling, prompt reuse across cells).
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any

import pytest

from analysis.datasets.v2_cardinality import (
    CardinalityAuditResult,
    LineageAuditResult,
    UnexercisedPromptRecord,
    audit_cardinality,
    audit_lineage,
    audit_pilot_lineage,
)
from analysis.datasets.v2_loader import V2AssetBundle, read_v2_assets

ROOT = Path(__file__).resolve().parents[3]

REAL_ASSET_ROOT = ROOT / "environment" / "nvidia" / "release-assets-v1"
REAL_PILOT_CONFIG = ROOT / "configs" / "nvidia-campaign-v2-pilot.toml"

MODELS = ("main7b", "external3b")
SPLITS = ("TRAIN", "SELECTION", "FINAL", "WARMUP")
TASK_CLASSES = ("SYNTHETIC_RETRIEVAL", "BOUNDED_SUMMARIZATION", "TEXT_CONTINUATION")
TARGETS = (32, 64, 128, 256, 1024, 2048, 4096)
VARIANTS = tuple(range(8))

DEFAULT_BANK_CAPS = {
    32: 16,
    64: 1024,
    128: 64,
    256: 128,
    1024: 256,
    2048: 512,
    4096: 512,
}


@pytest.fixture(scope="session")
def real_asset_root() -> Path:
    """Provides path to real frozen assets; skips test if directory is absent."""
    if not REAL_ASSET_ROOT.is_dir():
        pytest.skip(f"Real asset root not found at {REAL_ASSET_ROOT}")
    return REAL_ASSET_ROOT


@pytest.fixture(scope="session")
def real_pilot_config_path() -> Path:
    """Provides path to active pilot campaign TOML; skips if absent."""
    if not REAL_PILOT_CONFIG.is_file():
        pytest.skip(f"Pilot campaign config not found at {REAL_PILOT_CONFIG}")
    return REAL_PILOT_CONFIG


@pytest.fixture(scope="session")
def real_asset_bundle(real_asset_root: Path) -> V2AssetBundle:
    """Cached real asset bundle loaded via strict v2_loader."""
    return read_v2_assets(real_asset_root)


@pytest.fixture
def synthetic_full_bank_1344() -> list[dict[str, Any]]:
    """Generates an exact 1,344-row synthetic prompt bank in memory."""
    bank: list[dict[str, Any]] = []
    for model in MODELS:
        for split in SPLITS:
            for task in TASK_CLASSES:
                for target in TARGETS:
                    out_cap = DEFAULT_BANK_CAPS[target]
                    for variant in VARIANTS:
                        pid = f"{model}-{split.lower()}-{task.lower()}-v{variant:02d}-{target}"
                        bank.append({
                            "prompt_id": pid,
                            "model_id": model,
                            "split": split,
                            "task_class": task,
                            "expected_input_tokens": target,
                            "output_tokens_max": out_cap,
                            "variant_index": variant,
                            "variant_id": f"var-{variant:02d}",
                            "prompt_group_id": f"grp-{variant:02d}",
                            "template_identity": "amber",
                            "content_repetitions": 1,
                            "content_unit": "word",
                            "max_content_repetitions": 8192,
                            "messages": [{"role": "user", "content": f"Synthetic prompt {pid}"}],
                            "prompt_sha256": hashlib.sha256(pid.encode("utf-8")).hexdigest(),
                        })
    return bank


@pytest.fixture
def minimal_synthetic_bank() -> list[dict[str, Any]]:
    """Small 5-row prompt bank covering targets 64 and 256 for unit tests."""
    return [
        {
            "prompt_id": "prompt-main7b-train-retrieval-64-v0",
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "expected_input_tokens": 64,
            "output_tokens_max": 1024,
            "variant_index": 0,
            "messages": [{"role": "user", "content": "Text 1"}],
        },
        {
            "prompt_id": "prompt-main7b-train-retrieval-256-v0",
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "expected_input_tokens": 256,
            "output_tokens_max": 128,
            "variant_index": 0,
            "messages": [{"role": "user", "content": "Text 2"}],
        },
        {
            "prompt_id": "prompt-main7b-selection-summary-64-v0",
            "model_id": "main7b",
            "split": "SELECTION",
            "task_class": "BOUNDED_SUMMARIZATION",
            "expected_input_tokens": 64,
            "output_tokens_max": 1024,
            "variant_index": 0,
            "messages": [{"role": "user", "content": "Text 3"}],
        },
        {
            "prompt_id": "prompt-external3b-train-cont-64-v0",
            "model_id": "external3b",
            "split": "TRAIN",
            "task_class": "TEXT_CONTINUATION",
            "expected_input_tokens": 64,
            "output_tokens_max": 1024,
            "variant_index": 0,
            "messages": [{"role": "user", "content": "Text 4"}],
        },
        {
            "prompt_id": "prompt-main7b-warmup-retrieval-64-v0",
            "model_id": "main7b",
            "split": "WARMUP",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "expected_input_tokens": 64,
            "output_tokens_max": 1024,
            "variant_index": 0,
            "messages": [{"role": "user", "content": "Text 5"}],
        },
    ]


@pytest.fixture
def synthetic_lineage_bundle(
    tmp_path: Path,
    minimal_synthetic_bank: list[dict[str, Any]],
) -> tuple[Path, Path]:
    """Sets up a minimal valid bundle directory in tmp_path with mock inventories and campaign."""
    bundle_dir = tmp_path / "mock_bundle"
    workloads = bundle_dir / "workloads"
    workloads.mkdir(parents=True)

    # 1. Prompt bank
    (workloads / "prompt-bank.json").write_text(
        json.dumps(minimal_synthetic_bank),
        encoding="utf-8",
    )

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

    # 3. Valid inventory attempt records partitioned across files
    def make_attempts(run_prefix: str, phase_name: str, split_name: str, pid: str) -> list[dict[str, Any]]:
        run_id = f"mock-pilot-campaign-main7b-E1-P02-FIXED_LENGTH-{run_prefix}"
        return [
            {
                "run_id": run_id,
                "phase": phase_name,
                "attempt_index": 0,
                "request_id": f"{run_id}-{phase_name.lower()}-00000",
                "prompt_id": pid,
                "model_id": "main7b",
                "split": split_name,
                "task_class": "SYNTHETIC_RETRIEVAL",
                "input_tokens": 64,
                "output_tokens_max": 32,
                "arrival_mode": "SEQUENTIAL",
            },
            {
                "run_id": run_id,
                "phase": phase_name,
                "attempt_index": 1,
                "request_id": f"{run_id}-{phase_name.lower()}-00001",
                "prompt_id": pid,
                "model_id": "main7b",
                "split": split_name,
                "task_class": "SYNTHETIC_RETRIEVAL",
                "input_tokens": 64,
                "output_tokens_max": 32,
                "arrival_mode": "SEQUENTIAL",
            },
        ]

    inv_files_attempts = {
        "measurement-closed-inventory.jsonl": make_attempts(
            "closed", "MEASUREMENT", "TRAIN", "prompt-main7b-train-retrieval-64-v0"
        ),
        "measurement-open-skeleton.jsonl": make_attempts(
            "open", "MEASUREMENT", "TRAIN", "prompt-main7b-train-retrieval-64-v0"
        ),
        "warmup-closed-inventory.jsonl": make_attempts(
            "closed", "WARMUP", "WARMUP", "prompt-main7b-warmup-retrieval-64-v0"
        ),
        "warmup-open-skeleton.jsonl": make_attempts(
            "open", "WARMUP", "WARMUP", "prompt-main7b-warmup-retrieval-64-v0"
        ),
    }

    for inv_name, attempts_list in inv_files_attempts.items():
        content = "".join(json.dumps(a) + "\n" for a in attempts_list)
        (workloads / inv_name).write_text(content, encoding="utf-8")

    # Manifest with valid digests
    manifest = {
        "schema_version": "2.0.0",
        "files": {
            f"workloads/{name}": hashlib.sha256((workloads / name).read_bytes()).hexdigest()
            for name in [
                "campaign.json",
                "prompt-bank.json",
                "measurement-closed-inventory.jsonl",
                "measurement-open-skeleton.jsonl",
                "warmup-closed-inventory.jsonl",
                "warmup-open-skeleton.jsonl",
            ]
        },
    }
    (bundle_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")



    return bundle_dir, workloads / "campaign.json"


# ==============================================================================
# Category 1: Happy Path (Bank Dimensions & Real Asset Verification)
# ==============================================================================


def test_cardinality_real_prompt_bank_matches_1344_dimensions(real_asset_bundle: V2AssetBundle) -> None:
    """Verifies frozen release prompt bank matches exact 1,344-row dimensional matrix."""
    result = audit_cardinality(real_asset_bundle.prompt_bank)
    assert isinstance(result, CardinalityAuditResult)
    assert result.total_bank_prompts == 1344
    assert result.is_valid_bank_cardinality is True
    assert result.duplicate_prompt_ids == ()

    assert result.model_counts == {"main7b": 672, "external3b": 672}
    assert result.split_counts == {"TRAIN": 336, "SELECTION": 336, "FINAL": 336, "WARMUP": 336}
    assert result.task_counts == {
        "SYNTHETIC_RETRIEVAL": 448,
        "BOUNDED_SUMMARIZATION": 448,
        "TEXT_CONTINUATION": 448,
    }
    assert result.target_counts == {
        32: 192,
        64: 192,
        128: 192,
        256: 192,
        1024: 192,
        2048: 192,
        4096: 192,
    }
    assert result.variant_counts == {v: 168 for v in range(8)}


def test_cardinality_synthetic_valid_matrix(synthetic_full_bank_1344: list[dict[str, Any]]) -> None:
    """Verifies synthetic 1,344-row prompt bank is valid in isolation."""
    result = audit_cardinality(synthetic_full_bank_1344)
    assert result.total_bank_prompts == 1344
    assert result.is_valid_bank_cardinality is True
    assert result.model_counts == {"main7b": 672, "external3b": 672}
    assert result.split_counts == {"TRAIN": 336, "SELECTION": 336, "FINAL": 336, "WARMUP": 336}
    assert result.task_counts == {
        "SYNTHETIC_RETRIEVAL": 448,
        "BOUNDED_SUMMARIZATION": 448,
        "TEXT_CONTINUATION": 448,
    }
    assert result.target_counts == {
        32: 192,
        64: 192,
        128: 192,
        256: 192,
        1024: 192,
        2048: 192,
        4096: 192,
    }
    assert result.variant_counts == {v: 168 for v in range(8)}


def test_cardinality_empty_bank_fails() -> None:
    """Verifies empty prompt bank is detected as invalid cardinality."""
    result = audit_cardinality([])
    assert result.total_bank_prompts == 0
    assert result.is_valid_bank_cardinality is False
    assert result.model_counts == {}
    assert result.split_counts == {}


def test_cardinality_missing_row_fails_cardinality(
    synthetic_full_bank_1344: list[dict[str, Any]],
) -> None:
    """Verifies missing row (1,343 prompts) fails cardinality."""
    mutated = synthetic_full_bank_1344[:-1]
    result = audit_cardinality(mutated)
    assert result.total_bank_prompts == 1343
    assert result.is_valid_bank_cardinality is False


def test_cardinality_surplus_row_fails_cardinality(
    synthetic_full_bank_1344: list[dict[str, Any]],
) -> None:
    """Verifies surplus row (1,345 prompts) fails cardinality."""
    mutated = list(synthetic_full_bank_1344)
    extra = copy.deepcopy(mutated[0])
    extra["prompt_id"] = "surplus-extra-prompt-001"
    mutated.append(extra)

    result = audit_cardinality(mutated)
    assert result.total_bank_prompts == 1345
    assert result.is_valid_bank_cardinality is False


# ==============================================================================
# Category 2: Active Pilot Scope Isolation & Coverage
# ==============================================================================


def test_pilot_coverage_real_prompt_bank_and_pilot_config(
    real_asset_bundle: V2AssetBundle,
    real_pilot_config_path: Path,
) -> None:
    """Verifies active pilot scoping isolates 288 exercised from 1,056 unexercised prompts."""
    result = audit_cardinality(real_asset_bundle.prompt_bank, pilot_campaign=real_pilot_config_path)
    assert result.is_valid_bank_cardinality is True
    assert result.total_bank_prompts == 1344
    assert result.pilot_coverage is not None

    cov = result.pilot_coverage
    assert cov.exercised_in_pilot == 288
    assert cov.unexercised_in_pilot == 1056
    assert pytest.approx(cov.coverage_ratio, rel=1e-3) == 288 / 1344
    assert cov.pilot_models == ("main7b",)
    assert set(cov.pilot_splits) == {"TRAIN", "SELECTION", "WARMUP"}
    assert set(cov.pilot_targets) == {64, 256, 1024, 4096}
    assert len(result.unexercised_in_pilot) == 1056

    # Breakdown verification per Explorer 1 & Explorer 3
    # 1. All 672 prompts for external3b are unexercised
    unex_external3b = [p for p in result.unexercised_in_pilot if p["model_id"] == "external3b"]
    assert len(unex_external3b) == 672

    # 2. All 168 prompts for main7b with FINAL split are unexercised
    unex_main7b_final = [
        p for p in result.unexercised_in_pilot if p["model_id"] == "main7b" and p["split"] == "FINAL"
    ]
    assert len(unex_main7b_final) == 168

    # 3. All 216 prompts for main7b with unexercised targets in non-FINAL splits
    unex_main7b_targets = [
        p
        for p in result.unexercised_in_pilot
        if p["model_id"] == "main7b"
        and p["expected_input_tokens"] in (32, 128, 2048)
        and p["split"] != "FINAL"
    ]
    assert len(unex_main7b_targets) == 216

    assert len(unex_external3b) + len(unex_main7b_final) + len(unex_main7b_targets) == 1056


def test_pilot_coverage_synthetic_scoping_calculation(
    minimal_synthetic_bank: list[dict[str, Any]],
) -> None:
    """Verifies synthetic pilot scoping correctly classifies unexercised prompts."""
    campaign = {"models": ["main7b"], "splits": ["TRAIN"], "targets": [64]}
    result = audit_cardinality(minimal_synthetic_bank, pilot_campaign=campaign)
    assert result.pilot_coverage is not None
    assert result.pilot_coverage.exercised_in_pilot == 1
    assert result.pilot_coverage.unexercised_in_pilot == 4
    assert len(result.unexercised_in_pilot) == 4

    unex_pids = {p["prompt_id"] for p in result.unexercised_in_pilot}
    assert "prompt-main7b-train-retrieval-64-v0" not in unex_pids
    assert "prompt-main7b-train-retrieval-256-v0" in unex_pids
    assert "prompt-main7b-selection-summary-64-v0" in unex_pids
    assert "prompt-external3b-train-cont-64-v0" in unex_pids
    assert "prompt-main7b-warmup-retrieval-64-v0" in unex_pids



def test_pilot_coverage_zero_overlap_handled_cleanly(
    minimal_synthetic_bank: list[dict[str, Any]],
) -> None:
    """Verifies campaign referencing unrelated model reports 0 exercised cleanly without crashing."""
    campaign = {"models": ["model-xyz-unrelated"], "splits": ["TRAIN"], "targets": [64]}
    result = audit_cardinality(minimal_synthetic_bank, pilot_campaign=campaign)
    assert result.pilot_coverage is not None
    assert result.pilot_coverage.exercised_in_pilot == 0
    assert result.pilot_coverage.unexercised_in_pilot == len(minimal_synthetic_bank)
    assert len(result.unexercised_in_pilot) == len(minimal_synthetic_bank)
    assert result.pilot_coverage.coverage_ratio == 0.0


# ==============================================================================
# Category 3: Single Resolution & Identity Agreement
# ==============================================================================


def test_lineage_single_resolution_real_assets(
    real_asset_bundle: V2AssetBundle,
    real_asset_root: Path,
) -> None:
    """Audits real release inventory files for 100% resolution, agreement, and dual-cap validity."""
    campaign_path = real_asset_root / "workloads" / "campaign.json"
    result = audit_lineage(real_asset_bundle.prompt_bank, campaign_path, real_asset_bundle)

    assert isinstance(result, LineageAuditResult)
    assert result.total_attempts_checked == 427680
    assert result.unresolved_prompt_ids == []
    assert result.identity_mismatches == []
    assert result.dual_cap_violations == []
    assert result.duplicate_request_ids == []
    assert result.duplicate_attempt_coordinates == []
    assert result.dual_cap_envelopes == 59485
    assert result.dual_cap_matches == 368195
    assert result.is_lineage_valid is True
    assert len(result.summaries) == 264


def test_lineage_identity_agreement_synthetic(
    synthetic_lineage_bundle: tuple[Path, Path],
) -> None:
    """Verifies synthetic attempt records agree with bank prompt dimensions."""
    bundle_dir, campaign_path = synthetic_lineage_bundle
    bundle = read_v2_assets(bundle_dir)
    result = audit_lineage(bundle.prompt_bank, campaign_path, bundle)

    assert result.total_attempts_checked > 0
    assert result.unresolved_prompt_ids == []
    assert result.identity_mismatches == []
    assert result.dual_cap_violations == []
    assert result.duplicate_request_ids == []
    assert result.is_lineage_valid is True


# ==============================================================================
# Category 4: Regression Error Cases (Mismatches & Unknown Identifiers)
# ==============================================================================


def test_lineage_unknown_prompt_id_flagged(
    minimal_synthetic_bank: list[dict[str, Any]],
) -> None:
    """Verifies attempt referencing nonexistent prompt_id is flagged."""
    attempts = [
        {
            "run_id": "test-run",
            "phase": "MEASUREMENT",
            "attempt_index": 0,
            "request_id": "req-unknown-pid",
            "prompt_id": "nonexistent-prompt-id-999",
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 64,
            "output_tokens_max": 32,
        }
    ]
    result = audit_lineage(minimal_synthetic_bank, attempts)
    assert result.is_lineage_valid is False
    assert "nonexistent-prompt-id-999" in result.unresolved_prompt_ids


def test_lineage_mismatched_model_flagged(
    minimal_synthetic_bank: list[dict[str, Any]],
) -> None:
    """Verifies attempt specifying mismatched model_id is recorded in identity_mismatches."""
    attempts = [
        {
            "run_id": "test-run-external3b",
            "phase": "MEASUREMENT",
            "attempt_index": 0,
            "request_id": "req-model-mismatch",
            "prompt_id": "prompt-main7b-train-retrieval-64-v0",  # bank row is main7b
            "model_id": "external3b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 64,
            "output_tokens_max": 32,
        }
    ]
    result = audit_lineage(minimal_synthetic_bank, attempts)
    assert result.is_lineage_valid is False
    assert any(m["field"] == "model_id" for m in result.identity_mismatches)


def test_lineage_mismatched_split_flagged(
    minimal_synthetic_bank: list[dict[str, Any]],
) -> None:
    """Verifies attempt specifying mismatched split is recorded in identity_mismatches."""
    attempts = [
        {
            "run_id": "test-run",
            "phase": "MEASUREMENT",
            "attempt_index": 0,
            "request_id": "req-split-mismatch",
            "prompt_id": "prompt-main7b-train-retrieval-64-v0",  # bank row is TRAIN
            "model_id": "main7b",
            "split": "SELECTION",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 64,
            "output_tokens_max": 32,
        }
    ]
    result = audit_lineage(minimal_synthetic_bank, attempts)
    assert result.is_lineage_valid is False
    assert any(m["field"] == "split" for m in result.identity_mismatches)


def test_lineage_mismatched_task_class_flagged(
    minimal_synthetic_bank: list[dict[str, Any]],
) -> None:
    """Verifies attempt specifying mismatched task_class is recorded in identity_mismatches."""
    attempts = [
        {
            "run_id": "test-run",
            "phase": "MEASUREMENT",
            "attempt_index": 0,
            "request_id": "req-task-mismatch",
            "prompt_id": "prompt-main7b-train-retrieval-64-v0",  # bank is SYNTHETIC_RETRIEVAL
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "TEXT_CONTINUATION",
            "input_tokens": 64,
            "output_tokens_max": 32,
        }
    ]
    result = audit_lineage(minimal_synthetic_bank, attempts)
    assert result.is_lineage_valid is False
    assert any(m["field"] == "task_class" for m in result.identity_mismatches)


def test_lineage_mismatched_input_tokens_target_flagged(
    minimal_synthetic_bank: list[dict[str, Any]],
) -> None:
    """Verifies attempt specifying mismatched input_tokens is recorded in identity_mismatches."""
    attempts = [
        {
            "run_id": "test-run",
            "phase": "MEASUREMENT",
            "attempt_index": 0,
            "request_id": "req-token-mismatch",
            "prompt_id": "prompt-main7b-train-retrieval-64-v0",  # bank is target 64
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 1024,
            "output_tokens_max": 32,
        }
    ]
    result = audit_lineage(minimal_synthetic_bank, attempts)
    assert result.is_lineage_valid is False
    assert any(m["field"] == "input_tokens" for m in result.identity_mismatches)


@pytest.mark.parametrize(
    ("field_name", "invalid_value"),
    [
        ("model_id", "external3b"),
        ("split", "SELECTION"),
        ("task_class", "TEXT_CONTINUATION"),
        ("input_tokens", 1024),
    ],
)
def test_lineage_parameterized_identity_mismatches(
    minimal_synthetic_bank: list[dict[str, Any]],
    field_name: str,
    invalid_value: Any,
) -> None:
    """Parameterized test verifying each identity mismatch field is accurately caught."""
    base_attempt: dict[str, Any] = {
        "run_id": "test-run",
        "phase": "MEASUREMENT",
        "attempt_index": 0,
        "request_id": f"req-param-{field_name}",
        "prompt_id": "prompt-main7b-train-retrieval-64-v0",
        "model_id": "main7b",
        "split": "TRAIN",
        "task_class": "SYNTHETIC_RETRIEVAL",
        "input_tokens": 64,
        "output_tokens_max": 32,
    }
    base_attempt[field_name] = invalid_value
    result = audit_lineage(minimal_synthetic_bank, [base_attempt])
    assert result.is_lineage_valid is False
    assert any(m["field"] == field_name for m in result.identity_mismatches)


# ==============================================================================
# Category 5: Uniqueness Cases (Prompts, Requests, Run/Phase/Attempt Tuples)
# ==============================================================================


def test_cardinality_duplicate_prompt_ids_in_bank_detected(
    synthetic_full_bank_1344: list[dict[str, Any]],
) -> None:
    """Verifies duplicate prompt IDs in prompt bank invalidate cardinality."""
    mutated = list(synthetic_full_bank_1344)
    dup_row = copy.deepcopy(mutated[0])
    mutated.append(dup_row)

    result = audit_cardinality(mutated)
    assert result.is_valid_bank_cardinality is False
    assert dup_row["prompt_id"] in result.duplicate_prompt_ids


def test_lineage_duplicate_request_ids_flagged(
    minimal_synthetic_bank: list[dict[str, Any]],
) -> None:
    """Verifies duplicate request IDs across attempts are detected and recorded."""
    attempts = [
        {
            "run_id": "test-run",
            "phase": "MEASUREMENT",
            "attempt_index": 0,
            "request_id": "shared-request-id-001",
            "prompt_id": "prompt-main7b-train-retrieval-64-v0",
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 64,
            "output_tokens_max": 32,
        },
        {
            "run_id": "test-run",
            "phase": "MEASUREMENT",
            "attempt_index": 1,
            "request_id": "shared-request-id-001",  # Duplicate request_id
            "prompt_id": "prompt-main7b-train-retrieval-64-v0",
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 64,
            "output_tokens_max": 32,
        },
    ]
    result = audit_lineage(minimal_synthetic_bank, attempts)
    assert result.is_lineage_valid is False
    assert "shared-request-id-001" in result.duplicate_request_ids


def test_lineage_duplicate_run_phase_attempt_tuple_flagged(
    minimal_synthetic_bank: list[dict[str, Any]],
) -> None:
    """Verifies duplicate (run_id, phase, attempt_index) coordinates are flagged."""
    attempts = [
        {
            "run_id": "test-run-dup-coord",
            "phase": "MEASUREMENT",
            "attempt_index": 0,
            "request_id": "req-001",
            "prompt_id": "prompt-main7b-train-retrieval-64-v0",
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 64,
            "output_tokens_max": 32,
        },
        {
            "run_id": "test-run-dup-coord",
            "phase": "MEASUREMENT",
            "attempt_index": 0,  # Duplicate attempt_index
            "request_id": "req-002",
            "prompt_id": "prompt-main7b-train-retrieval-64-v0",
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 64,
            "output_tokens_max": 32,
        },
    ]
    result = audit_lineage(minimal_synthetic_bank, attempts)
    assert result.is_lineage_valid is False
    assert ("test-run-dup-coord", "MEASUREMENT", 0) in result.duplicate_attempt_coordinates


def test_lineage_distinct_phases_same_attempt_index_allowed(
    minimal_synthetic_bank: list[dict[str, Any]],
) -> None:
    """Verifies identical attempt_index across distinct phases (WARMUP vs MEASUREMENT) is valid."""
    attempts = [
        {
            "run_id": "test-run-phases",
            "phase": "WARMUP",
            "attempt_index": 0,
            "request_id": "req-warmup-000",
            "prompt_id": "prompt-main7b-train-retrieval-64-v0",
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 64,
            "output_tokens_max": 32,
        },
        {
            "run_id": "test-run-phases",
            "phase": "MEASUREMENT",
            "attempt_index": 0,
            "request_id": "req-measurement-000",
            "prompt_id": "prompt-main7b-train-retrieval-64-v0",
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 64,
            "output_tokens_max": 32,
        },
    ]
    result = audit_lineage(minimal_synthetic_bank, attempts)
    assert result.is_lineage_valid is True
    assert result.duplicate_request_ids == []
    assert result.duplicate_attempt_coordinates == []


# ==============================================================================
# Category 6: Dual-Cap Envelope Cases
# ==============================================================================


def test_lineage_dual_cap_equal_caps_valid(
    minimal_synthetic_bank: list[dict[str, Any]],
) -> None:
    """Verifies attempt cap exactly matching bank cap is valid."""
    attempts = [
        {
            "run_id": "test-run",
            "phase": "MEASUREMENT",
            "attempt_index": 0,
            "request_id": "req-equal-cap",
            "prompt_id": "prompt-main7b-train-retrieval-256-v0",  # bank cap is 128
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 256,
            "output_tokens_max": 128,  # equal cap
        }
    ]
    result = audit_lineage(minimal_synthetic_bank, attempts)
    assert result.is_lineage_valid is True
    assert result.dual_cap_violations == []
    assert result.dual_cap_matches == 1
    assert result.dual_cap_envelopes == 0


def test_lineage_dual_cap_bank_exceeds_attempt_valid_envelope_ceiling(
    minimal_synthetic_bank: list[dict[str, Any]],
) -> None:
    """Verifies bank cap exceeding attempt cap is accepted as valid envelope ceiling."""
    attempts = [
        {
            "run_id": "test-run",
            "phase": "MEASUREMENT",
            "attempt_index": 0,
            "request_id": "req-envelope-cap",
            "prompt_id": "prompt-main7b-train-retrieval-64-v0",  # bank cap is 1024
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 64,
            "output_tokens_max": 32,  # 32 < 1024 -> Valid envelope ceiling
        }
    ]
    result = audit_lineage(minimal_synthetic_bank, attempts)
    assert result.is_lineage_valid is True
    assert result.dual_cap_violations == []
    assert result.dual_cap_envelopes == 1
    assert result.dual_cap_matches == 0


def test_lineage_dual_cap_attempt_exceeds_bank_flagged_violation(
    minimal_synthetic_bank: list[dict[str, Any]],
) -> None:
    """Verifies attempt exceeding bank cap is recorded as violation."""
    attempts = [
        {
            "run_id": "test-run",
            "phase": "MEASUREMENT",
            "attempt_index": 0,
            "request_id": "req-cap-violation",
            "prompt_id": "prompt-main7b-train-retrieval-64-v0",  # bank cap is 1024
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 64,
            "output_tokens_max": 2048,  # 2048 > 1024 -> Violation!
        }
    ]
    result = audit_lineage(minimal_synthetic_bank, attempts)
    assert result.is_lineage_valid is False
    assert len(result.dual_cap_violations) == 1
    v = result.dual_cap_violations[0]
    assert v["request_id"] == "req-cap-violation"
    assert v["attempt_output_tokens_max"] == 2048
    assert v["bank_output_tokens_max"] == 1024


def test_lineage_dual_cap_prompt_reuse_across_cells(
    minimal_synthetic_bank: list[dict[str, Any]],
) -> None:
    """Verifies single prompt reused across multiple cells with different attempt caps is valid."""
    attempts = [
        # Cell P02 with attempt cap 32
        {
            "run_id": "run-cell-P02",
            "phase": "MEASUREMENT",
            "attempt_index": 0,
            "request_id": "req-P02-000",
            "prompt_id": "prompt-main7b-train-retrieval-64-v0",  # bank cap 1024
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 64,
            "output_tokens_max": 32,
        },
        # Cell P06 with attempt cap 1024
        {
            "run_id": "run-cell-P06",
            "phase": "MEASUREMENT",
            "attempt_index": 0,
            "request_id": "req-P06-000",
            "prompt_id": "prompt-main7b-train-retrieval-64-v0",  # same prompt
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 64,
            "output_tokens_max": 1024,
        },
        # Cell RHO040 with attempt cap 32
        {
            "run_id": "run-cell-RHO040",
            "phase": "MEASUREMENT",
            "attempt_index": 0,
            "request_id": "req-RHO040-000",
            "prompt_id": "prompt-main7b-train-retrieval-64-v0",  # same prompt
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 64,
            "output_tokens_max": 32,
        },
    ]
    result = audit_lineage(minimal_synthetic_bank, attempts)
    assert result.is_lineage_valid is True
    assert result.dual_cap_violations == []
    assert result.dual_cap_matches == 1
    assert result.dual_cap_envelopes == 2


@pytest.mark.parametrize(
    ("bank_cap", "attempt_cap", "expected_valid"),
    [
        (1024, 32, True),
        (1024, 1024, True),
        (256, 128, True),
        (512, 512, True),
        (128, 256, False),
        (16, 32, False),
        (512, 1024, False),
    ],
)
def test_lineage_dual_cap_matrix_parameterized(
    bank_cap: int,
    attempt_cap: int,
    expected_valid: bool,
) -> None:
    """Parameterized test verifying all valid and invalid cap pairs."""
    bank = [
        {
            "prompt_id": "test-prompt-cap",
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "expected_input_tokens": 64,
            "output_tokens_max": bank_cap,
            "variant_index": 0,
        }
    ]
    attempts = [
        {
            "run_id": "test-run",
            "phase": "MEASUREMENT",
            "attempt_index": 0,
            "request_id": "req-001",
            "prompt_id": "test-prompt-cap",
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 64,
            "output_tokens_max": attempt_cap,
        }
    ]
    result = audit_lineage(bank, attempts)
    assert result.is_lineage_valid is expected_valid
    if expected_valid:
        assert len(result.dual_cap_violations) == 0
    else:
        assert len(result.dual_cap_violations) == 1


def test_audit_pilot_lineage_convenience_alias(
    synthetic_lineage_bundle: tuple[Path, Path],
) -> None:
    """Verifies audit_pilot_lineage executes correctly as convenience runner."""
    bundle_dir, campaign_path = synthetic_lineage_bundle
    bundle = read_v2_assets(bundle_dir)
    result = audit_pilot_lineage(bundle.prompt_bank, campaign_path, bundle)
    assert result.is_lineage_valid is True
    assert result.total_attempts_checked > 0


def test_active_v2_pilot_schedule_lineage_reconciliation(
    real_asset_bundle: V2AssetBundle,
    real_pilot_config_path: Path,
) -> None:
    """Verifies active v2-pilot schedule expands to 30 runs / 13,530 attempts / 288 prompts at L={64, 256, 1024, 4096}."""
    from analysis.datasets.v2_cardinality import audit_campaign_schedule_lineage

    sched = audit_campaign_schedule_lineage(real_asset_bundle.prompt_bank, real_pilot_config_path)
    assert sched is not None
    assert sched.campaign_id == "nvidia-campaign-v2-pilot"
    assert sched.total_runs == 30
    assert sched.total_streams == 60
    assert sched.measurement_attempts == 6930
    assert sched.warmup_attempts == 6600
    assert sched.total_attempts == 13530
    assert sched.planned_attempt_slots == 13530
    assert sched.measurement_attempt_budget == 6930
    assert sched.warmup_attempt_ceiling == 6600
    assert sched.target_post_trim_completions == 6300
    assert sched.ordinary_runs_count == 29
    assert sched.tail_runs_count == 1
    assert sched.ordinary_completion_target == 200
    assert sched.tail_completion_target == 500
    assert sched.closed_loop_runs_count == 24
    assert sched.open_loop_runs_count == 6
    assert sched.closed_loop_attempt_slots == 10560
    assert sched.open_loop_unit_rate_skeleton_slots == 2970
    assert sched.closed_loop_measurement_slots == 5280
    assert sched.closed_loop_warmup_slots == 5280
    assert sched.open_loop_measurement_slots == 1650
    assert sched.open_loop_warmup_slots == 1320
    assert sched.observed_executed_requests == 0
    assert sched.exercised_prompts_count == 288
    assert sched.exercised_measurement_prompts_count == 192
    assert sched.exercised_warmup_prompts_count == 96
    assert sched.exercised_models == ("main7b",)
    assert set(sched.exercised_splits) == {"TRAIN", "SELECTION", "WARMUP"}
    assert sched.exercised_input_tokens == (64, 256, 1024, 4096)
    assert sched.exercised_length_pairs == ((64, 32), (256, 128), (1024, 256), (4096, 512))
    assert sched.lineage.is_lineage_valid is True
    assert sched.lineage.dual_cap_matches == 11048
    assert sched.lineage.dual_cap_envelopes == 2482
    assert sched.lineage.dual_cap_violations == []


def test_active_v2_main_schedule_lineage_reconciliation(
    real_asset_bundle: V2AssetBundle,
    real_pilot_config_path: Path,
) -> None:
    """Verifies full v2-main schedule expands to 186 runs / 623,040 attempts / 744 prompts with 100% resolution."""
    from analysis.datasets.v2_cardinality import audit_campaign_schedule_lineage

    v2_main_path = ROOT / "configs" / "nvidia-campaign-v2-main.toml"
    if not v2_main_path.is_file():
        pytest.skip(f"v2-main config not found at {v2_main_path}")
    sched = audit_campaign_schedule_lineage(real_asset_bundle.prompt_bank, v2_main_path)
    assert sched is not None
    assert sched.campaign_id == "nvidia-campaign-v2-main"
    assert sched.total_runs == 186
    assert sched.total_streams == 372
    assert sched.measurement_attempts == 541200
    assert sched.warmup_attempts == 81840
    assert sched.total_attempts == 623040
    assert sched.planned_attempt_slots == 623040
    assert sched.measurement_attempt_budget == 541200
    assert sched.warmup_attempt_ceiling == 81840
    assert sched.target_post_trim_completions == 492000
    assert sched.ordinary_runs_count == 171
    assert sched.tail_runs_count == 15
    assert sched.ordinary_completion_target == 2000
    assert sched.tail_completion_target == 10000
    assert sched.closed_loop_runs_count == 144
    assert sched.open_loop_runs_count == 42
    assert sched.closed_loop_attempt_slots == 380160
    assert sched.open_loop_unit_rate_skeleton_slots == 242880
    assert sched.closed_loop_measurement_slots == 316800
    assert sched.closed_loop_warmup_slots == 63360
    assert sched.open_loop_measurement_slots == 224400
    assert sched.open_loop_warmup_slots == 18480
    assert sched.observed_executed_requests == 0
    assert sched.exercised_prompts_count == 744
    assert sched.exercised_measurement_prompts_count == 480
    assert sched.exercised_warmup_prompts_count == 264
    assert set(sched.exercised_models) == {"main7b", "external3b"}
    assert set(sched.exercised_splits) == {"TRAIN", "SELECTION", "FINAL", "WARMUP"}
    assert sched.exercised_input_tokens == (32, 64, 128, 256, 1024, 2048, 4096)
    assert sched.lineage.is_lineage_valid is True
    assert sched.lineage.dual_cap_matches == 536228
    assert sched.lineage.dual_cap_envelopes == 86812
    assert sched.lineage.dual_cap_violations == []

    # Also verify retained v1 pre-materialized inventory slot counts and dynamically parsed completion targets
    v1_lin = audit_pilot_lineage(real_asset_bundle.prompt_bank, real_pilot_config_path, real_asset_bundle)
    assert v1_lin.campaign_id == "nvidia-campaign-v1"
    assert v1_lin.total_runs == 132
    assert v1_lin.closed_loop_runs_count == 96
    assert v1_lin.open_loop_runs_count == 36
    assert v1_lin.target_post_trim_completions == 336000
    assert v1_lin.ordinary_runs_count == 123
    assert v1_lin.tail_runs_count == 9
    assert v1_lin.ordinary_completion_target == 2000
    assert v1_lin.tail_completion_target == 10000
    assert v1_lin.planned_attempt_slots == 427680
    assert v1_lin.measurement_attempt_budget == 369600
    assert v1_lin.warmup_attempt_ceiling == 58080
    assert v1_lin.closed_loop_attempt_slots == 253440
    assert v1_lin.open_loop_unit_rate_skeleton_slots == 174240
    assert v1_lin.closed_loop_measurement_slots == 211200
    assert v1_lin.closed_loop_warmup_slots == 42240
    assert v1_lin.open_loop_measurement_slots == 158400
    assert v1_lin.open_loop_warmup_slots == 15840
    assert v1_lin.observed_executed_requests == 0


def test_audit_lineage_campaign_run_model_mapping_catches_mismatch() -> None:
    """Regression test: audit_lineage must resolve run_id->model_id from campaign when run_id has no model substring."""
    prompts = [
        {
            "prompt_id": "main7b-train-retrieval-v00-lin-64",
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "expected_input_tokens": 64,
            "output_tokens_max": 32,
            "variant_id": "train-synthetic_retrieval-amber-v00",
        }
    ]
    attempts = [
        {
            "request_id": "req-0001",
            "run_id": "custom-run-without-model-substring",
            "phase": "MEASUREMENT",
            "attempt_index": 0,
            "prompt_id": "main7b-train-retrieval-v00-lin-64",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "input_tokens": 64,
            "output_tokens_max": 32,
        }
    ]
    res = audit_lineage(
        prompts,
        attempts,
        campaign={"run_models": {"custom-run-without-model-substring": "external3b"}},
    )
    assert res.is_lineage_valid is False
    assert len(res.identity_mismatches) == 1
    assert res.identity_mismatches[0]["field"] == "model_id"
    assert res.identity_mismatches[0]["attempt_value"] == "external3b"
    assert res.identity_mismatches[0]["bank_value"] == "main7b"

    # Tampered variant_id on attempt must also be caught
    bad_variant_attempt = dict(attempts[0], model_id="main7b", variant_id="tampered-variant-id")
    res_var = audit_lineage(prompts, [bad_variant_attempt])
    assert res_var.is_lineage_valid is False
    assert any(m["field"] == "variant_id" for m in res_var.identity_mismatches)


def test_audit_campaign_schedule_lineage_fails_closed_on_tampered_1344_bank(
    real_asset_bundle: V2AssetBundle,
    real_pilot_config_path: Path,
) -> None:
    """Regression test for Bug 3: when _validate_prompt_rows fails on a 1,344-row bank,
    audit_campaign_schedule_lineage must return a failing result (is_lineage_valid=False), not None.
    """
    from analysis.datasets.v2_cardinality import audit_campaign_schedule_lineage

    v2_main_path = real_pilot_config_path.parent / "nvidia-campaign-v2-main.toml"
    tampered_prompts = [dict(p) for p in real_asset_bundle.prompt_bank]
    tampered_prompts[0]["template_identity"] = "tampered-identity"

    for cfg_path in (v2_main_path, real_pilot_config_path):
        sched = audit_campaign_schedule_lineage(tampered_prompts, cfg_path)
        assert sched is not None
        assert sched.lineage.is_lineage_valid is False
        assert len(sched.lineage.identity_mismatches) == 1


def test_audit_campaign_schedule_lineage_fails_closed_on_corrupt_or_incomplete_campaign_and_bank(
    real_asset_bundle: V2AssetBundle,
    real_pilot_config_path: Path,
    tmp_path: Path,
) -> None:
    """Regression test for P1 fail-closed campaign validation:
    audit_campaign_schedule_lineage must NEVER return None on missing, malformed, schema-invalid
    campaign TOMLs or incomplete prompt banks; it must return is_lineage_valid=False with error details.
    """
    from analysis.datasets.v2_cardinality import audit_campaign_schedule_lineage

    # 1. Missing campaign file
    missing_path = tmp_path / "nonexistent-campaign.toml"
    res_missing = audit_campaign_schedule_lineage(real_asset_bundle.prompt_bank, missing_path)
    assert res_missing is not None
    assert res_missing.lineage.is_lineage_valid is False
    assert len(res_missing.lineage.identity_mismatches) == 1
    assert "error" in res_missing.lineage.identity_mismatches[0]

    # 2. Syntax-corrupted TOML file
    syntax_err_path = tmp_path / "syntax-error.toml"
    syntax_err_path.write_text("campaign_id = [unclosed_array\n", encoding="utf-8")
    res_syntax = audit_campaign_schedule_lineage(real_asset_bundle.prompt_bank, syntax_err_path)
    assert res_syntax is not None
    assert res_syntax.lineage.is_lineage_valid is False
    assert len(res_syntax.lineage.identity_mismatches) == 1
    assert "error" in res_syntax.lineage.identity_mismatches[0]

    # 3. TOML missing required sections (hardware, serving, cells, etc.)
    incomplete_toml_path = tmp_path / "incomplete-campaign.toml"
    incomplete_toml_path.write_text(
        'campaign_id = "nvidia-campaign-v2-pilot"\nschema_version = "1.1.0"\nseeds = [11, 47]\n',
        encoding="utf-8",
    )
    res_incomplete = audit_campaign_schedule_lineage(real_asset_bundle.prompt_bank, incomplete_toml_path)
    assert res_incomplete is not None
    assert res_incomplete.lineage.is_lineage_valid is False
    assert len(res_incomplete.lineage.identity_mismatches) == 1
    assert "missing fields" in res_incomplete.lineage.identity_mismatches[0]["error"]

    # 4. Incomplete prompt bank (< 1,344 rows) missing required prompts for valid campaign
    truncated_bank = list(real_asset_bundle.prompt_bank[:10])
    res_truncated_bank = audit_campaign_schedule_lineage(truncated_bank, real_pilot_config_path)
    assert res_truncated_bank is not None
    assert res_truncated_bank.lineage.is_lineage_valid is False
    assert len(res_truncated_bank.lineage.identity_mismatches) == 1
    assert "error" in res_truncated_bank.lineage.identity_mismatches[0]


def test_unexercised_prompt_record_slots_and_dict_serialization() -> None:
    """Verifies Python 3.12 slots=True compatibility, dict mapping, and JSON serializability for UnexercisedPromptRecord."""
    rec = UnexercisedPromptRecord(
        prompt_id="test-p1",
        model_id="main7b",
        split="TRAIN",
        task_class="TEXT_CONTINUATION",
        expected_input_tokens=1024,
        variant_index=3,
        reasons=("UNEXERCISED_MODEL", "UNEXERCISED_SPLIT"),
    )
    # 1. Verify slots=True mechanism
    assert hasattr(rec, "__slots__")
    assert "__dict__" not in dir(rec)

    # 2. Verify _DictAccessMixin mapping protocol
    assert rec["prompt_id"] == "test-p1"
    assert rec["expected_input_tokens"] == 1024
    assert "variant_index" in rec
    assert rec.get("model_id") == "main7b"
    assert rec.get("nonexistent_key", "default_val") == "default_val"
    with pytest.raises(KeyError):
        _ = rec["nonexistent_key"]

    # 3. Verify .to_dict() executes without super() MRO TypeError under Python 3.12
    d = rec.to_dict()
    assert isinstance(d, dict)
    assert d["prompt_id"] == "test-p1"
    assert d["model_id"] == "main7b"
    assert d["split"] == "TRAIN"
    assert d["task_class"] == "TEXT_CONTINUATION"
    assert d["expected_input_tokens"] == 1024
    assert d["variant_index"] == 3
    # Verify reasons was converted to list
    assert d["reasons"] == ["UNEXERCISED_MODEL", "UNEXERCISED_SPLIT"]
    assert isinstance(d["reasons"], list)

    # 4. Verify JSON serializability
    serialized = json.dumps(d)
    roundtrip = json.loads(serialized)
    assert roundtrip == d

    # 5. Verify immutability (frozen=True)
    with pytest.raises(FrozenInstanceError):
        rec.prompt_id = "mutated"  # type: ignore[misc]


