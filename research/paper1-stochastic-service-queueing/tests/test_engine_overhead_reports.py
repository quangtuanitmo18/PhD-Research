"""Contract tests for canonical aggregate-report serialization."""

from __future__ import annotations

from datetime import UTC, datetime

from paper1.engine_overhead_reports import AggregateOverheadReport, RunDigest


# Break caught: allowing a partial digest ledger would make an incomplete study
# look like a complete aggregate result.
def test_aggregate_report_requires_exact_ordered_digest_ledgers() -> None:
    report = AggregateOverheadReport(
        schema_version="paper1.mei_overhead.aggregate.v1",
        study_id="study",
        preparation_manifest_sha256="a" * 64,
        lifecycle_record_sha256=None,
        lifecycle_outcome=None,
        condition_bundle_manifest_sha256=(),
        c_validation_report_sha256=(),
        integrity_results=("INVALID_LIFECYCLE_EVIDENCE",),
        condition_metrics=(),
        metric_decisions=(),
        overlap_count=0,
        queue_count=0,
        coverage_sufficient=False,
        status_rule_trace=("INVALID_EVIDENCE",),
        status="INVALID_EVIDENCE",
        bounded_limitations=("lifecycle evidence unavailable",),
        generated_at_utc=datetime(2026, 9, 29, tzinfo=UTC),
    )

    assert AggregateOverheadReport.from_json_bytes(report.to_json_bytes()) == report
    assert RunDigest("run-1", "b" * 64).to_payload() == {
        "run_id": "run-1", "sha256": "b" * 64
    }
