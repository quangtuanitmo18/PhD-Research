from __future__ import annotations

import copy
import hashlib
import itertools
import json
import math
import os
import random
import statistics
import sys
import uuid
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Self

from analysis.main.length_model import (
    ANALYSIS_CONTRACT_V2,
    AnalysisContract,
    FinalSplitLeakageError,
    LengthModel,
    SplitIsolationError,
    contract_is_v4,
    default_task_class,
    fit_length,
    hazard_feature_count,
    normalize_task_class,
    pmf,
    require_split,
    require_v4_contract,
    v4_contract,
)
from analysis.main.probability_scores import (
    B4_METHOD,
    CRPS_IMPLEMENTATION_VERSION,
    CRPS_IMPLEMENTATION_VERSION_B4,
    CRPS_IMPLEMENTATIONS,
    CRPS_IMPLEMENTATIONS_RETIRED,
    CRPS_POLICY_SCHEMA_VERSION,
    CRPS_ROUTINE_B4,
    CRPS_ROUTINE_CURRENT,
    CRPS_ROUTINE_FALLBACK,
    CRPS_ROUTINE_ORACLE,
    CrpsNumericalError,
    CrpsPolicy,
    CrpsResult,
    DistributionSpec,
    UnsupportedTailContractError,
    crps_distribution,
    crps_from_cdf,
    crps_mixture,
    crps_mixture_dispatch,
    crps_mixture_many,
    crps_parallel_enabled,
    crps_subsample_block,
    crps_subsample_request_ids,
    distribution_cdf,
    regularized_gamma_pq,
    unknown_crps_implementation_message,
)
from analysis.main.uncertainty import UncertaintyPolicy

try:
    from paper1.storage import _rename_no_replace
except ImportError:  # pragma: no cover
    from src.paper1.nvidia_release import _rename_no_replace

if TYPE_CHECKING:
    from collections.abc import Sequence

FROZEN_MANIFEST_SCHEMA_V1 = "paper1-frozen-model-manifest-v1"
FROZEN_MANIFEST_SCHEMA_V2 = "paper1-frozen-model-manifest-v2"
MODEL_FREEZE_RECEIPT_SCHEMA_V1 = "paper1-model-freeze-receipt-v1"
# sample-size record 2026-12-04 §6D.2 a: v2 = v1 keys + sealed_final_inventory_sha256.
MODEL_FREEZE_RECEIPT_SCHEMA_V2 = "paper1-model-freeze-receipt-v2"
S0_ELIGIBILITY_SCHEMA = "paper1-s0-eligibility-v1"
S0_POLICY_SCHEMA_VERSION = "paper1-s0-policy-v1"
QUEUE_POLICY_SCHEMA_VERSION = "paper1-queue-policy-v1"

REQUIRED_ANALYSIS_SOURCE_FILES: tuple[str, ...] = (
    "analysis/main/length_model.py",
    "analysis/main/service_model.py",
    "analysis/main/probability_scores.py",
    "analysis/main/queue_models.py",
    "analysis/main/evaluate.py",
    "analysis/main/uncertainty.py",
    # Reviewer ruling 2026-12-07 C.4 (audit §6 C6.3): the S7 and M8 FINAL blocks and the modules
    # they read are part of the analysis code (sample-size record §5 S7, §6D.9; DR-4 §4 M8).
    "analysis/preregistered/s7_capacity_sensitivity.py",
    "analysis/preregistered/diagnostics_v4.py",
    "analysis/preregistered/measurement_checks_v4.py",
    "analysis/preregistered/measurement_report_v4.py",
    "analysis/main/service_rate.py",
    # Plan D Task 7 (reviewer ruling 2026-12-08 Q7/Q26, second ruling Q27): the whole v4 chain, i.e. the
    # static import closure of the v4 fit/freeze/G5/FINAL path (pipeline_v4, evaluation_v4, the adapter).
    # tests/analysis/test_service_models.py::test_every_module_the_v4_chain_imports_is_in_the_source_inventory
    "analysis/main/evaluation_v4.py",
    "analysis/main/pipeline_v4.py",
    "analysis/adapter/common.py",
    "analysis/adapter/final_bundles.py",
    "analysis/adapter/model_rows.py",
    "analysis/adapter/schedule.py",
    "analysis/adapter/selection_bundles.py",
    "analysis/preregistered/campaign_rows.py",
    "analysis/preregistered/raw_bundle_fields_v4.py",
    "analysis/preregistered/sample_size_open_loop.py",
    "analysis/preregistered/sealed_final.py",
    "analysis/preregistered/wp5_contract.py",
    # Plan D Task 8 step 0 (controller ruling on Task 7's open choice, Category A; reviewer ruling
    # 2026-12-08 Q7/Q26, second ruling Q27): modules whose outputs feed the freeze as inputs.
    # tests/analysis/test_source_inventory_v4.py::test_every_module_the_v4_chain_imports_is_in_the_source_inventory
    "analysis/preregistered/wp5_gates.py",
    "analysis/preregistered/coverage_gates_v4.py",
    "analysis/preregistered/h1b_scv1.py",
    # Reviewer ruling 2026-12-09 Q42/Q43 (Q42 option (b)): the paper1 modules whose return values or constants
    # enter a number, conclusion, row filter or hash of the v4 analysis output (COVERED); the exempt and
    # transitive-only modules and their reasons are in
    # docs/plans/2026-12-09-paper1-analysis-source-inventory-paper1-table-plan.md and
    # tests/analysis/test_source_inventory_paper1_v4.py.
    "src/paper1/nvidia_contract.py",
    "src/paper1/nvidia_calibration.py",
    "src/paper1/storage.py",
    "src/paper1/nvidia_replacement.py",
    "src/paper1/nvidia_campaign.py",
    "src/paper1/nvidia_raw_evidence.py",
    "src/paper1/nvidia_runtime.py",
    "src/paper1/vllm_admission.py",
    "src/paper1/nvidia_evidence.py",
    # Reviewer ruling 2026-12-11 (round 10 Q47 (5); round 13 Gap 1/6B report): the wp5-attest gate files feed the
    # WP5 decision; the TRAIN-only report calls length_checks and nvidia_evidence.count_raw_itl_anomalies; telemetry's
    # parse_vllm_metrics classifies the G1 (d) rows (TRANSITIVE_ONLY -> COVERED,
    # docs/plans/2026-12-09-paper1-analysis-source-inventory-paper1-table-plan.md).
    "analysis/preregistered/wp5_attest.py",
    "analysis/preregistered/train_only_report_v4.py",
    "analysis/preregistered/length_checks.py",
    "src/paper1/telemetry.py",
)
DEPENDENCY_LOCK_RELPATH = "uv.lock"

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


class FutureFeatureLeakageError(RuntimeError):
    """Raised when forbidden future/outcome features (e.g., wait_s, total_s) are requested."""


class ManifestIntegrityError(RuntimeError):
    """Raised when frozen model manifest or freeze receipt verification fails."""


_FORBIDDEN_FEATURES = frozenset(
    {"wait_s", "w", "total_s", "t", "future_c", "future_q", "heldout_label"}
)
_COMPLEXITY_RANK = {
    "empirical": 0,
    "token_linear": 1,
    "lognormal": 2,
    "gamma": 2,
    "weibull": 2,
    "lognormal_q": 3,
    "gamma_q": 3,
    "weibull_q": 3,
    # v4 (DR-2 R4.4): candidates with the ln rho_nom column rank above their base.
    "lognormal_rho": 3,
    "gamma_rho": 3,
    "weibull_rho": 3,
    "lognormal_rho_q": 4,
    "gamma_rho_q": 4,
    "weibull_rho_q": 4,
}
# ln rho_nom is clamped to the OPEN-DEV (TRAIN) range of nominal loads of the model at fit and at
# prediction time (spec v4 S5). Per model since record 1 §5b (reviewer ruling 2026-12-08 Q13,
# option A): TRAIN contains 0.20 for both models. The interval is taken at fit time from the TRAIN
# rows' model_id and stored on the ServiceModel; freeze checks it against the train_rho rows.
RHO_NOM_CLAMP_BY_MODEL: Mapping[str, tuple[float, float]] = MappingProxyType(
    {"main7b": (0.20, 0.92), "external3b": (0.20, 0.85)}
)


def family_parts(family: str) -> tuple[str, bool, bool]:
    """Split a family name into (base family, uses ln rho_nom, uses ln(1+Q_adm))."""
    uses_q = family.endswith("_q")
    stem = family.removesuffix("_q")
    uses_rho = stem.endswith("_rho")
    return stem.removesuffix("_rho"), uses_rho, uses_q


def base_family_of(family: str) -> str:
    return family_parts(family)[0]


def log_rho_nom(value: object, clamp: tuple[float, float] | None) -> float:
    """ln of the planned nominal load, clamped to the model's interval; refuses a missing value
    and a missing interval (no silent default, reviewer ruling 2026-12-08 Q13)."""
    if clamp is None:
        raise ValueError("a *_rho service kernel needs its stored rho_nom clamp interval; none is set")
    is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    rho = float(value) if is_number else math.nan
    if not math.isfinite(rho) or rho <= 0.0:
        raise ValueError(
            "a *_rho service family needs the planned rho_target of the row as a positive finite "
            f"number, got {value!r}"
        )
    return math.log(min(clamp[1], max(clamp[0], rho)))


# Reviewer ruling 2026-12-08 (third) Q31, clamp check (F7): a *_rho kernel whose fit rows' rho_nom
# [min, max] is not the signed interval of the model is excluded with a reason, not a crash.
EXCLUDED_RHO_NOM_RANGE = "EXCLUDED_RHO_NOM_RANGE"


def rho_nom_range_exclusion(rows: Sequence[Mapping[str, Any]], model_id: str) -> tuple[str | None, dict[str, Any]]:
    """(reason or None, check record): the [min, max] of the rows' positive finite rho_target against the
    signed interval of ``model_id`` (record 1 §5b). The reason is None when they are equal, i.e. when
    the freeze-time check of ``freeze_models`` would accept the kernel's stored clamp."""
    signed = RHO_NOM_CLAMP_BY_MODEL[model_id]
    loads = [float(r["rho_target"]) for r in rows
             if isinstance(r.get("rho_target"), (int, float)) and not isinstance(r.get("rho_target"), bool)
             and math.isfinite(r["rho_target"]) and r["rho_target"] > 0]
    observed = (min(loads), max(loads)) if loads else None
    check: dict[str, Any] = {"model_id": model_id, "signed": list(signed),
                             "observed": None if observed is None else list(observed)}
    if observed == signed:
        return None, check
    reason = (f"*_rho kernel excluded: the rho_nom range {observed} of its fit rows is not the signed interval "
              f"{signed} of {model_id} (record 1 of 2026-12-07 §5b; reviewer ruling 2026-12-08 Q31)")
    return reason, check


def rho_nom_clamp_for_rows(rows: Sequence[Mapping[str, Any]]) -> tuple[float, float]:
    """The signed clamp interval of the single model the rows belong to (record 1 §5b).

    Refuses rows without a model_id, rows of more than one model and an unknown model."""
    ids = {r.get("model_id") for r in rows}
    if len(ids) != 1:
        raise ValueError(
            f"a *_rho service kernel is fitted on the rows of one model; got model_id values {sorted(map(repr, ids))}"
        )
    (model_id,) = ids
    if not isinstance(model_id, str) or model_id not in RHO_NOM_CLAMP_BY_MODEL:
        raise ValueError(
            f"no signed rho_nom clamp interval for model_id {model_id!r} "
            f"(known: {sorted(RHO_NOM_CLAMP_BY_MODEL)})"
        )
    return RHO_NOM_CLAMP_BY_MODEL[model_id]
_TASK_CLASS_ALIASES = {
    "short_qa": "SYNTHETIC_RETRIEVAL",
    "summarization": "BOUNDED_SUMMARIZATION",
    "continuation": "TEXT_CONTINUATION",
}
_VALID_GENERATION_MODES = ("FIXED_LENGTH", "NATURAL_EOS")
_HEX64_CHARS = frozenset("0123456789abcdef")
_DEFAULT_CONTRACT = AnalysisContract()
_DEFAULT_CRPS_POLICY = CrpsPolicy()


@dataclass(frozen=True, slots=True)
class ServiceModel:
    family: str
    weights_fixed: tuple[float, ...]
    weights_natural: tuple[float, ...]
    dispersion: float
    empirical_samples: tuple[float, ...]
    uses_q_adm: bool
    task_classes: tuple[str, ...]
    contract: AnalysisContract
    # (lower, upper) rho_nom clamp of a *_rho kernel, taken at fit time from the signed per-model
    # values (record 1 §5b, reviewer ruling 2026-12-08 Q13); None for every other family.
    rho_nom_clamp: tuple[float, float] | None = None


class ServiceMoments(tuple[float, float]):
    """Exact (E[S], E[S^2]) tuple with convenience properties .mean_s, .second_moment_s2, .variance_s2, .scv."""

    __slots__ = ()

    def __new__(
        cls,
        mean_s: float,
        second_moment_s2: float,
        variance_s2: float | None = None,
        scv: float | None = None,
    ) -> Self:
        _ = (variance_s2, scv)
        return super().__new__(cls, (float(mean_s), float(second_moment_s2)))

    @property
    def mean_s(self) -> float:
        return self[0]

    @property
    def second_moment_s2(self) -> float:
        return self[1]

    @property
    def variance_s2(self) -> float:
        return max(0.0, self[1] - (self[0] * self[0]))

    @property
    def scv(self) -> float:
        return self.variance_s2 / (self[0] * self[0])


@dataclass(frozen=True, slots=True)
class S0Policy:
    schema_version: str = S0_POLICY_SCHEMA_VERSION
    min_rows: int = 200
    min_rows_per_mode: int | None = None
    min_rows_per_generation_mode: int | None = None
    allowed_stages: tuple[str, ...] = ("E1", "SEQUENTIAL")
    require_sequential_arrival_mode: bool = True
    require_isolated_state: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.schema_version, str) or self.schema_version != S0_POLICY_SCHEMA_VERSION:
            raise ValueError(f"unsupported S0Policy schema_version: {self.schema_version!r}")
        eff_min = (
            self.min_rows_per_mode
            if self.min_rows_per_mode is not None
            else (
                self.min_rows_per_generation_mode
                if self.min_rows_per_generation_mode is not None
                else self.min_rows
            )
        )
        if isinstance(eff_min, bool) or not isinstance(eff_min, int) or eff_min < 1:
            raise ValueError("min_rows_per_mode must be a positive integer")
        object.__setattr__(self, "min_rows", int(eff_min))
        object.__setattr__(self, "min_rows_per_mode", int(eff_min))
        object.__setattr__(self, "min_rows_per_generation_mode", int(eff_min))
        if not self.allowed_stages or not all(
            isinstance(st, str) and st for st in self.allowed_stages
        ):
            raise ValueError("allowed_stages must be a non-empty tuple of strings")
        object.__setattr__(self, "allowed_stages", tuple(str(st) for st in self.allowed_stages))
        if not isinstance(self.require_sequential_arrival_mode, bool):
            raise ValueError("require_sequential_arrival_mode must be a bool")  # noqa: TRY004
        if not isinstance(self.require_isolated_state, bool):
            raise ValueError("require_isolated_state must be a bool")  # noqa: TRY004

    def to_payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "min_rows_per_mode": int(self.min_rows_per_mode),  # type: ignore[arg-type]
            "min_rows": int(self.min_rows),
            "allowed_stages": list(self.allowed_stages),
            "require_sequential_arrival_mode": bool(self.require_sequential_arrival_mode),
            "require_isolated_state": bool(self.require_isolated_state),
        }

    @classmethod
    def from_payload(cls, payload: Mapping[str, object]) -> S0Policy:
        if not isinstance(payload, Mapping):
            raise ValueError("S0Policy payload must be a mapping")  # noqa: TRY004
        allowed_keys = {
            "schema_version",
            "min_rows_per_mode",
            "min_rows_per_generation_mode",
            "min_rows",
            "allowed_stages",
            "require_sequential_arrival_mode",
            "require_isolated_state",
        }
        required_keys = {
            "schema_version",
            "require_sequential_arrival_mode",
            "require_isolated_state",
        }
        if not required_keys.issubset(set(payload.keys())) or not set(payload.keys()).issubset(
            allowed_keys
        ):
            raise ValueError(f"S0Policy keys mismatch: {sorted(payload.keys())}")
        min_val = payload.get(
            "min_rows_per_mode",
            payload.get("min_rows_per_generation_mode", payload.get("min_rows")),
        )
        stages_raw = payload.get("allowed_stages", ["E1", "SEQUENTIAL"])
        if not isinstance(stages_raw, (list, tuple)):
            raise ValueError("S0Policy.allowed_stages must be a list")  # noqa: TRY004
        return cls(
            schema_version=str(payload["schema_version"]),
            min_rows=min_val,  # type: ignore[arg-type]
            allowed_stages=tuple(str(s) for s in stages_raw),
            require_sequential_arrival_mode=payload["require_sequential_arrival_mode"],  # type: ignore[arg-type]
            require_isolated_state=payload["require_isolated_state"],  # type: ignore[arg-type]
        )


@dataclass(frozen=True, slots=True)
class S0Eligibility:
    status: str  # "ELIGIBLE" | "UNSUPPORTED"
    eligible_rows: tuple[dict[str, Any], ...]
    eligible_counts_by_mode: Mapping[str, int]
    support_marks: tuple[tuple[str, int, int], ...]
    source_run_ids: tuple[str, ...]
    policy: S0Policy
    reason: str | None = None

    @property
    def supported(self) -> bool:
        return self.status in ("ELIGIBLE", "FROZEN_S0")

    @property
    def eligible_row_count(self) -> int:
        return len(self.eligible_rows)

    @property
    def eligible_run_ids(self) -> tuple[str, ...]:
        return self.source_run_ids

    @property
    def supported_keys(self) -> tuple[tuple[str, int, int], ...]:
        return self.support_marks

    def __iter__(self):
        """Allow either `elig = select_s0_training_rows(...)` or `rows, elig = select_s0_training_rows(...)`."""
        yield self.eligible_rows
        yield self


@dataclass(frozen=True, slots=True)
class S0FitResult:
    status: str  # "FROZEN_S0" | "UNSUPPORTED"
    s0_model: ServiceModel | None
    model_sha256: str | None
    training_inventory_sha256: str | None
    eligibility: S0Eligibility
    reason: str | None = None
    length_model: LengthModel | None = None
    base_family: str | None = None
    policy: S0Policy | None = None
    s0_family_rule: str = "winning_family_strip_q_suffix"

    @property
    def service_model(self) -> ServiceModel | None:
        return self.s0_model

    @property
    def s0_model_sha256(self) -> str | None:
        return self.model_sha256

    @property
    def training_rows_sha256(self) -> str | None:
        return self.training_inventory_sha256


@dataclass(frozen=True, slots=True)
class QueuePolicy:
    schema_version: str = QUEUE_POLICY_SCHEMA_VERSION
    arrival_source: str = "FROZEN_CONCRETE_SCHEDULE"
    initial_condition: str = "FINITE_WINDOW_EMPTY_START"
    tie_rule: str = "PLANNED_OFFSET_THEN_REQUEST_ID"
    event_order: str = "DEPARTURES_ARRIVALS_JOINT_ADMISSIONS"
    mc_replications: int = 200
    base_seed: int = 20261013
    seed_derivation: str = "SHA256(base_seed|run_id|model_id|queue_model|replication)[:16]"
    final_schedule_sha256_by_run: Mapping[str, str] = field(default_factory=dict)
    q0_applicable_arrival_modes: tuple[str, ...] = ("POISSON_RHO",)
    q1_state_contract: Mapping[str, object] = field(
        default_factory=lambda: {"status": "UNSUPPORTED"}
    )
    interpreter: str = field(default_factory=lambda: sys.version)
    warmup_min_completions: int = 0
    arrival_time_source_policy: str | None = None
    initial_condition_policy: str | None = None
    warmup_min_s: float = 0.0

    def __post_init__(self) -> None:
        if (
            not isinstance(self.schema_version, str)
            or self.schema_version != QUEUE_POLICY_SCHEMA_VERSION
        ):
            raise ValueError(f"unsupported QueuePolicy schema_version: {self.schema_version!r}")
        eff_arr = (
            self.arrival_time_source_policy
            if self.arrival_time_source_policy is not None
            else self.arrival_source
        )
        if eff_arr not in ("FROZEN_CONCRETE_SCHEDULE", "DIAGNOSTIC_REPLAY"):
            raise ValueError(f"invalid arrival_source: {eff_arr!r}")
        object.__setattr__(self, "arrival_source", str(eff_arr))
        object.__setattr__(self, "arrival_time_source_policy", str(eff_arr))

        eff_init = (
            self.initial_condition_policy
            if self.initial_condition_policy is not None
            else self.initial_condition
        )
        if eff_init not in ("FINITE_WINDOW_EMPTY_START", "FROZEN_WARMUP_PREFIX_MIN"):
            raise ValueError(f"invalid initial_condition: {eff_init!r}")
        # Gap 8B, option 8B-1 (decision record 2026-11-11 §4.3): the warm-up prefix condition is
        # diagnostic-only. Campaign-valid scenarios start from the drained empty state.
        if eff_init == "FROZEN_WARMUP_PREFIX_MIN" and eff_arr == "FROZEN_CONCRETE_SCHEDULE":
            raise ValueError(
                "initial_condition='FROZEN_WARMUP_PREFIX_MIN' is diagnostic-only and requires "
                "arrival_source='DIAGNOSTIC_REPLAY'; campaign-valid scenarios use "
                "'FINITE_WINDOW_EMPTY_START' (Gap 8B, option 8B-1)"
            )
        object.__setattr__(self, "initial_condition", str(eff_init))
        object.__setattr__(self, "initial_condition_policy", str(eff_init))

        if self.tie_rule != "PLANNED_OFFSET_THEN_REQUEST_ID":
            raise ValueError(f"invalid tie_rule: {self.tie_rule!r}")
        if self.event_order != "DEPARTURES_ARRIVALS_JOINT_ADMISSIONS":
            raise ValueError(f"invalid event_order: {self.event_order!r}")
        if (
            self.seed_derivation
            != "SHA256(base_seed|run_id|model_id|queue_model|replication)[:16]"
        ):
            raise ValueError(f"invalid seed_derivation: {self.seed_derivation!r}")
        if (
            isinstance(self.mc_replications, bool)
            or not isinstance(self.mc_replications, int)
            or self.mc_replications < 1
        ):
            raise ValueError("mc_replications must be a positive integer")
        if (
            isinstance(self.base_seed, bool)
            or not isinstance(self.base_seed, int)
            or self.base_seed < 0
        ):
            raise ValueError("base_seed must be a non-negative integer")
        if (
            isinstance(self.warmup_min_completions, bool)
            or not isinstance(self.warmup_min_completions, int)
            or self.warmup_min_completions < 0
        ):
            raise ValueError("warmup_min_completions must be a non-negative integer")
        if (
            isinstance(self.warmup_min_s, bool)
            or not isinstance(self.warmup_min_s, (int, float))
            or not math.isfinite(float(self.warmup_min_s))
            or float(self.warmup_min_s) < 0.0
        ):
            raise ValueError("warmup_min_s must be a non-negative finite float")
        object.__setattr__(self, "warmup_min_s", float(self.warmup_min_s))
        if tuple(self.q0_applicable_arrival_modes) != ("POISSON_RHO",):
            raise ValueError(
                f"q0_applicable_arrival_modes must be ('POISSON_RHO',), got {self.q0_applicable_arrival_modes!r}"
            )
        object.__setattr__(self, "q0_applicable_arrival_modes", ("POISSON_RHO",))
        if not isinstance(self.interpreter, str) or not self.interpreter:
            raise ValueError("interpreter must be a non-empty string")
        if not isinstance(self.q1_state_contract, Mapping):
            raise ValueError("q1_state_contract must be a mapping")  # noqa: TRY004
        q1_status = self.q1_state_contract.get("status")
        if q1_status in ("UNSUPPORTED", "UNSUPPORTED_UNTIL_WP5"):
            pass
        elif q1_status == "FROZEN_WP5":
            k_val = self.q1_state_contract.get("K")
            max_c = self.q1_state_contract.get("max_supported_c_adm")
            max_q = self.q1_state_contract.get("max_supported_q_adm")
            if (
                isinstance(k_val, bool)
                or not isinstance(k_val, int)
                or k_val < 1
                or isinstance(max_c, bool)
                or not isinstance(max_c, int)
                or max_c < 1
            ):
                raise ValueError(
                    "FROZEN_WP5 q1_state_contract requires positive int K and max_supported_c_adm"
                )
            if max_q is not None and (
                isinstance(max_q, bool) or not isinstance(max_q, int) or max_q < 0
            ):
                raise ValueError(
                    "FROZEN_WP5 q1_state_contract.max_supported_q_adm must be None or non-negative int"
                )
            if "contract_sha256" in self.q1_state_contract and not _is_hex64(
                self.q1_state_contract["contract_sha256"]
            ):
                raise ValueError("FROZEN_WP5 contract_sha256 must be 64-hex")
        else:
            raise ValueError(f"invalid q1_state_contract.status: {q1_status!r}")
        if not isinstance(self.final_schedule_sha256_by_run, Mapping):
            raise ValueError("final_schedule_sha256_by_run must be a mapping")  # noqa: TRY004
        clean_sched: dict[str, str] = {}
        for run_id, sha in self.final_schedule_sha256_by_run.items():
            if not isinstance(run_id, str) or not run_id:
                raise ValueError(f"invalid run_id in final_schedule_sha256_by_run: {run_id!r}")
            if not _is_hex64(sha):
                raise ValueError(f"invalid sha256 for run {run_id!r}: {sha!r}")
            clean_sched[run_id] = str(sha)
        object.__setattr__(self, "final_schedule_sha256_by_run", clean_sched)
        object.__setattr__(self, "q1_state_contract", dict(self.q1_state_contract))

    def to_payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "arrival_source": self.arrival_source,
            "initial_condition": self.initial_condition,
            "tie_rule": self.tie_rule,
            "event_order": self.event_order,
            "mc_replications": int(self.mc_replications),
            "base_seed": int(self.base_seed),
            "seed_derivation": self.seed_derivation,
            "final_schedule_sha256_by_run": dict(self.final_schedule_sha256_by_run),
            "q0_applicable_arrival_modes": list(self.q0_applicable_arrival_modes),
            "q1_state_contract": dict(self.q1_state_contract),
            "interpreter": str(self.interpreter),
            "warmup_min_completions": int(self.warmup_min_completions),
            "warmup_min_s": float(self.warmup_min_s),
        }

    @classmethod
    def from_payload(cls, payload: Mapping[str, object]) -> QueuePolicy:
        if not isinstance(payload, Mapping):
            raise ValueError("QueuePolicy payload must be a mapping")  # noqa: TRY004
        allowed_keys = {
            "schema_version",
            "arrival_source",
            "arrival_time_source_policy",
            "initial_condition",
            "initial_condition_policy",
            "tie_rule",
            "event_order",
            "mc_replications",
            "base_seed",
            "seed_derivation",
            "final_schedule_sha256_by_run",
            "q0_applicable_arrival_modes",
            "q1_state_contract",
            "interpreter",
            "warmup_min_completions",
            "warmup_min_s",
        }
        if not set(payload.keys()).issubset(allowed_keys):
            raise ValueError(f"QueuePolicy unexpected keys: {sorted(set(payload.keys()) - allowed_keys)}")
        if "schema_version" not in payload or "mc_replications" not in payload or "base_seed" not in payload or "q1_state_contract" not in payload or "final_schedule_sha256_by_run" not in payload:
            raise ValueError(f"QueuePolicy missing required keys in {sorted(payload.keys())}")
        arr_src = payload.get("arrival_source", payload.get("arrival_time_source_policy"))
        init_cond = payload.get("initial_condition", payload.get("initial_condition_policy"))
        if arr_src is None or init_cond is None:
            raise ValueError("QueuePolicy requires arrival_source and initial_condition")
        q0_modes_raw = payload.get("q0_applicable_arrival_modes", ["POISSON_RHO"])
        if not isinstance(q0_modes_raw, (list, tuple)):
            raise ValueError("q0_applicable_arrival_modes must be a list")  # noqa: TRY004
        return cls(
            schema_version=str(payload["schema_version"]),
            arrival_source=str(arr_src),
            initial_condition=str(init_cond),
            tie_rule=str(payload.get("tie_rule", "PLANNED_OFFSET_THEN_REQUEST_ID")),
            event_order=str(payload.get("event_order", "DEPARTURES_ARRIVALS_JOINT_ADMISSIONS")),
            mc_replications=payload["mc_replications"],  # type: ignore[arg-type]
            base_seed=payload["base_seed"],  # type: ignore[arg-type]
            seed_derivation=str(
                payload.get(
                    "seed_derivation",
                    "SHA256(base_seed|run_id|model_id|queue_model|replication)[:16]",
                )
            ),
            final_schedule_sha256_by_run=payload["final_schedule_sha256_by_run"],  # type: ignore[arg-type]
            q0_applicable_arrival_modes=tuple(str(m) for m in q0_modes_raw),
            q1_state_contract=payload["q1_state_contract"],  # type: ignore[arg-type]
            interpreter=str(payload.get("interpreter", sys.version)),
            warmup_min_completions=payload.get("warmup_min_completions", 0),  # type: ignore[arg-type]
            warmup_min_s=payload.get("warmup_min_s", 0.0),  # type: ignore[arg-type]
        )


_DEFAULT_S0_POLICY = S0Policy()


@dataclass(frozen=True, slots=True)
class SelectionReport:
    winning_family: str
    winning_model: ServiceModel
    mean_crps_by_family: Mapping[str, float]
    candidate_failures: Mapping[str, str]
    per_run_crps_by_family: Mapping[str, Mapping[str, float]] = field(default_factory=dict)
    candidate_order: tuple[str, ...] = ()
    scoring_mode: str = "ORACLE"
    crps_policy: CrpsPolicy = field(default_factory=CrpsPolicy)
    crps_implementation_version: str = CRPS_IMPLEMENTATION_VERSION
    numerical_diagnostics_by_family: Mapping[str, Mapping[str, object]] = field(default_factory=dict)
    tie_break_policy: str = "round_6_then_complexity_rank_then_candidate_order"
    aggregation_policy: str = "mean_within_run_then_equal_run_mean"


@dataclass(frozen=True, slots=True)
class FreezeContext:
    feature_policy: Mapping[str, object]
    selection_provenance: Mapping[str, object]
    source_file_digests: Mapping[str, str]
    dependency_lock_sha256: str
    evaluation_policy: Mapping[str, object]
    s0_identity: Mapping[str, object]
    crps_policy: CrpsPolicy


@dataclass(frozen=True, slots=True)
class ModelManifest:
    schema_version: str
    frozen: bool
    winning_family: str
    service_model: ServiceModel
    length_model: LengthModel
    mean_crps_by_family: Mapping[str, float]
    manifest_sha256: str
    selection_report: SelectionReport | None = None
    freeze_context: FreezeContext | None = None
    # D-R3 (decision record 2026-11-13, signed option (a)): baseline B0 (token_linear, design
    # §8.1), fitted on the same TRAIN rows and frozen beside the winner. Reported only on FINAL.
    # None keeps the canonical payload of a manifest without B0 byte-identical to before.
    baseline_service_model: ServiceModel | None = None


_BASELINE_B0_FAMILY = "token_linear"


def _is_hex64(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(ch in _HEX64_CHARS for ch in value)


def _require_hex64(value: object, field_name: str) -> str:
    if not _is_hex64(value):
        raise ManifestIntegrityError(
            f"{field_name} must be a 64-character lowercase hex SHA-256 digest, got {value!r}"
        )
    return str(value)


def _require_strict_float(value: object, field_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ManifestIntegrityError(f"{field_name} must be a finite float (not bool), got {value!r}")
    fval = float(value)
    if not math.isfinite(fval):
        raise ManifestIntegrityError(f"{field_name} must be finite, got {value!r}")
    return 0.0 if fval == 0.0 else fval


def _require_strict_int(value: object, field_name: str, *, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ManifestIntegrityError(f"{field_name} must be an int (not bool), got {value!r}")
    if minimum is not None and value < minimum:
        raise ManifestIntegrityError(f"{field_name} must be >= {minimum}, got {value}")
    return value


def _deep_normalize_json_value(value: object, field_name: str = "payload") -> object:
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ManifestIntegrityError(f"non-finite float in {field_name}: {value!r}")
        fval = float(value)
        return 0.0 if fval == 0.0 else fval
    if isinstance(value, (list, tuple)):
        return [_deep_normalize_json_value(item, f"{field_name}[]") for item in value]
    if isinstance(value, Mapping):
        out: dict[str, object] = {}
        for k, v in value.items():
            if not isinstance(k, str):
                raise ManifestIntegrityError(f"non-string key in {field_name}: {k!r}")
            out[k] = _deep_normalize_json_value(v, f"{field_name}.{k}")
        return out
    raise ManifestIntegrityError(f"unsupported value type in {field_name}: {type(value)!r}")


def _canonical_json_bytes(payload: Mapping[str, object]) -> bytes:
    normalized = _deep_normalize_json_value(payload, "manifest_payload")
    try:
        serialized = json.dumps(
            normalized,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ManifestIntegrityError(f"failed canonical JSON serialization: {exc}") from exc
    return (serialized + "\n").encode("utf-8")


def _canonical_payload_sha256(payload: Mapping[str, object]) -> str:
    return hashlib.sha256(_canonical_json_bytes(payload)).hexdigest()


def _reject_duplicate_json_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for key, val in pairs:
        if not isinstance(key, str):
            raise ManifestIntegrityError(f"JSON key must be string, got {key!r}")
        if key in out:
            raise ManifestIntegrityError(f"duplicate JSON key detected: {key!r}")
        out[key] = val
    return out


def _strict_json_loads(raw_text: str, *, context: str) -> dict[str, object]:
    def _reject_const(const_str: str) -> object:
        raise ManifestIntegrityError(f"non-finite JSON constant {const_str!r} in {context}")

    try:
        parsed = json.loads(
            raw_text,
            object_pairs_hook=_reject_duplicate_json_keys,
            parse_constant=_reject_const,
        )
    except ManifestIntegrityError:
        raise
    except Exception as exc:
        raise ManifestIntegrityError(f"invalid JSON in {context}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ManifestIntegrityError(f"{context} root must be a JSON object")
    return parsed


def _assert_no_symlink_chain(path: Path, *, stop_at: Path | None = None) -> None:
    cur = path
    stop_resolved = stop_at.resolve() if stop_at is not None and stop_at.exists() else None
    while True:
        if cur.is_symlink():
            raise ManifestIntegrityError(f"symlink path is forbidden: {cur}")
        if stop_resolved is not None and cur.exists() and cur.resolve() == stop_resolved:
            break
        parent = cur.parent
        if parent == cur:
            break
        cur = parent


def _validate_safe_relpath(rel_path: str) -> Path:
    if (
        not isinstance(rel_path, str)
        or not rel_path
        or rel_path.startswith(("/", "\\"))
        or "\\" in rel_path
    ):
        raise ManifestIntegrityError(f"unsafe relative path: {rel_path!r}")
    rel = Path(rel_path)
    if rel.is_absolute() or ".." in rel.parts:
        raise ManifestIntegrityError(f"path traversal forbidden in relative path: {rel_path!r}")
    return rel


def compute_analysis_source_digests(
    project_root: Path = _PROJECT_ROOT,
) -> tuple[dict[str, str], str]:
    """Compute SHA-256 digests of the fixed T8 analysis source inventory and uv.lock."""
    digests: dict[str, str] = {}
    for rel_str in REQUIRED_ANALYSIS_SOURCE_FILES:
        rel = _validate_safe_relpath(rel_str)
        full_path = project_root / rel
        _assert_no_symlink_chain(full_path, stop_at=project_root)
        if not full_path.is_file():
            raise ManifestIntegrityError(f"missing required analysis source file: {full_path}")
        digests[rel_str] = hashlib.sha256(full_path.read_bytes()).hexdigest()

    lock_rel = _validate_safe_relpath(DEPENDENCY_LOCK_RELPATH)
    lock_path = project_root / lock_rel
    _assert_no_symlink_chain(lock_path, stop_at=project_root)
    if not lock_path.is_file():
        raise ManifestIntegrityError(f"missing dependency lock file: {lock_path}")
    lock_sha = hashlib.sha256(lock_path.read_bytes()).hexdigest()
    return digests, lock_sha


def _feature_vector(
    lin: int,
    n_tok: int,
    c_adm: int,
    q_adm: int,
    task_class: str,
    task_classes: tuple[str, ...],
    *,
    uses_q_adm: bool,
    log_rho: float | None = None,
) -> list[float]:
    """Service features. Order: intercept, ln(1+L), ln(1+N), ln C_adm, task indicators (v1
    contracts only; a v2 contract has none), ln rho_nom (``*_rho`` families), ln(1+Q_adm)."""
    canon = normalize_task_class(task_class)
    vec = [
        1.0,
        math.log1p(max(1, lin)),
        math.log1p(max(0, n_tok)),
        math.log(max(1, c_adm)),
    ]
    for tc in task_classes:
        vec.append(1.0 if canon == normalize_task_class(tc) else 0.0)
    if log_rho is not None:
        vec.append(log_rho)
    if uses_q_adm:
        vec.append(math.log1p(max(0, q_adm)))
    return vec


def _solve_linear_system(a_mat: list[list[float]], b_vec: list[float]) -> list[float]:
    dim = len(b_vec)
    aug = [[*a_mat[i], b_vec[i]] for i in range(dim)]
    for col in range(dim):
        pivot = max(range(col, dim), key=lambda r: abs(aug[r][col]))
        aug[col], aug[pivot] = aug[pivot], aug[col]
        denom = aug[col][col]
        if abs(denom) < 1e-12:
            denom = 1e-12
        for j in range(col, dim + 1):
            aug[col][j] /= denom
        for r in range(dim):
            if r != col:
                factor = aug[r][col]
                for j in range(col, dim + 1):
                    aug[r][j] -= factor * aug[col][j]
    return [aug[i][dim] for i in range(dim)]


def fit_service(
    train: Sequence[Mapping[str, Any]],
    family: str,
    contract: AnalysisContract | None = None,
    *,
    extra_features: Sequence[str] = (),
) -> ServiceModel:
    """Fit a positive-support conditional service time model on TRAIN records only."""
    cfg = contract or AnalysisContract()
    if not train:
        raise ValueError("train records must not be empty")
    for feat in extra_features:
        if feat.lower() in _FORBIDDEN_FEATURES:
            raise FutureFeatureLeakageError(f"forbidden future/outcome feature requested: {feat!r}")
    require_split(train, "TRAIN", caller="fit_service")
    for row in train:
        validate_output_token_count(row["output_tokens"])
        if float(row.get("service_s", 0.0)) <= 0.0:
            raise ValueError("service_s must be strictly positive")

    if family not in _COMPLEXITY_RANK:
        raise ValueError(f"unsupported service model family: {family!r}")

    base_family, uses_rho, uses_q_adm = family_parts(family)
    rho_clamp: tuple[float, float] | None = None
    if uses_rho:
        require_v4_contract(cfg, caller=f"fit_service(family={family!r})")
        rho_clamp = rho_nom_clamp_for_rows(train)
    else:
        contract_is_v4(cfg)  # refuses a v2 contract that lists task classes
    fixed_rows = [r for r in train if str(r.get("generation_mode")) == "FIXED_LENGTH"]
    nat_rows = [r for r in train if str(r.get("generation_mode")) != "FIXED_LENGTH"]
    # Each generation mode has its own location weights; the dispersion is shared. A mode
    # without TRAIN rows falls back to all TRAIN rows (unchanged legacy behaviour).
    blocks = (fixed_rows or list(train), nat_rows or list(train))
    designs = tuple(
        _design_matrix(rows, cfg.task_classes, uses_q_adm=uses_q_adm, rho_clamp=rho_clamp)
        for rows in blocks
    )
    if base_family in {"gamma", "weibull"}:
        # Family-specific maximum likelihood (gamma GLM with log link; Weibull AFT), so that
        # all parametric families are compared under the same estimation criterion.
        fitter = _fit_gamma_glm_mle if base_family == "gamma" else _fit_weibull_aft_mle
        (w_fixed, w_nat), disp = fitter(designs, l2_penalty=cfg.l2_penalty)
    else:
        # Lognormal / token_linear: penalised least squares on log S is the lognormal MLE for
        # the location; the shared log-scale sigma is the pooled residual RMS (its MLE).
        w_fixed, w_nat, disp = _fit_lognormal_mle(designs, l2_penalty=cfg.l2_penalty)
    dispersion = max(cfg.min_dispersion, min(cfg.max_dispersion, disp))
    empirical_samples = tuple(sorted(float(r["service_s"]) for r in train))
    return ServiceModel(
        family=family,
        weights_fixed=w_fixed,
        weights_natural=w_nat,
        dispersion=dispersion,
        empirical_samples=empirical_samples,
        uses_q_adm=uses_q_adm,
        task_classes=cfg.task_classes,
        contract=cfg,
        rho_nom_clamp=rho_clamp,
    )


# Dispersion bounds expressed on a common log-scale standard deviation of [0.05, 2.0]:
# lognormal sigma and gamma CV (~log-sd for small CV) use it directly; the Weibull AFT scale b has
# log-sd pi*b/sqrt(6), so its bounds are rescaled to keep the floor/ceiling family-neutral.
_LOG_SD_BOUNDS = (0.05, 2.0)
_WEIBULL_LOG_SD_PER_B = math.pi / math.sqrt(6.0)
_FAMILY_DISPERSION_BOUNDS = {
    "lognormal": _LOG_SD_BOUNDS,
    "token_linear": _LOG_SD_BOUNDS,
    "gamma": _LOG_SD_BOUNDS,
    "weibull": (
        _LOG_SD_BOUNDS[0] / _WEIBULL_LOG_SD_PER_B,
        _LOG_SD_BOUNDS[1] / _WEIBULL_LOG_SD_PER_B,
    ),
}
_MLE_MAX_ITER = 200
_MLE_TOL = 1e-10


def _design_matrix(
    rows: Sequence[Mapping[str, Any]],
    task_classes: tuple[str, ...],
    *,
    uses_q_adm: bool,
    rho_clamp: tuple[float, float] | None = None,
) -> tuple[list[list[float]], list[float]]:
    """``rho_clamp`` is the interval of a *_rho fit; None means the family has no ln rho_nom."""
    x_mat: list[list[float]] = []
    y_log: list[float] = []
    for r in rows:
        x_mat.append(
            _feature_vector(
                int(r["input_tokens"]),
                int(r["output_tokens"]),
                int(r["c_adm"]),
                int(r.get("q_adm", 0)),
                str(r.get("task_class", default_task_class(task_classes))),
                task_classes,
                uses_q_adm=uses_q_adm,
                log_rho=log_rho_nom(r.get("rho_target"), rho_clamp) if rho_clamp is not None else None,
            )
        )
        y_log.append(math.log(max(1e-6, float(r["service_s"]))))
    return x_mat, y_log


def _penalised_normal_equations(
    x_mat: Sequence[Sequence[float]],
    target: Sequence[float],
    weights: Sequence[float] | None,
    l2_penalty: float,
) -> list[float]:
    """Solve (X'WX + P) b = X'W t with the ridge structure used for the log-OLS fit."""
    dim = len(x_mat[0])
    n = len(x_mat)
    xtx = [[0.0] * dim for _ in range(dim)]
    xty = [0.0] * dim
    for idx, (x_row, t_val) in enumerate(zip(x_mat, target, strict=True)):
        w_val = 1.0 if weights is None else weights[idx]
        for i in range(dim):
            xty[i] += w_val * x_row[i] * t_val
            for j in range(dim):
                xtx[i][j] += w_val * x_row[i] * x_row[j]
    for i in range(dim):
        xtx[i][i] += 1e-8 if i == 0 else max(l2_penalty * n, 1e-6)
    return _solve_linear_system(xtx, xty)


def _linear_predictor(x_row: Sequence[float], weights: Sequence[float]) -> float:
    return sum(w * f for w, f in zip(weights, x_row, strict=True))


def _clamp_fit_dispersion(value: float, base_family: str = "lognormal") -> float:
    lo, hi = _FAMILY_DISPERSION_BOUNDS[base_family]
    if not math.isfinite(value):
        return hi
    return max(lo, min(value, hi))


def _fit_lognormal_mle(
    designs: Sequence[tuple[list[list[float]], list[float]]],
    *,
    l2_penalty: float,
) -> tuple[tuple[float, ...], tuple[float, ...], float]:
    weights: list[tuple[float, ...]] = []
    ssr = 0.0
    n_total = 0
    for x_mat, y_log in designs:
        w = _penalised_normal_equations(x_mat, y_log, None, l2_penalty)
        weights.append(tuple(w))
        ssr += sum((y - _linear_predictor(x, w)) ** 2 for x, y in zip(x_mat, y_log, strict=True))
        n_total += len(y_log)
    sigma = math.sqrt(ssr / max(1, n_total))
    return weights[0], weights[1], _clamp_fit_dispersion(sigma)


def _digamma(x: float) -> float:
    acc = 0.0
    while x < 6.0:
        acc -= 1.0 / x
        x += 1.0
    f = 1.0 / (x * x)
    return acc + math.log(x) - 0.5 / x - f * (
        1.0 / 12.0 - f * (1.0 / 120.0 - f * (1.0 / 252.0 - f * (1.0 / 240.0 - f / 132.0)))
    )


def _trigamma(x: float) -> float:
    acc = 0.0
    while x < 6.0:
        acc += 1.0 / (x * x)
        x += 1.0
    f = 1.0 / (x * x)
    return acc + 1.0 / x + 0.5 * f + (f / x) * (
        1.0 / 6.0 - f * (1.0 / 30.0 - f * (1.0 / 42.0 - f / 30.0))
    )


def _gamma_shape_mle(mean_deviance_term: float) -> float:
    """Solve log k - digamma(k) = D for the gamma shape k (D = mean of y/mu - 1 - log(y/mu))."""
    d_val = max(mean_deviance_term, 1e-12)
    k_val = (3.0 - d_val + math.sqrt((d_val - 3.0) ** 2 + 24.0 * d_val)) / (12.0 * d_val)
    for _ in range(_MLE_MAX_ITER):
        g_val = math.log(k_val) - _digamma(k_val) - d_val
        g_prime = 1.0 / k_val - _trigamma(k_val)
        step = g_val / g_prime
        k_new = k_val - step
        if k_new <= 0.0:
            k_new = 0.5 * k_val
        if abs(k_new - k_val) <= 1e-12 * max(1.0, k_val):
            return k_new
        k_val = k_new
    return k_val


def _fit_gamma_glm_mle(
    designs: Sequence[tuple[list[list[float]], list[float]]],
    *,
    l2_penalty: float,
) -> tuple[tuple[tuple[float, ...], tuple[float, ...]], float]:
    """Gamma GLM (log link) by penalised IRLS per block, then the shared-shape MLE.

    Stored parameterisation: weights give log E[S | x]; dispersion is the gamma coefficient
    of variation 1/sqrt(k).
    """
    weights: list[tuple[float, ...]] = []
    dev_sum = 0.0
    n_total = 0
    for x_mat, y_log in designs:
        y_vals = [math.exp(v) for v in y_log]
        n_block = len(y_vals)
        regs = [
            1e-8 if i == 0 else max(l2_penalty * n_block, 1e-6) for i in range(len(x_mat[0]))
        ]

        def _objective(cand_w: Sequence[float], y_vals: list[float] = y_vals,
                       x_mat: list[list[float]] = x_mat, regs: list[float] = regs) -> float:
            # Penalised gamma deviance: IRLS with ridge (X'X + R) b = X'z is Fisher scoring on it.
            dev = 0.0
            for x, y in zip(x_mat, y_vals, strict=True):
                mu = math.exp(max(-30.0, min(30.0, _linear_predictor(x, cand_w))))
                dev += y / mu - 1.0 - math.log(y / mu)
            return dev + 0.5 * sum(r * c * c for r, c in zip(regs, cand_w, strict=True))

        # Start from the penalised log-OLS fit (log-median scale); IRLS moves it to the mean.
        w = _penalised_normal_equations(x_mat, y_log, None, l2_penalty)
        obj = _objective(w)
        for _ in range(_MLE_MAX_ITER):
            etas = [max(-30.0, min(30.0, _linear_predictor(x, w))) for x in x_mat]
            mus = [math.exp(e) for e in etas]
            z_work = [e + (y - mu) / mu for e, y, mu in zip(etas, y_vals, mus, strict=True)]
            w_new = _penalised_normal_equations(x_mat, z_work, None, l2_penalty)
            obj_new = _objective(w_new)
            # Step-halving guards the (rare) non-monotone scoring step.
            for _half in range(30):
                if obj_new <= obj + 1e-12 * max(1.0, abs(obj)):
                    break
                w_new = [0.5 * (a + b) for a, b in zip(w, w_new, strict=True)]
                obj_new = _objective(w_new)
            converged = abs(obj - obj_new) <= _MLE_TOL * max(1.0, abs(obj_new))
            w, obj = w_new, obj_new
            if converged:
                break
        weights.append(tuple(w))
        mus = [math.exp(max(-30.0, min(30.0, _linear_predictor(x, w)))) for x in x_mat]
        dev_sum += sum(y / mu - 1.0 - math.log(y / mu) for y, mu in zip(y_vals, mus, strict=True))
        n_total += len(y_vals)
    shape_k = _gamma_shape_mle(dev_sum / max(1, n_total))
    return (weights[0], weights[1]), _clamp_fit_dispersion(1.0 / math.sqrt(shape_k), "gamma")


def _weibull_block_loglik(
    x_mat: Sequence[Sequence[float]], y_log: Sequence[float], w: Sequence[float], b_val: float
) -> float:
    total = 0.0
    for x, y in zip(x_mat, y_log, strict=True):
        z = max(-50.0, min(50.0, (y - _linear_predictor(x, w)) / b_val))
        total += z - math.exp(z) - math.log(b_val)
    return total


def _weibull_penalised_loglik(
    x_mat: Sequence[Sequence[float]],
    y_log: Sequence[float],
    w: Sequence[float],
    b_val: float,
    regs: Sequence[float],
) -> float:
    pen = sum(r * wi * wi for r, wi in zip(regs, w, strict=True))
    return _weibull_block_loglik(x_mat, y_log, w, b_val) - 0.5 * pen


def _fit_weibull_aft_mle(
    designs: Sequence[tuple[list[list[float]], list[float]]],
    *,
    l2_penalty: float,
) -> tuple[tuple[tuple[float, ...], tuple[float, ...]], float]:
    """Weibull accelerated-failure-time MLE: log S = x'beta + b * eps, eps ~ min-Gumbel.

    Block-coordinate ascent: penalised Newton steps for each block's beta given the shared
    scale b (concave), then a monotone 1-D root solve for b given beta. Stored
    parameterisation: weights give the log Weibull scale; dispersion is b = 1/k.
    """
    blocks_w: list[list[float]] = []
    resid_sq = 0.0
    n_total = 0
    for x_mat, y_log in designs:
        w0 = _penalised_normal_equations(x_mat, y_log, None, l2_penalty)
        blocks_w.append(list(w0))
        resid_sq += sum((y - _linear_predictor(x, w0)) ** 2 for x, y in zip(x_mat, y_log, strict=True))
        n_total += len(y_log)
    # Moment start: sd(log S) = pi * b / sqrt(6) for the extreme-value error.
    b_val = _clamp_fit_dispersion(
        math.sqrt(resid_sq / max(1, n_total)) / _WEIBULL_LOG_SD_PER_B, "weibull"
    )
    # Shift intercepts so the start is centred on the Gumbel mean (-Euler-gamma * b).
    for w in blocks_w:
        w[0] += 0.5772156649015329 * b_val

    prev_obj = -math.inf
    for _ in range(_MLE_MAX_ITER):
        for (x_mat, y_log), w in zip(designs, blocks_w, strict=True):
            dim = len(w)
            n_block = len(y_log)
            for _newton in range(50):
                grad_num = [0.0] * dim
                hess = [[0.0] * dim for _ in range(dim)]
                for x, y in zip(x_mat, y_log, strict=True):
                    z = max(-50.0, min(50.0, (y - _linear_predictor(x, w)) / b_val))
                    ez = math.exp(z)
                    for i in range(dim):
                        grad_num[i] += b_val * (ez - 1.0) * x[i]
                        for j in range(dim):
                            hess[i][j] += ez * x[i] * x[j]
                # Penalised objective: loglik - 0.5 * sum(reg_i * beta_i^2) (b-independent, so
                # the b-update below maximises the same objective). Newton system scaled by b^2.
                regs = [1e-8 if i == 0 else max(l2_penalty * n_block, 1e-6) for i in range(dim)]
                for i in range(dim):
                    hess[i][i] += regs[i] * b_val * b_val
                    grad_num[i] -= regs[i] * b_val * b_val * w[i]
                step = _solve_linear_system(hess, grad_num)
                base_obj = _weibull_penalised_loglik(x_mat, y_log, w, b_val, regs)
                scale = 1.0
                for _half in range(30):
                    cand = [wi + scale * si for wi, si in zip(w, step, strict=True)]
                    cand_obj = _weibull_penalised_loglik(x_mat, y_log, cand, b_val, regs)
                    if cand_obj >= base_obj - 1e-12 * max(1.0, abs(base_obj)):
                        break
                    scale *= 0.5
                w[:] = cand
                if max(abs(scale * s) for s in step) <= 1e-10:
                    break

        # Shared scale b: g(b) = sum z (e^z - 1) - n is decreasing in b; bisect on log b.
        resid = [
            y - _linear_predictor(x, w)
            for (x_mat, y_log), w in zip(designs, blocks_w, strict=True)
            for x, y in zip(x_mat, y_log, strict=True)
        ]

        def _score(b_try: float, resid: list[float] = resid) -> float:
            acc = 0.0
            for r in resid:
                z = max(-50.0, min(50.0, r / b_try))
                acc += z * (math.exp(z) - 1.0)
            return acc - len(resid)

        lo, hi = 1e-4, 10.0
        if _score(lo) <= 0.0:
            b_val = lo
        elif _score(hi) >= 0.0:
            b_val = hi
        else:
            for _bis in range(200):
                mid = math.sqrt(lo * hi)
                if _score(mid) > 0.0:
                    lo = mid
                else:
                    hi = mid
                if hi / lo - 1.0 <= 1e-12:
                    break
            b_val = math.sqrt(lo * hi)
        obj = sum(
            _weibull_block_loglik(x_mat, y_log, w, b_val)
            for (x_mat, y_log), w in zip(designs, blocks_w, strict=True)
        )
        if abs(obj - prev_obj) <= _MLE_TOL * max(1.0, abs(obj)):
            break
        prev_obj = obj
    return (tuple(blocks_w[0]), tuple(blocks_w[1])), _clamp_fit_dispersion(b_val, "weibull")


def _predict_log_location_median(
    model: ServiceModel,
    x: Mapping[str, Any],
    z: Mapping[str, Any],
    N: int,
) -> float:
    """Return exp(x'w): lognormal median, gamma mean or Weibull scale, depending on family."""
    mode = str(x.get("generation_mode", "NATURAL_EOS"))
    weights = model.weights_fixed if mode == "FIXED_LENGTH" else model.weights_natural
    vec = _feature_vector(
        int(x["input_tokens"]),
        int(N),
        int(z["c_adm"]),
        int(z.get("q_adm", 0)),
        str(x.get("task_class", default_task_class(model.task_classes))),
        model.task_classes,
        uses_q_adm=model.uses_q_adm,
        log_rho=(
            log_rho_nom(x.get("rho_target"), model.rho_nom_clamp)
            if family_parts(model.family)[1]
            else None
        ),
    )
    eta = sum(w * f for w, f in zip(weights, vec, strict=True))
    if not math.isfinite(eta):
        raise CrpsNumericalError(f"non-finite linear predictor eta={eta}")
    return math.exp(max(-20.0, min(20.0, eta)))


def _regularized_gamma_p(a: float, x: float) -> float:
    """Evaluate regularized lower incomplete gamma P(a, x) on x > 0 with convergence checks."""
    p_val, _ = regularized_gamma_pq(a, x)
    return p_val


def validate_output_token_count(value: object, *, cap: bool = False) -> int:
    """Validate a discrete count without coercing floats, strings or booleans."""
    minimum = 1 if cap else 0
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        label = "cap M" if cap else "output token count N"
        domain = "positive" if cap else "non-negative"
        raise ValueError(f"{label} must be a {domain} integer, got {value!r}")
    return value


def service_distribution_spec(
    model: ServiceModel,
    x: Mapping[str, Any],
    z: Mapping[str, Any],
    N: int,
) -> DistributionSpec:
    """Convert a fitted ServiceModel and conditioning state (x, z, N) to a canonical DistributionSpec (§4.1)."""
    N = validate_output_token_count(N)
    if model.family not in _COMPLEXITY_RANK:
        raise UnsupportedTailContractError(f"unsupported service model family: {model.family!r}")

    if model.family == "empirical":
        if not model.empirical_samples:
            raise ValueError("empirical service model has empty empirical_samples")
        n_samp = len(model.empirical_samples)
        uniform_p = 1.0 / n_samp
        return DistributionSpec(
            kind="empirical",
            parameters=(),
            support=tuple(float(v) for v in model.empirical_samples),
            probabilities=tuple(uniform_p for _ in range(n_samp)),
        )

    location_s = _predict_log_location_median(model, x, z, int(N))
    eta_clamped = math.log(location_s)
    base_family = base_family_of(model.family)
    floor = _FAMILY_DISPERSION_BOUNDS.get(base_family, _LOG_SD_BOUNDS)[0]
    sigma = max(floor, float(model.dispersion))
    if not math.isfinite(sigma) or sigma <= 0.0:
        raise CrpsNumericalError(f"invalid service model dispersion: {model.dispersion!r}")

    if base_family == "token_linear":
        return DistributionSpec(kind="lognormal", parameters=(eta_clamped, 0.15))
    if base_family == "lognormal":
        # exp(eta) is the lognormal median; dispersion is the log-scale sigma.
        return DistributionSpec(kind="lognormal", parameters=(eta_clamped, sigma))

    if base_family == "gamma":
        # Gamma GLM MLE: exp(eta) is E[S | x]; dispersion is the coefficient of variation.
        shape_k = 1.0 / (sigma**2)
        scale_theta = location_s / shape_k
        return DistributionSpec(kind="gamma", parameters=(shape_k, scale_theta))

    if base_family == "weibull":
        # Weibull AFT MLE: exp(eta) is the Weibull scale; dispersion is b = 1/k.
        shape_k = 1.0 / sigma
        return DistributionSpec(kind="weibull", parameters=(shape_k, max(1e-9, location_s)))

    raise UnsupportedTailContractError(f"unsupported service model family: {model.family!r}")


def distribution_moments(spec: DistributionSpec) -> ServiceMoments:
    """Compute exact closed-form first and second moments, variance, and SCV of a DistributionSpec."""
    if not isinstance(spec, DistributionSpec):
        raise TypeError("spec must be a DistributionSpec")

    if spec.kind == "point":
        loc = float(spec.parameters[0])
        if loc <= 0.0 or not math.isfinite(loc):
            raise ValueError(f"point service distribution location must be > 0, got {loc}")
        return ServiceMoments(
            mean_s=loc,
            second_moment_s2=loc * loc,
            variance_s2=0.0,
            scv=0.0,
        )

    if spec.kind == "lognormal":
        mu, sigma = spec.parameters
        if not math.isfinite(mu) or not math.isfinite(sigma) or sigma < 0.0:
            raise CrpsNumericalError(f"invalid lognormal parameters: {spec.parameters!r}")
        try:
            mean_s = math.exp(mu + 0.5 * (sigma**2))
            second_moment_s2 = math.exp(2.0 * mu + 2.0 * (sigma**2))
        except OverflowError as exc:
            raise CrpsNumericalError(f"lognormal moment overflow: {exc}") from exc
        variance_s2 = max(0.0, second_moment_s2 - (mean_s * mean_s))
        scv = variance_s2 / (mean_s * mean_s)
    elif spec.kind == "gamma":
        shape_k, scale_theta = spec.parameters
        if shape_k <= 0.0 or scale_theta <= 0.0:
            raise CrpsNumericalError(f"invalid gamma parameters: {spec.parameters!r}")
        mean_s = shape_k * scale_theta
        second_moment_s2 = shape_k * (shape_k + 1.0) * (scale_theta**2)
        variance_s2 = shape_k * (scale_theta**2)
        scv = 1.0 / shape_k
    elif spec.kind == "weibull":
        shape_k, scale_lam = spec.parameters
        if shape_k <= 0.0 or scale_lam <= 0.0:
            raise CrpsNumericalError(f"invalid weibull parameters: {spec.parameters!r}")
        try:
            g1 = math.exp(math.lgamma(1.0 + 1.0 / shape_k))
            g2 = math.exp(math.lgamma(1.0 + 2.0 / shape_k))
            mean_s = scale_lam * g1
            second_moment_s2 = (scale_lam**2) * g2
        except OverflowError as exc:
            raise CrpsNumericalError(f"weibull moment overflow: {exc}") from exc
        variance_s2 = max(0.0, second_moment_s2 - (mean_s * mean_s))
        scv = variance_s2 / (mean_s * mean_s)
    elif spec.kind == "empirical":
        if not spec.support or any(s <= 0.0 for s in spec.support):
            raise ValueError("empirical service distribution requires positive support")
        mean_s = math.fsum(
            p * s for s, p in zip(spec.support, spec.probabilities, strict=True)
        )
        second_moment_s2 = math.fsum(
            p * (s * s) for s, p in zip(spec.support, spec.probabilities, strict=True)
        )
        variance_s2 = max(0.0, second_moment_s2 - (mean_s * mean_s))
        scv = variance_s2 / (mean_s * mean_s)
    else:
        raise UnsupportedTailContractError(f"unsupported distribution kind: {spec.kind!r}")

    if (
        not (
            math.isfinite(mean_s)
            and math.isfinite(second_moment_s2)
            and math.isfinite(variance_s2)
            and math.isfinite(scv)
        )
        or mean_s <= 0.0
        or second_moment_s2 < (mean_s * mean_s) - 1e-12
    ):
        raise CrpsNumericalError(
            f"non-finite or invalid distribution moments for {spec.kind}: mean={mean_s}, E[S^2]={second_moment_s2}"
        )
    return ServiceMoments(
        mean_s=float(mean_s),
        second_moment_s2=float(second_moment_s2),
        variance_s2=float(variance_s2),
        scv=float(scv),
    )


_EULER_GAMMA = 0.5772156649015329


def expected_log_s(spec: DistributionSpec) -> float:
    """E[ln S] of a DistributionSpec in closed form (H3 amendment 2026-12-07 §2 item 2, §9).

    lognormal (mu, sigma): mu; gamma (shape k, scale theta): psi(k) + ln theta; Weibull (shape k,
    scale lambda): ln lambda - gamma_E / k; point: ln location; empirical: the probability-weighted
    mean of ln s. Documentation of the residual r = ln S - E[ln S] of H3; for the v4 kernels
    E[ln S] = eta + c_family, so H3's rank statistic does not depend on it (§2 item 2).
    """
    if not isinstance(spec, DistributionSpec):
        raise TypeError("spec must be a DistributionSpec")
    if spec.kind == "point":
        loc = float(spec.parameters[0])
        if loc <= 0.0 or not math.isfinite(loc):
            raise ValueError(f"point service distribution location must be > 0, got {loc}")
        return math.log(loc)
    if spec.kind == "lognormal":
        mu, sigma = spec.parameters
        if not math.isfinite(mu) or not math.isfinite(sigma) or sigma < 0.0:
            raise CrpsNumericalError(f"invalid lognormal parameters: {spec.parameters!r}")
        return float(mu)
    if spec.kind == "gamma":
        shape_k, scale_theta = spec.parameters
        if shape_k <= 0.0 or scale_theta <= 0.0:
            raise CrpsNumericalError(f"invalid gamma parameters: {spec.parameters!r}")
        return _digamma(float(shape_k)) + math.log(scale_theta)
    if spec.kind == "weibull":
        shape_k, scale_lam = spec.parameters
        if shape_k <= 0.0 or scale_lam <= 0.0:
            raise CrpsNumericalError(f"invalid weibull parameters: {spec.parameters!r}")
        return math.log(scale_lam) - _EULER_GAMMA / float(shape_k)
    if spec.kind == "empirical":
        if not spec.support or any(s <= 0.0 for s in spec.support):
            raise ValueError("empirical service distribution requires positive support")
        return math.fsum(p * math.log(s) for s, p in zip(spec.support, spec.probabilities, strict=True))
    raise UnsupportedTailContractError(f"unsupported distribution kind: {spec.kind!r}")


def mixture_moments(
    specs: Sequence[DistributionSpec],
    probs: Sequence[float],
) -> ServiceMoments:
    """Compute exact moments of a finite mixture via the law of total expectation/second moment."""
    if not specs or len(specs) != len(probs):
        raise ValueError("mixture_moments requires non-empty matching specs and probs")
    norm_probs = [float(p) for p in probs]
    if any(not math.isfinite(p) or p < 0.0 for p in norm_probs):
        raise ValueError("mixture probabilities must be finite and non-negative")
    total_p = math.fsum(norm_probs)
    if not math.isfinite(total_p) or abs(total_p - 1.0) > 1e-9:
        raise ValueError(f"mixture probabilities must sum to 1, got {total_p}")
    weights = [p / total_p for p in norm_probs]
    comp_moms = [distribution_moments(sp) for sp in specs]
    mean_s = math.fsum(w * cm.mean_s for w, cm in zip(weights, comp_moms, strict=True))
    second_moment_s2 = math.fsum(
        w * cm.second_moment_s2 for w, cm in zip(weights, comp_moms, strict=True)
    )
    variance_s2 = max(0.0, second_moment_s2 - (mean_s * mean_s))
    scv = variance_s2 / (mean_s * mean_s)
    return ServiceMoments(
        mean_s=float(mean_s),
        second_moment_s2=float(second_moment_s2),
        variance_s2=float(variance_s2),
        scv=float(scv),
    )


def service_moments(
    model: ServiceModel,
    x: Mapping[str, Any],
    z: Mapping[str, Any],
    N: int,
) -> ServiceMoments:
    """Compute exact analytical moments of S | (x, z, N)."""
    spec = service_distribution_spec(model, x, z, N)
    return distribution_moments(spec)


def online_service_moments(
    service: ServiceModel,
    length: LengthModel,
    x: Mapping[str, Any],
    z: Mapping[str, Any],
    M: int,
) -> ServiceMoments:
    """Compute exact moments of S | (x, z, M) by marginalizing over P(N = n | x, z, M)."""
    specs, probs = online_mixture_components(service, length, x, z, M)
    if len(specs) == 1 and abs(probs[0] - 1.0) <= 1e-15:
        return distribution_moments(specs[0])
    return mixture_moments(specs, probs)


_STANDARD_NORMAL = statistics.NormalDist(0.0, 1.0)


def _bisection_distribution_quantile(spec: DistributionSpec, p_val: float) -> float:
    """Bracket [0, u] by doubling up to 200 times and bisect (>=60 steps or rel width <= 1e-12)."""
    if spec.kind == "gamma":
        shape_k, scale_theta = spec.parameters
        u = max(shape_k * scale_theta, scale_theta, 1e-6)
    elif spec.kind == "weibull":
        shape_k, scale_lam = spec.parameters
        u = max(scale_lam, 1e-6)
    elif spec.kind == "lognormal":
        mu, _sigma = spec.parameters
        u = max(math.exp(mu), 1e-6)
    else:
        u = 1.0

    low = 0.0
    high = float(u)
    bracketed = False
    for _ in range(200):
        if distribution_cdf(spec, high) >= p_val:
            bracketed = True
            break
        low = high
        high *= 2.0
        if not math.isfinite(high):
            raise CrpsNumericalError(f"failed to bracket {spec.kind} quantile at p={p_val}")
    if not bracketed and distribution_cdf(spec, high) < p_val:
        raise CrpsNumericalError(
            f"failed to bracket {spec.kind} quantile after 200 doublings at p={p_val}"
        )

    for step in range(120):
        mid = 0.5 * (low + high)
        cdf_val = distribution_cdf(spec, mid)
        if cdf_val < p_val:
            low = mid
        else:
            high = mid
        width = high - low
        if step >= 59 and (width <= 1e-15 or width <= 1e-12 * max(mid, 1e-15)):
            break
    return float(0.5 * (low + high))


def distribution_quantile(spec: DistributionSpec, p: float) -> float:
    """Compute the p-quantile of a positive-support DistributionSpec for p in (0, 1)."""
    if not isinstance(spec, DistributionSpec):
        raise TypeError("spec must be a DistributionSpec")
    if isinstance(p, bool) or not isinstance(p, (int, float)):
        raise ValueError(f"quantile probability p must be a float in (0, 1), got {p!r}")  # noqa: TRY004
    p_val = float(p)
    if not math.isfinite(p_val) or p_val <= 0.0 or p_val >= 1.0:
        raise ValueError(f"quantile probability p must be strictly in (0, 1), got {p_val}")

    if spec.kind == "point":
        return float(spec.parameters[0])

    if spec.kind == "lognormal":
        mu, sigma = spec.parameters
        z_val = _STANDARD_NORMAL.inv_cdf(p_val)
        return float(math.exp(mu + sigma * z_val))

    if spec.kind == "weibull":
        shape_k, scale_lam = spec.parameters
        return float(scale_lam * ((-math.log1p(-p_val)) ** (1.0 / shape_k)))

    if spec.kind == "empirical":
        cum = 0.0
        for s_val, prob in zip(spec.support, spec.probabilities, strict=True):
            cum += prob
            if cum >= p_val - 1e-15:
                return float(s_val)
        return float(spec.support[-1])

    if spec.kind == "gamma":
        return _bisection_distribution_quantile(spec, p_val)

    raise UnsupportedTailContractError(f"unsupported distribution kind: {spec.kind!r}")


def service_median(
    model: ServiceModel,
    x: Mapping[str, Any],
    z: Mapping[str, Any],
    N: int,
) -> float:
    """Compute exact 0.5-quantile median of S | (x, z, N)."""
    return distribution_quantile(service_distribution_spec(model, x, z, N), 0.5)


def sample_distribution(spec: DistributionSpec, rng: random.Random) -> float:
    """Draw a positive finite random variate from a DistributionSpec using an explicit rng."""
    if not isinstance(spec, DistributionSpec):
        raise TypeError("spec must be a DistributionSpec")
    if not isinstance(rng, random.Random):
        raise TypeError("rng must be a random.Random instance")

    if spec.kind == "point":
        draw = float(spec.parameters[0])
    elif spec.kind == "lognormal":
        mu, sigma = spec.parameters
        draw = float(rng.lognormvariate(mu, sigma))
    elif spec.kind == "gamma":
        shape_k, scale_theta = spec.parameters
        draw = float(rng.gammavariate(shape_k, scale_theta))
    elif spec.kind == "weibull":
        shape_k, scale_lam = spec.parameters
        draw = float(rng.weibullvariate(scale_lam, shape_k))
    elif spec.kind == "empirical":
        draw = float(rng.choices(spec.support, weights=spec.probabilities, k=1)[0])
    else:
        raise UnsupportedTailContractError(f"unsupported distribution kind: {spec.kind!r}")

    if not math.isfinite(draw) or draw <= 0.0:
        raise CrpsNumericalError(f"invalid sample draw {draw} for {spec.kind}")
    return draw


def sample_service(
    model: ServiceModel,
    x: Mapping[str, Any],
    z: Mapping[str, Any],
    N: int,
    rng: random.Random,
) -> float:
    """Draw S ~ P(S | x, z, N) using an explicit rng."""
    spec = service_distribution_spec(model, x, z, N)
    return sample_distribution(spec, rng)


def sample_online_service(
    service: ServiceModel,
    length: LengthModel,
    x: Mapping[str, Any],
    z: Mapping[str, Any],
    M: int,
    rng: random.Random,
) -> tuple[int, float]:
    """Draw (N_draw, S_draw) hierarchically from P(N | x, z, M) then P(S | x, z, N_draw)."""
    if not isinstance(rng, random.Random):
        raise TypeError("rng must be a random.Random instance")
    m_cap = validate_output_token_count(M, cap=True)
    mode = str(x.get("generation_mode", "NATURAL_EOS"))
    if mode not in _VALID_GENERATION_MODES:
        raise ValueError(f"unsupported generation_mode: {mode!r}")

    if mode == "FIXED_LENGTH":
        n_draw = m_cap
        s_draw = sample_service(service, x, z, n_draw, rng)
        return (n_draw, s_draw)

    dist = pmf(length, x, z, m_cap)
    u = rng.random()
    cum = 0.0
    n_draw = m_cap
    for n_tok, prob in enumerate(dist):
        if prob > 0.0:
            cum += float(prob)
            if u <= cum:
                n_draw = n_tok
                break
    s_draw = sample_service(service, x, z, n_draw, rng)
    return (n_draw, s_draw)


def online_mixture_components(
    model: ServiceModel,
    length_model: LengthModel,
    x: Mapping[str, Any],
    z: Mapping[str, Any],
    M: int,
) -> tuple[tuple[DistributionSpec, ...], tuple[float, ...]]:
    """Build the online conditional mixture components and PMF weights at (x, z, M) without actual N."""
    m_cap = validate_output_token_count(M, cap=True)
    mode = str(x.get("generation_mode", "NATURAL_EOS"))
    if mode not in _VALID_GENERATION_MODES:
        raise ValueError(f"unsupported generation_mode: {mode!r}")

    dist = pmf(length_model, x, z, m_cap)
    if model.family == "empirical":
        return ((service_distribution_spec(model, x, z, m_cap),), (1.0,))

    specs: list[DistributionSpec] = []
    probs: list[float] = []
    for n_tok, prob in enumerate(dist):
        if prob > 0.0:
            specs.append(service_distribution_spec(model, x, z, n_tok))
            probs.append(float(prob))
    if not specs:
        raise CrpsNumericalError("online length pmf produced no positive probability mass")
    return (tuple(specs), tuple(probs))


def oracle_cdf(
    model: ServiceModel,
    s: float,
    x: Mapping[str, Any],
    z: Mapping[str, Any],
    N: int,
) -> float:
    """Evaluate positive-support conditional CDF P(S <= s | x, z, N)."""
    N = validate_output_token_count(N)
    if s <= 0.0:
        return 0.0
    spec = service_distribution_spec(model, x, z, N)
    return distribution_cdf(spec, float(s))


def online_cdf(
    service: ServiceModel,
    length: LengthModel,
    s: float,
    x: Mapping[str, Any],
    z: Mapping[str, Any],
    M: int,
) -> float:
    """Evaluate online service CDF by marginalizing over discrete output-length PMF without actual N."""
    M = validate_output_token_count(M, cap=True)
    if s <= 0.0:
        return 0.0
    specs, probs = online_mixture_components(service, length, x, z, M)
    total = math.fsum(
        prob * distribution_cdf(spec, float(s))
        for spec, prob in zip(specs, probs, strict=True)
    )
    return min(1.0, max(0.0, total))


def score_service_observation(
    model: ServiceModel,
    row: Mapping[str, Any],
    *,
    length_model: LengthModel | None = None,
    policy: CrpsPolicy = _DEFAULT_CRPS_POLICY,
    for_selection: bool = False,
    crps_implementation: str = CRPS_IMPLEMENTATION_VERSION,
) -> CrpsResult:
    """Score a single observation using oracle law (length_model=None) or online mixture (length_model!=None).

    ``crps_implementation`` selects the online-mixture routine (b4 record section 3); the oracle
    branch is unchanged.
    """
    s_obs = _require_strict_float(row.get("service_s"), "service_s")
    if s_obs <= 0.0:
        raise ValueError(f"observed service_s must be > 0, got {s_obs}")

    x = {
        "input_tokens": int(row["input_tokens"]),
        "task_class": str(row.get("task_class", default_task_class(model.task_classes))),
        "generation_mode": str(row.get("generation_mode", "NATURAL_EOS")),
    }
    if family_parts(model.family)[1]:
        x["rho_target"] = row.get("rho_target")
    z = {"c_adm": int(row["c_adm"]), "q_adm": int(row.get("q_adm", 0))}

    if length_model is not None:
        m_cap = validate_output_token_count(row["output_max_tokens"], cap=True)
        specs, probs = online_mixture_components(model, length_model, x, z, m_cap)
        return crps_mixture_dispatch(
            specs, probs, s_obs, policy=policy, for_selection=for_selection,
            implementation=crps_implementation,
        )

    n_obs = validate_output_token_count(row["output_tokens"])
    spec = service_distribution_spec(model, x, z, n_obs)
    res = crps_distribution(spec, s_obs, policy=policy)
    if for_selection and res.error_estimate_s > policy.selection_abs_cap_s:
        raise CrpsNumericalError(
            f"oracle CRPS error {res.error_estimate_s:.3e} exceeds selection_abs_cap_s={policy.selection_abs_cap_s:.3e}"
        )
    return res


def _score_fitted_family_on_selection(
    model: ServiceModel,
    by_run: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    length_model: LengthModel | None,
    policy: CrpsPolicy,
    implementation: str = CRPS_IMPLEMENTATION_VERSION,
) -> tuple[dict[str, float], float, dict[str, object]]:
    run_scores: dict[str, float] = {}
    run_row_vals: dict[str, list[float]] = {}
    max_error_est = 0.0
    max_tail_bound = 0.0
    total_evals = 0
    methods_seen: set[str] = set()
    # b4 record section 8.4: rows scored per routine (after the b3 subsample), reported under b4 only.
    # Amendment A1.2 (signed 2026-12-05): ORACLE-mode rows count as CRPS_ROUTINE_ORACLE, not "current".
    routine_counts: dict[str, int] = {
        CRPS_ROUTINE_B4: 0, CRPS_ROUTINE_CURRENT: 0, CRPS_ROUTINE_FALLBACK: 0, CRPS_ROUTINE_ORACLE: 0,
    }

    model_uses_rho = family_parts(model.family)[1]

    def rho_x(row: Mapping[str, Any]) -> dict[str, object]:
        return {"rho_target": row.get("rho_target")} if model_uses_rho else {}

    def rho_key(row: Mapping[str, Any]) -> tuple[object, ...]:
        return (log_rho_nom(row.get("rho_target"), model.rho_nom_clamp),) if model_uses_rho else ()

    online_cache: dict[tuple[object, ...], tuple[tuple[DistributionSpec, ...], tuple[float, ...]]] = {}
    oracle_cache: dict[tuple[object, ...], DistributionSpec] = {}
    crps_obs_cache: dict[tuple[tuple[object, ...], float], Any] = {}

    # D-R5 b3: online scoring uses at most 500 hash-ranked rows per run; None = every row.
    keep_by_run: dict[str, frozenset[str] | None] = {}
    if length_model is not None:
        for run_id_k, rows_k in by_run.items():
            keep_by_run[run_id_k] = crps_subsample_request_ids(
                run_id_k, [row.get("request_id") for row in rows_k]
            )

    if length_model is not None and crps_parallel_enabled():
        # D-R5 b1: fill the online CRPS cache with the same keys in parallel / from the resume
        # store; the loop below then reads it. Rows the loop would reject are left to the loop.
        pre_keys: list[tuple[tuple[object, ...], float]] = []
        pre_seen: set[tuple[tuple[object, ...], float]] = set()
        pre_tasks: list[tuple[tuple[DistributionSpec, ...], tuple[float, ...], float]] = []
        for run_id_p, rows in by_run.items():
            keep_p = keep_by_run[run_id_p]
            for row in rows:
                if keep_p is not None and row.get("request_id") not in keep_p:
                    continue
                try:
                    s_pre = _require_strict_float(row.get("service_s"), "service_s")
                except (TypeError, ValueError):
                    continue
                if s_pre <= 0.0:
                    continue
                lin_p = int(row["input_tokens"])
                tc_p = str(row.get("task_class", default_task_class(model.task_classes)))
                gm_p = str(row.get("generation_mode", "NATURAL_EOS"))
                ca_p = int(row["c_adm"])
                qa_p = int(row.get("q_adm", 0))
                m_p = validate_output_token_count(row["output_max_tokens"], cap=True)
                ck = (lin_p, tc_p, gm_p, ca_p, qa_p, m_p, *rho_key(row))
                ok = (ck, s_pre)
                if ok in crps_obs_cache or ok in pre_seen:
                    continue
                if ck not in online_cache:
                    online_cache[ck] = online_mixture_components(
                        model, length_model,
                        {"input_tokens": lin_p, "task_class": tc_p, "generation_mode": gm_p,
                         **rho_x(row)},
                        {"c_adm": ca_p, "q_adm": qa_p}, m_p,
                    )
                specs_p, probs_p = online_cache[ck]
                pre_seen.add(ok)
                pre_keys.append(ok)
                pre_tasks.append((tuple(specs_p), tuple(probs_p), s_pre))
        for ok, res_p in zip(
            pre_keys,
            crps_mixture_many(
                pre_tasks, policy=policy, for_selection=True, implementation=implementation
            ),
            strict=True,
        ):
            crps_obs_cache[ok] = res_p

    for run_id, rows in by_run.items():
        if not rows:
            raise ValueError(f"selection run {run_id!r} has no rows")
        row_vals: list[float] = []
        keep = keep_by_run.get(run_id)
        for row in rows:
            if keep is not None and row.get("request_id") not in keep:
                continue
            s_obs = _require_strict_float(row.get("service_s"), "service_s")
            if s_obs <= 0.0:
                raise ValueError(f"selection row service_s must be > 0, got {s_obs}")
            lin = int(row["input_tokens"])
            tc = str(row.get("task_class", default_task_class(model.task_classes)))
            gmode = str(row.get("generation_mode", "NATURAL_EOS"))
            cadm = int(row["c_adm"])
            qadm = int(row.get("q_adm", 0))
            x = {"input_tokens": lin, "task_class": tc, "generation_mode": gmode, **rho_x(row)}
            z = {"c_adm": cadm, "q_adm": qadm}

            if length_model is not None:
                m_cap = validate_output_token_count(row["output_max_tokens"], cap=True)
                cache_key = (lin, tc, gmode, cadm, qadm, m_cap, *rho_key(row))
                obs_key = (cache_key, s_obs)
                res = crps_obs_cache.get(obs_key)
                if res is None:
                    cached_mix = online_cache.get(cache_key)
                    if cached_mix is None:
                        cached_mix = online_mixture_components(model, length_model, x, z, m_cap)
                        online_cache[cache_key] = cached_mix
                    specs, probs = cached_mix
                    res = crps_mixture_dispatch(
                        specs, probs, s_obs, policy=policy, for_selection=True,
                        implementation=implementation,
                    )
                    crps_obs_cache[obs_key] = res
            else:
                n_obs = validate_output_token_count(row["output_tokens"])
                cache_key = (lin, tc, gmode, cadm, qadm, n_obs, *rho_key(row))
                obs_key = (cache_key, s_obs)
                res = crps_obs_cache.get(obs_key)
                if res is None:
                    spec = oracle_cache.get(cache_key)
                    if spec is None:
                        spec = service_distribution_spec(model, x, z, n_obs)
                        oracle_cache[cache_key] = spec
                    res = crps_distribution(spec, s_obs, policy=policy)
                    crps_obs_cache[obs_key] = res
                if res.error_estimate_s > policy.selection_abs_cap_s:
                    raise CrpsNumericalError(
                        f"oracle CRPS error {res.error_estimate_s:.3e} exceeds selection_abs_cap_s={policy.selection_abs_cap_s:.3e}"
                    )
            row_vals.append(res.value_s)
            max_error_est = max(max_error_est, res.error_estimate_s)
            max_tail_bound = max(max_tail_bound, res.tail_bound_s)
            total_evals += res.evaluations
            methods_seen.add(res.method)
            routine_counts[res.routine_id if length_model is not None else CRPS_ROUTINE_ORACLE] += 1
        run_scores[run_id] = math.fsum(row_vals) / len(row_vals)
        run_row_vals[run_id] = row_vals

    mean_score = math.fsum(run_scores.values()) / len(run_scores)
    diag = {
        "methods": sorted(methods_seen),
        "max_error_estimate_s": float(max_error_est),
        "max_tail_bound_s": float(max_tail_bound),
        "total_evaluations": int(total_evals),
        "converged": True,
        "policy_version": policy.schema_version,
    }
    if implementation == CRPS_IMPLEMENTATION_VERSION_B4:
        # Present only under the b4 implementation id, so legacy reports are unchanged.
        fallback_rows = routine_counts[CRPS_ROUTINE_FALLBACK]
        diag["crps_routine_counts"] = dict(routine_counts)
        diag["crps_fallback_rows"] = int(fallback_rows)
        diag["crps_fallback_flagged"] = fallback_rows > 0
    if any(k is not None for k in keep_by_run.values()):
        # Present only when at least one run was subsampled, so earlier reports are unchanged.
        diag["online_crps_subsample"] = crps_subsample_block(
            run_row_vals,
            {r: len(rows_e) for r, rows_e in by_run.items()},
            {r: 1.0 for r in by_run},
            label=f"selection|{model.family}",
        )
    return run_scores, mean_score, diag


# ---------------------------------------------------------------------------------------------
# v4 S5: mean-preservation rule (spec v4 S5; reference numerics Finding R4). A bias of a few
# percent in E[S] is amplified by 1 / (1 - rho) in the queue, so a kernel must reproduce the mean
# service time on SELECTION before it may be frozen.
# ---------------------------------------------------------------------------------------------

MEAN_PRESERVATION_BAND: tuple[float, float] = (0.97, 1.03)
MEAN_PRESERVATION_SCHEMA = "paper1-mean-preservation-v1"
MEAN_ELIGIBLE = "ELIGIBLE"
MEAN_ELIGIBLE_AFTER_SMEARING = "ELIGIBLE_AFTER_SMEARING"
MEAN_NOT_QUALIFIED = "NOT_QUALIFIED"


def _oracle_mean_s(model: ServiceModel, row: Mapping[str, Any]) -> float:
    x: dict[str, object] = {
        "input_tokens": int(row["input_tokens"]),
        "task_class": str(row.get("task_class", default_task_class(model.task_classes))),
        "generation_mode": str(row.get("generation_mode", "NATURAL_EOS")),
    }
    if family_parts(model.family)[1]:
        x["rho_target"] = row.get("rho_target")
    z = {"c_adm": int(row["c_adm"]), "q_adm": int(row.get("q_adm", 0))}
    n_obs = validate_output_token_count(row["output_tokens"])
    return float(distribution_moments(service_distribution_spec(model, x, z, n_obs))[0])


def mean_preservation_check(
    model: ServiceModel,
    selection: Sequence[Mapping[str, Any]],
) -> dict[str, object]:
    """Ratio of predicted to observed mean service time on SELECTION, per run, with a t interval.

    ``ratio_by_load`` repeats the per-run ratios grouped by the rows' ``rho_target`` (key ``"0.40"``
    etc., ``"NONE"`` without a load, ``"MIXED"`` for a run with several), with their run ids.

    For run r the ratio is sum_i E[S | x_i, z_i, N_i] / sum_i S_i (oracle N: the kernel alone is
    checked). The 95 % interval is the per-seed t interval over runs; the kernel is eligible when
    the whole interval lies inside ``MEAN_PRESERVATION_BAND``. Fewer runs than the decision
    minimum give no interval and therefore no eligibility.
    """
    from analysis.main.uncertainty import per_seed_t_interval

    if not selection:
        raise ValueError("selection records must not be empty")
    require_split(selection, "SELECTION", caller="mean_preservation_check")
    pred: dict[str, list[float]] = defaultdict(list)
    obs: dict[str, list[float]] = defaultdict(list)
    for row in selection:
        s_obs = _require_strict_float(row.get("service_s"), "service_s")
        if s_obs <= 0.0:
            raise ValueError(f"selection row service_s must be > 0, got {s_obs}")
        run_id = str(row.get("run_id", "default"))
        pred[run_id].append(_oracle_mean_s(model, row))
        obs[run_id].append(s_obs)
    ratios = {run: math.fsum(pred[run]) / math.fsum(obs[run]) for run in sorted(pred)}
    interval = per_seed_t_interval(ratios)
    # Reviewer ruling 2026-12-07 C.5 (audit §4): the same per-run ratios grouped by the rows'
    # planned load, reported only; eligibility and the interval above are unchanged.
    loads_by_run: dict[str, set[str]] = defaultdict(set)
    for row in selection:
        rho = row.get("rho_target")
        loads_by_run[str(row.get("run_id", "default"))].add("NONE" if rho is None else f"{float(rho):.2f}")
    ratio_by_load: dict[str, dict[str, float]] = defaultdict(dict)
    for run, ratio in ratios.items():
        keys = loads_by_run[run]
        ratio_by_load[next(iter(keys)) if len(keys) == 1 else "MIXED"][run] = ratio
    low, high = MEAN_PRESERVATION_BAND
    eligible = (
        interval.lower is not None
        and interval.upper is not None
        and low <= interval.lower
        and interval.upper <= high
    )
    return {
        "family": model.family,
        "ratio_by_run": ratios,
        "ratio_by_load": {load: dict(runs) for load, runs in sorted(ratio_by_load.items())},
        "ratio": interval.point,
        "ci95": None if interval.lower is None else [interval.lower, interval.upper],
        "n_runs": interval.n_clusters,
        "flags": list(interval.flags),
        "band": [low, high],
        "eligible": bool(eligible),
    }


def duan_mean_scale(model: ServiceModel, train: Sequence[Mapping[str, Any]]) -> float:
    """Duan (1983) smearing factor on TRAIN: mean of S_i / E_model[S | x_i, z_i, N_i].

    Multiplying the kernel's location by this factor makes its mean reproduce the TRAIN mean
    without a distributional assumption on the residuals. TRAIN only; SELECTION is refused.
    """
    if not train:
        raise ValueError("train records must not be empty")
    require_split(train, "TRAIN", caller="duan_mean_scale")
    ratios = [float(row["service_s"]) / _oracle_mean_s(model, row) for row in train]
    scale = math.fsum(ratios) / len(ratios)
    if not math.isfinite(scale) or scale <= 0.0:
        raise ValueError(f"invalid smearing factor {scale!r}")
    return scale


def apply_mean_scale(model: ServiceModel, scale: float) -> ServiceModel:
    """Return the kernel with every service time multiplied by ``scale`` (intercept + ln scale).

    For the log-location families (lognormal median, gamma mean, Weibull scale) this rescales
    the whole conditional law and keeps its shape. The empirical family has no location weights.
    """
    if not math.isfinite(scale) or scale <= 0.0:
        raise ValueError(f"invalid mean scale {scale!r}")
    if model.family == "empirical":
        raise ValueError("the empirical family has no location to rescale")
    shift = math.log(scale)
    return replace(
        model,
        weights_fixed=(model.weights_fixed[0] + shift, *model.weights_fixed[1:]),
        weights_natural=(model.weights_natural[0] + shift, *model.weights_natural[1:]),
    )


def select_service_family_v4(
    train: Sequence[Mapping[str, Any]],
    selection: Sequence[Mapping[str, Any]],
    *,
    families: Sequence[str],
    contract: AnalysisContract | None = None,
    length_model: LengthModel | None = None,
    crps_policy: CrpsPolicy = _DEFAULT_CRPS_POLICY,
    crps_implementation: str = CRPS_IMPLEMENTATION_VERSION_B4,
    train_rho: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[SelectionReport | None, dict[str, object]]:
    """CRPS selection restricted to mean-preserving kernels (pre-declared rule, spec v4 S5).

    ``train_rho`` (DR-2 R4.4 point 1; record 2 of 2026-12-07 §3.2; Plan D Task 2): every ``*_rho``
    candidate is fitted, and its Duan factor estimated, on these rows (the model's OPEN-DEV TRAIN
    rows); every other candidate on ``train``. A ``*_rho`` candidate without ``train_rho``, or with an
    empty one, is refused before the candidate loop instead of ending as a fit failure.

    1. Every candidate is fitted on TRAIN and checked on SELECTION; selection by CRPS runs over
       the eligible candidates only.
    2. If none is eligible, each candidate gets a Duan smearing factor estimated on TRAIN, is
       re-checked on SELECTION, and the best-CRPS corrected candidate among the eligible wins.
    3. If still none is eligible there is no kernel: status ``NOT_QUALIFIED`` (M3 is descriptive
       only and excluded from H2) and the report is ``None``.
    The second element is the record to store in the freeze receipt.
    """
    if crps_implementation not in CRPS_IMPLEMENTATIONS:
        raise ValueError(unknown_crps_implementation_message(crps_implementation))
    cfg = contract or v4_contract()
    require_v4_contract(cfg, caller="select_service_family_v4")
    if not families:
        raise ValueError("families must not be empty")
    if not train:
        # Reviewer ruling 2026-12-07 C.2 (audit §4 A2): an empty TRAIN set must not end as a
        # silent NOT_QUALIFIED through the per-candidate failure catch below.
        raise ValueError("select_service_family_v4: TRAIN rows must not be empty")
    require_split(train, "TRAIN", caller="select_service_family_v4")
    require_split(selection, "SELECTION", caller="select_service_family_v4")
    order = tuple(str(f) for f in families)
    rho_families = [f for f in order if family_parts(f)[1]]
    if rho_families:
        if train_rho is None:
            raise ValueError(
                f"select_service_family_v4: the *_rho candidates {rho_families} are fitted on "
                "train_rho (DR-2 R4.4 point 1), the OPEN-DEV TRAIN rows of the model; none given"
            )
        if not train_rho:
            raise ValueError("select_service_family_v4: train_rho rows must not be empty (DR-2 R4.4 point 1)")
        require_split(train_rho, "TRAIN", caller="select_service_family_v4(train_rho)")
        # Reviewer ruling 2026-12-08 (second) Q20: a missing or mixed model_id in the TRAIN rows of
        # a *_rho candidate is a data error; selection stops here instead of recording the
        # candidate in candidate_failures and continuing.
        rho_model_ids = {r.get("model_id") for r in train_rho}
        if len(rho_model_ids) != 1 or None in rho_model_ids:
            raise ValueError(
                "select_service_family_v4: the train_rho rows of the *_rho candidates must carry one "
                f"model_id; got {sorted(map(repr, rho_model_ids))} (data error, selection stopped; "
                "reviewer ruling 2026-12-08 Q20)"
            )
        # Reviewer ruling 2026-12-08 (third) Q29 (F5): a single model_id without a signed rho_nom
        # clamp interval is a data error too; selection stops (no candidate_failures entry).
        (rho_model_id,) = rho_model_ids
        if not isinstance(rho_model_id, str) or rho_model_id not in RHO_NOM_CLAMP_BY_MODEL:
            raise ValueError(
                f"select_service_family_v4: the train_rho rows carry the unrecognised model_id {rho_model_id!r} "
                f"(signed clamp intervals: {sorted(RHO_NOM_CLAMP_BY_MODEL)}); data error, selection stopped "
                "(reviewer ruling 2026-12-08 Q29)"
            )

    # Reviewer ruling 2026-12-08 (third) Q31 (F7): *_rho candidates whose train_rho rows do not span the
    # signed rho_nom interval are excluded with a reason (never a crash at freeze); the others go on.
    excluded: dict[str, str] = {}
    range_check: dict[str, Any] | None = None
    if rho_families:
        (rho_model,) = {r.get("model_id") for r in train_rho}  # type: ignore[union-attr]
        range_reason, range_check = rho_nom_range_exclusion(train_rho, str(rho_model))  # type: ignore[arg-type]
        if range_reason is not None:
            excluded = dict.fromkeys(rho_families, range_reason)
        range_check["excluded"] = list(excluded)

    def fit_rows(fam: str) -> Sequence[Mapping[str, Any]]:
        return train_rho if family_parts(fam)[1] and train_rho is not None else train

    models: dict[str, ServiceModel] = {}
    failures: dict[str, str] = {}
    checks: dict[str, dict[str, object]] = {}
    for fam in order:
        if fam in excluded:
            failures[fam] = excluded[fam]
            continue
        try:
            models[fam] = fit_service(fit_rows(fam), fam, cfg)
            checks[fam] = mean_preservation_check(models[fam], selection)
        except (FinalSplitLeakageError, SplitIsolationError, FutureFeatureLeakageError):
            raise
        except (ValueError, ZeroDivisionError, OverflowError) as exc:
            failures[fam] = str(exc)
            models.pop(fam, None)
    record: dict[str, object] = {
        "schema_version": MEAN_PRESERVATION_SCHEMA,
        "band": list(MEAN_PRESERVATION_BAND),
        "candidate_order": list(order),
        "candidate_failures": dict(failures),
        "checks": checks,
        "correction_estimated_on": "TRAIN",
    }
    # Reviewer ruling 2026-12-05 B point 7: every candidate is listed with a status.
    kernel_status: dict[str, str] = {
        f: EXCLUDED_RHO_NOM_RANGE if f in excluded else "FIT_FAILED" if f in failures
        else ("ELIGIBLE" if checks[f]["eligible"] else "NOT_MEAN_PRESERVING")
        for f in order
    }
    record["kernel_status"] = kernel_status
    if range_check is not None:
        record["rho_nom_range_check"] = range_check
    eligible = tuple(f for f in order if f in checks and checks[f]["eligible"])
    if eligible:
        report = select_service_family(
            train, selection, families=eligible, contract=cfg,
            length_model=length_model, crps_policy=crps_policy,
            crps_implementation=crps_implementation, train_rho=train_rho,
        )
        record.update(status=MEAN_ELIGIBLE, eligible_families=list(eligible),
                      winning_family=report.winning_family, mean_scale=None)
        return report, record

    corrected: dict[str, ServiceModel] = {}
    scales: dict[str, float] = {}
    corrected_checks: dict[str, dict[str, object]] = {}
    for fam, model in models.items():
        if fam == "empirical":
            continue
        scales[fam] = duan_mean_scale(model, fit_rows(fam))
        corrected[fam] = apply_mean_scale(model, scales[fam])
        corrected_checks[fam] = mean_preservation_check(corrected[fam], selection)
    record.update(smearing_scale_by_family=scales, checks_after_smearing=corrected_checks)
    eligible_after = tuple(f for f in order if f in corrected_checks and corrected_checks[f]["eligible"])
    for fam, chk in corrected_checks.items():
        kernel_status[fam] = (
            "ELIGIBLE_AFTER_SMEARING" if chk["eligible"] else "NOT_MEAN_PRESERVING_AFTER_SMEARING"
        )
    if not eligible_after:
        record.update(status=MEAN_NOT_QUALIFIED, eligible_families=[], winning_family=None,
                      mean_scale=None)
        return None, record

    by_run: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in selection:
        by_run[str(row.get("run_id", "default"))].append(row)
    per_run: dict[str, dict[str, float]] = {}
    mean_crps: dict[str, float] = {}
    diagnostics: dict[str, dict[str, object]] = {}
    for fam in eligible_after:
        per_run[fam], mean_crps[fam], diagnostics[fam] = _score_fitted_family_on_selection(
            corrected[fam], by_run, length_model=length_model, policy=crps_policy,
            implementation=crps_implementation,
        )
    order_index = {fam: idx for idx, fam in enumerate(eligible_after)}
    best = min(
        mean_crps,
        key=lambda f: (round(mean_crps[f], 6), _COMPLEXITY_RANK.get(f, 99), order_index.get(f, 999)),
    )
    report = SelectionReport(
        winning_family=best,
        winning_model=corrected[best],
        mean_crps_by_family=mean_crps,
        candidate_failures=failures,
        per_run_crps_by_family=per_run,
        candidate_order=eligible_after,
        scoring_mode="ONLINE" if length_model is not None else "ORACLE",
        crps_policy=crps_policy,
        crps_implementation_version=crps_implementation,
        numerical_diagnostics_by_family=diagnostics,
        tie_break_policy="round_6_then_complexity_rank_then_candidate_order",
        aggregation_policy="mean_within_run_then_equal_run_mean",
    )
    record.update(status=MEAN_ELIGIBLE_AFTER_SMEARING, eligible_families=list(eligible_after),
                  winning_family=best, mean_scale=scales[best])
    return report, record


def _crosses_round6_boundary(mean_val: float, err_val: float) -> bool:
    if err_val <= 0.0:
        return False
    low_r = round(mean_val - err_val, 6)
    high_r = round(mean_val + err_val, 6)
    return low_r != high_r


def select_service_family(
    train: Sequence[Mapping[str, Any]],
    selection: Sequence[Mapping[str, Any]],
    *,
    families: Sequence[str] = ("token_linear", "lognormal", "gamma", "weibull"),
    contract: AnalysisContract | None = None,
    length_model: LengthModel | None = None,
    crps_policy: CrpsPolicy = _DEFAULT_CRPS_POLICY,
    crps_implementation: str = CRPS_IMPLEMENTATION_VERSION,
    train_rho: Sequence[Mapping[str, Any]] | None = None,
) -> SelectionReport:
    """Fit candidate service families on TRAIN and select by mean per-run CRPS on SELECTION.

    With ``train_rho`` (DR-2 R4.4 point 1; Plan D Task 2) the ``*_rho`` families are fitted on those
    rows; the default ``None`` fits every family on ``train`` exactly as before.
    """
    if crps_implementation not in CRPS_IMPLEMENTATIONS:
        raise ValueError(unknown_crps_implementation_message(crps_implementation))
    cfg = contract or AnalysisContract()
    if not selection:
        raise ValueError("selection records must not be empty")
    if not families:
        raise ValueError("families must not be empty")
    if not isinstance(crps_policy, CrpsPolicy):
        raise TypeError("crps_policy must be a CrpsPolicy")

    require_split(train, "TRAIN", caller="select_service_family")
    require_split(selection, "SELECTION", caller="select_service_family")
    if train_rho is not None:
        require_split(train_rho, "TRAIN", caller="select_service_family(train_rho)")

    by_run: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in selection:
        by_run[str(row.get("run_id", "default"))].append(row)

    models: dict[str, ServiceModel] = {}
    per_run_crps: dict[str, dict[str, float]] = {}
    mean_crps: dict[str, float] = {}
    failures: dict[str, str] = {}
    diagnostics: dict[str, dict[str, object]] = {}
    candidate_order = tuple(str(f) for f in families)

    for fam in candidate_order:
        try:
            model = fit_service(
                train_rho if train_rho is not None and family_parts(fam)[1] else train, fam, cfg
            )
        except (FinalSplitLeakageError, SplitIsolationError, FutureFeatureLeakageError):
            raise
        except (ValueError, ZeroDivisionError, OverflowError) as exc:
            failures[fam] = str(exc)
            continue

        try:
            run_scores, fam_mean, fam_diag = _score_fitted_family_on_selection(
                model,
                by_run,
                length_model=length_model,
                policy=crps_policy,
                implementation=crps_implementation,
            )
        except (CrpsNumericalError, UnsupportedTailContractError) as exc:
            raise CrpsNumericalError(
                f"NUMERICAL_SELECTION_UNRESOLVED for fitted candidate family {fam!r}: {exc}"
            ) from exc

        if (
            {"adaptive_simpson_mixture", B4_METHOD} & set(fam_diag["methods"])
            and _crosses_round6_boundary(fam_mean, float(fam_diag["max_error_estimate_s"]))
        ):
            tighter_policy = CrpsPolicy(
                schema_version=crps_policy.schema_version,
                abs_tol_s=max(1e-12, crps_policy.abs_tol_s * 0.1),
                rel_tol=max(1e-12, crps_policy.rel_tol * 0.1),
                max_evaluations=crps_policy.max_evaluations,
                max_depth=crps_policy.max_depth,
                max_tail_doublings=crps_policy.max_tail_doublings,
                selection_abs_cap_s=max(1e-12, crps_policy.selection_abs_cap_s * 0.1),
            )
            try:
                run_scores, fam_mean, fam_diag = _score_fitted_family_on_selection(
                    model,
                    by_run,
                    length_model=length_model,
                    policy=tighter_policy,
                    implementation=crps_implementation,
                )
            except (CrpsNumericalError, UnsupportedTailContractError) as exc:
                raise CrpsNumericalError(
                    f"NUMERICAL_SELECTION_UNRESOLVED on refinement retry for family {fam!r}: {exc}"
                ) from exc
            if _crosses_round6_boundary(fam_mean, float(fam_diag["max_error_estimate_s"])):
                raise CrpsNumericalError(
                    f"NUMERICAL_SELECTION_UNRESOLVED: family {fam!r} error {fam_diag['max_error_estimate_s']:.3e} crosses 6-decimal selection boundary around {fam_mean:.9f}"
                )

        models[fam] = model
        per_run_crps[fam] = run_scores
        mean_crps[fam] = fam_mean
        diagnostics[fam] = fam_diag

    if not mean_crps:
        raise ValueError(f"all candidate service families failed: {failures}")

    order_index = {fam: idx for idx, fam in enumerate(candidate_order)}
    best_family = min(
        mean_crps,
        key=lambda f: (round(mean_crps[f], 6), _COMPLEXITY_RANK.get(f, 99), order_index.get(f, 999)),
    )
    scoring_mode = "ONLINE" if length_model is not None else "ORACLE"
    return SelectionReport(
        winning_family=best_family,
        winning_model=models[best_family],
        mean_crps_by_family=mean_crps,
        candidate_failures=failures,
        per_run_crps_by_family=per_run_crps,
        candidate_order=candidate_order,
        scoring_mode=scoring_mode,
        crps_policy=crps_policy,
        crps_implementation_version=crps_implementation,
        numerical_diagnostics_by_family=diagnostics,
        tie_break_policy="round_6_then_complexity_rank_then_candidate_order",
        aggregation_policy="mean_within_run_then_equal_run_mean",
    )


def _contract_to_payload(contract: AnalysisContract, label: str) -> dict[str, object]:
    if not isinstance(contract, AnalysisContract):
        raise ManifestIntegrityError(f"{label} must be an AnalysisContract")
    if not isinstance(contract.schema_version, str) or not contract.schema_version:
        raise ManifestIntegrityError(f"{label}.schema_version must be a non-empty string")
    if contract.schema_version == ANALYSIS_CONTRACT_V2:
        if contract.task_classes:
            raise ManifestIntegrityError(
                f"{label}: a {ANALYSIS_CONTRACT_V2} contract has no task classes"
            )
    elif not contract.task_classes or not all(
        isinstance(tc, str) and tc for tc in contract.task_classes
    ):
        raise ManifestIntegrityError(f"{label}.task_classes must be non-empty strings")
    l2_pen = _require_strict_float(contract.l2_penalty, f"{label}.l2_penalty")
    max_iter = _require_strict_int(contract.max_iter, f"{label}.max_iter", minimum=1)
    lr = _require_strict_float(contract.learning_rate, f"{label}.learning_rate")
    tol = _require_strict_float(contract.tol, f"{label}.tol")
    min_disp = _require_strict_float(contract.min_dispersion, f"{label}.min_dispersion")
    max_disp = _require_strict_float(contract.max_dispersion, f"{label}.max_dispersion")
    if l2_pen < 0.0 or lr <= 0.0 or tol <= 0.0 or min_disp <= 0.0 or max_disp < min_disp:
        raise ManifestIntegrityError(f"{label} numeric fields out of valid domain")
    return {
        "schema_version": contract.schema_version,
        "l2_penalty": l2_pen,
        "max_iter": max_iter,
        "learning_rate": lr,
        "tol": tol,
        "task_classes": list(contract.task_classes),
        "min_dispersion": min_disp,
        "max_dispersion": max_disp,
    }


def _contract_from_payload(payload: Mapping[str, object], label: str) -> AnalysisContract:
    if not isinstance(payload, Mapping):
        raise ManifestIntegrityError(f"{label} must be a mapping")
    expected_keys = {
        "schema_version",
        "l2_penalty",
        "max_iter",
        "learning_rate",
        "tol",
        "task_classes",
        "min_dispersion",
        "max_dispersion",
    }
    if set(payload.keys()) != expected_keys:
        raise ManifestIntegrityError(f"{label} keys mismatch: {sorted(payload.keys())}")
    tasks = payload["task_classes"]
    if not isinstance(tasks, list):
        raise ManifestIntegrityError(f"{label}.task_classes must be a list")
    contract = AnalysisContract(
        schema_version=str(payload["schema_version"]),
        l2_penalty=_require_strict_float(payload["l2_penalty"], f"{label}.l2_penalty"),
        max_iter=_require_strict_int(payload["max_iter"], f"{label}.max_iter", minimum=1),
        learning_rate=_require_strict_float(payload["learning_rate"], f"{label}.learning_rate"),
        tol=_require_strict_float(payload["tol"], f"{label}.tol"),
        task_classes=tuple(str(x) for x in tasks),
        min_dispersion=_require_strict_float(payload["min_dispersion"], f"{label}.min_dispersion"),
        max_dispersion=_require_strict_float(payload["max_dispersion"], f"{label}.max_dispersion"),
    )
    _contract_to_payload(contract, label)
    return contract


def _validate_contracts_compatible(
    service_contract: AnalysisContract,
    length_contract: AnalysisContract,
) -> None:
    _contract_to_payload(service_contract, "service_model.contract")
    _contract_to_payload(length_contract, "length_model.contract")
    if service_contract.schema_version != length_contract.schema_version:
        raise ManifestIntegrityError(
            "service_model.contract and length_model.contract disagree on schema_version"
        )
    if service_contract.task_classes != length_contract.task_classes:
        raise ManifestIntegrityError(
            "service_model.contract and length_model.contract disagree on task_classes"
        )


def build_default_feature_policy(
    service_contract: AnalysisContract = _DEFAULT_CONTRACT,
    length_contract: AnalysisContract = _DEFAULT_CONTRACT,
) -> dict[str, object]:
    """Build canonical T8 feature policy dictionary from verified analysis contracts."""
    _validate_contracts_compatible(service_contract, length_contract)
    if contract_is_v4(service_contract):
        return {
            "ordered_service_base_features": [
                "intercept",
                "log1p_input_tokens",
                "log1p_output_tokens",
                "log_c_adm",
            ],
            "ordered_service_rho_feature": "log_rho_nom",
            "ordered_service_q_feature": "log1p_q_adm",
            "service_feature_order": "base, then log_rho_nom (*_rho), then log1p_q_adm (*_q)",
            "rho_nom_clamp": {m: list(c) for m, c in sorted(RHO_NOM_CLAMP_BY_MODEL.items())},
            "ordered_length_features": ["log1p_step_n", "log1p_input_tokens"],
            "length_weight_order": ["intercept", "log1p_step_n", "log1p_input_tokens"],
            "task_classes": [],
            "numeric_clamps": {
                "eta_min": -20.0,
                "eta_max": 20.0,
                "service_sigma_floor": 0.05,
                "token_linear_sigma": 0.15,
                "gamma_shape_floor": 0.5,
                "weibull_shape_floor": 0.5,
                "weibull_scale_floor": 1e-9,
            },
            "mode_mapping": {
                "FIXED_LENGTH": "weights_fixed",
                "NATURAL_EOS": "weights_natural",
            },
            "cap_semantics": "FIXED_LENGTH_POINT_MASS_AT_M_NATURAL_EOS_CAPPED_HAZARD_PMF_ON_0_TO_M",
            "prediction_information_boundary": "NO_ACTUAL_OUTPUT_TOKENS_IN_ONLINE_SCORING_NO_WAIT_OR_TOTAL_LATENCY",
        }
    service_task_features = [f"task_{tc}" for tc in service_contract.task_classes]
    length_task_features = [f"task_{tc}" for tc in length_contract.task_classes]
    return {
        "ordered_service_base_features": [
            "intercept",
            "log1p_input_tokens",
            "log1p_output_tokens",
            "log_c_adm",
            *service_task_features,
        ],
        "ordered_service_q_feature": "log1p_q_adm",
        "ordered_length_features": [
            "log1p_step_n",
            "log1p_input_tokens",
            "log1p_output_max_tokens",
            "log_c_adm",
            *length_task_features,
        ],
        "length_weight_order": [
            "intercept",
            "log1p_step_n",
            "log1p_input_tokens",
            "log1p_output_max_tokens",
            "log_c_adm",
            *length_task_features,
        ],
        "task_classes": list(service_contract.task_classes),
        "task_class_aliases": dict(_TASK_CLASS_ALIASES),
        "numeric_clamps": {
            "eta_min": -20.0,
            "eta_max": 20.0,
            "service_sigma_floor": 0.05,
            "token_linear_sigma": 0.15,
            "gamma_shape_floor": 0.5,
            "weibull_shape_floor": 0.5,
            "weibull_scale_floor": 1e-9,
        },
        "mode_mapping": {
            "FIXED_LENGTH": "weights_fixed",
            "NATURAL_EOS": "weights_natural",
        },
        "cap_semantics": "FIXED_LENGTH_POINT_MASS_AT_M_NATURAL_EOS_CAPPED_HAZARD_PMF_ON_0_TO_M",
        "prediction_information_boundary": "NO_ACTUAL_OUTPUT_TOKENS_IN_ONLINE_SCORING_NO_WAIT_OR_TOTAL_LATENCY",
    }


def _service_model_to_payload(model: ServiceModel, label: str = "service_model") -> dict[str, object]:
    if not isinstance(model, ServiceModel):
        raise ManifestIntegrityError(f"{label} must be a ServiceModel")
    if not isinstance(model.family, str) or model.family not in _COMPLEXITY_RANK:
        raise ManifestIntegrityError(f"{label}.family unsupported: {model.family!r}")
    if not isinstance(model.uses_q_adm, bool):
        raise ManifestIntegrityError(f"{label}.uses_q_adm must be bool")
    _, model_uses_rho, expected_uses_q = family_parts(model.family)
    if model_uses_rho and model.contract.schema_version != ANALYSIS_CONTRACT_V2:
        raise ManifestIntegrityError(
            f"{label}.family={model.family!r} requires a {ANALYSIS_CONTRACT_V2} contract"
        )
    if model.uses_q_adm != expected_uses_q:
        raise ManifestIntegrityError(
            f"{label}.uses_q_adm={model.uses_q_adm} inconsistent with family={model.family!r}"
        )
    contract_payload = _contract_to_payload(model.contract, f"{label}.contract")
    if tuple(model.task_classes) != tuple(model.contract.task_classes):
        raise ManifestIntegrityError(
            f"{label}.task_classes {tuple(model.task_classes)} != contract.task_classes {tuple(model.contract.task_classes)}"
        )
    expected_dim = (
        4 + len(model.task_classes) + (1 if model_uses_rho else 0) + (1 if model.uses_q_adm else 0)
    )
    w_fixed = [_require_strict_float(w, f"{label}.weights_fixed") for w in model.weights_fixed]
    w_nat = [_require_strict_float(w, f"{label}.weights_natural") for w in model.weights_natural]
    if len(w_fixed) != expected_dim or len(w_nat) != expected_dim:
        raise ManifestIntegrityError(
            f"{label} weight lengths ({len(w_fixed)}, {len(w_nat)}) != expected {expected_dim}"
        )
    disp = _require_strict_float(model.dispersion, f"{label}.dispersion")
    if disp < model.contract.min_dispersion or disp > model.contract.max_dispersion or disp <= 0.0:
        raise ManifestIntegrityError(
            f"{label}.dispersion={disp} out of contract bounds [{model.contract.min_dispersion}, {model.contract.max_dispersion}]"
        )
    samples = [_require_strict_float(s, f"{label}.empirical_samples") for s in model.empirical_samples]
    if not samples or any(s <= 0.0 for s in samples):
        raise ManifestIntegrityError(f"{label}.empirical_samples must be non-empty and strictly positive")

    payload: dict[str, object] = {
        "family": model.family,
        "weights_fixed": w_fixed,
        "weights_natural": w_nat,
        "dispersion": disp,
        "empirical_samples": samples,
        "uses_q_adm": model.uses_q_adm,
        "task_classes": list(model.task_classes),
        "contract": contract_payload,
    }
    # Reviewer ruling 2026-12-08 Q13: only a *_rho kernel carries the key, so the payload (and
    # digest) of every other kernel, and of every manifest frozen before, is unchanged.
    if model_uses_rho:
        payload["rho_nom_clamp"] = list(_require_signed_rho_clamp(model.rho_nom_clamp, label))
    elif model.rho_nom_clamp is not None:
        raise ManifestIntegrityError(
            f"{label}.rho_nom_clamp must be None for family={model.family!r} (no ln rho_nom column)"
        )
    return payload


def _require_signed_rho_clamp(value: object, label: str) -> tuple[float, float]:
    """A *_rho kernel's clamp interval must be one of the signed per-model values (record 1 §5b)."""
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ManifestIntegrityError(
            f"{label}.rho_nom_clamp of a *_rho kernel must be a (lower, upper) pair, got {value!r}"
        )
    pair = (
        _require_strict_float(value[0], f"{label}.rho_nom_clamp"),
        _require_strict_float(value[1], f"{label}.rho_nom_clamp"),
    )
    if pair not in set(RHO_NOM_CLAMP_BY_MODEL.values()):
        raise ManifestIntegrityError(
            f"{label}.rho_nom_clamp {list(pair)} is not a signed per-model interval "
            f"{ {m: list(c) for m, c in sorted(RHO_NOM_CLAMP_BY_MODEL.items())} }"
        )
    return pair


def _service_model_from_payload(
    payload: Mapping[str, object],
    label: str = "service_model",
) -> ServiceModel:
    if not isinstance(payload, Mapping):
        raise ManifestIntegrityError(f"{label} must be a mapping")
    expected_keys = {
        "family",
        "weights_fixed",
        "weights_natural",
        "dispersion",
        "empirical_samples",
        "uses_q_adm",
        "task_classes",
        "contract",
    }
    family_uses_rho = isinstance(payload.get("family"), str) and family_parts(str(payload["family"]))[1]
    if family_uses_rho:
        if "rho_nom_clamp" not in payload:
            raise ManifestIntegrityError(
                f"{label}: a *_rho kernel without rho_nom_clamp is refused (reviewer ruling 2026-12-08 Q13)"
            )
        expected_keys = expected_keys | {"rho_nom_clamp"}
    elif "rho_nom_clamp" in payload:
        raise ManifestIntegrityError(f"{label}.rho_nom_clamp is only allowed for a *_rho kernel")
    if set(payload.keys()) != expected_keys:
        raise ManifestIntegrityError(f"{label} keys mismatch: {sorted(payload.keys())}")
    if (
        not isinstance(payload["weights_fixed"], list)
        or not isinstance(payload["weights_natural"], list)
        or not isinstance(payload["empirical_samples"], list)
        or not isinstance(payload["task_classes"], list)
    ):
        raise ManifestIntegrityError(f"{label} array fields must be lists")
    if not isinstance(payload["uses_q_adm"], bool):
        raise ManifestIntegrityError(f"{label}.uses_q_adm must be bool")
    contract = _contract_from_payload(payload["contract"], f"{label}.contract")  # type: ignore[arg-type]
    model = ServiceModel(
        family=str(payload["family"]),
        weights_fixed=tuple(
            _require_strict_float(w, f"{label}.weights_fixed") for w in payload["weights_fixed"]
        ),
        weights_natural=tuple(
            _require_strict_float(w, f"{label}.weights_natural") for w in payload["weights_natural"]
        ),
        dispersion=_require_strict_float(payload["dispersion"], f"{label}.dispersion"),
        empirical_samples=tuple(
            _require_strict_float(s, f"{label}.empirical_samples")
            for s in payload["empirical_samples"]
        ),
        uses_q_adm=bool(payload["uses_q_adm"]),
        task_classes=tuple(str(t) for t in payload["task_classes"]),
        contract=contract,
        rho_nom_clamp=(
            _require_signed_rho_clamp(payload["rho_nom_clamp"], label) if family_uses_rho else None
        ),
    )
    _service_model_to_payload(model, label)
    return model


def _length_model_to_payload(model: LengthModel, label: str = "length_model") -> dict[str, object]:
    if not isinstance(model, LengthModel):
        raise ManifestIntegrityError(f"{label} must be a LengthModel")
    if not isinstance(model.converged, bool):
        raise ManifestIntegrityError(f"{label}.converged must be bool")
    iterations = _require_strict_int(model.iterations, f"{label}.iterations", minimum=0)
    contract_payload = _contract_to_payload(model.contract, f"{label}.contract")
    if tuple(model.task_classes) != tuple(model.contract.task_classes):
        raise ManifestIntegrityError(
            f"{label}.task_classes {tuple(model.task_classes)} != contract.task_classes {tuple(model.contract.task_classes)}"
        )
    # Gap 1 (Option 1-A, 2026-11-09 §1.2): log1p(step_n), log1p(input_tokens), log(c_adm) + task one-hots.
    feat_dim = hazard_feature_count(model.contract)
    weights = [_require_strict_float(w, f"{label}.weights") for w in model.weights]
    means = [_require_strict_float(m, f"{label}.feature_means") for m in model.feature_means]
    stds = [_require_strict_float(s, f"{label}.feature_stds") for s in model.feature_stds]
    if len(weights) != 1 + feat_dim or len(means) != feat_dim or len(stds) != feat_dim:
        raise ManifestIntegrityError(
            f"{label} vector lengths (weights={len(weights)}, means={len(means)}, stds={len(stds)}) invalid for feat_dim={feat_dim}"
        )
    if any(s <= 0.0 for s in stds):
        raise ManifestIntegrityError(f"{label}.feature_stds must all be > 0")
    return {
        "weights": weights,
        "feature_means": means,
        "feature_stds": stds,
        "task_classes": list(model.task_classes),
        "converged": model.converged,
        "iterations": iterations,
        "contract": contract_payload,
    }


def _length_model_from_payload(
    payload: Mapping[str, object],
    label: str = "length_model",
) -> LengthModel:
    if not isinstance(payload, Mapping):
        raise ManifestIntegrityError(f"{label} must be a mapping")
    expected_keys = {
        "weights",
        "feature_means",
        "feature_stds",
        "task_classes",
        "converged",
        "iterations",
        "contract",
    }
    if set(payload.keys()) != expected_keys:
        raise ManifestIntegrityError(f"{label} keys mismatch: {sorted(payload.keys())}")
    if (
        not isinstance(payload["weights"], list)
        or not isinstance(payload["feature_means"], list)
        or not isinstance(payload["feature_stds"], list)
        or not isinstance(payload["task_classes"], list)
    ):
        raise ManifestIntegrityError(f"{label} vector fields must be lists")
    if not isinstance(payload["converged"], bool):
        raise ManifestIntegrityError(f"{label}.converged must be bool")
    contract = _contract_from_payload(payload["contract"], f"{label}.contract")  # type: ignore[arg-type]
    model = LengthModel(
        weights=tuple(_require_strict_float(w, f"{label}.weights") for w in payload["weights"]),
        feature_means=tuple(
            _require_strict_float(m, f"{label}.feature_means") for m in payload["feature_means"]
        ),
        feature_stds=tuple(
            _require_strict_float(s, f"{label}.feature_stds") for s in payload["feature_stds"]
        ),
        task_classes=tuple(str(t) for t in payload["task_classes"]),
        converged=bool(payload["converged"]),
        iterations=_require_strict_int(payload["iterations"], f"{label}.iterations", minimum=0),
        contract=contract,
    )
    _length_model_to_payload(model, label)
    return model


# Plan D Task 6 (DR-2 R4.6; index ruling 2026-12-05, 3B manifest CARRIED_FROM_7B; reviewer ruling
# 2026-12-08 Q27): the 3B manifest carries the 7B SelectionReport verbatim except ``winning_model``
# (the 3B refit) and ``scoring_mode``; its selection_provenance names the parent 7B manifest and the
# digest of the carried fields, checked against the embedded report whenever the manifest is validated.
CARRIED_SCORING_MODE = "CARRIED_FROM_7B"
CARRIED_EVIDENCE_KIND = "CARRIED_FROM_7B_SELECTION"
PARENT_SELECTION_PROVENANCE_KEYS = ("parent_manifest_sha256", "parent_selection_report_sha256")
_CARRIED_REPORT_EXCLUDED = ("winning_model", "scoring_mode")


def carried_selection_report_sha256(report: SelectionReport) -> str:
    """Canonical SHA-256 of a SelectionReport payload without ``winning_model`` and ``scoring_mode``:
    the fields a 3B manifest carries from the 7B report. Equal for the 7B report and its carried copy,
    so the 3B manifest verifies its carried fields without the parent at hand."""
    payload = _selection_report_to_payload(report)
    return _canonical_payload_sha256({k: v for k, v in payload.items() if k not in _CARRIED_REPORT_EXCLUDED})


def _selection_report_to_payload(report: SelectionReport) -> dict[str, object]:
    if not isinstance(report, SelectionReport):
        raise ManifestIntegrityError("selection_report must be a SelectionReport")
    if not isinstance(report.winning_family, str) or report.winning_family not in _COMPLEXITY_RANK:
        raise ManifestIntegrityError(
            f"invalid selection_report.winning_family: {report.winning_family!r}"
        )
    winning_model_payload = _service_model_to_payload(
        report.winning_model, "selection_report.winning_model"
    )
    if report.winning_model.family != report.winning_family:
        raise ManifestIntegrityError(
            f"selection_report.winning_model.family={report.winning_model.family!r} != winning_family={report.winning_family!r}"
        )
    if not isinstance(report.mean_crps_by_family, Mapping) or not report.mean_crps_by_family:
        raise ManifestIntegrityError("selection_report.mean_crps_by_family must be non-empty")
    if not isinstance(report.per_run_crps_by_family, Mapping) or not report.per_run_crps_by_family:
        raise ManifestIntegrityError("selection_report.per_run_crps_by_family must be non-empty")
    if set(report.mean_crps_by_family.keys()) != set(report.per_run_crps_by_family.keys()):
        raise ManifestIntegrityError(
            "selection_report mean_crps_by_family and per_run_crps_by_family keys mismatch"
        )
    if report.winning_family not in report.mean_crps_by_family:
        raise ManifestIntegrityError(
            "selection_report.winning_family missing from mean_crps_by_family"
        )
    if report.winning_family in report.candidate_failures:
        raise ManifestIntegrityError(
            "selection_report.winning_family cannot be listed in candidate_failures"
        )

    mean_out: dict[str, float] = {}
    per_run_out: dict[str, dict[str, float]] = {}
    expected_runs: set[str] | None = None
    for fam, mean_val in report.mean_crps_by_family.items():
        if fam not in _COMPLEXITY_RANK:
            raise ManifestIntegrityError(f"unknown family in mean_crps_by_family: {fam!r}")
        m_f = _require_strict_float(mean_val, f"mean_crps_by_family[{fam}]")
        if m_f < 0.0:
            raise ManifestIntegrityError(f"negative mean CRPS for family {fam!r}: {m_f}")
        run_map = report.per_run_crps_by_family.get(fam)
        if not isinstance(run_map, Mapping) or not run_map:
            raise ManifestIntegrityError(
                f"per_run_crps_by_family[{fam}] must be a non-empty mapping"
            )
        if expected_runs is None:
            expected_runs = {str(k) for k in run_map}
        elif {str(k) for k in run_map} != expected_runs:
            raise ManifestIntegrityError(
                f"per_run_crps_by_family[{fam}] run IDs mismatch across families"
            )
        clean_runs: dict[str, float] = {}
        for r_id, r_val in run_map.items():
            if not isinstance(r_id, str) or not r_id:
                raise ManifestIntegrityError("selection run_id must be a non-empty string")
            rf = _require_strict_float(r_val, f"per_run_crps_by_family[{fam}][{r_id}]")
            if rf < 0.0:
                raise ManifestIntegrityError(f"negative per-run CRPS for {fam}/{r_id}: {rf}")
            clean_runs[r_id] = rf
        recomputed_mean = math.fsum(clean_runs.values()) / len(clean_runs)
        if abs(recomputed_mean - m_f) > 1e-12:
            raise ManifestIntegrityError(
                f"mean_crps_by_family[{fam}]={m_f} does not equal equal-run mean {recomputed_mean}"
            )
        mean_out[fam] = m_f
        per_run_out[fam] = clean_runs

    failures_out: dict[str, str] = {}
    for fam, reason in report.candidate_failures.items():
        if fam not in _COMPLEXITY_RANK:
            raise ManifestIntegrityError(f"unknown family in candidate_failures: {fam!r}")
        if fam in mean_out:
            raise ManifestIntegrityError(
                f"family {fam!r} present in both mean_crps_by_family and candidate_failures"
            )
        if not isinstance(reason, str) or not reason:
            raise ManifestIntegrityError(
                f"candidate_failures[{fam}] must be a non-empty string"
            )
        failures_out[fam] = reason

    cand_order = list(report.candidate_order) if report.candidate_order else list(mean_out.keys())
    if not all(isinstance(f, str) and f in _COMPLEXITY_RANK for f in cand_order):
        raise ManifestIntegrityError(f"invalid selection_report.candidate_order: {cand_order!r}")
    for fam in set(mean_out.keys()) | set(failures_out.keys()):
        if fam not in cand_order:
            raise ManifestIntegrityError(
                f"family {fam!r} missing from selection_report.candidate_order"
            )

    order_index = {fam: idx for idx, fam in enumerate(cand_order)}
    expected_winner = min(
        mean_out.keys(),
        key=lambda f: (round(mean_out[f], 6), _COMPLEXITY_RANK.get(f, 99), order_index.get(f, 999)),
    )
    if report.winning_family != expected_winner:
        raise ManifestIntegrityError(
            f"selection_report.winning_family={report.winning_family!r} violates tie-break winner {expected_winner!r}"
        )

    if report.scoring_mode not in ("ORACLE", "ONLINE", CARRIED_SCORING_MODE):
        raise ManifestIntegrityError(
            f"invalid selection_report.scoring_mode: {report.scoring_mode!r}"
        )
    if not isinstance(report.crps_policy, CrpsPolicy):
        raise ManifestIntegrityError("selection_report.crps_policy must be a CrpsPolicy")
    if report.crps_implementation_version not in CRPS_IMPLEMENTATIONS:
        retired = CRPS_IMPLEMENTATIONS_RETIRED.get(report.crps_implementation_version)
        raise ManifestIntegrityError(
            f"unsupported crps_implementation_version: {report.crps_implementation_version!r}"
            + (f" ({retired})" if retired else "")
        )
    if report.tie_break_policy != "round_6_then_complexity_rank_then_candidate_order":
        raise ManifestIntegrityError(f"unsupported tie_break_policy: {report.tie_break_policy!r}")
    if report.aggregation_policy != "mean_within_run_then_equal_run_mean":
        raise ManifestIntegrityError(f"unsupported aggregation_policy: {report.aggregation_policy!r}")

    return {
        "winning_family": report.winning_family,
        "winning_model": winning_model_payload,
        "mean_crps_by_family": mean_out,
        "per_run_crps_by_family": per_run_out,
        "candidate_failures": failures_out,
        "candidate_order": cand_order,
        "scoring_mode": report.scoring_mode,
        "crps_policy": report.crps_policy.to_payload(),
        "crps_implementation_version": str(report.crps_implementation_version),
        "numerical_diagnostics_by_family": _deep_normalize_json_value(
            report.numerical_diagnostics_by_family, "numerical_diagnostics_by_family"
        ),
        "tie_break_policy": report.tie_break_policy,
        "aggregation_policy": report.aggregation_policy,
    }


def _selection_report_from_payload(payload: Mapping[str, object]) -> SelectionReport:
    if not isinstance(payload, Mapping):
        raise ManifestIntegrityError("selection_report must be a mapping")
    expected_keys = {
        "winning_family",
        "winning_model",
        "mean_crps_by_family",
        "per_run_crps_by_family",
        "candidate_failures",
        "candidate_order",
        "scoring_mode",
        "crps_policy",
        "crps_implementation_version",
        "numerical_diagnostics_by_family",
        "tie_break_policy",
        "aggregation_policy",
    }
    if set(payload.keys()) != expected_keys:
        raise ManifestIntegrityError(f"selection_report keys mismatch: {sorted(payload.keys())}")
    winning_model = _service_model_from_payload(
        payload["winning_model"],  # type: ignore[arg-type]
        "selection_report.winning_model",
    )
    try:
        crps_policy = CrpsPolicy.from_payload(payload["crps_policy"])  # type: ignore[arg-type]
    except ValueError as exc:
        raise ManifestIntegrityError(f"invalid selection_report.crps_policy: {exc}") from exc
    cand_order_raw = payload["candidate_order"]
    if not isinstance(cand_order_raw, list):
        raise ManifestIntegrityError("selection_report.candidate_order must be a list")
    mean_raw = payload["mean_crps_by_family"]
    per_run_raw = payload["per_run_crps_by_family"]
    fail_raw = payload["candidate_failures"]
    diag_raw = payload["numerical_diagnostics_by_family"]
    if (
        not isinstance(mean_raw, Mapping)
        or not isinstance(per_run_raw, Mapping)
        or not isinstance(fail_raw, Mapping)
        or not isinstance(diag_raw, Mapping)
    ):
        raise ManifestIntegrityError("selection_report mapping fields must be objects")
    report = SelectionReport(
        winning_family=str(payload["winning_family"]),
        winning_model=winning_model,
        mean_crps_by_family={
            str(k): _require_strict_float(v, f"mean_crps_by_family[{k}]")
            for k, v in mean_raw.items()
        },
        candidate_failures={str(k): str(v) for k, v in fail_raw.items()},
        per_run_crps_by_family={
            str(k): {
                str(rk): _require_strict_float(rv, f"per_run_crps_by_family[{k}][{rk}]")
                for rk, rv in (v.items() if isinstance(v, Mapping) else ())
            }
            for k, v in per_run_raw.items()
        },
        candidate_order=tuple(str(x) for x in cand_order_raw),
        scoring_mode=str(payload["scoring_mode"]),
        crps_policy=crps_policy,
        crps_implementation_version=str(payload["crps_implementation_version"]),
        numerical_diagnostics_by_family=copy.deepcopy(dict(diag_raw)),
        tie_break_policy=str(payload["tie_break_policy"]),
        aggregation_policy=str(payload["aggregation_policy"]),
    )
    _selection_report_to_payload(report)
    return report


def select_s0_training_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    policy: S0Policy = _DEFAULT_S0_POLICY,
) -> S0Eligibility:
    """Filter eligible isolated SEQUENTIAL TRAIN rows for S0 fitting and determine support."""
    if not isinstance(policy, S0Policy):
        raise TypeError("policy must be an S0Policy")
    for row in rows:
        if str(row.get("split", "TRAIN")) == "FINAL":
            raise FinalSplitLeakageError("select_s0_training_rows forbidden from reading FINAL split")

    eligible_rows: list[dict[str, Any]] = []
    counts_by_mode: dict[str, int] = {"FIXED_LENGTH": 0, "NATURAL_EOS": 0}
    run_ids: set[str] = set()
    support_set: set[tuple[str, int, int]] = set()

    for row in rows:
        if row.get("split") != "TRAIN":
            continue  # unlabelled rows are never treated as TRAIN
        if row.get("completed") is not True:
            continue
        if row.get("state_qualified") is not True:
            continue
        # Gap 2A: warmup attempts never enter S0 training.
        if str(row.get("phase", "MEASUREMENT")) != "MEASUREMENT":
            continue

        if policy.require_sequential_arrival_mode:
            arr_mode = row.get("arrival_mode")
            stage_str = str(row.get("stage", ""))
            if arr_mode is not None:
                if str(arr_mode) != "SEQUENTIAL":
                    continue
                if stage_str in {"E2", "E3", "E4", "E5", "OPEN_DEV", "OPEN-DEV"}:
                    continue
            elif stage_str != "E1":
                continue

        if policy.require_isolated_state:
            if "c_adm" not in row or "q_adm" not in row:
                continue
            c_val = row["c_adm"]
            q_val = row["q_adm"]
            if (
                isinstance(c_val, bool)
                or not isinstance(c_val, int)
                or c_val != 1
                or isinstance(q_val, bool)
                or not isinstance(q_val, int)
                or q_val != 0
            ):
                continue

        gmode = str(row.get("generation_mode", ""))
        if gmode not in _VALID_GENERATION_MODES:
            continue

        lin_raw = row.get("input_tokens")
        m_raw = row.get("output_max_tokens")
        n_raw = row.get("output_tokens")
        s_raw = row.get("service_s")
        if (
            isinstance(lin_raw, bool)
            or not isinstance(lin_raw, int)
            or lin_raw < 1
            or isinstance(m_raw, bool)
            or not isinstance(m_raw, int)
            or m_raw < 1
            or isinstance(n_raw, bool)
            or not isinstance(n_raw, int)
            or n_raw < 0
            or isinstance(s_raw, bool)
            or not isinstance(s_raw, (int, float))
            or not math.isfinite(float(s_raw))
            or float(s_raw) <= 0.0
        ):
            continue
        if gmode == "FIXED_LENGTH" and int(n_raw) != int(m_raw):
            continue
        # Gap 2B: a completed NATURAL_EOS observation has support 1 <= N <= M.
        if gmode == "NATURAL_EOS" and not 1 <= int(n_raw) <= int(m_raw):
            continue

        clean_row = dict(row)
        clean_row["service_s"] = float(s_raw)
        eligible_rows.append(clean_row)
        counts_by_mode[gmode] += 1
        run_ids.add(str(row.get("run_id", "default")))
        support_set.add((gmode, int(lin_raw), int(m_raw)))

    eligible_rows.sort(
        key=lambda r: (str(r.get("run_id", "default")), str(r.get("request_id", "")))
    )
    support_marks = tuple(sorted(support_set))
    source_run_ids = tuple(sorted(run_ids))

    min_req = policy.min_rows_per_mode
    if (
        counts_by_mode["FIXED_LENGTH"] < min_req
        or counts_by_mode["NATURAL_EOS"] < min_req
    ):
        reason = (
            f"INSUFFICIENT_SEQUENTIAL_ROWS: FIXED_LENGTH={counts_by_mode['FIXED_LENGTH']}, "
            f"NATURAL_EOS={counts_by_mode['NATURAL_EOS']}, min_required={min_req}"
        )
        return S0Eligibility(
            status="UNSUPPORTED",
            eligible_rows=tuple(eligible_rows),
            eligible_counts_by_mode=counts_by_mode,
            support_marks=support_marks,
            source_run_ids=source_run_ids,
            policy=policy,
            reason=reason,
        )
    return S0Eligibility(
        status="ELIGIBLE",
        eligible_rows=tuple(eligible_rows),
        eligible_counts_by_mode=counts_by_mode,
        support_marks=support_marks,
        source_run_ids=source_run_ids,
        policy=policy,
        reason=None,
    )


def _canonical_s0_rows_sha256(rows: Sequence[Mapping[str, Any]]) -> str:
    norm_rows = [_deep_normalize_json_value(dict(r), "s0_row") for r in rows]
    raw = json.dumps(
        norm_rows,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def fit_s0(
    eligibility_or_rows: S0Eligibility | Sequence[Mapping[str, Any]],
    *,
    winning_family: str,
    contract: AnalysisContract | None = None,
    length_model: LengthModel | None = None,
    policy: S0Policy = _DEFAULT_S0_POLICY,
) -> S0FitResult:
    """Fit the isolated single-request baseline S0 on eligible SEQUENTIAL TRAIN rows."""
    if winning_family not in _COMPLEXITY_RANK:
        raise ValueError(f"unsupported winning_family for S0: {winning_family!r}")
    cfg = contract or AnalysisContract()
    if isinstance(eligibility_or_rows, S0Eligibility):
        eligibility = eligibility_or_rows
        eff_policy = eligibility.policy
    else:
        eligibility = select_s0_training_rows(eligibility_or_rows, policy=policy)
        eff_policy = policy

    eligible_rows = eligibility.eligible_rows
    if not eligibility.supported:
        return S0FitResult(
            status="UNSUPPORTED",
            s0_model=None,
            model_sha256=None,
            training_inventory_sha256=None,
            eligibility=eligibility,
            reason=eligibility.reason or "UNSUPPORTED_S0",
            length_model=None,
            base_family=None,
            policy=eff_policy,
        )

    training_sha = _canonical_s0_rows_sha256(eligible_rows)
    base_family = base_family_of(winning_family)
    if base_family == "empirical":
        return S0FitResult(
            status="UNSUPPORTED",
            s0_model=None,
            model_sha256=None,
            training_inventory_sha256=None,
            eligibility=eligibility,
            reason="EMPIRICAL_FAMILY_HAS_NO_PARAMETRIC_COVARIATE_S0",
            length_model=None,
            base_family=None,
            policy=eff_policy,
        )

    s0_service = fit_service(eligible_rows, base_family, cfg)
    s0_length = length_model if length_model is not None else fit_length(eligible_rows, cfg)
    _validate_contracts_compatible(s0_service.contract, s0_length.contract)

    model_sha = _canonical_payload_sha256(
        _service_model_to_payload(s0_service, "s0_identity.s0_model")
    )
    return S0FitResult(
        status="FROZEN_S0",
        s0_model=s0_service,
        model_sha256=model_sha,
        training_inventory_sha256=training_sha,
        eligibility=eligibility,
        reason=None,
        length_model=s0_length,
        base_family=base_family,
        policy=eff_policy,
    )


def s0_identity_payload(s0_fit: S0FitResult) -> dict[str, object]:
    """Serialize an S0FitResult into the canonical FreezeContext.s0_identity payload."""
    if not isinstance(s0_fit, S0FitResult):
        raise TypeError("s0_fit must be an S0FitResult")
    elig = s0_fit.eligibility
    eff_policy = s0_fit.policy or elig.policy
    support_marks_list = [[str(gm), int(lin), int(m_cap)] for gm, lin, m_cap in elig.support_marks]
    if s0_fit.status == "FROZEN_S0":
        if (
            s0_fit.s0_model is None
            or s0_fit.base_family is None
            or s0_fit.model_sha256 is None
            or s0_fit.training_inventory_sha256 is None
        ):
            raise ManifestIntegrityError("FROZEN_S0 S0FitResult missing fitted model or hash")
        return {
            "status": "FROZEN_S0",
            "model_sha256": _require_hex64(s0_fit.model_sha256, "s0_fit.model_sha256"),
            "training_inventory_sha256": _require_hex64(
                s0_fit.training_inventory_sha256, "s0_fit.training_inventory_sha256"
            ),
            "eligible_c_adm": 1,
            "eligible_q_adm": 0,
            "eligible_sample_count": int(elig.eligible_row_count),
            "s0_family_rule": "winning_family_strip_q_suffix",
            "support_key": ["generation_mode", "input_tokens", "output_max_tokens"],
            "support_marks": support_marks_list,
            "eligibility_schema": S0_POLICY_SCHEMA_VERSION,
            "source_run_ids": list(elig.source_run_ids),
            "eligible_counts_by_mode": {
                "FIXED_LENGTH": int(elig.eligible_counts_by_mode["FIXED_LENGTH"]),
                "NATURAL_EOS": int(elig.eligible_counts_by_mode["NATURAL_EOS"]),
            },
            "policy": eff_policy.to_payload(),
            "base_family": str(s0_fit.base_family),
            "reason": None,
            "s0_model": _service_model_to_payload(s0_fit.s0_model, "s0_identity.s0_model"),
        }

    return {
        "status": "UNSUPPORTED",
        "model_sha256": None,
        "training_inventory_sha256": None,
        "eligible_c_adm": 1,
        "eligible_q_adm": 0,
        "eligible_sample_count": int(elig.eligible_row_count),
        "s0_family_rule": "winning_family_strip_q_suffix",
        "support_key": ["generation_mode", "input_tokens", "output_max_tokens"],
        "support_marks": support_marks_list,
        "eligibility_schema": S0_POLICY_SCHEMA_VERSION,
        "source_run_ids": list(elig.source_run_ids),
        "eligible_counts_by_mode": {
            "FIXED_LENGTH": int(elig.eligible_counts_by_mode.get("FIXED_LENGTH", 0)),
            "NATURAL_EOS": int(elig.eligible_counts_by_mode.get("NATURAL_EOS", 0)),
        },
        "policy": eff_policy.to_payload(),
        "base_family": None,
        "reason": str(s0_fit.reason or elig.reason or "UNSUPPORTED_S0"),
        "s0_model": None,
    }


def _validate_t9_s0_identity_payload(
    payload: Mapping[str, object],
    *,
    expected_base_family: str | None = None,
) -> tuple[ServiceModel | None, set[tuple[str, int, int]]]:
    if not isinstance(payload, Mapping):
        raise ManifestIntegrityError("s0_identity must be a mapping")
    required_keys = {
        "status",
        "model_sha256",
        "training_inventory_sha256",
        "eligible_c_adm",
        "eligible_q_adm",
        "eligible_sample_count",
        "s0_family_rule",
        "support_key",
        "support_marks",
        "eligibility_schema",
        "source_run_ids",
        "eligible_counts_by_mode",
        "policy",
        "base_family",
        "reason",
        "s0_model",
    }
    if set(payload.keys()) != required_keys:
        raise ManifestIntegrityError(
            f"T9 s0_identity keys mismatch: {sorted(payload.keys())}"
        )
    status = payload["status"]
    if status not in ("FROZEN_S0", "UNSUPPORTED"):
        raise ManifestIntegrityError(f"invalid T9 s0_identity.status: {status!r}")
    if payload["eligible_c_adm"] != 1 or payload["eligible_q_adm"] != 0:
        raise ManifestIntegrityError("s0_identity requires eligible_c_adm=1 and eligible_q_adm=0")
    if payload["s0_family_rule"] != "winning_family_strip_q_suffix":
        raise ManifestIntegrityError(
            f"invalid s0_identity.s0_family_rule: {payload['s0_family_rule']!r}"
        )
    if list(payload["support_key"]) != ["generation_mode", "input_tokens", "output_max_tokens"]:  # type: ignore[arg-type]
        raise ManifestIntegrityError(f"invalid s0_identity.support_key: {payload['support_key']!r}")
    if payload["eligibility_schema"] != S0_POLICY_SCHEMA_VERSION:
        raise ManifestIntegrityError(
            f"invalid s0_identity.eligibility_schema: {payload['eligibility_schema']!r}"
        )
    try:
        policy = S0Policy.from_payload(payload["policy"])  # type: ignore[arg-type]
    except ValueError as exc:
        raise ManifestIntegrityError(f"invalid s0_identity.policy: {exc}") from exc

    row_count = _require_strict_int(
        payload["eligible_sample_count"], "s0_identity.eligible_sample_count", minimum=0
    )
    counts_raw = payload["eligible_counts_by_mode"]
    if not isinstance(counts_raw, Mapping) or set(counts_raw.keys()) != {
        "FIXED_LENGTH",
        "NATURAL_EOS",
    }:
        raise ManifestIntegrityError(
            "s0_identity.eligible_counts_by_mode must have FIXED_LENGTH and NATURAL_EOS"
        )
    c_fixed = _require_strict_int(
        counts_raw["FIXED_LENGTH"], "s0_identity.eligible_counts_by_mode.FIXED_LENGTH", minimum=0
    )
    c_nat = _require_strict_int(
        counts_raw["NATURAL_EOS"], "s0_identity.eligible_counts_by_mode.NATURAL_EOS", minimum=0
    )
    if c_fixed + c_nat != row_count:
        raise ManifestIntegrityError(
            "s0_identity.eligible_sample_count does not equal sum of eligible_counts_by_mode"
        )
    run_ids_raw = payload["source_run_ids"]
    if not isinstance(run_ids_raw, list) or not all(
        isinstance(r, str) and r for r in run_ids_raw
    ):
        raise ManifestIntegrityError("s0_identity.source_run_ids must be a list of strings")
    if list(run_ids_raw) != sorted(set(run_ids_raw)):
        raise ManifestIntegrityError("s0_identity.source_run_ids must be sorted and unique")

    supp_raw = payload["support_marks"]
    if not isinstance(supp_raw, list):
        raise ManifestIntegrityError("s0_identity.support_marks must be a list")
    support_list: list[tuple[str, int, int]] = []
    support_set: set[tuple[str, int, int]] = set()
    for idx, item in enumerate(supp_raw):
        if isinstance(item, (list, tuple)) and len(item) == 3:
            gm = str(item[0])
            lin = _require_strict_int(
                item[1], f"s0_identity.support_marks[{idx}][1]", minimum=1
            )
            m_cap = _require_strict_int(
                item[2], f"s0_identity.support_marks[{idx}][2]", minimum=1
            )
        elif isinstance(item, Mapping) and set(item.keys()) == {
            "generation_mode",
            "input_tokens",
            "output_max_tokens",
        }:
            gm = str(item["generation_mode"])
            lin = _require_strict_int(
                item["input_tokens"], f"s0_identity.support_marks[{idx}].input_tokens", minimum=1
            )
            m_cap = _require_strict_int(
                item["output_max_tokens"],
                f"s0_identity.support_marks[{idx}].output_max_tokens",
                minimum=1,
            )
        else:
            raise ManifestIntegrityError(f"invalid s0_identity.support_marks[{idx}]")
        if gm not in _VALID_GENERATION_MODES:
            raise ManifestIntegrityError(
                f"invalid generation_mode in s0_identity.support_marks[{idx}]: {gm!r}"
            )
        mark_tuple = (gm, lin, m_cap)
        support_list.append(mark_tuple)
        support_set.add(mark_tuple)
    if len(support_list) != len(support_set) or support_list != sorted(support_set):
        raise ManifestIntegrityError("s0_identity.support_marks must be sorted and unique")

    if status == "UNSUPPORTED":
        reason = payload["reason"]
        if not isinstance(reason, str) or not reason:
            raise ManifestIntegrityError("UNSUPPORTED s0_identity requires non-empty reason string")
        if (
            payload["base_family"] is not None
            or payload["model_sha256"] is not None
            or payload["training_inventory_sha256"] is not None
            or payload["s0_model"] is not None
        ):
            raise ManifestIntegrityError(
                "UNSUPPORTED s0_identity must have null base_family, model_sha256, training_inventory_sha256, s0_model"
            )
        return (None, support_set)

    # FROZEN_S0 validation
    if not run_ids_raw:
        raise ManifestIntegrityError("FROZEN_S0 requires non-empty source_run_ids")
    if not support_set:
        raise ManifestIntegrityError("FROZEN_S0 requires non-empty support_marks")
    if c_fixed < policy.min_rows_per_mode or c_nat < policy.min_rows_per_mode:
        raise ManifestIntegrityError(
            f"FROZEN_S0 has insufficient eligible rows ({c_fixed}, {c_nat}) < {policy.min_rows_per_mode}"
        )
    if payload["reason"] is not None:
        raise ManifestIntegrityError("FROZEN_S0 must have reason=None")
    base_fam = payload["base_family"]
    if (
        not isinstance(base_fam, str)
        or base_fam not in _COMPLEXITY_RANK
        or base_fam.endswith("_q")
    ):
        raise ManifestIntegrityError(f"invalid FROZEN_S0 base_family: {base_fam!r}")
    if expected_base_family is not None and base_fam != expected_base_family:
        raise ManifestIntegrityError(
            f"FROZEN_S0 base_family {base_fam!r} != winning base family {expected_base_family!r}"
        )
    s0_sha = _require_hex64(payload["model_sha256"], "s0_identity.model_sha256")
    _require_hex64(
        payload["training_inventory_sha256"], "s0_identity.training_inventory_sha256"
    )
    svc_raw = payload["s0_model"]
    if not isinstance(svc_raw, Mapping):
        raise ManifestIntegrityError("FROZEN_S0 requires s0_model mapping")
    s0_svc = _service_model_from_payload(svc_raw, "s0_identity.s0_model")
    if s0_svc.family != base_fam or s0_svc.uses_q_adm:
        raise ManifestIntegrityError(
            "FROZEN_S0 s0_model must match base_family and have uses_q_adm=False"
        )
    recomputed_sha = _canonical_payload_sha256(
        _service_model_to_payload(s0_svc, "s0_identity.s0_model")
    )
    if recomputed_sha != s0_sha:
        raise ManifestIntegrityError(
            "s0_identity.model_sha256 does not match serialized s0_model"
        )
    return (s0_svc, support_set)


def s0_models_from_identity_payload(
    payload: Mapping[str, object],
) -> tuple[ServiceModel | None, set[tuple[str, int, int]]]:
    """Deserialize and verify S0 service model and support set from s0_identity."""
    return _validate_t9_s0_identity_payload(payload)


def is_s0_mark_supported(
    s0_identity: Mapping[str, object],
    *,
    generation_mode: str,
    input_tokens: int,
    output_max_tokens: int,
    task_class: str,
) -> bool:
    """Return True iff s0_identity is FROZEN_S0 and covers (generation_mode, input_tokens, output_max_tokens, task_class)."""
    s0_svc, support_set = _validate_t9_s0_identity_payload(s0_identity)
    if s0_svc is None:
        return False
    canon_tc = normalize_task_class(task_class)
    allowed_tcs = {normalize_task_class(tc) for tc in s0_svc.task_classes}
    if canon_tc not in allowed_tcs:
        return False
    return (str(generation_mode), int(input_tokens), int(output_max_tokens)) in support_set


def deadlines_s_from_calibration_grid_ms(grid_ms: Sequence[float]) -> tuple[float, ...]:
    """O2 (deadline-grid binding, signed 2026-11-13): calibration grid in ms -> deadlines in s.

    Rounding rule of the record (section 3): ``grid_ms[i] / 1000.0`` in double precision, same
    length and order, compared exactly elsewhere. The grid must be non-empty, finite, strictly
    positive and strictly increasing.
    """
    if isinstance(grid_ms, (str, bytes)) or not hasattr(grid_ms, "__iter__"):
        raise ManifestIntegrityError("deadline grid must be a sequence of milliseconds")
    vals = tuple(_require_strict_float(v, "deadline_grid_ms") for v in grid_ms)
    if not vals:
        raise ManifestIntegrityError("deadline grid must not be empty")
    if any(not math.isfinite(v) or v <= 0.0 for v in vals):
        raise ManifestIntegrityError(f"deadline grid must be finite and > 0 ms, got {vals}")
    if any(b <= a for a, b in itertools.pairwise(vals)):
        raise ManifestIntegrityError(f"deadline grid must be strictly increasing, got {vals}")
    return tuple(v / 1000.0 for v in vals)


def require_deadlines_match_calibration_grid(
    *,
    deadlines_s: Sequence[float],
    deadline_grids_ms: Mapping[str, Sequence[float]],
    model_id: str,
) -> None:
    """O2: ``deadlines_s`` must equal the converted calibration grid of ``model_id`` exactly."""
    if not isinstance(deadline_grids_ms, Mapping) or model_id not in deadline_grids_ms:
        raise ManifestIntegrityError(f"no calibration deadline grid for model {model_id!r}")
    expected = deadlines_s_from_calibration_grid_ms(deadline_grids_ms[model_id])
    if isinstance(deadlines_s, (str, bytes)) or not hasattr(deadlines_s, "__iter__"):
        raise ManifestIntegrityError("deadlines_s must be a sequence of seconds")
    actual = tuple(_require_strict_float(d, "deadlines_s") for d in deadlines_s)
    if actual != expected:
        raise ManifestIntegrityError(
            f"deadlines_s {actual} != calibration grid of {model_id!r} converted to seconds {expected}"
        )


def _deadline_source_payload(
    deadline_source: Mapping[str, object] | None, deadlines_s: Sequence[float]
) -> dict[str, object] | None:
    """Validate and canonicalise the recorded deadline source (model, grid in ms, scenario freeze)."""
    if deadline_source is None:
        return None
    required_keys = {"model_id", "deadline_grid_ms", "scenario_freeze_sha256"}
    if not isinstance(deadline_source, Mapping) or set(deadline_source) - {
        DEADLINE_QUANTILES_KEY
    } != required_keys:
        raise ManifestIntegrityError(
            "deadline_source must have exactly model_id, deadline_grid_ms, scenario_freeze_sha256"
            f" (and, for v4 policies, {DEADLINE_QUANTILES_KEY})"
        )
    model_id = str(deadline_source["model_id"])
    grid = [float(v) for v in deadline_source["deadline_grid_ms"]]  # type: ignore[union-attr]
    sha = _require_hex64(deadline_source["scenario_freeze_sha256"], "deadline_source.scenario_freeze_sha256")
    require_deadlines_match_calibration_grid(
        deadlines_s=deadlines_s, deadline_grids_ms={model_id: grid}, model_id=model_id
    )
    payload: dict[str, object] = {
        "model_id": model_id, "deadline_grid_ms": grid, "scenario_freeze_sha256": sha
    }
    if DEADLINE_QUANTILES_KEY in deadline_source:
        # v4 (DR-5 R5.6): labelled quantiles next to the grid; a policy without them keeps the
        # earlier payload and digest.
        payload[DEADLINE_QUANTILES_KEY] = _deadline_quantiles_payload(
            deadline_source[DEADLINE_QUANTILES_KEY], grid
        )
    return payload


DEADLINE_QUANTILES_KEY = "deadline_quantiles_ms"
DEADLINE_QUANTILE_LABELS: tuple[str, ...] = ("q0.50", "q0.90", "q0.95", "2xq0.95")
PRIMARY_DEADLINE_LABEL = "q0.90"
PRIMARY_DEADLINE_DEFINITION = "DEADLINE_CAL_Q0_90"


def _deadline_quantiles_payload(raw: object, grid_ms: Sequence[float]) -> dict[str, float]:
    if not isinstance(raw, Mapping) or set(raw) != set(DEADLINE_QUANTILE_LABELS):
        raise ManifestIntegrityError(
            f"{DEADLINE_QUANTILES_KEY} must have exactly the labels {list(DEADLINE_QUANTILE_LABELS)}"
        )
    out: dict[str, float] = {}
    for label in DEADLINE_QUANTILE_LABELS:
        value = _require_strict_float(raw[label], f"{DEADLINE_QUANTILES_KEY}[{label!r}]")
        if value not in grid_ms:
            raise ManifestIntegrityError(
                f"{DEADLINE_QUANTILES_KEY}[{label!r}]={value} ms is not in the deadline grid "
                f"{list(grid_ms)}"
            )
        out[label] = value
    if not out["q0.50"] <= out["q0.90"] <= out["q0.95"] <= out["2xq0.95"]:
        raise ManifestIntegrityError(f"{DEADLINE_QUANTILES_KEY} must be non-decreasing by label")
    return out


def primary_deadline_s(evaluation_policy: Mapping[str, object]) -> float:
    """The primary deadline d0 in seconds: the DEADLINE-CAL q0.90 value, selected by its label.

    A policy without labelled quantiles (any v3 policy) is refused: there is no fallback to a
    grid position. The value is converted from ms exactly once and must be one of the policy's
    ``deadlines_s``.
    """
    source = evaluation_policy.get("deadline_source")
    if not isinstance(source, Mapping) or DEADLINE_QUANTILES_KEY not in source:
        raise ManifestIntegrityError(
            "the primary deadline d0 needs evaluation_policy.deadline_source."
            f"{DEADLINE_QUANTILES_KEY} (v4 policy); a policy without labelled quantiles is "
            "refused, d0 is never taken by grid position"
        )
    deadlines = tuple(float(d) for d in evaluation_policy["deadlines_s"])  # type: ignore[union-attr]
    clean = _deadline_source_payload(source, deadlines)
    assert clean is not None
    d0 = clean[DEADLINE_QUANTILES_KEY][PRIMARY_DEADLINE_LABEL] / 1000.0  # type: ignore[index]
    if d0 not in deadlines:
        raise ManifestIntegrityError(f"d0={d0} s is not one of deadlines_s {deadlines}")
    return d0


def build_t9_evaluation_policy(
    *,
    deadlines_s: Sequence[float],
    queue_policy: QueuePolicy | None = None,
) -> dict[str, object]:
    """Build a canonical T9 evaluation_policy dictionary with frozen queue_policy."""
    qp = queue_policy or QueuePolicy()
    if not isinstance(qp, QueuePolicy):
        raise TypeError("queue_policy must be a QueuePolicy")
    return {
        "units": "seconds",
        "deadlines_s": [float(d) for d in deadlines_s],
        "queue_validation_status": "QUEUE_POLICY_FROZEN_T9",
        "uncertainty_validation_status": "PENDING_T10",
        "scientific_acceptance": False,
        "queue_policy": qp.to_payload(),
    }


def build_t10_evaluation_policy(
    *,
    deadlines_s: Sequence[float],
    queue_policy: QueuePolicy | None = None,
    uncertainty_policy: UncertaintyPolicy | None = None,
    deadline_source: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Build a canonical T10 evaluation_policy dictionary with frozen queue_policy and uncertainty_policy.

    ``deadlines_s`` is required (O2: no default). ``deadline_source`` (model_id, its calibration
    grid in ms, the scenario-freeze SHA-256) records where the deadlines came from; when given,
    ``deadlines_s`` must equal the converted grid exactly and the source is stored in the policy.
    """
    qp = queue_policy or QueuePolicy()
    if not isinstance(qp, QueuePolicy):
        raise TypeError("queue_policy must be a QueuePolicy")
    up = uncertainty_policy or UncertaintyPolicy()
    if not isinstance(up, UncertaintyPolicy):
        raise TypeError("uncertainty_policy must be an UncertaintyPolicy")
    policy: dict[str, object] = {
        "units": "seconds",
        "deadlines_s": [float(d) for d in deadlines_s],
        "queue_validation_status": "QUEUE_POLICY_FROZEN_T9",
        "uncertainty_validation_status": "HIERARCHICAL_BOOTSTRAP_T10",
        "scientific_acceptance": False,
        "queue_policy": qp.to_payload(),
        "uncertainty_policy": up.to_payload(),
    }
    source = _deadline_source_payload(deadline_source, deadlines_s)
    if source is not None:
        policy["deadline_source"] = source
    return policy


def _validate_carried_provenance(prov: Mapping[str, object], selection_report: SelectionReport) -> None:
    """Plan D Task 6: a CARRIED_FROM_7B report needs evidence_kind CARRIED_FROM_7B_SELECTION, both
    parent hex64 keys, and ``parent_selection_report_sha256`` equal to the carried-field digest of the
    embedded report; any other report carries none of these."""
    carried = selection_report.scoring_mode == CARRIED_SCORING_MODE
    ev_kind = prov["evidence_kind"]
    present = [k for k in PARENT_SELECTION_PROVENANCE_KEYS if k in prov]
    if not carried:
        if ev_kind == CARRIED_EVIDENCE_KIND or present:
            raise ManifestIntegrityError(
                f"selection_provenance has parent keys {present} / evidence_kind {ev_kind!r} but the "
                f"selection report is not {CARRIED_SCORING_MODE}"
            )
        return
    if ev_kind != CARRIED_EVIDENCE_KIND:
        raise ManifestIntegrityError(
            f"a {CARRIED_SCORING_MODE} report needs selection_provenance.evidence_kind {CARRIED_EVIDENCE_KIND!r}, got {ev_kind!r}"
        )
    for key in PARENT_SELECTION_PROVENANCE_KEYS:
        if key not in prov:
            raise ManifestIntegrityError(f"a {CARRIED_SCORING_MODE} report needs selection_provenance.{key}")
        _require_hex64(prov[key], f"selection_provenance.{key}")
    actual = carried_selection_report_sha256(selection_report)
    if prov["parent_selection_report_sha256"] != actual:
        raise ManifestIntegrityError(
            f"selection_provenance.parent_selection_report_sha256 {prov['parent_selection_report_sha256']} != "
            f"digest of the carried report fields {actual}"
        )


def _validate_freeze_context(
    ctx: FreezeContext,
    *,
    service_model: ServiceModel | None,
    length_model: LengthModel,
    selection_report: SelectionReport | None,
    service_contract: AnalysisContract | None = None,
) -> dict[str, object]:
    """``service_model`` / ``selection_report`` are None only for the v4 freeze with no eligible kernel
    (reviewer ruling 2026-12-08 Q30, F6); ``service_contract`` (B0's) then stands for the kernel's."""
    if not isinstance(ctx, FreezeContext):
        raise ManifestIntegrityError("freeze_context must be a FreezeContext instance")
    if not isinstance(ctx.crps_policy, CrpsPolicy):
        raise ManifestIntegrityError("freeze_context.crps_policy must be a CrpsPolicy")
    no_kernel = service_model is None
    if no_kernel and (selection_report is not None or service_contract is None):
        raise ManifestIntegrityError("a freeze context without a kernel has no selection report and needs B0's contract")
    if not no_kernel and ctx.crps_policy != selection_report.crps_policy:
        raise ManifestIntegrityError(
            "freeze_context.crps_policy does not match selection_report.crps_policy"
        )

    expected_fp = build_default_feature_policy(
        service_contract if no_kernel else service_model.contract, length_model.contract
    )
    if not isinstance(ctx.feature_policy, Mapping):
        raise ManifestIntegrityError("freeze_context.feature_policy must be a mapping")
    norm_fp = _deep_normalize_json_value(ctx.feature_policy, "freeze_context.feature_policy")
    if norm_fp != expected_fp:
        raise ManifestIntegrityError(
            "freeze_context.feature_policy does not match canonical feature/contract policy"
        )

    if not isinstance(ctx.selection_provenance, Mapping):
        raise ManifestIntegrityError("freeze_context.selection_provenance must be a mapping")
    required_prov_keys = {
        "train_split_sha256",
        "selection_split_sha256",
        "train_run_ids",
        "selection_run_ids",
        "evidence_kind",
    }
    if not required_prov_keys.issubset(set(ctx.selection_provenance.keys())):
        raise ManifestIntegrityError(
            f"freeze_context.selection_provenance missing required keys: {sorted(required_prov_keys - set(ctx.selection_provenance.keys()))}"
        )
    for k in ctx.selection_provenance:
        if "final" in k.lower():
            raise ManifestIntegrityError(
                f"FINAL provenance key forbidden in selection_provenance: {k!r}"
            )
    _require_hex64(
        ctx.selection_provenance["train_split_sha256"], "selection_provenance.train_split_sha256"
    )
    _require_hex64(
        ctx.selection_provenance["selection_split_sha256"],
        "selection_provenance.selection_split_sha256",
    )
    train_runs = ctx.selection_provenance["train_run_ids"]
    sel_runs = ctx.selection_provenance["selection_run_ids"]
    if (
        not isinstance(train_runs, (list, tuple))
        or not train_runs
        or not all(isinstance(r, str) and r for r in train_runs)
    ):
        raise ManifestIntegrityError(
            "selection_provenance.train_run_ids must be a non-empty list of strings"
        )
    if (
        not isinstance(sel_runs, (list, tuple))
        or not sel_runs
        or not all(isinstance(r, str) and r for r in sel_runs)
    ):
        raise ManifestIntegrityError(
            "selection_provenance.selection_run_ids must be a non-empty list of strings"
        )
    if not no_kernel:
        expected_sel_runs = set(
            next(iter(selection_report.per_run_crps_by_family.values())).keys()
        )
        if {str(r) for r in sel_runs} != expected_sel_runs:
            raise ManifestIntegrityError(
                f"selection_provenance.selection_run_ids {sorted(sel_runs)} != scored runs {sorted(expected_sel_runs)}"
            )
    ev_kind = ctx.selection_provenance["evidence_kind"]
    if not isinstance(ev_kind, str) or not ev_kind or "FINAL" in ev_kind.upper():
        raise ManifestIntegrityError(
            f"invalid selection_provenance.evidence_kind: {ev_kind!r}"
        )
    if no_kernel:
        # 7B (F6): no parent. 3B whose carried *_rho family was excluded (F7, Q31): the parent keys are
        # kept (hex64); the carried-report digest is checked against the parent by verify_carried_manifest.
        present = [k for k in PARENT_SELECTION_PROVENANCE_KEYS if k in ctx.selection_provenance]
        if ev_kind == CARRIED_EVIDENCE_KIND:
            for key in PARENT_SELECTION_PROVENANCE_KEYS:
                if key not in ctx.selection_provenance:
                    raise ManifestIntegrityError(f"a 3B freeze with no kernel needs selection_provenance.{key}")
                _require_hex64(ctx.selection_provenance[key], f"selection_provenance.{key}")
        elif present:
            raise ManifestIntegrityError("a 7B freeze with no eligible kernel carries no parent selection report")
    else:
        _validate_carried_provenance(ctx.selection_provenance, selection_report)

    if not isinstance(ctx.source_file_digests, Mapping):
        raise ManifestIntegrityError("freeze_context.source_file_digests must be a mapping")
    if set(ctx.source_file_digests.keys()) != set(REQUIRED_ANALYSIS_SOURCE_FILES):
        raise ManifestIntegrityError(
            f"source_file_digests keys {sorted(ctx.source_file_digests.keys())} != required {sorted(REQUIRED_ANALYSIS_SOURCE_FILES)}"
        )
    clean_source_digests: dict[str, str] = {}
    for rel_path, digest in ctx.source_file_digests.items():
        _validate_safe_relpath(rel_path)
        clean_source_digests[rel_path] = _require_hex64(
            digest, f"source_file_digests[{rel_path}]"
        )
    dep_lock_sha = _require_hex64(ctx.dependency_lock_sha256, "dependency_lock_sha256")

    if not isinstance(ctx.evaluation_policy, Mapping):
        raise ManifestIntegrityError("freeze_context.evaluation_policy must be a mapping")
    required_eval_keys = {
        "units",
        "deadlines_s",
        "queue_validation_status",
        "uncertainty_validation_status",
        "scientific_acceptance",
    }
    if not required_eval_keys.issubset(set(ctx.evaluation_policy.keys())):
        raise ManifestIntegrityError(
            f"evaluation_policy missing required keys: {sorted(required_eval_keys - set(ctx.evaluation_policy.keys()))}"
        )
    if ctx.evaluation_policy["units"] != "seconds":
        raise ManifestIntegrityError(
            f"evaluation_policy.units must be 'seconds', got {ctx.evaluation_policy['units']!r}"
        )
    raw_deadlines = ctx.evaluation_policy["deadlines_s"]
    if not isinstance(raw_deadlines, (list, tuple)) or not raw_deadlines:
        raise ManifestIntegrityError("evaluation_policy.deadlines_s must be a non-empty list/tuple")
    deadlines_clean = [
        _require_strict_float(d, "evaluation_policy.deadlines_s") for d in raw_deadlines
    ]
    if (
        any(d <= 0.0 for d in deadlines_clean)
        or deadlines_clean != sorted(deadlines_clean)
        or len(set(deadlines_clean)) != len(deadlines_clean)
    ):
        raise ManifestIntegrityError(
            f"evaluation_policy.deadlines_s must be strictly positive and strictly increasing, got {deadlines_clean}"
        )
    q_val_status = ctx.evaluation_policy["queue_validation_status"]
    if q_val_status not in ("PENDING_T9", "QUEUE_POLICY_FROZEN_T9"):
        raise ManifestIntegrityError(
            f"evaluation_policy.queue_validation_status must be 'PENDING_T9' or 'QUEUE_POLICY_FROZEN_T9', got {q_val_status!r}"
        )
    u_val_status = ctx.evaluation_policy["uncertainty_validation_status"]
    if u_val_status not in ("PENDING_T10", "HIERARCHICAL_BOOTSTRAP_T10"):
        raise ManifestIntegrityError(
            f"evaluation_policy.uncertainty_validation_status must be 'PENDING_T10' or 'HIERARCHICAL_BOOTSTRAP_T10', got {u_val_status!r}"
        )
    # O2: a recorded deadline source must match the frozen deadlines exactly.
    if "deadline_source" in ctx.evaluation_policy:
        _deadline_source_payload(ctx.evaluation_policy["deadline_source"], deadlines_clean)  # type: ignore[arg-type]
    if ctx.evaluation_policy["scientific_acceptance"] is not False:
        raise ManifestIntegrityError("evaluation_policy.scientific_acceptance must be False")
    if u_val_status == "HIERARCHICAL_BOOTSTRAP_T10":
        if q_val_status != "QUEUE_POLICY_FROZEN_T9":
            raise ManifestIntegrityError(
                "HIERARCHICAL_BOOTSTRAP_T10 requires queue_validation_status='QUEUE_POLICY_FROZEN_T9'"
            )
        if "uncertainty_policy" not in ctx.evaluation_policy:
            raise ManifestIntegrityError(
                "evaluation_policy with uncertainty_validation_status='HIERARCHICAL_BOOTSTRAP_T10' requires uncertainty_policy"
            )
        try:
            u_pol_obj = UncertaintyPolicy.from_payload(
                ctx.evaluation_policy["uncertainty_policy"]  # type: ignore[arg-type]
            )
        except ValueError as exc:
            raise ManifestIntegrityError(
                f"invalid evaluation_policy.uncertainty_policy: {exc}"
            ) from exc
        _ = u_pol_obj.to_payload()
    elif "uncertainty_policy" in ctx.evaluation_policy:
        raise ManifestIntegrityError(
            "evaluation_policy with uncertainty_validation_status='PENDING_T10' must not include uncertainty_policy"
        )

    if not isinstance(ctx.s0_identity, Mapping):
        raise ManifestIntegrityError("freeze_context.s0_identity must be a mapping")
    s0_status = ctx.s0_identity.get("status")

    if no_kernel:
        _validate_no_kernel_queue_and_s0(ctx, q_val_status)
    elif q_val_status == "QUEUE_POLICY_FROZEN_T9":
        if "queue_policy" not in ctx.evaluation_policy:
            raise ManifestIntegrityError(
                "evaluation_policy with queue_validation_status='QUEUE_POLICY_FROZEN_T9' requires queue_policy"
            )
        try:
            q_pol_obj = QueuePolicy.from_payload(
                ctx.evaluation_policy["queue_policy"]  # type: ignore[arg-type]
            )
        except ValueError as exc:
            raise ManifestIntegrityError(f"invalid evaluation_policy.queue_policy: {exc}") from exc
        _ = q_pol_obj.to_payload()
        if s0_status not in ("FROZEN_S0", "UNSUPPORTED"):
            raise ManifestIntegrityError(
                f"QUEUE_POLICY_FROZEN_T9 requires s0_identity.status in ('FROZEN_S0', 'UNSUPPORTED'), got {s0_status!r}"
            )
        _validate_t9_s0_identity_payload(
            ctx.s0_identity,
            expected_base_family=base_family_of(service_model.family),
        )
    else:
        if s0_status in ("PENDING_T9", "UNSUPPORTED"):
            if (
                ctx.s0_identity.get("model_sha256") is not None
                or ctx.s0_identity.get("training_inventory_sha256") is not None
            ):
                raise ManifestIntegrityError(
                    f"s0_identity with status={s0_status!r} must have null model/training hashes"
                )
        elif s0_status == "FROZEN_S0":
            if "support_marks" in ctx.s0_identity:
                _validate_t9_s0_identity_payload(
                    ctx.s0_identity,
                    expected_base_family=base_family_of(service_model.family),
                )
            else:
                model_sha = _require_hex64(
                    ctx.s0_identity.get("model_sha256"), "s0_identity.model_sha256"
                )
                _require_hex64(
                    ctx.s0_identity.get("training_inventory_sha256"),
                    "s0_identity.training_inventory_sha256",
                )
                if (
                    ctx.s0_identity.get("eligible_c_adm") != 1
                    or ctx.s0_identity.get("eligible_q_adm") != 0
                ):
                    raise ManifestIntegrityError(
                        "FROZEN_S0 requires eligible_c_adm=1 and eligible_q_adm=0"
                    )
                _require_strict_int(
                    ctx.s0_identity.get("eligible_sample_count"),
                    "s0_identity.eligible_sample_count",
                    minimum=1,
                )
                s0_model_raw = ctx.s0_identity.get("s0_model")
                if not isinstance(s0_model_raw, Mapping):
                    raise ManifestIntegrityError("FROZEN_S0 requires serialized s0_model mapping")
                s0_model_obj = _service_model_from_payload(s0_model_raw, "s0_identity.s0_model")
                if s0_model_obj.uses_q_adm:
                    raise ManifestIntegrityError(
                        "FROZEN_S0 model cannot use queue-length feature q_adm"
                    )
                recomputed_s0_sha = _canonical_payload_sha256(
                    _service_model_to_payload(s0_model_obj, "s0_identity.s0_model")
                )
                if recomputed_s0_sha != model_sha:
                    raise ManifestIntegrityError(
                        "s0_identity.model_sha256 does not match serialized s0_model"
                    )
        else:
            raise ManifestIntegrityError(f"unsupported s0_identity.status: {s0_status!r}")

    return {
        "feature_policy": norm_fp,
        "selection_provenance": _deep_normalize_json_value(
            ctx.selection_provenance, "selection_provenance"
        ),
        "source_file_digests": clean_source_digests,
        "dependency_lock_sha256": dep_lock_sha,
        "evaluation_policy": {
            **_deep_normalize_json_value(ctx.evaluation_policy, "evaluation_policy"),  # type: ignore[dict-item]
            "deadlines_s": deadlines_clean,
        },
        "s0_identity": _deep_normalize_json_value(ctx.s0_identity, "s0_identity"),
        "crps_policy": ctx.crps_policy.to_payload(),
    }


# Reviewer ruling 2026-12-08 (third) Q30 (F6; record 2 of 2026-12-07 §1.1: step 3 of
# select_service_family_v4 = no eligible kernel = no M3): the v4 freeze then holds no service kernel,
# no selection report and no S0; its S0 identity is this marker and its queue contract UNSUPPORTED.
NO_KERNEL_S0_STATUS = "NOT_FITTED_NO_KERNEL"


def _validate_no_kernel_queue_and_s0(ctx: FreezeContext, q_val_status: object) -> None:
    if set(ctx.s0_identity) != {"status", "reason"} or ctx.s0_identity.get("status") != NO_KERNEL_S0_STATUS:
        raise ManifestIntegrityError(
            f"a freeze with no eligible kernel has s0_identity {{'status': {NO_KERNEL_S0_STATUS!r}, 'reason': ...}}, "
            f"got {dict(ctx.s0_identity)!r}"
        )
    reason = ctx.s0_identity.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise ManifestIntegrityError("s0_identity.reason of a freeze with no eligible kernel must be non-empty")
    if q_val_status != "QUEUE_POLICY_FROZEN_T9" or "queue_policy" not in ctx.evaluation_policy:
        raise ManifestIntegrityError("a freeze with no eligible kernel is a T10 freeze with a frozen queue_policy")
    try:
        q_pol = QueuePolicy.from_payload(ctx.evaluation_policy["queue_policy"])  # type: ignore[arg-type]
    except ValueError as exc:
        raise ManifestIntegrityError(f"invalid evaluation_policy.queue_policy: {exc}") from exc
    if q_pol.q1_state_contract.get("status") != "UNSUPPORTED":
        raise ManifestIntegrityError(
            "a freeze with no eligible kernel has no M3, so its q1_state_contract is UNSUPPORTED (no FROZEN_WP5)"
        )


def _freeze_context_from_payload(payload: Mapping[str, object]) -> FreezeContext:
    if not isinstance(payload, Mapping):
        raise ManifestIntegrityError("freeze_context must be a mapping")
    expected_keys = {
        "feature_policy",
        "selection_provenance",
        "source_file_digests",
        "dependency_lock_sha256",
        "evaluation_policy",
        "s0_identity",
        "crps_policy",
    }
    if set(payload.keys()) != expected_keys:
        raise ManifestIntegrityError(f"freeze_context keys mismatch: {sorted(payload.keys())}")
    try:
        crps_policy = CrpsPolicy.from_payload(payload["crps_policy"])  # type: ignore[arg-type]
    except ValueError as exc:
        raise ManifestIntegrityError(f"invalid freeze_context.crps_policy: {exc}") from exc
    src_raw = payload["source_file_digests"]
    if not isinstance(src_raw, Mapping):
        raise ManifestIntegrityError("freeze_context.source_file_digests must be a mapping")
    return FreezeContext(
        feature_policy=copy.deepcopy(payload["feature_policy"]),  # type: ignore[arg-type]
        selection_provenance=copy.deepcopy(payload["selection_provenance"]),  # type: ignore[arg-type]
        source_file_digests={str(k): str(v) for k, v in src_raw.items()},
        dependency_lock_sha256=str(payload["dependency_lock_sha256"]),
        evaluation_policy=copy.deepcopy(payload["evaluation_policy"]),  # type: ignore[arg-type]
        s0_identity=copy.deepcopy(payload["s0_identity"]),  # type: ignore[arg-type]
        crps_policy=crps_policy,
    )


def model_manifest_payload(manifest: ModelManifest) -> dict[str, object]:
    """Return the canonical validated payload dictionary for a v2 ModelManifest (excluding manifest_sha256)."""
    if not isinstance(manifest, ModelManifest):
        raise ManifestIntegrityError(f"manifest must be a ModelManifest, got {type(manifest)!r}")
    if manifest.schema_version != FROZEN_MANIFEST_SCHEMA_V2:
        raise ManifestIntegrityError(
            f"unsupported or legacy manifest schema_version: {manifest.schema_version!r} (expected {FROZEN_MANIFEST_SCHEMA_V2!r})"
        )
    if manifest.frozen is not True:
        raise ManifestIntegrityError("manifest.frozen must be True")
    if manifest.service_model is None:
        return _no_kernel_manifest_payload(manifest)
    if manifest.selection_report is None or not isinstance(
        manifest.selection_report, SelectionReport
    ):
        raise ManifestIntegrityError("v2 ModelManifest requires a non-null selection_report")
    if manifest.freeze_context is None:
        raise ManifestIntegrityError("v2 ModelManifest requires a non-null freeze_context")

    _validate_contracts_compatible(manifest.service_model.contract, manifest.length_model.contract)
    service_payload = _service_model_to_payload(manifest.service_model, "service_model")
    length_payload = _length_model_to_payload(manifest.length_model, "length_model")
    selection_payload = _selection_report_to_payload(manifest.selection_report)

    if manifest.service_model != manifest.selection_report.winning_model:
        raise ManifestIntegrityError(
            "manifest.service_model does not match selection_report.winning_model"
        )
    if (
        manifest.winning_family != manifest.service_model.family
        or manifest.winning_family != manifest.selection_report.winning_family
    ):
        raise ManifestIntegrityError(
            f"manifest winning_family={manifest.winning_family!r} disagrees with service_model.family={manifest.service_model.family!r} or selection_report.winning_family={manifest.selection_report.winning_family!r}"
        )
    if dict(manifest.mean_crps_by_family) != dict(manifest.selection_report.mean_crps_by_family):
        raise ManifestIntegrityError(
            "manifest.mean_crps_by_family disagrees with selection_report.mean_crps_by_family"
        )

    freeze_ctx_payload = _validate_freeze_context(
        manifest.freeze_context,
        service_model=manifest.service_model,
        length_model=manifest.length_model,
        selection_report=manifest.selection_report,
    )

    payload: dict[str, object] = {
        "schema_version": manifest.schema_version,
        "frozen": True,
        "winning_family": manifest.winning_family,
        "service_model": service_payload,
        "length_model": length_payload,
        "mean_crps_by_family": dict(selection_payload["mean_crps_by_family"]),  # type: ignore[arg-type]
        "selection_report": selection_payload,
        "freeze_context": freeze_ctx_payload,
    }
    if manifest.baseline_service_model is not None:
        payload["baseline_service_model"] = _baseline_service_model_to_payload(
            manifest.baseline_service_model,
            service_model=manifest.service_model,
            length_model=manifest.length_model,
        )
    return payload


def _no_kernel_manifest_payload(manifest: ModelManifest) -> dict[str, object]:
    """The canonical payload of a v4 freeze with no eligible kernel (reviewer ruling 2026-12-08 Q30, F6):
    no service kernel, no selection report, no winning family, no CRPS table; the length model and B0
    are frozen with the T10 policy (the L1 / L1-const inputs). Every other manifest is unaffected."""
    if manifest.selection_report is not None or manifest.winning_family is not None:
        raise ManifestIntegrityError(
            "a manifest without a service kernel (no eligible kernel) has no selection_report and no winning_family"
        )
    if not isinstance(manifest.mean_crps_by_family, Mapping) or dict(manifest.mean_crps_by_family):
        raise ManifestIntegrityError("a manifest with no eligible kernel has an empty mean_crps_by_family")
    if manifest.freeze_context is None:
        raise ManifestIntegrityError("v2 ModelManifest requires a non-null freeze_context")
    if not isinstance(manifest.length_model, LengthModel):
        raise ManifestIntegrityError("length_model must be a LengthModel")
    baseline = manifest.baseline_service_model
    if not isinstance(baseline, ServiceModel) or baseline.family != _BASELINE_B0_FAMILY:
        raise ManifestIntegrityError(
            f"a manifest with no eligible kernel freezes B0 ({_BASELINE_B0_FAMILY!r}) beside the length model"
        )
    _validate_contracts_compatible(baseline.contract, manifest.length_model.contract)
    freeze_ctx_payload = _validate_freeze_context(
        manifest.freeze_context,
        service_model=None,
        length_model=manifest.length_model,
        selection_report=None,
        service_contract=baseline.contract,
    )
    return {
        "schema_version": manifest.schema_version,
        "frozen": True,
        "winning_family": None,
        "service_model": None,
        "length_model": _length_model_to_payload(manifest.length_model, "length_model"),
        "mean_crps_by_family": {},
        "selection_report": None,
        "freeze_context": freeze_ctx_payload,
        "baseline_service_model": _service_model_to_payload(baseline, "baseline_service_model"),
    }


def freeze_models_no_kernel(
    length_model: LengthModel,
    baseline: ServiceModel,
    *,
    freeze_context: FreezeContext,
) -> ModelManifest:
    """Freeze a v2 ModelManifest with no service kernel (reviewer ruling 2026-12-08 Q30, F6; record 2
    of 2026-12-07 §1.1): no eligible kernel, so no M3 is frozen; the length model and B0 are."""
    if not isinstance(freeze_context, FreezeContext):
        raise ManifestIntegrityError("freeze_models_no_kernel requires an explicit FreezeContext")
    if not isinstance(length_model, LengthModel) or not isinstance(baseline, ServiceModel):
        raise ManifestIntegrityError("freeze_models_no_kernel takes a LengthModel and the B0 ServiceModel")
    if length_model.converged is not True:
        raise ManifestIntegrityError(
            f"length model did not converge ({length_model.iterations} iterations); refusing to freeze"
        )
    provisional = ModelManifest(
        schema_version=FROZEN_MANIFEST_SCHEMA_V2,
        frozen=True,
        winning_family=None,  # type: ignore[arg-type]
        service_model=None,  # type: ignore[arg-type]
        length_model=length_model,
        mean_crps_by_family={},
        manifest_sha256="0" * 64,
        selection_report=None,
        freeze_context=freeze_context,
        baseline_service_model=baseline,
    )
    payload = model_manifest_payload(provisional)
    frozen_ctx = _freeze_context_from_payload(payload["freeze_context"])  # type: ignore[arg-type]
    _verify_live_source_inventory(frozen_ctx)
    final_manifest = ModelManifest(
        schema_version=FROZEN_MANIFEST_SCHEMA_V2,
        frozen=True,
        winning_family=None,  # type: ignore[arg-type]
        service_model=None,  # type: ignore[arg-type]
        length_model=_length_model_from_payload(payload["length_model"], "length_model"),  # type: ignore[arg-type]
        mean_crps_by_family={},
        manifest_sha256=_canonical_payload_sha256(payload),
        selection_report=None,
        freeze_context=frozen_ctx,
        baseline_service_model=_service_model_from_payload(
            payload["baseline_service_model"], "baseline_service_model"  # type: ignore[arg-type]
        ),
    )
    verify_model_manifest(final_manifest, final_manifest.manifest_sha256)
    return final_manifest


def _baseline_service_model_to_payload(
    baseline: object,
    *,
    service_model: ServiceModel,
    length_model: LengthModel,
) -> dict[str, object]:
    """Validate and serialise the D-R3 baseline B0 (token_linear, same contract as the winner)."""
    if not isinstance(baseline, ServiceModel):
        raise ManifestIntegrityError("baseline_service_model must be a ServiceModel")
    if baseline.family != _BASELINE_B0_FAMILY:
        raise ManifestIntegrityError(
            f"baseline_service_model.family must be {_BASELINE_B0_FAMILY!r} (B0, design §8.1), got {baseline.family!r}"
        )
    _validate_contracts_compatible(baseline.contract, length_model.contract)
    if _contract_to_payload(baseline.contract, "baseline_service_model.contract") != _contract_to_payload(
        service_model.contract, "service_model.contract"
    ):
        raise ManifestIntegrityError(
            "baseline_service_model.contract must equal service_model.contract (same information boundary)"
        )
    return _service_model_to_payload(baseline, "baseline_service_model")


def _verify_live_source_inventory(ctx: FreezeContext, project_root: Path = _PROJECT_ROOT) -> None:
    actual_digests, actual_lock_sha = compute_analysis_source_digests(project_root)
    for rel_path in REQUIRED_ANALYSIS_SOURCE_FILES:
        frozen_sha = ctx.source_file_digests.get(rel_path)
        actual_sha = actual_digests.get(rel_path)
        if frozen_sha != actual_sha:
            raise ManifestIntegrityError(
                f"analysis source digest mismatch for {rel_path}: frozen={frozen_sha!r} != current={actual_sha!r}"
            )
    if ctx.dependency_lock_sha256 != actual_lock_sha:
        raise ManifestIntegrityError(
            f"dependency_lock_sha256 mismatch: frozen={ctx.dependency_lock_sha256!r} != current={actual_lock_sha!r}"
        )


def verify_model_manifest(manifest: ModelManifest, expected_sha256: str) -> None:
    """Recompute canonical v2 manifest SHA-256 and verify against both stored and external anchor digests."""
    exp_sha = _require_hex64(expected_sha256, "expected_sha256")
    if not isinstance(manifest, ModelManifest):
        raise ManifestIntegrityError(f"manifest must be a ModelManifest, got {type(manifest)!r}")
    stored_sha = _require_hex64(manifest.manifest_sha256, "manifest.manifest_sha256")
    payload = model_manifest_payload(manifest)
    recomputed_sha = _canonical_payload_sha256(payload)
    if recomputed_sha != stored_sha:
        raise ManifestIntegrityError(
            f"recomputed manifest SHA-256 {recomputed_sha} != stored manifest_sha256 {stored_sha}"
        )
    if recomputed_sha != exp_sha:
        raise ManifestIntegrityError(
            f"recomputed manifest SHA-256 {recomputed_sha} != expected_sha256 {exp_sha}"
        )
    assert manifest.freeze_context is not None
    _verify_live_source_inventory(manifest.freeze_context)


def freeze_models(
    models: Mapping[str, Any],
    selection_report: SelectionReport,
    *,
    freeze_context: FreezeContext | None = None,
    train_rho_rows: Sequence[Mapping[str, Any]] | None = None,
) -> ModelManifest:
    """Freeze fitted length and winning service models into an immutable, content-verified v2 ModelManifest.

    ``train_rho_rows`` are the TRAIN rows a *_rho winner was fitted on; required for a *_rho winner
    and refused otherwise. The stored clamp interval must equal the model's signed interval and
    [min, max] of their rho_target (record 1 §5b, reviewer ruling 2026-12-08 Q13)."""
    if freeze_context is None or not isinstance(freeze_context, FreezeContext):
        raise ManifestIntegrityError("freeze_models requires an explicit FreezeContext")
    if not isinstance(models, Mapping) or set(models.keys()) not in (
        {"length", "service"},
        {"length", "service", "baseline"},
    ):
        raise ManifestIntegrityError(
            "models must be a mapping with exact keys {'length', 'service'} or {'length', 'service', 'baseline'}"
        )

    length_model = models["length"]
    service_model = models["service"]
    if not isinstance(length_model, LengthModel) or not isinstance(service_model, ServiceModel):
        raise ManifestIntegrityError(
            "models['length'] must be LengthModel and models['service'] must be ServiceModel"
        )
    if not isinstance(selection_report, SelectionReport):
        raise ManifestIntegrityError("selection_report must be a SelectionReport")
    # D-R1 (decision record 2026-11-13, signed): an unconverged length model is never frozen.
    if length_model.converged is not True:
        raise ManifestIntegrityError(
            f"length model did not converge ({length_model.iterations} iterations); refusing to freeze"
        )

    _check_rho_clamp_against_train_rho(service_model, train_rho_rows)

    frozen_ctx = _freeze_context_from_payload(
        _validate_freeze_context(
            freeze_context,
            service_model=service_model,
            length_model=length_model,
            selection_report=selection_report,
        )
    )
    _verify_live_source_inventory(frozen_ctx)

    frozen_service = _service_model_from_payload(
        _service_model_to_payload(service_model, "service_model")
    )
    frozen_length = _length_model_from_payload(
        _length_model_to_payload(length_model, "length_model")
    )
    frozen_selection = _selection_report_from_payload(
        _selection_report_to_payload(selection_report)
    )
    frozen_baseline: ServiceModel | None = None
    if "baseline" in models:
        frozen_baseline = _service_model_from_payload(
            _baseline_service_model_to_payload(
                models["baseline"], service_model=frozen_service, length_model=frozen_length
            ),
            "baseline_service_model",
        )

    provisional = ModelManifest(
        schema_version=FROZEN_MANIFEST_SCHEMA_V2,
        frozen=True,
        winning_family=frozen_selection.winning_family,
        service_model=frozen_service,
        length_model=frozen_length,
        mean_crps_by_family=dict(frozen_selection.mean_crps_by_family),
        manifest_sha256="0" * 64,
        selection_report=frozen_selection,
        freeze_context=frozen_ctx,
        baseline_service_model=frozen_baseline,
    )
    payload = model_manifest_payload(provisional)
    digest = _canonical_payload_sha256(payload)
    final_manifest = ModelManifest(
        schema_version=FROZEN_MANIFEST_SCHEMA_V2,
        frozen=True,
        winning_family=frozen_selection.winning_family,
        service_model=frozen_service,
        length_model=frozen_length,
        mean_crps_by_family=dict(frozen_selection.mean_crps_by_family),
        manifest_sha256=digest,
        selection_report=frozen_selection,
        freeze_context=frozen_ctx,
        baseline_service_model=frozen_baseline,
    )
    verify_model_manifest(final_manifest, digest)
    return final_manifest


def _check_rho_clamp_against_train_rho(
    service_model: ServiceModel, train_rho_rows: Sequence[Mapping[str, Any]] | None
) -> None:
    """Reviewer ruling 2026-12-08 Q13 point 2: refuse a *_rho freeze whose stored clamp is not the
    [min, max] of rho_target over the train_rho rows of one model with that signed interval."""
    if not family_parts(service_model.family)[1]:
        if train_rho_rows is not None:
            raise ManifestIntegrityError(
                f"train_rho_rows given for family={service_model.family!r}, which has no ln rho_nom column"
            )
        return
    if not train_rho_rows:
        raise ManifestIntegrityError(
            f"freezing a *_rho kernel ({service_model.family!r}) needs its train_rho rows to check the clamp"
        )
    require_split(train_rho_rows, "TRAIN", caller="freeze_models(train_rho_rows)")
    try:
        signed = rho_nom_clamp_for_rows(train_rho_rows)
    except ValueError as exc:
        raise ManifestIntegrityError(f"train_rho rows: {exc}") from exc
    loads = []
    for r in train_rho_rows:
        value = r.get("rho_target")
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value <= 0:
            raise ManifestIntegrityError(f"train_rho row without a positive finite rho_target: {value!r}")
        loads.append(float(value))
    observed = (min(loads), max(loads))
    stored = service_model.rho_nom_clamp
    if stored != signed or stored != observed:
        raise ManifestIntegrityError(
            f"rho_nom clamp mismatch: stored {stored}, signed for the train_rho model {signed}, "
            f"[min, max] of train_rho rho_target {observed}"
        )


def _write_atomic_file(path: Path, content: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        os.write(fd, content)
        os.fsync(fd)
    finally:
        os.close(fd)


def _fsync_directory(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


# Record 2 of 2026-12-07 §1.2 (batch plan A4; reviewer ruling 2026-12-08 Q7): the v4 G5 status is a
# reported diagnostic written into the v2 receipt after G5 was computed on the frozen FROZEN_WP5
# contract (``pipeline_v4.g5_status`` / ``g5_not_evaluated_status``). It never blocks the freeze.
G5_RECEIPT_KEY = "g5_diagnostic"
# Plan D Task 5: the v2 receipt may name the manifest a manifest derives from (3B from 7B; null for 7B).
PARENT_MANIFEST_RECEIPT_KEY = "parent_manifest_sha256"
# Plan D Task 6 additions A5, A6 (reviewer ruling 2026-12-07 C.2): the 3B receipt records the refit of
# the 7B family on 3B TRAIN (rows, run ids, row count; for a *_rho family the loads, gamma_rho and
# whether gamma_rho is identified). Written only beside a non-null parent_manifest_sha256.
REFIT_3B_RECEIPT_KEY = "refit_3b"
_REFIT_3B_KEYS = frozenset({"family", "fit_rows", "run_ids", "n_rows", "mean_scale", "mean_preservation"})
_REFIT_3B_RHO_KEYS = frozenset({"loads", "gamma_rho_identified", "gamma_rho"})


def _validate_refit_3b_block(block: object) -> dict[str, object]:
    """Check the shape of the 3B refit record; return a JSON-normalised copy."""
    if not isinstance(block, Mapping):
        raise ManifestIntegrityError(f"{REFIT_3B_RECEIPT_KEY} must be a mapping")
    keys = set(block)
    if keys not in (set(_REFIT_3B_KEYS), set(_REFIT_3B_KEYS | _REFIT_3B_RHO_KEYS)):
        raise ManifestIntegrityError(f"{REFIT_3B_RECEIPT_KEY}: keys {sorted(keys)} are not the refit record keys")
    out = _deep_normalize_json_value(dict(block), REFIT_3B_RECEIPT_KEY)
    assert isinstance(out, dict)
    if out["family"] not in _COMPLEXITY_RANK or family_parts(str(out["family"]))[1] != ("loads" in out):
        raise ManifestIntegrityError(f"{REFIT_3B_RECEIPT_KEY}: family {out['family']!r} and the rho fields disagree")
    runs = out["run_ids"]
    if not isinstance(runs, list) or not runs or not all(isinstance(r, str) and r for r in runs):
        raise ManifestIntegrityError(f"{REFIT_3B_RECEIPT_KEY}: run_ids must be a non-empty list of strings")
    _require_strict_int(out["n_rows"], f"{REFIT_3B_RECEIPT_KEY}.n_rows", minimum=1)
    if "loads" in out and not isinstance(out["gamma_rho_identified"], bool):
        raise ManifestIntegrityError(f"{REFIT_3B_RECEIPT_KEY}: gamma_rho_identified must be a bool")
    return out
_G5_RECEIPT_FIELDS = frozenset({
    "gate", "role", "blocks", "outcome", "adequacy_decision", "report_sha256", "failing_sub_gates",
    "table3_g5_status", "caption_g5_status", "adequacy_claim_allowed", "record",
})
_G5_RECEIPT_OUTCOMES = ("PASS", "FAIL", "INCONCLUSIVE", "NOT_EVALUATED")


def _validate_g5_receipt_block(block: object) -> dict[str, object]:
    """Check the shape of the receipt's G5 status block; return a JSON-normalised copy."""
    if not isinstance(block, Mapping) or set(block) != _G5_RECEIPT_FIELDS:
        got = sorted(block) if isinstance(block, Mapping) else type(block).__name__
        raise ManifestIntegrityError(f"{G5_RECEIPT_KEY}: keys must be {sorted(_G5_RECEIPT_FIELDS)}, got {got}")
    out = dict(block)
    if out["gate"] != "G5" or out["role"] != "DIAGNOSTIC" or out["blocks"] is not False:
        raise ManifestIntegrityError(f"{G5_RECEIPT_KEY}: must be the G5 diagnostic (role DIAGNOSTIC, blocks false)")
    if out["outcome"] not in _G5_RECEIPT_OUTCOMES:
        raise ManifestIntegrityError(f"{G5_RECEIPT_KEY}: outcome {out['outcome']!r} not in {_G5_RECEIPT_OUTCOMES}")
    if out["report_sha256"] is None:
        if out["outcome"] != "NOT_EVALUATED":
            raise ManifestIntegrityError(f"{G5_RECEIPT_KEY}: an evaluated G5 needs its report_sha256")
    elif not _is_hex64(out["report_sha256"]):
        raise ManifestIntegrityError(f"{G5_RECEIPT_KEY}: report_sha256 must be a 64-hex SHA-256 or null")
    subs = out["failing_sub_gates"]
    if not isinstance(subs, list) or not all(isinstance(x, str) and x for x in subs):
        raise ManifestIntegrityError(f"{G5_RECEIPT_KEY}: failing_sub_gates must be a list of strings")
    for key in ("table3_g5_status", "caption_g5_status", "record"):
        if not isinstance(out[key], str) or not out[key].strip():
            raise ManifestIntegrityError(f"{G5_RECEIPT_KEY}: {key} must be a non-empty string")
    return out


_NO_PARENT_KEY: Any = object()  # "parent_manifest_sha256 not passed": the receipt has no such key


def write_frozen_model_bundle(
    manifest: ModelManifest,
    output_dir: Path,
    *,
    sealed_final_inventory_sha256: str | None = None,
    g5_diagnostic: Mapping[str, object] | None = None,
    parent_manifest_sha256: str | None = _NO_PARENT_KEY,
    refit_3b: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Atomically publish manifest.json and freeze-receipt.json into a new output_dir without overwrite.

    Without ``sealed_final_inventory_sha256`` the receipt is v1 (byte-identical to earlier
    releases). With it the receipt is v2: the v1 keys plus ``sealed_final_inventory_sha256``,
    covered by ``receipt_sha256`` (sample-size record 2026-12-04 §6D.2 a). ``g5_diagnostic`` (v2
    only) adds the v4 G5 status block (record 2 of 2026-12-07 §1.2); without it the bytes are as before.
    ``parent_manifest_sha256`` (v2 only; Plan D Task 5) adds that key, a hex64 digest (the 7B
    manifest a 3B manifest derives from) or ``None`` (written as null: the v4 7B freeze); when the
    keyword is not passed the key is absent and the bytes are as before. ``refit_3b`` (Plan D Task 6)
    adds the 3B refit record; it needs a non-null ``parent_manifest_sha256``.
    """
    sealed_digest: str | None = None
    if sealed_final_inventory_sha256 is not None:
        sealed_digest = _require_hex64(
            sealed_final_inventory_sha256, "sealed_final_inventory_sha256"
        )
    write_parent = parent_manifest_sha256 is not _NO_PARENT_KEY
    parent_digest: str | None = None
    if write_parent:
        if sealed_digest is None:
            raise ManifestIntegrityError("parent_manifest_sha256 is written only into the v2 (v4 freeze) receipt")
        if parent_manifest_sha256 is not None:
            parent_digest = _require_hex64(parent_manifest_sha256, "parent_manifest_sha256")
    refit_block: dict[str, object] | None = None
    if refit_3b is not None:
        if parent_digest is None:
            raise ManifestIntegrityError(
                f"{REFIT_3B_RECEIPT_KEY} is written only into a v2 receipt with a parent_manifest_sha256"
            )
        refit_block = _validate_refit_3b_block(refit_3b)
    g5_block: dict[str, object] | None = None
    if g5_diagnostic is not None:
        if sealed_digest is None:
            raise ManifestIntegrityError(f"{G5_RECEIPT_KEY} is written only into the v2 (v4 freeze) receipt")
        g5_block = _validate_g5_receipt_block(g5_diagnostic)
    if not isinstance(output_dir, Path):
        output_dir = Path(output_dir)
    verify_model_manifest(manifest, manifest.manifest_sha256)
    assert manifest.freeze_context is not None
    # a manifest with no eligible kernel (F6) has no selection report: its receipt records null
    crps_impl = None if manifest.selection_report is None else manifest.selection_report.crps_implementation_version

    if output_dir.is_symlink() or output_dir.exists():
        raise ManifestIntegrityError(
            f"refusing to overwrite existing freeze output_dir: {output_dir}"
        )
    parent_dir = output_dir.parent
    parent_dir.mkdir(parents=True, exist_ok=True)
    _assert_no_symlink_chain(output_dir)

    manifest_dict = {
        **model_manifest_payload(manifest),
        "manifest_sha256": manifest.manifest_sha256,
    }
    manifest_bytes = _canonical_json_bytes(manifest_dict)
    manifest_file_sha256 = hashlib.sha256(manifest_bytes).hexdigest()

    sel_prov_sha = _canonical_payload_sha256(
        _deep_normalize_json_value(
            manifest.freeze_context.selection_provenance, "selection_provenance"
        )  # type: ignore[arg-type]
    )
    src_inv_sha = _canonical_payload_sha256(
        {
            "source_file_digests": dict(manifest.freeze_context.source_file_digests),
            "dependency_lock_sha256": manifest.freeze_context.dependency_lock_sha256,
        }
    )
    receipt_core: dict[str, object] = {
        "schema_version": MODEL_FREEZE_RECEIPT_SCHEMA_V1,
        "manifest_schema_version": manifest.schema_version,
        "manifest_payload_sha256": manifest.manifest_sha256,
        "manifest_file_sha256": manifest_file_sha256,
        "selection_provenance_sha256": sel_prov_sha,
        "source_inventory_sha256": src_inv_sha,
        "crps_policy_schema_version": manifest.freeze_context.crps_policy.schema_version,
        "crps_implementation_version": crps_impl,
        "units": str(manifest.freeze_context.evaluation_policy["units"]),
        "winning_family": manifest.winning_family,
    }
    if sealed_digest is not None:
        receipt_core["schema_version"] = MODEL_FREEZE_RECEIPT_SCHEMA_V2
        receipt_core["sealed_final_inventory_sha256"] = sealed_digest
    if g5_block is not None:
        receipt_core[G5_RECEIPT_KEY] = g5_block
    if write_parent:
        receipt_core[PARENT_MANIFEST_RECEIPT_KEY] = parent_digest
    if refit_block is not None:
        receipt_core[REFIT_3B_RECEIPT_KEY] = refit_block
    receipt_sha256 = _canonical_payload_sha256(receipt_core)
    receipt_full = {
        **receipt_core,
        "receipt_sha256": receipt_sha256,
    }
    receipt_bytes = _canonical_json_bytes(receipt_full)

    staging_dir = parent_dir / f".{output_dir.name}.staging-{uuid.uuid4().hex}"
    staging_dir.mkdir(parents=False, exist_ok=False)
    published = False
    try:
        _write_atomic_file(staging_dir / "manifest.json", manifest_bytes)
        _write_atomic_file(staging_dir / "freeze-receipt.json", receipt_bytes)
        _fsync_directory(staging_dir)
        _rename_no_replace(staging_dir, output_dir)
        published = True
        _fsync_directory(parent_dir)
    except FileExistsError as exc:
        raise ManifestIntegrityError(f"freeze output_dir already exists: {output_dir}") from exc
    finally:
        if not published and staging_dir.exists():
            for child in staging_dir.iterdir():
                try:
                    child.unlink()
                except OSError:
                    pass
            try:
                staging_dir.rmdir()
            except OSError:
                pass

    return {
        "manifest_path": output_dir / "manifest.json",
        "receipt_path": output_dir / "freeze-receipt.json",
        "manifest_sha256": manifest.manifest_sha256,
        "manifest_file_sha256": manifest_file_sha256,
        "receipt_sha256": receipt_sha256,
        "receipt": receipt_full,
    }


def read_verified_freeze_receipt(receipt_path: Path, *, expected_receipt_sha256: str) -> dict[str, Any]:
    """Read and verify a model-freeze receipt (v1 or v2) against an external receipt SHA-256 anchor.

    Checks the key set per schema (v2: the v1 keys, ``sealed_final_inventory_sha256`` and the
    optional ``g5_diagnostic`` / ``parent_manifest_sha256`` / ``refit_3b``), the hex fields and the recomputed
    ``receipt_sha256``; returns the verified mapping. The receipt half of
    ``load_frozen_model_bundle`` (Plan D Task 5); Plan C's gate reads the v2 fields through it.
    """
    exp_receipt_sha = _require_hex64(expected_receipt_sha256, "expected_receipt_sha256")
    r_path = Path(receipt_path)
    _assert_no_symlink_chain(r_path)
    if not r_path.is_file():
        raise ManifestIntegrityError(f"missing freeze receipt file: {r_path}")

    receipt_raw = r_path.read_text(encoding="utf-8")
    receipt_obj = _strict_json_loads(receipt_raw, context="freeze-receipt.json")
    expected_receipt_keys = {
        "schema_version",
        "manifest_schema_version",
        "manifest_payload_sha256",
        "manifest_file_sha256",
        "selection_provenance_sha256",
        "source_inventory_sha256",
        "crps_policy_schema_version",
        "crps_implementation_version",
        "units",
        "winning_family",
        "receipt_sha256",
    }
    receipt_keys = set(receipt_obj.keys())
    v2_optional = receipt_keys - expected_receipt_keys - {"sealed_final_inventory_sha256"}
    if receipt_keys == expected_receipt_keys:
        expected_receipt_schema = MODEL_FREEZE_RECEIPT_SCHEMA_V1
    elif (
        expected_receipt_keys | {"sealed_final_inventory_sha256"} <= receipt_keys
        and v2_optional <= {G5_RECEIPT_KEY, PARENT_MANIFEST_RECEIPT_KEY, REFIT_3B_RECEIPT_KEY}
    ):
        expected_receipt_schema = MODEL_FREEZE_RECEIPT_SCHEMA_V2
        if G5_RECEIPT_KEY in receipt_obj:
            _validate_g5_receipt_block(receipt_obj[G5_RECEIPT_KEY])
        parent = receipt_obj.get(PARENT_MANIFEST_RECEIPT_KEY)
        if parent is not None:
            _require_hex64(parent, f"receipt.{PARENT_MANIFEST_RECEIPT_KEY}")
        if REFIT_3B_RECEIPT_KEY in receipt_obj:
            if parent is None:
                raise ManifestIntegrityError(f"receipt.{REFIT_3B_RECEIPT_KEY} needs a non-null parent_manifest_sha256")
            _validate_refit_3b_block(receipt_obj[REFIT_3B_RECEIPT_KEY])
    else:
        raise ManifestIntegrityError(
            f"freeze-receipt.json keys mismatch: {sorted(receipt_obj.keys())}"
        )
    if receipt_obj["schema_version"] != expected_receipt_schema:
        raise ManifestIntegrityError(
            f"unsupported freeze receipt schema_version: {receipt_obj['schema_version']!r}"
        )
    if expected_receipt_schema == MODEL_FREEZE_RECEIPT_SCHEMA_V2:
        _require_hex64(
            receipt_obj["sealed_final_inventory_sha256"], "receipt.sealed_final_inventory_sha256"
        )
    if receipt_obj["manifest_schema_version"] != FROZEN_MANIFEST_SCHEMA_V2:
        raise ManifestIntegrityError(
            f"unsupported manifest_schema_version in receipt: {receipt_obj['manifest_schema_version']!r}"
        )
    stored_receipt_sha = _require_hex64(receipt_obj["receipt_sha256"], "receipt.receipt_sha256")
    receipt_core = {k: v for k, v in receipt_obj.items() if k != "receipt_sha256"}
    recomputed_receipt_sha = _canonical_payload_sha256(receipt_core)
    if recomputed_receipt_sha != stored_receipt_sha:
        raise ManifestIntegrityError(
            f"recomputed receipt_sha256 {recomputed_receipt_sha} != stored {stored_receipt_sha}"
        )
    if recomputed_receipt_sha != exp_receipt_sha:
        raise ManifestIntegrityError(
            f"recomputed receipt_sha256 {recomputed_receipt_sha} != expected_receipt_sha256 {exp_receipt_sha}"
        )

    return dict(receipt_obj)


def load_frozen_model_bundle(
    manifest_path: Path,
    receipt_path: Path,
    *,
    expected_receipt_sha256: str,
) -> tuple[ModelManifest, str]:
    """Load and verify a frozen model bundle against an external receipt SHA-256 anchor."""
    _require_hex64(expected_receipt_sha256, "expected_receipt_sha256")
    m_path = Path(manifest_path)
    r_path = Path(receipt_path)
    _assert_no_symlink_chain(r_path)
    _assert_no_symlink_chain(m_path)
    if not r_path.is_file():
        raise ManifestIntegrityError(f"missing freeze receipt file: {r_path}")
    if not m_path.is_file():
        raise ManifestIntegrityError(f"missing frozen manifest file: {m_path}")
    receipt_obj = read_verified_freeze_receipt(r_path, expected_receipt_sha256=expected_receipt_sha256)

    manifest_bytes = m_path.read_bytes()
    actual_manifest_file_sha = hashlib.sha256(manifest_bytes).hexdigest()
    expected_manifest_file_sha = _require_hex64(
        receipt_obj["manifest_file_sha256"], "receipt.manifest_file_sha256"
    )
    if actual_manifest_file_sha != expected_manifest_file_sha:
        raise ManifestIntegrityError(
            f"manifest.json file SHA-256 {actual_manifest_file_sha} != receipt manifest_file_sha256 {expected_manifest_file_sha}"
        )

    manifest_obj = _strict_json_loads(manifest_bytes.decode("utf-8"), context="manifest.json")
    expected_manifest_keys = {
        "schema_version",
        "frozen",
        "winning_family",
        "service_model",
        "length_model",
        "mean_crps_by_family",
        "selection_report",
        "freeze_context",
        "manifest_sha256",
    }
    if set(manifest_obj.keys()) not in (
        expected_manifest_keys,
        expected_manifest_keys | {"baseline_service_model"},
    ):
        raise ManifestIntegrityError(
            f"manifest.json keys mismatch: {sorted(manifest_obj.keys())}"
        )
    if manifest_obj["frozen"] is not True:
        raise ManifestIntegrityError("manifest.json frozen flag must be True")
    mean_crps_raw = manifest_obj["mean_crps_by_family"]
    if not isinstance(mean_crps_raw, Mapping):
        raise ManifestIntegrityError("manifest.json mean_crps_by_family must be an object")

    # F6 (reviewer ruling 2026-12-08 Q30): a manifest with no eligible kernel has null service_model,
    # selection_report and winning_family; model_manifest_payload checks they are null together.
    no_kernel = manifest_obj["service_model"] is None
    manifest = ModelManifest(
        schema_version=str(manifest_obj["schema_version"]),
        frozen=True,
        winning_family=(
            None if no_kernel and manifest_obj["winning_family"] is None else str(manifest_obj["winning_family"])
        ),  # type: ignore[arg-type]
        service_model=(
            None if no_kernel else _service_model_from_payload(manifest_obj["service_model"], "service_model")  # type: ignore[arg-type]
        ),
        length_model=_length_model_from_payload(manifest_obj["length_model"], "length_model"),  # type: ignore[arg-type]
        mean_crps_by_family={
            str(k): _require_strict_float(v, f"manifest.mean_crps_by_family[{k}]")
            for k, v in mean_crps_raw.items()
        },
        manifest_sha256=_require_hex64(manifest_obj["manifest_sha256"], "manifest.manifest_sha256"),
        selection_report=(
            None
            if no_kernel and manifest_obj["selection_report"] is None
            else _selection_report_from_payload(manifest_obj["selection_report"])  # type: ignore[arg-type]
        ),
        freeze_context=_freeze_context_from_payload(manifest_obj["freeze_context"]),  # type: ignore[arg-type]
        baseline_service_model=(
            _service_model_from_payload(
                manifest_obj["baseline_service_model"],  # type: ignore[arg-type]
                "baseline_service_model",
            )
            if "baseline_service_model" in manifest_obj
            else None
        ),
    )

    expected_payload_sha = _require_hex64(
        receipt_obj["manifest_payload_sha256"], "receipt.manifest_payload_sha256"
    )
    verify_model_manifest(manifest, expected_payload_sha)
    assert manifest.freeze_context is not None

    sel_prov_sha = _canonical_payload_sha256(
        _deep_normalize_json_value(
            manifest.freeze_context.selection_provenance, "selection_provenance"
        )  # type: ignore[arg-type]
    )
    if sel_prov_sha != receipt_obj["selection_provenance_sha256"]:
        raise ManifestIntegrityError(
            "selection_provenance_sha256 mismatch between manifest and receipt"
        )

    src_inv_sha = _canonical_payload_sha256(
        {
            "source_file_digests": dict(manifest.freeze_context.source_file_digests),
            "dependency_lock_sha256": manifest.freeze_context.dependency_lock_sha256,
        }
    )
    if src_inv_sha != receipt_obj["source_inventory_sha256"]:
        raise ManifestIntegrityError(
            "source_inventory_sha256 mismatch between manifest and receipt"
        )
    if receipt_obj["winning_family"] != manifest.winning_family:
        raise ManifestIntegrityError("winning_family mismatch between manifest and receipt")
    if receipt_obj["units"] != manifest.freeze_context.evaluation_policy["units"]:
        raise ManifestIntegrityError("units mismatch between manifest and receipt")
    if (
        receipt_obj["crps_policy_schema_version"]
        != manifest.freeze_context.crps_policy.schema_version
    ):
        raise ManifestIntegrityError(
            "crps_policy_schema_version mismatch between manifest and receipt"
        )

    return (manifest, expected_payload_sha)


__all__ = [
    "CRPS_IMPLEMENTATION_VERSION",
    "CRPS_IMPLEMENTATION_VERSION_B4",
    "CRPS_POLICY_SCHEMA_VERSION",
    "DEPENDENCY_LOCK_RELPATH",
    "FROZEN_MANIFEST_SCHEMA_V1",
    "FROZEN_MANIFEST_SCHEMA_V2",
    "MODEL_FREEZE_RECEIPT_SCHEMA_V1",
    "MODEL_FREEZE_RECEIPT_SCHEMA_V2",
    "QUEUE_POLICY_SCHEMA_VERSION",
    "REQUIRED_ANALYSIS_SOURCE_FILES",
    "S0_POLICY_SCHEMA_VERSION",
    "CrpsNumericalError",
    "CrpsPolicy",
    "CrpsResult",
    "DistributionSpec",
    "FreezeContext",
    "FutureFeatureLeakageError",
    "ManifestIntegrityError",
    "ModelManifest",
    "QueuePolicy",
    "S0Eligibility",
    "S0FitResult",
    "S0Policy",
    "SelectionReport",
    "ServiceModel",
    "ServiceMoments",
    "UncertaintyPolicy",
    "UnsupportedTailContractError",
    "build_default_feature_policy",
    "build_t9_evaluation_policy",
    "build_t10_evaluation_policy",
    "compute_analysis_source_digests",
    "crps_distribution",
    "crps_from_cdf",
    "crps_mixture",
    "crps_mixture_dispatch",
    "distribution_moments",
    "distribution_quantile",
    "fit_s0",
    "fit_service",
    "freeze_models",
    "freeze_models_no_kernel",
    "is_s0_mark_supported",
    "load_frozen_model_bundle",
    "mixture_moments",
    "model_manifest_payload",
    "online_cdf",
    "online_mixture_components",
    "online_service_moments",
    "oracle_cdf",
    "read_verified_freeze_receipt",
    "s0_identity_payload",
    "s0_models_from_identity_payload",
    "sample_distribution",
    "sample_online_service",
    "sample_service",
    "score_service_observation",
    "select_s0_training_rows",
    "select_service_family",
    "service_distribution_spec",
    "service_median",
    "service_moments",
    "verify_model_manifest",
    "write_frozen_model_bundle",
]
