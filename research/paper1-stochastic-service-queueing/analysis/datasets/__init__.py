"""Dataset loaders and audit tools for Paper 1 synthetic workloads."""

import importlib
from typing import Any

from analysis.datasets.v2_cardinality import (
    AttemptLineageRecord,
    AttemptLineageSummaryRecord,
    CampaignScheduleAuditResult,
    CardinalityAuditResult,
    LineageAuditResult,
    PilotCoverageReport,
    UnexercisedPromptRecord,
    audit_campaign_schedule_lineage,
    audit_cardinality,
    audit_lineage,
    audit_pilot_lineage,
)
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
from analysis.datasets.v2_loader import (
    AssetFileRecord,
    AssetLoaderError,
    CorruptedJsonlLineError,
    DigestMismatchError,
    DuplicatePromptIdError,
    FileMutatedDuringReadError,
    MalformedAssetError,
    MalformedJsonError,
    MissingAssetFileError,
    NonRegularFileError,
    SymlinkSecurityError,
    V2AssetBundle,
    read_v2_assets,
    stream_inventory_records,
)
from analysis.datasets.v2_tokenizer import (
    DEFAULT_MAX_CONTEXT_LEN,
    PINNED_CHAT_TEMPLATE_SHA256,
    PINNED_MODELS,
    PINNED_REVISIONS,
    STATUS_FAIL,
    STATUS_INCONCLUSIVE,
    STATUS_VERIFIED,
    ContextLengthViolationRecord,
    Qwen2RetainedBPETokenizer,
    RevisionMismatchRecord,
    TemplateMismatchRecord,
    TokenizerAuditResult,
    TokenMismatchRecord,
    audit_retained_snapshot_bpe,
    audit_tokenization,
    check_context_lengths,
    load_retained_qwen2_bpe_tokenizer,
    verify_bpe_against_autotokenizer,
    verify_model_revision,
    verify_snapshot_provenance,
    verify_template_sha256,
)

_CLI_EXPORTS = frozenset({
    "ALL_ARTIFACT_NAMES", "BANK_INVENTORY_CSV", "DUPLICATE_REVIEW_CSV", "EXIT_AUDIT_FAILED",
    "EXIT_CLI_ERROR", "EXIT_SUCCESS", "LINEAGE_SUMMARY_CSV", "PROVENANCE_JSON", "REPORT_JSON",
    "REPORT_MD", "STATUS_FAIL_STR", "STATUS_INCONCLUSIVE_STR", "STATUS_PASS", "build_parser",
    "cli", "main", "run_v2_dataset_audit",
})


def __getattr__(name: str) -> Any:
    if name in _CLI_EXPORTS:
        _cli = importlib.import_module("analysis.datasets.cli")
        return _cli if name == "cli" else getattr(_cli, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "ALL_ARTIFACT_NAMES", "BANK_INVENTORY_CSV", "DEFAULT_MAX_CONTEXT_LEN", "DUPLICATE_REVIEW_CSV",
    "EXIT_AUDIT_FAILED", "EXIT_CLI_ERROR", "EXIT_SUCCESS", "LINEAGE_SUMMARY_CSV",
    "PINNED_CHAT_TEMPLATE_SHA256", "PINNED_MODELS", "PINNED_REVISIONS", "PROVENANCE_JSON",
    "REPORT_JSON", "REPORT_MD", "STATUS_FAIL", "STATUS_FAIL_STR", "STATUS_INCONCLUSIVE",
    "STATUS_INCONCLUSIVE_STR", "STATUS_PASS", "STATUS_VERIFIED", "AssetFileRecord",
    "AssetLoaderError", "AttemptLineageRecord", "AttemptLineageSummaryRecord",
    "CampaignScheduleAuditResult", "CardinalityAuditResult", "ContentGroupSummary",
    "ContextLengthViolationRecord", "CorruptedJsonlLineError", "CrossSplitDuplicateRecord",
    "DigestMismatchError", "DuplicateAuditResult", "DuplicatePromptIdError",
    "FileMutatedDuringReadError", "HashMismatchRecord", "JaccardPairRecord", "LineageAuditResult",
    "MalformedAssetError", "MalformedJsonError", "MissingAssetFileError", "NonRegularFileError",
    "PilotCoverageReport", "Qwen2RetainedBPETokenizer", "RevisionMismatchRecord",
    "SymlinkSecurityError", "TemplateMismatchRecord", "TokenMismatchRecord",
    "TokenizerAuditResult", "UnexercisedPromptRecord", "V2AssetBundle",
    "WithinModelDuplicateRecord", "audit_campaign_schedule_lineage", "audit_cardinality",
    "audit_duplicates", "audit_lineage", "audit_pilot_lineage", "audit_retained_snapshot_bpe",
    "audit_tokenization", "build_parser", "check_context_lengths", "classify_similarity_pair",
    "compute_jaccard_similarity", "compute_prompt_hash", "extract_character_5grams",
    "extract_prompt_text", "get_threshold_band", "load_retained_qwen2_bpe_tokenizer", "main",
    "read_v2_assets", "run_v2_dataset_audit", "scan_jaccard_similarity",
    "stream_inventory_records", "verify_bpe_against_autotokenizer", "verify_model_revision",
    "verify_snapshot_provenance", "verify_template_sha256",
]
