import hashlib
import tomllib
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator

from paper1.protocol import load_protocol_snapshot


def _validate_positive_increasing(values: list[int]) -> list[int]:
    if any(value <= 0 for value in values):
        raise ValueError("values must be positive")
    if any(left >= right for left, right in pairwise(values)):
        raise ValueError("values must be strictly increasing")
    return values


class PilotConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    schema_version: str
    usage_scope: Literal["PILOT_DEBUG"]
    input_lengths: list[int]
    output_max_lengths: list[int]
    seeds: list[int]
    attempts_per_cell: int
    prompt_families: list[Literal["SUMMARIZE_NOTES", "LIST_PROPERTIES"]]
    variants_per_family: int
    generation_mode: Literal["NATURAL_EOS"]
    temperature: float
    request_seed_enabled: Literal[False]
    client_deadline_ms: float
    request_timeout_s: int
    run_timeout_s: int
    warmup_input_tokens: int
    warmup_output_max: int
    warmup_min_completions: int
    warmup_max_attempts: int
    warmup_block_size: int
    warmup_relative_median_tolerance: float
    warmup_max_seconds: int
    consecutive_failure_limit: int
    target_load: float
    target_load_kind: Literal["outstanding_client_request_limit"]
    arrival_process: Literal["SEQUENTIAL_CLOSED_LOOP_PILOT"]

    @model_validator(mode="after")
    def validate_values(self) -> Self:
        _validate_positive_increasing(self.input_lengths)
        _validate_positive_increasing(self.output_max_lengths)
        _validate_positive_increasing(self.seeds)
        if self.attempts_per_cell != 20:
            raise ValueError("attempts_per_cell must be 20")
        if self.temperature != 0.0:
            raise ValueError("temperature must be zero")
        if self.warmup_max_attempts < self.warmup_min_completions:
            raise ValueError("warmup_max_attempts must be at least warmup_min_completions")
        for name in (
            "client_deadline_ms",
            "request_timeout_s",
            "run_timeout_s",
            "warmup_input_tokens",
            "warmup_output_max",
            "warmup_min_completions",
            "warmup_max_attempts",
            "warmup_block_size",
            "warmup_max_seconds",
            "consecutive_failure_limit",
        ):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive")
        return self


@dataclass(frozen=True, slots=True)
class PilotConfigSnapshot:
    config: PilotConfig
    digest: str
    protocol_digest: str


def _validate_approved_constants(config: PilotConfig) -> None:
    expected = {
        "schema_version": "1.0.0",
        "usage_scope": "PILOT_DEBUG",
        "input_lengths": [64, 256, 1024, 4096],
        "output_max_lengths": [32, 128, 512],
        "seeds": [11, 29, 47],
        "attempts_per_cell": 20,
        "prompt_families": ["SUMMARIZE_NOTES", "LIST_PROPERTIES"],
        "variants_per_family": 10,
        "generation_mode": "NATURAL_EOS",
        "temperature": 0.0,
        "request_seed_enabled": False,
        "client_deadline_ms": 60000.0,
        "request_timeout_s": 120,
        "run_timeout_s": 2700,
        "warmup_input_tokens": 256,
        "warmup_output_max": 32,
        "warmup_min_completions": 200,
        "warmup_max_attempts": 400,
        "warmup_block_size": 20,
        "warmup_relative_median_tolerance": 0.10,
        "warmup_max_seconds": 900,
        "consecutive_failure_limit": 3,
        "target_load": 1.0,
        "target_load_kind": "outstanding_client_request_limit",
        "arrival_process": "SEQUENTIAL_CLOSED_LOOP_PILOT",
    }
    actual = config.model_dump()
    for field, value in expected.items():
        if actual[field] != value:
            raise ValueError(f"{field} does not match locked pilot configuration")


def load_pilot_config(path: Path) -> PilotConfig:
    pilot_bytes = path.read_bytes()
    return PilotConfig.model_validate(tomllib.loads(pilot_bytes.decode("utf-8")))


def load_pilot_config_snapshot(
    path: Path, protocol_path: Path = Path("configs/protocol-v1.toml")
) -> PilotConfigSnapshot:
    pilot_bytes = path.read_bytes()
    config = PilotConfig.model_validate(tomllib.loads(pilot_bytes.decode("utf-8")))
    protocol_snapshot = load_protocol_snapshot(protocol_path)
    if config.input_lengths != protocol_snapshot.config.mac_pilot.input_lengths:
        raise ValueError("pilot input_lengths must match parent protocol")
    if config.output_max_lengths != protocol_snapshot.config.mac_pilot.output_max_lengths:
        raise ValueError("pilot output_max_lengths must match parent protocol")
    if config.seeds != protocol_snapshot.config.seeds:
        raise ValueError("pilot seeds must match parent protocol")
    if config.warmup_min_completions != protocol_snapshot.config.warmup_min_completions:
        raise ValueError("pilot warmup_min_completions must match parent protocol")
    _validate_approved_constants(config)
    return PilotConfigSnapshot(
        config=config,
        digest=hashlib.sha256(pilot_bytes).hexdigest(),
        protocol_digest=protocol_snapshot.digest,
    )
