"""Independent reload, staging, verification, and publication of aggregate evidence."""

from __future__ import annotations

import ctypes
import errno
import hashlib
import os
import signal
import stat
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from paper1.engine_event_source import _open_directory
from paper1.engine_overhead_analysis import (
    AggregateEvidence,
    OverheadAnalysisReport,
    analyze_overhead_study,
)
from paper1.engine_overhead_artifacts import _read_bundle, attest_condition_bundle
from paper1.engine_overhead_collection import _decode_collection
from paper1.engine_overhead_condition_validation import load_overhead_condition_report
from paper1.engine_overhead_evidence import (
    ConditionExecution,
    FileDigest,
    LifecycleRecord,
    LifecycleState,
    canonical_protected_source_hashes,
)
from paper1.engine_overhead_prepare import OverheadPreparation, load_overhead_manifest
from paper1.engine_overhead_reports import (
    AGGREGATE_DIRECTORY_NAME,
    AGGREGATE_JSON_NAME,
    AGGREGATE_MARKDOWN_NAME,
    AGGREGATE_SCHEMA_VERSION,
    AggregateOverheadReport,
    RunDigest,
    render_overhead_markdown,
)
from paper1.engine_overhead_workload import OverheadCondition
from paper1.json_evidence import strict_json_loads
from paper1.records import RequestStatus


@dataclass(frozen=True, slots=True)
class StagedOverheadReport:
    """Worker-owned, unpublished report bytes in one fresh directory."""

    path: Path
    json_path: Path
    markdown_path: Path
    report: AggregateOverheadReport


@dataclass(frozen=True, slots=True)
class VerifiedStagedOverheadReport:
    """Parent-reopened staging that is safe to publish exactly once."""

    path: Path
    json_path: Path
    markdown_path: Path
    report: AggregateOverheadReport
    directory_identity: tuple[int, int]


@dataclass(frozen=True, slots=True)
class PublishedOverheadReport:
    status: str
    reasons: tuple[str, ...]
    json_path: Path
    markdown_path: Path


@dataclass(frozen=True, slots=True)
class _RenameSourceGuard:
    """Identity that must still name the worker staging leaf at publication."""

    parent_fd: int
    name: str
    identity: tuple[int, int]


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _read_regular(path: Path) -> bytes:
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("strict regular evidence file is required")
    return path.read_bytes()


def _identity(stat_result: os.stat_result) -> tuple[int, int]:
    return stat_result.st_dev, stat_result.st_ino


def _lifecycle(path: Path | None) -> tuple[LifecycleRecord | None, str | None, tuple[str, ...]]:
    if path is None:
        return None, None, ("MISSING_LIFECYCLE_EVIDENCE",)
    try:
        raw = _read_regular(Path(path))
        record = LifecycleRecord.from_payload(strict_json_loads(raw))
        if raw != record.to_json_bytes():
            raise ValueError("lifecycle record is not canonical")
    except (OSError, TypeError, ValueError):
        return None, None, ("INVALID_LIFECYCLE_EVIDENCE",)
    return record, _sha(raw), ()


def _invalid_report(
    preparation: OverheadPreparation, manifest_sha: str, *, lifecycle_sha: str | None,
    lifecycle_outcome: str | None, reasons: tuple[str, ...], generated_at: datetime,
) -> AggregateOverheadReport:
    return AggregateOverheadReport(
        schema_version=AGGREGATE_SCHEMA_VERSION, study_id=preparation.study_id,
        preparation_manifest_sha256=manifest_sha, lifecycle_record_sha256=lifecycle_sha,
        lifecycle_outcome=lifecycle_outcome, condition_bundle_manifest_sha256=(),
        c_validation_report_sha256=(), integrity_results=tuple(dict.fromkeys(reasons)),
        condition_metrics=(), metric_decisions=(), overlap_count=0, queue_count=0,
        coverage_sufficient=False,
        status_rule_trace=("mandatory evidence failed", "status=INVALID_EVIDENCE"),
        status="INVALID_EVIDENCE",
        bounded_limitations=("No statistical inference: mandatory evidence is incomplete or invalid.",),
        generated_at_utc=generated_at,
    )


def _expected_ref(preparation: OverheadPreparation, record: LifecycleRecord) -> tuple[str, ...]:
    if record.lifecycle_outcome != "COMPLETE":
        return ("INCOMPLETE_LIFECYCLE",)
    expected = preparation.plan.runs
    if len(record.condition_runs) != len(expected):
        return ("INVALID_LIFECYCLE_RUN_COUNT",)
    reasons: list[str] = []
    if (record.stop_reasons or not record.no_owned_processes
            or not record.listener_released or record.deadline_exhausted):
        reasons.append("INVALID_LIFECYCLE_FINAL_STATE")
    # The inner record retains its last condition sample; post-study final
    # checks belong to the outer supervisor and are not aggregate inputs.
    sample = record.final_power_sample
    if (sample is None or sample.stage != "POST_CONDITION" or not sample.ac_power
            or sample.low_power_mode or sample.thermal_warning is True):
        reasons.append("INVALID_LIFECYCLE_FINAL_POWER")
    for ref, run in zip(record.condition_runs, expected, strict=True):
        identity = (ref.run_id, ref.block_index, ref.order_position, ref.condition)
        if identity != (run.run_id, run.block_index, run.order_position, run.condition):
            reasons.append("LIFECYCLE_PLAN_IDENTITY_MISMATCH")
            continue
        state = LifecycleState.C_VALIDATED if run.condition is OverheadCondition.C else LifecycleState.BUNDLE_PUBLISHED
        if ref.state is not state:
            reasons.append("LIFECYCLE_STATE_INCOMPLETE")
        if ref.condition_bundle != f"live/condition-bundles/{run.run_id}":
            reasons.append("LIFECYCLE_BUNDLE_PATH_MISMATCH")
        if run.condition is OverheadCondition.C and ref.c_validation_report != f"reports/{run.run_id}-condition-validation.json":
            reasons.append("LIFECYCLE_C_REPORT_PATH_MISMATCH")
    return tuple(dict.fromkeys(reasons))


def _rows_match_plan(rows, run) -> bool:
    ordered = tuple(sorted(rows, key=lambda row: row.sequence_index))
    if len(ordered) != 16:
        return False
    for row, attempt in zip(ordered, run.attempts, strict=True):
        if (
            row.pair_key, row.sequence_index, row.phase, row.dispatch_mode, row.burst_group,
            row.cell_id, row.family, row.prompt_sha256, row.expected_input_tokens,
            row.output_tokens_max, row.generation_mode, row.temperature,
        ) != (
            attempt.pair_key, attempt.sequence_index, attempt.phase, attempt.dispatch_mode,
            attempt.burst_group, attempt.cell_id, attempt.family, attempt.prompt_sha256,
            attempt.spec.expected_input_tokens, attempt.spec.output_tokens_max,
            attempt.spec.generation_mode, attempt.spec.temperature,
        ):
            return False
    return True


def _execution_matches_preparation(execution: ConditionExecution, preparation: OverheadPreparation, run) -> bool:
    """Rebind retained execution provenance; never trust producer-time checks alone."""
    condition = run.condition.value
    source = getattr(preparation.source_preparation, f"{condition.lower()}_root")
    protected = canonical_protected_source_hashes(
        FileDigest(item.relative_path, item.sha256, item.size_bytes)
        for item in preparation.source_preparation.protected_files if item.condition == condition
    )
    if execution.source_root != str(source) or execution.protected_source_hashes != protected:
        return False
    expected_environment = {} if run.condition is OverheadCondition.A else {
        "PAPER1_MEI_RUN_ID": run.run_id,
        "PAPER1_MEI_SERVER_INSTANCE_ID": run.run_id,
        "PAPER1_MEI_ENABLED": "1" if run.condition is OverheadCondition.C else "0",
        "PAPER1_MEI_STAGING_DIR": str(Path(preparation.paths["staging_root"]) / run.run_id / "engine"),
    }
    if {entry.name: entry.value for entry in execution.instrumentation_environment} != expected_environment:
        return False
    expected_paths = {str(source / item.relative_path): item.sha256 for item in protected}
    if not execution.resolved_module_paths:
        return False
    return all(
        module.resolved_path in expected_paths and expected_paths[module.resolved_path] == module.sha256
        for module in execution.resolved_module_paths
    )


def _execution_integrity_reasons(execution: ConditionExecution, collection, run, files) -> tuple[str, ...]:
    """Independently require a successfully completed condition before analysis."""
    reasons: list[str] = []
    expected = tuple(attempt.pair_key for attempt in run.attempts)
    if (
        execution.planned_pair_keys != expected
        or execution.attempted_pair_keys != expected
        or execution.terminal_pair_keys != collection.completed_order
        or execution.failed_pair_keys
        or execution.undispatched_pair_keys
        or execution.stop_reasons
        or (execution.planned_count, execution.attempted_count, execution.terminal_count,
            execution.failed_count, execution.undispatched_count) != (16, 16, 16, 0, 0)
        or collection.stop_reasons
        or collection.undispatched_pair_keys
        or len(collection.rows) != 16
        or any(row.status is not RequestStatus.COMPLETED for row in collection.rows)
    ):
        reasons.append("INVALID_CONDITION_ACCOUNTING")
    allowed_server_exits = (
        {0, -signal.SIGTERM}
        if run.condition in {OverheadCondition.A, OverheadCondition.B}
        else {0}
    )
    if execution.client_exit_code != 0 or execution.server_exit_code not in allowed_server_exits:
        reasons.append("INVALID_CONDITION_CHILD_EXIT")
    if not (execution.cleanup_started and execution.cleanup_complete and execution.listener_released):
        reasons.append("INCOMPLETE_CONDITION_CLEANUP")
    stages = tuple(sample.stage for sample in execution.power_samples)
    if (
        len(stages) < 2
        or stages[0] != "PRE_LAUNCH"
        or stages[-1] != "POST_CONDITION"
        or any(stage != "RUNNING" for stage in stages[1:-1])
        or any(
            not sample.ac_power
            or sample.low_power_mode
            or sample.thermal_warning is True
            for sample in execution.power_samples
        )
        or any(
            current.monotonic_ns >= following.monotonic_ns
            for current, following in zip(execution.power_samples, execution.power_samples[1:])
        )
    ):
        reasons.append("INVALID_CONDITION_POWER_HISTORY")
    engine_files = {name for name in files if name.startswith("engine/")}
    expected_engine_files = {
        "engine/events.jsonl", "engine/joins.json", "engine/recorder-health.json",
    }
    if (
        (run.condition in {OverheadCondition.A, OverheadCondition.B} and engine_files)
        or (run.condition is OverheadCondition.C and engine_files != expected_engine_files)
    ):
        reasons.append("INVALID_CONDITION_ENGINE_EVIDENCE")
    return tuple(reasons)


def _triple_pairing_reasons(rows) -> tuple[str, ...]:
    """Enforce observed token/finish equality for all setup and measured triples."""
    grouped: dict[tuple[int, str], list] = {}
    for row in rows:
        grouped.setdefault((row.block_index, row.pair_key), []).append(row)
    reasons: list[str] = []
    for triple in grouped.values():
        if len(triple) != 3 or {row.condition for row in triple} != set(OverheadCondition):
            reasons.append("INCOMPLETE_OR_SWAPPED_ABC_TRIPLE")
            continue
        values = {(row.input_tokens, row.output_tokens_actual, row.finish_reason) for row in triple}
        if len(values) != 1:
            reasons.append("ABC_TOKEN_OR_FINISH_MISMATCH")
    return tuple(dict.fromkeys(reasons))


def _complete_report(
    preparation: OverheadPreparation, manifest_sha: str, record: LifecycleRecord,
    lifecycle_sha: str, generated_at: datetime,
) -> AggregateOverheadReport:
    state_reasons = _expected_ref(preparation, record)
    if state_reasons:
        return _invalid_report(preparation, manifest_sha, lifecycle_sha=lifecycle_sha,
                               lifecycle_outcome=record.lifecycle_outcome, reasons=state_reasons,
                               generated_at=generated_at)
    bundle_digests: list[RunDigest] = []
    c_digests: list[RunDigest] = []
    rows = []
    c_reports = []
    thermal_unknown = record.final_power_sample.thermal_warning is None
    try:
        for ref, run in zip(record.condition_runs, preparation.plan.runs, strict=True):
            bundle = Path(preparation.paths["condition_bundle_root"]) / run.run_id
            attested = attest_condition_bundle(bundle, expected_manifest_sha256=ref.condition_bundle_manifest_sha256)
            manifest, raw, files = _read_bundle(bundle)
            if _sha(raw) != attested.condition_bundle_manifest_sha256:
                raise ValueError("bundle changed after attestation")
            expected_source = getattr(preparation.source_preparation, f"{run.condition.value.lower()}_tree_sha256")
            if (
                manifest.preparation_manifest_sha256 != manifest_sha
                or manifest.workload_sha256 != preparation.paths["workload_sha256"]
                or manifest.source_tree_sha256 != expected_source
                or (manifest.study_id, manifest.run_id, manifest.block_index, manifest.order_position, manifest.condition)
                != (preparation.study_id, run.run_id, run.block_index, run.order_position, run.condition)
            ):
                raise ValueError("bundle differs from preparation")
            collection = _decode_collection(files)
            collection_rows = collection.rows
            execution = ConditionExecution.from_payload(strict_json_loads(files["condition-execution.json"]))
            if (not _rows_match_plan(collection_rows, run)
                    or not _execution_matches_preparation(execution, preparation, run)):
                raise ValueError("bundle rows differ from frozen plan")
            execution_reasons = _execution_integrity_reasons(execution, collection, run, files)
            if (run == preparation.plan.runs[-1]
                    and (not execution.power_samples or record.final_power_sample != execution.power_samples[-1])):
                execution_reasons += ("LIFECYCLE_FINAL_POWER_MISMATCH",)
            if execution_reasons:
                return _invalid_report(
                    preparation, manifest_sha, lifecycle_sha=lifecycle_sha,
                    lifecycle_outcome=record.lifecycle_outcome, reasons=execution_reasons,
                    generated_at=generated_at,
                )
            thermal_unknown |= any(sample.thermal_warning is None for sample in execution.power_samples)
            bundle_digests.append(RunDigest(run.run_id, attested.condition_bundle_manifest_sha256))
            rows.extend(collection_rows)
            if run.condition is OverheadCondition.C:
                report_path = Path(preparation.paths["report_root"]) / f"{run.run_id}-condition-validation.json"
                report = load_overhead_condition_report(
                    report_path, bundle, expected_report_sha256=ref.c_validation_report_sha256
                )
                if (
                    report.status != "OVERHEAD_CONDITION_VERIFIED"
                    or (report.study_id, report.run_id, report.block_index, report.order_position, report.condition)
                    != (preparation.study_id, run.run_id, run.block_index, run.order_position, run.condition)
                ):
                    raise ValueError("C report is incomplete or mismatched")
                c_digests.append(RunDigest(run.run_id, ref.c_validation_report_sha256))
                c_reports.append(report)
    except (OSError, TypeError, ValueError):
        return _invalid_report(preparation, manifest_sha, lifecycle_sha=lifecycle_sha,
                               lifecycle_outcome=record.lifecycle_outcome,
                               reasons=("INVALID_OR_MISSING_CONDITION_EVIDENCE",), generated_at=generated_at)
    pairing_reasons = _triple_pairing_reasons(rows)
    if pairing_reasons:
        return _invalid_report(preparation, manifest_sha, lifecycle_sha=lifecycle_sha,
                               lifecycle_outcome=record.lifecycle_outcome, reasons=pairing_reasons,
                               generated_at=generated_at)
    expected_pairs = tuple(
        attempt.pair_key for run in preparation.plan.runs if run.condition is OverheadCondition.A
        for attempt in run.attempts if attempt.sequence_index >= 4
    )
    analysis: OverheadAnalysisReport = analyze_overhead_study(AggregateEvidence(
        integrity_reasons=(), rows=tuple(rows), expected_pair_keys=expected_pairs,
        overlap_flags=tuple(report.observed_overlap for report in c_reports),
        queue_flags=tuple(report.queued_while_active for report in c_reports),
    ))
    if analysis.status == "INVALID_EVIDENCE":
        return _invalid_report(preparation, manifest_sha, lifecycle_sha=lifecycle_sha,
                               lifecycle_outcome=record.lifecycle_outcome,
                               reasons=analysis.integrity_reasons or ("INVALID_ANALYSIS_EVIDENCE",),
                               generated_at=generated_at)
    trace = [f"analysis_status={analysis.status}"]
    trace.extend(f"{decision.metric_name}:C/B={decision.logger_status};B/A={decision.patch_status}" for decision in analysis.metric_decisions)
    trace.append(f"coverage:overlap={analysis.overlap_count}/6;queue={analysis.queue_count}/6")
    limitations = ("Finite six-block gate; it does not establish broader performance generality.",)
    if thermal_unknown:
        limitations += ("Thermal warning information was unknown for at least one sample; absence of throttling is not established.",)
    return AggregateOverheadReport(
        schema_version=AGGREGATE_SCHEMA_VERSION, study_id=preparation.study_id,
        preparation_manifest_sha256=manifest_sha, lifecycle_record_sha256=lifecycle_sha,
        lifecycle_outcome=record.lifecycle_outcome, condition_bundle_manifest_sha256=tuple(bundle_digests),
        c_validation_report_sha256=tuple(c_digests), integrity_results=analysis.integrity_reasons,
        condition_metrics=analysis.condition_metrics, metric_decisions=analysis.metric_decisions,
        overlap_count=analysis.overlap_count, queue_count=analysis.queue_count,
        coverage_sufficient=analysis.coverage_sufficient, status_rule_trace=tuple(trace),
        status=analysis.status,
        bounded_limitations=limitations,
        generated_at_utc=generated_at,
    )


def _build_report(manifest_path: Path, lifecycle_path: Path | None, generated_at: datetime) -> AggregateOverheadReport:
    preparation = load_overhead_manifest(Path(manifest_path))
    manifest_sha = _sha(_read_regular(Path(manifest_path)))
    record, lifecycle_sha, lifecycle_reasons = _lifecycle(lifecycle_path)
    if record is None:
        return _invalid_report(preparation, manifest_sha, lifecycle_sha=None, lifecycle_outcome=None,
                               reasons=lifecycle_reasons, generated_at=generated_at)
    if record.study_id != preparation.study_id or record.preparation_manifest_sha256 != manifest_sha:
        return _invalid_report(preparation, manifest_sha, lifecycle_sha=lifecycle_sha,
                               lifecycle_outcome=record.lifecycle_outcome,
                               reasons=("LIFECYCLE_MANIFEST_MISMATCH",), generated_at=generated_at)
    return _complete_report(preparation, manifest_sha, record, lifecycle_sha, generated_at)


def _stage_boundary(preparation: OverheadPreparation, staging: Path) -> None:
    root = Path(preparation.paths["report_root"])
    staging_root = Path(preparation.paths["staging_root"])
    if not staging.is_absolute() or staging.parent != staging_root or staging.name in {"", ".", ".."}:
        raise ValueError("worker staging must be a direct manifest-authorized staging child")
    if staging.is_symlink() or os.path.lexists(staging):
        raise FileExistsError("fresh staging directory is required")
    if staging_root == root or root in staging_root.parents:
        raise ValueError("worker staging cannot equal or be below the canonical report root")
    # A descriptor opened with O_NOFOLLOW validates the authorized parent before
    # any mkdir/write. The manifest attester already rejects symlinked roots.
    descriptor = _open_directory(staging_root)
    os.close(descriptor)


def _fsync_directory(path: Path) -> None:
    descriptor = _open_directory(path)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _read_regular_at(directory_fd: int, name: str) -> bytes:
    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory_fd)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("strict regular evidence file is required")
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            return stream.read()
    finally:
        os.close(descriptor)


def _verified_staging_bytes(directory_fd: int, report: AggregateOverheadReport) -> tuple[bytes, bytes]:
    if set(os.listdir(directory_fd)) != {AGGREGATE_JSON_NAME, AGGREGATE_MARKDOWN_NAME}:
        raise ValueError("verified staging inventory changed before publication")
    json_raw = _read_regular_at(directory_fd, AGGREGATE_JSON_NAME)
    markdown_raw = _read_regular_at(directory_fd, AGGREGATE_MARKDOWN_NAME)
    if json_raw != report.to_json_bytes() or markdown_raw != render_overhead_markdown(report):
        raise ValueError("verified staging bytes changed before publication")
    return json_raw, markdown_raw


def _discard_handoff(directory_fd: int, name: str, identity: tuple[int, int]) -> None:
    """Remove only an unchanged, process-created handoff directory."""
    try:
        handoff_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory_fd)
    except OSError:
        return
    try:
        if _identity(os.fstat(handoff_fd)) != identity:
            return
        if set(os.listdir(handoff_fd)) != {AGGREGATE_JSON_NAME, AGGREGATE_MARKDOWN_NAME}:
            return
        os.unlink(AGGREGATE_JSON_NAME, dir_fd=handoff_fd)
        os.unlink(AGGREGATE_MARKDOWN_NAME, dir_fd=handoff_fd)
    finally:
        os.close(handoff_fd)
    try:
        os.rmdir(name, dir_fd=directory_fd)
        os.fsync(directory_fd)
    except OSError:
        return


def _private_handoff(
    directory_fd: int, json_raw: bytes, markdown_raw: bytes,
) -> tuple[str, tuple[int, int]]:
    """Bind verified bytes to a fresh directory below the parent-only root."""
    name = f".aggregate-{uuid.uuid4().hex}.staging"
    os.mkdir(name, 0o700, dir_fd=directory_fd)
    handoff_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory_fd)
    identity = _identity(os.fstat(handoff_fd))
    try:
        for child, raw in ((AGGREGATE_JSON_NAME, json_raw), (AGGREGATE_MARKDOWN_NAME, markdown_raw)):
            descriptor = os.open(
                child, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=handoff_fd,
            )
            try:
                view = memoryview(raw)
                while view:
                    written = os.write(descriptor, view)
                    if written == 0:
                        raise OSError("short handoff write")
                    view = view[written:]
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        os.fsync(handoff_fd)
        return name, identity
    except BaseException:
        _discard_handoff(directory_fd, name, identity)
        raise
    finally:
        os.close(handoff_fd)


def stage_independent_overhead_report(
    manifest_path: Path, lifecycle_record_path: Path | None, fresh_staging_dir: Path,
) -> StagedOverheadReport:
    """Worker-safe strict reload that creates only an unpublished fresh directory."""
    preparation = load_overhead_manifest(Path(manifest_path))
    staging = Path(fresh_staging_dir)
    _stage_boundary(preparation, staging)
    report = _build_report(Path(manifest_path), lifecycle_record_path, datetime.now(UTC))
    parent_fd = _open_directory(staging.parent)
    stage_fd = None
    try:
        os.mkdir(staging.name, 0o700, dir_fd=parent_fd)
        stage_fd = os.open(staging.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
        for name, raw in ((AGGREGATE_JSON_NAME, report.to_json_bytes()),
                          (AGGREGATE_MARKDOWN_NAME, render_overhead_markdown(report))):
            descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=stage_fd)
            try:
                os.write(descriptor, raw)
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        os.fsync(stage_fd)
    finally:
        if stage_fd is not None:
            os.close(stage_fd)
        os.close(parent_fd)
    json_path, markdown_path = staging / AGGREGATE_JSON_NAME, staging / AGGREGATE_MARKDOWN_NAME
    return StagedOverheadReport(staging, json_path, markdown_path, report)


def verify_staged_overhead_report(
    staged: StagedOverheadReport, *, manifest_path: Path, lifecycle_record_path: Path | None,
) -> VerifiedStagedOverheadReport:
    """Parent-only re-open and independent recomputation after worker exit."""
    if type(staged) is not StagedOverheadReport:
        raise TypeError("strict staged report required")
    path = Path(staged.path)
    if path.is_symlink() or not path.is_dir() or {child.name for child in path.iterdir()} != {AGGREGATE_JSON_NAME, AGGREGATE_MARKDOWN_NAME}:
        raise ValueError("staged report inventory is not exact")
    raw = _read_regular(path / AGGREGATE_JSON_NAME)
    report = AggregateOverheadReport.from_json_bytes(raw)
    if report != staged.report:
        raise ValueError("staged report object differs from reopened bytes")
    if _read_regular(path / AGGREGATE_MARKDOWN_NAME) != render_overhead_markdown(report):
        raise ValueError("staged Markdown differs from canonical JSON report")
    expected = _build_report(Path(manifest_path), lifecycle_record_path, report.generated_at_utc)
    if report != expected:
        raise ValueError("staged report differs from independently reloaded evidence")
    descriptor = _open_directory(path)
    try:
        identity = _identity(os.fstat(descriptor))
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return VerifiedStagedOverheadReport(path, path / AGGREGATE_JSON_NAME, path / AGGREGATE_MARKDOWN_NAME, report, identity)


def _rename_no_replace(
    source_parent_fd: int, source: str, destination_parent_fd: int, destination: str,
    *, source_guard: _RenameSourceGuard | None = None,
) -> None:
    if source_guard is not None and _identity(os.stat(
        source_guard.name, dir_fd=source_guard.parent_fd, follow_symlinks=False,
    )) != source_guard.identity:
        raise ValueError("verified staging leaf identity changed before publication")
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        rename, flag = libc.renameatx_np, 4
    elif sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        rename, flag = libc.renameat2, 1
    else:
        raise OSError(errno.ENOTSUP, "no-replace directory rename unavailable")
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(source_parent_fd, os.fsencode(source), destination_parent_fd, os.fsencode(destination), flag):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), destination)


def publish_verified_overhead_report(
    verified: VerifiedStagedOverheadReport, report_root: Path,
) -> PublishedOverheadReport:
    """Atomically publish exactly one parent-verified staging directory without overwrite."""
    if type(verified) is not VerifiedStagedOverheadReport:
        raise TypeError("strict verified staged report required")
    root, staged = Path(report_root), Path(verified.path)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("strict canonical report root is required")
    if os.path.lexists(root / AGGREGATE_DIRECTORY_NAME):
        raise FileExistsError(root / AGGREGATE_DIRECTORY_NAME)
    if staged.is_symlink() or staged.parent.is_symlink() or not staged.is_dir() or root.resolve().is_relative_to(staged.resolve()):
        raise ValueError("staging and canonical report roots are unsafe")
    if {child.name for child in staged.iterdir()} != {AGGREGATE_JSON_NAME, AGGREGATE_MARKDOWN_NAME}:
        raise ValueError("verified staging inventory changed before publication")
    if (_read_regular(staged / AGGREGATE_JSON_NAME) != verified.report.to_json_bytes()
            or _read_regular(staged / AGGREGATE_MARKDOWN_NAME) != render_overhead_markdown(verified.report)):
        raise ValueError("verified staging bytes changed before publication")
    source_fd, destination_fd = _open_directory(staged.parent), _open_directory(root)
    handoff_name = None
    handoff_identity = None
    try:
        root_mode = os.fstat(destination_fd).st_mode
        if os.fstat(destination_fd).st_uid != os.geteuid() or root_mode & 0o022:
            raise ValueError("canonical report root must be parent-exclusive")
        source_leaf_fd = os.open(staged.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=source_fd)
        try:
            if _identity(os.fstat(source_leaf_fd)) != verified.directory_identity:
                raise ValueError("verified staging directory identity changed before publication")
            json_raw, markdown_raw = _verified_staging_bytes(source_leaf_fd, verified.report)
        finally:
            os.close(source_leaf_fd)
        handoff_name, handoff_identity = _private_handoff(destination_fd, json_raw, markdown_raw)
        _rename_no_replace(
            destination_fd, handoff_name, destination_fd, AGGREGATE_DIRECTORY_NAME,
            source_guard=_RenameSourceGuard(source_fd, staged.name, verified.directory_identity),
        )
        handoff_name = None
        os.fsync(destination_fd)
        published_fd = os.open(
            AGGREGATE_DIRECTORY_NAME, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=destination_fd,
        )
        try:
            if _identity(os.fstat(published_fd)) != handoff_identity:
                raise ValueError("atomic publication did not retain the verified directory identity")
            if _verified_staging_bytes(published_fd, verified.report) != (json_raw, markdown_raw):
                raise ValueError("published report bytes changed")
        finally:
            os.close(published_fd)
    finally:
        if handoff_name is not None and handoff_identity is not None:
            _discard_handoff(destination_fd, handoff_name, handoff_identity)
        os.close(source_fd)
        os.close(destination_fd)
    published = root / AGGREGATE_DIRECTORY_NAME
    json_path, markdown_path = published / AGGREGATE_JSON_NAME, published / AGGREGATE_MARKDOWN_NAME
    return PublishedOverheadReport(verified.report.status, verified.report.integrity_results, json_path, markdown_path)
