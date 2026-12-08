"""Immutable, offline NVIDIA campaign configuration and run inventory.

This module only validates the specified design-review campaign contract and expands its static
inventory.  It deliberately does not resolve capacity, absolute arrival rates,
hardware identity, or perform any runtime action.
"""

from __future__ import annotations

import hashlib
import json
import math
import tomllib
from collections.abc import Mapping
from dataclasses import asdict, dataclass, is_dataclass, replace
from enum import Enum
from pathlib import Path
from typing import Any

try:
    from paper1.pilot_workload import canonical_json_bytes
except ImportError:  # pragma: no cover

    def canonical_json_bytes(value: object) -> bytes:
        def _default(item: object) -> object:
            if is_dataclass(item) and not isinstance(item, type):
                return asdict(item)
            if isinstance(item, Enum):
                return item.value
            raise TypeError(f"cannot canonically serialize {type(item).__name__}")

        return (
            json.dumps(
                value,
                default=_default,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
            + b"\n"
        )


class GenerationMode(str, Enum):
    FIXED_LENGTH = "FIXED_LENGTH"
    NATURAL_EOS = "NATURAL_EOS"


class Split(str, Enum):
    TRAIN = "TRAIN"
    SELECTION = "SELECTION"
    FINAL = "FINAL"


class ArrivalMode(str, Enum):
    SEQUENTIAL = "SEQUENTIAL"
    CLOSED_LOOP = "CLOSED_LOOP"
    POISSON_RHO = "POISSON_RHO"
    PERIODIC_POISSON = "PERIODIC_POISSON"
    # Schema 1.3.0 only (DR-4 R4.9b): renewal arrivals with Gamma inter-arrival times.
    GAMMA_RENEWAL = "GAMMA_RENEWAL"


class SamplingClass(str, Enum):
    ORDINARY = "ORDINARY"
    TAIL = "TAIL"


class ContractMode(str, Enum):
    LEGACY_V1 = "LEGACY_V1"
    PILOT_ONLY = "PILOT_ONLY"
    DEVELOPMENT = "DEVELOPMENT"
    FINAL = "FINAL"
    FULL_STUDY = "FULL_STUDY"


@dataclass(frozen=True, slots=True)
class HardwareConfig:
    gpu: str
    gpu_count: int
    min_vcpu: int
    min_ram_gb: int
    container_disk_gb: int
    persistent_volume_gb: int


@dataclass(frozen=True, slots=True)
class ServingConfig:
    engine: str
    engine_version: str
    image: str
    precision: str
    tensor_parallel_size: int
    pipeline_parallel_size: int
    replicas: int
    max_model_len: int
    max_num_seqs: int
    max_num_batched_tokens: int
    scheduler: str
    chunked_prefill: bool
    prefix_cache: bool
    async_scheduling: bool
    gpu_memory_utilization: float
    kv_cache_dtype: str


@dataclass(frozen=True, slots=True)
class GenerationConfig:
    temperature: float
    top_p: float
    top_k: int
    repetition_penalty: float
    presence_penalty: float
    frequency_penalty: float
    n: int
    request_seed_enabled: bool


@dataclass(frozen=True, slots=True)
class LimitsConfig:
    request_timeout_s: int
    drain_timeout_s: int
    warmup_min_completions: int
    warmup_max_completions: int
    warmup_attempt_ceiling: int
    warmup_timeout_s: int
    outstanding_cap: int


@dataclass(frozen=True, slots=True)
class SamplingConfig:
    ordinary_completion_target: int
    ordinary_attempt_budget: int
    tail_completion_target: int
    tail_attempt_budget: int


@dataclass(frozen=True, slots=True)
class ModelConfig:
    model_id: str
    repository_id: str
    revision: str


@dataclass(frozen=True, slots=True)
class SeedSplit:
    seed: int
    split: Split


@dataclass(frozen=True, slots=True)
class WorkloadRef:
    """Schema 1.2.0 pointer to the release asset set serving the real-prompt slice."""

    assets: str
    prompt_bank: str
    slice_dir: str


@dataclass(frozen=True, slots=True)
class CellConfig:
    stage: str
    cell_id: str
    model_id: str
    input_tokens: int | None
    output_max_tokens: int | None
    client_concurrency: int | None
    workload_id: str | None
    rho_nominal: float | None
    generation_modes: tuple[GenerationMode, ...]
    arrival_mode: ArrivalMode
    sampling_class: SamplingClass
    seed_splits: tuple[SeedSplit, ...]
    phase_period_s: int | None
    phase_low_seconds: int | None
    phase_low_rho: float | None
    phase_high_rho: float | None
    selection_sampling_class: SamplingClass | None = None
    # Schema 1.2.0 only; absent from serialised bytes for 1.0.0/1.1.0.
    family_mix: str | None = None
    diagnostic: bool = False
    weights_required: str | None = None
    # Schema 1.3.0 only; absent from serialised bytes for every older schema.
    completion_target: int | None = None
    attempt_budget: int | None = None
    interarrival_shape: float | None = None
    request_sequence_from: str | None = None

    def split_for(self, seed: int) -> Split:
        for seed_split in self.seed_splits:
            if seed_split.seed == seed:
                return seed_split.split
        raise ValueError(f"cell {self.stage}/{self.cell_id} does not define seed {seed}")

    def sampling_class_for(self, split: Split) -> SamplingClass:
        if split is Split.SELECTION and self.selection_sampling_class is not None:
            return self.selection_sampling_class
        return self.sampling_class


@dataclass(frozen=True, slots=True)
class FinalSampleSize:
    """Where the E3 per-run targets of a 1.3.0 FINAL config come from (S6 decision Q2).

    ``PROVISIONAL``: the pre-pilot values of DR-4 section 1; a FINAL run may not start from it.
    ``SIGNED``: the values of the signed sample-size record, bound by path and SHA-256.
    """

    status: str
    record: str | None = None
    record_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class CapacityQualificationConfig:
    """Schema 1.3.0 ``[capacity_qualification]`` table (signed uniform-cap amendment B2, reviewer R5).

    ``replicates``: closed-loop mu_hat(16) qualification runs per model (pilot 2, DEV and FINAL 1).
    ``qualification_completions``: D16 target n of each run (1 600, or 3 200 after pilot 2).
    """

    replicates: int
    qualification_completions: int


CAPACITY_QUALIFICATION_CONFIG_MISSING = "CAPACITY_QUALIFICATION_CONFIG_MISSING"
CAPACITY_QUALIFICATION_CONFIG_INVALID = "CAPACITY_QUALIFICATION_CONFIG_INVALID"
CAPACITY_QUALIFICATION_REPLICATES = (1, 2)
CAPACITY_QUALIFICATION_COMPLETIONS = (1600, 3200)
_CAPACITY_QUALIFICATION_FIELDS = ("replicates", "qualification_completions")


@dataclass(frozen=True, slots=True)
class CampaignConfig:
    schema_version: str
    campaign_id: str
    seeds: tuple[int, ...]
    hardware: HardwareConfig
    serving: ServingConfig
    generation: GenerationConfig
    limits: LimitsConfig
    sampling: SamplingConfig
    models: tuple[ModelConfig, ...]
    cells: tuple[CellConfig, ...]
    contract_mode: ContractMode | None = None
    workload: WorkloadRef | None = None
    # Schema 1.3.0 only; absent from serialised bytes for every older schema.
    reserve_seeds: tuple[int, ...] = ()
    final_sample_size: FinalSampleSize | None = None
    # B2 (2026-11-25): absent from serialised bytes when None, so older v4 contracts keep their bytes.
    capacity_qualification: CapacityQualificationConfig | None = None

    @property
    def resolved_contract_mode(self) -> ContractMode:
        if self.contract_mode is not None:
            return self.contract_mode
        return _expected_contract_mode(self.schema_version, self.campaign_id)

    def to_json_bytes(self) -> bytes:
        """Return stable, checksum-ready serialization of the frozen contract."""
        payload = asdict(self)
        if self.contract_mode is None or self.schema_version == "1.0.0":
            payload.pop("contract_mode", None)
        if self.capacity_qualification is None:
            payload.pop("capacity_qualification", None)
        if self.schema_version == "1.0.0" and all(
            cell.selection_sampling_class is None for cell in self.cells
        ):
            for cell_dict in payload["cells"]:
                cell_dict.pop("selection_sampling_class", None)
        if not _at_least_v3(self.schema_version):
            payload.pop("workload", None)
            for cell_dict in payload["cells"]:
                for name in _V3_CELL_FIELDS:
                    cell_dict.pop(name, None)
        if self.schema_version != V4_SCHEMA_VERSION:
            for name in _V4_ROOT_FIELDS:
                payload.pop(name, None)
            for cell_dict in payload["cells"]:
                for name in _V4_CELL_FIELDS:
                    cell_dict.pop(name, None)
        return canonical_json_bytes(payload)


@dataclass(frozen=True, slots=True)
class RunPlan:
    run_id: str
    model_id: str
    stage: str
    cell_id: str
    generation_mode: GenerationMode
    replicate_seed: int
    split: Split
    completion_target: int
    attempt_budget: int
    timeout_s: int
    warmup_min: int
    warmup_max: int
    input_tokens: int | None
    output_max_tokens: int | None
    client_concurrency: int | None
    workload_id: str | None
    rho_nominal: float | None
    arrival_mode: ArrivalMode
    phase_period_s: int | None
    phase_low_seconds: int | None
    phase_low_rho: float | None
    phase_high_rho: float | None
    warmup_attempt_ceiling: int
    warmup_timeout_s: int
    drain_timeout_s: int
    outstanding_cap: int
    actual_lambda: None = None
    family_mix: str | None = None
    diagnostic: bool = False
    weights_required: str | None = None
    interarrival_shape: float | None = None
    request_sequence_from: str | None = None


DEFAULT_LIMITS = LimitsConfig(
    request_timeout_s=300,
    drain_timeout_s=600,
    warmup_min_completions=200,
    warmup_max_completions=400,
    warmup_attempt_ceiling=440,
    warmup_timeout_s=3600,  # by the signed uniform-cap amendment B3 (2026-11-25)
    outstanding_cap=512,
)
PILOT_LIMITS = LimitsConfig(
    request_timeout_s=300,
    drain_timeout_s=600,  # by the signed uniform-cap amendment B3 (2026-11-25)
    warmup_min_completions=100,
    warmup_max_completions=200,
    warmup_attempt_ceiling=220,
    warmup_timeout_s=1800,  # by the signed uniform-cap amendment B3 (2026-11-25)
    outstanding_cap=512,
)
# Limits of the v1-v3 campaigns (before the signed uniform-cap amendment B3, 2026-11-25). Those configs are
# frozen history and still load against these; only v4 campaigns take DEFAULT_LIMITS / PILOT_LIMITS.
LEGACY_DEFAULT_LIMITS = LimitsConfig(
    request_timeout_s=300,
    drain_timeout_s=600,
    warmup_min_completions=200,
    warmup_max_completions=400,
    warmup_attempt_ceiling=440,
    warmup_timeout_s=1800,
    outstanding_cap=512,
)
LEGACY_PILOT_LIMITS = LimitsConfig(
    request_timeout_s=300,
    drain_timeout_s=300,
    warmup_min_completions=100,
    warmup_max_completions=200,
    warmup_attempt_ceiling=220,
    warmup_timeout_s=600,
    outstanding_cap=512,
)
DEFAULT_SAMPLING = SamplingConfig(
    ordinary_completion_target=2000,
    ordinary_attempt_budget=2200,
    tail_completion_target=10000,
    tail_attempt_budget=11000,
)
PILOT_SAMPLING = SamplingConfig(
    ordinary_completion_target=200,
    ordinary_attempt_budget=220,
    tail_completion_target=500,
    tail_attempt_budget=550,
)
PILOT_E1_CELL_IDS: tuple[str, ...] = ("P02", "P03", "P04", "P05")
PILOT_E2_CELL_IDS: tuple[str, ...] = ("Q01", "Q03")
PILOT_OPEN_DEV_CELL_IDS: tuple[str, ...] = ("RHO040", "RHO075", "RHO092")
# Signed uniform-cap amendment A1 (2026-11-25): one MIX1 output cap M* for all four L marks.
MIX1_OUTPUT_CAP: int = 1024
MIX1_REQUIRED_MARKS: tuple[tuple[int, int], ...] = tuple(
    (target, MIX1_OUTPUT_CAP) for target in (64, 256, 1024, 4096)
)
# E1 (L, output) pairs, decoupled from the MIX1 marks by A1 and zipped with PILOT_E1_CELL_IDS.
E1_CELL_MARKS: tuple[tuple[int, int], ...] = ((64, 32), (256, 128), (1024, 256), (4096, 1024))  # P05 by the signed uniform-cap amendment A4 (2026-11-25)
# The MIX1 marks of the v1-v3 campaigns (historical; their pilot E1 cells must cover them).
V3_MIX1_MARKS: tuple[tuple[int, int], ...] = ((64, 32), (256, 128), (1024, 256), (4096, 512))

_ROOT_REQUIRED_FIELDS = frozenset(
    {"schema_version", "campaign_id", "seeds", "hardware", "serving", "generation", "limits", "sampling", "models", "cells"}
)
_ROOT_OPTIONAL_FIELDS = frozenset({"contract_mode"})
V3_SCHEMA_VERSION = "1.2.0"
V4_SCHEMA_VERSION = "1.3.0"
_V4_CELL_FIELDS: tuple[str, ...] = (
    "completion_target", "attempt_budget", "interarrival_shape", "request_sequence_from",
)
_V4_ROOT_FIELDS: tuple[str, ...] = ("reserve_seeds", "final_sample_size", "capacity_qualification")
_FINAL_SAMPLE_SIZE_FIELDS = frozenset({"status"})
_FINAL_SAMPLE_SIZE_OPTIONAL = frozenset({"record", "record_sha256"})
FINAL_SAMPLE_SIZE_PROVISIONAL = "PROVISIONAL"
FINAL_SAMPLE_SIZE_SIGNED = "SIGNED"


def _at_least_v3(schema_version: str) -> bool:
    """Schemas that carry the [workload] table and the v3 cell fields (1.2.0 and 1.3.0)."""
    return schema_version in (V3_SCHEMA_VERSION, V4_SCHEMA_VERSION)
_ROOT_V3_FIELDS = frozenset({"workload"})
_WORKLOAD_FIELDS = frozenset({"assets", "prompt_bank", "slice_dir"})
_V3_CELL_FIELDS: tuple[str, ...] = ("family_mix", "diagnostic", "weights_required")
FAMILY_MIX_VALUES = frozenset({"ALL_NON_EMPTY"})
MIX2_WEIGHTS_FILE = "mix2-weights.json"
V3_OPEN_LOOP_WORKLOAD_IDS = frozenset({"MIX1", "MIX2"})
# Pilot v3 diagnostic cell (ruling R1): one 16-client closed-loop run, excluded from every analysis.
PILOT_V3_DIAGNOSTIC_CELL: tuple[str, str] = ("PILOT", "DIAG16")
PILOT_V3_DIAGNOSTIC_RUNS = 1
# v3 FINAL totals = v2 FINAL (51 runs) + E3 MIX2-RHO075 (3 ORDINARY) + E3 MIX2-RHO092 (3 TAIL).
V3_DEVELOPMENT_RUNS = 135 + 10
V3_FINAL_RUNS = 51 + 6
V3_FINAL_COMPLETIONS = 174_000 + 3 * 2_000 + 3 * 10_000
V3_FINAL_ATTEMPTS = 191_400 + 3 * 2_200 + 3 * 11_000
V3_FULL_STUDY_RUNS = 186 + 16
_HARDWARE_FIELDS = frozenset({"gpu", "gpu_count", "min_vcpu", "min_ram_gb", "container_disk_gb", "persistent_volume_gb"})
_SERVING_FIELDS = frozenset(
    {
        "engine", "engine_version", "image", "precision", "tensor_parallel_size", "pipeline_parallel_size",
        "replicas", "max_model_len", "max_num_seqs", "max_num_batched_tokens", "scheduler", "chunked_prefill",
        "prefix_cache", "async_scheduling", "gpu_memory_utilization", "kv_cache_dtype",
    }
)
_GENERATION_FIELDS = frozenset(
    {"temperature", "top_p", "top_k", "repetition_penalty", "presence_penalty", "frequency_penalty", "n", "request_seed_enabled"}
)
_LIMIT_FIELDS = frozenset(
    {"request_timeout_s", "drain_timeout_s", "warmup_min_completions", "warmup_max_completions", "warmup_attempt_ceiling", "warmup_timeout_s", "outstanding_cap"}
)
_SAMPLING_FIELDS = frozenset(
    {"ordinary_completion_target", "ordinary_attempt_budget", "tail_completion_target", "tail_attempt_budget"}
)
_MODEL_FIELDS = frozenset({"model_id", "repository_id", "revision"})
_CELL_REQUIRED_FIELDS = frozenset(
    {"stage", "cell_id", "model_id", "generation_modes", "arrival_mode", "sampling_class", "seed_splits"}
)
_CELL_OPTIONAL_FIELDS = frozenset(
    {
        "input_tokens",
        "output_max_tokens",
        "client_concurrency",
        "workload_id",
        "rho_nominal",
        "phase_period_s",
        "phase_low_seconds",
        "phase_low_rho",
        "phase_high_rho",
        "selection_sampling_class",
    }
)
_SPECIFIED_CELL_MATRIX_SHA256 = "a86423ef6eb108492211d38d8081ac6782cd225b9d94bcf833cd457e7c2d989a"
_SPECIFIED_CONFIG_SHA256 = "c14cff61c8193d80e76bf797cdb962edf6e8ebe4b07c81ed970f862b10645097"

_CONTRACT_MODE_BY_CAMPAIGN: Mapping[tuple[str, str], ContractMode] = {
    ("1.0.0", "nvidia-campaign-v1"): ContractMode.LEGACY_V1,
    ("1.1.0", "nvidia-campaign-v2-pilot"): ContractMode.PILOT_ONLY,
    ("1.1.0", "nvidia-campaign-v2-dev"): ContractMode.DEVELOPMENT,
    ("1.1.0", "nvidia-campaign-v2-final"): ContractMode.FINAL,
    ("1.1.0", "nvidia-campaign-v2-main"): ContractMode.FULL_STUDY,
    ("1.2.0", "nvidia-campaign-v3-pilot"): ContractMode.PILOT_ONLY,
    ("1.2.0", "nvidia-campaign-v3-dev"): ContractMode.DEVELOPMENT,
    ("1.2.0", "nvidia-campaign-v3-final"): ContractMode.FINAL,
    ("1.2.0", "nvidia-campaign-v3-main"): ContractMode.FULL_STUDY,
    ("1.3.0", "nvidia-campaign-v4-pilot"): ContractMode.PILOT_ONLY,
    ("1.3.0", "nvidia-campaign-v4-dev"): ContractMode.DEVELOPMENT,
    ("1.3.0", "nvidia-campaign-v4-dev-3b"): ContractMode.DEVELOPMENT,
    # DR-4 §5 top-up campaign (Plan A1 Task 9; seed 113 by the signed pre-DEV note §4)
    ("1.3.0", "nvidia-campaign-v4-dev-topup"): ContractMode.DEVELOPMENT,
    # Replacement runs of lost OPEN-DEV SELECTION runs (record 1 of 2026-12-07 §6.1 a; batch plan I3)
    ("1.3.0", "nvidia-campaign-v4-dev-replacement"): ContractMode.DEVELOPMENT,
    ("1.3.0", "nvidia-campaign-v4-final"): ContractMode.FINAL,
    ("1.3.0", "nvidia-campaign-v4-main"): ContractMode.FULL_STUDY,
}


def _weights_required_for(workload_id: str | None) -> str | None:
    """MIX2 cells are gated on the weights file (spec section 7 item 8)."""
    return MIX2_WEIGHTS_FILE if workload_id == "MIX2" else None


def _expected_contract_mode(schema_version: str, campaign_id: str) -> ContractMode:
    mode = _CONTRACT_MODE_BY_CAMPAIGN.get((schema_version, campaign_id))
    if mode is None:
        raise ValueError("campaign schema_version and campaign_id are locked")
    return mode


def _mapping(value: object, context: str) -> Mapping[str, object]:
    if not isinstance(value, dict) or any(type(key) is not str for key in value):
        raise ValueError(f"{context} must be a table")
    return value


def _fields(
    value: object,
    expected: frozenset[str],
    context: str,
    *,
    optional: frozenset[str] = frozenset(),
) -> Mapping[str, object]:
    raw = _mapping(value, context)
    unknown = set(raw) - (expected | optional)
    missing = expected - set(raw)
    if unknown:
        raise ValueError(f"{context} contains unknown fields: {sorted(unknown)}")
    if missing:
        raise ValueError(f"{context} is missing fields: {sorted(missing)}")
    return raw


def _string(value: object, context: str) -> str:
    if type(value) is not str or not value:
        raise ValueError(f"{context} must be a non-empty string")
    return value


def _integer(value: object, context: str, *, positive: bool = False) -> int:
    if type(value) is not int:
        raise ValueError(f"{context} must be an integer, not bool or another type")
    if positive and value <= 0:
        raise ValueError(f"{context} must be positive")
    return value


def _number(value: object, context: str, *, positive: bool = False, nonnegative: bool = False) -> float:
    if type(value) not in {int, float} or not math.isfinite(value):
        raise ValueError(f"{context} must be finite number, not bool")
    number = float(value)
    if positive and number <= 0:
        raise ValueError(f"{context} must be positive")
    if nonnegative and number < 0:
        raise ValueError(f"{context} must be non-negative")
    return number


def _boolean(value: object, context: str) -> bool:
    if type(value) is not bool:
        raise ValueError(f"{context} must be a boolean")
    return value


def _enum(enum_type: type[Enum], value: object, context: str) -> Any:
    try:
        return enum_type(_string(value, context))
    except ValueError as error:
        raise ValueError(f"{context} has an invalid value") from error


def _optional_integer(raw: Mapping[str, object], name: str) -> int | None:
    return None if name not in raw else _integer(raw[name], name, positive=True)


def _optional_number(raw: Mapping[str, object], name: str) -> float | None:
    return None if name not in raw else _number(raw[name], name, positive=True)


def _parse_seed_splits(
    value: object,
    seeds: tuple[int, ...],
    context: str,
    *,
    allow_subset: bool = False,
) -> tuple[SeedSplit, ...]:
    raw = _mapping(value, f"{context}.seed_splits")
    expected = {str(seed) for seed in seeds}
    if allow_subset:
        if not raw or not set(raw).issubset(expected):
            raise ValueError(
                f"{context}.seed_splits must define a non-empty subset of the configured seeds"
            )
        return tuple(
            SeedSplit(
                seed=seed,
                split=_enum(Split, raw[str(seed)], f"{context}.seed_splits.{seed}"),
            )
            for seed in seeds
            if str(seed) in raw
        )
    if set(raw) != expected:
        raise ValueError(f"{context}.seed_splits must define exactly the configured seeds")
    return tuple(
        SeedSplit(seed=seed, split=_enum(Split, raw[str(seed)], f"{context}.seed_splits.{seed}"))
        for seed in seeds
    )


def _parse_cell(
    value: object,
    seeds: tuple[int, ...],
    index: int,
    *,
    schema_version: str = "1.0.0",
) -> CellConfig:
    context = f"cells[{index}]"
    raw = _mapping(value, context)
    is_v3 = _at_least_v3(schema_version)
    is_v4 = schema_version == V4_SCHEMA_VERSION
    allowed = _CELL_REQUIRED_FIELDS | _CELL_OPTIONAL_FIELDS
    if is_v3:
        allowed = allowed | frozenset(_V3_CELL_FIELDS)
    if is_v4:
        allowed = allowed | frozenset(_V4_CELL_FIELDS)
    unknown = set(raw) - allowed
    missing = _CELL_REQUIRED_FIELDS - set(raw)
    if unknown:
        raise ValueError(f"{context} contains unknown fields: {sorted(unknown)}")
    if missing:
        raise ValueError(f"{context} is missing fields: {sorted(missing)}")
    if schema_version == "1.0.0" and "selection_sampling_class" in raw:
        raise ValueError(
            f"{context}.selection_sampling_class requires schema_version 1.1.0"
        )
    generation_values = raw["generation_modes"]
    if not isinstance(generation_values, list) or not generation_values:
        raise ValueError(f"{context}.generation_modes must be a non-empty array")
    generation_modes = tuple(
        _enum(GenerationMode, item, f"{context}.generation_modes") for item in generation_values
    )
    if len(set(generation_modes)) != len(generation_modes):
        raise ValueError(f"{context}.generation_modes contains duplicates")
    workload_id = (
        None if "workload_id" not in raw else _string(raw["workload_id"], f"{context}.workload_id")
    )
    family_mix: str | None = None
    if "family_mix" in raw:
        family_mix = _string(raw["family_mix"], f"{context}.family_mix")
        if family_mix not in FAMILY_MIX_VALUES:
            raise ValueError(
                f"{context}.family_mix must be one of {sorted(FAMILY_MIX_VALUES)}"
            )
    diagnostic = (
        False if "diagnostic" not in raw else _boolean(raw["diagnostic"], f"{context}.diagnostic")
    )
    weights_required = _weights_required_for(workload_id) if is_v3 else None
    if "weights_required" in raw:
        # Derived field; accepted only so canonical JSON re-parses, and only with the derived value.
        given = _string(raw["weights_required"], f"{context}.weights_required")
        if given != weights_required:
            raise ValueError(
                f"{context}.weights_required is derived from workload_id and must be {weights_required!r}"
            )
    arrival_mode = _enum(ArrivalMode, raw["arrival_mode"], f"{context}.arrival_mode")
    if arrival_mode is ArrivalMode.GAMMA_RENEWAL and not is_v4:
        raise ValueError(f"{context}.arrival_mode GAMMA_RENEWAL requires schema_version 1.3.0")
    return CellConfig(
        stage=_string(raw["stage"], f"{context}.stage"),
        cell_id=_string(raw["cell_id"], f"{context}.cell_id"),
        model_id=_string(raw["model_id"], f"{context}.model_id"),
        input_tokens=_optional_integer(raw, "input_tokens"),
        output_max_tokens=_optional_integer(raw, "output_max_tokens"),
        client_concurrency=_optional_integer(raw, "client_concurrency"),
        workload_id=workload_id,
        rho_nominal=_optional_number(raw, "rho_nominal"),
        generation_modes=generation_modes,
        arrival_mode=arrival_mode,
        sampling_class=_enum(SamplingClass, raw["sampling_class"], f"{context}.sampling_class"),
        seed_splits=_parse_seed_splits(
            raw["seed_splits"],
            seeds,
            context,
            allow_subset=(schema_version in ("1.1.0", V3_SCHEMA_VERSION, V4_SCHEMA_VERSION)),
        ),
        phase_period_s=_optional_integer(raw, "phase_period_s"),
        phase_low_seconds=_optional_integer(raw, "phase_low_seconds"),
        phase_low_rho=_optional_number(raw, "phase_low_rho"),
        phase_high_rho=_optional_number(raw, "phase_high_rho"),
        selection_sampling_class=(
            None
            if "selection_sampling_class" not in raw
            else _enum(
                SamplingClass,
                raw["selection_sampling_class"],
                f"{context}.selection_sampling_class",
            )
        ),
        family_mix=family_mix,
        diagnostic=diagnostic,
        weights_required=weights_required,
        completion_target=_optional_integer(raw, "completion_target"),
        attempt_budget=_optional_integer(raw, "attempt_budget"),
        interarrival_shape=_optional_number(raw, "interarrival_shape"),
        request_sequence_from=(
            None
            if "request_sequence_from" not in raw
            else _string(raw["request_sequence_from"], f"{context}.request_sequence_from")
        ),
    )


def _parse_final_sample_size(value: object) -> FinalSampleSize:
    raw = _fields(value, _FINAL_SAMPLE_SIZE_FIELDS, "final_sample_size", optional=_FINAL_SAMPLE_SIZE_OPTIONAL)
    return FinalSampleSize(
        status=_string(raw["status"], "final_sample_size.status"),
        record=None if "record" not in raw else _string(raw["record"], "final_sample_size.record"),
        record_sha256=(
            None
            if "record_sha256" not in raw
            else _string(raw["record_sha256"], "final_sample_size.record_sha256")
        ),
    )


def _parse_capacity_qualification(value: object) -> CapacityQualificationConfig:
    raw = _mapping(value, "capacity_qualification")
    unknown = sorted(set(raw) - set(_CAPACITY_QUALIFICATION_FIELDS))
    if unknown:
        raise ValueError(f"capacity_qualification contains unknown fields: {unknown}")
    missing = [name for name in _CAPACITY_QUALIFICATION_FIELDS if name not in raw]
    if missing:
        raise ValueError(
            f"{CAPACITY_QUALIFICATION_CONFIG_MISSING}: "
            + ", ".join(f"capacity_qualification.{name}" for name in missing)
        )
    replicates = _integer(raw["replicates"], "capacity_qualification.replicates", positive=True)
    completions = _integer(
        raw["qualification_completions"], "capacity_qualification.qualification_completions", positive=True
    )
    if replicates not in CAPACITY_QUALIFICATION_REPLICATES:
        raise ValueError(
            f"{CAPACITY_QUALIFICATION_CONFIG_INVALID}: capacity_qualification.replicates must be one of "
            f"{CAPACITY_QUALIFICATION_REPLICATES}"
        )
    if completions not in CAPACITY_QUALIFICATION_COMPLETIONS:
        raise ValueError(
            f"{CAPACITY_QUALIFICATION_CONFIG_INVALID}: capacity_qualification.qualification_completions must be one of "
            f"{CAPACITY_QUALIFICATION_COMPLETIONS}"
        )
    return CapacityQualificationConfig(replicates=replicates, qualification_completions=completions)


def require_capacity_qualification(config: CampaignConfig) -> CapacityQualificationConfig:
    """The signed ``[capacity_qualification]`` table of a v4 contract; no silent default (R5)."""
    if config.capacity_qualification is None:
        raise ValueError(
            f"{CAPACITY_QUALIFICATION_CONFIG_MISSING}: {config.campaign_id} has no [capacity_qualification] "
            "table (replicates, qualification_completions)"
        )
    return config.capacity_qualification


def _parse_config(raw: Mapping[str, object]) -> CampaignConfig:
    root = _fields(
        raw,
        _ROOT_REQUIRED_FIELDS,
        "campaign",
        optional=_ROOT_OPTIONAL_FIELDS | _ROOT_V3_FIELDS | frozenset(_V4_ROOT_FIELDS),
    )
    schema_version = _string(root["schema_version"], "schema_version")
    v4_root = sorted(set(_V4_ROOT_FIELDS) & set(root))
    if v4_root and schema_version != V4_SCHEMA_VERSION:
        raise ValueError(f"campaign contains unknown fields: {v4_root} (requires schema_version 1.3.0)")
    reserve_seeds: tuple[int, ...] = ()
    if "reserve_seeds" in root:
        reserve_raw = root["reserve_seeds"]
        if not isinstance(reserve_raw, list) or not reserve_raw:
            raise ValueError("reserve_seeds must be a non-empty array")
        reserve_seeds = tuple(_integer(seed, "reserve_seeds", positive=True) for seed in reserve_raw)
    final_sample_size = (
        None if "final_sample_size" not in root else _parse_final_sample_size(root["final_sample_size"])
    )
    capacity_qualification = (
        None
        if "capacity_qualification" not in root
        else _parse_capacity_qualification(root["capacity_qualification"])
    )
    workload: WorkloadRef | None = None
    if _at_least_v3(schema_version):
        if "workload" not in root:
            raise ValueError(f"schema_version {schema_version} requires a [workload] table")
        workload_raw = _fields(root["workload"], _WORKLOAD_FIELDS, "workload")
        workload = WorkloadRef(
            **{name: _string(workload_raw[name], f"workload.{name}") for name in sorted(_WORKLOAD_FIELDS)}
        )
    elif "workload" in root:
        raise ValueError("campaign contains unknown fields: ['workload'] (requires schema_version 1.2.0)")
    if schema_version == "1.0.0" and "contract_mode" in root:
        raise ValueError("contract_mode requires schema_version 1.1.0")
    contract_mode = (
        None
        if "contract_mode" not in root
        else _enum(ContractMode, root["contract_mode"], "contract_mode")
    )
    seed_values = root["seeds"]
    if not isinstance(seed_values, list) or not seed_values:
        raise ValueError("seeds must be a non-empty array")
    seeds = tuple(_integer(seed, "seeds", positive=True) for seed in seed_values)
    if len(set(seeds)) != len(seeds):
        raise ValueError("seeds must be unique")
    if len(set(reserve_seeds)) != len(reserve_seeds) or set(reserve_seeds) & set(seeds):
        raise ValueError("reserve_seeds must be unique and disjoint from seeds")
    # A cell may name a reserve seed (activation by the signed sample-size record); the
    # validator decides where that is allowed.
    cell_seeds = seeds + reserve_seeds
    hardware = _fields(root["hardware"], _HARDWARE_FIELDS, "hardware")
    serving = _fields(root["serving"], _SERVING_FIELDS, "serving")
    generation = _fields(root["generation"], _GENERATION_FIELDS, "generation")
    limits = _fields(root["limits"], _LIMIT_FIELDS, "limits")
    sampling = _fields(root["sampling"], _SAMPLING_FIELDS, "sampling")
    models_value = root["models"]
    if not isinstance(models_value, list) or not models_value:
        raise ValueError("models must be a non-empty array")
    models = tuple(
        ModelConfig(
            model_id=_string(_fields(value, _MODEL_FIELDS, f"models[{index}]")["model_id"], f"models[{index}].model_id"),
            repository_id=_string(_fields(value, _MODEL_FIELDS, f"models[{index}]")["repository_id"], f"models[{index}].repository_id"),
            revision=_string(_fields(value, _MODEL_FIELDS, f"models[{index}]")["revision"], f"models[{index}].revision"),
        )
        for index, value in enumerate(models_value)
    )
    cells_value = root["cells"]
    if not isinstance(cells_value, list) or not cells_value:
        raise ValueError("cells must be a non-empty array")
    config = CampaignConfig(
        schema_version=schema_version,
        campaign_id=_string(root["campaign_id"], "campaign_id"),
        seeds=seeds,
        hardware=HardwareConfig(
            gpu=_string(hardware["gpu"], "hardware.gpu"),
            gpu_count=_integer(hardware["gpu_count"], "hardware.gpu_count", positive=True),
            min_vcpu=_integer(hardware["min_vcpu"], "hardware.min_vcpu", positive=True),
            min_ram_gb=_integer(hardware["min_ram_gb"], "hardware.min_ram_gb", positive=True),
            container_disk_gb=_integer(hardware["container_disk_gb"], "hardware.container_disk_gb", positive=True),
            persistent_volume_gb=_integer(hardware["persistent_volume_gb"], "hardware.persistent_volume_gb", positive=True),
        ),
        serving=ServingConfig(
            engine=_string(serving["engine"], "serving.engine"),
            engine_version=_string(serving["engine_version"], "serving.engine_version"),
            image=_string(serving["image"], "serving.image"),
            precision=_string(serving["precision"], "serving.precision"),
            tensor_parallel_size=_integer(serving["tensor_parallel_size"], "tensor_parallel_size", positive=True),
            pipeline_parallel_size=_integer(serving["pipeline_parallel_size"], "pipeline_parallel_size", positive=True),
            replicas=_integer(serving["replicas"], "replicas", positive=True),
            max_model_len=_integer(serving["max_model_len"], "max_model_len", positive=True),
            max_num_seqs=_integer(serving["max_num_seqs"], "max_num_seqs", positive=True),
            max_num_batched_tokens=_integer(serving["max_num_batched_tokens"], "max_num_batched_tokens", positive=True),
            scheduler=_string(serving["scheduler"], "scheduler"),
            chunked_prefill=_boolean(serving["chunked_prefill"], "chunked_prefill"),
            prefix_cache=_boolean(serving["prefix_cache"], "prefix_cache"),
            async_scheduling=_boolean(serving["async_scheduling"], "async_scheduling"),
            gpu_memory_utilization=_number(serving["gpu_memory_utilization"], "gpu_memory_utilization", positive=True),
            kv_cache_dtype=_string(serving["kv_cache_dtype"], "kv_cache_dtype"),
        ),
        generation=GenerationConfig(
            temperature=_number(generation["temperature"], "temperature", nonnegative=True),
            top_p=_number(generation["top_p"], "top_p", positive=True),
            top_k=_integer(generation["top_k"], "top_k"),
            repetition_penalty=_number(generation["repetition_penalty"], "repetition_penalty", positive=True),
            presence_penalty=_number(generation["presence_penalty"], "presence_penalty"),
            frequency_penalty=_number(generation["frequency_penalty"], "frequency_penalty"),
            n=_integer(generation["n"], "n", positive=True),
            request_seed_enabled=_boolean(generation["request_seed_enabled"], "request_seed_enabled"),
        ),
        limits=LimitsConfig(**{name: _integer(limits[name], name, positive=True) for name in _LIMIT_FIELDS}),
        sampling=SamplingConfig(**{name: _integer(sampling[name], name, positive=True) for name in _SAMPLING_FIELDS}),
        models=models,
        cells=tuple(
            _parse_cell(value, cell_seeds, index, schema_version=schema_version)
            for index, value in enumerate(cells_value)
        ),
        contract_mode=contract_mode,
        workload=workload,
        reserve_seeds=reserve_seeds,
        final_sample_size=final_sample_size,
        capacity_qualification=capacity_qualification,
    )
    _validate_campaign(config)
    return config


def _validate_typed_immutable_config(config: CampaignConfig) -> None:
    """Reject direct dataclass construction that canonical JSON cannot distinguish."""
    if (
        type(config) is not CampaignConfig
        or type(config.seeds) is not tuple
        or type(config.models) is not tuple
        or type(config.cells) is not tuple
        or any(type(seed) is not int for seed in config.seeds)
        or type(config.hardware) is not HardwareConfig
        or type(config.serving) is not ServingConfig
        or type(config.generation) is not GenerationConfig
        or type(config.limits) is not LimitsConfig
        or type(config.sampling) is not SamplingConfig
        or any(type(model) is not ModelConfig for model in config.models)
        or (config.contract_mode is not None and type(config.contract_mode) is not ContractMode)
    ):
        raise ValueError("campaign must be a typed immutable CampaignConfig")
    is_v3 = _at_least_v3(config.schema_version)
    is_v4 = config.schema_version == V4_SCHEMA_VERSION
    if type(config.reserve_seeds) is not tuple or any(type(s) is not int for s in config.reserve_seeds):
        raise ValueError("campaign must be a typed immutable CampaignConfig")
    cap_q = config.capacity_qualification
    if cap_q is not None and (
        not is_v4
        or type(cap_q) is not CapacityQualificationConfig
        or type(cap_q.replicates) is not int
        or type(cap_q.qualification_completions) is not int
    ):
        raise ValueError("campaign must be a typed immutable CampaignConfig")
    if config.final_sample_size is not None and (
        type(config.final_sample_size) is not FinalSampleSize
        or type(config.final_sample_size.status) is not str
        or any(
            value is not None and type(value) is not str
            for value in (config.final_sample_size.record, config.final_sample_size.record_sha256)
        )
    ):
        raise ValueError("campaign must be a typed immutable CampaignConfig")
    if not is_v4 and (config.reserve_seeds or config.final_sample_size is not None):
        # Pre-1.3.0 serialisation drops these fields; refuse rather than hide them.
        raise ValueError("campaign must be a typed immutable CampaignConfig")
    if is_v3:
        if type(config.workload) is not WorkloadRef or any(
            type(getattr(config.workload, name)) is not str or not getattr(config.workload, name)
            for name in _WORKLOAD_FIELDS
        ):
            raise ValueError("campaign must be a typed immutable CampaignConfig")
    elif config.workload is not None:
        # Pre-1.2.0 serialisation drops the field; refuse rather than hide it.
        raise ValueError("campaign must be a typed immutable CampaignConfig")
    for cell in config.cells:
        if (
            type(cell) is not CellConfig
            or type(cell.generation_modes) is not tuple
            or type(cell.seed_splits) is not tuple
            or any(type(mode) is not GenerationMode for mode in cell.generation_modes)
            or type(cell.arrival_mode) is not ArrivalMode
            or type(cell.sampling_class) is not SamplingClass
            or (
                cell.selection_sampling_class is not None
                and type(cell.selection_sampling_class) is not SamplingClass
            )
            or any(
                type(seed_split) is not SeedSplit
                or type(seed_split.seed) is not int
                or type(seed_split.split) is not Split
                for seed_split in cell.seed_splits
            )
        ):
            raise ValueError("campaign must be a typed immutable CampaignConfig")
        if is_v3:
            v3_fields_ok = (
                (cell.family_mix is None or (type(cell.family_mix) is str and cell.family_mix in FAMILY_MIX_VALUES))
                and type(cell.diagnostic) is bool
                and cell.weights_required == _weights_required_for(cell.workload_id)
            )
        else:
            v3_fields_ok = (
                cell.family_mix is None and cell.diagnostic is False and cell.weights_required is None
            )
        if not v3_fields_ok:
            raise ValueError("campaign must be a typed immutable CampaignConfig")
        if is_v4:
            v4_fields_ok = (
                all(
                    value is None or type(value) is int
                    for value in (cell.completion_target, cell.attempt_budget)
                )
                and (cell.interarrival_shape is None or type(cell.interarrival_shape) is float)
                and (cell.request_sequence_from is None or type(cell.request_sequence_from) is str)
            )
        else:
            v4_fields_ok = all(getattr(cell, name) is None for name in _V4_CELL_FIELDS)
        if not v4_fields_ok:
            raise ValueError("campaign must be a typed immutable CampaignConfig")


def _is_pilot_v3_diagnostic_cell(cell: CellConfig) -> bool:
    """The locked DIAG16 shape (ruling R1); any other diagnostic cell is refused."""
    return (
        (cell.stage, cell.cell_id) == PILOT_V3_DIAGNOSTIC_CELL
        and cell.model_id == "main7b"
        and cell.input_tokens == 256
        and cell.output_max_tokens == 128
        and cell.client_concurrency == 16
        and cell.workload_id is None
        and cell.rho_nominal is None
        and cell.generation_modes == (GenerationMode.NATURAL_EOS,)
        and cell.arrival_mode is ArrivalMode.CLOSED_LOOP
        and cell.sampling_class is SamplingClass.ORDINARY
        and cell.selection_sampling_class is None
        and cell.seed_splits == (SeedSplit(11, Split.TRAIN),)
    )


def _requires_dev_tail(cell: CellConfig, is_v3: bool) -> bool:
    """v2 rule "rho >= 0.75 -> TAIL SELECTION"; in v3 it binds MIX1 cells only (spec section 7 item 5)."""
    return (
        cell.arrival_mode is ArrivalMode.POISSON_RHO
        and cell.rho_nominal is not None
        and cell.rho_nominal >= 0.75
        and (not is_v3 or cell.workload_id == "MIX1")
    )


def _validate_v3_mix2_sampling(cell: CellConfig) -> None:
    """MIX2: ORDINARY in TRAIN/SELECTION; in FINAL, TAIL only at rho 0.92 (amendment item 6)."""
    if cell.workload_id != "MIX2":
        return
    for seed_split in cell.seed_splits:
        actual = cell.sampling_class_for(seed_split.split)
        if seed_split.split is Split.FINAL and cell.rho_nominal == 0.92:
            expected = SamplingClass.TAIL
        else:
            expected = SamplingClass.ORDINARY
        if actual is not expected:
            raise ValueError(
                f"MIX2 cell {cell.stage}/{cell.cell_id} must use {expected.value} sampling for "
                f"{seed_split.split.value} (tail sampling only for FINAL rho 0.92)"
            )


def _canonical_cells_bytes(config: CampaignConfig) -> bytes:
    if config.schema_version == V4_SCHEMA_VERSION:
        return canonical_json_bytes(config.cells)
    if config.schema_version == V3_SCHEMA_VERSION:
        cells_v3 = []
        for cell in config.cells:
            d = asdict(cell)
            for name in _V4_CELL_FIELDS:
                d.pop(name, None)
            cells_v3.append(d)
        return canonical_json_bytes(cells_v3)
    drop_selection = config.schema_version == "1.0.0" and all(
        cell.selection_sampling_class is None for cell in config.cells
    )
    cells_payload = []
    for cell in config.cells:
        d = asdict(cell)
        if drop_selection:
            d.pop("selection_sampling_class", None)
        for name in (*_V3_CELL_FIELDS, *_V4_CELL_FIELDS):
            d.pop(name, None)
        cells_payload.append(d)
    return canonical_json_bytes(cells_payload)


# ---------------------------------------------------------------------------------------------
# Campaign v4 (schema 1.3.0): the cell table of the signed DR-4 section 1-2, in code. A v4 config
# must reproduce it exactly; the only values that may differ are the E3 per-run targets and the
# reserve seeds once the signed sample-size record replaces the provisional values (S6 Q2, Q3).
# ---------------------------------------------------------------------------------------------

V4_FINAL_SEEDS: tuple[int, ...] = (11, 29, 47, 83, 89, 97)
V4_RESERVE_SEEDS: tuple[int, ...] = (103, 107)
V4_RESERVE_SEED_CELLS: frozenset[tuple[str, str]] = frozenset({("E3", "RHO085"), ("E3", "RHO092")})
V4_E3_TOTAL_CAP = 220_000
V4_E3_MAX_PER_RUN = 20_000
# sample-size record 2026-12-04 §4 (B1): ordinary floor 1 000 at 0.20-0.60; RHO075 leaves the tail cells, floor 5 000
V4_E3_FLOORS: Mapping[str, int] = {
    "RHO020": 1_000, "RHO040": 1_000, "RHO060": 1_000, "RHO075": 5_000, "RHO085": 2_000, "RHO092": 10_000,
}
V4_E6_SHAPE = 0.5
V4_E6_SEQUENCE_SOURCE = "E3/RHO075"
V4_FINAL_STAGES: frozenset[str] = frozenset({"E3", "E5", "E6"})
# sample-size record 2026-12-04 §2 (contract count; P05 at 250 by amendment A4), amended by record 1 of
# 2026-12-07 §7 (docs/decisions/2026-12-07-paper1-pre-release-campaign-amendment.md): 112 -> 122 runs,
# 335 878 -> 350 878 completions
V4_MAIN_RUNS = 122
V4_MAIN_COMPLETIONS = 350_878
# A CL-MIX1 level whose SELECTION seeds have their own target is split into two cells; the
# SELECTION runs are the cell with this suffix (K01-S, K16-S; sample-size record 2026-12-04 §2).
V4_SELECTION_CELL_SUFFIX = "-S"
E3_FINAL_SIZES_SCHEMA = "p1-e3-final-sizes-v1"

# Pilot v4 (signed 2026-11-16, docs/decisions/2026-11-16-paper1-dr4-pilot-v4-run-table.md):
# 26 runs, 17 500 completions, seeds 11 (TRAIN) and 47 (SELECTION). Diagnostic only.
V4_PILOT_CAMPAIGN_ID = "nvidia-campaign-v4-pilot"
V4_PILOT_RUNS = 26
V4_PILOT_COMPLETIONS = 17_300  # by the signed uniform-cap amendment A4 (2026-11-25): P05 2 x 200 -> 2 x 100
V4_PILOT_LONG_STAGE = "OPEN-DEV-LONG"
V4_PILOT_E6_STAGE = "PILOT-E6"
# Runs of these stages are collected with the out-of-band KV sampler switched off; the stage
# exists only as the "sampler off" member of the pilot's sampler pair.
V4_KV_SAMPLER_OFF_STAGES: frozenset[str] = frozenset({"OPEN-DEV-NOSAMPLER"})
V4_PILOT_STAGES: tuple[str, ...] = (
    "E1", "CL-MIX1", "OPEN-DEV", V4_PILOT_LONG_STAGE, "OPEN-DEV-NOSAMPLER", V4_PILOT_E6_STAGE,
    "CL-MIX1-3B", "OPEN-DEV-3B",
)

# DR-4 §5 targeted top-up (Plan A1 Tasks 9-10): one campaign whose table holds one TRAIN run of every
# TRAIN cell that feeds a coverage gate, 7B and 3B (reviewer ruling 2026-12-08 Q4: incl. RHO020 of both
# models, the 3B loads and K12-3B). Seed 113 is fixed by the signed pre-DEV note of 2026-12-05 §4; the
# cells actually run are named in the campaign's selection file (nvidia_commands.TOPUP_SELECTION_NAME).
# DR-4 §5: "Top-ups are capped at one extra seed per gate and cell". Top-ups are contingent (sample-size
# record 2026-12-04 §6A.4), so they are not part of V4_MAIN_RUNS.
V4_TOPUP_CAMPAIGN_ID = "nvidia-campaign-v4-dev-topup"
V4_TOPUP_SEED = 113
MAX_TOP_UPS_PER_GATE_AND_CELL = 1
# DR-4 §5 gates: C_adm coverage -> an OPEN-DEV cell, mu_hat(c) precision (DR-2 R2.6) -> a CL-MIX1 k
V4_TOPUP_GATE_BY_STAGE: Mapping[str, str] = {
    "CL-MIX1": "R2.6", "OPEN-DEV": "C_ADM", "CL-MIX1-3B": "R2.6", "OPEN-DEV-3B": "C_ADM",
}

# Record 1 of 2026-12-07 §6.1 (a): an OPEN-DEV SELECTION run lost to a client timeout is replaced by one run
# with a pre-registered seed, taken in the order 127, 131, 137, in the same cell and of the same size; at most
# one replacement per lost run; during DEV, before the pre-FINAL gate; a lost replacement is accepted and
# reported. §6.1 (b): TRAIN takes the top-up; §6.1 (c): FINAL is never replaced. The signed clarification note
# of 2026-12-08 line 1 puts the replacement in the lost run's place in every SELECTION analysis. One campaign
# holds every possible replacement run (3 cells x 3 seeds); the runs that actually run are named in its
# selection file (nvidia_commands.REPLACEMENT_SELECTION_NAME). Contingent, so not part of V4_MAIN_RUNS.
V4_REPLACEMENT_CAMPAIGN_ID = "nvidia-campaign-v4-dev-replacement"
V4_REPLACEMENT_SEEDS: tuple[int, ...] = (127, 131, 137)
V4_REPLACEMENT_STAGE = "OPEN-DEV"
V4_REPLACEMENT_CELLS: tuple[str, ...] = ("RHO040", "RHO075", "RHO092")
MAX_REPLACEMENTS_PER_LOST_RUN = 1

# campaign id -> (seeds, stages)
V4_CAMPAIGNS: Mapping[str, tuple[tuple[int, ...], tuple[str, ...]]] = {
    V4_PILOT_CAMPAIGN_ID: ((11, 47), V4_PILOT_STAGES),
    "nvidia-campaign-v4-dev": ((11, 29, 47, 61, 79), ("E1", "CL-MIX1", "OPEN-DEV")),
    "nvidia-campaign-v4-dev-3b": ((11, 29), ("CL-MIX1-3B", "OPEN-DEV-3B")),
    "nvidia-campaign-v4-final": (V4_FINAL_SEEDS, ("E3", "E5", "E6")),
    "nvidia-campaign-v4-main": (
        (11, 29, 47, 61, 79, 83, 89, 97),
        ("E1", "CL-MIX1", "OPEN-DEV", "E3", "CL-MIX1-3B", "OPEN-DEV-3B", "E5", "E6"),
    ),
    V4_TOPUP_CAMPAIGN_ID: ((V4_TOPUP_SEED,), tuple(V4_TOPUP_GATE_BY_STAGE)),
    V4_REPLACEMENT_CAMPAIGN_ID: (V4_REPLACEMENT_SEEDS, (V4_REPLACEMENT_STAGE,)),
}


def attempt_budget_for(completion_target: int) -> int:
    """Attempt budget of a v4 cell: 1.1 x the completion target, rounded down (2 000 -> 2 200)."""
    return completion_target * 11 // 10


def _v4_e1_target(cell_id: str, full: int) -> int:
    """E1 completion target: P05 (4 096, 1 024) runs half the completions (amendment A4)."""
    return full // 2 if cell_id == "P05" else full


def _v4_splits(pairs: tuple[tuple[int, Split], ...]) -> tuple[SeedSplit, ...]:
    return tuple(SeedSplit(seed, split) for seed, split in pairs)


def v4_cell_table() -> dict[tuple[str, str], CellConfig]:
    """The cells of campaign v4. CL-MIX1 K01/K16 follow the signed sample-size record 2026-12-04 §2;
    E3 carries the per-run floors (§4), which a SIGNED config replaces by the signed sizes."""
    train, selection, final = Split.TRAIN, Split.SELECTION, Split.FINAL
    cl_splits = _v4_splits(((11, train), (29, train), (47, selection), (61, selection)))
    dev_splits = _v4_splits(((11, train), (29, train), (47, selection), (61, selection), (79, selection)))
    train_only = _v4_splits(((11, train), (29, train)))
    final_splits = _v4_splits(tuple((seed, final) for seed in V4_FINAL_SEEDS))

    def cell(stage: str, cell_id: str, model: str, mode: ArrivalMode, gen: GenerationMode,
             splits: tuple[SeedSplit, ...], target: int, **extra: Any) -> CellConfig:
        return CellConfig(
            stage=stage, cell_id=cell_id, model_id=model,
            input_tokens=extra.get("input_tokens"), output_max_tokens=extra.get("output_max_tokens"),
            client_concurrency=extra.get("client_concurrency"), workload_id=extra.get("workload_id"),
            rho_nominal=extra.get("rho_nominal"), generation_modes=(gen,), arrival_mode=mode,
            sampling_class=SamplingClass.ORDINARY, seed_splits=splits,
            phase_period_s=None, phase_low_seconds=None, phase_low_rho=None, phase_high_rho=None,
            completion_target=target, attempt_budget=attempt_budget_for(target),
            interarrival_shape=extra.get("interarrival_shape"),
            request_sequence_from=extra.get("request_sequence_from"),
        )

    natural, fixed = GenerationMode.NATURAL_EOS, GenerationMode.FIXED_LENGTH
    cells: list[CellConfig] = []
    # E1-min (R4.0): the four MIX1 marks, FIXED_LENGTH only, seed 11 TRAIN, 500 per run.
    for cell_id, (lin, cap) in zip(PILOT_E1_CELL_IDS, E1_CELL_MARKS, strict=True):
        cells.append(cell("E1", cell_id, "main7b", ArrivalMode.SEQUENTIAL, fixed,
                          _v4_splits(((11, train),)), _v4_e1_target(cell_id, 500),
                          input_tokens=lin, output_max_tokens=cap, client_concurrency=1))
    # CL-MIX1 (R4.2): k = 1 is declared SEQUENTIAL so that the S0 row filter applies unchanged.
    # sample-size record 2026-12-04 §2: K01 TRAIN 11, 29 x 1 000 + SELECTION 47 x 800 (seed 61
    # removed; S1); K16 TRAIN 11, 29 x 10 000 + SELECTION 47, 61 x 1 000 (S5).
    s = V4_SELECTION_CELL_SUFFIX
    main_cl: dict[int, tuple[tuple[str, tuple[SeedSplit, ...], int], ...]] = {
        1: (("K01", train_only, 1_000), (f"K01{s}", _v4_splits(((47, selection),)), 800)),
        16: (("K16", train_only, 10_000), (f"K16{s}", _v4_splits(((47, selection), (61, selection))), 1_000)),
    }
    for model, stage, levels in (
        ("main7b", "CL-MIX1", (1, 2, 4, 8, 12, 16)),
        ("external3b", "CL-MIX1-3B", (1, 2, 4, 8, 12, 16)),  # K12-3B: record 1 of 2026-12-07 §4
    ):
        for k in levels:
            if model == "main7b":
                variants = main_cl.get(k, ((f"K{k:02d}", cl_splits, 1_000),))
            else:
                variants = ((f"K{k:02d}", train_only, 1_000),)
            for cell_id, splits, target in variants:
                cells.append(cell(stage, cell_id, model,
                                  ArrivalMode.SEQUENTIAL if k == 1 else ArrivalMode.CLOSED_LOOP,
                                  natural, splits, target, client_concurrency=k, workload_id="MIX1"))
    for rho in (0.40, 0.75, 0.92):
        cells.append(cell("OPEN-DEV", f"RHO{round(rho * 100):03d}", "main7b", ArrivalMode.POISSON_RHO,
                          natural, dev_splits, 2_000, workload_id="MIX1", rho_nominal=rho))
    # record 1 of 2026-12-07 §5a: 0.20 TRAIN cells for C_adm = 1 support (7B 2 x 1 000, 3B 2 x 1 500);
    # §1: OPEN-DEV-3B at 0.40, 0.75 and 0.85, 2 x 2 000 each
    cells.append(cell("OPEN-DEV", "RHO020", "main7b", ArrivalMode.POISSON_RHO, natural,
                      train_only, 1_000, workload_id="MIX1", rho_nominal=0.20))
    for rho, target in ((0.20, 1_500), (0.40, 2_000), (0.75, 2_000), (0.85, 2_000)):
        cells.append(cell("OPEN-DEV-3B", f"RHO{round(rho * 100):03d}", "external3b", ArrivalMode.POISSON_RHO,
                          natural, train_only, target, workload_id="MIX1", rho_nominal=rho))
    for rho in (0.20, 0.40, 0.60, 0.75, 0.85, 0.92):
        cell_id = f"RHO{round(rho * 100):03d}"
        cells.append(cell("E3", cell_id, "main7b", ArrivalMode.POISSON_RHO, natural, final_splits,
                          V4_E3_FLOORS[cell_id], workload_id="MIX1", rho_nominal=rho))
    for rho in (0.40, 0.85):
        cells.append(cell("E5", f"MIX{round(rho * 100):03d}", "external3b", ArrivalMode.POISSON_RHO,
                          natural, final_splits, 2_000, workload_id="MIX1", rho_nominal=rho))
    cells.append(cell("E6", "BURST075", "main7b", ArrivalMode.GAMMA_RENEWAL, natural, final_splits,
                      2_000, workload_id="MIX1", rho_nominal=0.75, interarrival_shape=V4_E6_SHAPE,
                      request_sequence_from=V4_E6_SEQUENCE_SOURCE))
    return {(c.stage, c.cell_id): c for c in cells}


def v4_pilot_cell_table() -> dict[tuple[str, str], CellConfig]:
    """The 26 runs of pilot v4 (signed run table of 2026-11-16).

    Seed 11 is TRAIN and seed 47 SELECTION. ``OPEN-DEV/RHO092`` has 200 completions at seed 11
    and 500 at seed 47; a cell has one target, so the seed-47 run is the cell ``RHO092-S``.
    ``OPEN-DEV-NOSAMPLER/RHO092`` and ``PILOT-E6/BURST075`` take their request sequence from the
    long runs; the first also takes the arrival schedule (same arrival mode and load as its
    source), the second keeps its own Gamma arrivals.
    """
    train, selection = Split.TRAIN, Split.SELECTION
    both = _v4_splits(((11, train), (47, selection)))
    s11 = _v4_splits(((11, train),))
    s47 = _v4_splits(((47, selection),))
    natural, fixed = GenerationMode.NATURAL_EOS, GenerationMode.FIXED_LENGTH

    def cell(stage: str, cell_id: str, model: str, mode: ArrivalMode, gen: GenerationMode,
             splits: tuple[SeedSplit, ...], target: int, **extra: Any) -> CellConfig:
        return CellConfig(
            stage=stage, cell_id=cell_id, model_id=model,
            input_tokens=extra.get("input_tokens"), output_max_tokens=extra.get("output_max_tokens"),
            client_concurrency=extra.get("client_concurrency"), workload_id=extra.get("workload_id"),
            rho_nominal=extra.get("rho_nominal"), generation_modes=(gen,), arrival_mode=mode,
            sampling_class=SamplingClass.ORDINARY, seed_splits=splits,
            phase_period_s=None, phase_low_seconds=None, phase_low_rho=None, phase_high_rho=None,
            completion_target=target, attempt_budget=attempt_budget_for(target),
            interarrival_shape=extra.get("interarrival_shape"),
            request_sequence_from=extra.get("request_sequence_from"),
        )

    cells: list[CellConfig] = []
    for cell_id, (lin, cap) in zip(PILOT_E1_CELL_IDS, E1_CELL_MARKS, strict=True):
        cells.append(cell("E1", cell_id, "main7b", ArrivalMode.SEQUENTIAL, fixed, both,
                          _v4_e1_target(cell_id, 200),
                          input_tokens=lin, output_max_tokens=cap, client_concurrency=1))
    for k in (1, 4, 16):
        cells.append(cell("CL-MIX1", f"K{k:02d}", "main7b",
                          ArrivalMode.SEQUENTIAL if k == 1 else ArrivalMode.CLOSED_LOOP,
                          natural, both, 200, client_concurrency=k, workload_id="MIX1"))
    poisson = ArrivalMode.POISSON_RHO
    for rho in (0.40, 0.75):
        cells.append(cell("OPEN-DEV", f"RHO{round(rho * 100):03d}", "main7b", poisson, natural,
                          both, 200, workload_id="MIX1", rho_nominal=rho))
    cells.append(cell("OPEN-DEV", "RHO092", "main7b", poisson, natural, s11, 200,
                      workload_id="MIX1", rho_nominal=0.92))
    cells.append(cell("OPEN-DEV", "RHO092-S", "main7b", poisson, natural, s47, 500,
                      workload_id="MIX1", rho_nominal=0.92))
    cells.append(cell(V4_PILOT_LONG_STAGE, "RHO075", "main7b", poisson, natural, s11, 5_000,
                      workload_id="MIX1", rho_nominal=0.75))
    cells.append(cell(V4_PILOT_LONG_STAGE, "RHO092", "main7b", poisson, natural, s47, 5_000,
                      workload_id="MIX1", rho_nominal=0.92))
    cells.append(cell("OPEN-DEV-NOSAMPLER", "RHO092", "main7b", poisson, natural, s47, 1_000,
                      workload_id="MIX1", rho_nominal=0.92,
                      request_sequence_from=f"{V4_PILOT_LONG_STAGE}/RHO092"))
    cells.append(cell(V4_PILOT_E6_STAGE, "BURST075", "main7b", ArrivalMode.GAMMA_RENEWAL, natural,
                      s11, 1_000, workload_id="MIX1", rho_nominal=0.75,
                      interarrival_shape=V4_E6_SHAPE,
                      request_sequence_from=f"{V4_PILOT_LONG_STAGE}/RHO075"))
    cells.append(cell("CL-MIX1-3B", "K04", "external3b", ArrivalMode.CLOSED_LOOP, natural, s11,
                      200, client_concurrency=4, workload_id="MIX1"))
    cells.append(cell("OPEN-DEV-3B", "RHO075", "external3b", poisson, natural, s11, 1_000,
                      workload_id="MIX1", rho_nominal=0.75))
    return {(c.stage, c.cell_id): c for c in cells}


def v4_topup_cell_table() -> dict[tuple[str, str], CellConfig]:
    """The top-up table (Plan A1 Task 9, reviewer ruling 2026-12-08 Q4): every cell of the gate stages that
    has a TRAIN seed, with the single seed 113 TRAIN; every other field equals the DEV cell of the same id.
    SELECTION-only cells (``K01-S``, ``K16-S``) feed no TRAIN gate and are left out."""
    one = _v4_splits(((V4_TOPUP_SEED, Split.TRAIN),))
    return {
        key: replace(cell, seed_splits=one)
        for key, cell in v4_cell_table().items()
        if key[0] in V4_TOPUP_GATE_BY_STAGE and any(s.split is Split.TRAIN for s in cell.seed_splits)
    }


def v4_replacement_cell_table() -> dict[tuple[str, str], CellConfig]:
    """The replacement table (record 1 of 2026-12-07 §6.1 a): the OPEN-DEV SELECTION cells RHO040/075/092
    with the SELECTION seeds 127, 131, 137; every other field (size included) equals the DEV cell."""
    splits = _v4_splits(tuple((seed, Split.SELECTION) for seed in V4_REPLACEMENT_SEEDS))
    table = v4_cell_table()
    return {
        (V4_REPLACEMENT_STAGE, cell_id): replace(table[(V4_REPLACEMENT_STAGE, cell_id)], seed_splits=splits)
        for cell_id in V4_REPLACEMENT_CELLS
    }


def v4_table_for(campaign_id: str) -> dict[tuple[str, str], CellConfig]:
    """The signed cell table of one campaign v4: the pilot's own table, the top-up table, or the
    stages of the study table that the campaign runs."""
    if campaign_id == V4_PILOT_CAMPAIGN_ID:
        return v4_pilot_cell_table()
    if campaign_id == V4_TOPUP_CAMPAIGN_ID:
        return v4_topup_cell_table()
    if campaign_id == V4_REPLACEMENT_CAMPAIGN_ID:
        return v4_replacement_cell_table()
    _seeds, stages = V4_CAMPAIGNS[campaign_id]
    return {key: cell for key, cell in v4_cell_table().items() if key[0] in stages}


def _is_hex64(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(ch in "0123456789abcdef" for ch in value)


def _validate_v4(config: CampaignConfig, runs: tuple[RunPlan, ...]) -> None:
    _seeds, stages = V4_CAMPAIGNS[config.campaign_id]
    table = v4_table_for(config.campaign_id)
    actual = {(cell.stage, cell.cell_id): cell for cell in config.cells}
    if set(actual) != set(table):
        extra = sorted(set(actual) - set(table))
        missing = sorted(set(table) - set(actual))
        raise ValueError(f"campaign v4 cell set mismatch: unexpected {extra}, missing {missing}")
    has_e3 = "E3" in stages
    sizes = config.final_sample_size
    if has_e3:
        if sizes is None or sizes.status not in {FINAL_SAMPLE_SIZE_PROVISIONAL, FINAL_SAMPLE_SIZE_SIGNED}:
            raise ValueError("a v4 campaign with E3 needs [final_sample_size] status PROVISIONAL or SIGNED")
        if config.reserve_seeds != V4_RESERVE_SEEDS:
            raise ValueError(f"reserve_seeds must be {list(V4_RESERVE_SEEDS)} for a v4 campaign with E3")
        if sizes.status == FINAL_SAMPLE_SIZE_PROVISIONAL:
            if sizes.record is not None or sizes.record_sha256 is not None:
                raise ValueError("a PROVISIONAL final_sample_size names no record")
        elif not sizes.record or not _is_hex64(sizes.record_sha256):
            raise ValueError("a SIGNED final_sample_size needs record and a SHA-256 record_sha256")
    elif sizes is not None or config.reserve_seeds:
        raise ValueError("final_sample_size and reserve_seeds belong to v4 campaigns with E3 only")
    signed = has_e3 and sizes is not None and sizes.status == FINAL_SAMPLE_SIZE_SIGNED
    e3_total = 0
    for key, expected in table.items():
        cell = actual[key]
        if key[0] == "E3" and signed:
            seeds_here = tuple(s.seed for s in cell.seed_splits)
            reserve_used = tuple(s for s in seeds_here if s in V4_RESERVE_SEEDS)
            if reserve_used and (key not in V4_RESERVE_SEED_CELLS or reserve_used != V4_RESERVE_SEEDS):
                raise ValueError(
                    f"reserve seeds may be used only by {sorted(V4_RESERVE_SEED_CELLS)}, both together"
                )
            splits = _v4_splits(tuple((seed, Split.FINAL) for seed in (*V4_FINAL_SEEDS, *reserve_used)))
            target = cell.completion_target
            if (
                target is None
                or not V4_E3_FLOORS[key[1]] <= target <= V4_E3_MAX_PER_RUN
                or cell.attempt_budget != attempt_budget_for(target)
            ):
                raise ValueError(f"E3/{key[1]}: completion target outside the signed bounds")
            expected = replace(expected, seed_splits=splits, completion_target=target,
                               attempt_budget=attempt_budget_for(target))
            e3_total += target * len(splits)
        elif key[0] == "E3":
            e3_total += expected.completion_target * len(expected.seed_splits)  # type: ignore[operator]
        if cell != expected:
            raise ValueError(
                f"campaign v4 cell {key[0]}/{key[1]} does not match the signed cell table (DR-4 section 1)"
            )
    if e3_total > V4_E3_TOTAL_CAP:
        raise ValueError(f"E3 completions {e3_total} exceed the {V4_E3_TOTAL_CAP} cap (DR-4 section 6)")
    if any(run.split is not Split.FINAL for run in runs if run.stage in V4_FINAL_STAGES) or any(
        run.split is Split.FINAL for run in runs if run.stage not in V4_FINAL_STAGES
    ):
        raise ValueError("final-stage split integrity violation")
    if any(
        run.split is not Split.TRAIN for run in runs if run.model_id == "external3b" and run.stage != "E5"
    ):
        raise ValueError("3B calibration runs use TRAIN prompts only")
    if config.campaign_id == V4_PILOT_CAMPAIGN_ID and (
        len(runs) != V4_PILOT_RUNS
        or sum(run.completion_target for run in runs) != V4_PILOT_COMPLETIONS
        or any(run.split is Split.FINAL for run in runs)
    ):
        raise ValueError("pilot v4 does not match 26 runs / 17 500 completions without FINAL")
    if (
        config.campaign_id == "nvidia-campaign-v4-main"
        and signed
        and (len(runs) != V4_MAIN_RUNS or sum(run.completion_target for run in runs) != V4_MAIN_COMPLETIONS)
    ):
        raise ValueError(
            "campaign v4 main does not match 122 runs / 350 878 completions "
            "(sample-size record 2026-12-04 §2, record 1 of 2026-12-07 §7)"
        )


def load_signed_e3_sizes(record_path: Path, expected_sha256: str) -> tuple[dict[str, int], dict[str, int]]:
    """Read the machine-readable sample-size record: per-load n and number of seeds for E3."""
    data = record_path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != expected_sha256:
        raise ValueError(f"{record_path}: SHA-256 {digest} is not the bound sample-size record {expected_sha256}")
    body = json.loads(data)
    if not isinstance(body, dict) or body.get("schema") != E3_FINAL_SIZES_SCHEMA:
        raise ValueError(f"{record_path}: not a {E3_FINAL_SIZES_SCHEMA} record")
    n_by_cell = body.get("n_by_cell")
    seeds_by_cell = body.get("seeds_by_cell")
    if (
        not isinstance(n_by_cell, dict) or not isinstance(seeds_by_cell, dict)
        or set(n_by_cell) != set(V4_E3_FLOORS) or set(seeds_by_cell) != set(V4_E3_FLOORS)
        or any(type(v) is not int for v in (*n_by_cell.values(), *seeds_by_cell.values()))
    ):
        raise ValueError(f"{record_path}: n_by_cell and seeds_by_cell must cover exactly {sorted(V4_E3_FLOORS)}")
    # sample-size record 2026-12-04 §2-§4: six seeds, or eight at the reserve-seed cells; n within
    # [floor, max per run]; total under the E3 cap
    reserve_cells = {cell_id for stage, cell_id in V4_RESERVE_SEED_CELLS if stage == "E3"}
    full_seeds = len(V4_FINAL_SEEDS)
    with_reserve = full_seeds + len(V4_RESERVE_SEEDS)
    for cell_id, n_seeds in seeds_by_cell.items():
        if cell_id not in reserve_cells and n_seeds != full_seeds:
            raise ValueError(
                f"{record_path}: E3/{cell_id} has {n_seeds} seeds; {full_seeds} seeds everywhere, "
                f"{with_reserve} seeds only at {'/'.join(sorted(reserve_cells))}"
            )
        if cell_id in reserve_cells and n_seeds not in (full_seeds, with_reserve):
            raise ValueError(f"{record_path}: E3/{cell_id} has {n_seeds} seeds; it takes {full_seeds} or {with_reserve} seeds")
    for cell_id, n in n_by_cell.items():
        if not V4_E3_FLOORS[cell_id] <= n <= V4_E3_MAX_PER_RUN:
            raise ValueError(
                f"{record_path}: E3/{cell_id} n={n} is outside the signed bounds "
                f"[{V4_E3_FLOORS[cell_id]}, {V4_E3_MAX_PER_RUN}]"
            )
    total = sum(n_by_cell[c] * seeds_by_cell[c] for c in n_by_cell)
    if total > V4_E3_TOTAL_CAP:
        raise ValueError(f"{record_path}: E3 completions {total} exceed the {V4_E3_TOTAL_CAP} cap")
    return dict(n_by_cell), dict(seeds_by_cell)


def require_final_executable(config: CampaignConfig, project_root: Path) -> None:
    """Refuse to start FINAL runs of a v4 campaign unless the E3 sizes are the signed ones (S6 Q2).

    ``project_root`` is the directory against which ``[final_sample_size] record`` is resolved.
    ``collect`` passes the campaign directory: the operator copies the signed record into the
    campaign's ``manifest/`` (the pod has no ``docs/``), and the record is re-hashed against
    ``record_sha256`` from the config, so its location does not weaken the binding.

    A PROVISIONAL config loads and validates (planning may read it) but is not executable. For a
    SIGNED config the record is re-hashed and every E3 cell must equal it exactly: n per run,
    and six seeds, or eight where the record activates the reserve seeds (R4.8b).
    """
    _validate_campaign(config)
    if config.schema_version != V4_SCHEMA_VERSION or not any(c.stage in V4_FINAL_STAGES for c in config.cells):
        return
    sizes = config.final_sample_size
    if sizes is None or sizes.status != FINAL_SAMPLE_SIZE_SIGNED:
        raise ValueError(
            "FINAL runs cannot start from a PROVISIONAL config: rewrite the E3 targets from the signed "
            "sample-size record and set [final_sample_size] status = \"SIGNED\""
        )
    assert sizes.record is not None and sizes.record_sha256 is not None
    n_by_cell, seeds_by_cell = load_signed_e3_sizes(project_root / sizes.record, sizes.record_sha256)
    for cell in config.cells:
        if cell.stage != "E3":
            continue
        if cell.completion_target != n_by_cell[cell.cell_id] or len(cell.seed_splits) != seeds_by_cell[cell.cell_id]:
            raise ValueError(
                f"E3/{cell.cell_id}: config has n={cell.completion_target}, seeds={len(cell.seed_splits)}; "
                f"the signed record has n={n_by_cell[cell.cell_id]}, seeds={seeds_by_cell[cell.cell_id]}"
            )


def require_3b_freeze_receipt(run: RunPlan, receipt_path: Path | None, expected_sha256: str | None) -> None:
    """Refuse an E5 run unless the 3B model freeze receipt exists and has the expected digest (S6 Q7)."""
    if run.stage != "E5":
        return
    if receipt_path is None or expected_sha256 is None or not receipt_path.is_file():
        raise ValueError(f"{run.run_id}: an E5 run needs the 3B freeze receipt and its SHA-256")
    digest = hashlib.sha256(receipt_path.read_bytes()).hexdigest()
    if digest != expected_sha256:
        raise ValueError(f"{run.run_id}: 3B freeze receipt SHA-256 {digest} != expected {expected_sha256}")


def _validate_campaign(config: CampaignConfig) -> None:
    _validate_typed_immutable_config(config)
    expected_mode = _expected_contract_mode(config.schema_version, config.campaign_id)
    if config.contract_mode is not None and config.contract_mode is not expected_mode:
        raise ValueError(
            f"contract_mode {config.contract_mode.value} does not match campaign {config.campaign_id}"
        )
    is_v1 = expected_mode is ContractMode.LEGACY_V1
    is_v3 = config.schema_version == V3_SCHEMA_VERSION
    is_v4 = config.schema_version == V4_SCHEMA_VERSION
    if is_v4:
        if config.seeds != V4_CAMPAIGNS[config.campaign_id][0]:
            raise ValueError(
                f"seeds do not match campaign v4 ({config.campaign_id}: "
                f"expected {list(V4_CAMPAIGNS[config.campaign_id][0])})"
            )
    elif is_v1 and config.seeds != (11, 29, 47):
        raise ValueError("seeds do not match the locked campaign")
    if is_v4:
        pass
    elif expected_mode is ContractMode.PILOT_ONLY and config.seeds != (11, 47):
        raise ValueError("seeds do not match the pilot campaign contract (expected [11, 47])")
    elif expected_mode in {ContractMode.DEVELOPMENT, ContractMode.FULL_STUDY} and config.seeds != (11, 29, 47, 61, 79):
        raise ValueError("seeds do not match the amended v2 campaign contract")
    elif expected_mode is ContractMode.FINAL and config.seeds not in {(11, 29, 47), (11, 29, 47, 61, 79)}:
        raise ValueError("seeds do not match the final campaign contract")
    if config.hardware != HardwareConfig("NVIDIA_A100_SXM_80GB", 1, 16, 64, 80, 200):
        raise ValueError("hardware configuration is locked")
    expected_serving = ServingConfig(
        "vLLM", "0.25.0", "vllm/vllm-openai:v0.25.0", "BF16", 1, 1, 1, 8192, 16, 8192,
        "FCFS", True, False, False, 0.90, "auto",
    )
    if config.serving != expected_serving:
        raise ValueError("serving configuration is locked, including max_model_len")
    expected_generation = GenerationConfig(0.0, 1.0, -1, 1.0, 0.0, 0.0, 1, True)
    if config.generation != expected_generation:
        raise ValueError("generation configuration is locked")
    default_limits = DEFAULT_LIMITS if is_v4 else LEGACY_DEFAULT_LIMITS
    pilot_limits = PILOT_LIMITS if is_v4 else LEGACY_PILOT_LIMITS
    if expected_mode is ContractMode.PILOT_ONLY:
        if config.limits not in {pilot_limits, default_limits}:
            raise ValueError("pilot campaign limits are locked")
        if config.sampling != PILOT_SAMPLING:
            raise ValueError("pilot completion and attempt budgets are locked")
    elif expected_mode in {ContractMode.DEVELOPMENT, ContractMode.FULL_STUDY}:
        if config.limits != default_limits:
            raise ValueError("finite campaign limits are locked")
        if (
            config.sampling.ordinary_completion_target < 2000
            or config.sampling.ordinary_attempt_budget <= config.sampling.ordinary_completion_target
            or config.sampling.tail_completion_target < 10000
            or config.sampling.tail_attempt_budget <= config.sampling.tail_completion_target
        ):
            raise ValueError("completion and attempt budgets violate minimum v2 contract floors")
    else:
        if config.limits != default_limits:
            raise ValueError("finite campaign limits are locked")
        if config.sampling != DEFAULT_SAMPLING:
            raise ValueError("completion and attempt budgets are locked")
    expected_models = (
        ModelConfig("main7b", "Qwen/Qwen2.5-7B-Instruct", "a09a35458c702b33eeacc393d103063234e8bc28"),
        ModelConfig("external3b", "Qwen/Qwen2.5-3B-Instruct", "aa8e72537993ba99e69dfaafa59ed015b17504d1"),
    )
    if config.models != expected_models:
        raise ValueError("model aliases and revisions are locked")
    identifiers = [(cell.stage, cell.cell_id) for cell in config.cells]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("duplicate stage/cell identifier")
    if any(cell.model_id not in {model.model_id for model in config.models} for cell in config.cells):
        raise ValueError("cell references an unknown model")
    for cell in config.cells:
        if is_v1 and cell.selection_sampling_class is not None:
            raise ValueError("selection_sampling_class is forbidden in v1.0.0")
        has_fixed_workload = cell.input_tokens is not None or cell.output_max_tokens is not None
        if has_fixed_workload != (cell.input_tokens is not None and cell.output_max_tokens is not None):
            raise ValueError("cell input and output caps must be present together")
        if has_fixed_workload and cell.input_tokens + cell.output_max_tokens > config.serving.max_model_len:
            raise ValueError("cell context exceeds max_model_len")
        if cell.arrival_mode in {ArrivalMode.SEQUENTIAL, ArrivalMode.CLOSED_LOOP}:
            if cell.client_concurrency is None or cell.rho_nominal is not None:
                raise ValueError("closed or sequential cell has invalid concurrency or rho")
        elif is_v3:
            if (
                cell.workload_id not in V3_OPEN_LOOP_WORKLOAD_IDS
                or cell.rho_nominal is None
                or cell.client_concurrency is not None
            ):
                raise ValueError("open-loop cell must carry MIX1 or MIX2 and rho without client concurrency")
        else:
            if cell.workload_id != "MIX1" or cell.rho_nominal is None or cell.client_concurrency is not None:
                raise ValueError("open-loop cell must carry MIX1 and rho without client concurrency")
        if is_v3:
            if cell.diagnostic and expected_mode is not ContractMode.PILOT_ONLY:
                raise ValueError(f"diagnostic cell {cell.stage}/{cell.cell_id} is allowed only in the pilot campaign")
            _validate_v3_mix2_sampling(cell)
        if cell.arrival_mode is ArrivalMode.PERIODIC_POISSON:
            if (cell.phase_period_s, cell.phase_low_seconds, cell.phase_low_rho, cell.phase_high_rho) != (20, 10, 0.20, 1.00):
                raise ValueError("periodic arrival settings are locked")
        elif any(value is not None for value in (cell.phase_period_s, cell.phase_low_seconds, cell.phase_low_rho, cell.phase_high_rho)):
            raise ValueError("only periodic cells may define phase settings")
    runs = _expand_runs_unchecked(config)
    if any(run.split is not Split.FINAL for run in runs if run.stage in {"E3", "E4", "E5"}):
        raise ValueError("final-stage split integrity violation")
    if is_v4:
        _validate_v4(config, runs)
        return
    if is_v1:
        if len(runs) != 132 or sum(run.completion_target for run in runs) != 336_000:
            raise ValueError("cell matrix does not match the 132-run specified campaign")
        if sum(run.attempt_budget for run in runs) != 369_600:
            raise ValueError("attempt budgets do not match the specified campaign")
        if hashlib.sha256(_canonical_cells_bytes(config)).hexdigest() != _SPECIFIED_CELL_MATRIX_SHA256:
            raise ValueError("canonical cell matrix does not match the specified design-review contract")
        if hashlib.sha256(config.to_json_bytes()).hexdigest() != _SPECIFIED_CONFIG_SHA256:
            raise ValueError("canonical campaign configuration does not match the specified design-review contract")
    elif expected_mode is ContractMode.PILOT_ONLY:
        if (
            any(run.split is Split.FINAL for run in runs)
            or any(cell.stage in {"E3", "E4", "E5"} for cell in config.cells)
            or any(cell.cell_id in {"H01", "H02"} for cell in config.cells)
        ):
            raise ValueError("pilot campaign contract forbids FINAL splits and final stages")
        e1_marks_by_mode: dict[GenerationMode, set[tuple[int, int]]] = {
            GenerationMode.FIXED_LENGTH: set(),
            GenerationMode.NATURAL_EOS: set(),
        }
        for cell in config.cells:
            if cell.diagnostic:
                # Only reachable in 1.2.0 (the typed check forces diagnostic=False before it).
                if not _is_pilot_v3_diagnostic_cell(cell):
                    raise ValueError(
                        f"diagnostic cell {cell.stage}/{cell.cell_id} must be the locked "
                        "PILOT/DIAG16 cell (main7b, 16 clients, 256/128, NATURAL_EOS, seed 11 TRAIN)"
                    )
                continue
            if cell.model_id != "main7b":
                raise ValueError("pilot campaign contract is restricted to main7b")
            expected_splits = (SeedSplit(11, Split.TRAIN), SeedSplit(47, Split.SELECTION))
            if cell.seed_splits != expected_splits:
                raise ValueError(
                    f"pilot cell {cell.stage}/{cell.cell_id} must define seed_splits 11=TRAIN, 47=SELECTION"
                )
            if cell.stage == "E1" and cell.input_tokens is not None and cell.output_max_tokens is not None:
                for mode in cell.generation_modes:
                    e1_marks_by_mode[mode].add((cell.input_tokens, cell.output_max_tokens))
            if (cell.stage, cell.cell_id) == ("OPEN-DEV", "RHO092"):
                if cell.sampling_class_for(Split.SELECTION) is not SamplingClass.TAIL:
                    raise ValueError("pilot OPEN-DEV/RHO092 must use TAIL sampling for SELECTION")
            elif cell.sampling_class_for(Split.SELECTION) is not SamplingClass.ORDINARY:
                raise ValueError(
                    f"pilot cell {cell.stage}/{cell.cell_id} must use ORDINARY sampling"
                )
        required_marks = set(V3_MIX1_MARKS)
        if any(not required_marks.issubset(marks) for marks in e1_marks_by_mode.values()):
            raise ValueError(
                f"pilot E1 cells must cover all 4 MIX1 marks {', '.join(f'({a},{b})' for a, b in V3_MIX1_MARKS)} for S0 support"
            )
        diagnostic_runs = sum(1 for run in runs if run.diagnostic)
        measured_runs = [run for run in runs if not run.diagnostic]
        expected_diagnostic_runs = PILOT_V3_DIAGNOSTIC_RUNS if is_v3 else 0
        if diagnostic_runs != expected_diagnostic_runs:
            raise ValueError(
                f"pilot campaign must contain exactly {expected_diagnostic_runs} diagnostic run(s), "
                f"found {diagnostic_runs}"
            )
        if len(measured_runs) != 30 or sum(run.completion_target for run in measured_runs) != 6_300:
            raise ValueError("pilot cell matrix must expand to 30 runs and 6,300 completions")
        if sum(run.attempt_budget for run in measured_runs) != 6_930:
            raise ValueError("pilot attempt budgets must total 6,930 attempts")
    elif expected_mode is ContractMode.DEVELOPMENT:
        if (
            any(run.split is Split.FINAL for run in runs)
            or any(cell.stage in {"E3", "E4", "E5"} for cell in config.cells)
            or any(cell.cell_id in {"H01", "H02"} for cell in config.cells)
        ):
            raise ValueError("development campaign contract forbids FINAL splits and final stages")
        for cell in config.cells:
            train_seeds = [s.seed for s in cell.seed_splits if s.split is Split.TRAIN]
            sel_seeds = [s.seed for s in cell.seed_splits if s.split is Split.SELECTION]
            if len(train_seeds) < 2 or len(sel_seeds) < 3:
                raise ValueError(
                    f"development cell {cell.stage}/{cell.cell_id} must define >=2 TRAIN and >=3 SELECTION seeds"
                )
            if (
                _requires_dev_tail(cell, is_v3)
                and cell.sampling_class_for(Split.SELECTION) is not SamplingClass.TAIL
            ):
                raise ValueError(
                    f"tail open-loop development cell {cell.stage}/{cell.cell_id} must use TAIL sampling for SELECTION"
                )
        if is_v3:
            if len(runs) != V3_DEVELOPMENT_RUNS:
                raise ValueError(f"v3 development cell matrix must expand to {V3_DEVELOPMENT_RUNS} runs")
        elif len(runs) != 135:
            raise ValueError("development cell matrix must expand to 135 runs")
    elif expected_mode is ContractMode.FINAL:
        if any(run.split is not Split.FINAL for run in runs):
            raise ValueError("final campaign contract forbids TRAIN and SELECTION splits")
        for cell in config.cells:
            splits = [s.split for s in cell.seed_splits]
            if any(sp is not Split.FINAL for sp in splits) or len(splits) != 3:
                raise ValueError(
                    f"final cell {cell.stage}/{cell.cell_id} must define exactly 3 FINAL seeds"
                )
        if is_v3:
            if (
                len(runs) != V3_FINAL_RUNS
                or sum(run.completion_target for run in runs) != V3_FINAL_COMPLETIONS
            ):
                raise ValueError(
                    f"v3 final cell matrix must expand to {V3_FINAL_RUNS} runs and "
                    f"{V3_FINAL_COMPLETIONS:,} completions"
                )
            if sum(run.attempt_budget for run in runs) != V3_FINAL_ATTEMPTS:
                raise ValueError(f"v3 final attempt budgets must total {V3_FINAL_ATTEMPTS:,} attempts")
        else:
            if len(runs) != 51 or sum(run.completion_target for run in runs) != 174_000:
                raise ValueError("final cell matrix must expand to 51 runs and 174,000 completions")
            if sum(run.attempt_budget for run in runs) != 191_400:
                raise ValueError("final attempt budgets must total 191,400 attempts")
    else:
        for cell in config.cells:
            splits = [s.split for s in cell.seed_splits]
            if Split.FINAL in splits:
                if any(sp is not Split.FINAL for sp in splits) or len(splits) != 3:
                    raise ValueError(
                        f"final cell {cell.stage}/{cell.cell_id} must define exactly 3 FINAL seeds"
                    )
            else:
                train_seeds = [s.seed for s in cell.seed_splits if s.split is Split.TRAIN]
                sel_seeds = [s.seed for s in cell.seed_splits if s.split is Split.SELECTION]
                if len(train_seeds) < 2 or len(sel_seeds) < 3:
                    raise ValueError(
                        f"development cell {cell.stage}/{cell.cell_id} must define >=2 TRAIN and >=3 SELECTION seeds"
                    )
                if (
                    _requires_dev_tail(cell, is_v3)
                    and cell.sampling_class_for(Split.SELECTION) is not SamplingClass.TAIL
                ):
                    raise ValueError(
                        f"tail open-loop development cell {cell.stage}/{cell.cell_id} must use TAIL sampling for SELECTION"
                    )
        if is_v3:
            if len(runs) != V3_FULL_STUDY_RUNS:
                raise ValueError(f"full-study v3 cell matrix must expand to {V3_FULL_STUDY_RUNS} runs")
        elif len(runs) != 186:
            raise ValueError("full-study v2 cell matrix must expand to 186 runs")


def load_campaign(path: Path) -> CampaignConfig:
    """Load one strict, fully locked TOML campaign contract."""
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"invalid campaign TOML: {error}") from error
    return _parse_config(_mapping(raw, "campaign"))


def _expand_runs_unchecked(config: CampaignConfig) -> tuple[RunPlan, ...]:
    """Expand a config already validated by this module's private validator."""
    runs: list[RunPlan] = []
    for cell in config.cells:
        for generation_mode in cell.generation_modes:
            for seed_split in cell.seed_splits:
                seed = seed_split.seed
                split = seed_split.split
                eff_class = cell.sampling_class_for(split)
                if eff_class is SamplingClass.TAIL:
                    completion_target = config.sampling.tail_completion_target
                    attempt_budget = config.sampling.tail_attempt_budget
                else:
                    completion_target = config.sampling.ordinary_completion_target
                    attempt_budget = config.sampling.ordinary_attempt_budget
                if cell.completion_target is not None and cell.attempt_budget is not None:
                    # Schema 1.3.0: per-cell targets (the validator requires both for every cell).
                    completion_target = cell.completion_target
                    attempt_budget = cell.attempt_budget
                runs.append(
                    RunPlan(
                        run_id=(f"{config.campaign_id}-{cell.model_id}-{cell.stage}-{cell.cell_id}-"
                                f"{generation_mode.value}-seed{seed}"),
                        model_id=cell.model_id,
                        stage=cell.stage,
                        cell_id=cell.cell_id,
                        generation_mode=generation_mode,
                        replicate_seed=seed,
                        split=split,
                        completion_target=completion_target,
                        attempt_budget=attempt_budget,
                        timeout_s=config.limits.request_timeout_s,
                        warmup_min=config.limits.warmup_min_completions,
                        warmup_max=config.limits.warmup_max_completions,
                        input_tokens=cell.input_tokens,
                        output_max_tokens=cell.output_max_tokens,
                        client_concurrency=cell.client_concurrency,
                        workload_id=cell.workload_id,
                        rho_nominal=cell.rho_nominal,
                        arrival_mode=cell.arrival_mode,
                        phase_period_s=cell.phase_period_s,
                        phase_low_seconds=cell.phase_low_seconds,
                        phase_low_rho=cell.phase_low_rho,
                        phase_high_rho=cell.phase_high_rho,
                        warmup_attempt_ceiling=config.limits.warmup_attempt_ceiling,
                        warmup_timeout_s=config.limits.warmup_timeout_s,
                        drain_timeout_s=config.limits.drain_timeout_s,
                        outstanding_cap=config.limits.outstanding_cap,
                        family_mix=cell.family_mix,
                        diagnostic=cell.diagnostic,
                        weights_required=cell.weights_required,
                        interarrival_shape=cell.interarrival_shape,
                        request_sequence_from=cell.request_sequence_from,
                    )
                )
    run_ids = [run.run_id for run in runs]
    if len(run_ids) != len(set(run_ids)):
        raise ValueError("expanded run IDs are not globally unique")
    return tuple(runs)


def expand_runs(config: CampaignConfig) -> tuple[RunPlan, ...]:
    """Purely expand one validated static matrix; absolute rates remain unresolved."""
    _validate_campaign(config)
    return _expand_runs_unchecked(config)


def compute_shared_calibration_config_sha256(config: CampaignConfig) -> str:
    """Return canonical SHA-256 of the calibration-determining contract sections shared across study phases."""
    _validate_typed_immutable_config(config)
    payload = {
        "schema_version": config.schema_version,
        "hardware": asdict(config.hardware),
        "serving": asdict(config.serving),
        "generation": asdict(config.generation),
        "models": [asdict(m) for m in config.models],
        "calibration_limits": {
            "request_timeout_s": config.limits.request_timeout_s,
            "outstanding_cap": config.limits.outstanding_cap,
        },
    }
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def derive_phase_campaign_config(
    study_config: CampaignConfig,
    mode: ContractMode | str,
    *,
    sampling: SamplingConfig | None = None,
    limits: LimitsConfig | None = None,
) -> CampaignConfig:
    """Deterministically project the shared study contract into PILOT, DEVELOPMENT, FINAL, or FULL_STUDY."""
    _validate_campaign(study_config)
    target_mode = ContractMode(mode) if isinstance(mode, str) else mode
    dev_seed_splits = (
        SeedSplit(11, Split.TRAIN),
        SeedSplit(29, Split.TRAIN),
        SeedSplit(47, Split.SELECTION),
        SeedSplit(61, Split.SELECTION),
        SeedSplit(79, Split.SELECTION),
    )
    pilot_seed_splits = (
        SeedSplit(11, Split.TRAIN),
        SeedSplit(47, Split.SELECTION),
    )
    final_seed_splits = (
        SeedSplit(11, Split.FINAL),
        SeedSplit(29, Split.FINAL),
        SeedSplit(47, Split.FINAL),
    )

    projected_cells: list[CellConfig] = []
    if target_mode is ContractMode.PILOT_ONLY:
        pilot_allowed = (
            {("E1", cid) for cid in PILOT_E1_CELL_IDS}
            | {("E2", cid) for cid in PILOT_E2_CELL_IDS}
            | {("OPEN-DEV", cid) for cid in PILOT_OPEN_DEV_CELL_IDS}
        )
        for cell in study_config.cells:
            if (cell.stage, cell.cell_id) not in pilot_allowed:
                continue
            sel_class = (
                SamplingClass.TAIL
                if (cell.stage, cell.cell_id) == ("OPEN-DEV", "RHO092")
                else None
            )
            projected_cells.append(
                CellConfig(
                    stage=cell.stage,
                    cell_id=cell.cell_id,
                    model_id=cell.model_id,
                    input_tokens=cell.input_tokens,
                    output_max_tokens=cell.output_max_tokens,
                    client_concurrency=cell.client_concurrency,
                    workload_id=cell.workload_id,
                    rho_nominal=cell.rho_nominal,
                    generation_modes=cell.generation_modes,
                    arrival_mode=cell.arrival_mode,
                    sampling_class=SamplingClass.ORDINARY,
                    seed_splits=pilot_seed_splits,
                    phase_period_s=cell.phase_period_s,
                    phase_low_seconds=cell.phase_low_seconds,
                    phase_low_rho=cell.phase_low_rho,
                    phase_high_rho=cell.phase_high_rho,
                    selection_sampling_class=sel_class,
                )
            )
        derived = CampaignConfig(
            schema_version="1.1.0",
            campaign_id="nvidia-campaign-v2-pilot",
            seeds=(11, 47),
            hardware=study_config.hardware,
            serving=study_config.serving,
            generation=study_config.generation,
            limits=limits or LEGACY_PILOT_LIMITS,
            sampling=sampling or PILOT_SAMPLING,
            models=study_config.models,
            cells=tuple(projected_cells),
            contract_mode=ContractMode.PILOT_ONLY,
        )
    elif target_mode is ContractMode.DEVELOPMENT:
        for cell in study_config.cells:
            if any(s.split is Split.FINAL for s in cell.seed_splits):
                continue
            sel_class = (
                SamplingClass.TAIL
                if cell.stage == "OPEN-DEV" and cell.cell_id in {"RHO075", "RHO092"}
                else cell.selection_sampling_class
            )
            projected_cells.append(
                CellConfig(
                    stage=cell.stage,
                    cell_id=cell.cell_id,
                    model_id=cell.model_id,
                    input_tokens=cell.input_tokens,
                    output_max_tokens=cell.output_max_tokens,
                    client_concurrency=cell.client_concurrency,
                    workload_id=cell.workload_id,
                    rho_nominal=cell.rho_nominal,
                    generation_modes=cell.generation_modes,
                    arrival_mode=cell.arrival_mode,
                    sampling_class=cell.sampling_class,
                    seed_splits=dev_seed_splits,
                    phase_period_s=cell.phase_period_s,
                    phase_low_seconds=cell.phase_low_seconds,
                    phase_low_rho=cell.phase_low_rho,
                    phase_high_rho=cell.phase_high_rho,
                    selection_sampling_class=sel_class,
                )
            )
        derived = CampaignConfig(
            schema_version="1.1.0",
            campaign_id="nvidia-campaign-v2-dev",
            seeds=(11, 29, 47, 61, 79),
            hardware=study_config.hardware,
            serving=study_config.serving,
            generation=study_config.generation,
            limits=limits or LEGACY_DEFAULT_LIMITS,
            sampling=sampling or DEFAULT_SAMPLING,
            models=study_config.models,
            cells=tuple(projected_cells),
            contract_mode=ContractMode.DEVELOPMENT,
        )
    elif target_mode is ContractMode.FINAL:
        for cell in study_config.cells:
            if not any(s.split is Split.FINAL for s in cell.seed_splits):
                continue
            projected_cells.append(
                CellConfig(
                    stage=cell.stage,
                    cell_id=cell.cell_id,
                    model_id=cell.model_id,
                    input_tokens=cell.input_tokens,
                    output_max_tokens=cell.output_max_tokens,
                    client_concurrency=cell.client_concurrency,
                    workload_id=cell.workload_id,
                    rho_nominal=cell.rho_nominal,
                    generation_modes=cell.generation_modes,
                    arrival_mode=cell.arrival_mode,
                    sampling_class=cell.sampling_class,
                    seed_splits=final_seed_splits,
                    phase_period_s=cell.phase_period_s,
                    phase_low_seconds=cell.phase_low_seconds,
                    phase_low_rho=cell.phase_low_rho,
                    phase_high_rho=cell.phase_high_rho,
                    selection_sampling_class=None,
                )
            )
        derived = CampaignConfig(
            schema_version="1.1.0",
            campaign_id="nvidia-campaign-v2-final",
            seeds=(11, 29, 47),
            hardware=study_config.hardware,
            serving=study_config.serving,
            generation=study_config.generation,
            limits=limits or LEGACY_DEFAULT_LIMITS,
            sampling=sampling or DEFAULT_SAMPLING,
            models=study_config.models,
            cells=tuple(projected_cells),
            contract_mode=ContractMode.FINAL,
        )
    elif target_mode is ContractMode.FULL_STUDY:
        for cell in study_config.cells:
            if any(s.split is Split.FINAL for s in cell.seed_splits):
                projected_cells.append(
                    CellConfig(
                        stage=cell.stage,
                        cell_id=cell.cell_id,
                        model_id=cell.model_id,
                        input_tokens=cell.input_tokens,
                        output_max_tokens=cell.output_max_tokens,
                        client_concurrency=cell.client_concurrency,
                        workload_id=cell.workload_id,
                        rho_nominal=cell.rho_nominal,
                        generation_modes=cell.generation_modes,
                        arrival_mode=cell.arrival_mode,
                        sampling_class=cell.sampling_class,
                        seed_splits=final_seed_splits,
                        phase_period_s=cell.phase_period_s,
                        phase_low_seconds=cell.phase_low_seconds,
                        phase_low_rho=cell.phase_low_rho,
                        phase_high_rho=cell.phase_high_rho,
                        selection_sampling_class=None,
                    )
                )
            else:
                sel_class = (
                    SamplingClass.TAIL
                    if cell.stage == "OPEN-DEV" and cell.cell_id in {"RHO075", "RHO092"}
                    else cell.selection_sampling_class
                )
                projected_cells.append(
                    CellConfig(
                        stage=cell.stage,
                        cell_id=cell.cell_id,
                        model_id=cell.model_id,
                        input_tokens=cell.input_tokens,
                        output_max_tokens=cell.output_max_tokens,
                        client_concurrency=cell.client_concurrency,
                        workload_id=cell.workload_id,
                        rho_nominal=cell.rho_nominal,
                        generation_modes=cell.generation_modes,
                        arrival_mode=cell.arrival_mode,
                        sampling_class=cell.sampling_class,
                        seed_splits=dev_seed_splits,
                        phase_period_s=cell.phase_period_s,
                        phase_low_seconds=cell.phase_low_seconds,
                        phase_low_rho=cell.phase_low_rho,
                        phase_high_rho=cell.phase_high_rho,
                        selection_sampling_class=sel_class,
                    )
                )
        derived = CampaignConfig(
            schema_version="1.1.0",
            campaign_id="nvidia-campaign-v2-main",
            seeds=(11, 29, 47, 61, 79),
            hardware=study_config.hardware,
            serving=study_config.serving,
            generation=study_config.generation,
            limits=limits or LEGACY_DEFAULT_LIMITS,
            sampling=sampling or DEFAULT_SAMPLING,
            models=study_config.models,
            cells=tuple(projected_cells),
            contract_mode=ContractMode.FULL_STUDY,
        )
    else:
        raise ValueError(f"unsupported target contract mode: {target_mode}")

    _validate_campaign(derived)
    return derived


def _format_float(value: float) -> str:
    if value in {0.20, 0.40, 0.60, 0.75, 0.85, 0.90, 0.92, 1.00}:
        return f"{value:.2f}"
    return f"{value:.1f}" if value.is_integer() else repr(value)


def render_phase_campaign_toml(config: CampaignConfig) -> str:
    """Render a validated CampaignConfig as deterministic TOML."""
    _validate_campaign(config)
    seeds_str = ", ".join(str(s) for s in config.seeds)
    lines: list[str] = [
        f'schema_version = "{config.schema_version}"',
        f'campaign_id = "{config.campaign_id}"',
    ]
    if config.contract_mode is not None:
        lines.append(f'contract_mode = "{config.contract_mode.value}"')
    lines.extend(
        [
            f"seeds = [{seeds_str}]",
            "",
            "[hardware]",
            f'gpu = "{config.hardware.gpu}"',
            f"gpu_count = {config.hardware.gpu_count}",
            f"min_vcpu = {config.hardware.min_vcpu}",
            f"min_ram_gb = {config.hardware.min_ram_gb}",
            f"container_disk_gb = {config.hardware.container_disk_gb}",
            f"persistent_volume_gb = {config.hardware.persistent_volume_gb}",
            "",
            "[serving]",
            f'engine = "{config.serving.engine}"',
            f'engine_version = "{config.serving.engine_version}"',
            f'image = "{config.serving.image}"',
            f'precision = "{config.serving.precision}"',
            f"tensor_parallel_size = {config.serving.tensor_parallel_size}",
            f"pipeline_parallel_size = {config.serving.pipeline_parallel_size}",
            f"replicas = {config.serving.replicas}",
            f"max_model_len = {config.serving.max_model_len}",
            f"max_num_seqs = {config.serving.max_num_seqs}",
            f"max_num_batched_tokens = {config.serving.max_num_batched_tokens}",
            f'scheduler = "{config.serving.scheduler}"',
            f"chunked_prefill = {'true' if config.serving.chunked_prefill else 'false'}",
            f"prefix_cache = {'true' if config.serving.prefix_cache else 'false'}",
            f"async_scheduling = {'true' if config.serving.async_scheduling else 'false'}",
            f"gpu_memory_utilization = {_format_float(config.serving.gpu_memory_utilization)}",
            f'kv_cache_dtype = "{config.serving.kv_cache_dtype}"',
            "",
            "[generation]",
            f"temperature = {_format_float(config.generation.temperature)}",
            f"top_p = {_format_float(config.generation.top_p)}",
            f"top_k = {config.generation.top_k}",
            f"repetition_penalty = {_format_float(config.generation.repetition_penalty)}",
            f"presence_penalty = {_format_float(config.generation.presence_penalty)}",
            f"frequency_penalty = {_format_float(config.generation.frequency_penalty)}",
            f"n = {config.generation.n}",
            f"request_seed_enabled = {'true' if config.generation.request_seed_enabled else 'false'}",
            "",
            "[limits]",
            f"request_timeout_s = {config.limits.request_timeout_s}",
            f"drain_timeout_s = {config.limits.drain_timeout_s}",
            f"warmup_min_completions = {config.limits.warmup_min_completions}",
            f"warmup_max_completions = {config.limits.warmup_max_completions}",
            f"warmup_attempt_ceiling = {config.limits.warmup_attempt_ceiling}",
            f"warmup_timeout_s = {config.limits.warmup_timeout_s}",
            f"outstanding_cap = {config.limits.outstanding_cap}",
            "",
            "[sampling]",
            f"ordinary_completion_target = {config.sampling.ordinary_completion_target}",
            f"ordinary_attempt_budget = {config.sampling.ordinary_attempt_budget}",
            f"tail_completion_target = {config.sampling.tail_completion_target}",
            f"tail_attempt_budget = {config.sampling.tail_attempt_budget}",
        ]
    )
    for model in config.models:
        lines.extend(
            [
                "",
                "[[models]]",
                f'model_id = "{model.model_id}"',
                f'repository_id = "{model.repository_id}"',
                f'revision = "{model.revision}"',
            ]
        )
    for cell in config.cells:
        modes_str = ", ".join(f'"{m.value}"' for m in cell.generation_modes)
        splits_str = ", ".join(
            f'"{s.seed}" = "{s.split.value}"' for s in cell.seed_splits
        )
        lines.extend(
            [
                "",
                "[[cells]]",
                f'stage = "{cell.stage}"',
                f'cell_id = "{cell.cell_id}"',
                f'model_id = "{cell.model_id}"',
            ]
        )
        if cell.input_tokens is not None:
            lines.append(f"input_tokens = {cell.input_tokens}")
        if cell.output_max_tokens is not None:
            lines.append(f"output_max_tokens = {cell.output_max_tokens}")
        if cell.client_concurrency is not None:
            lines.append(f"client_concurrency = {cell.client_concurrency}")
        if cell.workload_id is not None:
            lines.append(f'workload_id = "{cell.workload_id}"')
        if cell.rho_nominal is not None:
            lines.append(f"rho_nominal = {_format_float(cell.rho_nominal)}")
        if cell.phase_period_s is not None:
            lines.append(f"phase_period_s = {cell.phase_period_s}")
        if cell.phase_low_seconds is not None:
            lines.append(f"phase_low_seconds = {cell.phase_low_seconds}")
        if cell.phase_low_rho is not None:
            lines.append(f"phase_low_rho = {_format_float(cell.phase_low_rho)}")
        if cell.phase_high_rho is not None:
            lines.append(f"phase_high_rho = {_format_float(cell.phase_high_rho)}")
        lines.append(f"generation_modes = [{modes_str}]")
        lines.append(f'arrival_mode = "{cell.arrival_mode.value}"')
        lines.append(f'sampling_class = "{cell.sampling_class.value}"')
        if cell.selection_sampling_class is not None:
            lines.append(
                f'selection_sampling_class = "{cell.selection_sampling_class.value}"'
            )
        lines.append(f"seed_splits = {{ {splits_str} }}")
    return "\n".join(lines) + "\n"


def _load_base_study_config(base_path: Path | None = None) -> CampaignConfig:
    if base_path is None:
        base_path = Path(__file__).resolve().parents[2] / "configs" / "nvidia-campaign-v1.toml"
    base_cfg = load_campaign(Path(base_path))
    if base_cfg.resolved_contract_mode is ContractMode.FULL_STUDY:
        return base_cfg
    return derive_phase_campaign_config(base_cfg, ContractMode.FULL_STUDY)


def build_amended_pilot_campaign_toml(base_path: Path | None = None) -> str:
    """Render the v1.1.0 diagnostic PILOT_ONLY TOML contract (30 runs, 6,300 completions, 0 FINAL)."""
    study_cfg = _load_base_study_config(base_path)
    pilot_cfg = derive_phase_campaign_config(study_cfg, ContractMode.PILOT_ONLY)
    return render_phase_campaign_toml(pilot_cfg)


def build_amended_development_campaign_toml(
    base_path: Path | None = None,
    *,
    sampling: SamplingConfig | None = None,
) -> str:
    """Render the v1.1.0 DEVELOPMENT phase TOML contract (135 runs, 0 FINAL)."""
    study_cfg = _load_base_study_config(base_path)
    dev_cfg = derive_phase_campaign_config(
        study_cfg, ContractMode.DEVELOPMENT, sampling=sampling
    )
    return render_phase_campaign_toml(dev_cfg)


def build_amended_final_campaign_toml(base_path: Path | None = None) -> str:
    """Render the v1.1.0 FINAL phase TOML contract (51 FINAL runs, 0 TRAIN/SELECTION)."""
    study_cfg = _load_base_study_config(base_path)
    final_cfg = derive_phase_campaign_config(study_cfg, ContractMode.FINAL)
    return render_phase_campaign_toml(final_cfg)


def build_amended_main_campaign_toml(base_path: Path | None = None) -> str:
    """Render the v1.1.0 Shared Study Contract TOML (186 runs = 135 DEVELOPMENT + 51 FINAL)."""
    study_cfg = _load_base_study_config(base_path)
    return render_phase_campaign_toml(study_cfg)


