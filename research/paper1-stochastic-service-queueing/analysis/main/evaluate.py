from __future__ import annotations

import hashlib
import html
import json
import math
import os
import random
import shutil
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal

from analysis.main.length_model import normalize_task_class, pmf
from analysis.main.probability_scores import (
    CRPS_IMPLEMENTATION_VERSION_B4,
    CRPS_ROUTINE_B4,
    CRPS_ROUTINE_CURRENT,
    CRPS_ROUTINE_FALLBACK,
    crps_parallel_enabled,
    crps_subsample_block,
    crps_subsample_mean,
    crps_subsample_request_ids,
)
from analysis.main.queue_models import (
    PlannedAttempt,
    Q0Result,
    QueuePrediction,
    QueueScenario,
    UnsupportedStateError,
    _prepare_scenario_attempts,
    initial_condition_support,
    q0_mg1,
    simulate_scenario_serial,
    simulate_scenario_state,
)
from analysis.main.service_model import (
    FROZEN_MANIFEST_SCHEMA_V2,
    FinalSplitLeakageError,
    ManifestIntegrityError,
    ModelManifest,
    QueuePolicy,
    _assert_no_symlink_chain,
    _reject_duplicate_json_keys,
    _require_hex64,
    _require_strict_float,
    distribution_quantile,
    family_parts,
    is_s0_mark_supported,
    load_frozen_model_bundle,
    log_rho_nom,
    online_cdf,
    online_mixture_components,
    online_service_moments,
    s0_identity_payload,
    s0_models_from_identity_payload,
    sample_distribution,
    sample_online_service,
    sample_service,
    score_service_observation,
    service_distribution_spec,
    service_median,
    service_moments,
    validate_output_token_count,
    verify_model_manifest,
)
from analysis.main.uncertainty import (
    BLOCKING_INTERVAL_FLAGS,
    IntervalSummary,
    RunBlocks,
    UncertaintyPolicy,
    build_run_blocks,
    classify_deadline_with_censoring,
    classify_interval,
    classify_metric_with_sensitivity,
    combine_metric_labels,
    derive_bootstrap_seed,
    evaluate_near_zero_or_relative_metric,
    evaluate_residual_pattern_rule,
    evaluate_tail_p99_metric,
    expand,
    model_b_gate,
    paired_bootstrap,
    reblock_runs,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from analysis.main.length_model import LengthModel
    from analysis.main.service_model import ServiceModel

EVALUATION_REPORT_SCHEMA_V2 = "paper1-final-evaluation-report-v2"
EVALUATION_REPORT_SCHEMA_V3 = "paper1-final-evaluation-report-v3"
STRICT_VERIFIED_V3_EVIDENCE_KINDS: frozenset[str] = frozenset(
    {
        "EMPIRICAL_GPU_VERIFIED",
        "QUALIFIED_EMPIRICAL_CAPTURE",
    }
)


@dataclass(frozen=True, slots=True)
class EvaluationReport:
    schema_version: str
    manifest_sha256: str
    winning_family: str
    metrics: Mapping[str, float]
    adequacy: Mapping[str, str]
    bootstrap_ci: Mapping[str, tuple[float, float]]
    rq_rows: tuple[Mapping[str, Any], ...]
    validation_scope: Mapping[str, Any] = field(default_factory=dict)
    strata: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    cell_summaries: tuple[Mapping[str, Any], ...] = ()
    service_evaluation: Mapping[str, Any] = field(default_factory=dict)
    queue_evaluation: Mapping[str, Any] = field(default_factory=dict)
    point_errors: Mapping[str, Any] = field(default_factory=dict)


def _quantile(sorted_vals: Sequence[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = q * (len(sorted_vals) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(sorted_vals[lo])
    frac = pos - lo
    return float(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac)


def _point_error(predicted: float, observed: float) -> float:
    """Compute relative error, or absolute error when |observed| < 1 ms (1e-3 s)."""
    if abs(observed) < 1e-3:
        return float(abs(predicted - observed))
    return float(abs(predicted - observed) / abs(observed))


def _point_error_detail(predicted: float, observed: float) -> dict[str, Any]:
    """Return structured point error with near-zero (< 1 ms) protection."""
    abs_err = float(abs(predicted - observed))
    if abs(observed) < 1e-3:
        return {
            "predicted": float(predicted),
            "observed": float(observed),
            "error": abs_err,
            "error_kind": "ABSOLUTE_NEAR_ZERO",
            "near_zero_reference": True,
            "absolute_error_s": abs_err,
            "relative_error": None,
        }
    rel_err = float(abs_err / abs(observed))
    return {
        "predicted": float(predicted),
        "observed": float(observed),
        "error": rel_err,
        "error_kind": "RELATIVE",
        "near_zero_reference": False,
        "absolute_error_s": abs_err,
        "relative_error": rel_err,
    }


def _online_mixture_quantile(
    service: ServiceModel,
    length: LengthModel,
    x: Mapping[str, Any],
    z: Mapping[str, Any],
    M: int,
    q: float,
) -> float:
    """Compute exact q-quantile of S | (x, z, M) via bracketed bisection without any 60 s cap."""
    if not (0.0 < q < 1.0):
        raise ValueError(f"quantile level q must be in (0, 1), got {q}")
    specs, probs = online_mixture_components(service, length, x, z, M)
    if len(specs) == 1 and abs(probs[0] - 1.0) <= 1e-15:
        return float(distribution_quantile(specs[0], q))
    comp_quantiles = [distribution_quantile(sp, q) for sp in specs]
    low = min(comp_quantiles)
    high = max(comp_quantiles)
    if high <= low:
        return float(low)
    for step in range(80):
        mid = 0.5 * (low + high)
        cdf_val = online_cdf(service, length, mid, x, z, M)
        if cdf_val < q:
            low = mid
        else:
            high = mid
        if step >= 50 and (high - low) <= max(1e-15, 1e-12 * mid):
            break
    return float(0.5 * (low + high))


def _online_mixture_median(
    service: ServiceModel,
    length: LengthModel,
    x: Mapping[str, Any],
    z: Mapping[str, Any],
    M: int,
) -> float:
    """Compute exact 0.5-quantile median of S | (x, z, M) without any 60 s cap."""
    return _online_mixture_quantile(service, length, x, z, M, 0.5)


def _strict_json_loads_any(raw_text: str, *, context: str) -> object:
    def _reject_const(const_str: str) -> object:
        raise ManifestIntegrityError(f"non-finite JSON constant {const_str!r} in {context}")

    try:
        return json.loads(
            raw_text,
            object_pairs_hook=_reject_duplicate_json_keys,
            parse_constant=_reject_const,
        )
    except ManifestIntegrityError:
        raise
    except Exception as exc:
        raise ManifestIntegrityError(f"invalid JSON in {context}: {exc}") from exc


def canonical_schedule_rows_sha256(rows: Sequence[Mapping[str, Any]]) -> str:
    """Compute canonical SHA-256 of schedule rows sorted by (phase, attempt_index)."""
    ordered = sorted(
        rows,
        key=lambda r: (
            0 if str(r.get("phase", "MEASUREMENT")) == "WARMUP" else 1,
            int(r["attempt_index"]),
        ),
    )
    hasher = hashlib.sha256()
    for row in ordered:
        line = json.dumps(
            dict(row),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        hasher.update((line + "\n").encode("utf-8"))
    return hasher.hexdigest()


def _infer_arrival_mode(bundle: Mapping[str, Any], stage: str) -> str:
    if "arrival_mode" in bundle and bundle["arrival_mode"] is not None:
        return str(bundle["arrival_mode"])
    recs = bundle.get("records", ())
    if recs and isinstance(recs[0], Mapping) and recs[0].get("arrival_mode") is not None:
        return str(recs[0]["arrival_mode"])
    if stage == "E1":
        return "SEQUENTIAL"
    if stage == "E2":
        return "CONCURRENCY_CAP"
    if stage == "E4":
        return "PERIODIC_POISSON"
    return "POISSON_RHO"


def _infer_generation_mode(bundle: Mapping[str, Any]) -> str:
    if "generation_mode" in bundle and bundle["generation_mode"] is not None:
        return str(bundle["generation_mode"])
    modes: set[str] = set()
    for s_row in bundle.get("planned_schedule", ()) or ():
        if isinstance(s_row, Mapping) and s_row.get("generation_mode") is not None:
            modes.add(str(s_row["generation_mode"]))
    if not modes:
        for rec in bundle.get("records", ()) or ():
            if isinstance(rec, Mapping) and rec.get("generation_mode") is not None:
                modes.add(str(rec["generation_mode"]))
    if len(modes) == 1:
        return next(iter(modes))
    if len(modes) > 1:
        return "MIXED"
    return "NATURAL_EOS"


def _parse_drain_evidence(raw: Any, *, run_id: str) -> tuple[str, str | None]:
    """Classify a run bundle's drain evidence (Gap 8B, option 8B-1, decision record 2026-11-11 §4.2).

    Mirrors ``paper1.nvidia_runtime.verify_drain_evidence``: ``drained`` is ``True`` and
    ``active_after_drain`` / ``waiting_after_drain`` are ``int`` (not ``bool``) equal to 0.
    Returns ``(status, sha256 of the canonical JSON)``; a missing mapping is
    ``("DRAIN_EVIDENCE_MISSING", None)`` and never a failure of the bundle itself.
    """
    if raw is None:
        return "DRAIN_EVIDENCE_MISSING", None
    if not isinstance(raw, Mapping):
        raise ManifestIntegrityError(
            f"bundle.drain_evidence for run_id={run_id!r} must be a mapping or absent"
        )
    try:
        canonical = json.dumps(
            dict(raw), sort_keys=True, separators=(",", ":"), allow_nan=False
        )
    except (TypeError, ValueError) as exc:
        raise ManifestIntegrityError(
            f"bundle.drain_evidence for run_id={run_id!r} is not canonical JSON: {exc}"
        ) from exc
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    drained = raw.get("drained")
    active = raw.get("active_after_drain")
    waiting = raw.get("waiting_after_drain")
    verified = (
        drained is True
        and type(active) is int
        and active == 0
        and type(waiting) is int
        and waiting == 0
    )
    return ("DRAIN_VERIFIED" if verified else "DRAIN_FAILED"), digest


def _run_level_drain_evidence(
    rows: Sequence[Mapping[str, Any]], *, run_id: str
) -> Mapping[str, Any] | None:
    """Return the run-level ``drain_evidence`` replicated on every record of a run, or None if absent."""
    vals = [r.get("drain_evidence") for r in rows]
    present = [v for v in vals if v is not None]
    if not present:
        return None
    if len(present) != len(vals):
        raise ManifestIntegrityError(
            f"drain_evidence must be present on every record of run_id={run_id!r} or on none"
        )
    first = present[0]
    for v in present[1:]:
        if v != first:
            raise ManifestIntegrityError(
                f"inconsistent drain_evidence across records of run_id={run_id!r}"
            )
    return first


def build_queue_scenario(
    bundle: Mapping[str, Any],
    *,
    queue_policy: QueuePolicy,
) -> QueueScenario:
    """Build a verified QueueScenario from a FINAL bundle and frozen QueuePolicy without outcome leakage."""
    if not isinstance(bundle, Mapping):
        raise ManifestIntegrityError("FINAL bundle must be a mapping")
    if not isinstance(queue_policy, QueuePolicy):
        raise TypeError("queue_policy must be a QueuePolicy")

    run_id = str(bundle.get("run_id", "default"))
    model_id = str(bundle.get("model_id", "main7b"))
    stage = str(bundle.get("stage", "E3"))
    arrival_mode = _infer_arrival_mode(bundle, stage)
    generation_mode = _infer_generation_mode(bundle)

    rho_raw = bundle.get("rho_target", bundle.get("rho_nominal"))
    rho_target = _require_strict_float(rho_raw, "bundle.rho_target") if rho_raw is not None else None

    lam_raw = bundle.get(
        "planned_rate_rps",
        bundle.get("actual_lambda_rps", bundle.get("lambda_rps")),
    )
    planned_rate_rps = (
        _require_strict_float(lam_raw, "bundle.planned_rate_rps") if lam_raw is not None else None
    )

    records = list(bundle.get("records", ()))
    raw_sched = bundle.get(
        "planned_schedule",
        bundle.get("concrete_schedule", bundle.get("schedule_rows")),
    )

    if queue_policy.arrival_source == "FROZEN_CONCRETE_SCHEDULE":
        if raw_sched is None:
            raise ManifestIntegrityError(
                f"FROZEN_CONCRETE_SCHEDULE requires planned_schedule in FINAL bundle for run_id={run_id!r}"
            )
        if not isinstance(raw_sched, (list, tuple)) or not raw_sched:
            raise ManifestIntegrityError(
                f"planned_schedule for run_id={run_id!r} must be a non-empty sequence"
            )
        actual_sha = canonical_schedule_rows_sha256(raw_sched)
        if run_id not in queue_policy.final_schedule_sha256_by_run:
            raise ManifestIntegrityError(
                f"run_id={run_id!r} missing from frozen queue_policy.final_schedule_sha256_by_run"
            )
        expected_sha = queue_policy.final_schedule_sha256_by_run[run_id]
        if actual_sha != expected_sha:
            raise ManifestIntegrityError(
                f"frozen schedule SHA-256 mismatch for run_id={run_id!r}: expected {expected_sha}, got {actual_sha}"
            )
        if (
            "schedule_sha256" in bundle
            and bundle["schedule_sha256"] is not None
            and str(bundle["schedule_sha256"]) != actual_sha
        ):
            raise ManifestIntegrityError(
                f"bundle.schedule_sha256 mismatch for run_id={run_id!r}"
            )

        warm_list: list[PlannedAttempt] = []
        meas_list: list[PlannedAttempt] = []
        meas_by_req_id: dict[str, PlannedAttempt] = {}

        for idx, s_row in enumerate(raw_sched):
            if not isinstance(s_row, Mapping):
                raise ManifestIntegrityError(f"schedule row {idx} must be a mapping")
            phase = str(s_row.get("phase", "MEASUREMENT"))
            if phase not in ("WARMUP", "MEASUREMENT"):
                raise ManifestIntegrityError(f"invalid schedule phase {phase!r} at row {idx}")
            att_idx = int(s_row.get("attempt_index", idx))
            req_id = str(s_row.get("request_id", f"{run_id}-req-{att_idx:04d}"))
            off_raw = s_row.get("planned_offset_s", s_row.get("scheduled_offset_s"))
            off_s = _require_strict_float(off_raw, f"schedule[{idx}].planned_offset_s")
            if off_s < 0.0:
                raise ManifestIntegrityError(
                    f"schedule[{idx}].planned_offset_s must be >= 0, got {off_s}"
                )
            lin = int(s_row["input_tokens"])
            m_cap = validate_output_token_count(s_row["output_max_tokens"], cap=True)
            tc = str(s_row.get("task_class", "SYNTHETIC_RETRIEVAL"))
            gmode = str(s_row.get("generation_mode", "NATURAL_EOS"))
            att = PlannedAttempt(
                attempt_index=att_idx,
                request_id=req_id,
                phase=phase,
                planned_offset_s=off_s,
                input_tokens=lin,
                output_max_tokens=m_cap,
                task_class=tc,
                generation_mode=gmode,
                oracle_output_tokens=None,
            )
            if phase == "WARMUP":
                warm_list.append(att)
            else:
                meas_list.append(att)
                meas_by_req_id[req_id] = att

        if not meas_list:
            raise ManifestIntegrityError(
                f"planned_schedule for run_id={run_id!r} contains no MEASUREMENT attempts"
            )

        # Verify prompt marks on measurement records against frozen schedule (without reading arrival_s/wait_s/service_s/c_adm/q_adm into scenario)
        for idx, rec in enumerate(records):
            if not isinstance(rec, Mapping):
                raise ManifestIntegrityError(f"record {idx} in run_id={run_id!r} must be a mapping")
            rec_id = str(rec.get("request_id", ""))
            sched_att = meas_by_req_id.get(rec_id) if rec_id else (meas_list[idx] if idx < len(meas_list) else None)
            if sched_att is None:
                raise ManifestIntegrityError(
                    f"record {idx} (request_id={rec_id!r}) not found in frozen planned_schedule for run_id={run_id!r}"
                )
            rec_lin = int(rec["input_tokens"])
            rec_m = validate_output_token_count(rec["output_max_tokens"], cap=True)
            rec_tc = normalize_task_class(str(rec.get("task_class", sched_att.task_class)))
            rec_gm = str(rec.get("generation_mode", sched_att.generation_mode))
            if (
                rec_lin != sched_att.input_tokens
                or rec_m != sched_att.output_max_tokens
                or rec_tc != normalize_task_class(sched_att.task_class)
                or rec_gm != sched_att.generation_mode
            ):
                raise ManifestIntegrityError(
                    f"prompt mark mismatch for request_id={sched_att.request_id!r} in run_id={run_id!r}: "
                    f"record=({rec_gm}, {rec_lin}, {rec_m}, {rec_tc}) != schedule=({sched_att.generation_mode}, {sched_att.input_tokens}, {sched_att.output_max_tokens}, {normalize_task_class(sched_att.task_class)})"
                )

        warm_sorted = tuple(
            sorted(warm_list, key=lambda a: (a.planned_offset_s, a.request_id, a.attempt_index))
        )
        meas_sorted = tuple(
            sorted(meas_list, key=lambda a: (a.planned_offset_s, a.request_id, a.attempt_index))
        )
        ic_evidence, ic_sha = _parse_drain_evidence(bundle.get("drain_evidence"), run_id=run_id)
        return QueueScenario(
            run_id=run_id,
            model_id=model_id,
            stage=stage,
            arrival_mode=arrival_mode,
            generation_mode=generation_mode,
            rho_target=rho_target,
            planned_rate_rps=planned_rate_rps,
            schedule_sha256=actual_sha,
            arrival_source="FROZEN_CONCRETE_SCHEDULE",
            initial_condition=queue_policy.initial_condition,
            warmup_attempts=warm_sorted,
            measurement_attempts=meas_sorted,
            initial_condition_evidence=ic_evidence,
            drain_evidence_sha256=ic_sha,
        )

    # DIAGNOSTIC_REPLAY fallback
    diag_meas: list[PlannedAttempt] = []
    for idx, rec in enumerate(records):
        if not isinstance(rec, Mapping):
            raise ManifestIntegrityError(f"record {idx} must be a mapping")
        off_s = float(rec.get("planned_offset_s", rec.get("arrival_s", float(idx))))
        lin = int(rec["input_tokens"])
        m_cap = validate_output_token_count(rec["output_max_tokens"], cap=True)
        n_tok = validate_output_token_count(rec["output_tokens"]) if "output_tokens" in rec else None
        tc = str(rec.get("task_class", "SYNTHETIC_RETRIEVAL"))
        gmode = str(rec.get("generation_mode", "NATURAL_EOS"))
        req_id = str(rec.get("request_id", f"{run_id}-req-{idx:04d}"))
        diag_meas.append(
            PlannedAttempt(
                attempt_index=idx,
                request_id=req_id,
                phase="MEASUREMENT",
                planned_offset_s=max(0.0, off_s),
                input_tokens=lin,
                output_max_tokens=m_cap,
                task_class=tc,
                generation_mode=gmode,
                oracle_output_tokens=n_tok,
            )
        )
    diag_sorted = tuple(
        sorted(diag_meas, key=lambda a: (a.planned_offset_s, a.request_id, a.attempt_index))
    )
    if planned_rate_rps is None and len(diag_sorted) > 1:
        span = max(1e-6, diag_sorted[-1].planned_offset_s - diag_sorted[0].planned_offset_s)
        planned_rate_rps = (len(diag_sorted) - 1) / span
    diag_sha = hashlib.sha256(
        json.dumps(
            [
                {
                    "attempt_index": a.attempt_index,
                    "request_id": a.request_id,
                    "planned_offset_s": a.planned_offset_s,
                    "input_tokens": a.input_tokens,
                    "output_max_tokens": a.output_max_tokens,
                    "task_class": a.task_class,
                    "generation_mode": a.generation_mode,
                }
                for a in diag_sorted
            ],
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()
    return QueueScenario(
        run_id=run_id,
        model_id=model_id,
        stage=stage,
        arrival_mode=arrival_mode,
        generation_mode=generation_mode,
        rho_target=rho_target,
        planned_rate_rps=planned_rate_rps,
        schedule_sha256=diag_sha,
        arrival_source="DIAGNOSTIC_REPLAY",
        initial_condition=queue_policy.initial_condition,
        warmup_attempts=(),
        measurement_attempts=diag_sorted,
        initial_condition_evidence="NOT_APPLICABLE_DIAGNOSTIC",
        drain_evidence_sha256=None,
    )



def _unsupported_queue_ladder_entry(
    queue_model: str,
    status: str,
    reason: str,
    *,
    missing_marks: Sequence[Any] = (),
) -> dict[str, Any]:
    if queue_model == "Q0":
        res = Q0Result(
            status=status,
            rho0=None,
            mean_wait_s=None,
            mean_total_s=None,
            lambda_rps=0.0,
            es_s=None,
            es2_s2=None,
            reason=reason,
        ).to_payload()
        if missing_marks:
            res["missing_marks"] = list(missing_marks)
        return dict(res)
    pred = QueuePrediction(
        queue_model=queue_model,
        status=status,
        regime_label="FINITE_WINDOW_EMPTY_START",
        arrival_source="FROZEN_CONCRETE_SCHEDULE",
        replications=0,
        seed=20261013,
        mean_wait_s=None,
        p95_wait_s=None,
        p99_wait_s=None,
        mean_total_s=None,
        p95_total_s=None,
        p99_total_s=None,
        mean_service_s=None,
        miss_prob_by_deadline={},
        reason=reason,
        mc_se_wait_s=None,
        mc_se_total_s=None,
    ).to_payload()
    if missing_marks:
        pred["missing_marks"] = list(missing_marks)
    return dict(pred)


def _average_queue_predictions(
    preds: Sequence[dict[str, Any]], run_ids: Sequence[str]
) -> dict[str, Any]:
    if len(run_ids) != len(preds):
        raise ValueError("run_ids must align one-to-one with per-run queue predictions")
    if len(preds) == 1:
        return dict(preds[0])
    statuses = {str(p.get("status")) for p in preds}
    if statuses != {"SIMULATED"}:
        first_non_sim = next((p for p in preds if p.get("status") != "SIMULATED"), preds[0])
        return dict(first_non_sim)
    k = len(preds)
    base = dict(preds[0])
    for field_name in (
        "mean_wait_s",
        "p50_wait_s",
        "p95_wait_s",
        "p99_wait_s",
        "mean_total_s",
        "p50_total_s",
        "p95_total_s",
        "p99_total_s",
        "mean_service_s",
    ):
        vals = [float(p[field_name]) for p in preds if p.get(field_name) is not None]
        base[field_name] = float(math.fsum(vals) / len(vals)) if len(vals) == k else None
    # Runs use independent derived seeds, so the MC standard error of the equal-run mean
    # of run means is sqrt(sum se_i^2) / k (not the mean of the per-run SEs).
    for field_name in ("mc_se_wait_s", "mc_se_total_s"):
        vals = [float(p[field_name]) for p in preds if p.get(field_name) is not None]
        base[field_name] = (
            float(math.sqrt(math.fsum(v * v for v in vals)) / k) if len(vals) == k else None
        )
    dl_keys = sorted({dk for p in preds for dk in p.get("miss_prob_by_deadline", {})})
    base["miss_prob_by_deadline"] = {
        dk: float(math.fsum(float(p["miss_prob_by_deadline"][dk]) for p in preds) / k)
        for dk in dl_keys
    }
    # Averaging per-run percentile bounds is not a percentile range of the aggregate,
    # so the aggregate MC spread is unsupported; per-run spreads are kept verbatim.
    base["run_ids"] = [str(r) for r in run_ids]
    base["mc_quantile_spread"] = None
    base["mc_quantile_spread_status"] = "NOT_SUPPORTED_MULTI_RUN_AGGREGATE"
    base["mc_quantile_spread_reason"] = (
        "Averaging per-run 2.5%/97.5% MC bounds is not a percentile range of the "
        "multi-run aggregate; see per_run_mc_quantile_spread."
    )
    base["per_run_mc_quantile_spread"] = {
        str(r): {
            str(sk): [float(v[0]), float(v[1])]
            for sk, v in (p.get("mc_quantile_spread") or {}).items()
        }
        for r, p in zip(run_ids, preds, strict=True)
    }
    return base


@dataclass(slots=True)
class _RunBlockAggregates:
    blk_total: tuple[int, ...]
    blk_comp: tuple[int, ...]
    blk_sum_s_obs: tuple[float, ...]
    blk_sum_onl_mean: tuple[float, ...]
    blk_sum_cov80: tuple[float, ...]
    blk_sum_cov90: tuple[float, ...]
    blk_sum_w: tuple[float, ...]
    blk_sum_t: tuple[float, ...]
    blk_sum_dl_lo: dict[str, tuple[float, ...]]
    blk_sum_dl_hi: dict[str, tuple[float, ...]]
    blk_sorted_w: tuple[tuple[float, ...], ...]
    blk_sorted_t: tuple[tuple[float, ...], ...]


class _RunT10Data:
    def __init__(
        self,
        *,
        run_id: str,
        completed_flags: list[bool],
        s_obs_by_idx: list[float],
        onl_mean_by_idx: list[float],
        cov80_by_idx: list[float],
        cov90_by_idx: list[float],
        w_obs_by_idx: list[float],
        t_obs_by_idx: list[float],
        dl_lo_by_idx: dict[str, list[float]],
        dl_hi_by_idx: dict[str, list[float]],
        group_keys: list[str | None] | None,
    ) -> None:
        self.run_id = run_id
        self.completed_flags = completed_flags
        self.s_obs_by_idx = s_obs_by_idx
        self.onl_mean_by_idx = onl_mean_by_idx
        self.cov80_by_idx = cov80_by_idx
        self.cov90_by_idx = cov90_by_idx
        self.w_obs_by_idx = w_obs_by_idx
        self.t_obs_by_idx = t_obs_by_idx
        self.dl_lo_by_idx = dl_lo_by_idx
        self.dl_hi_by_idx = dl_hi_by_idx
        self.group_keys = group_keys
        self.total_attempts = len(completed_flags)
        self.completed_attempts = sum(1 for c in completed_flags if c)
        self.unresolved_attempts = self.total_attempts - self.completed_attempts
        self._agg_by_blocks: dict[tuple[tuple[int, ...], ...], _RunBlockAggregates] = {}
        self._w_quantiles_cache: dict[
            tuple[tuple[tuple[int, ...], ...], tuple[int, ...]],
            tuple[float | None, float | None, float | None],
        ] = {}
        self._t_quantiles_cache: dict[
            tuple[tuple[tuple[int, ...], ...], tuple[int, ...]],
            tuple[float | None, float | None, float | None],
        ] = {}

    def get_aggregates(self, rb: RunBlocks) -> _RunBlockAggregates:
        agg = self._agg_by_blocks.get(rb.blocks)
        if agg is not None:
            return agg
        b_tot: list[int] = []
        b_comp: list[int] = []
        b_s_obs: list[float] = []
        b_onl_m: list[float] = []
        b_c80: list[float] = []
        b_c90: list[float] = []
        b_w: list[float] = []
        b_t: list[float] = []
        b_dl_lo: dict[str, list[float]] = {dk: [] for dk in self.dl_lo_by_idx}
        b_dl_hi: dict[str, list[float]] = {dk: [] for dk in self.dl_hi_by_idx}
        b_sw: list[tuple[float, ...]] = []
        b_st: list[tuple[float, ...]] = []

        cf = self.completed_flags
        so = self.s_obs_by_idx
        om = self.onl_mean_by_idx
        c80 = self.cov80_by_idx
        c90 = self.cov90_by_idx
        wo = self.w_obs_by_idx
        to = self.t_obs_by_idx

        for blk in rb.blocks:
            b_tot.append(len(blk))
            comp_idxs = [i for i in blk if cf[i]]
            b_comp.append(len(comp_idxs))
            b_s_obs.append(math.fsum(so[i] for i in comp_idxs))
            b_onl_m.append(math.fsum(om[i] for i in comp_idxs))
            b_c80.append(math.fsum(c80[i] for i in comp_idxs))
            b_c90.append(math.fsum(c90[i] for i in comp_idxs))
            b_w.append(math.fsum(wo[i] for i in comp_idxs))
            b_t.append(math.fsum(to[i] for i in comp_idxs))
            for dk, arr_lo in self.dl_lo_by_idx.items():
                b_dl_lo[dk].append(math.fsum(arr_lo[i] for i in blk))
            for dk, arr_hi in self.dl_hi_by_idx.items():
                b_dl_hi[dk].append(math.fsum(arr_hi[i] for i in blk))
            b_sw.append(tuple(sorted(wo[i] for i in comp_idxs)))
            b_st.append(tuple(sorted(to[i] for i in comp_idxs)))

        agg = _RunBlockAggregates(
            blk_total=tuple(b_tot),
            blk_comp=tuple(b_comp),
            blk_sum_s_obs=tuple(b_s_obs),
            blk_sum_onl_mean=tuple(b_onl_m),
            blk_sum_cov80=tuple(b_c80),
            blk_sum_cov90=tuple(b_c90),
            blk_sum_w=tuple(b_w),
            blk_sum_t=tuple(b_t),
            blk_sum_dl_lo={dk: tuple(v) for dk, v in b_dl_lo.items()},
            blk_sum_dl_hi={dk: tuple(v) for dk, v in b_dl_hi.items()},
            blk_sorted_w=tuple(b_sw),
            blk_sorted_t=tuple(b_st),
        )
        self._agg_by_blocks[rb.blocks] = agg
        return agg

    @staticmethod
    def _censored_quantile(sorted_comp: list[float], tot_cnt: int, q: float) -> float | None:
        comp_cnt = len(sorted_comp)
        if tot_cnt <= 0 or comp_cnt <= 0:
            return None
        unres_cnt = tot_cnt - comp_cnt
        if unres_cnt / tot_cnt >= (1.0 - q - 1e-12):
            return None
        if tot_cnt == 1:
            return float(sorted_comp[0])
        pos = q * (tot_cnt - 1)
        lo = math.floor(pos)
        hi = math.ceil(pos)
        if hi >= comp_cnt:
            return None
        if lo == hi:
            return float(sorted_comp[lo])
        frac = pos - lo
        return float(sorted_comp[lo] + frac * (sorted_comp[hi] - sorted_comp[lo]))

    def draw_mean(self, idxs: tuple[int, ...], field_kind: str) -> float | None:
        rb = getattr(idxs, "run_blocks", None)
        bpos = getattr(idxs, "block_positions", None)
        if rb is not None and bpos is not None:
            agg = self.get_aggregates(rb)
            comp_cnt = sum(agg.blk_comp[b] for b in bpos)
            if comp_cnt <= 0:
                return None
            if field_kind == "s_obs":
                arr_b = agg.blk_sum_s_obs
            elif field_kind == "onl_mean":
                arr_b = agg.blk_sum_onl_mean
            elif field_kind == "cov80":
                arr_b = agg.blk_sum_cov80
            elif field_kind == "cov90":
                arr_b = agg.blk_sum_cov90
            elif field_kind == "w":
                arr_b = agg.blk_sum_w
            elif field_kind == "t":
                arr_b = agg.blk_sum_t
            else:
                raise ValueError(f"Unknown field_kind {field_kind!r}")
            return sum(arr_b[b] for b in bpos) / comp_cnt

        cf = self.completed_flags
        comp_idxs = [i for i in idxs if cf[i]]
        if not comp_idxs:
            return None
        src = {
            "s_obs": self.s_obs_by_idx,
            "onl_mean": self.onl_mean_by_idx,
            "cov80": self.cov80_by_idx,
            "cov90": self.cov90_by_idx,
            "w": self.w_obs_by_idx,
            "t": self.t_obs_by_idx,
        }[field_kind]
        return sum(src[i] for i in comp_idxs) / len(comp_idxs)

    def draw_deadline_bound(self, idxs: tuple[int, ...], dk: str, bound_kind: str) -> float | None:
        rb = getattr(idxs, "run_blocks", None)
        bpos = getattr(idxs, "block_positions", None)
        if rb is not None and bpos is not None:
            agg = self.get_aggregates(rb)
            tot_cnt = sum(agg.blk_total[b] for b in bpos)
            if tot_cnt <= 0:
                return None
            arr_b = agg.blk_sum_dl_lo[dk] if bound_kind == "lower" else agg.blk_sum_dl_hi[dk]
            return sum(arr_b[b] for b in bpos) / tot_cnt
        if not idxs:
            return None
        src = self.dl_lo_by_idx[dk] if bound_kind == "lower" else self.dl_hi_by_idx[dk]
        return sum(src[i] for i in idxs) / len(idxs)

    def draw_quantiles(
        self, idxs: tuple[int, ...], series_kind: str
    ) -> tuple[float | None, float | None, float | None]:
        rb = getattr(idxs, "run_blocks", None)
        bpos = getattr(idxs, "block_positions", None)
        if rb is not None and bpos is not None:
            cache = self._w_quantiles_cache if series_kind == "w" else self._t_quantiles_cache
            key = (rb.blocks, bpos)
            cached = cache.get(key)
            if cached is not None:
                return cached
            agg = self.get_aggregates(rb)
            tot_cnt = sum(agg.blk_total[b] for b in bpos)
            comp_cnt = sum(agg.blk_comp[b] for b in bpos)
            if tot_cnt <= 0 or comp_cnt <= 0:
                res = (None, None, None)
                cache[key] = res
                return res
            blocks_sorted = agg.blk_sorted_w if series_kind == "w" else agg.blk_sorted_t
            vals: list[float] = []
            for b in bpos:
                vals.extend(blocks_sorted[b])
            vals.sort()
            res = (
                self._censored_quantile(vals, tot_cnt, 0.50),
                self._censored_quantile(vals, tot_cnt, 0.95),
                self._censored_quantile(vals, tot_cnt, 0.99),
            )
            cache[key] = res
            return res

        if not idxs:
            return (None, None, None)
        cf = self.completed_flags
        src = self.w_obs_by_idx if series_kind == "w" else self.t_obs_by_idx
        vals = sorted(src[i] for i in idxs if cf[i])
        tot_cnt = len(idxs)
        return (
            self._censored_quantile(vals, tot_cnt, 0.50),
            self._censored_quantile(vals, tot_cnt, 0.95),
            self._censored_quantile(vals, tot_cnt, 0.99),
        )


def _serialize_metric_eval_dict(m_res: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in m_res.items():
        if isinstance(v, IntervalSummary):
            out[k] = v.to_dict()
        elif isinstance(v, tuple):
            out[k] = list(v)
        elif isinstance(v, Mapping):
            out[k] = {str(sk): sv.to_dict() if isinstance(sv, IntervalSummary) else sv for sk, sv in v.items()}
        else:
            out[k] = v
    return out


def _evaluate_coverage_metric(
    runs: Sequence[RunBlocks],
    *,
    observed_cov_fn: Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None],
    nominal: float,
    completions_by_run: Mapping[str, int],
    unresolved_by_run: Mapping[str, int],
    policy: UncertaintyPolicy,
    seed: int,
    cell_id: str,
    boundary_probability: bool = False,
) -> dict[str, Any]:
    tol = float(policy.coverage["tolerance"])
    sorted_runs = tuple(sorted(runs, key=lambda r: r.run_id))
    min_run_n = min((completions_by_run.get(rb.run_id, 0) for rb in sorted_runs), default=0)

    _last_cov: list[Any] = [None, None]

    def _memo_cov(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
        if _last_cov[0] is draws:
            return _last_cov[1]
        val = observed_cov_fn(draws)
        _last_cov[0] = draws
        _last_cov[1] = val
        return val

    def _err_fn(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
        c = _memo_cov(draws)
        if c is None:
            return None
        return float(c) - float(nominal)

    extra_flags: list[str] = []
    if any(completions_by_run.get(rb.run_id, 0) < policy.ordinary_min_completions for rb in sorted_runs):
        extra_flags.append("INSUFFICIENT_COMPLETIONS")
    for rb in sorted_runs:
        n_comp = completions_by_run.get(rb.run_id, 0)
        n_unres = unresolved_by_run.get(rb.run_id, 0)
        n_tot = n_comp + n_unres
        if (
            n_tot > 0
            and (n_unres / n_tot) > float(policy.censoring["mean_max_censored_share"]) + 1e-12
            and "CENSORED_MEAN" not in extra_flags
        ):
            extra_flags.append("CENSORED_MEAN")

    boot_res = paired_bootstrap(
        sorted_runs,
        {"error": _err_fn, "observed": _memo_cov},
        policy=policy,
        seed=seed,
        block_size=policy.primary_block_size,
    )
    err_summary = boot_res["error"]
    obs_summary = boot_res["observed"]
    primary_lbl, primary_reasons = classify_interval(
        err_summary,
        lower_bound=-tol,
        upper_bound=tol,
        policy=policy,
        extra_flags=extra_flags,
        boundary_probability=boundary_probability,
        min_run_n=min_run_n,
    )

    sens_labels: dict[int, str] = {}
    sens_intervals: dict[str, dict[str, Any]] = {}
    for b_sens in policy.sensitivity_block_sizes:
        reblocked = reblock_runs(sorted_runs, block_size=b_sens)
        s_seed = derive_bootstrap_seed(policy.base_seed, cell_id, f"b={b_sens}")
        s_boot = paired_bootstrap(
            reblocked,
            {"error": _err_fn},
            policy=policy,
            seed=s_seed,
            block_size=b_sens,
        )["error"]
        s_lbl, _ = classify_interval(
            s_boot,
            lower_bound=-tol,
            upper_bound=tol,
            policy=policy,
            extra_flags=extra_flags,
            boundary_probability=boundary_probability,
            min_run_n=min_run_n,
        )
        sens_labels[b_sens] = s_lbl
        sens_intervals[str(b_sens)] = s_boot.to_dict()

    final_lbl, final_reasons = classify_metric_with_sensitivity(
        primary_label=primary_lbl,
        primary_reasons=primary_reasons,
        sensitivity_labels=sens_labels,
    )
    out: dict[str, Any] = {
        "metric_kind": "coverage",
        "nominal": nominal,
        "observed_point": obs_summary.point,
        "predicted_point": nominal,
        "tolerance_kind": "absolute",
        "tolerance": tol,
        "interval": err_summary.to_dict(),
        "observed_interval": obs_summary.to_dict(),
        "label": final_lbl,
        "reasons": list(final_reasons),
        "sensitivity_labels": {str(k): v for k, v in sens_labels.items()},
        "sensitivity_intervals": sens_intervals,
    }
    return out


def _evaluate_deadline_metric(
    runs: Sequence[RunBlocks],
    *,
    obs_lo_fn: Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None],
    obs_hi_fn: Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None],
    pred_met_fn: Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None],
    deadline_key: str,
    completions_by_run: Mapping[str, int],
    policy: UncertaintyPolicy,
    seed: int,
    cell_id: str,
    boundary_probability_lower: bool = False,
    boundary_probability_upper: bool = False,
    completion_floor: int | None = None,
) -> dict[str, Any]:
    # ``completion_floor``: the v4 ordinary floor of the on-time probability (record 1 of 2026-12-07
    # §6.2; ``v4_ordinary_completion_floor``, Plan D Task 10). None keeps the frozen policy floor.
    sorted_runs = tuple(sorted(runs, key=lambda r: r.run_id))
    tol = float(policy.thresholds["deadline"])
    floor = policy.ordinary_min_completions if completion_floor is None else int(completion_floor)
    min_run_n = min((completions_by_run.get(rb.run_id, 0) for rb in sorted_runs), default=0)

    def _err_lo(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
        o_lo = obs_lo_fn(draws)
        p = pred_met_fn(draws)
        if o_lo is None or p is None:
            return None
        return float(p) - float(o_lo)

    def _err_hi(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
        o_hi = obs_hi_fn(draws)
        p = pred_met_fn(draws)
        if o_hi is None or p is None:
            return None
        return float(p) - float(o_hi)

    extra_flags: list[str] = []
    if any(completions_by_run.get(rb.run_id, 0) < floor for rb in sorted_runs):
        extra_flags.append("INSUFFICIENT_COMPLETIONS")

    boot_res = paired_bootstrap(
        sorted_runs,
        {"error_lower": _err_lo, "error_upper": _err_hi, "observed_lower": obs_lo_fn, "observed_upper": obs_hi_fn, "predicted": pred_met_fn},
        policy=policy,
        seed=seed,
        block_size=policy.primary_block_size,
    )
    primary_lbl, primary_reasons = classify_deadline_with_censoring(
        boot_res["error_lower"],
        boot_res["error_upper"],
        policy=policy,
        extra_flags=extra_flags,
        boundary_probability_lower=boundary_probability_lower,
        boundary_probability_upper=boundary_probability_upper,
        min_run_n=min_run_n,
    )

    sens_labels: dict[int, str] = {}
    sens_intervals: dict[str, dict[str, Any]] = {}
    for b_sens in policy.sensitivity_block_sizes:
        reblocked = reblock_runs(sorted_runs, block_size=b_sens)
        s_seed = derive_bootstrap_seed(policy.base_seed, cell_id, f"b={b_sens}")
        s_boot = paired_bootstrap(
            reblocked,
            {"error_lower": _err_lo, "error_upper": _err_hi},
            policy=policy,
            seed=s_seed,
            block_size=b_sens,
        )
        s_lbl, _ = classify_deadline_with_censoring(
            s_boot["error_lower"],
            s_boot["error_upper"],
            policy=policy,
            extra_flags=extra_flags,
            boundary_probability_lower=boundary_probability_lower,
            boundary_probability_upper=boundary_probability_upper,
            min_run_n=min_run_n,
        )
        sens_labels[b_sens] = s_lbl
        sens_intervals[str(b_sens)] = {
            "error_lower": s_boot["error_lower"].to_dict(),
            "error_upper": s_boot["error_upper"].to_dict(),
        }

    final_lbl, final_reasons = classify_metric_with_sensitivity(
        primary_label=primary_lbl,
        primary_reasons=primary_reasons,
        sensitivity_labels=sens_labels,
    )
    out: dict[str, Any] = {
        "metric_kind": "deadline",
        "deadline_s": float(deadline_key),
        "observed_lower_point": boot_res["observed_lower"].point,
        "observed_upper_point": boot_res["observed_upper"].point,
        "predicted_point": boot_res["predicted"].point,
        "tolerance_kind": "absolute",
        "tolerance": tol,
        "interval": boot_res["error_lower"].to_dict(),
        "upper_bound_error_interval": boot_res["error_upper"].to_dict(),
        "label": final_lbl,
        "reasons": list(final_reasons),
        "sensitivity_labels": {str(k): v for k, v in sens_labels.items()},
        "sensitivity_intervals": sens_intervals,
    }
    return out


# Plan D Task 3 (Category A, defect against signed DR-2 R4.4): every evaluation that predicts with a
# fitted kernel passes the run's planned rho_target to a *_rho kernel, clamped with the interval
# stored on the ServiceModel (record 1 §5b; reviewer ruling 2026-12-08 Q13 option A), and appends
# the clamped ln rho_nom to every cache key. A *_rho kernel without rho_target is refused (no
# default). Any other family gets exactly the x and the cache keys it had before.


def _x_with_rho(model: ServiceModel, x: Mapping[str, Any], rho_target: float | None) -> dict[str, Any]:
    """``x`` plus ``rho_target`` iff ``model`` is a *_rho kernel (refused without a valid one)."""
    out = dict(x)
    if family_parts(model.family)[1]:
        log_rho_nom(rho_target, model.rho_nom_clamp)
        out["rho_target"] = rho_target
    return out


def _rho_key(model: ServiceModel, rho_target: float | None) -> tuple[float, ...]:
    """Cache-key suffix: ``(clamped ln rho_nom,)`` for a *_rho kernel, ``()`` otherwise."""
    if family_parts(model.family)[1]:
        return (log_rho_nom(rho_target, model.rho_nom_clamp),)
    return ()


class CachedServiceSampler:
    """Draws S from a frozen kernel at a simulated admission state, with cached length PMFs and
    service specs. ``online`` draws N from the length model first (as ``sample_online_service``,
    same values for the same rng); ``oracle`` draws S at a given realised N (as ``sample_service``).
    A *_rho kernel uses ``rho_target`` (refused when missing); ``pmf_cache`` may be shared between
    samplers of one length model, since the length model never reads rho."""

    def __init__(
        self,
        service: ServiceModel,
        length: LengthModel,
        *,
        rho_target: float | None,
        pmf_cache: dict[tuple[Any, ...], Any] | None = None,
    ) -> None:
        self.service = service
        self.length = length
        self._rho_extra: dict[str, Any] = (
            {"rho_target": rho_target} if _rho_key(service, rho_target) else {}
        )
        self._pmf_cache: dict[tuple[Any, ...], Any] = {} if pmf_cache is None else pmf_cache
        self._spec_cache: dict[tuple[Any, ...], Any] = {}

    def _spec(self, lin: int, tc: str, gm: str, c_adm: int, q_adm: int, n_tok: int) -> Any:
        sp_key = (lin, tc, gm, c_adm, q_adm, n_tok)
        spec = self._spec_cache.get(sp_key)
        if spec is None:
            spec = service_distribution_spec(
                self.service,
                {"input_tokens": lin, "task_class": tc, "generation_mode": gm, **self._rho_extra},
                {"c_adm": c_adm, "q_adm": q_adm},
                n_tok,
            )
            self._spec_cache[sp_key] = spec
        return spec

    def online(self, att: PlannedAttempt, c_adm: int, q_adm: int, rng: random.Random) -> float:
        lin = int(att.input_tokens)
        tc = str(att.task_class)
        gm = str(att.generation_mode)
        m_cap = validate_output_token_count(att.output_max_tokens, cap=True)
        if gm == "FIXED_LENGTH":
            n_draw = m_cap
        else:
            p_key = (lin, tc, gm, c_adm, q_adm, m_cap)
            dist = self._pmf_cache.get(p_key)
            if dist is None:
                dist = pmf(
                    self.length,
                    {"input_tokens": lin, "task_class": tc, "generation_mode": gm},
                    {"c_adm": c_adm, "q_adm": q_adm},
                    m_cap,
                )
                self._pmf_cache[p_key] = dist
            u = rng.random()
            cum = 0.0
            n_draw = m_cap
            for n_tok, prob in enumerate(dist):
                if prob > 0.0:
                    cum += float(prob)
                    if u <= cum:
                        n_draw = n_tok
                        break
        return float(sample_distribution(self._spec(lin, tc, gm, c_adm, q_adm, n_draw), rng))

    def oracle(
        self, att: PlannedAttempt, c_adm: int, q_adm: int, rng: random.Random, n_real: int
    ) -> float:
        n_tok = validate_output_token_count(n_real)
        spec = self._spec(int(att.input_tokens), str(att.task_class), str(att.generation_mode),
                          c_adm, q_adm, n_tok)
        return float(sample_distribution(spec, rng))


def _online_coverage_quantiles(
    model: ServiceModel,
    length_model: LengthModel,
    cache: dict[tuple[Any, ...], tuple[float, float, float, float, float]],
    x: Mapping[str, Any],
    z: Mapping[str, Any],
    m_cap: int,
    rho_target: float | None,
) -> tuple[float, float, float, float, float]:
    """(online mean, q05, q10, q90, q95) of the online mixture at (x, z, M), cached by the x/z/M key
    plus ``_rho_key`` (SELECTION coverage in the report and in its verifier)."""
    key = (
        int(x["input_tokens"]), str(x["task_class"]), str(x["generation_mode"]),
        int(z["c_adm"]), int(z["q_adm"]), int(m_cap), *_rho_key(model, rho_target),
    )
    cached = cache.get(key)
    if cached is None:
        x_d = _x_with_rho(model, x, rho_target)
        om_val, _ = online_service_moments(model, length_model, x_d, z, m_cap)
        cached = (
            float(om_val),
            _online_mixture_quantile(model, length_model, x_d, z, m_cap, 0.05),
            _online_mixture_quantile(model, length_model, x_d, z, m_cap, 0.10),
            _online_mixture_quantile(model, length_model, x_d, z, m_cap, 0.90),
            _online_mixture_quantile(model, length_model, x_d, z, m_cap, 0.95),
        )
        cache[key] = cached
    return cached


def q1_state_kernel(
    service_model: ServiceModel,
    length_model: LengthModel,
    *,
    rho_target: float | None,
) -> Callable[[PlannedAttempt, int, int, random.Random], float]:
    """The Q1-state (M3-online) service kernel of a FINAL scenario: S drawn from the frozen
    kernel and length model at the simulated admission state (c_adm, q_adm).

    A *_rho kernel gets the scenario's planned ``rho_target``; ln rho_nom is then clamped with the
    interval stored on the frozen ServiceModel (reviewer ruling 2026-12-08 Q13 option A, Q14;
    DR-2 R4.4). Any other family gets exactly the x it had before (same draws, same values).
    """
    uses_rho = family_parts(service_model.family)[1]

    def _state_kernel(
        att: PlannedAttempt,
        c_adm_sim: int,
        q_adm_sim: int,
        rng_inst: random.Random,
    ) -> float:
        x_a: dict[str, Any] = {
            "input_tokens": att.input_tokens,
            "task_class": att.task_class,
            "generation_mode": att.generation_mode,
        }
        if uses_rho:
            x_a["rho_target"] = rho_target
        _n_draw, s_draw = sample_online_service(
            service_model,
            length_model,
            x_a,
            {"c_adm": int(c_adm_sim), "q_adm": int(q_adm_sim)},
            att.output_max_tokens,
            rng_inst,
        )
        return float(s_draw)

    return _state_kernel


def _q1_serial_oracle_kernel_prediction(
    scenarios: Sequence[QueueScenario],
    bundles: Sequence[Mapping[str, Any]],
    *,
    service_model: ServiceModel,
    length_model: LengthModel,
    queue_policy: QueuePolicy,
    deadlines_s: Sequence[float],
) -> dict[str, Any]:
    """D-R3: Q1-serial with the oracle kernel, S ~ P(S | x, z, N) at the realised N of each attempt.

    The kernel is the same S0 service model the online Q1-serial uses, at z = {c_adm: 1,
    q_adm: 0}, so the online/oracle difference isolates output-length uncertainty (display record
    §2.3, P1-A01: the oracle's only extra feature is the realised N). An attempt
    without a realised N (no completed record with its request_id, e.g. warm-up or unresolved)
    draws N from the frozen length model as the online sampler does; these are counted per run
    in ``oracle_kernel_fallback_attempts``. Reported only: no label or verdict reads it.
    """
    preds: list[dict[str, Any]] = []
    fallback_by_run: dict[str, int] = {}
    for sc, bundle in zip(scenarios, bundles, strict=True):
        realised_n: dict[str, int] = {}
        for rec in bundle.get("records", ()):
            if not rec.get("completed", True):
                continue
            rid = rec.get("request_id")
            if rid is None or rec.get("output_tokens") is None:
                continue
            realised_n[str(rid)] = validate_output_token_count(rec["output_tokens"])

        warm_atts, meas_atts = _prepare_scenario_attempts(sc, queue_policy)
        fallback_by_run[sc.run_id] = sum(
            1 for att in (*warm_atts, *meas_atts) if att.request_id not in realised_n
        )

        def _oracle_sampler(
            att: PlannedAttempt,
            rng_inst: random.Random,
            _svc: ServiceModel = service_model,
            _len: LengthModel = length_model,
            _n_by_req: Mapping[str, int] = realised_n,
        ) -> float:
            # Plan D Task 3: left without rho_target; S0 is fitted on the base family (fit_s0) and
            # never reads rho_nom.
            x_a = {
                "input_tokens": att.input_tokens,
                "task_class": att.task_class,
                "generation_mode": att.generation_mode,
            }
            z_a = {"c_adm": 1, "q_adm": 0}
            n_real = _n_by_req.get(att.request_id)
            if n_real is None:
                _n_draw, s_draw = sample_online_service(
                    _svc, _len, x_a, z_a, att.output_max_tokens, rng_inst
                )
                return float(s_draw)
            return float(sample_service(_svc, x_a, z_a, n_real, rng_inst))

        pred = dict(
            simulate_scenario_serial(
                sc,
                _oracle_sampler,
                policy=queue_policy,
                deadlines_s=deadlines_s,
                queue_model_name="Q1-serial-oracle",
            ).to_payload()
        )
        pred["oracle_kernel_fallback_attempts"] = fallback_by_run[sc.run_id]
        preds.append(pred)

    out = _average_queue_predictions(preds, [sc.run_id for sc in scenarios])
    out["oracle_kernel_fallback_attempts"] = int(sum(fallback_by_run.values()))
    out["oracle_kernel_fallback_attempts_by_run"] = dict(fallback_by_run)
    out["kernel"] = "ORACLE_REALISED_N_S0_SERVICE_MODEL"
    out["reported_only"] = True
    if out.get("status") == "SIMULATED":
        for qf in (
            "p50_wait_s",
            "p95_wait_s",
            "p99_wait_s",
            "p50_total_s",
            "p95_total_s",
            "p99_total_s",
        ):
            out[f"equal_run_mean_{qf}"] = out.get(qf)
    return out


def _online_crps_keep(bundle: Mapping[str, Any]) -> frozenset[str] | None:
    """D-R5 b3: request ids of the completed records of one FINAL run whose online CRPS is scored
    (at most 500, hash-ranked); None when every completed record is scored."""
    run_id = str(bundle.get("run_id", "default"))
    ids = [
        rec.get("request_id")
        for rec in bundle.get("records", ()) or ()
        if isinstance(rec, Mapping) and rec.get("completed", True)
    ]
    return crps_subsample_request_ids(run_id, ids)


def _prefill_online_crps(
    final_bundles: Sequence[Mapping[str, Any]],
    model: ServiceModel,
    length_model: LengthModel,
    policy: Any,
    cache: dict[tuple[Any, ...], float],
    *,
    implementation: str,
    routines: dict[tuple[Any, ...], str],
) -> None:
    """D-R5 b1: fill an online-CRPS cache with the keys the FINAL loops use, in parallel or from the
    resume store. Values equal score_service_observation(..., length_model=...,
    crps_implementation=implementation).value_s exactly; records the loops would reject are left to
    them. ``routines`` receives the routine id of each filled key (b4 record section 8.4)."""
    from analysis.main.probability_scores import crps_mixture_many

    keys: list[tuple[Any, ...]] = []
    seen: set[tuple[Any, ...]] = set()
    tasks: list[tuple[Any, Any, float]] = []
    mix_cache: dict[tuple[Any, ...], tuple[Any, Any]] = {}
    uses_rho = family_parts(model.family)[1]
    for bundle in final_bundles:
        if not isinstance(bundle, Mapping):
            continue
        keep = _online_crps_keep(bundle)
        # Plan D Task 3: the run's planned load, read as build_queue_scenario reads it (the FINAL
        # loops use scenario.rho_target); only a *_rho kernel reads it.
        rho_target: float | None = None
        if uses_rho:
            rho_raw = bundle.get("rho_target", bundle.get("rho_nominal"))
            rho_target = (
                _require_strict_float(rho_raw, "bundle.rho_target") if rho_raw is not None else None
            )
        rk = _rho_key(model, rho_target)
        for rec in bundle.get("records", ()) or ():
            if not isinstance(rec, Mapping) or not rec.get("completed", True):
                continue
            if keep is not None and rec.get("request_id") not in keep:
                continue
            try:
                s_obs = float(rec["service_s"])
                lin = int(rec["input_tokens"])
                cadm = int(rec["c_adm"])
                qadm = int(rec.get("q_adm", 0))
                cap_m = validate_output_token_count(rec["output_max_tokens"], cap=True)
            except (KeyError, TypeError, ValueError):
                continue
            if not (s_obs > 0.0 and math.isfinite(s_obs)):
                continue
            tc = str(rec.get("task_class", "SYNTHETIC_RETRIEVAL"))
            gmode = str(rec.get("generation_mode", "NATURAL_EOS"))
            key = (lin, normalize_task_class(tc), gmode, cadm, qadm, cap_m, s_obs, *rk)
            if key in cache or key in seen:
                continue
            mk = (lin, normalize_task_class(tc), gmode, cadm, qadm, cap_m, *rk)
            if mk not in mix_cache:
                mix_cache[mk] = online_mixture_components(
                    model, length_model,
                    _x_with_rho(model, {"input_tokens": lin, "task_class": tc, "generation_mode": gmode},
                                rho_target),
                    {"c_adm": cadm, "q_adm": qadm}, cap_m,
                )
            specs, probs = mix_cache[mk]
            seen.add(key)
            keys.append(key)
            tasks.append((tuple(specs), tuple(probs), s_obs))
    results = crps_mixture_many(tasks, policy=policy, for_selection=False, implementation=implementation)
    for key, res in zip(keys, results, strict=True):
        cache[key] = res.value_s
        routines[key] = res.routine_id


def evaluate_final(
    frozen_manifest: ModelManifest,
    final_bundles: Sequence[Mapping[str, Any]],
    *,
    expected_manifest_sha256: str,
    deadlines: Sequence[float] | None = None,
) -> EvaluationReport:
    """Evaluate frozen model on sealed FINAL bundles without mutating model or threshold artifacts."""
    if not isinstance(frozen_manifest, ModelManifest) or not frozen_manifest.frozen:
        raise ManifestIntegrityError("evaluate_final requires a frozen ModelManifest")
    verify_model_manifest(frozen_manifest, expected_manifest_sha256)
    assert frozen_manifest.freeze_context is not None
    assert frozen_manifest.selection_report is not None

    raw_frozen_deadlines = frozen_manifest.freeze_context.evaluation_policy.get("deadlines_s")
    if not isinstance(raw_frozen_deadlines, (list, tuple)) or not raw_frozen_deadlines:
        raise ManifestIntegrityError(
            "frozen evaluation_policy.deadlines_s must be a non-empty sequence"
        )
    frozen_deadlines = tuple(
        _require_strict_float(d, "evaluation_policy.deadlines_s") for d in raw_frozen_deadlines
    )

    if deadlines is not None:
        if isinstance(deadlines, (str, bytes)) or not hasattr(deadlines, "__iter__"):
            raise ManifestIntegrityError("deadlines must be a sequence of floats")
        supplied_deadlines = tuple(_require_strict_float(d, "deadlines") for d in deadlines)
        if supplied_deadlines != frozen_deadlines:
            raise ManifestIntegrityError(
                f"supplied deadlines {supplied_deadlines} do not match frozen evaluation_policy.deadlines_s {frozen_deadlines}"
            )
    effective_deadlines = frozen_deadlines
    crps_policy = frozen_manifest.freeze_context.crps_policy
    # b4 record section 3: FINAL online CRPS uses the routine the freeze used. Routine and fallback
    # counts are reported only under the b4 id, so legacy FINAL reports stay byte-identical.
    crps_impl = frozen_manifest.selection_report.crps_implementation_version
    report_crps_routines = crps_impl == CRPS_IMPLEMENTATION_VERSION_B4

    q_val_status = str(
        frozen_manifest.freeze_context.evaluation_policy.get(
            "queue_validation_status", "PENDING_T9"
        )
    )
    is_t9_queue_frozen = q_val_status == "QUEUE_POLICY_FROZEN_T9"
    if is_t9_queue_frozen:
        queue_policy = QueuePolicy.from_payload(
            frozen_manifest.freeze_context.evaluation_policy["queue_policy"]
        )
        s0_model, _s0_support_set = s0_models_from_identity_payload(
            frozen_manifest.freeze_context.s0_identity
        )
    else:
        queue_policy = QueuePolicy(
            arrival_source="DIAGNOSTIC_REPLAY",
            mc_replications=5,
            base_seed=20261013,
        )
        s0_model = None

    u_val_status = str(
        frozen_manifest.freeze_context.evaluation_policy.get(
            "uncertainty_validation_status", "PENDING_T10"
        )
    )
    is_t10_uncertainty_frozen = u_val_status == "HIERARCHICAL_BOOTSTRAP_T10"
    uncertainty_policy: UncertaintyPolicy | None = (
        UncertaintyPolicy.from_payload(
            frozen_manifest.freeze_context.evaluation_policy["uncertainty_policy"]
        )
        if is_t10_uncertainty_frozen
        else None
    )

    all_services: list[float] = []
    all_waits: list[float] = []
    all_totals: list[float] = []
    oracle_crps_vals: list[float] = []
    online_crps_vals: list[float] = []
    g_onl_by_run: dict[str, list[float]] = {}
    g_elig_by_run: dict[str, int] = {}
    g_any_subsampled = False
    block_means_t: list[float] = []
    total_attempts = 0
    completed_attempts = 0

    oracle_mom_cache: dict[tuple[Any, ...], tuple[float, float]] = {}
    oracle_med_cache: dict[tuple[Any, ...], float] = {}
    online_mom_cache: dict[tuple[Any, ...], tuple[float, float]] = {}
    online_med_cache: dict[tuple[Any, ...], float] = {}
    online_cov_q_cache: dict[tuple[Any, ...], tuple[float, float, float, float]] = {}
    ora_crps_cache: dict[tuple[Any, ...], float] = {}
    onl_crps_cache: dict[tuple[Any, ...], float] = {}
    onl_crps_routine: dict[tuple[Any, ...], str] = {}
    s0_mom_cache: dict[tuple[Any, ...], tuple[float, float]] = {}
    # D-R3 (decision record 2026-11-13, signed option (a)): baseline B0 scored on FINAL beside the
    # winner. Reported quantities only (Figure R2 panel (a)); v3 reports only, so the pre-T10 v2
    # report stays byte-identical.
    b0_model = frozen_manifest.baseline_service_model if is_t10_uncertainty_frozen else None
    b0_ora_crps_cache: dict[tuple[Any, ...], float] = {}
    b0_onl_crps_cache: dict[tuple[Any, ...], float] = {}
    b0_onl_crps_routine: dict[tuple[Any, ...], str] = {}
    if crps_parallel_enabled():
        _prefill_online_crps(final_bundles, frozen_manifest.service_model,
                             frozen_manifest.length_model, crps_policy, onl_crps_cache,
                             implementation=crps_impl, routines=onl_crps_routine)
        if b0_model is not None:
            _prefill_online_crps(final_bundles, b0_model, frozen_manifest.length_model,
                                 crps_policy, b0_onl_crps_cache,
                                 implementation=crps_impl, routines=b0_onl_crps_routine)
    # b4 record section 8.4: online rows per routine, summed over strata, per role.
    routine_totals_winner = {CRPS_ROUTINE_B4: 0, CRPS_ROUTINE_CURRENT: 0, CRPS_ROUTINE_FALLBACK: 0}
    routine_totals_b0 = dict(routine_totals_winner)

    stratum_groups: dict[tuple[Any, ...], list[tuple[Mapping[str, Any], QueueScenario, str, bool, bool]]] = {}
    seen_final_run_ids: set[str] = set()

    for bundle in final_bundles:
        if not isinstance(bundle, Mapping):
            raise ManifestIntegrityError("each FINAL bundle must be a mapping")
        for dl_key in ("Deadlines", "deadlines"):
            if dl_key in bundle and bundle[dl_key] is not None:
                b_dl_raw = bundle[dl_key]
                if isinstance(b_dl_raw, (str, bytes)) or not hasattr(b_dl_raw, "__iter__"):
                    raise ManifestIntegrityError(f"bundle {dl_key} must be a sequence of floats")
                b_dl = tuple(_require_strict_float(d, f"bundle.{dl_key}") for d in b_dl_raw)
                if b_dl != frozen_deadlines:
                    raise ManifestIntegrityError(
                        f"FINAL bundle {dl_key}={b_dl} does not match frozen evaluation_policy.deadlines_s={frozen_deadlines}"
                    )

        if is_t10_uncertainty_frozen:
            b_recs_check = bundle.get("records")
            if not isinstance(b_recs_check, Sequence) or isinstance(b_recs_check, (str, bytes)) or len(b_recs_check) == 0:
                raise ValueError(
                    f"Empty FINAL run bundle for run_id={bundle.get('run_id')!r} (0 records)"
                )

        scenario = build_queue_scenario(bundle, queue_policy=queue_policy)
        model_id_explicit = (
            "model_id" in bundle
            and bundle["model_id"] is not None
            and bool(str(bundle["model_id"]).strip())
        )
        raw_tm = bundle.get("transfer_mode")
        transfer_mode_explicit = raw_tm is not None and bool(str(raw_tm).strip())
        effective_tm = "NOT_APPLICABLE"
        if is_t10_uncertainty_frozen:
            if scenario.run_id in seen_final_run_ids:
                raise ValueError(f"Duplicate run_id {scenario.run_id!r} in FINAL bundles")
            seen_final_run_ids.add(scenario.run_id)
            if scenario.stage in ("E1", "E2", "E3", "E4"):
                if raw_tm is not None and str(raw_tm).strip() != "NOT_APPLICABLE":
                    raise ValueError(
                        f"Invalid transfer_mode={raw_tm!r} for non-E5 stage {scenario.stage!r}; must be omitted or 'NOT_APPLICABLE'"
                    )
                effective_tm = "NOT_APPLICABLE"
            elif scenario.stage == "E5":
                if raw_tm is None:
                    effective_tm = "ZERO_SHOT"
                else:
                    tm_clean = str(raw_tm).strip()
                    if tm_clean not in ("ZERO_SHOT", "CALIBRATED"):
                        raise ValueError(
                            f"Invalid transfer_mode={raw_tm!r} for stage 'E5'; must be 'ZERO_SHOT' or 'CALIBRATED'"
                        )
                    effective_tm = tm_clean
                if effective_tm == "CALIBRATED":
                    sel_prov = (
                        frozen_manifest.freeze_context.selection_provenance
                        if isinstance(frozen_manifest.freeze_context.selection_provenance, Mapping)
                        else {}
                    )
                    if (
                        sel_prov.get("model_id") != "external3b"
                        or sel_prov.get("split_isolation") != "EXTERNAL3B_DEV_ONLY_NO_E5_FINAL"
                    ):
                        raise ManifestIntegrityError(
                            "E5 bundle with transfer_mode='CALIBRATED' requires a frozen manifest with "
                            "selection_provenance.model_id='external3b' and "
                            "selection_provenance.split_isolation='EXTERNAL3B_DEV_ONLY_NO_E5_FINAL'"
                        )
            else:
                effective_tm = str(raw_tm).strip() if raw_tm is not None else "NOT_APPLICABLE"

        # D-R2 (decision record 2026-11-13, signed): the workload is part of the stratum, so MIX1
        # and MIX2 runs at the same nominal load are never pooled. Required for open-loop E3/E4
        # bundles under the T10 policy; ignored by the pre-T10 v2 report (ids unchanged there).
        raw_wl = bundle.get("workload_id")
        workload_id = (
            str(raw_wl).strip()
            if is_t10_uncertainty_frozen and raw_wl is not None and str(raw_wl).strip()
            else None
        )
        if (
            is_t10_uncertainty_frozen
            and scenario.stage in ("E3", "E4")
            and scenario.arrival_mode in ("POISSON_RHO", "PERIODIC_POISSON")
            and workload_id is None
        ):
            raise ManifestIntegrityError(
                f"open-loop FINAL bundle run_id={scenario.run_id!r} has no workload_id (D-R2)"
            )
        s_key: tuple[Any, ...] = (
            (
                scenario.model_id,
                scenario.stage,
                scenario.arrival_mode,
                scenario.generation_mode,
                scenario.rho_target,
                effective_tm,
                workload_id,
            )
            if is_t10_uncertainty_frozen
            else (
                scenario.model_id,
                scenario.stage,
                scenario.arrival_mode,
                scenario.generation_mode,
                scenario.rho_target,
                workload_id,
            )
        )
        stratum_groups.setdefault(s_key, []).append(
            (bundle, scenario, effective_tm, model_id_explicit, transfer_mode_explicit)
        )

        b_totals: list[float] = []
        # Plan D Task 3: the winner's x and cache keys carry the run's planned load (*_rho only).
        rk_win = _rho_key(frozen_manifest.service_model, scenario.rho_target)
        g_keep = _online_crps_keep(bundle)
        g_any_subsampled = g_any_subsampled or g_keep is not None
        g_onl_run = g_onl_by_run.setdefault(scenario.run_id, [])
        for rec in bundle.get("records", ()):
            total_attempts += 1
            if not rec.get("completed", True):
                continue
            completed_attempts += 1
            g_elig_by_run[scenario.run_id] = g_elig_by_run.get(scenario.run_id, 0) + 1
            s_obs = float(rec["service_s"])
            w_obs = float(rec["wait_s"])
            t_obs = float(rec.get("total_s", w_obs + s_obs))
            all_services.append(s_obs)
            all_waits.append(w_obs)
            all_totals.append(t_obs)
            b_totals.append(t_obs)

            lin = int(rec["input_tokens"])
            tc = str(rec.get("task_class", "SYNTHETIC_RETRIEVAL"))
            gmode = str(rec.get("generation_mode", "NATURAL_EOS"))
            cadm = int(rec["c_adm"])
            qadm = int(rec.get("q_adm", 0))
            n_tok = validate_output_token_count(rec["output_tokens"])
            cap_m = validate_output_token_count(rec["output_max_tokens"], cap=True)
            norm_tc = normalize_task_class(tc)

            row_for_scoring = _x_with_rho(
                frozen_manifest.service_model,
                {
                    "input_tokens": lin,
                    "task_class": tc,
                    "generation_mode": gmode,
                    "c_adm": cadm,
                    "q_adm": qadm,
                    "output_tokens": n_tok,
                    "output_max_tokens": cap_m,
                    "service_s": s_obs,
                },
                scenario.rho_target,
            )
            ora_c_key = (lin, norm_tc, gmode, cadm, qadm, n_tok, s_obs, *rk_win)
            if ora_c_key not in ora_crps_cache:
                ora_crps_cache[ora_c_key] = score_service_observation(
                    frozen_manifest.service_model,
                    row_for_scoring,
                    length_model=None,
                    policy=crps_policy,
                ).value_s
            oracle_crps_vals.append(ora_crps_cache[ora_c_key])

            if g_keep is None or rec.get("request_id") in g_keep:
                onl_c_key = (lin, norm_tc, gmode, cadm, qadm, cap_m, s_obs, *rk_win)
                if onl_c_key not in onl_crps_cache:
                    res_onl = score_service_observation(
                        frozen_manifest.service_model,
                        row_for_scoring,
                        length_model=frozen_manifest.length_model,
                        policy=crps_policy,
                        crps_implementation=crps_impl,
                    )
                    onl_crps_cache[onl_c_key] = res_onl.value_s
                    onl_crps_routine[onl_c_key] = res_onl.routine_id
                online_crps_vals.append(onl_crps_cache[onl_c_key])
                g_onl_run.append(onl_crps_cache[onl_c_key])

        for start in range(0, len(b_totals), 100):
            blk = b_totals[start : start + 100]
            if blk:
                block_means_t.append(math.fsum(blk) / len(blk))

    strata_dict: dict[str, dict[str, Any]] = {}
    cell_summaries_list: list[dict[str, Any]] = []
    service_eval_by_stratum: dict[str, dict[str, Any]] = {}
    queue_eval_by_stratum: dict[str, dict[str, Any]] = {}
    point_errors_by_stratum: dict[str, dict[str, Any]] = {}
    t10_stratum_state: dict[str, dict[str, Any]] = {}

    for s_key, group_items in stratum_groups.items():
        if is_t10_uncertainty_frozen:
            model_id, stage, arrival_mode, generation_mode, rho_target, effective_tm, workload_id = s_key
        else:
            model_id, stage, arrival_mode, generation_mode, rho_target, workload_id = s_key
            effective_tm = "NOT_APPLICABLE"
        rho_str = f"rho{rho_target:.2f}" if rho_target is not None else "norho"
        if is_t10_uncertainty_frozen and stage == "E5" and effective_tm == "CALIBRATED":
            stratum_id = f"{model_id}:{stage}:{arrival_mode}:{generation_mode}:{rho_str}:CALIBRATED"
        else:
            stratum_id = f"{model_id}:{stage}:{arrival_mode}:{generation_mode}:{rho_str}"
        if workload_id is not None:
            stratum_id = f"{stratum_id}:{workload_id}"

        all_model_id_explicit = all(bool(item[3]) for item in group_items)
        all_transfer_mode_explicit = all(bool(item[4]) for item in group_items)

        s_obs_list: list[float] = []
        w_obs_list: list[float] = []
        t_obs_list: list[float] = []
        ora_mean_list: list[float] = []
        ora_es2_list: list[float] = []
        ora_med_list: list[float] = []
        onl_mean_list: list[float] = []
        onl_es2_list: list[float] = []
        onl_med_list: list[float] = []
        ora_crps_list: list[float] = []
        onl_crps_list: list[float] = []
        b0_ora_crps_list: list[float] = []
        b0_onl_crps_list: list[float] = []
        s_routines_winner = {CRPS_ROUTINE_B4: 0, CRPS_ROUTINE_CURRENT: 0, CRPS_ROUTINE_FALLBACK: 0}
        s_routines_b0 = dict(s_routines_winner)
        s_onl_by_run: dict[str, list[float]] = {}
        s_b0_onl_by_run: dict[str, list[float]] = {}
        s_elig_by_run: dict[str, int] = {}
        s_any_subsampled = False
        s_total_attempts = 0
        s_completed_attempts = 0
        s_limitations: list[str] = []

        run_t10_by_id: dict[str, _RunT10Data] = {}
        run_blocks_by_id: dict[str, RunBlocks] = {}
        run_svc_bias_pairs: list[tuple[float, int]] = []
        c_adm_pairs_by_level: dict[int, dict[str, list[tuple[float, float]]]] = {}
        diag_lin_acc: dict[int, dict[str, Any]] = {}
        diag_ntok_acc: dict[str, dict[str, Any]] = {}
        diag_tc_acc: dict[str, dict[str, Any]] = {}
        diag_win_acc: dict[int, dict[str, Any]] = {}

        for bundle, _scen, _eff_tm, _mod_exp, _tm_exp in group_items:
            if bundle.get("generator_limited") is True and "GENERATOR_LIMITED_ARRIVALS" not in s_limitations:
                s_limitations.append("GENERATOR_LIMITED_ARRIVALS")

            r_id = _scen.run_id
            # Plan D Task 3: winner and B0 x / cache keys carry the run's planned load (*_rho only).
            rk_win = _rho_key(frozen_manifest.service_model, _scen.rho_target)
            rk_b0 = _rho_key(b0_model, _scen.rho_target) if b0_model is not None else ()
            s_keep = _online_crps_keep(bundle)
            s_any_subsampled = s_any_subsampled or s_keep is not None
            s_onl_run = s_onl_by_run.setdefault(r_id, [])
            s_b0_onl_run = s_b0_onl_by_run.setdefault(r_id, [])
            r_comp_flags: list[bool] = []
            r_s_obs: list[float] = []
            r_onl_mean: list[float] = []
            r_cov80: list[float] = []
            r_cov90: list[float] = []
            r_w_obs: list[float] = []
            r_t_obs: list[float] = []
            r_dl_lo: dict[str, list[float]] = {f"{d_v:.6f}": [] for d_v in effective_deadlines}
            r_dl_hi: dict[str, list[float]] = {f"{d_v:.6f}": [] for d_v in effective_deadlines}
            r_group_keys: list[str | None] = []
            has_any_group_key = False

            raw_recs = list(bundle.get("records", ()))
            if is_t10_uncertainty_frozen:
                seen_att_indices: set[int] = set()
                for rec_i, rec_item in enumerate(raw_recs):
                    if "attempt_index" in rec_item and rec_item["attempt_index"] is not None:
                        raw_ai = rec_item["attempt_index"]
                        if isinstance(raw_ai, bool) or not isinstance(raw_ai, int) or raw_ai < 0:
                            raise ValueError(
                                f"Invalid attempt_index {raw_ai!r} in run_id={r_id!r} record {rec_i}"
                            )
                        if raw_ai in seen_att_indices:
                            raise ValueError(
                                f"Duplicate attempt_index {raw_ai} in run_id={r_id!r}"
                            )
                        seen_att_indices.add(raw_ai)
                ordered_recs = [
                    rec
                    for _idx, rec in sorted(
                        enumerate(raw_recs),
                        key=lambda pair: (
                            int(pair[1].get("attempt_index", pair[0])),
                            float(pair[1].get("arrival_s", 0.0)),
                            str(pair[1].get("request_id", f"idx-{pair[0]}")),
                        ),
                    )
                ]
            else:
                ordered_recs = raw_recs

            for pos_idx, rec in enumerate(ordered_recs):
                s_total_attempts += 1
                gk_val: str | None = None
                if rec.get("group_key") is not None:
                    gk_val = str(rec["group_key"])
                    has_any_group_key = True
                r_group_keys.append(gk_val)

                if not rec.get("completed", True):
                    if is_t10_uncertainty_frozen:
                        r_comp_flags.append(False)
                        r_s_obs.append(0.0)
                        r_onl_mean.append(0.0)
                        r_cov80.append(0.0)
                        r_cov90.append(0.0)
                        r_w_obs.append(float("inf"))
                        r_t_obs.append(float("inf"))
                        for d_v in effective_deadlines:
                            dk = f"{d_v:.6f}"
                            r_dl_lo[dk].append(0.0)
                            r_dl_hi[dk].append(1.0)
                    continue

                s_completed_attempts += 1
                s_elig_by_run[r_id] = s_elig_by_run.get(r_id, 0) + 1
                s_onl_scored = s_keep is None or rec.get("request_id") in s_keep
                s_val = float(rec["service_s"])
                w_val = float(rec["wait_s"])
                t_val = float(rec.get("total_s", w_val + s_val))
                s_obs_list.append(s_val)
                w_obs_list.append(w_val)
                t_obs_list.append(t_val)

                lin = int(rec["input_tokens"])
                tc = str(rec.get("task_class", "SYNTHETIC_RETRIEVAL"))
                gmode = str(rec.get("generation_mode", "NATURAL_EOS"))
                cadm = int(rec["c_adm"])
                qadm = int(rec.get("q_adm", 0))
                n_tok = validate_output_token_count(rec["output_tokens"])
                cap_m = validate_output_token_count(rec["output_max_tokens"], cap=True)
                norm_tc = normalize_task_class(tc)

                x = _x_with_rho(
                    frozen_manifest.service_model,
                    {"input_tokens": lin, "task_class": tc, "generation_mode": gmode},
                    _scen.rho_target,
                )
                z = {"c_adm": cadm, "q_adm": qadm}
                row_base = {
                    "input_tokens": lin,
                    "task_class": tc,
                    "generation_mode": gmode,
                    "c_adm": cadm,
                    "q_adm": qadm,
                    "output_tokens": n_tok,
                    "output_max_tokens": cap_m,
                    "service_s": s_val,
                }
                row_for_scoring = _x_with_rho(frozen_manifest.service_model, row_base, _scen.rho_target)
                ora_c_key = (lin, norm_tc, gmode, cadm, qadm, n_tok, s_val, *rk_win)
                if ora_c_key not in ora_crps_cache:
                    ora_crps_cache[ora_c_key] = score_service_observation(
                        frozen_manifest.service_model,
                        row_for_scoring,
                        length_model=None,
                        policy=crps_policy,
                    ).value_s
                ora_crps_list.append(ora_crps_cache[ora_c_key])

                onl_c_key = (lin, norm_tc, gmode, cadm, qadm, cap_m, s_val, *rk_win)
                if s_onl_scored:
                    if onl_c_key not in onl_crps_cache:
                        res_onl = score_service_observation(
                            frozen_manifest.service_model,
                            row_for_scoring,
                            length_model=frozen_manifest.length_model,
                            policy=crps_policy,
                            crps_implementation=crps_impl,
                        )
                        onl_crps_cache[onl_c_key] = res_onl.value_s
                        onl_crps_routine[onl_c_key] = res_onl.routine_id
                    onl_crps_list.append(onl_crps_cache[onl_c_key])
                    s_routines_winner[onl_crps_routine[onl_c_key]] += 1
                    s_onl_run.append(onl_crps_cache[onl_c_key])

                if b0_model is not None:
                    b0_row = _x_with_rho(b0_model, row_base, _scen.rho_target)
                    b0_ora_key = (lin, norm_tc, gmode, cadm, qadm, n_tok, s_val, *rk_b0)
                    b0_onl_key = (lin, norm_tc, gmode, cadm, qadm, cap_m, s_val, *rk_b0)
                    if b0_ora_key not in b0_ora_crps_cache:
                        b0_ora_crps_cache[b0_ora_key] = score_service_observation(
                            b0_model,
                            b0_row,
                            length_model=None,
                            policy=crps_policy,
                        ).value_s
                    b0_ora_crps_list.append(b0_ora_crps_cache[b0_ora_key])
                    if s_onl_scored:
                        if b0_onl_key not in b0_onl_crps_cache:
                            res_b0_onl = score_service_observation(
                                b0_model,
                                b0_row,
                                length_model=frozen_manifest.length_model,
                                policy=crps_policy,
                                crps_implementation=crps_impl,
                            )
                            b0_onl_crps_cache[b0_onl_key] = res_b0_onl.value_s
                            b0_onl_crps_routine[b0_onl_key] = res_b0_onl.routine_id
                        b0_onl_crps_list.append(b0_onl_crps_cache[b0_onl_key])
                        s_routines_b0[b0_onl_crps_routine[b0_onl_key]] += 1
                        s_b0_onl_run.append(b0_onl_crps_cache[b0_onl_key])

                ora_key = (lin, norm_tc, gmode, cadm, qadm, n_tok, *rk_win)
                if ora_key not in oracle_mom_cache:
                    oracle_mom_cache[ora_key] = service_moments(
                        frozen_manifest.service_model, x, z, n_tok
                    )
                    oracle_med_cache[ora_key] = service_median(
                        frozen_manifest.service_model, x, z, n_tok
                    )
                ora_es, ora_es2 = oracle_mom_cache[ora_key]
                ora_mean_list.append(ora_es)
                ora_es2_list.append(ora_es2)
                ora_med_list.append(oracle_med_cache[ora_key])

                onl_key = (lin, norm_tc, gmode, cadm, qadm, cap_m, *rk_win)
                if onl_key not in online_mom_cache:
                    online_mom_cache[onl_key] = online_service_moments(
                        frozen_manifest.service_model,
                        frozen_manifest.length_model,
                        x,
                        z,
                        cap_m,
                    )
                    online_med_cache[onl_key] = _online_mixture_median(
                        frozen_manifest.service_model,
                        frozen_manifest.length_model,
                        x,
                        z,
                        cap_m,
                    )
                onl_es, onl_es2 = online_mom_cache[onl_key]
                onl_mean_list.append(onl_es)
                onl_es2_list.append(onl_es2)
                onl_med_list.append(online_med_cache[onl_key])

                if is_t10_uncertainty_frozen:
                    if onl_key not in online_cov_q_cache:
                        online_cov_q_cache[onl_key] = (
                            _online_mixture_quantile(
                                frozen_manifest.service_model,
                                frozen_manifest.length_model,
                                x,
                                z,
                                cap_m,
                                0.05,
                            ),
                            _online_mixture_quantile(
                                frozen_manifest.service_model,
                                frozen_manifest.length_model,
                                x,
                                z,
                                cap_m,
                                0.10,
                            ),
                            _online_mixture_quantile(
                                frozen_manifest.service_model,
                                frozen_manifest.length_model,
                                x,
                                z,
                                cap_m,
                                0.90,
                            ),
                            _online_mixture_quantile(
                                frozen_manifest.service_model,
                                frozen_manifest.length_model,
                                x,
                                z,
                                cap_m,
                                0.95,
                            ),
                        )
                    q05, q10, q90, q95 = online_cov_q_cache[onl_key]
                    r_comp_flags.append(True)
                    r_s_obs.append(s_val)
                    r_onl_mean.append(onl_es)
                    r_cov80.append(1.0 if (q10 - 1e-12 <= s_val <= q90 + 1e-12) else 0.0)
                    r_cov90.append(1.0 if (q05 - 1e-12 <= s_val <= q95 + 1e-12) else 0.0)
                    r_w_obs.append(w_val)
                    r_t_obs.append(t_val)
                    for d_v in effective_deadlines:
                        dk = f"{d_v:.6f}"
                        met_flag = 1.0 if t_val <= d_v else 0.0
                        r_dl_lo[dk].append(met_flag)
                        r_dl_hi[dk].append(met_flag)
                    c_adm_pairs_by_level.setdefault(cadm, {}).setdefault(r_id, []).append((s_val, onl_es))

                    # Descriptive non-blocking T11 residual diagnostics along L_in, N, task_class, arrival_order_window (§3.5, D6)
                    if n_tok == 0:
                        ntok_bin = "[0, 32]"
                    elif n_tok <= 32:
                        ntok_bin = "[1, 32]"
                    elif n_tok <= 128:
                        ntok_bin = "[33, 128]"
                    elif n_tok <= 512:
                        ntok_bin = "[129, 512]"
                    else:
                        ntok_bin = ">512"
                    win_idx = pos_idx // 100
                    for acc_map, g_key in (
                        (diag_lin_acc, lin),
                        (diag_ntok_acc, ntok_bin),
                        (diag_tc_acc, norm_tc),
                        (diag_win_acc, win_idx),
                    ):
                        entry_acc = acc_map.get(g_key)
                        if entry_acc is None:
                            entry_acc = {"n": 0, "runs": set(), "obs_sum": 0.0, "pred_sum": 0.0}
                            acc_map[g_key] = entry_acc
                        entry_acc["n"] += 1
                        entry_acc["runs"].add(r_id)
                        entry_acc["obs_sum"] += s_val
                        entry_acc["pred_sum"] += onl_es

            if is_t10_uncertainty_frozen and uncertainty_policy is not None and r_comp_flags:
                g_keys_opt = tuple(r_group_keys) if has_any_group_key else None
                r_data = _RunT10Data(
                    run_id=r_id,
                    completed_flags=r_comp_flags,
                    s_obs_by_idx=r_s_obs,
                    onl_mean_by_idx=r_onl_mean,
                    cov80_by_idx=r_cov80,
                    cov90_by_idx=r_cov90,
                    w_obs_by_idx=r_w_obs,
                    t_obs_by_idx=r_t_obs,
                    dl_lo_by_idx=r_dl_lo,
                    dl_hi_by_idx=r_dl_hi,
                    group_keys=g_keys_opt,
                )
                r_blocks = build_run_blocks(
                    r_id,
                    (model_id, stage, arrival_mode, generation_mode, rho_str),
                    range(len(r_comp_flags)),
                    block_size=uncertainty_policy.primary_block_size,
                    group_keys=g_keys_opt,
                )
                run_t10_by_id[r_id] = r_data
                run_blocks_by_id[r_id] = r_blocks
                if r_data.completed_attempts > 0:
                    obs_r_m = math.fsum(
                        s for s, cf in zip(r_s_obs, r_comp_flags, strict=True) if cf
                    ) / r_data.completed_attempts
                    pred_r_m = math.fsum(
                        p for p, cf in zip(r_onl_mean, r_comp_flags, strict=True) if cf
                    ) / r_data.completed_attempts
                    if obs_r_m > 1e-15:
                        run_svc_bias_pairs.append(((pred_r_m - obs_r_m) / obs_r_m, r_data.completed_attempts))

        sorted_s_obs = sorted(s_obs_list)
        sorted_w_obs = sorted(w_obs_list)
        sorted_t_obs = sorted(t_obs_list)
        obs_mean_s = math.fsum(sorted_s_obs) / max(1, len(sorted_s_obs))
        obs_med_s = _quantile(sorted_s_obs, 0.50)
        obs_es2_s = math.fsum(v * v for v in sorted_s_obs) / max(1, len(sorted_s_obs))
        obs_mean_w = math.fsum(sorted_w_obs) / max(1, len(sorted_w_obs))
        obs_p50_w = _quantile(sorted_w_obs, 0.50)
        obs_p95_w = _quantile(sorted_w_obs, 0.95)
        obs_p99_w = _quantile(sorted_w_obs, 0.99)
        obs_mean_t = math.fsum(sorted_t_obs) / max(1, len(sorted_t_obs))
        obs_p50_t = _quantile(sorted_t_obs, 0.50)
        obs_p95_t = _quantile(sorted_t_obs, 0.95)
        obs_p99_t = _quantile(sorted_t_obs, 0.99)

        ora_pred_mean_s = math.fsum(ora_mean_list) / max(1, len(ora_mean_list))
        ora_pred_es2_s2 = math.fsum(ora_es2_list) / max(1, len(ora_es2_list))
        ora_pred_med_s = math.fsum(ora_med_list) / max(1, len(ora_med_list))
        onl_pred_mean_s = math.fsum(onl_mean_list) / max(1, len(onl_mean_list))
        onl_pred_es2_s2 = math.fsum(onl_es2_list) / max(1, len(onl_es2_list))
        onl_pred_med_s = math.fsum(onl_med_list) / max(1, len(onl_med_list))
        mean_ora_crps = math.fsum(ora_crps_list) / max(1, len(ora_crps_list))
        mean_onl_crps = math.fsum(onl_crps_list) / max(1, len(onl_crps_list))
        if s_any_subsampled:
            # D-R5 b3: weight each run by its completed records, so the value estimates the same
            # pooled mean as the unsubsampled formula above.
            s_onl_by_run = {r: v for r, v in s_onl_by_run.items() if v}
            s_b0_onl_by_run = {r: v for r, v in s_b0_onl_by_run.items() if v}
            mean_onl_crps = crps_subsample_mean(s_onl_by_run, s_elig_by_run)

        service_eval_entry: dict[str, Any] = {
            "diagnostic_scope": "ADMISSION_CONDITIONED_DIAGNOSTIC",
            "completed_attempts": s_completed_attempts,
            "observed_mean_s": obs_mean_s,
            "observed_mean_service_s": obs_mean_s,
            "observed_median_s": obs_med_s,
            "observed_median_service_s": obs_med_s,
            "observed_second_moment_s2": obs_es2_s,
            "oracle_predicted_mean_s": ora_pred_mean_s,
            "oracle_predicted_second_moment_s2": ora_pred_es2_s2,
            "oracle_predicted_median_s": ora_pred_med_s,
            "online_predicted_mean_s": onl_pred_mean_s,
            "predicted_mean_service_s": onl_pred_mean_s,
            "online_predicted_second_moment_s2": onl_pred_es2_s2,
            "online_predicted_median_s": onl_pred_med_s,
            "predicted_median_service_s": onl_pred_med_s,
            "mean_oracle_crps_s": mean_ora_crps,
            "mean_online_crps_s": mean_onl_crps,
            "point_error_online_mean_s": _point_error(onl_pred_mean_s, obs_mean_s),
            "point_error_oracle_mean_s": _point_error(ora_pred_mean_s, obs_mean_s),
        }
        if is_t10_uncertainty_frozen:
            # D-R3: B0 CRPS on the same completed records, same CrpsPolicy; reported only.
            service_eval_entry["b0_status"] = "FROZEN" if b0_model is not None else "NOT_FROZEN"
            service_eval_entry["mean_b0_oracle_crps_s"] = (
                math.fsum(b0_ora_crps_list) / len(b0_ora_crps_list)
                if b0_model is not None and b0_ora_crps_list
                else None
            )
            service_eval_entry["mean_b0_online_crps_s"] = (
                math.fsum(b0_onl_crps_list) / len(b0_onl_crps_list)
                if b0_model is not None and b0_onl_crps_list
                else None
            )
            if s_any_subsampled and b0_model is not None and b0_onl_crps_list:
                service_eval_entry["mean_b0_online_crps_s"] = crps_subsample_mean(
                    s_b0_onl_by_run, s_elig_by_run
                )
                service_eval_entry["b0_online_crps_subsample"] = crps_subsample_block(
                    s_b0_onl_by_run, s_elig_by_run, s_elig_by_run, label="final|b0"
                )
        if report_crps_routines:
            # b4 record section 8.4: online rows per routine for this stratum; b4 id only.
            service_eval_entry["online_crps_routine_counts"] = {
                "winner": {"family": frozen_manifest.winning_family, **s_routines_winner},
                "b0": (
                    {"family": b0_model.family, **s_routines_b0} if b0_model is not None else None
                ),
            }
            for rid, n_rows in s_routines_winner.items():
                routine_totals_winner[rid] += n_rows
            for rid, n_rows in s_routines_b0.items():
                routine_totals_b0[rid] += n_rows
        if s_any_subsampled:
            # Present only when a run of this stratum was subsampled; earlier reports are unchanged.
            service_eval_entry["online_crps_subsample"] = crps_subsample_block(
                s_onl_by_run, s_elig_by_run, s_elig_by_run, label="final|winner"
            )

        s_unresolved = s_total_attempts - s_completed_attempts
        dl_bounds: dict[str, dict[str, float]] = {}
        for d_val in effective_deadlines:
            met = sum(1 for tv in sorted_t_obs if tv <= d_val)
            dl_bounds[f"{d_val:.6f}"] = {
                "lower": float(met / max(1, s_total_attempts)),
                "upper": float((met + s_unresolved) / max(1, s_total_attempts)),
            }

        q2_dict: dict[str, Any] = {
            "queue_model": "Q2",
            "status": "EMPIRICAL_MEASUREMENT",
            "label": "Q2_MEASURED",
            "total_attempts": s_total_attempts,
            "completed_attempts": s_completed_attempts,
            "unresolved_attempts": s_unresolved,
            "mean_wait_s": obs_mean_w,
            "p50_wait_s": obs_p50_w,
            "p95_wait_s": obs_p95_w,
            "p99_wait_s": obs_p99_w,
            "mean_total_s": obs_mean_t,
            "p50_total_s": obs_p50_t,
            "p95_total_s": obs_p95_t,
            "p99_total_s": obs_p99_t,
            "deadline_bounds": dl_bounds,
        }

        if is_t10_uncertainty_frozen and run_t10_by_id:
            sorted_rids = sorted(run_t10_by_id.keys())
            runs_map_local = {rid: run_blocks_by_id[rid] for rid in sorted_rids}
            full_draws_by_rid = {
                rid: expand((rid, tuple(range(len(run_blocks_by_id[rid].blocks)))), runs_map_local)
                for rid in sorted_rids
            }

            def _eq_run_avg(vals: Sequence[float | None]) -> float | None:
                if not vals or any(v is None for v in vals):
                    return None
                return float(math.fsum(float(v) for v in vals if v is not None) / len(vals))

            cov80_runs = [run_t10_by_id[rid].draw_mean(full_draws_by_rid[rid], "cov80") for rid in sorted_rids]
            cov90_runs = [run_t10_by_id[rid].draw_mean(full_draws_by_rid[rid], "cov90") for rid in sorted_rids]
            service_eval_entry["equal_run_mean_coverage_80"] = _eq_run_avg(cov80_runs)
            service_eval_entry["equal_run_mean_coverage_90"] = _eq_run_avg(cov90_runs)

            w_quants_runs = [run_t10_by_id[rid].draw_quantiles(full_draws_by_rid[rid], "w") for rid in sorted_rids]
            t_quants_runs = [run_t10_by_id[rid].draw_quantiles(full_draws_by_rid[rid], "t") for rid in sorted_rids]
            q2_dict["equal_run_mean_p50_wait_s"] = _eq_run_avg([q[0] for q in w_quants_runs])
            q2_dict["equal_run_mean_p95_wait_s"] = _eq_run_avg([q[1] for q in w_quants_runs])
            q2_dict["equal_run_mean_p99_wait_s"] = _eq_run_avg([q[2] for q in w_quants_runs])
            q2_dict["equal_run_mean_p50_total_s"] = _eq_run_avg([q[0] for q in t_quants_runs])
            q2_dict["equal_run_mean_p95_total_s"] = _eq_run_avg([q[1] for q in t_quants_runs])
            q2_dict["equal_run_mean_p99_total_s"] = _eq_run_avg([q[2] for q in t_quants_runs])

        q0_by_run: dict[str, dict[str, Any]] = {}
        q1_ser_by_run: dict[str, dict[str, Any]] = {}
        q1_ser_oracle_dict: dict[str, Any] | None = None
        q1_st_by_run: dict[str, dict[str, Any]] = {}

        # Queue ladder: strictly driven by QueueScenario (planned schedule + S0 / service+length models), NEVER by FINAL outcomes
        if not is_t9_queue_frozen:
            q0_dict = _unsupported_queue_ladder_entry(
                "Q0",
                "UNSUPPORTED_QUEUE_POLICY_PENDING",
                "queue_validation_status is PENDING_T9",
            )
            q1_ser_dict = _unsupported_queue_ladder_entry(
                "Q1-serial",
                "UNSUPPORTED_QUEUE_POLICY_PENDING",
                "queue_validation_status is PENDING_T9",
            )
            q1_st_dict = _unsupported_queue_ladder_entry(
                "Q1-state",
                "UNSUPPORTED_QUEUE_POLICY_PENDING",
                "queue_validation_status is PENDING_T9",
            )
        elif arrival_mode in ("SEQUENTIAL", "CONCURRENCY_CAP", "CLOSED_LOOP") or stage in ("E1", "E2"):
            q0_dict = _unsupported_queue_ladder_entry(
                "Q0",
                "NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL",
                f"Q0 is not applicable to {arrival_mode} (stage={stage})",
            )
            q1_ser_dict = _unsupported_queue_ladder_entry(
                "Q1-serial",
                "NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL",
                f"Q1-serial is not applicable to {arrival_mode} (stage={stage})",
            )
            q1_st_dict = _unsupported_queue_ladder_entry(
                "Q1-state",
                "NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL",
                f"Q1-state is not applicable to {arrival_mode} (stage={stage})",
            )
        else:
            scenarios = [item[1] for item in group_items]
            # Check S0 support across all planned attempts in the stratum scenarios
            missing_s0_marks: list[tuple[str, int, int, str]] = []
            if s0_model is not None:
                for sc in scenarios:
                    all_planned = (
                        sc.warmup_attempts + sc.measurement_attempts
                        if queue_policy.initial_condition == "FROZEN_WARMUP_PREFIX_MIN"
                        else sc.measurement_attempts
                    )
                    for att in all_planned:
                        if not is_s0_mark_supported(
                            frozen_manifest.freeze_context.s0_identity,
                            generation_mode=att.generation_mode,
                            input_tokens=att.input_tokens,
                            output_max_tokens=att.output_max_tokens,
                            task_class=att.task_class,
                        ):
                            mk = (
                                att.generation_mode,
                                att.input_tokens,
                                att.output_max_tokens,
                                normalize_task_class(att.task_class),
                            )
                            if mk not in missing_s0_marks:
                                missing_s0_marks.append(mk)

            # Gap 8B (option 8B-1): a stratum whose runs lack verified drain evidence is not an
            # empty-start reference; no Q0/Q1 number is produced for it.
            ic_blocks: list[str] = []
            for sc in scenarios:
                ic_ok, ic_reason = initial_condition_support(sc)
                if not ic_ok:
                    ic_blocks.append(str(ic_reason))
            ic_reason_text = "; ".join(ic_blocks)

            lam_vals = [sc.planned_rate_rps for sc in scenarios if sc.planned_rate_rps is not None]
            lam_rps = float(math.fsum(lam_vals) / len(lam_vals)) if lam_vals else 0.0

            if s0_model is None:
                q0_dict = dict(
                    q0_mg1(
                        lam_rps,
                        None,
                        None,
                        arrival_mode=arrival_mode,
                        s0_supported=False,
                        s0_reason=str(
                            frozen_manifest.freeze_context.s0_identity.get("reason", "UNSUPPORTED_S0")
                        ),
                    ).to_payload()
                )
            elif missing_s0_marks:
                q0_dict = _unsupported_queue_ladder_entry(
                    "Q0",
                    "UNSUPPORTED_S0_SUPPORT",
                    f"{len(missing_s0_marks)} planned mark(s) outside S0 support set",
                    missing_marks=missing_s0_marks,
                )
            elif ic_blocks:
                q0_dict = _unsupported_queue_ladder_entry(
                    "Q0", "UNSUPPORTED_INITIAL_CONDITION", ic_reason_text
                )
            else:
                s0_es_vals: list[float] = []
                s0_es2_vals: list[float] = []
                z_s0 = {"c_adm": 1, "q_adm": 0}
                # Plan D Task 3: S0 is fitted on the base family (fit_s0) and never reads rho_nom,
                # so its x and cache key carry no rho_target.
                for sc in scenarios:
                    sc_es_vals: list[float] = []
                    sc_es2_vals: list[float] = []
                    for att in sc.measurement_attempts:
                        s0_key = (
                            att.input_tokens,
                            normalize_task_class(att.task_class),
                            att.generation_mode,
                            att.output_max_tokens,
                        )
                        if s0_key not in s0_mom_cache:
                            x_att = {
                                "input_tokens": att.input_tokens,
                                "task_class": att.task_class,
                                "generation_mode": att.generation_mode,
                            }
                            s0_mom_cache[s0_key] = online_service_moments(
                                s0_model,
                                frozen_manifest.length_model,
                                x_att,
                                z_s0,
                                att.output_max_tokens,
                            )
                        es_a, es2_a = s0_mom_cache[s0_key]
                        s0_es_vals.append(es_a)
                        s0_es2_vals.append(es2_a)
                        sc_es_vals.append(es_a)
                        sc_es2_vals.append(es2_a)
                    sc_lam = float(sc.planned_rate_rps) if sc.planned_rate_rps is not None else lam_rps
                    sc_es0 = math.fsum(sc_es_vals) / max(1, len(sc_es_vals))
                    sc_es2_0 = math.fsum(sc_es2_vals) / max(1, len(sc_es2_vals))
                    q0_by_run[sc.run_id] = dict(
                        q0_mg1(
                            sc_lam,
                            sc_es0,
                            sc_es2_0,
                            arrival_mode=arrival_mode,
                            s0_supported=True,
                        ).to_payload()
                    )
                mean_es0 = math.fsum(s0_es_vals) / max(1, len(s0_es_vals))
                mean_es2_0 = math.fsum(s0_es2_vals) / max(1, len(s0_es2_vals))
                q0_dict = dict(
                    q0_mg1(
                        lam_rps,
                        mean_es0,
                        mean_es2_0,
                        arrival_mode=arrival_mode,
                        s0_supported=True,
                    ).to_payload()
                )

            if s0_model is None:
                q1_ser_dict = _unsupported_queue_ladder_entry(
                    "Q1-serial",
                    "UNSUPPORTED_S0",
                    str(frozen_manifest.freeze_context.s0_identity.get("reason", "UNSUPPORTED_S0")),
                )
            elif missing_s0_marks:
                q1_ser_dict = _unsupported_queue_ladder_entry(
                    "Q1-serial",
                    "UNSUPPORTED_S0_SUPPORT",
                    f"{len(missing_s0_marks)} planned mark(s) outside S0 support set",
                    missing_marks=missing_s0_marks,
                )
            elif ic_blocks:
                q1_ser_dict = _unsupported_queue_ladder_entry(
                    "Q1-serial", "UNSUPPORTED_INITIAL_CONDITION", ic_reason_text
                )
            else:
                def _s0_sampler(
                    att: PlannedAttempt,
                    rng_inst: random.Random,
                    _s0=s0_model,
                    _len=frozen_manifest.length_model,
                ) -> float:
                    # Plan D Task 3: no rho_target; S0 is a base-family kernel (fit_s0).
                    x_a = {
                        "input_tokens": att.input_tokens,
                        "task_class": att.task_class,
                        "generation_mode": att.generation_mode,
                    }
                    _n_draw, s_draw = sample_online_service(
                        _s0,
                        _len,
                        x_a,
                        {"c_adm": 1, "q_adm": 0},
                        att.output_max_tokens,
                        rng_inst,
                    )
                    return float(s_draw)

                q1_ser_runs = [
                    dict(
                        simulate_scenario_serial(
                            sc,
                            _s0_sampler,
                            policy=queue_policy,
                            deadlines_s=effective_deadlines,
                        ).to_payload()
                    )
                    for sc in scenarios
                ]
                for sc, r_pred in zip(scenarios, q1_ser_runs, strict=True):
                    q1_ser_by_run[sc.run_id] = r_pred
                q1_ser_dict = _average_queue_predictions(
                    q1_ser_runs, [sc.run_id for sc in scenarios]
                )
                if is_t10_uncertainty_frozen:
                    q1_ser_oracle_dict = _q1_serial_oracle_kernel_prediction(
                        scenarios,
                        [item[0] for item in group_items],
                        service_model=s0_model,
                        length_model=frozen_manifest.length_model,
                        queue_policy=queue_policy,
                        deadlines_s=effective_deadlines,
                    )
                if is_t10_uncertainty_frozen and q1_ser_dict.get("status") == "SIMULATED":
                    for qf in (
                        "p50_wait_s",
                        "p95_wait_s",
                        "p99_wait_s",
                        "p50_total_s",
                        "p95_total_s",
                        "p99_total_s",
                    ):
                        q1_ser_dict[f"equal_run_mean_{qf}"] = q1_ser_dict.get(qf)

            q1_st_runs: list[dict[str, Any]] = []
            for sc in scenarios:
                if ic_blocks:
                    q1_st_runs.append(
                        _unsupported_queue_ladder_entry(
                            "Q1-state", "UNSUPPORTED_INITIAL_CONDITION", ic_reason_text
                        )
                    )
                    continue
                try:
                    q1_st_runs.append(
                        dict(
                            simulate_scenario_state(
                                sc,
                                q1_state_kernel(
                                    frozen_manifest.service_model,
                                    frozen_manifest.length_model,
                                    rho_target=sc.rho_target,
                                ),
                                policy=queue_policy,
                                deadlines_s=effective_deadlines,
                                kernel_uses_q_adm=bool(frozen_manifest.service_model.uses_q_adm),
                            ).to_payload()
                        )
                    )
                except UnsupportedStateError as exc:
                    q1_st_runs.append(
                        _unsupported_queue_ladder_entry(
                            "Q1-state",
                            "UNSUPPORTED_STATE_OUT_OF_SUPPORT",
                            str(exc),
                        )
                    )
            for sc, r_pred in zip(scenarios, q1_st_runs, strict=True):
                q1_st_by_run[sc.run_id] = r_pred
            q1_st_dict = _average_queue_predictions(q1_st_runs, [sc.run_id for sc in scenarios])
            if is_t10_uncertainty_frozen and q1_st_dict.get("status") == "SIMULATED":
                for qf in (
                    "p50_wait_s",
                    "p95_wait_s",
                    "p99_wait_s",
                    "p50_total_s",
                    "p95_total_s",
                    "p99_total_s",
                ):
                    q1_st_dict[f"equal_run_mean_{qf}"] = q1_st_dict.get(qf)

        point_err_entry: dict[str, Any] = {
            "service_mean": _point_error_detail(onl_pred_mean_s, obs_mean_s),
            "q0_mean_wait": (
                _point_error_detail(float(q0_dict["mean_wait_s"]), obs_mean_w)
                if q0_dict.get("mean_wait_s") is not None
                else None
            ),
            "q0_mean_total": (
                _point_error_detail(float(q0_dict["mean_total_s"]), obs_mean_t)
                if q0_dict.get("mean_total_s") is not None
                else None
            ),
            "q1_serial_mean_wait": (
                _point_error_detail(float(q1_ser_dict["mean_wait_s"]), obs_mean_w)
                if q1_ser_dict.get("mean_wait_s") is not None
                else None
            ),
            "q1_serial_mean_total": (
                _point_error_detail(float(q1_ser_dict["mean_total_s"]), obs_mean_t)
                if q1_ser_dict.get("mean_total_s") is not None
                else None
            ),
            "q1_serial_p99_total": (
                _point_error_detail(float(q1_ser_dict["p99_total_s"]), obs_p99_t)
                if q1_ser_dict.get("p99_total_s") is not None
                else None
            ),
            "q1_state_mean_wait": (
                _point_error_detail(float(q1_st_dict["mean_wait_s"]), obs_mean_w)
                if q1_st_dict.get("mean_wait_s") is not None
                else None
            ),
            "q1_state_p99_total": (
                _point_error_detail(float(q1_st_dict["p99_total_s"]), obs_p99_t)
                if q1_st_dict.get("p99_total_s") is not None
                else None
            ),
        }

        queue_ladder = {
            "Q0": q0_dict,
            "Q1-serial": q1_ser_dict,
            "Q1-state": q1_st_dict,
            "Q2": q2_dict,
        }
        if is_t10_uncertainty_frozen:
            # D-R3: Q1-serial with the oracle kernel (Figure R2 panel (b)); reported only. Where
            # Q1-serial is not simulated, the oracle variant carries the same status and reason.
            if q1_ser_oracle_dict is None:
                q1_ser_oracle_dict = _unsupported_queue_ladder_entry(
                    "Q1-serial-oracle",
                    str(q1_ser_dict.get("status")),
                    str(q1_ser_dict.get("reason") or "Q1-serial was not simulated"),
                )
            queue_ladder["Q1-serial-oracle"] = q1_ser_oracle_dict

        stratum_key_dict: dict[str, Any] = {
            "model_id": model_id,
            "stage": stage,
            "arrival_mode": arrival_mode,
            "generation_mode": generation_mode,
            "rho_target": rho_target,
        }
        if workload_id is not None:
            stratum_key_dict["workload_id"] = workload_id
        if is_t10_uncertainty_frozen:
            stratum_key_dict["transfer_mode"] = effective_tm
            stratum_key_dict["model_id_explicit"] = all_model_id_explicit
            stratum_key_dict["transfer_mode_explicit"] = all_transfer_mode_explicit

        stratum_entry: dict[str, Any] = {
            "stratum_id": stratum_id,
            "stratum_key": stratum_key_dict,
            "run_ids": [item[1].run_id for item in group_items],
            "limitations": s_limitations,
            "service_evaluation": service_eval_entry,
            "queue_ladder": queue_ladder,
            "point_errors": point_err_entry,
        }
        if is_t10_uncertainty_frozen:
            def _finalize_diag_axis(
                acc_dict: Mapping[Any, Mapping[str, Any]],
                ordered_keys: Sequence[Any],
                label_fn: Callable[[Any], str],
            ) -> list[dict[str, Any]]:
                out_groups: list[dict[str, Any]] = []
                for k_item in ordered_keys:
                    if k_item not in acc_dict:
                        continue
                    g_acc = acc_dict[k_item]
                    n_c = int(g_acc["n"])
                    if n_c <= 0:
                        continue
                    obs_m = float(g_acc["obs_sum"]) / n_c
                    pred_m = float(g_acc["pred_sum"]) / n_c
                    rel_res = (pred_m - obs_m) / obs_m if obs_m > 1e-15 else None
                    out_groups.append(
                        {
                            "group_label": label_fn(k_item),
                            "n_completed_requests": n_c,
                            "n_runs_present": len(g_acc["runs"]),
                            "observed_mean_service_s": obs_m,
                            "online_predicted_mean_service_s": pred_m,
                            "mean_relative_service_residual": rel_res,
                        }
                    )
                return out_groups

            stratum_entry["residual_diagnostics"] = {
                "diagnostic_only": True,
                "axes": {
                    "input_tokens": _finalize_diag_axis(
                        diag_lin_acc,
                        sorted(diag_lin_acc.keys()),
                        lambda k: str(int(k)),
                    ),
                    "output_tokens": _finalize_diag_axis(
                        diag_ntok_acc,
                        ("[0, 32]", "[1, 32]", "[33, 128]", "[129, 512]", ">512"),
                        str,
                    ),
                    "task_class": _finalize_diag_axis(
                        diag_tc_acc,
                        sorted(diag_tc_acc.keys()),
                        str,
                    ),
                    "arrival_order_window": _finalize_diag_axis(
                        diag_win_acc,
                        sorted(diag_win_acc.keys()),
                        lambda k: f"window_{int(k):03d}",
                    ),
                },
            }

        strata_dict[stratum_id] = stratum_entry
        cell_summaries_list.append(stratum_entry)
        service_eval_by_stratum[stratum_id] = service_eval_entry
        queue_eval_by_stratum[stratum_id] = queue_ladder
        point_errors_by_stratum[stratum_id] = point_err_entry

        if is_t10_uncertainty_frozen:
            t10_stratum_state[stratum_id] = {
                "s_key": (model_id, stage, arrival_mode, generation_mode, rho_target, workload_id),
                "run_t10_by_id": run_t10_by_id,
                "run_blocks_by_id": run_blocks_by_id,
                "run_svc_bias_pairs": run_svc_bias_pairs,
                "c_adm_pairs_by_level": c_adm_pairs_by_level,
                "q0_by_run": q0_by_run,
                "q1_ser_by_run": q1_ser_by_run,
                "q1_st_by_run": q1_st_by_run,
            }

    if is_t10_uncertainty_frozen and uncertainty_policy is not None:
        ref_cutoff_s = float(uncertainty_policy.near_zero["reference_cutoff_s"])
        # Evaluate D9 residual pattern rule across adjacent rho strata per queue model (Q0, Q1-serial, Q1-state)
        rho_groups: dict[tuple[Any, ...], list[tuple[float, str]]] = {}
        for sid, st_data in t10_stratum_state.items():
            m_id, stg, arr_m, gen_m, rho_t, wl_id = st_data["s_key"]
            if rho_t is not None:
                # adjacency along rho only within one workload (D-R2)
                rho_groups.setdefault((m_id, stg, arr_m, gen_m, wl_id), []).append((float(rho_t), sid))

        queue_model_specs: tuple[tuple[str, str, str], ...] = (
            ("Q0", "q0_by_run", "STATIONARY_MEAN"),
            ("Q1-serial", "q1_ser_by_run", "SIMULATED"),
            ("Q1-state", "q1_st_by_run", "SIMULATED"),
        )
        rho_flagged_by_model_and_sid: dict[str, dict[str, list[dict[str, Any]]]] = {
            qm: {sid: [] for sid in t10_stratum_state} for qm, _rk, _st in queue_model_specs
        }

        def _extract_queue_rep_biases(
            st_state_d: Mapping[str, Any],
            run_map_key: str,
            expected_status: str,
            pred_field: str,
            obs_kind: str,
            _cutoff_s: float = ref_cutoff_s,
        ) -> list[tuple[float, int]]:
            rt_map: Mapping[str, _RunT10Data] = st_state_d["run_t10_by_id"]
            pred_by_run_d: Mapping[str, Mapping[str, Any]] = st_state_d[run_map_key]
            out_pairs: list[tuple[float, int]] = []
            for rid in sorted(rt_map.keys()):
                r_dat = rt_map[rid]
                n_c = r_dat.completed_attempts
                r_p = pred_by_run_d.get(rid)
                if (
                    n_c <= 0
                    or r_p is None
                    or r_p.get("status") != expected_status
                    or r_p.get(pred_field) is None
                ):
                    continue
                src_arr = r_dat.w_obs_by_idx if obs_kind == "w" else r_dat.t_obs_by_idx
                obs_m = math.fsum(
                    val for val, cf in zip(src_arr, r_dat.completed_flags, strict=True) if cf
                ) / n_c
                if obs_m >= _cutoff_s:
                    pred_m = float(r_p[pred_field])
                    out_pairs.append(((pred_m - obs_m) / obs_m, n_c))
            return out_pairs

        for rho_items in rho_groups.values():
            if len(rho_items) < 2:
                continue
            rho_items.sort(key=lambda pair: pair[0])
            for qm_name, run_map_key, exp_status in queue_model_specs:
                for pred_f, obs_k in (("mean_wait_s", "w"), ("mean_total_s", "t")):
                    ordered_rho_entries = [
                        (
                            sid,
                            _extract_queue_rep_biases(
                                t10_stratum_state[sid],
                                run_map_key,
                                exp_status,
                                pred_f,
                                obs_k,
                            ),
                        )
                        for _r, sid in rho_items
                    ]
                    rho_res = evaluate_residual_pattern_rule(
                        ordered_rho_entries, policy=uncertainty_policy
                    )
                    for pair_info in rho_res["adjacent_biased_strata"]:
                        tagged_pair = {**pair_info, "model": qm_name, "metric": pred_f}
                        a_sid = str(pair_info["first_stratum"])
                        b_sid = str(pair_info["second_stratum"])
                        rho_flagged_by_model_and_sid[qm_name][a_sid].append(tagged_pair)
                        rho_flagged_by_model_and_sid[qm_name][b_sid].append(tagged_pair)

        def _normalize_unsupported_adequacy_label(status_str: str) -> str:
            if status_str == "UNSUPPORTED_INITIAL_CONDITION":
                return status_str
            if status_str in ("UNSUPPORTED_S0", "UNSUPPORTED_S0_SUPPORT"):
                return "UNSUPPORTED_S0"
            if status_str in ("UNSUPPORTED_STATE_CONTRACT", "UNSUPPORTED_STATE_OUT_OF_SUPPORT"):
                return "UNSUPPORTED_STATE_CONTRACT"
            if status_str == "NOT_APPLICABLE" or status_str.startswith("NOT_APPLICABLE_"):
                return status_str
            return "INCONCLUSIVE"

        tail_cell_set = set(uncertainty_policy.tail["tail_cells"])
        for sid, st_entry in strata_dict.items():
            st_state = t10_stratum_state[sid]
            m_id, stg, arr_m, gen_m, rho_t, _wl_id = st_state["s_key"]
            run_t10_map: dict[str, _RunT10Data] = st_state["run_t10_by_id"]
            run_blocks_map: dict[str, RunBlocks] = st_state["run_blocks_by_id"]
            sorted_run_blocks = tuple(run_blocks_map[rid] for rid in sorted(run_blocks_map.keys()))
            comp_by_run = {rid: r_dat.completed_attempts for rid, r_dat in run_t10_map.items()}
            unres_by_run = {rid: r_dat.unresolved_attempts for rid, r_dat in run_t10_map.items()}

            # Within-stratum C_adm residual rule (service model)
            cadm_levels_map: dict[int, dict[str, list[tuple[float, float]]]] = st_state["c_adm_pairs_by_level"]
            ordered_cadm_entries: list[tuple[str, list[tuple[float, int]]]] = []
            for c_lvl in sorted(cadm_levels_map.keys()):
                rep_biases: list[tuple[float, int]] = []
                for rid in sorted(cadm_levels_map[c_lvl].keys()):
                    pairs = cadm_levels_map[c_lvl][rid]
                    if pairs:
                        obs_c = math.fsum(p[0] for p in pairs) / len(pairs)
                        pred_c = math.fsum(p[1] for p in pairs) / len(pairs)
                        if obs_c >= ref_cutoff_s:
                            rep_biases.append(((pred_c - obs_c) / obs_c, len(pairs)))
                ordered_cadm_entries.append((f"c_adm={c_lvl}", rep_biases))
            cadm_res = evaluate_residual_pattern_rule(ordered_cadm_entries, policy=uncertainty_policy)
            svc_res_flagged = bool(cadm_res["flagged"])

            by_model_res: dict[str, dict[str, Any]] = {
                "service": {
                    "flagged": svc_res_flagged,
                    "flags": ["STRUCTURED_RESIDUAL_PATTERN"] if svc_res_flagged else [],
                    "c_adm_axis_adjacent_levels": cadm_res["adjacent_biased_strata"],
                }
            }
            all_rho_pairs: list[dict[str, Any]] = []
            for qm_name, _rk, _st in queue_model_specs:
                qm_pairs = rho_flagged_by_model_and_sid[qm_name].get(sid, [])
                qm_flagged = bool(qm_pairs)
                by_model_res[qm_name] = {
                    "flagged": qm_flagged,
                    "flags": ["STRUCTURED_RESIDUAL_PATTERN"] if qm_flagged else [],
                    "rho_axis_adjacent_strata": qm_pairs,
                }
                all_rho_pairs.extend(qm_pairs)

            is_res_flagged = any(bm["flagged"] for bm in by_model_res.values())
            res_flags = ["STRUCTURED_RESIDUAL_PATTERN"] if is_res_flagged else []
            residual_pattern_dict = {
                "flagged": is_res_flagged,
                "flags": res_flags,
                "rho_axis_adjacent_strata": all_rho_pairs,
                "c_adm_axis_adjacent_levels": cadm_res["adjacent_biased_strata"],
                "by_model": by_model_res,
            }

            is_tail_cell = False
            for tc_raw in tail_cell_set:
                tc = str(tc_raw).strip()
                if ":" in tc:
                    tc_stg, tc_rho_str = tc.split(":", 1)
                    if tc_stg == stg and rho_t is not None:
                        try:
                            tc_rho = float(tc_rho_str)
                        except ValueError:
                            continue
                        if abs(float(rho_t) - tc_rho) <= 1e-9:
                            is_tail_cell = True
                            break
                elif tc == stg or tc == f"{stg}_{arr_m}":
                    is_tail_cell = True
                    break

            cell_seed = derive_bootstrap_seed(
                uncertainty_policy.base_seed, sid, f"b={uncertainty_policy.primary_block_size}"
            )

            def _make_obs_mean_fn(
                field_kind: str, _rt_map: Mapping[str, _RunT10Data] = run_t10_map
            ) -> Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None]:
                def _fn(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
                    if not draws:
                        return None
                    vals: list[float] = []
                    for r_id, idxs in draws:
                        v = _rt_map[r_id].draw_mean(idxs, field_kind)
                        if v is None:
                            return None
                        vals.append(v)
                    return sum(vals) / len(vals)

                return _fn

            def _make_obs_quantile_fn(
                series_kind: str, q_pos: int, _rt_map: Mapping[str, _RunT10Data] = run_t10_map
            ) -> Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None]:
                def _fn(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
                    if not draws:
                        return None
                    vals: list[float] = []
                    for r_id, idxs in draws:
                        q_tup = _rt_map[r_id].draw_quantiles(idxs, series_kind)
                        qv = q_tup[q_pos]
                        if qv is None:
                            return None
                        vals.append(qv)
                    return sum(vals) / len(vals)

                return _fn

            def _make_obs_dl_fn(
                dk: str, bound_kind: str, _rt_map: Mapping[str, _RunT10Data] = run_t10_map
            ) -> Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None]:
                def _fn(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
                    if not draws:
                        return None
                    vals: list[float] = []
                    for r_id, idxs in draws:
                        v = _rt_map[r_id].draw_deadline_bound(idxs, dk, bound_kind)
                        if v is None:
                            return None
                        vals.append(v)
                    return sum(vals) / len(vals)

                return _fn

            def _make_pred_run_field_fn(
                pred_by_run: Mapping[str, Mapping[str, Any]], field_name: str
            ) -> Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None]:
                def _fn(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
                    if not draws:
                        return None
                    vals: list[float] = []
                    for r_id, _idxs in draws:
                        r_p = pred_by_run.get(r_id)
                        if r_p is None or r_p.get(field_name) is None:
                            return None
                        vals.append(float(r_p[field_name]))
                    return sum(vals) / len(vals)

                return _fn

            def _make_pred_dl_met_fn(
                pred_by_run: Mapping[str, Mapping[str, Any]], d_val_f: float
            ) -> Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None]:
                dk_g = f"{d_val_f:g}"
                dk_6 = f"{d_val_f:.6f}"

                def _fn(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
                    if not draws:
                        return None
                    vals: list[float] = []
                    for r_id, _idxs in draws:
                        r_p = pred_by_run.get(r_id)
                        if r_p is None:
                            return None
                        miss_map = r_p.get("miss_prob_by_deadline") or {}
                        miss_v = miss_map.get(dk_g, miss_map.get(dk_6))
                        if miss_v is None:
                            return None
                        vals.append(1.0 - float(miss_v))
                    return sum(vals) / len(vals)

                return _fn

            # 1. Service evaluation metrics
            svc_mean_eval = _serialize_metric_eval_dict(
                evaluate_near_zero_or_relative_metric(
                    sorted_run_blocks,
                    observed_fn=_make_obs_mean_fn("s_obs"),
                    predicted_fn=_make_obs_mean_fn("onl_mean"),
                    metric_kind="mean",
                    completions_by_run=comp_by_run,
                    unresolved_by_run=unres_by_run,
                    policy=uncertainty_policy,
                    seed=cell_seed,
                    cell_id=sid,
                    run_sensitivity=True,
                )
            )
            cov80_eval = _evaluate_coverage_metric(
                sorted_run_blocks,
                observed_cov_fn=_make_obs_mean_fn("cov80"),
                nominal=0.80,
                completions_by_run=comp_by_run,
                unresolved_by_run=unres_by_run,
                policy=uncertainty_policy,
                seed=cell_seed,
                cell_id=sid,
            )
            cov90_eval = _evaluate_coverage_metric(
                sorted_run_blocks,
                observed_cov_fn=_make_obs_mean_fn("cov90"),
                nominal=0.90,
                completions_by_run=comp_by_run,
                unresolved_by_run=unres_by_run,
                policy=uncertainty_policy,
                seed=cell_seed,
                cell_id=sid,
            )
            svc_adequacy_label = combine_metric_labels(
                {
                    "service_mean": str(svc_mean_eval["label"]),
                    "coverage_80": str(cov80_eval["label"]),
                    "coverage_90": str(cov90_eval["label"]),
                },
                residual_flagged=bool(by_model_res["service"]["flagged"]),
            )
            svc_uncertainty_block = {
                "status": "EVALUATED",
                "adequacy_label": svc_adequacy_label,
                "metrics": {
                    "service_mean": svc_mean_eval,
                    "coverage_80": cov80_eval,
                    "coverage_90": cov90_eval,
                },
            }

            # 2. Q0 evaluation
            q0_d = st_entry["queue_ladder"]["Q0"]
            q0_status = str(q0_d.get("status", "UNSUPPORTED_S0"))
            q0_na_entry = {
                "label": "NOT_APPLICABLE",
                "reasons": ["Q0_PROVIDES_STATIONARY_MEAN_ONLY"],
                "interval": None,
            }
            if q0_status == "STATIONARY_MEAN" and st_state["q0_by_run"] and all(
                r_q0.get("status") == "STATIONARY_MEAN" for r_q0 in st_state["q0_by_run"].values()
            ):
                q0_mw_eval = _serialize_metric_eval_dict(
                    evaluate_near_zero_or_relative_metric(
                        sorted_run_blocks,
                        observed_fn=_make_obs_mean_fn("w"),
                        predicted_fn=_make_pred_run_field_fn(st_state["q0_by_run"], "mean_wait_s"),
                        metric_kind="mean",
                        completions_by_run=comp_by_run,
                        unresolved_by_run=unres_by_run,
                        policy=uncertainty_policy,
                        seed=cell_seed,
                        cell_id=sid,
                        run_sensitivity=True,
                    )
                )
                q0_mt_eval = _serialize_metric_eval_dict(
                    evaluate_near_zero_or_relative_metric(
                        sorted_run_blocks,
                        observed_fn=_make_obs_mean_fn("t"),
                        predicted_fn=_make_pred_run_field_fn(st_state["q0_by_run"], "mean_total_s"),
                        metric_kind="mean",
                        completions_by_run=comp_by_run,
                        unresolved_by_run=unres_by_run,
                        policy=uncertainty_policy,
                        seed=cell_seed,
                        cell_id=sid,
                        run_sensitivity=True,
                    )
                )
                q0_metrics_map: dict[str, Any] = {
                    "mean_wait_s": q0_mw_eval,
                    "mean_total_s": q0_mt_eval,
                    "p95_wait_s": dict(q0_na_entry),
                    "p99_wait_s": dict(q0_na_entry),
                    "p95_total_s": dict(q0_na_entry),
                    "p99_total_s": dict(q0_na_entry),
                }
                for d_v in effective_deadlines:
                    q0_metrics_map[f"deadline_{d_v:.6f}"] = dict(q0_na_entry)
                q0_adequacy_label = combine_metric_labels(
                    {
                        "mean_wait_s": str(q0_mw_eval["label"]),
                        "mean_total_s": str(q0_mt_eval["label"]),
                        "p95_wait_s": "NOT_APPLICABLE",
                        "p99_wait_s": "NOT_APPLICABLE",
                        "p95_total_s": "NOT_APPLICABLE",
                        "p99_total_s": "NOT_APPLICABLE",
                    },
                    residual_flagged=bool(by_model_res["Q0"]["flagged"]),
                )
            else:
                q0_adequacy_label = _normalize_unsupported_adequacy_label(q0_status)
                q0_metrics_map = {
                    "p95_wait_s": dict(q0_na_entry),
                    "p99_wait_s": dict(q0_na_entry),
                    "p95_total_s": dict(q0_na_entry),
                    "p99_total_s": dict(q0_na_entry),
                }
                for d_v in effective_deadlines:
                    q0_metrics_map[f"deadline_{d_v:.6f}"] = dict(q0_na_entry)
            q0_uncertainty_block = {
                "status": q0_status,
                "adequacy_label": q0_adequacy_label,
                "metrics": q0_metrics_map,
            }

            # 3. Helper for Q1-serial and Q1-state
            def _eval_q1_model(
                q1_dict_entry: Mapping[str, Any],
                q1_by_run_map: Mapping[str, Mapping[str, Any]],
                model_res_flagged: bool,
                _sorted_run_blocks: tuple[RunBlocks, ...] = sorted_run_blocks,
                _run_t10_map: Mapping[str, _RunT10Data] = run_t10_map,
                _comp_by_run: Mapping[str, int] = comp_by_run,
                _unres_by_run: Mapping[str, int] = unres_by_run,
                _cell_seed: int = cell_seed,
                _sid: str = sid,
                _is_tail_cell: bool = is_tail_cell,
                _cov80_eval: dict[str, Any] = cov80_eval,
                _cov90_eval: dict[str, Any] = cov90_eval,
            ) -> tuple[str, dict[str, Any]]:
                st_str = str(q1_dict_entry.get("status", "UNSUPPORTED_STATE_CONTRACT"))
                if st_str != "SIMULATED" or not q1_by_run_map:
                    norm_st = _normalize_unsupported_adequacy_label(st_str)
                    return norm_st, {
                        "status": st_str,
                        "adequacy_label": norm_st,
                        "metrics": {},
                    }
                mc_se_w = (
                    float(q1_dict_entry["mc_se_wait_s"])
                    if q1_dict_entry.get("mc_se_wait_s") is not None
                    else None
                )
                mc_se_t = (
                    float(q1_dict_entry["mc_se_total_s"])
                    if q1_dict_entry.get("mc_se_total_s") is not None
                    else None
                )
                mw_ev = _serialize_metric_eval_dict(
                    evaluate_near_zero_or_relative_metric(
                        _sorted_run_blocks,
                        observed_fn=_make_obs_mean_fn("w"),
                        predicted_fn=_make_pred_run_field_fn(q1_by_run_map, "mean_wait_s"),
                        metric_kind="mean",
                        completions_by_run=_comp_by_run,
                        unresolved_by_run=_unres_by_run,
                        mc_se_s=mc_se_w,
                        policy=uncertainty_policy,
                        seed=_cell_seed,
                        cell_id=_sid,
                        run_sensitivity=True,
                    )
                )
                p95w_ev = _serialize_metric_eval_dict(
                    evaluate_near_zero_or_relative_metric(
                        _sorted_run_blocks,
                        observed_fn=_make_obs_quantile_fn("w", 1),
                        predicted_fn=_make_pred_run_field_fn(q1_by_run_map, "p95_wait_s"),
                        metric_kind="p95",
                        completions_by_run=_comp_by_run,
                        unresolved_by_run=_unres_by_run,
                        policy=uncertainty_policy,
                        seed=_cell_seed,
                        cell_id=_sid,
                        run_sensitivity=True,
                    )
                )
                p99w_ev = _serialize_metric_eval_dict(
                    evaluate_tail_p99_metric(
                        _sorted_run_blocks,
                        observed_p99_fn=_make_obs_quantile_fn("w", 2),
                        predicted_p99_fn=_make_pred_run_field_fn(q1_by_run_map, "p99_wait_s"),
                        is_tail_cell=_is_tail_cell,
                        completions_by_run=_comp_by_run,
                        unresolved_by_run=_unres_by_run,
                        policy=uncertainty_policy,
                        seed=_cell_seed,
                        cell_id=_sid,
                        run_sensitivity=True,
                    )
                )
                mt_ev = _serialize_metric_eval_dict(
                    evaluate_near_zero_or_relative_metric(
                        _sorted_run_blocks,
                        observed_fn=_make_obs_mean_fn("t"),
                        predicted_fn=_make_pred_run_field_fn(q1_by_run_map, "mean_total_s"),
                        metric_kind="mean",
                        completions_by_run=_comp_by_run,
                        unresolved_by_run=_unres_by_run,
                        mc_se_s=mc_se_t,
                        policy=uncertainty_policy,
                        seed=_cell_seed,
                        cell_id=_sid,
                        run_sensitivity=True,
                    )
                )
                p95t_ev = _serialize_metric_eval_dict(
                    evaluate_near_zero_or_relative_metric(
                        _sorted_run_blocks,
                        observed_fn=_make_obs_quantile_fn("t", 1),
                        predicted_fn=_make_pred_run_field_fn(q1_by_run_map, "p95_total_s"),
                        metric_kind="p95",
                        completions_by_run=_comp_by_run,
                        unresolved_by_run=_unres_by_run,
                        policy=uncertainty_policy,
                        seed=_cell_seed,
                        cell_id=_sid,
                        run_sensitivity=True,
                    )
                )
                p99t_ev = _serialize_metric_eval_dict(
                    evaluate_tail_p99_metric(
                        _sorted_run_blocks,
                        observed_p99_fn=_make_obs_quantile_fn("t", 2),
                        predicted_p99_fn=_make_pred_run_field_fn(q1_by_run_map, "p99_total_s"),
                        is_tail_cell=_is_tail_cell,
                        completions_by_run=_comp_by_run,
                        unresolved_by_run=_unres_by_run,
                        policy=uncertainty_policy,
                        seed=_cell_seed,
                        cell_id=_sid,
                        run_sensitivity=True,
                    )
                )
                metrics_dict: dict[str, Any] = {
                    "mean_wait_s": mw_ev,
                    "p95_wait_s": p95w_ev,
                    "p99_wait_s": p99w_ev,
                    "mean_total_s": mt_ev,
                    "p95_total_s": p95t_ev,
                    "p99_total_s": p99t_ev,
                    "coverage_80": _cov80_eval,
                    "coverage_90": _cov90_eval,
                }
                for d_v in effective_deadlines:
                    dk = f"{d_v:.6f}"
                    dk_g = f"{d_v:g}"
                    lo_pairs: list[tuple[float, float]] = []
                    hi_pairs: list[tuple[float, float]] = []
                    for rb_item in _sorted_run_blocks:
                        r_dat_i = _run_t10_map.get(rb_item.run_id)
                        r_pred_i = q1_by_run_map.get(rb_item.run_id)
                        if r_dat_i is None or r_pred_i is None or r_dat_i.total_attempts <= 0:
                            break
                        miss_map_i = r_pred_i.get("miss_prob_by_deadline") or {}
                        miss_v_i = miss_map_i.get(dk_g, miss_map_i.get(dk))
                        if miss_v_i is None:
                            break
                        pred_met_i = 1.0 - float(miss_v_i)
                        obs_lo_i = math.fsum(r_dat_i.dl_lo_by_idx[dk]) / r_dat_i.total_attempts
                        obs_hi_i = math.fsum(r_dat_i.dl_hi_by_idx[dk]) / r_dat_i.total_attempts
                        lo_pairs.append((obs_lo_i, pred_met_i))
                        hi_pairs.append((obs_hi_i, pred_met_i))

                    bprob_lo = len(lo_pairs) == len(_sorted_run_blocks) > 0 and (
                        all(abs(o - 0.0) <= 1e-15 and abs(p - 0.0) <= 1e-15 for o, p in lo_pairs)
                        or all(abs(o - 1.0) <= 1e-15 and abs(p - 1.0) <= 1e-15 for o, p in lo_pairs)
                    )
                    bprob_hi = len(hi_pairs) == len(_sorted_run_blocks) > 0 and (
                        all(abs(o - 0.0) <= 1e-15 and abs(p - 0.0) <= 1e-15 for o, p in hi_pairs)
                        or all(abs(o - 1.0) <= 1e-15 and abs(p - 1.0) <= 1e-15 for o, p in hi_pairs)
                    )
                    dl_ev = _evaluate_deadline_metric(
                        _sorted_run_blocks,
                        obs_lo_fn=_make_obs_dl_fn(dk, "lower"),
                        obs_hi_fn=_make_obs_dl_fn(dk, "upper"),
                        pred_met_fn=_make_pred_dl_met_fn(q1_by_run_map, d_v),
                        deadline_key=dk,
                        completions_by_run=_comp_by_run,
                        policy=uncertainty_policy,
                        seed=_cell_seed,
                        cell_id=_sid,
                        boundary_probability_lower=bprob_lo,
                        boundary_probability_upper=bprob_hi,
                    )
                    metrics_dict[f"deadline_{dk}"] = dl_ev

                lbl_map = {mk: str(mv["label"]) for mk, mv in metrics_dict.items()}
                adeq_lbl = combine_metric_labels(lbl_map, residual_flagged=model_res_flagged)
                return adeq_lbl, {
                    "status": st_str,
                    "adequacy_label": adeq_lbl,
                    "metrics": metrics_dict,
                }

            q1_ser_lbl, q1_ser_unc = _eval_q1_model(
                st_entry["queue_ladder"]["Q1-serial"],
                st_state["q1_ser_by_run"],
                bool(by_model_res["Q1-serial"]["flagged"]),
            )
            q1_st_lbl, q1_st_unc = _eval_q1_model(
                st_entry["queue_ladder"]["Q1-state"],
                st_state["q1_st_by_run"],
                bool(by_model_res["Q1-state"]["flagged"]),
            )

            st_entry["uncertainty"] = {
                "is_tail_cell": is_tail_cell,
                "n_clusters": len(sorted_run_blocks),
                "primary_block_size": uncertainty_policy.primary_block_size,
                "sensitivity_block_sizes": list(uncertainty_policy.sensitivity_block_sizes),
                "residual_pattern": residual_pattern_dict,
                "service": svc_uncertainty_block,
                "Q0": q0_uncertainty_block,
                "Q1-serial": q1_ser_unc,
                "Q1-state": q1_st_unc,
            }
            st_entry["adequacy"] = {
                "service": svc_adequacy_label,
                "Q0": q0_adequacy_label,
                "Q1-serial": q1_ser_lbl,
                "Q1-state": q1_st_lbl,
            }

    sorted_s = sorted(all_services)
    sorted_w = sorted(all_waits)
    sorted_t = sorted(all_totals)
    mean_s = math.fsum(sorted_s) / max(1, len(sorted_s))
    mean_w = math.fsum(sorted_w) / max(1, len(sorted_w))
    mean_t = math.fsum(sorted_t) / max(1, len(sorted_t))
    p95_t = _quantile(sorted_t, 0.95)
    p99_t = _quantile(sorted_t, 0.99)

    unresolved = total_attempts - completed_attempts
    d1 = float(effective_deadlines[0]) if effective_deadlines else 1.0
    met_d1 = sum(1 for t_val in all_totals if t_val <= d1)
    deadline_prob_lower = met_d1 / max(1, total_attempts)
    deadline_prob_upper = (met_d1 + unresolved) / max(1, total_attempts)

    if is_t10_uncertainty_frozen:
        bootstrap_ci_dict: dict[str, Any] = {
            "by_stratum": {
                sid: {
                    m_key: {
                        mk: mv.get("interval")
                        for mk, mv in st["uncertainty"].get(m_key, {}).get("metrics", {}).items()
                    }
                    for m_key in ("service", "Q0", "Q1-serial", "Q1-state")
                }
                for sid, st in strata_dict.items()
            }
        }
        adequacy = {
            "service_by_stratum": {
                sid: str(st["adequacy"]["service"]) for sid, st in strata_dict.items()
            },
            "q0_by_stratum": {
                sid: str(st["adequacy"]["Q0"]) for sid, st in strata_dict.items()
            },
            "q1_serial_by_stratum": {
                sid: str(st["adequacy"]["Q1-serial"]) for sid, st in strata_dict.items()
            },
            "q1_state_by_stratum": {
                sid: str(st["adequacy"]["Q1-state"]) for sid, st in strata_dict.items()
            },
        }
        rq_adeq_str = "STRATIFIED_CELL_ADEQUACY_T10"
        report_schema = EVALUATION_REPORT_SCHEMA_V3
        uncertainty_val_status = "HIERARCHICAL_BOOTSTRAP_T10"
        bootstrap_scope_str = "HIERARCHICAL_RUN_AND_BLOCK_BOOTSTRAP_T10"
    else:
        # 2,000-iteration hierarchical 100-request block bootstrap (seed 20261013)
        rng = random.Random(20261013)
        boot_means: list[float] = []
        if block_means_t:
            n_blk = len(block_means_t)
            for _ in range(2000):
                draw_sum = 0.0
                for _ in range(n_blk):
                    draw_sum += block_means_t[rng.randrange(n_blk)]
                boot_means.append(draw_sum / n_blk)
        boot_means.sort()
        ci_mean_t = (
            (_quantile(boot_means, 0.025), _quantile(boot_means, 0.975))
            if boot_means
            else (0.0, 0.0)
        )
        bootstrap_ci_dict = {
            "mean_total_s": ci_mean_t,
            "legacy_pooled_block_bootstrap_mean_total_s": ci_mean_t,
        }
        adequacy = {
            "service_mean": "PENDING_T10",
            "tail_p99": "PENDING_T10",
            "queue_ladder": "PENDING_T10",
        }
        rq_adeq_str = "PENDING_T10"
        report_schema = EVALUATION_REPORT_SCHEMA_V2
        uncertainty_val_status = "PENDING_T10"
        bootstrap_scope_str = "LEGACY_PENDING_T10"

    metrics = {
        "mean_service_s": mean_s,
        "mean_wait_s": mean_w,
        "mean_total_s": mean_t,
        "p95_total_s": p95_t,
        "p99_total_s": p99_t,
        "observed_pooled_descriptive_mean_service_s": mean_s,
        "observed_pooled_descriptive_mean_wait_s": mean_w,
        "observed_pooled_descriptive_mean_total_s": mean_t,
        "observed_pooled_descriptive_p95_total_s": p95_t,
        "observed_pooled_descriptive_p99_total_s": p99_t,
        "mean_oracle_crps": math.fsum(oracle_crps_vals) / max(1, len(oracle_crps_vals)),
        # D-R5 b3: with a subsampled run the pooled mean weights each run by its completed records.
        "mean_online_crps": (
            crps_subsample_mean({r: v for r, v in g_onl_by_run.items() if v}, g_elig_by_run)
            if g_any_subsampled
            else math.fsum(online_crps_vals) / max(1, len(online_crps_vals))
        ),
        "deadline_d1_prob_lower": deadline_prob_lower,
        "deadline_d1_prob_upper": deadline_prob_upper,
        "total_attempts": float(total_attempts),
        "completed_attempts": float(completed_attempts),
        "unresolved_attempts": float(unresolved),
    }
    bundle_digest = hashlib.sha256(
        json.dumps([dict(r) for r in final_bundles], sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    eval_digest = hashlib.sha256(
        json.dumps(
            {
                "metrics": metrics,
                "adequacy": adequacy,
                "strata": strata_dict,
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()
    common_scope = {
        "source_bundle_sha256": bundle_digest,
        "manifest_sha256": frozen_manifest.manifest_sha256,
        "evaluation_digest": eval_digest,
        "skipped_cells": ["LIN_8192_CONTEXT_OVERFLOW", "STRESS_RHO_1_00_1_10_OPTIONAL"],
        "finite_scope": "FINITE_WINDOW_EMPTY_START_NOT_STATIONARY",
        "lack_of_production_traffic": True,
        "hardware_transfer_boundary": "SINGLE_A100_SXM_80GB_SAME_FAMILY_QWEN25_ONLY",
    }
    if is_t10_uncertainty_frozen:
        rq_rows = _build_v3_rq_rows(
            strata_dict,
            winning_family=frozen_manifest.winning_family,
            effective_deadlines=effective_deadlines,
            common_scope=common_scope,
        )
    else:
        rq_rows = (
            {
                "rq_id": "RQ1",
                "topic": "Service-time distribution and oracle vs online output-length gap",
                "winning_family": frozen_manifest.winning_family,
                "metric": round(mean_s, 6),
                "adequacy": rq_adeq_str,
                **common_scope,
            },
            {
                "rq_id": "RQ2",
                "topic": "Queue waiting time and response-time tail under load",
                "winning_family": frozen_manifest.winning_family,
                "metric": round(p99_t, 6),
                "adequacy": rq_adeq_str,
                **common_scope,
            },
            {
                "rq_id": "RQ3",
                "topic": "Bursty arrivals (E4) finite-window empty-start behavior",
                "winning_family": frozen_manifest.winning_family,
                "metric": round(p95_t, 6),
                "adequacy": rq_adeq_str,
                **common_scope,
            },
            {
                "rq_id": "RQ4",
                "topic": "External 3B model transfer (E5 zero-shot before calibrated)",
                "winning_family": frozen_manifest.winning_family,
                "metric": round(deadline_prob_lower, 6),
                "adequacy": rq_adeq_str,
                **common_scope,
            },
        )
    validation_scope: dict[str, Any] = {
        "manifest_verified": True,
        "manifest_schema_version": frozen_manifest.schema_version,
        "expected_manifest_sha256": expected_manifest_sha256,
        "crps_policy_version": frozen_manifest.freeze_context.crps_policy.schema_version,
        "crps_implementation_version": frozen_manifest.selection_report.crps_implementation_version,
        "s0_status": str(frozen_manifest.freeze_context.s0_identity.get("status", "PENDING_T9")),
        "queue_validation_status": (
            "STRATIFIED_QUEUE_EVALUATED_T9" if is_t9_queue_frozen else "PENDING_T9"
        ),
        "queue_estimands_status": (
            "QUEUE_ESTIMANDS_T9" if is_t9_queue_frozen else "UNSUPPORTED_QUEUE_POLICY_PENDING"
        ),
        "uncertainty_validation_status": uncertainty_val_status,
        "bootstrap_scope": bootstrap_scope_str,
        "scientific_acceptance": False,
    }
    if report_crps_routines:
        # b4 record section 8.4: routine counts per role and fallback rows per family (winner and
        # B0; summed when they share a family); any fallback row flags the report.
        fallback_by_family: dict[str, int] = {
            frozen_manifest.winning_family: routine_totals_winner[CRPS_ROUTINE_FALLBACK]
        }
        if b0_model is not None:
            fallback_by_family[b0_model.family] = (
                fallback_by_family.get(b0_model.family, 0) + routine_totals_b0[CRPS_ROUTINE_FALLBACK]
            )
        validation_scope["crps_routine_counts_by_role"] = {
            "winner": {"family": frozen_manifest.winning_family, **routine_totals_winner},
            "b0": {"family": b0_model.family, **routine_totals_b0} if b0_model is not None else None,
        }
        validation_scope["crps_fallback_rows_by_family"] = fallback_by_family
        validation_scope["crps_fallback_flagged"] = any(v > 0 for v in fallback_by_family.values())
    if is_t10_uncertainty_frozen:
        sel_prov_map = (
            frozen_manifest.freeze_context.selection_provenance
            if isinstance(frozen_manifest.freeze_context.selection_provenance, Mapping)
            else {}
        )
        raw_ev_kind = sel_prov_map.get("evidence_kind")
        validation_scope["evidence_kind"] = (
            raw_ev_kind.strip()
            if isinstance(raw_ev_kind, str) and raw_ev_kind.strip()
            else "OFFLINE_SYNTHETIC"
        )
    return EvaluationReport(
        schema_version=report_schema,
        manifest_sha256=frozen_manifest.manifest_sha256,
        winning_family=frozen_manifest.winning_family,
        metrics=metrics,
        adequacy=adequacy,
        bootstrap_ci=bootstrap_ci_dict,
        rq_rows=rq_rows,
        validation_scope=validation_scope,
        strata=strata_dict,
        cell_summaries=tuple(cell_summaries_list),
        service_evaluation=service_eval_by_stratum,
        queue_evaluation=queue_eval_by_stratum,
        point_errors=point_errors_by_stratum,
    )


def _fmt_num_or_status(
    value: float | None,
    status: str = "UNSUPPORTED",
    fmt: str = ".6f",
) -> str:
    """Format a finite numeric value or return an explicit status token when None."""
    if value is None:
        return str(status)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"Expected finite float/int or None, got {value!r}")
    f_val = float(value)
    if not math.isfinite(f_val):
        raise ValueError(f"Expected finite float/int, got {value!r}")
    return f"{f_val:{fmt}}"


def _fmt_interval_or_status(
    interval: Sequence[float] | None,
    status: str = "NO_INTERVAL",
    fmt: str = ".4f",
) -> str:
    """Format a 2-element numeric interval or return an explicit status token when None."""
    if interval is None:
        return str(status)
    if (
        isinstance(interval, (str, bytes))
        or not isinstance(interval, Sequence)
        or len(interval) != 2
    ):
        raise ValueError(f"Expected 2-element interval or None, got {interval!r}")
    if interval[0] is None or interval[1] is None:
        return str(status)
    lo_txt = _fmt_num_or_status(interval[0], status=status, fmt=fmt)
    hi_txt = _fmt_num_or_status(interval[1], status=status, fmt=fmt)
    return f"[{lo_txt}, {hi_txt}]"


def _escape_latex_text(text: str) -> str:
    """Deterministically escape arbitrary text for LaTeX tabular cells."""
    out: list[str] = []
    replacements = {
        "\\": r"\textbackslash{}",
        "{": r"\{",
        "}": r"\}",
        "_": r"\_",
        "%": r"\%",
        "&": r"\&",
        "#": r"\#",
        "$": r"\$",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    for ch in str(text):
        out.append(replacements.get(ch, ch))
    return "".join(out)


def _escape_markdown_cell(text: str) -> str:
    """Deterministically escape arbitrary text for Markdown table cells."""
    s = str(text).replace("\r\n", "<br>").replace("\n", "<br>").replace("\r", "<br>")
    s = s.replace("|", r"\|").replace("`", r"\`")
    return s


def _escape_svg_xml(text: str) -> str:
    """Deterministically escape arbitrary text for SVG XML elements."""
    return html.escape(str(text), quote=True)


def _canonical_report_json_bytes(payload: Mapping[str, Any]) -> bytes:
    """Serialize report JSON payload canonically, rejecting NaN/Inf."""
    return (json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _extract_stratum_metric_uncertainty(
    st: Mapping[str, Any],
    model_key: str,
    metric_key: str,
) -> tuple[list[float] | None, int, int, list[str]]:
    unc = st.get("uncertainty", {})
    if not isinstance(unc, Mapping):
        return None, 0, 0, []
    m_block = unc.get(model_key, {})
    m_metrics = m_block.get("metrics", {}) if isinstance(m_block, Mapping) else {}
    m_entry = m_metrics.get(metric_key, {}) if isinstance(m_metrics, Mapping) else {}
    iv = m_entry.get("interval") if isinstance(m_entry, Mapping) else None
    default_k = len(st.get("run_ids", ()))
    if isinstance(iv, Mapping) and iv.get("lower") is not None and iv.get("upper") is not None:
        err_iv: list[float] | None = [float(iv["lower"]), float(iv["upper"])]
        n_clusters = int(iv.get("n_clusters", default_k))
        n_usable = int(iv.get("n_usable", 0))
        iv_flags = [str(f) for f in iv.get("flags", ())]
    elif isinstance(iv, Mapping):
        err_iv = None
        n_clusters = int(iv.get("n_clusters", default_k))
        n_usable = int(iv.get("n_usable", 0))
        iv_flags = [str(f) for f in iv.get("flags", ())]
    else:
        err_iv = None
        n_clusters = default_k
        n_usable = 0
        iv_flags = []
    reasons = [str(r) for r in m_entry.get("reasons", ())] if isinstance(m_entry, Mapping) else []
    res_pat = unc.get("residual_pattern", {})
    by_mod = res_pat.get("by_model", {}) if isinstance(res_pat, Mapping) else {}
    mod_res = by_mod.get(model_key, {}) if isinstance(by_mod, Mapping) else {}
    res_flags = (
        ["STRUCTURED_RESIDUAL_PATTERN"]
        if isinstance(mod_res, Mapping) and mod_res.get("flagged") is True
        else []
    )
    merged_flags: list[str] = []
    for flg in reasons + iv_flags + res_flags:
        if flg not in merged_flags:
            merged_flags.append(flg)
    return err_iv, n_clusters, n_usable, merged_flags


def _build_v3_rq_rows(
    strata_dict: Mapping[str, Mapping[str, Any]],
    *,
    winning_family: str,
    effective_deadlines: Sequence[float],
    common_scope: Mapping[str, Any],
    calibrated_strata: Mapping[str, Mapping[str, Any]] | None = None,
    calibrated_winning_family: str | None = None,
    calibrated_manifest_sha256: str | None = None,
) -> tuple[dict[str, Any], ...]:
    """Build per-stratum, single-estimand v3 rq_rows (RQ1, RQ2, RQ3, RQ4a, RQ4b) (§3.3, D1)."""
    rows: list[dict[str, Any]] = []
    sorted_sids = sorted(strata_dict.keys())
    dk0 = f"{float(effective_deadlines[0]):.6f}" if effective_deadlines else "0.500000"

    # 1. RQ1: main7b stages E1, E2, E3 -> service_mean & relative_error_service_mean
    rq1_topic = "Service-time distribution and oracle vs online output-length gap"
    rq1_sids = [
        sid
        for sid in sorted_sids
        if strata_dict[sid].get("stratum_key", {}).get("model_id") == "main7b"
        and strata_dict[sid].get("stratum_key", {}).get("stage") in ("E1", "E2", "E3")
    ]
    if rq1_sids:
        for sid in rq1_sids:
            st = strata_dict[sid]
            s_key = st.get("stratum_key", {})
            svc_ev = st.get("service_evaluation", {})
            obs_m = (
                float(svc_ev["observed_mean_s"])
                if svc_ev.get("observed_mean_s") is not None
                else None
            )
            err_iv, n_k, n_b, flgs = _extract_stratum_metric_uncertainty(
                st, "service", "service_mean"
            )
            rows.append(
                {
                    "rq_id": "RQ1",
                    "topic": rq1_topic,
                    "target_model_id": "main7b",
                    "target_stage": str(s_key.get("stage", "E1|E2|E3")),
                    "transfer_mode": "NOT_APPLICABLE",
                    "stratum_id": sid,
                    "winning_family": winning_family,
                    "metric_name": "service_mean",
                    "metric_unit": "s",
                    "metric": obs_m,
                    "aux_metrics": {
                        "online_predicted_mean_s": svc_ev.get("online_predicted_mean_s"),
                        "mean_online_crps_s": svc_ev.get("mean_online_crps_s"),
                        "mean_oracle_crps_s": svc_ev.get("mean_oracle_crps_s"),
                        "equal_run_mean_coverage_80": svc_ev.get("equal_run_mean_coverage_80"),
                        "equal_run_mean_coverage_90": svc_ev.get("equal_run_mean_coverage_90"),
                    },
                    "error_estimand": "relative_error_service_mean",
                    "error_unit": "relative_error",
                    "error_interval": err_iv,
                    "n_clusters": n_k,
                    "n_usable": n_b,
                    "flags": flgs,
                    "metric_status": "COMPUTED" if obs_m is not None else "UNSUPPORTED_METRIC",
                    "adequacy": str(st.get("adequacy", {}).get("service", "INCONCLUSIVE")),
                    **common_scope,
                }
            )
    else:
        rows.append(
            {
                "rq_id": "RQ1",
                "topic": rq1_topic,
                "target_model_id": "main7b",
                "target_stage": "E1|E2|E3",
                "transfer_mode": "NOT_APPLICABLE",
                "stratum_id": None,
                "winning_family": winning_family,
                "metric_name": "service_mean",
                "metric_unit": "s",
                "metric": None,
                "aux_metrics": {},
                "error_estimand": "relative_error_service_mean",
                "error_unit": "relative_error",
                "error_interval": None,
                "n_clusters": 0,
                "n_usable": 0,
                "flags": ["MISSING_STAGE_E1_E2_E3"],
                "metric_status": "MISSING_STAGE_E1_E2_E3",
                "adequacy": "MISSING_STAGE_DATA",
                **common_scope,
            }
        )

    # 2. RQ2: main7b E3 POISSON_RHO tail strata (is_tail_cell=True) -> p99_total_s
    rq2_topic = "Queue waiting time and response-time tail under load"
    rq2_sids = [
        sid
        for sid in sorted_sids
        if strata_dict[sid].get("stratum_key", {}).get("model_id") == "main7b"
        and strata_dict[sid].get("stratum_key", {}).get("stage") == "E3"
        and strata_dict[sid].get("stratum_key", {}).get("arrival_mode") == "POISSON_RHO"
        and strata_dict[sid].get("uncertainty", {}).get("is_tail_cell") is True
    ]
    if rq2_sids:
        for sid in rq2_sids:
            st = strata_dict[sid]
            q2 = st.get("queue_ladder", {}).get("Q2", {})
            q1s = st.get("queue_ladder", {}).get("Q1-serial", {})
            obs_p99 = (
                float(q2["equal_run_mean_p99_total_s"])
                if q2.get("equal_run_mean_p99_total_s") is not None
                else None
            )
            err_iv, n_k, n_b, flgs = _extract_stratum_metric_uncertainty(
                st, "Q1-serial", "p99_total_s"
            )
            rows.append(
                {
                    "rq_id": "RQ2",
                    "topic": rq2_topic,
                    "target_model_id": "main7b",
                    "target_stage": "E3",
                    "transfer_mode": "NOT_APPLICABLE",
                    "stratum_id": sid,
                    "winning_family": winning_family,
                    "metric_name": "p99_total_s",
                    "metric_unit": "s",
                    "metric": obs_p99,
                    "aux_metrics": {
                        "q1_serial_p99_total_s": q1s.get("equal_run_mean_p99_total_s"),
                        "equal_run_mean_wait_s": q2.get("mean_wait_s"),
                    },
                    "error_estimand": "relative_error_p99_total_s",
                    "error_unit": "relative_error",
                    "error_interval": err_iv,
                    "n_clusters": n_k,
                    "n_usable": n_b,
                    "flags": flgs,
                    "metric_status": (
                        "COMPUTED" if obs_p99 is not None else "CENSORED_OR_INSUFFICIENT_TAIL"
                    ),
                    "adequacy": str(st.get("adequacy", {}).get("Q1-serial", "INCONCLUSIVE")),
                    **common_scope,
                }
            )
    else:
        rows.append(
            {
                "rq_id": "RQ2",
                "topic": rq2_topic,
                "target_model_id": "main7b",
                "target_stage": "E3",
                "transfer_mode": "NOT_APPLICABLE",
                "stratum_id": None,
                "winning_family": winning_family,
                "metric_name": "p99_total_s",
                "metric_unit": "s",
                "metric": None,
                "aux_metrics": {},
                "error_estimand": "relative_error_p99_total_s",
                "error_unit": "relative_error",
                "error_interval": None,
                "n_clusters": 0,
                "n_usable": 0,
                "flags": ["MISSING_TAIL_CELL_E3"],
                "metric_status": "MISSING_TAIL_CELL_E3",
                "adequacy": "MISSING_STAGE_DATA",
                **common_scope,
            }
        )

    # 3. RQ3: main7b E4 PERIODIC_POISSON -> p95_total_s
    rq3_topic = "Bursty arrivals (E4) finite-window empty-start behavior"
    rq3_sids = [
        sid
        for sid in sorted_sids
        if strata_dict[sid].get("stratum_key", {}).get("model_id") == "main7b"
        and strata_dict[sid].get("stratum_key", {}).get("stage") == "E4"
        and strata_dict[sid].get("stratum_key", {}).get("arrival_mode") == "PERIODIC_POISSON"
    ]
    if rq3_sids:
        for sid in rq3_sids:
            st = strata_dict[sid]
            q2 = st.get("queue_ladder", {}).get("Q2", {})
            q1s = st.get("queue_ladder", {}).get("Q1-serial", {})
            obs_p95 = (
                float(q2["equal_run_mean_p95_total_s"])
                if q2.get("equal_run_mean_p95_total_s") is not None
                else None
            )
            err_iv, n_k, n_b, flgs = _extract_stratum_metric_uncertainty(
                st, "Q1-serial", "p95_total_s"
            )
            rows.append(
                {
                    "rq_id": "RQ3",
                    "topic": rq3_topic,
                    "target_model_id": "main7b",
                    "target_stage": "E4",
                    "transfer_mode": "NOT_APPLICABLE",
                    "stratum_id": sid,
                    "winning_family": winning_family,
                    "metric_name": "p95_total_s",
                    "metric_unit": "s",
                    "metric": obs_p95,
                    "aux_metrics": {
                        "q1_serial_p95_total_s": q1s.get("equal_run_mean_p95_total_s"),
                        "equal_run_mean_p99_total_s": q2.get("equal_run_mean_p99_total_s"),
                    },
                    "error_estimand": "relative_error_p95_total_s",
                    "error_unit": "relative_error",
                    "error_interval": err_iv,
                    "n_clusters": n_k,
                    "n_usable": n_b,
                    "flags": flgs,
                    "metric_status": (
                        "COMPUTED" if obs_p95 is not None else "CENSORED_OR_INSUFFICIENT_TAIL"
                    ),
                    "adequacy": str(st.get("adequacy", {}).get("Q1-serial", "INCONCLUSIVE")),
                    **common_scope,
                }
            )
    else:
        rows.append(
            {
                "rq_id": "RQ3",
                "topic": rq3_topic,
                "target_model_id": "main7b",
                "target_stage": "E4",
                "transfer_mode": "NOT_APPLICABLE",
                "stratum_id": None,
                "winning_family": winning_family,
                "metric_name": "p95_total_s",
                "metric_unit": "s",
                "metric": None,
                "aux_metrics": {},
                "error_estimand": "relative_error_p95_total_s",
                "error_unit": "relative_error",
                "error_interval": None,
                "n_clusters": 0,
                "n_usable": 0,
                "flags": ["MISSING_STAGE_E4"],
                "metric_status": "MISSING_STAGE_E4",
                "adequacy": "MISSING_STAGE_DATA",
                **common_scope,
            }
        )

    # 4. RQ4a: external3b E5 ZERO_SHOT -> deadline_{dk0}
    rq4a_topic = "External 3B model zero-shot transfer (E5 before calibration)"
    dl_metric_name = f"deadline_{dk0}"
    dl_err_estimand = f"absolute_error_deadline_{dk0}"
    rq4a_sids = [
        sid
        for sid in sorted_sids
        if strata_dict[sid].get("stratum_key", {}).get("model_id") == "external3b"
        and strata_dict[sid].get("stratum_key", {}).get("stage") == "E5"
        and strata_dict[sid].get("stratum_key", {}).get("transfer_mode", "ZERO_SHOT") == "ZERO_SHOT"
    ]
    if rq4a_sids:
        for sid in rq4a_sids:
            st = strata_dict[sid]
            q2 = st.get("queue_ladder", {}).get("Q2", {})
            q1s = st.get("queue_ladder", {}).get("Q1-serial", {})
            q2_dl = (
                q2.get("equal_run_mean_deadline_satisfaction")
                or q2.get("deadline_satisfaction")
                or {}
            )
            if not isinstance(q2_dl, Mapping) or dk0 not in q2_dl:
                dl_b = q2.get("deadline_bounds", {}).get(dk0, {})
                obs_dl = (
                    float(dl_b["lower"])
                    if isinstance(dl_b, Mapping)
                    and dl_b.get("lower") is not None
                    and dl_b.get("lower") == dl_b.get("upper")
                    else None
                )
            else:
                obs_dl = float(q2_dl[dk0]) if q2_dl.get(dk0) is not None else None
            q1_dl = (
                q1s.get("equal_run_mean_deadline_satisfaction")
                or q1s.get("deadline_satisfaction")
                or {}
            )
            err_iv, n_k, n_b, flgs = _extract_stratum_metric_uncertainty(
                st, "Q1-serial", dl_metric_name
            )
            rows.append(
                {
                    "rq_id": "RQ4a",
                    "topic": rq4a_topic,
                    "target_model_id": "external3b",
                    "target_stage": "E5",
                    "transfer_mode": "ZERO_SHOT",
                    "stratum_id": sid,
                    "winning_family": winning_family,
                    "metric_name": dl_metric_name,
                    "metric_unit": "probability",
                    "metric": obs_dl,
                    "aux_metrics": {
                        "q1_serial_deadline_satisfaction": (
                            q1_dl.get(dk0) if isinstance(q1_dl, Mapping) else None
                        ),
                    },
                    "error_estimand": dl_err_estimand,
                    "error_unit": "probability_diff",
                    "error_interval": err_iv,
                    "n_clusters": n_k,
                    "n_usable": n_b,
                    "flags": flgs,
                    "metric_status": (
                        "COMPUTED" if obs_dl is not None else "CENSORED_OR_UNSUPPORTED_DEADLINE"
                    ),
                    "adequacy": str(st.get("adequacy", {}).get("Q1-serial", "INCONCLUSIVE")),
                    **common_scope,
                }
            )
    else:
        rows.append(
            {
                "rq_id": "RQ4a",
                "topic": rq4a_topic,
                "target_model_id": "external3b",
                "target_stage": "E5",
                "transfer_mode": "ZERO_SHOT",
                "stratum_id": None,
                "winning_family": winning_family,
                "metric_name": dl_metric_name,
                "metric_unit": "probability",
                "metric": None,
                "aux_metrics": {},
                "error_estimand": dl_err_estimand,
                "error_unit": "probability_diff",
                "error_interval": None,
                "n_clusters": 0,
                "n_usable": 0,
                "flags": ["MISSING_STAGE_E5_ZERO_SHOT"],
                "metric_status": "MISSING_STAGE_E5_ZERO_SHOT",
                "adequacy": "MISSING_STAGE_DATA",
                **common_scope,
            }
        )

    # 5. RQ4b: external3b E5 CALIBRATED -> deadline_{dk0}
    rq4b_topic = "External 3B model calibrated transfer (E5 from separate 3B development split)"
    cal_source = calibrated_strata if calibrated_strata is not None else strata_dict
    cal_fam = calibrated_winning_family if calibrated_winning_family is not None else winning_family
    cal_scope = dict(common_scope)
    if calibrated_manifest_sha256 is not None:
        cal_scope["calibrated_manifest_sha256"] = calibrated_manifest_sha256
    rq4b_sids = [
        sid
        for sid in sorted(cal_source.keys())
        if cal_source[sid].get("stratum_key", {}).get("model_id") == "external3b"
        and cal_source[sid].get("stratum_key", {}).get("stage") == "E5"
        and cal_source[sid].get("stratum_key", {}).get("transfer_mode") == "CALIBRATED"
    ]
    if rq4b_sids:
        for sid in rq4b_sids:
            st = cal_source[sid]
            q2 = st.get("queue_ladder", {}).get("Q2", {})
            q1s = st.get("queue_ladder", {}).get("Q1-serial", {})
            q2_dl = (
                q2.get("equal_run_mean_deadline_satisfaction")
                or q2.get("deadline_satisfaction")
                or {}
            )
            if not isinstance(q2_dl, Mapping) or dk0 not in q2_dl:
                dl_b = q2.get("deadline_bounds", {}).get(dk0, {})
                obs_dl = (
                    float(dl_b["lower"])
                    if isinstance(dl_b, Mapping)
                    and dl_b.get("lower") is not None
                    and dl_b.get("lower") == dl_b.get("upper")
                    else None
                )
            else:
                obs_dl = float(q2_dl[dk0]) if q2_dl.get(dk0) is not None else None
            q1_dl = (
                q1s.get("equal_run_mean_deadline_satisfaction")
                or q1s.get("deadline_satisfaction")
                or {}
            )
            err_iv, n_k, n_b, flgs = _extract_stratum_metric_uncertainty(
                st, "Q1-serial", dl_metric_name
            )
            rows.append(
                {
                    "rq_id": "RQ4b",
                    "topic": rq4b_topic,
                    "target_model_id": "external3b",
                    "target_stage": "E5",
                    "transfer_mode": "CALIBRATED",
                    "stratum_id": sid,
                    "winning_family": cal_fam,
                    "metric_name": dl_metric_name,
                    "metric_unit": "probability",
                    "metric": obs_dl,
                    "aux_metrics": {
                        "q1_serial_deadline_satisfaction": (
                            q1_dl.get(dk0) if isinstance(q1_dl, Mapping) else None
                        ),
                    },
                    "error_estimand": dl_err_estimand,
                    "error_unit": "probability_diff",
                    "error_interval": err_iv,
                    "n_clusters": n_k,
                    "n_usable": n_b,
                    "flags": flgs,
                    "metric_status": (
                        "COMPUTED" if obs_dl is not None else "CENSORED_OR_UNSUPPORTED_DEADLINE"
                    ),
                    "adequacy": str(st.get("adequacy", {}).get("Q1-serial", "INCONCLUSIVE")),
                    **cal_scope,
                }
            )
    else:
        rows.append(
            {
                "rq_id": "RQ4b",
                "topic": rq4b_topic,
                "target_model_id": "external3b",
                "target_stage": "E5",
                "transfer_mode": "CALIBRATED",
                "stratum_id": None,
                "winning_family": cal_fam,
                "metric_name": dl_metric_name,
                "metric_unit": "probability",
                "metric": None,
                "aux_metrics": {},
                "error_estimand": dl_err_estimand,
                "error_unit": "probability_diff",
                "error_interval": None,
                "n_clusters": 0,
                "n_usable": 0,
                "flags": ["PENDING_CALIBRATED_3B_EVIDENCE"],
                "metric_status": "PENDING_CALIBRATED_3B_EVIDENCE",
                "adequacy": "PENDING_CALIBRATED_3B_EVIDENCE",
                **cal_scope,
            }
        )

    return tuple(rows)


def evaluate_final_from_files(
    manifest_path: Path,
    receipt_path: Path,
    final_paths: Sequence[Path],
    *,
    expected_receipt_sha256: str,
) -> EvaluationReport:
    """Verify frozen manifest + receipt on disk before opening any FINAL bundle paths."""
    manifest, expected_manifest_sha256 = load_frozen_model_bundle(
        manifest_path,
        receipt_path,
        expected_receipt_sha256=expected_receipt_sha256,
    )
    if isinstance(final_paths, (str, bytes)) or not hasattr(final_paths, "__iter__"):
        raise ManifestIntegrityError("final_paths must be a sequence of Path objects")
    path_list = [Path(p) for p in final_paths]
    if not path_list:
        raise ManifestIntegrityError("final_paths must not be empty")

    bundles: list[Mapping[str, Any]] = []
    for fpath in path_list:
        _assert_no_symlink_chain(fpath)
        if not fpath.is_file():
            raise ManifestIntegrityError(f"missing FINAL bundle file: {fpath}")
        raw_text = fpath.read_text(encoding="utf-8")
        parsed = _strict_json_loads_any(raw_text, context=str(fpath))
        if isinstance(parsed, Mapping):
            bundles.append(parsed)
        elif isinstance(parsed, list):
            if not parsed or not all(isinstance(item, Mapping) for item in parsed):
                raise ManifestIntegrityError(
                    f"FINAL bundle list in {fpath} must contain non-empty JSON objects"
                )
            bundles.extend(parsed)
        else:
            raise ManifestIntegrityError(
                f"FINAL bundle file {fpath} must contain a JSON object or array of objects"
            )

    return evaluate_final(
        manifest,
        bundles,
        expected_manifest_sha256=expected_manifest_sha256,
    )


def check_model_b_escalation_gate(
    selection_evidence: Sequence[Mapping[str, Any]],
    *,
    policy: UncertaintyPolicy | None = None,
    seed: int | None = None,
) -> dict[str, Any]:
    """Paired cluster-resampled Model B escalation gate on SELECTION runs (§5.8, D10).

    Rejects flat vectors without run_id and replaces the defective min(per-request ratio)
    gate (`R20`) with the paired ratio-of-means hierarchical bootstrap over SELECTION runs.
    """
    pol = policy or UncertaintyPolicy.default()
    if isinstance(selection_evidence, (str, bytes)) or not isinstance(selection_evidence, Sequence):
        raise TypeError("selection_evidence must be a sequence of per-request mappings with run_id")
    if not selection_evidence:
        raise ValueError("selection_evidence must be a non-empty sequence of per-request mappings with run_id")

    rows_by_run: dict[str, list[tuple[int, float, float, tuple[str, ...]]]] = {}
    seen_att_by_run: dict[str, set[int]] = {}
    for idx, row in enumerate(selection_evidence):
        if not isinstance(row, Mapping):
            raise TypeError(
                "selection_evidence items must be mappings with 'run_id', 'crps_model_a', and 'crps_model_b' (flat vectors are not allowed)"
            )
        raw_run_id = row.get("run_id")
        if not isinstance(raw_run_id, str) or not raw_run_id.strip():
            raise ValueError(f"selection_evidence[{idx}] is missing a non-empty 'run_id'")
        raw_split = row.get("split")
        if not isinstance(raw_split, str) or raw_split.strip().upper() != "SELECTION":
            raise ValueError(
                f"selection_evidence[{idx}] must belong to split='SELECTION', got {raw_split!r}"
            )
        if "crps_model_a" not in row or "crps_model_b" not in row:
            raise ValueError(
                f"selection_evidence[{idx}] must contain 'crps_model_a' and 'crps_model_b'"
            )
        crps_a = _require_strict_float(row["crps_model_a"], f"selection_evidence[{idx}].crps_model_a")
        crps_b = _require_strict_float(row["crps_model_b"], f"selection_evidence[{idx}].crps_model_b")
        if "attempt_index" in row and row["attempt_index"] is not None:
            raw_att = row["attempt_index"]
            if isinstance(raw_att, bool) or not isinstance(raw_att, int) or raw_att < 0:
                raise ValueError(
                    f"selection_evidence[{idx}].attempt_index must be a non-negative strict int, got {raw_att!r}"
                )
            att_idx = raw_att
        else:
            att_idx = idx
        run_seen = seen_att_by_run.setdefault(raw_run_id, set())
        if att_idx in run_seen:
            raise ValueError(
                f"Duplicate attempt_index={att_idx} in selection_evidence for run_id={raw_run_id!r}"
            )
        run_seen.add(att_idx)
        raw_ck = row.get("cell_key", ("SELECTION",))
        if isinstance(raw_ck, str):
            if not raw_ck.strip():
                raise ValueError(f"selection_evidence[{idx}] has empty 'cell_key'")
            cell_key = (raw_ck.strip(),)
        elif isinstance(raw_ck, (tuple, list)) and raw_ck:
            cell_key = tuple(str(x) for x in raw_ck)
        else:
            raise ValueError(f"selection_evidence[{idx}] has invalid 'cell_key': {raw_ck!r}")
        rows_by_run.setdefault(raw_run_id, []).append((att_idx, crps_a, crps_b, cell_key))

    run_blocks_list: list[RunBlocks] = []
    values_a_by_run: dict[str, tuple[float, ...]] = {}
    values_b_by_run: dict[str, tuple[float, ...]] = {}
    for run_id in sorted(rows_by_run.keys()):
        ordered = sorted(rows_by_run[run_id], key=lambda item: item[0])
        run_cell_keys = {item[3] for item in ordered}
        if len(run_cell_keys) > 1:
            raise ValueError(f"Mixed cell_key within selection run {run_id!r}: {sorted(run_cell_keys)}")
        run_cell_key = ordered[0][3]
        values_a_by_run[run_id] = tuple(item[1] for item in ordered)
        values_b_by_run[run_id] = tuple(item[2] for item in ordered)
        run_blocks_list.append(
            build_run_blocks(
                run_id,
                run_cell_key,
                range(len(ordered)),
                block_size=pol.primary_block_size,
            )
        )

    return model_b_gate(
        run_blocks_list,
        values_a_by_run=values_a_by_run,
        values_b_by_run=values_b_by_run,
        policy=pol,
        seed=seed,
    )


def compute_fitted_model_sha256(
    selection_report: Any,
    length_model: LengthModel,
    s0_fit: Any,
) -> str:
    """Compute the canonical SHA-256 identity digest of the fitted Model A bundle."""
    win_m = selection_report.winning_model
    fitted_model_identity = {
        "winning_family": str(selection_report.winning_family),
        "service_model": {
            "family": str(win_m.family),
            "weights_fixed": [float(w) for w in win_m.weights_fixed],
            "weights_natural": [float(w) for w in win_m.weights_natural],
            "dispersion": float(win_m.dispersion),
            "empirical_samples": [float(s) for s in win_m.empirical_samples],
            "uses_q_adm": bool(win_m.uses_q_adm),
            "task_classes": [str(tc) for tc in win_m.task_classes],
        },
        "length_model": {
            "weights": [float(w) for w in length_model.weights],
            "feature_means": [float(m) for m in length_model.feature_means],
            "feature_stds": [float(s) for s in length_model.feature_stds],
            "task_classes": [str(tc) for tc in length_model.task_classes],
            "converged": bool(length_model.converged),
            "iterations": int(length_model.iterations),
        },
        "s0_identity": s0_identity_payload(s0_fit),
    }
    if win_m.rho_nom_clamp is not None:
        # Plan D Task 5 (record 1 of 2026-12-07 §5b; reviewer ruling 2026-12-08 Q13): the per-model
        # clamp of a *_rho kernel is part of its identity. The weights do not bind it (TRAIN spans the
        # clamp, so clamping is a no-op on the fit rows). Non-rho identities keep their bytes.
        fitted_model_identity["service_model"]["rho_nom_clamp"] = [  # type: ignore[index]
            float(v) for v in win_m.rho_nom_clamp
        ]
    return hashlib.sha256(
        json.dumps(
            fitted_model_identity,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def _stages_equivalent_for_region(cell_stage: str, reg_stage: str, arrival_mode: str) -> bool:
    """Return True iff cell_stage and reg_stage denote the same logical stage for region matching."""
    if cell_stage == reg_stage:
        return True
    return arrival_mode in ("POISSON_RHO", "PERIODIC_POISSON") and {
        cell_stage,
        reg_stage,
    } <= {"E3", "OPEN-DEV"}


def _arrival_modes_equivalent_for_region(cell_arr: str, reg_arr: str, stage: str) -> bool:
    """Return True iff cell_arr and reg_arr denote the same logical arrival mode for region matching."""
    if cell_arr == reg_arr:
        return True
    return stage == "E2" and {cell_arr, reg_arr} <= {"CONCURRENCY_CAP", "CLOSED_LOOP"}


def _match_declared_region_spec(
    reg_spec: str,
    *,
    cell_id: str,
    stage: str,
    arrival_mode: str,
    rho_val: float | None,
    c_adm_values: set[int],
) -> bool:
    """Return True iff an evaluated SELECTION cell satisfies a declared_operating_region entry."""
    spec = str(reg_spec).strip()
    if not spec:
        return False
    parts = [p.strip() for p in spec.split(":")]
    if len(parts) < 2:
        return cell_id == spec
    reg_stage, reg_arr = parts[0], parts[1]
    if not _stages_equivalent_for_region(
        stage, reg_stage, arrival_mode
    ) or not _arrival_modes_equivalent_for_region(arrival_mode, reg_arr, stage):
        return False
    if len(parts) == 2:
        return True
    param_spec = parts[2]
    if param_spec.startswith("rho="):
        if rho_val is None:
            return False
        val_str = param_spec[4:]
        if ".." in val_str:
            lo_str, hi_str = val_str.split("..", 1)
            lo_f = float(lo_str)
            hi_f = float(hi_str)
            return (lo_f - 1e-9) <= float(rho_val) <= (hi_f + 1e-9)
        return abs(float(rho_val) - float(val_str)) <= 1e-9
    if param_spec.startswith("C="):
        if not c_adm_values:
            return False
        val_str = param_spec[2:]
        if ".." in val_str:
            lo_c, hi_c = (int(x) for x in val_str.split("..", 1))
            return all(lo_c <= c <= hi_c for c in c_adm_values)
        target_c = int(val_str)
        return max(c_adm_values) == target_c and all(1 <= c <= target_c for c in c_adm_values)
    return cell_id == spec


# Pre-DEV note §1 (signed 2026-12-05; reviewer ruling 2026-12-07 C.1): WP5 G5 under campaign v4.
# DR-4 :39 governs: in SELECTION adequacy no OPEN-DEV cell is a tail cell, p99 is NOT_TAIL_CELL at
# 0.40, 0.75 and 0.92, the "at least one tail open cell" requirement and the tail completion floor
# do not apply to G5, and the declared region RHO040/075/092 is passed explicitly by the v4 call.
# Earlier campaigns (selection_contract=None) keep the behaviour they had before this note.
SELECTION_CONTRACT_V4: Final = "nvidia-campaign-v4"
V4_G5_DECLARED_OPERATING_REGION: Final[tuple[str, ...]] = (
    "OPEN-DEV:POISSON_RHO:rho=0.40",
    "OPEN-DEV:POISSON_RHO:rho=0.75",
    "OPEN-DEV:POISSON_RHO:rho=0.92",
)


def _check_selection_contract(selection_contract: str | None) -> bool:
    """Return True for the v4 contract, False for earlier campaigns (None); refuse anything else."""
    if selection_contract is None:
        return False
    if selection_contract != SELECTION_CONTRACT_V4:
        raise ValueError(
            f"selection_contract must be None (earlier campaigns) or {SELECTION_CONTRACT_V4!r}, "
            f"got {selection_contract!r}"
        )
    return True


def _is_tail_selection_cell(
    *,
    cell_id: str,
    stage: str,
    arrival_mode: str,
    rho_val: float | None,
    uncertainty_policy: UncertaintyPolicy,
    selection_contract: str | None = None,
) -> bool:
    """Return True iff an open-arrival SELECTION cell is a designated tail cell (§13, §15).

    Under the v4 contract no OPEN-DEV cell is a tail cell (pre-DEV note §1, decision 1).
    """
    if arrival_mode not in ("POISSON_RHO", "PERIODIC_POISSON"):
        return False
    if _check_selection_contract(selection_contract) and stage.startswith("OPEN-DEV"):
        return False
    tail_cell_set = {
        str(x).strip()
        for x in uncertainty_policy.tail.get("tail_cells", ("E3:0.75", "E3:0.92", "E4"))
    }
    for tc in tail_cell_set:
        if tc == cell_id or tc == stage or tc == f"{stage}_{arrival_mode}":
            return True
        if ":" in tc:
            tc_stg, tc_rho_str = tc.split(":", 1)
            if _stages_equivalent_for_region(stage, tc_stg, arrival_mode) and rho_val is not None:
                try:
                    tc_rho = float(tc_rho_str)
                except ValueError:
                    continue
                if abs(float(rho_val) - tc_rho) <= 1e-9:
                    return True
    return False


def _selection_overall_decision(
    *,
    is_diagnostic_only: bool,
    has_uncovered_region: bool,
    open_cids: Sequence[str],
    tail_open_cids: Sequence[str],
    cell_decisions: Sequence[str],
    selection_contract: str | None = None,
) -> tuple[str, str]:
    """(evaluation_mode, adequacy_decision) of a SELECTION adequacy report.

    Under the v4 contract the "at least one tail open cell" requirement does not apply to G5
    (pre-DEV note §1, decision 2); every other requirement is unchanged.
    """
    needs_tail = not _check_selection_contract(selection_contract)
    if is_diagnostic_only:
        return "DIAGNOSTIC_ONLY_NOT_PREDICTIVE", "DIAGNOSTIC_ONLY_NOT_PREDICTIVE"
    if (
        has_uncovered_region
        or not open_cids
        or (needs_tail and not tail_open_cids)
        or any(d != "ADEQUATE_IN_DECLARED_REGION" for d in cell_decisions)
    ):
        return (
            "PREDICTIVE_QUEUE_SIMULATION",
            "NOT_ADEQUATE" if "NOT_ADEQUATE" in cell_decisions else "INCONCLUSIVE",
        )
    return "PREDICTIVE_QUEUE_SIMULATION", "ADEQUATE_IN_DECLARED_REGION"


def _combine_submetric_status(labels: Sequence[str]) -> str:
    """Combine submetric PASS/FAIL/INCONCLUSIVE labels without averaging."""
    if not labels:
        return "INCONCLUSIVE"
    if any(lbl == "FAIL" for lbl in labels):
        return "FAIL"
    if all(lbl == "PASS" for lbl in labels):
        return "PASS"
    return "INCONCLUSIVE"


def _partition_selection_cells(
    selection_records: Sequence[Mapping[str, Any]],
) -> tuple[
    list[str],
    dict[str, int],
    dict[str, int],
    dict[str, dict[str, Any]],
]:
    """Validate SELECTION records, count true completions, and partition runs into cells."""
    if not selection_records:
        raise ValueError("selection_records must not be empty")
    for idx, r in enumerate(selection_records):
        if not isinstance(r, Mapping):
            raise TypeError(f"selection_records[{idx}] must be a mapping")
        if str(r.get("split", "")).upper() == "FINAL":
            raise FinalSplitLeakageError(
                "SELECTION adequacy evaluation is forbidden from reading FINAL split"
            )
        if r.get("split") != "SELECTION":
            raise ValueError(
                f"selection_records[{idx}] must carry an explicit split='SELECTION' label"
            )
        if type(r.get("completed", True)) is not bool:
            raise ValueError(f"selection_records[{idx}].completed must be a boolean")
    expected_run_ids = sorted({str(r["run_id"]) for r in selection_records})
    completions_by_run: dict[str, int] = {}
    unresolved_by_run: dict[str, int] = {}
    cells_meta: dict[str, dict[str, Any]] = {}

    for rid in expected_run_ids:
        raw_r_recs = [r for r in selection_records if str(r["run_id"]) == rid]
        if not raw_r_recs:
            raise ValueError(f"SELECTION run {rid!r} has no records")
        actual_comp = sum(1 for r in raw_r_recs if bool(r.get("completed", True)))
        actual_unres = len(raw_r_recs) - actual_comp
        seen_att_idx: set[int] = set()
        seen_request_ids: set[str] = set()
        indexed_recs: list[tuple[int, float, str, Mapping[str, Any]]] = []
        for r_idx, r in enumerate(raw_r_recs):
            for count_key in ("completed_run_n", "completed_attempts"):
                if count_key in r and r[count_key] is not None:
                    raw_cnt = r[count_key]
                    if (
                        isinstance(raw_cnt, bool)
                        or not isinstance(raw_cnt, int)
                        or int(raw_cnt) != actual_comp
                    ):
                        raise ValueError(
                            f"SELECTION record {r_idx} in run_id={rid!r} declares "
                            f"{count_key}={raw_cnt!r} which contradicts actual completed "
                            f"record count {actual_comp}"
                        )
            att_raw = r.get("attempt_index", r_idx)
            if isinstance(att_raw, bool) or not isinstance(att_raw, int) or att_raw < 0:
                raise ValueError(
                    f"SELECTION record {r_idx} in run_id={rid!r} has invalid attempt_index={att_raw!r}"
                )
            if att_raw in seen_att_idx:
                raise ValueError(
                    f"Duplicate attempt_index={att_raw} in SELECTION run_id={rid!r}"
                )
            seen_att_idx.add(att_raw)
            arr_sort = float(r.get("arrival_s", r.get("planned_offset_s", 0.0)) or 0.0)
            req_sort = str(r.get("request_id", f"{rid}-req-{r_idx:05d}"))
            if req_sort in seen_request_ids:
                raise ValueError(f"Duplicate request_id={req_sort!r} in SELECTION run {rid!r}")
            seen_request_ids.add(req_sort)
            indexed_recs.append((att_raw, arr_sort, req_sort, r))
        indexed_recs.sort(key=lambda item: (item[0], item[1], item[2]))
        r_recs = [item[3] for item in indexed_recs]

        completions_by_run[rid] = actual_comp
        unresolved_by_run[rid] = actual_unres

        stage = str(r_recs[0].get("stage", "E3"))
        arr_mode = str(
            r_recs[0].get("arrival_mode", _infer_arrival_mode({"records": r_recs}, stage))
        )
        rho_raw = r_recs[0].get("rho_target", r_recs[0].get("rho_nominal"))
        rho_val = (
            _require_strict_float(rho_raw, f"{rid}.rho_target") if rho_raw is not None else None
        )
        explicit_cell = r_recs[0].get("operating_region_cell")
        for r_idx, r in enumerate(r_recs):
            r_stg = str(r.get("stage", stage))
            r_arr = str(r.get("arrival_mode", arr_mode))
            r_rho_raw = r.get("rho_target", r.get("rho_nominal"))
            r_rho = (
                _require_strict_float(r_rho_raw, f"{rid}[{r_idx}].rho_target")
                if r_rho_raw is not None
                else None
            )
            if (
                r_stg != stage
                or r_arr != arr_mode
                or (r_rho is None) != (rho_val is None)
                or (
                    r_rho is not None
                    and rho_val is not None
                    and abs(r_rho - rho_val) > 1e-9
                )
            ):
                raise ValueError(
                    f"Inconsistent stage/arrival_mode/rho_target within SELECTION run {rid!r}"
                )

        c_set = {int(r.get("c_adm", 1)) for r in r_recs if bool(r.get("completed", True))}
        cc_raw = r_recs[0].get("client_concurrency")
        if cc_raw is not None and not isinstance(cc_raw, bool):
            c_set.add(int(cc_raw))
        raw_cell_id = r_recs[0].get("cell_id")
        if explicit_cell is not None and str(explicit_cell).strip():
            cid = str(explicit_cell).strip()
        elif raw_cell_id is not None and str(raw_cell_id).strip():
            rc_str = str(raw_cell_id).strip()
            cid = rc_str if rc_str.startswith(f"{stage}:") else f"{stage}:{rc_str}"
        elif stage == "E2" or arr_mode in ("CONCURRENCY_CAP", "CLOSED_LOOP"):
            if cc_raw is not None and not isinstance(cc_raw, bool):
                cc_int = int(cc_raw)
                cid = f"{stage}:{arr_mode}:C={cc_int}"
            elif c_set and all(1 <= c <= 8 for c in c_set):
                cid = f"{stage}:{arr_mode}:C=1..8"
            elif c_set:
                cid = f"{stage}:{arr_mode}:C={min(c_set)}..{max(c_set)}"
            else:
                cid = f"{stage}:{arr_mode}:C=1..8"
        elif rho_val is not None:
            cid = f"{stage}:{arr_mode}:rho={rho_val:.2f}"
        else:
            cid = f"{stage}:{arr_mode}"

        c_entry = cells_meta.get(cid)
        if c_entry is None:
            cells_meta[cid] = {
                "cell_id": cid,
                "stage": stage,
                "arrival_mode": arr_mode,
                "rho_target": rho_val,
                "run_ids": [rid],
                "records_by_run": {rid: r_recs},
                "c_adm_values": set(c_set),
            }
        else:
            c_rho = c_entry["rho_target"]
            if (
                c_entry["stage"] != stage
                or c_entry["arrival_mode"] != arr_mode
                or (c_rho is None) != (rho_val is None)
                or (
                    c_rho is not None
                    and rho_val is not None
                    and abs(float(c_rho) - float(rho_val)) > 1e-9
                )
            ):
                raise ValueError(
                    f"Inconsistent stage/arrival_mode/rho_target within SELECTION cell {cid!r}"
                )
            c_entry["run_ids"].append(rid)
            c_entry["records_by_run"][rid] = r_recs
            c_entry["c_adm_values"].update(c_set)

    return expected_run_ids, completions_by_run, unresolved_by_run, cells_meta


def evaluate_selection_adequacy(
    selection_records: Sequence[Mapping[str, Any]],
    *,
    selection_report: Any,
    length_model: LengthModel,
    s0_fit: Any,
    queue_policy: QueuePolicy,
    uncertainty_policy: UncertaintyPolicy,
    deadlines_s: Sequence[float],
    train_split_sha256: str,
    selection_split_sha256: str,
    fitted_model_sha256: str | None = None,
    declared_operating_region: Sequence[str] = (
        "E2:CONCURRENCY_CAP:C=1..8",
        "E3:POISSON_RHO:rho=0.40..0.75",
    ),
    selection_bundles: Sequence[Mapping[str, Any]] | None = None,
    selection_contract: str | None = None,
) -> dict[str, Any]:
    """Evaluate Model A end-to-end pipeline adequacy on SELECTION across the declared operating region (§15–§16).

    - Uses the queueing pipeline's simulated latency distribution (`simulate_scenario_serial` or
      `simulate_scenario_state` over `QueueScenario` built via `build_queue_scenario`), never
      measuring empirical quantiles/CDFs of request-level expected values or falling back to
      measured `wait_s` when `predicted_wait_s` is absent.
    - Labels `DIAGNOSTIC_REPLAY` as `DIAGNOSTIC_ONLY_NOT_PREDICTIVE` and refuses to certify
      `ADEQUATE_IN_DECLARED_REGION` unless `queue_policy.arrival_source == "FROZEN_CONCRETE_SCHEDULE"`.
    - Computes observed statistics on the actual resampled block indices via `_RunT10Data` and
      counts completed/unresolved attempts directly from source records (rejecting fake
      `completed_run_n` declarations).
    - Evaluates `coverage_80` and `coverage_90` separately using exact online mixture quantiles
      (`_online_mixture_quantile` at 0.10/0.90 and 0.05/0.95), evaluates every deadline in
      `deadlines_s` separately via `_evaluate_deadline_metric`, and evaluates each cell in
      `declared_operating_region` separately.
    """
    if not isinstance(queue_policy, QueuePolicy):
        raise TypeError("queue_policy must be a QueuePolicy")
    if not isinstance(uncertainty_policy, UncertaintyPolicy):
        raise TypeError("uncertainty_policy must be an UncertaintyPolicy")
    if (
        isinstance(declared_operating_region, (str, bytes))
        or not isinstance(declared_operating_region, Sequence)
        or not declared_operating_region
        or not all(isinstance(x, str) and x.strip() for x in declared_operating_region)
    ):
        raise ValueError("declared_operating_region must be a non-empty sequence of strings")
    is_v4_contract = _check_selection_contract(selection_contract)
    if is_v4_contract and tuple(declared_operating_region) != V4_G5_DECLARED_OPERATING_REGION:
        # Pre-DEV note §1, decision 4: the v4 call passes RHO040/075/092 explicitly; no code default.
        raise ValueError(
            f"the v4 G5 declared region must be {V4_G5_DECLARED_OPERATING_REGION}, "
            f"got {tuple(declared_operating_region)}"
        )
    eff_deadlines = tuple(float(d) for d in deadlines_s)
    if not eff_deadlines or any(not math.isfinite(d) or d <= 0.0 for d in eff_deadlines):
        raise ValueError("deadlines_s must be a non-empty sequence of positive finite floats")

    expected_run_ids, all_comp_by_run, all_unres_by_run, cells_meta = _partition_selection_cells(
        selection_records
    )
    if len(expected_run_ids) < uncertainty_policy.min_clusters_for_decision:
        raise ValueError(
            f"SELECTION adequacy requires >= {uncertainty_policy.min_clusters_for_decision} "
            f"runs, got {len(expected_run_ids)}"
        )
    if queue_policy.arrival_source == "FROZEN_CONCRETE_SCHEDULE":
        for cell in cells_meta.values():
            if cell["arrival_mode"] in ("POISSON_RHO", "PERIODIC_POISSON"):
                for rid in cell["run_ids"]:
                    if rid not in queue_policy.final_schedule_sha256_by_run:
                        raise ManifestIntegrityError(
                            f"Missing frozen SELECTION schedule anchor for run_id={rid!r}; "
                            "supply the pre-capture schedule digest, not a post-hoc hash"
                        )

    win_m: ServiceModel = selection_report.winning_model
    s0_model: ServiceModel | None = getattr(s0_fit, "s0_model", None)
    try:
        s0_identity: Mapping[str, Any] | None = (
            s0_identity_payload(s0_fit) if s0_fit is not None else None
        )
    except TypeError:
        s0_identity = getattr(s0_fit, "s0_identity", None) or (
            s0_fit.get("s0_identity") if isinstance(s0_fit, Mapping) else None
        )
    eff_fitted_sha = compute_fitted_model_sha256(selection_report, length_model, s0_fit)
    if fitted_model_sha256 is not None and fitted_model_sha256 != eff_fitted_sha:
        raise ValueError("fitted_model_sha256 does not match the fitted SELECTION models")
    # WP5 Q1-state record §5 item 1, option (b) (2026-11-11): the frozen contract alone activates
    # Q1-state; the winner's feature set (with or without q_adm) is the contract's state subset.
    q1_state_active = (
        str(queue_policy.q1_state_contract.get("status", "UNSUPPORTED")) == "FROZEN_WP5"
    )
    pipeline_abstraction = "Q1-state" if q1_state_active else "Q1-serial"
    is_diagnostic_only = queue_policy.arrival_source != "FROZEN_CONCRETE_SCHEDULE"

    bundles_by_run: dict[str, Mapping[str, Any]] = {}
    if selection_bundles is not None:
        for b in selection_bundles:
            if isinstance(b, Mapping) and b.get("run_id") is not None:
                bundles_by_run[str(b["run_id"])] = b

    svc_quant_cache: dict[tuple[Any, ...], tuple[float, float, float, float, float]] = {}
    # Plan D Task 3: one cached sampler per (kernel, planned load); the winner's carries the cell's
    # rho_target (a *_rho winner without one is refused). S0 is a base-family kernel (fit_s0) and
    # never reads rho_nom. The length PMF cache is shared (the length model never reads rho).
    pmf_cache: dict[tuple[Any, ...], Any] = {}
    win_samplers: dict[tuple[float, ...], CachedServiceSampler] = {}
    s0_sampler: CachedServiceSampler | None = (
        CachedServiceSampler(s0_model, length_model, rho_target=None, pmf_cache=pmf_cache)
        if s0_model is not None
        else None
    )

    def _win_sampler(rho_target: float | None) -> CachedServiceSampler:
        rk = _rho_key(win_m, rho_target)
        sampler = win_samplers.get(rk)
        if sampler is None:
            sampler = CachedServiceSampler(win_m, length_model, rho_target=rho_target, pmf_cache=pmf_cache)
            win_samplers[rk] = sampler
        return sampler

    ref_cutoff_s = float(uncertainty_policy.near_zero["reference_cutoff_s"])
    cell_states: dict[str, dict[str, Any]] = {}

    for cid in sorted(cells_meta.keys()):
        c_meta = cells_meta[cid]
        stage = str(c_meta["stage"])
        arr_mode = str(c_meta["arrival_mode"])
        rho_val = c_meta["rho_target"]
        c_run_ids = sorted(c_meta["run_ids"])
        is_open_arrival = arr_mode in ("POISSON_RHO", "PERIODIC_POISSON")
        is_tail_cell = _is_tail_selection_cell(
            cell_id=cid,
            stage=stage,
            arrival_mode=arr_mode,
            rho_val=rho_val,
            uncertainty_policy=uncertainty_policy,
            selection_contract=selection_contract,
        )

        run_t10_by_id: dict[str, _RunT10Data] = {}
        run_blocks_by_id: dict[str, RunBlocks] = {}
        q1_by_run: dict[str, dict[str, Any]] = {}
        c_adm_pairs_by_level: dict[int, dict[str, list[tuple[float, float]]]] = {}

        for rid in c_run_ids:
            r_recs = c_meta["records_by_run"][rid]
            cf_list: list[bool] = []
            s_obs_list: list[float] = []
            onl_mean_list: list[float] = []
            cov80_list: list[float] = []
            cov90_list: list[float] = []
            w_obs_list: list[float] = []
            t_obs_list: list[float] = []
            dl_lo_map: dict[str, list[float]] = {f"{d:.6f}": [] for d in eff_deadlines}
            dl_hi_map: dict[str, list[float]] = {f"{d:.6f}": [] for d in eff_deadlines}

            for r in r_recs:
                is_comp = bool(r.get("completed", True))
                cf_list.append(is_comp)
                if is_comp:
                    s_val = _require_strict_float(r.get("service_s"), f"{rid}.service_s")
                    w_val = _require_strict_float(r.get("wait_s", 0.0), f"{rid}.wait_s")
                    t_val = _require_strict_float(
                        r.get("total_s", w_val + s_val), f"{rid}.total_s"
                    )
                    lin = int(r["input_tokens"])
                    tc = str(r.get("task_class", "SYNTHETIC_RETRIEVAL"))
                    gm = str(r.get("generation_mode", "NATURAL_EOS"))
                    c_adm = int(r.get("c_adm", 1))
                    q_adm = int(r.get("q_adm", 0))
                    m_cap = validate_output_token_count(r["output_max_tokens"], cap=True)
                    om_val, q05_v, q10_v, q90_v, q95_v = _online_coverage_quantiles(
                        win_m, length_model, svc_quant_cache,
                        {"input_tokens": lin, "task_class": tc, "generation_mode": gm},
                        {"c_adm": c_adm, "q_adm": q_adm}, m_cap, rho_val,
                    )
                    c80_hit = 1.0 if (q10_v - 1e-12 <= s_val <= q90_v + 1e-12) else 0.0
                    c90_hit = 1.0 if (q05_v - 1e-12 <= s_val <= q95_v + 1e-12) else 0.0
                    s_obs_list.append(s_val)
                    onl_mean_list.append(om_val)
                    cov80_list.append(c80_hit)
                    cov90_list.append(c90_hit)
                    w_obs_list.append(w_val)
                    t_obs_list.append(t_val)
                    c_adm_pairs_by_level.setdefault(c_adm, {}).setdefault(rid, []).append(
                        (s_val, om_val)
                    )
                    for d_v in eff_deadlines:
                        dk = f"{d_v:.6f}"
                        # Gap 7, option 7-1 (2026-11-11): inclusive, exact, no tolerance (= evaluate_final).
                        met = 1.0 if t_val <= d_v else 0.0
                        dl_lo_map[dk].append(met)
                        dl_hi_map[dk].append(met)
                else:
                    s_obs_list.append(0.0)
                    onl_mean_list.append(0.0)
                    cov80_list.append(0.0)
                    cov90_list.append(0.0)
                    w_obs_list.append(float("inf"))
                    t_obs_list.append(float("inf"))
                    for d_v in eff_deadlines:
                        dk = f"{d_v:.6f}"
                        dl_lo_map[dk].append(0.0)
                        dl_hi_map[dk].append(1.0)

            has_group_keys = any(r.get("group_key") is not None for r in r_recs)
            g_keys = [r.get("group_key") for r in r_recs] if has_group_keys else None
            run_t10_by_id[rid] = _RunT10Data(
                run_id=rid,
                completed_flags=cf_list,
                s_obs_by_idx=s_obs_list,
                onl_mean_by_idx=onl_mean_list,
                cov80_by_idx=cov80_list,
                cov90_by_idx=cov90_list,
                w_obs_by_idx=w_obs_list,
                t_obs_by_idx=t_obs_list,
                dl_lo_by_idx=dl_lo_map,
                dl_hi_by_idx=dl_hi_map,
                group_keys=g_keys,
            )
            run_blocks_by_id[rid] = build_run_blocks(
                rid,
                (cid,),
                range(len(r_recs)),
                block_size=uncertainty_policy.primary_block_size,
                group_keys=g_keys,
            )

            if is_open_arrival:
                raw_bundle = bundles_by_run.get(rid)
                if raw_bundle is None:
                    has_concrete_offsets = all(
                        r.get("planned_offset_s") is not None
                        or r.get("scheduled_offset_s") is not None
                        for r in r_recs
                    )
                    if not has_concrete_offsets:
                        if queue_policy.arrival_source == "FROZEN_CONCRETE_SCHEDULE":
                            raise ManifestIntegrityError(
                                f"FROZEN_CONCRETE_SCHEDULE requires explicit planned_offset_s/"
                                f"scheduled_offset_s on SELECTION records for run_id={rid!r}; "
                                "cannot fall back to measured arrival_s or wait_s"
                            )
                        is_diagnostic_only = True
                        raw_bundle = {
                            "run_id": rid,
                            "model_id": str(r_recs[0].get("model_id", "main7b")),
                            "stage": stage,
                            "arrival_mode": arr_mode,
                            "rho_target": rho_val,
                            "records": r_recs,
                        }
                    else:
                        sched_rows = [
                            {
                                "attempt_index": int(r.get("attempt_index", idx)),
                                "request_id": str(r.get("request_id", f"{rid}-req-{idx:05d}")),
                                "phase": str(r.get("phase", "MEASUREMENT")),
                                "planned_offset_s": _require_strict_float(
                                    r["planned_offset_s"]
                                    if r.get("planned_offset_s") is not None
                                    else r["scheduled_offset_s"],
                                    f"{rid}[{idx}].planned_offset_s",
                                ),
                                "input_tokens": int(r["input_tokens"]),
                                "output_max_tokens": validate_output_token_count(
                                    r["output_max_tokens"], cap=True
                                ),
                                "task_class": str(r.get("task_class", "SYNTHETIC_RETRIEVAL")),
                                "generation_mode": str(r.get("generation_mode", "NATURAL_EOS")),
                            }
                            for idx, r in enumerate(r_recs)
                        ]
                        sched_sha = canonical_schedule_rows_sha256(sched_rows)
                        raw_bundle = {
                            "run_id": rid,
                            "model_id": str(r_recs[0].get("model_id", "main7b")),
                            "stage": stage,
                            "arrival_mode": arr_mode,
                            "rho_target": rho_val,
                            "planned_rate_rps": r_recs[0].get(
                                "planned_rate_rps", r_recs[0].get("actual_lambda_rps")
                            ),
                            "schedule_sha256": str(r_recs[0].get("schedule_sha256") or sched_sha),
                            "planned_schedule": sched_rows,
                            "records": r_recs,
                            "drain_evidence": _run_level_drain_evidence(r_recs, run_id=rid),
                        }
                run_qp = queue_policy

                sc = build_queue_scenario(raw_bundle, queue_policy=run_qp)
                if sc.arrival_source != "FROZEN_CONCRETE_SCHEDULE":
                    is_diagnostic_only = True
                ic_ok, ic_reason = initial_condition_support(sc)

                if not ic_ok:
                    # Gap 8B (option 8B-1): no verified drained empty start -> no Q1 number.
                    q_pred = _unsupported_queue_ladder_entry(
                        pipeline_abstraction, "UNSUPPORTED_INITIAL_CONDITION", str(ic_reason)
                    )
                elif pipeline_abstraction == "Q1-state":
                    win_sampler = _win_sampler(rho_val)
                    try:
                        q_pred = dict(
                            simulate_scenario_state(
                                sc,
                                lambda att, c_sim, q_sim, rng_i, _smp=win_sampler: _smp.online(
                                    att, int(c_sim), int(q_sim), rng_i
                                ),
                                policy=run_qp,
                                deadlines_s=eff_deadlines,
                                kernel_uses_q_adm=bool(win_m.uses_q_adm),
                            ).to_payload()
                        )
                    except UnsupportedStateError as exc:
                        q_pred = _unsupported_queue_ladder_entry(
                            "Q1-state", "UNSUPPORTED_STATE_OUT_OF_SUPPORT", str(exc)
                        )
                elif s0_model is None:
                    q_pred = _unsupported_queue_ladder_entry(
                        "Q1-serial", "UNSUPPORTED_S0", "S0 model is None"
                    )
                else:
                    missing_s0_marks: list[tuple[str, int, int, str]] = []
                    if isinstance(s0_identity, Mapping):
                        all_planned = (
                            sc.warmup_attempts + sc.measurement_attempts
                            if run_qp.initial_condition == "FROZEN_WARMUP_PREFIX_MIN"
                            else sc.measurement_attempts
                        )
                        for att in all_planned:
                            if not is_s0_mark_supported(
                                s0_identity,
                                generation_mode=att.generation_mode,
                                input_tokens=att.input_tokens,
                                output_max_tokens=att.output_max_tokens,
                                task_class=att.task_class,
                            ):
                                mk = (
                                    att.generation_mode,
                                    att.input_tokens,
                                    att.output_max_tokens,
                                    normalize_task_class(att.task_class),
                                )
                                if mk not in missing_s0_marks:
                                    missing_s0_marks.append(mk)
                    if missing_s0_marks:
                        q_pred = _unsupported_queue_ladder_entry(
                            "Q1-serial",
                            "UNSUPPORTED_S0_SUPPORT",
                            f"Planned workload mark outside S0 support: {missing_s0_marks}",
                        )
                    else:
                        q_pred = dict(
                            simulate_scenario_serial(
                                sc,
                                lambda att, rng_i, _s0=s0_sampler: _s0.online(att, 1, 0, rng_i),
                                policy=run_qp,
                                deadlines_s=eff_deadlines,
                            ).to_payload()
                        )
                q1_by_run[rid] = q_pred

        cell_states[cid] = {
            "meta": c_meta,
            "is_open_arrival": is_open_arrival,
            "is_tail_cell": is_tail_cell,
            "run_t10_by_id": run_t10_by_id,
            "run_blocks_by_id": run_blocks_by_id,
            "q1_by_run": q1_by_run,
            "c_adm_pairs_by_level": c_adm_pairs_by_level,
        }

    # Evaluate across-cell rho-axis queue residual pattern rule for open-arrival cells
    rho_items: list[tuple[float, str]] = []
    for cid, cst in cell_states.items():
        if cst["is_open_arrival"] and cst["meta"]["rho_target"] is not None:
            rho_items.append((float(cst["meta"]["rho_target"]), cid))
    rho_items.sort(key=lambda pair: pair[0])

    rho_flagged_by_cid: dict[str, list[dict[str, Any]]] = {cid: [] for cid in cell_states}
    if len(rho_items) >= 2:
        for pred_field, obs_kind in (("mean_wait_s", "w"), ("mean_total_s", "t")):
            ordered_rho_entries: list[tuple[str, list[tuple[float, int]]]] = []
            for _rho_v, cid in rho_items:
                cst = cell_states[cid]
                rt_map: Mapping[str, _RunT10Data] = cst["run_t10_by_id"]
                q1_map: Mapping[str, Mapping[str, Any]] = cst["q1_by_run"]
                rep_pairs: list[tuple[float, int]] = []
                for rid in sorted(rt_map.keys()):
                    r_dat = rt_map[rid]
                    n_c = r_dat.completed_attempts
                    r_p = q1_map.get(rid)
                    if (
                        n_c <= 0
                        or r_p is None
                        or r_p.get("status") != "SIMULATED"
                        or r_p.get(pred_field) is None
                    ):
                        continue
                    src_arr = r_dat.w_obs_by_idx if obs_kind == "w" else r_dat.t_obs_by_idx
                    obs_m = (
                        math.fsum(
                            v
                            for v, cf in zip(src_arr, r_dat.completed_flags, strict=True)
                            if cf
                        )
                        / n_c
                    )
                    if obs_m >= ref_cutoff_s:
                        pred_m = float(r_p[pred_field])
                        rep_pairs.append(((pred_m - obs_m) / obs_m, n_c))
                ordered_rho_entries.append((cid, rep_pairs))
            rho_res = evaluate_residual_pattern_rule(
                ordered_rho_entries, policy=uncertainty_policy
            )
            for pair_info in rho_res["adjacent_biased_strata"]:
                tagged = {**pair_info, "model": pipeline_abstraction, "metric": pred_field}
                rho_flagged_by_cid[str(pair_info["first_stratum"])].append(tagged)
                rho_flagged_by_cid[str(pair_info["second_stratum"])].append(tagged)

    cells_payload: dict[str, dict[str, Any]] = {}
    for cid in sorted(cell_states.keys()):
        cst = cell_states[cid]
        c_meta = cst["meta"]
        is_open_arrival = bool(cst["is_open_arrival"])
        is_tail_cell = bool(cst["is_tail_cell"])
        run_t10_map: dict[str, _RunT10Data] = cst["run_t10_by_id"]
        run_blocks_map: dict[str, RunBlocks] = cst["run_blocks_by_id"]
        q1_by_run = cst["q1_by_run"]
        sorted_rbs = tuple(run_blocks_map[rid] for rid in sorted(run_blocks_map.keys()))
        comp_by_run = {rid: r_dat.completed_attempts for rid, r_dat in run_t10_map.items()}
        unres_by_run = {rid: r_dat.unresolved_attempts for rid, r_dat in run_t10_map.items()}

        cell_seed = derive_bootstrap_seed(
            uncertainty_policy.base_seed, cid, f"b={uncertainty_policy.primary_block_size}"
        )

        def _make_obs_mean_fn(
            field_kind: str, _rt_map: Mapping[str, _RunT10Data] = run_t10_map
        ) -> Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None]:
            def _fn(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
                if not draws:
                    return None
                vals: list[float] = []
                for r_id, idxs in draws:
                    v = _rt_map[r_id].draw_mean(idxs, field_kind)
                    if v is None:
                        return None
                    vals.append(v)
                return math.fsum(vals) / len(vals)

            return _fn

        def _make_obs_quantile_fn(
            series_kind: str, q_pos: int, _rt_map: Mapping[str, _RunT10Data] = run_t10_map
        ) -> Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None]:
            def _fn(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
                if not draws:
                    return None
                vals: list[float] = []
                for r_id, idxs in draws:
                    q_tup = _rt_map[r_id].draw_quantiles(idxs, series_kind)
                    qv = q_tup[q_pos]
                    if qv is None:
                        return None
                    vals.append(qv)
                return math.fsum(vals) / len(vals)

            return _fn

        def _make_obs_dl_fn(
            dk: str, bound_kind: str, _rt_map: Mapping[str, _RunT10Data] = run_t10_map
        ) -> Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None]:
            def _fn(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
                if not draws:
                    return None
                vals: list[float] = []
                for r_id, idxs in draws:
                    v = _rt_map[r_id].draw_deadline_bound(idxs, dk, bound_kind)
                    if v is None:
                        return None
                    vals.append(v)
                return math.fsum(vals) / len(vals)

            return _fn

        def _make_pred_run_field_fn(
            pred_map: Mapping[str, Mapping[str, Any]], field_name: str
        ) -> Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None]:
            def _fn(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
                if not draws:
                    return None
                vals: list[float] = []
                for r_id, _idxs in draws:
                    r_p = pred_map.get(r_id)
                    if r_p is None or r_p.get(field_name) is None:
                        return None
                    vals.append(float(r_p[field_name]))
                return math.fsum(vals) / len(vals)

            return _fn

        def _make_pred_dl_met_fn(
            pred_map: Mapping[str, Mapping[str, Any]], d_val_f: float
        ) -> Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None]:
            dk_g = f"{d_val_f:g}"
            dk_6 = f"{d_val_f:.6f}"

            def _fn(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
                if not draws:
                    return None
                vals: list[float] = []
                for r_id, _idxs in draws:
                    r_p = pred_map.get(r_id)
                    if r_p is None:
                        return None
                    miss_map = r_p.get("miss_prob_by_deadline") or {}
                    miss_v = miss_map.get(dk_g, miss_map.get(dk_6))
                    if miss_v is None:
                        return None
                    vals.append(1.0 - float(miss_v))
                return math.fsum(vals) / len(vals)

            return _fn

        # Within-cell c_adm residual pattern rule
        cadm_levels_map: dict[int, dict[str, list[tuple[float, float]]]] = cst[
            "c_adm_pairs_by_level"
        ]
        ordered_cadm_entries: list[tuple[str, list[tuple[float, int]]]] = []
        for c_lvl in sorted(cadm_levels_map.keys()):
            rep_biases: list[tuple[float, int]] = []
            for rid in sorted(cadm_levels_map[c_lvl].keys()):
                pairs = cadm_levels_map[c_lvl][rid]
                if pairs:
                    obs_c = math.fsum(p[0] for p in pairs) / len(pairs)
                    pred_c = math.fsum(p[1] for p in pairs) / len(pairs)
                    if obs_c >= ref_cutoff_s:
                        rep_biases.append(((pred_c - obs_c) / obs_c, len(pairs)))
            ordered_cadm_entries.append((f"c_adm={c_lvl}", rep_biases))
        cadm_res = evaluate_residual_pattern_rule(
            ordered_cadm_entries, policy=uncertainty_policy
        )
        rho_pairs = rho_flagged_by_cid.get(cid, [])
        adj_biased = [*cadm_res["adjacent_biased_strata"], *rho_pairs]
        res_flagged = bool(cadm_res["flagged"] or rho_pairs)
        res_target_entry = {
            "status": "FAIL" if res_flagged else "PASS",
            "flagged": res_flagged,
            "adjacent_biased_strata": adj_biased,
            "c_adm_axis_adjacent_levels": list(cadm_res["adjacent_biased_strata"]),
            "rho_axis_adjacent_strata": list(rho_pairs),
        }

        svc_mean_ev = _serialize_metric_eval_dict(
            evaluate_near_zero_or_relative_metric(
                sorted_rbs,
                observed_fn=_make_obs_mean_fn("s_obs"),
                predicted_fn=_make_obs_mean_fn("onl_mean"),
                metric_kind="mean",
                completions_by_run=comp_by_run,
                unresolved_by_run=unres_by_run,
                policy=uncertainty_policy,
                seed=cell_seed,
                cell_id=cid,
                run_sensitivity=True,
            )
        )
        cov80_ev = _evaluate_coverage_metric(
            sorted_rbs,
            observed_cov_fn=_make_obs_mean_fn("cov80"),
            nominal=0.80,
            completions_by_run=comp_by_run,
            unresolved_by_run=unres_by_run,
            policy=uncertainty_policy,
            seed=cell_seed,
            cell_id=cid,
        )
        cov90_ev = _evaluate_coverage_metric(
            sorted_rbs,
            observed_cov_fn=_make_obs_mean_fn("cov90"),
            nominal=0.90,
            completions_by_run=comp_by_run,
            unresolved_by_run=unres_by_run,
            policy=uncertainty_policy,
            seed=cell_seed,
            cell_id=cid,
        )
        cov80_status = str(cov80_ev["label"])
        cov90_status = str(cov90_ev["label"])
        cov_combined_status = _combine_submetric_status((cov80_status, cov90_status))
        rep_cov_ev = cov90_ev if cov80_status == "PASS" and cov90_status != "PASS" else cov80_ev
        cov_target_entry = {
            "status": cov_combined_status,
            "observed_point": float(rep_cov_ev["observed_point"]),
            "predicted_point": float(rep_cov_ev["predicted_point"]),
            "tolerance": float(rep_cov_ev["tolerance"]),
            "interval": dict(rep_cov_ev["interval"]),
            "by_level": {
                "coverage_80": {
                    "status": cov80_status,
                    "nominal": 0.80,
                    "observed_point": float(cov80_ev["observed_point"]),
                    "predicted_point": 0.80,
                    "tolerance": float(cov80_ev["tolerance"]),
                    "interval": dict(cov80_ev["interval"]),
                    "reasons": list(cov80_ev["reasons"]),
                },
                "coverage_90": {
                    "status": cov90_status,
                    "nominal": 0.90,
                    "observed_point": float(cov90_ev["observed_point"]),
                    "predicted_point": 0.90,
                    "tolerance": float(cov90_ev["tolerance"]),
                    "interval": dict(cov90_ev["interval"]),
                    "reasons": list(cov90_ev["reasons"]),
                },
            },
        }

        if is_open_arrival:
            sim_ok = bool(q1_by_run) and all(
                r_p.get("status") == "SIMULATED" for r_p in q1_by_run.values()
            )
            if not sim_ok:
                if any(
                    r_p.get("status") == "UNSUPPORTED_INITIAL_CONDITION"
                    for r_p in q1_by_run.values()
                ):
                    na_status = "UNSUPPORTED_INITIAL_CONDITION"
                else:
                    na_status = (
                        "UNSUPPORTED_S0"
                        if pipeline_abstraction == "Q1-serial"
                        else "UNSUPPORTED_STATE_CONTRACT"
                    )
                cell_targets = {
                    "service_mean": {
                        "status": str(svc_mean_ev["label"]),
                        "observed_point": float(svc_mean_ev["observed_point"]),
                        "predicted_point": float(svc_mean_ev["predicted_point"]),
                        "tolerance": float(svc_mean_ev["tolerance"]),
                        "interval": dict(svc_mean_ev["interval"]),
                    },
                    "mean_latency": {"status": na_status, "interval": None},
                    "p95_latency": {"status": na_status, "interval": None},
                    "p99_latency": {"status": na_status, "interval": None},
                    "deadline_completion_probability": {
                        "status": na_status,
                        "interval": None,
                        "by_deadline": {},
                    },
                    "calibration_coverage": cov_target_entry,
                    "residual_diagnostics": res_target_entry,
                }
                cell_adequacy = na_status
            else:
                se_t_vals = [
                    float(p["mc_se_total_s"])
                    for p in q1_by_run.values()
                    if p.get("mc_se_total_s") is not None
                ]
                mc_se_t = (
                    math.sqrt(math.fsum(v * v for v in se_t_vals)) / len(q1_by_run)
                    if len(se_t_vals) == len(q1_by_run)
                    else None
                )
                mt_ev = _serialize_metric_eval_dict(
                    evaluate_near_zero_or_relative_metric(
                        sorted_rbs,
                        observed_fn=_make_obs_mean_fn("t"),
                        predicted_fn=_make_pred_run_field_fn(q1_by_run, "mean_total_s"),
                        metric_kind="mean",
                        completions_by_run=comp_by_run,
                        unresolved_by_run=unres_by_run,
                        mc_se_s=mc_se_t,
                        policy=uncertainty_policy,
                        seed=cell_seed,
                        cell_id=cid,
                        run_sensitivity=True,
                    )
                )
                p95t_ev = _serialize_metric_eval_dict(
                    evaluate_near_zero_or_relative_metric(
                        sorted_rbs,
                        observed_fn=_make_obs_quantile_fn("t", 1),
                        predicted_fn=_make_pred_run_field_fn(q1_by_run, "p95_total_s"),
                        metric_kind="p95",
                        completions_by_run=comp_by_run,
                        unresolved_by_run=unres_by_run,
                        policy=uncertainty_policy,
                        seed=cell_seed,
                        cell_id=cid,
                        run_sensitivity=True,
                    )
                )
                p99t_ev = _serialize_metric_eval_dict(
                    evaluate_tail_p99_metric(
                        sorted_rbs,
                        observed_p99_fn=_make_obs_quantile_fn("t", 2),
                        predicted_p99_fn=_make_pred_run_field_fn(q1_by_run, "p99_total_s"),
                        is_tail_cell=is_tail_cell,
                        completions_by_run=comp_by_run,
                        unresolved_by_run=unres_by_run,
                        mc_se_s=mc_se_t,
                        policy=uncertainty_policy,
                        seed=cell_seed,
                        cell_id=cid,
                        run_sensitivity=True,
                    )
                )
                by_deadline_map: dict[str, dict[str, Any]] = {}
                for d_v in eff_deadlines:
                    dk = f"{d_v:.6f}"
                    dl_ev = _evaluate_deadline_metric(
                        sorted_rbs,
                        obs_lo_fn=_make_obs_dl_fn(dk, "lower"),
                        obs_hi_fn=_make_obs_dl_fn(dk, "upper"),
                        pred_met_fn=_make_pred_dl_met_fn(q1_by_run, d_v),
                        deadline_key=dk,
                        completions_by_run=comp_by_run,
                        policy=uncertainty_policy,
                        seed=cell_seed,
                        cell_id=cid,
                    )
                    iv_lo = dict(dl_ev["interval"])
                    iv_hi = dict(dl_ev["upper_bound_error_interval"])
                    if any(iv[k] is None for iv in (iv_lo, iv_hi) for k in ("lower", "upper")):
                        # F13 (signed FEWER_SELECTION_RUNS record of 2026-12-09 §2, G5 on the runs present):
                        # a cell with fewer runs than the decision minimum has no interval bounds; the label
                        # (dl_ev["label"]) is unchanged and the displayed interval is the lower-error one,
                        # the branch taken on a tie below
                        gov_iv = iv_lo
                    else:
                        lo_span = max(abs(float(iv_lo["lower"])), abs(float(iv_lo["upper"])))
                        hi_span = max(abs(float(iv_hi["lower"])), abs(float(iv_hi["upper"])))
                        gov_iv = iv_hi if hi_span > lo_span else iv_lo
                    by_deadline_map[f"deadline_{dk}"] = {
                        "status": str(dl_ev["label"]),
                        "deadline_s": float(d_v),
                        "observed_point": float(dl_ev["observed_lower_point"]),
                        "observed_upper_point": float(dl_ev["observed_upper_point"]),
                        "predicted_point": float(dl_ev["predicted_point"]),
                        "tolerance": float(dl_ev["tolerance"]),
                        "interval": gov_iv,
                        "interval_lower": iv_lo,
                        "interval_upper": iv_hi,
                        "reasons": list(dl_ev["reasons"]),
                    }
                dl_statuses = [str(v["status"]) for v in by_deadline_map.values()]
                dl_combined_status = _combine_submetric_status(dl_statuses)
                rep_dl_entry = next(
                    (v for v in by_deadline_map.values() if v["status"] != "PASS"),
                    next(iter(by_deadline_map.values())),
                )
                dl_target_entry = {
                    "status": dl_combined_status,
                    "observed_point": float(rep_dl_entry["observed_point"]),
                    "predicted_point": float(rep_dl_entry["predicted_point"]),
                    "tolerance": float(rep_dl_entry["tolerance"]),
                    "interval": dict(rep_dl_entry["interval"]),
                    "by_deadline": by_deadline_map,
                }
                if is_tail_cell:
                    p99_target_entry: dict[str, Any] = {
                        "status": str(p99t_ev["label"]),
                        "observed_point": float(p99t_ev["observed_point"]),
                        "predicted_point": float(p99t_ev["predicted_point"]),
                        "tolerance": float(p99t_ev["tolerance"]),
                        "min_completions_per_run": min(comp_by_run.values()),
                        "observed_relative_half_width": float(
                            p99t_ev["observed_relative_half_width"]
                        )
                        if p99t_ev.get("observed_relative_half_width") is not None
                        else 1.0,
                        "interval": dict(p99t_ev["interval"]),
                    }
                else:
                    p99_target_entry = {
                        "status": "NOT_TAIL_CELL",
                        "observed_point": float(p99t_ev["observed_point"]),
                        "predicted_point": float(p99t_ev["predicted_point"]),
                        "tolerance": None,
                        "min_completions_per_run": min(comp_by_run.values()),
                        "observed_relative_half_width": None,
                        "interval": None,
                    }
                cell_targets = {
                    "service_mean": {
                        "status": str(svc_mean_ev["label"]),
                        "observed_point": float(svc_mean_ev["observed_point"]),
                        "predicted_point": float(svc_mean_ev["predicted_point"]),
                        "tolerance": float(svc_mean_ev["tolerance"]),
                        "interval": dict(svc_mean_ev["interval"]),
                    },
                    "mean_latency": {
                        "status": str(mt_ev["label"]),
                        "observed_point": float(mt_ev["observed_point"]),
                        "predicted_point": float(mt_ev["predicted_point"]),
                        "tolerance": float(mt_ev["tolerance"]),
                        "interval": dict(mt_ev["interval"]),
                    },
                    "p95_latency": {
                        "status": str(p95t_ev["label"]),
                        "observed_point": float(p95t_ev["observed_point"]),
                        "predicted_point": float(p95t_ev["predicted_point"]),
                        "tolerance": float(p95t_ev["tolerance"]),
                        "interval": dict(p95t_ev["interval"]),
                    },
                    "p99_latency": p99_target_entry,
                    "deadline_completion_probability": dl_target_entry,
                    "calibration_coverage": cov_target_entry,
                    "residual_diagnostics": res_target_entry,
                }
                lbl_map: dict[str, str] = {
                    "service_mean": str(svc_mean_ev["label"]),
                    "mean_latency": str(mt_ev["label"]),
                    "p95_latency": str(p95t_ev["label"]),
                    "p99_latency": str(p99t_ev["label"]),
                    "coverage_80": cov80_status,
                    "coverage_90": cov90_status,
                }
                for dk_k, dk_v in by_deadline_map.items():
                    lbl_map[dk_k] = str(dk_v["status"])
                cell_adequacy = combine_metric_labels(lbl_map, residual_flagged=res_flagged)
        else:
            na_closed = "NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL"
            cell_targets = {
                "service_mean": {
                    "status": str(svc_mean_ev["label"]),
                    "observed_point": float(svc_mean_ev["observed_point"]),
                    "predicted_point": float(svc_mean_ev["predicted_point"]),
                    "tolerance": float(svc_mean_ev["tolerance"]),
                    "interval": dict(svc_mean_ev["interval"]),
                },
                "mean_latency": {"status": na_closed, "interval": None},
                "p95_latency": {"status": na_closed, "interval": None},
                "p99_latency": {"status": na_closed, "interval": None},
                "deadline_completion_probability": {
                    "status": na_closed,
                    "interval": None,
                    "by_deadline": {},
                },
                "calibration_coverage": cov_target_entry,
                "residual_diagnostics": res_target_entry,
            }
            cell_adequacy = combine_metric_labels(
                {
                    "service_mean": str(svc_mean_ev["label"]),
                    "coverage_80": cov80_status,
                    "coverage_90": cov90_status,
                },
                residual_flagged=res_flagged,
            )

        cells_payload[cid] = {
            "cell_id": cid,
            "stage": c_meta["stage"],
            "arrival_mode": c_meta["arrival_mode"],
            "rho_target": c_meta["rho_target"],
            "run_ids": sorted(c_meta["run_ids"]),
            "completions_by_run": comp_by_run,
            "unresolved_by_run": unres_by_run,
            "pipeline_targets": cell_targets,
            "cell_adequacy_decision": cell_adequacy,
        }

    region_cell_coverage: dict[str, list[str]] = {
        str(reg): [] for reg in declared_operating_region
    }
    covered_cids: set[str] = set()
    for reg_spec in declared_operating_region:
        for cid, c_meta in cells_meta.items():
            if _match_declared_region_spec(
                str(reg_spec),
                cell_id=cid,
                stage=str(c_meta["stage"]),
                arrival_mode=str(c_meta["arrival_mode"]),
                rho_val=c_meta["rho_target"],
                c_adm_values=c_meta["c_adm_values"],
            ):
                region_cell_coverage[str(reg_spec)].append(cid)
                covered_cids.add(cid)
    for cid, cp in cells_payload.items():
        cp["in_declared_region"] = cid in covered_cids

    gating_cids = {
        cid
        for cid, c_meta in cells_meta.items()
        if cid in covered_cids or str(c_meta["stage"]) == "E1"
    }
    summary_cids = sorted(gating_cids) if gating_cids else sorted(cells_payload.keys())
    in_region_open_pool = covered_cids if covered_cids else set(cell_states.keys())

    open_cids = [
        cid
        for cid, cst in cell_states.items()
        if cid in in_region_open_pool
        and cst["is_open_arrival"]
        and cells_payload[cid]["pipeline_targets"]["mean_latency"].get("interval") is not None
    ]
    tail_open_cids = [
        cid
        for cid in open_cids
        if cell_states[cid]["is_tail_cell"]
        and cells_payload[cid]["pipeline_targets"]["p99_latency"].get("interval") is not None
    ]

    def _pick_representative_target(
        target_name: str, candidate_cids: Sequence[str]
    ) -> dict[str, Any]:
        if not candidate_cids:
            return {"status": "INCONCLUSIVE", "interval": None}
        entries = [cells_payload[c]["pipeline_targets"][target_name] for c in candidate_cids]
        statuses = [str(e.get("status", "INCONCLUSIVE")) for e in entries]
        comb_st = _combine_submetric_status(statuses)
        rep = next((e for e in entries if e.get("status") != "PASS"), entries[0])
        out = json.loads(json.dumps(rep))
        out["status"] = comb_st
        return out

    top_mean = _pick_representative_target("mean_latency", open_cids)
    top_p95 = _pick_representative_target("p95_latency", open_cids)
    top_p99 = (
        {"status": "NOT_TAIL_CELL", "interval": None}
        if is_v4_contract and not tail_open_cids
        else _pick_representative_target("p99_latency", tail_open_cids)
    )
    top_dl = _pick_representative_target("deadline_completion_probability", open_cids)
    top_cov = _pick_representative_target("calibration_coverage", summary_cids)

    all_adj_biased: list[Any] = []
    any_res_flagged = False
    for cid in summary_cids:
        rt = cells_payload[cid]["pipeline_targets"]["residual_diagnostics"]
        if rt.get("flagged"):
            any_res_flagged = True
        for b_item in rt.get("adjacent_biased_strata", ()):
            if b_item not in all_adj_biased:
                all_adj_biased.append(b_item)
    top_res = {
        "status": "FAIL" if any_res_flagged else "PASS",
        "flagged": any_res_flagged,
        "adjacent_biased_strata": all_adj_biased,
    }

    has_uncovered_region = any(not c_list for c_list in region_cell_coverage.values())
    cell_decisions = [str(cells_payload[cid]["cell_adequacy_decision"]) for cid in summary_cids]

    evaluation_mode, overall_decision = _selection_overall_decision(
        is_diagnostic_only=is_diagnostic_only,
        has_uncovered_region=has_uncovered_region,
        open_cids=open_cids,
        tail_open_cids=tail_open_cids,
        cell_decisions=cell_decisions,
        selection_contract=selection_contract,
    )

    report: dict[str, Any] = {
        "schema_version": "paper1-selection-adequacy-v1",
        "model_id": "main7b",
        "split": "SELECTION",
        "evaluation_boundary": "FINAL_UNOPENED_SELECTION_GATE_ONLY",
        "evaluation_mode": evaluation_mode,
        "train_split_sha256": str(train_split_sha256),
        "selection_split_sha256": str(selection_split_sha256),
        "winning_family": str(selection_report.winning_family),
        "fitted_model_sha256": eff_fitted_sha,
        "selection_run_ids": expected_run_ids,
        "completions_by_run": all_comp_by_run,
        "unresolved_by_run": all_unres_by_run,
        "queue_policy": queue_policy.to_payload(),
        "uncertainty_policy": uncertainty_policy.to_payload(),
        "declared_operating_region": [str(r) for r in declared_operating_region],
        "region_cell_coverage": region_cell_coverage,
        "pipeline_abstraction": pipeline_abstraction,
        "deadlines_s": [float(d) for d in eff_deadlines],
        "thresholds": {
            "mean_rel": float(uncertainty_policy.thresholds["mean"]),
            "p95_rel": float(uncertainty_policy.thresholds["p95"]),
            "p99_rel": float(uncertainty_policy.thresholds["p99"]),
            "deadline_abs": float(uncertainty_policy.thresholds["deadline"]),
            "coverage_abs": float(uncertainty_policy.coverage["tolerance"]),
            "residual_abs_rel": float(
                uncertainty_policy.residual_rule["bias_threshold"]
            ),
        },
        "cells": cells_payload,
        "pipeline_targets": {
            "mean_latency": top_mean,
            "p95_latency": top_p95,
            "p99_latency": top_p99,
            "deadline_completion_probability": top_dl,
            "calibration_coverage": top_cov,
            "residual_diagnostics": top_res,
        },
        "adequacy_decision": overall_decision,
    }
    if is_v4_contract:
        # Only v4 reports carry the key, so reports of earlier campaigns stay byte-identical.
        report["selection_contract"] = SELECTION_CONTRACT_V4
    return report


def _reconstruct_and_verify_interval(
    iv_raw: Any,
    *,
    tol: float,
    uncertainty_policy: UncertaintyPolicy,
    context: str,
) -> tuple[IntervalSummary, str]:
    if not isinstance(iv_raw, Mapping):
        raise RuntimeError(  # noqa: TRY004
            "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
            f"contract ({context} missing interval mapping)"
        )
    iv_pt = iv_raw.get("point")
    iv_lo = iv_raw.get("lower")
    iv_hi = iv_raw.get("upper")
    iv_lvl = iv_raw.get("level")
    iv_k = iv_raw.get("n_clusters")
    iv_req = iv_raw.get("n_requested")
    iv_use = iv_raw.get("n_usable")
    iv_deg = iv_raw.get("degenerate")
    iv_flags = iv_raw.get("flags")
    iv_blk = iv_raw.get("block_size")
    iv_seed = iv_raw.get("seed")
    if (
        isinstance(iv_pt, bool)
        or not isinstance(iv_pt, (int, float))
        or not math.isfinite(float(iv_pt))
        or isinstance(iv_lo, bool)
        or not isinstance(iv_lo, (int, float))
        or not math.isfinite(float(iv_lo))
        or isinstance(iv_hi, bool)
        or not isinstance(iv_hi, (int, float))
        or not math.isfinite(float(iv_hi))
        or float(iv_lo) > float(iv_pt) + 1e-12
        or float(iv_pt) > float(iv_hi) + 1e-12
        or isinstance(iv_lvl, bool)
        or not isinstance(iv_lvl, (int, float))
        or abs(float(iv_lvl) - float(uncertainty_policy.interval_level)) > 1e-12
        or isinstance(iv_k, bool)
        or not isinstance(iv_k, int)
        or iv_k < uncertainty_policy.min_clusters_for_decision
        or isinstance(iv_req, bool)
        or not isinstance(iv_req, int)
        or iv_req != uncertainty_policy.bootstrap_repetitions
        or isinstance(iv_use, bool)
        or not isinstance(iv_use, int)
        or iv_use < iv_req
        or iv_deg is not False
        or not isinstance(iv_flags, list)
        or not all(isinstance(f, str) for f in iv_flags)
        or any(f in BLOCKING_INTERVAL_FLAGS for f in iv_flags)
        or isinstance(iv_blk, bool)
        or not isinstance(iv_blk, int)
        or iv_blk != uncertainty_policy.primary_block_size
        or isinstance(iv_seed, bool)
        or not isinstance(iv_seed, int)
    ):
        raise RuntimeError(
            "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
            f"contract ({context} has invalid or degenerate IntervalSummary fields)"
        )
    summary = IntervalSummary(
        point=float(iv_pt),
        lower=float(iv_lo),
        upper=float(iv_hi),
        level=float(iv_lvl),
        n_clusters=iv_k,
        n_requested=iv_req,
        n_usable=iv_use,
        degenerate=iv_deg,
        flags=tuple(str(f) for f in iv_flags),
        block_size=iv_blk,
        seed=iv_seed,
    )
    lbl, _ = classify_interval(
        summary,
        lower_bound=-tol,
        upper_bound=tol,
        policy=uncertainty_policy,
    )
    if lbl != "PASS":
        raise RuntimeError(
            "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
            f"contract ({context} classified as {lbl!r})"
        )
    return summary, lbl


def _verify_pipeline_targets_block(
    pipeline_targets: Any,
    *,
    is_open_arrival: bool,
    is_tail_cell: bool = True,
    require_service_mean: bool = False,
    expected_thresholds: Mapping[str, float],
    eff_deadlines: Sequence[float],
    uncertainty_policy: UncertaintyPolicy,
    context_prefix: str,
) -> None:
    if not isinstance(pipeline_targets, Mapping):
        raise RuntimeError(  # noqa: TRY004
            "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
            f"contract ({context_prefix} missing pipeline_targets)"
        )
    recomputed_labels: dict[str, str] = {}
    ref_cutoff_s = float(uncertainty_policy.near_zero["reference_cutoff_s"])

    if is_open_arrival:
        for t_name, tol_key, is_rel in (
            ("mean_latency", "mean_rel", True),
            ("p95_latency", "p95_rel", True),
            ("p99_latency", "p99_rel", True),
        ):
            t_entry = pipeline_targets.get(t_name)
            if t_name == "p99_latency" and not is_tail_cell:
                if not isinstance(t_entry, Mapping) or t_entry.get("status") != "NOT_TAIL_CELL":
                    raise RuntimeError(
                        "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                        f"contract ({context_prefix}.p99_latency must be NOT_TAIL_CELL on non-tail cell)"
                    )
                recomputed_labels[t_name] = "NOT_TAIL_CELL"
                continue
            if not isinstance(t_entry, Mapping) or t_entry.get("status") != "PASS":
                raise RuntimeError(
                    "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                    f"contract ({context_prefix}.{t_name} missing or not PASS)"
                )
            obs_pt = t_entry.get("observed_point")
            pred_pt = t_entry.get("predicted_point")
            tol_v = t_entry.get("tolerance")
            if (
                isinstance(obs_pt, bool)
                or not isinstance(obs_pt, (int, float))
                or not math.isfinite(float(obs_pt))
                or float(obs_pt) <= 0.0
                or isinstance(pred_pt, bool)
                or not isinstance(pred_pt, (int, float))
                or not math.isfinite(float(pred_pt))
                or float(pred_pt) <= 0.0
            ):
                raise RuntimeError(
                    "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                    f"contract ({context_prefix}.{t_name} invalid observed/predicted)"
                )
            near_zero_ref = float(obs_pt) < ref_cutoff_s
            if near_zero_ref:
                exp_tol = float(
                    uncertainty_policy.near_zero["mean_abs_tolerance_s"]
                    if t_name == "mean_latency"
                    else uncertainty_policy.near_zero["quantile_abs_tolerance_s"]
                )
                eff_is_rel = False
            else:
                exp_tol = float(expected_thresholds[tol_key])
                eff_is_rel = is_rel
            if (
                isinstance(tol_v, bool)
                or not isinstance(tol_v, (int, float))
                or abs(float(tol_v) - exp_tol) > 1e-12
            ):
                raise RuntimeError(
                    "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                    f"contract ({context_prefix}.{t_name} invalid tolerance)"
                )
            iv_summary, lbl = _reconstruct_and_verify_interval(
                t_entry.get("interval"),
                tol=exp_tol,
                uncertainty_policy=uncertainty_policy,
                context=f"{context_prefix}.{t_name}",
            )
            expected_err = (
                (float(pred_pt) - float(obs_pt)) / float(obs_pt)
                if eff_is_rel
                else (float(pred_pt) - float(obs_pt))
            )
            if abs(iv_summary.point - expected_err) > 1e-9:
                raise RuntimeError(
                    "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                    f"contract ({context_prefix}.{t_name} point error mismatch)"
                )
            if t_name == "p99_latency":
                min_comp = t_entry.get("min_completions_per_run")
                rel_hw = t_entry.get("observed_relative_half_width")
                if (
                    isinstance(min_comp, bool)
                    or not isinstance(min_comp, int)
                    or min_comp < int(uncertainty_policy.tail["min_completions_per_run"])
                    or isinstance(rel_hw, bool)
                    or not isinstance(rel_hw, (int, float))
                    or not math.isfinite(float(rel_hw))
                    or float(rel_hw) < 0.0
                    or float(rel_hw) > float(uncertainty_policy.tail["max_p99_relative_half_width"])
                ):
                    raise RuntimeError(
                        "Model A SELECTION pipeline adequacy evidence failed verification against "
                        f"§16 contract ({context_prefix}.p99_latency failed tail completion/precision)"
                    )
            recomputed_labels[t_name] = lbl

        # Verify deadline_completion_probability and EVERY individual deadline in by_deadline
        dl_target = pipeline_targets.get("deadline_completion_probability")
        if not isinstance(dl_target, Mapping) or dl_target.get("status") != "PASS":
            raise RuntimeError(
                "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                f"contract ({context_prefix}.deadline_completion_probability not PASS)"
            )
        dl_tol = float(expected_thresholds["deadline_abs"])
        _reconstruct_and_verify_interval(
            dl_target.get("interval"),
            tol=dl_tol,
            uncertainty_policy=uncertainty_policy,
            context=f"{context_prefix}.deadline_completion_probability",
        )
        by_dl = dl_target.get("by_deadline")
        expected_dl_keys = {f"deadline_{float(d):.6f}" for d in eff_deadlines}
        if not isinstance(by_dl, Mapping) or set(by_dl.keys()) != expected_dl_keys:
            raise RuntimeError(
                "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                f"contract ({context_prefix}.deadline_completion_probability missing by_deadline)"
            )
        for dk in sorted(expected_dl_keys):
            d_entry = by_dl[dk]
            if not isinstance(d_entry, Mapping) or d_entry.get("status") != "PASS":
                raise RuntimeError(
                    "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                    f"contract ({context_prefix}.{dk} not PASS)"
                )
            d_obs = d_entry.get("observed_point")
            d_pred = d_entry.get("predicted_point")
            if (
                isinstance(d_obs, bool)
                or not isinstance(d_obs, (int, float))
                or not (0.0 <= float(d_obs) <= 1.0)
                or isinstance(d_pred, bool)
                or not isinstance(d_pred, (int, float))
                or not (0.0 <= float(d_pred) <= 1.0)
            ):
                raise RuntimeError(
                    "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                    f"contract ({context_prefix}.{dk} probability out of [0, 1])"
                )
            _iv_d, lbl_d = _reconstruct_and_verify_interval(
                d_entry.get("interval"),
                tol=dl_tol,
                uncertainty_policy=uncertainty_policy,
                context=f"{context_prefix}.{dk}",
            )
            if "interval_lower" in d_entry and d_entry["interval_lower"] is not None:
                iv_lo_s, _ = _reconstruct_and_verify_interval(
                    d_entry["interval_lower"],
                    tol=dl_tol,
                    uncertainty_policy=uncertainty_policy,
                    context=f"{context_prefix}.{dk}.lower",
                )
                if abs(iv_lo_s.point - (float(d_pred) - float(d_obs))) > 1e-9:
                    raise RuntimeError(
                        "Model A SELECTION pipeline adequacy evidence failed verification against "
                        f"§16 contract ({context_prefix}.{dk} lower point error mismatch)"
                    )
            if "interval_upper" in d_entry and d_entry["interval_upper"] is not None:
                iv_hi_s, _ = _reconstruct_and_verify_interval(
                    d_entry["interval_upper"],
                    tol=dl_tol,
                    uncertainty_policy=uncertainty_policy,
                    context=f"{context_prefix}.{dk}.upper",
                )
                d_obs_hi = d_entry.get("observed_upper_point")
                if d_obs_hi is not None and (
                    isinstance(d_obs_hi, bool)
                    or not isinstance(d_obs_hi, (int, float))
                    or abs(iv_hi_s.point - (float(d_pred) - float(d_obs_hi))) > 1e-9
                ):
                    raise RuntimeError(
                        "Model A SELECTION pipeline adequacy evidence failed verification against "
                        f"§16 contract ({context_prefix}.{dk} upper point error mismatch)"
                    )
            recomputed_labels[dk] = lbl_d

    # Verify calibration_coverage and BOTH coverage_80 and coverage_90 separately
    cov_target = pipeline_targets.get("calibration_coverage")
    if not isinstance(cov_target, Mapping) or cov_target.get("status") != "PASS":
        raise RuntimeError(
            "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
            f"contract ({context_prefix}.calibration_coverage not PASS)"
        )
    cov_tol = float(expected_thresholds["coverage_abs"])
    _reconstruct_and_verify_interval(
        cov_target.get("interval"),
        tol=cov_tol,
        uncertainty_policy=uncertainty_policy,
        context=f"{context_prefix}.calibration_coverage",
    )
    by_lvl = cov_target.get("by_level")
    if not isinstance(by_lvl, Mapping) or set(by_lvl.keys()) != {"coverage_80", "coverage_90"}:
        raise RuntimeError(
            "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
            f"contract ({context_prefix}.calibration_coverage must evaluate coverage_80 and "
            "coverage_90 separately in by_level)"
        )
    for lvl_key, exp_nom in (("coverage_80", 0.80), ("coverage_90", 0.90)):
        l_entry = by_lvl[lvl_key]
        if not isinstance(l_entry, Mapping) or l_entry.get("status") != "PASS":
            raise RuntimeError(
                "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                f"contract ({context_prefix}.{lvl_key} not PASS)"
            )
        l_obs = l_entry.get("observed_point")
        l_pred = l_entry.get("predicted_point")
        if (
            isinstance(l_obs, bool)
            or not isinstance(l_obs, (int, float))
            or not (0.0 <= float(l_obs) <= 1.0)
            or isinstance(l_pred, bool)
            or not isinstance(l_pred, (int, float))
            or abs(float(l_pred) - exp_nom) > 1e-12
        ):
            raise RuntimeError(
                "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                f"contract ({context_prefix}.{lvl_key} invalid observed/nominal)"
            )
        iv_l, lbl_l = _reconstruct_and_verify_interval(
            l_entry.get("interval"),
            tol=cov_tol,
            uncertainty_policy=uncertainty_policy,
            context=f"{context_prefix}.{lvl_key}",
        )
        if abs(iv_l.point - (float(l_obs) - exp_nom)) > 1e-9:
            raise RuntimeError(
                "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                f"contract ({context_prefix}.{lvl_key} point error mismatch)"
            )
        recomputed_labels[lvl_key] = lbl_l

    if require_service_mean and "service_mean" not in pipeline_targets:
        raise RuntimeError(
            "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
            f"contract ({context_prefix}.service_mean missing)"
        )
    if "service_mean" in pipeline_targets:
        sm_entry = pipeline_targets["service_mean"]
        if not isinstance(sm_entry, Mapping) or sm_entry.get("status") != "PASS":
            raise RuntimeError(
                "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                f"contract ({context_prefix}.service_mean not PASS)"
            )
        sm_obs = sm_entry.get("observed_point")
        sm_pred = sm_entry.get("predicted_point")
        sm_tol_v = sm_entry.get("tolerance")
        if (
            isinstance(sm_obs, bool)
            or not isinstance(sm_obs, (int, float))
            or not math.isfinite(float(sm_obs))
            or float(sm_obs) <= 0.0
            or isinstance(sm_pred, bool)
            or not isinstance(sm_pred, (int, float))
            or not math.isfinite(float(sm_pred))
            or float(sm_pred) <= 0.0
        ):
            raise RuntimeError(
                "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                f"contract ({context_prefix}.service_mean invalid observed/predicted)"
            )
        sm_near_zero = float(sm_obs) < ref_cutoff_s
        sm_exp_tol = (
            float(uncertainty_policy.near_zero["mean_abs_tolerance_s"])
            if sm_near_zero
            else float(expected_thresholds["mean_rel"])
        )
        if (
            isinstance(sm_tol_v, bool)
            or not isinstance(sm_tol_v, (int, float))
            or abs(float(sm_tol_v) - sm_exp_tol) > 1e-12
        ):
            raise RuntimeError(
                "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                f"contract ({context_prefix}.service_mean invalid tolerance)"
            )
        sm_iv, sm_lbl = _reconstruct_and_verify_interval(
            sm_entry.get("interval"),
            tol=sm_exp_tol,
            uncertainty_policy=uncertainty_policy,
            context=f"{context_prefix}.service_mean",
        )
        sm_exp_err = (
            (float(sm_pred) - float(sm_obs))
            if sm_near_zero
            else (float(sm_pred) - float(sm_obs)) / float(sm_obs)
        )
        if abs(sm_iv.point - sm_exp_err) > 1e-9:
            raise RuntimeError(
                "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                f"contract ({context_prefix}.service_mean point error mismatch)"
            )
        recomputed_labels["service_mean"] = sm_lbl

    res_target = pipeline_targets.get("residual_diagnostics")
    if (
        not isinstance(res_target, Mapping)
        or res_target.get("status") != "PASS"
        or res_target.get("flagged") is not False
        or res_target.get("adjacent_biased_strata") != []
    ):
        raise RuntimeError(
            "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
            f"contract ({context_prefix}.residual_diagnostics failed)"
        )
    comb = combine_metric_labels(recomputed_labels, residual_flagged=bool(res_target["flagged"]))
    if comb != "ADEQUATE_IN_DECLARED_REGION":
        raise RuntimeError(
            "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
            f"contract ({context_prefix} combined label {comb!r})"
        )


def verify_selection_adequacy_report(
    selection_adequacy: Mapping[str, Any],
    *,
    actual_selection_adequacy_sha256: str,
    expected_selection_adequacy_sha256: str | None,
    selection_records: Sequence[Mapping[str, Any]],
    selection_report: Any,
    length_model: LengthModel,
    s0_fit: Any,
    queue_policy: QueuePolicy,
    uncertainty_policy: UncertaintyPolicy,
    deadlines_s: Sequence[float],
    actual_train_split_sha256: str,
    actual_selection_split_sha256: str,
    expected_fitted_model_sha256: str | None = None,
    selection_provenance: Mapping[str, Any] | None = None,
    selection_bundles: Sequence[Mapping[str, Any]] | None = None,
    selection_contract: str | None = None,
) -> dict[str, Any]:
    """Cryptographically and statistically verify a SELECTION pipeline adequacy report (§16).

    ``selection_contract`` is given by the caller, never read from the report: a report must carry
    exactly the contract the caller verifies against (pre-DEV note §1, v4 only).
    """
    if (
        not isinstance(expected_selection_adequacy_sha256, str)
        or len(expected_selection_adequacy_sha256) != 64
        or any(
            c not in "0123456789abcdef"
            for c in expected_selection_adequacy_sha256.lower()
        )
        or actual_selection_adequacy_sha256 != expected_selection_adequacy_sha256.lower()
    ):
        raise RuntimeError(
            "SELECTION adequacy report SHA-256 mismatch: "
            f"expected {expected_selection_adequacy_sha256!r}, got {actual_selection_adequacy_sha256!r}"
        )

    try:
        expected_run_ids, actual_comp_by_run, actual_unres_by_run, cells_meta = (
            _partition_selection_cells(selection_records)
        )
    except ValueError as exc:
        raise RuntimeError(
            f"Model A SELECTION pipeline adequacy evidence failed verification: {exc}"
        ) from exc

    win_m = selection_report.winning_model
    eff_fitted_sha = compute_fitted_model_sha256(selection_report, length_model, s0_fit)
    if expected_fitted_model_sha256 is not None and expected_fitted_model_sha256 != eff_fitted_sha:
        raise RuntimeError("fitted_model_sha256 does not match the fitted SELECTION models")
    # WP5 Q1-state record §5 item 1, option (b) (2026-11-11): the frozen contract alone activates
    # Q1-state; the winner's feature set (with or without q_adm) is the contract's state subset.
    q1_state_active = (
        str(queue_policy.q1_state_contract.get("status", "UNSUPPORTED")) == "FROZEN_WP5"
    )
    expected_abstraction = "Q1-state" if q1_state_active else "Q1-serial"
    eff_deadlines = [float(d) for d in deadlines_s]
    expected_thresholds = {
        "mean_rel": float(uncertainty_policy.thresholds["mean"]),
        "p95_rel": float(uncertainty_policy.thresholds["p95"]),
        "p99_rel": float(uncertainty_policy.thresholds["p99"]),
        "deadline_abs": float(uncertainty_policy.thresholds["deadline"]),
        "coverage_abs": float(uncertainty_policy.coverage["tolerance"]),
        "residual_abs_rel": float(
            uncertainty_policy.residual_rule["bias_threshold"]
        ),
    }

    if selection_provenance is not None and (
        not isinstance(selection_provenance, Mapping)
        or selection_provenance.get("train_split_sha256") != actual_train_split_sha256
        or selection_provenance.get("selection_split_sha256") != actual_selection_split_sha256
        or sorted(str(x) for x in selection_provenance.get("selection_run_ids", ()))
        != expected_run_ids
    ):
        raise RuntimeError(
            "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
            "contract (selection_provenance mismatch); cannot freeze Model A or open FINAL"
        )

    is_v4_contract = _check_selection_contract(selection_contract)
    if selection_adequacy.get("selection_contract") != selection_contract or (
        not is_v4_contract and "selection_contract" in selection_adequacy
    ):
        raise RuntimeError(
            "Model A SELECTION pipeline adequacy evidence failed verification: selection_contract "
            f"{selection_adequacy.get('selection_contract')!r} differs from the verified contract "
            f"{selection_contract!r}"
        )
    declared_region = selection_adequacy.get("declared_operating_region")
    if (
        selection_adequacy.get("schema_version") != "paper1-selection-adequacy-v1"
        or selection_adequacy.get("model_id") != "main7b"
        or selection_adequacy.get("split") != "SELECTION"
        or selection_adequacy.get("evaluation_boundary") != "FINAL_UNOPENED_SELECTION_GATE_ONLY"
        or selection_adequacy.get("evaluation_mode") != "PREDICTIVE_QUEUE_SIMULATION"
        or queue_policy.arrival_source != "FROZEN_CONCRETE_SCHEDULE"
        or selection_adequacy.get("train_split_sha256") != actual_train_split_sha256
        or selection_adequacy.get("selection_split_sha256") != actual_selection_split_sha256
        or selection_adequacy.get("winning_family") != str(selection_report.winning_family)
        or selection_adequacy.get("fitted_model_sha256") != eff_fitted_sha
        or selection_adequacy.get("selection_run_ids") != expected_run_ids
        or len(expected_run_ids) < uncertainty_policy.min_clusters_for_decision
        or selection_adequacy.get("completions_by_run") != actual_comp_by_run
        or selection_adequacy.get("unresolved_by_run") != actual_unres_by_run
        or selection_adequacy.get("queue_policy") != queue_policy.to_payload()
        or selection_adequacy.get("uncertainty_policy") != uncertainty_policy.to_payload()
        or not isinstance(declared_region, list)
        or len(declared_region) == 0
        or not all(isinstance(x, str) and x.strip() for x in declared_region)
        or selection_adequacy.get("pipeline_abstraction") != expected_abstraction
        or selection_adequacy.get("deadlines_s") != eff_deadlines
        or selection_adequacy.get("thresholds") != expected_thresholds
        or selection_adequacy.get("adequacy_decision") != "ADEQUATE_IN_DECLARED_REGION"
    ):
        raise RuntimeError(
            "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
            "contract; cannot freeze Model A or open FINAL"
        )

    cells_block = selection_adequacy.get("cells")
    if not isinstance(cells_block, Mapping) or set(cells_block.keys()) != set(cells_meta.keys()):
        raise RuntimeError(
            "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
            "contract (cells missing or mismatched against SELECTION strata)"
        )

    # Verify every declared_operating_region entry is covered by at least one evaluated cell
    covered_cids: set[str] = set()
    for reg_spec in declared_region:
        matched = [
            cid
            for cid, c_meta in cells_meta.items()
            if _match_declared_region_spec(
                str(reg_spec),
                cell_id=cid,
                stage=str(c_meta["stage"]),
                arrival_mode=str(c_meta["arrival_mode"]),
                rho_val=c_meta["rho_target"],
                c_adm_values=c_meta["c_adm_values"],
            )
        ]
        if not matched:
            raise RuntimeError(
                "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                f"contract (declared_operating_region entry {reg_spec!r} has no evaluated cells)"
            )
        covered_cids.update(matched)
    gating_cids = {
        cid
        for cid, c_meta in cells_meta.items()
        if cid in covered_cids or str(c_meta["stage"]) == "E1"
    }

    svc_quant_cache: dict[tuple[Any, ...], tuple[float, float, float, float, float]] = {}
    ref_cutoff_s = float(uncertainty_policy.near_zero["reference_cutoff_s"])
    open_cell_count = 0
    tail_cell_count = 0
    for cid in sorted(cells_meta.keys()):
        c_meta = cells_meta[cid]
        c_payload = cells_block[cid]
        if not isinstance(c_payload, Mapping):
            raise RuntimeError(  # noqa: TRY004
                "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                f"contract (cell {cid!r} is not a mapping)"
            )
        c_runs = sorted(c_meta["run_ids"])
        is_in_region = cid in covered_cids
        is_gating_cell = cid in gating_cids
        is_open = str(c_meta["arrival_mode"]) in ("POISSON_RHO", "PERIODIC_POISSON")
        is_tail = _is_tail_selection_cell(
            cell_id=cid,
            stage=str(c_meta["stage"]),
            arrival_mode=str(c_meta["arrival_mode"]),
            rho_val=c_meta["rho_target"],
            uncertainty_policy=uncertainty_policy,
            selection_contract=selection_contract,
        )
        if is_in_region and is_open:
            open_cell_count += 1
        if is_in_region and is_tail:
            tail_cell_count += 1
        min_req_comp = (
            int(uncertainty_policy.tail["min_completions_per_run"])
            if is_tail
            else int(uncertainty_policy.ordinary_min_completions)
        )
        if (
            c_payload.get("run_ids") != c_runs
            or c_payload.get("in_declared_region") is not is_in_region
            or len(c_runs) < uncertainty_policy.min_clusters_for_decision
            or (is_gating_cell and c_payload.get("cell_adequacy_decision") != "ADEQUATE_IN_DECLARED_REGION")
            or any(actual_comp_by_run[r] < min_req_comp for r in c_runs)
        ):
            raise RuntimeError(
                "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                f"contract (cell {cid!r} failed cluster/completion/adequacy checks)"
            )
        c_targets = c_payload.get("pipeline_targets")
        if is_gating_cell:
            _verify_pipeline_targets_block(
                c_targets,
                is_open_arrival=is_open,
                is_tail_cell=is_tail,
                require_service_mean=True,
                expected_thresholds=expected_thresholds,
                eff_deadlines=eff_deadlines,
                uncertainty_policy=uncertainty_policy,
                context_prefix=f"cells[{cid!r}]",
            )
        elif not isinstance(c_targets, Mapping):
            raise RuntimeError(
                "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                f"contract (cells[{cid!r}].pipeline_targets is not a mapping)"
            )

        # Cross-check observed/predicted service means, exact mixture coverage, observed latencies,
        # and c_adm residual diagnostics directly against selection_records and fitted models
        rt_by_run: dict[str, _RunT10Data] = {}
        cadm_pairs: dict[int, dict[str, list[tuple[float, float]]]] = {}
        for rid in c_runs:
            r_recs = c_meta["records_by_run"][rid]
            cf_l: list[bool] = []
            s_obs_l: list[float] = []
            onl_m_l: list[float] = []
            c80_l: list[float] = []
            c90_l: list[float] = []
            w_obs_l: list[float] = []
            t_obs_l: list[float] = []
            dl_lo_m: dict[str, list[float]] = {f"{d:.6f}": [] for d in eff_deadlines}
            dl_hi_m: dict[str, list[float]] = {f"{d:.6f}": [] for d in eff_deadlines}
            for r in r_recs:
                is_comp = bool(r.get("completed", True))
                cf_l.append(is_comp)
                if is_comp:
                    s_v = _require_strict_float(r.get("service_s"), f"{rid}.service_s")
                    w_v = _require_strict_float(r.get("wait_s", 0.0), f"{rid}.wait_s")
                    t_v = _require_strict_float(r.get("total_s", w_v + s_v), f"{rid}.total_s")
                    lin = int(r["input_tokens"])
                    tc = str(r.get("task_class", "SYNTHETIC_RETRIEVAL"))
                    gm = str(r.get("generation_mode", "NATURAL_EOS"))
                    c_adm = int(r.get("c_adm", 1))
                    q_adm = int(r.get("q_adm", 0))
                    m_cap = validate_output_token_count(r["output_max_tokens"], cap=True)
                    om_v, q05_v, q10_v, q90_v, q95_v = _online_coverage_quantiles(
                        win_m, length_model, svc_quant_cache,
                        {"input_tokens": lin, "task_class": tc, "generation_mode": gm},
                        {"c_adm": c_adm, "q_adm": q_adm}, m_cap, c_meta["rho_target"],
                    )
                    s_obs_l.append(s_v)
                    onl_m_l.append(om_v)
                    c80_l.append(1.0 if (q10_v - 1e-12 <= s_v <= q90_v + 1e-12) else 0.0)
                    c90_l.append(1.0 if (q05_v - 1e-12 <= s_v <= q95_v + 1e-12) else 0.0)
                    w_obs_l.append(w_v)
                    t_obs_l.append(t_v)
                    cadm_pairs.setdefault(c_adm, {}).setdefault(rid, []).append((s_v, om_v))
                    for d_v in eff_deadlines:
                        dk = f"{d_v:.6f}"
                        # Gap 7, option 7-1 (2026-11-11): inclusive, exact, no tolerance (= evaluate_final).
                        met = 1.0 if t_v <= d_v else 0.0
                        dl_lo_m[dk].append(met)
                        dl_hi_m[dk].append(met)
                else:
                    s_obs_l.append(0.0)
                    onl_m_l.append(0.0)
                    c80_l.append(0.0)
                    c90_l.append(0.0)
                    w_obs_l.append(float("inf"))
                    t_obs_l.append(float("inf"))
                    for d_v in eff_deadlines:
                        dk = f"{d_v:.6f}"
                        dl_lo_m[dk].append(0.0)
                        dl_hi_m[dk].append(1.0)
            rt_by_run[rid] = _RunT10Data(
                run_id=rid,
                completed_flags=cf_l,
                s_obs_by_idx=s_obs_l,
                onl_mean_by_idx=onl_m_l,
                cov80_by_idx=c80_l,
                cov90_by_idx=c90_l,
                w_obs_by_idx=w_obs_l,
                t_obs_by_idx=t_obs_l,
                dl_lo_by_idx=dl_lo_m,
                dl_hi_by_idx=dl_hi_m,
                group_keys=None,
            )

        exp_sm_obs = math.fsum(
            float(rt_by_run[r].draw_mean(range(len(c_meta["records_by_run"][r])), "s_obs") or 0.0)
            for r in c_runs
        ) / len(c_runs)
        exp_sm_pred = math.fsum(
            float(
                rt_by_run[r].draw_mean(range(len(c_meta["records_by_run"][r])), "onl_mean") or 0.0
            )
            for r in c_runs
        ) / len(c_runs)
        exp_cov80 = math.fsum(
            float(rt_by_run[r].draw_mean(range(len(c_meta["records_by_run"][r])), "cov80") or 0.0)
            for r in c_runs
        ) / len(c_runs)
        exp_cov90 = math.fsum(
            float(rt_by_run[r].draw_mean(range(len(c_meta["records_by_run"][r])), "cov90") or 0.0)
            for r in c_runs
        ) / len(c_runs)

        sm_blk = c_targets["service_mean"]
        cov_by_lvl = c_targets["calibration_coverage"]["by_level"]
        if (
            abs(float(sm_blk["observed_point"]) - exp_sm_obs) > 1e-9
            or abs(float(sm_blk["predicted_point"]) - exp_sm_pred) > 1e-9
            or abs(float(cov_by_lvl["coverage_80"]["observed_point"]) - exp_cov80) > 1e-9
            or abs(float(cov_by_lvl["coverage_90"]["observed_point"]) - exp_cov90) > 1e-9
        ):
            raise RuntimeError(
                "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                f"contract (cell {cid!r} service_mean or coverage point mismatch against source records)"
            )

        ordered_cadm: list[tuple[str, list[tuple[float, int]]]] = []
        for c_lvl in sorted(cadm_pairs.keys()):
            rep_b: list[tuple[float, int]] = []
            for r in sorted(cadm_pairs[c_lvl].keys()):
                ps = cadm_pairs[c_lvl][r]
                if ps:
                    o_c = math.fsum(p[0] for p in ps) / len(ps)
                    p_c = math.fsum(p[1] for p in ps) / len(ps)
                    if o_c >= ref_cutoff_s:
                        rep_b.append(((p_c - o_c) / o_c, len(ps)))
            ordered_cadm.append((f"c_adm={c_lvl}", rep_b))
        cadm_res_check = evaluate_residual_pattern_rule(ordered_cadm, policy=uncertainty_policy)
        if cadm_res_check["flagged"]:
            raise RuntimeError(
                "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                f"contract (cell {cid!r} has flagged c_adm residual pattern in source records)"
            )

        if is_open:
            exp_mt_obs = math.fsum(
                float(rt_by_run[r].draw_mean(range(len(c_meta["records_by_run"][r])), "t") or 0.0)
                for r in c_runs
            ) / len(c_runs)
            exp_p95_obs = math.fsum(
                float(
                    rt_by_run[r].draw_quantiles(range(len(c_meta["records_by_run"][r])), "t")[1]
                    or 0.0
                )
                for r in c_runs
            ) / len(c_runs)
            exp_p99_obs = math.fsum(
                float(
                    rt_by_run[r].draw_quantiles(range(len(c_meta["records_by_run"][r])), "t")[2]
                    or 0.0
                )
                for r in c_runs
            ) / len(c_runs)
            if (
                abs(float(c_targets["mean_latency"]["observed_point"]) - exp_mt_obs) > 1e-9
                or abs(float(c_targets["p95_latency"]["observed_point"]) - exp_p95_obs) > 1e-9
                or (
                    is_tail
                    and abs(float(c_targets["p99_latency"]["observed_point"]) - exp_p99_obs) > 1e-9
                )
            ):
                raise RuntimeError(
                    "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
                    f"contract (cell {cid!r} observed latency mismatch against source records)"
                )
            by_dl_blk = c_targets["deadline_completion_probability"]["by_deadline"]
            for d_v in eff_deadlines:
                dk = f"{d_v:.6f}"
                d_entry = by_dl_blk[f"deadline_{dk}"]
                exp_dl_lo = math.fsum(
                    float(
                        rt_by_run[r].draw_deadline_bound(
                            range(len(c_meta["records_by_run"][r])), dk, "lower"
                        )
                        or 0.0
                    )
                    for r in c_runs
                ) / len(c_runs)
                exp_dl_hi = math.fsum(
                    float(
                        rt_by_run[r].draw_deadline_bound(
                            range(len(c_meta["records_by_run"][r])), dk, "upper"
                        )
                        or 0.0
                    )
                    for r in c_runs
                ) / len(c_runs)
                if abs(float(d_entry["observed_point"]) - exp_dl_lo) > 1e-9 or (
                    d_entry.get("observed_upper_point") is not None
                    and abs(float(d_entry["observed_upper_point"]) - exp_dl_hi) > 1e-9
                ):
                    raise RuntimeError(
                        "Model A SELECTION pipeline adequacy evidence failed verification against "
                        f"§16 contract (cell {cid!r} deadline_{dk} observed bound mismatch)"
                    )

    # Pre-DEV note §1, decision 2: under v4 the tail-cell requirement does not apply to G5.
    if open_cell_count == 0 or (tail_cell_count == 0 and not is_v4_contract):
        raise RuntimeError(
            "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
            "contract (missing open-arrival or tail queueing cell in declared operating region)"
        )

    _verify_pipeline_targets_block(
        selection_adequacy.get("pipeline_targets"),
        is_open_arrival=True,
        is_tail_cell=not (is_v4_contract and tail_cell_count == 0),
        require_service_mean=False,
        expected_thresholds=expected_thresholds,
        eff_deadlines=eff_deadlines,
        uncertainty_policy=uncertainty_policy,
        context_prefix="pipeline_targets",
    )
    # Plausible point estimates and PASS labels do not authenticate predictions
    # or bootstrap intervals. Replay the deterministic SELECTION-only pipeline
    # with the actual fitted models and policies before allowing model freeze.
    recomputed = evaluate_selection_adequacy(
        selection_records,
        selection_report=selection_report,
        length_model=length_model,
        s0_fit=s0_fit,
        queue_policy=queue_policy,
        uncertainty_policy=uncertainty_policy,
        deadlines_s=deadlines_s,
        train_split_sha256=actual_train_split_sha256,
        selection_split_sha256=actual_selection_split_sha256,
        fitted_model_sha256=eff_fitted_sha,
        declared_operating_region=declared_region,
        selection_bundles=selection_bundles,
        selection_contract=selection_contract,
    )
    if json.dumps(selection_adequacy, sort_keys=True, allow_nan=False) != json.dumps(
        recomputed, sort_keys=True, allow_nan=False
    ):
        raise RuntimeError("Report does not match recomputed SELECTION adequacy evidence")
    return dict(selection_adequacy)


DEFAULT_DECLARED_OPERATING_REGION: tuple[str, ...] = (
    "E2:CONCURRENCY_CAP:C=1..8",
    "E3:POISSON_RHO:rho=0.40..0.75",
)


def verify_campaign_selection_gate_compatibility(
    config: Any,
    *,
    uncertainty_policy: UncertaintyPolicy | None = None,
    declared_operating_region: Sequence[str] | None = None,
    require_no_final_runs: bool = False,
    selection_contract: str | None = None,
) -> dict[str, Any]:
    """Expand runs directly from a TOML CampaignConfig and verify compatibility with the SELECTION adequacy gate.

    ``selection_contract=SELECTION_CONTRACT_V4`` applies pre-DEV note §1 (no OPEN-DEV tail cell, the
    G5 region RHO040/075/092); ``None`` keeps the earlier behaviour and output byte-identical.
    """
    from paper1.nvidia_contract import expand_runs

    is_v4_contract = _check_selection_contract(selection_contract)
    runs = expand_runs(config)
    u_policy = (
        uncertainty_policy
        if uncertainty_policy is not None
        else UncertaintyPolicy()
    )
    if is_v4_contract:
        if declared_operating_region is not None and tuple(declared_operating_region) != V4_G5_DECLARED_OPERATING_REGION:
            raise ValueError(
                f"the v4 G5 declared region must be {V4_G5_DECLARED_OPERATING_REGION}, "
                f"got {tuple(declared_operating_region)}"
            )
        declared_region = V4_G5_DECLARED_OPERATING_REGION
    else:
        declared_region = (
            tuple(declared_operating_region)
            if declared_operating_region is not None
            else DEFAULT_DECLARED_OPERATING_REGION
        )

    split_run_counts: dict[str, int] = {"TRAIN": 0, "SELECTION": 0, "FINAL": 0}
    split_completion_targets: dict[str, int] = {"TRAIN": 0, "SELECTION": 0, "FINAL": 0}
    runs_by_cell: dict[tuple[str, str], list[Any]] = {}

    for run in runs:
        sp_val = str(run.split.value)
        split_run_counts[sp_val] = split_run_counts.get(sp_val, 0) + 1
        split_completion_targets[sp_val] = (
            split_completion_targets.get(sp_val, 0) + int(run.completion_target)
        )
        runs_by_cell.setdefault((str(run.stage), str(run.cell_id)), []).append(run)

    errors: list[str] = []
    resolved_mode = getattr(
        getattr(config, "resolved_contract_mode", None),
        "value",
        getattr(getattr(config, "contract_mode", None), "value", None),
    )
    if resolved_mode == "PILOT_ONLY":
        errors.append("PILOT_ONLY_CONTRACT_CANNOT_CERTIFY_SELECTION_ADEQUACY")
    is_pilot = (
        require_no_final_runs
        or str(config.campaign_id).endswith(("-pilot", "-dev"))
        or resolved_mode in {"PILOT_ONLY", "DEVELOPMENT"}
    )
    if is_pilot and split_run_counts["FINAL"] > 0:
        errors.append(
            f"PILOT_MANIFEST_CONTAINS_FINAL_RUNS:count={split_run_counts['FINAL']}"
        )

    selection_cells_meta: dict[str, dict[str, Any]] = {}
    final_cids: list[str] = []

    for (stage, raw_cell_id), cell_runs in sorted(runs_by_cell.items()):
        cid = f"{stage}:{raw_cell_id}"
        train_runs = [r for r in cell_runs if str(r.split.value) == "TRAIN"]
        sel_runs = [r for r in cell_runs if str(r.split.value) == "SELECTION"]
        fin_runs = [r for r in cell_runs if str(r.split.value) == "FINAL"]

        if fin_runs:
            final_cids.append(cid)
            if train_runs or sel_runs:
                errors.append(f"MIXED_FINAL_AND_DEV_SPLITS_IN_CELL:{cid}")
            continue

        if not sel_runs:
            errors.append(f"DEVELOPMENT_CELL_MISSING_SELECTION_RUNS:{cid}")
            continue

        arr_mode = str(sel_runs[0].arrival_mode.value)
        rho_val = sel_runs[0].rho_nominal
        c_adm_vals = {
            int(r.client_concurrency)
            for r in sel_runs
            if r.client_concurrency is not None
        }
        is_tail = _is_tail_selection_cell(
            cell_id=cid,
            stage=stage,
            arrival_mode=arr_mode,
            rho_val=rho_val,
            uncertainty_policy=u_policy,
            selection_contract=selection_contract,
        )
        min_req_comp = (
            int(u_policy.tail["min_completions_per_run"])
            if is_tail
            else int(u_policy.ordinary_min_completions)
        )
        min_req_clusters = int(u_policy.min_clusters_for_decision)

        sel_seeds = sorted({int(r.replicate_seed) for r in sel_runs})
        train_seeds = sorted({int(r.replicate_seed) for r in train_runs})
        min_sel_comp = min(int(r.completion_target) for r in sel_runs)

        if len(sel_runs) < min_req_clusters or len(sel_seeds) < min_req_clusters:
            errors.append(
                f"INSUFFICIENT_SELECTION_REPLICATES:{cid}:runs={len(sel_runs)}:"
                f"seeds={len(sel_seeds)}:required={min_req_clusters}"
            )
        if min_sel_comp < min_req_comp:
            errors.append(
                f"INSUFFICIENT_SELECTION_COMPLETION_TARGET:{cid}:"
                f"got={min_sel_comp}:required={min_req_comp}"
            )

        selection_cells_meta[cid] = {
            "cell_id": cid,
            "stage": stage,
            "raw_cell_id": raw_cell_id,
            "arrival_mode": arr_mode,
            "rho_nominal": rho_val,
            "client_concurrency": (
                sel_runs[0].client_concurrency
                if sel_runs[0].client_concurrency is not None
                else None
            ),
            "c_adm_values": sorted(c_adm_vals),
            "is_tail_cell": is_tail,
            "n_train_runs": len(train_runs),
            "train_seeds": train_seeds,
            "n_selection_runs": len(sel_runs),
            "selection_seeds": sel_seeds,
            "selection_run_ids": [str(r.run_id) for r in sel_runs],
            "selection_completion_target_per_run": min_sel_comp,
            "required_completion_target_per_run": min_req_comp,
            "required_selection_replicates": min_req_clusters,
        }

    region_cell_coverage: dict[str, list[str]] = {
        str(reg): [] for reg in declared_region
    }
    covered_cids: set[str] = set()
    for reg_spec in declared_region:
        for cid, c_meta in selection_cells_meta.items():
            if _match_declared_region_spec(
                str(reg_spec),
                cell_id=cid,
                stage=str(c_meta["stage"]),
                arrival_mode=str(c_meta["arrival_mode"]),
                rho_val=c_meta["rho_nominal"],
                c_adm_values=set(c_meta["c_adm_values"]),
            ):
                region_cell_coverage[str(reg_spec)].append(cid)
                covered_cids.add(cid)
        if not region_cell_coverage[str(reg_spec)]:
            errors.append(f"UNCOVERED_DECLARED_OPERATING_REGION:{reg_spec}")

    in_region_gating_cids: list[str] = []
    stress_cids: list[str] = []
    for cid, c_meta in sorted(selection_cells_meta.items()):
        in_reg = cid in covered_cids
        c_meta["in_declared_region"] = in_reg
        if in_reg or str(c_meta["stage"]) == "E1":
            c_meta["gate_role"] = "IN_REGION_GATING"
            in_region_gating_cids.append(cid)
        else:
            c_meta["gate_role"] = "OUT_OF_REGION_STRESS"
            stress_cids.append(cid)

    result: dict[str, Any] = {
        "campaign_id": str(config.campaign_id),
        "schema_version": str(config.schema_version),
        "compatible": len(errors) == 0,
        "total_runs": len(runs),
        "split_run_counts": split_run_counts,
        "split_completion_targets": split_completion_targets,
        "declared_operating_region": [str(r) for r in declared_region],
        "region_cell_coverage": region_cell_coverage,
        "in_region_gating_cells": in_region_gating_cids,
        "out_of_region_stress_cells": stress_cids,
        "final_cells": sorted(final_cids),
        "selection_cells": selection_cells_meta,
        "errors": errors,
    }
    if is_v4_contract:
        result["selection_contract"] = SELECTION_CONTRACT_V4
    return result


def generate_reproducible_tables_and_figures(
    report: EvaluationReport,
    output_dir: Path,
) -> dict[str, Path]:
    """Deterministically generate machine-readable tables, Markdown/LaTeX summaries, and SVG figure on CPU."""
    output_dir = Path(output_dir)
    _assert_no_symlink_chain(output_dir)
    if output_dir.exists():
        raise FileExistsError(f"Refusing to overwrite existing output directory: {output_dir}")
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    staging_dir = output_dir.parent / f".{output_dir.name}.staging-{uuid.uuid4().hex}"

    try:
        tables_dir = staging_dir / "tables"
        figures_dir = staging_dir / "figures"
        reports_dir = staging_dir / "reports" / "nvidia-v1"
        for d in (tables_dir, figures_dir, reports_dir):
            d.mkdir(parents=True, exist_ok=True)

        rq_json_path = tables_dir / "rq1_to_rq4_summary.json"
        rq_md_path = tables_dir / "rq1_to_rq4_summary.md"
        rq_tex_path = tables_dir / "rq1_to_rq4_summary.tex"
        queue_strata_json_path = tables_dir / "queue_strata.json"
        queue_strata_md_path = tables_dir / "queue_strata.md"
        fig_svg_path = figures_dir / "response_time_summary.svg"
        report_json_path = reports_dir / "evaluation_report.json"

        is_v3 = report.schema_version == EVALUATION_REPORT_SCHEMA_V3

        if not is_v3:
            # Strict v1/v2 byte-identical preservation (§3.1, D4)
            is_verified_v2 = (
                isinstance(report.validation_scope, Mapping)
                and report.validation_scope.get("manifest_verified") is True
                and report.validation_scope.get("manifest_schema_version") == FROZEN_MANIFEST_SCHEMA_V2
            )
            effective_validation_scope: dict[str, Any] = (
                dict(report.validation_scope)
                if is_verified_v2
                else {
                    **dict(report.validation_scope),
                    "manifest_verified": False,
                    "provenance_mode": "LEGACY_AUDIT_RENDER_ONLY",
                    "queue_validation_status": "PENDING_T9",
                    "uncertainty_validation_status": "PENDING_T10",
                    "scientific_acceptance": False,
                }
            )

            rq_payload: dict[str, Any] = {
                "schema_version": report.schema_version,
                "manifest_sha256": report.manifest_sha256,
                "winning_family": report.winning_family,
                "metrics": dict(report.metrics),
                "adequacy": dict(report.adequacy),
                "validation_scope": effective_validation_scope,
                "strata": {str(k): dict(v) for k, v in report.strata.items()},
                "cell_summaries": [dict(c) for c in report.cell_summaries],
                "service_evaluation": {str(k): dict(v) for k, v in report.service_evaluation.items()},
                "queue_evaluation": {str(k): dict(v) for k, v in report.queue_evaluation.items()},
                "point_errors": {str(k): dict(v) for k, v in report.point_errors.items()},
                "scope_boundaries": {
                    "skipped_cells": ["LIN_8192_CONTEXT_OVERFLOW", "STRESS_RHO_1_00_1_10_OPTIONAL"],
                    "finite_scope": "FINITE_WINDOW_EMPTY_START_NOT_STATIONARY",
                    "lack_of_production_traffic": True,
                    "hardware_transfer_boundary": "SINGLE_A100_SXM_80GB_SAME_FAMILY_QWEN25_ONLY",
                },
                "rq_rows": [dict(r) for r in report.rq_rows],
            }
            encoded_json = (json.dumps(rq_payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
            rq_json_path.write_bytes(encoded_json)
            report_json_path.write_bytes(encoded_json)

            queue_strata_payload = {
                "schema_version": report.schema_version,
                "manifest_sha256": report.manifest_sha256,
                "validation_scope": effective_validation_scope,
                "strata": {str(k): dict(v) for k, v in report.strata.items()},
            }
            queue_strata_json_path.write_bytes(
                (json.dumps(queue_strata_payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
            )

            strata_md_lines = [
                "# Paper 1 Stratified Queue & Service Evaluation (T9)",
                "",
                f"- **Frozen Model Manifest SHA-256:** `{report.manifest_sha256}`",
                f"- **Report Schema Version:** `{report.schema_version}`",
                "- **Adequacy / Uncertainty Gate:** `PENDING_T10`",
                "",
                "| Stratum ID | Stage | Arrival Mode | Rho | Online Pred E[S] | Obs E[S] | Q0 Status | Q0 E[W] | Q1-serial Status | Q1-serial E[W] | Q1-state Status | Q2 Obs E[W] |",
                "| --- | --- | --- | --- | ---: | ---: | --- | --- | --- | --- | --- | ---: |",
            ]
            for s_id, s_data in report.strata.items():
                s_key = s_data.get("stratum_key", {})
                svc_ev = s_data.get("service_evaluation", {})
                qlad = s_data.get("queue_ladder", {})
                q0_d = qlad.get("Q0", {})
                q1s_d = qlad.get("Q1-serial", {})
                q1st_d = qlad.get("Q1-state", {})
                q2_d = qlad.get("Q2", {})
                rho_txt = f"{s_key['rho_target']:.2f}" if s_key.get("rho_target") is not None else "N/A"
                q0_w_txt = f"{q0_d['mean_wait_s']:.6f}" if q0_d.get("mean_wait_s") is not None else "N/A"
                q1s_w_txt = f"{q1s_d['mean_wait_s']:.6f}" if q1s_d.get("mean_wait_s") is not None else "N/A"
                strata_md_lines.append(
                    f"| `{s_id}` | `{s_key.get('stage', '')}` | `{s_key.get('arrival_mode', '')}` | {rho_txt} | "
                    f"{float(svc_ev.get('online_predicted_mean_s', 0.0)):.6f} | {float(svc_ev.get('observed_mean_s', 0.0)):.6f} | "
                    f"`{q0_d.get('status', 'N/A')}` | {q0_w_txt} | `{q1s_d.get('status', 'N/A')}` | {q1s_w_txt} | "
                    f"`{q1st_d.get('status', 'N/A')}` | {float(q2_d.get('mean_wait_s', 0.0)):.6f} |"
                )
            queue_strata_md_path.write_text("\n".join(strata_md_lines) + "\n", encoding="utf-8")

            md_lines = [
                "# Paper 1 Requirements-to-Results Traceability (RQ1–RQ4)",
                "",
                f"- **Frozen Model Manifest SHA-256:** `{report.manifest_sha256}`",
                f"- **Winning Service Family:** `{report.winning_family}`",
                "- **Skipped Candidate Cells:** `LIN_8192_CONTEXT_OVERFLOW`, `STRESS_RHO_1_00_1_10_OPTIONAL`",
                "- **Queue Scope:** `FINITE_WINDOW_EMPTY_START_NOT_STATIONARY`",
                "- **Production Traffic Claimed:** `False` (`lack_of_production_traffic = True`)",
                "- **Hardware / Model Transfer Boundary:** `SINGLE_A100_SXM_80GB_SAME_FAMILY_QWEN25_ONLY`",
                "",
                "| RQ | Topic | Winning Family | Primary Metric | Adequacy / Scope | Manifest Digest |",
                "| --- | --- | --- | ---: | --- | --- |",
            ]
            for r in report.rq_rows:
                md_lines.append(
                    f"| {r['rq_id']} | {r['topic']} | `{r['winning_family']}` | "
                    f"{r['metric']:.6f} | `{r['adequacy']}` | `{r['manifest_sha256'][:12]}` |"
                )
            rq_md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

            tex_lines = [
                "% Auto-generated by analysis.main.evaluate.generate_reproducible_tables_and_figures",
                "\\begin{tabular}{llrrll}",
                "\\hline",
                "RQ & Winning Family & Primary Metric & Adequacy / Scope & Manifest SHA-256 & Source Bundle SHA-256 \\\\",
                "\\hline",
            ]
            for r in report.rq_rows:
                src_sha = str(r.get("source_bundle_sha256", "pending"))[:12]
                man_sha = str(r["manifest_sha256"])[:12]
                adeq_str = str(r["adequacy"]).replace("_", "\\_")
                fam_str = str(r["winning_family"]).replace("_", "\\_")
                tex_lines.append(
                    f"{r['rq_id']} & \\texttt{{{fam_str}}} & {r['metric']:.6f} & "
                    f"\\texttt{{{adeq_str}}} & \\texttt{{{man_sha}}} & \\texttt{{{src_sha}}} \\\\"
                )
            tex_lines.extend(["\\hline", "\\end{tabular}"])
            rq_tex_path.write_text("\n".join(tex_lines) + "\n", encoding="utf-8")

            mean_t = report.metrics.get("mean_total_s", 0.0)
            p95_t = report.metrics.get("p95_total_s", 0.0)
            p99_t = report.metrics.get("p99_total_s", 0.0)
            svg_content = (
                '<svg xmlns="http://www.w3.org/2000/svg" width="480" height="240" viewBox="0 0 480 240">\n'
                f'  <title>Paper 1 Response Time Summary (manifest {report.manifest_sha256[:12]})</title>\n'
                f'  <text x="20" y="40" font-family="monospace" font-size="14">mean_total_s: {mean_t:.6f}</text>\n'
                f'  <text x="20" y="80" font-family="monospace" font-size="14">p95_total_s:  {p95_t:.6f}</text>\n'
                f'  <text x="20" y="120" font-family="monospace" font-size="14">p99_total_s:  {p99_t:.6f}</text>\n'
                "</svg>\n"
            )
            fig_svg_path.write_text(svg_content, encoding="utf-8")
            digest = hashlib.sha256(encoded_json).hexdigest()
            (reports_dir / "SHA256SUMS").write_text(
                f"{digest}  evaluation_report.json\n", encoding="utf-8"
            )

            rel_paths = {
                "rq_table_json": Path("tables/rq1_to_rq4_summary.json"),
                "rq_table_md": Path("tables/rq1_to_rq4_summary.md"),
                "rq_table_tex": Path("tables/rq1_to_rq4_summary.tex"),
                "queue_strata_json": Path("tables/queue_strata.json"),
                "queue_strata_md": Path("tables/queue_strata.md"),
                "latency_figure_svg": Path("figures/response_time_summary.svg"),
                "evaluation_report_json": Path("reports/nvidia-v1/evaluation_report.json"),
            }
        else:
            # v3 presentation & provenance package (§3.1–§3.6)
            reports_v2_dir = staging_dir / "reports" / "nvidia-remediation-v2"
            reports_v2_dir.mkdir(parents=True, exist_ok=True)
            remediation_v2_report_path = reports_v2_dir / "evaluation_report.json"
            package_manifest_path = reports_v2_dir / "package_manifest.json"
            remediation_v2_sums_path = reports_v2_dir / "SHA256SUMS"
            adeq_cells_json_path = tables_dir / "adequacy_cells.json"
            adeq_cells_md_path = tables_dir / "adequacy_cells.md"
            res_diag_json_path = tables_dir / "residual_diagnostics.json"
            res_diag_md_path = tables_dir / "residual_diagnostics.md"

            raw_vs = dict(report.validation_scope) if isinstance(report.validation_scope, Mapping) else {}
            src_eval_sha_override = raw_vs.pop("_source_evaluation_report_sha256", None)
            src_content_sha_override = raw_vs.pop("_source_report_content_sha256", None)
            cal_src_eval_sha_override = raw_vs.pop("_calibrated_source_evaluation_report_sha256", None)
            cal_src_content_sha_override = raw_vs.pop("_calibrated_source_report_content_sha256", None)
            repro_mode_override = raw_vs.pop("_reproduction_mode", None)

            is_direct_v3 = (
                raw_vs.get("manifest_verified") is True
                and raw_vs.get("manifest_schema_version") == FROZEN_MANIFEST_SCHEMA_V2
                and raw_vs.get("uncertainty_validation_status") == "HIERARCHICAL_BOOTSTRAP_T10"
            )
            if is_direct_v3 or raw_vs.get("provenance_mode") in (
                "REPRODUCED_FROM_TRUST_ANCHORED_V3_REPORT_JSON",
                "SYNTHETIC_DEMONSTRATION_NOT_EMPIRICAL",
                "UNANCHORED_LEGACY_AUDIT_RENDER_ONLY",
            ):
                effective_validation_scope = {
                    **raw_vs,
                    "scientific_acceptance": False,
                }
            else:
                effective_validation_scope = {
                    **raw_vs,
                    "manifest_verified": False,
                    "provenance_mode": "UNANCHORED_LEGACY_AUDIT_RENDER_ONLY",
                    "promotable_to_main_result": False,
                    "scientific_acceptance": False,
                }

            prov_mode = str(effective_validation_scope.get("provenance_mode", "DIRECT_MANIFEST_VERIFIED"))
            raw_ev_kind = effective_validation_scope.get("evidence_kind")
            ev_kind = (
                raw_ev_kind.strip()
                if isinstance(raw_ev_kind, str) and raw_ev_kind.strip()
                else "OFFLINE_SYNTHETIC"
            )
            effective_validation_scope["evidence_kind"] = ev_kind
            if prov_mode == "SYNTHETIC_DEMONSTRATION_NOT_EMPIRICAL" or ev_kind == "OFFLINE_SYNTHETIC":
                banner_str = "[SYNTHETIC_DEMONSTRATION_ONLY — NOT_EMPIRICAL_GPU_RESULT]"
            elif (
                prov_mode in ("LEGACY_AUDIT_RENDER_ONLY", "UNANCHORED_LEGACY_AUDIT_RENDER_ONLY")
                or ev_kind not in STRICT_VERIFIED_V3_EVIDENCE_KINDS
            ):
                banner_str = "[NON_PROMOTABLE_LEGACY_AUDIT_RENDER]"
            else:
                banner_str = "[PRE_ACCEPTANCE_EVALUATION_PACKAGE — SCIENTIFIC_ACCEPTANCE_FALSE]"

            core_payload: dict[str, Any] = {
                "schema_version": report.schema_version,
                "manifest_sha256": report.manifest_sha256,
                "winning_family": report.winning_family,
                "metrics": dict(report.metrics),
                "adequacy": dict(report.adequacy),
                "bootstrap_ci": dict(report.bootstrap_ci),
                "validation_scope": effective_validation_scope,
                "strata": {str(k): dict(v) for k, v in report.strata.items()},
                "cell_summaries": [dict(c) for c in report.cell_summaries],
                "service_evaluation": {str(k): dict(v) for k, v in report.service_evaluation.items()},
                "queue_evaluation": {str(k): dict(v) for k, v in report.queue_evaluation.items()},
                "point_errors": {str(k): dict(v) for k, v in report.point_errors.items()},
                "scope_boundaries": {
                    "skipped_cells": ["LIN_8192_CONTEXT_OVERFLOW", "STRESS_RHO_1_00_1_10_OPTIONAL"],
                    "finite_scope": "FINITE_WINDOW_EMPTY_START_NOT_STATIONARY",
                    "lack_of_production_traffic": True,
                    "hardware_transfer_boundary": "SINGLE_A100_SXM_80GB_SAME_FAMILY_QWEN25_ONLY",
                },
                "rq_rows": [dict(r) for r in report.rq_rows],
            }
            rendered_content_sha256 = hashlib.sha256(
                _canonical_report_json_bytes(core_payload)
            ).hexdigest()
            rq_payload = {
                **core_payload,
                "report_content_sha256": rendered_content_sha256,
            }
            encoded_json = _canonical_report_json_bytes(rq_payload)
            rq_json_path.write_bytes(encoded_json)
            report_json_path.write_bytes(encoded_json)
            remediation_v2_report_path.write_bytes(encoded_json)
            rendered_file_sha256 = hashlib.sha256(encoded_json).hexdigest()

            queue_strata_payload = {
                "schema_version": report.schema_version,
                "manifest_sha256": report.manifest_sha256,
                "validation_scope": effective_validation_scope,
                "strata": {str(k): dict(v) for k, v in report.strata.items()},
            }
            queue_strata_json_path.write_bytes(_canonical_report_json_bytes(queue_strata_payload))

            adeq_gate_header = str(
                effective_validation_scope.get("uncertainty_validation_status", "HIERARCHICAL_BOOTSTRAP_T10")
            )
            strata_md_lines = [
                "# Paper 1 Stratified Queue & Service Evaluation (T9–T11)",
                "",
                f"> **Provenance Notice:** `{banner_str}`",
                "",
                f"- **Frozen Model Manifest SHA-256:** `{report.manifest_sha256}`",
                f"- **Report Schema Version:** `{report.schema_version}`",
                f"- **Adequacy / Uncertainty Gate:** `{_escape_markdown_cell(adeq_gate_header)}`",
                f"- **Evidence Kind:** `{_escape_markdown_cell(ev_kind)}`",
                f"- **Scientific Acceptance:** `{effective_validation_scope.get('scientific_acceptance')}`",
                "",
                "| Stratum ID | Stage | Arrival Mode | Rho | Online Pred E[S] | Obs E[S] | Q0 Status | Q0 E[W] | Q1-serial Status | Q1-serial E[W] | Q1-state Status | Q1-state E[W] | Q2 Obs E[W] |",
                "| --- | --- | --- | --- | ---: | ---: | --- | --- | --- | --- | --- | --- | ---: |",
            ]
            for s_id, s_data in report.strata.items():
                s_key = s_data.get("stratum_key", {})
                svc_ev = s_data.get("service_evaluation", {})
                qlad = s_data.get("queue_ladder", {})
                q0_d = qlad.get("Q0", {})
                q1s_d = qlad.get("Q1-serial", {})
                q1st_d = qlad.get("Q1-state", {})
                q2_d = qlad.get("Q2", {})
                rho_txt = _fmt_num_or_status(s_key.get("rho_target"), status="N/A", fmt=".2f")
                onl_es_txt = _fmt_num_or_status(
                    svc_ev.get("online_predicted_mean_s"), status="UNSUPPORTED_SERVICE_MEAN"
                )
                obs_es_txt = _fmt_num_or_status(
                    svc_ev.get("observed_mean_s"), status="UNSUPPORTED_OBS_SERVICE_MEAN"
                )
                q0_st_txt = _escape_markdown_cell(str(q0_d.get("status", "N/A")))
                q0_w_txt = _fmt_num_or_status(q0_d.get("mean_wait_s"), status=q0_st_txt)
                q1s_st_txt = _escape_markdown_cell(str(q1s_d.get("status", "N/A")))
                q1s_w_txt = _fmt_num_or_status(q1s_d.get("mean_wait_s"), status=q1s_st_txt)
                q1st_st_txt = _escape_markdown_cell(str(q1st_d.get("status", "UNSUPPORTED_STATE_CONTRACT")))
                q1st_w_txt = _fmt_num_or_status(q1st_d.get("mean_wait_s"), status=q1st_st_txt)
                q2_w_txt = _fmt_num_or_status(q2_d.get("mean_wait_s"), status="CENSORED_MEAN")
                strata_md_lines.append(
                    f"| `{_escape_markdown_cell(str(s_id))}` | `{_escape_markdown_cell(str(s_key.get('stage', '')))}` | "
                    f"`{_escape_markdown_cell(str(s_key.get('arrival_mode', '')))}` | {rho_txt} | "
                    f"{onl_es_txt} | {obs_es_txt} | `{q0_st_txt}` | {q0_w_txt} | "
                    f"`{q1s_st_txt}` | {q1s_w_txt} | `{q1st_st_txt}` | {q1st_w_txt} | {q2_w_txt} |"
                )
            queue_strata_md_path.write_text("\n".join(strata_md_lines) + "\n", encoding="utf-8")

            md_lines = [
                "# Paper 1 Requirements-to-Results Traceability (RQ1–RQ4a/RQ4b, v3)",
                "",
                f"> **Provenance Notice:** `{banner_str}`",
                "",
                f"- **Frozen Model Manifest SHA-256:** `{report.manifest_sha256}`",
                f"- **Winning Service Family:** `{_escape_markdown_cell(report.winning_family)}`",
                f"- **Evidence Kind:** `{_escape_markdown_cell(ev_kind)}`",
                f"- **Provenance Mode:** `{_escape_markdown_cell(prov_mode)}`",
                "- **Skipped Candidate Cells:** `LIN_8192_CONTEXT_OVERFLOW`, `STRESS_RHO_1_00_1_10_OPTIONAL`",
                "- **Queue Scope:** `FINITE_WINDOW_EMPTY_START_NOT_STATIONARY`",
                "- **Production Traffic Claimed:** `False` (`lack_of_production_traffic = True`)",
                "- **Hardware / Model Transfer Boundary:** `SINGLE_A100_SXM_80GB_SAME_FAMILY_QWEN25_ONLY`",
                "",
                "| RQ | Stratum ID | Model / Stage / Transfer | Metric (Unit) | Value | Error Estimand (Unit) | 95% Error Interval | Clusters / Usable B / Flags | Adequacy | Manifest Digest |",
                "| --- | --- | --- | --- | ---: | --- | --- | --- | --- | --- |",
            ]
            for r in report.rq_rows:
                rq_id_txt = _escape_markdown_cell(str(r.get("rq_id", "")))
                sid_raw = r.get("stratum_id")
                sid_txt = f"`{_escape_markdown_cell(str(sid_raw))}`" if sid_raw is not None else f"`{_escape_markdown_cell(str(r.get('metric_status', 'MISSING')))}`"
                mod_stg_tm = (
                    f"`{_escape_markdown_cell(str(r.get('target_model_id', '')))}` / "
                    f"`{_escape_markdown_cell(str(r.get('target_stage', '')))}` / "
                    f"`{_escape_markdown_cell(str(r.get('transfer_mode', 'NOT_APPLICABLE')))}`"
                )
                m_name_unit = (
                    f"`{_escape_markdown_cell(str(r.get('metric_name', 'metric')))}` "
                    f"({_escape_markdown_cell(str(r.get('metric_unit', 's')))})"
                )
                m_status = _escape_markdown_cell(str(r.get("metric_status", "UNSUPPORTED")))
                val_txt = _fmt_num_or_status(r.get("metric"), status=m_status)
                err_est_unit = (
                    f"`{_escape_markdown_cell(str(r.get('error_estimand', 'N/A')))}` "
                    f"({_escape_markdown_cell(str(r.get('error_unit', 'N/A')))})"
                )
                iv_txt = _fmt_interval_or_status(r.get("error_interval"), status=m_status)
                flgs_seq = r.get("flags", ())
                flgs_joined = ",".join(_escape_markdown_cell(str(f)) for f in flgs_seq) if flgs_seq else "NONE"
                k_b_flags = f"k={int(r.get('n_clusters', 0))}, B={int(r.get('n_usable', 0))}, flags={flgs_joined}"
                adq_txt = f"`{_escape_markdown_cell(str(r.get('adequacy', 'INCONCLUSIVE')))}`"
                man_short = _escape_markdown_cell(str(r.get("manifest_sha256", report.manifest_sha256))[:12])
                md_lines.append(
                    f"| {rq_id_txt} | {sid_txt} | {mod_stg_tm} | {m_name_unit} | {val_txt} | "
                    f"{err_est_unit} | {iv_txt} | {k_b_flags} | {adq_txt} | `{man_short}` |"
                )
            rq_md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

            tex_lines = [
                "% Auto-generated by analysis.main.evaluate.generate_reproducible_tables_and_figures (v3)",
                f"% Provenance Banner: {banner_str}",
                f"\\noindent\\textbf{{{_escape_latex_text(banner_str)}}}\\\\[4pt]",
                "\\begin{tabular}{llllllllll}",
                "\\hline",
                "RQ & Stratum ID & Model/Stage/Transfer & Metric (Unit) & Value & Error Estimand (Unit) & 95\\% Error Interval & Clusters / B / Flags & Adequacy & Manifest SHA-256 \\\\",
                "\\hline",
            ]
            for r in report.rq_rows:
                rq_tex = _escape_latex_text(str(r.get("rq_id", "")))
                sid_raw = r.get("stratum_id")
                m_status_raw = str(r.get("metric_status", "UNSUPPORTED"))
                sid_tex = _escape_latex_text(str(sid_raw) if sid_raw is not None else m_status_raw)
                mst_tex = _escape_latex_text(
                    f"{r.get('target_model_id', '')}/{r.get('target_stage', '')}/{r.get('transfer_mode', 'NOT_APPLICABLE')}"
                )
                mname_tex = _escape_latex_text(
                    f"{r.get('metric_name', 'metric')} ({r.get('metric_unit', 's')})"
                )
                val_raw = _fmt_num_or_status(r.get("metric"), status=m_status_raw)
                val_tex = _escape_latex_text(val_raw)
                errest_tex = _escape_latex_text(
                    f"{r.get('error_estimand', 'N/A')} ({r.get('error_unit', 'N/A')})"
                )
                iv_raw = _fmt_interval_or_status(r.get("error_interval"), status=m_status_raw)
                iv_tex = _escape_latex_text(iv_raw)
                flgs_seq = r.get("flags", ())
                flgs_raw = ",".join(str(f) for f in flgs_seq) if flgs_seq else "NONE"
                kb_tex = _escape_latex_text(
                    f"k={int(r.get('n_clusters', 0))}, B={int(r.get('n_usable', 0))}, {flgs_raw}"
                )
                adq_tex = _escape_latex_text(str(r.get("adequacy", "INCONCLUSIVE")))
                man_tex = _escape_latex_text(str(r.get("manifest_sha256", report.manifest_sha256))[:12])
                tex_lines.append(
                    f"{rq_tex} & \\texttt{{{sid_tex}}} & \\texttt{{{mst_tex}}} & \\texttt{{{mname_tex}}} & "
                    f"\\texttt{{{val_tex}}} & \\texttt{{{errest_tex}}} & \\texttt{{{iv_tex}}} & "
                    f"\\texttt{{{kb_tex}}} & \\texttt{{{adq_tex}}} & \\texttt{{{man_tex}}} \\\\"
                )
            tex_lines.extend(["\\hline", "\\end{tabular}"])
            rq_tex_path.write_text("\n".join(tex_lines) + "\n", encoding="utf-8")

            svg_rows: list[str] = [
                f'  <title>Paper 1 v3 Stratum Summary (manifest {_escape_svg_xml(report.manifest_sha256[:12])})</title>',
                f'  <text x="20" y="30" font-family="monospace" font-size="12">{_escape_svg_xml(banner_str)}</text>',
                f'  <text x="20" y="50" font-family="monospace" font-size="12">provenance_mode={_escape_svg_xml(prov_mode)} scientific_acceptance=False</text>',
            ]
            y_pos = 80
            for r in report.rq_rows:
                sid_lbl = str(r.get("stratum_id") or r.get("metric_status", "MISSING"))
                val_lbl = _fmt_num_or_status(
                    r.get("metric"), status=str(r.get("metric_status", "UNSUPPORTED"))
                )
                iv_lbl = _fmt_interval_or_status(
                    r.get("error_interval"), status=str(r.get("metric_status", "NO_INTERVAL"))
                )
                line_txt = (
                    f"{r.get('rq_id')}: {sid_lbl} | {r.get('metric_name')}={val_lbl} | "
                    f"{r.get('error_estimand')}={iv_lbl} | adeq={r.get('adequacy')}"
                )
                svg_rows.append(
                    f'  <text x="20" y="{y_pos}" font-family="monospace" font-size="12">{_escape_svg_xml(line_txt)}</text>'
                )
                y_pos += 24
            svg_height = max(240, y_pos + 20)
            svg_content = (
                f'<svg xmlns="http://www.w3.org/2000/svg" width="920" height="{svg_height}" viewBox="0 0 920 {svg_height}">\n'
                + "\n".join(svg_rows)
                + "\n</svg>\n"
            )
            fig_svg_path.write_text(svg_content, encoding="utf-8")
            (reports_dir / "SHA256SUMS").write_text(
                f"{rendered_file_sha256}  evaluation_report.json\n", encoding="utf-8"
            )

            cells_payload = {
                "schema_version": report.schema_version,
                "manifest_sha256": report.manifest_sha256,
                "validation_scope": effective_validation_scope,
                "cells": {
                    str(s_id): {
                        "stratum_key": s_data.get("stratum_key", {}),
                        "run_ids": s_data.get("run_ids", []),
                        "adequacy": s_data.get("adequacy", {}),
                        "uncertainty": s_data.get("uncertainty", {}),
                    }
                    for s_id, s_data in report.strata.items()
                },
            }
            adeq_cells_json_path.write_bytes(_canonical_report_json_bytes(cells_payload))

            def _fmt_interval_with_flags_v3(m_entry: Mapping[str, Any] | None) -> str:
                if not isinstance(m_entry, Mapping):
                    return "N/A"
                lbl_esc = _escape_markdown_cell(str(m_entry.get("label", "N/A")))
                iv = m_entry.get("interval")
                if not isinstance(iv, Mapping) or iv.get("lower") is None or iv.get("upper") is None:
                    rsns = ",".join(_escape_markdown_cell(str(r)) for r in m_entry.get("reasons", ())) or "NONE"
                    return f"`{lbl_esc}` (interval=None, reasons={rsns})"
                merged_f: list[str] = []
                for f_item in list(m_entry.get("reasons", ())) + list(iv.get("flags", ())):
                    f_str = _escape_markdown_cell(str(f_item))
                    if f_str not in merged_f:
                        merged_f.append(f_str)
                flgs = ",".join(merged_f) or "NONE"
                iv_str = _fmt_interval_or_status([float(iv["lower"]), float(iv["upper"])], fmt=".4f")
                return (
                    f"`{lbl_esc}` {iv_str} "
                    f"(k={iv.get('n_clusters')}, B={iv.get('n_usable')}, flags={flgs})"
                )

            adeq_md_lines = [
                "# Paper 1 Hierarchical Bootstrap Cell Adequacy & Intervals (T10–T11)",
                "",
                f"> **Provenance Notice:** `{banner_str}`",
                "",
                f"- **Frozen Model Manifest SHA-256:** `{report.manifest_sha256}`",
                f"- **Report Schema Version:** `{report.schema_version}`",
                f"- **Uncertainty Gate:** `{_escape_markdown_cell(str(effective_validation_scope.get('uncertainty_validation_status')))}`",
                f"- **Scientific Acceptance:** `{effective_validation_scope.get('scientific_acceptance')}`",
                "",
                "| Stratum ID | Service Adequacy | Service E[S] Error Interval & Flags | Q0 Adequacy | Q0 E[W] Error Interval & Flags | Q1-serial Adequacy | Q1-serial E[W] Error Interval & Flags | Q1-serial p99[T] Error Interval & Flags | Q1-state Adequacy | Q1-state E[W] Error Interval & Flags | Residual Pattern Flags |",
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
            for s_id, s_data in report.strata.items():
                adq = s_data.get("adequacy", {})
                unc = s_data.get("uncertainty", {})
                svc_m = unc.get("service", {}).get("metrics", {}).get("service_mean")
                q0_m = unc.get("Q0", {}).get("metrics", {})
                q1s_m = unc.get("Q1-serial", {}).get("metrics", {})
                q1st_m = unc.get("Q1-state", {}).get("metrics", {})
                res_flgs = (
                    ",".join(_escape_markdown_cell(str(f)) for f in unc.get("residual_pattern", {}).get("flags", ()))
                    or "NONE"
                )
                adeq_md_lines.append(
                    f"| `{_escape_markdown_cell(str(s_id))}` | `{_escape_markdown_cell(str(adq.get('service', 'N/A')))}` | "
                    f"{_fmt_interval_with_flags_v3(svc_m)} | `{_escape_markdown_cell(str(adq.get('Q0', 'N/A')))}` | "
                    f"{_fmt_interval_with_flags_v3(q0_m.get('mean_wait_s'))} | "
                    f"`{_escape_markdown_cell(str(adq.get('Q1-serial', 'N/A')))}` | "
                    f"{_fmt_interval_with_flags_v3(q1s_m.get('mean_wait_s'))} | "
                    f"{_fmt_interval_with_flags_v3(q1s_m.get('p99_total_s'))} | "
                    f"`{_escape_markdown_cell(str(adq.get('Q1-state', 'N/A')))}` | "
                    f"{_fmt_interval_with_flags_v3(q1st_m.get('mean_wait_s'))} | "
                    f"`{res_flgs}` |"
                )
            adeq_cells_md_path.write_text("\n".join(adeq_md_lines) + "\n", encoding="utf-8")

            # Descriptive T11 residual diagnostics table (§3.5, D6)
            res_diag_payload = {
                "schema_version": report.schema_version,
                "manifest_sha256": report.manifest_sha256,
                "diagnostic_only": True,
                "validation_scope": effective_validation_scope,
                "by_stratum": {
                    str(s_id): s_data.get(
                        "residual_diagnostics",
                        {"diagnostic_only": True, "axes": {}},
                    )
                    for s_id, s_data in report.strata.items()
                },
            }
            res_diag_json_path.write_bytes(_canonical_report_json_bytes(res_diag_payload))

            res_md_lines = [
                "# Paper 1 Descriptive Service Residual Diagnostics Across Secondary Axes (T11, Non-Blocking)",
                "",
                f"> **Provenance Notice:** `{banner_str}`",
                "",
                "- **Role:** Descriptive diagnostic only (`diagnostic_only = True`); blocking adequacy rules use only `rho` (queue models) and `c_adm` (service) per T10 `D9`.",
                f"- **Frozen Model Manifest SHA-256:** `{report.manifest_sha256}`",
                "",
                "| Stratum ID | Axis | Group | Completed Requests | Runs Present | Observed E[S] (s) | Online Pred E[S] (s) | Mean Relative Service Residual |",
                "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |",
            ]
            for s_id, s_data in report.strata.items():
                r_diag = s_data.get("residual_diagnostics", {})
                axes_map = r_diag.get("axes", {}) if isinstance(r_diag, Mapping) else {}
                for axis_name in ("input_tokens", "output_tokens", "task_class", "arrival_order_window"):
                    for g_row in axes_map.get(axis_name, ()):
                        res_md_lines.append(
                            f"| `{_escape_markdown_cell(str(s_id))}` | `{axis_name}` | "
                            f"`{_escape_markdown_cell(str(g_row.get('group_label', '')))}` | "
                            f"{int(g_row.get('n_completed_requests', 0))} | "
                            f"{int(g_row.get('n_runs_present', 0))} | "
                            f"{_fmt_num_or_status(g_row.get('observed_mean_service_s'), status='null')} | "
                            f"{_fmt_num_or_status(g_row.get('online_predicted_mean_service_s'), status='null')} | "
                            f"{_fmt_num_or_status(g_row.get('mean_relative_service_residual'), status='null')} |"
                        )
            res_diag_md_path.write_text("\n".join(res_md_lines) + "\n", encoding="utf-8")

            src_eval_sha = str(src_eval_sha_override or rendered_file_sha256)
            src_content_sha = str(src_content_sha_override or rendered_content_sha256)
            repro_mode_label = str(repro_mode_override or "DIRECT_EVALUATE_FINAL_V3")

            tracked_rel_files = (
                Path("tables/rq1_to_rq4_summary.json"),
                Path("tables/rq1_to_rq4_summary.md"),
                Path("tables/rq1_to_rq4_summary.tex"),
                Path("tables/queue_strata.json"),
                Path("tables/queue_strata.md"),
                Path("tables/adequacy_cells.json"),
                Path("tables/adequacy_cells.md"),
                Path("tables/residual_diagnostics.json"),
                Path("tables/residual_diagnostics.md"),
                Path("figures/response_time_summary.svg"),
                Path("reports/nvidia-v1/evaluation_report.json"),
                Path("reports/nvidia-remediation-v2/evaluation_report.json"),
            )
            file_digests_map = {
                rel_p.as_posix(): hashlib.sha256((staging_dir / rel_p).read_bytes()).hexdigest()
                for rel_p in tracked_rel_files
            }
            pkg_manifest_payload: dict[str, Any] = {
                "schema_version": "paper1-evaluation-package-manifest-v2",
                "report_schema_version": report.schema_version,
                "manifest_sha256": report.manifest_sha256,
                "reproduction_mode": repro_mode_label,
                "provenance_mode": prov_mode,
                "evidence_kind": ev_kind,
                "scientific_acceptance": False,
                "source_evaluation_report_sha256": src_eval_sha,
                "source_report_content_sha256": src_content_sha,
                "rendered_evaluation_report_sha256": rendered_file_sha256,
                "rendered_report_content_sha256": rendered_content_sha256,
                "files": file_digests_map,
            }
            if cal_src_eval_sha_override is not None:
                pkg_manifest_payload["calibrated_source_evaluation_report_sha256"] = str(
                    cal_src_eval_sha_override
                )
            if cal_src_content_sha_override is not None:
                pkg_manifest_payload["calibrated_source_report_content_sha256"] = str(
                    cal_src_content_sha_override
                )
            pkg_manifest_bytes = _canonical_report_json_bytes(pkg_manifest_payload)
            package_manifest_path.write_bytes(pkg_manifest_bytes)
            pkg_manifest_sha = hashlib.sha256(pkg_manifest_bytes).hexdigest()

            sums_lines = [
                f"{sha_hex}  {rel_posix}"
                for rel_posix, sha_hex in sorted(
                    {
                        **file_digests_map,
                        "reports/nvidia-remediation-v2/package_manifest.json": pkg_manifest_sha,
                    }.items()
                )
            ]
            remediation_v2_sums_path.write_text("\n".join(sums_lines) + "\n", encoding="utf-8")

            rel_paths = {
                "rq_table_json": Path("tables/rq1_to_rq4_summary.json"),
                "rq_table_md": Path("tables/rq1_to_rq4_summary.md"),
                "rq_table_tex": Path("tables/rq1_to_rq4_summary.tex"),
                "queue_strata_json": Path("tables/queue_strata.json"),
                "queue_strata_md": Path("tables/queue_strata.md"),
                "latency_figure_svg": Path("figures/response_time_summary.svg"),
                "evaluation_report_json": Path("reports/nvidia-v1/evaluation_report.json"),
                "adequacy_cells_json": Path("tables/adequacy_cells.json"),
                "adequacy_cells_md": Path("tables/adequacy_cells.md"),
                "residual_diagnostics_json": Path("tables/residual_diagnostics.json"),
                "residual_diagnostics_md": Path("tables/residual_diagnostics.md"),
                "remediation_v2_report_json": Path("reports/nvidia-remediation-v2/evaluation_report.json"),
                "package_manifest_json": Path("reports/nvidia-remediation-v2/package_manifest.json"),
                "remediation_v2_sha256sums": Path("reports/nvidia-remediation-v2/SHA256SUMS"),
            }

        os.replace(staging_dir, output_dir)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    return {k: output_dir / v for k, v in rel_paths.items()}


def _verify_report_file_and_payload(
    report_path: Path,
    *,
    expected_report_sha256: str | None,
    expected_manifest_sha256: str | None,
    require_trust_anchor: bool,
    context_label: str = "evaluation_report",
) -> tuple[dict[str, Any], str, str]:
    """Verify report file bytes, sibling SHA256SUMS, and internal canonical payload hashes."""
    report_path = Path(report_path)
    _assert_no_symlink_chain(report_path)
    if not report_path.is_file():
        raise ManifestIntegrityError(f"missing {context_label} file: {report_path}")
    raw_bytes = report_path.read_bytes()
    file_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    if require_trust_anchor:
        if expected_report_sha256 is None:
            raise ManifestIntegrityError(
                f"{context_label} requires an external trust anchor (expected_report_sha256 or verified anchor_receipt_path)"
            )
        if expected_manifest_sha256 is None:
            raise ManifestIntegrityError(
                f"{context_label} requires expected_manifest_sha256"
            )

    if expected_report_sha256 is not None:
        _require_hex64(expected_report_sha256, f"expected_{context_label}_sha256")
        if file_sha256 != expected_report_sha256:
            raise ManifestIntegrityError(
                f"{context_label} SHA-256 mismatch: expected={expected_report_sha256} actual={file_sha256}"
            )

    if expected_manifest_sha256 is not None:
        _require_hex64(expected_manifest_sha256, f"expected_{context_label}_manifest_sha256")

    sums_path = report_path.parent / "SHA256SUMS"
    if sums_path.exists():
        _assert_no_symlink_chain(sums_path)
        matched_entry = False
        for line in sums_path.read_text(encoding="utf-8").splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and Path(parts[-1]).name == report_path.name:
                matched_entry = True
                if parts[0] != file_sha256:
                    raise ManifestIntegrityError(
                        f"{context_label} sibling SHA256SUMS mismatch: sums={parts[0]} actual={file_sha256}"
                    )
        if not matched_entry and require_trust_anchor:
            raise ManifestIntegrityError(
                f"sibling SHA256SUMS at {sums_path} has no entry for {report_path.name}"
            )

    raw_obj = _strict_json_loads_any(raw_bytes.decode("utf-8"), context=str(report_path))
    if not isinstance(raw_obj, dict):
        raise TypeError(f"{report_path} must contain a JSON object")
    for req_k in ("manifest_sha256", "winning_family", "metrics", "adequacy", "rq_rows"):
        if req_k not in raw_obj:
            raise ValueError(f"{report_path} is missing required field {req_k!r}")

    manifest_sha = str(raw_obj["manifest_sha256"])
    if expected_manifest_sha256 is not None and manifest_sha != expected_manifest_sha256:
        raise ManifestIntegrityError(
            f"manifest digest mismatch: expected={expected_manifest_sha256} actual={manifest_sha}"
        )

    schema_ver = str(raw_obj.get("schema_version", "paper1-final-evaluation-report-v1"))
    if schema_ver == EVALUATION_REPORT_SCHEMA_V3 or "report_content_sha256" in raw_obj:
        if "report_content_sha256" not in raw_obj:
            raise ManifestIntegrityError(
                f"{context_label} v3 payload is missing 'report_content_sha256'"
            )
        claimed_content_sha = str(raw_obj["report_content_sha256"])
        _require_hex64(claimed_content_sha, f"{context_label}.report_content_sha256")
        core_source = {k: v for k, v in raw_obj.items() if k != "report_content_sha256"}
        computed_content_sha = hashlib.sha256(_canonical_report_json_bytes(core_source)).hexdigest()
        if computed_content_sha != claimed_content_sha:
            raise ManifestIntegrityError(
                f"{context_label} report_content_sha256 mismatch: expected={claimed_content_sha} actual={computed_content_sha}"
            )
        content_sha256 = computed_content_sha
    else:
        content_sha256 = file_sha256

    expected_eval_digest = hashlib.sha256(
        json.dumps(
            {
                "metrics": raw_obj["metrics"],
                "adequacy": raw_obj["adequacy"],
                "strata": raw_obj.get("strata", {}),
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()
    rq_rows_raw = raw_obj.get("rq_rows")
    if not isinstance(rq_rows_raw, list) or not rq_rows_raw:
        raise ManifestIntegrityError(f"{context_label} rq_rows must be a non-empty list")
    for idx_r, r_item in enumerate(rq_rows_raw):
        if not isinstance(r_item, Mapping):
            raise ManifestIntegrityError(f"{context_label} rq_rows[{idx_r}] must be a mapping")
        if r_item.get("manifest_sha256") != manifest_sha:
            raise ManifestIntegrityError(
                f"{context_label} rq_rows[{idx_r}] manifest_sha256 mismatch"
            )
        if r_item.get("evaluation_digest") != expected_eval_digest:
            raise ManifestIntegrityError(
                f"{context_label} rq_rows[{idx_r}] evaluation_digest mismatch: expected={expected_eval_digest} actual={r_item.get('evaluation_digest')}"
            )

    return raw_obj, file_sha256, content_sha256


def _require_strict_verified_v3_evidence_kind(
    scope_map: Mapping[str, Any],
    *,
    context_label: str,
) -> str:
    ev_kind = scope_map.get("evidence_kind")
    if ev_kind == "OFFLINE_SYNTHETIC":
        raise ManifestIntegrityError(
            f"STRICT_VERIFIED_V3 rejects OFFLINE_SYNTHETIC {context_label}; "
            "use reproduction_mode='SYNTHETIC_V3_DEMO'"
        )
    if (
        not isinstance(ev_kind, str)
        or not ev_kind.strip()
        or ev_kind not in STRICT_VERIFIED_V3_EVIDENCE_KINDS
    ):
        raise ManifestIntegrityError(
            f"STRICT_VERIFIED_V3 requires {context_label} validation_scope.evidence_kind in "
            f"{sorted(STRICT_VERIFIED_V3_EVIDENCE_KINDS)}, got {ev_kind!r}; "
            "use reproduction_mode='SYNTHETIC_V3_DEMO' for synthetic reports"
        )
    if scope_map.get("promotable_to_main_result") is False or scope_map.get(
        "provenance_mode"
    ) not in (
        None,
        "DIRECT_MANIFEST_VERIFIED",
        "REPRODUCED_FROM_TRUST_ANCHORED_V3_REPORT_JSON",
    ):
        raise ManifestIntegrityError(
            f"STRICT_VERIFIED_V3 rejects non-promotable or legacy-audit {context_label} "
            f"(provenance_mode={scope_map.get('provenance_mode')!r}, "
            f"promotable_to_main_result={scope_map.get('promotable_to_main_result')!r})"
        )
    return ev_kind


def reproduce_package_from_files(
    evaluation_report_path: Path,
    output_dir: Path,
    *,
    expected_manifest_sha256: str | None = None,
    expected_report_sha256: str | None = None,
    anchor_receipt_path: Path | None = None,
    expected_anchor_receipt_sha256: str | None = None,
    reproduction_mode: Literal["LEGACY_AUDIT", "SYNTHETIC_V3_DEMO", "STRICT_VERIFIED_V3"] = "LEGACY_AUDIT",
    require_verified_v3: bool = False,
    calibrated_evaluation_report_path: Path | None = None,
    expected_calibrated_report_sha256: str | None = None,
    expected_calibrated_manifest_sha256: str | None = None,
) -> dict[str, Path]:
    """Single-command CPU reproduction of tables and figures from verified evaluation report JSON without GPU/network."""
    output_dir = Path(output_dir)
    _assert_no_symlink_chain(output_dir)
    if output_dir.exists():
        raise FileExistsError(f"Refusing to overwrite existing output directory: {output_dir}")

    effective_mode = (
        "STRICT_VERIFIED_V3"
        if require_verified_v3 and reproduction_mode == "LEGACY_AUDIT"
        else reproduction_mode
    )
    if effective_mode not in ("LEGACY_AUDIT", "SYNTHETIC_V3_DEMO", "STRICT_VERIFIED_V3"):
        raise ValueError(f"Unsupported reproduction_mode: {effective_mode!r}")

    if anchor_receipt_path is not None:
        anchor_receipt_path = Path(anchor_receipt_path)
        if expected_anchor_receipt_sha256 is None:
            raise ManifestIntegrityError(
                "expected_anchor_receipt_sha256 is required when anchor_receipt_path is provided"
            )
        _require_hex64(expected_anchor_receipt_sha256, "expected_anchor_receipt_sha256")
        _assert_no_symlink_chain(anchor_receipt_path)
        if not anchor_receipt_path.is_file():
            raise ManifestIntegrityError(f"missing anchor receipt file: {anchor_receipt_path}")
        anchor_bytes = anchor_receipt_path.read_bytes()
        actual_anchor_sha = hashlib.sha256(anchor_bytes).hexdigest()
        if actual_anchor_sha != expected_anchor_receipt_sha256:
            raise ManifestIntegrityError(
                f"anchor receipt SHA-256 mismatch: expected={expected_anchor_receipt_sha256} actual={actual_anchor_sha}"
            )
        anchor_obj = _strict_json_loads_any(
            anchor_bytes.decode("utf-8"), context=str(anchor_receipt_path)
        )
        if not isinstance(anchor_obj, Mapping):
            raise ManifestIntegrityError("anchor receipt must be a JSON object")
        rec_rep_sha = anchor_obj.get("expected_report_sha256") or anchor_obj.get(
            "evaluation_report_sha256"
        )
        rec_man_sha = anchor_obj.get("expected_manifest_sha256") or anchor_obj.get(
            "manifest_sha256"
        )
        if not isinstance(rec_rep_sha, str) or not isinstance(rec_man_sha, str):
            raise ManifestIntegrityError(
                "anchor receipt must contain 'expected_report_sha256' and 'expected_manifest_sha256'"
            )
        _require_hex64(rec_rep_sha, "anchor_receipt.expected_report_sha256")
        _require_hex64(rec_man_sha, "anchor_receipt.expected_manifest_sha256")
        if expected_report_sha256 is not None and expected_report_sha256 != rec_rep_sha:
            raise ManifestIntegrityError(
                "expected_report_sha256 conflicts with anchor_receipt_path"
            )
        if expected_manifest_sha256 is not None and expected_manifest_sha256 != rec_man_sha:
            raise ManifestIntegrityError(
                "expected_manifest_sha256 conflicts with anchor_receipt_path"
            )
        expected_report_sha256 = rec_rep_sha
        expected_manifest_sha256 = rec_man_sha

    require_anchor = effective_mode in ("STRICT_VERIFIED_V3", "SYNTHETIC_V3_DEMO")
    raw, source_file_sha256, source_content_sha256 = _verify_report_file_and_payload(
        evaluation_report_path,
        expected_report_sha256=expected_report_sha256,
        expected_manifest_sha256=expected_manifest_sha256,
        require_trust_anchor=require_anchor,
        context_label="evaluation_report",
    )

    schema_ver = str(raw.get("schema_version", "paper1-final-evaluation-report-v1"))
    manifest_sha = str(raw["manifest_sha256"])
    raw_scope = raw.get("validation_scope")
    raw_scope_map = dict(raw_scope) if isinstance(raw_scope, Mapping) else {}
    raw_strata = raw.get("strata", {})
    strata_map: dict[str, dict[str, Any]] = (
        {str(k): dict(v) for k, v in dict(raw_strata).items()}
        if isinstance(raw_strata, Mapping)
        else {}
    )

    if effective_mode in ("STRICT_VERIFIED_V3", "SYNTHETIC_V3_DEMO"):
        if schema_ver != EVALUATION_REPORT_SCHEMA_V3:
            raise ManifestIntegrityError(
                f"{effective_mode} requires schema_version={EVALUATION_REPORT_SCHEMA_V3!r}, got {schema_ver!r}"
            )
        if raw_scope_map.get("uncertainty_validation_status") != "HIERARCHICAL_BOOTSTRAP_T10":
            raise ManifestIntegrityError(
                f"{effective_mode} requires uncertainty_validation_status='HIERARCHICAL_BOOTSTRAP_T10'"
            )

    if effective_mode == "STRICT_VERIFIED_V3":
        _require_strict_verified_v3_evidence_kind(
            raw_scope_map,
            context_label="reports",
        )
        if not strata_map:
            raise ManifestIntegrityError("STRICT_VERIFIED_V3 requires non-empty strata")
        for sid, s_entry in strata_map.items():
            s_key = s_entry.get("stratum_key", {})
            if not isinstance(s_key, Mapping):
                raise ManifestIntegrityError(f"stratum {sid!r} is missing stratum_key mapping")
            if s_key.get("model_id_explicit") is not True:
                raise ManifestIntegrityError(
                    f"STRICT_VERIFIED_V3 requires model_id_explicit=True on stratum {sid!r}"
                )
            stg = str(s_key.get("stage", ""))
            mod_id = str(s_key.get("model_id", ""))
            tm_val = str(s_key.get("transfer_mode", ""))
            if stg == "E5":
                if s_key.get("transfer_mode_explicit") is not True:
                    raise ManifestIntegrityError(
                        f"STRICT_VERIFIED_V3 requires transfer_mode_explicit=True on E5 stratum {sid!r}"
                    )
                if mod_id != "external3b" or tm_val not in ("ZERO_SHOT", "CALIBRATED"):
                    raise ManifestIntegrityError(
                        f"STRICT_VERIFIED_V3 E5 stratum {sid!r} must have model_id='external3b' and transfer_mode in ('ZERO_SHOT', 'CALIBRATED')"
                    )
            elif stg in ("E1", "E2", "E3", "E4"):
                if mod_id != "main7b" or tm_val != "NOT_APPLICABLE":
                    raise ManifestIntegrityError(
                        f"STRICT_VERIFIED_V3 stage {stg!r} stratum {sid!r} must have model_id='main7b' and transfer_mode='NOT_APPLICABLE'"
                    )
            else:
                raise ManifestIntegrityError(
                    f"STRICT_VERIFIED_V3 stratum {sid!r} has unrecognized stage {stg!r}"
                )

    rq_rows_tuple: tuple[Mapping[str, Any], ...] = tuple(dict(r) for r in raw["rq_rows"])
    cal_file_sha: str | None = None
    cal_content_sha: str | None = None
    if calibrated_evaluation_report_path is not None:
        if schema_ver != EVALUATION_REPORT_SCHEMA_V3:
            raise ManifestIntegrityError(
                "calibrated_evaluation_report_path is only supported for v3 evaluation reports"
            )
        cal_raw, cal_file_sha, cal_content_sha = _verify_report_file_and_payload(
            calibrated_evaluation_report_path,
            expected_report_sha256=expected_calibrated_report_sha256,
            expected_manifest_sha256=expected_calibrated_manifest_sha256,
            require_trust_anchor=True,
            context_label="calibrated_evaluation_report",
        )
        if str(cal_raw.get("schema_version")) != EVALUATION_REPORT_SCHEMA_V3:
            raise ManifestIntegrityError(
                "calibrated_evaluation_report_path must have schema_version='paper1-final-evaluation-report-v3'"
            )
        cal_manifest_sha = str(cal_raw.get("manifest_sha256", ""))
        if cal_manifest_sha == manifest_sha:
            raise ManifestIntegrityError(
                "calibrated_evaluation_report_path must come from a distinct frozen 3B manifest, not the primary manifest"
            )
        cal_scope_raw = cal_raw.get("validation_scope")
        cal_scope_map = dict(cal_scope_raw) if isinstance(cal_scope_raw, Mapping) else {}
        if cal_scope_map.get("uncertainty_validation_status") != "HIERARCHICAL_BOOTSTRAP_T10":
            raise ManifestIntegrityError(
                "calibrated_evaluation_report_path requires uncertainty_validation_status='HIERARCHICAL_BOOTSTRAP_T10'"
            )
        if effective_mode == "STRICT_VERIFIED_V3":
            _require_strict_verified_v3_evidence_kind(
                cal_scope_map,
                context_label="calibrated_evaluation_report_path",
            )
        cal_strata_raw = cal_raw.get("strata", {})
        cal_strata_map: dict[str, dict[str, Any]] = {}
        if isinstance(cal_strata_raw, Mapping):
            for c_sid, c_st in cal_strata_raw.items():
                if not isinstance(c_st, Mapping):
                    continue
                c_sk = c_st.get("stratum_key", {})
                if (
                    isinstance(c_sk, Mapping)
                    and c_sk.get("model_id") == "external3b"
                    and c_sk.get("stage") == "E5"
                    and c_sk.get("transfer_mode") == "CALIBRATED"
                ):
                    if effective_mode == "STRICT_VERIFIED_V3":
                        if c_sk.get("model_id_explicit") is not True:
                            raise ManifestIntegrityError(
                                f"STRICT_VERIFIED_V3 requires model_id_explicit=True on calibrated stratum {c_sid!r}"
                            )
                        if c_sk.get("transfer_mode_explicit") is not True:
                            raise ManifestIntegrityError(
                                f"STRICT_VERIFIED_V3 requires transfer_mode_explicit=True on calibrated stratum {c_sid!r}"
                            )
                    cal_strata_map[str(c_sid)] = dict(c_st)
        if not cal_strata_map:
            raise ManifestIntegrityError(
                "calibrated_evaluation_report_path contains no external3b E5 CALIBRATED strata"
            )
        # Extract deadline key from existing RQ4a row
        dl_vals: list[float] = [0.5]
        for r_existing in rq_rows_tuple:
            m_nm = str(r_existing.get("metric_name", ""))
            if m_nm.startswith("deadline_"):
                try:
                    dl_vals = [float(m_nm.split("_", 1)[1])]
                except ValueError:
                    dl_vals = [0.5]
                break
        base_common_scope = {
            "source_bundle_sha256": str(rq_rows_tuple[0].get("source_bundle_sha256", "pending")),
            "manifest_sha256": manifest_sha,
            "evaluation_digest": str(rq_rows_tuple[0].get("evaluation_digest", "")),
            "skipped_cells": ["LIN_8192_CONTEXT_OVERFLOW", "STRESS_RHO_1_00_1_10_OPTIONAL"],
            "finite_scope": "FINITE_WINDOW_EMPTY_START_NOT_STATIONARY",
            "lack_of_production_traffic": True,
            "hardware_transfer_boundary": "SINGLE_A100_SXM_80GB_SAME_FAMILY_QWEN25_ONLY",
        }
        rq_rows_tuple = _build_v3_rq_rows(
            strata_map,
            winning_family=str(raw["winning_family"]),
            effective_deadlines=dl_vals,
            common_scope=base_common_scope,
            calibrated_strata=cal_strata_map,
            calibrated_winning_family=str(cal_raw["winning_family"]),
            calibrated_manifest_sha256=cal_manifest_sha,
        )

    cal_scope_extras: dict[str, Any] = {}
    if cal_file_sha is not None and cal_content_sha is not None:
        cal_scope_extras = {
            "calibrated_source_evaluation_report_sha256": cal_file_sha,
            "calibrated_source_report_content_sha256": cal_content_sha,
            "_calibrated_source_evaluation_report_sha256": cal_file_sha,
            "_calibrated_source_report_content_sha256": cal_content_sha,
        }

    if schema_ver != EVALUATION_REPORT_SCHEMA_V3:
        # Preserve exact pre-T11 validation_scope for v1/v2 reports (§3.1, D4)
        rendered_scope: dict[str, Any] = (
            {
                **raw_scope_map,
                "manifest_verified": False,
                "provenance_mode": "LEGACY_AUDIT_RENDER_ONLY",
            }
            if isinstance(raw_scope, Mapping)
            else {
                "manifest_verified": False,
                "provenance_mode": "LEGACY_AUDIT_RENDER_ONLY",
                "queue_validation_status": "PENDING_T9",
                "uncertainty_validation_status": "PENDING_T10",
                "scientific_acceptance": False,
            }
        )
    elif effective_mode == "STRICT_VERIFIED_V3":
        rendered_scope = {
            **raw_scope_map,
            **cal_scope_extras,
            "manifest_verified": False,
            "provenance_mode": "REPRODUCED_FROM_TRUST_ANCHORED_V3_REPORT_JSON",
            "source_evaluation_report_sha256": source_file_sha256,
            "source_report_content_sha256": source_content_sha256,
            "scientific_acceptance": False,
            "_source_evaluation_report_sha256": source_file_sha256,
            "_source_report_content_sha256": source_content_sha256,
            "_reproduction_mode": effective_mode,
        }
    elif effective_mode == "SYNTHETIC_V3_DEMO":
        rendered_scope = {
            **raw_scope_map,
            **cal_scope_extras,
            "evidence_kind": "OFFLINE_SYNTHETIC",
            "manifest_verified": False,
            "provenance_mode": "SYNTHETIC_DEMONSTRATION_NOT_EMPIRICAL",
            "promotable_to_main_result": False,
            "source_evaluation_report_sha256": source_file_sha256,
            "source_report_content_sha256": source_content_sha256,
            "scientific_acceptance": False,
            "_source_evaluation_report_sha256": source_file_sha256,
            "_source_report_content_sha256": source_content_sha256,
            "_reproduction_mode": effective_mode,
        }
    else:
        rendered_scope = {
            **raw_scope_map,
            **cal_scope_extras,
            "manifest_verified": False,
            "provenance_mode": "UNANCHORED_LEGACY_AUDIT_RENDER_ONLY",
            "promotable_to_main_result": False,
            "source_evaluation_report_sha256": source_file_sha256,
            "source_report_content_sha256": source_content_sha256,
            "scientific_acceptance": False,
            "_source_evaluation_report_sha256": source_file_sha256,
            "_source_report_content_sha256": source_content_sha256,
            "_reproduction_mode": effective_mode,
        }

    raw_cells = raw.get("cell_summaries", [])
    raw_svc_ev = raw.get("service_evaluation", {})
    raw_q_ev = raw.get("queue_evaluation", {})
    raw_pt_err = raw.get("point_errors", {})
    raw_boot = raw.get("bootstrap_ci", {})
    report = EvaluationReport(
        schema_version=schema_ver,
        manifest_sha256=manifest_sha,
        winning_family=str(raw["winning_family"]),
        metrics={str(k): float(v) for k, v in dict(raw["metrics"]).items()},
        adequacy={
            str(k): (dict(v) if isinstance(v, Mapping) else str(v))
            for k, v in dict(raw["adequacy"]).items()
        },
        bootstrap_ci=dict(raw_boot) if isinstance(raw_boot, Mapping) else {},
        rq_rows=rq_rows_tuple,
        validation_scope=rendered_scope,
        strata=strata_map,
        cell_summaries=tuple(dict(c) for c in raw_cells) if isinstance(raw_cells, list) else (),
        service_evaluation={str(k): dict(v) for k, v in dict(raw_svc_ev).items()} if isinstance(raw_svc_ev, Mapping) else {},
        queue_evaluation={str(k): dict(v) for k, v in dict(raw_q_ev).items()} if isinstance(raw_q_ev, Mapping) else {},
        point_errors={str(k): dict(v) for k, v in dict(raw_pt_err).items()} if isinstance(raw_pt_err, Mapping) else {},
    )
    return generate_reproducible_tables_and_figures(report, output_dir)
