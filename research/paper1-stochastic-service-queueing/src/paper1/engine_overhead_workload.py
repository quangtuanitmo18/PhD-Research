"""Pure, deterministic workload contract for the Mac engine-overhead gate."""

from __future__ import annotations

import hashlib
import random
import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Literal

from paper1.records import GenerationMode
from paper1.tokenization import fit_prompt_to_token_budget
from paper1.workload import RequestSpec


class OverheadCondition(str, Enum):
    """The three externally identified source/recorder conditions."""

    A = "A"
    B = "B"
    C = "C"


AttemptPhase = Literal["SETUP", "SEQUENTIAL", "BURST"]
DispatchMode = Literal["SEQUENTIAL", "BURST"]

_SCHEMA_VERSION = "paper1.mei_overhead.workload.v1"
_OUTPUT_TOKENS_MAX = 32
_DEADLINE_MS = 60_000
_INPUT_TOKENS = (64, 256)
_FAMILIES = ("SUMMARIZE_NOTES", "LIST_PROPERTIES")
_ORDERS = (
    (OverheadCondition.A, OverheadCondition.B, OverheadCondition.C),
    (OverheadCondition.A, OverheadCondition.C, OverheadCondition.B),
    (OverheadCondition.B, OverheadCondition.A, OverheadCondition.C),
    (OverheadCondition.B, OverheadCondition.C, OverheadCondition.A),
    (OverheadCondition.C, OverheadCondition.A, OverheadCondition.B),
    (OverheadCondition.C, OverheadCondition.B, OverheadCondition.A),
)
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z", re.ASCII)


@dataclass(frozen=True, slots=True)
class OverheadAttempt:
    """One condition-independent request in a matched A/B/C pair."""

    pair_key: str
    spec: RequestSpec
    phase: AttemptPhase
    dispatch_mode: DispatchMode
    burst_group: int | None
    sequence_index: int
    cell_id: str
    family: str
    prompt_sha256: str

    def __post_init__(self) -> None:
        if not _SAFE_ID.fullmatch(self.pair_key):
            raise ValueError("pair_key must be a safe identifier")
        if self.spec.request_id != self.pair_key:
            raise ValueError("request_id must equal pair_key")
        if self.phase not in {"SETUP", "SEQUENTIAL", "BURST"}:
            raise ValueError("invalid overhead attempt phase")
        if self.dispatch_mode not in {"SEQUENTIAL", "BURST"}:
            raise ValueError("invalid overhead dispatch mode")
        if self.phase != "BURST" and self.dispatch_mode != "SEQUENTIAL":
            raise ValueError("setup and sequential attempts must dispatch sequentially")
        if self.phase == "BURST" and self.dispatch_mode != "BURST":
            raise ValueError("burst attempts must dispatch as a burst")
        if self.phase == "BURST" and self.burst_group not in {1, 2}:
            raise ValueError("burst attempts must belong to burst one or two")
        if self.phase != "BURST" and self.burst_group is not None:
            raise ValueError("non-burst attempts cannot have a burst group")
        if type(self.sequence_index) is not int or not 0 <= self.sequence_index < 16:
            raise ValueError("sequence_index must be between zero and fifteen")
        if self.family not in _FAMILIES:
            raise ValueError("invalid overhead task family")
        if not re.fullmatch(r"[0-9a-f]{64}", self.prompt_sha256):
            raise ValueError("prompt_sha256 must be a lowercase SHA-256 digest")
        if hashlib.sha256(self.spec.prompt.encode("utf-8")).hexdigest() != self.prompt_sha256:
            raise ValueError("prompt_sha256 does not match prompt")
        if self.spec.expected_input_tokens not in _INPUT_TOKENS:
            raise ValueError("overhead input token count is outside the frozen grid")
        if self.spec.output_tokens_max != _OUTPUT_TOKENS_MAX:
            raise ValueError("overhead output token cap must be 32")
        if self.spec.generation_mode is not GenerationMode.NATURAL_EOS:
            raise ValueError("overhead generation must use natural EOS")
        if self.spec.temperature != 0:
            raise ValueError("overhead temperature must be zero")
        if self.spec.deadline_ms != _DEADLINE_MS:
            raise ValueError("overhead deadline must be 60000 milliseconds")

    @property
    def workload_cell_id(self) -> str:
        """Compatibility name used by the earlier engine-event workload."""
        return self.cell_id

    @property
    def generation_seed(self) -> None:
        """The frozen contract deliberately supplies no request-level seed."""
        return None


@dataclass(frozen=True, slots=True)
class ConditionRunPlan:
    """The exact workload for one externally identified condition launch."""

    run_id: str
    block_index: int
    order_position: int
    condition: OverheadCondition
    attempts: tuple[OverheadAttempt, ...]

    def __post_init__(self) -> None:
        if not _SAFE_ID.fullmatch(self.run_id):
            raise ValueError("run_id must be a safe identifier")
        object.__setattr__(self, "condition", OverheadCondition(self.condition))
        object.__setattr__(self, "attempts", tuple(self.attempts))
        if type(self.block_index) is not int or not 1 <= self.block_index <= 6:
            raise ValueError("block_index must be between one and six")
        if type(self.order_position) is not int or not 1 <= self.order_position <= 3:
            raise ValueError("order_position must be between one and three")
        if len(self.attempts) != 16:
            raise ValueError("each condition run must contain exactly 16 attempts")


@dataclass(frozen=True, slots=True)
class OverheadStudyPlan:
    """The complete immutable 18-launch, six-block crossover inventory."""

    study_id: str
    seed: int
    runs: tuple[ConditionRunPlan, ...]

    def __post_init__(self) -> None:
        _validate_safe_id("study_id", self.study_id)
        if type(self.seed) is not int or self.seed < 0:
            raise ValueError("seed must be a non-negative integer")
        object.__setattr__(self, "runs", tuple(self.runs))
        _validate_study_plan(self)


def _validate_safe_id(name: str, value: str) -> None:
    if not isinstance(value, str) or not _SAFE_ID.fullmatch(value):
        raise ValueError(f"{name} must be a non-empty safe identifier")


def _prompt_hash(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def _cell_id(input_tokens: int, family: str) -> str:
    return f"mei-oh-v1-lin-{input_tokens}__{family.lower()}__loutmax-32"


def _build_prompt(
    *, pair_key: str, input_tokens: int, family: str, count_tokens: Callable[[str], int]
) -> str:
    prefix = f"{family} task for workload pair {pair_key}."
    prompt = fit_prompt_to_token_budget(
        target=input_tokens,
        prefix=prefix,
        content_units=(),
        count_tokens=count_tokens,
    )
    if count_tokens(prompt) != input_tokens:
        raise ValueError("exact prompt construction returned a mismatched token budget")
    return prompt


def _build_block_attempts(
    *, study_id: str, seed: int, block_index: int, rng: random.Random,
    count_tokens: Callable[[str], int],
) -> tuple[OverheadAttempt, ...]:
    cells = [(input_tokens, family) for input_tokens in _INPUT_TOKENS for family in _FAMILIES]
    ordered_cells: list[tuple[int, str]] = []
    for _ in range(4):
        group = cells.copy()
        rng.shuffle(group)
        ordered_cells.extend(group)

    attempts: list[OverheadAttempt] = []
    for sequence_index, (input_tokens, family) in enumerate(ordered_cells):
        if sequence_index < 4:
            phase: AttemptPhase = "SETUP"
            dispatch_mode: DispatchMode = "SEQUENTIAL"
            burst_group = None
        elif sequence_index < 8:
            phase = "SEQUENTIAL"
            dispatch_mode = "SEQUENTIAL"
            burst_group = None
        elif sequence_index < 12:
            phase = "BURST"
            dispatch_mode = "BURST"
            burst_group = 1
        else:
            phase = "BURST"
            dispatch_mode = "BURST"
            burst_group = 2

        pair_key = f"mei-oh-v1-{study_id}-seed-{seed}-b{block_index}-p{sequence_index:02d}"
        prompt = _build_prompt(
            pair_key=pair_key,
            input_tokens=input_tokens,
            family=family,
            count_tokens=count_tokens,
        )
        attempts.append(
            OverheadAttempt(
                pair_key=pair_key,
                spec=RequestSpec(
                    request_id=pair_key,
                    prompt=prompt,
                    expected_input_tokens=input_tokens,
                    output_tokens_max=_OUTPUT_TOKENS_MAX,
                    generation_mode=GenerationMode.NATURAL_EOS,
                    temperature=0,
                    deadline_ms=_DEADLINE_MS,
                ),
                phase=phase,
                dispatch_mode=dispatch_mode,
                burst_group=burst_group,
                sequence_index=sequence_index,
                cell_id=_cell_id(input_tokens, family),
                family=family,
                prompt_sha256=_prompt_hash(prompt),
            )
        )
    return tuple(attempts)


def build_overhead_workload(
    count_tokens: Callable[[str], int], *, study_id: str, seed: int = 11
) -> OverheadStudyPlan:
    """Build and validate the complete crossover inventory without live dependencies."""
    _validate_safe_id("study_id", study_id)
    if type(seed) is not int or seed < 0:
        raise ValueError("seed must be a non-negative integer")
    if not callable(count_tokens):
        raise TypeError("count_tokens must be callable")

    rng = random.Random(seed)
    runs: list[ConditionRunPlan] = []
    for block_index, order in enumerate(_ORDERS, start=1):
        attempts = _build_block_attempts(
            study_id=study_id,
            seed=seed,
            block_index=block_index,
            rng=rng,
            count_tokens=count_tokens,
        )
        for order_position, condition in enumerate(order, start=1):
            runs.append(
                ConditionRunPlan(
                    run_id=f"mei-oh-v1-{study_id}-b{block_index}-o{order_position}-{condition.value}",
                    block_index=block_index,
                    order_position=order_position,
                    condition=condition,
                    attempts=attempts,
                )
            )
    return OverheadStudyPlan(study_id=study_id, seed=seed, runs=tuple(runs))


def _validate_study_plan(plan: OverheadStudyPlan) -> None:
    if len(plan.runs) != 18:
        raise ValueError("overhead study must contain exactly 18 condition runs")

    seen_run_ids: set[str] = set()
    for index, run in enumerate(plan.runs):
        expected_block = index // 3 + 1
        expected_position = index % 3 + 1
        if (run.block_index, run.order_position) != (expected_block, expected_position):
            raise ValueError("condition runs must be ordered by block and position")
        if run.run_id in seen_run_ids:
            raise ValueError("condition run IDs must be unique")
        seen_run_ids.add(run.run_id)
        expected_condition = _ORDERS[run.block_index - 1][run.order_position - 1]
        if run.condition is not expected_condition:
            raise ValueError("condition run order does not match frozen crossover")
        _validate_attempts(run.attempts)

    for block_index in range(1, 7):
        block_runs = [run for run in plan.runs if run.block_index == block_index]
        if len(block_runs) != 3 or {run.condition for run in block_runs} != set(OverheadCondition):
            raise ValueError("each block must contain one A, B, and C run")
        by_pair: dict[str, list[OverheadAttempt]] = {}
        for run in block_runs:
            for attempt in run.attempts:
                by_pair.setdefault(attempt.pair_key, []).append(attempt)
        if len(by_pair) != 16 or any(len(rows) != 3 for rows in by_pair.values()):
            raise ValueError("each block must contain 16 paired attempts across A, B, and C")
        if len({attempt.prompt_sha256 for rows in by_pair.values() for attempt in rows}) != 16:
            raise ValueError("distinct pair keys in one block must have distinct prompts")
        for rows in by_pair.values():
            if len(set(rows)) != 1:
                raise ValueError("A/B/C clones for a pair key must have identical settings")


def _validate_attempts(attempts: tuple[OverheadAttempt, ...]) -> None:
    if [attempt.sequence_index for attempt in attempts] != list(range(16)):
        raise ValueError("attempt sequence indexes must cover zero through fifteen")
    if len({attempt.pair_key for attempt in attempts}) != 16:
        raise ValueError("pair keys must be unique within a condition run")
    for attempt in attempts:
        if attempt.sequence_index < 4:
            expected_phase: AttemptPhase = "SETUP"
            expected_dispatch: DispatchMode = "SEQUENTIAL"
            expected_burst_group = None
        elif attempt.sequence_index < 8:
            expected_phase = "SEQUENTIAL"
            expected_dispatch = "SEQUENTIAL"
            expected_burst_group = None
        elif attempt.sequence_index < 12:
            expected_phase = "BURST"
            expected_dispatch = "BURST"
            expected_burst_group = 1
        else:
            expected_phase = "BURST"
            expected_dispatch = "BURST"
            expected_burst_group = 2
        if attempt.phase != expected_phase:
            raise ValueError("attempt phase does not match its sequence partition")
        if attempt.dispatch_mode != expected_dispatch:
            raise ValueError("dispatch mode does not match its sequence partition")
        if attempt.burst_group != expected_burst_group:
            raise ValueError("burst group does not match its sequence partition")


def _attempt_payload(attempt: OverheadAttempt) -> dict[str, object]:
    spec = attempt.spec
    return {
        "request_id": spec.request_id,
        "pair_key": attempt.pair_key,
        "phase": attempt.phase,
        "dispatch_mode": attempt.dispatch_mode,
        "burst_group": attempt.burst_group,
        "sequence_index": attempt.sequence_index,
        "cell_id": attempt.cell_id,
        "family": attempt.family,
        "prompt": spec.prompt,
        "prompt_sha256": attempt.prompt_sha256,
        "expected_input_tokens": spec.expected_input_tokens,
        "output_tokens_max": spec.output_tokens_max,
        "generation_mode": spec.generation_mode.value,
        "temperature": spec.temperature,
        "deadline_ms": spec.deadline_ms,
    }


def workload_payload(plan: OverheadStudyPlan) -> dict[str, object]:
    """Return a JSON-ready manifest payload without condition-specific request data."""
    if not isinstance(plan, OverheadStudyPlan):
        raise TypeError("plan must be an OverheadStudyPlan")
    _validate_study_plan(plan)
    return {
        "schema_version": _SCHEMA_VERSION,
        "study_id": plan.study_id,
        "seed": plan.seed,
        "run_count": len(plan.runs),
        "attempt_count": sum(len(run.attempts) for run in plan.runs),
        "runs": [
            {
                "run_id": run.run_id,
                "block_index": run.block_index,
                "order_position": run.order_position,
                "condition": run.condition.value,
                "attempts": [_attempt_payload(attempt) for attempt in run.attempts],
            }
            for run in plan.runs
        ],
    }
