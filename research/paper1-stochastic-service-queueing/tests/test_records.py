from dataclasses import FrozenInstanceError

import pytest
from pydantic import ValidationError

from paper1.records import RequestRecord, ServerTiming
from tests.factories import make_iteration, make_request, make_run


def test_request_keeps_max_and_actual_output_separate() -> None:
    row = make_request(input_tokens=512, output_tokens_max=256, output_tokens_actual=187)
    assert row.output_tokens_max == 256
    assert row.output_tokens_actual == 187


def test_request_keeps_expected_and_observed_input_tokens_separate() -> None:
    row = make_request(input_tokens=None, expected_input_tokens=512)

    assert row.input_tokens is None
    assert row.expected_input_tokens == 512


def test_request_preserves_deadline_provenance_and_indicators() -> None:
    row = make_request(deadline_ms=17.5, client_deadline_met=False, server_deadline_met=None)

    assert row.deadline_ms == 17.5
    assert row.client_deadline_met is False
    assert row.server_deadline_met is None


def test_request_rejects_missing_or_non_finite_deadline() -> None:
    with pytest.raises(ValidationError):
        RequestRecord.model_validate(make_request().model_dump(exclude={"deadline_ms"}))
    with pytest.raises(ValidationError):
        make_request(deadline_ms=float("inf"))
    with pytest.raises(ValidationError):
        make_request(deadline_ms=-1.0)


def test_request_tracks_offered_concurrency_separately_from_server_state() -> None:
    row = make_request(
        offered_concurrency=7,
        admitted_concurrency=None,
        admitted_queue_length=None,
    )

    assert row.offered_concurrency == 7
    assert row.admitted_concurrency is None
    assert row.admitted_queue_length is None


def test_completed_request_rejects_output_beyond_max() -> None:
    with pytest.raises(ValidationError):
        RequestRecord.model_validate(
            make_request().model_dump()
            | {"output_tokens_max": 16, "output_tokens_actual": 17}
        )


def test_records_reject_negative_measurements() -> None:
    with pytest.raises(ValidationError):
        make_request(client_send_ns=-1)
    with pytest.raises(ValidationError):
        make_run(target_load=-0.1)
    with pytest.raises(ValidationError):
        make_iteration(batch_size=-1)


def test_generation_modes_match_the_termination_contract() -> None:
    assert make_run(generation_mode="FIXED_LENGTH").generation_mode.value == "FIXED_LENGTH"
    assert make_run(generation_mode="NATURAL_EOS").generation_mode.value == "NATURAL_EOS"
    with pytest.raises(ValidationError):
        make_run(generation_mode="GREEDY")


def test_server_timing_is_immutable_and_preserves_qualification() -> None:
    timing = ServerTiming(
        queue_ms=2.0,
        ttft_after_schedule_ms=1.0,
        decode_ms=3.0,
        service_ms=4.0,
        total_ms=6.0,
        tpot_ms=1.0,
        source="vllm",
        qualification="QUALIFIED_SERVER",
    )
    assert timing.qualification.value == "QUALIFIED_SERVER"
    with pytest.raises(FrozenInstanceError):
        timing.queue_ms = 3.0


def test_iteration_allows_an_empty_telemetry_row() -> None:
    row = make_iteration(
        running_request_ids=[],
        admitted_request_ids=[],
        running_request_count=0,
        admitted_request_count=0,
        prefill_tokens=None,
        decode_tokens=None,
        batch_size=None,
        scheduler_event=None,
        scheduler_phase=None,
    )
    assert row.running_request_ids == []
    assert row.batch_size is None
