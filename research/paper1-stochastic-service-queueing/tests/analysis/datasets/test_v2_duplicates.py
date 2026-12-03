"""Comprehensive test suite for analysis.datasets.v2_duplicates.

Verifies:
1. Exact identical duplicate detection (within same split vs across splits vs cross-model).
2. Cross-split duplicate failure injection (TRAIN vs SELECTION, TRAIN vs FINAL, etc.).
3. 5-gram Jaccard sensitivity tests:
   - Pairs with similarity < 0.75 (0.70)
   - Pairs with similarity in band 0.75 (0.76)
   - Pairs with similarity in band 0.85 (0.86)
   - Pairs with similarity in band 0.90 (0.92)
   - Pairs with similarity == 1.0 (exact duplicate)
4. Classification validation:
   - SYNTHETIC_TEMPLATE_DESIGN_LIMITATION (does not fail is_duplicate_clean)
   - INTEGRITY_DEFECT (cross-split, cross-task, duplicate prompt within model, fails is_duplicate_clean)
5. Edge cases:
   - Short strings (< 5 characters) and empty strings
   - Single prompt bank and empty prompt bank
6. Case sensitivity, Unicode normalization (NFC/NFD), and multi-byte UTF-8 handling.
7. Hash verification and mismatch detection.
8. Real asset integration tests against release-assets-v1/workloads/prompt-bank.json:
   - 1,344 total prompts
   - 672 unique UTF-8 texts
   - 672 unique SHA-256 hashes globally
   - 672 unique hashes per model (main7b, external3b)
   - Exactly 672 cross-model shared prompts
   - 0 cross-split duplicates
   - Exactly 1,440 template pairs at threshold 0.75 (and 0.85, 0.90)
   - All 1,440 pairs classified as SYNTHETIC_TEMPLATE_DESIGN_LIMITATION
   - 96 balanced content groups
   - Overall is_duplicate_clean == True
   - Execution time under 2.0 seconds
"""

from __future__ import annotations

import copy
import hashlib
import json
import time
import unicodedata
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any

import pytest

from analysis.datasets.v2_duplicates import (
    ContentGroupSummary,
    CrossSplitDuplicateRecord,
    DuplicateAuditResult,
    HashMismatchRecord,
    JaccardPairRecord,
    WithinModelDuplicateRecord,
    audit_duplicates,
    classify_similarity_pair,
    compute_jaccard_similarity,
    compute_prompt_hash,
    extract_character_5grams,
    extract_prompt_text,
    get_threshold_band,
    scan_jaccard_similarity,
)
from analysis.datasets.v2_loader import V2AssetBundle, read_v2_assets

ROOT = Path(__file__).resolve().parents[3]
REAL_ASSET_ROOT = ROOT / "environment" / "nvidia" / "release-assets-v1"


# ==============================================================================
# Fixtures
# ==============================================================================


@pytest.fixture(scope="session")
def real_asset_root() -> Path:
    """Provides path to real frozen assets; skips test if directory is absent."""
    if not REAL_ASSET_ROOT.is_dir():
        pytest.skip(f"Real asset root not found at {REAL_ASSET_ROOT}")
    return REAL_ASSET_ROOT


@pytest.fixture(scope="session")
def real_asset_bundle(real_asset_root: Path) -> V2AssetBundle:
    """Cached real asset bundle loaded via strict v2_loader."""
    return read_v2_assets(real_asset_root)


@pytest.fixture(scope="session")
def real_prompt_bank(real_asset_bundle: V2AssetBundle) -> list[dict[str, Any]]:
    """Cached real prompt bank containing 1,344 rows."""
    return list(real_asset_bundle.prompt_bank)


@pytest.fixture
def synthetic_minimal_bank() -> list[dict[str, Any]]:
    """Clean minimal prompt bank covering 4 splits and 2 models."""
    def make_prompt(
        prompt_id: str,
        model_id: str,
        split: str,
        task_class: str,
        target: int,
        variant_index: int,
        text: str,
    ) -> dict[str, Any]:
        return {
            "prompt_id": prompt_id,
            "model_id": model_id,
            "split": split,
            "task_class": task_class,
            "expected_input_tokens": target,
            "output_tokens_max": 1024,
            "variant_index": variant_index,
            "variant_id": f"{split.lower()}-{task_class.lower()}-var-v{variant_index:02d}",
            "prompt_group_id": f"{split.lower()}-{task_class.lower()}-grp-v1",
            "template_identity": f"id-{variant_index}",
            "content_repetitions": target // 32,
            "content_unit": " token",
            "max_content_repetitions": 8192,
            "messages": [{"role": "user", "content": text}],
            "prompt_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        }

    return [
        # TRAIN split - main7b - two targets with template sharing
        make_prompt(
            "p-train-64-m7b", "main7b", "TRAIN", "SYNTHETIC_RETRIEVAL", 64, 0,
            "Prefix:amber token token token token token token token"
        ),
        make_prompt(
            "p-train-128-m7b", "main7b", "TRAIN", "SYNTHETIC_RETRIEVAL", 128, 0,
            "Prefix:amber token token token token token token token token token token token"
        ),
        # TRAIN split - external3b - cross-model shared identical prompt
        make_prompt(
            "p-train-64-ext3b", "external3b", "TRAIN", "SYNTHETIC_RETRIEVAL", 64, 0,
            "Prefix:amber token token token token token token token"
        ),
        # SELECTION split - distinct template
        make_prompt(
            "p-sel-64-m7b", "main7b", "SELECTION", "SYNTHETIC_RETRIEVAL", 64, 0,
            "Prefix:iris unique selection content distinct token"
        ),
        # FINAL split - distinct template
        make_prompt(
            "p-final-64-m7b", "main7b", "FINAL", "SYNTHETIC_RETRIEVAL", 64, 0,
            "Prefix:rain unique final evaluation content stream"
        ),
        # WARMUP split - distinct template
        make_prompt(
            "p-warmup-64-m7b", "main7b", "WARMUP", "SYNTHETIC_RETRIEVAL", 64, 0,
            "Prefix:brook unique warmup calibration sequence"
        ),
    ]


@pytest.fixture
def synthetic_calibrated_pairs() -> dict[str, tuple[str, str, float]]:
    """Pairs of strings calibrated to exact/known Jaccard 5-gram values."""
    s_base = "abcdefghijklmnopqrstuvwxyz0123456789"
    s_70 = "abcdtestefghijklmnopqrstuvwxyz0123456789"
    s_76 = "abcxyzdefghijklmnopqrstuvwxyz0123456789"
    s_86 = "axyzbcdefghijklmnopqrstuvwxyz0123456789"
    s_92_a = "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    s_92_b = "ab!cdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    s_100 = "The quick brown fox jumps over the lazy dog"

    return {
        "below_75": (s_base, s_70, 0.70),
        "band_75": (s_base, s_76, 0.763158),
        "band_85": (s_base, s_86, 0.861111),
        "band_90": (s_92_a, s_92_b, 0.918033),
        "exact_100": (s_100, s_100, 1.0),
    }


# ==============================================================================
# Category 1: Helper Functions Unit Tests (Text Extraction, Hashing, 5-Grams, Jaccard)
# ==============================================================================


def test_extract_prompt_text_from_messages() -> None:
    """Verifies text extraction from canonical messages array."""
    record = {
        "messages": [{"role": "user", "content": "Hello World"}],
        "prompt_id": "p01",
    }
    assert extract_prompt_text(record) == "Hello World"


def test_extract_prompt_text_fallbacks() -> None:
    """Verifies fallback extraction from top-level 'text' or 'prompt' keys."""
    assert extract_prompt_text({"text": "Direct text", "prompt_id": "p02"}) == "Direct text"
    assert extract_prompt_text({"prompt": "Direct prompt", "prompt_id": "p03"}) == "Direct prompt"


def test_extract_prompt_text_invalid_records() -> None:
    """Verifies ValueError raised when text cannot be extracted or is non-string."""
    with pytest.raises(ValueError, match="unable to extract prompt text"):
        extract_prompt_text({"prompt_id": "empty"})

    with pytest.raises(ValueError, match="unable to extract prompt text"):
        extract_prompt_text({"messages": []})

    with pytest.raises(ValueError, match="messages content must be str"):
        extract_prompt_text({"messages": [{"role": "user", "content": 12345}]})


def test_compute_prompt_hash() -> None:
    """Verifies SHA-256 hash computation over UTF-8 encoded text."""
    text = "Fact:amber fact fact fact"
    expected = hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert compute_prompt_hash(text) == expected
    assert len(compute_prompt_hash(text)) == 64


def test_extract_character_5grams_standard_and_overlap() -> None:
    """Verifies extraction of contiguous 5-character sliding windows."""
    text = "abcdefgh"
    grams = extract_character_5grams(text)
    # 5-grams: 'abcde', 'bcdef', 'cdefg', 'defgh' -> 4 grams
    assert grams == {"abcde", "bcdef", "cdefg", "defgh"}
    assert len(grams) == len(text) - 4


def test_extract_character_5grams_short_strings() -> None:
    """Verifies strings under 5 characters return empty set."""
    assert extract_character_5grams("") == set()
    assert extract_character_5grams("a") == set()
    assert extract_character_5grams("abcd") == set()
    assert extract_character_5grams("1234") == set()


def test_compute_jaccard_similarity_mathematical_properties() -> None:
    """Verifies mathematical properties: identity, disjointness, commutativity."""
    g1 = {"abcde", "bcdef", "cdefg"}
    g2 = {"cdefg", "defgh", "efghi"}
    # inter = 1, union = 5 -> 1/5 = 0.2
    assert pytest.approx(compute_jaccard_similarity(g1, g2)) == 0.2
    assert compute_jaccard_similarity(g1, g2) == compute_jaccard_similarity(g2, g1)
    assert compute_jaccard_similarity(g1, g1) == 1.0
    assert compute_jaccard_similarity(g1, {"vwxyz"}) == 0.0


def test_compute_jaccard_similarity_empty_sets() -> None:
    """Verifies robust handling of empty sets without ZeroDivisionError."""
    # Both empty with matching text -> 1.0
    assert compute_jaccard_similarity(set(), set(), text_a="abc", text_b="abc") == 1.0
    # Both empty with differing text -> 0.0
    assert compute_jaccard_similarity(set(), set(), text_a="abc", text_b="xyz") == 0.0
    # One empty, one non-empty -> 0.0
    assert compute_jaccard_similarity(set(), {"hello"}, text_a="abc", text_b="hello world") == 0.0


def test_get_threshold_band_mapping() -> None:
    """Verifies get_threshold_band maps similarity floats to proper sensitivity band tags."""
    assert get_threshold_band(0.95) == "0.90"
    assert get_threshold_band(0.90) == "0.90"
    assert get_threshold_band(0.88) == "0.85"
    assert get_threshold_band(0.85) == "0.85"
    assert get_threshold_band(0.79) == "0.75"
    assert get_threshold_band(0.75) == "0.75"
    assert get_threshold_band(0.50) == "0.75"


# ==============================================================================
# Category 2: 5-Gram Jaccard Sensitivity Bands Tests
# ==============================================================================


def test_jaccard_sensitivity_below_075(synthetic_calibrated_pairs: dict[str, tuple[str, str, float]]) -> None:
    """Verifies pairs with similarity below 0.75 are not flagged at threshold 0.75."""
    s1, s2, sim = synthetic_calibrated_pairs["below_75"]
    assert sim < 0.75

    p1 = {"prompt_id": "p1", "model_id": "main7b", "split": "TRAIN", "task_class": "T1", "messages": [{"role": "user", "content": s1}]}
    p2 = {"prompt_id": "p2", "model_id": "main7b", "split": "TRAIN", "task_class": "T1", "messages": [{"role": "user", "content": s2}]}

    pairs, thresh_counts, band_counts = scan_jaccard_similarity([p1, p2], min_threshold=0.75)
    assert len(pairs) == 0
    assert thresh_counts["0.75"] == 0
    assert thresh_counts["0.85"] == 0
    assert thresh_counts["0.90"] == 0
    assert band_counts["0.75"] == 0


def test_jaccard_sensitivity_band_075(synthetic_calibrated_pairs: dict[str, tuple[str, str, float]]) -> None:
    """Verifies pair with similarity 0.76 is captured in threshold 0.75 and band '0.75'."""
    s1, s2, sim = synthetic_calibrated_pairs["band_75"]
    assert 0.75 <= sim < 0.85

    p1 = {"prompt_id": "p1", "model_id": "main7b", "split": "TRAIN", "task_class": "T1", "expected_input_tokens": 64, "messages": [{"role": "user", "content": s1}]}
    p2 = {"prompt_id": "p2", "model_id": "main7b", "split": "TRAIN", "task_class": "T1", "expected_input_tokens": 128, "messages": [{"role": "user", "content": s2}]}

    pairs, thresh_counts, band_counts = scan_jaccard_similarity([p1, p2], min_threshold=0.75)
    assert len(pairs) == 1
    assert pairs[0].threshold_band == "0.75"
    assert thresh_counts["0.75"] == 1
    assert thresh_counts["0.85"] == 0
    assert thresh_counts["0.90"] == 0
    assert band_counts["0.75"] == 1


def test_jaccard_sensitivity_band_085(synthetic_calibrated_pairs: dict[str, tuple[str, str, float]]) -> None:
    """Verifies pair with similarity 0.86 is captured in thresholds 0.75 and 0.85, and band '0.85'."""
    s1, s2, sim = synthetic_calibrated_pairs["band_85"]
    assert 0.85 <= sim < 0.90

    p1 = {"prompt_id": "p1", "model_id": "main7b", "split": "TRAIN", "task_class": "T1", "expected_input_tokens": 64, "messages": [{"role": "user", "content": s1}]}
    p2 = {"prompt_id": "p2", "model_id": "main7b", "split": "TRAIN", "task_class": "T1", "expected_input_tokens": 128, "messages": [{"role": "user", "content": s2}]}

    pairs, thresh_counts, band_counts = scan_jaccard_similarity([p1, p2], min_threshold=0.75)
    assert len(pairs) == 1
    assert pairs[0].threshold_band == "0.85"
    assert thresh_counts["0.75"] == 1
    assert thresh_counts["0.85"] == 1
    assert thresh_counts["0.90"] == 0
    assert band_counts["0.85"] == 1


def test_jaccard_sensitivity_band_090(synthetic_calibrated_pairs: dict[str, tuple[str, str, float]]) -> None:
    """Verifies pair with similarity 0.92 is captured in all thresholds (0.75, 0.85, 0.90), and band '0.90'."""
    s1, s2, sim = synthetic_calibrated_pairs["band_90"]
    assert 0.90 <= sim < 1.0

    p1 = {"prompt_id": "p1", "model_id": "main7b", "split": "TRAIN", "task_class": "T1", "expected_input_tokens": 64, "messages": [{"role": "user", "content": s1}]}
    p2 = {"prompt_id": "p2", "model_id": "main7b", "split": "TRAIN", "task_class": "T1", "expected_input_tokens": 128, "messages": [{"role": "user", "content": s2}]}

    pairs, thresh_counts, band_counts = scan_jaccard_similarity([p1, p2], min_threshold=0.75)
    assert len(pairs) == 1
    assert pairs[0].threshold_band == "0.90"
    assert thresh_counts["0.75"] == 1
    assert thresh_counts["0.85"] == 1
    assert thresh_counts["0.90"] == 1
    assert band_counts["0.90"] == 1


def test_jaccard_sensitivity_exact_duplicate_100(synthetic_calibrated_pairs: dict[str, tuple[str, str, float]]) -> None:
    """Verifies exact duplicate pair (1.0) is captured in band '0.90'."""
    s1, s2, sim = synthetic_calibrated_pairs["exact_100"]
    assert sim == 1.0

    p1 = {"prompt_id": "p1", "model_id": "main7b", "split": "TRAIN", "task_class": "T1", "expected_input_tokens": 64, "messages": [{"role": "user", "content": s1}]}
    p2 = {"prompt_id": "p2", "model_id": "main7b", "split": "TRAIN", "task_class": "T1", "expected_input_tokens": 128, "messages": [{"role": "user", "content": s2}]}

    pairs, thresh_counts, band_counts = scan_jaccard_similarity([p1, p2], min_threshold=0.75)
    assert len(pairs) == 1
    assert pairs[0].threshold_band == "0.90"
    assert pairs[0].jaccard_5gram == 1.0
    assert thresh_counts["0.75"] == 1
    assert thresh_counts["0.85"] == 1
    assert thresh_counts["0.90"] == 1
    assert band_counts["0.90"] == 1


def test_jaccard_sensitivity_comprehensive_matrix() -> None:
    """Verifies combined cumulative threshold counts and disjoint band counts."""
    s_base = "abcdefghijklmnopqrstuvwxyz0123456789"
    s_70 = "abcdtestefghijklmnopqrstuvwxyz0123456789"
    s_76 = "abcxyzdefghijklmnopqrstuvwxyz0123456789"
    s_86 = "axyzbcdefghijklmnopqrstuvwxyz0123456789"
    s_92_a = "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    s_92_b = "ab!cdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

    prompts = [
        {"prompt_id": "p_base", "model_id": "m1", "split": "S1", "task_class": "T1", "expected_input_tokens": 10, "messages": [{"role": "user", "content": s_base}]},
        {"prompt_id": "p_70", "model_id": "m1", "split": "S1", "task_class": "T1", "expected_input_tokens": 20, "messages": [{"role": "user", "content": s_70}]},
        {"prompt_id": "p_76", "model_id": "m1", "split": "S1", "task_class": "T1", "expected_input_tokens": 30, "messages": [{"role": "user", "content": s_76}]},
        {"prompt_id": "p_86", "model_id": "m1", "split": "S1", "task_class": "T1", "expected_input_tokens": 40, "messages": [{"role": "user", "content": s_86}]},
        {"prompt_id": "p_92_a", "model_id": "m1", "split": "S1", "task_class": "T1", "expected_input_tokens": 50, "messages": [{"role": "user", "content": s_92_a}]},
        {"prompt_id": "p_92_b", "model_id": "m1", "split": "S1", "task_class": "T1", "expected_input_tokens": 60, "messages": [{"role": "user", "content": s_92_b}]},
    ]

    result = audit_duplicates(prompts, jaccard_model=None, min_threshold=0.75)
    # Pair (p_base, p_76) is in 0.75 band
    # Pair (p_base, p_86) is in 0.85 band
    # Pair (p_76, p_86) is in 0.75 band
    # Pair (p_92_a, p_92_b) is in 0.90 band
    # p_70 with p_base is 0.70 < 0.75 -> filtered out
    assert result.similarity_counts_by_threshold["0.75"] >= 3
    assert result.similarity_counts_by_threshold["0.85"] >= 2
    assert result.similarity_counts_by_threshold["0.90"] >= 1
    assert result.similarity_counts_by_band["0.90"] >= 1


# ==============================================================================
# Category 3: Exact Duplicate Detection & Cross-Model Sharing
# ==============================================================================


def test_exact_duplicate_same_split_same_model_fails(synthetic_minimal_bank: list[dict[str, Any]]) -> None:
    """Verifies duplicate text within the same model/split is flagged in within_model_duplicates."""
    mutated = copy.deepcopy(synthetic_minimal_bank)
    # Add an exact duplicate of prompt 0 within main7b / TRAIN with different prompt_id
    dupe = copy.deepcopy(mutated[0])
    dupe["prompt_id"] = "p-train-64-m7b-duplicate"
    mutated.append(dupe)

    result = audit_duplicates(mutated)
    assert isinstance(result, DuplicateAuditResult)
    assert result.is_duplicate_clean is False
    assert len(result.within_model_duplicates) == 1
    record = result.within_model_duplicates[0]
    assert isinstance(record, WithinModelDuplicateRecord)
    assert record.model_id == "main7b"
    assert record.split == "TRAIN"
    assert {record.prompt_id_a, record.prompt_id_b} == {"p-train-64-m7b", "p-train-64-m7b-duplicate"}


def test_exact_duplicate_cross_model_shared_passes(synthetic_minimal_bank: list[dict[str, Any]]) -> None:
    """Verifies that identical prompts across distinct models are counted as shared, not defects."""
    # synthetic_minimal_bank already has p-train-64-m7b and p-train-64-ext3b sharing identical text
    result = audit_duplicates(synthetic_minimal_bank)
    assert result.is_duplicate_clean is True
    assert result.cross_model_shared_prompts == 1
    assert len(result.cross_split_duplicates) == 0
    assert len(result.within_model_duplicates) == 0


def test_distinct_prompts_within_split_passes(synthetic_minimal_bank: list[dict[str, Any]]) -> None:
    """Verifies clean bank with distinct prompts within split has zero within_model_duplicates."""
    result = audit_duplicates(synthetic_minimal_bank)
    assert len(result.within_model_duplicates) == 0
    assert len(result.cross_split_duplicates) == 0
    assert result.is_duplicate_clean is True


# ==============================================================================
# Category 4: Cross-Split Duplicate Failure Injection
# ==============================================================================


def test_cross_split_duplicate_train_selection_injection(synthetic_minimal_bank: list[dict[str, Any]]) -> None:
    """Verifies injecting a duplicate prompt across TRAIN and SELECTION sets is_duplicate_clean=False."""
    mutated = copy.deepcopy(synthetic_minimal_bank)
    train_prompt = next(p for p in mutated if p["split"] == "TRAIN" and p["model_id"] == "main7b")
    # Mutate selection prompt to duplicate train prompt text
    sel_prompt = next(p for p in mutated if p["split"] == "SELECTION")
    sel_prompt["messages"] = copy.deepcopy(train_prompt["messages"])
    sel_prompt["prompt_sha256"] = train_prompt["prompt_sha256"]

    result = audit_duplicates(mutated)
    assert result.is_duplicate_clean is False
    assert len(result.cross_split_duplicates) >= 1
    cs_record = result.cross_split_duplicates[0]
    assert {cs_record["split_a"], cs_record["split_b"]} == {"TRAIN", "SELECTION"}
    assert cs_record["classification"] == "INTEGRITY_DEFECT"


@pytest.mark.parametrize(
    ("split_source", "split_target"),
    [
        ("TRAIN", "SELECTION"),
        ("TRAIN", "FINAL"),
        ("TRAIN", "WARMUP"),
        ("SELECTION", "FINAL"),
        ("SELECTION", "WARMUP"),
        ("FINAL", "WARMUP"),
    ],
)
def test_cross_split_duplicate_all_split_pairs(
    synthetic_minimal_bank: list[dict[str, Any]],
    split_source: str,
    split_target: str,
) -> None:
    """Verifies duplicate injection across any pair of splits is caught and fails cleanliness."""
    mutated = copy.deepcopy(synthetic_minimal_bank)
    src_prompt = next(p for p in mutated if p["split"] == split_source)
    tgt_prompt = next(p for p in mutated if p["split"] == split_target)

    tgt_prompt["messages"] = copy.deepcopy(src_prompt["messages"])
    tgt_prompt["prompt_sha256"] = src_prompt["prompt_sha256"]

    result = audit_duplicates(mutated)
    assert result.is_duplicate_clean is False
    assert any(
        {d["split_a"], d["split_b"]} == {split_source, split_target}
        for d in result.cross_split_duplicates
    )


def test_cross_split_duplicate_record_structure(synthetic_minimal_bank: list[dict[str, Any]]) -> None:
    """Verifies the exact fields and types of CrossSplitDuplicateRecord."""
    mutated = copy.deepcopy(synthetic_minimal_bank)
    p_train = next(p for p in mutated if p["split"] == "TRAIN" and p["model_id"] == "main7b")
    p_sel = next(p for p in mutated if p["split"] == "SELECTION")
    p_sel["messages"] = copy.deepcopy(p_train["messages"])
    p_sel["prompt_sha256"] = p_train["prompt_sha256"]

    result = audit_duplicates(mutated)
    assert len(result.cross_split_duplicates) >= 1
    dup = result.cross_split_duplicates[0]
    assert "prompt_id_a" in dup
    assert "prompt_id_b" in dup
    assert "split_a" in dup
    assert "split_b" in dup
    assert "sha256" in dup
    assert "model_id_a" in dup
    assert "model_id_b" in dup
    assert dup["classification"] == "INTEGRITY_DEFECT"

    rec = CrossSplitDuplicateRecord(
        prompt_id_a=dup["prompt_id_a"],
        prompt_id_b=dup["prompt_id_b"],
        split_a=dup["split_a"],
        split_b=dup["split_b"],
        sha256=dup["sha256"],
        model_id_a=dup["model_id_a"],
        model_id_b=dup["model_id_b"],
    )
    assert isinstance(rec, CrossSplitDuplicateRecord)
    assert rec.to_dict()["classification"] == "INTEGRITY_DEFECT"


# ==============================================================================
# Category 5: Classification Validation
# ==============================================================================


def test_classification_synthetic_template_pairs_design_limitation(
    synthetic_minimal_bank: list[dict[str, Any]],
) -> None:
    """Verifies template pairs in same split/task with different targets are SYNTHETIC_TEMPLATE_DESIGN_LIMITATION."""
    result = audit_duplicates(synthetic_minimal_bank)
    template_pairs = [
        p for p in result.high_similarity_pairs
        if p.classification == "SYNTHETIC_TEMPLATE_DESIGN_LIMITATION"
    ]
    assert len(template_pairs) >= 1
    for p in template_pairs:
        assert p.split_a == p.split_b
        assert p.task_class_a == p.task_class_b
        assert p.target_a != p.target_b
    assert result.is_duplicate_clean is True


def test_classification_cross_split_pair_integrity_defect() -> None:
    """Verifies high similarity between different splits is classified as INTEGRITY_DEFECT."""
    p_a = {
        "prompt_id": "train-p01",
        "model_id": "main7b",
        "split": "TRAIN",
        "task_class": "SYNTHETIC_RETRIEVAL",
        "expected_input_tokens": 64,
        "variant_index": 0,
    }
    p_b = {
        "prompt_id": "sel-p01",
        "model_id": "main7b",
        "split": "SELECTION",
        "task_class": "SYNTHETIC_RETRIEVAL",
        "expected_input_tokens": 64,
        "variant_index": 0,
    }
    label = classify_similarity_pair(p_a, p_b, sim=0.88)
    assert label == "INTEGRITY_DEFECT"


def test_classification_cross_task_pair_integrity_defect() -> None:
    """Verifies high similarity between different task classes is classified as INTEGRITY_DEFECT."""
    p_a = {
        "prompt_id": "p01",
        "model_id": "main7b",
        "split": "TRAIN",
        "task_class": "SYNTHETIC_RETRIEVAL",
        "expected_input_tokens": 64,
        "variant_index": 0,
    }
    p_b = {
        "prompt_id": "p02",
        "model_id": "main7b",
        "split": "TRAIN",
        "task_class": "BOUNDED_SUMMARIZATION",
        "expected_input_tokens": 64,
        "variant_index": 0,
    }
    label = classify_similarity_pair(p_a, p_b, sim=0.85)
    assert label == "INTEGRITY_DEFECT"


def test_classification_same_target_duplicate_pair_integrity_defect() -> None:
    """Verifies unexpected duplicate prompt at identical target within same model is INTEGRITY_DEFECT."""
    p_a = {
        "prompt_id": "p01",
        "model_id": "main7b",
        "split": "TRAIN",
        "task_class": "SYNTHETIC_RETRIEVAL",
        "expected_input_tokens": 64,
        "variant_index": 0,
    }
    p_b = {
        "prompt_id": "p01_dup",
        "model_id": "main7b",
        "split": "TRAIN",
        "task_class": "SYNTHETIC_RETRIEVAL",
        "expected_input_tokens": 64,
        "variant_index": 0,
    }
    label = classify_similarity_pair(p_a, p_b, sim=1.0)
    assert label == "INTEGRITY_DEFECT"


# ==============================================================================
# Category 6: Edge Cases, Short Strings, Case Sensitivity & UTF-8
# ==============================================================================


def test_edge_case_empty_bank() -> None:
    """Verifies audit_duplicates handles empty prompt list gracefully."""
    result = audit_duplicates([])
    assert result.total_prompts_checked == 0
    assert result.unique_utf8_texts == 0
    assert result.unique_hashes_global == 0
    assert result.unique_hashes_per_model == {}
    assert result.cross_split_duplicates == []
    assert result.high_similarity_pairs == []
    assert result.is_duplicate_clean is True


def test_edge_case_single_prompt() -> None:
    """Verifies single prompt in bank produces 0 pairs and passes cleanliness."""
    p = [{
        "prompt_id": "single",
        "model_id": "main7b",
        "split": "TRAIN",
        "task_class": "T1",
        "messages": [{"role": "user", "content": "Single lone prompt text here."}],
    }]
    result = audit_duplicates(p, jaccard_model=None)
    assert result.total_prompts_checked == 1
    assert result.unique_utf8_texts == 1
    assert len(result.high_similarity_pairs) == 0
    assert result.is_duplicate_clean is True


def test_edge_case_short_prompts_under_5_chars() -> None:
    """Verifies prompt strings with < 5 chars (empty sets) do not crash and handle zero division."""
    # Direct tests of 5-gram extraction on short strings
    assert extract_character_5grams("") == set()
    assert extract_character_5grams("ab") == set()
    assert extract_character_5grams("abcd") == set()

    # Direct tests of compute_jaccard_similarity with empty sets
    assert compute_jaccard_similarity(set(), set(), text_a="abc", text_b="abc") == 1.0
    assert compute_jaccard_similarity(set(), set(), text_a="abc", text_b="xyz") == 0.0
    assert compute_jaccard_similarity(set(), {"abcde"}, text_a="abc", text_b="abcdef") == 0.0

    # audit_duplicates with short prompts (empty 5-gram sets) completes safely
    prompts = [
        {"prompt_id": "p1", "model_id": "m1", "split": "TRAIN", "task_class": "T1", "messages": [{"role": "user", "content": "abc"}]},
        {"prompt_id": "p2", "model_id": "m1", "split": "TRAIN", "task_class": "T1", "messages": [{"role": "user", "content": "xyz"}]},
        {"prompt_id": "p3", "model_id": "m1", "split": "TRAIN", "task_class": "T1", "messages": [{"role": "user", "content": "normal length prompt"}]},
    ]
    result = audit_duplicates(prompts, jaccard_model=None, min_threshold=0.75)
    assert result.total_prompts_checked == 3
    assert result.unique_utf8_texts == 3
    assert result.is_duplicate_clean is True


def test_case_sensitivity_hashing_and_jaccard() -> None:
    """Verifies that casing differences produce distinct hashes and lower Jaccard similarity."""
    text_lower = "the quick brown fox jumps over the lazy dog"
    text_upper = "THE QUICK BROWN FOX JUMPS OVER THE LAZY DOG"

    assert compute_prompt_hash(text_lower) != compute_prompt_hash(text_upper)

    g_lower = extract_character_5grams(text_lower)
    g_upper = extract_character_5grams(text_upper)
    sim = compute_jaccard_similarity(g_lower, g_upper)
    assert sim == 0.0  # Completely disjoint character sets


def test_unicode_normalization_nfc_nfd() -> None:
    """Verifies that NFC and NFD strings are normalized to the same NFC representation."""
    text_nfc = "Café au lait élégant"
    text_nfd = unicodedata.normalize("NFD", text_nfc)
    assert text_nfc != text_nfd  # Differ at byte and code-point level

    p_nfc = {"prompt_id": "nfc", "messages": [{"role": "user", "content": text_nfc}]}
    p_nfd = {"prompt_id": "nfd", "messages": [{"role": "user", "content": text_nfd}]}

    ext_nfc = extract_prompt_text(p_nfc)
    ext_nfd = extract_prompt_text(p_nfd)
    assert ext_nfc == ext_nfd
    assert compute_prompt_hash(ext_nfc) == compute_prompt_hash(ext_nfd)


def test_multibyte_utf8_character_handling() -> None:
    """Verifies character 5-gram extraction across multilingual and multi-byte UTF-8 text."""
    # Cyrillic test: 15 characters, length in bytes is 30
    cyrillic = "контейнеризация"
    assert len(cyrillic) == 15
    assert len(cyrillic.encode("utf-8")) == 30

    grams = extract_character_5grams(cyrillic)
    assert len(grams) == 11
    assert "конте" in grams
    assert "зация" in grams

    # CJK test
    cjk = "人工智能大模型性能评估测试"
    cjk_grams = extract_character_5grams(cjk)
    assert len(cjk_grams) == len(cjk) - 4
    assert "人工智能大" in cjk_grams


def test_hash_mismatch_detected_and_fails_cleanliness() -> None:
    """Verifies tampered prompt_sha256 is detected in hash_mismatches and fails cleanliness."""
    prompt = {
        "prompt_id": "tampered-01",
        "model_id": "main7b",
        "split": "TRAIN",
        "task_class": "T1",
        "expected_input_tokens": 32,
        "messages": [{"role": "user", "content": "Valid content text"}],
        "prompt_sha256": "0" * 64,  # Corrupted digest
    }
    result = audit_duplicates([prompt], jaccard_model=None)
    assert result.is_duplicate_clean is False
    assert len(result.hash_mismatches) == 1
    assert isinstance(result.hash_mismatches[0], HashMismatchRecord)
    assert result.hash_mismatches[0].prompt_id == "tampered-01"
    assert result.hash_mismatches[0].expected_sha256 == "0" * 64
    assert result.hash_mismatches[0].computed_sha256 == compute_prompt_hash("Valid content text")


# ==============================================================================
# Category 7: Real Asset Integration Tests against prompt-bank.json
# ==============================================================================


def test_real_asset_prompt_count_and_uniqueness(real_prompt_bank: list[dict[str, Any]]) -> None:
    """Verifies real prompt bank contains 1,344 rows, 672 unique texts, and 672 unique hashes."""
    result = audit_duplicates(real_prompt_bank)
    assert result.total_prompts_checked == 1344
    assert result.unique_utf8_texts == 672
    assert result.unique_hashes_global == 672


def test_real_asset_per_model_uniqueness(real_prompt_bank: list[dict[str, Any]]) -> None:
    """Verifies that each model in real bank has exactly 672 unique hashes and 0 within-model duplicates."""
    result = audit_duplicates(real_prompt_bank)
    assert result.unique_hashes_per_model == {"main7b": 672, "external3b": 672}
    assert len(result.within_model_duplicates) == 0


def test_real_asset_cross_model_shared_prompts(real_prompt_bank: list[dict[str, Any]]) -> None:
    """Verifies that exactly 672 prompts are 100% shared across main7b and external3b."""
    result = audit_duplicates(real_prompt_bank)
    assert result.cross_model_shared_prompts == 672


def test_real_asset_zero_cross_split_duplicates(real_prompt_bank: list[dict[str, Any]]) -> None:
    """Verifies strictly 0 cross-split duplicates across TRAIN, SELECTION, FINAL, and WARMUP."""
    result = audit_duplicates(real_prompt_bank)
    assert result.cross_split_duplicates == []


def test_real_asset_stored_hash_integrity(real_prompt_bank: list[dict[str, Any]]) -> None:
    """Verifies zero hash mismatches between stored prompt_sha256 and computed digests."""
    result = audit_duplicates(real_prompt_bank)
    assert len(result.hash_mismatches) == 0


def test_real_asset_jaccard_1440_template_pairs_at_threshold_075(real_prompt_bank: list[dict[str, Any]]) -> None:
    """Verifies exactly 1,440 template pairs at threshold 0.75 on canonical model."""
    result = audit_duplicates(real_prompt_bank, jaccard_model="main7b", min_threshold=0.75)
    assert len(result.high_similarity_pairs) == 1440
    assert isinstance(result.high_similarity_pairs[0], JaccardPairRecord)
    assert result.similarity_counts_by_threshold["0.75"] == 1440


def test_real_asset_jaccard_sensitivity_invariant_085_and_090(real_prompt_bank: list[dict[str, Any]]) -> None:
    """Verifies threshold counts at 0.85 and 0.90 are also exactly 1,440 due to J=1.0 template expansion."""
    result = audit_duplicates(real_prompt_bank, jaccard_model="main7b", min_threshold=0.75)
    assert result.similarity_counts_by_threshold["0.85"] == 1440
    assert result.similarity_counts_by_threshold["0.90"] == 1440
    assert result.similarity_counts_by_band["0.90"] == 1440
    assert result.similarity_counts_by_band["0.85"] == 0
    assert result.similarity_counts_by_band["0.75"] == 0


def test_real_asset_template_pair_classification_all_design_limitation(
    real_prompt_bank: list[dict[str, Any]],
) -> None:
    """Verifies 100% of high-similarity pairs in real bank are classified as SYNTHETIC_TEMPLATE_DESIGN_LIMITATION."""
    result = audit_duplicates(real_prompt_bank, jaccard_model="main7b", min_threshold=0.75)
    defects = [p for p in result.high_similarity_pairs if p.classification == "INTEGRITY_DEFECT"]
    limitations = [p for p in result.high_similarity_pairs if p.classification == "SYNTHETIC_TEMPLATE_DESIGN_LIMITATION"]
    assert len(defects) == 0
    assert len(limitations) == 1440


def test_real_asset_content_groups_96_balanced(real_prompt_bank: list[dict[str, Any]]) -> None:
    """Verifies exactly 96 content groups, 24 per split, 32 per task, balanced across targets."""
    result = audit_duplicates(real_prompt_bank)
    assert result.content_groups_count == 96
    assert result.content_group_summary is not None
    summary = result.content_group_summary
    assert isinstance(summary, ContentGroupSummary)
    assert summary.total_groups == 96
    assert summary.groups_per_split == {"TRAIN": 24, "SELECTION": 24, "FINAL": 24, "WARMUP": 24}
    assert summary.groups_per_task == {
        "SYNTHETIC_RETRIEVAL": 32,
        "BOUNDED_SUMMARIZATION": 32,
        "TEXT_CONTINUATION": 32,
    }
    assert summary.is_balanced is True
    # Every group has 14 prompts (7 targets x 2 models)
    assert set(summary.prompts_per_group.values()) == {14}


def test_real_asset_overall_cleanliness_is_true(real_prompt_bank: list[dict[str, Any]]) -> None:
    """Verifies that overall is_duplicate_clean is True on the real frozen release asset."""
    result = audit_duplicates(real_prompt_bank)
    assert result.is_duplicate_clean is True


def test_real_asset_audit_performance_under_two_seconds(real_prompt_bank: list[dict[str, Any]]) -> None:
    """Verifies that full audit_duplicates execution on all 1,344 prompts takes < 2.0 seconds."""
    t0 = time.perf_counter()
    result = audit_duplicates(real_prompt_bank, jaccard_model="main7b", min_threshold=0.75)
    elapsed = time.perf_counter() - t0
    assert result.is_duplicate_clean is True
    assert elapsed < 2.0, f"audit_duplicates took {elapsed:.2f}s, exceeding 2.0s threshold"


def test_audit_duplicates_detects_unshared_non_jaccard_model_defect() -> None:
    """Regression test: unshared prompts in external3b with cross-split near-duplicates must not be skipped when jaccard_model='main7b'."""
    shared_text_a = "alpha beta gamma delta epsilon zeta eta theta iota kappa"
    shared_text_b = "one two three four five six seven eight nine ten eleven"
    leak_text_1 = "abcdefghijklmnopqrstuvwxyz0123456789_leak_variant_one"
    leak_text_2 = "abcdefghijklmnopqrstuvwxyz0123456789_leak_variant_two"

    def _make_row(pid: str, model: str, split: str, text: str) -> dict[str, Any]:
        return {
            "prompt_id": pid,
            "model_id": model,
            "split": split,
            "task_class": "SYNTHETIC_RETRIEVAL",
            "expected_input_tokens": 64,
            "output_tokens_max": 32,
            "variant_index": 0,
            "variant_id": f"{split.lower()}-v00",
            "prompt_group_id": f"{split.lower()}-grp",
            "messages": [{"role": "user", "content": text}],
            "prompt_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        }

    prompts = [
        _make_row("m7-train", "main7b", "TRAIN", shared_text_a),
        _make_row("m7-sel", "main7b", "SELECTION", shared_text_b),
        _make_row("e3-train", "external3b", "TRAIN", leak_text_1),
        _make_row("e3-sel", "external3b", "SELECTION", leak_text_2),
    ]
    res = audit_duplicates(prompts, jaccard_model="main7b", min_threshold=0.75)
    assert res.is_duplicate_clean is False
    assert any(p.classification == "INTEGRITY_DEFECT" for p in res.high_similarity_pairs)

    # Cross-task reuse of a main7b text by external3b must also be flagged as INTEGRITY_DEFECT
    cross_task_prompts = [
        _make_row("m7-train-ret", "main7b", "TRAIN", shared_text_a),
        {
            **_make_row("e3-train-sum", "external3b", "TRAIN", shared_text_a),
            "task_class": "BOUNDED_SUMMARIZATION",
        },
    ]
    res_task = audit_duplicates(cross_task_prompts, jaccard_model="main7b", min_threshold=0.75)
    assert res_task.is_duplicate_clean is False
    assert any(p.classification == "INTEGRITY_DEFECT" for p in res_task.high_similarity_pairs)

    # Cross-split reuse of prompt_group_id or variant_id (even with different texts) must be caught
    cross_group_prompts = [
        {**_make_row("m7-train-g", "main7b", "TRAIN", shared_text_a), "prompt_group_id": "leaked-group"},
        {**_make_row("m7-sel-g", "main7b", "SELECTION", shared_text_b), "prompt_group_id": "leaked-group"},
    ]
    res_group = audit_duplicates(cross_group_prompts, jaccard_model="main7b", min_threshold=0.75)
    assert res_group.is_duplicate_clean is False
    assert len(res_group.cross_split_duplicates) == 1


def test_duplicate_audit_result_slots_and_dict_serialization() -> None:
    """Verifies Python 3.12 slots=True compatibility, dict mapping, and JSON serializability for DuplicateAuditResult."""
    mismatch = HashMismatchRecord(
        prompt_id="p-mismatch",
        model_id="main7b",
        split="TRAIN",
        expected_sha256="abc123",
        computed_sha256="def456",
    )
    within_dupe = WithinModelDuplicateRecord(
        prompt_id_a="p-a",
        prompt_id_b="p-b",
        model_id="main7b",
        split="TRAIN",
        sha256="hash789",
    )
    jaccard_pair = JaccardPairRecord(
        pair_id="pair-1",
        prompt_id_a="p-a",
        prompt_id_b="p-b",
        split_a="TRAIN",
        split_b="TRAIN",
        task_class_a="CODE",
        task_class_b="CODE",
        target_a=64,
        target_b=64,
        jaccard_5gram=0.85,
        threshold_band="0.85_to_0.90",
        classification="DESIGN_LIMITATION",
    )
    res = DuplicateAuditResult(
        unique_utf8_texts=10,
        unique_hashes_global=10,
        unique_hashes_per_model={"main7b": 10},
        cross_split_duplicates=[],
        high_similarity_pairs=[jaccard_pair],
        is_duplicate_clean=False,
        total_prompts_checked=10,
        content_groups_count=1,
        cross_model_shared_prompts=0,
        hash_mismatches=(mismatch,),
        within_model_duplicates=(within_dupe,),
        similarity_counts_by_threshold={"0.75": 1, "0.85": 1},
        similarity_counts_by_band={"0.85_to_0.90": 1},
    )
    # 1. Verify slots=True mechanism
    assert hasattr(res, "__slots__")
    assert "__dict__" not in dir(res)

    # 2. Verify _DictAccessMixin mapping protocol
    assert res["unique_utf8_texts"] == 10
    assert "is_duplicate_clean" in res
    assert res.get("total_prompts_checked") == 10
    assert res.get("nonexistent_key", None) is None
    with pytest.raises(KeyError):
        _ = res["nonexistent_key"]

    # 3. Verify .to_dict() executes without super() MRO TypeError under Python 3.12
    d = res.to_dict()
    assert isinstance(d, dict)
    assert d["unique_utf8_texts"] == 10
    assert d["is_duplicate_clean"] is False
    assert d["high_similarity_pairs_count"] == 1
    assert len(d["hash_mismatches"]) == 1
    assert d["hash_mismatches"][0]["prompt_id"] == "p-mismatch"
    assert len(d["within_model_duplicates"]) == 1
    assert d["within_model_duplicates"][0]["prompt_id_a"] == "p-a"

    # 4. Verify JSON serializability
    serialized = json.dumps(d)
    roundtrip = json.loads(serialized)
    assert roundtrip["unique_utf8_texts"] == 10
    assert roundtrip["high_similarity_pairs_count"] == 1
    assert roundtrip["hash_mismatches"][0]["expected_sha256"] == "abc123"

    # 5. Verify immutability (frozen=True)
    with pytest.raises(FrozenInstanceError):
        res.is_duplicate_clean = True  # type: ignore[misc]


