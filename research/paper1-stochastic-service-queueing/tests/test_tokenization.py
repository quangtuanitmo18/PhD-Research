"""Token budgets describe the complete model input, not raw user text."""

import pytest

from paper1.tokenization import (
    build_token_budget_prompts,
    count_chat_input_tokens,
    fit_prompt_to_token_budget,
)


def test_count_chat_input_tokens_uses_complete_single_user_template() -> None:
    class TemplateTokenizer:
        def apply_chat_template(self, messages, **kwargs):
            assert messages == [{"role": "user", "content": "three content tokens"}]
            assert kwargs == {
                "tools": None,
                "tokenize": True,
                "add_generation_prompt": True,
                "return_dict": False,
            }
            # Three content tokens plus six template/control tokens.
            return list(range(9))

    assert count_chat_input_tokens(TemplateTokenizer(), "three content tokens") == 9


@pytest.mark.parametrize("bad_result", [{"input_ids": [1, 2]}, [[1, 2]], "12", [True]])
def test_count_rejects_unexpected_tokenizer_output(bad_result) -> None:
    class InvalidTokenizer:
        def apply_chat_template(self, messages, **kwargs):
            return bad_result

    with pytest.raises(ValueError, match="token IDs"):
        count_chat_input_tokens(InvalidTokenizer(), "prompt")


def test_build_budgets_checks_actual_full_prompt_and_is_deterministic() -> None:
    def count_tokens(prompt):
        return 7 + len(prompt)

    kwargs = {
        "prefix": "ab", "padding_unit": "x", "count_tokens": count_tokens,
        "max_padding_units": 5,
    }
    expected = {9: "ab", 12: "abxxx", 14: "abxxxxx"}
    assert build_token_budget_prompts([9, 12, 14], **kwargs) == expected
    assert build_token_budget_prompts([9, 12, 14], **kwargs) == expected


def test_budgets_do_not_assume_token_counts_are_additive_or_monotonic() -> None:
    counts = {"p": 3, "px": 8, "pxx": 6, "pxxx": 10}
    assert build_token_budget_prompts(
        [6, 10], prefix="p", padding_unit="x", count_tokens=counts.__getitem__,
        max_padding_units=3,
    ) == {6: "pxx", 10: "pxxx"}


def test_unreachable_budget_fails_without_returning_a_mislabeled_prompt() -> None:
    calls = []

    def count_tokens(prompt):
        calls.append(prompt)
        return 8

    with pytest.raises(ValueError, match="Unreachable token budgets: 9"):
        build_token_budget_prompts(
            [8, 9], prefix="p", padding_unit="x", count_tokens=count_tokens,
            max_padding_units=2,
        )
    assert calls == ["p", "px", "pxx"]


@pytest.mark.parametrize("targets", [[], [0], [-1], [True], [1.5], [8, 8]])
def test_build_budgets_rejects_invalid_targets(targets) -> None:
    with pytest.raises(ValueError, match="targets"):
        build_token_budget_prompts(targets, prefix="p", count_tokens=len)


@pytest.mark.parametrize("limit", [-1, 1.5, True])
def test_build_budgets_rejects_invalid_search_limit(limit) -> None:
    with pytest.raises(ValueError, match="max_padding_units"):
        build_token_budget_prompts([8], prefix="p", count_tokens=len, max_padding_units=limit)


def test_build_budgets_rejects_empty_padding() -> None:
    with pytest.raises(ValueError, match="padding_unit"):
        build_token_budget_prompts([8], prefix="p", padding_unit="", count_tokens=len)


def test_fit_prompt_rechecks_full_candidates_without_assuming_token_additivity() -> None:
    counts = {
        "seed": 3,
        "seed alpha": 8,
        "seed alpha.": 6,
        "seed alpha..": 10,
    }

    assert fit_prompt_to_token_budget(
        target=10,
        prefix="seed",
        content_units=(" alpha",),
        padding_units=(".",),
        count_tokens=counts.__getitem__,
        max_candidates=4,
    ) == "seed alpha.."


def test_fit_prompt_fails_when_bounded_search_cannot_reach_target() -> None:
    with pytest.raises(ValueError, match="target 9.*candidate limit 2"):
        fit_prompt_to_token_budget(
            target=9,
            prefix="seed",
            content_units=(" alpha",),
            padding_units=(".",),
            count_tokens=lambda _: 8,
            max_candidates=2,
        )


def test_fit_prompt_considers_each_declared_padding_stream_within_its_bound() -> None:
    counts = {"seed": 1, "seedx": 2, "seedy": 9}

    assert fit_prompt_to_token_budget(
        target=9,
        prefix="seed",
        content_units=(),
        padding_units=("x", "y"),
        count_tokens=lambda prompt: counts.get(prompt, 1),
        max_candidates=3,
    ) == "seedy"


@pytest.mark.parametrize("count", [-1, 1.5, True])
def test_build_budgets_rejects_invalid_counter(count) -> None:
    with pytest.raises(ValueError, match="count_tokens"):
        build_token_budget_prompts([8], prefix="p", count_tokens=lambda _: count)
