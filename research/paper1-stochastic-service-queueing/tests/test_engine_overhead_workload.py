from collections import defaultdict
from dataclasses import FrozenInstanceError, replace

import pytest

from paper1.engine_overhead_workload import (
    build_overhead_workload,
    workload_payload,
)
from paper1.records import GenerationMode


def fake_counter(prompt: str) -> int:
    """Independent deterministic counter with reachable padding tokens."""
    return 1 + prompt.count(" note") + prompt.count(" detail")


def attempts_by_pair_key(plan, block_index: int):
    rows = defaultdict(list)
    for run in plan.runs:
        if run.block_index == block_index:
            for attempt in run.attempts:
                rows[attempt.pair_key].append((run, attempt))
    return rows


def test_builds_six_counterbalanced_blocks_and_exact_inventory() -> None:
    """Catches missing orders, runs, attempts, or measured/setup totals."""
    plan = build_overhead_workload(fake_counter, study_id="study-1")

    assert [
        tuple(run.condition.value for run in plan.runs[index:index + 3])
        for index in range(0, 18, 3)
    ] == [
        ("A", "B", "C"),
        ("A", "C", "B"),
        ("B", "A", "C"),
        ("B", "C", "A"),
        ("C", "A", "B"),
        ("C", "B", "A"),
    ]
    assert len(plan.runs) == 18
    assert sum(len(run.attempts) for run in plan.runs) == 288
    assert sum(len(run.attempts) for run in plan.runs if run.block_index == 1) == 48
    assert sum(1 for run in plan.runs for attempt in run.attempts if attempt.phase == "SETUP") == 72
    assert sum(1 for run in plan.runs for attempt in run.attempts if attempt.phase != "SETUP") == 216
    assert all(len(run.attempts) == 16 for run in plan.runs)


def test_each_run_has_four_cells_and_frozen_dispatch_shape() -> None:
    """Catches wrong cell coverage, grouping, dispatch mode, or generation settings."""
    plan = build_overhead_workload(fake_counter, study_id="study-1")
    expected_cells = {
        (64, "SUMMARIZE_NOTES"),
        (64, "LIST_PROPERTIES"),
        (256, "SUMMARIZE_NOTES"),
        (256, "LIST_PROPERTIES"),
    }

    for run in plan.runs:
        assert [attempt.sequence_index for attempt in run.attempts] == list(range(16))
        assert {
            (attempt.spec.expected_input_tokens, attempt.family)
            for attempt in run.attempts[:4]
        } == expected_cells
        assert {
            (attempt.spec.expected_input_tokens, attempt.family)
            for attempt in run.attempts[4:8]
        } == expected_cells
        for attempt in run.attempts[:8]:
            assert attempt.phase == ("SETUP" if attempt.sequence_index < 4 else "SEQUENTIAL")
            assert attempt.dispatch_mode == "SEQUENTIAL"
            assert attempt.burst_group is None
        for burst_group, start in ((1, 8), (2, 12)):
            burst = run.attempts[start:start + 4]
            assert {(attempt.spec.expected_input_tokens, attempt.family) for attempt in burst} == expected_cells
            assert all(attempt.phase == "BURST" for attempt in burst)
            assert all(attempt.dispatch_mode == "BURST" for attempt in burst)
            assert {attempt.burst_group for attempt in burst} == {burst_group}

        for attempt in run.attempts:
            assert attempt.spec.output_tokens_max == 32
            assert attempt.spec.generation_mode is GenerationMode.NATURAL_EOS
            assert attempt.spec.temperature == 0
            assert fake_counter(attempt.spec.prompt) == attempt.spec.expected_input_tokens


def test_pair_clones_share_settings_but_distinct_pair_keys_have_distinct_hashes() -> None:
    """Catches condition-specific prompts and accidental pair/hash collisions."""
    plan = build_overhead_workload(fake_counter, study_id="study-1")

    for block_index in range(1, 7):
        triples = attempts_by_pair_key(plan, block_index)
        assert len(triples) == 16
        assert all(len(rows) == 3 for rows in triples.values())
        assert all(len({attempt.prompt_sha256 for _, attempt in rows}) == 1 for rows in triples.values())
        assert len({attempt.prompt_sha256 for rows in triples.values() for _, attempt in rows}) == 16
        for rows in triples.values():
            assert len({run.condition for run, _ in rows}) == 3
            assert len({attempt.spec for _, attempt in rows}) == 1


def test_condition_identity_is_external_to_request_and_prompt() -> None:
    """Catches leaking A/B/C into request IDs, pair keys, or prompt content."""
    plan = build_overhead_workload(fake_counter, study_id="study-1")

    for run in plan.runs:
        for attempt in run.attempts:
            assert attempt.spec.request_id == attempt.pair_key
            assert run.condition.value not in attempt.pair_key
            assert f"condition-{run.condition.value}" not in attempt.spec.prompt
            assert "condition=" not in attempt.spec.prompt.lower()


def test_plan_is_immutable_and_payload_is_json_ready() -> None:
    """Catches mutable inventories and payloads that retain dataclass/enums."""
    plan = build_overhead_workload(fake_counter, study_id="study-1")

    with pytest.raises(FrozenInstanceError):
        plan.runs[0].attempts[0].phase = "BURST"
    payload = workload_payload(plan)
    assert payload["schema_version"] == "paper1.mei_overhead.workload.v1"
    assert payload["study_id"] == "study-1"
    assert payload["seed"] == 11
    assert payload["runs"][0]["condition"] == "A"
    assert payload["runs"][0]["attempts"][0]["generation_mode"] == "NATURAL_EOS"
    assert payload["runs"][0]["attempts"][0]["burst_group"] is None


def test_seed_and_study_identity_freeze_reproducible_workloads() -> None:
    """Catches nondeterministic prompts/order and ignored seed/study inputs."""
    first = build_overhead_workload(fake_counter, study_id="study-1", seed=11)
    second = build_overhead_workload(fake_counter, study_id="study-1", seed=11)
    other_seed = build_overhead_workload(fake_counter, study_id="study-1", seed=29)
    other_study = build_overhead_workload(fake_counter, study_id="study-2", seed=11)

    assert workload_payload(first) == workload_payload(second)
    assert workload_payload(first) != workload_payload(other_seed)
    assert workload_payload(first) != workload_payload(other_study)


@pytest.mark.parametrize("bad_study_id", ["", "study/1", "study 1", "../study"])
def test_rejects_unsafe_study_identity(bad_study_id: str) -> None:
    """Catches path-unsafe study IDs that could escape artifact namespaces."""
    with pytest.raises(ValueError, match="study_id"):
        build_overhead_workload(fake_counter, study_id=bad_study_id)


def test_rejects_unreachable_token_budget_before_returning_approximation() -> None:
    """Catches silently accepting prompts whose exact token budget was not met."""
    with pytest.raises(ValueError, match="target 64|budget"):
        build_overhead_workload(lambda _prompt: 1, study_id="study-1")


def test_rejects_burst_group_misaligned_with_exact_sequence_partition() -> None:
    """Catches accepting eight burst requests under one group label."""
    plan = build_overhead_workload(fake_counter, study_id="study-1")
    mutated_runs = list(plan.runs)
    for run_index in range(3):
        run = plan.runs[run_index]
        wrong_second_burst = replace(run.attempts[12], burst_group=1)
        mutated_runs[run_index] = replace(
            run,
            attempts=run.attempts[:12] + (wrong_second_burst,) + run.attempts[13:],
        )

    with pytest.raises(ValueError, match="burst group"):
        type(plan)(
            study_id=plan.study_id,
            seed=plan.seed,
            runs=tuple(mutated_runs),
        )
