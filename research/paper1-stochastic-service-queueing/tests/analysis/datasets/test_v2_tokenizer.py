"""Comprehensive test suite for analysis.datasets.v2_tokenizer."""

from __future__ import annotations

import copy
import hashlib
import json
import sys
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from analysis.datasets.v2_loader import V2AssetBundle, read_v2_assets
from analysis.datasets.v2_tokenizer import (
    DEFAULT_MAX_CONTEXT_LEN,
    PINNED_CHAT_TEMPLATE_SHA256,
    PINNED_MODELS,
    PINNED_REVISIONS,
    STATUS_FAIL,
    STATUS_INCONCLUSIVE,
    STATUS_VERIFIED,
    ContextLengthViolationRecord,
    RevisionMismatchRecord,
    TemplateMismatchRecord,
    TokenizerAuditResult,
    TokenMismatchRecord,
    audit_tokenization,
    check_context_lengths,
    extract_prompt_text,
    verify_model_revision,
    verify_snapshot_provenance,
    verify_template_sha256,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
REAL_ASSET_ROOT = REPO_ROOT / "environment" / "nvidia" / "release-assets-v1"
REAL_SNAPSHOT_ROOT = REAL_ASSET_ROOT / "snapshots"
REAL_WORKLOADS_ROOT = REAL_ASSET_ROOT / "workloads"


# ==============================================================================
# Fixtures
# ==============================================================================


@pytest.fixture(scope="session")
def real_asset_root() -> Path:
    """Path to real frozen assets; skips test if directory absent."""
    if not REAL_ASSET_ROOT.is_dir():
        pytest.skip(f"Real asset root not found at {REAL_ASSET_ROOT}")
    return REAL_ASSET_ROOT


@pytest.fixture(scope="session")
def real_snapshot_root() -> Path:
    """Path to real offline snapshots; skips test if absent."""
    if not REAL_SNAPSHOT_ROOT.is_dir():
        pytest.skip(f"Real snapshot root not found at {REAL_SNAPSHOT_ROOT}")
    return REAL_SNAPSHOT_ROOT


@pytest.fixture(scope="session")
def real_asset_bundle(real_asset_root: Path) -> V2AssetBundle:
    """Cached real asset bundle loaded via strict v2_loader."""
    return read_v2_assets(real_asset_root)


@pytest.fixture(scope="session")
def real_prompt_bank(real_asset_bundle: V2AssetBundle) -> list[dict[str, Any]]:
    """Cached real prompt bank containing 1,344 rows."""
    return list(real_asset_bundle.prompt_bank)


@pytest.fixture(scope="session")
def real_tokenizer_receipt(real_asset_bundle: V2AssetBundle) -> dict[str, Any]:
    """Cached real tokenizer receipt dictionary."""
    if real_asset_bundle.tokenizer_receipt_raw is None:
        pytest.skip("Tokenizer receipt not found in asset bundle")
    return dict(real_asset_bundle.tokenizer_receipt_raw)


@pytest.fixture
def sample_prompts() -> list[dict[str, Any]]:
    """Representative set of valid prompt bank rows across both models and multiple splits."""
    return [
        {
            "prompt_id": "main7b-train-retrieval-v00-lin-32",
            "model_id": "main7b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "expected_input_tokens": 32,
            "output_tokens_max": 16,
            "variant_index": 0,
            "variant_id": "train-synthetic_retrieval-amber-v00",
            "prompt_group_id": "train-synthetic_retrieval-amber-group-v1",
            "template_identity": "amber",
            "content_repetitions": 0,
            "content_unit": " fact",
            "max_content_repetitions": 8192,
            "messages": [{"role": "user", "content": "Fact:amber"}],
            "prompt_sha256": hashlib.sha256(b"Fact:amber").hexdigest(),
        },
        {
            "prompt_id": "main7b-selection-summary-v00-lin-64",
            "model_id": "main7b",
            "split": "SELECTION",
            "task_class": "BOUNDED_SUMMARIZATION",
            "expected_input_tokens": 64,
            "output_tokens_max": 1024,
            "variant_index": 0,
            "variant_id": "selection-bounded_summarization-amber-v00",
            "prompt_group_id": "selection-bounded_summarization-amber-group-v1",
            "template_identity": "amber",
            "content_repetitions": 32,
            "content_unit": " fact",
            "max_content_repetitions": 8192,
            "messages": [{"role": "user", "content": "Summary of amber facts: " + "fact " * 32}],
            "prompt_sha256": hashlib.sha256(b"Summary of amber facts: " + b"fact " * 32).hexdigest(),
        },
        {
            "prompt_id": "external3b-train-retrieval-v00-lin-32",
            "model_id": "external3b",
            "split": "TRAIN",
            "task_class": "SYNTHETIC_RETRIEVAL",
            "expected_input_tokens": 32,
            "output_tokens_max": 16,
            "variant_index": 0,
            "variant_id": "train-synthetic_retrieval-amber-v00",
            "prompt_group_id": "train-synthetic_retrieval-amber-group-v1",
            "template_identity": "amber",
            "content_repetitions": 0,
            "content_unit": " fact",
            "max_content_repetitions": 8192,
            "messages": [{"role": "user", "content": "Fact:amber"}],
            "prompt_sha256": hashlib.sha256(b"Fact:amber").hexdigest(),
        },
        {
            "prompt_id": "external3b-final-continuation-v00-lin-128",
            "model_id": "external3b",
            "split": "FINAL",
            "task_class": "TEXT_CONTINUATION",
            "expected_input_tokens": 128,
            "output_tokens_max": 64,
            "variant_index": 0,
            "variant_id": "final-text_continuation-amber-v00",
            "prompt_group_id": "final-text_continuation-amber-group-v1",
            "template_identity": "amber",
            "content_repetitions": 96,
            "content_unit": " fact",
            "max_content_repetitions": 8192,
            "messages": [{"role": "user", "content": "Continue amber: " + "fact " * 96}],
            "prompt_sha256": hashlib.sha256(b"Continue amber: " + b"fact " * 96).hexdigest(),
        },
    ]


@pytest.fixture
def sample_chat_template() -> str:
    """The canonical Qwen2.5 chat template loaded from the frozen snapshot."""
    cfg_path = REAL_SNAPSHOT_ROOT / "main7b" / "tokenizer_config.json"
    return str(json.loads(cfg_path.read_text(encoding="utf-8"))["chat_template"])


@pytest.fixture
def synthetic_snapshot_dir(tmp_path: Path, sample_chat_template: str) -> Path:
    """Constructs a valid, fully populated synthetic snapshot directory tree in tmp_path."""
    snapshots_dir = tmp_path / "snapshots"
    snapshots_dir.mkdir(parents=True, exist_ok=True)

    for model_id in PINNED_MODELS:
        m_dir = snapshots_dir / model_id
        m_dir.mkdir(parents=True, exist_ok=True)

        # 1. REVISION file
        rev = PINNED_REVISIONS[model_id]
        (m_dir / "REVISION").write_text(f"{rev}\n", encoding="utf-8")

        # 2. tokenizer_config.json containing the canonical chat template
        cfg = {
            "chat_template": sample_chat_template,
            "tokenizer_class": "Qwen2Tokenizer",
            "model_max_length": 32768,
        }
        (m_dir / "tokenizer_config.json").write_text(json.dumps(cfg), encoding="utf-8")

        # 3. Additional standard snapshot files
        (m_dir / "tokenizer.json").write_text(json.dumps({"version": "1.0"}), encoding="utf-8")
        (m_dir / "config.json").write_text(json.dumps({"vocab_size": 152064}), encoding="utf-8")
        (m_dir / "generation_config.json").write_text(json.dumps({"bos_token_id": 151643}), encoding="utf-8")
        (m_dir / "merges.txt").write_text("#version: 0.2\n", encoding="utf-8")
        (m_dir / "vocab.json").write_text(json.dumps({"<|endoftext|>": 151643}), encoding="utf-8")
        (m_dir / "LICENSE").write_text("Apache-2.0\n", encoding="utf-8")

    return snapshots_dir


@pytest.fixture
def synthetic_tokenizer_receipt(synthetic_snapshot_dir: Path) -> dict[str, Any]:
    """Generates a valid tokenizer receipt matching the synthetic snapshot directory."""
    snapshot_inputs: dict[str, Any] = {}

    for model_id in PINNED_MODELS:
        m_dir = synthetic_snapshot_dir / model_id
        file_records = []
        for p in sorted(m_dir.iterdir()):
            if p.is_file():
                h = hashlib.sha256(p.read_bytes()).hexdigest()
                role = "REVISION" if p.name == "REVISION" else ("LICENSE" if p.name == "LICENSE" else "TOKENIZER_INPUT")
                file_records.append({
                    "path": p.name,
                    "role": role,
                    "sha256": h,
                    "size_bytes": p.stat().st_size,
                })

        snapshot_inputs[model_id] = {
            "adapter_provenance": {
                "adapter_class": "Qwen2Tokenizer",
                "chat_template_sha256": PINNED_CHAT_TEMPLATE_SHA256,
                "library": "transformers",
                "loader": "AutoTokenizer.from_pretrained",
                "local_files_only": True,
                "trust_remote_code": False,
                "version": "5.17.0",
            },
            "configured_repository_id": f"Qwen/Qwen2.5-{'7B' if model_id == 'main7b' else '3B'}-Instruct",
            "configured_revision": PINNED_REVISIONS[model_id],
            "files": file_records,
            "full_weights_verified": False,
            "provenance_kind": "LOCAL_TOKENIZER_SNAPSHOT",
            "retained_root": f"snapshots/{model_id}",
            "snapshot_revision": PINNED_REVISIONS[model_id],
        }

    return {
        "label": "synthetic-test-receipt",
        "schema_version": "nvidia-tokenizer-input-receipt-v1",
        "snapshot_inputs": snapshot_inputs,
        "snapshot_inventory_sha256": "0" * 64,
    }


class MockPerfectTokenizer:
    """Mock tokenizer that implements ChatTokenizer protocol and produces exact expected token counts."""

    def __init__(self, prompt_to_count: dict[str, int] | None = None, chat_template: str = "") -> None:
        self.prompt_to_count = prompt_to_count or {}
        self.chat_template = chat_template

    def apply_chat_template(self, messages: list[dict[str, str]], **kwargs: Any) -> list[int]:
        assert kwargs.get("tools") is None
        assert kwargs.get("tokenize") is True
        assert kwargs.get("add_generation_prompt") is True
        assert kwargs.get("return_dict") is False
        content = messages[0]["content"]
        if content in self.prompt_to_count:
            return list(range(self.prompt_to_count[content]))
        # Fallback: simple heuristic
        return list(range(32))


# ==============================================================================
# Category 1: Dataclass & Result Object Ergonomics
# ==============================================================================


def test_token_mismatch_record_fields_and_immutability() -> None:
    """Verifies TokenMismatchRecord attributes, immutability, dict access, and to_dict()."""
    rec = TokenMismatchRecord(
        prompt_id="p-001",
        model_id="main7b",
        split="TRAIN",
        expected_input_tokens=64,
        observed_input_tokens=65,
        diff=1,
        prompt_sha256="abc123def456",
    )
    assert rec.prompt_id == "p-001"
    assert rec.model_id == "main7b"
    assert rec.split == "TRAIN"
    assert rec.expected_input_tokens == 64
    assert rec.observed_input_tokens == 65
    assert rec.diff == 1
    assert rec.prompt_sha256 == "abc123def456"

    # Dict-like access
    assert rec["prompt_id"] == "p-001"
    assert rec["diff"] == 1
    assert rec.get("model_id") == "main7b"
    assert rec.get("nonexistent", "default") == "default"
    assert "prompt_id" in rec

    # Serialization
    d = rec.to_dict()
    assert isinstance(d, dict)
    assert d["expected_input_tokens"] == 64
    assert d["observed_input_tokens"] == 65

    # Immutability
    with pytest.raises(FrozenInstanceError):
        rec.diff = 2  # type: ignore[misc]


def test_context_length_violation_record_fields_and_immutability() -> None:
    """Verifies ContextLengthViolationRecord attributes, immutability, dict access, and to_dict()."""
    rec = ContextLengthViolationRecord(
        prompt_id="p-oversized",
        model_id="external3b",
        split="FINAL",
        input_tokens=4097,
        output_tokens_max=4096,
        total_context_tokens=8193,
        context_limit=8192,
        excess_tokens=1,
    )
    assert rec.prompt_id == "p-oversized"
    assert rec.model_id == "external3b"
    assert rec.split == "FINAL"
    assert rec.input_tokens == 4097
    assert rec.output_tokens_max == 4096
    assert rec.total_context_tokens == 8193
    assert rec.context_limit == 8192
    assert rec.excess_tokens == 1

    # Dict-like access
    assert rec["total_context_tokens"] == 8193
    assert rec["excess_tokens"] == 1
    assert rec.get("context_limit") == 8192
    assert "excess_tokens" in rec

    # Serialization
    d = rec.to_dict()
    assert d["total_context_tokens"] == 8193
    assert d["excess_tokens"] == 1

    # Immutability
    with pytest.raises(FrozenInstanceError):
        rec.excess_tokens = 99  # type: ignore[misc]


def test_template_mismatch_record_fields() -> None:
    """Verifies TemplateMismatchRecord structure and behavior."""
    rec = TemplateMismatchRecord(
        model_id="main7b",
        expected_sha256="cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f",
        observed_sha256="badhash123",
    )
    assert rec.model_id == "main7b"
    assert rec.expected_sha256 == "cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f"
    assert rec.observed_sha256 == "badhash123"
    assert rec["model_id"] == "main7b"
    assert rec.to_dict()["observed_sha256"] == "badhash123"


def test_revision_mismatch_record_fields() -> None:
    """Verifies RevisionMismatchRecord structure and behavior."""
    rec = RevisionMismatchRecord(
        model_id="external3b",
        expected_revision="aa8e72537993ba99e69dfaafa59ed015b17504d1",
        observed_revision="bad_rev_456",
    )
    assert rec.model_id == "external3b"
    assert rec.expected_revision == "aa8e72537993ba99e69dfaafa59ed015b17504d1"
    assert rec.observed_revision == "bad_rev_456"
    assert rec["observed_revision"] == "bad_rev_456"
    assert rec.to_dict()["expected_revision"] == "aa8e72537993ba99e69dfaafa59ed015b17504d1"


def test_tokenizer_audit_result_properties() -> None:
    """Verifies TokenizerAuditResult property calculations and behavior."""
    # Inconclusive state
    res_inconclusive = TokenizerAuditResult(
        status=STATUS_INCONCLUSIVE,
        mismatches=[],
        template_sha256_verified=False,
        revision_verified=False,
        context_length_violations=[],
        details="Snapshots missing",
    )
    assert res_inconclusive.is_inconclusive is True
    assert res_inconclusive.is_verified is False
    assert res_inconclusive["status"] == STATUS_INCONCLUSIVE
    assert res_inconclusive.get("details") == "Snapshots missing"

    # Fully verified state
    res_verified = TokenizerAuditResult(
        status=STATUS_VERIFIED,
        mismatches=[],
        template_sha256_verified=True,
        revision_verified=True,
        context_length_violations=[],
        details="PASS: All good",
        provenance_verified=True,
    )
    assert res_verified.is_inconclusive is False
    assert res_verified.is_verified is True

    # Failed state: has mismatches
    res_failed_mismatch = TokenizerAuditResult(
        status=STATUS_FAIL,
        mismatches=[
            TokenMismatchRecord("p1", "main7b", "TRAIN", 64, 65, 1, "hash1")
        ],
        template_sha256_verified=True,
        revision_verified=True,
        context_length_violations=[],
        details="Mismatch detected",
        provenance_verified=True,
    )
    assert res_failed_mismatch.is_inconclusive is False
    assert res_failed_mismatch.is_verified is False

    # Serialization
    d = res_verified.to_dict()
    assert d["status"] == STATUS_VERIFIED
    assert d["is_verified"] is True
    assert d["is_inconclusive"] is False


def test_constants() -> None:
    """Verifies pinned constants conform to specifications."""
    assert "main7b" in PINNED_MODELS
    assert "external3b" in PINNED_MODELS
    assert len(PINNED_MODELS) == 2
    assert PINNED_CHAT_TEMPLATE_SHA256 == "cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f"
    assert PINNED_REVISIONS["main7b"] == "a09a35458c702b33eeacc393d103063234e8bc28"
    assert PINNED_REVISIONS["external3b"] == "aa8e72537993ba99e69dfaafa59ed015b17504d1"
    assert DEFAULT_MAX_CONTEXT_LEN == 8192
    assert STATUS_VERIFIED == "LOCAL_TOKENIZER_VERIFIED"
    assert STATUS_INCONCLUSIVE == "INCONCLUSIVE_TOKENIZER_UNAVAILABLE"
    assert STATUS_FAIL == "FAIL"


# ==============================================================================
# Category 2: Fallback Behavior when Snapshots Missing
# ==============================================================================


def test_fallback_when_snapshot_root_none(sample_prompts: list[dict[str, Any]]) -> None:
    """When snapshot_root is None, audit returns INCONCLUSIVE without crashing."""
    result = audit_tokenization(sample_prompts, snapshot_root=None, tokenizer_receipt=None)
    assert result.status == STATUS_INCONCLUSIVE
    assert result.is_inconclusive is True
    assert result.is_verified is False
    assert "INCONCLUSIVE" in result.details
    assert "Operator instruction" in result.details or "instruction" in result.details.lower()


def test_fallback_when_snapshot_root_does_not_exist(
    sample_prompts: list[dict[str, Any]], tmp_path: Path
) -> None:
    """When snapshot_root points to a non-existent directory, returns INCONCLUSIVE without FileNotFoundError."""
    nonexistent = tmp_path / "nonexistent_dir_12345"
    assert not nonexistent.exists()

    result = audit_tokenization(sample_prompts, snapshot_root=nonexistent, tokenizer_receipt=None)
    assert result.status == STATUS_INCONCLUSIVE
    assert result.is_inconclusive is True
    assert not result.is_verified
    assert "does not exist" in result.details.lower() or "missing" in result.details.lower()


def test_fallback_when_snapshot_root_is_empty(
    sample_prompts: list[dict[str, Any]], tmp_path: Path
) -> None:
    """When snapshot_root is an empty directory, returns INCONCLUSIVE without crashing."""
    empty_dir = tmp_path / "empty_snapshots"
    empty_dir.mkdir(parents=True, exist_ok=True)

    result = audit_tokenization(sample_prompts, snapshot_root=empty_dir, tokenizer_receipt=None)
    assert result.status == STATUS_INCONCLUSIVE
    assert result.is_inconclusive is True
    assert "missing" in result.details.lower() or "not exist" in result.details.lower()


def test_fallback_when_one_model_dir_missing(
    sample_prompts: list[dict[str, Any]], tmp_path: Path, sample_chat_template: str
) -> None:
    """When snapshot_root has main7b but is missing external3b, returns INCONCLUSIVE."""
    snap_dir = tmp_path / "partial_snapshots"
    main_dir = snap_dir / "main7b"
    main_dir.mkdir(parents=True, exist_ok=True)
    (main_dir / "REVISION").write_text(f"{PINNED_REVISIONS['main7b']}\n", encoding="utf-8")
    (main_dir / "tokenizer_config.json").write_text(
        json.dumps({"chat_template": sample_chat_template}), encoding="utf-8"
    )

    result = audit_tokenization(sample_prompts, snapshot_root=snap_dir, tokenizer_receipt=None)
    assert result.status == STATUS_INCONCLUSIVE
    assert result.is_inconclusive is True
    assert "external3b" in result.details


def test_fallback_when_revision_file_missing(
    sample_prompts: list[dict[str, Any]], tmp_path: Path, sample_chat_template: str
) -> None:
    """When a snapshot dir lacks the REVISION file, returns INCONCLUSIVE with actionable message."""
    snap_dir = tmp_path / "no_rev_snapshots"
    for m in PINNED_MODELS:
        m_dir = snap_dir / m
        m_dir.mkdir(parents=True, exist_ok=True)
        (m_dir / "tokenizer_config.json").write_text(
            json.dumps({"chat_template": sample_chat_template}), encoding="utf-8"
        )
        # REVISION is intentionally omitted

    result = audit_tokenization(sample_prompts, snapshot_root=snap_dir, tokenizer_receipt=None)
    assert result.status == STATUS_INCONCLUSIVE
    assert "REVISION" in result.details


def test_fallback_when_tokenizer_config_missing(
    sample_prompts: list[dict[str, Any]], tmp_path: Path
) -> None:
    """When a snapshot dir lacks tokenizer_config.json, returns INCONCLUSIVE."""
    snap_dir = tmp_path / "no_cfg_snapshots"
    for m in PINNED_MODELS:
        m_dir = snap_dir / m
        m_dir.mkdir(parents=True, exist_ok=True)
        (m_dir / "REVISION").write_text(f"{PINNED_REVISIONS[m]}\n", encoding="utf-8")
        # tokenizer_config.json is omitted

    result = audit_tokenization(sample_prompts, snapshot_root=snap_dir, tokenizer_receipt=None)
    assert result.status == STATUS_INCONCLUSIVE
    assert "tokenizer_config.json" in result.details


# ==============================================================================
# Category 3: Fallback Behavior when Transformers Library Missing or Fails
# ==============================================================================


def test_fallback_when_transformers_missing(
    sample_prompts: list[dict[str, Any]], synthetic_snapshot_dir: Path
) -> None:
    """When transformers cannot be imported, returns INCONCLUSIVE without crashing."""
    # Hide transformers module if it exists
    with patch.dict(sys.modules, {"transformers": None}):
        result = audit_tokenization(
            sample_prompts,
            snapshot_root=synthetic_snapshot_dir,
            tokenizer_receipt=None,
        )
        assert result.status == STATUS_INCONCLUSIVE
        assert result.is_inconclusive is True
        assert "transformers" in result.details.lower()


def test_fallback_when_autotokenizer_raises_oserror(
    sample_prompts: list[dict[str, Any]], synthetic_snapshot_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When AutoTokenizer.from_pretrained raises OSError, returns INCONCLUSIVE without raising."""
    mock_auto = MagicMock()
    mock_auto.from_pretrained.side_effect = OSError("Corrupted tokenizer file or missing component")
    mock_transformers = MagicMock(AutoTokenizer=mock_auto)

    with patch.dict(sys.modules, {"transformers": mock_transformers}):
        result = audit_tokenization(
            sample_prompts,
            snapshot_root=synthetic_snapshot_dir,
            tokenizer_receipt=None,
        )
        assert result.status == STATUS_INCONCLUSIVE
        assert result.is_inconclusive is True
        assert "failed" in result.details.lower() or "error" in result.details.lower()


def test_fallback_when_autotokenizer_raises_runtime_error(
    sample_prompts: list[dict[str, Any]], synthetic_snapshot_dir: Path
) -> None:
    """When AutoTokenizer.from_pretrained raises RuntimeError, returns INCONCLUSIVE."""
    mock_auto = MagicMock()
    mock_auto.from_pretrained.side_effect = RuntimeError("Tokenizer model weight format incompatible")
    mock_transformers = MagicMock(AutoTokenizer=mock_auto)

    with patch.dict(sys.modules, {"transformers": mock_transformers}):
        result = audit_tokenization(
            sample_prompts,
            snapshot_root=synthetic_snapshot_dir,
            tokenizer_receipt=None,
        )
        assert result.status == STATUS_INCONCLUSIVE
        assert result.is_inconclusive is True


# ==============================================================================
# Category 4: Chat Template Digest Verification
# ==============================================================================


def test_verify_template_sha256_helper(sample_chat_template: str) -> None:
    """Verifies verify_template_sha256 correctly validates exact and altered templates."""
    assert verify_template_sha256(sample_chat_template) is True
    assert verify_template_sha256(sample_chat_template, PINNED_CHAT_TEMPLATE_SHA256) is True
    # Altered template should fail
    assert verify_template_sha256("Corrupted template") is False
    assert verify_template_sha256(sample_chat_template + " ") is False


def test_chat_template_tampering_detected_in_audit(
    sample_prompts: list[dict[str, Any]], tmp_path: Path
) -> None:
    """Tampering with chat_template in tokenizer_config.json must trigger FAIL and record mismatch."""
    snap_dir = tmp_path / "tampered_template_snapshots"
    for m in PINNED_MODELS:
        m_dir = snap_dir / m
        m_dir.mkdir(parents=True, exist_ok=True)
        (m_dir / "REVISION").write_text(f"{PINNED_REVISIONS[m]}\n", encoding="utf-8")
        # Write corrupted template
        cfg = {"chat_template": "System: You are an untrusted AI assistant."}
        (m_dir / "tokenizer_config.json").write_text(json.dumps(cfg), encoding="utf-8")

    result = audit_tokenization(sample_prompts, snapshot_root=snap_dir, tokenizer_receipt=None)
    assert result.status == STATUS_FAIL
    assert result.template_sha256_verified is False
    assert len(result.template_mismatches) > 0
    first_mismatch = result.template_mismatches[0]
    assert first_mismatch.expected_sha256 == PINNED_CHAT_TEMPLATE_SHA256
    assert first_mismatch.observed_sha256 != PINNED_CHAT_TEMPLATE_SHA256


# ==============================================================================
# Category 5: Model Revision Verification
# ==============================================================================


def test_verify_model_revision_helper() -> None:
    """Verifies verify_model_revision helper with exact, stripped, and incorrect values."""
    expected = PINNED_REVISIONS["main7b"]
    assert verify_model_revision(expected, expected) is True
    assert verify_model_revision(f"  {expected}\n", expected) is True
    assert verify_model_revision("wrong_revision_hash", expected) is False


def test_model_revision_mismatch_detected_in_audit(
    sample_prompts: list[dict[str, Any]], tmp_path: Path, sample_chat_template: str
) -> None:
    """Tampered revision in REVISION file must trigger FAIL and record mismatch."""
    snap_dir = tmp_path / "tampered_rev_snapshots"
    for m in PINNED_MODELS:
        m_dir = snap_dir / m
        m_dir.mkdir(parents=True, exist_ok=True)
        # Write incorrect revision for main7b
        rev = "0000000000000000000000000000000000000000" if m == "main7b" else PINNED_REVISIONS[m]
        (m_dir / "REVISION").write_text(f"{rev}\n", encoding="utf-8")
        cfg = {"chat_template": sample_chat_template}
        (m_dir / "tokenizer_config.json").write_text(json.dumps(cfg), encoding="utf-8")

    result = audit_tokenization(sample_prompts, snapshot_root=snap_dir, tokenizer_receipt=None)
    assert result.status == STATUS_FAIL
    assert result.revision_verified is False
    assert len(result.revision_mismatches) == 1
    assert result.revision_mismatches[0].model_id == "main7b"
    assert result.revision_mismatches[0].observed_revision == "0000000000000000000000000000000000000000"


# ==============================================================================
# Category 6: Context Length Envelope Verification (<= 8192)
# ==============================================================================


def test_check_context_lengths_all_valid(sample_prompts: list[dict[str, Any]]) -> None:
    """Valid prompts within the 8192 envelope produce zero violations."""
    violations = check_context_lengths(sample_prompts, max_context_length=8192)
    assert violations == []


def test_check_context_lengths_exact_boundary() -> None:
    """A prompt with total context exactly equal to 8192 is valid."""
    prompts = [
        {
            "prompt_id": "exact-8192",
            "model_id": "main7b",
            "split": "TRAIN",
            "expected_input_tokens": 4096,
            "output_tokens_max": 4096,
            "messages": [{"role": "user", "content": "boundary text"}],
        }
    ]
    violations = check_context_lengths(prompts, max_context_length=8192)
    assert violations == []


def test_check_context_lengths_single_violation_injected() -> None:
    """A prompt with total context of 8193 produces exactly one violation record."""
    prompts = [
        {
            "prompt_id": "p-exceeded-8193",
            "model_id": "main7b",
            "split": "SELECTION",
            "expected_input_tokens": 4097,
            "output_tokens_max": 4096,
            "messages": [{"role": "user", "content": "exceeded"}],
        }
    ]
    violations = check_context_lengths(prompts, max_context_length=8192)
    assert len(violations) == 1
    v = violations[0]
    assert v.prompt_id == "p-exceeded-8193"
    assert v.model_id == "main7b"
    assert v.split == "SELECTION"
    assert v.input_tokens == 4097
    assert v.output_tokens_max == 4096
    assert v.total_context_tokens == 8193
    assert v.context_limit == 8192
    assert v.excess_tokens == 1


def test_check_context_lengths_multiple_violations() -> None:
    """Multiple offending prompts are all captured in the violations list."""
    prompts = [
        {
            "prompt_id": "p-viol-1",
            "model_id": "main7b",
            "split": "TRAIN",
            "expected_input_tokens": 5000,
            "output_tokens_max": 4000,
            "messages": [{"role": "user", "content": "v1"}],
        },
        {
            "prompt_id": "p-valid-2",
            "model_id": "main7b",
            "split": "TRAIN",
            "expected_input_tokens": 2048,
            "output_tokens_max": 512,
            "messages": [{"role": "user", "content": "v2"}],
        },
        {
            "prompt_id": "p-viol-3",
            "model_id": "external3b",
            "split": "FINAL",
            "expected_input_tokens": 7000,
            "output_tokens_max": 2000,
            "messages": [{"role": "user", "content": "v3"}],
        },
    ]
    violations = check_context_lengths(prompts, max_context_length=8192)
    assert len(violations) == 2
    assert {v.prompt_id for v in violations} == {"p-viol-1", "p-viol-3"}
    v1 = next(v for v in violations if v.prompt_id == "p-viol-1")
    assert v1.total_context_tokens == 9000
    assert v1.excess_tokens == 808


def test_check_context_lengths_custom_threshold(sample_prompts: list[dict[str, Any]]) -> None:
    """Custom max_context_length correctly flags prompts exceeding lower limits."""
    # sample_prompts contains one with 64 + 1024 = 1088
    violations = check_context_lengths(sample_prompts, max_context_length=1000)
    assert len(violations) >= 1
    assert any(v.prompt_id == "main7b-selection-summary-v00-lin-64" for v in violations)


def test_audit_tokenization_reports_context_length_violations_as_fail(
    sample_prompts: list[dict[str, Any]], synthetic_snapshot_dir: Path
) -> None:
    """Any context length violation in audit_tokenization must cause status == FAIL."""
    bad_prompts = copy.deepcopy(sample_prompts)
    bad_prompts.append({
        "prompt_id": "p-bad-9000",
        "model_id": "main7b",
        "split": "TRAIN",
        "expected_input_tokens": 6000,
        "output_tokens_max": 3000,
        "messages": [{"role": "user", "content": "long"}],
    })
    result = audit_tokenization(bad_prompts, snapshot_root=synthetic_snapshot_dir)
    assert result.status == STATUS_FAIL
    assert len(result.context_length_violations) == 1
    assert result.context_length_violations[0].prompt_id == "p-bad-9000"


# ==============================================================================
# Category 7: Verified Path (with Mock / Synthetic Local Tokenizer Directory)
# ==============================================================================


def test_verified_path_with_mock_tokenizer(
    sample_prompts: list[dict[str, Any]],
    synthetic_snapshot_dir: Path,
    synthetic_tokenizer_receipt: dict[str, Any],
    sample_chat_template: str,
) -> None:
    """Happy path: valid snapshots + matching token counts -> LOCAL_TOKENIZER_VERIFIED."""
    # Create mapping of prompt text to expected tokens
    prompt_to_count = {
        extract_prompt_text(p): p["expected_input_tokens"] for p in sample_prompts
    }

    mock_tokenizer_main = MockPerfectTokenizer(prompt_to_count, chat_template=sample_chat_template)
    mock_tokenizer_ext = MockPerfectTokenizer(prompt_to_count, chat_template=sample_chat_template)

    custom_tokenizers = {
        "main7b": mock_tokenizer_main,
        "external3b": mock_tokenizer_ext,
    }

    result = audit_tokenization(
        sample_prompts,
        snapshot_root=synthetic_snapshot_dir,
        tokenizer_receipt=synthetic_tokenizer_receipt,
        custom_tokenizers=custom_tokenizers,
        fixture_mode=False,
    )

    assert result.status == STATUS_VERIFIED
    assert result.is_verified is True
    assert result.is_inconclusive is False
    assert len(result.mismatches) == 0
    assert len(result.context_length_violations) == 0
    assert result.template_sha256_verified is True
    assert result.revision_verified is True
    assert result.provenance_verified is True
    assert result.total_prompts_checked == len(sample_prompts)


def test_fixture_mode_blocked_from_verified(
    sample_prompts: list[dict[str, Any]],
    synthetic_snapshot_dir: Path,
    synthetic_tokenizer_receipt: dict[str, Any],
    sample_chat_template: str,
) -> None:
    """Enforce R4: fixture_mode=True MUST return INCONCLUSIVE_TOKENIZER_UNAVAILABLE."""
    prompt_to_count = {
        extract_prompt_text(p): p["expected_input_tokens"] for p in sample_prompts
    }
    mock_tok = MockPerfectTokenizer(prompt_to_count, chat_template=sample_chat_template)
    custom_tokenizers = {"main7b": mock_tok, "external3b": mock_tok}

    result = audit_tokenization(
        sample_prompts,
        snapshot_root=synthetic_snapshot_dir,
        tokenizer_receipt=synthetic_tokenizer_receipt,
        custom_tokenizers=custom_tokenizers,
        fixture_mode=True,  # Test fixture guard triggered
    )

    assert result.status == STATUS_INCONCLUSIVE
    assert result.is_inconclusive is True
    assert result.is_verified is False
    assert "fixture" in result.details.lower()


def test_verified_path_via_mocked_autotokenizer(
    sample_prompts: list[dict[str, Any]],
    synthetic_snapshot_dir: Path,
    synthetic_tokenizer_receipt: dict[str, Any],
    sample_chat_template: str,
) -> None:
    """Happy path via mocked transformers.AutoTokenizer.from_pretrained loading from synthetic directory."""
    prompt_to_count = {
        extract_prompt_text(p): p["expected_input_tokens"] for p in sample_prompts
    }
    mock_tok = MockPerfectTokenizer(prompt_to_count, chat_template=sample_chat_template)

    mock_auto = MagicMock()
    mock_auto.from_pretrained.return_value = mock_tok
    mock_transformers = MagicMock(AutoTokenizer=mock_auto)

    with patch.dict(sys.modules, {"transformers": mock_transformers}):
        result = audit_tokenization(
            sample_prompts,
            snapshot_root=synthetic_snapshot_dir,
            tokenizer_receipt=synthetic_tokenizer_receipt,
            custom_tokenizers=None,
        )

        assert result.status == STATUS_VERIFIED
        assert result.is_verified is True
        assert len(result.mismatches) == 0
        assert mock_auto.from_pretrained.call_count == 2


# ==============================================================================
# Category 8: Token Count Discrepancy Detection
# ==============================================================================


def test_single_token_count_mismatch_detected(
    sample_prompts: list[dict[str, Any]],
    synthetic_snapshot_dir: Path,
    synthetic_tokenizer_receipt: dict[str, Any],
    sample_chat_template: str,
) -> None:
    """When a tokenizer returns an unexpected token count, mismatch is recorded and status is FAIL."""
    target_prompt = sample_prompts[0]
    target_text = extract_prompt_text(target_prompt)
    expected_tokens = target_prompt["expected_input_tokens"]

    # Provide a mismatched count (+2 tokens) only for main7b
    prompt_to_count_perfect = {
        extract_prompt_text(p): p["expected_input_tokens"] for p in sample_prompts
    }
    prompt_to_count_mismatched = dict(prompt_to_count_perfect)
    prompt_to_count_mismatched[target_text] = expected_tokens + 2

    mock_tok_main = MockPerfectTokenizer(prompt_to_count_mismatched, chat_template=sample_chat_template)
    mock_tok_ext = MockPerfectTokenizer(prompt_to_count_perfect, chat_template=sample_chat_template)
    custom_tokenizers = {"main7b": mock_tok_main, "external3b": mock_tok_ext}

    result = audit_tokenization(
        sample_prompts,
        snapshot_root=synthetic_snapshot_dir,
        tokenizer_receipt=synthetic_tokenizer_receipt,
        custom_tokenizers=custom_tokenizers,
    )

    assert result.status == STATUS_FAIL
    assert result.is_verified is False
    assert len(result.mismatches) == 1
    mismatch = result.mismatches[0]
    assert mismatch.prompt_id == target_prompt["prompt_id"]
    assert mismatch.expected_input_tokens == expected_tokens
    assert mismatch.observed_input_tokens == expected_tokens + 2
    assert mismatch.diff == 2


def test_token_count_underflow_mismatch(
    sample_prompts: list[dict[str, Any]],
    synthetic_snapshot_dir: Path,
    synthetic_tokenizer_receipt: dict[str, Any],
    sample_chat_template: str,
) -> None:
    """When tokenizer count is lower than expected, diff is negative and recorded."""
    target_prompt = sample_prompts[1]
    target_text = extract_prompt_text(target_prompt)
    expected_tokens = target_prompt["expected_input_tokens"]

    prompt_to_count = {
        extract_prompt_text(p): p["expected_input_tokens"] for p in sample_prompts
    }
    prompt_to_count[target_text] = expected_tokens - 5

    mock_tok = MockPerfectTokenizer(prompt_to_count, chat_template=sample_chat_template)
    custom_tokenizers = {"main7b": mock_tok, "external3b": mock_tok}

    result = audit_tokenization(
        sample_prompts,
        snapshot_root=synthetic_snapshot_dir,
        tokenizer_receipt=synthetic_tokenizer_receipt,
        custom_tokenizers=custom_tokenizers,
    )

    assert result.status == STATUS_FAIL
    assert len(result.mismatches) == 1
    assert result.mismatches[0].diff == -5
    assert result.mismatches[0].observed_input_tokens == expected_tokens - 5


def test_multiple_token_count_mismatches_all_recorded(
    sample_prompts: list[dict[str, Any]],
    synthetic_snapshot_dir: Path,
    synthetic_tokenizer_receipt: dict[str, Any],
    sample_chat_template: str,
) -> None:
    """When multiple prompts mismatch, all are recorded in mismatches list."""
    prompt_to_count = {
        extract_prompt_text(p): p["expected_input_tokens"] + 1 for p in sample_prompts
    }
    mock_tok = MockPerfectTokenizer(prompt_to_count, chat_template=sample_chat_template)
    custom_tokenizers = {"main7b": mock_tok, "external3b": mock_tok}

    result = audit_tokenization(
        sample_prompts,
        snapshot_root=synthetic_snapshot_dir,
        tokenizer_receipt=synthetic_tokenizer_receipt,
        custom_tokenizers=custom_tokenizers,
    )

    assert result.status == STATUS_FAIL
    assert len(result.mismatches) == len(sample_prompts)
    for m in result.mismatches:
        assert m.diff == 1


# ==============================================================================
# Category 9: Snapshot Provenance & Receipt Validation
# ==============================================================================


def test_receipt_provenance_validation_success(
    synthetic_snapshot_dir: Path, synthetic_tokenizer_receipt: dict[str, Any]
) -> None:
    """Valid receipt and matching snapshot files pass provenance check."""
    ok, errors = verify_snapshot_provenance(synthetic_snapshot_dir, synthetic_tokenizer_receipt)
    assert ok is True
    assert errors == []


def test_receipt_provenance_detects_corrupted_file(
    synthetic_snapshot_dir: Path, synthetic_tokenizer_receipt: dict[str, Any]
) -> None:
    """Corrupted file content in snapshot is caught by provenance check."""
    target_file = synthetic_snapshot_dir / "main7b" / "tokenizer.json"
    target_file.write_text("corrupted content", encoding="utf-8")

    ok, errors = verify_snapshot_provenance(synthetic_snapshot_dir, synthetic_tokenizer_receipt)
    assert ok is False
    assert any("SHA256 mismatch" in e or "Size mismatch" in e for e in errors)


def test_receipt_provenance_detects_missing_file(
    synthetic_snapshot_dir: Path, synthetic_tokenizer_receipt: dict[str, Any]
) -> None:
    """Missing file declared in receipt is caught by provenance check."""
    target_file = synthetic_snapshot_dir / "external3b" / "vocab.json"
    target_file.unlink()

    ok, errors = verify_snapshot_provenance(synthetic_snapshot_dir, synthetic_tokenizer_receipt)
    assert ok is False
    assert any("Missing file" in e for e in errors)


# ==============================================================================
# Category 10: Real Dataset Integration Tests (against release-assets-v1)
# ==============================================================================


def test_real_prompt_bank_context_length_envelope(real_prompt_bank: list[dict[str, Any]]) -> None:
    """Verifies that all 1,344 real prompts satisfy the <= 8192 context limit."""
    violations = check_context_lengths(real_prompt_bank, max_context_length=8192)
    assert violations == [], f"Found unexpected context length violations: {violations}"
    max_context = max(p["expected_input_tokens"] + p["output_tokens_max"] for p in real_prompt_bank)
    assert max_context == 4608
    assert max_context <= 8192


def test_real_dataset_audit_without_snapshot_root_returns_inconclusive(
    real_prompt_bank: list[dict[str, Any]], real_tokenizer_receipt: dict[str, Any]
) -> None:
    """Real prompt-bank without snapshot_root gracefully returns INCONCLUSIVE."""
    result = audit_tokenization(real_prompt_bank, snapshot_root=None, tokenizer_receipt=real_tokenizer_receipt)
    assert result.status == STATUS_INCONCLUSIVE
    assert result.is_inconclusive is True
    assert result.is_verified is False
    assert len(result.context_length_violations) == 0
    assert result.total_prompts_checked == 1344


def test_real_dataset_audit_with_real_snapshots_offline(
    real_prompt_bank: list[dict[str, Any]], real_snapshot_root: Path, real_tokenizer_receipt: dict[str, Any]
) -> None:
    """Real snapshots audited in environment without transformers returns INCONCLUSIVE without crashing."""
    result = audit_tokenization(real_prompt_bank, snapshot_root=real_snapshot_root, tokenizer_receipt=real_tokenizer_receipt)
    # Since transformers is not installed in the standard environment, this must return INCONCLUSIVE
    assert result.status == STATUS_INCONCLUSIVE
    assert result.is_inconclusive is True
    assert result.total_prompts_checked == 1344
    assert len(result.context_length_violations) == 0


def test_real_snapshots_byte_integrity_against_receipt(
    real_snapshot_root: Path, real_tokenizer_receipt: dict[str, Any]
) -> None:
    """All 8 files per model in real snapshots match byte-exact SHA-256 and size in receipt."""
    ok, errors = verify_snapshot_provenance(real_snapshot_root, real_tokenizer_receipt)
    assert ok is True, f"Provenance verification failed on real assets: {errors}"


def test_real_snapshots_chat_template_hashes(real_snapshot_root: Path) -> None:
    """Chat template in real snapshots hashes to exact pinned digest cd8e9439..."""
    for m in PINNED_MODELS:
        cfg_path = real_snapshot_root / m / "tokenizer_config.json"
        assert cfg_path.is_file(), f"Missing config for {m}"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        template = cfg.get("chat_template")
        assert isinstance(template, str)
        digest = hashlib.sha256(template.encode("utf-8")).hexdigest()
        assert digest == PINNED_CHAT_TEMPLATE_SHA256, f"Hash mismatch in {m}: got {digest}"


def test_real_snapshots_revisions(real_snapshot_root: Path) -> None:
    """Revision files in real snapshots match exact pinned revisions."""
    for m, expected_rev in PINNED_REVISIONS.items():
        rev_path = real_snapshot_root / m / "REVISION"
        assert rev_path.is_file(), f"Missing REVISION file for {m}"
        content = rev_path.read_text(encoding="utf-8").strip()
        assert content == expected_rev, f"Revision mismatch in {m}: expected {expected_rev}, got {content}"


# ==============================================================================
# Category 11: Edge Cases and Defensive Input Handling
# ==============================================================================


def test_audit_empty_prompts(synthetic_snapshot_dir: Path) -> None:
    """Empty prompt list returns INCONCLUSIVE or 0-checked result without crashing."""
    result = audit_tokenization([], snapshot_root=synthetic_snapshot_dir, fixture_mode=True)
    assert result.total_prompts_checked == 0
    assert result.is_inconclusive is True


def test_extract_prompt_text_fallback_keys() -> None:
    """extract_prompt_text resolves 'messages', 'text', and 'prompt' keys with NFC normalization."""
    # 1. messages format
    p1 = {"messages": [{"role": "user", "content": "hello world"}]}
    assert extract_prompt_text(p1) == "hello world"

    # 2. text key
    p2 = {"text": "direct text"}
    assert extract_prompt_text(p2) == "direct text"

    # 3. prompt key
    p3 = {"prompt": "prompt field text"}
    assert extract_prompt_text(p3) == "prompt field text"

    # 4. invalid record raises ValueError
    with pytest.raises(ValueError, match="unable to extract prompt text"):
        extract_prompt_text({"foo": "bar"})

    # 5. non-string content raises ValueError
    with pytest.raises(ValueError, match="messages content must be str"):
        extract_prompt_text({"messages": [{"role": "user", "content": 123}]})


def test_result_to_dict_roundtrip() -> None:
    """Verifies that to_dict produces JSON-serializable output containing all required keys."""
    res = TokenizerAuditResult(
        status=STATUS_VERIFIED,
        mismatches=[],
        template_sha256_verified=True,
        revision_verified=True,
        context_length_violations=[],
        details="All passed",
        total_prompts_checked=10,
        models_checked=("main7b", "external3b"),
        provenance_verified=True,
    )
    d = res.to_dict()
    serialized = json.dumps(d)
    deserialized = json.loads(serialized)
    assert deserialized["status"] == STATUS_VERIFIED
    assert deserialized["total_prompts_checked"] == 10
    assert deserialized["is_verified"] is True
    assert deserialized["is_inconclusive"] is False


# ==============================================================================
# Category 12: Adversarial & Hostile Filesystem Regressions (Iteration 2)
# ==============================================================================


def test_binary_non_utf8_revision_returns_inconclusive(
    sample_prompts: list[dict[str, Any]],
    synthetic_snapshot_dir: Path,
    synthetic_tokenizer_receipt: dict[str, Any],
) -> None:
    """Binary non-UTF8 bytes in REVISION returns INCONCLUSIVE without unhandled UnicodeDecodeError."""
    rev_path = synthetic_snapshot_dir / "main7b" / "REVISION"
    # Write corrupt non-UTF-8 binary bytes (invalid start byte 0x80)
    rev_path.write_bytes(b"\x80\xff\xfe\xfd\x00\x01\x81")

    result = audit_tokenization(
        sample_prompts,
        snapshot_root=synthetic_snapshot_dir,
        tokenizer_receipt=synthetic_tokenizer_receipt,
    )
    assert result.status == STATUS_INCONCLUSIVE
    assert result.is_inconclusive is True
    assert result.is_verified is False
    assert result.revision_verified is False
    assert "REVISION" in result.details
    assert "INCONCLUSIVE" in result.details


def test_unreadable_revision_returns_inconclusive(
    sample_prompts: list[dict[str, Any]],
    synthetic_snapshot_dir: Path,
    synthetic_tokenizer_receipt: dict[str, Any],
) -> None:
    """Unreadable permissions (chmod 0o000) on REVISION returns INCONCLUSIVE without unhandled PermissionError."""
    rev_path = synthetic_snapshot_dir / "main7b" / "REVISION"
    rev_path.chmod(0o000)
    try:
        # Check if platform/filesystem enforces read permission restrictions
        try:
            rev_path.read_text(encoding="utf-8")
            is_unreadable = False
        except (PermissionError, OSError):
            is_unreadable = True

        if not is_unreadable:
            pytest.skip(
                "Filesystem does not enforce chmod 0o000 read restrictions (running as root or unsupported filesystem)"
            )

        result = audit_tokenization(
            sample_prompts,
            snapshot_root=synthetic_snapshot_dir,
            tokenizer_receipt=synthetic_tokenizer_receipt,
        )
        assert result.status == STATUS_INCONCLUSIVE
        assert result.is_inconclusive is True
        assert result.is_verified is False
        assert result.revision_verified is False
        assert "REVISION" in result.details
    finally:
        # Guarantee permission restoration so pytest tmp_path fixture teardown succeeds
        rev_path.chmod(0o644)


def test_verify_snapshot_provenance_handles_unreadable_file(
    synthetic_snapshot_dir: Path,
    synthetic_tokenizer_receipt: dict[str, Any],
) -> None:
    """Unreadable snapshot file in verify_snapshot_provenance returns ok=False without unhandled PermissionError."""
    target_path = synthetic_snapshot_dir / "main7b" / "REVISION"
    target_path.chmod(0o000)
    try:
        try:
            target_path.read_bytes()
            is_unreadable = False
        except (PermissionError, OSError):
            is_unreadable = True

        if not is_unreadable:
            pytest.skip("Filesystem does not enforce chmod 0o000 read restrictions")

        ok, errors = verify_snapshot_provenance(
            synthetic_snapshot_dir, synthetic_tokenizer_receipt
        )
        assert ok is False
        assert len(errors) > 0
        assert any(
            "REVISION" in e
            and (
                "read" in e.lower()
                or "permission" in e.lower()
                or "denied" in e.lower()
            )
            for e in errors
        )
    finally:
        target_path.chmod(0o644)


def test_verify_snapshot_provenance_rejects_empty_or_missing_models(
    synthetic_snapshot_dir: Path,
    synthetic_tokenizer_receipt: dict[str, Any],
) -> None:
    """Empty snapshot_inputs or missing pinned models returns ok=False and descriptive errors."""
    # 1. Empty snapshot_inputs dictionary must fail and report missing pinned models
    ok_empty, errors_empty = verify_snapshot_provenance(
        synthetic_snapshot_dir, {"snapshot_inputs": {}}
    )
    assert ok_empty is False
    assert len(errors_empty) >= 2
    assert any("main7b" in e for e in errors_empty)
    assert any("external3b" in e for e in errors_empty)

    # 2. Receipt with snapshot_inputs omitted completely
    ok_no_key, errors_no_key = verify_snapshot_provenance(
        synthetic_snapshot_dir, {}
    )
    assert ok_no_key is False
    assert len(errors_no_key) >= 2
    assert any("main7b" in e for e in errors_no_key)
    assert any("external3b" in e for e in errors_no_key)

    # 3. Partial receipt: main7b present, external3b missing
    partial_receipt = {
        "snapshot_inputs": {
            "main7b": synthetic_tokenizer_receipt["snapshot_inputs"]["main7b"]
        }
    }
    ok_partial, errors_partial = verify_snapshot_provenance(
        synthetic_snapshot_dir, partial_receipt
    )
    assert ok_partial is False
    assert any("external3b" in e for e in errors_partial)

    # 4. Non-dict snapshot_inputs must also fail cleanly
    ok_non_dict, errors_non_dict = verify_snapshot_provenance(
        synthetic_snapshot_dir, {"snapshot_inputs": ["not", "a", "dict"]}
    )
    assert ok_non_dict is False
    assert any("not a dict" in e for e in errors_non_dict)


def test_audit_tokenization_handles_malformed_prompt_record(
    synthetic_snapshot_dir: Path,
    synthetic_tokenizer_receipt: dict[str, Any],
    sample_chat_template: str,
) -> None:
    """Prompt record missing text/messages keys returns status=STATUS_FAIL without unhandled ValueError."""
    # Case A: Record missing 'messages', 'text', and 'prompt' keys
    malformed_prompts = [
        {
            "prompt_id": "malformed_prompt_001",
            "model_id": "main7b",
            "split": "TRAIN",
            "expected_input_tokens": 32,
            "output_tokens_max": 16,
        }
    ]
    custom_tokenizers = {
        "main7b": MockPerfectTokenizer(chat_template=sample_chat_template),
        "external3b": MockPerfectTokenizer(chat_template=sample_chat_template),
    }

    result = audit_tokenization(
        malformed_prompts,
        snapshot_root=synthetic_snapshot_dir,
        tokenizer_receipt=synthetic_tokenizer_receipt,
        custom_tokenizers=custom_tokenizers,
        fixture_mode=False,
    )
    assert result.status == STATUS_FAIL
    assert result.is_verified is False
    assert "FAIL" in result.details
    assert any(
        term in result.details.lower()
        for term in ("malformed", "prompt extraction", "unable to extract", "keys")
    )

    # Case B: Record with invalid messages content type (non-string int)
    malformed_prompts_bad_content = [
        {
            "prompt_id": "malformed_prompt_002",
            "model_id": "main7b",
            "split": "TRAIN",
            "expected_input_tokens": 32,
            "output_tokens_max": 16,
            "messages": [{"role": "user", "content": 12345}],
        }
    ]
    result_bad_content = audit_tokenization(
        malformed_prompts_bad_content,
        snapshot_root=synthetic_snapshot_dir,
        tokenizer_receipt=synthetic_tokenizer_receipt,
        custom_tokenizers=custom_tokenizers,
        fixture_mode=False,
    )
    assert result_bad_content.status == STATUS_FAIL
    assert result_bad_content.is_verified is False
    assert "FAIL" in result_bad_content.details


def test_real_dataset_retained_snapshot_bpe_qualification_verified(
    real_prompt_bank: list[dict[str, Any]],
    real_snapshot_root: Path,
    real_tokenizer_receipt: dict[str, Any],
) -> None:
    """Verifies all 1,344 real prompts recount to exact expected_input_tokens using retained Qwen2 BPE snapshots."""
    from analysis.datasets.v2_tokenizer import audit_retained_snapshot_bpe

    # 1. Direct retained snapshot BPE audit returns LOCAL_TOKENIZER_VERIFIED
    bpe_result = audit_retained_snapshot_bpe(
        real_prompt_bank,
        snapshot_root=real_snapshot_root,
        tokenizer_receipt=real_tokenizer_receipt,
    )
    assert bpe_result.status == STATUS_VERIFIED
    assert bpe_result.is_verified is True
    assert bpe_result.total_prompts_checked == 1344
    assert bpe_result.mismatches == []
    assert bpe_result.context_length_violations == []
    assert bpe_result.template_sha256_verified is True
    assert bpe_result.revision_verified is True
    assert bpe_result.provenance_verified is True
    assert (
        bpe_result.chat_template_sha256
        == "cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f"
    )

    # 2. Standard audit_tokenization without transformers installed records retained BPE recount as VERIFIED
    # while keeping official AutoTokenizer loader and BPE-vs-AutoTokenizer cross-check INCONCLUSIVE_TOKENIZER_UNAVAILABLE.
    std_result = audit_tokenization(
        real_prompt_bank,
        snapshot_root=real_snapshot_root,
        tokenizer_receipt=real_tokenizer_receipt,
    )
    assert std_result.retained_snapshot_bpe_verified is True
    assert std_result.retained_snapshot_bpe_status == "RETAINED_SNAPSHOT_BPE_VERIFIED"
    assert std_result.retained_snapshot_bpe_prompts_checked == 1344
    assert std_result.retained_snapshot_bpe_mismatches == []
    assert std_result.status == STATUS_INCONCLUSIVE
    assert std_result.autotokenizer_loader_status == STATUS_INCONCLUSIVE
    assert std_result.bpe_autotokenizer_equivalence_status == STATUS_INCONCLUSIVE
    assert std_result.bpe_autotokenizer_equivalence_verified is False


def test_verify_bpe_against_autotokenizer_inconclusive_and_mocked(
    real_prompt_bank: list[dict[str, Any]],
    real_snapshot_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies verify_bpe_against_autotokenizer reports INCONCLUSIVE when transformers is absent, and checks parity when mocked."""
    import sys
    from types import ModuleType

    from analysis.datasets.v2_tokenizer import (
        load_retained_qwen2_bpe_tokenizer,
        verify_bpe_against_autotokenizer,
    )

    sample_prompts = real_prompt_bank[:8]

    # 1. Without transformers installed -> INCONCLUSIVE_TOKENIZER_UNAVAILABLE (never VERIFIED)
    monkeypatch.setitem(sys.modules, "transformers", None)
    status, verified, mismatches, details = verify_bpe_against_autotokenizer(
        sample_prompts, real_snapshot_root
    )
    assert status == STATUS_INCONCLUSIVE
    assert verified is False
    assert mismatches == []
    assert "INCONCLUSIVE_TOKENIZER_UNAVAILABLE" in details

    # 2. With mocked AutoTokenizer delegating to Qwen2RetainedBPETokenizer -> LOCAL_TOKENIZER_VERIFIED
    fake_tf = ModuleType("transformers")

    class _FakeAutoTokenizer:
        @staticmethod
        def from_pretrained(
            path: str, local_files_only: bool = False, trust_remote_code: bool = True
        ) -> Any:
            assert local_files_only is True
            assert trust_remote_code is False
            return load_retained_qwen2_bpe_tokenizer(path)

    fake_tf.AutoTokenizer = _FakeAutoTokenizer  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "transformers", fake_tf)

    status_ok, verified_ok, mismatches_ok, details_ok = verify_bpe_against_autotokenizer(
        sample_prompts, real_snapshot_root
    )
    assert status_ok == STATUS_VERIFIED
    assert verified_ok is True
    assert mismatches_ok == []
    assert "LOCAL_TOKENIZER_VERIFIED" in details_ok

    # 3. With mocked AutoTokenizer returning off-by-one token IDs -> FAIL
    class _MismatchTokenizer:
        def __init__(self, path: str) -> None:
            self._inner = load_retained_qwen2_bpe_tokenizer(path)
            self.chat_template = self._inner.chat_template

        def apply_chat_template(self, messages: list[dict[str, str]], **kwargs: Any) -> list[int]:
            ids = self._inner.apply_chat_template(messages, **kwargs)
            return [*ids, 999999]

    class _BadAutoTokenizer:
        @staticmethod
        def from_pretrained(
            path: str, local_files_only: bool = False, trust_remote_code: bool = True
        ) -> Any:
            return _MismatchTokenizer(path)

    fake_tf.AutoTokenizer = _BadAutoTokenizer  # type: ignore[attr-defined]
    status_bad, verified_bad, mismatches_bad, details_bad = verify_bpe_against_autotokenizer(
        sample_prompts, real_snapshot_root
    )
    assert status_bad == STATUS_FAIL
    assert verified_bad is False
    assert len(mismatches_bad) == len(sample_prompts)
    assert "FAIL" in details_bad

    # 4. Same token count L but altered token IDs -> audit_tokenization MUST fail closed
    class _SameCountDifferentIdsTokenizer:
        def __init__(self, path: str) -> None:
            self._inner = load_retained_qwen2_bpe_tokenizer(path)
            self.chat_template = self._inner.chat_template

        def apply_chat_template(self, messages: list[dict[str, str]], **kwargs: Any) -> list[int]:
            assert kwargs.get("tools") is None
            assert kwargs.get("return_dict") is False
            ids = self._inner.apply_chat_template(messages, **kwargs)
            return [tid ^ 1 for tid in ids]

    class _SameCountBadAutoTokenizer:
        @staticmethod
        def from_pretrained(
            path: str, local_files_only: bool = False, trust_remote_code: bool = True
        ) -> Any:
            return _SameCountDifferentIdsTokenizer(path)

    fake_tf.AutoTokenizer = _SameCountBadAutoTokenizer  # type: ignore[attr-defined]
    audit_bad = audit_tokenization(
        sample_prompts,
        snapshot_root=real_snapshot_root,
    )
    assert audit_bad.status == STATUS_FAIL
    assert audit_bad.is_verified is False
    assert audit_bad.bpe_autotokenizer_equivalence_status == STATUS_FAIL
    assert audit_bad.bpe_autotokenizer_equivalence_verified is False
    assert len(audit_bad.bpe_autotokenizer_mismatches) == len(sample_prompts)


def test_retained_bpe_preserves_hash_prefixed_merges_and_unicode_letters(
    real_snapshot_root: Path,
) -> None:
    """Regression test: merges.txt lines starting with '#' (except #version) must be preserved and Unicode letters tokenized as words."""
    from analysis.datasets.v2_tokenizer import load_retained_qwen2_bpe_tokenizer

    tok = load_retained_qwen2_bpe_tokenizer(real_snapshot_root / "main7b")
    # Exact 151,387 merges in Qwen2.5 merges.txt (including 96 '#'-prefixed merges)
    assert len(tok.bpe_ranks) == 151387
    assert ("#", "#") in tok.bpe_ranks
    assert ("##", "##") in tok.bpe_ranks
    assert ("#", "include") in tok.bpe_ranks

    # "####" must merge into single token "####" via ('#', '#') and ('##', '##')
    assert tok.encode("####") == [tok.vocab["####"]]

    # Unicode letters must match word branch of _PRE_PAT and partition losslessly
    unicode_ids = tok.encode("café résumé naïve Ω #include ## Heading")
    assert len(unicode_ids) > 0


def test_retained_bpe_chat_template_validation_and_empty_receipt_fail_closed(
    real_snapshot_root: Path,
    sample_prompts: list[dict[str, Any]],
) -> None:
    """Regression test: apply_chat_template must use self.chat_template and tokenizer_receipt={} must fail closed."""
    from analysis.datasets.v2_tokenizer import load_retained_qwen2_bpe_tokenizer

    tok = load_retained_qwen2_bpe_tokenizer(real_snapshot_root / "main7b")
    baseline_ids = tok.apply_chat_template([{"role": "user", "content": "Hello"}])

    # Altering the system prompt inside self.chat_template changes the encoded token IDs
    tok.chat_template = tok.chat_template.replace(
        "You are Qwen, created by Alibaba Cloud. You are a helpful assistant.",
        "You are a custom verification system assistant.",
    )
    custom_ids = tok.apply_chat_template([{"role": "user", "content": "Hello"}])
    assert custom_ids != baseline_ids

    # Corrupting self.chat_template must fail closed with ValueError
    tok.chat_template = "invalid template without im_start"
    with pytest.raises(ValueError, match="chat_template"):
        tok.apply_chat_template([{"role": "user", "content": "Hello"}])

    # Passing an empty dict tokenizer_receipt={} must NOT be skipped as truthy False
    empty_receipt_res = audit_tokenization(
        sample_prompts,
        snapshot_root=real_snapshot_root,
        tokenizer_receipt={},
    )
    assert empty_receipt_res.status == STATUS_FAIL
    assert empty_receipt_res.provenance_verified is False


def test_retained_bpe_unicode_numbers_and_rust_parity_guard(
    real_snapshot_root: Path,
    real_tokenizer_receipt: dict[str, Any],
) -> None:
    """Regression test for Bug 1, Bug 2, and Bug 5:
    - Non-ASCII decimal digits (Nd) and superscripts/numerals (No/Nl) partition losslessly as \\p{N}.
    - _rust_tokenizer parity guard fails closed when Rust token IDs diverge.
    - verify_snapshot_provenance rejects path traversal, revision mismatch, and inventory hash tampering.
    """
    from analysis.datasets.v2_tokenizer import load_retained_qwen2_bpe_tokenizer

    tok = load_retained_qwen2_bpe_tokenizer(real_snapshot_root / "main7b")
    assert isinstance(tok.rust_tokenizer_available, bool)

    # Non-ASCII Nd ('٠' U+0660, '０' U+FF10) must not crash _encode_chunk and must split as single \p{N} pieces
    assert tok._PRE_PAT.findall("٠０") == ["٠", "０"]
    assert len(tok.encode("٠０123")) > 0

    # Non-decimal Unicode numbers ('²' U+00B2, '①' U+2460, 'Ⅳ' U+2163) must split as \p{N}, not merge into \p{L}+
    assert tok._PRE_PAT.findall("x²①Ⅳ") == ["x", "²", "①", "Ⅳ"]
    assert len(tok.encode("x² + y² = z²")) > 0

    # When _rust_tokenizer is attached, divergent IDs must raise ValueError
    fake_rust = MagicMock()
    fake_rust.encode.return_value = MagicMock(ids=[999999])
    tok._rust_tokenizer = fake_rust
    with pytest.raises(ValueError, match="diverged from Rust"):
        tok.encode("hello")
    tok._rust_tokenizer = None

    # verify_snapshot_provenance must reject tampered snapshot_inventory_sha256 on real receipt
    bad_inv_receipt = copy.deepcopy(real_tokenizer_receipt)
    bad_inv_receipt["snapshot_inventory_sha256"] = "f" * 64
    ok_inv, errs_inv = verify_snapshot_provenance(real_snapshot_root, bad_inv_receipt)
    assert ok_inv is False
    assert any("snapshot_inventory_sha256 mismatch" in e for e in errs_inv)

    # verify_snapshot_provenance must reject configured_revision != snapshot_revision
    bad_rev_receipt = copy.deepcopy(real_tokenizer_receipt)
    bad_rev_receipt["snapshot_inputs"]["main7b"]["configured_revision"] = "0" * 40
    ok_rev, errs_rev = verify_snapshot_provenance(real_snapshot_root, bad_rev_receipt)
    assert ok_rev is False
    assert any("configured_revision" in e for e in errs_rev)

    # verify_snapshot_provenance must reject path traversal in file path
    bad_path_receipt = copy.deepcopy(real_tokenizer_receipt)
    bad_path_receipt["snapshot_inputs"]["main7b"]["files"][0]["path"] = "../outside.txt"
    ok_path, errs_path = verify_snapshot_provenance(real_snapshot_root, bad_path_receipt)
    assert ok_path is False
    assert any("Invalid or unsafe relative path" in e for e in errs_path)


def test_tokenizer_audit_result_slots_and_dict_serialization() -> None:
    """Verifies Python 3.12 slots=True compatibility, dict mapping, and JSON serializability for TokenizerAuditResult."""
    mismatch = TokenMismatchRecord(
        prompt_id="p-tok",
        model_id="main7b",
        split="TRAIN",
        expected_input_tokens=64,
        observed_input_tokens=65,
        diff=1,
        prompt_sha256="tmpl-hash",
    )
    violation = ContextLengthViolationRecord(
        prompt_id="p-viol",
        model_id="main7b",
        split="TRAIN",
        input_tokens=9000,
        output_tokens_max=1000,
        total_context_tokens=10000,
        context_limit=8192,
        excess_tokens=1808,
    )
    res = TokenizerAuditResult(
        status=STATUS_VERIFIED,
        mismatches=[mismatch],
        template_sha256_verified=True,
        revision_verified=True,
        context_length_violations=[violation],
        details="Sample details",
        total_prompts_checked=5,
        models_checked=("main7b", "external3b"),
        provenance_verified=True,
    )
    # 1. Verify slots=True mechanism
    assert hasattr(res, "__slots__")
    assert "__dict__" not in dir(res)

    # 2. Verify _DictAccessMixin mapping protocol
    assert res["status"] == STATUS_VERIFIED
    assert "provenance_verified" in res
    assert res.get("details") == "Sample details"
    assert res.get("missing_key", "default") == "default"
    with pytest.raises(KeyError):
        _ = res["missing_key"]

    # 3. Verify .to_dict() executes without super() MRO TypeError under Python 3.12
    d = res.to_dict()
    assert isinstance(d, dict)
    assert d["status"] == STATUS_VERIFIED
    assert d["models_checked"] == ["main7b", "external3b"]
    assert isinstance(d["models_checked"], list)
    assert d["is_inconclusive"] is False
    assert d["is_verified"] is False  # False because mismatches is not empty

    # 4. Verify JSON serializability
    serialized = json.dumps(d)
    roundtrip = json.loads(serialized)
    assert roundtrip["status"] == STATUS_VERIFIED
    assert roundtrip["models_checked"] == ["main7b", "external3b"]

    # 5. Verify immutability (frozen=True)
    with pytest.raises(FrozenInstanceError):
        res.status = "MUTATED"  # type: ignore[misc]

