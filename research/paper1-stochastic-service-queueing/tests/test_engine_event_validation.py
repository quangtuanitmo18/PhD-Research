"""Mutation tests target independent evidence gates, not producer validation."""

import importlib
import importlib.util
from collections import defaultdict
from dataclasses import replace

import pytest

from tests.engine_event_fixtures import complete_fixture, partial_fixture, refresh_counts


def validate(fixture):
    assert importlib.util.find_spec("paper1.engine_event_validation"), "validator not implemented"
    return importlib.import_module("paper1.engine_event_validation").validate_engine_events(
        **fixture
    )


def test_frozen_historical_accounting_and_statuses_are_not_overhead_statuses():
    fixture = complete_fixture()
    execution = fixture["execution"]
    assert tuple(len(execution[key]) for key in (
        "planned_request_ids", "setup_request_ids", "smoke_request_ids")) == (28, 4, 24)
    assert validate(fixture).status == "ENGINE_EVENT_SMOKE_VERIFIED"
    assert validate(partial_fixture()).status == "STOPPED_PARTIAL"
    execution["planned_request_ids"] = execution["planned_request_ids"][:16]
    execution["smoke_request_ids"] = execution["smoke_request_ids"][:12]
    assert validate(fixture).status == "INVALID_EVIDENCE"


def change(fixture, kind, *, uid=None, **changes):
    index = next(
        i
        for i, e in enumerate(fixture["events"])
        if e.kind == kind and (uid is None or e.engine_uid == uid)
    )
    fixture["events"][index] = replace(fixture["events"][index], **changes)


def test_complete_trace_derives_exact_integer_endpoints_and_separate_capabilities():
    report = validate(complete_fixture())
    assert report.status == "ENGINE_EVENT_SMOKE_VERIFIED", report.reasons
    a = next(m for m in report.metrics if m["request_id"] == "request-16")
    b = next(m for m in report.metrics if m["request_id"] == "request-17")
    assert (a["W_engine_ms"], a["S_res_ms"], a["T_engine_ms"]) == (1, 6, 7)
    assert (b["W_engine_ms"], b["S_res_ms"], b["T_engine_ms"]) == (1, 4, 5)
    assert report.capabilities["observed_overlap"] is True
    assert report.capabilities["queued_while_active"] is True
    assert report.capabilities["telemetry_overhead"] == "NOT_ASSESSED"
    assert report.capabilities["observed_error_outcomes"] == ()


def test_reversed_admission_is_not_clamped():
    f = complete_fixture()
    change(f, "FIRST_ADMITTED", timestamp_ns=0)
    report = validate(f)
    assert report.status == "INVALID_EVIDENCE"
    assert "INVALID_TIMING" in report.reasons


@pytest.mark.parametrize(
    "kind",
    ["FIRST_TOKEN_READY", "GENERATION_FINISHED", "FRONTEND_SUBMITTED", "HTTP_STREAM_FINISHED"],
)
def test_missing_success_endpoint_is_invalid(kind):
    f = complete_fixture()
    f["events"].remove(next(e for e in f["events"] if e.kind == kind))
    refresh_counts(f)
    assert validate(f).status == "INVALID_EVIDENCE"


@pytest.mark.parametrize(
    "field", ["harness_request_id", "server_request_id", "engine_uid", "attempt_id"]
)
def test_duplicate_identity_is_invalid(field):
    f = complete_fixture()
    f["joins"][1][field] = f["joins"][0][field]
    assert validate(f).status == "INVALID_EVIDENCE"


@pytest.mark.parametrize(
    "field,value",
    [
        ("epoch", 7),
        ("engine_step_id", None),
        ("server_instance_id", "different-clock"),
        ("server_request_id", "unknown"),
    ],
)
def test_engine_identity_and_step_mutations(field, value):
    f = complete_fixture()
    change(f, "GENERATION_FINISHED", **{field: value})
    assert validate(f).status == "INVALID_EVIDENCE"


@pytest.mark.parametrize(
    "field,value",
    [
        ("event_semantics_version", "future"),
        ("event_schema_version", "future"),
        ("instrumentation_version", "future"),
        ("logger_buffer_capacity_events", 8191),
        ("logger_buffer_mode", "background"),
        ("supported_path", "preemption"),
        ("mlx_version", "unknown"),
    ],
)
def test_manifest_incompatibility_cannot_qualify(field, value):
    f = complete_fixture()
    f["manifest"][field] = value
    assert validate(f).status == "INVALID_EVIDENCE"


def test_hash_mismatch_and_missing_clock_resolution_are_invalid():
    for field in ("source_provenance", "clock_domain"):
        f = complete_fixture()
        if field == "source_provenance":
            f["manifest"][field]["patch_sha256"] = "d" * 64
        else:
            del f["manifest"][field]["resolution_ns"]
        assert validate(f).status == "INVALID_EVIDENCE"


@pytest.mark.parametrize(
    "payload",
    [
        {
            "C_adm": 2,
            "Q_adm": 0,
            "active_uids": [0],
            "waiting_uids": [],
            "newly_admitted_uids": [0],
        },
        {
            "C_adm": 1,
            "Q_adm": 1,
            "active_uids": [0],
            "waiting_uids": [],
            "newly_admitted_uids": [0],
        },
        {
            "C_adm": 2,
            "Q_adm": 0,
            "active_uids": [0, 999],
            "waiting_uids": [],
            "newly_admitted_uids": [0],
        },
    ],
)
def test_state_counts_and_membership_are_independent(payload):
    f = complete_fixture()
    change(f, "ADMISSION_SNAPSHOT", payload=payload)
    assert validate(f).status == "INVALID_EVIDENCE"


def test_ended_uid_cannot_remain_in_later_snapshot():
    f = complete_fixture()
    index = next(
        i
        for i, e in enumerate(f["events"])
        if e.kind == "ADMISSION_SNAPSHOT" and e.admission_decision_id == 2
    )
    f["events"][index] = replace(
        f["events"][index],
        payload={
            "C_adm": 2,
            "Q_adm": 0,
            "active_uids": [0, 1],
            "waiting_uids": [],
            "newly_admitted_uids": [1],
        },
    )
    assert validate(f).status == "INVALID_EVIDENCE"


def test_simultaneous_admissions_must_share_snapshot_counts():
    f = complete_fixture()
    change(f, "FIRST_ADMITTED", uid=17, payload={"C_adm": 3, "Q_adm": 0})
    assert validate(f).status == "INVALID_EVIDENCE"


def test_untrusted_event_negative_count_is_revalidated():
    f = complete_fixture()
    event = next(e for e in f["events"] if e.kind == "FIRST_ADMITTED")
    # Simulate deserialization bypassing producer-side constructor validation.
    object.__setattr__(event, "payload", {"C_adm": -1, "Q_adm": 0})
    assert validate(f).status == "INVALID_EVIDENCE"


@pytest.mark.parametrize(
    "field,value",
    [
        ("overflow_count", 1),
        ("flush_failed", True),
        ("recorder_error_count", 1),
        ("event_count", 1),
    ],
)
def test_recorder_integrity_overrides_stop_and_failure(field, value):
    f = partial_fixture()
    f["execution"]["recorder_health"][field] = value
    assert validate(f).status == "INVALID_EVIDENCE"


def test_partial_consistent_is_stopped_not_complete():
    report = validate(partial_fixture())
    assert report.status == "STOPPED_PARTIAL", report.reasons
    assert len(report.metrics) == 4


@pytest.mark.parametrize(
    "field",
    ["planned_request_ids", "terminal_request_ids", "setup_request_ids", "smoke_request_ids"],
)
def test_full_plan_and_counts_are_mandatory(field):
    f = complete_fixture()
    del f["execution"][field]
    assert validate(f).status == "INVALID_EVIDENCE"


def test_full_counts_cannot_hide_unjoined_plan_request():
    f = complete_fixture()
    f["execution"]["planned_request_ids"][-1] = "unjoined"
    assert validate(f).status == "INVALID_EVIDENCE"


def test_hard_crash_missing_tail_retains_partial_without_fabricated_durations():
    f = partial_fixture(1)
    f["events"] = [
        e
        for e in f["events"]
        if e.kind
        in {"FRONTEND_SUBMITTED", "ENGINE_ENQUEUED", "FIRST_ADMITTED", "ADMISSION_SNAPSHOT"}
    ]
    f["client_rows"][0]["status"] = "INCOMPLETE"
    f["execution"].update(hard_crash=True, terminal_request_ids=[], stop_reasons=[])
    f["execution"]["recorder_health"]["flushed"] = False
    refresh_counts(f)
    r = validate(f)
    assert r.status == "STOPPED_PARTIAL", r.reasons
    assert r.metrics[0]["S_res_ms"] is None
    assert r.capabilities["completed_request_engine_time"] is False


def test_engine_finish_with_http_failure_preserves_engine_not_client_success():
    f = complete_fixture()
    index = next(
        i
        for i, e in enumerate(f["events"])
        if e.kind == "HTTP_STREAM_FINISHED" and e.attempt_id == "attempt-27"
    )
    f["events"][index] = replace(
        f["events"][index],
        kind="REQUEST_TERMINATED",
        payload={"outcome": "disconnect", "reason_code": "write_failed"},
    )
    f["client_rows"][-1]["status"] = "HTTP_ERROR"
    r = validate(f)
    assert r.status == "FAILED_SMOKE", r.reasons
    assert r.metrics[-1]["S_res_ms"] == 2
    assert r.metrics[-1]["client_success"] is False


@pytest.mark.parametrize("after_admission", [False, True])
def test_cancellation_never_invents_successful_residence(after_admission):
    f = partial_fixture(1)
    keep = {"FRONTEND_SUBMITTED", "ENGINE_ENQUEUED"}
    if after_admission:
        keep |= {"FIRST_ADMITTED", "ADMISSION_SNAPSHOT"}
    original = next(e for e in f["events"] if e.kind == "GENERATION_FINISHED")
    f["events"] = [e for e in f["events"] if e.kind in keep]
    f["events"].append(
        replace(
            original,
            kind="REQUEST_TERMINATED",
            payload={"outcome": "cancelled", "reason_code": "cancelled"},
        )
    )
    f["client_rows"][0]["status"] = "CANCELLED"
    refresh_counts(f)
    r = validate(f)
    assert r.status == "STOPPED_PARTIAL", r.reasons
    assert r.metrics[0]["S_res_ms"] is None
    assert r.metrics[0]["cancelled_exposure_ms"] == (6 if after_admission else None)


def test_positive_wait_without_active_witness_is_inconclusive():
    f = complete_fixture()
    # Shift each BURST request to its own drained interval, preserving positive W.
    serial = partial_fixture(16)
    for uid in range(16, 28):
        template = partial_fixture(1)
        for event in template["events"]:
            payload = dict(event.payload)
            if event.kind == "ADMISSION_SNAPSHOT":
                payload.update(active_uids=[uid], newly_admitted_uids=[uid])
            serial["events"].append(
                replace(
                    event,
                    timestamp_ns=event.timestamp_ns + uid * 20_000_000,
                    producer_id=event.producer_id.replace("http-0", f"http-{uid}"),
                    producer_seq=event.producer_seq
                    + (uid * 10 if event.producer_id == "engine-0" else 0),
                    attempt_id=f"attempt-{uid}" if event.attempt_id else None,
                    server_request_id=f"response-{uid}" if event.server_request_id else None,
                    engine_uid=uid if event.engine_uid is not None else None,
                    engine_step_id=event.engine_step_id + uid * 200
                    if event.engine_step_id is not None
                    else None,
                    admission_decision_id=uid + 1 if event.admission_decision_id else None,
                    payload=payload,
                )
            )
    f["events"] = serial["events"]
    refresh_counts(f)
    r = validate(f)
    assert r.status == "INCONCLUSIVE_COVERAGE", r.reasons
    assert r.capabilities["queued_while_active"] is False


def test_sparse_steps_many_to_many_and_reordered_storage_are_valid():
    f = complete_fixture()
    f["events"].reverse()
    f["joins"].reverse()
    assert validate(f).status == "ENGINE_EVENT_SMOKE_VERIFIED"


def test_producer_reported_metrics_are_not_authority():
    f = complete_fixture()
    f["client_rows"][0].update(W_engine_ms=-99, S_res_ms=-99, valid=True)
    assert validate(f).metrics[0]["W_engine_ms"] == 1


def test_logger_off_metadata_is_not_engine_evidence():
    f = complete_fixture()
    f["manifest"]["logger_enabled"] = False
    f["events"], f["joins"], f["client_rows"] = [], [], []
    f["execution"] = {}
    r = validate(f)
    assert r.status == "INCONCLUSIVE_COVERAGE"
    assert r.capabilities["identity_joins"] is False


def test_pinned_path_rejects_unevidenced_filtered_token_count():
    f = complete_fixture()
    f["client_rows"][0]["filtered_control_tokens"] = 1
    assert validate(f).status == "INVALID_EVIDENCE"


def test_uid_reuse_in_another_epoch_is_not_duplicate_identity():
    f = complete_fixture()
    f["joins"][1].update(epoch=1, engine_uid=0)
    for i, event in enumerate(f["events"]):
        if 20_000_000 <= event.timestamp_ns < 40_000_000 and event.epoch is not None:
            payload = dict(event.payload)
            if event.kind == "ADMISSION_SNAPSHOT":
                payload.update(active_uids=[0], newly_admitted_uids=[0])
            f["events"][i] = replace(
                event,
                epoch=1,
                engine_uid=0 if event.engine_uid is not None else None,
                payload=payload,
            )
    assert validate(f).status == "ENGINE_EVENT_SMOKE_VERIFIED"


def test_rejection_before_enqueue_can_lack_all_downstream_ids():
    f = partial_fixture(1)
    terminal = next(e for e in f["events"] if e.kind == "HTTP_STREAM_FINISHED")
    f["events"] = [
        replace(
            terminal,
            kind="REQUEST_TERMINATED",
            server_request_id=None,
            payload={"outcome": "rejected", "reason_code": "invalid_id"},
        )
    ]
    f["joins"][0].update(
        harness_request_id=None,
        server_request_id=None,
        epoch=None,
        engine_uid=None,
        rejection_reason="invalid_id",
    )
    f["client_rows"][0].update(status="REJECTED", server_request_id=None, attempt_id="attempt-0")
    refresh_counts(f)
    r = validate(f)
    assert r.status == "STOPPED_PARTIAL", r.reasons
    assert r.capabilities["identity_joins"] is True
    assert r.metrics[0]["W_engine_ms"] is None


def test_early_rejection_cannot_hide_an_unaccounted_attempt():
    f = partial_fixture(1)
    f["joins"][0].update(harness_request_id=None, rejection_reason="invalid_id")
    assert validate(f).status == "INVALID_EVIDENCE"


@pytest.mark.parametrize(
    "field,value",
    [("event_semantics_version", "future"), ("timestamp_ns", 0.5), ("producer_seq", True)],
)
def test_event_constructor_bypass_does_not_bypass_validator(field, value):
    f = complete_fixture()
    event = next(e for e in f["events"] if e.kind == "FIRST_ADMITTED")
    object.__setattr__(event, field, value)
    assert validate(f).status == "INVALID_EVIDENCE"


@pytest.mark.parametrize(
    "field,value", [("engine_step_id", 1), ("producer_seq", 1), ("admission_decision_id", 100)]
)
def test_step_sequence_and_decision_corruption_is_invalid(field, value):
    f = complete_fixture()
    change(f, "GENERATION_FINISHED", uid=1, **{field: value})
    assert validate(f).status == "INVALID_EVIDENCE"


def test_duplicate_first_admission_is_invalid():
    f = complete_fixture()
    f["events"].append(next(e for e in f["events"] if e.kind == "FIRST_ADMITTED"))
    refresh_counts(f)
    assert validate(f).status == "INVALID_EVIDENCE"


def test_one_token_control_only_completion_still_counts_in_usage():
    f = complete_fixture()
    change(
        f,
        "GENERATION_FINISHED",
        uid=0,
        timestamp_ns=3_000_000,
        engine_step_id=30,
        payload={"raw_generation_token_count": 1, "finish_reason": "stop"},
    )
    http = next(
        i
        for i, e in enumerate(f["events"])
        if e.kind == "HTTP_STREAM_FINISHED" and e.attempt_id == "attempt-0"
    )
    f["events"][http] = replace(f["events"][http], payload={"emitted_completion_tokens": 1})
    f["client_rows"][0].update(completion_tokens=1, filtered_control_tokens=0)
    r = validate(f)
    assert r.status == "ENGINE_EVENT_SMOKE_VERIFIED", r.reasons
    assert r.metrics[0]["S_res_ms"] == 1


def test_first_token_boundary_cannot_be_a_later_raw_token():
    f = complete_fixture()
    change(f, "FIRST_TOKEN_READY", payload={"raw_generation_token_count": 2})
    assert validate(f).status == "INVALID_EVIDENCE"


def test_enqueued_failed_attempt_still_needs_server_identity():
    f = partial_fixture(1)
    f["joins"][0]["server_request_id"] = None
    f["client_rows"][0].update(status="CANCELLED", server_request_id=None)
    f["events"] = [
        replace(e, server_request_id=None)
        for e in f["events"]
        if e.kind not in {"FIRST_TOKEN_READY", "GENERATION_FINISHED", "HTTP_STREAM_FINISHED"}
    ]
    e = next(e for e in f["events"] if e.kind == "FIRST_ADMITTED")
    f["events"].append(
        replace(
            e,
            kind="REQUEST_TERMINATED",
            producer_seq=100,
            timestamp_ns=9_000_000,
            engine_step_id=90,
            admission_decision_id=None,
            payload={"outcome": "cancelled", "reason_code": "cancelled"},
        )
    )
    refresh_counts(f)
    assert validate(f).status == "INVALID_EVIDENCE"


def test_unavailable_removal_timing_does_not_label_cancelled_exposure():
    f = partial_fixture(1)
    f["events"] = [
        e
        for e in f["events"]
        if e.kind not in {"FIRST_TOKEN_READY", "GENERATION_FINISHED", "HTTP_STREAM_FINISHED"}
    ]
    e = next(e for e in f["events"] if e.kind == "FIRST_ADMITTED")
    f["events"].append(
        replace(
            e,
            kind="REQUEST_TERMINATED",
            producer_seq=100,
            timestamp_ns=9_000_000,
            engine_step_id=None,
            admission_decision_id=None,
            payload={"outcome": "cancelled", "reason_code": "cancelled"},
        )
    )
    f["client_rows"][0]["status"] = "CANCELLED"
    refresh_counts(f)
    r = validate(f)
    assert r.status == "STOPPED_PARTIAL", r.reasons
    assert r.capabilities["admission_state_consistency"] is False
    assert r.metrics[0]["cancelled_exposure_ms"] is None


def test_missing_health_counts_cannot_equal_boolean_zero():
    f = complete_fixture()
    f["execution"]["recorder_health"]["join_count"] = 28.0
    assert validate(f).status == "INVALID_EVIDENCE"


def test_group_record_calls_can_have_nanosecond_skew_with_shared_step_and_state():
    f = complete_fixture()
    group = [i for i, e in enumerate(f["events"]) if e.admission_decision_id == 18]
    for offset, index in enumerate(group):
        event = f["events"][index]
        f["events"][index] = replace(event, timestamp_ns=event.timestamp_ns + offset)
    r = validate(f)
    assert r.status == "ENGINE_EVENT_SMOKE_VERIFIED", r.reasons


def test_engine_work_cannot_interleave_an_atomic_admission_group():
    f = complete_fixture()
    f["events"] = [replace(e, producer_seq=e.producer_seq * 2) for e in f["events"]]
    admission = next(e for e in f["events"]
                     if e.kind == "FIRST_ADMITTED" and e.engine_uid == 17)
    change(f, "FIRST_TOKEN_READY", uid=17, timestamp_ns=admission.timestamp_ns,
           producer_seq=admission.producer_seq + 1, engine_step_id=admission.engine_step_id)
    assert validate(f).status == "INVALID_EVIDENCE"


def test_same_decision_clock_skew_is_not_queued_while_active_evidence():
    f = complete_fixture()
    for group in range(3):
        a, origin = 16 + group * 4, 400 + group * 30
        first_decision, shared_decision = 17 + group * 2, 18 + group * 2
        f["events"] = [e for e in f["events"] if not
                       (e.kind == "ADMISSION_SNAPSHOT"
                        and e.admission_decision_id == first_decision)]
        for i, e in enumerate(f["events"]):
            if e.kind == "FIRST_ADMITTED" and a <= e.engine_uid < a + 4:
                f["events"][i] = replace(e, timestamp_ns=(origin + 5) * 1_000_000 + e.engine_uid - a,
                                          engine_step_id=(origin + 5) * 10,
                                          admission_decision_id=shared_decision,
                                          payload={"C_adm": 4, "Q_adm": 0})
            if e.kind == "ADMISSION_SNAPSHOT" and e.admission_decision_id == shared_decision:
                p = dict(e.payload)
                p["newly_admitted_uids"] = list(range(a, a + 4))
                f["events"][i] = replace(e, timestamp_ns=(origin + 5) * 1_000_000 + 4, payload=p)
        change(f, "FIRST_TOKEN_READY", uid=a, timestamp_ns=(origin + 6) * 1_000_000,
               engine_step_id=(origin + 6) * 10)
    f["events"].sort(key=lambda e: (e.timestamp_ns, e.producer_seq))
    sequences = defaultdict(int)
    for i, e in enumerate(f["events"]):
        sequences[e.producer_id] += 1
        f["events"][i] = replace(e, producer_seq=sequences[e.producer_id])
    refresh_counts(f)
    r = validate(f)
    assert r.status == "INCONCLUSIVE_COVERAGE", r.reasons
    assert r.capabilities["observed_overlap"] is True
    assert r.capabilities["queued_while_active"] is False


def test_review_skew_against_earlier_active_request_is_not_queue_coverage():
    f = complete_fixture()
    for group in range(3):
        a, origin = 16 + group * 4, 400 + group * 30
        decision = 18 + group * 2
        for i, e in enumerate(f["events"]):
            if e.kind == "ENGINE_ENQUEUED" and a < e.engine_uid < a + 4:
                f["events"][i] = replace(e, timestamp_ns=(origin + 5) * 1_000_000)
            elif e.kind == "FIRST_ADMITTED" and e.admission_decision_id == decision:
                f["events"][i] = replace(
                    e, timestamp_ns=e.timestamp_ns + e.engine_uid - a - 1)
            elif e.kind == "ADMISSION_SNAPSHOT" and e.admission_decision_id == decision:
                f["events"][i] = replace(e, timestamp_ns=e.timestamp_ns + 3)
    r = validate(f)
    assert r.status == "INCONCLUSIVE_COVERAGE", r.reasons
    assert r.capabilities["observed_overlap"] is True
    assert r.capabilities["queued_while_active"] is False
    assert r.metrics[18]["W_engine_ms"] == 0.000001  # Preserve the actual raw W.


def test_review_two_attempts_cannot_share_one_client_row():
    f = partial_fixture(1)
    terminal = next(e for e in f["events"] if e.kind == "HTTP_STREAM_FINISHED")
    f["events"] = [replace(terminal, kind="REQUEST_TERMINATED", server_request_id=None,
                           payload={"outcome": "cancelled", "reason_code": "cancelled"})]
    f["joins"][0].update(server_request_id=None, epoch=None, engine_uid=None)
    f["joins"].append({**f["joins"][0], "attempt_id": "extra-attempt",
                       "harness_request_id": None, "rejection_reason": "invalid_id"})
    f["client_rows"][0].update(status="CANCELLED", server_request_id=None,
                                attempt_id="extra-attempt")
    refresh_counts(f)
    r = validate(f)
    assert r.status == "INVALID_EVIDENCE", r.reasons
    assert r.capabilities["identity_joins"] is False
    assert "MISSING_TERMINAL_OUTCOME" in r.reasons  # The extra attempt is not ignored.


def test_review_conflicting_explicit_attempt_bridge_is_invalid():
    f = complete_fixture()
    f["client_rows"][0]["attempt_id"] = "unmatched-attempt"
    assert validate(f).status == "INVALID_EVIDENCE"


def test_review_queued_cancellation_without_removal_timing_is_unqualified():
    f = partial_fixture(1)
    terminal = next(e for e in f["events"] if e.kind == "HTTP_STREAM_FINISHED")
    f["events"] = [e for e in f["events"]
                   if e.kind in {"FRONTEND_SUBMITTED", "ENGINE_ENQUEUED"}]
    f["events"].append(replace(terminal, kind="REQUEST_TERMINATED",
                                payload={"outcome": "cancelled", "reason_code": "cancelled"}))
    f["client_rows"][0]["status"] = "CANCELLED"
    refresh_counts(f)
    r = validate(f)
    assert r.status == "STOPPED_PARTIAL", r.reasons
    assert r.capabilities["admission_state_consistency"] is False
    assert "REMOVAL_TIMING_UNAVAILABLE" in r.capabilities["capability_reasons"]["state"]


def test_review_equal_time_http_before_frontend_producer_order_is_invalid():
    f = partial_fixture(1)
    for i, e in enumerate(f["events"]):
        f["events"][i] = replace(e, timestamp_ns=10_000_000)
        if e.kind == "FRONTEND_SUBMITTED":
            f["events"][i] = replace(f["events"][i], producer_seq=2)
        elif e.kind == "HTTP_STREAM_FINISHED":
            f["events"][i] = replace(f["events"][i], producer_seq=1)
    r = validate(f)
    assert r.status == "INVALID_EVIDENCE", r.reasons
    assert "INVALID_TIMING" in r.reasons


def test_review_equal_time_termination_before_frontend_is_invalid():
    f = partial_fixture(1)
    frontend = next(e for e in f["events"] if e.kind == "FRONTEND_SUBMITTED")
    f["events"] = [replace(frontend, producer_seq=2),
                   replace(frontend, kind="REQUEST_TERMINATED", producer_seq=1,
                           payload={"outcome": "cancelled", "reason_code": "cancelled"})]
    f["client_rows"][0]["status"] = "CANCELLED"
    refresh_counts(f)
    assert validate(f).status == "INVALID_EVIDENCE"


@pytest.mark.parametrize("reason", ["cancelled", "error", "rejected", "unknown"])
def test_review_unsuccessful_finish_reason_cannot_be_generation_success(reason):
    f = complete_fixture()
    change(f, "GENERATION_FINISHED", payload={"raw_generation_token_count": 8,
                                              "finish_reason": reason})
    r = validate(f)
    assert r.status == "INVALID_EVIDENCE", r.reasons
    assert "INVALID_LIFECYCLE" in r.reasons
    assert r.metrics[0]["S_res_ms"] is None
    assert r.metrics[0]["engine_completed"] is False


def test_review_client_cancellation_can_precede_later_server_engine_error():
    f = partial_fixture(1)
    terminal = next(e for e in f["events"] if e.kind == "HTTP_STREAM_FINISHED")
    f["events"] = [replace(terminal, kind="REQUEST_TERMINATED",
                           payload={"outcome": "engine_error", "reason_code": "engine_error"})]
    f["client_rows"][0]["status"] = "CANCELLED"
    refresh_counts(f)
    r = validate(f)
    assert r.status == "STOPPED_PARTIAL", r.reasons
    assert r.capabilities["observed_error_outcomes"] == ("engine_error",)


def test_review_successful_cap_finish_then_later_cancellation_stays_distinct():
    f = complete_fixture()
    change(f, "GENERATION_FINISHED", uid=27,
           payload={"raw_generation_token_count": 32, "finish_reason": "length"})
    i = next(i for i, e in enumerate(f["events"])
             if e.kind == "HTTP_STREAM_FINISHED" and e.attempt_id == "attempt-27")
    f["events"][i] = replace(f["events"][i], kind="REQUEST_TERMINATED",
                              payload={"outcome": "cancelled", "reason_code": "cancelled"})
    f["client_rows"][-1]["status"] = "CANCELLED"
    r = validate(f)
    assert r.status == "FAILED_SMOKE", r.reasons
    assert r.metrics[-1]["engine_completed"] is True
    assert r.metrics[-1]["client_success"] is False


def test_review_equal_time_cross_producer_sequences_are_not_compared():
    f = partial_fixture(1)
    for i, e in enumerate(f["events"]):
        f["events"][i] = replace(e, timestamp_ns=10_000_000)
    assert validate(f).status == "STOPPED_PARTIAL"
