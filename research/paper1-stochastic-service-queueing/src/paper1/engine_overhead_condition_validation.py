"""Offline exact C validation, independent of historical smoke accounting.

Only count-independent v1 event invariants are reused. Preparation/runtime/model
attestation is the aggregate validator's responsibility; this boundary attests
the canonical condition bundle and its source inventory, not live installations.
"""

from __future__ import annotations

import math
import os
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass, fields
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from typing import ClassVar, Self

from paper1.engine_event_runtime import (
    EVENT_SCHEMA_VERSION,
    EVENT_SEMANTICS_VERSION,
    INSTRUMENTATION_VERSION,
    EngineEvent,
)
from paper1.engine_event_source import _open_directory
from paper1.engine_event_validation import _event_shape, _identity_index, _lifecycle, _state
from paper1.engine_overhead_artifacts import _read_bundle, attest_condition_bundle
from paper1.engine_overhead_collection import (
    _check_directory,
    _decode_collection,
    _read_file,
    _sha,
    _write_file,
)
from paper1.engine_overhead_evidence import (
    ConditionExecution,
    FileDigest,
    _block_position,
    _boolean,
    _bound_run_id,
    _canonical_bytes,
    _digest,
    _exact_payload,
    _parse_utc,
    _safe_id,
    _utc_datetime,
    canonical_protected_source_hashes,
)
from paper1.engine_overhead_source import _inventory, _tree_sha256
from paper1.engine_overhead_workload import OverheadCondition
from paper1.json_evidence import strict_json_loads
from paper1.records import RequestStatus

_VERSIONS = {"instrumentation_version": INSTRUMENTATION_VERSION,
             "event_semantics_version": EVENT_SEMANTICS_VERSION,
             "event_schema_version": EVENT_SCHEMA_VERSION}
_DURATIONS = ("W_engine_ms", "S_res_ms", "T_engine_ms", "frontend_to_engine_ms",
              "enqueue_to_first_token_ms", "admission_to_first_token_ms")
_JOIN_FIELDS = ("run_id", "server_instance_id", "attempt_id", "harness_request_id",
                "server_request_id", "epoch", "engine_uid", "rejection_reason")
_HEALTH_FIELDS = (*_VERSIONS, "enabled", "buffer_capacity_events", "event_count", "join_count",
                  "attempt_count", "epoch_count", "overflow_count", "recorder_error_count",
                  "stop_requested", "sealed", "flushed", "flush_failed", "flush_error")
_ORDERS = ("ABC", "ACB", "BAC", "BCA", "CAB", "CBA")


@dataclass(frozen=True, slots=True)
class OverheadConditionCapabilities:
    identity_joins: bool
    completed_request_engine_time: bool
    admission_state_consistency: bool
    error_cancellation_accounting: bool
    source_clock_recorder_integrity: bool

    def __post_init__(self) -> None:
        for field in fields(self):
            _boolean(getattr(self, field.name), field.name)

    def to_payload(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_payload(cls, payload: object) -> Self:
        return cls(**_exact_payload(payload, tuple(f.name for f in fields(cls)), cls.__name__))


@dataclass(frozen=True, slots=True)
class OverheadConditionMetric:
    pair_key: str
    W_engine_ms: float | None
    S_res_ms: float | None
    T_engine_ms: float | None
    frontend_to_engine_ms: float | None
    enqueue_to_first_token_ms: float | None
    admission_to_first_token_ms: float | None

    def __post_init__(self) -> None:
        _safe_id(self.pair_key, "pair_key")
        for name in _DURATIONS:
            value = getattr(self, name)
            if value is not None and (type(value) not in {float, int}
                                      or not math.isfinite(value) or value < 0):
                raise ValueError("duration must be finite nonnegative or null")

    def to_payload(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_payload(cls, payload: object) -> Self:
        return cls(**_exact_payload(payload, ("pair_key", *_DURATIONS), cls.__name__))


@dataclass(frozen=True, slots=True)
class OverheadConditionValidationReport:
    schema_version: str
    study_id: str
    run_id: str
    block_index: int
    order_position: int
    condition: OverheadCondition
    condition_bundle_manifest_sha256: str
    status: str
    reasons: tuple[str, ...]
    observed_overlap: bool
    queued_while_active: bool
    capabilities: OverheadConditionCapabilities
    metrics: tuple[OverheadConditionMetric, ...]
    published_at_utc: datetime

    schema: ClassVar[str] = "paper1.mlx_engine_overhead_condition.v1"

    def __post_init__(self) -> None:
        if self.schema_version != self.schema:
            raise ValueError("wrong C report schema")
        _safe_id(self.study_id, "study_id")
        _safe_id(self.run_id, "run_id")
        block, position = _block_position(self.block_index, self.order_position)
        if self.condition != "C" or _ORDERS[block - 1][position - 1] != "C":
            raise ValueError("report requires the frozen C condition position")
        object.__setattr__(self, "condition", OverheadCondition.C)
        _bound_run_id(self.study_id, self.run_id, block, position, self.condition)
        _digest(self.condition_bundle_manifest_sha256, "bundle manifest digest")
        if self.status not in {"OVERHEAD_CONDITION_VERIFIED", "INVALID_EVIDENCE"}:
            raise ValueError("wrong C report status")
        if type(self.reasons) is not tuple or any(type(r) is not str for r in self.reasons):
            raise TypeError("reasons must be an immutable tuple of reason codes")
        for reason in self.reasons:
            _safe_id(reason, "reason")
        if self.reasons != tuple(sorted(set(self.reasons))):
            raise ValueError("reasons must be sorted and unique")
        _boolean(self.observed_overlap, "observed_overlap")
        _boolean(self.queued_while_active, "queued_while_active")
        if type(self.capabilities) is not OverheadConditionCapabilities:
            raise TypeError("strict capabilities required")
        if type(self.metrics) is not tuple or any(type(m) is not OverheadConditionMetric for m in self.metrics):
            raise TypeError("strict immutable metrics required")
        if len(self.metrics) > 16 or len({m.pair_key for m in self.metrics}) != len(self.metrics):
            raise ValueError("metric identities must be unique within sixteen attempts")
        verified = self.status == "OVERHEAD_CONDITION_VERIFIED"
        if verified:
            if (self.reasons or len(self.metrics) != 16
                    or not all(self.capabilities.to_payload().values())
                    or any(getattr(m, name) is None for m in self.metrics for name in _DURATIONS)):
                raise ValueError("verified C report must have complete capabilities and metrics")
        elif not self.reasons:
            raise ValueError("invalid report requires reasons")
        object.__setattr__(self, "published_at_utc", _utc_datetime(self.published_at_utc, "published_at_utc"))

    def to_payload(self) -> dict[str, object]:
        result = {f.name: getattr(self, f.name) for f in fields(self)}
        result.update(condition=self.condition.value, reasons=list(self.reasons),
                      capabilities=self.capabilities.to_payload(),
                      metrics=[m.to_payload() for m in self.metrics],
                      published_at_utc=self.published_at_utc.isoformat())
        return result

    def to_json_bytes(self) -> bytes:
        return _canonical_bytes(self.to_payload())

    @classmethod
    def from_payload(cls, payload: object) -> Self:
        values = dict(_exact_payload(payload, tuple(f.name for f in fields(cls)), cls.__name__))
        if type(values["reasons"]) is not list or type(values["metrics"]) is not list:
            raise TypeError("reasons and metrics require JSON arrays")
        values["reasons"] = tuple(values["reasons"])
        values["metrics"] = tuple(OverheadConditionMetric.from_payload(m) for m in values["metrics"])
        values["capabilities"] = OverheadConditionCapabilities.from_payload(values["capabilities"])
        values["published_at_utc"] = _parse_utc(values["published_at_utc"], "published_at_utc")
        return cls(**values)

    @classmethod
    def from_json_bytes(cls, raw: bytes) -> Self:
        if type(raw) is not bytes:
            raise TypeError("report JSON requires bytes")
        result = cls.from_payload(strict_json_loads(raw))
        if raw != result.to_json_bytes():
            raise ValueError("report JSON must be canonical")
        return result


def _accounting(execution, rows):
    keys = tuple(row.pair_key for row in rows)
    ordered = sorted(rows, key=lambda row: row.sequence_index)
    if (len(rows) != 16 or len(set(keys)) != 16
            or [row.sequence_index for row in ordered] != list(range(16))
            or execution.planned_pair_keys != tuple(row.pair_key for row in ordered)
            or execution.attempted_pair_keys != execution.planned_pair_keys
            or set(execution.terminal_pair_keys) != set(keys)
            or execution.failed_pair_keys or execution.undispatched_pair_keys or execution.stop_reasons
            or any(row.status is not RequestStatus.COMPLETED for row in rows)):
        return {"INVALID_EXECUTION_COUNTS"}
    # Client-domain order only: drain all eight sequential stages and each burst
    # before starting the next group. Never subtract a client and engine clock.
    groups = [[row] for row in ordered[:8]] + [ordered[8:12], ordered[12:]]
    if any(max(row.client_received_ns for row in before) > min(row.client_send_ns for row in after)
           for before, after in pairwise(groups)):
        return {"INVALID_DISPATCH_ORDER"}
    return set()


def _parse_engine(files):
    events = []
    for line in files["engine/events.jsonl"].splitlines():
        payload = _exact_payload(strict_json_loads(line), tuple(f.name for f in fields(EngineEvent)), "EngineEvent")
        event = EngineEvent(**payload)
        if not _event_shape(event):
            raise ValueError("invalid event shape")
        events.append(event)
    joins = strict_json_loads(files["engine/joins.json"])
    if type(joins) is not list:
        raise ValueError("joins must be an array")
    for join in joins:
        _exact_payload(join, _JOIN_FIELDS, "join")
        for name in _JOIN_FIELDS[:5]:
            _safe_id(join[name], name)
        if any(type(join[name]) is not int or join[name] < 0 for name in ("epoch", "engine_uid")):
            raise ValueError("completed joins need nonnegative engine identities")
        if join["rejection_reason"] is not None:
            raise ValueError("completed join cannot be rejected")
    health = _exact_payload(strict_json_loads(files["engine/recorder-health.json"]), _HEALTH_FIELDS, "recorder health")
    return events, joins, health


def _integrity(manifest, execution, events, joins, health):
    reasons = set()
    root = Path(execution.source_root)
    try:
        inventory = _inventory(root)
    except (OSError, ValueError):
        reasons.add("SOURCE_MISMATCH")
    else:
        protected = canonical_protected_source_hashes(
            FileDigest(relative_path, digest, size) for relative_path, digest, size in inventory
        )
        source = {str(root / relative_path): digest for relative_path, digest, _ in inventory}
        if (_tree_sha256(inventory) != manifest.source_tree_sha256
                or execution.protected_source_hashes != protected
                or any(source.get(m.resolved_path) != m.sha256 for m in execution.resolved_module_paths)):
            reasons.add("SOURCE_MISMATCH")
    environment = {item.name: item.value for item in execution.instrumentation_environment}
    instance = environment["PAPER1_MEI_SERVER_INSTANCE_ID"]
    _safe_id(instance, "server_instance_id")
    producers = defaultdict(list)
    for event in events:
        if event.run_id != execution.run_id or event.server_instance_id != instance:
            reasons.add("INVALID_CLOCK_DOMAIN")
        producers[event.producer_id].append(event)
    for stream in producers.values():
        stream.sort(key=lambda event: event.producer_seq)
        if len({e.producer_seq for e in stream}) != len(stream):
            reasons.add("INVALID_PRODUCER_SEQUENCE")
        if any(a.timestamp_ns > b.timestamp_ns for a, b in pairwise(stream)):
            reasons.add("INVALID_TIMING")
    expected = dict(_VERSIONS, enabled=True, buffer_capacity_events=8192, event_count=len(events),
                    join_count=len(joins), attempt_count=16,
                    epoch_count=len({e.epoch for e in events if e.epoch is not None}),
                    overflow_count=0, recorder_error_count=0, stop_requested=False,
                    sealed=True, flushed=True, flush_failed=False, flush_error=None)
    if any(type(health[k]) is not type(v) or health[k] != v for k, v in expected.items()) or len(events) > 8192:
        reasons.add("RECORDER_INTEGRITY_FAILURE")
    return reasons, {"run_id": execution.run_id, "server_instance_id": instance}


def _coverage(events, intervals):
    starts = {}
    for event in events:
        if event.kind in {"FIRST_ADMITTED", "ADMISSION_SNAPSHOT"}:
            key = event.epoch, event.admission_decision_id
            starts[key] = min(starts.get(key, event.timestamp_ns), event.timestamp_ns)
    overlap = queued = False
    for a in intervals:
        for b in intervals:
            if a[:2] == b[:2] or a[0] != b[0]:
                continue
            overlap |= max(a[3], b[3]) < min(a[4], b[4])
            queued |= a[5] != b[5] and max(a[2], b[3]) < min(starts[a[0], a[5]], b[4])
    return overlap, queued


def _validate(condition_bundle: Path, published_at: datetime) -> OverheadConditionValidationReport:
    attested = attest_condition_bundle(condition_bundle)
    manifest, raw, files = _read_bundle(condition_bundle)
    if _sha(raw) != attested.condition_bundle_manifest_sha256:
        raise ValueError("bundle changed after attestation")
    if manifest.condition is not OverheadCondition.C:
        raise ValueError("only condition C has an engine validation report")
    execution = ConditionExecution.from_payload(strict_json_loads(files["condition-execution.json"]))
    rows = _decode_collection(files).rows
    account = _accounting(execution, rows)
    caps = OverheadConditionCapabilities(False, False, False, False, False)
    metrics = ()
    overlap = queued = False
    reasons = set(account)
    try:
        events, joins, health = _parse_engine(files)
    except (ValueError, TypeError, KeyError):
        reasons.add("INVALID_ENGINE_SCHEMA")
    else:
        integrity, identity_domain = _integrity(manifest, execution, events, joins, health)
        client_rows = [{"request_id": row.pair_key, "phase": row.phase,
                        "status": "SUCCESS" if row.status is RequestStatus.COMPLETED else row.status.value,
                        "server_request_id": row.response_id, "expected_input_tokens": row.expected_input_tokens,
                        "output_tokens_max": row.output_tokens_max, "input_tokens": row.input_tokens,
                        "completion_tokens": row.output_tokens_actual, "finish_reason": row.finish_reason,
                        "filtered_control_tokens": 0} for row in rows]
        identity, index, attempt_rows, resolved = _identity_index(events, joins, client_rows, identity_domain)
        try:
            lifecycle, values, intervals, _, complete, removal = _lifecycle(
                resolved, index, attempt_rows, False)
        except OverflowError:
            # The raw schema permits arbitrary-size integer timestamps. Reject
            # an unrepresentable duration locally, without changing the frozen
            # smoke helper or retaining a partially calculated metric set.
            lifecycle = {"INVALID_ENGINE_NUMERIC_RANGE"}
            integrity |= lifecycle
            values, intervals = [], []
            complete = removal = False
        state = _state(events)
        row_index = {row.pair_key: row for row in rows}
        for event in resolved:
            if "prompt_hash" in event.payload:
                joined = index.get(event.attempt_id, {})
                row = row_index.get(joined.get("harness_request_id"))
                if row is None or event.payload["prompt_hash"] != row.prompt_sha256:
                    identity.add("PROMPT_HASH_MISMATCH")
        caps = OverheadConditionCapabilities(not identity, complete and not lifecycle and len(values) == 16,
                                             not state and removal and bool(events),
                                             not lifecycle and not account, not integrity)
        reasons |= integrity | identity | lifecycle | state
        if not reasons:
            overlap, queued = _coverage(events, intervals)
        # Untrustworthy joins cannot label metrics. Invalid individual durations
        # remain explicit null; no negative/NaN numbers leak into canonical JSON.
        if not identity and len(values) == len(rows) <= 16:
            by_key = {value["request_id"]: value for value in values}
            metrics = tuple(OverheadConditionMetric(row.pair_key, **{
                name: by_key[row.pair_key][name] if by_key[row.pair_key][name] is not None
                and by_key[row.pair_key][name] >= 0 else None for name in _DURATIONS})
                for row in sorted(rows, key=lambda row: row.sequence_index))
    result = OverheadConditionValidationReport(
        OverheadConditionValidationReport.schema, manifest.study_id, manifest.run_id,
        manifest.block_index, manifest.order_position, manifest.condition, _sha(raw),
        "INVALID_EVIDENCE" if reasons else "OVERHEAD_CONDITION_VERIFIED", tuple(sorted(reasons)),
        overlap, queued, caps, metrics, published_at)
    attest_condition_bundle(condition_bundle, expected_manifest_sha256=result.condition_bundle_manifest_sha256)
    return result


def _outside_bundles(report_root: Path, bundle: Path) -> None:
    # Every sibling is a condition bundle: never publish under the raw root.
    if report_root.resolve().is_relative_to(bundle.resolve().parent):
        raise ValueError("reports must be outside all condition bundle roots")


def validate_overhead_condition_bundle(condition_bundle: Path, report_root: Path) -> OverheadConditionValidationReport:
    """Attest, validate, and publish a canonical no-overwrite external report.

    A malformed/unattestable raw envelope raises without publishing: no trusted
    identity/digest is available. Attested but invalid engine evidence receives
    INVALID_EVIDENCE. The caller creates the external report directory.
    """
    bundle, root = Path(condition_bundle), Path(report_root)
    _outside_bundles(root, bundle)
    fd = _open_directory(root)
    temporary = f".condition-report-{uuid.uuid4().hex}.staging"
    try:
        report = _validate(bundle, datetime.now(UTC))
        name = f"{report.run_id}-condition-validation.json"
        _write_file(fd, temporary, report.to_json_bytes(), readonly=True)
        _check_directory(root, fd)
        # Atomic exclusive hard-link publication, then discard only our staging
        # name. Existing destinations/symlinks are never overwritten.
        os.link(temporary, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        os.unlink(temporary, dir_fd=fd)
        os.fsync(fd)
        _check_directory(root, fd)
        if _read_file(fd, name) != report.to_json_bytes():
            raise ValueError("published report changed")
        return report
    finally:
        if temporary in os.listdir(fd):
            os.unlink(temporary, dir_fd=fd)
        os.close(fd)


def load_overhead_condition_report(path: Path, condition_bundle: Path, *, expected_report_sha256: str) -> OverheadConditionValidationReport:
    """Strict Task 7 boundary: digest, identity and independently recomputed content."""
    path, bundle = Path(path), Path(condition_bundle)
    _digest(expected_report_sha256, "report digest")
    _outside_bundles(path.parent, bundle)
    fd = _open_directory(path.parent)
    try:
        raw = _read_file(fd, path.name)
        if _sha(raw) != expected_report_sha256:
            raise ValueError("report checksum mismatch")
        report = OverheadConditionValidationReport.from_json_bytes(raw)
        expected = _validate(bundle, report.published_at_utc)
        if report != expected:
            raise ValueError("report differs from independent bundle validation")
        _check_directory(path.parent, fd)
        return report
    finally:
        os.close(fd)
