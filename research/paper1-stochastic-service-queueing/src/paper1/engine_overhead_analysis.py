"""Pure aggregate analysis for the six-block Mac engine-overhead gate."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from dataclasses import dataclass

from paper1.engine_overhead_evidence import ConditionEvidenceRow
from paper1.engine_overhead_workload import OverheadCondition
from paper1.records import GenerationMode, RequestStatus

_CONDITIONS = (OverheadCondition.A, OverheadCondition.B, OverheadCondition.C)
_METRICS = (
    ("mean_client_latency_ms", "mean_client_latency_ms"),
    ("measured_makespan_seconds", "measured_makespan_seconds"),
)
_BLOCK_COUNT = 6
_MEASURED_PER_CONDITION = 12
_ROWS_PER_CONDITION = 16
_T_CRITICAL_0_95_DF5 = 2.0150483733330233


def _float_text(value: float) -> str:
    """Serialize a finite analytical float as a deterministic round-trip decimal."""
    if not math.isfinite(value):
        raise ValueError("analytical float must be finite")
    return format(value, ".17g")


@dataclass(frozen=True, slots=True)
class ConditionBlockMetrics:
    """The two predeclared endpoints and reciprocal throughput for one condition/block."""

    block_index: int
    condition: OverheadCondition
    mean_client_latency_ms: float
    measured_makespan_seconds: float
    measured_throughput_per_second: float

    def to_payload(self) -> dict[str, object]:
        return {
            "block_index": self.block_index,
            "condition": self.condition.value,
            "mean_client_latency_ms": _float_text(self.mean_client_latency_ms),
            "measured_makespan_seconds": _float_text(self.measured_makespan_seconds),
            "measured_throughput_per_second": _float_text(self.measured_throughput_per_second),
        }


@dataclass(frozen=True, slots=True)
class MetricDecision:
    """Block ratios, paired-log intervals, and gate outcomes for one endpoint."""

    metric_name: str
    cb_block_ratios: tuple[float, ...]
    ba_block_ratios: tuple[float, ...]
    cb_geometric_mean: float
    cb_lower_95: float
    cb_upper_95: float
    ba_geometric_mean: float
    ba_lower_90: float
    ba_upper_90: float
    logger_status: str
    patch_status: str

    def to_payload(self) -> dict[str, object]:
        return {
            "metric_name": self.metric_name,
            "cb_block_ratios": [_float_text(value) for value in self.cb_block_ratios],
            "ba_block_ratios": [_float_text(value) for value in self.ba_block_ratios],
            "cb_geometric_mean": _float_text(self.cb_geometric_mean),
            "cb_lower_95": _float_text(self.cb_lower_95),
            "cb_upper_95": _float_text(self.cb_upper_95),
            "ba_geometric_mean": _float_text(self.ba_geometric_mean),
            "ba_lower_90": _float_text(self.ba_lower_90),
            "ba_upper_90": _float_text(self.ba_upper_90),
            "logger_status": self.logger_status,
            "patch_status": self.patch_status,
        }


@dataclass(frozen=True, slots=True)
class AggregateEvidence:
    """Evidence already reloaded by the aggregate layer, retained without normalization."""

    integrity_reasons: tuple[str, ...]
    rows: tuple[ConditionEvidenceRow, ...]
    expected_pair_keys: tuple[str, ...]
    overlap_flags: tuple[bool, ...]
    queue_flags: tuple[bool, ...]


@dataclass(frozen=True, slots=True)
class OverheadAnalysisReport:
    """Pure aggregate outcome; invalid reports intentionally contain no statistics."""

    integrity_reasons: tuple[str, ...]
    condition_metrics: tuple[ConditionBlockMetrics, ...]
    metric_decisions: tuple[MetricDecision, ...]
    overlap_count: int
    queue_count: int
    coverage_sufficient: bool
    status: str

    def to_payload(self) -> dict[str, object]:
        return {
            "integrity_reasons": list(self.integrity_reasons),
            "condition_metrics": [metric.to_payload() for metric in self.condition_metrics],
            "metric_decisions": [decision.to_payload() for decision in self.metric_decisions],
            "overlap_count": self.overlap_count,
            "queue_count": self.queue_count,
            "coverage_sufficient": self.coverage_sufficient,
            "status": self.status,
        }


def compute_condition_metrics(
    rows: tuple[ConditionEvidenceRow, ...],
    expected_pair_keys: tuple[str, ...],
    *,
    block_index: int,
    condition: OverheadCondition,
) -> ConditionBlockMetrics:
    """Compute the frozen endpoints for one complete condition/block evidence set."""
    reasons = _condition_reasons(rows, expected_pair_keys, block_index, condition)
    if reasons:
        raise ValueError("invalid condition evidence: " + "; ".join(reasons))
    measured = tuple(row for row in rows if row.sequence_index >= 4)
    try:
        durations_ms = tuple(
            (row.client_received_ns - row.client_send_ns) / 1_000_000 for row in measured
        )
        mean_latency = sum(durations_ms) / _MEASURED_PER_CONDITION
        makespan = (
            max(row.client_received_ns for row in measured)
            - min(row.client_send_ns for row in measured)
        ) / 1_000_000_000
        throughput = _MEASURED_PER_CONDITION / makespan
    except (OverflowError, TypeError, ZeroDivisionError) as error:
        raise ValueError("derived condition metric must be positive and finite") from error
    if not all(math.isfinite(value) and value > 0 for value in durations_ms):
        raise ValueError("measured duration must be positive and finite")
    values = (mean_latency, makespan, throughput)
    if not all(math.isfinite(value) and value > 0 for value in values):
        raise ValueError("derived condition metric must be positive and finite")
    return ConditionBlockMetrics(
        block_index=block_index,
        condition=OverheadCondition(condition),
        mean_client_latency_ms=mean_latency,
        measured_makespan_seconds=makespan,
        measured_throughput_per_second=throughput,
    )


def analyze_overhead_study(evidence: AggregateEvidence) -> OverheadAnalysisReport:
    """Validate a complete crossover study, then calculate its fixed paired-log gate."""
    reasons = _mandatory_reasons(evidence)
    if reasons:
        return _invalid_report(reasons)

    grouped = _group_rows(evidence.rows)
    try:
        metrics = tuple(
            compute_condition_metrics(
                grouped[(block_index, condition)],
                _block_expected_pair_keys(evidence.expected_pair_keys, block_index),
                block_index=block_index,
                condition=condition,
            )
            for block_index in range(1, _BLOCK_COUNT + 1)
            for condition in _CONDITIONS
        )
        decisions = _compute_metric_decisions(metrics)
    except (OverflowError, TypeError, ValueError, statistics.StatisticsError):
        return _invalid_report(("NONFINITE_OR_OVERFLOWING_ANALYSIS",))
    overlap_count = sum(evidence.overlap_flags)
    queue_count = sum(evidence.queue_flags)
    coverage_sufficient = overlap_count >= 5 and queue_count >= 5
    has_rejection = any(
        decision.logger_status == "REJECTED" or decision.patch_status == "REJECTED"
        for decision in decisions
    )
    has_acceptance = all(
        decision.logger_status == "ACCEPTED" and decision.patch_status == "EQUIVALENT"
        for decision in decisions
    )
    if has_rejection:
        status = "REJECTED"
    elif not coverage_sufficient or not has_acceptance:
        status = "INCONCLUSIVE"
    else:
        status = "ACCEPTED"
    return OverheadAnalysisReport(
        integrity_reasons=(),
        condition_metrics=metrics,
        metric_decisions=decisions,
        overlap_count=overlap_count,
        queue_count=queue_count,
        coverage_sufficient=coverage_sufficient,
        status=status,
    )


def _invalid_report(reasons: tuple[str, ...]) -> OverheadAnalysisReport:
    return OverheadAnalysisReport(
        integrity_reasons=reasons,
        condition_metrics=(),
        metric_decisions=(),
        overlap_count=0,
        queue_count=0,
        coverage_sufficient=False,
        status="INVALID_EVIDENCE",
    )


def _mandatory_reasons(evidence: AggregateEvidence) -> tuple[str, ...]:
    reasons: list[str] = []
    if not isinstance(evidence, AggregateEvidence):
        return ("INVALID_AGGREGATE_EVIDENCE",)
    if not _text_tuple(evidence.integrity_reasons):
        reasons.append("INVALID_INTEGRITY_REASONS")
    else:
        reasons.extend(evidence.integrity_reasons)
    if not _rows_are_tuple(evidence.rows):
        reasons.append("INVALID_ROWS")
        return _unique_reasons(reasons)
    if not _expected_pair_keys_are_complete(evidence.expected_pair_keys):
        reasons.append("INVALID_EXPECTED_PAIR_KEYS")
    if not _coverage_flags_are_valid(evidence.overlap_flags):
        reasons.append("INVALID_OVERLAP_FLAGS")
    if not _coverage_flags_are_valid(evidence.queue_flags):
        reasons.append("INVALID_QUEUE_FLAGS")
    if reasons:
        return _unique_reasons(reasons)

    identity_reasons = _row_identity_reasons(evidence.rows)
    if identity_reasons:
        return identity_reasons
    grouped = _group_rows(evidence.rows)
    if set(grouped) != {
        (block_index, condition)
        for block_index in range(1, _BLOCK_COUNT + 1)
        for condition in _CONDITIONS
    }:
        reasons.append("INCOMPLETE_OR_UNEXPECTED_CONDITION_ROWS")
        return tuple(reasons)
    for block_index in range(1, _BLOCK_COUNT + 1):
        expected = _block_expected_pair_keys(evidence.expected_pair_keys, block_index)
        per_pair: dict[str, list[ConditionEvidenceRow]] = defaultdict(list)
        for condition in _CONDITIONS:
            condition_rows = grouped[(block_index, condition)]
            reasons.extend(_condition_reasons(condition_rows, expected, block_index, condition))
            for row in condition_rows:
                if _is_measured_row(row):
                    per_pair[row.pair_key].append(row)
        for pair_key in expected:
            pair_rows = per_pair.get(pair_key, [])
            if len(pair_rows) != len(_CONDITIONS) or not _paired_row_values_match(pair_rows):
                reasons.append("PAIRING_MISMATCH")
    return _unique_reasons(reasons)


def _row_identity_reasons(rows: tuple[ConditionEvidenceRow, ...]) -> tuple[str, ...]:
    reasons: list[str] = []
    for row in rows:
        if type(row.block_index) is not int or row.block_index not in range(1, _BLOCK_COUNT + 1):
            reasons.append("INVALID_BLOCK_IDENTITY")
        try:
            OverheadCondition(row.condition)
        except (TypeError, ValueError):
            reasons.append("INVALID_CONDITION_IDENTITY")
    return _unique_reasons(reasons)


def _group_rows(
    rows: tuple[ConditionEvidenceRow, ...],
) -> dict[tuple[int, OverheadCondition], tuple[ConditionEvidenceRow, ...]]:
    grouped: dict[tuple[int, OverheadCondition], list[ConditionEvidenceRow]] = defaultdict(list)
    for row in rows:
        if isinstance(row, ConditionEvidenceRow) and type(row.block_index) is int:
            try:
                condition = OverheadCondition(row.condition)
            except (TypeError, ValueError):
                continue
            grouped[(row.block_index, condition)].append(row)
    return {key: tuple(value) for key, value in grouped.items()}


def _condition_reasons(
    rows: tuple[ConditionEvidenceRow, ...],
    expected_pair_keys: tuple[str, ...],
    block_index: int,
    condition: OverheadCondition,
) -> tuple[str, ...]:
    reasons: list[str] = []
    if len(rows) != _ROWS_PER_CONDITION:
        reasons.append("INCOMPLETE_OR_EXTRA_CONDITION_ROWS")
        return tuple(reasons)
    sequence_indexes: set[int] = set()
    measured_keys: set[str] = set()
    for row in rows:
        if not isinstance(row, ConditionEvidenceRow):
            reasons.append("INVALID_ROW_TYPE")
            continue
        if row.block_index != block_index or row.condition is not condition:
            reasons.append("CONDITION_IDENTITY_MISMATCH")
        if type(row.sequence_index) is not int or row.sequence_index not in range(_ROWS_PER_CONDITION):
            reasons.append("INVALID_SEQUENCE_INDEX")
            continue
        sequence_indexes.add(row.sequence_index)
        reasons.extend(_row_reasons(row))
        if row.sequence_index < 4:
            if (row.phase, row.dispatch_mode, row.burst_group) != ("SETUP", "SEQUENTIAL", None):
                reasons.append("SETUP_PARTITION_MISMATCH")
        else:
            expected_phase = "SEQUENTIAL" if row.sequence_index < 8 else "BURST"
            expected_dispatch = "SEQUENTIAL" if row.sequence_index < 8 else "BURST"
            expected_group = None if row.sequence_index < 8 else 1 if row.sequence_index < 12 else 2
            if (row.phase, row.dispatch_mode, row.burst_group) != (
                expected_phase,
                expected_dispatch,
                expected_group,
            ):
                reasons.append("MEASURED_PARTITION_MISMATCH")
            if not isinstance(row.pair_key, str) or row.pair_key in measured_keys:
                reasons.append("DUPLICATE_OR_INVALID_MEASURED_PAIR_KEY")
            measured_keys.add(row.pair_key)
    if sequence_indexes != set(range(_ROWS_PER_CONDITION)):
        reasons.append("MISSING_OR_DUPLICATE_SEQUENCE_INDEX")
    if measured_keys != set(expected_pair_keys):
        reasons.append("EXPECTED_PAIR_KEYS_MISMATCH")
    return _unique_reasons(reasons)


def _row_reasons(row: ConditionEvidenceRow) -> tuple[str, ...]:
    reasons: list[str] = []
    if row.status is not RequestStatus.COMPLETED:
        reasons.append("NONCOMPLETED_ROW")
    if row.generation_mode is not GenerationMode.NATURAL_EOS or row.temperature != 0:
        reasons.append("REQUEST_SETTINGS_MISMATCH")
    if row.expected_input_tokens not in {64, 256} or row.output_tokens_max != 32:
        reasons.append("FROZEN_REQUEST_CONTRACT_MISMATCH")
    if row.finish_reason not in {"stop", "length"}:
        reasons.append("INVALID_FINISH_REASON")
    if not isinstance(row.response_id, str) or not row.response_id:
        reasons.append("MISSING_RESPONSE_ID")
    for value, name, minimum in (
        (row.client_send_ns, "INVALID_CLIENT_SEND", 1),
        (row.client_received_ns, "INVALID_CLIENT_RECEIVED", 1),
        (row.expected_input_tokens, "INVALID_EXPECTED_INPUT_TOKENS", 1),
        (row.input_tokens, "INVALID_INPUT_TOKENS", 0),
        (row.output_tokens_actual, "INVALID_OUTPUT_TOKENS", 0),
        (row.output_tokens_max, "INVALID_OUTPUT_CAP", 1),
    ):
        if type(value) is not int or value < minimum:
            reasons.append(name)
    if (
        type(row.client_send_ns) is int
        and type(row.client_received_ns) is int
        and row.client_received_ns <= row.client_send_ns
    ):
        reasons.append("INVALID_CLIENT_TIMING")
    if (
        type(row.input_tokens) is int
        and type(row.expected_input_tokens) is int
        and type(row.output_tokens_actual) is int
        and type(row.output_tokens_max) is int
        and (
            row.input_tokens != row.expected_input_tokens
            or row.output_tokens_actual > row.output_tokens_max
        )
    ):
        reasons.append("TOKEN_EVIDENCE_MISMATCH")
    for value in (row.temperature,):
        if type(value) not in {int, float} or not math.isfinite(value):
            reasons.append("NONFINITE_REQUEST_VALUE")
    return _unique_reasons(reasons)


def _paired_row_values_match(rows: list[ConditionEvidenceRow]) -> bool:
    keys = (
        "prompt_sha256",
        "expected_input_tokens",
        "cell_id",
        "phase",
        "burst_group",
        "output_tokens_max",
        "generation_mode",
        "temperature",
        "input_tokens",
        "output_tokens_actual",
        "finish_reason",
        "dispatch_mode",
    )
    first = rows[0]
    return all(all(getattr(row, key) == getattr(first, key) for key in keys) for row in rows[1:])


def _compute_metric_decisions(
    metrics: tuple[ConditionBlockMetrics, ...],
) -> tuple[MetricDecision, ...]:
    by_block = {(metric.block_index, metric.condition): metric for metric in metrics}
    decisions: list[MetricDecision] = []
    for metric_name, attribute in _METRICS:
        cb_ratios: list[float] = []
        ba_ratios: list[float] = []
        for block_index in range(1, _BLOCK_COUNT + 1):
            a = getattr(by_block[(block_index, OverheadCondition.A)], attribute)
            b = getattr(by_block[(block_index, OverheadCondition.B)], attribute)
            c = getattr(by_block[(block_index, OverheadCondition.C)], attribute)
            cb_ratios.append(_positive_finite_ratio(c, b))
            ba_ratios.append(_positive_finite_ratio(b, a))
        cb_mean, cb_lower, cb_upper = _log_interval(tuple(cb_ratios))
        ba_mean, ba_lower, ba_upper = _log_interval(tuple(ba_ratios))
        logger_status = "ACCEPTED" if cb_upper < 1.05 else "REJECTED" if cb_lower >= 1.05 else "UNRESOLVED"
        patch_status = (
            "EQUIVALENT"
            if ba_lower >= 0.95 and ba_upper <= 1.05
            else "REJECTED"
            if ba_upper < 0.95 or ba_lower > 1.05
            else "UNRESOLVED"
        )
        decisions.append(
            MetricDecision(
                metric_name=metric_name,
                cb_block_ratios=tuple(cb_ratios),
                ba_block_ratios=tuple(ba_ratios),
                cb_geometric_mean=cb_mean,
                cb_lower_95=cb_lower,
                cb_upper_95=cb_upper,
                ba_geometric_mean=ba_mean,
                ba_lower_90=ba_lower,
                ba_upper_90=ba_upper,
                logger_status=logger_status,
                patch_status=patch_status,
            )
        )
    return tuple(decisions)


def _positive_finite_ratio(numerator: float, denominator: float) -> float:
    if not all(math.isfinite(value) and value > 0 for value in (numerator, denominator)):
        raise ValueError("metric ratio inputs must be positive and finite")
    try:
        ratio = numerator / denominator
    except (OverflowError, ZeroDivisionError) as error:
        raise ValueError("metric ratio must be positive and finite") from error
    if not math.isfinite(ratio) or ratio <= 0:
        raise ValueError("metric ratio must be positive and finite")
    return ratio


def _log_interval(ratios: tuple[float, ...]) -> tuple[float, float, float]:
    if len(ratios) != _BLOCK_COUNT:
        raise ValueError("exactly six block ratios are required")
    if not all(math.isfinite(ratio) and ratio > 0 for ratio in ratios):
        raise ValueError("ratios must be positive and finite")
    try:
        log_ratios = tuple(math.log(ratio) for ratio in ratios)
    except (OverflowError, ValueError) as error:
        raise ValueError("log ratios must be finite") from error
    if not all(math.isfinite(value) for value in log_ratios):
        raise ValueError("log ratios must be finite")
    mean = sum(log_ratios) / _BLOCK_COUNT
    if not math.isfinite(mean):
        raise ValueError("mean log ratio must be finite")
    standard_deviation = statistics.stdev(log_ratios)
    standard_error = standard_deviation / math.sqrt(_BLOCK_COUNT)
    if not all(math.isfinite(value) and value >= 0 for value in (standard_deviation, standard_error)):
        raise ValueError("log-ratio uncertainty must be finite")
    lower_exponent = mean - _T_CRITICAL_0_95_DF5 * standard_error
    upper_exponent = mean + _T_CRITICAL_0_95_DF5 * standard_error
    if not all(math.isfinite(value) for value in (mean, lower_exponent, upper_exponent)):
        raise ValueError("interval exponent must be finite")
    try:
        lower = math.exp(lower_exponent)
        point = math.exp(mean)
        upper = math.exp(upper_exponent)
    except OverflowError as error:
        raise ValueError("interval output must be positive and finite") from error
    if not all(math.isfinite(value) and value > 0 for value in (lower, point, upper)):
        raise ValueError("interval outputs must be positive and finite")
    return point, lower, upper


def _rows_are_tuple(rows: object) -> bool:
    return isinstance(rows, tuple) and all(isinstance(row, ConditionEvidenceRow) for row in rows)


def _expected_pair_keys_are_complete(pair_keys: object) -> bool:
    return (
        isinstance(pair_keys, tuple)
        and len(pair_keys) == _BLOCK_COUNT * _MEASURED_PER_CONDITION
        and all(isinstance(key, str) and key for key in pair_keys)
        and len(set(pair_keys)) == len(pair_keys)
    )


def _coverage_flags_are_valid(flags: object) -> bool:
    return isinstance(flags, tuple) and len(flags) == _BLOCK_COUNT and all(type(flag) is bool for flag in flags)


def _block_expected_pair_keys(pair_keys: tuple[str, ...], block_index: int) -> tuple[str, ...]:
    start = (block_index - 1) * _MEASURED_PER_CONDITION
    return pair_keys[start : start + _MEASURED_PER_CONDITION]


def _is_measured_row(row: ConditionEvidenceRow) -> bool:
    return type(row.sequence_index) is int and row.sequence_index >= 4


def _text_tuple(value: object) -> bool:
    return isinstance(value, tuple) and all(isinstance(item, str) and item for item in value)


def _unique_reasons(reasons: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(reasons))
