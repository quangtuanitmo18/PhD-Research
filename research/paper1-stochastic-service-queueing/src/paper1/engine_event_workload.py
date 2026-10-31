"""Fresh, frozen engineering-smoke inputs; never reuse or alter WP2-A banks."""

from __future__ import annotations

import hashlib
import random
from collections.abc import Callable
from dataclasses import dataclass

from paper1.records import GenerationMode
from paper1.tokenization import fit_prompt_to_token_budget
from paper1.workload import RequestSpec


@dataclass(frozen=True, slots=True)
class SmokeAttempt:
    spec: RequestSpec
    phase: str
    family: str
    group_index: int
    sequence_index: int
    workload_cell_id: str
    prompt_sha256: str


def _workload_cell_id(input_tokens: int, family: str) -> str:
    return f"mei-v1-lin-{input_tokens}__{family.lower()}__loutmax-32"


def build_event_workload(
    count_tokens: Callable[[str], int], *, seed: int = 11,
) -> tuple[SmokeAttempt, ...]:
    """Build all 28 exact inputs before dispatch, or fail preparation completely.

    Live preparation supplies ``lambda text: count_chat_input_tokens(tokenizer,
    text)`` with the pinned tokenizer. Tests can supply a deterministic counter.
    The seed affects only synthetic prompts and within-block order, not generation.
    Four SETUP requests are retained engineering setup, not stability evidence.
    """
    if type(seed) is not int or seed < 0:
        raise ValueError("seed must be a non-negative integer")
    rng = random.Random(seed)
    families = ("SUMMARIZE_NOTES", "LIST_PROPERTIES")
    first_family = rng.randrange(2)
    attempts: list[SmokeAttempt] = []
    for group_index, phase in enumerate(["SETUP"] + ["SEQUENTIAL"] * 3 + ["BURST"] * 3):
        budgets = [[64, 256], [64, 256]]
        for values in budgets:
            rng.shuffle(values)
        for position in range(4):
            family_index = (first_family + group_index + position) % 2
            family = families[family_index]
            input_tokens = budgets[family_index][position // 2]
            index = len(attempts)
            marker = f"mei-v1-{seed}-{index}"
            instruction = "Summarize notes" if family_index == 0 else "List properties"
            prompt = fit_prompt_to_token_budget(
                target=input_tokens,
                prefix=(
                    f"{instruction}: {marker}. A copper lantern rests beside the quay; "
                    "it has three handles."
                ),
                content_units=(" note" * max(0, input_tokens - 64),),
                count_tokens=count_tokens,
            )
            if count_tokens(prompt) != input_tokens:
                raise ValueError("exact prompt construction returned a mismatched token budget")
            attempts.append(SmokeAttempt(
                spec=RequestSpec(
                    request_id=f"mei-v1-seed-{seed}-{phase.lower()}-{index:02d}",
                    prompt=prompt,
                    expected_input_tokens=input_tokens,
                    output_tokens_max=32,
                    generation_mode=GenerationMode.NATURAL_EOS,
                    temperature=0,
                    deadline_ms=60000,
                ),
                phase=phase,
                family=family,
                group_index=group_index,
                sequence_index=index,
                workload_cell_id=_workload_cell_id(input_tokens, family),
                prompt_sha256=hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            ))
    return tuple(attempts)
