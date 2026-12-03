"""Cardinality, schedule coverage, and attempt lineage verification for Paper 1 datasets."""

from __future__ import annotations

import json
import tomllib
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from analysis.datasets.v2_loader import (
    MANDATORY_INVENTORY_FILES,
    V2AssetBundle,
    _DictAccessMixin,
    stream_inventory_records,
)

EXPECTED_BANK_TOTAL = 1344
EXPECTED_MODELS = frozenset({"main7b", "external3b"})
EXPECTED_SPLITS = frozenset({"TRAIN", "SELECTION", "FINAL", "WARMUP"})
EXPECTED_TASKS = frozenset({"SYNTHETIC_RETRIEVAL", "BOUNDED_SUMMARIZATION", "TEXT_CONTINUATION"})
EXPECTED_TARGETS = frozenset({32, 64, 128, 256, 1024, 2048, 4096})
EXPECTED_VARIANTS = frozenset(range(8))

EXPECTED_MODEL_COUNTS = {"main7b": 672, "external3b": 672}
EXPECTED_SPLIT_COUNTS = {"TRAIN": 336, "SELECTION": 336, "FINAL": 336, "WARMUP": 336}
EXPECTED_TASK_COUNTS = {
    "SYNTHETIC_RETRIEVAL": 448,
    "BOUNDED_SUMMARIZATION": 448,
    "TEXT_CONTINUATION": 448,
}
EXPECTED_TARGET_COUNTS = {t: 192 for t in (32, 64, 128, 256, 1024, 2048, 4096)}
EXPECTED_VARIANT_COUNTS = {v: 168 for v in range(8)}

CANONICAL_PILOT_MODELS = ("main7b",)
CANONICAL_PILOT_SPLITS = ("TRAIN", "SELECTION", "WARMUP")
CANONICAL_PILOT_TARGETS = (64, 256, 1024, 4096)


@dataclass(frozen=True, slots=True)
class UnexercisedPromptRecord(_DictAccessMixin):
    """Catalogued record for a prompt unexercised within an active pilot campaign."""

    prompt_id: str
    model_id: str
    split: str
    task_class: str
    expected_input_tokens: int
    variant_index: int
    reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        d = _DictAccessMixin.to_dict(self)
        d["reasons"] = list(self.reasons)
        return d


@dataclass(frozen=True, slots=True)
class PilotCoverageReport:
    """Active pilot campaign coverage breakdown across prompt bank dimensions."""

    total_bank_prompts: int
    exercised_in_pilot: int
    unexercised_in_pilot: int
    coverage_ratio: float
    pilot_models: tuple[str, ...]
    pilot_splits: tuple[str, ...]
    pilot_targets: tuple[int, ...]
    unexercised_by_reason: Mapping[str, int]
    unexercised_records: Sequence[UnexercisedPromptRecord] = ()


@dataclass(frozen=True, slots=True)
class CardinalityAuditResult:
    """Audit result verifying prompt bank row count and dimensional completeness."""

    total_bank_prompts: int
    is_valid_bank_cardinality: bool
    model_counts: Mapping[str, int]
    split_counts: Mapping[str, int]
    task_counts: Mapping[str, int]
    target_counts: Mapping[int, int]
    variant_counts: Mapping[int, int]
    unexercised_in_pilot: Sequence[dict[str, Any]]
    pilot_coverage: PilotCoverageReport | None = None
    duplicate_prompt_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AttemptLineageRecord:
    """Detailed audit record for a single scheduled attempt."""

    request_id: str
    run_id: str
    phase: str
    attempt_index: int
    prompt_id: str
    is_resolved: bool
    identity_agreed: bool
    dual_cap_status: str
    attempt_output_tokens_max: int
    bank_output_tokens_max: int | None
    mismatches: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AttemptLineageSummaryRecord:
    """Per (run_id, phase) aggregated lineage metrics for reporting."""

    run_id: str
    phase: str
    total_attempts: int
    resolved_attempts: int
    identity_agreements: int
    dual_cap_matches: int
    dual_cap_envelopes: int
    dual_cap_violations: int
    is_valid: bool
    unique_prompts_exercised: int | None = None


@dataclass(frozen=True, slots=True)
class LineageAuditResult:
    """Comprehensive lineage and schedule coverage audit result across all attempts."""

    total_attempts_checked: int
    unresolved_prompt_ids: list[str]
    identity_mismatches: list[dict[str, Any]]
    dual_cap_violations: list[dict[str, Any]]
    duplicate_request_ids: list[str]
    is_lineage_valid: bool
    duplicate_attempt_coordinates: list[tuple[str, str, int]] = field(default_factory=list)
    dual_cap_matches: int = 0
    dual_cap_envelopes: int = 0
    summaries: list[AttemptLineageSummaryRecord] = field(default_factory=list)
    unique_prompts_exercised: int = 0
    measurement_attempts: int = 0
    warmup_attempts: int = 0
    exercised_prompt_ids: tuple[str, ...] = ()
    exercised_input_tokens: tuple[int, ...] = ()
    exercised_models: tuple[str, ...] = ()
    exercised_splits: tuple[str, ...] = ()
    planned_attempt_slots: int = 0
    measurement_attempt_budget: int = 0
    warmup_attempt_ceiling: int = 0
    closed_loop_attempt_slots: int = 0
    open_loop_unit_rate_skeleton_slots: int = 0
    closed_loop_measurement_slots: int = 0
    closed_loop_warmup_slots: int = 0
    open_loop_measurement_slots: int = 0
    open_loop_warmup_slots: int = 0
    observed_executed_requests: int = 0
    campaign_id: str = ""
    total_runs: int = 0
    closed_loop_runs_count: int = 0
    open_loop_runs_count: int = 0
    target_post_trim_completions: int = 0
    ordinary_runs_count: int = 0
    tail_runs_count: int = 0
    ordinary_completion_target: int = 0
    tail_completion_target: int = 0


@dataclass(frozen=True, slots=True)
class CampaignScheduleAuditResult:
    """Deterministic schedule coverage and lineage audit for a specific campaign config."""

    campaign_id: str
    schema_version: str
    total_runs: int
    total_streams: int
    measurement_attempts: int
    warmup_attempts: int
    total_attempts: int
    exercised_prompts_count: int
    exercised_measurement_prompts_count: int
    exercised_warmup_prompts_count: int
    exercised_models: tuple[str, ...]
    exercised_splits: tuple[str, ...]
    exercised_input_tokens: tuple[int, ...]
    exercised_length_pairs: tuple[tuple[int, int], ...]
    lineage: LineageAuditResult
    planned_attempt_slots: int = 0
    measurement_attempt_budget: int = 0
    warmup_attempt_ceiling: int = 0
    target_post_trim_completions: int = 0
    ordinary_runs_count: int = 0
    tail_runs_count: int = 0
    ordinary_completion_target: int = 0
    tail_completion_target: int = 0
    closed_loop_runs_count: int = 0
    open_loop_runs_count: int = 0
    closed_loop_attempt_slots: int = 0
    open_loop_unit_rate_skeleton_slots: int = 0
    closed_loop_measurement_slots: int = 0
    closed_loop_warmup_slots: int = 0
    open_loop_measurement_slots: int = 0
    open_loop_warmup_slots: int = 0
    observed_executed_requests: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "campaign_id": self.campaign_id,
            "schema_version": self.schema_version,
            "total_runs": self.total_runs,
            "total_streams": self.total_streams,
            "planned_attempt_slots": self.planned_attempt_slots or self.total_attempts,
            "measurement_attempt_budget": (
                self.measurement_attempt_budget or self.measurement_attempts
            ),
            "warmup_attempt_ceiling": self.warmup_attempt_ceiling or self.warmup_attempts,
            "target_post_trim_completions": self.target_post_trim_completions,
            "ordinary_runs_count": self.ordinary_runs_count,
            "tail_runs_count": self.tail_runs_count,
            "ordinary_completion_target": self.ordinary_completion_target,
            "tail_completion_target": self.tail_completion_target,
            "closed_loop_runs_count": self.closed_loop_runs_count,
            "open_loop_runs_count": self.open_loop_runs_count,
            "closed_loop_attempt_slots": self.closed_loop_attempt_slots,
            "open_loop_unit_rate_skeleton_slots": self.open_loop_unit_rate_skeleton_slots,
            "closed_loop_measurement_slots": self.closed_loop_measurement_slots,
            "closed_loop_warmup_slots": self.closed_loop_warmup_slots,
            "open_loop_measurement_slots": self.open_loop_measurement_slots,
            "open_loop_warmup_slots": self.open_loop_warmup_slots,
            "observed_executed_requests": self.observed_executed_requests,
            "measurement_attempts": self.measurement_attempts,
            "warmup_attempts": self.warmup_attempts,
            "total_attempts": self.total_attempts,
            "exercised_prompts_count": self.exercised_prompts_count,
            "exercised_measurement_prompts_count": self.exercised_measurement_prompts_count,
            "exercised_warmup_prompts_count": self.exercised_warmup_prompts_count,
            "exercised_models": list(self.exercised_models),
            "exercised_splits": list(self.exercised_splits),
            "exercised_input_tokens": list(self.exercised_input_tokens),
            "exercised_length_pairs": [[inp, out] for inp, out in self.exercised_length_pairs],
            "is_lineage_valid": self.lineage.is_lineage_valid,
            "dual_cap_matches": self.lineage.dual_cap_matches,
            "dual_cap_envelopes": self.lineage.dual_cap_envelopes,
            "dual_cap_violations_count": len(self.lineage.dual_cap_violations),
            "unresolved_prompt_ids": self.lineage.unresolved_prompt_ids,
            "identity_mismatches_count": len(self.lineage.identity_mismatches),
            "duplicate_request_ids": self.lineage.duplicate_request_ids,
        }


def _extract_pilot_dimensions(pilot_campaign: Any | None) -> tuple[set[str], set[str], set[int]]:
    """Extracts target models, splits, and input lengths from pilot campaign data."""
    default_dims = (
        set(CANONICAL_PILOT_MODELS),
        set(CANONICAL_PILOT_SPLITS),
        set(CANONICAL_PILOT_TARGETS),
    )
    if pilot_campaign is None:
        return default_dims

    if isinstance(pilot_campaign, (str, Path)):
        p = Path(pilot_campaign)
        if not p.is_file():
            return default_dims
        text = p.read_text(encoding="utf-8")
        cfg = tomllib.loads(text) if p.suffix == ".toml" else json.loads(text)
    elif isinstance(pilot_campaign, dict):
        cfg = pilot_campaign
    else:
        return default_dims

    models: set[str] = set()
    splits: set[str] = set()
    targets: set[int] = set()

    if isinstance(cfg.get("models"), (list, tuple, set)):
        for m in cfg["models"]:
            if isinstance(m, str):
                models.add(m)
            elif isinstance(m, dict) and "model_id" in m:
                models.add(m["model_id"])

    if isinstance(cfg.get("splits"), (list, tuple, set)):
        splits.update(str(s) for s in cfg["splits"])

    if isinstance(cfg.get("targets"), (list, tuple, set)):
        targets.update(int(t) for t in cfg["targets"])

    cells = cfg.get("cells", [])
    if isinstance(cells, list) and cells:
        cell_models: set[str] = set()
        for cell in cells:
            if not isinstance(cell, dict):
                continue
            if "model_id" in cell:
                cell_models.add(str(cell["model_id"]))
            if cell.get("input_tokens") is not None:
                targets.add(int(cell["input_tokens"]))
            if (cell.get("workload_id") or cell.get("workload")) == "MIX1":
                targets.update({64, 256, 1024, 4096})

            seed_splits = cell.get("seed_splits")
            if isinstance(seed_splits, dict):
                splits.update(str(s) for s in seed_splits.values())
            elif isinstance(seed_splits, list):
                for item in seed_splits:
                    if isinstance(item, dict) and "split" in item:
                        splits.add(str(item["split"]))
        if cell_models:
            models = cell_models
        splits.add("WARMUP")

    return (
        models or set(CANONICAL_PILOT_MODELS),
        splits or set(CANONICAL_PILOT_SPLITS),
        targets or set(CANONICAL_PILOT_TARGETS),
    )


def audit_cardinality(
    prompts: Sequence[dict[str, Any]],
    pilot_campaign: Any | None = None,
) -> CardinalityAuditResult:
    """Audits prompt bank dimensions, row counts, and active pilot coverage."""
    model_counts: Counter[str] = Counter()
    split_counts: Counter[str] = Counter()
    task_counts: Counter[str] = Counter()
    target_counts: Counter[int] = Counter()
    variant_counts: Counter[int] = Counter()

    seen_pids: set[str] = set()
    duplicate_pids: list[str] = []
    dimension_keys: set[tuple[str, str, str, int, int]] = set()

    for p in prompts:
        pid = p.get("prompt_id")
        if pid is not None:
            if pid in seen_pids:
                duplicate_pids.append(pid)
            else:
                seen_pids.add(pid)

        model = p.get("model_id")
        split = p.get("split")
        task = p.get("task_class")
        target = p.get("expected_input_tokens")
        variant = p.get("variant_index")

        if model is not None:
            model_counts[str(model)] += 1
        if split is not None:
            split_counts[str(split)] += 1
        if task is not None:
            task_counts[str(task)] += 1
        if target is not None:
            target_counts[int(target)] += 1
        if variant is not None:
            variant_counts[int(variant)] += 1

        if None not in (model, split, task, target, variant):
            dimension_keys.add((str(model), str(split), str(task), int(target), int(variant)))

    total = len(prompts)
    is_valid_bank_cardinality = (
        total == EXPECTED_BANK_TOTAL
        and len(duplicate_pids) == 0
        and dict(model_counts) == EXPECTED_MODEL_COUNTS
        and dict(split_counts) == EXPECTED_SPLIT_COUNTS
        and dict(task_counts) == EXPECTED_TASK_COUNTS
        and dict(target_counts) == EXPECTED_TARGET_COUNTS
        and dict(variant_counts) == EXPECTED_VARIANT_COUNTS
        and len(dimension_keys) == EXPECTED_BANK_TOTAL
    )

    pilot_models, pilot_splits, pilot_targets = _extract_pilot_dimensions(pilot_campaign)
    unexercised_dicts: list[dict[str, Any]] = []
    unexercised_records: list[UnexercisedPromptRecord] = []
    exercised_count = 0
    reason_counter: Counter[str] = Counter()

    for p in prompts:
        reasons: list[str] = []
        model = str(p.get("model_id", ""))
        split = str(p.get("split", ""))
        target = int(p.get("expected_input_tokens", 0))

        if model not in pilot_models:
            reasons.append("UNEXERCISED_MODEL")
        if split not in pilot_splits:
            reasons.append("UNEXERCISED_SPLIT")
        if target not in pilot_targets:
            reasons.append("UNEXERCISED_TARGET")

        if reasons:
            for r in reasons:
                reason_counter[r] += 1
            rec = UnexercisedPromptRecord(
                prompt_id=str(p.get("prompt_id", "")),
                model_id=model,
                split=split,
                task_class=str(p.get("task_class", "")),
                expected_input_tokens=target,
                variant_index=int(p.get("variant_index", 0)),
                reasons=tuple(reasons),
            )
            unexercised_records.append(rec)
            unexercised_dicts.append(rec.to_dict())
        else:
            exercised_count += 1

    pilot_coverage = PilotCoverageReport(
        total_bank_prompts=total,
        exercised_in_pilot=exercised_count,
        unexercised_in_pilot=len(unexercised_dicts),
        coverage_ratio=(exercised_count / total) if total > 0 else 0.0,
        pilot_models=tuple(sorted(pilot_models)),
        pilot_splits=tuple(sorted(pilot_splits)),
        pilot_targets=tuple(sorted(pilot_targets)),
        unexercised_by_reason=dict(reason_counter),
        unexercised_records=unexercised_records,
    )

    return CardinalityAuditResult(
        total_bank_prompts=total,
        is_valid_bank_cardinality=is_valid_bank_cardinality,
        model_counts=dict(model_counts),
        split_counts=dict(split_counts),
        task_counts=dict(task_counts),
        target_counts=dict(target_counts),
        variant_counts=dict(variant_counts),
        unexercised_in_pilot=unexercised_dicts,
        pilot_coverage=pilot_coverage,
        duplicate_prompt_ids=tuple(duplicate_pids),
    )


def _iter_bundle_inventory_attempts(bundle: V2AssetBundle) -> Iterator[dict[str, Any]]:
    """Discovers and streams attempt records across all inventory files in bundle."""
    found_paths = [
        record.absolute_path
        for relpath, record in bundle.files.items()
        if Path(relpath).name in MANDATORY_INVENTORY_FILES or relpath.endswith(".jsonl")
    ]
    if not found_paths:
        workloads = bundle.root / "workloads"
        found_paths = [
            workloads / name for name in MANDATORY_INVENTORY_FILES if (workloads / name).is_file()
        ]
    for path in sorted(set(found_paths)):
        yield from stream_inventory_records(path)


def _extract_run_model_map(campaign_source: Any | None) -> dict[str, str]:
    """Resolves a mapping of run_id -> model_id from a campaign dict, bundle, config path, or CampaignConfig."""
    if campaign_source is None:
        return {}
    if isinstance(campaign_source, V2AssetBundle):
        return _extract_run_model_map(campaign_source.campaign_raw)
    if isinstance(campaign_source, Mapping):
        run_models = campaign_source.get("run_models")
        if isinstance(run_models, Mapping):
            return {str(k): str(v) for k, v in run_models.items()}
        runs_seq = campaign_source.get("runs")
        if isinstance(runs_seq, Sequence):
            return {
                str(r["run_id"]): str(r["model_id"])
                for r in runs_seq
                if isinstance(r, Mapping) and "run_id" in r and "model_id" in r
            }
        if "cells" not in campaign_source:
            return {}
    try:
        from paper1.nvidia_contract import expand_runs, load_campaign
        from paper1.nvidia_workload import _campaign_from_json

        if isinstance(campaign_source, Mapping):
            camp = _campaign_from_json(dict(campaign_source))
        elif isinstance(campaign_source, (str, Path)):
            p = Path(campaign_source)
            if not p.is_file() or p.suffix == ".jsonl":
                return {}
            camp = load_campaign(p)
        else:
            camp = campaign_source
        return {str(r.run_id): str(r.model_id) for r in expand_runs(camp)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
        return {}


def _extract_campaign_completion_targets(campaign_source: Any | None) -> dict[str, Any]:
    """Resolves campaign completion targets and run counts from a bundle, campaign dict, or config path."""
    if campaign_source is None:
        return {}
    if isinstance(campaign_source, V2AssetBundle):
        return _extract_campaign_completion_targets(campaign_source.campaign_raw)
    try:
        from paper1.nvidia_contract import expand_runs, load_campaign
        from paper1.nvidia_workload import _campaign_from_json

        if isinstance(campaign_source, Mapping):
            if "cells" not in campaign_source:
                return {}
            camp = _campaign_from_json(dict(campaign_source))
        elif isinstance(campaign_source, (str, Path)):
            p = Path(campaign_source)
            if not p.is_file() or p.suffix == ".jsonl":
                return {}
            if p.suffix == ".json":
                camp = _campaign_from_json(json.loads(p.read_text(encoding="utf-8")))
            else:
                camp = load_campaign(p)
        else:
            camp = campaign_source
        runs = expand_runs(camp)
        sampling = getattr(camp, "sampling", None)
        if sampling is not None and hasattr(sampling, "ordinary_completion_target"):
            ordinary_target = int(sampling.ordinary_completion_target)
            tail_target = int(getattr(sampling, "tail_completion_target", ordinary_target))
        else:
            ordinary_target = min((int(r.completion_target) for r in runs), default=0)
            tail_target = max((int(r.completion_target) for r in runs), default=0)
        ordinary_runs_count = sum(1 for r in runs if int(r.completion_target) == ordinary_target)
        tail_runs_count = sum(1 for r in runs if int(r.completion_target) != ordinary_target)
        closed_loop_runs_count = sum(1 for r in runs if "POISSON" not in str(r.arrival_mode))
        open_loop_runs_count = sum(1 for r in runs if "POISSON" in str(r.arrival_mode))
        target_post_trim_completions = sum(int(r.completion_target) for r in runs)
        return {
            "campaign_id": str(camp.campaign_id),
            "total_runs": len(runs),
            "closed_loop_runs_count": closed_loop_runs_count,
            "open_loop_runs_count": open_loop_runs_count,
            "target_post_trim_completions": target_post_trim_completions,
            "ordinary_runs_count": ordinary_runs_count,
            "tail_runs_count": tail_runs_count,
            "ordinary_completion_target": ordinary_target,
            "tail_completion_target": tail_target,
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
        return {}


def audit_lineage(
    prompts: Sequence[dict[str, Any]],
    attempts: Iterable[dict[str, Any]] | Path | str | V2AssetBundle | None = None,
    campaign_config_path: Path | str | None = None,
    asset_bundle: V2AssetBundle | None = None,
    *,
    campaign: Any | None = None,
    run_ids_filter: set[str] | Sequence[str] | None = None,
    max_attempts: int | None = None,
) -> LineageAuditResult:
    """Verifies single resolution, identity agreement, uniqueness, and dual-cap envelopes."""
    attempts_iter: Iterator[dict[str, Any]]
    resolved_bundle: V2AssetBundle | None = asset_bundle

    if isinstance(attempts, V2AssetBundle):
        resolved_bundle = attempts
        attempts_iter = _iter_bundle_inventory_attempts(attempts)
    elif isinstance(attempts, (str, Path)) and (
        isinstance(campaign_config_path, V2AssetBundle) or asset_bundle is not None
    ):
        resolved_bundle = (
            campaign_config_path if isinstance(campaign_config_path, V2AssetBundle) else asset_bundle
        )
        assert resolved_bundle is not None
        attempts_iter = _iter_bundle_inventory_attempts(resolved_bundle)
    elif isinstance(attempts, (str, Path)) and Path(attempts).suffix == ".jsonl":
        attempts_iter = stream_inventory_records(attempts)
    elif attempts is not None and not isinstance(attempts, (str, Path)):
        attempts_iter = iter(attempts)
    elif asset_bundle is not None:
        attempts_iter = _iter_bundle_inventory_attempts(asset_bundle)
    elif isinstance(campaign_config_path, V2AssetBundle):
        resolved_bundle = campaign_config_path
        attempts_iter = _iter_bundle_inventory_attempts(campaign_config_path)
    else:
        attempts_iter = iter([])

    filter_set = set(run_ids_filter) if run_ids_filter is not None else None
    run_model_map: dict[str, str] = {}
    if resolved_bundle is not None:
        run_model_map.update(_extract_run_model_map(resolved_bundle))
    if isinstance(attempts, (str, Path)):
        run_model_map.update(_extract_run_model_map(attempts))
    if campaign_config_path is not None:
        run_model_map.update(_extract_run_model_map(campaign_config_path))
    explicit_map = _extract_run_model_map(campaign)
    run_model_map.update(explicit_map)
    explicit_campaign_supplied = campaign is not None and bool(explicit_map)

    bundle_campaign_meta: dict[str, Any] = {}
    if resolved_bundle is not None:
        bundle_campaign_meta = _extract_campaign_completion_targets(resolved_bundle)
    elif isinstance(attempts, (str, Path)):
        bundle_campaign_meta = _extract_campaign_completion_targets(attempts)

    bank_map = {str(p["prompt_id"]): p for p in prompts if p.get("prompt_id") is not None}

    unresolved_prompt_ids: list[str] = []
    identity_mismatches: list[dict[str, Any]] = []
    dual_cap_violations: list[dict[str, Any]] = []
    duplicate_request_ids: list[str] = []
    duplicate_attempt_coordinates: list[tuple[str, str, int]] = []

    seen_request_ids: set[str] = set()
    seen_coordinates: set[tuple[str, str, int]] = set()

    dual_cap_matches = 0
    dual_cap_envelopes = 0
    total_checked = 0
    measurement_attempts = 0
    warmup_attempts = 0
    closed_loop_measurement_slots = 0
    closed_loop_warmup_slots = 0
    open_loop_measurement_slots = 0
    open_loop_warmup_slots = 0
    closed_loop_runs: set[str] = set()
    open_loop_runs: set[str] = set()

    exercised_pids: set[str] = set()
    exercised_tokens: set[int] = set()
    exercised_models: set[str] = set()
    exercised_splits: set[str] = set()

    per_stream_stats: dict[tuple[str, str], dict[str, int]] = {}
    per_stream_pids: dict[tuple[str, str], set[str]] = {}

    for attempt in attempts_iter:
        run_id = str(attempt.get("run_id", ""))
        if filter_set is not None and run_id not in filter_set:
            continue
        if max_attempts is not None and total_checked >= max_attempts:
            break

        total_checked += 1
        phase = str(attempt.get("phase", ""))
        is_open_loop = (
            "POISSON" in str(attempt.get("arrival_mode", ""))
            or "unit_rate_exponential_increment" in attempt
        )
        if run_id:
            if is_open_loop:
                open_loop_runs.add(run_id)
            else:
                closed_loop_runs.add(run_id)
        if phase == "MEASUREMENT":
            measurement_attempts += 1
            if is_open_loop:
                open_loop_measurement_slots += 1
            else:
                closed_loop_measurement_slots += 1
        elif phase == "WARMUP":
            warmup_attempts += 1
            if is_open_loop:
                open_loop_warmup_slots += 1
            else:
                closed_loop_warmup_slots += 1
        attempt_index = int(attempt.get("attempt_index", 0))
        request_id = str(attempt.get("request_id", ""))

        stream_key = (run_id, phase)
        if stream_key not in per_stream_stats:
            per_stream_stats[stream_key] = {
                "total": 0, "resolved": 0, "identity_agreements": 0,
                "dual_cap_matches": 0, "dual_cap_envelopes": 0, "dual_cap_violations": 0,
            }
            per_stream_pids[stream_key] = set()
        stream = per_stream_stats[stream_key]
        stream["total"] += 1

        if request_id:
            if request_id in seen_request_ids:
                duplicate_request_ids.append(request_id)
            else:
                seen_request_ids.add(request_id)

        coord = (run_id, phase, attempt_index)
        if coord in seen_coordinates:
            duplicate_attempt_coordinates.append(coord)
        else:
            seen_coordinates.add(coord)

        pid = attempt.get("prompt_id")
        if not pid or str(pid) not in bank_map:
            unresolved_prompt_ids.append(str(pid) if pid is not None else "")
            continue

        pid_str = str(pid)
        stream["resolved"] += 1
        per_stream_pids[stream_key].add(pid_str)
        exercised_pids.add(pid_str)
        bank_p = bank_map[pid_str]
        if bank_p.get("expected_input_tokens") is not None:
            exercised_tokens.add(int(bank_p["expected_input_tokens"]))
        if bank_p.get("model_id") is not None:
            exercised_models.add(str(bank_p["model_id"]))
        if bank_p.get("split") is not None:
            exercised_splits.add(str(bank_p["split"]))

        attempt_model = attempt.get("model_id")
        if attempt_model is None:
            if run_id in run_model_map:
                attempt_model = run_model_map[run_id]
            elif "main7b" in run_id:
                attempt_model = "main7b"
            elif "external3b" in run_id:
                attempt_model = "external3b"
        bank_model = bank_p.get("model_id")
        model_ok = (
            False
            if (explicit_campaign_supplied and attempt_model is None)
            else (
                attempt_model is None
                or bank_model is None
                or str(attempt_model) == str(bank_model)
            )
        )

        attempt_split, bank_split = attempt.get("split"), bank_p.get("split")
        split_ok = attempt_split is not None and str(attempt_split) == str(bank_split)

        attempt_task, bank_task = attempt.get("task_class"), bank_p.get("task_class")
        task_ok = attempt_task is not None and str(attempt_task) == str(bank_task)

        attempt_tokens, bank_tokens = attempt.get("input_tokens"), bank_p.get("expected_input_tokens")
        tokens_ok = attempt_tokens is not None and int(attempt_tokens) == int(bank_tokens)

        attempt_variant, bank_variant = attempt.get("variant_id"), bank_p.get("variant_id")
        variant_ok = (
            attempt_variant is None
            or bank_variant is None
            or str(attempt_variant) == str(bank_variant)
        )

        checks = (
            ("model_id", attempt_model, bank_model, model_ok),
            ("split", attempt_split, bank_split, split_ok),
            ("task_class", attempt_task, bank_task, task_ok),
            ("input_tokens", attempt_tokens, bank_tokens, tokens_ok),
            ("variant_id", attempt_variant, bank_variant, variant_ok),
        )
        for field_name, a_val, b_val, is_ok in checks:
            if not is_ok:
                identity_mismatches.append({
                    "request_id": request_id,
                    "prompt_id": pid_str,
                    "field": field_name,
                    "attempt_value": a_val,
                    "bank_value": b_val,
                })
        if all(is_ok for _, _, _, is_ok in checks):
            stream["identity_agreements"] += 1

        attempt_cap, bank_cap = attempt.get("output_tokens_max"), bank_p.get("output_tokens_max")
        if attempt_cap is not None and bank_cap is not None:
            a_cap, b_cap = int(attempt_cap), int(bank_cap)
            if a_cap > b_cap:
                dual_cap_violations.append({
                    "request_id": request_id,
                    "prompt_id": pid_str,
                    "attempt_output_tokens_max": a_cap,
                    "bank_output_tokens_max": b_cap,
                })
                stream["dual_cap_violations"] += 1
            elif a_cap == b_cap:
                dual_cap_matches += 1
                stream["dual_cap_matches"] += 1
            else:
                dual_cap_envelopes += 1
                stream["dual_cap_envelopes"] += 1

    summaries = [
        AttemptLineageSummaryRecord(
            run_id=r_id,
            phase=ph,
            total_attempts=stats["total"],
            resolved_attempts=stats["resolved"],
            identity_agreements=stats["identity_agreements"],
            dual_cap_matches=stats["dual_cap_matches"],
            dual_cap_envelopes=stats["dual_cap_envelopes"],
            dual_cap_violations=stats["dual_cap_violations"],
            is_valid=(
                stats["resolved"] == stats["total"]
                and stats["identity_agreements"] == stats["total"]
                and stats["dual_cap_violations"] == 0
            ),
            unique_prompts_exercised=len(per_stream_pids[(r_id, ph)]),
        )
        for (r_id, ph), stats in sorted(per_stream_stats.items())
    ]

    is_lineage_valid = not (
        unresolved_prompt_ids
        or identity_mismatches
        or dual_cap_violations
        or duplicate_request_ids
        or duplicate_attempt_coordinates
    )

    return LineageAuditResult(
        total_attempts_checked=total_checked,
        unresolved_prompt_ids=unresolved_prompt_ids,
        identity_mismatches=identity_mismatches,
        dual_cap_violations=dual_cap_violations,
        duplicate_request_ids=duplicate_request_ids,
        is_lineage_valid=is_lineage_valid,
        duplicate_attempt_coordinates=duplicate_attempt_coordinates,
        dual_cap_matches=dual_cap_matches,
        dual_cap_envelopes=dual_cap_envelopes,
        summaries=summaries,
        unique_prompts_exercised=len(exercised_pids),
        measurement_attempts=measurement_attempts,
        warmup_attempts=warmup_attempts,
        exercised_prompt_ids=tuple(sorted(exercised_pids)),
        exercised_input_tokens=tuple(sorted(exercised_tokens)),
        exercised_models=tuple(sorted(exercised_models)),
        exercised_splits=tuple(sorted(exercised_splits)),
        planned_attempt_slots=total_checked,
        measurement_attempt_budget=measurement_attempts,
        warmup_attempt_ceiling=warmup_attempts,
        closed_loop_attempt_slots=closed_loop_measurement_slots + closed_loop_warmup_slots,
        open_loop_unit_rate_skeleton_slots=open_loop_measurement_slots + open_loop_warmup_slots,
        closed_loop_measurement_slots=closed_loop_measurement_slots,
        closed_loop_warmup_slots=closed_loop_warmup_slots,
        open_loop_measurement_slots=open_loop_measurement_slots,
        open_loop_warmup_slots=open_loop_warmup_slots,
        observed_executed_requests=0,
        campaign_id=str(bundle_campaign_meta.get("campaign_id", "")),
        total_runs=int(
            bundle_campaign_meta.get("total_runs", len(closed_loop_runs | open_loop_runs))
        ),
        closed_loop_runs_count=int(
            bundle_campaign_meta.get("closed_loop_runs_count", len(closed_loop_runs))
        ),
        open_loop_runs_count=int(
            bundle_campaign_meta.get("open_loop_runs_count", len(open_loop_runs))
        ),
        target_post_trim_completions=int(
            bundle_campaign_meta.get("target_post_trim_completions", 0)
        ),
        ordinary_runs_count=int(bundle_campaign_meta.get("ordinary_runs_count", 0)),
        tail_runs_count=int(bundle_campaign_meta.get("tail_runs_count", 0)),
        ordinary_completion_target=int(
            bundle_campaign_meta.get("ordinary_completion_target", 0)
        ),
        tail_completion_target=int(bundle_campaign_meta.get("tail_completion_target", 0)),
    )


def audit_pilot_lineage(
    prompts: Sequence[dict[str, Any]],
    campaign_config_path: Path | str,
    asset_bundle: V2AssetBundle,
) -> LineageAuditResult:
    """Convenience runner for retained bundle inventory attempt lineage verification."""
    return audit_lineage(
        prompts=prompts,
        campaign_config_path=campaign_config_path,
        asset_bundle=asset_bundle,
    )


def audit_campaign_schedule_lineage(
    prompts: Sequence[dict[str, Any]],
    campaign_config_path: Path | str,
) -> CampaignScheduleAuditResult:
    """Deterministically expands a campaign configuration and audits its scheduled attempts against the prompt bank."""
    from paper1.nvidia_contract import expand_runs, load_campaign
    from paper1.nvidia_workload import _iter_attempt_rows, _validate_prompt_rows

    cfg_path = Path(campaign_config_path)
    try:
        campaign = load_campaign(cfg_path)
        runs = expand_runs(campaign)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError) as exc:
        failed_lineage = LineageAuditResult(
            total_attempts_checked=0,
            unresolved_prompt_ids=[],
            identity_mismatches=[{"error": f"campaign config load/expand failed ({cfg_path.name}): {exc}"}],
            dual_cap_violations=[],
            duplicate_request_ids=[],
            is_lineage_valid=False,
        )
        return CampaignScheduleAuditResult(
            campaign_id=cfg_path.stem,
            schema_version="INVALID",
            total_runs=0,
            total_streams=0,
            measurement_attempts=0,
            warmup_attempts=0,
            total_attempts=0,
            exercised_prompts_count=0,
            exercised_measurement_prompts_count=0,
            exercised_warmup_prompts_count=0,
            exercised_models=(),
            exercised_splits=(),
            exercised_input_tokens=(),
            exercised_length_pairs=(),
            lineage=failed_lineage,
        )

    sampling = getattr(campaign, "sampling", None)
    if sampling is not None and hasattr(sampling, "ordinary_completion_target"):
        ordinary_target = int(sampling.ordinary_completion_target)
        tail_target = int(getattr(sampling, "tail_completion_target", ordinary_target))
    else:
        ordinary_target = min((int(r.completion_target) for r in runs), default=0)
        tail_target = max((int(r.completion_target) for r in runs), default=0)
    ordinary_runs_count = sum(1 for r in runs if int(r.completion_target) == ordinary_target)
    tail_runs_count = sum(1 for r in runs if int(r.completion_target) != ordinary_target)
    closed_loop_runs_count = sum(1 for r in runs if "POISSON" not in str(r.arrival_mode))
    open_loop_runs_count = sum(1 for r in runs if "POISSON" in str(r.arrival_mode))
    target_post_trim_completions = sum(int(r.completion_target) for r in runs)

    meas_pids: set[str] = set()
    warm_pids: set[str] = set()
    length_pairs: set[tuple[int, int]] = set()
    all_attempts: list[dict[str, Any]] = []

    try:
        if len(prompts) == EXPECTED_BANK_TOTAL:
            if {str(r.model_id) for r in runs} == EXPECTED_MODELS:
                _validate_prompt_rows(list(prompts), campaign)
            else:
                v2_main_sibling = cfg_path.parent / "nvidia-campaign-v2-main.toml"
                v2_main_repo = Path(__file__).resolve().parents[2] / "configs" / "nvidia-campaign-v2-main.toml"
                if v2_main_sibling.is_file():
                    _validate_prompt_rows(list(prompts), load_campaign(v2_main_sibling))
                elif v2_main_repo.is_file():
                    _validate_prompt_rows(list(prompts), load_campaign(v2_main_repo))
        for open_loop in (False, True):
            for row in _iter_attempt_rows(runs, prompts, phase="WARMUP", open_loop=open_loop):
                warm_pids.add(str(row["prompt_id"]))
                length_pairs.add((int(row["input_tokens"]), int(row["output_tokens_max"])))
                all_attempts.append(row)
            for row in _iter_attempt_rows(runs, prompts, phase="MEASUREMENT", open_loop=open_loop):
                meas_pids.add(str(row["prompt_id"]))
                length_pairs.add((int(row["input_tokens"]), int(row["output_tokens_max"])))
                all_attempts.append(row)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError) as exc:
        failed_lineage = LineageAuditResult(
            total_attempts_checked=0,
            unresolved_prompt_ids=[],
            identity_mismatches=[{"error": str(exc)}],
            dual_cap_violations=[],
            duplicate_request_ids=[],
            is_lineage_valid=False,
        )
        return CampaignScheduleAuditResult(
            campaign_id=campaign.campaign_id,
            schema_version=campaign.schema_version,
            total_runs=len(runs),
            total_streams=0,
            measurement_attempts=0,
            warmup_attempts=0,
            total_attempts=0,
            exercised_prompts_count=0,
            exercised_measurement_prompts_count=0,
            exercised_warmup_prompts_count=0,
            exercised_models=(),
            exercised_splits=(),
            exercised_input_tokens=(),
            exercised_length_pairs=(),
            lineage=failed_lineage,
            target_post_trim_completions=target_post_trim_completions,
            ordinary_runs_count=ordinary_runs_count,
            tail_runs_count=tail_runs_count,
            ordinary_completion_target=ordinary_target,
            tail_completion_target=tail_target,
            closed_loop_runs_count=closed_loop_runs_count,
            open_loop_runs_count=open_loop_runs_count,
        )

    run_models = {str(r.run_id): str(r.model_id) for r in runs}
    lineage = audit_lineage(prompts, all_attempts, campaign={"run_models": run_models})

    return CampaignScheduleAuditResult(
        campaign_id=campaign.campaign_id,
        schema_version=campaign.schema_version,
        total_runs=len(runs),
        total_streams=len(lineage.summaries),
        measurement_attempts=lineage.measurement_attempts,
        warmup_attempts=lineage.warmup_attempts,
        total_attempts=lineage.total_attempts_checked,
        exercised_prompts_count=lineage.unique_prompts_exercised,
        exercised_measurement_prompts_count=len(meas_pids),
        exercised_warmup_prompts_count=len(warm_pids),
        exercised_models=lineage.exercised_models,
        exercised_splits=lineage.exercised_splits,
        exercised_input_tokens=lineage.exercised_input_tokens,
        exercised_length_pairs=tuple(sorted(length_pairs)),
        lineage=lineage,
        planned_attempt_slots=lineage.planned_attempt_slots,
        measurement_attempt_budget=lineage.measurement_attempt_budget,
        warmup_attempt_ceiling=lineage.warmup_attempt_ceiling,
        target_post_trim_completions=target_post_trim_completions,
        ordinary_runs_count=ordinary_runs_count,
        tail_runs_count=tail_runs_count,
        ordinary_completion_target=ordinary_target,
        tail_completion_target=tail_target,
        closed_loop_runs_count=closed_loop_runs_count,
        open_loop_runs_count=open_loop_runs_count,
        closed_loop_attempt_slots=lineage.closed_loop_attempt_slots,
        open_loop_unit_rate_skeleton_slots=lineage.open_loop_unit_rate_skeleton_slots,
        closed_loop_measurement_slots=lineage.closed_loop_measurement_slots,
        closed_loop_warmup_slots=lineage.closed_loop_warmup_slots,
        open_loop_measurement_slots=lineage.open_loop_measurement_slots,
        open_loop_warmup_slots=lineage.open_loop_warmup_slots,
        observed_executed_requests=0,
    )
