"""Behavior tests for the pure Mac engine-overhead aggregate gate."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from paper1 import engine_overhead_analysis as analysis
from paper1.engine_overhead_analysis import (
    AggregateEvidence,
    ConditionBlockMetrics,
    analyze_overhead_study,
    compute_condition_metrics,
)
from paper1.engine_overhead_evidence import ConditionEvidenceRow
from paper1.engine_overhead_workload import OverheadCondition
from paper1.records import GenerationMode, RequestStatus


def _row(
    *,
    block: int,
    condition: OverheadCondition,
    sequence_index: int,
    send_ns: int,
    received_ns: int,
    output_tokens_actual: int = 3,
) -> ConditionEvidenceRow:
    phase = "SETUP" if sequence_index < 4 else "SEQUENTIAL" if sequence_index < 8 else "BURST"
    burst_group = None if sequence_index < 8 else 1 if sequence_index < 12 else 2
    pair_key = f"b{block}-p{sequence_index:02d}"
    order_position = ("ABC", "ACB", "BAC", "BCA", "CAB", "CBA")[block - 1].index(condition.value) + 1
    return ConditionEvidenceRow(
        schema_version="paper1.mei_overhead.request.v1",
        study_id="study",
        run_id=f"mei-oh-v1-study-b{block}-o{order_position}-{condition.value}",
        block_index=block,
        order_position=order_position,
        condition=condition,
        pair_key=pair_key,
        phase=phase,
        dispatch_mode="SEQUENTIAL" if sequence_index < 8 else "BURST",
        burst_group=burst_group,
        sequence_index=sequence_index,
        cell_id="cell-64",
        family="SUMMARIZE_NOTES",
        prompt_sha256="a" * 64,
        expected_input_tokens=64,
        output_tokens_max=32,
        generation_mode=GenerationMode.NATURAL_EOS,
        temperature=0,
        client_send_ns=send_ns,
        client_received_ns=received_ns,
        input_tokens=64,
        output_tokens_actual=output_tokens_actual,
        finish_reason="stop",
        status=RequestStatus.COMPLETED,
        response_id=f"response-b{block}-p{sequence_index:02d}-{condition.value}",
        error_type=None,
    )


def _condition_rows(
    block: int, condition: OverheadCondition, measured_seconds: float
) -> tuple[ConditionEvidenceRow, ...]:
    rows = [
        _row(
            block=block,
            condition=condition,
            sequence_index=index,
            send_ns=10_000_000_000 + index,
            received_ns=11_000_000_000 + index,
        )
        for index in range(4)
    ]
    duration_ns = int(measured_seconds * 1_000_000_000)
    rows.extend(
        _row(
            block=block,
            condition=condition,
            sequence_index=index,
            send_ns=1,
            received_ns=1 + duration_ns,
        )
        for index in range(4, 16)
    )
    return tuple(rows)


def _valid_aggregate(
    *,
    c_over_b: float = 1.0,
    b_over_a: float = 1.0,
    overlap_count: int = 5,
    queue_count: int = 5,
) -> AggregateEvidence:
    rows: list[ConditionEvidenceRow] = []
    for block in range(1, 7):
        baseline_seconds = float(block)
        rows.extend(_condition_rows(block, OverheadCondition.A, baseline_seconds))
        rows.extend(_condition_rows(block, OverheadCondition.B, baseline_seconds * b_over_a))
        rows.extend(
            _condition_rows(block, OverheadCondition.C, baseline_seconds * b_over_a * c_over_b)
        )
    expected_pair_keys = tuple(f"b{block}-p{index:02d}" for block in range(1, 7) for index in range(4, 16))
    return AggregateEvidence(
        integrity_reasons=(),
        rows=tuple(rows),
        expected_pair_keys=expected_pair_keys,
        overlap_flags=(True,) * overlap_count + (False,) * (6 - overlap_count),
        queue_flags=(True,) * queue_count + (False,) * (6 - queue_count),
    )


# Break caught: including setup records or trusting input order would alter the frozen primary endpoints.
def test_condition_metrics_exclude_setup_and_use_timestamp_extrema() -> None:
    rows = list(_condition_rows(1, OverheadCondition.A, 2.0))
    rows[4] = _row(
        block=1,
        condition=OverheadCondition.A,
        sequence_index=4,
        send_ns=8_000_000_000,
        received_ns=10_000_000_000,
    )
    rows[15] = _row(
        block=1,
        condition=OverheadCondition.A,
        sequence_index=15,
        send_ns=1,
        received_ns=12_000_000_000,
    )

    metrics = compute_condition_metrics(
        tuple(rows),
        tuple(f"b1-p{index:02d}" for index in range(4, 16)),
        block_index=1,
        condition=OverheadCondition.A,
    )

    assert metrics.mean_client_latency_ms == pytest.approx(2_833.33333325)
    assert metrics.measured_makespan_seconds == 11.999999999
    assert metrics.measured_throughput_per_second == pytest.approx(1.0000000000833333)


# Break caught: replacing sample SD with population SD or a runtime quantile changes the frozen interval.
def test_analysis_uses_six_log_ratios_sample_sd_and_fixed_t_constant() -> None:
    evidence = _valid_aggregate()
    rows = list(evidence.rows)
    for index, row in enumerate(rows):
        if row.condition is OverheadCondition.C and row.block_index == 6 and row.sequence_index >= 4:
            object.__setattr__(row, "client_received_ns", 6_240_000_000 + 1)
    report = analyze_overhead_study(
        AggregateEvidence(
            integrity_reasons=(),
            rows=tuple(rows),
            expected_pair_keys=evidence.expected_pair_keys,
            overlap_flags=evidence.overlap_flags,
            queue_flags=evidence.queue_flags,
        )
    )

    latency = report.metric_decisions[0]
    assert latency.cb_block_ratios == (1.0, 1.0, 1.0, 1.0, 1.0, 1.04)
    assert latency.cb_geometric_mean == pytest.approx(1.006557230752875)
    assert latency.cb_upper_95 == pytest.approx(1.0199042237117342)
    assert latency.ba_lower_90 == 1.0
    assert latency.ba_upper_90 == 1.0
    assert report.status == "ACCEPTED"


# Break caught: treating the C/B threshold as inclusive, or the B/A equivalence boundary as exclusive, changes the gate.
def test_strict_logger_limit_and_inclusive_patch_equivalence_boundary() -> None:
    report = analyze_overhead_study(_valid_aggregate(c_over_b=1.05, b_over_a=1.05))

    for decision in report.metric_decisions:
        assert decision.cb_lower_95 == 1.05
        assert decision.cb_upper_95 == 1.05
        assert decision.logger_status == "REJECTED"
        assert decision.ba_lower_90 == 1.05
        assert decision.ba_upper_90 == 1.05
        assert decision.patch_status == "EQUIVALENT"
    assert report.status == "REJECTED"


# Break caught: formatting analytical floats with a short display format loses their round-trip representation.
def test_metric_payload_serializes_floats_with_seventeen_significant_digits() -> None:
    payload = ConditionBlockMetrics(
        block_index=1,
        condition=OverheadCondition.A,
        mean_client_latency_ms=0.1,
        measured_makespan_seconds=0.1,
        measured_throughput_per_second=10.0,
    ).to_payload()

    assert payload["mean_client_latency_ms"] == "0.10000000000000001"
    assert payload["measured_makespan_seconds"] == "0.10000000000000001"
    assert payload["measured_throughput_per_second"] == "10"


@pytest.mark.parametrize("fault", ("missing", "pairing", "nonfinite"))
def test_invalid_evidence_never_enters_ratio_or_interval(monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    evidence = _valid_aggregate()
    rows = list(evidence.rows)
    if fault == "missing":
        del rows[-1]
    elif fault == "pairing":
        row = next(row for row in rows if row.condition is OverheadCondition.B and row.sequence_index == 4)
        object.__setattr__(row, "output_tokens_actual", 99)
    else:
        row = next(row for row in rows if row.condition is OverheadCondition.C and row.sequence_index == 4)
        object.__setattr__(row, "temperature", math.nan)
    corrupted = AggregateEvidence(
        integrity_reasons=(),
        rows=tuple(rows),
        expected_pair_keys=evidence.expected_pair_keys,
        overlap_flags=evidence.overlap_flags,
        queue_flags=evidence.queue_flags,
    )
    monkeypatch.setattr(
        analysis,
        "_compute_metric_decisions",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("ratio path reached")),
    )

    report = analyze_overhead_study(corrupted)

    assert report.status == "INVALID_EVIDENCE"
    assert report.metric_decisions == ()
    assert report.condition_metrics == ()


# Break caught: terminally failed partial responses must invalidate rather than crashing in a token comparison.
def test_partial_failed_response_short_circuits_without_metrics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    evidence = _valid_aggregate()
    rows = list(evidence.rows)
    row = next(row for row in rows if row.condition is OverheadCondition.A and row.sequence_index == 4)
    object.__setattr__(row, "status", RequestStatus.FAILED)
    object.__setattr__(row, "output_tokens_actual", None)
    object.__setattr__(row, "finish_reason", None)
    object.__setattr__(row, "response_id", None)
    monkeypatch.setattr(
        analysis,
        "compute_condition_metrics",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("metric path reached")),
    )
    monkeypatch.setattr(
        analysis,
        "_compute_metric_decisions",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("ratio path reached")),
    )

    report = analyze_overhead_study(
        AggregateEvidence((), tuple(rows), evidence.expected_pair_keys, evidence.overlap_flags, evidence.queue_flags)
    )

    assert report.status == "INVALID_EVIDENCE"
    assert report.condition_metrics == ()
    assert report.metric_decisions == ()


# Break caught: structural invalidity must stop before even a condition metric helper runs.
def test_missing_rows_never_call_metric_or_decision_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    evidence = _valid_aggregate()
    monkeypatch.setattr(
        analysis,
        "compute_condition_metrics",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("metric path reached")),
    )
    monkeypatch.setattr(
        analysis,
        "_compute_metric_decisions",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("decision path reached")),
    )

    report = analyze_overhead_study(
        AggregateEvidence(
            (), evidence.rows[:-1], evidence.expected_pair_keys, evidence.overlap_flags, evidence.queue_flags
        )
    )

    assert report.status == "INVALID_EVIDENCE"
    assert report.condition_metrics == ()
    assert report.metric_decisions == ()


# Break caught: an identity corrupted outside the enum must not be discarded while its former group remains complete.
def test_ungroupable_condition_identity_invalidates_the_study() -> None:
    evidence = _valid_aggregate()
    rows = list(evidence.rows)
    corrupt_extra = replace(rows[0])
    object.__setattr__(corrupt_extra, "condition", "D")
    rows.append(corrupt_extra)

    report = analyze_overhead_study(
        AggregateEvidence((), tuple(rows), evidence.expected_pair_keys, evidence.overlap_flags, evidence.queue_flags)
    )

    assert report.status == "INVALID_EVIDENCE"
    assert report.condition_metrics == ()
    assert report.metric_decisions == ()


def _set_measured_duration(rows: list[ConditionEvidenceRow], *, condition: OverheadCondition, blocks: range, duration_ns: int) -> None:
    for row in rows:
        if row.condition is condition and row.block_index in blocks and row.sequence_index >= 4:
            object.__setattr__(row, "client_send_ns", 1)
            object.__setattr__(row, "client_received_ns", duration_ns + 1)


# Break caught: a finite condition metric ratio that overflows must invalidate rather than escaping the gate.
def test_overflowing_finite_ratio_short_circuits_without_partial_statistics() -> None:
    evidence = _valid_aggregate()
    rows = list(evidence.rows)
    _set_measured_duration(rows, condition=OverheadCondition.A, blocks=range(1, 7), duration_ns=1)
    _set_measured_duration(rows, condition=OverheadCondition.B, blocks=range(1, 7), duration_ns=1)
    _set_measured_duration(rows, condition=OverheadCondition.C, blocks=range(1, 7), duration_ns=10**310)

    report = analyze_overhead_study(
        AggregateEvidence((), tuple(rows), evidence.expected_pair_keys, evidence.overlap_flags, evidence.queue_flags)
    )

    assert report.status == "INVALID_EVIDENCE"
    assert report.condition_metrics == ()
    assert report.metric_decisions == ()


# Break caught: an interval exponent overflow from finite raw ratios must return invalid evidence, not an exception.
def test_overflowing_interval_exponent_short_circuits_without_partial_statistics() -> None:
    evidence = _valid_aggregate()
    rows = list(evidence.rows)
    _set_measured_duration(rows, condition=OverheadCondition.A, blocks=range(1, 7), duration_ns=1)
    _set_measured_duration(rows, condition=OverheadCondition.B, blocks=range(1, 7), duration_ns=1)
    _set_measured_duration(rows, condition=OverheadCondition.C, blocks=range(1, 5), duration_ns=10**308)
    _set_measured_duration(rows, condition=OverheadCondition.C, blocks=range(5, 7), duration_ns=1)

    report = analyze_overhead_study(
        AggregateEvidence((), tuple(rows), evidence.expected_pair_keys, evidence.overlap_flags, evidence.queue_flags)
    )

    assert report.status == "INVALID_EVIDENCE"
    assert report.condition_metrics == ()
    assert report.metric_decisions == ()


# Break caught: a finite integer timestamp that overflows the frozen float conversion must invalidate, not crash or reach statistics.
def test_overflowing_derived_metric_short_circuits_before_statistics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    evidence = _valid_aggregate()
    rows = list(evidence.rows)
    row = next(row for row in rows if row.condition is OverheadCondition.C and row.sequence_index == 4)
    object.__setattr__(row, "client_received_ns", 10**400)
    monkeypatch.setattr(
        analysis,
        "_compute_metric_decisions",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("ratio path reached")),
    )

    report = analyze_overhead_study(
        AggregateEvidence(
            integrity_reasons=(),
            rows=tuple(rows),
            expected_pair_keys=evidence.expected_pair_keys,
            overlap_flags=evidence.overlap_flags,
            queue_flags=evidence.queue_flags,
        )
    )

    assert report.status == "INVALID_EVIDENCE"
    assert report.condition_metrics == ()
    assert report.metric_decisions == ()


# Break caught: suppressing an externally reported integrity failure would issue a statistical result from ineligible evidence.
def test_explicit_integrity_reason_short_circuits_before_metric_calculation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    evidence = _valid_aggregate()
    monkeypatch.setattr(
        analysis,
        "_compute_metric_decisions",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("ratio path reached")),
    )

    report = analyze_overhead_study(
        AggregateEvidence(
            integrity_reasons=("PAIRING_MISMATCH",),
            rows=evidence.rows,
            expected_pair_keys=evidence.expected_pair_keys,
            overlap_flags=evidence.overlap_flags,
            queue_flags=evidence.queue_flags,
        )
    )

    assert report.status == "INVALID_EVIDENCE"
    assert report.integrity_reasons == ("PAIRING_MISMATCH",)
    assert report.metric_decisions == ()
    assert report.condition_metrics == ()


# Break caught: matching a corrupt frozen input-token count across A/B/C must not make the malformed pair eligible.
def test_corrupt_matched_request_contract_never_enters_metric_calculation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    evidence = _valid_aggregate()
    rows = list(evidence.rows)
    for row in rows:
        if row.block_index == 1 and row.sequence_index == 4:
            object.__setattr__(row, "expected_input_tokens", 65)
            object.__setattr__(row, "input_tokens", 65)
    monkeypatch.setattr(
        analysis,
        "_compute_metric_decisions",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("ratio path reached")),
    )

    report = analyze_overhead_study(
        AggregateEvidence(
            integrity_reasons=(),
            rows=tuple(rows),
            expected_pair_keys=evidence.expected_pair_keys,
            overlap_flags=evidence.overlap_flags,
            queue_flags=evidence.queue_flags,
        )
    )

    assert report.status == "INVALID_EVIDENCE"
    assert report.metric_decisions == ()


# Break caught: treating 4/6 coverage as sufficient accepts a study that misses the predeclared qualifier.
def test_coverage_needs_five_of_six_and_rejection_precedes_coverage_inconclusive() -> None:
    insufficient = analyze_overhead_study(_valid_aggregate(overlap_count=4, queue_count=5))
    rejected = analyze_overhead_study(
        _valid_aggregate(c_over_b=1.05, overlap_count=4, queue_count=4)
    )

    assert insufficient.coverage_sufficient is False
    assert insufficient.status == "INCONCLUSIVE"
    assert rejected.coverage_sufficient is False
    assert rejected.status == "REJECTED"
