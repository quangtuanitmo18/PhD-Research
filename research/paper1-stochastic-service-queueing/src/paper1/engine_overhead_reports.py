"""Canonical, self-validating aggregate reports for the overhead study."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime

from paper1.engine_overhead_analysis import ConditionBlockMetrics, MetricDecision
from paper1.engine_overhead_workload import OverheadCondition
from paper1.json_evidence import strict_json_loads

AGGREGATE_SCHEMA_VERSION = "paper1.mei_overhead.aggregate.v1"
AGGREGATE_DIRECTORY_NAME = "aggregate"
AGGREGATE_JSON_NAME = "aggregate.json"
AGGREGATE_MARKDOWN_NAME = "aggregate.md"
_DIGEST = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z", re.ASCII)
_FIELDS = (
    "schema_version", "study_id", "preparation_manifest_sha256", "lifecycle_record_sha256",
    "lifecycle_outcome", "condition_bundle_manifest_sha256", "c_validation_report_sha256",
    "integrity_results", "condition_metrics", "metric_decisions", "overlap_count", "queue_count",
    "coverage_sufficient", "status_rule_trace", "status", "bounded_limitations", "generated_at_utc",
)


def _digest(value: object, name: str) -> str:
    if not isinstance(value, str) or _DIGEST.fullmatch(value) is None:
        raise ValueError(f"{name} must be a lowercase SHA-256 digest")
    return value


def _utc(value: object, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() != UTC.utcoffset(None):
        raise ValueError(f"{name} must be UTC")
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class RunDigest:
    """One immutable lifecycle-selected evidence digest."""

    run_id: str
    sha256: str

    def __post_init__(self) -> None:
        if not isinstance(self.run_id, str) or _SAFE_ID.fullmatch(self.run_id) is None:
            raise ValueError("run_id must be a safe identifier")
        object.__setattr__(self, "sha256", _digest(self.sha256, "sha256"))

    def to_payload(self) -> dict[str, str]:
        return {"run_id": self.run_id, "sha256": self.sha256}

    @classmethod
    def from_payload(cls, payload: object) -> RunDigest:
        if type(payload) is not dict or set(payload) != {"run_id", "sha256"}:
            raise ValueError("run digest schema is not exact")
        return cls(payload["run_id"], payload["sha256"])


@dataclass(frozen=True, slots=True)
class AggregateOverheadReport:
    """Exact aggregate payload; invalid evidence intentionally has no metrics."""

    schema_version: str
    study_id: str
    preparation_manifest_sha256: str
    lifecycle_record_sha256: str | None
    lifecycle_outcome: str | None
    condition_bundle_manifest_sha256: tuple[RunDigest, ...]
    c_validation_report_sha256: tuple[RunDigest, ...]
    integrity_results: tuple[str, ...]
    condition_metrics: tuple[ConditionBlockMetrics, ...]
    metric_decisions: tuple[MetricDecision, ...]
    overlap_count: int
    queue_count: int
    coverage_sufficient: bool
    status_rule_trace: tuple[str, ...]
    status: str
    bounded_limitations: tuple[str, ...]
    generated_at_utc: datetime

    def __post_init__(self) -> None:
        if self.schema_version != AGGREGATE_SCHEMA_VERSION:
            raise ValueError("wrong aggregate report schema")
        if not isinstance(self.study_id, str) or _SAFE_ID.fullmatch(self.study_id) is None:
            raise ValueError("study_id must be a safe identifier")
        _digest(self.preparation_manifest_sha256, "preparation_manifest_sha256")
        if self.lifecycle_record_sha256 is None:
            if self.lifecycle_outcome is not None:
                raise ValueError("missing lifecycle digest requires a null lifecycle outcome")
        else:
            _digest(self.lifecycle_record_sha256, "lifecycle_record_sha256")
            if self.lifecycle_outcome not in {"COMPLETE", "STOPPED", "FAILED"}:
                raise ValueError("invalid lifecycle outcome")
        for name, values, count in (
            ("condition bundle digests", self.condition_bundle_manifest_sha256, 18),
            ("C report digests", self.c_validation_report_sha256, 6),
        ):
            if type(values) is not tuple or any(type(value) is not RunDigest for value in values):
                raise TypeError(f"{name} must be immutable run digests")
            if values and (len(values) != count or len({value.run_id for value in values}) != count):
                raise ValueError(f"{name} must have exactly {count} unique entries")
        for name, values in (
            ("integrity_results", self.integrity_results), ("status_rule_trace", self.status_rule_trace),
            ("bounded_limitations", self.bounded_limitations),
        ):
            if type(values) is not tuple or any(not isinstance(value, str) or not value for value in values):
                raise TypeError(f"{name} must be non-empty text entries")
        if type(self.condition_metrics) is not tuple or any(type(value) is not ConditionBlockMetrics for value in self.condition_metrics):
            raise TypeError("condition_metrics must be strict analytical metrics")
        if type(self.metric_decisions) is not tuple or any(type(value) is not MetricDecision for value in self.metric_decisions):
            raise TypeError("metric_decisions must be strict analytical decisions")
        if any(type(value) is not int or value < 0 for value in (self.overlap_count, self.queue_count)):
            raise ValueError("coverage counts must be non-negative integers")
        if type(self.coverage_sufficient) is not bool:
            raise TypeError("coverage_sufficient must be boolean")
        if self.status not in {"INVALID_EVIDENCE", "REJECTED", "INCONCLUSIVE", "ACCEPTED"}:
            raise ValueError("invalid aggregate status")
        invalid = self.status == "INVALID_EVIDENCE"
        if invalid and (self.condition_metrics or self.metric_decisions or self.condition_bundle_manifest_sha256 or self.c_validation_report_sha256):
            raise ValueError("invalid evidence cannot contain metrics or evidence digest subsets")
        if not invalid and (len(self.condition_bundle_manifest_sha256) != 18 or len(self.c_validation_report_sha256) != 6):
            raise ValueError("valid aggregate requires all lifecycle evidence digests")
        object.__setattr__(self, "generated_at_utc", _utc(self.generated_at_utc, "generated_at_utc"))

    def to_payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version, "study_id": self.study_id,
            "preparation_manifest_sha256": self.preparation_manifest_sha256,
            "lifecycle_record_sha256": self.lifecycle_record_sha256,
            "lifecycle_outcome": self.lifecycle_outcome,
            "condition_bundle_manifest_sha256": [item.to_payload() for item in self.condition_bundle_manifest_sha256],
            "c_validation_report_sha256": [item.to_payload() for item in self.c_validation_report_sha256],
            "integrity_results": list(self.integrity_results),
            "condition_metrics": [item.to_payload() for item in self.condition_metrics],
            "metric_decisions": [item.to_payload() for item in self.metric_decisions],
            "overlap_count": self.overlap_count, "queue_count": self.queue_count,
            "coverage_sufficient": self.coverage_sufficient,
            "status_rule_trace": list(self.status_rule_trace), "status": self.status,
            "bounded_limitations": list(self.bounded_limitations),
            "generated_at_utc": self.generated_at_utc.isoformat(),
        }

    def to_json_bytes(self) -> bytes:
        return json.dumps(self.to_payload(), sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n"

    @classmethod
    def from_payload(cls, payload: object) -> AggregateOverheadReport:
        if type(payload) is not dict or set(payload) != set(_FIELDS):
            raise ValueError("aggregate report schema is not exact")
        value = dict(payload)
        for name in ("condition_bundle_manifest_sha256", "c_validation_report_sha256", "integrity_results", "condition_metrics", "metric_decisions", "status_rule_trace", "bounded_limitations"):
            if type(value[name]) is not list:
                raise TypeError(f"{name} must be a JSON array")
        value["condition_bundle_manifest_sha256"] = tuple(RunDigest.from_payload(item) for item in value["condition_bundle_manifest_sha256"])
        value["c_validation_report_sha256"] = tuple(RunDigest.from_payload(item) for item in value["c_validation_report_sha256"])
        value["integrity_results"] = tuple(value["integrity_results"])
        value["condition_metrics"] = tuple(_metric_from_payload(item) for item in value["condition_metrics"])
        value["metric_decisions"] = tuple(_decision_from_payload(item) for item in value["metric_decisions"])
        value["status_rule_trace"] = tuple(value["status_rule_trace"])
        value["bounded_limitations"] = tuple(value["bounded_limitations"])
        try:
            value["generated_at_utc"] = datetime.fromisoformat(value["generated_at_utc"])
        except (TypeError, ValueError) as error:
            raise ValueError("generated_at_utc must be an ISO UTC timestamp") from error
        return cls(**value)

    @classmethod
    def from_json_bytes(cls, raw: bytes) -> AggregateOverheadReport:
        if type(raw) is not bytes:
            raise TypeError("aggregate report JSON requires bytes")
        result = cls.from_payload(strict_json_loads(raw))
        if raw != result.to_json_bytes():
            raise ValueError("aggregate report JSON must be canonical")
        return result


def _metric_from_payload(payload: object) -> ConditionBlockMetrics:
    if type(payload) is not dict or set(payload) != {"block_index", "condition", "mean_client_latency_ms", "measured_makespan_seconds", "measured_throughput_per_second"}:
        raise ValueError("condition metric schema is not exact")
    return ConditionBlockMetrics(
        block_index=payload["block_index"], condition=OverheadCondition(payload["condition"]),
        mean_client_latency_ms=float(payload["mean_client_latency_ms"]),
        measured_makespan_seconds=float(payload["measured_makespan_seconds"]),
        measured_throughput_per_second=float(payload["measured_throughput_per_second"]),
    )


def _decision_from_payload(payload: object) -> MetricDecision:
    fields = {
        "metric_name", "cb_block_ratios", "ba_block_ratios", "cb_geometric_mean", "cb_lower_95", "cb_upper_95",
        "ba_geometric_mean", "ba_lower_90", "ba_upper_90", "logger_status", "patch_status",
    }
    if type(payload) is not dict or set(payload) != fields or type(payload["cb_block_ratios"]) is not list or type(payload["ba_block_ratios"]) is not list:
        raise ValueError("metric decision schema is not exact")
    return MetricDecision(
        metric_name=payload["metric_name"], cb_block_ratios=tuple(float(value) for value in payload["cb_block_ratios"]),
        ba_block_ratios=tuple(float(value) for value in payload["ba_block_ratios"]),
        cb_geometric_mean=float(payload["cb_geometric_mean"]), cb_lower_95=float(payload["cb_lower_95"]),
        cb_upper_95=float(payload["cb_upper_95"]), ba_geometric_mean=float(payload["ba_geometric_mean"]),
        ba_lower_90=float(payload["ba_lower_90"]), ba_upper_90=float(payload["ba_upper_90"]),
        logger_status=payload["logger_status"], patch_status=payload["patch_status"],
    )


def render_overhead_markdown(report: AggregateOverheadReport) -> bytes:
    """Render a deterministic human-readable envelope containing every canonical value."""
    if not isinstance(report, AggregateOverheadReport):
        raise TypeError("strict aggregate report required")
    text = (
        "# Mac engine-event overhead aggregate\\n\\n"
        f"Status: `{report.status}`\\n\\n"
        "The canonical JSON evidence follows verbatim; this Markdown does not add inference.\\n\\n"
        "```json\\n" + report.to_json_bytes().decode("utf-8") + "```\\n"
    )
    return text.replace("\\n", "\n").encode("utf-8")
