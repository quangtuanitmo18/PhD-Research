"""Deterministic, exact-token prompt banks for the WP2-A Mac pilot."""

from __future__ import annotations

import hashlib
import json
import random
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, is_dataclass
from enum import Enum
from typing import Literal

from paper1.pilot_config import PilotConfig
from paper1.tokenization import fit_prompt_to_token_budget


class PromptFamily(str, Enum):
    SUMMARIZE_NOTES = "SUMMARIZE_NOTES"
    LIST_PROPERTIES = "LIST_PROPERTIES"


@dataclass(frozen=True, slots=True)
class PromptEntry:
    prompt_id: str
    seed: int
    input_tokens: int
    variant_index: int
    family: PromptFamily
    prompt: str
    prompt_sha256: str


@dataclass(frozen=True, slots=True)
class PlannedAttempt:
    sequence_index: int
    round_index: int
    request_id: str
    prompt_id: str
    workload_cell_id: str
    input_tokens: int
    output_tokens_max: int
    phase: Literal["MEASUREMENT", "SMOKE"]


_OBJECTS = ("cube", "vase", "book", "lamp", "bottle", "stone", "chair", "clock")
_COLORS = ("blue", "green", "amber", "violet", "silver", "red", "white", "black")
_LOCATIONS = ("shelf", "table", "garden", "studio", "hall", "desk", "cabinet", "window")
_NUMERIC_PROPERTIES = (3, 5, 8, 13, 21, 34, 55, 89)


def _validate_seed(config: PilotConfig, seed: int) -> None:
    if type(seed) is not int or seed not in config.seeds:
        raise ValueError("seed must be one of the configured pilot seeds")


def _token_value(config: PilotConfig) -> str:
    return config.schema_version.replace(".", "-")


def _prompt_sha256(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def _variant_note(seed: int, variant_index: int, family: PromptFamily, *, namespace: str) -> str:
    offset = seed + variant_index * 3 + (0 if family is PromptFamily.SUMMARIZE_NOTES else 1)
    object_name = _OBJECTS[offset % len(_OBJECTS)]
    color = _COLORS[(offset // 2) % len(_COLORS)]
    location = _LOCATIONS[(offset // 3) % len(_LOCATIONS)]
    numeric = _NUMERIC_PROPERTIES[(offset // 5) % len(_NUMERIC_PROPERTIES)]
    marker = f"{namespace}-variant-{variant_index}-seed-{seed}"
    if family is PromptFamily.SUMMARIZE_NOTES:
        return (
            f"Summarize these notes. {marker}. "
            f"A {color} {object_name} is at the {location}; value {numeric}."
        )
    return (
        f"List stated properties. {marker}. "
        f"A {color} {object_name} is at the {location}; value {numeric}."
    )


def _build_entry(
    *,
    config: PilotConfig,
    seed: int,
    input_tokens: int,
    variant_index: int,
    family: PromptFamily,
    namespace: str,
    count_tokens: Callable[[str], int],
) -> PromptEntry:
    prompt = fit_prompt_to_token_budget(
        target=input_tokens,
        prefix=_variant_note(seed, variant_index, family, namespace=namespace),
        # Repeated neutral note markers bring long prompts close to their
        # intended budget.  ``fit_prompt_to_token_budget`` still retokenizes
        # the complete base and every final-padding candidate exactly.
        content_units=(" note" * max(0, input_tokens - 64),),
        count_tokens=count_tokens,
    )
    if count_tokens(prompt) != input_tokens:
        raise ValueError("exact prompt construction returned a mismatched token count")
    prompt_id = (
        f"{namespace}-v{_token_value(config)}-seed-{seed}-lin-{input_tokens}"
        f"-family-{family.value.lower()}-variant-{variant_index}"
    )
    return PromptEntry(
        prompt_id=prompt_id,
        seed=seed,
        input_tokens=input_tokens,
        variant_index=variant_index,
        family=family,
        prompt=prompt,
        prompt_sha256=_prompt_sha256(prompt),
    )


def build_prompt_bank(
    config: PilotConfig, *, seed: int, count_tokens: Callable[[str], int]
) -> list[PromptEntry]:
    """Build the 80-prompt measurement bank for one configured seed."""
    _validate_seed(config, seed)
    entries: list[PromptEntry] = []
    variants = config.variants_per_family
    for input_tokens in config.input_lengths:
        for local_variant in range(variants):
            entries.append(
                _build_entry(
                    config=config,
                    seed=seed,
                    input_tokens=input_tokens,
                    variant_index=local_variant,
                    family=PromptFamily.SUMMARIZE_NOTES,
                    namespace="measurement",
                    count_tokens=count_tokens,
                )
            )
        for local_variant in range(variants):
            entries.append(
                _build_entry(
                    config=config,
                    seed=seed,
                    input_tokens=input_tokens,
                    variant_index=variants + local_variant,
                    family=PromptFamily.LIST_PROPERTIES,
                    namespace="measurement",
                    count_tokens=count_tokens,
                )
            )
    _validate_distinct_entries(entries)
    return entries


def build_smoke_prompt_bank(
    config: PilotConfig, *, seed: int, count_tokens: Callable[[str], int]
) -> list[PromptEntry]:
    """Build four smoke-only prompts, one for each configured input length."""
    _validate_seed(config, seed)
    entries = [
        _build_entry(
            config=config,
            seed=seed,
            input_tokens=input_tokens,
            variant_index=0,
            family=PromptFamily.SUMMARIZE_NOTES,
            namespace="smoke",
            count_tokens=count_tokens,
        )
        for input_tokens in config.input_lengths
    ]
    _validate_distinct_entries(entries)
    return entries


def build_warmup_prompt(
    config: PilotConfig, *, seed: int, count_tokens: Callable[[str], int]
) -> PromptEntry:
    """Build the separately identified, exact-token warm-up reference prompt."""
    _validate_seed(config, seed)
    return _build_entry(
        config=config,
        seed=seed,
        input_tokens=config.warmup_input_tokens,
        variant_index=0,
        family=PromptFamily.SUMMARIZE_NOTES,
        namespace="warmup",
        count_tokens=count_tokens,
    )


def _validate_distinct_entries(entries: Sequence[PromptEntry]) -> None:
    if len({entry.prompt_id for entry in entries}) != len(entries):
        raise ValueError("prompt bank contains duplicate prompt IDs")
    if len({entry.prompt for entry in entries}) != len(entries):
        raise ValueError("prompt bank contains duplicate prompt text")
    if len({entry.prompt_sha256 for entry in entries}) != len(entries):
        raise ValueError("prompt bank contains duplicate prompt hashes")


def verify_prompt_bank(
    config: PilotConfig,
    prompt_bank: Sequence[PromptEntry],
    *,
    seed: int,
    count_tokens: Callable[[str], int],
    smoke: bool = False,
) -> None:
    """Reject an incomplete, altered, or surplus deterministic prompt bank."""
    expected = (
        build_smoke_prompt_bank(config, seed=seed, count_tokens=count_tokens)
        if smoke
        else build_prompt_bank(config, seed=seed, count_tokens=count_tokens)
    )
    if canonical_json_bytes(prompt_bank) != canonical_json_bytes(expected):
        raise ValueError("prompt bank does not match the frozen deterministic bank")


def _cell_id(input_tokens: int, output_tokens_max: int) -> str:
    return f"lin-{input_tokens}__loutmax-{output_tokens_max}__natural-eos"


def _request_id(
    config: PilotConfig,
    entry: PromptEntry,
    output_tokens_max: int,
    phase: Literal["MEASUREMENT", "SMOKE"],
) -> str:
    return (
        f"{phase.lower()}-v{_token_value(config)}-seed-{entry.seed}-lin-{entry.input_tokens}"
        f"-family-{entry.family.value.lower()}-variant-{entry.variant_index}"
        f"-loutmax-{output_tokens_max}"
    )


def _entries_by_input_and_variant(
    config: PilotConfig, prompt_bank: Sequence[PromptEntry], *, seed: int
) -> dict[tuple[int, int], PromptEntry]:
    expected_count = len(config.input_lengths) * config.variants_per_family * len(config.prompt_families)
    if len(prompt_bank) != expected_count:
        raise ValueError("measurement prompt bank does not contain the full configured grid")
    _validate_distinct_entries(prompt_bank)
    entries: dict[tuple[int, int], PromptEntry] = {}
    for entry in prompt_bank:
        key = (entry.input_tokens, entry.variant_index)
        if entry.seed != seed:
            raise ValueError(f"measurement prompt bank entries must all use requested seed {seed}")
        if entry.input_tokens not in config.input_lengths:
            raise ValueError("measurement prompt bank has an out-of-grid entry")
        if key in entries:
            raise ValueError("measurement prompt bank has duplicate input/variant entries")
        entries[key] = entry
    expected_keys = {
        (input_tokens, variant_index)
        for input_tokens in config.input_lengths
        for variant_index in range(config.variants_per_family * len(config.prompt_families))
    }
    if set(entries) != expected_keys:
        raise ValueError("measurement prompt bank does not contain every input/variant entry")
    return entries


def _smoke_entries_by_input(
    config: PilotConfig, prompt_bank: Sequence[PromptEntry]
) -> dict[int, PromptEntry]:
    if len(prompt_bank) != len(config.input_lengths):
        raise ValueError("smoke prompt bank does not contain one entry per input length")
    _validate_distinct_entries(prompt_bank)
    entries = {entry.input_tokens: entry for entry in prompt_bank}
    if set(entries) != set(config.input_lengths) or len(entries) != len(prompt_bank):
        raise ValueError("smoke prompt bank does not contain every input length exactly once")
    if any(not entry.prompt_id.startswith("smoke-") for entry in entries.values()):
        raise ValueError("smoke prompt bank must use the smoke prompt namespace")
    return entries


def build_measurement_plan(
    config: PilotConfig,
    prompt_bank: Sequence[PromptEntry],
    *,
    seed: int,
    smoke: bool,
) -> list[PlannedAttempt]:
    """Build seeded, round-wise shuffled attempts without fabricating observations."""
    _validate_seed(config, seed)
    phase: Literal["MEASUREMENT", "SMOKE"] = "SMOKE" if smoke else "MEASUREMENT"
    rounds = 1 if smoke else config.attempts_per_cell
    rng = random.Random(seed)
    attempts: list[PlannedAttempt] = []
    previous_cell_id: str | None = None

    if smoke:
        smoke_entries = _smoke_entries_by_input(config, prompt_bank)
        prompt_for = lambda input_tokens, _: smoke_entries[input_tokens]
    else:
        measurement_entries = _entries_by_input_and_variant(config, prompt_bank, seed=seed)
        prompt_for = lambda input_tokens, variant_index: measurement_entries[(input_tokens, variant_index)]

    for round_index in range(rounds):
        cells = [
            (prompt_for(input_tokens, round_index), output_tokens_max)
            for input_tokens in config.input_lengths
            for output_tokens_max in config.output_max_lengths
        ]
        rng.shuffle(cells)
        if previous_cell_id is not None and _cell_id(*_cell_tuple(cells[0])) == previous_cell_id:
            for index in range(1, len(cells)):
                if _cell_id(*_cell_tuple(cells[index])) != previous_cell_id:
                    cells[0], cells[index] = cells[index], cells[0]
                    break
        for entry, output_tokens_max in cells:
            cell_id = _cell_id(entry.input_tokens, output_tokens_max)
            attempts.append(
                PlannedAttempt(
                    sequence_index=len(attempts),
                    round_index=round_index,
                    request_id=_request_id(config, entry, output_tokens_max, phase),
                    prompt_id=entry.prompt_id,
                    workload_cell_id=cell_id,
                    input_tokens=entry.input_tokens,
                    output_tokens_max=output_tokens_max,
                    phase=phase,
                )
            )
            previous_cell_id = cell_id
    return attempts


def _cell_tuple(cell: tuple[PromptEntry, int]) -> tuple[int, int]:
    return cell[0].input_tokens, cell[1]


def canonical_json_bytes(value: object) -> bytes:
    """Serialize immutable inventory data in a canonical, checksum-ready form."""
    def default(item: object) -> object:
        if is_dataclass(item) and not isinstance(item, type):
            return asdict(item)
        if isinstance(item, Enum):
            return item.value
        raise TypeError(f"cannot canonically serialize {type(item).__name__}")

    return (
        json.dumps(
            value,
            default=default,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        + b"\n"
    )
