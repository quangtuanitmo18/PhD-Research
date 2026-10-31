from collections import Counter
from dataclasses import FrozenInstanceError, asdict, replace
from pathlib import Path

import pytest

from paper1.pilot_config import load_pilot_config
from paper1.pilot_workload import (
    PlannedAttempt,
    PromptFamily,
    build_measurement_plan,
    build_prompt_bank,
    build_smoke_prompt_bank,
    build_warmup_prompt,
    canonical_json_bytes,
    verify_prompt_bank,
)


def fake_counter(prompt: str) -> int:
    """A deterministic tokenizer double with reachable content and padding tokens."""
    return 1 + prompt.count(" note") + prompt.count(" detail")


@pytest.fixture
def config():
    return load_pilot_config(Path("configs/wp2a-mac-pilot-v1.toml"))


def max_consecutive_same_cell(plan: list[PlannedAttempt]) -> int:
    longest = current = 0
    previous = None
    for row in plan:
        current = current + 1 if row.workload_cell_id == previous else 1
        longest = max(longest, current)
        previous = row.workload_cell_id
    return longest


def test_prompt_bank_has_twenty_distinct_variants_per_seed_and_input(config) -> None:
    bank = build_prompt_bank(config, seed=11, count_tokens=fake_counter)

    assert len(bank) == 4 * 20
    assert Counter(entry.family for entry in bank) == {
        PromptFamily.SUMMARIZE_NOTES: 40,
        PromptFamily.LIST_PROPERTIES: 40,
    }
    assert {(entry.input_tokens, entry.variant_index) for entry in bank} == {
        (length, index) for length in [64, 256, 1024, 4096] for index in range(20)
    }
    assert len({entry.prompt_sha256 for entry in bank}) == len(bank)
    assert all(fake_counter(entry.prompt) == entry.input_tokens for entry in bank)


def test_measurement_plan_is_twenty_complete_shuffled_rounds(config) -> None:
    prompt_bank = build_prompt_bank(config, seed=11, count_tokens=fake_counter)
    plan = build_measurement_plan(config, prompt_bank, seed=11, smoke=False)

    assert len(plan) == 240
    assert all(len([row for row in plan if row.round_index == index]) == 12 for index in range(20))
    cell_counts = Counter((row.input_tokens, row.output_tokens_max) for row in plan)
    assert len(cell_counts) == 12
    assert set(cell_counts.values()) == {20}
    assert max_consecutive_same_cell(plan) == 1


def test_measurement_plan_rejects_a_prompt_bank_from_a_different_seed(config) -> None:
    other_seed_bank = build_prompt_bank(config, seed=29, count_tokens=fake_counter)

    with pytest.raises(ValueError, match="seed 11"):
        build_measurement_plan(config, other_seed_bank, seed=11, smoke=False)


def test_same_inputs_are_byte_identical_and_seed_changes_content_and_order(config) -> None:
    first_bank = build_prompt_bank(config, seed=11, count_tokens=fake_counter)
    second_bank = build_prompt_bank(config, seed=11, count_tokens=fake_counter)
    other_bank = build_prompt_bank(config, seed=29, count_tokens=fake_counter)
    first_plan = build_measurement_plan(config, first_bank, seed=11, smoke=False)
    second_plan = build_measurement_plan(config, second_bank, seed=11, smoke=False)
    other_plan = build_measurement_plan(config, other_bank, seed=29, smoke=False)

    assert canonical_json_bytes(first_bank) == canonical_json_bytes(second_bank)
    assert canonical_json_bytes(first_plan) == canonical_json_bytes(second_plan)
    assert [row.prompt for row in first_bank] != [row.prompt for row in other_bank]
    assert [row.workload_cell_id for row in first_plan] != [row.workload_cell_id for row in other_plan]


def test_prompt_variants_precede_padding_and_no_duplicate_id_or_text(config) -> None:
    bank = build_prompt_bank(config, seed=11, count_tokens=fake_counter)

    assert all(entry.prompt.index("variant-") < entry.prompt.index(" detail") for entry in bank)
    assert len({entry.prompt_id for entry in bank}) == len(bank)
    assert len({entry.prompt for entry in bank}) == len(bank)


def test_same_prompt_is_paired_across_all_three_output_caps(config) -> None:
    bank = build_prompt_bank(config, seed=11, count_tokens=fake_counter)
    plan = build_measurement_plan(config, bank, seed=11, smoke=False)
    caps_by_prompt = {}
    for row in plan:
        caps_by_prompt.setdefault(row.prompt_id, set()).add(row.output_tokens_max)

    assert {frozenset(caps) for caps in caps_by_prompt.values()} == {frozenset({32, 128, 512})}


def test_smoke_bank_and_plan_use_separate_prompt_namespace(config) -> None:
    measurement = build_prompt_bank(config, seed=11, count_tokens=fake_counter)
    smoke = build_smoke_prompt_bank(config, seed=11, count_tokens=fake_counter)
    plan = build_measurement_plan(config, smoke, seed=11, smoke=True)

    assert len(smoke) == 4
    assert len(plan) == 12
    assert all(entry.prompt_id.startswith("smoke-") for entry in smoke)
    assert all(row.phase == "SMOKE" for row in plan)
    assert not {entry.prompt_id for entry in smoke} & {entry.prompt_id for entry in measurement}
    assert not {entry.prompt for entry in smoke} & {entry.prompt for entry in measurement}


def test_warmup_prompt_is_separately_identified_exact_256_reference(config) -> None:
    warmup = build_warmup_prompt(config, seed=11, count_tokens=fake_counter)
    measurement = build_prompt_bank(config, seed=11, count_tokens=fake_counter)
    smoke = build_smoke_prompt_bank(config, seed=11, count_tokens=fake_counter)

    assert warmup.prompt_id.startswith("warmup-")
    assert warmup.input_tokens == 256
    assert fake_counter(warmup.prompt) == 256
    assert warmup.prompt_id not in {entry.prompt_id for entry in measurement + smoke}
    assert warmup.prompt not in {entry.prompt for entry in measurement + smoke}


def test_verify_prompt_bank_rejects_missing_changed_or_extra_rows(config) -> None:
    bank = build_prompt_bank(config, seed=11, count_tokens=fake_counter)
    verify_prompt_bank(config, bank, seed=11, count_tokens=fake_counter)

    with pytest.raises(ValueError, match="prompt bank"):
        verify_prompt_bank(config, bank[:-1], seed=11, count_tokens=fake_counter)
    with pytest.raises(ValueError, match="prompt bank"):
        verify_prompt_bank(
            config,
            [replace(bank[0], prompt="changed", prompt_sha256="0" * 64), *bank[1:]],
            seed=11,
            count_tokens=fake_counter,
        )
    with pytest.raises(ValueError, match="prompt bank"):
        verify_prompt_bank(config, [*bank, bank[0]], seed=11, count_tokens=fake_counter)


def test_unreachable_budget_raises_instead_of_returning_approximate_prompt(config) -> None:
    with pytest.raises(ValueError, match="target 64"):
        build_prompt_bank(config, seed=11, count_tokens=lambda _: 1)


def test_inventory_has_sequence_indexes_and_no_fabricated_observations(config) -> None:
    bank = build_prompt_bank(config, seed=11, count_tokens=fake_counter)
    plan = build_measurement_plan(config, bank, seed=11, smoke=False)

    assert [row.sequence_index for row in plan] == list(range(240))
    assert set(asdict(plan[0])) == {
        "sequence_index",
        "round_index",
        "request_id",
        "prompt_id",
        "workload_cell_id",
        "input_tokens",
        "output_tokens_max",
        "phase",
    }


def test_planned_attempts_are_immutable_and_canonical_json_is_checksum_ready(config) -> None:
    bank = build_prompt_bank(config, seed=11, count_tokens=fake_counter)
    attempt = build_measurement_plan(config, bank, seed=11, smoke=False)[0]

    with pytest.raises(FrozenInstanceError):
        attempt.phase = "SMOKE"
    assert canonical_json_bytes({"b": 2, "a": 1}) == b'{"a":1,"b":2}\n'
