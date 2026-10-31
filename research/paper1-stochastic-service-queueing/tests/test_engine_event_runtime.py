"""Contract tests for the isolated, standard-library engine event recorder."""

from __future__ import annotations

import json
import math
import os

import pytest

import paper1.engine_event_runtime as runtime
from paper1.engine_event_runtime import (
    EVENT_SCHEMA_VERSION,
    EVENT_SEMANTICS_VERSION,
    INSTRUMENTATION_VERSION,
    EngineEvent,
    EventRecorder,
    InvalidRequestIdentity,
)


def test_capacity_failure_is_visible_and_does_not_overwrite():
    rec = EventRecorder("run-1", "server-1", enabled=True, clock_ns=lambda: 100, capacity=2)

    assert rec.record("FRONTEND_SUBMITTED", producer_id="http-1", attempt_id="a")
    assert rec.record("FRONTEND_SUBMITTED", producer_id="http-2", attempt_id="b")
    assert not rec.record("FRONTEND_SUBMITTED", producer_id="http-3", attempt_id="c")

    assert len(rec.snapshot()) == 2
    assert rec.health()["overflow_count"] == 1
    assert rec.health()["stop_requested"] is True


def test_join_and_epoch_capacity_refuse_new_state_after_overflow():
    joins = EventRecorder("run-1", "server-1", enabled=True, clock_ns=lambda: 1, capacity=1)
    assert joins.register_attempt(["request-1"], None) == "attempt-1"

    with pytest.raises(RuntimeError, match="capacity"):
        joins.register_attempt(["request-2"], None)

    assert joins.health()["attempt_count"] == 1
    assert joins.health()["join_count"] == 1
    assert joins.health()["stop_requested"] is True

    epochs = EventRecorder("run-1", "server-1", enabled=True, clock_ns=lambda: 1, capacity=1)
    assert epochs.new_epoch() == 1
    with pytest.raises(RuntimeError, match="capacity"):
        epochs.new_epoch()
    assert epochs.health()["epoch_count"] == 1
    assert epochs.health()["stop_requested"] is True


def test_event_has_the_exact_required_version_fields_and_producer_sequence():
    rec = EventRecorder("run-1", "server-1", enabled=True, clock_ns=lambda: 101)

    assert rec.record("FRONTEND_SUBMITTED", producer_id="http-1", attempt_id="a")
    event = rec.snapshot()[0]

    assert event.instrumentation_version == "mlx-int-v1" == INSTRUMENTATION_VERSION
    assert event.event_semantics_version == "p1-mei-events-v1" == EVENT_SEMANTICS_VERSION
    assert event.event_schema_version == "paper1.mlx_engine_events.v1" == EVENT_SCHEMA_VERSION
    assert event.producer_seq == 1
    assert event.timestamp_ns == 101


@pytest.mark.parametrize(
    ("values", "reason"),
    [([], "missing"), (["a", "b"], "duplicate"), (["bad id"], "invalid")],
)
def test_rejected_header_attempts_do_not_retain_header_contents(values, reason, tmp_path):
    rec = EventRecorder("run-1", "server-1", enabled=True, clock_ns=lambda: 1)

    with pytest.raises(InvalidRequestIdentity) as caught:
        rec.register_attempt(values, "resp-1")

    assert caught.value.reason == reason
    assert caught.value.attempt_id == "attempt-1"
    assert "bad id" not in str(caught.value)
    rec.flush(tmp_path / "staging")
    assert "bad id" not in "".join(path.read_text() for path in (tmp_path / "staging").iterdir())


def test_request_identity_accepts_the_128_character_boundary_and_rejects_reuse():
    rec = EventRecorder("run-1", "server-1", enabled=True, clock_ns=lambda: 1)
    request_id = "a" + "x" * 127

    assert rec.register_attempt([request_id], "resp-1") == "attempt-1"
    with pytest.raises(InvalidRequestIdentity, match="duplicate_request_id"):
        rec.register_attempt([request_id], "resp-2")


def test_uid_reuse_is_allowed_in_a_new_epoch():
    rec = EventRecorder("run-1", "server-1", enabled=True, clock_ns=lambda: 1)
    first = rec.register_attempt(["request-1"], None)
    second = rec.register_attempt(["request-2"], None)
    epoch_one = rec.new_epoch()

    rec.bind_engine(first, epoch_one, 7)
    rec.bind_engine(second, rec.new_epoch(), 7)


def test_duplicate_server_registration_is_atomic_and_requests_controlled_stop():
    rec = EventRecorder("run-1", "server-1", enabled=True, clock_ns=lambda: 1, capacity=4)
    assert rec.register_attempt(["request-1"], "response-1") == "attempt-1"

    with pytest.raises(ValueError, match="server_request_id"):
        rec.register_attempt(["request-2"], "response-1")

    assert rec.health()["attempt_count"] == 1
    assert rec.health()["join_count"] == 1
    assert rec.health()["recorder_error_count"] == 1
    assert rec.health()["stop_requested"] is True
    with pytest.raises(RuntimeError, match="stop requested"):
        rec.register_attempt(["request-3"], "response-3")


@pytest.mark.parametrize("failure", ["unknown_attempt", "duplicate_engine", "duplicate_server"])
def test_enabled_binding_failures_are_accounted_and_request_controlled_stop(failure):
    rec = EventRecorder("run-1", "server-1", enabled=True, clock_ns=lambda: 1)
    first = rec.register_attempt(["request-1"], None)
    second = rec.register_attempt(["request-2"], None)
    epoch = rec.new_epoch()

    if failure == "unknown_attempt":
        action = lambda: rec.bind_engine("attempt-missing", epoch, 1)
    elif failure == "duplicate_engine":
        rec.bind_engine(first, epoch, 1)
        action = lambda: rec.bind_engine(second, epoch, 1)
    else:
        rec.bind_server(first, "response-1")
        action = lambda: rec.bind_server(second, "response-1")

    with pytest.raises(ValueError):
        action()

    assert rec.health()["recorder_error_count"] == 1
    assert rec.health()["stop_requested"] is True


def test_payload_is_recursively_immutable_and_snapshotted_at_record_time():
    rec = EventRecorder("run-1", "server-1", enabled=True, clock_ns=lambda: 1)
    payload = {"active_uids": [1, 2], "waiting_uids": [3], "newly_admitted_uids": [2], "C_adm": 2, "Q_adm": 1}

    assert rec.record(
        "ADMISSION_SNAPSHOT",
        producer_id="engine",
        epoch=1,
        engine_step_id=1,
        admission_decision_id=1,
        payload=payload,
    )
    payload["active_uids"].append(99)
    event = rec.snapshot()[0]

    assert event.payload["active_uids"] == (1, 2)
    with pytest.raises(TypeError):
        event.payload["Q_adm"] = 2


@pytest.mark.parametrize(
    "payload",
    [
        {"C_adm": True, "Q_adm": 0},
        {"C_adm": 1, "Q_adm": 0, "generated_text": "never log this"},
        {"C_adm": 1, "Q_adm": 0, "headers": {"X-Paper1-Request-ID": "secret"}},
        {"C_adm": 1, "Q_adm": 0, "unknown": "field"},
    ],
)
def test_invalid_or_sensitive_payload_fields_are_rejected(payload):
    rec = EventRecorder("run-1", "server-1", enabled=True, clock_ns=lambda: 1)

    with pytest.raises((TypeError, ValueError)):
        rec.record("FIRST_ADMITTED", producer_id="engine", payload=payload)


@pytest.mark.parametrize(
    "identity_fields",
    [
        {"attempt_id": {"headers": ["secret"]}},
        {"server_request_id": "contains a space"},
    ],
)
def test_event_identity_fields_are_bounded_safe_strings(identity_fields):
    rec = EventRecorder("run-1", "server-1", enabled=True, clock_ns=lambda: 1)

    with pytest.raises((TypeError, ValueError)):
        rec.record("FRONTEND_SUBMITTED", producer_id="http", **identity_fields)

    assert rec.snapshot() == ()
    assert rec.health()["stop_requested"] is True


@pytest.mark.parametrize("timestamp", [-1, math.inf, math.nan, True])
def test_negative_nonfinite_or_boolean_timestamps_are_rejected(timestamp):
    rec = EventRecorder("run-1", "server-1", enabled=True, clock_ns=lambda: timestamp)

    with pytest.raises((TypeError, ValueError)):
        rec.record("FRONTEND_SUBMITTED", producer_id="http", attempt_id="attempt-1")


def test_disabled_recorder_is_inert_across_its_public_mutators(tmp_path):
    rec = EventRecorder("run-1", "server-1", enabled=False, clock_ns=lambda: 1)

    assert not rec.record("FRONTEND_SUBMITTED", producer_id="http", attempt_id="attempt-1")
    assert rec.register_attempt(["request-1"], "response-1") == ""
    rec.bind_server("attempt-1", "response-1")
    rec.bind_engine("attempt-1", 1, 1)
    assert rec.new_epoch() == 0
    assert rec.begin_step(1) == 0
    assert rec.next_admission_decision(1) == 0
    rec.flush(tmp_path / "disabled-staging")

    assert rec.snapshot() == ()
    assert rec.health()["event_count"] == 0
    assert rec.health()["join_count"] == 0
    assert rec.health()["attempt_count"] == 0
    assert rec.health()["epoch_count"] == 0
    assert not (tmp_path / "disabled-staging").exists()


def test_flush_creates_exclusive_artifacts_and_retains_a_failure_state(tmp_path):
    rec = EventRecorder("run-1", "server-1", enabled=True, clock_ns=lambda: 1)
    attempt_id = rec.register_attempt(["request-1"], "resp-1")
    assert rec.record("FRONTEND_SUBMITTED", producer_id="http", attempt_id=attempt_id)

    staging_dir = tmp_path / "staging"
    rec.flush(staging_dir)
    assert [path.name for path in sorted(staging_dir.iterdir())] == [
        "events.jsonl",
        "joins.json",
        "recorder-health.json",
    ]
    assert json.loads((staging_dir / "joins.json").read_text())[0]["harness_request_id"] == "request-1"

    with pytest.raises(FileExistsError):
        rec.flush(staging_dir)
    assert rec.health()["recorder_error_count"] == 1
    assert rec.health()["flush_error"] == "staging_destination_exists"
    assert rec.health()["stop_requested"] is True


def test_flush_failure_seals_every_mutator_without_reporting_success(monkeypatch, tmp_path):
    rec = EventRecorder("run-1", "server-1", enabled=True, clock_ns=lambda: 1)
    attempt_id = rec.register_attempt(["request-1"], None)
    assert rec.new_epoch() == 1

    def fail_write(*_args):
        raise OSError("disk failure")

    monkeypatch.setattr(runtime, "_write_exclusive", fail_write)
    with pytest.raises(OSError, match="disk failure"):
        rec.flush(tmp_path / "staging")

    assert rec.health()["sealed"] is True
    assert rec.health()["flushed"] is False
    assert rec.health()["flush_failed"] is True
    assert rec.health()["stop_requested"] is True
    assert not rec.record("FRONTEND_SUBMITTED", producer_id="http", attempt_id=attempt_id)
    with pytest.raises(RuntimeError, match="sealed"):
        rec.register_attempt(["request-2"], None)
    with pytest.raises(RuntimeError, match="sealed"):
        rec.bind_engine(attempt_id, 1, 1)
    with pytest.raises(RuntimeError, match="sealed"):
        rec.new_epoch()


def test_clock_failure_requests_controlled_stop_and_is_retained_in_health():
    def broken_clock():
        raise RuntimeError("clock unavailable")

    rec = EventRecorder("run-1", "server-1", enabled=True, clock_ns=broken_clock)

    with pytest.raises(RuntimeError, match="clock unavailable"):
        rec.record("FRONTEND_SUBMITTED", producer_id="http", attempt_id="attempt-1")

    assert rec.health()["recorder_error_count"] == 1
    assert rec.health()["stop_requested"] is True


def test_flush_rejects_symlinked_ancestors_without_writing_outside_staging(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    linked_parent = root / "linked-parent"
    linked_parent.symlink_to(outside, target_is_directory=True)
    rec = EventRecorder("run-1", "server-1", enabled=True, clock_ns=lambda: 1)

    with pytest.raises(OSError):
        rec.flush(linked_parent / "staging")

    assert not (outside / "staging").exists()
    assert rec.health()["flush_failed"] is True
    assert rec.health()["stop_requested"] is True


def test_flush_detects_parent_replacement_after_staging_open(monkeypatch, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    staging = root / "staging"
    parked = root / "parked"
    rec = EventRecorder("run-1", "server-1", enabled=True, clock_ns=lambda: 1)
    original_write = runtime._write_exclusive
    calls = 0

    def replace_parent(*args):
        nonlocal calls
        if calls == 0:
            os.rename(staging, parked)
            staging.symlink_to(outside, target_is_directory=True)
        calls += 1
        original_write(*args)

    monkeypatch.setattr(runtime, "_write_exclusive", replace_parent)
    with pytest.raises(OSError, match="changed"):
        rec.flush(staging)

    assert not any(outside.iterdir())
    assert rec.health()["flush_failed"] is True


def test_engine_event_rejects_unknown_fields_and_is_frozen():
    with pytest.raises(TypeError):
        EngineEvent(unknown="field")
