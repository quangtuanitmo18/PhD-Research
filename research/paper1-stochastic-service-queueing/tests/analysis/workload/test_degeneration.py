"""Pre-registered text-degeneration detector (design "Text degeneration", amendment item 8):
DEGENERATE iff finish_reason == "length" and the share of repeated 4-grams among the last 128
generated tokens >= 0.50. Synthetic token sequences only."""

from __future__ import annotations

import pytest

from analysis.workload.degeneration import (
    NGRAM,
    THRESHOLD,
    WINDOW,
    classify,
    is_degenerate,
    repeated_ngram_share,
)


def test_constants_are_the_preregistered_rule() -> None:
    assert (NGRAM, WINDOW, THRESHOLD) == (4, 128, 0.50)


def test_repeated_share_of_a_pure_loop_is_near_one() -> None:
    loop = [1, 2, 3] * 50  # 150 tokens; last 128 are a 3-token loop
    share = repeated_ngram_share(loop)
    # 125 4-grams in the window; the first 3 are new, the rest repeat -> 122/125
    assert share == pytest.approx(122 / 125)


def test_repeated_share_of_distinct_tokens_is_zero() -> None:
    assert repeated_ngram_share(list(range(300))) == 0.0


def test_window_only_looks_at_the_last_128_tokens() -> None:
    seq = [7] * 200 + list(range(1000, 1128))  # loop first, then 128 distinct tokens
    assert repeated_ngram_share(seq) == 0.0
    seq2 = list(range(1000, 1128)) + [7] * 200  # distinct first, loop at the end
    assert repeated_ngram_share(seq2) == pytest.approx(124 / 125)


def test_short_sequences() -> None:
    assert repeated_ngram_share([]) == 0.0
    assert repeated_ngram_share([1, 2, 3]) == 0.0  # fewer than NGRAM tokens: no 4-gram
    assert repeated_ngram_share([1, 1, 1, 1, 1]) == pytest.approx(1 / 2)  # 2 4-grams, one repeat


def test_is_degenerate_requires_length_finish_and_threshold() -> None:
    loop = [1, 2] * 100
    assert is_degenerate("length", loop) is True
    assert is_degenerate("stop", loop) is False
    assert is_degenerate("length", list(range(200))) is False
    half = (
        list(range(100)) + [5, 6, 7, 8] * 7
    )  # share in the window: 24 repeats / 125? computed below
    share = repeated_ngram_share(half)
    assert is_degenerate("length", half) is (share >= 0.50)


def test_classify_uses_injected_tokenizer_and_records_share() -> None:
    calls = []

    def tokenize(text: str) -> list[int]:
        calls.append(text)
        return [ord(c) for c in text]

    out = classify("length", "ab" * 100, tokenize)
    assert calls == ["ab" * 100]
    assert out["degenerate"] is True and out["finish_reason"] == "length"
    assert out["repeated_4gram_share"] == pytest.approx(123 / 125)
    assert out["window_tokens"] == 128 and out["generated_tokens"] == 200
    out2 = classify("stop", "ab" * 100, tokenize)
    assert out2["degenerate"] is False
    with pytest.raises(ValueError, match="finish_reason"):
        classify("weird", "x", tokenize)
