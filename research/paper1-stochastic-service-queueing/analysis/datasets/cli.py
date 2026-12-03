"""Reproducible reporting CLI and staged artifact publication for Paper 1 V2 dataset audit."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from analysis.datasets.v2_cardinality import (
    AttemptLineageSummaryRecord,
    CampaignScheduleAuditResult,
    CardinalityAuditResult,
    LineageAuditResult,
    audit_campaign_schedule_lineage,
    audit_cardinality,
    audit_pilot_lineage,
)
from analysis.datasets.v2_duplicates import (
    DuplicateAuditResult,
    JaccardPairRecord,
    audit_duplicates,
)
from analysis.datasets.v2_loader import V2AssetBundle, read_v2_assets
from analysis.datasets.v2_tokenizer import (
    STATUS_FAIL,
    STATUS_INCONCLUSIVE,
    TokenizerAuditResult,
    audit_tokenization,
)

REPORT_JSON = "v2-audit-report.json"
REPORT_MD = "v2-audit-report.md"
BANK_INVENTORY_CSV = "v2-bank-inventory.csv"
LINEAGE_SUMMARY_CSV = "v2-attempt-lineage-summary.csv"
DUPLICATE_REVIEW_CSV = "v2-duplicate-review.csv"
PROVENANCE_JSON = "v2-audit-provenance.json"

ALL_ARTIFACT_NAMES: tuple[str, ...] = (
    REPORT_JSON,
    REPORT_MD,
    BANK_INVENTORY_CSV,
    LINEAGE_SUMMARY_CSV,
    DUPLICATE_REVIEW_CSV,
    PROVENANCE_JSON,
)

EXIT_SUCCESS = 0
EXIT_AUDIT_FAILED = 1
EXIT_CLI_ERROR = 2

STATUS_PASS = "PASS"
STATUS_FAIL_STR = "FAIL"
STATUS_INCONCLUSIVE_STR = "INCONCLUSIVE"


def get_git_commit(cwd: Path | None = None) -> str:
    """Retrieves current git commit hash, or 'UNKNOWN_COMMIT' on failure."""
    try:
        res = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=cwd or Path.cwd(),
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip()
    except (subprocess.SubprocessError, OSError):
        return "UNKNOWN_COMMIT"


def get_git_status_dirty(cwd: Path | None = None) -> bool:
    """Returns True if git working tree has uncommitted modifications, else False."""
    try:
        res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=cwd or Path.cwd(),
            capture_output=True,
            text=True,
            check=True,
        )
        return bool(res.stdout.strip())
    except (subprocess.SubprocessError, OSError):
        return False


def build_parser() -> argparse.ArgumentParser:
    """Builds the argument parser for the dataset audit CLI."""
    parser = argparse.ArgumentParser(
        prog="paper1-dataset-audit",
        description="Paper 1 V2 Dataset Audit & Reproducible Reporting CLI",
    )
    parser.add_argument(
        "--asset-root",
        type=Path,
        required=True,
        help="Path to release assets root directory (e.g. environment/nvidia/release-assets-v1)",
    )
    parser.add_argument(
        "--campaign-config",
        type=Path,
        required=True,
        help="Path to campaign configuration file (e.g. configs/nvidia-campaign-v2-pilot.toml)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="Directory where the 6 reproducible audit artifacts will be saved",
    )
    parser.add_argument(
        "--snapshot-root",
        type=Path,
        default=None,
        help="Optional path to tokenizer snapshot directory",
    )
    parser.add_argument(
        "--allow-inconclusive-tokenizer",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Whether to treat inconclusive tokenizer status as non-failing exit code 0 (default: True)",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        default=False,
        help=(
            "Overwrite pre-existing audit artifacts in output-dir via best-effort two-step "
            "directory replacement (not crash-safe; default: False)"
        ),
    )
    return parser


def check_existing_artifacts(output_dir: Path, overwrite: bool) -> list[str]:
    """Returns list of existing target artifacts in output_dir, raising FileExistsError if overwrite is False."""
    if not output_dir.exists():
        return []
    collisions = [name for name in ALL_ARTIFACT_NAMES if (output_dir / name).exists()]
    if collisions and not overwrite:
        raise FileExistsError(
            f"Target artifacts already exist in {output_dir} and --overwrite is False: {', '.join(collisions)}"
        )
    return collisions


def format_bank_inventory_csv(prompts: Sequence[dict[str, Any]]) -> str:
    """Formats prompt bank inventory as CSV text, sorted by prompt_id."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([
        "prompt_id", "model_id", "split", "task_class", "target_tokens", "variant_id",
        "prompt_text_sha256", "expected_input_tokens", "output_tokens_max", "content_group_id",
    ])
    for p in sorted(prompts, key=lambda p: str(p.get("prompt_id", ""))):
        exp_tokens = p.get("expected_input_tokens", 0)
        var_id = p.get("variant_id") or f"var-{p.get('variant_index', 0):02d}"
        sha = p.get("prompt_sha256") or p.get("prompt_text_sha256")
        if not sha:
            content = next(
                (m.get("content", "") for m in p.get("messages", []) if isinstance(m, dict) and m.get("role") == "user"),
                "",
            )
            sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
        grp_id = p.get("content_group_id") or p.get("prompt_group_id") or ""
        writer.writerow([
            p.get("prompt_id", ""), p.get("model_id", ""), p.get("split", ""),
            p.get("task_class", ""), exp_tokens, var_id, sha, exp_tokens,
            p.get("output_tokens_max", 0), grp_id,
        ])
    return buf.getvalue()


def format_attempt_lineage_summary_csv(summaries: Sequence[AttemptLineageSummaryRecord]) -> str:
    """Formats attempt lineage summaries as CSV text."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([
        "run_id", "phase", "total_attempts", "unique_prompts_exercised",
        "dual_cap_valid", "resolution_ok",
    ])
    for s in sorted(summaries, key=lambda s: (s.run_id, s.phase)):
        unique_prompts = (
            s.unique_prompts_exercised
            if s.unique_prompts_exercised is not None
            else s.resolved_attempts
        )
        writer.writerow([
            s.run_id,
            s.phase,
            s.total_attempts,
            unique_prompts,
            s.dual_cap_violations == 0,
            s.resolved_attempts == s.total_attempts and s.identity_agreements == s.total_attempts,
        ])
    return buf.getvalue()


def format_duplicate_review_csv(pairs: Sequence[JaccardPairRecord]) -> str:
    """Formats high-similarity pairs as CSV text, sorted by pair_id."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([
        "pair_id", "prompt_id_a", "prompt_id_b", "split_a", "split_b", "task_class_a",
        "task_class_b", "target_a", "target_b", "jaccard_5gram", "threshold_band", "classification",
    ])
    for pair in sorted(pairs, key=lambda p: p.pair_id):
        writer.writerow([
            pair.pair_id, pair.prompt_id_a, pair.prompt_id_b, pair.split_a, pair.split_b,
            pair.task_class_a, pair.task_class_b, pair.target_a, pair.target_b,
            f"{pair.jaccard_5gram:.4f}", pair.threshold_band, pair.classification,
        ])
    return buf.getvalue()


def format_provenance_json(
    asset_bundle: V2AssetBundle,
    campaign_config_path: Path,
    args_dict: Mapping[str, Any],
    timestamp_utc: str,
    output_artifact_hashes: Mapping[str, str] | None = None,
) -> str:
    """Formats provenance metadata as JSON string."""

    source_file_hashes: dict[str, str] = {
        relpath: record.sha256 for relpath, record in sorted(asset_bundle.files.items())
    }

    manifest_path = asset_bundle.root / "manifest.json"
    if "manifest.json" not in source_file_hashes and manifest_path.is_file():
        source_file_hashes["manifest.json"] = hashlib.sha256(
            manifest_path.read_bytes()
        ).hexdigest()

    snapshots_dir = asset_bundle.root / "snapshots"
    if snapshots_dir.is_dir():
        for snap_file in sorted(snapshots_dir.rglob("*")):
            if snap_file.is_file():
                rel = snap_file.relative_to(asset_bundle.root).as_posix()
                if rel not in source_file_hashes:
                    source_file_hashes[rel] = hashlib.sha256(snap_file.read_bytes()).hexdigest()

    release_json_cand = asset_bundle.root.parent / "release.json"
    if release_json_cand.is_file():
        source_file_hashes["environment/nvidia/release.json"] = hashlib.sha256(
            release_json_cand.read_bytes()
        ).hexdigest()

    if len(asset_bundle.root.parents) >= 3:
        repo_root = asset_bundle.root.parents[2]
        datasets_pkg_dir = repo_root / "analysis" / "datasets"
        if datasets_pkg_dir.is_dir():
            for py_file in sorted(datasets_pkg_dir.glob("*.py")):
                if py_file.is_file():
                    rel_py = py_file.relative_to(repo_root).as_posix()
                    source_file_hashes[rel_py] = hashlib.sha256(
                        py_file.read_bytes()
                    ).hexdigest()

    if campaign_config_path.is_file():
        data = campaign_config_path.read_bytes()
        source_file_hashes[campaign_config_path.name] = hashlib.sha256(data).hexdigest()
        v2_main_cand = campaign_config_path.parent / "nvidia-campaign-v2-main.toml"
        if v2_main_cand.is_file() and v2_main_cand != campaign_config_path:
            source_file_hashes[v2_main_cand.name] = hashlib.sha256(
                v2_main_cand.read_bytes()
            ).hexdigest()

    git_head = get_git_commit(asset_bundle.root)
    provenance: dict[str, Any] = {
        "git_commit": git_head,
        "git_head_at_execution": git_head,
        "git_worktree_dirty": get_git_status_dirty(asset_bundle.root),
        "git_commit_note": (
            "git_commit / git_head_at_execution records the git HEAD commit when the CLI executed "
            "(prior to committing newly generated evidence files); source_file_hashes cryptographically "
            "binds the exact bytes of all audited assets, campaign configs, and analysis/datasets/*.py modules."
        ),
        "python_version": sys.version,
        "platform": platform.platform(),
        "arguments": {k: str(v) for k, v in sorted(args_dict.items())},
        "source_file_hashes": source_file_hashes,
        "output_artifact_hashes": (
            dict(sorted(output_artifact_hashes.items()))
            if output_artifact_hashes is not None
            else {}
        ),
        "execution_timestamp_utc": timestamp_utc,
    }
    canonical_payload = json.dumps(provenance, indent=2, sort_keys=True).encode("utf-8")
    provenance["provenance_canonical_sha256"] = hashlib.sha256(canonical_payload).hexdigest()
    return json.dumps(provenance, indent=2, sort_keys=True)


def format_audit_report_json(
    overall_status: str,
    timestamp_utc: str,
    asset_root: Path,
    campaign_config_path: Path,
    cardinality: CardinalityAuditResult,
    lineage: LineageAuditResult,
    duplicates: DuplicateAuditResult,
    tokenization: TokenizerAuditResult,
    active_schedule: CampaignScheduleAuditResult | None = None,
    v2_main_schedule: CampaignScheduleAuditResult | None = None,
) -> str:
    """Formats consolidated machine-readable audit report JSON."""
    pilot_cov = cardinality.pilot_coverage
    report: dict[str, Any] = {
        "overall_status": overall_status,
        "execution_timestamp_utc": timestamp_utc,
        "asset_root": str(asset_root),
        "campaign_config": str(campaign_config_path),
        "summary": {
            "total_bank_prompts": cardinality.total_bank_prompts,
            "is_valid_bank_cardinality": cardinality.is_valid_bank_cardinality,
            "observed_executed_requests": lineage.observed_executed_requests,
            "observed_executed_requests_in_audit_evidence": lineage.observed_executed_requests,
            "observed_execution_evidence_note": (
                "No observed/executed request telemetry is present in the provided offline audit evidence; "
                "absence of execution telemetry in audited offline inputs does not by itself prove that zero "
                "executions occurred outside the audit scope."
            ),
            "retained_v1_planned_attempt_slots": lineage.planned_attempt_slots,
            "retained_v1_measurement_attempt_budget": lineage.measurement_attempt_budget,
            "retained_v1_warmup_attempt_ceiling": lineage.warmup_attempt_ceiling,
            "retained_v1_target_post_trim_completions": lineage.target_post_trim_completions,
            "retained_v1_closed_loop_attempt_slots": lineage.closed_loop_attempt_slots,
            "retained_v1_open_loop_unit_rate_skeleton_slots": (
                lineage.open_loop_unit_rate_skeleton_slots
            ),
            "total_attempts_checked": lineage.total_attempts_checked,
            "is_lineage_valid": lineage.is_lineage_valid,
            "active_campaign_planned_attempt_slots": (
                active_schedule.planned_attempt_slots if active_schedule is not None else None
            ),
            "active_campaign_measurement_attempt_budget": (
                active_schedule.measurement_attempt_budget if active_schedule is not None else None
            ),
            "active_campaign_warmup_attempt_ceiling": (
                active_schedule.warmup_attempt_ceiling if active_schedule is not None else None
            ),
            "active_campaign_target_post_trim_completions": (
                active_schedule.target_post_trim_completions
                if active_schedule is not None
                else None
            ),
            "active_campaign_closed_loop_attempt_slots": (
                active_schedule.closed_loop_attempt_slots if active_schedule is not None else None
            ),
            "active_campaign_open_loop_unit_rate_skeleton_slots": (
                active_schedule.open_loop_unit_rate_skeleton_slots
                if active_schedule is not None
                else None
            ),
            "active_campaign_attempts_checked": (
                active_schedule.total_attempts if active_schedule is not None else None
            ),
            "active_campaign_exercised_prompts": (
                active_schedule.exercised_prompts_count
                if active_schedule is not None
                else (pilot_cov.exercised_in_pilot if pilot_cov is not None else None)
            ),
            "active_campaign_input_tokens": (
                list(active_schedule.exercised_input_tokens)
                if active_schedule is not None
                else (list(pilot_cov.pilot_targets) if pilot_cov is not None else [64, 256, 1024, 4096])
            ),
            "v2_main_planned_attempt_slots": (
                v2_main_schedule.planned_attempt_slots if v2_main_schedule is not None else None
            ),
            "v2_main_measurement_attempt_budget": (
                v2_main_schedule.measurement_attempt_budget
                if v2_main_schedule is not None
                else None
            ),
            "v2_main_warmup_attempt_ceiling": (
                v2_main_schedule.warmup_attempt_ceiling if v2_main_schedule is not None else None
            ),
            "v2_main_target_post_trim_completions": (
                v2_main_schedule.target_post_trim_completions
                if v2_main_schedule is not None
                else None
            ),
            "v2_main_closed_loop_attempt_slots": (
                v2_main_schedule.closed_loop_attempt_slots
                if v2_main_schedule is not None
                else None
            ),
            "v2_main_open_loop_unit_rate_skeleton_slots": (
                v2_main_schedule.open_loop_unit_rate_skeleton_slots
                if v2_main_schedule is not None
                else None
            ),
            "unique_utf8_texts": duplicates.unique_utf8_texts,
            "cross_split_duplicates_count": len(duplicates.cross_split_duplicates),
            "high_similarity_pairs_count": len(duplicates.high_similarity_pairs),
            "is_duplicate_clean": duplicates.is_duplicate_clean,
            "tokenizer_status": tokenization.status,
            "autotokenizer_loader_status": tokenization.autotokenizer_loader_status,
            "retained_snapshot_bpe_status": tokenization.retained_snapshot_bpe_status,
            "retained_snapshot_bpe_verified": tokenization.retained_snapshot_bpe_verified,
            "bpe_autotokenizer_equivalence_status": (
                tokenization.bpe_autotokenizer_equivalence_status
            ),
            "bpe_autotokenizer_equivalence_verified": (
                tokenization.bpe_autotokenizer_equivalence_verified
            ),
            "context_violations_count": len(tokenization.context_length_violations),
            "token_mismatches_count": len(tokenization.mismatches),
        },
        "cardinality": {
            "total_bank_prompts": cardinality.total_bank_prompts,
            "is_valid_bank_cardinality": cardinality.is_valid_bank_cardinality,
            "model_counts": dict(cardinality.model_counts),
            "split_counts": dict(cardinality.split_counts),
            "task_counts": dict(cardinality.task_counts),
            "target_counts": {str(k): v for k, v in cardinality.target_counts.items()},
            "variant_counts": {str(k): v for k, v in cardinality.variant_counts.items()},
            "exercised_in_pilot_count": (
                pilot_cov.exercised_in_pilot if pilot_cov is not None else None
            ),
            "unexercised_in_pilot_count": len(cardinality.unexercised_in_pilot),
            "pilot_models": list(pilot_cov.pilot_models) if pilot_cov is not None else ["main7b"],
            "pilot_splits": (
                list(pilot_cov.pilot_splits)
                if pilot_cov is not None
                else ["SELECTION", "TRAIN", "WARMUP"]
            ),
            "pilot_targets": (
                list(pilot_cov.pilot_targets)
                if pilot_cov is not None
                else [64, 256, 1024, 4096]
            ),
            "unexercised_targets_in_pilot": [
                t
                for t in sorted(cardinality.target_counts)
                if t not in (pilot_cov.pilot_targets if pilot_cov is not None else (64, 256, 1024, 4096))
            ],
        },
        "pilot_lineage": {
            "scope_note": (
                f"Retained pre-materialized inventory in asset_root/workloads/*.jsonl "
                f"({lineage.campaign_id or 'retained-inventory'}, {lineage.total_runs} runs / "
                f"{len(lineage.summaries)} phase streams / {lineage.planned_attempt_slots:,} pre-materialized attempt slots: "
                f"{lineage.measurement_attempt_budget:,} measurement attempt slots + "
                f"{lineage.warmup_attempt_ceiling:,} warmup attempt ceiling slots; "
                f"{lineage.target_post_trim_completions:,} target post-trim completions across "
                f"{lineage.ordinary_runs_count} ordinary runs x {lineage.ordinary_completion_target:,} + "
                f"{lineage.tail_runs_count} tail runs x {lineage.tail_completion_target:,})."
            ),
            "open_loop_skeleton_contract_note": (
                "Static closed-loop inventory vs. open-loop unit-rate skeleton: open-loop rows "
                "(POISSON_RHO / PERIODIC_POISSON) in static inventory store only unit_rate_exponential_increment "
                "and integrated_intensity_draw; actual arrival timestamps (scheduled_offset_s) are only frozen "
                "after runtime lambda_hat_cap calibration."
            ),
            "campaign_id": lineage.campaign_id,
            "total_runs": lineage.total_runs,
            "closed_loop_runs_count": lineage.closed_loop_runs_count,
            "open_loop_runs_count": lineage.open_loop_runs_count,
            "ordinary_runs_count": lineage.ordinary_runs_count,
            "tail_runs_count": lineage.tail_runs_count,
            "ordinary_completion_target": lineage.ordinary_completion_target,
            "tail_completion_target": lineage.tail_completion_target,
            "planned_attempt_slots": lineage.planned_attempt_slots,
            "measurement_attempt_budget": lineage.measurement_attempt_budget,
            "warmup_attempt_ceiling": lineage.warmup_attempt_ceiling,
            "target_post_trim_completions": lineage.target_post_trim_completions,
            "closed_loop_attempt_slots": lineage.closed_loop_attempt_slots,
            "open_loop_unit_rate_skeleton_slots": lineage.open_loop_unit_rate_skeleton_slots,
            "closed_loop_measurement_slots": lineage.closed_loop_measurement_slots,
            "closed_loop_warmup_slots": lineage.closed_loop_warmup_slots,
            "open_loop_measurement_slots": lineage.open_loop_measurement_slots,
            "open_loop_warmup_slots": lineage.open_loop_warmup_slots,
            "observed_executed_requests": lineage.observed_executed_requests,
            "total_attempts_checked": lineage.total_attempts_checked,
            "measurement_attempts": lineage.measurement_attempts,
            "warmup_attempts": lineage.warmup_attempts,
            "unique_prompts_exercised": lineage.unique_prompts_exercised,
            "exercised_input_tokens": list(lineage.exercised_input_tokens),
            "is_lineage_valid": lineage.is_lineage_valid,
            "dual_cap_violations_count": len(lineage.dual_cap_violations),
            "dual_cap_matches": lineage.dual_cap_matches,
            "dual_cap_envelopes": lineage.dual_cap_envelopes,
            "identity_mismatches_count": len(lineage.identity_mismatches),
            "unresolved_prompt_ids": lineage.unresolved_prompt_ids,
            "duplicate_request_ids": lineage.duplicate_request_ids,
            "stream_summaries_count": len(lineage.summaries),
        },
        "active_campaign_schedule_lineage": (
            active_schedule.to_dict() if active_schedule is not None else None
        ),
        "v2_main_schedule_lineage": (
            v2_main_schedule.to_dict() if v2_main_schedule is not None else None
        ),
        "duplicates": {
            "unique_utf8_texts": duplicates.unique_utf8_texts,
            "unique_hashes_global": duplicates.unique_hashes_global,
            "unique_hashes_per_model": dict(duplicates.unique_hashes_per_model),
            "cross_split_duplicates_count": len(duplicates.cross_split_duplicates),
            "high_similarity_pairs_count": len(duplicates.high_similarity_pairs),
            "is_duplicate_clean": duplicates.is_duplicate_clean,
        },
        "tokenization": {
            "status": tokenization.status,
            "autotokenizer_loader_status": tokenization.autotokenizer_loader_status,
            "chat_template_sha256": tokenization.chat_template_sha256,
            "template_sha256_verified": tokenization.template_sha256_verified,
            "revision_verified": tokenization.revision_verified,
            "provenance_verified": tokenization.provenance_verified,
            "retained_snapshot_bpe_status": tokenization.retained_snapshot_bpe_status,
            "retained_snapshot_bpe_verified": tokenization.retained_snapshot_bpe_verified,
            "retained_snapshot_bpe_prompts_checked": tokenization.retained_snapshot_bpe_prompts_checked,
            "retained_snapshot_bpe_mismatches_count": len(
                tokenization.retained_snapshot_bpe_mismatches
            ),
            "bpe_autotokenizer_equivalence_status": (
                tokenization.bpe_autotokenizer_equivalence_status
            ),
            "bpe_autotokenizer_equivalence_verified": (
                tokenization.bpe_autotokenizer_equivalence_verified
            ),
            "bpe_autotokenizer_mismatches_count": len(
                tokenization.bpe_autotokenizer_mismatches
            ),
            "context_length_violations_count": len(tokenization.context_length_violations),
            "token_mismatches_count": len(tokenization.mismatches),
            "details": tokenization.details,
        },
        "verification_matrix": {
            "prompt_bank_cardinality_1344": (
                "VERIFIED" if cardinality.is_valid_bank_cardinality else "FAIL"
            ),
            "retained_v1_inventory_lineage_427680": (
                "VERIFIED" if lineage.is_lineage_valid else "FAIL"
            ),
            "active_v2_pilot_schedule_lineage_13530": (
                "VERIFIED"
                if (active_schedule is not None and active_schedule.lineage.is_lineage_valid)
                else "FAIL"
            ),
            "v2_main_schedule_lineage_623040": (
                "VERIFIED"
                if (v2_main_schedule is not None and v2_main_schedule.lineage.is_lineage_valid)
                else ("FAIL" if v2_main_schedule is not None else "NOT_EVALUATED")
            ),
            "cross_split_duplicate_hygiene": (
                "VERIFIED" if duplicates.is_duplicate_clean else "FAIL"
            ),
            "pinned_chat_template_and_revision_provenance": (
                "VERIFIED"
                if (
                    tokenization.template_sha256_verified
                    and tokenization.revision_verified
                    and tokenization.provenance_verified
                )
                else ("FAIL" if tokenization.status == STATUS_FAIL else "INCONCLUSIVE")
            ),
            "retained_local_snapshot_qwen2_bpe_recount_1344": (
                "RETAINED_SNAPSHOT_BPE_VERIFIED"
                if tokenization.retained_snapshot_bpe_verified
                else tokenization.retained_snapshot_bpe_status
            ),
            "bpe_vs_autotokenizer_equivalence_cross_check": (
                tokenization.bpe_autotokenizer_equivalence_status
            ),
            "external_transformers_autotokenizer_loader_replay": (
                tokenization.autotokenizer_loader_status
            ),
            "empirical_natural_eos_and_gpu_queueing_metrics": "NOT_EVALUATED",
        },
    }
    return json.dumps(report, indent=2, sort_keys=True)


def format_audit_report_md(
    overall_status: str,
    timestamp_utc: str,
    asset_root: Path,
    campaign_config_path: Path,
    cardinality: CardinalityAuditResult,
    lineage: LineageAuditResult,
    duplicates: DuplicateAuditResult,
    tokenization: TokenizerAuditResult,
    active_schedule: CampaignScheduleAuditResult | None = None,
    v2_main_schedule: CampaignScheduleAuditResult | None = None,
) -> str:
    """Formats scientific markdown summary report."""
    pilot_cov = cardinality.pilot_coverage
    pilot_targets_list = (
        list(pilot_cov.pilot_targets) if pilot_cov is not None else [64, 256, 1024, 4096]
    )
    unex_targets_list = [
        t for t in sorted(cardinality.target_counts) if t not in pilot_targets_list
    ]
    lines: list[str] = [
        "# Paper 1 V2 Dataset Audit Report",
        "",
        f"**Audit Verdict:** `{overall_status}`  ",
        f"**Execution Timestamp:** `{timestamp_utc}`  ",
        f"**Asset Root:** `{asset_root}`  ",
        f"**Campaign Config:** `{campaign_config_path}`  ",
        f"**Observed / Executed Requests in Audited Evidence:** `{lineage.observed_executed_requests}` (no observed request execution telemetry is present in the provided offline audit evidence; absence of execution telemetry in audited offline inputs does not by itself prove that no execution occurred outside the audit scope)  ",
        "",
        "## Executive Summary",
        "",
        "This report provides the formal audit verification for Paper 1 synthetic workload dataset assets (Part A).",
        "It validates prompt-bank dimensions, active pilot (`v2-pilot`) planned attempt schedule lineage, full-study (`v2-main`) planned attempt schedule lineage,",
        "retained `v1` pre-materialized attempt inventory lineage, cross-split duplicate hygiene, pairwise 5-gram Jaccard similarity distributions,",
        "and pinned real-tokenizer qualification.",
        "",
        "| Audit Subsystem | Status | Key Metric / Verification |",
        "|---|---|---|",
        f"| Prompt Bank Cardinality | {'PASS' if cardinality.is_valid_bank_cardinality else 'FAIL'} | {cardinality.total_bank_prompts} rows (1,344 expected) |",
        f"| Retained Pre-Materialized Inventory Lineage (`{lineage.campaign_id or 'v1'}`) | {'PASS' if lineage.is_lineage_valid else 'FAIL'} | {lineage.planned_attempt_slots} pre-materialized attempt slots ({lineage.measurement_attempt_budget} measurement + {lineage.warmup_attempt_ceiling} warmup ceiling across {len(lineage.summaries)} streams; {len(lineage.dual_cap_violations)} cap violations; {lineage.observed_executed_requests} observed requests in audited evidence) |",
    ]
    if active_schedule is not None:
        lines.append(
            f"| Active Campaign Schedule (`{active_schedule.campaign_id}`) | {'PASS' if active_schedule.lineage.is_lineage_valid else 'FAIL'} | {active_schedule.planned_attempt_slots} planned attempt slots ({active_schedule.measurement_attempt_budget} measurement attempt budget + {active_schedule.warmup_attempt_ceiling} warmup attempt ceiling) across {active_schedule.total_runs} runs; {active_schedule.target_post_trim_completions} target post-trim completions; {active_schedule.exercised_prompts_count} prompts at L={list(active_schedule.exercised_input_tokens)}; {active_schedule.observed_executed_requests} observed requests in audited evidence |"
        )
    if v2_main_schedule is not None:
        lines.append(
            f"| Full-Study Campaign Schedule (`{v2_main_schedule.campaign_id}`) | {'PASS' if v2_main_schedule.lineage.is_lineage_valid else 'FAIL'} | {v2_main_schedule.planned_attempt_slots} planned attempt slots ({v2_main_schedule.measurement_attempt_budget} measurement attempt budget + {v2_main_schedule.warmup_attempt_ceiling} warmup attempt ceiling) across {v2_main_schedule.total_runs} runs; {v2_main_schedule.target_post_trim_completions} target post-trim completions; {v2_main_schedule.exercised_prompts_count} prompts at L={list(v2_main_schedule.exercised_input_tokens)}; {v2_main_schedule.observed_executed_requests} observed requests in audited evidence |"
        )
    lines.extend([
        f"| Duplicate & Similarity | {'PASS' if duplicates.is_duplicate_clean else 'FAIL'} | {duplicates.unique_utf8_texts} unique texts, {len(duplicates.cross_split_duplicates)} cross-split leaks |",
        f"| Retained Snapshot BPE Recount (`Qwen2RetainedBPETokenizer`) | `{tokenization.retained_snapshot_bpe_status}` | {tokenization.retained_snapshot_bpe_prompts_checked}/{cardinality.total_bank_prompts} prompts verified ({len(tokenization.retained_snapshot_bpe_mismatches)} mismatches) |",
        f"| BPE vs. Official `AutoTokenizer.from_pretrained` Cross-Check | `{tokenization.bpe_autotokenizer_equivalence_status}` | `verified={tokenization.bpe_autotokenizer_equivalence_verified}` (requires `transformers` installed in environment) |",
        f"| External `transformers` `AutoTokenizer.from_pretrained` Loader Replay | `{tokenization.autotokenizer_loader_status}` | {len(tokenization.context_length_violations)} context limit violations |",
        f"| **Overall Verdict** | **`{overall_status}`** | **Offline Dataset Verification Closeout (`{lineage.observed_executed_requests}` observed requests in audited evidence)** |",
        "",
        "## Terminology & Contract Invariants",
        "",
        "1. **Planned Attempt Slots (`planned_attempt_slots`) = Measurement Attempt Budget (`measurement_attempt_budget`) + Warmup Attempt Ceiling (`warmup_attempt_ceiling`):**",
    ])
    if active_schedule is not None:
        lines.append(
            f"   - `{active_schedule.campaign_id}` (`{campaign_config_path.name}`, `{active_schedule.total_runs}` runs / `{active_schedule.total_streams}` streams): `{active_schedule.measurement_attempt_budget:,}` measurement attempt budget + `{active_schedule.warmup_attempt_ceiling:,}` warmup attempt ceiling = **`{active_schedule.planned_attempt_slots:,}` planned attempt slots** (`{active_schedule.closed_loop_attempt_slots:,}` static closed-loop/sequential slots + `{active_schedule.open_loop_unit_rate_skeleton_slots:,}` open-loop unit-rate skeleton slots)."
        )
    if v2_main_schedule is not None:
        lines.append(
            f"   - `{v2_main_schedule.campaign_id}` (`nvidia-campaign-v2-main.toml`, `{v2_main_schedule.total_runs}` runs / `{v2_main_schedule.total_streams}` streams): `{v2_main_schedule.measurement_attempt_budget:,}` measurement attempt budget + `{v2_main_schedule.warmup_attempt_ceiling:,}` warmup attempt ceiling = **`{v2_main_schedule.planned_attempt_slots:,}` planned attempt slots** (`{v2_main_schedule.closed_loop_attempt_slots:,}` static closed-loop/sequential slots + `{v2_main_schedule.open_loop_unit_rate_skeleton_slots:,}` open-loop unit-rate skeleton slots)."
        )
    lines.append(
        f"   - `{lineage.campaign_id or 'v1'}` retained pre-materialized inventory (`workloads/*.jsonl`, `{lineage.total_runs}` runs / `{len(lineage.summaries)}` streams): `{lineage.measurement_attempt_budget:,}` measurement attempt slots + `{lineage.warmup_attempt_ceiling:,}` warmup attempt ceiling slots = **`{lineage.planned_attempt_slots:,}` pre-materialized attempt slots** (`{lineage.closed_loop_attempt_slots:,}` static closed-loop/sequential slots + `{lineage.open_loop_unit_rate_skeleton_slots:,}` open-loop unit-rate skeleton slots)."
    )
    lines.append("2. **Target Post-Trim Completions (`target_post_trim_completions`):**")
    if active_schedule is not None:
        active_ord_sum = active_schedule.ordinary_runs_count * active_schedule.ordinary_completion_target
        active_tail_sum = active_schedule.tail_runs_count * active_schedule.tail_completion_target
        active_tail_label = "tail run" if active_schedule.tail_runs_count == 1 else "tail runs"
        lines.append(
            f"   - `{active_schedule.campaign_id}` (`{campaign_config_path.name}`): **`{active_schedule.target_post_trim_completions:,}` target post-trim completions** (`{active_schedule.ordinary_runs_count}` ordinary runs $\\times {active_schedule.ordinary_completion_target:,} = {active_ord_sum:,}$ + `{active_schedule.tail_runs_count}` {active_tail_label} $\\times {active_schedule.tail_completion_target:,} = {active_tail_sum:,}$)."
        )
    if v2_main_schedule is not None:
        main_ord_sum = v2_main_schedule.ordinary_runs_count * v2_main_schedule.ordinary_completion_target
        main_tail_sum = v2_main_schedule.tail_runs_count * v2_main_schedule.tail_completion_target
        lines.append(
            f"   - `{v2_main_schedule.campaign_id}` (`nvidia-campaign-v2-main.toml`): **`{v2_main_schedule.target_post_trim_completions:,}` target post-trim completions** (`{v2_main_schedule.ordinary_runs_count}` ordinary runs $\\times {v2_main_schedule.ordinary_completion_target:,} = {main_ord_sum:,}$ + `{v2_main_schedule.tail_runs_count}` tail runs $\\times {v2_main_schedule.tail_completion_target:,} = {main_tail_sum:,}$)."
        )
    v1_ord_sum = lineage.ordinary_runs_count * lineage.ordinary_completion_target
    v1_tail_sum = lineage.tail_runs_count * lineage.tail_completion_target
    lines.extend([
        f"   - `{lineage.campaign_id or 'v1'}` (`workloads/campaign.json`): **`{lineage.target_post_trim_completions:,}` target post-trim completions** (`{lineage.ordinary_runs_count}` ordinary runs $\\times {lineage.ordinary_completion_target:,} = {v1_ord_sum:,}$ + `{lineage.tail_runs_count}` tail runs $\\times {lineage.tail_completion_target:,} = {v1_tail_sum:,}$).",
        "3. **Static Closed-Loop Inventory vs. Open-Loop Unit-Rate Skeleton:**",
        "   - Closed-loop and sequential rows (`SEQUENTIAL`, `CLOSED_LOOP`) in `measurement-closed-inventory.jsonl` and `warmup-closed-inventory.jsonl` are fully materialized static schedules.",
        "   - Open-loop rows (`POISSON_RHO`, `PERIODIC_POISSON`) in `measurement-open-skeleton.jsonl` and `warmup-open-skeleton.jsonl` store only unit-rate exponential increments (`unit_rate_exponential_increment`, `integrated_intensity_draw`). Actual arrival timestamps (`scheduled_offset_s`) are only frozen after runtime $\\hat{\\lambda}_{\\text{cap}}$ capacity calibration.",
        "4. **Observed / Executed Requests in Audited Evidence (`observed_executed_requests`):**",
        f"   - **`{lineage.observed_executed_requests}` observed / executed requests in the provided offline audit evidence.** Planned attempt slots are pre-execution budgets/ceilings and are never referred to as completed or observed requests. Note that absence of execution telemetry in the audited offline inputs does not by itself prove that no execution occurred outside the audit scope.",
        "",
        "## Prompt Bank Cardinality Audit",
        "",
        f"- **Total Bank Prompts:** {cardinality.total_bank_prompts}",
        f"- **Valid Full-Study Cardinality (1,344):** `{cardinality.is_valid_bank_cardinality}`",
        f"- **Models:** {', '.join(f'{k}: {v}' for k, v in sorted(cardinality.model_counts.items()))}",
        f"- **Splits:** {', '.join(f'{k}: {v}' for k, v in sorted(cardinality.split_counts.items()))}",
        f"- **Tasks:** {', '.join(f'{k}: {v}' for k, v in sorted(cardinality.task_counts.items()))}",
        f"- **Active Pilot Exercised Prompts:** {pilot_cov.exercised_in_pilot if pilot_cov is not None else 288} (`L = {pilot_targets_list}`)",
        f"- **Active Pilot Unexercised Prompts:** {len(cardinality.unexercised_in_pilot)} (`unexercised L = {unex_targets_list}`, plus `external3b` and `FINAL` split)",
        "",
        "### Input Length Targets",
        "",
        "| Target Tokens | Count | Expected | Active in Pilot (`v2-pilot`) |",
        "|---|---|---|---|",
    ])
    for target, count in sorted(cardinality.target_counts.items()):
        in_pilot = "YES" if target in pilot_targets_list else "NO (Full-Study / Dev / Final)"
        lines.append(f"| {target} | {count} | 192 | {in_pilot} |")

    lines.extend([
        "",
        "## Active Pilot Lineage & Coverage",
        "",
        "### 1. Retained `release-assets-v1` Pre-Materialized Inventory (`workloads/*.jsonl`)",
        "",
        f"- **Expanded Runs / Streams:** {lineage.total_runs} runs ({lineage.closed_loop_runs_count} closed-loop/sequential + {lineage.open_loop_runs_count} open-loop; {len(lineage.summaries)} phase streams)",
        f"- **Pre-Materialized Planned Attempt Slots:** {lineage.planned_attempt_slots} ({lineage.measurement_attempt_budget} measurement attempt slots + {lineage.warmup_attempt_ceiling} warmup attempt ceiling slots across {len(lineage.summaries)} phase streams)",
        f"- **Static Closed-Loop Attempt Slots:** {lineage.closed_loop_attempt_slots} ({lineage.closed_loop_measurement_slots} measurement + {lineage.closed_loop_warmup_slots} warmup ceiling)",
        f"- **Open-Loop Unit-Rate Skeleton Slots:** {lineage.open_loop_unit_rate_skeleton_slots} ({lineage.open_loop_measurement_slots} measurement + {lineage.open_loop_warmup_slots} warmup ceiling; arrival timestamps frozen only after runtime $\\hat{{\\lambda}}_{{\\text{{cap}}}}$ calibration)",
        f"- **Target Post-Trim Completions (`{lineage.campaign_id or 'v1'}`):** {lineage.target_post_trim_completions} ({lineage.ordinary_runs_count} ordinary runs $\\times {lineage.ordinary_completion_target}$ + {lineage.tail_runs_count} tail runs $\\times {lineage.tail_completion_target}$)",
        f"- **Observed / Executed Requests in Audited Evidence:** {lineage.observed_executed_requests}",
        f"- **Unique Prompt IDs Exercised:** {lineage.unique_prompts_exercised}",
        f"- **Input Token Targets Exercised:** `{list(lineage.exercised_input_tokens)}`",
        f"- **Lineage Integrity Valid:** `{lineage.is_lineage_valid}`",
        f"- **Dual-Cap Matches (attempt == bank):** {lineage.dual_cap_matches}",
        f"- **Dual-Cap Envelopes (attempt < bank):** {lineage.dual_cap_envelopes}",
        f"- **Dual-Cap Violations (attempt > bank):** {len(lineage.dual_cap_violations)}",
        f"- **Unresolved Prompt IDs:** {len(lineage.unresolved_prompt_ids)}",
        f"- **Duplicate Request IDs:** {len(lineage.duplicate_request_ids)}",
        "",
    ])
    def _render_schedule_md_section(
        heading: str,
        sched: CampaignScheduleAuditResult,
        *,
        tail_noun: str,
    ) -> list[str]:
        return [
            heading,
            "",
            f"- **Expanded Runs / Streams:** {sched.total_runs} runs ({sched.closed_loop_runs_count} closed-loop/sequential + {sched.open_loop_runs_count} open-loop; {sched.total_streams} phase streams)",
            f"- **Planned Attempt Slots:** {sched.planned_attempt_slots} ({sched.measurement_attempt_budget} measurement attempt budget + {sched.warmup_attempt_ceiling} warmup attempt ceiling)",
            f"- **Static Closed-Loop Attempt Slots:** {sched.closed_loop_attempt_slots} ({sched.closed_loop_measurement_slots} measurement + {sched.closed_loop_warmup_slots} warmup ceiling)",
            f"- **Open-Loop Unit-Rate Skeleton Slots:** {sched.open_loop_unit_rate_skeleton_slots} ({sched.open_loop_measurement_slots} measurement + {sched.open_loop_warmup_slots} warmup ceiling)",
            f"- **Target Post-Trim Completions:** {sched.target_post_trim_completions} ({sched.ordinary_runs_count} ordinary runs $\\times {sched.ordinary_completion_target}$ + {sched.tail_runs_count} {tail_noun} $\\times {sched.tail_completion_target}$)",
            f"- **Observed / Executed Requests in Audited Evidence:** {sched.observed_executed_requests}",
            f"- **Unique Prompt IDs Exercised:** {sched.exercised_prompts_count} ({sched.exercised_measurement_prompts_count} measurement + {sched.exercised_warmup_prompts_count} warmup)",
            f"- **Exercised Models:** `{list(sched.exercised_models)}`",
            f"- **Exercised Splits:** `{list(sched.exercised_splits)}`",
            f"- **Exercised Input Token Targets (`L`):** `{list(sched.exercised_input_tokens)}`",
            f"- **Exercised `(L, M)` Pairs:** `{list(sched.exercised_length_pairs)}`",
            f"- **Schedule Lineage Valid:** `{sched.lineage.is_lineage_valid}`",
            f"- **Dual-Cap Matches (attempt == bank):** {sched.lineage.dual_cap_matches}",
            f"- **Dual-Cap Envelopes (attempt < bank):** {sched.lineage.dual_cap_envelopes}",
            f"- **Dual-Cap Violations (attempt > bank):** {len(sched.lineage.dual_cap_violations)}",
            "",
        ]

    if active_schedule is not None:
        lines.extend(
            _render_schedule_md_section(
                f"### 2. Active Campaign Schedule (`{active_schedule.campaign_id}`, `{campaign_config_path.name}`)",
                active_schedule,
                tail_noun="tail run" if active_schedule.tail_runs_count == 1 else "tail runs",
            )
        )
    if v2_main_schedule is not None:
        lines.extend(
            _render_schedule_md_section(
                f"### 3. Full-Study Campaign Schedule (`{v2_main_schedule.campaign_id}`, `nvidia-campaign-v2-main.toml`)",
                v2_main_schedule,
                tail_noun="tail runs",
            )
        )

    if duplicates.is_duplicate_clean and not duplicates.cross_split_duplicates:
        dup_summary_lines = [
            "All flagged similarity pairs correspond to deterministic synthetic template design constraints",
            "within expected parameter variants, with zero cross-split data leakage.",
        ]
    else:
        dup_summary_lines = [
            f"FAILURE: Detected {len(duplicates.cross_split_duplicates)} cross-split duplicate violation(s);",
            "cross-split data hygiene check failed.",
        ]

    lines.extend([
        "## Duplicate & Similarity Review",
        "",
        f"- **Unique UTF-8 Texts:** {duplicates.unique_utf8_texts}",
        f"- **Unique SHA-256 Hashes (Global):** {duplicates.unique_hashes_global}",
        f"- **Cross-Split Duplicates:** {len(duplicates.cross_split_duplicates)}",
        f"- **High-Similarity Pairs (>= 0.75 Jaccard):** {len(duplicates.high_similarity_pairs)}",
        f"- **Duplicate Hygiene Clean:** `{duplicates.is_duplicate_clean}`",
        "",
        *dup_summary_lines,
        "",
        "## Tokenizer Qualification",
        "",
        f"- **External `transformers.AutoTokenizer.from_pretrained` Loader Status:** `{tokenization.autotokenizer_loader_status}`",
        f"- **BPE (`Qwen2RetainedBPETokenizer`) vs. Official `AutoTokenizer.from_pretrained` Equivalence Status:** `{tokenization.bpe_autotokenizer_equivalence_status}` (`verified={tokenization.bpe_autotokenizer_equivalence_verified}`, `{len(tokenization.bpe_autotokenizer_mismatches)}` mismatches)",
        f"- **Retained Local Snapshot BPE Recount Status:** `{tokenization.retained_snapshot_bpe_status}` (`{tokenization.retained_snapshot_bpe_prompts_checked}` prompts checked, `{len(tokenization.retained_snapshot_bpe_mismatches)}` mismatches)",
        f"- **Pinned Chat Template SHA-256 (`{tokenization.chat_template_sha256}`):** `{tokenization.template_sha256_verified}`",
        f"- **Model Revisions Verified:** `{tokenization.revision_verified}`",
        f"- **Snapshot File Provenance Verified:** `{tokenization.provenance_verified}`",
        f"- **Context Length Violations (> 8192):** {len(tokenization.context_length_violations)}",
        f"- **Token Count Mismatches:** {len(tokenization.mismatches)}",
        f"- **Details:** {tokenization.details}",
        "",
        "## Reproducibility & Artifact Integrity",
        "",
        "To reproduce all 6 audit artifacts (`v2-audit-report.json`, `v2-audit-report.md`, `v2-bank-inventory.csv`, `v2-attempt-lineage-summary.csv`, `v2-duplicate-review.csv`, `v2-audit-provenance.json`) into a fresh output directory:",
        "",
        "```bash",
        "PYTHONPATH=src:. python3 -m analysis.datasets.cli \\",
        "  --asset-root environment/nvidia/release-assets-v1 \\",
        "  --campaign-config configs/nvidia-campaign-v2-pilot.toml \\",
        "  --output-dir outputs/v2-dataset-audit-repro-check \\",
        "  --allow-inconclusive-tokenizer",
        "```",
        "",
        "- **Committed Closeout Bundle Locations:** `docs/superpowers/evidence/v2-dataset-audit-2026-11-07-final-v2/` (official acceptance bundle published into a new non-existent versioned directory with `overwrite=False`) and `docs/superpowers/evidence/v2-dataset-audit-2026-11-06-final-v1/` (retained untouched as a historical Round 1 artifact whose `v2-audit-provenance.json` records `overwrite=True`)",
        "- **Publication Semantics, Provenance & Checksum Guarantee:** When `--output-dir` is a new non-existent directory and `--overwrite=False` (default and required for official acceptance evidence), `publish_artifacts_atomically()` stages all 6 artifacts in a sibling directory and publishes them via a single `os.replace(stage_dir, output_dir)` directory rename (without `fsync`). When `--output-dir` already exists (such as when `--overwrite` is enabled), replacement uses a two-step `os.replace` (`output_dir -> backup_dir`, then `stage_dir -> output_dir`) with best-effort rollback on caught Python exceptions; this two-step overwrite path is not an atomic transaction and is not crash-safe across process kill (`SIGKILL`) or power loss. Furthermore, `--overwrite=False` only guards against accidental CLI overwrite and does not enforce OS-level filesystem immutability; `v2-audit-provenance.json` (`git_commit` / `git_head_at_execution`, `git_worktree_dirty`, `source_file_hashes`, and `output_artifact_hashes`) plus deterministic CLI replay provide the evidentiary guarantee.",
        "",
    ])

    return "\n".join(lines)


def publish_artifacts_atomically(
    output_dir_path: Path,
    content_map: Mapping[str, str],
    *,
    overwrite: bool,
) -> None:
    """Stages all 6 artifacts in a sibling directory, verifies non-empty files, and publishes to output_dir_path.

    Publication semantics:
    - New non-existent destination (`not output_dir_path.exists()`, standard `overwrite=False` acceptance mode):
      publishes the staged directory in a single `os.replace(stage_dir_path, output_dir_path)` rename.
    - Existing destination (`output_dir_path.exists()`, e.g. `--overwrite` on an existing directory):
      uses a two-step `os.replace` (`output_dir_path -> backup_dir_path`, then `stage_dir_path -> output_dir_path`)
      with best-effort rollback on caught Python exceptions. This two-step overwrite path is not a single atomic
      OS transaction and is not crash-safe if the process is killed (`SIGKILL`) or power is lost between the two renames.
    - Does not call `fsync` on staged files or directories.
    """
    check_existing_artifacts(output_dir_path, overwrite=overwrite)
    output_dir_path.parent.mkdir(parents=True, exist_ok=True)
    stage_dir_path = Path(
        tempfile.mkdtemp(prefix=f".{output_dir_path.name}.staging-", dir=output_dir_path.parent)
    )
    backup_dir_path: Path | None = None
    try:
        # Preserve any non-artifact files when output_dir already exists
        if output_dir_path.exists():
            for existing_entry in output_dir_path.iterdir():
                if existing_entry.name in ALL_ARTIFACT_NAMES:
                    continue
                target_entry = stage_dir_path / existing_entry.name
                if existing_entry.is_dir():
                    shutil.copytree(existing_entry, target_entry)
                else:
                    shutil.copy2(existing_entry, target_entry)

        # Write all 6 artifacts into stage_dir_path
        for name in ALL_ARTIFACT_NAMES:
            staging_file = stage_dir_path / name
            staging_file.write_text(content_map[name], encoding="utf-8")

        # Verify all 6 artifacts exist and are non-empty before publication
        for name in ALL_ARTIFACT_NAMES:
            staged_file = stage_dir_path / name
            if not staged_file.is_file() or staged_file.stat().st_size <= 0:
                raise RuntimeError(f"Staged artifact verification failed for {name}")

        if not output_dir_path.exists():
            # Single-rename publication into a brand-new directory (no fsync)
            os.replace(stage_dir_path, output_dir_path)
        else:
            # Best-effort two-step replacement with Python-exception rollback (not crash-safe)
            backup_dir_path = Path(
                tempfile.mkdtemp(
                    prefix=f".{output_dir_path.name}.backup-",
                    dir=output_dir_path.parent,
                )
            )
            backup_dir_path.rmdir()
            os.replace(output_dir_path, backup_dir_path)
            try:
                os.replace(stage_dir_path, output_dir_path)
            except Exception:
                if not output_dir_path.exists() and backup_dir_path.exists():
                    os.replace(backup_dir_path, output_dir_path)
                raise
            else:
                if backup_dir_path.exists():
                    shutil.rmtree(backup_dir_path)
    finally:
        if stage_dir_path.exists():
            shutil.rmtree(stage_dir_path, ignore_errors=True)
        if backup_dir_path is not None and backup_dir_path.exists() and output_dir_path.exists():
            shutil.rmtree(backup_dir_path, ignore_errors=True)


def run_v2_dataset_audit(
    asset_root: Path | str,
    campaign_config: Path | str,
    output_dir: Path | str,
    allow_inconclusive_tokenizer: bool = True,
    overwrite: bool = False,
    snapshot_root: Path | str | None = None,
) -> int:
    """Executes the full V2 dataset audit pipeline and publishes 6 artifacts (single-rename for new output_dir; best-effort rollback on overwrite)."""
    asset_root_path = Path(asset_root)
    campaign_config_path = Path(campaign_config)
    output_dir_path = Path(output_dir)

    if not asset_root_path.is_dir():
        raise FileNotFoundError(f"Asset root directory not found: {asset_root_path}")
    if not campaign_config_path.is_file():
        raise FileNotFoundError(f"Campaign config file not found: {campaign_config_path}")

    # Check collisions before running compute
    check_existing_artifacts(output_dir_path, overwrite=overwrite)

    # 1. Load assets
    asset_bundle = read_v2_assets(asset_root_path)

    # 2. Audit cardinality
    cardinality_result = audit_cardinality(
        asset_bundle.prompt_bank,
        pilot_campaign=campaign_config_path,
    )

    # 3. Audit retained inventory lineage & active campaign schedule lineage
    lineage_result = audit_pilot_lineage(
        asset_bundle.prompt_bank,
        campaign_config_path,
        asset_bundle,
    )
    active_schedule_result = audit_campaign_schedule_lineage(
        asset_bundle.prompt_bank,
        campaign_config_path,
    )
    v2_main_schedule_result: CampaignScheduleAuditResult | None = None
    v2_main_config_path = campaign_config_path.parent / "nvidia-campaign-v2-main.toml"
    if v2_main_config_path.is_file() and v2_main_config_path != campaign_config_path:
        v2_main_schedule_result = audit_campaign_schedule_lineage(
            asset_bundle.prompt_bank,
            v2_main_config_path,
        )
    elif campaign_config_path.name == "nvidia-campaign-v2-main.toml":
        v2_main_schedule_result = active_schedule_result

    # 4. Audit duplicates
    duplicate_result = audit_duplicates(asset_bundle.prompt_bank)

    # 5. Audit tokenization
    effective_snapshot_root = snapshot_root
    if effective_snapshot_root is None:
        cand = asset_root_path / "snapshots"
        if cand.is_dir():
            effective_snapshot_root = cand

    tokenizer_result = audit_tokenization(
        asset_bundle.prompt_bank,
        snapshot_root=effective_snapshot_root,
        tokenizer_receipt=asset_bundle.tokenizer_receipt_raw,
    )

    # 6. Status rollup (fail-closed if required active_schedule_result is None or invalid)
    is_failed = (
        not cardinality_result.is_valid_bank_cardinality
        or not lineage_result.is_lineage_valid
        or active_schedule_result is None
        or not active_schedule_result.lineage.is_lineage_valid
        or (v2_main_schedule_result is not None and not v2_main_schedule_result.lineage.is_lineage_valid)
        or not duplicate_result.is_duplicate_clean
        or tokenizer_result.status == STATUS_FAIL
    )

    if is_failed:
        overall_status = STATUS_FAIL_STR
        exit_code = EXIT_AUDIT_FAILED
    elif tokenizer_result.status == STATUS_INCONCLUSIVE:
        overall_status = STATUS_INCONCLUSIVE_STR
        exit_code = EXIT_SUCCESS if allow_inconclusive_tokenizer else EXIT_AUDIT_FAILED
    else:
        overall_status = STATUS_PASS
        exit_code = EXIT_SUCCESS

    # 7. Render all 6 artifacts in memory
    timestamp_utc = datetime.now(UTC).isoformat()
    args_dict = {
        "asset_root": asset_root_path,
        "campaign_config": campaign_config_path,
        "output_dir": output_dir_path,
        "allow_inconclusive_tokenizer": allow_inconclusive_tokenizer,
        "overwrite": overwrite,
        "snapshot_root": effective_snapshot_root,
    }

    report_json_str = format_audit_report_json(
        overall_status=overall_status,
        timestamp_utc=timestamp_utc,
        asset_root=asset_root_path,
        campaign_config_path=campaign_config_path,
        cardinality=cardinality_result,
        lineage=lineage_result,
        duplicates=duplicate_result,
        tokenization=tokenizer_result,
        active_schedule=active_schedule_result,
        v2_main_schedule=v2_main_schedule_result,
    )

    report_md_str = format_audit_report_md(
        overall_status=overall_status,
        timestamp_utc=timestamp_utc,
        asset_root=asset_root_path,
        campaign_config_path=campaign_config_path,
        cardinality=cardinality_result,
        lineage=lineage_result,
        duplicates=duplicate_result,
        tokenization=tokenizer_result,
        active_schedule=active_schedule_result,
        v2_main_schedule=v2_main_schedule_result,
    )

    bank_csv_str = format_bank_inventory_csv(asset_bundle.prompt_bank)
    lineage_csv_str = format_attempt_lineage_summary_csv(lineage_result.summaries)
    dup_csv_str = format_duplicate_review_csv(duplicate_result.high_similarity_pairs)
    sibling_artifact_hashes = {
        REPORT_JSON: hashlib.sha256(report_json_str.encode("utf-8")).hexdigest(),
        REPORT_MD: hashlib.sha256(report_md_str.encode("utf-8")).hexdigest(),
        BANK_INVENTORY_CSV: hashlib.sha256(bank_csv_str.encode("utf-8")).hexdigest(),
        LINEAGE_SUMMARY_CSV: hashlib.sha256(lineage_csv_str.encode("utf-8")).hexdigest(),
        DUPLICATE_REVIEW_CSV: hashlib.sha256(dup_csv_str.encode("utf-8")).hexdigest(),
    }
    provenance_json_str = format_provenance_json(
        asset_bundle=asset_bundle,
        campaign_config_path=campaign_config_path,
        args_dict=args_dict,
        timestamp_utc=timestamp_utc,
        output_artifact_hashes=sibling_artifact_hashes,
    )

    content_map: dict[str, str] = {
        REPORT_JSON: report_json_str,
        REPORT_MD: report_md_str,
        BANK_INVENTORY_CSV: bank_csv_str,
        LINEAGE_SUMMARY_CSV: lineage_csv_str,
        DUPLICATE_REVIEW_CSV: dup_csv_str,
        PROVENANCE_JSON: provenance_json_str,
    }

    # 8. Staged directory publication (single-rename for new output_dir; best-effort rollback on overwrite)
    publish_artifacts_atomically(output_dir_path, content_map, overwrite=overwrite)

    return exit_code


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_CLI_ERROR

    try:
        rc = run_v2_dataset_audit(
            asset_root=args.asset_root,
            campaign_config=args.campaign_config,
            output_dir=args.output_dir,
            allow_inconclusive_tokenizer=args.allow_inconclusive_tokenizer,
            overwrite=args.overwrite,
            snapshot_root=args.snapshot_root,
        )
        return rc
    except FileExistsError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_CLI_ERROR
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        print(f"Audit execution error: {exc}", file=sys.stderr)
        return EXIT_CLI_ERROR


if __name__ == "__main__":
    sys.exit(main())
