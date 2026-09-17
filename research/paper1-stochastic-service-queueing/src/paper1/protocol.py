import hashlib
import tomllib
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


def _validate_positive_increasing(values: list[int | float]) -> list[int | float]:
    if any(value <= 0 for value in values):
        raise ValueError("values must be positive")
    if any(left >= right for left, right in pairwise(values)):
        raise ValueError("values must be strictly increasing")
    return values


class _ProtocolModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class WorkloadGrid(_ProtocolModel):
    input_lengths: list[int]
    optional_input_lengths: list[int]
    output_max_lengths: list[int]

    @model_validator(mode="after")
    def validate_lengths(self) -> Self:
        _validate_positive_increasing(self.input_lengths)
        _validate_positive_increasing(self.optional_input_lengths)
        _validate_positive_increasing(self.output_max_lengths)
        return self


class SamplingPolicy(_ProtocolModel):
    warmup_min_completions: int
    ordinary_cell_completions: int
    tail_cell_completions: int

    @model_validator(mode="after")
    def validate_samples(self) -> Self:
        if self.warmup_min_completions < 200:
            raise ValueError("warmup_min_completions must be at least 200")
        if self.ordinary_cell_completions <= 0:
            raise ValueError("ordinary_cell_completions must be positive")
        if self.tail_cell_completions < self.ordinary_cell_completions:
            raise ValueError("tail_cell_completions must not be smaller than ordinary samples")
        return self


class AdequacyThresholds(_ProtocolModel):
    mean_relative_error_max: float = Field(ge=0)
    p95_relative_error_max: float = Field(ge=0)
    p99_relative_error_max: float = Field(ge=0)
    deadline_probability_absolute_error_max: float = Field(ge=0)


class ProtocolConfig(_ProtocolModel):
    schema_version: str
    seeds: list[int]
    warmup_min_completions: int
    ordinary_cell_completions: int
    tail_cell_completions: int
    controlled_concurrency: list[int]
    target_rho: list[float]
    stress_rho: list[float]
    mac_pilot: WorkloadGrid
    nvidia_main: WorkloadGrid
    adequacy: AdequacyThresholds

    @model_validator(mode="after")
    def validate_protocol(self) -> Self:
        if len(self.seeds) < 3 or len(set(self.seeds)) != len(self.seeds):
            raise ValueError("seeds must contain at least three unique values")
        _validate_positive_increasing(self.controlled_concurrency)
        SamplingPolicy(
            warmup_min_completions=self.warmup_min_completions,
            ordinary_cell_completions=self.ordinary_cell_completions,
            tail_cell_completions=self.tail_cell_completions,
        )
        if any(rho >= 1 for rho in self.target_rho):
            raise ValueError("target_rho must be strictly below one")
        _validate_positive_increasing(self.target_rho)
        if any(left >= right for left, right in pairwise(self.target_rho)):
            raise ValueError("target_rho must be strictly increasing")
        if any(rho < 1 for rho in self.stress_rho):
            raise ValueError("stress_rho must be at least one")
        _validate_positive_increasing(self.stress_rho)
        if any(left >= right for left, right in pairwise(self.stress_rho)):
            raise ValueError("stress_rho must be strictly increasing")
        return self


@dataclass(frozen=True, slots=True)
class ProtocolSnapshot:
    """Validated values and the digest of the exact protocol bytes that produced them."""

    config: ProtocolConfig
    digest: str


def load_protocol(path: Path) -> ProtocolConfig:
    return load_protocol_snapshot(path).config


def load_protocol_snapshot(path: Path) -> ProtocolSnapshot:
    """Read, parse, and attest one in-memory protocol snapshot."""
    protocol_bytes = path.read_bytes()
    return ProtocolSnapshot(
        config=ProtocolConfig.model_validate(tomllib.loads(protocol_bytes.decode("utf-8"))),
        digest=hashlib.sha256(protocol_bytes).hexdigest(),
    )
