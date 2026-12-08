from __future__ import annotations

import contextlib
import hashlib
import json
import os
import random
import sys
import tarfile
import time
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

from paper1 import nvidia_raw_evidence as _raw_evidence

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence

    from paper1.nvidia_contract import RunPlan

MACROBLOCK_ORDER: tuple[tuple[str, int], ...] = (
    ("main7b", 11),
    ("external3b", 11),
    ("external3b", 29),
    ("main7b", 29),
    ("main7b", 47),
    ("external3b", 47),
)

EXTENDED_MACROBLOCK_ORDER: tuple[tuple[str, int], ...] = (
    *MACROBLOCK_ORDER,
    ("external3b", 61),
    ("main7b", 61),
    ("main7b", 79),
    ("external3b", 79),
)


class CampaignState(StrEnum):
    PREPARED = "PREPARED"
    PREFLIGHT_OK = "PREFLIGHT_OK"
    QUALIFIED = "QUALIFIED"
    ESTIMATED = "ESTIMATED"
    MAIN_READY = "MAIN_READY"
    COLLECTING = "COLLECTING"
    CAPTURE_COMPLETE = "CAPTURE_COMPLETE"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    COPY_VERIFIED = "COPY_VERIFIED"


class ArtifactSufficiencyStatus(StrEnum):
    INCOMPLETE = "INCOMPLETE"
    DATA_CAPTURE_COMPLETE = "DATA_CAPTURE_COMPLETE"
    SCIENTIFIC_DATA_SUFFICIENT = "SCIENTIFIC_DATA_SUFFICIENT"
    PAPER_DRAFT_READY = "PAPER_DRAFT_READY"


class RunStatus(StrEnum):
    PLANNED_NOT_STARTED = "PLANNED_NOT_STARTED"
    STARTED = "STARTED"
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"


class ProviderApiForbiddenError(RuntimeError):
    """Raised if any code attempts to invoke a cloud provider billing/termination API."""


class CompetingLauncherError(RuntimeError):
    """Raised when an active launcher lock already exists for the campaign."""


class ConfigurationDriftError(RuntimeError):
    """Raised when hardware UUID, image digest, or source hash changes across resume."""


@dataclass
class CampaignContext:
    campaign_id: str
    state: CampaignState
    preflight_ok: bool = False
    qualified: bool = False
    estimated: bool = False
    human_approvals_verified: bool = False
    capture_complete: bool = False
    copy_verified: bool = False
    failed: bool = False
    partial: bool = False
    preflight_report: Any | None = None
    qualification_report: Any | None = None
    capacity_reports: Mapping[str, Any] | None = None
    scenario_freeze: Any | None = None
    main_manifest: Mapping[str, object] | None = None
    approvals_payload: Mapping[str, object] | None = None
    manifest_sha256: str | None = None


def _verify_main_ready_context(context: CampaignContext) -> str:
    from paper1.nvidia_evidence import (
        _verify_upstream_report_provenance,
        validate_approvals,
         validate_raw_file_inventory,
        verify_capacity_report,
        verify_manifest_integrity,
        verify_qualification_report,
        verify_scenario_freeze,
    )

    if (
        not context.human_approvals_verified
        or context.qualification_report is None
        or context.capacity_reports is None
        or context.scenario_freeze is None
        or context.main_manifest is None
        or context.approvals_payload is None
    ):
        raise ValueError(
            "cannot reach or advance from MAIN_READY without qualification_report, capacity_reports, "
            "scenario_freeze, main_manifest, and approvals_payload evidence"
        )
    qual_sha = verify_qualification_report(context.qualification_report)
    if set(context.capacity_reports) != {"main7b", "external3b"}:
        raise ValueError("capacity_reports must include both main7b and external3b")
    cap_shas = {
        model_id: verify_capacity_report(context.capacity_reports[model_id])
        for model_id in ("main7b", "external3b")
    }
    freeze_sha = verify_scenario_freeze(context.scenario_freeze)
    if dict(getattr(context.scenario_freeze, "capacity_evidence_sha256", {})) != cap_shas:
        raise ValueError("scenario_freeze capacity_evidence_sha256 does not match capacity_reports")

    manifest_sha = verify_manifest_integrity(
        context.main_manifest,
        campaign_id=context.campaign_id,
        require_main_schema=True,
        expected_stage_scope="main",
    )
    if (
        context.main_manifest.get("qualification_evidence_sha256") != qual_sha
        or dict(context.main_manifest.get("capacity_evidence_sha256") or {}) != cap_shas
        or context.main_manifest.get("scenario_freeze_sha256") != freeze_sha
    ):
        raise ValueError("main_manifest upstream evidence digests do not match verified reports")

    src_sha = str(context.main_manifest["source_sha256"])
    cfg_sha = str(context.main_manifest["config_sha256"])
    rt_sha = str(context.main_manifest["runtime_sha256"])
    raw_inv = validate_raw_file_inventory(
        context.main_manifest.get("raw_file_inventory") or {}  # type: ignore[arg-type]
    )
    _verify_upstream_report_provenance(
        context.qualification_report,
        label="QualificationReport",
        expected_source_sha256=src_sha,
        expected_config_sha256=cfg_sha,
        expected_runtime_sha256=rt_sha,
        main_raw_inventory=raw_inv,
    )
    for model_id in ("main7b", "external3b"):
        _verify_upstream_report_provenance(
            context.capacity_reports[model_id],
            label=f"CapacityReport[{model_id!r}]",
            expected_source_sha256=src_sha,
            expected_config_sha256=cfg_sha,
            expected_runtime_sha256=rt_sha,
            main_raw_inventory=raw_inv,
        )
    _verify_upstream_report_provenance(
        context.scenario_freeze,
        label="ScenarioFreeze",
        expected_source_sha256=src_sha,
        expected_config_sha256=cfg_sha,
        expected_runtime_sha256=rt_sha,
        main_raw_inventory=raw_inv,
    )
    if context.manifest_sha256 is not None and context.manifest_sha256 != manifest_sha:
        raise ValueError("context.manifest_sha256 does not match verified main_manifest")
    validate_approvals(
        context.approvals_payload,
        manifest_sha256=manifest_sha,
        campaign_id=context.campaign_id,
    )
    return manifest_sha


def advance_campaign(context: CampaignContext) -> CampaignState:
    """Advance campaign state strictly along the verified gate sequence, recomputing mandatory upstream evidence."""
    from paper1.nvidia_evidence import (
        validate_campaign_id,
        verify_capacity_report,
        verify_preflight_report,
        verify_qualification_report,
        verify_scenario_freeze,
    )

    validate_campaign_id(context.campaign_id)
    if context.failed:
        context.state = CampaignState.FAILED
        return context.state
    if context.partial:
        context.state = CampaignState.PARTIAL
        return context.state
    if context.state is CampaignState.PREPARED:
        if not context.preflight_ok or context.preflight_report is None:
            raise ValueError("cannot advance from PREPARED without verified preflight_report evidence")
        verify_preflight_report(context.preflight_report)
        context.state = CampaignState.PREFLIGHT_OK
        return context.state
    if context.state is CampaignState.PREFLIGHT_OK:
        if not context.qualified or context.qualification_report is None:
            raise ValueError(
                "cannot advance from PREFLIGHT_OK to QUALIFIED without verified qualification_report evidence"
            )
        verify_qualification_report(context.qualification_report)
        context.state = CampaignState.QUALIFIED
        return context.state
    if context.state is CampaignState.QUALIFIED:
        if (
            not context.estimated
            or context.qualification_report is None
            or context.capacity_reports is None
            or context.scenario_freeze is None
        ):
            raise ValueError(
                "cannot advance from QUALIFIED to ESTIMATED without qualification_report, capacity_reports, and scenario_freeze evidence"
            )
        verify_qualification_report(context.qualification_report)
        if set(context.capacity_reports) != {"main7b", "external3b"}:
            raise ValueError("capacity_reports must include both main7b and external3b")
        cap_shas = {
            model_id: verify_capacity_report(context.capacity_reports[model_id])
            for model_id in ("main7b", "external3b")
        }
        verify_scenario_freeze(context.scenario_freeze)
        if dict(getattr(context.scenario_freeze, "capacity_evidence_sha256", {})) != cap_shas:
            raise ValueError("scenario_freeze capacity_evidence_sha256 does not match capacity_reports")
        context.state = CampaignState.ESTIMATED
        return context.state
    if context.state is CampaignState.ESTIMATED:
        context.manifest_sha256 = _verify_main_ready_context(context)
        context.state = CampaignState.MAIN_READY
        return context.state
    if context.state is CampaignState.MAIN_READY:
        context.manifest_sha256 = _verify_main_ready_context(context)
        context.state = CampaignState.COLLECTING
        return context.state
    if context.state is CampaignState.COLLECTING:
        if not context.capture_complete:
            raise ValueError("cannot advance to CAPTURE_COMPLETE before capture completes")
        context.state = CampaignState.CAPTURE_COMPLETE
        return context.state
    if context.state is CampaignState.CAPTURE_COMPLETE:
        if not context.copy_verified:
            raise ValueError("cannot advance to COPY_VERIFIED before archive copy verification")
        context.state = CampaignState.COPY_VERIFIED
        return context.state
    return context.state



# Run-limits record L2 (T-b, signed 2026-11-25). The campaign's outer watchdog around a non-NV
# warm-up (the KvSampledBackend wrapper of v4) is bounded by the plan's (frozen) warm-up timeout plus
# this margin, still capped by the remaining budget. The margin lets the runtime's own deadline, which
# tells a WARMUP_TIMEOUT from a budget stop, fire first; the outer watchdog stays the backstop for a
# warm-up that does not return at all.
WARMUP_WATCHDOG_MARGIN_S = 60.0  # by the signed uniform-cap amendment B3 (2026-11-25)
# Final review I2 (run-limits L4): after a local failure the GPU and port probes are polled for up to this
# long, at about this interval, before the checks fail (a killed vLLM releases its 80 GB in seconds).
QUIESCENCE_PROBE_WAIT_S = 60.0
QUIESCENCE_PROBE_INTERVAL_S = 1.0

# Run-limits record L4 (signed 2026-11-25): after this many consecutive failed runs, whatever the model,
# the campaign stops PARTIAL with stop_reason CONSECUTIVE_RUN_FAILURES (a broken engine or harness).
CONSECUTIVE_FAILURE_LIMIT = 3

# Run-limits record L5 (signed 2026-11-25): a run that failed BEFORE measurement with one of these
# reasons is rerun once, at the end of the same campaign, with the same seed and request sequence.
# Every attempt is kept (ledger ``attempts``; attempt 1's failure artifact moves to
# ``<raw|sealed-final>/<run_id>/attempt-1/``). Decided by this rule, never case by case.
RERUN_AUTOMATIC_REASONS = frozenset({"WARMUP_TIMEOUT"})
MAX_ATTEMPTS = 2


def warmup_elapsed_ceiling_s(warmup_plan: Mapping[str, Any]) -> float:
    """Ceiling for verify_warmup_result at the campaign: the plan's warm-up timeout, never below the
    nominal warm-up timeout (so a campaign frozen without timeouts is checked as before)."""
    from paper1.nvidia_runtime import NOMINAL_WARMUP_TIMEOUT_S

    plan_timeout = warmup_plan.get("warmup_timeout_s")
    if type(plan_timeout) not in (int, float):
        return NOMINAL_WARMUP_TIMEOUT_S
    return max(NOMINAL_WARMUP_TIMEOUT_S, float(plan_timeout))


def adapter_kind_for_run(run_plan: RunPlan) -> str:
    """Return the distinct execution adapter kind for a RunPlan."""
    mode = run_plan.arrival_mode.value
    if mode == "SEQUENTIAL":
        return "sequential"
    if mode == "CLOSED_LOOP":
        return "closed_loop"
    if mode in {"POISSON_RHO", "PERIODIC_POISSON", "GAMMA_RENEWAL"}:
        return "open_loop_precomputed"
    raise ValueError(f"unsupported arrival_mode for adapter dispatch: {mode!r}")


def plan_cell_warmup(run_plan: RunPlan, *, lambda_cap: float) -> dict[str, Any]:
    """Build deterministic cell warm-up plan enforcing E4 steady 0.6*lambda_cap and empty-start drain."""
    if lambda_cap <= 0.0:
        raise ValueError("lambda_cap must be positive")
    mode = run_plan.arrival_mode.value
    base_fields: dict[str, Any] = {
        "run_id": run_plan.run_id,
        "model_id": run_plan.model_id,
        "stage": run_plan.stage,
        "cell_id": run_plan.cell_id,
        "generation_mode": run_plan.generation_mode.value,
        "replicate_seed": run_plan.replicate_seed,
        "input_tokens": run_plan.input_tokens,
        "output_max_tokens": run_plan.output_max_tokens,
        "client_concurrency": run_plan.client_concurrency,
        "concurrency": run_plan.client_concurrency,
        "workload_id": run_plan.workload_id,
        "rho_nominal": run_plan.rho_nominal,
        "lambda_cap": float(lambda_cap),
        "warmup_min": run_plan.warmup_min,
        "warmup_max": run_plan.warmup_max,
        "warmup_attempt_ceiling": run_plan.warmup_attempt_ceiling,
        "warmup_timeout_s": run_plan.warmup_timeout_s,
    }
    if run_plan.stage == "E4" or mode == "PERIODIC_POISSON":
        e4_rate = round(0.6 * lambda_cap, 6)
        return {
            **base_fields,
            "warmup_mode": "steady_poisson",
            "warmup_load": "0.6*lambda_cap",
            "warmup_rate_rps": e4_rate,
            "arrival_rate_rps": e4_rate,
            "uses_periodic_low_high": False,
            "drain_before_measurement": True,
            "reset_e4_phase_zero": True,
            "window_label": "finite-window empty-start",
        }
    if mode in {"POISSON_RHO", "GAMMA_RENEWAL"}:
        # A GAMMA_RENEWAL run warms up with Poisson arrivals at its nominal load; only its
        # measurement window uses the Gamma inter-arrival law.
        rho = float(run_plan.rho_nominal or 0.4)
        rho_rate = round(rho * lambda_cap, 6)
        return {
            **base_fields,
            "warmup_mode": "steady_poisson",
            "warmup_load": "configured",
            "warmup_rate_rps": rho_rate,
            "arrival_rate_rps": rho_rate,
            "uses_periodic_low_high": False,
            "drain_before_measurement": True,
            "reset_e4_phase_zero": False,
            "window_label": "finite-window empty-start",
        }
    return {
        **base_fields,
        "warmup_mode": adapter_kind_for_run(run_plan),
        "warmup_load": "configured",
        "warmup_rate_rps": None,
        "arrival_rate_rps": None,
        "uses_periodic_low_high": False,
        "drain_before_measurement": True,
        "reset_e4_phase_zero": False,
        "window_label": "controlled",
    }


def evaluate_warmup_convergence(
    *,
    completions: int,
    attempts: int,
    elapsed_s: float,
    prev_window_median_ms: float,
    curr_window_median_ms: float,
    prev_window_rps: float,
    curr_window_rps: float,
    warmup_timeout_s: float | None = None,
) -> dict[str, Any]:
    """Evaluate Runbook §7 warm-up convergence across consecutive 50-completion windows.

    The elapsed ceiling is max(NOMINAL_WARMUP_TIMEOUT_S, warmup_timeout_s) when the plan's frozen timeout is
    given, else the nominal (amendment B3)."""
    reasons: list[str] = []
    if completions < 200:
        reasons.append("WARMUP_MIN_COMPLETIONS_NOT_REACHED")
    if attempts > 440:
        reasons.append("WARMUP_MAX_ATTEMPTS_EXCEEDED")
    from paper1.nvidia_runtime import NOMINAL_WARMUP_TIMEOUT_S

    ceiling_s = NOMINAL_WARMUP_TIMEOUT_S if warmup_timeout_s is None else max(NOMINAL_WARMUP_TIMEOUT_S, float(warmup_timeout_s))
    if elapsed_s > ceiling_s:
        reasons.append("WARMUP_TIMEOUT_EXCEEDED")
    if prev_window_median_ms <= 0 or curr_window_median_ms <= 0:
        reasons.append("INVALID_WINDOW_MEDIAN")
    else:
        med_diff = abs(curr_window_median_ms - prev_window_median_ms) / prev_window_median_ms
        if med_diff > 0.05:
            reasons.append("MEDIAN_DRIFT_EXCEEDED")
    if prev_window_rps <= 0 or curr_window_rps <= 0:
        reasons.append("INVALID_WINDOW_RPS")
    else:
        rps_diff = abs(curr_window_rps - prev_window_rps) / prev_window_rps
        if rps_diff > 0.05:
            reasons.append("THROUGHPUT_DRIFT_EXCEEDED")
    return {
        "converged": len(reasons) == 0,
        "reasons": tuple(reasons),
    }


def build_macroblock_schedule(
    runs: Sequence[RunPlan],
    *,
    lambda_cap_by_model: Mapping[str, float],
) -> tuple[RunPlan, ...]:
    """Order runs across counterbalanced macroblocks 7B11->3B11->3B29->7B29->7B47->3B47 (+61, 79)."""
    required_models = {r.model_id for r in runs} or {"main7b", "external3b"}
    for model_id in sorted(required_models):
        if model_id not in lambda_cap_by_model or lambda_cap_by_model[model_id] <= 0.0:
            raise ValueError(f"missing positive lambda_cap for {model_id}")
    candidate_blocks: list[tuple[str, int]] = list(EXTENDED_MACROBLOCK_ORDER)
    known_blocks = set(candidate_blocks)
    extra_seeds = sorted(
        {
            r.replicate_seed
            for r in runs
            if (r.model_id, r.replicate_seed) not in known_blocks
        }
    )
    for idx, seed in enumerate(extra_seeds):
        models_pair = ("main7b", "external3b") if idx % 2 == 0 else ("external3b", "main7b")
        for model_id in models_pair:
            if (model_id, seed) not in known_blocks:
                candidate_blocks.append((model_id, seed))
                known_blocks.add((model_id, seed))
    ordered: list[RunPlan] = []
    for model_id, seed in candidate_blocks:
        dev_runs = [
            r
            for r in runs
            if r.model_id == model_id and r.replicate_seed == seed and r.split != "FINAL"
        ]
        final_runs = [
            r
            for r in runs
            if r.model_id == model_id and r.replicate_seed == seed and r.split == "FINAL"
        ]
        dev_runs.sort(key=lambda r: r.run_id)
        final_runs.sort(key=lambda r: r.run_id)
        rng_dev = random.Random(f"macroblock-dev:{model_id}:{seed}")
        rng_final = random.Random(f"macroblock-final:{model_id}:{seed}")
        rng_dev.shuffle(dev_runs)
        rng_final.shuffle(final_runs)
        ordered.extend(dev_runs)
        ordered.extend(final_runs)
    if len(ordered) != len(runs):
        raise ValueError("macroblock schedule did not cover all runs")
    return tuple(ordered)


def write_run_bundle(
    bundle_dir: Path,
    mirror_dir: Path | None,
    *,
    campaign_id: str,
    run: Any,
    outcome: Mapping[str, Any],
    warmup_plan: Mapping[str, Any],
    drain_evidence: Mapping[str, Any],
    warmup_evidence: Mapping[str, Any] | None = None,
    rehearsal: bool = False,
) -> str:
    """Write one run's ``bundle.json``, evidence sidecars and per-run JSON files; return the bundle digest.

    Factored out of ``CampaignRunner._commit_run_bundle`` (collect: ``bundle_dir`` =
    ``raw|sealed-final/<run_id>``, ``mirror_dir`` = ``runs/<run_id>``) so that the closed-loop capacity
    qualification of ``estimate`` (signed uniform-cap amendment B2) writes the same files under
    ``qualification/capacity-cl/<model>/rep<r>/`` (``mirror_dir`` None).
    """
    bundle_path = Path(bundle_dir) / "bundle.json"
    if bundle_path.exists():
        raise FileExistsError(f"no-replace violation: bundle already exists at {bundle_path}")
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    unsent_count = int(outcome.get("unsent_count", 0))
    if unsent_count > 0 and not outcome.get("unsent_reason"):
        raise ValueError(f"unsent requests in {run.run_id} require explicit unsent_reason")
    warmup_ev_dict = dict(warmup_evidence) if warmup_evidence is not None else dict(warmup_plan)
    outcome_dict = dict(outcome)
    # Raw-evidence persistence (spec G1/G6, §8.4): the captured bytes never reach JSON.  They
    # are written as O_EXCL sidecars under <bundle_dir>/evidence/ BEFORE bundle.json, and
    # bundle.json records their digests under outcome["raw_evidence"]["sidecars"], keyed by
    # the bare names "admission-trace.jsonl" / "admission-receipt.json" (only when the
    # admission capture is CAPTURED) and "output-text.jsonl.gz" (whenever its blob is present,
    # independent of the admission status, spec OT6).  Without blobs no sidecars are written
    # and no "sidecars" key is added.  Nothing goes to runs/<run_id>/.  The caller's
    # ``outcome`` is never mutated.
    blobs = outcome_dict.pop("_raw_evidence_blobs", None)
    sidecar_records: dict[str, dict[str, Any]] = {}
    if blobs and isinstance(outcome_dict.get("raw_evidence"), dict):
        evidence_dir = bundle_path.parent / "evidence"
        names: list[str] = []
        if outcome_dict["raw_evidence"].get("status") == "CAPTURED":
            names.extend(("admission-trace.jsonl", "admission-receipt.json"))
        names.append(_raw_evidence.OUTPUT_TEXT_SIDECAR)
        for name in names:
            data = blobs.get(name)
            if data is None:
                continue
            digest = _raw_evidence.write_once(evidence_dir / name, data)
            sidecar_records[name] = {"sha256": digest, "bytes": len(data)}
        if sidecar_records:
            outcome_dict["raw_evidence"] = {**outcome_dict["raw_evidence"], "sidecars": sidecar_records}
    payload = {
        "schema_version": "paper1-nvidia-run-bundle-v1",
        "campaign_id": campaign_id,
        "run_id": run.run_id,
        "model_id": run.model_id,
        "stage": run.stage,
        "cell_id": run.cell_id,
        "split": run.split,
        "replicate_seed": run.replicate_seed,
        "warmup_plan": dict(warmup_plan),
        "warmup_evidence": warmup_ev_dict,
        "drain_evidence": dict(drain_evidence),
        "outcome": outcome_dict,
    }
    if rehearsal:
        payload["rehearsal"] = True  # the run manifest carries the flag (decision 2026-11-20, §9.1)
    encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _raw_evidence.write_once(bundle_path, encoded)
    obs_payload = {
        "schema_version": "paper1-nvidia-run-observations-v1",
        "campaign_id": campaign_id,
        "run_id": run.run_id,
        "model_id": run.model_id,
        "stage": run.stage,
        "cell_id": run.cell_id,
        "split": run.split,
        "replicate_seed": run.replicate_seed,
        "status": str(outcome.get("status", "COMPLETE")),
        "completed_count": int(outcome.get("completed_count", 0)),
        "attempted_count": int(outcome.get("attempted_count", outcome.get("completed_count", 0))),
        "unsent_count": unsent_count,
        "unsent_reason": outcome.get("unsent_reason"),
        "observations": list(outcome.get("observations", ())),
        "request_rows": list(outcome.get("request_rows", ())),
        "batch_rows": list(outcome.get("batch_rows", ())),
    }
    warmup_ev_payload = {
        "schema_version": "paper1-nvidia-warmup-evidence-v1",
        "campaign_id": campaign_id,
        "run_id": run.run_id,
        "warmup_plan": dict(warmup_plan),
        "warmup_evidence": warmup_ev_dict,
    }
    drain_ev_payload = {
        "schema_version": "paper1-nvidia-drain-evidence-v1",
        "campaign_id": campaign_id,
        "run_id": run.run_id,
        "drain_evidence": dict(drain_evidence),
    }
    target_dirs = [bundle_path.parent]
    if mirror_dir is not None:
        Path(mirror_dir).mkdir(parents=True, exist_ok=True)
        target_dirs.append(Path(mirror_dir))
    for target_dir in target_dirs:
        (target_dir / "observations.json").write_bytes(
            (json.dumps(obs_payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
        )
        (target_dir / "warmup-evidence.json").write_bytes(
            (json.dumps(warmup_ev_payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
        )
        (target_dir / "drain-evidence.json").write_bytes(
            (json.dumps(drain_ev_payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
        )
    return hashlib.sha256(encoded).hexdigest()


class CampaignRunner:
    """Single-owner campaign state machine with no-duplicate resume and sealed FINAL separation."""

    def __init__(
        self,
        *,
        campaign_id: str,
        root_dir: Path,
        runs: Sequence[RunPlan],
        backend: Any,
        hardware_fingerprint: Mapping[str, str],
        authorized_ceiling: Mapping[str, Any],
        lambda_cap_by_model: Mapping[str, float] | None = None,
        verified_manifest: Mapping[str, Any] | None = None,
        verified_approvals: Mapping[str, Any] | None = None,
        now_epoch_s: float | None = None,
        clock: Callable[[], float] | None = None,
        rehearsal: bool = False,
    ) -> None:
        import secrets
        import time

        from paper1.nvidia_evidence import (
            load_consumed_authorizations,
            require_positive_finite_number,
            resolve_campaign_dir,
            validate_approvals,
            validate_authorization,
            validate_campaign_id,
            verify_manifest_integrity,
        )
        from paper1.nvidia_runtime import (
            BudgetWatchdog,
            _require_finite_number,
        )

        self.campaign_id = validate_campaign_id(campaign_id)
        self.root_dir = resolve_campaign_dir(Path(root_dir), self.campaign_id)
        self.rehearsal = bool(rehearsal)
        # Sample-size record 6D.7: the safety-copy spool writer (``nvidia_spool.SpoolWriter``), set by collect
        # when ``--spool-dir`` is given. None: no spool.
        self.spool: Any = None
        # Final review I1: the collect command's rehearsal selection ({"l7_applied", "run_ids"}), written to
        # the rehearsal ledger on entering COLLECTING. None for a real campaign.
        self.rehearsal_selection: dict[str, Any] | None = None
        # Record 1 of 2026-12-07 §9.5, reviewer ruling 2026-12-08 (second) Q19: in FINAL v4 and the top-up one
        # collect runs one model's block. Every run is still registered in the ledger (so the campaign stays
        # PARTIAL and resumable for the other model's block), but only this model's runs are executed.
        self.block_model_id: str | None = None
        self.runs = tuple(runs)
        self.backend = backend
        self.hardware_fingerprint = dict(hardware_fingerprint)
        self.authorized_ceiling = dict(authorized_ceiling)
        self._now_epoch_s = now_epoch_s
        self._clock = clock or time.monotonic
        if lambda_cap_by_model is None:
            raise ValueError(
                "lambda_cap_by_model is required and cannot default to uncalibrated capacities"
            )
        self.lambda_cap_by_model = {
            str(k): require_positive_finite_number(v, field_name=f"lambda_cap_by_model[{k!r}]")
            for k, v in lambda_cap_by_model.items()
        }
        required_models = {r.model_id for r in self.runs} or {"main7b", "external3b"}
        for model_id in sorted(required_models):
            if model_id not in self.lambda_cap_by_model:
                raise ValueError(f"lambda_cap_by_model missing required model {model_id!r}")
        for key in ("gpu_uuid", "image_digest", "source_sha256"):
            if not self.hardware_fingerprint.get(key):
                raise ValueError(f"hardware_fingerprint missing required key {key!r}")
        if (
            " shell" in json.dumps(self.authorized_ceiling).lower()
            or "shell_command" in self.authorized_ceiling
            or "cmd" in self.authorized_ceiling
        ):
            raise ValueError("generic shell command field is forbidden in authorized manifest")

        manifest_candidate: Mapping[str, Any] | None = verified_manifest
        if (
            manifest_candidate is None
            and self.authorized_ceiling.get("schema_version") == "paper1-nvidia-main-manifest-v2"
        ):
            manifest_candidate = self.authorized_ceiling
        if manifest_candidate is None:
            main_manifest_path = self.root_dir / "manifest" / "main-manifest.json"
            if main_manifest_path.exists() or main_manifest_path.is_symlink():
                if main_manifest_path.is_symlink() or not main_manifest_path.is_file():
                    raise ValueError(f"corrupted or non-regular main-manifest.json at {main_manifest_path}")
                try:
                    loaded = json.loads(main_manifest_path.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError, ValueError) as exc:
                    raise ValueError(f"corrupted main-manifest.json at {main_manifest_path}: {exc}") from exc
                if type(loaded) is not dict:
                    raise ValueError(f"corrupted main-manifest.json at {main_manifest_path}: must be a JSON object")
                manifest_candidate = loaded
        if manifest_candidate is None:
            raise ValueError(
                "CampaignRunner requires an independently verified main manifest "
                "(paper1-nvidia-main-manifest-v2 via verified_manifest or manifest/main-manifest.json); "
                "stage manifests and self-compared hashes are forbidden for main collection"
            )
        self.verified_manifest = dict(manifest_candidate)
        self.expected_manifest_sha256 = verify_manifest_integrity(
            self.verified_manifest,
            campaign_id=self.campaign_id,
            require_main_schema=True,
            expected_stage_scope="main",
        )
        if self.verified_manifest.get("source_sha256") != self.hardware_fingerprint.get("source_sha256"):
            raise ValueError("verified_manifest source_sha256 does not match hardware_fingerprint source_sha256")

        frozen_caps = dict(
            (self.verified_manifest.get("scenario_freeze") or {}).get("capacities_rps") or {}  # type: ignore[union-attr]
        )
        for model_id in sorted(required_models | set(self.lambda_cap_by_model)):
            if abs(float(frozen_caps.get(model_id, -1.0)) - self.lambda_cap_by_model[model_id]) > 1e-6:
                raise ValueError(
                    f"lambda_cap_by_model[{model_id!r}] does not match frozen main_manifest capacity"
                )
        # Run-limits record L2 (T-b, signed 2026-11-25): when the freeze carries per-run warm-up
        # timeouts, every run must carry its frozen one. A freeze without them (no timing prior, e.g.
        # the rental-1 pilot) keeps the LimitsConfig timeout and is not refused.
        frozen_timeouts = (self.verified_manifest.get("scenario_freeze") or {}).get("warmup_timeouts")  # type: ignore[union-attr]
        if frozen_timeouts is not None:
            for run in self.runs:
                entry = frozen_timeouts.get(run.run_id) if isinstance(frozen_timeouts, dict) else None
                frozen_s = entry.get("timeout_s") if isinstance(entry, dict) else None
                if type(frozen_s) is not int or run.warmup_timeout_s != frozen_s:
                    raise ValueError(
                        f"WARMUP_TIMEOUT_NOT_FROZEN: {run.run_id} has warmup_timeout_s="
                        f"{run.warmup_timeout_s!r}, the scenario freeze has {frozen_s!r}"
                    )

        approvals_candidate: Mapping[str, Any] | None = verified_approvals
        if approvals_candidate is None:
            approvals_path = self.root_dir / "manifest" / "approvals.json"
            if approvals_path.exists() or approvals_path.is_symlink():
                if approvals_path.is_symlink() or not approvals_path.is_file():
                    raise ValueError(f"corrupted or non-regular approvals.json at {approvals_path}")
                try:
                    loaded_app = json.loads(approvals_path.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError, ValueError) as exc:
                    raise ValueError(f"corrupted approvals.json at {approvals_path}: {exc}") from exc
                if type(loaded_app) is not dict:
                    raise ValueError(f"corrupted approvals.json at {approvals_path}: must be a JSON object")
                approvals_candidate = loaded_app
        if approvals_candidate is None:
            raise ValueError(
                "CampaignRunner requires verified human approvals "
                "(paper1-nvidia-approvals-v2 via verified_approvals or manifest/approvals.json)"
            )
        self.verified_approvals = validate_approvals(
            approvals_candidate,
            manifest_sha256=self.expected_manifest_sha256,
            campaign_id=self.campaign_id,
        )
        self._raw_approvals_payload = dict(approvals_candidate)
        self.approvals_sha256 = str(self.verified_approvals["approvals_sha256"])

        consumed = load_consumed_authorizations(
            self.root_dir.parent,
            current_campaign_id=self.campaign_id,
        )
        validated_auth = validate_authorization(
            self.authorized_ceiling,
            manifest_sha256=self.expected_manifest_sha256,
            run_scope=self.campaign_id,
            now_epoch_s=self._now_epoch_s,
            consumed_identities=consumed,
            expected_stage_scope="main",
        )
        self.authorization_sha256 = str(validated_auth["authorization_sha256"])
        exec_id = validated_auth.get("execution_id")
        self.execution_id: str | None = str(exec_id) if type(exec_id) is str else None

        auth_max_s = float(validated_auth["max_seconds"])
        auth_max_usd = float(validated_auth["max_usd"])
        manifest_max_s = _require_finite_number(
            self.verified_manifest.get("max_seconds"),
            field_name="verified_manifest.max_seconds",
            allow_zero=False,
        )
        manifest_max_usd = _require_finite_number(
            self.verified_manifest.get("max_usd"),
            field_name="verified_manifest.max_usd",
            allow_zero=False,
        )
        if auth_max_s > manifest_max_s + 1e-9:
            raise ValueError(
                f"authorized_ceiling max_seconds ({auth_max_s}) exceeds verified manifest ceiling ({manifest_max_s})"
            )
        if auth_max_usd > manifest_max_usd + 1e-9:
            raise ValueError(
                f"authorized_ceiling max_usd ({auth_max_usd}) exceeds verified manifest ceiling ({manifest_max_usd})"
            )

        if getattr(self, "rehearsal", False):
            # Rehearsal caps (decision 2026-11-20, §9.4), applied after the signed ceiling is validated.
            from paper1.nvidia_rehearsal import REHEARSAL_MAX_SECONDS, REHEARSAL_MAX_USD

            auth_max_s = min(auth_max_s, REHEARSAL_MAX_SECONDS)
            auth_max_usd = min(auth_max_usd, REHEARSAL_MAX_USD)

        if (
            _raw_evidence.is_v4_campaign_id(self.campaign_id)
            and "hourly_rate_usd" not in self.authorized_ceiling
            and "hourly_rate_usd" not in self.verified_manifest
        ):
            # Note D4 (signed 2026-11-20): no planning default for a v4 rental.
            raise ValueError("AUTHORIZATION_HOURLY_RATE_MISSING: the main authorization declares no hourly rate")
        manifest_hourly = float(
            _require_finite_number(
                self.verified_manifest.get("hourly_rate_usd", 1.99),
                field_name="verified_manifest.hourly_rate_usd",
                allow_zero=False,
            )
        )
        auth_hourly = float(
            _require_finite_number(
                self.authorized_ceiling.get("hourly_rate_usd", manifest_hourly),
                field_name="authorized_ceiling.hourly_rate_usd",
                allow_zero=False,
            )
        )
        eff_hourly = max(manifest_hourly, auth_hourly)

        manifest_quantum = float(
            _require_finite_number(
                self.verified_manifest.get("billing_quantum_seconds", 1.0),
                field_name="verified_manifest.billing_quantum_seconds",
                allow_zero=True,
            )
        )
        auth_quantum = float(
            _require_finite_number(
                self.authorized_ceiling.get("billing_quantum_seconds", manifest_quantum),
                field_name="authorized_ceiling.billing_quantum_seconds",
                allow_zero=True,
            )
        )
        eff_quantum = max(manifest_quantum, auth_quantum)

        manifest_reserve = float(
            _require_finite_number(
                self.verified_manifest.get("storage_reserve_usd", 0.0),
                field_name="verified_manifest.storage_reserve_usd",
                allow_zero=True,
            )
        )
        auth_reserve = float(
            _require_finite_number(
                self.authorized_ceiling.get("storage_reserve_usd", manifest_reserve),
                field_name="authorized_ceiling.storage_reserve_usd",
                allow_zero=True,
            )
        )
        eff_reserve = max(manifest_reserve, auth_reserve)

        if hasattr(self.backend, "watchdog") and isinstance(self.backend.watchdog, BudgetWatchdog):
            from paper1.nvidia_runtime import BudgetExceededError

            bw = self.backend.watchdog
            if bw.campaign_id != self.campaign_id:
                raise ValueError("backend.watchdog campaign_id does not match CampaignRunner campaign_id")
            if bw.campaign_dir.resolve() != self.root_dir.resolve():
                raise ValueError("backend.watchdog campaign_dir does not match CampaignRunner root_dir")
            if bw.authorization_sha256 != self.authorization_sha256:
                raise ValueError(
                    "backend.watchdog authorization_sha256 does not match CampaignRunner authorization_sha256"
                )
            bw.max_seconds = min(bw.max_seconds, auth_max_s, manifest_max_s)
            bw.max_usd = min(bw.max_usd, auth_max_usd, manifest_max_usd)
            bw.hourly_rate_usd = max(bw.hourly_rate_usd, eff_hourly)
            bw.billing_quantum_seconds = max(bw.billing_quantum_seconds, eff_quantum)
            bw.storage_reserve_usd = max(bw.storage_reserve_usd, eff_reserve)
            if bw.storage_reserve_usd >= bw.max_usd:
                raise BudgetExceededError(
                    f"storage_reserve_usd ({bw.storage_reserve_usd}) meets or exceeds max_usd ({bw.max_usd})"
                )
            if clock is not None and bw._clock is not clock:
                bw.bind_clock(clock)
            self.watchdog = bw
        else:
            self.watchdog = BudgetWatchdog(
                campaign_id=self.campaign_id,
                campaign_dir=self.root_dir,
                authorization_sha256=self.authorization_sha256,
                max_seconds=min(auth_max_s, manifest_max_s),
                max_usd=min(auth_max_usd, manifest_max_usd),
                hourly_rate_usd=eff_hourly,
                billing_quantum_seconds=eff_quantum,
                storage_reserve_usd=eff_reserve,
                clock=self._clock,
            )

        backend_tok = getattr(self.backend, "_ownership_token", None)
        if type(backend_tok) is str and len(backend_tok) >= 8:
            self._ownership_token = backend_tok
        else:
            self._ownership_token = secrets.token_hex(16)
        # Run-limits record L4: the system probes of the post-failure checks (``gpu_probe``,
        # ``ports_probe``, ``proc_root``, ``port``); None means the production probes.
        self.quiescence_probes: Mapping[str, Any] | None = None
        self._current_macroblock: tuple[str, int] | None = None
        self._consecutive_failures = 0
        if self.ledger_path.exists() or self.ledger_path.is_symlink():
            self._validate_ledger_ready_for_main(self._read_ledger(), allow_terminal=False)

    @property
    def ledger_path(self) -> Path:
        return self.root_dir / "manifest" / "campaign-ledger.json"

    @property
    def lock_path(self) -> Path:
        return self.root_dir / "manifest" / "launcher.lock.json"

    def _validate_ledger_ready_for_main(
        self,
        ledger: Mapping[str, Any],
        *,
        allow_terminal: bool = False,
    ) -> None:
        if ledger.get("campaign_id") != self.campaign_id:
            raise ConfigurationDriftError("campaign_id mismatch in campaign ledger")
        state = str(ledger.get("state", ""))
        terminal_states = {
            CampaignState.CAPTURE_COMPLETE.value,
            CampaignState.FAILED.value,
            CampaignState.COPY_VERIFIED.value,
        }
        if state in terminal_states:
            if not allow_terminal:
                raise ValueError("replayed execution on terminal campaign rejected")
        elif state not in {
            CampaignState.MAIN_READY.value,
            CampaignState.COLLECTING.value,
            CampaignState.PARTIAL.value,
        }:
            raise ValueError(
                f"campaign ledger state {state!r} is not MAIN_READY; cannot self-promote or run main collection"
            )
        rec_manifest_sha = ledger.get("manifest_sha256")
        if rec_manifest_sha is not None and rec_manifest_sha != self.expected_manifest_sha256:
            raise ConfigurationDriftError("manifest_sha256 drift detected in campaign ledger")
        rec_approvals_sha = ledger.get("approvals_sha256")
        if rec_approvals_sha is not None and rec_approvals_sha != self.approvals_sha256:
            raise ConfigurationDriftError("approvals_sha256 drift detected in campaign ledger")

    def initialize_ledger(self) -> None:
        from paper1.nvidia_evidence import (
            record_authorization_usage,
            validate_approvals,
            verify_manifest_integrity,
        )

        verify_manifest_integrity(
            self.verified_manifest,
            campaign_id=self.campaign_id,
            require_main_schema=True,
            expected_stage_scope="main",
        )
        validate_approvals(
            self._raw_approvals_payload,
            manifest_sha256=self.expected_manifest_sha256,
            campaign_id=self.campaign_id,
        )
        for subdir in ("raw", "logs", "manifest", "qualification", "sealed-final"):
            (self.root_dir / subdir).mkdir(parents=True, exist_ok=True)
        record_authorization_usage(
            self.root_dir.parent,
            campaign_id=self.campaign_id,
            authorization_sha256=self.authorization_sha256,
            execution_id=self.execution_id,
            terminal=False,
        )
        main_manifest_file = self.root_dir / "manifest" / "main-manifest.json"
        if not main_manifest_file.exists():
            main_manifest_file.write_text(
                json.dumps(self.verified_manifest, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        approvals_file = self.root_dir / "manifest" / "approvals.json"
        if not approvals_file.exists():
            approvals_file.write_text(
                json.dumps(self._raw_approvals_payload, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        usage_exists = self.watchdog.usage_path.exists()  # file I/O outside the watchdog lock (D4)
        with self.watchdog._lock:  # D4: memory only, never races the writer's merge
            if (
                self.watchdog.cumulative_elapsed_seconds == 0.0
                and sum(self.watchdog.phase_checks.values()) == 0
                and not usage_exists
            ):
                self.watchdog._last_clock = self.watchdog._clock()
        budget_snap = self.watchdog.persist()
        if self.ledger_path.exists() or self.ledger_path.is_symlink():
            self._validate_ledger_ready_for_main(self._read_ledger(), allow_terminal=True)
            return
        payload = {
            "schema_version": "paper1-nvidia-campaign-ledger-v1",
            "campaign_id": self.campaign_id,
            "state": CampaignState.MAIN_READY.value,
            "hardware_fingerprint": self.hardware_fingerprint,
            "authorized_ceiling": self.authorized_ceiling,
            "authorization_sha256": self.authorization_sha256,
            "manifest_sha256": self.expected_manifest_sha256,
            "approvals_sha256": self.approvals_sha256,
            "qualification_evidence_sha256": self.verified_manifest["qualification_evidence_sha256"],
            "capacity_evidence_sha256": self.verified_manifest["capacity_evidence_sha256"],
            "scenario_freeze_sha256": self.verified_manifest["scenario_freeze_sha256"],
            "budget_usage": budget_snap,
            "runs": {
                r.run_id: {
                    "run_id": r.run_id,
                    "model_id": r.model_id,
                    "replicate_seed": r.replicate_seed,
                    "stage": r.stage,
                    "split": r.split,
                    "status": RunStatus.PLANNED_NOT_STARTED.value,
                    "reason": None,
                    "bundle_sha256": None,
                }
                for r in self.runs
            },
        }
        self._write_ledger(payload)

    def _read_ledger(self) -> dict[str, Any]:
        if self.ledger_path.is_symlink() or not self.ledger_path.is_file():
            raise ValueError(f"corrupted or missing campaign ledger at {self.ledger_path}")
        try:
            loaded = json.loads(self.ledger_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise ValueError(f"corrupted campaign ledger at {self.ledger_path}: {exc}") from exc
        if type(loaded) is not dict:
            raise ValueError(f"corrupted campaign ledger at {self.ledger_path}: root must be a JSON object")
        return loaded

    def _stop_interrupted_worker(self, exc: BaseException | None = None) -> None:
        """D-1: a signal cut the main thread's wait short; stop the run's worker before recording.

        D4 regression fix (2026-11-30): ``exc`` (the interrupt) is handed on, so that a request it cancels
        is recorded with the interrupt's reason; the call returns once the run's outermost worker ended."""
        interrupt = getattr(self.watchdog, "interrupt_active_worker", None)
        if callable(interrupt) and not (interrupt(interrupt=exc) if exc is not None else interrupt()):
            import sys

            sys.stderr.write("interrupted run: its worker did not stop within the grace period\n")

    def _on_disk_stop_reason(self) -> Any:
        if self.ledger_path.is_symlink() or not self.ledger_path.is_file():
            return None
        try:
            loaded = json.loads(self.ledger_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            return None
        return loaded.get("stop_reason") if type(loaded) is dict else None

    def _write_ledger(self, payload: Mapping[str, Any]) -> None:
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        mutable = dict(payload)
        # D-1 (2026-11-23): the ledger's budget block and budget-usage.json are written from one
        # snapshot. Before, an interrupt path persisted the watchdog and then wrote the ledger with a
        # later in-memory reading, and the resume refused ("budget-usage.json ... is smaller than
        # campaign-ledger.json").
        mutable["budget_usage"] = self.watchdog.persist()
        mutable["stop_confirmed"] = bool(self.watchdog.stop_confirmed)
        mutable["engine_quiescence_confirmed"] = bool(self.watchdog.engine_quiescence_confirmed)
        mutable["unsafe_unconfirmed_stop"] = bool(self.watchdog.unsafe_unconfirmed_stop)
        if self.watchdog.unconfirmed_stop_reason is not None:
            mutable["unconfirmed_stop_reason"] = self.watchdog.unconfirmed_stop_reason
        # Ruling R18 on run-limits L9: the open stop's identity (None once the stop is confirmed/cleared).
        mutable["unconfirmed_stop_id"] = getattr(self.watchdog, "unconfirmed_stop_id", None)
        # Final review M1: every stop reason is kept in ``stop_history`` when it is set (a reason that
        # differs from the one on disk, or one set after a resume cleared it).
        new_reason = mutable.get("stop_reason")
        if new_reason and new_reason != self._on_disk_stop_reason():
            import datetime

            history = mutable.get("stop_history")
            mutable["stop_history"] = [*(history if type(history) is list else []), {
                "utc": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
                "reason": str(new_reason),
            }]
        tmp = self.ledger_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(mutable, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(self.ledger_path)

    def acquire_lock(
        self,
        *,
        pid: int | None = None,
        alive_check: Callable[[int], bool] | None = None,
    ) -> None:
        from paper1.nvidia_runtime import acquire_launcher_lock_atomic

        self.watchdog.require_stop_confirmed("lock_acquire")
        effective_pid = os.getpid() if pid is None else int(pid)
        check = alive_check or _default_pid_alive
        locked = acquire_launcher_lock_atomic(
            self.lock_path,
            campaign_id=self.campaign_id,
            effective_pid=effective_pid,
            ownership_token=self._ownership_token,
            alive_check=check,
            allow_same_pid_reentrant=True,
        )
        tok = locked.get("ownership_token")
        if type(tok) is str and len(tok) >= 8:
            self._ownership_token = tok
            if hasattr(self.backend, "_ownership_token"):
                self.backend._ownership_token = tok  # type: ignore[attr-defined]

    def release_lock(self, *, pid: int | None = None) -> None:
        from paper1.nvidia_runtime import _has_active_unconfirmed_workers, is_process_group_alive

        effective_pid = os.getpid() if pid is None else int(pid)
        if not self.lock_path.exists():
            return
        existing = json.loads(self.lock_path.read_text(encoding="utf-8"))
        if int(existing.get("pid", -1)) != effective_pid:
            return
        if (
            self.watchdog.unsafe_unconfirmed_stop
            or not self.watchdog.stop_confirmed
            or bool(existing.get("unsafe_unconfirmed_stop", False))
            or existing.get("stop_confirmed") is False
            or _has_active_unconfirmed_workers(self.campaign_id, self.root_dir)
        ):
            existing["stop_confirmed"] = False
            existing["engine_quiescence_confirmed"] = bool(self.watchdog.engine_quiescence_confirmed)
            existing["unsafe_unconfirmed_stop"] = True
            existing["unconfirmed_stop_reason"] = (
                self.watchdog.unconfirmed_stop_reason
                or existing.get("unconfirmed_stop_reason")
                or "UNCONFIRMED_WORKER_OR_ENGINE_STOP"
            )
            tmp_lock = self.lock_path.with_suffix(".lock.tmp")
            tmp_lock.write_text(json.dumps(existing, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            tmp_lock.replace(self.lock_path)
            return
        for child_rec in existing.get("owned_processes", []):
            if type(child_rec) is dict:
                c_pid = int(child_rec.get("pid", -1))
                c_pgid = int(child_rec.get("pgid", -1))
                use_pg = c_pgid > 0 and c_pgid == c_pid and c_pgid != os.getpgid(os.getpid())
                if is_process_group_alive(c_pid, c_pgid if use_pg else None):
                    return
        self.lock_path.unlink()
        owned_reg_path = self.root_dir / "manifest" / "owned-processes.json"
        if owned_reg_path.is_file() and not owned_reg_path.is_symlink():
            try:
                reg_data = json.loads(owned_reg_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, ValueError):
                reg_data = None
            if type(reg_data) is dict and reg_data.get("status") == "ACTIVE":
                reg_data["status"] = "STOPPED"
                owned_reg_path.write_text(
                    json.dumps(reg_data, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8",
                )

    def record_terminal_or_started_state(
        self,
        run_id: str,
        status: RunStatus,
        *,
        reason: str | None = None,
        bundle_sha256: str | None = None,
        extra: Mapping[str, Any] | None = None,
    ) -> None:
        ledger = self._read_ledger()
        entry = ledger["runs"][run_id]
        entry["status"] = status.value
        entry["reason"] = reason
        if bundle_sha256 is not None:
            entry["bundle_sha256"] = bundle_sha256
        if extra:
            entry.update(dict(extra))
        attempts = entry.get("attempts")
        if type(attempts) is list and attempts and type(attempts[-1]) is dict:
            # Run-limits L5: the last attempt mirrors the run's top-level status and reason.
            current = attempts[-1]
            current["status"] = status.value
            current["reason"] = reason
            if extra and "boot_id_start" in extra:
                current["boot_id_start"] = extra["boot_id_start"]
            if status not in {RunStatus.PLANNED_NOT_STARTED, RunStatus.STARTED}:
                rel = f"{self._run_root_name(entry.get('split'))}/{run_id}/failure-artifact.json"
                current["failure_artifact"] = rel if (self.root_dir / rel).is_file() else None
        self._write_ledger(ledger)

    @staticmethod
    def _run_root_name(split: Any) -> str:
        return "sealed-final" if getattr(split, "value", split) == "FINAL" else "raw"

    def _rerun_candidates(self) -> list[RunPlan]:
        """Run-limits record L5: the FAILED runs whose last reason is in ``RERUN_AUTOMATIC_REASONS`` and
        that have fewer than ``MAX_ATTEMPTS`` attempts, in their original order. The ledger's
        ``attempts`` is the source of truth, so a resumed campaign reruns each run at most once. A run
        with any measurement output (a bundle or partial observations) is never rerun."""
        runs = self._read_ledger()["runs"]
        chosen: list[RunPlan] = []
        for run in self.runs:
            entry = runs.get(run.run_id)
            if type(entry) is not dict or entry.get("status") != RunStatus.FAILED.value:
                continue
            if entry.get("reason") not in RERUN_AUTOMATIC_REASONS:
                continue
            attempts = entry.get("attempts")
            if (len(attempts) if type(attempts) is list else 1) >= MAX_ATTEMPTS:
                continue
            run_dir = self.root_dir / self._run_root_name(run.split) / run.run_id
            if any(os.path.lexists(run_dir / name) for name in ("bundle.json", "partial-observations.json")):
                continue
            chosen.append(run)
        return chosen

    def _begin_rerun(self, run: RunPlan) -> None:
        """Run-limits record L5: keep attempt 1 and make the run PLANNED_NOT_STARTED for attempt 2.

        Attempt 1's failure artifact moves to ``attempt-1/`` first (so attempt 2 writes its own), then the
        ledger records both attempts and appends the run to ``rerun_order``. The move is idempotent: a
        stop between the move and the ledger write finds the artifact already in ``attempt-1/``.
        """
        root_name = self._run_root_name(run.split)
        run_dir = self.root_dir / root_name / run.run_id
        src, dst = run_dir / "failure-artifact.json", run_dir / "attempt-1" / "failure-artifact.json"
        if src.is_file() and not src.is_symlink():
            if os.path.lexists(dst):
                raise FileExistsError(f"no-replace violation: attempt-1 artifact already exists at {dst}")
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.rename(src, dst)
        ledger = self._read_ledger()
        entry = ledger["runs"][run.run_id]
        attempts = entry.get("attempts") if type(entry.get("attempts")) is list else []
        if not attempts:
            attempts = [{
                "attempt": 1,
                "status": entry["status"],
                "reason": entry.get("reason"),
                "failure_artifact": f"{root_name}/{run.run_id}/attempt-1/failure-artifact.json"
                                    if dst.is_file() else None,
                "boot_id_start": entry.get("boot_id_start"),
            }]
        attempts.append({"attempt": len(attempts) + 1, "status": RunStatus.PLANNED_NOT_STARTED.value,
                         "reason": None, "failure_artifact": None, "boot_id_start": None})
        entry["attempts"] = attempts
        # An L4 stop clearance of attempt 1 points at its checks, which now live in attempt-1/.
        old_ref = f"{root_name}/{run.run_id}/failure-artifact.json#"
        new_ref = f"{root_name}/{run.run_id}/attempt-1/failure-artifact.json#"
        for clearance in ledger.get("local_failure_stop_clearances") or []:
            if (type(clearance) is dict and clearance.get("run_id") == run.run_id
                    and str(clearance.get("checks", "")).startswith(old_ref)):
                clearance["checks"] = new_ref + str(clearance["checks"])[len(old_ref):]
        entry["status"] = RunStatus.PLANNED_NOT_STARTED.value
        entry["reason"] = None
        ledger.setdefault("rerun_order", []).append(run.run_id)
        self._write_ledger(ledger)

    def _runs_then_reruns(self) -> Iterator[RunPlan]:
        """The planned runs in order, then (run-limits L5) the rerun pass. The rerun pass is reached only
        when the loop over the planned runs ends without a stop: a ``break`` or ``return`` in the loop
        ends this generator too. Each rerun is recorded (``_begin_rerun``) just before it is yielded."""
        def in_block(run: RunPlan) -> bool:
            return self.block_model_id is None or str(run.model_id) == self.block_model_id

        yield from (run for run in self.runs if in_block(run))
        for run in self._rerun_candidates():
            if not in_block(run):
                continue  # the other model's rerun belongs to its own block
            self._begin_rerun(run)
            yield run

    def _run_boot_id_start(self, run_id: str) -> str | None:
        value = self._read_ledger()["runs"][run_id].get("boot_id_start")
        return value if isinstance(value, str) and value else None

    def get_run_status(self, run_id: str) -> RunStatus:
        ledger = self._read_ledger()
        return RunStatus(ledger["runs"][run_id]["status"])

    def verify_no_configuration_drift(self) -> None:
        ledger = self._read_ledger()
        self._validate_ledger_ready_for_main(ledger, allow_terminal=True)
        recorded = ledger["hardware_fingerprint"]
        for key in ("gpu_uuid", "image_digest", "source_sha256", "config_sha256", "runtime_sha256", "model_revisions"):
            if (
                (key in recorded or key in self.hardware_fingerprint)
                and recorded.get(key) != self.hardware_fingerprint.get(key)
            ):
                raise ConfigurationDriftError(
                    f"configuration drift detected on {key}: recorded={recorded.get(key)!r} "
                    f"current={self.hardware_fingerprint.get(key)!r}"
                )
        recorded_auth_sha = ledger.get("authorization_sha256")
        if recorded_auth_sha and recorded_auth_sha != self.authorization_sha256:
            raise ConfigurationDriftError("authorization_sha256 drift detected on resume")

    def _ensure_failure_artifact(
        self,
        run: RunPlan,
        reason: str,
        detail: Mapping[str, Any] | None = None,
        *,
        post_failure_checks: Mapping[str, Any] | None = None,
    ) -> None:
        """Write ``failure-artifact.json`` once. ``post_failure_checks`` (run-limits record L4) is added
        to the artifact written moments earlier for the same run, which is rewritten with that key."""
        split_val = getattr(run.split, "value", str(run.split))
        target_root = "sealed-final" if split_val == "FINAL" else "raw"
        run_dir = self.root_dir / target_root / run.run_id
        fail_path = run_dir / "failure-artifact.json"
        partial_path = run_dir / "partial-observations.json"
        if post_failure_checks is not None and fail_path.is_file() and not fail_path.is_symlink():
            existing = json.loads(fail_path.read_text(encoding="utf-8"))
            if type(existing) is dict and existing.get("run_id") == run.run_id:
                existing["post_failure_checks"] = dict(post_failure_checks)
                tmp = fail_path.with_suffix(".tmp")
                tmp.write_text(json.dumps(existing, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                tmp.replace(fail_path)
                return
        if fail_path.is_file():
            return
        # D4 regression fix (2026-11-30), ruling 3: a run ended by a signal (SIGNAL_TERMINATED) or by a
        # Ctrl-C (INTERRUPTED_DURING_COLLECTION; final review item 5) always gets its failure artifact with
        # that reason, even when the run's worker wrote partial-observations.json first (that file is kept
        # as it is). Every other reason keeps the partial as the run's only artifact.
        if partial_path.is_file() and reason not in {"SIGNAL_TERMINATED", "INTERRUPTED_DURING_COLLECTION"}:
            return
        run_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": "paper1-nvidia-failure-artifact-v2",
            "campaign_id": self.campaign_id,
            "run_id": run.run_id,
            "status": "PARTIAL",
            "reason": reason,
            "budget_usage": self.watchdog.snapshot(),
        }
        if detail is not None:
            payload["detail"] = dict(detail)
        if post_failure_checks is not None:
            payload["post_failure_checks"] = dict(post_failure_checks)
        fail_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def _quiescence_probe_set(self) -> dict[str, Any]:
        """The probes of the post-failure checks: the injected ones, else production (as the
        ``resolve-unconfirmed-stop`` command uses)."""
        from paper1 import nvidia_qualification as _q
        from paper1.nvidia_runtime import LIFECYCLE_DEFAULT_PORT

        probes = dict(self.quiescence_probes or {})
        probes.setdefault("gpu_probe", lambda: _q._probe_foreign_gpu_pids())
        probes.setdefault("ports_probe", lambda: _q._probe_listening_ports())
        probes["proc_root"] = Path(probes.get("proc_root", "/proc"))
        probes.setdefault("sleep", time.sleep)  # final review I2: the bounded probe wait
        probes.setdefault("clock", time.monotonic)
        backend_port = getattr(self.backend, "lifecycle_port", None)
        probes["port"] = int(probes.get("port", backend_port if type(backend_port) is int else LIFECYCLE_DEFAULT_PORT))
        return probes

    def _recover_after_local_failure(self, run: RunPlan, reason: str) -> bool:
        """Run-limits record L4 (signed 2026-11-25): after a run failed with a local (class B/C) reason,
        stop the server this campaign owns, run the quiescence checks the rental-1 scripts ran by hand,
        write them into the run's failure artifact (``post_failure_checks``) and, when all pass, clear the
        stop flags and the backend halt and force a server restart for the next run. True: continue.

        The launcher lock stays held throughout (never ``stop_owned_campaign``). Any other reason, a
        backend that cannot stop its own server, or a failed check: False, and the campaign stops as
        before L4.
        """
        from paper1.nvidia_runtime import LOCAL_RUN_FAILURE_REASONS, LOCAL_RUN_PARTIAL_REASONS

        # D4 note (signed 2026-11-28) §2.3 X1: CLIENT_TIMEOUT_CONFIRMED_STOP is class B and L4 applies.
        if reason not in LOCAL_RUN_FAILURE_REASONS and reason not in LOCAL_RUN_PARTIAL_REASONS:
            return False
        stop_server = getattr(self.backend, "stop_server_after_local_failure", None)
        if not callable(stop_server):
            return False
        probes = self._quiescence_probe_set()
        try:
            stop_report = dict(stop_server())
            server_stop: dict[str, Any] = {"passed": stop_report.get("unconfirmed_workers_alive") is False,
                                           "report": stop_report}
        except Exception as exc:  # noqa: BLE001 - a failed stop is a failed check, recorded and fail-closed
            server_stop = {"passed": False, "error": f"{type(exc).__name__}: {str(exc)[:400]}"}
        try:
            checks = quiescence_checks(
                self.root_dir,
                self.campaign_id,
                gpu_probe=probes["gpu_probe"],
                ports_probe=probes["ports_probe"],
                proc_root=probes["proc_root"],
                exclude_pids=own_ancestor_pids(probes["proc_root"]),
                expect_lock_held_by_self=True,
                port=probes["port"],
                ownership_token=self._ownership_token,
                probe_wait_s=QUIESCENCE_PROBE_WAIT_S,
                sleep=probes["sleep"],
                clock=probes["clock"],
            )
        except Exception as exc:  # noqa: BLE001 - a probe that raises fails closed
            checks = {"error": f"{type(exc).__name__}: {str(exc)[:400]}", "all_passed": False}
        checks["server_stop"] = server_stop
        checks["all_passed"] = bool(checks.get("all_passed") is True and server_stop["passed"] is True)
        checks["failure_reason"] = reason
        self._ensure_failure_artifact(run, reason, post_failure_checks=checks)
        if not checks["all_passed"]:
            # Review round 1 (ruling R14): the stop says why the campaign stopped after a local failure.
            # Final review C1 (run-limits L4 with L9): a failed check means quiescence is NOT confirmed,
            # so the stop is an unconfirmed one with its own id. A plain collect then refuses to resume;
            # resolve-unconfirmed-stop re-runs the four checks with no lock held.
            self.watchdog.mark_unconfirmed_stop(
                f"POST_FAILURE_CHECKS_FAILED:{run.run_id}", worker_stopped=False, engine_quiescent=False)
            ledger = self._read_ledger()
            ledger["stop_reason"] = "POST_FAILURE_CHECKS_FAILED"
            self._write_ledger(ledger)
            return False
        self._clear_stop_flags_after_checks(run, reason)
        clear_halt = getattr(self.backend, "clear_halt_after_resolution", None)
        if callable(clear_halt):
            clear_halt()
        self._current_macroblock = None  # the next run starts a fresh server
        return True

    def _clear_stop_flags_after_checks(self, run: RunPlan, reason: str) -> None:
        """Run-limits record L4 (and L9: "a new unsafe stop needs a new resolution, or the L4 checks"):
        the post-failure checks passed, so a stop the failure left unconfirmed is confirmed.

        The watchdog reloads the ledger on every write and re-quarantines itself while the ledger
        records the flag, so the ledger is cleared first. Final review item 2 (D4, 2026-11-30): a writer
        reload that read the OLD ledger before that write could re-set the flags after an in-memory clear,
        so the order is: read the flags (memory, under the watchdog lock) and the ledger (file, outside
        it); write the cleared ledger; ``persist_now()`` (drains every write that may have reloaded the
        old ledger); clear the flags in memory under the watchdog lock; ``persist_now()`` (the record
        now reloads the cleared ledger); then the launcher lock. The cleared stop stays in the ledger as
        history (``local_failure_stop_clearances``); the checks are in the run's failure artifact.
        """
        wd = self.watchdog
        # D4 (note 2026-11-28 §3.2): memory only under the watchdog lock; every file I/O runs outside it.
        with wd._lock:
            was_unconfirmed = bool(wd.unsafe_unconfirmed_stop or not wd.stop_confirmed
                                   or not wd.engine_quiescence_confirmed)
            prior_reason = wd.unconfirmed_stop_reason
            prior_id = wd.unconfirmed_stop_id
        ledger = self._read_ledger()
        if was_unconfirmed or ledger_records_unconfirmed_stop(ledger):
            split_val = getattr(run.split, "value", str(run.split))
            ledger.setdefault("local_failure_stop_clearances", []).append({
                "run_id": run.run_id,
                "reason": reason,
                "unconfirmed_stop_reason": prior_reason or ledger.get("unconfirmed_stop_reason"),
                # Final review M4 (L9): the id of the stop these checks confirmed.
                "unconfirmed_stop_id": prior_id or _current_unconfirmed_stop_id(ledger),
                "checks": f"{'sealed-final' if split_val == 'FINAL' else 'raw'}/{run.run_id}/failure-artifact.json"
                          "#post_failure_checks",
            })
        budget = ledger.get("budget_usage")
        for block in (ledger, budget if type(budget) is dict else None):
            if block is not None:
                block["stop_confirmed"] = True
                block["engine_quiescence_confirmed"] = True
                block["unsafe_unconfirmed_stop"] = False
                block["unconfirmed_stop_reason"] = None
                block["unconfirmed_stop_id"] = None
        tmp = self.ledger_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(self.ledger_path)
        wd.persist_now()  # drains the writes that may have reloaded the old ledger
        with wd._lock:
            wd.stop_confirmed = True
            wd.engine_quiescence_confirmed = True
            wd.unsafe_unconfirmed_stop = False
            wd.unconfirmed_stop_reason = None
            wd.unconfirmed_stop_id = None  # ruling R18 on L9: cleared with the flags
        wd.persist_now()  # every later write reloads the cleared ledger
        wd._clear_lock_quarantine_if_present()

    def _after_local_failure(self, run: RunPlan, reason: str) -> str:
        """``"continue"``, ``"stop"`` (as before L4), ``"breaker"`` (CONSECUTIVE_FAILURE_LIMIT reached: the
        ledger is already PARTIAL with stop_reason CONSECUTIVE_RUN_FAILURES) or ``"interrupted"`` (a signal
        during recovery: the ledger is already PARTIAL, with SIGNAL_TERMINATED for SIGTERM/SIGHUP, as the
        loop's own KeyboardInterrupt branches record it)."""
        from paper1.nvidia_runtime import SignalTerminated

        try:
            recovered = self._recover_after_local_failure(run, reason)
        except KeyboardInterrupt as exc:
            # Raised inside the loop's except-handler, it would escape resume_collection with the ledger
            # still COLLECTING: the sibling ``except KeyboardInterrupt`` branches do not see it.
            self._stop_interrupted_worker(exc)
            self.watchdog.sync_clock()
            self.watchdog.persist()
            ledger = self._read_ledger()
            ledger["state"] = CampaignState.PARTIAL.value
            if isinstance(exc, SignalTerminated):
                ledger["stop_reason"] = "SIGNAL_TERMINATED"
            self._write_ledger(ledger)
            return "interrupted"
        if not recovered:
            return "stop"
        self._consecutive_failures += 1
        if self._consecutive_failures < CONSECUTIVE_FAILURE_LIMIT:
            return "continue"
        self.watchdog.sync_clock()
        self.watchdog.persist()
        ledger = self._read_ledger()
        ledger["state"] = CampaignState.PARTIAL.value
        ledger["stop_reason"] = "CONSECUTIVE_RUN_FAILURES"
        self._write_ledger(ledger)
        return "breaker"

    def resume_collection(self) -> CampaignState:
        """Execute only PLANNED_NOT_STARTED runs; never replay COMPLETE, FAILED, PARTIAL, or STARTED."""
        from paper1.nvidia_evidence import load_consumed_authorizations, validate_authorization
        from paper1.nvidia_runtime import (
            CLIENT_TIMEOUT_CONFIRMED_STOP,
            WARMUP_REASON_TIMEOUT,
            BudgetExceededError,
            DrainFailureError,
            NvidiaRuntime,
            SignalTerminated,
            UnconfirmedStopError,
            WarmupConvergenceError,
            _has_active_unconfirmed_workers,
            read_boot_id,
            received_terminating_signal,
            verify_drain_evidence,
            verify_warmup_result,
        )

        if self.ledger_path.is_file() and not self.ledger_path.is_symlink():
            ledger_now = self._read_ledger()
            # The watchdog reloads the unconfirmed state from budget-usage.json, while the ledger may
            # already have been rewritten: the resolution record alone decides. Run-limits L9: it must
            # resolve the current stop, as the ledger and budget-usage.json name it.
            if valid_unconfirmed_stop_resolution(self.root_dir, self.campaign_id, ledger_now,
                                                 usage=read_budget_usage_for_resolution(self.root_dir)):
                # U7: a valid resolution proves no writer is left; resume may continue the not-started
                # runs. The record and the ledger's unconfirmed_stop_resolved key stay as the history.
                self.watchdog.accept_unconfirmed_stop_resolution()
                clear_halt = getattr(self.backend, "clear_halt_after_resolution", None)
                if callable(clear_halt):
                    clear_halt()
        self.watchdog.require_stop_confirmed("resume_collection")
        if _has_active_unconfirmed_workers(self.campaign_id):
            raise UnconfirmedStopError(
                f"cannot resume collection for {self.campaign_id!r}: unconfirmed worker thread still active"
            )
        consumed = load_consumed_authorizations(
            self.root_dir.parent,
            current_campaign_id=self.campaign_id,
        )
        validate_authorization(
            self.authorized_ceiling,
            manifest_sha256=self.expected_manifest_sha256,
            run_scope=self.campaign_id,
            now_epoch_s=self._now_epoch_s,
            consumed_identities=consumed,
            expected_stage_scope="main",
        )
        self.initialize_ledger()
        self.verify_no_configuration_drift()
        ledger_pre = self._read_ledger()
        if not valid_unconfirmed_stop_resolution(self.root_dir, self.campaign_id, ledger_pre) and (
            bool(ledger_pre.get("unsafe_unconfirmed_stop", False))
            or ledger_pre.get("stop_confirmed") is False
            or (
                type(ledger_pre.get("budget_usage")) is dict
                and (
                    bool(ledger_pre["budget_usage"].get("unsafe_unconfirmed_stop", False))
                    or ledger_pre["budget_usage"].get("stop_confirmed") is False
                )
            )
        ):
            raise UnconfirmedStopError(
                f"cannot resume collection for {self.campaign_id!r}: campaign ledger is quarantined due to unconfirmed stop"
            )
        # Fail closed before acquiring lock or dispatching if budget is already exhausted
        self.watchdog.check_and_advance("stage_boundary")
        self.acquire_lock()
        is_nv_runtime = isinstance(self.backend, NvidiaRuntime)
        backend_cancel = getattr(self.backend, "cancel_current_operation", None)
        backend_confirm = getattr(self.backend, "is_engine_quiescent", None)
        backend_stop_owned = (
            self.backend.stop_owned
            if hasattr(self.backend, "stop_owned") and getattr(self.backend, "stop_owned_on_timeout", False)
            else None
        )
        try:
            ledger = self._read_ledger()
            self._validate_ledger_ready_for_main(ledger, allow_terminal=False)
            for r in self.runs:
                if r.run_id not in ledger["runs"]:
                    ledger["runs"][r.run_id] = {
                        "run_id": r.run_id,
                        "model_id": r.model_id,
                        "replicate_seed": r.replicate_seed,
                        "stage": r.stage,
                        "split": r.split,
                        "status": RunStatus.PLANNED_NOT_STARTED.value,
                        "reason": None,
                        "bundle_sha256": None,
                    }
            ledger["state"] = CampaignState.COLLECTING.value
            if self.rehearsal and self.rehearsal_selection is not None:
                ledger["rehearsal_selection"] = dict(self.rehearsal_selection)
            # Final review M1: the last invocation's stop reason is history, not this invocation's.
            stale_reason = ledger.pop("stop_reason", None)
            if stale_reason and type(ledger.get("stop_history")) is not list:
                # A ledger from before stop_history (the rental-1 shape): keep its reason, time unknown.
                ledger["stop_history"] = [{"utc": None, "reason": str(stale_reason)}]
            self._write_ledger(ledger)

            self._current_macroblock = None
            self._consecutive_failures = 0
            # Run-limits L5: the planned runs, then the rerun pass (only after the planned runs end without a stop).
            for run in self._runs_then_reruns():
                status = self.get_run_status(run.run_id)
                if status is not RunStatus.PLANNED_NOT_STARTED:
                    if status is RunStatus.STARTED:
                        # Note D1 (signed 2026-11-20): a run started under another boot is FAILED
                        # (BOOT_ID_CHANGED); like every interrupted run it is never re-run.
                        start_boot, now_boot = self._run_boot_id_start(run.run_id), read_boot_id()
                        boot_changed = bool(start_boot and now_boot and start_boot != now_boot)
                        self.record_terminal_or_started_state(
                            run.run_id,
                            RunStatus.FAILED if boot_changed else RunStatus.PARTIAL,
                            reason="BOOT_ID_CHANGED" if boot_changed else "previously_started_unclean_exit",
                            extra={"boot_id_at_resume": now_boot} if boot_changed else None,
                        )
                    continue
                if received_terminating_signal() is not None:
                    # D-1: a signal whose SignalTerminated was swallowed by cleanup code still stops the
                    # campaign here, before another run starts.
                    self.watchdog.sync_clock()
                    self.watchdog.persist()
                    ledger = self._read_ledger()
                    ledger["state"] = CampaignState.PARTIAL.value
                    ledger["stop_reason"] = "SIGNAL_TERMINATED"
                    self._write_ledger(ledger)
                    return CampaignState.PARTIAL

                try:
                    self._spool_between_runs()
                    if self._operator_stop_after_run_requested():
                        return CampaignState.PARTIAL
                    self.watchdog.check_and_advance("stage_boundary")
                    macroblock = (run.model_id, run.replicate_seed)
                    if macroblock != self._current_macroblock:
                        if not is_nv_runtime:
                            _res, timeout_s, start_t = self.watchdog.run_with_timeout(
                                "startup",
                                lambda _t_s, m=run.model_id, s=run.replicate_seed: self.backend.restart_server(m, s),
                                check_phase="startup",
                                cancel_fn=backend_cancel,
                                confirm_stopped_fn=backend_confirm,
                                stop_owned_fn=backend_stop_owned,
                            )
                            end_t = self.watchdog.sync_clock()
                            self.watchdog.check_and_advance(
                                "startup",
                                phase_elapsed_s=max(0.0, end_t - start_t),
                                phase_ceiling_s=timeout_s,
                            )
                        else:
                            self.backend.restart_server(run.model_id, run.replicate_seed)
                        self._current_macroblock = macroblock
                except BudgetExceededError:
                    self.watchdog.sync_clock()
                    self.watchdog.persist()
                    ledger = self._read_ledger()
                    ledger["state"] = CampaignState.PARTIAL.value
                    ledger["stop_reason"] = "BUDGET_CEILING_EXCEEDED"
                    self._write_ledger(ledger)
                    return CampaignState.PARTIAL
                except KeyboardInterrupt as exc:
                    self._stop_interrupted_worker(exc)
                    self.watchdog.sync_clock()
                    self.watchdog.persist()
                    ledger = self._read_ledger()
                    ledger["state"] = CampaignState.PARTIAL.value
                    if isinstance(exc, SignalTerminated):
                        ledger["stop_reason"] = "SIGNAL_TERMINATED"
                    self._write_ledger(ledger)
                    return CampaignState.PARTIAL
                except (ConnectionError, EOFError, BrokenPipeError):
                    self.watchdog.sync_clock()
                    self.watchdog.persist()
                    ledger = self._read_ledger()
                    ledger["state"] = CampaignState.PARTIAL.value
                    ledger["stop_reason"] = "CLIENT_DISCONNECTED"
                    self._write_ledger(ledger)
                    return CampaignState.PARTIAL

                # Mark STARTED on disk before dispatching so disconnects never replay
                self.record_terminal_or_started_state(
                    run.run_id,
                    RunStatus.STARTED,
                    reason="in_progress",
                    extra={"boot_id_start": read_boot_id()},
                )
                warmup_plan = plan_cell_warmup(
                    run,
                    lambda_cap=self.lambda_cap_by_model[run.model_id],
                )
                raw_warmup = None
                phase_now = "warmup"  # run-limits L4: which phase an outer-watchdog preemption cut
                try:
                    if not is_nv_runtime:
                        raw_warmup, w_timeout, w_start = self.watchdog.run_with_timeout(
                            "warmup",
                            lambda _t_s, rid=run.run_id, wp=warmup_plan: self.backend.run_warmup(rid, wp),
                            nominal_timeout_s=float(warmup_plan["warmup_timeout_s"]) + WARMUP_WATCHDOG_MARGIN_S,
                            check_phase="warmup",
                            cancel_fn=backend_cancel,
                            confirm_stopped_fn=backend_confirm,
                            stop_owned_fn=backend_stop_owned,
                        )
                        w_end = self.watchdog.sync_clock()
                        self.watchdog.check_and_advance(
                            "warmup",
                            phase_elapsed_s=max(0.0, w_end - w_start),
                            phase_ceiling_s=w_timeout,
                        )
                        warmup_res = verify_warmup_result(
                            dict(raw_warmup), warmup_plan, max_elapsed_s=warmup_elapsed_ceiling_s(warmup_plan)
                        )
                        phase_now = "drain"
                        raw_drain, d_timeout, d_start = self.watchdog.run_with_timeout(
                            "drain",
                            lambda _t_s, rid=run.run_id: self.backend.drain_queue(rid),
                            check_phase="drain",
                            cancel_fn=backend_cancel,
                            confirm_stopped_fn=backend_confirm,
                            stop_owned_fn=backend_stop_owned,
                        )
                        drain_evidence = dict(raw_drain)
                        d_end = self.watchdog.sync_clock()
                        self.watchdog.check_and_advance(
                            "drain",
                            phase_elapsed_s=max(0.0, d_end - d_start),
                            phase_ceiling_s=d_timeout,
                        )
                        verify_drain_evidence(drain_evidence)
                    else:
                        raw_warmup = self.backend.run_warmup(run.run_id, warmup_plan)
                        warmup_res = verify_warmup_result(
                            raw_warmup, warmup_plan, max_elapsed_s=warmup_elapsed_ceiling_s(warmup_plan)
                        )
                        phase_now = "drain"
                        drain_evidence = self.backend.drain_queue(run.run_id)
                        verify_drain_evidence(drain_evidence)
                except WarmupConvergenceError as warm_exc:
                    # W-e (signed 2026-11-23): an engine-warmth refusal keeps its own reason code.
                    # L3 (signed 2026-11-25): every other cause has one too; the fallback is generic.
                    warm_reason = str(getattr(warm_exc, "reason_code", "WARMUP_FAILED"))
                    self._ensure_failure_artifact(
                        run,
                        warm_reason,
                        detail=warmup_failure_detail(
                            warm_exc,
                            raw_warmup if raw_warmup is not None else getattr(self.backend, "last_warmup_result", None),
                            warmup_plan,
                        ),
                    )
                    if warm_reason == "BUDGET_CEILING_EXCEEDED":
                        # Run-limits record L2: a warm-up stopped by the campaign budget ends the campaign
                        # PARTIAL, as every other budget stop does (the run is PARTIAL, not FAILED).
                        self.watchdog.sync_clock()
                        self.watchdog.persist()
                        self.record_terminal_or_started_state(
                            run.run_id,
                            RunStatus.PARTIAL,
                            reason=warm_reason,
                        )
                        ledger = self._read_ledger()
                        ledger["state"] = CampaignState.PARTIAL.value
                        ledger["stop_reason"] = "BUDGET_CEILING_EXCEEDED"
                        self._write_ledger(ledger)
                        return CampaignState.PARTIAL
                    self.record_terminal_or_started_state(
                        run.run_id,
                        RunStatus.FAILED,
                        reason=warm_reason,
                    )
                    # Run-limits record L4: a local failure goes on to the next run when quiescence is confirmed.
                    action = self._after_local_failure(run, warm_reason)
                    if action == "continue":
                        continue
                    if action in {"breaker", "interrupted"}:
                        return CampaignState.PARTIAL
                    break
                except DrainFailureError:
                    self._ensure_failure_artifact(run, "DRAIN_FAILED_BEFORE_MEASUREMENT")
                    self.record_terminal_or_started_state(
                        run.run_id,
                        RunStatus.FAILED,
                        reason="DRAIN_FAILED_BEFORE_MEASUREMENT",
                    )
                    action = self._after_local_failure(run, "DRAIN_FAILED_BEFORE_MEASUREMENT")
                    if action == "continue":
                        continue
                    if action in {"breaker", "interrupted"}:
                        return CampaignState.PARTIAL
                    break
                except BudgetExceededError as budget_exc:
                    self.watchdog.sync_clock()
                    self.watchdog.persist()
                    if phase_now == "warmup" and self.watchdog.remaining_seconds() > 1e-9:
                        # Run-limits L4 (carried from L2): the campaign's outer watchdog preempted a warm-up
                        # hung past its frozen timeout plus the margin while budget remains. That is the
                        # run's own WARMUP_TIMEOUT, not a budget stop.
                        detail = warmup_failure_detail(
                            budget_exc,
                            raw_warmup if raw_warmup is not None else getattr(self.backend, "last_warmup_result", None),
                            warmup_plan,
                        )
                        detail["outer_watchdog_preempted"] = True
                        self._ensure_failure_artifact(run, WARMUP_REASON_TIMEOUT, detail=detail)
                        self.record_terminal_or_started_state(run.run_id, RunStatus.FAILED, reason=WARMUP_REASON_TIMEOUT)
                        action = self._after_local_failure(run, WARMUP_REASON_TIMEOUT)
                        if action == "continue":
                            continue
                        if action in {"breaker", "interrupted"}:
                            return CampaignState.PARTIAL
                        break
                    self._ensure_failure_artifact(run, "BUDGET_CEILING_EXCEEDED")
                    self.record_terminal_or_started_state(
                        run.run_id,
                        RunStatus.PARTIAL,
                        reason="BUDGET_CEILING_EXCEEDED",
                    )
                    ledger = self._read_ledger()
                    ledger["state"] = CampaignState.PARTIAL.value
                    ledger["stop_reason"] = "BUDGET_CEILING_EXCEEDED"
                    self._write_ledger(ledger)
                    return CampaignState.PARTIAL
                except KeyboardInterrupt as exc:
                    self._stop_interrupted_worker(exc)
                    self.watchdog.sync_clock()
                    self.watchdog.persist()
                    reason = "SIGNAL_TERMINATED" if isinstance(exc, SignalTerminated) else "INTERRUPTED_DURING_COLLECTION"
                    self._ensure_failure_artifact(run, reason)
                    self.record_terminal_or_started_state(run.run_id, RunStatus.PARTIAL, reason=reason)
                    ledger = self._read_ledger()
                    ledger["state"] = CampaignState.PARTIAL.value
                    if isinstance(exc, SignalTerminated):
                        ledger["stop_reason"] = "SIGNAL_TERMINATED"
                    self._write_ledger(ledger)
                    return CampaignState.PARTIAL
                except (ConnectionError, EOFError, BrokenPipeError):
                    self.watchdog.sync_clock()
                    self.watchdog.persist()
                    self._ensure_failure_artifact(run, "CLIENT_DISCONNECTED")
                    self.record_terminal_or_started_state(
                        run.run_id,
                        RunStatus.PARTIAL,
                        reason="CLIENT_DISCONNECTED",
                    )
                    ledger = self._read_ledger()
                    ledger["state"] = CampaignState.PARTIAL.value
                    ledger["stop_reason"] = "CLIENT_DISCONNECTED"
                    self._write_ledger(ledger)
                    return CampaignState.PARTIAL

                adapter_kind = adapter_kind_for_run(run)
                try:
                    if not is_nv_runtime:
                        self.watchdog.check_and_advance("dispatch")
                        raw_outcome, r_timeout, r_start = self.watchdog.run_with_timeout(
                            "stage_boundary",
                            lambda _t_s, r_plan=run, ak=adapter_kind: self.backend.execute_run(r_plan, ak),
                            check_phase="await",
                            cancel_fn=backend_cancel,
                            confirm_stopped_fn=backend_confirm,
                            stop_owned_fn=backend_stop_owned,
                        )
                        outcome = dict(raw_outcome)
                        r_end = self.watchdog.sync_clock()
                        self.watchdog.check_and_advance(
                            "await",
                            phase_elapsed_s=max(0.0, r_end - r_start),
                            phase_ceiling_s=r_timeout,
                        )
                    else:
                        outcome = self.backend.execute_run(run, adapter_kind)
                        self.watchdog.sync_clock()
                        self.watchdog.persist()
                except KeyboardInterrupt as exc:
                    self._stop_interrupted_worker(exc)
                    self.watchdog.sync_clock()
                    self.watchdog.persist()
                    reason = "SIGNAL_TERMINATED" if isinstance(exc, SignalTerminated) else "INTERRUPTED_DURING_COLLECTION"
                    self._ensure_failure_artifact(run, reason)
                    self.record_terminal_or_started_state(run.run_id, RunStatus.PARTIAL, reason=reason)
                    ledger = self._read_ledger()
                    ledger["state"] = CampaignState.PARTIAL.value
                    if isinstance(exc, SignalTerminated):
                        ledger["stop_reason"] = "SIGNAL_TERMINATED"
                    self._write_ledger(ledger)
                    return CampaignState.PARTIAL
                except (ConnectionError, EOFError, BrokenPipeError):
                    self.watchdog.sync_clock()
                    self.watchdog.persist()
                    self._ensure_failure_artifact(run, "CLIENT_DISCONNECTED")
                    self.record_terminal_or_started_state(
                        run.run_id,
                        RunStatus.PARTIAL,
                        reason="CLIENT_DISCONNECTED",
                    )
                    ledger = self._read_ledger()
                    ledger["state"] = CampaignState.PARTIAL.value
                    ledger["stop_reason"] = "CLIENT_DISCONNECTED"
                    self._write_ledger(ledger)
                    return CampaignState.PARTIAL
                except BudgetExceededError:
                    self.watchdog.sync_clock()
                    self.watchdog.persist()
                    self._ensure_failure_artifact(run, "BUDGET_CEILING_EXCEEDED")
                    self.record_terminal_or_started_state(
                        run.run_id,
                        RunStatus.PARTIAL,
                        reason="BUDGET_CEILING_EXCEEDED",
                    )
                    ledger = self._read_ledger()
                    ledger["state"] = CampaignState.PARTIAL.value
                    ledger["stop_reason"] = "BUDGET_CEILING_EXCEEDED"
                    self._write_ledger(ledger)
                    return CampaignState.PARTIAL

                if outcome.get("unsafe_unconfirmed_stop") is True or outcome.get("stop_confirmed") is False:
                    self.watchdog.mark_unconfirmed_stop(
                        str(outcome.get("unconfirmed_stop_reason") or "UNCONFIRMED_STOP_IN_EXECUTE_RUN"),
                        engine_quiescent=bool(outcome.get("engine_quiescence_confirmed", False)),
                    )
                bundle_sha = self._commit_run_bundle(
                    run,
                    outcome,
                    warmup_plan,
                    drain_evidence,
                    warmup_evidence=warmup_res,
                )
                run_status = RunStatus(str(outcome.get("status", "COMPLETE")))
                reason = str(outcome.get("reason", "OK"))
                completed_count = int(outcome.get("completed_count", 0))
                if run_status is RunStatus.COMPLETE and _raw_evidence.is_v4_campaign_id(self.campaign_id):
                    # Campaign v4 (signed 2026-11-16): the bundle is verified right after the
                    # run, while the host is still rented; a bundle that does not verify fails
                    # the run and stops the campaign before the next run (DR-4 section 8).
                    target_root = "sealed-final" if run.split == "FINAL" else "raw"
                    evidence = _raw_evidence.verify_run_evidence(
                        self.root_dir / target_root / run.run_id
                    )
                    if not evidence.ok:
                        run_status = RunStatus.FAILED
                        reason = "RAW_EVIDENCE_INVALID:" + ",".join(evidence.errors[:8])
                if run_status is RunStatus.COMPLETE and completed_count < int(run.completion_target):
                    run_status = RunStatus.PARTIAL
                    reason = "INSUFFICIENT_COMPLETIONS"
                start_boot, end_boot = self._run_boot_id_start(run.run_id), read_boot_id()
                if start_boot and end_boot and start_boot != end_boot:
                    run_status, reason = RunStatus.FAILED, "BOOT_ID_CHANGED"  # note D1
                self.record_terminal_or_started_state(
                    run.run_id,
                    run_status,
                    reason=reason,
                    bundle_sha256=bundle_sha,
                    extra={"boot_id_end": end_boot},
                )
                if (
                    run_status is RunStatus.PARTIAL
                    and reason == CLIENT_TIMEOUT_CONFIRMED_STOP
                    and self.watchdog.stop_confirmed
                    and not self.watchdog.unsafe_unconfirmed_stop
                ):
                    # D4 note (signed 2026-11-28) §2.3 ruling (b), X1: the run's server was stopped
                    # mid-measurement (class B). Run-limits L4: go on when the post-failure checks pass. L5:
                    # never rerun (not in RERUN_AUTOMATIC_REASONS; the run is PARTIAL with a bundle). Only with
                    # the stop confirmed: an unsafe flag goes to the stop below, never to the L4 checks.
                    action = self._after_local_failure(run, reason)
                    if action == "continue":
                        continue
                    if action in {"breaker", "interrupted"}:
                        return CampaignState.PARTIAL
                    break
                if (
                    run_status is RunStatus.FAILED
                    or reason == "BUDGET_CEILING_EXCEEDED"
                    or self.watchdog.unsafe_unconfirmed_stop
                    or not self.watchdog.stop_confirmed
                ):
                    if reason == "BUDGET_CEILING_EXCEEDED":
                        ledger = self._read_ledger()
                        ledger["stop_reason"] = "BUDGET_CEILING_EXCEEDED"
                        self._write_ledger(ledger)
                    break
                self._consecutive_failures = 0  # run-limits L4: the breaker counts consecutive failures only

            return self._finalize_campaign_state()
        finally:
            try:
                self._spool_at_exit()
            finally:
                # The lock release records an unconfirmed stop; a signal inside the spool copy never skips it.
                self.release_lock()

    def _spool_at_exit(self) -> None:
        """A last unit for runs committed since the previous call (the closing unit is written by collect).
        Skipped, and the skip recorded as a spool alarm, once a terminating signal was received: the copy
        must not delay the stop inside a pod's grace window (the next collect or the export covers it)."""
        from paper1.nvidia_runtime import received_terminating_signal

        if self.spool is None:
            return
        if received_terminating_signal() is not None:
            with contextlib.suppress(Exception):
                self.spool.note_skipped("TERMINATING_SIGNAL_RECEIVED")
            return
        with contextlib.suppress(Exception):
            self._spool_between_runs()

    def _operator_stop_after_run_requested(self) -> bool:
        """Between runs only (the previous run is committed and spooled; the next is still PLANNED_NOT_STARTED).
        A valid ``<spool_dir>/STOP_AFTER_RUN`` (fixed token + reason) is a PLANNED stop: the ledger records
        state PARTIAL, stop_reason OPERATOR_STOP_AFTER_RUN and the operator's reason, the file is renamed to
        ``STOP_AFTER_RUN.consumed-<UTC>`` so a resume does not stop at once, and the campaign stays
        exportable and resumable. An invalid file (bare touch, wrong token, symlink) is ignored here and
        shown by ``spool-status``; one warning per collect invocation."""
        import datetime

        from paper1.nvidia_spool import (
            STOP_AFTER_RUN_REASON_CODE,
            consume_stop_request,
            read_stop_request,
        )

        spool_dir = getattr(self.spool, "spool_dir", None)
        if spool_dir is None:
            return False
        request = read_stop_request(spool_dir)
        if request["state"] == "invalid":
            if not getattr(self, "_stop_invalid_warned", False):
                self._stop_invalid_warned = True
                print(
                    f"STOP_AFTER_RUN is present but invalid ({request.get('problem')}): ignored, collect continues",
                    file=sys.stderr,
                )
            return False
        if request["state"] != "valid":
            return False
        consumed_as = consume_stop_request(spool_dir)
        self.watchdog.sync_clock()
        self.watchdog.persist()
        ledger = self._read_ledger()
        ledger["state"] = CampaignState.PARTIAL.value
        ledger["stop_reason"] = STOP_AFTER_RUN_REASON_CODE
        ledger["planned_stop"] = {
            "code": STOP_AFTER_RUN_REASON_CODE,
            "operator_reason": request["reason"],
            "utc": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
            "consumed_as": consumed_as,
        }
        self._write_ledger(ledger)
        return True

    def _spool_between_runs(self) -> None:
        """Write the spool units due now (sample-size record 6D.7). Called between runs, never inside one:
        the previous run is committed, its writers are drained and its KV sampler is stopped. Fail-open:
        ``SpoolWriter.spool_pending`` raises an alarm instead of an exception and never touches a run status."""
        if self.spool is not None:
            self.spool.spool_pending()

    def _commit_run_bundle(
        self,
        run: RunPlan,
        outcome: Mapping[str, Any],
        warmup_plan: Mapping[str, Any],
        drain_evidence: Mapping[str, Any],
        *,
        warmup_evidence: Mapping[str, Any] | None = None,
    ) -> str:
        target_root = "sealed-final" if run.split == "FINAL" else "raw"
        # Sample-size record 2026-12-04 §6A.9: a FINAL run of a v4 campaign has no runs/ mirror, so no
        # FINAL value exists outside sealed-final/.
        sealed_only = self.campaign_id.startswith("nvidia-campaign-v4") and run.split == "FINAL"
        return write_run_bundle(
            self.root_dir / target_root / run.run_id,
            None if sealed_only else self.root_dir / "runs" / run.run_id,
            campaign_id=self.campaign_id,
            run=run,
            outcome=outcome,
            warmup_plan=warmup_plan,
            drain_evidence=drain_evidence,
            warmup_evidence=warmup_evidence,
            rehearsal=bool(getattr(self, "rehearsal", False)),
        )

    def _finalize_campaign_state(self) -> CampaignState:
        from paper1.nvidia_evidence import record_authorization_usage

        ledger = self._read_ledger()
        statuses = [RunStatus(v["status"]) for v in ledger["runs"].values()]
        reasons = [str(v.get("reason") or "") for v in ledger["runs"].values()]
        if all(s is RunStatus.COMPLETE for s in statuses):
            final_state = CampaignState.CAPTURE_COMPLETE
        elif any(s in {RunStatus.PARTIAL, RunStatus.STARTED, RunStatus.PLANNED_NOT_STARTED} for s in statuses):
            final_state = CampaignState.PARTIAL
        elif self._rerun_candidates():
            # Run-limits L5: a rerun still owed (the loop stopped before the rerun pass) is planned work,
            # so the campaign stays resumable instead of ending FAILED.
            final_state = CampaignState.PARTIAL
        else:
            final_state = CampaignState.FAILED
        ledger["state"] = final_state.value
        if "BUDGET_CEILING_EXCEEDED" in reasons and not ledger.get("stop_reason"):
            # Final review M1: a stop reason set in this invocation (cleared on entering COLLECTING) is
            # more specific; a budget-cut run only names the stop when none was recorded.
            ledger["stop_reason"] = "BUDGET_CEILING_EXCEEDED"
        self._write_ledger(ledger)
        if final_state in {CampaignState.CAPTURE_COMPLETE, CampaignState.FAILED}:
            record_authorization_usage(
                self.root_dir.parent,
                campaign_id=self.campaign_id,
                authorization_sha256=self.authorization_sha256,
                execution_id=self.execution_id,
                terminal=True,
            )
        return final_state

    def artifact_sufficiency_status(self) -> ArtifactSufficiencyStatus:
        ledger = self._read_ledger()
        statuses = [RunStatus(v["status"]) for v in ledger["runs"].values()]
        if all(s is RunStatus.COMPLETE for s in statuses):
            return ArtifactSufficiencyStatus.DATA_CAPTURE_COMPLETE
        return ArtifactSufficiencyStatus.INCOMPLETE


def _default_pid_alive(pid: int) -> bool:
    from paper1.nvidia_runtime import is_process_alive

    return is_process_alive(pid)


_SAFE_EXPORT_ID_RE = (
    r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"
)
_FORBIDDEN_EXPORT_SUFFIXES = (
    ".safetensors",
    ".bin",
    ".pt",
    ".pth",
    ".gguf",
    ".pem",
    ".key",
)
_FORBIDDEN_EXPORT_NAMES = frozenset(
    {
        "id_rsa",
        "id_ed25519",
        "authorized_keys",
        "known_hosts",
    }
)
# Sample-size record 2026-12-04 §6A.9 and 6D.3: the server-session files of a v4 FINAL collect (the
# admission traces and the vLLM logs of the servers it starts) are written under the seal from the
# start, relative to the campaign directory. Readers of FINAL session traces (plan A2, F1/F3) look here.
SEALED_FINAL_ADMISSION_LOG_SUBDIR = "sealed-final/logs/admission"
SEALED_FINAL_VLLM_LOG_SUBDIR = "sealed-final/logs/vllm"
SEALED_FINAL_LOG_SUBDIRS = (SEALED_FINAL_ADMISSION_LOG_SUBDIR, SEALED_FINAL_VLLM_LOG_SUBDIR)

_ALLOWED_EXPORT_SUBDIRS = (
    "raw",
    "logs",
    "manifest",
    "qualification",
    "sealed-final",
    "runs",
    "closing",  # S6 closing capacity check (sample-size record 2026-12-04 §5)
)
_ALLOWED_EXPORT_ROOT_FILES = (
    "preflight.json",
    "qualification.json",
    "estimate.json",
    "main.json",
    "stop-owned-report.json",
)
# G-1 (T9 on image 2g, 2026-11-23): the report and diagnostics read the campaign's own measurement
# inventory. It travels inside the export, so the archive SHA-256 and verify-copy cover it. Only these
# three files of the campaign's workload tree are exported (ids and token counts; no prompt text, no
# FINAL rows), and only after their digests chain to the frozen pin:
# scenario-freeze raw_file_inventory["workload/manifest.json"] -> manifest "files" -> each inventory.
EXPORT_WORKLOAD_MANIFEST = "workload/manifest.json"
EXPORT_WORKLOAD_INVENTORIES = (
    "workload/workloads/measurement-closed-inventory.jsonl",
    "workload/workloads/measurement-open-skeleton.jsonl",
)
_EXPORT_WORKLOAD_MEMBERS = frozenset((EXPORT_WORKLOAD_MANIFEST, *EXPORT_WORKLOAD_INVENTORIES))
_REQUIRED_COMPLETE_RUN_FILES = (
    "bundle.json",
    "observations.json",
    "warmup-evidence.json",
    "drain-evidence.json",
)
_HEX64_CHARS = frozenset("0123456789abcdef")


def _is_hex64(value: Any) -> bool:
    return type(value) is str and len(value) == 64 and all(c in _HEX64_CHARS for c in value)


def _loads_strict_json_object(raw_bytes: bytes, *, context: str) -> dict[str, Any]:
    def _no_dup_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            if type(k) is not str:
                raise ValueError(f"{context}: non-string JSON key")
            if k in out:
                raise ValueError(f"{context}: duplicate JSON key {k!r}")
            out[k] = v
        return out

    try:
        decoded = raw_bytes.decode("utf-8")
        parsed = json.loads(decoded, object_pairs_hook=_no_dup_pairs)
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f"{context}: invalid JSON ({exc})") from exc
    if type(parsed) is not dict:
        raise ValueError(f"{context}: JSON root must be an object")
    return parsed


def _stream_file_sha256_and_stat(path: Path) -> tuple[str, int, int, int]:
    import stat as stat_mod

    if path.is_symlink():
        raise ValueError(f"symlink forbidden in campaign export: {path}")
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        raise ValueError(f"unable to open regular file for export: {path} ({exc})") from exc
    hasher = hashlib.sha256()
    total = 0
    with os.fdopen(fd, "rb") as stream:
        st_before = os.fstat(stream.fileno())
        if not stat_mod.S_ISREG(st_before.st_mode):
            raise ValueError(f"non-regular file forbidden in campaign export: {path}")
        if st_before.st_nlink > 1:
            raise ValueError(f"hard-linked file forbidden in campaign export: {path}")
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            hasher.update(chunk)
            total += len(chunk)
        st_after = os.fstat(stream.fileno())
    if (
        st_before.st_ino != st_after.st_ino
        or st_before.st_size != st_after.st_size
        or st_before.st_mtime_ns != st_after.st_mtime_ns
        or total != st_before.st_size
    ):
        raise ValueError(f"file changed during export read: {path}")
    return hasher.hexdigest(), int(st_before.st_size), int(st_before.st_ino), int(st_before.st_mtime_ns)


def _validate_relative_member_name(name: str) -> None:
    if (
        not name
        or name != name.strip()
        or name.startswith(("/", "./"))
        or name.endswith("/")
        or "//" in name
        or "\\" in name
        or ":" in name
        or "\x00" in name
    ):
        raise ValueError(f"unsafe archive member rejected: {name!r}")
    parts = name.split("/")
    for part in parts:
        if not part or part in {".", ".."}:
            raise ValueError(f"unsafe archive member rejected: {name!r}")
    top = parts[0]
    if len(parts) == 1:
        if top not in _ALLOWED_EXPORT_ROOT_FILES:
            raise ValueError(f"unexpected root archive member rejected: {name!r}")
    elif name in _EXPORT_WORKLOAD_MEMBERS:
        pass  # G-1: exactly these workload files, nothing else under workload/
    else:
        if top not in _ALLOWED_EXPORT_SUBDIRS:
            raise ValueError(f"unexpected archive directory rejected: {name!r}")
    leaf_lower = parts[-1].lower()
    if leaf_lower in _FORBIDDEN_EXPORT_NAMES or any(leaf_lower.endswith(sfx) for sfx in _FORBIDDEN_EXPORT_SUFFIXES):
        raise ValueError(f"forbidden weight or secret file in archive: {name!r}")


# ---- Unconfirmed-stop resolution (signed note 2026-11-21-paper1-v4-unconfirmed-stop-resolution-note.md,
# U1-U7). The flag stays recorded; a resolution record proves no writer is left, and then export (U5)
# and resume (U7) accept the campaign. Nothing here changes a measurement.

# The v1 record (one per campaign, rental 1). Still read: a v1 record validates for the stop it names.
UNCONFIRMED_STOP_RESOLUTION_RELPATH = "manifest/unconfirmed-stop-resolution.json"
UNCONFIRMED_STOP_RESOLUTION_SCHEMA_V1 = "paper1-nvidia-unconfirmed-stop-resolution-v1"
# Run-limits record L9 (signed 2026-11-25): one v2 record per resolved stop, <dir>/<n>.json with n = 1, 2, ...
UNCONFIRMED_STOP_RESOLUTIONS_DIR = "manifest/unconfirmed-stop-resolutions"
UNCONFIRMED_STOP_RESOLUTION_SCHEMA = "paper1-nvidia-unconfirmed-stop-resolution-v2"
UNCONFIRMED_STOP_RESOLUTION_CHECKS = ("lock_released", "no_process_references_campaign", "no_gpu_compute_process",
                                      "vllm_port_closed")


class UnconfirmedStopResolutionRefused(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def ledger_records_unconfirmed_stop(ledger: Mapping[str, Any]) -> bool:
    budget = ledger.get("budget_usage")
    return bool(
        bool(ledger.get("unsafe_unconfirmed_stop", False))
        or ledger.get("stop_confirmed") is False
        or (type(budget) is dict and (bool(budget.get("unsafe_unconfirmed_stop", False))
                                      or budget.get("stop_confirmed") is False))
    )


def _current_unconfirmed_stop_reason(ledger: Mapping[str, Any]) -> Any:
    """The stop a resolution must name: the ledger's ``unconfirmed_stop_reason`` (else its budget block's)."""
    budget = ledger.get("budget_usage")
    return ledger.get("unconfirmed_stop_reason") or (
        budget.get("unconfirmed_stop_reason") if type(budget) is dict else None)


def _current_unconfirmed_stop_id(ledger: Mapping[str, Any]) -> Any:
    """Ruling R18 on L9: the open stop's identity, the ledger's ``unconfirmed_stop_id`` (else its budget
    block's). None for a stop marked before stop ids existed."""
    budget = ledger.get("budget_usage")
    return ledger.get("unconfirmed_stop_id") or (
        budget.get("unconfirmed_stop_id") if type(budget) is dict else None)


def _records_unconfirmed(block: Any) -> bool:
    return type(block) is dict and (bool(block.get("unsafe_unconfirmed_stop", False))
                                    or block.get("stop_confirmed") is False)


def _runs_status(ledger: Mapping[str, Any]) -> dict[str, Any] | None:
    """Run-limits L9: every run's status. A v2 resolution binds to it, so a stop after any run moved on (a
    resumed collect cut again, even with the same generic reason text) is a new stop."""
    runs = ledger.get("runs")
    if type(runs) is not dict:
        return None
    return {str(rid): (entry.get("status") if type(entry) is dict else None) for rid, entry in runs.items()}


def _stop_run_id(ledger: Mapping[str, Any], reason: Any, previous: Mapping[str, Any] | None) -> str | None:
    """The run the stop cut, for the audit trail: the ledger run the reason names (the longest id); else
    the one run that moved to STARTED, PARTIAL or FAILED since the previous v2 record (``previous`` is its
    ``runs_status``); else the one STARTED or PARTIAL run. None when that is not one run (the ledger keeps
    no start order)."""
    statuses = _runs_status(ledger) or {}
    named = [rid for rid in statuses if type(reason) is str and rid in reason]
    if named:
        return max(named, key=len)
    if previous is not None:
        moved = [rid for rid, st in statuses.items()
                 if st in {"STARTED", "PARTIAL", "FAILED"} and previous.get(rid) != st]
    else:
        moved = [rid for rid, st in statuses.items() if st in {"STARTED", "PARTIAL"}]
    return moved[0] if len(moved) == 1 else None


def _resolution_record_path_ok(rel: Any) -> bool:
    if rel == UNCONFIRMED_STOP_RESOLUTION_RELPATH:
        return True
    prefix = UNCONFIRMED_STOP_RESOLUTIONS_DIR + "/"
    if type(rel) is not str or not rel.startswith(prefix) or not rel.endswith(".json"):
        return False
    n = rel[len(prefix):-len(".json")]
    return n.isascii() and n.isdigit() and not n.startswith("0")


def valid_unconfirmed_stop_resolution(campaign_root: Path, campaign_id: str, ledger: Mapping[str, Any], *,
                                      usage: Mapping[str, Any] | None = None) -> bool:
    """True when the ledger points to a resolution record that exists, matches its SHA-256, belongs to
    this campaign, has every check passed (U5, U7) AND resolves the CURRENT stop (run-limits record L9):

    - the record's stop reason (v2 ``stop_reason``; v1 ``original_unconfirmed_stop_reason``, the rental-1
      shape) equals the ledger's current ``unconfirmed_stop_reason``;
    - a budget block, or ``usage`` (budget-usage.json, when the caller passes it), that records an
      unconfirmed stop names the same reason;
    - v2: the record's ``unconfirmed_stop_id`` equals the ledger's (and each such block's) current stop id
      (ruling R18), and no run's status moved since the resolution (``runs_status``);
    - v1 (no id): only for a current stop without an id.

    Anything else: False (fail closed)."""
    ref = ledger.get("unconfirmed_stop_resolved")
    if type(ref) is not dict or not _resolution_record_path_ok(ref.get("path")):
        return False
    rel = str(ref["path"])
    path = Path(campaign_root) / rel
    if path.is_symlink() or not path.is_file():
        return False
    try:
        raw = path.read_bytes()
        record = json.loads(raw)
    except (OSError, ValueError):
        return False
    if hashlib.sha256(raw).hexdigest() != ref.get("sha256"):
        return False
    v1 = rel == UNCONFIRMED_STOP_RESOLUTION_RELPATH
    schema = UNCONFIRMED_STOP_RESOLUTION_SCHEMA_V1 if v1 else UNCONFIRMED_STOP_RESOLUTION_SCHEMA
    if type(record) is not dict or record.get("schema_version") != schema:
        return False
    if record.get("campaign_id") != campaign_id:
        return False
    checks = record.get("checks")
    if not (type(checks) is dict and all(
        type(checks.get(name)) is dict and checks[name].get("passed") is True
        for name in UNCONFIRMED_STOP_RESOLUTION_CHECKS
    )):
        return False
    # L9: the record covers one stop only.
    stop_reason = record.get("original_unconfirmed_stop_reason" if v1 else "stop_reason")
    if type(stop_reason) is not str or not stop_reason or stop_reason != _current_unconfirmed_stop_reason(ledger):
        return False
    blocks = [b for b in (ledger.get("budget_usage"), usage) if _records_unconfirmed(b)]
    if any(b.get("unconfirmed_stop_reason") != stop_reason for b in blocks):
        return False
    current_id = _current_unconfirmed_stop_id(ledger)
    if v1:
        # A v1 record carries no stop id, so it covers only a stop marked before ids existed (ruling R18).
        # That is the rental-1 shape, and reason-only matching is safe there: its reason names the run
        # (main7b-E1-P05-FIXED_LENGTH-seed11) that stays PARTIAL and is never rerun, so no later stop can
        # repeat the text. A current stop that has an id never validates against a v1 record.
        return current_id is None and all(b.get("unconfirmed_stop_id") is None for b in blocks)
    # Ruling R18: the stop id must be the one this record resolved, in the ledger and in every block that
    # records the stop; the runs' statuses are a second check.
    record_id = record.get("unconfirmed_stop_id")
    if record_id != current_id or any(b.get("unconfirmed_stop_id") != record_id for b in blocks):
        return False
    return record.get("runs_status") == _runs_status(ledger)


def _previous_v2_runs_status(campaign_root: Path, ledger: Mapping[str, Any]) -> dict[str, Any] | None:
    """The ``runs_status`` of the record the ledger points to now (an earlier stop's), if it is a v2 one."""
    ref = ledger.get("unconfirmed_stop_resolved")
    if type(ref) is not dict or not _resolution_record_path_ok(ref.get("path")):
        return None
    path = Path(campaign_root) / str(ref["path"])
    try:
        record = json.loads(path.read_bytes()) if path.is_file() and not path.is_symlink() else None
    except (OSError, ValueError):
        return None
    prior = record.get("runs_status") if type(record) is dict else None
    return prior if type(prior) is dict else None


def read_budget_usage_for_resolution(campaign_root: Path) -> dict[str, Any] | None:
    """budget-usage.json for ``valid_unconfirmed_stop_resolution(..., usage=...)``: None when absent; an
    unreadable file is returned as an unconfirmed stop with no reason, which no record covers."""
    path = Path(campaign_root) / "manifest" / "budget-usage.json"
    if not os.path.lexists(path):
        return None
    try:
        if path.is_symlink():
            raise ValueError("symlink")
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        loaded = None
    return loaded if type(loaded) is dict else {"unsafe_unconfirmed_stop": True, "unconfirmed_stop_reason": None}


def _process_references_campaign(cmdline: list[str], campaign_root: Path, campaign_id: str) -> bool:
    joined = "\0".join(cmdline)
    root_s = str(campaign_root)
    try:
        root_r = str(Path(campaign_root).resolve())
    except OSError:
        root_r = root_s
    if root_s in joined or root_r in joined:
        return True
    # paper1ctl / prepare-operator-inputs name the campaign by id and its parent root.
    parent_s, parent_r = str(Path(campaign_root).parent), str(Path(root_r).parent)
    return campaign_id in cmdline and (parent_s in cmdline or parent_r in cmdline)


def scan_processes_referencing_campaign(campaign_root: Path, campaign_id: str, *,
                                        proc_root: Path = Path("/proc"),
                                        exclude_pids: frozenset[int] = frozenset()) -> dict[str, Any]:
    """U2 check 2: live processes whose command line references the campaign (this command and its
    parent excluded, and ``exclude_pids``)."""
    if not proc_root.is_dir():
        return {"passed": False, "error": "PROC_UNAVAILABLE", "proc_root": str(proc_root)}
    own = {os.getpid(), os.getppid(), *(int(p) for p in exclude_pids)}
    hits: list[dict[str, Any]] = []
    scanned = 0
    for entry in proc_root.iterdir():
        if not entry.name.isdigit() or int(entry.name) in own:
            continue
        try:
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue  # the process ended, or it is not readable
        scanned += 1
        args = [a for a in raw.decode("utf-8", errors="replace").split("\0") if a]
        if args and _process_references_campaign(args, Path(campaign_root), campaign_id):
            hits.append({"pid": int(entry.name), "cmdline": " ".join(args)[:300]})
    return {"passed": not hits, "processes_scanned": scanned, "live_references": hits}


def own_ancestor_pids(proc_root: Path = Path("/proc")) -> frozenset[int]:
    """This process and its whole ancestor chain (ruling R14 on run-limits L4): the ppid field of
    ``<proc_root>/<pid>/stat`` is followed up to pid 1. A wrapper above collect (a ``tmux new-session -d``
    or ``nohup bash -c`` string) names the campaign in its argv without being a writer. Children of collect
    (vLLM, sidecars) and unrelated processes (an rsync started by sshd is not an ancestor) stay scanned.
    Where the stat file cannot be read (macOS, no /proc) only this pid and its parent are returned."""
    pids = {os.getpid(), os.getppid()}
    pid = os.getpid()
    for _ in range(256):
        try:
            raw = (Path(proc_root) / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
            ppid = int(raw[raw.rindex(")") + 1:].split()[1])  # comm may hold spaces and parentheses
        except (OSError, ValueError, IndexError):
            break
        if ppid < 1 or ppid == pid or (ppid in pids and ppid != os.getppid()):
            break
        pids.add(ppid)
        if ppid == 1:
            break
        pid = ppid
    return frozenset(pids)


def _lock_held_by_self_check(lock_path: Path, campaign_id: str, ownership_token: str | None,
                             others: list[Path]) -> dict[str, Any]:
    """Run-limits record L4: the launcher lock is this runner's (its pid and ownership token), no stop
    fence or legacy lock exists, and no process the lock lists as owned is still alive."""
    from paper1.nvidia_runtime import get_process_start_identity, is_process_alive

    result: dict[str, Any] = {"mode": "held_by_self", "present": [str(p) for p in others]}
    payload: Any = None
    if lock_path.is_symlink() or not lock_path.is_file():
        result["error"] = "LOCK_MISSING"
    else:
        try:
            payload = json.loads(lock_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            result["error"] = "LOCK_UNREADABLE"
    held = bool(
        type(payload) is dict
        and payload.get("campaign_id") == campaign_id
        and payload.get("pid") == os.getpid()
        and type(ownership_token) is str
        and len(ownership_token) >= 8
        and payload.get("ownership_token") == ownership_token
    )
    alive: list[int] = []
    owned = payload.get("owned_processes") if type(payload) is dict else None
    for rec in owned if type(owned) is list else []:
        pid = rec.get("pid") if type(rec) is dict else None
        if type(pid) is not int or pid <= 0 or not is_process_alive(pid):
            continue
        recorded = rec.get("start_identity")
        if recorded is None or get_process_start_identity(pid) == recorded:
            alive.append(pid)
    result.update({"held_by_self": held, "owned_processes_alive": alive,
                   "passed": held and not others and not alive})
    return result


def quiescence_checks(
    campaign_root: Path,
    campaign_id: str,
    *,
    gpu_probe: Any,
    ports_probe: Any,
    proc_root: Path,
    exclude_pids: frozenset[int],
    expect_lock_held_by_self: bool,
    port: int,
    ownership_token: str | None = None,
    probe_wait_s: float = 0.0,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """The no-writer-left checks (U2 of the signed unconfirmed-stop note; run-limits record L4).

    Keys: the ``UNCONFIRMED_STOP_RESOLUTION_CHECKS`` names plus ``all_passed``. ``resolve_unconfirmed_stop``
    runs them with no lock allowed (``expect_lock_held_by_self=False``). The collect loop runs them after
    a local run failure while it still holds the launcher lock (``expect_lock_held_by_self=True``): the
    lock check then passes when the lock names this runner (``ownership_token``, this pid) and no stop
    fence exists. ``port`` is the lifecycle vLLM port; a probe error fails closed.

    ``probe_wait_s`` (final review I2; the L4 path passes ``QUIESCENCE_PROBE_WAIT_S``): when the lock and
    process checks pass, the GPU and port probes are polled every ``QUIESCENCE_PROBE_INTERVAL_S`` until
    both are clean or the wait is over (a killed vLLM's memory can take seconds to be released, and in a
    container the GPU probe reads memory.used). The last outputs and the number of polls are recorded;
    probes that never clear still fail, and a probe error fails at once (waiting does not clear it).
    0 (resolve's mode): one probe each, as before.
    """
    root = Path(campaign_root)
    manifest_dir = root / "manifest"
    lock_path = manifest_dir / "launcher.lock.json"
    fence_and_legacy = [manifest_dir / "stop-in-progress.json", root.parent / "manifest" / "launcher.lock.json"]
    checks: dict[str, Any] = {}
    if expect_lock_held_by_self:
        others = [p for p in fence_and_legacy if os.path.lexists(p)]
        checks["lock_released"] = _lock_held_by_self_check(lock_path, campaign_id, ownership_token, others)
    else:
        locks = [p for p in (lock_path, *fence_and_legacy) if os.path.lexists(p)]
        checks["lock_released"] = {"passed": not locks, "present": [str(p) for p in locks]}
    checks["no_process_references_campaign"] = scan_processes_referencing_campaign(
        root, campaign_id, proc_root=proc_root, exclude_pids=exclude_pids)
    wait = float(probe_wait_s) if (checks["lock_released"].get("passed") is True
                                   and checks["no_process_references_campaign"].get("passed") is True) else 0.0
    started, polls = clock(), 0
    while True:
        polls += 1
        gpu_raw = str(gpu_probe()).strip()
        ports_raw = str(ports_probe()).strip()
        listening = None if ports_raw.startswith("ERROR") else {int(x) for x in ports_raw.split() if x.isdigit()}
        gpu_ok, port_ok = gpu_raw == "", listening is not None and port not in listening
        waited = clock() - started
        probe_error = gpu_raw.startswith("ERROR") or listening is None
        if (gpu_ok and port_ok) or probe_error or waited >= wait:
            break  # clean; a probe that errors (fails closed at once); or the wait is over
        sleep(min(QUIESCENCE_PROBE_INTERVAL_S, wait - waited))
    checks["no_gpu_compute_process"] = {"passed": gpu_ok, "probe_output": gpu_raw[:500]}
    checks["vllm_port_closed"] = {"passed": port_ok, "port": port, "probe_output": ports_raw[:500]}
    if probe_wait_s > 0:
        checks["no_gpu_compute_process"]["polls"] = polls
        checks["vllm_port_closed"]["polls"] = polls
    checks["all_passed"] = all(checks[name].get("passed") is True for name in UNCONFIRMED_STOP_RESOLUTION_CHECKS)
    return checks


def resolve_unconfirmed_stop(
    campaign_root: Path,
    campaign_id: str,
    *,
    operator: str,
    gpu_probe: Any,
    ports_probe: Any,
    runtime_cfg: Mapping[str, Any] | None,
    proc_root: Path = Path("/proc"),
    boot_id: str | None = None,
) -> dict[str, Any]:
    """U1-U4: check that no writer is left, write the record (never overwritten), append the ledger key.

    ``gpu_probe`` and ``ports_probe`` are the system probes (``foreign_gpu_pids``, ``listening_ports``);
    a probe error fails closed. Raises ``UnconfirmedStopResolutionRefused`` with a reason code.
    """
    import datetime

    from paper1.nvidia_runtime import resolve_lifecycle_port

    root = Path(campaign_root)
    if not str(operator or "").strip():
        raise UnconfirmedStopResolutionRefused("OPERATOR_MISSING", "--operator is required")
    ledger_path = root / "manifest" / "campaign-ledger.json"
    if ledger_path.is_symlink() or not ledger_path.is_file():
        raise UnconfirmedStopResolutionRefused("LEDGER_MISSING", str(ledger_path))
    ledger_raw = ledger_path.read_bytes()
    ledger = json.loads(ledger_raw)
    # Run-limits record L9: refused only when the CURRENT stop already has a valid record. An earlier
    # record (another stop) stays as history and a new one is written next to it.
    # Final review I3: the check reads budget-usage.json too, as resume and export do, so a newer stop that
    # only budget-usage.json records is not "already resolved" by the ledger's older record.
    usage = read_budget_usage_for_resolution(root)
    if valid_unconfirmed_stop_resolution(root, campaign_id, ledger, usage=usage):
        raise UnconfirmedStopResolutionRefused("ALREADY_RESOLVED", str(root / ledger["unconfirmed_stop_resolved"]["path"]))
    if not ledger_records_unconfirmed_stop(ledger):
        raise UnconfirmedStopResolutionRefused("NOTHING_TO_RESOLVE", "the ledger records no unconfirmed stop")
    stop_reason = _current_unconfirmed_stop_reason(ledger)
    stop_id = _current_unconfirmed_stop_id(ledger)
    superseded: dict[str, Any] | None = None
    if _records_unconfirmed(usage) and (usage.get("unconfirmed_stop_reason"), usage.get("unconfirmed_stop_id")) != (
            stop_reason, stop_id):
        # Final review I3: budget-usage.json (the watchdog's latest write) names a stop the ledger never
        # recorded (the ledger write after it did not happen). The record binds to that stop, and the
        # ledger's current-stop fields are brought up to it below; the ledger's stale stop is kept in the record.
        superseded = {"stop_reason": stop_reason, "unconfirmed_stop_id": stop_id}
        stop_reason, stop_id = usage.get("unconfirmed_stop_reason"), usage.get("unconfirmed_stop_id")
    if type(stop_reason) is not str or not stop_reason:
        # L9 binds a record to the stop's reason; a stop without one could never be covered.
        raise UnconfirmedStopResolutionRefused("STOP_REASON_MISSING", "the ledger records no unconfirmed_stop_reason")
    budget_block = ledger.get("budget_usage")
    pre_r18 = "unconfirmed_stop_id" not in ledger and not (
        type(budget_block) is dict and "unconfirmed_stop_id" in budget_block)
    if not (type(stop_id) is str and stop_id) and not pre_r18:
        # Final review M5 (ruling R18): a v2 record with a null id would cover any later id-less stop. Only a
        # ledger from before stop ids (no unconfirmed_stop_id key, the rental-1 shape) has an id-less stop.
        raise UnconfirmedStopResolutionRefused("STOP_ID_MISSING", "the current unconfirmed stop has no unconfirmed_stop_id")

    checks = quiescence_checks(root, campaign_id, gpu_probe=gpu_probe, ports_probe=ports_probe,
                               proc_root=proc_root, exclude_pids=frozenset(), expect_lock_held_by_self=False,
                               port=resolve_lifecycle_port(runtime_cfg))
    checks.pop("all_passed")  # the record keeps the four checks only, as before the split
    order = ("lock_released", "no_process_references_campaign", "no_gpu_compute_process", "vllm_port_closed")
    codes = {"lock_released": "LAUNCHER_LOCK_PRESENT", "no_process_references_campaign": "LIVE_PROCESS_REFERENCES_CAMPAIGN",
             "no_gpu_compute_process": "GPU_COMPUTE_PROCESS_OR_PROBE_FAILED", "vllm_port_closed": "VLLM_PORT_OPEN_OR_PROBE_FAILED"}
    if checks["no_process_references_campaign"].get("error") == "PROC_UNAVAILABLE":
        codes["no_process_references_campaign"] = "PROC_SCAN_UNAVAILABLE"
    for name in order:
        if checks[name].get("passed") is not True:
            raise UnconfirmedStopResolutionRefused(codes[name], json.dumps(checks[name], sort_keys=True)[:400])

    record = {
        "schema_version": UNCONFIRMED_STOP_RESOLUTION_SCHEMA,
        "campaign_id": campaign_id,
        "original_unconfirmed_stop_reason": stop_reason,  # kept: the v1 field the report reads
        # L9: the stop this record resolves.
        "stop_reason": stop_reason,
        "unconfirmed_stop_id": stop_id,  # ruling R18
        "run_id": _stop_run_id(ledger, stop_reason, _previous_v2_runs_status(root, ledger)),
        "ledger_sha256_at_resolution": hashlib.sha256(ledger_raw).hexdigest(),
        "runs_status": _runs_status(ledger),
        "checks": checks,
        "resolved_utc": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
        "boot_id": boot_id,
        "operator": str(operator).strip(),
    }
    if superseded is not None:
        record["ledger_stop_superseded"] = superseded
    raw = (json.dumps(record, indent=2, sort_keys=True) + "\n").encode("utf-8")
    records_dir = root / UNCONFIRMED_STOP_RESOLUTIONS_DIR
    if records_dir.is_symlink():
        raise UnconfirmedStopResolutionRefused("RECORD_DIR_UNSAFE", str(records_dir))
    records_dir.mkdir(parents=True, exist_ok=True)
    existing = [int(p.stem) for p in records_dir.iterdir() if p.suffix == ".json" and p.stem.isdigit()]
    rel = f"{UNCONFIRMED_STOP_RESOLUTIONS_DIR}/{max(existing, default=0) + 1}.json"
    with open(root / rel, "xb") as fh:  # never overwritten
        fh.write(raw)
    # U4: append only. The ledger keeps unsafe_unconfirmed_stop; the key points to the latest record and
    # the history lists every record in order (L9).
    ref = {"path": rel, "sha256": hashlib.sha256(raw).hexdigest()}
    history = ledger.get("unconfirmed_stop_resolution_history")
    if type(history) is not list:
        prior = ledger.get("unconfirmed_stop_resolved")
        history = [dict(prior)] if type(prior) is dict else []
    ledger["unconfirmed_stop_resolution_history"] = [*history, dict(ref)]
    ledger["unconfirmed_stop_resolved"] = ref
    if superseded is not None:
        # The ledger's current stop is the one budget-usage.json records (the flags stay set, U4).
        for block in (ledger, budget_block if _records_unconfirmed(budget_block) else None):
            if block is not None:
                block["unconfirmed_stop_reason"] = stop_reason
                block["unconfirmed_stop_id"] = stop_id
    tmp = ledger_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(ledger_path)
    return record


def _verify_campaign_quiescent_for_export(campaign_root: Path, campaign_id: str, ledger: Mapping[str, Any]) -> None:
    from paper1.nvidia_runtime import (
        OwnershipError,
        _collect_targets_from_files,
        _has_active_unconfirmed_workers,
        is_process_alive,
        is_process_group_alive,
    )

    state_str = str(ledger.get("state", ""))
    if state_str == CampaignState.COLLECTING.value:
        raise CompetingLauncherError(f"cannot export active COLLECTING campaign {campaign_id!r}")
    # U5; ruling R18 on L9: the export gate checks the same stop identity as resume (budget-usage.json too).
    resolved = valid_unconfirmed_stop_resolution(campaign_root, campaign_id, ledger,
                                                 usage=read_budget_usage_for_resolution(campaign_root))
    if not resolved and (bool(ledger.get("unsafe_unconfirmed_stop", False)) or ledger.get("stop_confirmed") is False):
        raise CompetingLauncherError(
            f"cannot export campaign {campaign_id!r} with unconfirmed stop in ledger"
        )
    budget_usage = ledger.get("budget_usage")
    if not resolved and type(budget_usage) is dict and (
        bool(budget_usage.get("unsafe_unconfirmed_stop", False))
        or budget_usage.get("stop_confirmed") is False
    ):
        raise CompetingLauncherError(
            f"cannot export campaign {campaign_id!r} with unconfirmed stop in budget_usage"
        )

    manifest_dir = campaign_root / "manifest"
    lock_path = manifest_dir / "launcher.lock.json"
    legacy_lock = campaign_root.parent / "manifest" / "launcher.lock.json"
    stop_fence = manifest_dir / "stop-in-progress.json"
    owned_reg_path = manifest_dir / "owned-processes.json"

    for p, label in (
        (lock_path, "launcher lock"),
        (legacy_lock, "legacy launcher lock"),
        (stop_fence, "stop-in-progress fence"),
    ):
        if os.path.lexists(p):
            raise CompetingLauncherError(
                f"cannot export non-quiescent campaign {campaign_id!r}: active {label} at {p}"
            )
    if _has_active_unconfirmed_workers(campaign_id, campaign_root):
        raise CompetingLauncherError(
            f"cannot export non-quiescent campaign {campaign_id!r}: active in-process worker"
        )

    if os.path.lexists(owned_reg_path):
        if owned_reg_path.is_symlink() or not owned_reg_path.is_file():
            raise ValueError(f"corrupted or symlinked owned-processes.json at {owned_reg_path}")
        reg_payload = _loads_strict_json_object(
            owned_reg_path.read_bytes(),
            context=str(owned_reg_path),
        )
        if reg_payload.get("status") in {"ACTIVE", "STOPPING"}:
            raise CompetingLauncherError(
                f"cannot export campaign {campaign_id!r}: owned-processes.json status is {reg_payload.get('status')!r}"
            )
        try:
            targets, _ = _collect_targets_from_files(
                cid=campaign_id,
                lock_path=lock_path,
                owned_reg_path=owned_reg_path,
                seen_target_pids=set(),
                initial_lock_token=None,
                require_lock_or_active_reg=False,
            )
        except OwnershipError as exc:
            raise ValueError(f"invalid owned process registry during export: {exc}") from exc
        for rec in targets:
            pid = int(rec["pid"])
            pgid = int(rec["pgid"])
            use_pg = pgid > 0 and pgid == pid and pgid != os.getpgid(os.getpid())
            if is_process_alive(pid) or (use_pg and is_process_group_alive(pid, pgid)):
                raise CompetingLauncherError(
                    f"cannot export campaign {campaign_id!r}: owned process pid={pid} is still alive"
                )


def _validate_ledger_and_runs_for_transfer(
    ledger_payload: Mapping[str, Any],
    member_digests: Mapping[str, str],
    *,
    expected_campaign_id: str | None = None,
) -> tuple[str, str, int, int, int, int, int]:
    """``(campaign_id, state, completed, partial, failed, missing, rerun)``. A run counts by its final
    status (run-limits L5: the status of its last attempt); ``rerun`` counts the runs with more than one
    attempt. Ledger entries without ``attempts`` (every run before L5) are valid."""
    from paper1.nvidia_evidence import validate_campaign_id

    if ledger_payload.get("schema_version") != "paper1-nvidia-campaign-ledger-v1":
        raise ValueError(
            f"unsupported campaign ledger schema_version: {ledger_payload.get('schema_version')!r}"
        )
    raw_cid = ledger_payload.get("campaign_id")
    if type(raw_cid) is not str:
        raise ValueError("campaign ledger missing string campaign_id")
    campaign_id = validate_campaign_id(raw_cid)
    if expected_campaign_id is not None and campaign_id != expected_campaign_id:
        raise ValueError(
            f"campaign_id mismatch: expected {expected_campaign_id!r}, got {campaign_id!r}"
        )

    raw_state = ledger_payload.get("state")
    if type(raw_state) is not str:
        raise ValueError("campaign ledger missing string state")
    try:
        campaign_state = CampaignState(raw_state)
    except ValueError as exc:
        raise ValueError(f"invalid campaign state in ledger: {raw_state!r}") from exc
    if campaign_state in {CampaignState.COLLECTING, CampaignState.COPY_VERIFIED}:
        raise ValueError(f"invalid source campaign state for export/copy: {campaign_state.value!r}")

    runs_obj = ledger_payload.get("runs")
    if type(runs_obj) is not dict or not runs_obj:
        raise ValueError("campaign ledger runs must be a non-empty JSON object")

    completed_runs = 0
    partial_runs = 0
    failed_runs = 0
    missing_runs = 0
    rerun_runs = 0
    for run_id, entry in runs_obj.items():
        if type(run_id) is not str:
            raise ValueError("invalid run_id key in campaign ledger")
        validate_campaign_id(run_id)
        if type(entry) is not dict:
            raise ValueError(f"ledger entry for {run_id!r} must be a JSON object")
        if entry.get("run_id") != run_id:
            raise ValueError(f"ledger entry run_id mismatch for {run_id!r}")
        split = entry.get("split")
        if split not in {"TRAIN", "SELECT", "SELECTION", "FINAL"}:
            raise ValueError(f"invalid split {split!r} for run {run_id!r}")
        raw_status = entry.get("status")
        if type(raw_status) is not str:
            raise ValueError(f"missing string status for run {run_id!r}")
        try:
            status = RunStatus(raw_status)
        except ValueError as exc:
            raise ValueError(f"invalid RunStatus {raw_status!r} for run {run_id!r}") from exc
        if status is RunStatus.STARTED:
            raise ValueError(f"run {run_id!r} is still marked STARTED; campaign is not quiescent")

        root_prefix = "sealed-final" if split == "FINAL" else "raw"
        if "attempts" in entry:
            rerun_runs += _validate_run_attempts(run_id, entry, status, member_digests)
        if status is RunStatus.COMPLETE:
            completed_runs += 1
            expected_bundle_sha = entry.get("bundle_sha256")
            if not _is_hex64(expected_bundle_sha):
                raise ValueError(f"COMPLETE run {run_id!r} missing valid 64-hex bundle_sha256")
            for req_name in _REQUIRED_COMPLETE_RUN_FILES:
                rel_req = f"{root_prefix}/{run_id}/{req_name}"
                if rel_req not in member_digests:
                    raise ValueError(f"COMPLETE run {run_id!r} missing required artifact {rel_req!r}")
            rel_bundle = f"{root_prefix}/{run_id}/bundle.json"
            if member_digests.get(rel_bundle) != expected_bundle_sha:
                raise ValueError(f"bundle digest mismatch in archive for {run_id}")
        elif status is RunStatus.PARTIAL:
            partial_runs += 1
        elif status is RunStatus.FAILED:
            failed_runs += 1
        elif status is RunStatus.PLANNED_NOT_STARTED:
            missing_runs += 1

    if campaign_state is CampaignState.CAPTURE_COMPLETE and (
        partial_runs > 0 or failed_runs > 0 or missing_runs > 0 or completed_runs == 0
    ):
        raise ValueError(
            "source_campaign_state is CAPTURE_COMPLETE but not all ledger runs are COMPLETE"
        )
    return (
        campaign_id,
        campaign_state.value,
        completed_runs,
        partial_runs,
        failed_runs,
        missing_runs,
        rerun_runs,
    )


def _validate_run_attempts(
    run_id: str, entry: Mapping[str, Any], status: RunStatus, member_digests: Mapping[str, str]
) -> int:
    """Run-limits L5: a ledger ``attempts`` list is 1..MAX_ATTEMPTS objects numbered 1, 2, ...; the last
    one has the run's top-level status and reason; every named failure artifact is in the archive.
    Returns 1 when the run was rerun (more than one attempt), else 0."""
    attempts = entry.get("attempts")
    if type(attempts) is not list or not 1 <= len(attempts) <= MAX_ATTEMPTS:
        raise ValueError(f"invalid attempts list for run {run_id!r}")
    for number, attempt in enumerate(attempts, start=1):
        if type(attempt) is not dict or attempt.get("attempt") != number:
            raise ValueError(f"invalid attempts entry {number} for run {run_id!r}")
        try:
            RunStatus(attempt.get("status"))
        except ValueError as exc:
            raise ValueError(f"invalid attempts status for run {run_id!r}: {attempt.get('status')!r}") from exc
        artifact = attempt.get("failure_artifact")
        if artifact is not None and (type(artifact) is not str or artifact not in member_digests):
            raise ValueError(f"attempt {number} of run {run_id!r} names a failure artifact not in the archive: "
                             f"{artifact!r}")
    last = attempts[-1]
    if last.get("status") != status.value or last.get("reason") != entry.get("reason"):
        raise ValueError(f"attempts of run {run_id!r}: the last attempt disagrees with the run's status/reason")
    return 1 if len(attempts) > 1 else 0


def _enumerate_and_snapshot_export_sources(
    campaign_root: Path,
) -> tuple[list[tuple[str, Path]], dict[str, dict[str, int | str]]]:
    files_to_pack: list[tuple[str, Path]] = []
    snapshots: dict[str, dict[str, int | str]] = {}

    for top_entry in sorted(campaign_root.iterdir(), key=lambda p: p.name):
        if top_entry.is_symlink():
            raise ValueError(f"symlink forbidden in campaign root: {top_entry}")
        top_lower = top_entry.name.lower()
        if top_lower in _FORBIDDEN_EXPORT_NAMES or any(
            top_lower.endswith(sfx) for sfx in _FORBIDDEN_EXPORT_SUFFIXES
        ):
            raise ValueError(f"forbidden weight or secret file in campaign root: {top_entry}")

    for sub in _ALLOWED_EXPORT_SUBDIRS:
        sub_path = campaign_root / sub
        if os.path.lexists(sub_path):
            if sub_path.is_symlink() or not sub_path.is_dir():
                raise ValueError(f"invalid or symlinked campaign subdirectory: {sub_path}")
            for dirpath, dirnames, filenames in os.walk(sub_path, topdown=True, followlinks=False):
                dirnames.sort()
                filenames.sort()
                cur_dir = Path(dirpath)
                if cur_dir.is_symlink():
                    raise ValueError(f"symlink directory forbidden in campaign export: {cur_dir}")
                for dname in dirnames:
                    cand_dir = cur_dir / dname
                    if cand_dir.is_symlink():
                        raise ValueError(f"symlink directory forbidden in campaign export: {cand_dir}")
                for fname in filenames:
                    fpath = cur_dir / fname
                    if fpath.is_symlink():
                        raise ValueError(f"symlink forbidden in campaign export: {fpath}")
                    rel = fpath.relative_to(campaign_root).as_posix()
                    if rel == "manifest/export-inventory.json":
                        raise ValueError(
                            f"reserved archive-only file already exists in campaign source: {fpath}"
                        )
                    _validate_relative_member_name(rel)
                    sha, size_b, ino, mtime_ns = _stream_file_sha256_and_stat(fpath)
                    files_to_pack.append((rel, fpath))
                    snapshots[rel] = {
                        "sha256": sha,
                        "size_bytes": size_b,
                        "ino": ino,
                        "mtime_ns": mtime_ns,
                    }

    for compat_name in _ALLOWED_EXPORT_ROOT_FILES:
        compat_path = campaign_root / compat_name
        if os.path.lexists(compat_path):
            if compat_path.is_symlink() or not compat_path.is_file():
                raise ValueError(f"symlink or non-regular compatibility file forbidden: {compat_path}")
            _validate_relative_member_name(compat_name)
            sha, size_b, ino, mtime_ns = _stream_file_sha256_and_stat(compat_path)
            files_to_pack.append((compat_name, compat_path))
            snapshots[compat_name] = {
                "sha256": sha,
                "size_bytes": size_b,
                "ino": ino,
                "mtime_ns": mtime_ns,
            }

    for rel in _export_workload_members(campaign_root):
        wpath = campaign_root / rel
        _validate_relative_member_name(rel)
        sha, size_b, ino, mtime_ns = _stream_file_sha256_and_stat(wpath)
        files_to_pack.append((rel, wpath))
        snapshots[rel] = {"sha256": sha, "size_bytes": size_b, "ino": ino, "mtime_ns": mtime_ns}
    _verify_export_workload_chain(campaign_root, snapshots)

    return files_to_pack, snapshots


def _frozen_workload_manifest_pin(campaign_root: Path) -> str | None:
    """The workload manifest digest pinned by the scenario freeze, or None before a freeze.

    A v4 campaign's freeze must pin it; an older campaign's freeze may not (its export keeps the
    pre-G-1 member set)."""
    from paper1.nvidia_raw_evidence import is_v4_campaign_id

    freeze = campaign_root / "qualification" / "scenario-freeze.json"
    if not os.path.lexists(freeze):
        return None
    if freeze.is_symlink() or not freeze.is_file():
        raise ValueError(f"EXPORT_WORKLOAD_INVENTORY_UNVERIFIED: symlink or non-regular {freeze}")
    pin = (json.loads(freeze.read_text(encoding="utf-8")).get("raw_file_inventory") or {}).get(
        EXPORT_WORKLOAD_MANIFEST
    )
    if isinstance(pin, str) and len(pin) == 64:
        return pin
    if is_v4_campaign_id(campaign_root.name):
        raise ValueError(
            f"EXPORT_WORKLOAD_INVENTORY_UNVERIFIED: {freeze} pins no digest for {EXPORT_WORKLOAD_MANIFEST}"
        )
    return None


def _export_workload_members(campaign_root: Path) -> list[str]:
    """G-1: the workload files to export: all three (regular, not symlinked) when the freeze pins the
    workload manifest; none otherwise (pre-freeze campaigns, unit fixtures, pre-v4 campaigns)."""
    if _frozen_workload_manifest_pin(campaign_root) is None:
        return []
    members = [EXPORT_WORKLOAD_MANIFEST, *EXPORT_WORKLOAD_INVENTORIES]
    for rel in members:
        path = campaign_root / rel
        if not os.path.lexists(path):
            raise ValueError(f"EXPORT_WORKLOAD_INVENTORY_MISSING: {rel} is absent from the campaign")
        if _has_symlink_in_export_path(campaign_root, rel) or not path.is_file():
            raise ValueError(f"EXPORT_WORKLOAD_INVENTORY_UNVERIFIED: symlink or non-regular {path}")
    return members


def _has_symlink_in_export_path(campaign_root: Path, rel: str) -> bool:
    cur = campaign_root
    for part in rel.split("/"):
        cur = cur / part
        if cur.is_symlink():
            return True
    return False


def _verify_export_workload_chain(campaign_root: Path, snapshots: Mapping[str, Mapping[str, Any]]) -> None:
    """G-1: freeze pin -> workload manifest -> each inventory, before anything is packed."""
    if EXPORT_WORKLOAD_MANIFEST not in snapshots:
        return
    manifest_sha = str(snapshots[EXPORT_WORKLOAD_MANIFEST]["sha256"])
    pin = _frozen_workload_manifest_pin(campaign_root)
    if pin is not None and pin != manifest_sha:
        raise ValueError(
            f"EXPORT_WORKLOAD_INVENTORY_MISMATCH: {EXPORT_WORKLOAD_MANIFEST} is {manifest_sha}, "
            f"the scenario freeze pins {pin}"
        )
    files = json.loads((campaign_root / EXPORT_WORKLOAD_MANIFEST).read_text(encoding="utf-8")).get("files")
    if not isinstance(files, dict):
        raise ValueError(f"EXPORT_WORKLOAD_INVENTORY_UNVERIFIED: {EXPORT_WORKLOAD_MANIFEST} has no 'files' map")  # noqa: TRY004 (malformed file)
    for rel in EXPORT_WORKLOAD_INVENTORIES:
        key = rel[len("workload/"):]
        if files.get(key) != snapshots[rel]["sha256"]:
            raise ValueError(
                f"EXPORT_WORKLOAD_INVENTORY_MISMATCH: {rel} is {snapshots[rel]['sha256']}, "
                f"the workload manifest pins {files.get(key)!r}"
            )


def vllm_log_truncations(campaign_root: Path) -> list[str]:
    """Campaign-relative paths of the vLLM logs that carry a ``<log>.truncated`` flag, in ``logs/vllm`` and in
    ``sealed-final/logs/vllm`` (sample-size record 6D.6 G4; A2 final review I4). Existence check only: no log
    and no flag is opened, so no FINAL content is read."""
    from paper1.nvidia_runtime import VLLM_LOG_TRUNCATED_SUFFIX

    found: list[str] = []
    for sub in ("logs/vllm", SEALED_FINAL_VLLM_LOG_SUBDIR):
        log_dir = Path(campaign_root) / sub
        if not log_dir.is_dir() or log_dir.is_symlink():
            continue
        for flag in sorted(log_dir.iterdir()):
            name = flag.name
            if name.endswith(".log" + VLLM_LOG_TRUNCATED_SUFFIX) and flag.is_file() and not flag.is_symlink():
                found.append(f"{sub}/{name[: -len(VLLM_LOG_TRUNCATED_SUFFIX)]}")
    return found


def export_campaign_archive(
    campaign_root: Path, export_dir: Path, *, rehearsal: bool = False
) -> tuple[Path, Path]:
    """Package campaign evidence into an immutable tar + SHA256SUMS in a new absent leaf directory."""
    import io
    import shutil
    import tempfile

    from paper1.nvidia_release import _has_symlink_in_path, _rename_no_replace

    campaign_root = Path(campaign_root)
    export_dir = Path(export_dir)
    if _has_symlink_in_path(campaign_root):
        raise ValueError(f"symlink forbidden in campaign_root: {campaign_root}")
    if not campaign_root.is_dir():
        raise FileNotFoundError(f"campaign root not found: {campaign_root}")
    if _has_symlink_in_path(export_dir):
        raise ValueError(f"symlink forbidden in export destination: {export_dir}")
    if os.path.lexists(export_dir):
        raise FileExistsError(f"export destination must be a new absent leaf directory: {export_dir}")
    export_dir.parent.mkdir(parents=True, exist_ok=True)
    if _has_symlink_in_path(export_dir.parent):
        raise ValueError(f"symlink forbidden in export destination parent: {export_dir.parent}")

    ledger_path = campaign_root / "manifest" / "campaign-ledger.json"
    if ledger_path.is_symlink():
        raise ValueError(f"symlink forbidden at campaign ledger: {ledger_path}")
    if not ledger_path.is_file():
        raise FileNotFoundError(f"missing campaign ledger at {ledger_path}")

    files_to_pack, initial_snapshots = _enumerate_and_snapshot_export_sources(campaign_root)
    if "manifest/campaign-ledger.json" not in initial_snapshots:
        raise FileNotFoundError(f"missing campaign ledger at {ledger_path}")

    ledger_bytes = ledger_path.read_bytes()
    ledger_sha = str(initial_snapshots["manifest/campaign-ledger.json"]["sha256"])
    if hashlib.sha256(ledger_bytes).hexdigest() != ledger_sha:
        raise ValueError("campaign ledger changed during export read")
    ledger = _loads_strict_json_object(ledger_bytes, context=str(ledger_path))

    member_digests = {rel: str(meta["sha256"]) for rel, meta in initial_snapshots.items()}
    campaign_id, source_state, _, _, _, _, _ = _validate_ledger_and_runs_for_transfer(
        ledger,
        member_digests,
        expected_campaign_id=campaign_root.name,
    )
    _verify_campaign_quiescent_for_export(campaign_root, campaign_id, ledger)
    # Sample-size record §6D.5 F3, reviewer ruling 1: an admission evidence defect (unsealed or failed
    # session seal, segment not equal to its slice) never refuses the export. It is recorded here, in
    # the inventory the archive digest covers, and the report-side check fails visibly on it.
    admission_defects = _raw_evidence.admission_integrity_problems(campaign_root, ledger)
    # A2 final review I4 (ruling, 6D.6 G4): truncated vLLM logs, FINAL included, by flag existence only.
    vllm_truncations = vllm_log_truncations(campaign_root)

    inventory_payload = {
        "schema_version": "paper1-nvidia-export-inventory-v1",
        "campaign_id": campaign_id,
        "source_ledger_sha256": ledger_sha,
        "source_campaign_state": source_state,
        "admission_evidence_defects": admission_defects,
        "vllm_log_truncations": vllm_truncations,
        "files": {
            rel: {
                "sha256": str(meta["sha256"]),
                "size_bytes": int(meta["size_bytes"]),
            }
            for rel, meta in sorted(initial_snapshots.items())
        },
    }
    if rehearsal:
        inventory_payload["rehearsal"] = True
    archive_stem = f"{campaign_id}-REHEARSAL" if rehearsal else campaign_id
    inventory_bytes = (json.dumps(inventory_payload, indent=2, sort_keys=True) + "\n").encode("utf-8")

    stage_dir = Path(
        tempfile.mkdtemp(
            prefix=f".{export_dir.name}.staging-",
            dir=export_dir.parent,
        )
    )
    try:
        staged_archive = stage_dir / f"{archive_stem}.tar"
        staged_sums = stage_dir / f"{archive_stem}.SHA256SUMS"
        with tarfile.open(staged_archive, "w") as tf:
            for rel, file_path in files_to_pack:
                tf.add(file_path, arcname=rel, recursive=False)
            inv_info = tarfile.TarInfo(name="manifest/export-inventory.json")
            inv_info.type = tarfile.REGTYPE
            inv_info.mode = 0o644
            inv_info.size = len(inventory_bytes)
            tf.addfile(inv_info, io.BytesIO(inventory_bytes))

        # Recheck source snapshot and quiescence before publishing
        _, post_snapshots = _enumerate_and_snapshot_export_sources(campaign_root)
        if post_snapshots != initial_snapshots:
            raise ValueError("campaign source files changed during export")
        post_ledger = _loads_strict_json_object(ledger_path.read_bytes(), context=str(ledger_path))
        _verify_campaign_quiescent_for_export(campaign_root, campaign_id, post_ledger)

        archive_sha, _, _, _ = _stream_file_sha256_and_stat(staged_archive)
        staged_sums.write_text(f"{archive_sha}  {staged_archive.name}\n", encoding="utf-8")

        for fpath in (staged_archive, staged_sums):
            with fpath.open("rb") as fh:
                os.fsync(fh.fileno())
        parent_fd = os.open(export_dir.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(parent_fd)
            _rename_no_replace(stage_dir, export_dir)
            stage_dir = None  # type: ignore[assignment]
            os.fsync(parent_fd)
        finally:
            os.close(parent_fd)
    finally:
        if stage_dir is not None and os.path.lexists(stage_dir):
            shutil.rmtree(stage_dir, ignore_errors=True)

    return export_dir / f"{archive_stem}.tar", export_dir / f"{archive_stem}.SHA256SUMS"



def read_export_admission_defects(archive_path: Path) -> list[str]:
    """The ``admission_evidence_defects`` list recorded in an export archive's inventory (§6D.5 F3).

    Reads only ``manifest/export-inventory.json``; no other member is opened.
    """
    with tarfile.open(Path(archive_path), "r:") as tf:
        member = tf.extractfile("manifest/export-inventory.json")
        if member is None:
            raise ValueError("archive missing manifest/export-inventory.json")
        payload = _loads_strict_json_object(member.read(), context="manifest/export-inventory.json")
    defects = payload.get("admission_evidence_defects", [])
    if not isinstance(defects, list) or not all(isinstance(d, str) for d in defects):
        raise ValueError("export inventory admission_evidence_defects must be a list of strings")
    return list(defects)


_ADMISSION_DEFECT_REMEDIES = {
    "ADMISSION_SESSION_UNSEALED": (
        "run `paper1ctl stop-owned` on the pod (it seals left-over sessions), then export again"
    ),
    "ADMISSION_SESSION_SEAL_STALE": "the trace changed after its seal; the report check will fail on it",
    "ADMISSION_SESSION_SEAL_FAILED": "the seal records a defect (seals are write-once); the report check will fail on it",
    "ADMISSION_SEGMENT": "a run sidecar does not equal its session slice; the report check will fail on it",
}


def admission_defect_warnings(defects: Sequence[str]) -> list[str]:
    """One operator WARNING line per admission defect class, naming the remedy where one exists."""
    by_class: dict[str, int] = {}
    for code in defects:
        prefix = code.split(":", 1)[0]
        key = "ADMISSION_SEGMENT" if prefix.startswith("ADMISSION_SEGMENT_") else prefix
        by_class[key] = by_class.get(key, 0) + 1
    lines = []
    for key in sorted(by_class):
        remedy = _ADMISSION_DEFECT_REMEDIES.get(key, "the report check will fail on it")
        lines.append(f"WARNING: export recorded {by_class[key]} admission defect(s) {key}*: {remedy}")
    return lines


def verify_archive_against_sums(archive_path: Path, sums_path: Path, *, archive_sha: str | None = None) -> str:
    """Check the archive's SHA-256 and file name against its one-line SHA256SUMS; return the verified digest.

    Opens no archive member. ``archive_sha`` may be passed when the caller has already hashed the file.
    """
    from paper1.nvidia_release import _has_symlink_in_path

    archive_path = Path(archive_path)
    if _has_symlink_in_path(archive_path):
        raise ValueError(f"symlink forbidden in archive_path: {archive_path}")
    if not archive_path.is_file():
        raise FileNotFoundError(f"archive not found: {archive_path}")
    if archive_sha is None:
        archive_sha = _stream_file_sha256_and_stat(archive_path)[0]
    sums_path = Path(sums_path)
    if _has_symlink_in_path(sums_path):
        raise ValueError(f"symlink forbidden in sums_path: {sums_path}")
    if not sums_path.is_file():
        raise FileNotFoundError(f"SHA256SUMS file not found: {sums_path}")
    _stream_file_sha256_and_stat(sums_path)
    sums_lines = [
        ln.strip()
        for ln in sums_path.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    if len(sums_lines) != 1:
        raise ValueError("SHA256SUMS must contain exactly one checksum entry")
    parts = sums_lines[0].split()
    if (
        len(parts) != 2
        or not _is_hex64(parts[0])
        or parts[0] != archive_sha
        or parts[1] != archive_path.name
    ):
        raise ValueError("archive SHA-256 or filename does not match SHA256SUMS")
    return archive_sha


def verify_campaign_copy(
    archive_path: Path,
    *,
    sums_path: Path | None,
    receipt_out: Path,
    results_home: Path | None = None,
) -> dict[str, Any]:
    """Verify archive safety, external SHA256SUMS, and internal inventory/bundle digests without extraction."""
    from paper1.nvidia_release import _atomic_write_no_replace, _has_symlink_in_path

    archive_path = Path(archive_path)
    receipt_out = Path(receipt_out)
    if _has_symlink_in_path(archive_path):
        raise ValueError(f"symlink forbidden in archive_path: {archive_path}")
    if not archive_path.is_file():
        raise FileNotFoundError(f"archive not found: {archive_path}")
    if _has_symlink_in_path(receipt_out):
        raise ValueError(f"symlink forbidden in receipt_out: {receipt_out}")
    if os.path.lexists(receipt_out):
        raise FileExistsError(f"copy receipt already exists: {receipt_out}")

    archive_sha, archive_size, archive_ino, archive_mtime_ns = _stream_file_sha256_and_stat(archive_path)
    if sums_path is not None:
        verify_archive_against_sums(archive_path, sums_path, archive_sha=archive_sha)

    seen_names: set[str] = set()
    member_meta: dict[str, tuple[str, int]] = {}
    ledger_bytes: bytes | None = None
    inventory_bytes: bytes | None = None

    try:
        with tarfile.open(archive_path, "r:") as tf:
            for member in tf:
                name = member.name
                if name in seen_names:
                    raise ValueError(f"duplicate archive member rejected: {name!r}")
                seen_names.add(name)
                if (
                    member.type != tarfile.REGTYPE
                    or not member.isfile()
                    or member.issym()
                    or member.islnk()
                    or member.isdev()
                    or member.isfifo()
                    or member.isdir()
                    or getattr(member, "sparse", None) is not None
                    or any("sparse" in k.lower() for k in (getattr(member, "pax_headers", None) or {}))
                ):
                    raise ValueError(f"unsafe archive member rejected: {name!r}")
                _validate_relative_member_name(name)
                if member.size < 0:
                    raise ValueError(f"invalid negative size for archive member: {name!r}")
                extracted = tf.extractfile(member)
                if extracted is None:
                    raise ValueError(f"unable to read archive member: {name!r}")
                hasher = hashlib.sha256()
                total_read = 0
                buffered: bytearray | None = (
                    bytearray()
                    if name in {"manifest/campaign-ledger.json", "manifest/export-inventory.json"}
                    else None
                )
                while True:
                    chunk = extracted.read(65536)
                    if not chunk:
                        break
                    hasher.update(chunk)
                    total_read += len(chunk)
                    if buffered is not None:
                        if total_read > 64 * 1024 * 1024:
                            raise ValueError(f"manifest metadata member exceeds 64 MiB limit: {name!r}")
                        buffered.extend(chunk)
                if total_read != member.size:
                    raise ValueError(f"truncated archive member {name!r}: expected {member.size}, got {total_read}")
                member_meta[name] = (hasher.hexdigest(), total_read)
                if name == "manifest/campaign-ledger.json" and buffered is not None:
                    ledger_bytes = bytes(buffered)
                elif name == "manifest/export-inventory.json" and buffered is not None:
                    inventory_bytes = bytes(buffered)
    except (tarfile.TarError, EOFError) as exc:
        raise ValueError(f"corrupted or truncated tar archive {archive_path}: {exc}") from exc

    abs_archive = Path(os.path.abspath(archive_path))
    abs_export_dir = abs_archive.parent
    abs_receipt = Path(os.path.abspath(receipt_out))
    if abs_receipt == abs_archive or abs_receipt.is_relative_to(abs_export_dir):
        raise ValueError(
            f"receipt_out must be outside the archive and published export directory: {receipt_out}"
        )
    if sums_path is None:
        raise ValueError("external SHA256SUMS is required to issue a COPY_VERIFIED receipt")

    post_sha, post_size, post_ino, post_mtime_ns = _stream_file_sha256_and_stat(archive_path)
    if (post_sha, post_size, post_ino, post_mtime_ns) != (
        archive_sha,
        archive_size,
        archive_ino,
        archive_mtime_ns,
    ):
        raise ValueError("archive changed on disk during verification")

    if ledger_bytes is None:
        raise ValueError("archive missing manifest/campaign-ledger.json")
    if inventory_bytes is None:
        raise ValueError("archive missing manifest/export-inventory.json")

    ledger_payload = _loads_strict_json_object(
        ledger_bytes,
        context="manifest/campaign-ledger.json",
    )
    inventory_payload = _loads_strict_json_object(
        inventory_bytes,
        context="manifest/export-inventory.json",
    )
    if inventory_payload.get("schema_version") != "paper1-nvidia-export-inventory-v1":
        raise ValueError(
            f"unsupported export inventory schema_version: {inventory_payload.get('schema_version')!r}"
        )

    ledger_sha, _ = member_meta["manifest/campaign-ledger.json"]
    inventory_sha, _ = member_meta["manifest/export-inventory.json"]
    if inventory_payload.get("source_ledger_sha256") != ledger_sha:
        raise ValueError("export inventory source_ledger_sha256 does not match archived ledger")

    files_map = inventory_payload.get("files")
    if type(files_map) is not dict or not files_map:
        raise ValueError("export inventory files must be a non-empty JSON object")
    if "manifest/export-inventory.json" in files_map:
        raise ValueError("export inventory must not contain a self-referential entry")

    actual_non_inv_names = set(member_meta.keys()) - {"manifest/export-inventory.json"}
    inventoried_names = set(files_map.keys())
    if actual_non_inv_names != inventoried_names:
        missing = sorted(inventoried_names - actual_non_inv_names)
        extra = sorted(actual_non_inv_names - inventoried_names)
        raise ValueError(
            f"archive member set does not match export inventory: missing={missing}, extra={extra}"
        )

    for rel_name, inv_entry in files_map.items():
        if type(rel_name) is not str:
            raise ValueError("invalid non-string member path in export inventory")
        _validate_relative_member_name(rel_name)
        if type(inv_entry) is not dict or set(inv_entry.keys()) != {"sha256", "size_bytes"}:
            raise ValueError(f"invalid export inventory entry for {rel_name!r}")
        exp_sha = inv_entry.get("sha256")
        exp_size = inv_entry.get("size_bytes")
        if not _is_hex64(exp_sha) or type(exp_size) is not int or exp_size < 0:
            raise ValueError(f"invalid sha256 or size_bytes in export inventory for {rel_name!r}")
        act_sha, act_size = member_meta[rel_name]
        if act_sha != exp_sha or act_size != exp_size:
            raise ValueError(f"export inventory digest/size mismatch for {rel_name!r}")

    member_digests = {k: v[0] for k, v in member_meta.items()}
    (
        campaign_id,
        source_state,
        completed_runs,
        partial_runs,
        failed_runs,
        missing_runs,
        rerun_runs,
    ) = _validate_ledger_and_runs_for_transfer(
        ledger_payload,
        member_digests,
        expected_campaign_id=str(inventory_payload.get("campaign_id", "")),
    )
    if inventory_payload.get("source_campaign_state") != source_state:
        raise ValueError(
            "export inventory source_campaign_state does not match campaign ledger state"
        )
    expected_stem = (
        f"{campaign_id}-REHEARSAL" if inventory_payload.get("rehearsal") is True else campaign_id
    )
    if archive_path.name != f"{expected_stem}.tar":
        raise ValueError(
            f"archive filename {archive_path.name!r} does not match campaign_id {campaign_id!r}"
        )

    # Rehearsal archives (decision 2026-11-20, §9.1): name, inventory flag and destination must agree.
    from paper1.nvidia_rehearsal import REHEARSAL_EXPORT_SUFFIX, results_destination_ok

    is_rehearsal = inventory_payload.get("rehearsal") is True
    named_rehearsal = Path(archive_path).name.endswith(f"{REHEARSAL_EXPORT_SUFFIX}.tar")
    if is_rehearsal != named_rehearsal:
        raise ValueError(
            f"rehearsal archive name/inventory disagree: inventory rehearsal={is_rehearsal}, name={archive_path.name}"
        )
    if is_rehearsal and not (
        results_destination_ok(Path(archive_path), home=results_home)
        and results_destination_ok(receipt_out, home=results_home)
    ):
        raise ValueError("REHEARSAL archive: archive and receipt must be under ~/paper1-results/rehearsal/")
    receipt = {
        "schema_version": "paper1-nvidia-copy-receipt-v2",
        "campaign_id": campaign_id,
        "archive_name": archive_path.name,
        "archive_sha256": archive_sha,
        "export_inventory_sha256": inventory_sha,
        "source_ledger_sha256": ledger_sha,
        "source_campaign_state": source_state,
        "state": CampaignState.COPY_VERIFIED.value,
        "completed_runs": completed_runs,
        "partial_runs": partial_runs,
        "failed_runs": failed_runs,
        "missing_runs": missing_runs,
        "rerun_runs": rerun_runs,  # run-limits L5: runs with more than one attempt (counted above by final status)
        "provider_termination_performed": False,
    }
    if is_rehearsal:
        receipt["rehearsal"] = True
        receipt["rehearsal_note"] = "REHEARSAL_NOT_EVIDENCE"
    encoded_receipt = (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _atomic_write_no_replace(receipt_out, encoded_receipt)
    return receipt


# T9 rerun (2026-11-23, W1, Category A): a warm-up that does not converge leaves the numbers that
# decided it. In T9 every reduced-pilot run failed with WARMUP_CONVERGENCE_FAILED and no detail.
WARMUP_CONVERGENCE_THRESHOLDS = {
    "window_size_completions": 50,
    "min_windows": 4,
    "max_relative_latency_drift": 0.05,
    "max_relative_rps_drift": 0.05,
    "max_queue_depth_drift": 2.0,
}
_WARMUP_COUNT_KEYS = (
    "warmup_completed", "warmup_attempted", "planned_count", "dispatched_count", "completed_count",
    "cancelled_count", "timed_out_count", "failed_count", "unresolved_in_flight_count", "unsent_count",
    "unsent_reason", "converged", "warmup_load_mode", "paced_rate_rps", "effective_timeout_s",
    "phase_elapsed_s", "max_abs_dispatch_lag_s",
)


def warmup_failure_detail(exc: BaseException, result: Any, warmup_plan: Any) -> dict[str, Any]:
    """The numbers behind a WARMUP_CONVERGENCE_FAILED: the error, the thresholds, the plan, the counts,
    every 50-completion window and the drift between consecutive windows."""
    detail: dict[str, Any] = {
        "error": f"{type(exc).__name__}: {str(exc)[:2000]}",
        "thresholds": dict(WARMUP_CONVERGENCE_THRESHOLDS),
    }
    from collections.abc import Mapping as _Mapping
    from itertools import pairwise

    if isinstance(warmup_plan, _Mapping):
        detail["plan"] = {k: v for k, v in warmup_plan.items() if isinstance(v, (int, float, str, bool)) or v is None}
    if getattr(exc, "window_counts", None) is not None:
        # signed W-1 amendment 2a: the per-token counts of each gate window, recorded per run
        detail["engine_warmth_window_counts"] = exc.window_counts
    if not isinstance(result, _Mapping):
        detail["result"] = None
        return detail
    detail["counts"] = {k: result.get(k) for k in _WARMUP_COUNT_KEYS if k in result}
    windows = [dict(w) for w in (result.get("windows") or []) if isinstance(w, _Mapping)]
    detail["windows"] = [
        {k: v for k, v in w.items() if isinstance(v, (int, float, str, bool)) or v is None} for w in windows[:40]
    ]
    drifts = []
    for prev, curr in pairwise(windows):
        try:
            p_lat, c_lat = float(prev["median_service_ms"]), float(curr["median_service_ms"])
            p_rps, c_rps = float(prev.get("rps") or 0.0), float(curr.get("rps") or 0.0)
            drifts.append({
                "latency": round(abs(c_lat - p_lat) / max(p_lat, 1e-9), 6),
                "rps": round(abs(c_rps - p_rps) / p_rps, 6) if p_rps > 0 else None,
                "queue_depth": round(abs(float(curr.get("mean_queue_depth") or 0.0)
                                         - float(prev.get("mean_queue_depth") or 0.0)), 6),
            })
        except (KeyError, TypeError, ValueError):
            drifts.append(None)
    detail["consecutive_window_drift"] = drifts[:40]
    return detail
