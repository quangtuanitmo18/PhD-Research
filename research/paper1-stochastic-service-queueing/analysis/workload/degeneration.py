"""Pre-registered text-degeneration detector (design "Text degeneration"; real-prompt
amendment item 8; plan Task 13c).

A request is DEGENERATE iff ``finish_reason == "length"`` and the share of repeated 4-grams among
the last 128 generated tokens is at least 0.50. Tokens come from the pinned Qwen tokenizer applied
to the stored output text (bundle v13); the tokenizer is injected, this module never loads one.
The threshold may be adjusted once, by decision record, after >= 100 hand-checked cap-hit outputs
from pilot / DEVELOPMENT TRAIN data, and never on FINAL or on model error.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any, Final

NGRAM: Final = 4
WINDOW: Final = 128
THRESHOLD: Final = 0.50
FINISH_REASONS: Final = ("length", "stop")


def repeated_ngram_share(
    token_ids: Sequence[int], *, n: int = NGRAM, window: int = WINDOW
) -> float:
    """Share of the ``n``-grams in the last ``window`` tokens that repeat an earlier ``n``-gram of
    the same window. 0.0 when the window holds fewer than ``n`` tokens."""
    tail = list(token_ids)[-window:]
    total = len(tail) - n + 1
    if total <= 0:
        return 0.0
    seen: set[tuple[int, ...]] = set()
    repeats = 0
    for i in range(total):
        gram = tuple(tail[i : i + n])
        if gram in seen:
            repeats += 1
        else:
            seen.add(gram)
    return repeats / total


def is_degenerate(finish_reason: str, token_ids: Sequence[int]) -> bool:
    return finish_reason == "length" and repeated_ngram_share(token_ids) >= THRESHOLD


def classify(
    finish_reason: str, text: str, tokenize: Callable[[str], Sequence[int]]
) -> dict[str, Any]:
    """Detector output for one request: the rule's inputs and verdict, for the per-request record.

    ``finish_reason`` must be ``"length"`` or ``"stop"`` (the vLLM values the runtime records).
    """
    if finish_reason not in FINISH_REASONS:
        raise ValueError(f"finish_reason must be one of {FINISH_REASONS}, got {finish_reason!r}")
    ids = list(tokenize(text))
    share = repeated_ngram_share(ids)
    return {
        "finish_reason": finish_reason,
        "generated_tokens": len(ids),
        "window_tokens": min(len(ids), WINDOW),
        "repeated_4gram_share": share,
        "threshold": THRESHOLD,
        "degenerate": finish_reason == "length" and share >= THRESHOLD,
    }
