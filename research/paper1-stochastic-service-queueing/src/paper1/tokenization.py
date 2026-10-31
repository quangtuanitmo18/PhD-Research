"""Exact, tokenizer-aware inputs for a single-user chat request.

No tokenizer dependency is installed by the harness. Callers supply the pinned
backend tokenizer; template overrides, tools and multi-turn chats are not covered.
"""

from collections.abc import Callable, Sequence
from typing import Protocol


class ChatTokenizer(Protocol):
    def apply_chat_template(self, messages: list[dict[str, str]], **kwargs: object) -> object:
        """Return token IDs for a formatted conversation."""
        ...


def count_chat_input_tokens(tokenizer: ChatTokenizer, prompt: str) -> int:
    """Count exactly the single-user payload used by OpenAIStreamingBackend.

Tokenize the template once, including its default system message (if any) and
assistant generation prefix. Counting raw content omits these control tokens.
"""
    ids = tokenizer.apply_chat_template(
        [{"role": "user", "content": prompt}],
        tools=None,
        tokenize=True,
        add_generation_prompt=True,
        return_dict=False,
    )
    if not isinstance(ids, list) or any(type(token) is not int for token in ids):
        raise ValueError("Expected one flat list of token IDs from the chat tokenizer")
    return len(ids)


def build_token_budget_prompts(
    targets: Sequence[int],
    *,
    prefix: str,
    count_tokens: Callable[[str], int],
    padding_unit: str = " detail",
    max_padding_units: int = 8192,
) -> dict[int, str]:
    """Find exact synthetic prompts with a bounded, deterministic padding scan.

Each candidate is retokenized in full. No BPE additivity or monotonicity is
assumed, and an unattainable budget raises instead of accepting a near match.
This is a token-contract fixture, not a representative prompt distribution.
"""
    if (
        not targets
        or any(type(target) is not int or target <= 0 for target in targets)
        or len(set(targets)) != len(targets)
    ):
        raise ValueError("targets must contain distinct positive integers")
    if type(max_padding_units) is not int or max_padding_units < 0:
        raise ValueError("max_padding_units must be a non-negative integer")
    if not padding_unit:
        raise ValueError("padding_unit must not be empty")

    remaining = set(targets)
    found: dict[int, str] = {}
    prompt = prefix
    for _ in range(max_padding_units + 1):
        count = count_tokens(prompt)
        if type(count) is not int or count < 0:
            raise ValueError("count_tokens must return a non-negative integer")
        if count in remaining:
            found[count] = prompt
            remaining.remove(count)
            if not remaining:
                return {target: found[target] for target in targets}
        prompt += padding_unit
    missing = ", ".join(str(target) for target in sorted(remaining))
    raise ValueError(f"Unreachable token budgets: {missing}; increase limit or change padding")


def fit_prompt_to_token_budget(
    *,
    target: int,
    prefix: str,
    content_units: Sequence[str],
    count_tokens: Callable[[str], int],
    padding_units: Sequence[str] = (" detail", " note", " item", "."),
    max_candidates: int = 20_000,
) -> str:
    """Return one fully retokenized prompt whose count is exactly ``target``.

    The semantic content is assembled before deterministic padding begins.  Every
    candidate is counted as a whole prompt, so this routine makes no assumptions
    about tokenizer additivity or monotonicity.
    """
    if type(target) is not int or target <= 0:
        raise ValueError("target must be a positive integer")
    if type(max_candidates) is not int or max_candidates <= 0:
        raise ValueError("max_candidates must be a positive integer")
    if not isinstance(prefix, str):
        raise TypeError("prefix must be a string")
    if any(not isinstance(unit, str) for unit in content_units):
        raise ValueError("content_units must contain strings")
    if not padding_units or any(not isinstance(unit, str) or not unit for unit in padding_units):
        raise ValueError("padding_units must contain non-empty strings")

    base = prefix + "".join(content_units)
    candidates_checked = 0

    def matches(candidate: str) -> bool:
        nonlocal candidates_checked
        if candidates_checked >= max_candidates:
            return False
        candidates_checked += 1
        count = count_tokens(candidate)
        if type(count) is not int or count < 0:
            raise ValueError("count_tokens must return a non-negative integer")
        return count == target

    if matches(base):
        return base

    # Explore each deterministic one-unit padding stream round by round.  This
    # gives every declared stream a bounded chance while still checking each
    # fully formed candidate rather than assuming token-count additivity.
    padding_depth = 1
    while candidates_checked < max_candidates:
        for padding_unit in padding_units:
            if candidates_checked >= max_candidates:
                break
            candidate = base + padding_unit * padding_depth
            if matches(candidate):
                return candidate
        padding_depth += 1

    raise ValueError(
        f"Unable to fit prompt to target {target} within candidate limit {max_candidates}"
    )
