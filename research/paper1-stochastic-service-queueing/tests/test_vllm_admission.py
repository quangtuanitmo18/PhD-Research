"""Tests for vLLM 0.25.0 admission telemetry, trace validation, and patch integrity."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from paper1.vllm_admission import (
    PINNED_VLLM_COMMIT,
    PINNED_VLLM_MANIFEST_SHA256,
    AdmissionConfig,
    AdmissionEvent,
    GenerationMode,
    RequestRow,
    RequestStatus,
    VllmAdmissionCollector,
    join_state,
    load_patched_vllm_scheduler_harness,
    prepare_vllm_abc_sources,
    validate_admission_trace,
    verify_vllm_patch_applies,
)


def config_fixture(**overrides: object) -> AdmissionConfig:
    base = AdmissionConfig(
        clock_domain_id="mono-node-01",
        max_num_seqs=16,
        require_log_stats=True,
        parity_tolerance_ms=1e-3,
        upstream_tree_sha256=PINNED_VLLM_MANIFEST_SHA256,
        patched_b_tree_sha256="b" * 64,
        patched_c_tree_sha256="b" * 64,
    )
    return replace(base, **overrides)


def request_fixture(*request_ids: str) -> tuple[RequestRow, ...]:
    rows: list[RequestRow] = []
    for index, req_id in enumerate(request_ids):
        base_ns = 1_000_000_000 + index * 10_000_000
        rows.append(
            RequestRow(
                request_id=req_id,
                response_id=f"chatcmpl-{req_id}",
                engine_request_id=f"chatcmpl-{req_id}-engine-{index}",
                generation_mode=GenerationMode.FIXED_LENGTH,
                output_tokens_max=32,
                output_tokens_actual=32,
                request_status=RequestStatus.COMPLETED,
                finish_reason="length",
                api_queue_ms=10.0 if req_id in {"a", "b"} else 60.0,
                api_ttft_after_schedule_ms=15.0,
                api_decode_ms=25.0,
                frontend_e2e_wall_ms=999.0,
                aggregate_running_gauge=99,
                aggregate_waiting_gauge=99,
                client_send_ns=base_ns,
            )
        )
    return tuple(rows)


def decision_fixture(
    *,
    queued: tuple[str, ...],
    admitted: tuple[str, ...],
    clock_domain_id: str = "mono-node-01",
) -> tuple[AdmissionEvent, ...]:
    """Emit QUEUED, one schedule decision with post-state, FIRST_SCHEDULED, and terminal events."""
    engine_ids = {
        req_id: f"chatcmpl-{req_id}-engine-{idx}" for idx, req_id in enumerate(queued)
    }
    ext_ids = {req_id: f"chatcmpl-{req_id}" for req_id in queued}
    events: list[AdmissionEvent] = []

    # 1. QUEUED events at t = 1_000_000_000 ns
    queued_ns = 1_000_000_000
    for idx, req_id in enumerate(queued):
        events.append(
            AdmissionEvent(
                request_id=req_id,
                engine_request_id=engine_ids[req_id],
                event_kind="QUEUED",
                decision_id=None,
                monotonic_ns=queued_ns,
                clock_domain_id=clock_domain_id,
                running_ids=(),
                waiting_ids=tuple(engine_ids[r] for r in queued[: idx + 1]),
                preempted_ids=(),
                terminal_reason=None,
                external_request_id=ext_ids[req_id],
                native_queued_ns=queued_ns,
                log_stats_enabled=True,
            )
        )

    # 2. First joint schedule decision at native scheduled_ns = 1_010_000_000 ns (+10ms)
    sched_1_ns = 1_010_000_000
    post_decision_1_ns = 1_010_050_000
    running_1 = tuple(engine_ids[r] for r in admitted)
    remaining = tuple(r for r in queued if r not in admitted)
    waiting_1 = tuple(engine_ids[r] for r in remaining)

    for req_id in admitted:
        events.append(
            AdmissionEvent(
                request_id=req_id,
                engine_request_id=engine_ids[req_id],
                event_kind="FIRST_SCHEDULED",
                decision_id="dec-0001",
                monotonic_ns=post_decision_1_ns,
                clock_domain_id=clock_domain_id,
                running_ids=running_1,
                waiting_ids=waiting_1,
                preempted_ids=(),
                terminal_reason=None,
                external_request_id=ext_ids[req_id],
                native_scheduled_ns=sched_1_ns,
                log_stats_enabled=True,
            )
        )

    # 3. Terminal completion for initially admitted requests at +40ms after sched_1 (S = 40ms, T = 50ms)
    finish_1_ns = 1_050_000_000
    for req_id in admitted:
        events.append(
            AdmissionEvent(
                request_id=req_id,
                engine_request_id=engine_ids[req_id],
                event_kind="COMPLETED",
                decision_id="dec-0001",
                monotonic_ns=finish_1_ns,
                clock_domain_id=clock_domain_id,
                running_ids=(),
                waiting_ids=waiting_1,
                preempted_ids=(),
                terminal_reason="length",
                external_request_id=ext_ids[req_id],
                native_output_envelope_ns=finish_1_ns,
                pre_finish_status="RUNNING",
                log_stats_enabled=True,
            )
        )

    # 4. Remaining queued requests admitted in decision 2 at t = 1_060_000_000 ns (W = 60ms) and completed at 1_100_000_000 ns (S = 40ms)
    if remaining:
        sched_2_ns = 1_060_000_000
        post_decision_2_ns = 1_060_040_000
        finish_2_ns = 1_100_000_000
        running_2 = tuple(engine_ids[r] for r in remaining)
        for req_id in remaining:
            events.append(
                AdmissionEvent(
                    request_id=req_id,
                    engine_request_id=engine_ids[req_id],
                    event_kind="FIRST_SCHEDULED",
                    decision_id="dec-0002",
                    monotonic_ns=post_decision_2_ns,
                    clock_domain_id=clock_domain_id,
                    running_ids=running_2,
                    waiting_ids=(),
                    preempted_ids=(),
                    terminal_reason=None,
                    external_request_id=ext_ids[req_id],
                    native_scheduled_ns=sched_2_ns,
                    log_stats_enabled=True,
                )
            )
        for req_id in remaining:
            events.append(
                AdmissionEvent(
                    request_id=req_id,
                    engine_request_id=engine_ids[req_id],
                    event_kind="COMPLETED",
                    decision_id="dec-0002",
                    monotonic_ns=finish_2_ns,
                    clock_domain_id=clock_domain_id,
                    running_ids=(),
                    waiting_ids=(),
                    preempted_ids=(),
                    terminal_reason="length",
                    external_request_id=ext_ids[req_id],
                    native_output_envelope_ns=finish_2_ns,
                    pre_finish_status="RUNNING",
                    log_stats_enabled=True,
                )
            )

    return tuple(events)


def test_joint_admission_uses_same_post_decision_state() -> None:
    events = decision_fixture(queued=("a", "b", "c"), admitted=("a", "b"))
    report = validate_admission_trace(
        events, request_fixture("a", "b", "c"), config_fixture()
    )
    assert report.valid is True
    assert report.first_admission["a"].C_adm == 2
    assert report.first_admission["b"].C_adm == 2
    assert report.first_admission["a"].Q_adm == 1
    assert report.first_admission["b"].Q_adm == 1
    assert report.first_admission["c"].C_adm == 1
    assert report.first_admission["c"].Q_adm == 0


def test_single_field_mutation_wrong_engine_id_rejected() -> None:
    events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    # Mutate exactly one field on one event: wrong engine_request_id on "a" completion
    for idx, ev in enumerate(events):
        if ev.request_id == "a" and ev.event_kind == "COMPLETED":
            events[idx] = replace(ev, engine_request_id="chatcmpl-a-wrong-suffix")
            break
    report = validate_admission_trace(
        tuple(events), request_fixture("a", "b", "c"), config_fixture()
    )
    assert report.valid is False
    assert "IDENTITY_MISMATCH" in report.errors


def test_single_field_mutation_duplicate_first_admission_rejected() -> None:
    events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    # Mutate one event: change "a"'s COMPLETED event_kind to a second FIRST_SCHEDULED
    for idx, ev in enumerate(events):
        if ev.request_id == "a" and ev.event_kind == "COMPLETED":
            events[idx] = replace(
                ev,
                event_kind="FIRST_SCHEDULED",
                running_ids=("chatcmpl-a-engine-0", "chatcmpl-b-engine-1"),
            )
            break
    report = validate_admission_trace(
        tuple(events), request_fixture("a", "b", "c"), config_fixture()
    )
    assert report.valid is False
    assert "DUPLICATE_FIRST_ADMISSION" in report.errors


def test_single_field_mutation_absent_completion_rejected() -> None:
    events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    # Mutate terminal_reason to None and event_kind to PREEMPTED on "b"'s terminal event so completion is absent
    for idx, ev in enumerate(events):
        if ev.request_id == "b" and ev.event_kind == "COMPLETED":
            events[idx] = replace(ev, event_kind="PREEMPTED", terminal_reason=None)
            break
    report = validate_admission_trace(
        tuple(events), request_fixture("a", "b", "c"), config_fixture()
    )
    assert report.valid is False
    assert "ABSENT_TERMINAL_EVENT" in report.errors


def test_single_field_mutation_clock_domain_mismatch_rejected() -> None:
    events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    events[2] = replace(events[2], clock_domain_id="foreign-clock-domain")
    report = validate_admission_trace(
        tuple(events), request_fixture("a", "b", "c"), config_fixture()
    )
    assert report.valid is False
    assert "CLOCK_DOMAIN_MISMATCH" in report.errors


def test_single_field_mutation_preemption_double_counting_rejected() -> None:
    base_events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    # Insert a preemption for "a" at 1_020_000_000 and a readmission at 1_025_000_000,
    # but mutate the readmission event_kind from "READMITTED" to "FIRST_SCHEDULED"
    preempt_ev = AdmissionEvent(
        request_id="a",
        engine_request_id="chatcmpl-a-engine-0",
        event_kind="PREEMPTED",
        decision_id="dec-0001p",
        monotonic_ns=1_020_000_000,
        clock_domain_id="mono-node-01",
        running_ids=("chatcmpl-b-engine-1",),
        waiting_ids=("chatcmpl-a-engine-0", "chatcmpl-c-engine-2"),
        preempted_ids=("chatcmpl-a-engine-0",),
        terminal_reason=None,
        external_request_id="chatcmpl-a",
        log_stats_enabled=True,
    )
    readmit_ev = AdmissionEvent(
        request_id="a",
        engine_request_id="chatcmpl-a-engine-0",
        event_kind="READMITTED",
        decision_id="dec-0001r",
        monotonic_ns=1_025_000_000,
        clock_domain_id="mono-node-01",
        running_ids=("chatcmpl-a-engine-0", "chatcmpl-b-engine-1"),
        waiting_ids=("chatcmpl-c-engine-2",),
        preempted_ids=(),
        terminal_reason=None,
        external_request_id="chatcmpl-a",
        native_scheduled_ns=1_025_000_000,
        log_stats_enabled=True,
    )
    valid_with_preemption = [*base_events[:5], preempt_ev, readmit_ev, *base_events[5:]]
    ok_report = validate_admission_trace(
        tuple(valid_with_preemption), request_fixture("a", "b", "c"), config_fixture()
    )
    assert ok_report.valid is True
    # Initial W for "a" remains 10.0 ms (1_010_000_000 - 1_000_000_000), S remains 40.0 ms (1_050_000_000 - 1_010_000_000)
    assert ok_report.lifecycle_by_request["a"].W_ms == pytest.approx(10.0)
    assert ok_report.lifecycle_by_request["a"].S_ms == pytest.approx(40.0)
    assert ok_report.lifecycle_by_request["a"].T_ms == pytest.approx(50.0)
    assert ok_report.lifecycle_by_request["a"].preemption_count == 1
    assert ok_report.lifecycle_by_request["a"].readmission_count == 1

    # Now mutate ONLY event_kind on readmit_ev to FIRST_SCHEDULED (preemption double-counting)
    double_counted = [
        *base_events[:5],
        preempt_ev,
        replace(readmit_ev, event_kind="FIRST_SCHEDULED"),
        *base_events[5:],
    ]
    bad_report = validate_admission_trace(
        tuple(double_counted), request_fixture("a", "b", "c"), config_fixture()
    )
    assert bad_report.valid is False
    assert "DUPLICATE_FIRST_ADMISSION" in bad_report.errors


def test_cancellation_before_and_after_admission_and_synthetic_abort() -> None:
    # Request "pre" cancelled while WAITING (before admission)
    # Request "post" cancelled while RUNNING (after admission), plus frontend synthetic abort output
    events = (
        AdmissionEvent(
            request_id="pre",
            engine_request_id="chatcmpl-pre-0",
            event_kind="QUEUED",
            decision_id=None,
            monotonic_ns=2_000_000_000,
            clock_domain_id="mono-node-01",
            running_ids=(),
            waiting_ids=("chatcmpl-pre-0",),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="chatcmpl-pre",
            native_queued_ns=2_000_000_000,
            log_stats_enabled=True,
        ),
        AdmissionEvent(
            request_id="pre",
            engine_request_id="chatcmpl-pre-0",
            event_kind="CANCELLED",
            decision_id=None,
            monotonic_ns=2_005_000_000,
            clock_domain_id="mono-node-01",
            running_ids=(),
            waiting_ids=(),
            preempted_ids=(),
            terminal_reason="abort",
            external_request_id="chatcmpl-pre",
            pre_finish_status="WAITING",
            log_stats_enabled=True,
        ),
        AdmissionEvent(
            request_id="post",
            engine_request_id="chatcmpl-post-1",
            event_kind="QUEUED",
            decision_id=None,
            monotonic_ns=2_010_000_000,
            clock_domain_id="mono-node-01",
            running_ids=(),
            waiting_ids=("chatcmpl-post-1",),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="chatcmpl-post",
            native_queued_ns=2_010_000_000,
            log_stats_enabled=True,
        ),
        AdmissionEvent(
            request_id="post",
            engine_request_id="chatcmpl-post-1",
            event_kind="FIRST_SCHEDULED",
            decision_id="dec-0010",
            monotonic_ns=2_020_020_000,
            clock_domain_id="mono-node-01",
            running_ids=("chatcmpl-post-1",),
            waiting_ids=(),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="chatcmpl-post",
            native_scheduled_ns=2_020_000_000,
            log_stats_enabled=True,
        ),
        AdmissionEvent(
            request_id="post",
            engine_request_id="chatcmpl-post-1",
            event_kind="CANCELLED",
            decision_id=None,
            monotonic_ns=2_035_000_000,
            clock_domain_id="mono-node-01",
            running_ids=(),
            waiting_ids=(),
            preempted_ids=(),
            terminal_reason="abort",
            external_request_id="chatcmpl-post",
            # Even if an abort envelope timestamp is present, CANCELLED must never become a completed S/T
            native_output_envelope_ns=2_035_000_000,
            pre_finish_status="RUNNING",
            log_stats_enabled=True,
        ),
    )
    rows = (
        RequestRow(
            request_id="pre",
            response_id="chatcmpl-pre",
            engine_request_id="chatcmpl-pre-0",
            generation_mode=GenerationMode.NATURAL_EOS,
            output_tokens_max=64,
            output_tokens_actual=0,
            request_status=RequestStatus.CANCELLED,
            finish_reason="abort",
            api_queue_ms=None,
            api_ttft_after_schedule_ms=None,
            api_decode_ms=None,
        ),
        RequestRow(
            request_id="post",
            response_id="chatcmpl-post",
            engine_request_id="chatcmpl-post-1",
            generation_mode=GenerationMode.NATURAL_EOS,
            output_tokens_max=64,
            output_tokens_actual=5,
            request_status=RequestStatus.CANCELLED,
            finish_reason="abort",
            api_queue_ms=10.0,
            api_ttft_after_schedule_ms=None,
            api_decode_ms=None,
        ),
    )
    report = validate_admission_trace(events, rows, config_fixture())
    assert report.valid is True
    assert "pre" not in report.first_admission
    assert report.lifecycle_by_request["pre"].cancelled_before_admission is True
    assert report.lifecycle_by_request["pre"].W_ms is None
    assert report.lifecycle_by_request["pre"].S_ms is None

    assert report.first_admission["post"].C_adm == 1
    assert report.lifecycle_by_request["post"].cancelled_before_admission is False
    assert report.lifecycle_by_request["post"].W_ms == pytest.approx(10.0)
    assert report.lifecycle_by_request["post"].S_ms is None
    assert report.lifecycle_by_request["post"].T_ms is None

    joined = {q.request_id: q for q in join_state(rows, report)}
    assert joined["pre"].C_adm is None
    assert joined["pre"].Q_adm is None
    assert joined["pre"].state_qualified is False
    assert joined["post"].C_adm == 1
    assert joined["post"].Q_adm == 0
    assert joined["post"].S_ms is None
    assert joined["post"].state_qualified is False


def test_parity_with_api_durations_and_log_stats_requirement() -> None:
    events = decision_fixture(queued=("a", "b", "c"), admitted=("a", "b"))
    rows = list(request_fixture("a", "b", "c"))
    # Mutate API decode_ms on "a" so native output-envelope S (40ms) disagrees with API (15 + 29 = 44ms)
    rows[0] = replace(rows[0], api_decode_ms=29.0)
    mismatch_report = validate_admission_trace(
        events, tuple(rows), config_fixture()
    )
    assert mismatch_report.valid is False
    assert "NATIVE_PARITY_MISMATCH" in mismatch_report.errors

    # Disabled log_stats blocks qualification even if timestamps are present
    no_stats_events = list(events)
    no_stats_events[0] = replace(no_stats_events[0], log_stats_enabled=False)
    no_stats_report = validate_admission_trace(
        tuple(no_stats_events), request_fixture("a", "b", "c"), config_fixture()
    )
    assert no_stats_report.valid is False
    assert "MISSING_LOG_STATS" in no_stats_report.errors


def test_join_state_checks_fixed_length_and_ignores_aggregate_gauge() -> None:
    events = decision_fixture(queued=("a", "b", "c"), admitted=("a", "b"))
    rows = list(request_fixture("a", "b", "c"))
    # Make "b" stop early at 19 tokens despite FIXED_LENGTH cap=32
    rows[1] = replace(rows[1], output_tokens_actual=19, finish_reason="stop")
    # Make "c" have missing engine_request_id join
    rows[2] = replace(rows[2], engine_request_id=None)

    report = validate_admission_trace(
        events, request_fixture("a", "b", "c"), config_fixture()
    )
    joined = {q.request_id: q for q in join_state(tuple(rows), report)}

    # "a" is fully qualified and uses post-decision state (C_adm=2, Q_adm=1), NOT aggregate_running_gauge=99
    assert joined["a"].C_adm == 2
    assert joined["a"].Q_adm == 1
    assert joined["a"].fixed_length_achieved is True
    assert joined["a"].state_qualified is True

    # "b" retains actual tokens (19) and finish_reason ("stop"), but fails fixed_length_achieved and state_qualified
    assert joined["b"].output_tokens_actual == 19
    assert joined["b"].finish_reason == "stop"
    assert joined["b"].fixed_length_achieved is False
    assert joined["b"].state_qualified is False

    # "c" has missing engine_request_id -> C_adm/Q_adm remain None and blocks state-dependent use
    assert joined["c"].C_adm is None
    assert joined["c"].Q_adm is None
    assert joined["c"].state_qualified is False


def test_bc_source_identity_missing_or_mismatched_blocks_overhead_gate() -> None:
    events = decision_fixture(queued=("a", "b", "c"), admitted=("a", "b"))
    rows = request_fixture("a", "b", "c")

    missing_bc = validate_admission_trace(
        events,
        rows,
        config_fixture(patched_b_tree_sha256=None, patched_c_tree_sha256="b" * 64),
    )
    assert missing_bc.valid is False
    assert "MISSING_BC_SOURCE_IDENTITY" in missing_bc.errors

    drifted_bc = validate_admission_trace(
        events,
        rows,
        config_fixture(patched_b_tree_sha256="b" * 64, patched_c_tree_sha256="c" * 64),
    )
    assert drifted_bc.valid is False
    assert "MISMATCHED_BC_SOURCE_IDENTITY" in drifted_bc.errors


def test_collector_buffer_off_mode_and_overflow_detection() -> None:
    off_collector = VllmAdmissionCollector(
        clock_domain_id="mono-node-01", enabled=False, max_events=4
    )
    off_collector.record_queued(
        request_id="a",
        external_request_id="chatcmpl-a",
        engine_request_id="chatcmpl-a-0",
        monotonic_ns=100,
        native_queued_ns=100,
        log_stats_enabled=True,
    )
    assert off_collector.drain_events() == ()
    assert off_collector.overflowed is False

    on_collector = VllmAdmissionCollector(
        clock_domain_id="mono-node-01", enabled=True, max_events=2
    )
    for idx in range(3):
        on_collector.record_queued(
            request_id=f"r{idx}",
            external_request_id=f"chatcmpl-r{idx}",
            engine_request_id=f"chatcmpl-r{idx}-0",
            monotonic_ns=100 + idx,
            native_queued_ns=100 + idx,
            log_stats_enabled=True,
        )
    assert on_collector.overflowed is True


def test_pinned_vllm_0250_patch_applies_and_prepares_identical_bc_trees(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    upstream_dir = repo_root / "inputs" / "upstream" / "vllm-0.25.0-702f4814-source"
    patch_path = repo_root / "experiments" / "patches" / "vllm-0.25.0-admission.patch"

    verification = verify_vllm_patch_applies(upstream_dir, patch_path)
    assert verification.commit == PINNED_VLLM_COMMIT
    assert verification.manifest_sha256 == PINNED_VLLM_MANIFEST_SHA256
    assert verification.patched_files == (
        "vllm/v1/core/sched/scheduler.py",
        "vllm/v1/request.py",
    )

    prep = prepare_vllm_abc_sources(
        upstream_dir=upstream_dir,
        patch_path=patch_path,
        destination=tmp_path / "abc-sources",
    )
    assert prep.a_tree_sha256 != prep.b_tree_sha256
    assert prep.b_tree_sha256 == prep.c_tree_sha256


def test_c3_collector_from_env_jsonl_flush_and_external_id_resolution_and_missing_api_metrics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    log_file = tmp_path / "admission-events.jsonl"
    monkeypatch.setenv("PAPER1_ADMISSION_ENABLED", "1")
    monkeypatch.setenv("PAPER1_ADMISSION_LOG_PATH", str(log_file))

    collector = VllmAdmissionCollector.from_env()
    assert collector.enabled is True

    # Engine receives request WITHOUT pre-registered client request_id mapping (event.request_id=None)
    collector.record_queued(
        request_id=None,
        external_request_id="chatcmpl-live-1",
        engine_request_id="chatcmpl-live-1-0",
        monotonic_ns=1_000_000_000,
        native_queued_ns=1_000_000_000,
        log_stats_enabled=True,
    )

    class _DummyReq:
        def __init__(self) -> None:
            self.request_id = "chatcmpl-live-1-0"
            self.external_req_id = "chatcmpl-live-1"
            self.client_index = 0

        def is_finished(self) -> bool:
            return True

        def get_finished_reason(self) -> str:
            return "length"

    class _DummyEnvelope:
        timestamp = 1.050

    req = _DummyReq()
    monkeypatch.setattr(
        "paper1.vllm_admission.time.monotonic_ns", lambda: 1_010_050_000
    )
    collector.record_schedule_decision(
        scheduled_new_reqs=[req],
        scheduled_resumed_reqs=[],
        running_reqs=[req],
        waiting_reqs=[],
        skipped_waiting_reqs=[],
        preempted_req_ids=(),
        scheduled_timestamp=1.010,
        log_stats_enabled=True,
    )
    monkeypatch.setattr(
        "paper1.vllm_admission.time.monotonic_ns", lambda: 1_050_050_000
    )
    collector.record_natural_completions(
        stopped_running_reqs=[req],
        stopped_preempted_reqs=[],
        engine_core_outputs={0: _DummyEnvelope()},
        running_reqs=[],
        waiting_reqs=[],
        skipped_waiting_reqs=[],
        log_stats_enabled=True,
    )
    collector.flush()
    collector.close()

    assert log_file.is_file()
    flushed_events = collector.read_jsonl_events(log_file)
    assert len(flushed_events) == 3
    assert flushed_events[0].request_id is None

    # Client record maps response_id="chatcmpl-live-1" -> request_id="req-live-1"
    client_row = RequestRow(
        request_id="req-live-1",
        response_id="chatcmpl-live-1",
        engine_request_id="chatcmpl-live-1-0",
        generation_mode=GenerationMode.FIXED_LENGTH,
        output_tokens_max=2,
        output_tokens_actual=2,
        request_status=RequestStatus.COMPLETED,
        finish_reason="length",
        api_queue_ms=10.0,
        api_ttft_after_schedule_ms=15.0,
        api_decode_ms=25.0,
        client_send_ns=999_000_000,
    )
    report = validate_admission_trace(flushed_events, (client_row,), config_fixture())
    assert report.valid is True
    joined_ok = join_state((client_row,), report)
    assert joined_ok[0].state_qualified is True

    # Missing API duration on completed request must fail validation and block state_qualified
    missing_api_row = replace(client_row, api_queue_ms=None)
    report_missing = validate_admission_trace(flushed_events, (missing_api_row,), config_fixture())
    assert report_missing.valid is False
    assert "API_DURATION_MISSING" in report_missing.errors
    joined_missing = join_state((missing_api_row,), report_missing)
    assert joined_missing[0].state_qualified is False


def test_t3_patched_vllm_scheduler_hook_writer_persists_without_manual_flush_and_disabled_mode_is_inert(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from paper1.vllm_admission import (
        EVENT_SCHEMA_VERSION,
        INSTRUMENTATION_VERSION,
        load_collector_receipt,
        load_patched_vllm_scheduler_harness,
    )

    repo_root = Path(__file__).resolve().parents[1]
    upstream_dir = repo_root / "inputs" / "upstream" / "vllm-0.25.0-702f4814-source"
    patch_path = repo_root / "experiments" / "patches" / "vllm-0.25.0-admission.patch"
    prep = prepare_vllm_abc_sources(
        upstream_dir=upstream_dir,
        patch_path=patch_path,
        destination=tmp_path / "abc-trees",
    )

    # 1. Condition B (OFF mode): patched tree, collector disabled -> zero writer thread, zero files, zero events
    off_trace = tmp_path / "condition-b-should-not-exist.jsonl"
    monkeypatch.setenv("PAPER1_ADMISSION_ENABLED", "0")
    monkeypatch.setenv("PAPER1_ADMISSION_LOG_PATH", str(off_trace))
    monkeypatch.setenv("PAPER1_CLOCK_DOMAIN_ID", "mono-node-01")

    with load_patched_vllm_scheduler_harness(prep.b_root) as harness_b:
        sched_b = harness_b.create_scheduler(max_num_seqs=2, log_stats=True)
        coll_b = sched_b._paper1_admission_collector
        assert coll_b.enabled is False
        assert coll_b.writer_alive is False
        req_b = harness_b.create_request("req-b-0", external_req_id="chatcmpl-b")
        sched_b.add_request(req_b)
        out_b = sched_b.schedule()
        model_out_b = harness_b.make_model_output(out_b, token_by_req={"req-b-0": [11, 12]})
        sched_b.update_from_output(out_b, model_out_b)
        sched_b.shutdown()
        receipt_b = coll_b.close()
        assert receipt_b.enabled is False
        assert receipt_b.flush_status == "DISABLED"
        assert receipt_b.captured_count == 0
        assert receipt_b.persisted_count == 0
        assert receipt_b.dropped_count == 0
        assert receipt_b.success is False
        assert not off_trace.exists()

    # 2. Condition C (ON mode): patched tree, writer started by Scheduler.__init__, NO manual flush(), closed by Scheduler.shutdown()
    on_trace = tmp_path / "condition-c-admission.jsonl"
    monkeypatch.setenv("PAPER1_ADMISSION_ENABLED", "1")
    monkeypatch.setenv("PAPER1_ADMISSION_LOG_PATH", str(on_trace))
    monkeypatch.setenv("PAPER1_CLOCK_DOMAIN_ID", "mono-node-01")

    with load_patched_vllm_scheduler_harness(prep.c_root) as harness_c:
        sched_c = harness_c.create_scheduler(max_num_seqs=2, log_stats=True)
        coll_c = sched_c._paper1_admission_collector
        assert coll_c.enabled is True
        assert coll_c.writer_alive is True

        req1 = harness_c.create_request(
            "chatcmpl-r1-0", external_req_id="chatcmpl-r1", max_tokens=2
        )
        req2 = harness_c.create_request(
            "chatcmpl-r2-0", external_req_id="chatcmpl-r2", max_tokens=2
        )
        req3 = harness_c.create_request(
            "chatcmpl-r3-0", external_req_id="chatcmpl-r3", max_tokens=2
        )

        # Enqueue 3 requests through real patched Scheduler.add_request
        sched_c.add_request(req1)
        sched_c.add_request(req2)
        sched_c.add_request(req3)

        # Schedule step 1: admits req1 and req2 (max_num_seqs=2), req3 stays waiting
        sched_out_1 = sched_c.schedule()
        assert len(sched_c.running) == 2
        assert len(sched_c.waiting) == 1
        model_out_1 = harness_c.make_model_output(
            sched_out_1,
            token_by_req={"chatcmpl-r1-0": [101], "chatcmpl-r2-0": [201]},
        )
        sched_c.update_from_output(sched_out_1, model_out_1)

        # Preempt req2 through real patched Scheduler._preempt_request, then cancel req3 while waiting
        import time

        sched_c.running.remove(req2)
        sched_c._preempt_request(req2, time.monotonic())
        sched_c.finish_requests("chatcmpl-r3-0", harness_c.RequestStatus.FINISHED_ABORTED)

        # Schedule step 2: readmits req2 alongside running req1
        sched_out_2 = sched_c.schedule()

        # Complete req1 and req2 through real patched Scheduler.update_from_output
        model_out_2 = harness_c.make_model_output(
            sched_out_2,
            token_by_req={"chatcmpl-r1-0": [102], "chatcmpl-r2-0": [202]},
        )
        sched_c.update_from_output(sched_out_2, model_out_2)

        # Wait on bounded writer synchronization WITHOUT calling flush() manually
        assert coll_c.wait_for_writer(timeout_s=5.0) is True

        # Engine shutdown closes the writer and emits final receipt
        sched_c.shutdown()
        assert coll_c.writer_alive is False

        receipt_c = load_collector_receipt(on_trace)
        assert receipt_c.success is True
        assert receipt_c.complete is True
        assert receipt_c.healthy is True
        assert receipt_c.flush_status == "COMPLETE"
        assert receipt_c.instrumentation_version == INSTRUMENTATION_VERSION
        assert receipt_c.captured_count == 10
        assert receipt_c.persisted_count == 10
        assert receipt_c.dropped_count == 0
        assert receipt_c.trace_sha256 is not None

        persisted = VllmAdmissionCollector.read_jsonl_events(on_trace)
        assert len(persisted) == 10
        assert [ev.event_seq for ev in persisted] == list(range(10))
        assert all(ev.schema_version == EVENT_SCHEMA_VERSION for ev in persisted)
        assert all(ev.instrumentation_version == INSTRUMENTATION_VERSION for ev in persisted)
        assert [ev.event_kind for ev in persisted] == [
            "QUEUED",
            "QUEUED",
            "QUEUED",
            "FIRST_SCHEDULED",
            "FIRST_SCHEDULED",
            "PREEMPTED",
            "CANCELLED",
            "READMITTED",
            "COMPLETED",
            "COMPLETED",
        ]



def test_t3_writer_long_run_exceeding_131072_events_has_zero_loss_and_bounded_memory(
    tmp_path: Path,
) -> None:
    trace_path = tmp_path / "long-run-events.jsonl"
    total_events = 135_000
    collector = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        max_events=131_072,
        log_path=trace_path,
        writer_batch_size=2048,
    )
    assert collector.start_writer() is True

    for idx in range(total_events):
        collector.record_queued(
            request_id=f"req-{idx}",
            external_request_id=f"chatcmpl-{idx}",
            engine_request_id=f"chatcmpl-{idx}-0",
            monotonic_ns=1_000_000_000 + idx,
            native_queued_ns=1_000_000_000 + idx,
            log_stats_enabled=True,
        )
        if idx % 32_768 == 0:
            assert collector.queued_count <= 131_072

    assert collector.wait_for_writer(timeout_s=10.0) is True
    receipt = collector.close(timeout_s=10.0)
    assert receipt.success is True
    assert receipt.flush_status == "COMPLETE"
    assert receipt.captured_count == total_events
    assert receipt.persisted_count == total_events
    assert receipt.dropped_count == 0
    assert receipt.overflowed is False
    assert collector.queued_count == 0
    assert not hasattr(collector, "_events")

    events = VllmAdmissionCollector.read_jsonl_events(trace_path)
    assert len(events) == total_events
    assert events[0].event_seq == 0
    assert events[0].request_id == "req-0"
    assert events[-1].event_seq == total_events - 1
    assert events[-1].request_id == f"req-{total_events - 1}"


def test_t3_writer_slow_writer_close_timeout_and_double_close(
    tmp_path: Path,
) -> None:
    import threading
    import time

    # 1. Slow writer that completes within close timeout + idempotent double close
    slow_ok_path = tmp_path / "slow-ok.jsonl"

    class _SlowValidStream:
        def __init__(self, path: Path) -> None:
            self._fh = path.open("wb", buffering=0)

        def write(self, data: bytes) -> int:
            time.sleep(0.005)
            return self._fh.write(data)

        def flush(self) -> None:
            self._fh.flush()

        def fileno(self) -> int:
            return self._fh.fileno()

        def close(self) -> None:
            self._fh.close()

    collector_ok = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        log_path=slow_ok_path,
        stream_factory=_SlowValidStream,
    )
    collector_ok.start_writer()
    for idx in range(4):
        collector_ok.record_queued(
            request_id=f"r{idx}",
            external_request_id=f"ext-{idx}",
            engine_request_id=f"eng-{idx}",
            monotonic_ns=1000 + idx,
            native_queued_ns=1000 + idx,
            log_stats_enabled=True,
        )
    receipt_1 = collector_ok.close(timeout_s=2.0)
    receipt_2 = collector_ok.close(timeout_s=2.0)
    assert receipt_1.success is True
    assert receipt_1 == receipt_2
    assert len(VllmAdmissionCollector.read_jsonl_events(slow_ok_path)) == 4

    # 2. Hung/slow writer that exceeds close(timeout_s=0.04) and wakes up later
    timeout_path = tmp_path / "slow-timeout.jsonl"
    unblock_gate = threading.Event()
    first_write_done = threading.Event()

    class _BlockingSecondWriteStream:
        def __init__(self, path: Path) -> None:
            self._fh = path.open("wb", buffering=0)
            self._writes = 0

        def write(self, data: bytes) -> int:
            self._writes += 1
            if self._writes == 1:
                written = self._fh.write(data)
                first_write_done.set()
                return written
            unblock_gate.wait(timeout=1.0)
            return self._fh.write(data)

        def flush(self) -> None:
            self._fh.flush()

        def close(self) -> None:
            self._fh.close()

    collector_to = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        log_path=timeout_path,
        writer_batch_size=1,
        stream_factory=_BlockingSecondWriteStream,
    )
    collector_to.start_writer()
    collector_to.record_queued(
        request_id="r0",
        external_request_id="ext-0",
        engine_request_id="eng-0",
        monotonic_ns=1000,
        native_queued_ns=1000,
        log_stats_enabled=True,
    )
    assert first_write_done.wait(timeout=1.0) is True
    collector_to.record_queued(
        request_id="r1",
        external_request_id="ext-1",
        engine_request_id="eng-1",
        monotonic_ns=1001,
        native_queued_ns=1001,
        log_stats_enabled=True,
    )
    collector_to.record_queued(
        request_id="r2",
        external_request_id="ext-2",
        engine_request_id="eng-2",
        monotonic_ns=1002,
        native_queued_ns=1002,
        log_stats_enabled=True,
    )

    t0 = time.monotonic()
    receipt_to = collector_to.close(timeout_s=0.04)
    elapsed = time.monotonic() - t0
    assert elapsed < 0.25
    assert receipt_to.flush_status == "TIMEOUT"
    assert receipt_to.healthy is False
    assert receipt_to.complete is False
    assert receipt_to.success is False
    assert receipt_to.captured_count == 3
    assert receipt_to.persisted_count == 1
    assert receipt_to.dropped_count == 2

    # Unblock the stuck writer thread and ensure post-timeout side effects are blocked
    unblock_gate.set()
    time.sleep(0.05)
    receipt_to_again = collector_to.close(timeout_s=0.5)
    assert receipt_to_again.flush_status == "TIMEOUT"
    assert receipt_to_again.success is False
    with pytest.raises(ValueError, match="TIMEOUT|incomplete|complete"):
        VllmAdmissionCollector.read_jsonl_events(timeout_path)
    partial_events = VllmAdmissionCollector.read_jsonl_events(
        timeout_path, allow_incomplete=True
    )
    assert len(partial_events) == 1
    assert partial_events[0].request_id == "r0"


def test_t3_writer_exception_partial_write_and_full_queue_overflow_fail_closed_preserving_partial_trace(
    tmp_path: Path,
) -> None:
    import errno
    import threading

    from paper1.vllm_admission import (
        CollectorHealthError,
        CollectorReceipt,
        load_collector_receipt,
        load_patched_vllm_scheduler_harness,
    )

    # 1. Write exception (simulated ENOSPC disk full on 3rd event)
    err_path = tmp_path / "write-error.jsonl"
    health_failures: list[CollectorReceipt] = []

    class _DiskFullOnThirdWriteStream:
        def __init__(self, path: Path) -> None:
            self._fh = path.open("wb", buffering=0)
            self._count = 0

        def write(self, data: bytes) -> int:
            self._count += 1
            if self._count >= 3:
                raise OSError(errno.ENOSPC, "No space left on device")
            return self._fh.write(data)

        def flush(self) -> None:
            self._fh.flush()

        def close(self) -> None:
            self._fh.close()

    coll_err = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        log_path=err_path,
        writer_batch_size=1,
        stream_factory=_DiskFullOnThirdWriteStream,
        on_health_failure=health_failures.append,
    )
    coll_err.start_writer()
    for idx in range(3):
        coll_err.record_queued(
            request_id=f"e{idx}",
            external_request_id=f"ext-{idx}",
            engine_request_id=f"eng-{idx}",
            monotonic_ns=2000 + idx,
            native_queued_ns=2000 + idx,
            log_stats_enabled=True,
        )
    coll_err.wait_for_writer(timeout_s=2.0)
    assert coll_err.healthy is False
    assert len(health_failures) >= 1
    with pytest.raises(CollectorHealthError, match="No space left on device|WRITE_ERROR"):
        coll_err.check_health()

    receipt_err = coll_err.close(timeout_s=1.0)
    assert receipt_err.flush_status == "WRITE_ERROR"
    assert receipt_err.healthy is False
    assert receipt_err.complete is False
    assert receipt_err.success is False
    assert receipt_err.persisted_count == 2
    assert receipt_err.dropped_count == 1
    assert "No space left on device" in (receipt_err.write_error or "")
    with pytest.raises(ValueError, match="WRITE_ERROR|incomplete"):
        VllmAdmissionCollector.read_jsonl_events(err_path)
    partial_err = VllmAdmissionCollector.read_jsonl_events(
        err_path, allow_incomplete=True
    )
    assert [ev.request_id for ev in partial_err] == ["e0", "e1"]

    # 2. Partial write (short byte count returned on 3rd event without raising)
    part_path = tmp_path / "partial-write.jsonl"

    class _PartialWriteStream:
        def __init__(self, path: Path) -> None:
            self._fh = path.open("wb", buffering=0)
            self._count = 0

        def write(self, data: bytes) -> int:
            self._count += 1
            if self._count == 3:
                half = data[: len(data) // 2]
                return self._fh.write(half)
            return self._fh.write(data)

        def flush(self) -> None:
            self._fh.flush()

        def close(self) -> None:
            self._fh.close()

    coll_part = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        log_path=part_path,
        writer_batch_size=1,
        stream_factory=_PartialWriteStream,
    )
    coll_part.start_writer()
    for idx in range(3):
        coll_part.record_queued(
            request_id=f"p{idx}",
            external_request_id=f"ext-{idx}",
            engine_request_id=f"eng-{idx}",
            monotonic_ns=3000 + idx,
            native_queued_ns=3000 + idx,
            log_stats_enabled=True,
        )
    coll_part.wait_for_writer(timeout_s=2.0)
    receipt_part = coll_part.close(timeout_s=1.0)
    assert receipt_part.flush_status == "WRITE_ERROR"
    assert receipt_part.healthy is False
    assert receipt_part.success is False
    assert receipt_part.persisted_count == 2
    assert receipt_part.dropped_count == 1
    assert "Partial write" in (receipt_part.write_error or "")
    with pytest.raises(ValueError, match="WRITE_ERROR|incomplete|Partial"):
        VllmAdmissionCollector.read_jsonl_events(part_path)
    partial_recovered = VllmAdmissionCollector.read_jsonl_events(
        part_path, allow_incomplete=True
    )
    assert [ev.request_id for ev in partial_recovered] == ["p0", "p1"]

    # 3. Full queue overflow while writer is active and blocked on write, preserving partial trace
    ovf_path = tmp_path / "overflow.jsonl"
    pause_writer = threading.Event()
    entered_write = threading.Event()

    class _PausableStream:
        def __init__(self, path: Path) -> None:
            self._fh = path.open("wb", buffering=0)

        def write(self, data: bytes) -> int:
            entered_write.set()
            pause_writer.wait(timeout=2.0)
            return self._fh.write(data)

        def flush(self) -> None:
            self._fh.flush()

        def close(self) -> None:
            self._fh.close()

    coll_ovf = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        max_events=2,
        log_path=ovf_path,
        writer_batch_size=1,
        stream_factory=_PausableStream,
    )
    coll_ovf.start_writer()
    coll_ovf.record_queued(
        request_id="q0",
        external_request_id="ext-0",
        engine_request_id="eng-0",
        monotonic_ns=4000,
        native_queued_ns=4000,
        log_stats_enabled=True,
    )
    assert entered_write.wait(timeout=1.0) is True
    for idx in range(1, 4):
        coll_ovf.record_queued(
            request_id=f"q{idx}",
            external_request_id=f"ext-{idx}",
            engine_request_id=f"eng-{idx}",
            monotonic_ns=4000 + idx,
            native_queued_ns=4000 + idx,
            log_stats_enabled=True,
        )
    assert coll_ovf.overflowed is True
    assert coll_ovf.healthy is False
    pause_writer.set()
    coll_ovf.wait_for_writer(timeout_s=2.0)
    receipt_ovf = coll_ovf.close(timeout_s=1.0)
    assert receipt_ovf.flush_status == "OVERFLOW"
    assert receipt_ovf.overflowed is True
    assert receipt_ovf.healthy is False
    assert receipt_ovf.success is False
    assert receipt_ovf.captured_count == 4
    assert receipt_ovf.persisted_count == 2
    assert receipt_ovf.dropped_count == 2
    with pytest.raises(ValueError, match="OVERFLOW|incomplete"):
        VllmAdmissionCollector.read_jsonl_events(ovf_path)
    ovf_partial = VllmAdmissionCollector.read_jsonl_events(
        ovf_path, allow_incomplete=True
    )
    assert [ev.request_id for ev in ovf_partial] == ["q0", "q1"]

    # 4. Patched vLLM Scheduler propagates CollectorHealthError on overflow / write error and preserves partial trace
    repo_root = Path(__file__).resolve().parents[1]
    prep = prepare_vllm_abc_sources(
        upstream_dir=repo_root / "inputs" / "upstream" / "vllm-0.25.0-702f4814-source",
        patch_path=repo_root / "experiments" / "patches" / "vllm-0.25.0-admission.patch",
        destination=tmp_path / "abc-health",
    )
    sched_ovf_path = tmp_path / "sched-overflow.jsonl"
    pause_sched_writer = threading.Event()
    sched_entered_write = threading.Event()

    class _SchedPausedStream:
        def __init__(self, path: Path) -> None:
            self._fh = path.open("wb", buffering=0)

        def write(self, data: bytes) -> int:
            sched_entered_write.set()
            pause_sched_writer.wait(timeout=2.0)
            return self._fh.write(data)

        def flush(self) -> None:
            self._fh.flush()

        def close(self) -> None:
            self._fh.close()

    with load_patched_vllm_scheduler_harness(prep.c_root) as harness:
        sched_coll = VllmAdmissionCollector(
            clock_domain_id="mono-node-01",
            enabled=True,
            max_events=2,
            log_path=sched_ovf_path,
            writer_batch_size=1,
            stream_factory=_SchedPausedStream,
        )
        sched = harness.create_scheduler(
            max_num_seqs=2,
            log_stats=True,
            collector=sched_coll,
        )
        sched.add_request(
            harness.create_request("chatcmpl-s0-0", external_req_id="chatcmpl-s0")
        )
        assert sched_entered_write.wait(timeout=1.0) is True
        sched.add_request(
            harness.create_request("chatcmpl-s1-0", external_req_id="chatcmpl-s1")
        )
        with pytest.raises(CollectorHealthError, match="OVERFLOW|overflow"):
            try:
                sched.add_request(
                    harness.create_request("chatcmpl-s2-0", external_req_id="chatcmpl-s2")
                )
            finally:
                pause_sched_writer.set()
                sched.shutdown()

    sched_receipt = load_collector_receipt(sched_ovf_path)
    assert sched_receipt.flush_status == "OVERFLOW"
    assert sched_receipt.overflowed is True
    assert sched_receipt.healthy is False
    assert sched_receipt.success is False
    assert sched_receipt.persisted_count == 2
    assert sched_receipt.dropped_count == 1
    sched_partial = VllmAdmissionCollector.read_jsonl_events(
        sched_ovf_path, allow_incomplete=True
    )
    assert [ev.engine_request_id for ev in sched_partial] == [
        "chatcmpl-s0-0",
        "chatcmpl-s1-0",
    ]


def test_t3_abrupt_process_exit_without_final_receipt_and_abnormal_shutdown_detected_as_incomplete(
    tmp_path: Path,
) -> None:
    import subprocess
    import sys

    from paper1.vllm_admission import (
        load_collector_receipt,
        load_patched_vllm_scheduler_harness,
        verify_collector_trace,
    )

    crash_trace = tmp_path / "abrupt-exit.jsonl"
    repo_root = Path(__file__).resolve().parents[1]
    child_code = f"""
import os, sys
from pathlib import Path
sys.path.insert(0, {str(repo_root / "src")!r})
from paper1.vllm_admission import VllmAdmissionCollector

collector = VllmAdmissionCollector(
    clock_domain_id="mono-node-01",
    enabled=True,
    log_path=Path({str(crash_trace)!r}),
)
collector.start_writer()
for idx in range(3):
    collector.record_queued(
        request_id=f"c{{idx}}",
        external_request_id=f"ext-{{idx}}",
        engine_request_id=f"eng-{{idx}}",
        monotonic_ns=5000 + idx,
        native_queued_ns=5000 + idx,
        log_stats_enabled=True,
    )
collector.wait_for_writer(timeout_s=2.0)
os._exit(1)
"""
    proc = subprocess.run(
        [sys.executable, "-c", child_code],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert proc.returncode == 1
    assert crash_trace.is_file()

    # Partial trace is preserved on disk
    partial = VllmAdmissionCollector.read_jsonl_events(
        crash_trace, allow_incomplete=True
    )
    assert [ev.request_id for ev in partial] == ["c0", "c1", "c2"]

    # Receipt/trace verification detects abrupt exit without final receipt as INCOMPLETE
    crash_receipt = load_collector_receipt(crash_trace)
    assert crash_receipt.flush_status == "INCOMPLETE"
    assert crash_receipt.complete is False
    assert crash_receipt.healthy is False
    assert crash_receipt.success is False
    assert verify_collector_trace(crash_trace).success is False
    with pytest.raises(ValueError, match="INCOMPLETE|incomplete"):
        VllmAdmissionCollector.read_jsonl_events(crash_trace)

    # Abnormal Scheduler.shutdown() during an unhandled exception in finally block also marks INCOMPLETE
    prep = prepare_vllm_abc_sources(
        upstream_dir=repo_root / "inputs" / "upstream" / "vllm-0.25.0-702f4814-source",
        patch_path=repo_root / "experiments" / "patches" / "vllm-0.25.0-admission.patch",
        destination=tmp_path / "abc-crash",
    )
    exc_trace = tmp_path / "scheduler-exc.jsonl"
    with load_patched_vllm_scheduler_harness(prep.c_root) as harness:
        sched = harness.create_scheduler(
            max_num_seqs=2,
            log_stats=True,
            collector=VllmAdmissionCollector(
                clock_domain_id="mono-node-01",
                enabled=True,
                log_path=exc_trace,
            ),
        )
        req = harness.create_request("chatcmpl-crash-0", external_req_id="chatcmpl-crash")
        sched.add_request(req)
        with pytest.raises(RuntimeError, match="simulated engine core fatal error"):
            try:
                raise RuntimeError("simulated engine core fatal error")
            finally:
                sched.shutdown()

    exc_receipt = load_collector_receipt(exc_trace)
    assert exc_receipt.flush_status == "INCOMPLETE"
    assert exc_receipt.complete is False
    assert exc_receipt.healthy is False
    assert exc_receipt.success is False
    with pytest.raises(ValueError, match="INCOMPLETE|incomplete"):
        VllmAdmissionCollector.read_jsonl_events(exc_trace)
    assert len(VllmAdmissionCollector.read_jsonl_events(exc_trace, allow_incomplete=True)) == 1


def test_t3_writer_refuses_to_overwrite_existing_trace_or_receipt_and_rejects_symlinks_and_duplicate_collectors(
    tmp_path: Path,
) -> None:
    from paper1.vllm_admission import (
        CollectorHealthError,
        collector_abort_marker_path,
        collector_confirm_marker_path,
        collector_receipt_path,
        load_collector_receipt,
        verify_collector_trace,
    )

    # 1. Pre-existing trace file must never be truncated on start_writer(), flush(), or close()
    existing_trace = tmp_path / "existing-trace.jsonl"
    existing_trace_bytes = b"existing-evidence\n"
    existing_trace.write_bytes(existing_trace_bytes)

    coll_existing = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        log_path=existing_trace,
    )
    assert coll_existing.start_writer() is False
    assert coll_existing.healthy is False
    with pytest.raises(CollectorHealthError, match="WRITE_ERROR|already exists"):
        coll_existing.check_health()

    coll_existing.record_queued(
        request_id="r-overwrite",
        external_request_id="ext-overwrite",
        engine_request_id="eng-overwrite",
        monotonic_ns=100,
        native_queued_ns=100,
        log_stats_enabled=True,
    )
    assert coll_existing.flush() == 0
    receipt_existing = coll_existing.close(timeout_s=0.5)
    assert receipt_existing.flush_status == "WRITE_ERROR"
    assert receipt_existing.complete is False
    assert receipt_existing.success is False
    assert receipt_existing.healthy is False
    assert existing_trace.read_bytes() == existing_trace_bytes
    assert not collector_receipt_path(existing_trace).exists()

    # 2. Pre-existing receipt, abort-marker, or confirm-marker sidecar must fail closed and preserve exact bytes
    for label, path_fn in (
        ("receipt", collector_receipt_path),
        ("abort", collector_abort_marker_path),
        ("confirm", collector_confirm_marker_path),
    ):
        sidecar_trace = tmp_path / f"{label}-already-exists.jsonl"
        sidecar_path = path_fn(sidecar_trace)
        existing_sidecar_bytes = f'{{"existing":"{label}-evidence"}}\n'.encode()
        sidecar_path.write_bytes(existing_sidecar_bytes)

        coll_sidecar_exists = VllmAdmissionCollector(
            clock_domain_id="mono-node-01",
            enabled=True,
            log_path=sidecar_trace,
        )
        assert coll_sidecar_exists.start_writer() is False
        assert coll_sidecar_exists.healthy is False
        with pytest.raises(CollectorHealthError, match="WRITE_ERROR|already exists"):
            coll_sidecar_exists.check_health()
        close_sidecar_exists = coll_sidecar_exists.close(timeout_s=0.5)
        assert close_sidecar_exists.flush_status == "WRITE_ERROR"
        assert close_sidecar_exists.success is False
        assert sidecar_path.read_bytes() == existing_sidecar_bytes
        assert not sidecar_trace.exists()

    # 3. Reject symlinks (target symlink, broken symlink, receipt/abort/confirm symlink, parent directory symlink)
    symlink_target = tmp_path / "real-target.jsonl"
    symlink_target.write_bytes(b"protected-target\n")
    trace_symlink = tmp_path / "symlink-trace.jsonl"
    trace_symlink.symlink_to(symlink_target)

    coll_sym = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        log_path=trace_symlink,
    )
    assert coll_sym.start_writer() is False
    assert coll_sym.healthy is False
    assert coll_sym.close(timeout_s=0.5).success is False
    assert symlink_target.read_bytes() == b"protected-target\n"
    assert not collector_receipt_path(trace_symlink).exists()

    broken_symlink = tmp_path / "broken-symlink.jsonl"
    broken_symlink.symlink_to(tmp_path / "nonexistent-target.jsonl")
    coll_broken_sym = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        log_path=broken_symlink,
    )
    assert coll_broken_sym.start_writer() is False
    assert coll_broken_sym.healthy is False
    assert coll_broken_sym.close(timeout_s=0.5).success is False
    assert not (tmp_path / "nonexistent-target.jsonl").exists()

    for label, path_fn in (
        ("receipt", collector_receipt_path),
        ("abort", collector_abort_marker_path),
        ("confirm", collector_confirm_marker_path),
    ):
        sidecar_sym_trace = tmp_path / f"{label}-sym-trace.jsonl"
        sidecar_sym_path = path_fn(sidecar_sym_trace)
        sidecar_sym_path.symlink_to(symlink_target)
        coll_sidecar_sym = VllmAdmissionCollector(
            clock_domain_id="mono-node-01",
            enabled=True,
            log_path=sidecar_sym_trace,
        )
        assert coll_sidecar_sym.start_writer() is False
        assert coll_sidecar_sym.healthy is False
        assert coll_sidecar_sym.close(timeout_s=0.5).success is False
        assert symlink_target.read_bytes() == b"protected-target\n"
        assert not sidecar_sym_trace.exists()

    real_dir = tmp_path / "real-dir"
    real_dir.mkdir()
    sym_dir = tmp_path / "sym-dir"
    sym_dir.symlink_to(real_dir)
    dir_sym_trace = sym_dir / "nested-trace.jsonl"
    coll_dir_sym = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        log_path=dir_sym_trace,
    )
    assert coll_dir_sym.start_writer() is False
    assert coll_dir_sym.healthy is False
    assert coll_dir_sym.close(timeout_s=0.5).success is False
    assert list(real_dir.iterdir()) == []

    # 4. Two collectors competing for the same path: second fails closed without corrupting first
    shared_trace = tmp_path / "shared-collector.jsonl"
    c1 = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        log_path=shared_trace,
    )
    assert c1.start_writer() is True
    c1.record_queued(
        request_id="req-c1",
        external_request_id="ext-c1",
        engine_request_id="eng-c1",
        monotonic_ns=12345,
        native_queued_ns=12345,
        log_stats_enabled=True,
    )
    assert c1.wait_for_writer(timeout_s=2.0) is True

    c2 = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        log_path=shared_trace,
    )
    assert c2.start_writer() is False
    assert c2.healthy is False
    with pytest.raises(CollectorHealthError, match="WRITE_ERROR|already"):
        c2.check_health()
    c2_receipt = c2.close(timeout_s=0.5)
    assert c2_receipt.flush_status == "WRITE_ERROR"
    assert c2_receipt.success is False

    c1_receipt = c1.close(timeout_s=2.0)
    assert c1_receipt.flush_status == "COMPLETE"
    assert c1_receipt.complete is True
    assert c1_receipt.healthy is True
    assert c1_receipt.success is True
    assert collector_confirm_marker_path(shared_trace).is_file()
    assert load_collector_receipt(shared_trace).success is True
    assert verify_collector_trace(shared_trace).success is True
    c1_events = VllmAdmissionCollector.read_jsonl_events(shared_trace)
    assert len(c1_events) == 1
    assert c1_events[0].request_id == "req-c1"


@pytest.mark.parametrize(
    "slow_stage",
    [
        "write",
        "flush",
        "fsync",
        "os_fsync",
        "close",
        "receipt",
        "replace",
        "confirm_write",
        "abort_marker",
        "unlink",
        "unlink_and_abort_marker",
    ],
)
def test_t3_close_enforces_shared_deadline_across_write_flush_fsync_close_and_receipt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    slow_stage: str,
) -> None:
    import os
    import time

    import paper1.vllm_admission as vllm_admission_mod
    from paper1.vllm_admission import (
        CollectorReceipt,
        _write_aborted_receipt_direct,
        _write_receipt_file_atomic,
        collector_receipt_path,
        load_collector_receipt,
        verify_collector_trace,
    )

    trace_path = tmp_path / f"slow-{slow_stage}.jsonl"
    receipt_target = collector_receipt_path(trace_path)
    stage_sleep_s = 0.20
    close_budget_s = 0.01
    real_os_fsync = os.fsync
    real_os_replace = os.replace
    real_os_write = os.write
    real_path_unlink = Path.unlink
    real_write_aborted_direct = _write_aborted_receipt_direct
    target_fd: list[int] = []
    confirm_target_fd: list[int] = []

    if slow_stage == "os_fsync":
        def _delayed_os_fsync(fd: int) -> None:
            if fd in target_fd:
                time.sleep(stage_sleep_s)
            real_os_fsync(fd)

        monkeypatch.setattr(os, "fsync", _delayed_os_fsync)
    elif slow_stage == "confirm_write":
        def _delayed_confirm_os_write(fd: int, data: bytes | memoryview) -> int:
            if fd in confirm_target_fd:
                time.sleep(stage_sleep_s)
            return real_os_write(fd, data)

        monkeypatch.setattr(os, "write", _delayed_confirm_os_write)
    elif slow_stage in {
        "replace",
        "abort_marker",
        "unlink",
        "unlink_and_abort_marker",
    }:
        def _delayed_os_replace(
            src: str | os.PathLike[str], dst: str | os.PathLike[str]
        ) -> None:
            if Path(dst) == receipt_target:
                time.sleep(stage_sleep_s * 0.5)
            real_os_replace(src, dst)

        monkeypatch.setattr(os, "replace", _delayed_os_replace)
        if slow_stage in {"abort_marker", "unlink_and_abort_marker"}:
            def _delayed_write_aborted_direct(
                receipt_file: Path, receipt: CollectorReceipt
            ) -> None:
                time.sleep(stage_sleep_s)
                real_write_aborted_direct(receipt_file, receipt)

            monkeypatch.setattr(
                vllm_admission_mod,
                "_write_aborted_receipt_direct",
                _delayed_write_aborted_direct,
            )
        if slow_stage in {"unlink", "unlink_and_abort_marker"}:
            def _delayed_unlink(self_path: Path, missing_ok: bool = False) -> None:
                if self_path.parent == tmp_path and (
                    ".tmp-" in self_path.name or self_path.name.endswith(".confirmed.json")
                ):
                    time.sleep(stage_sleep_s)
                real_path_unlink(self_path, missing_ok=missing_ok)

            monkeypatch.setattr(Path, "unlink", _delayed_unlink)

    class _SlowStageStream:
        def __init__(self, path: Path) -> None:
            self._fh = path.open("xb", buffering=0)
            target_fd.append(self._fh.fileno())
            if slow_stage != "os_fsync":
                self.fsync = self._custom_fsync

        def write(self, data: bytes) -> int:
            if slow_stage == "write":
                time.sleep(stage_sleep_s)
            return self._fh.write(data)

        def flush(self) -> None:
            if slow_stage == "flush":
                time.sleep(stage_sleep_s)
            self._fh.flush()

        def _custom_fsync(self) -> None:
            if slow_stage == "fsync":
                time.sleep(stage_sleep_s)
            real_os_fsync(self._fh.fileno())

        def fileno(self) -> int:
            return self._fh.fileno()

        def close(self) -> None:
            if slow_stage == "close":
                time.sleep(stage_sleep_s)
            self._fh.close()

    def _slow_receipt_writer(receipt_file: Path, receipt: CollectorReceipt) -> None:
        if slow_stage == "receipt":
            time.sleep(stage_sleep_s)
        _write_receipt_file_atomic(receipt_file, receipt)

    collector = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        log_path=trace_path,
        writer_batch_size=1,
        stream_factory=_SlowStageStream,
        receipt_writer=_slow_receipt_writer if slow_stage == "receipt" else None,
    )
    assert collector.start_writer() is True
    if collector._confirm_fd is not None:
        confirm_target_fd.append(collector._confirm_fd)
    collector.record_queued(
        request_id=f"req-{slow_stage}",
        external_request_id=f"ext-{slow_stage}",
        engine_request_id=f"eng-{slow_stage}",
        monotonic_ns=9000,
        native_queued_ns=9000,
        log_stats_enabled=True,
    )
    if slow_stage not in {"write", "flush"}:
        assert collector.wait_for_writer(timeout_s=1.0) is True

    t0 = time.monotonic()
    receipt = collector.close(timeout_s=close_budget_s)
    elapsed = time.monotonic() - t0

    assert elapsed < 0.08, (
        f"close(timeout_s={close_budget_s}) took {elapsed:.3f}s on slow_stage={slow_stage!r}"
    )
    assert receipt.flush_status == "TIMEOUT"
    assert receipt.complete is False
    assert receipt.success is False
    assert receipt.healthy is False

    # Immediately after close() returns (while background stages are still delayed),
    # receipt/trace verification must already fail closed.
    immediate_loaded = load_collector_receipt(trace_path)
    assert immediate_loaded.complete is False
    assert immediate_loaded.success is False
    assert immediate_loaded.healthy is False
    immediate_verified = verify_collector_trace(trace_path)
    assert immediate_verified.complete is False
    assert immediate_verified.success is False
    assert immediate_verified.healthy is False

    # Wait for the delayed 0.20s background stage to finish and confirm late completion
    # never flips the in-memory or on-disk receipt to COMPLETE.
    time.sleep(stage_sleep_s + 0.05)

    receipt_after = collector.close(timeout_s=0.5)
    assert receipt_after.flush_status == "TIMEOUT"
    assert receipt_after.complete is False
    assert receipt_after.success is False
    assert receipt_after.healthy is False

    disk_receipt = load_collector_receipt(trace_path)
    assert disk_receipt.flush_status == "TIMEOUT"
    assert disk_receipt.complete is False
    assert disk_receipt.success is False
    assert disk_receipt.healthy is False

    verified = verify_collector_trace(trace_path)
    assert verified.flush_status == "TIMEOUT"
    assert verified.complete is False
    assert verified.success is False
    assert verified.healthy is False

    with pytest.raises(ValueError, match="TIMEOUT|not complete"):
        VllmAdmissionCollector.read_jsonl_events(trace_path)


def test_t3_late_worker_interleaved_between_abort_check_and_os_replace_never_publishes_complete_even_if_worker_dies(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json
    import os
    import subprocess
    import sys
    import threading

    import paper1.vllm_admission as vllm_admission_mod
    from paper1.vllm_admission import (
        CollectorReceipt,
        _write_aborted_receipt_direct,
        collector_abort_marker_path,
        collector_confirm_marker_path,
        collector_receipt_path,
        load_collector_receipt,
        verify_collector_trace,
    )

    repo_root = Path(__file__).resolve().parents[1]

    def _verify_in_fresh_reader_process(trace_file: Path) -> dict[str, object]:
        reader_code = f"""
import json, sys
from pathlib import Path
sys.path.insert(0, {str(repo_root / "src")!r})
from paper1.vllm_admission import (
    VllmAdmissionCollector,
    collector_abort_marker_path,
    collector_confirm_marker_path,
    collector_receipt_path,
    load_collector_receipt,
    verify_collector_trace,
)

trace = Path({str(trace_file)!r})
receipt_file = collector_receipt_path(trace)
abort_file = collector_abort_marker_path(trace)
confirm_file = collector_confirm_marker_path(trace)
raw_receipt = json.loads(receipt_file.read_text(encoding="utf-8")) if receipt_file.is_file() else None
raw_abort = json.loads(abort_file.read_text(encoding="utf-8")) if abort_file.is_file() else None
confirm_size = confirm_file.stat().st_size if confirm_file.is_file() else None
loaded = load_collector_receipt(trace)
verified = verify_collector_trace(trace)
try:
    VllmAdmissionCollector.read_jsonl_events(trace)
    read_blocked = False
except ValueError:
    read_blocked = True

print(json.dumps({{
    "raw_receipt_status": raw_receipt.get("flush_status") if raw_receipt else None,
    "raw_receipt_success": raw_receipt.get("success") if raw_receipt else None,
    "raw_abort_status": raw_abort.get("flush_status") if raw_abort else None,
    "raw_abort_exists": abort_file.is_file(),
    "confirm_size": confirm_size,
    "loaded_status": loaded.flush_status,
    "loaded_success": loaded.success,
    "loaded_complete": loaded.complete,
    "loaded_healthy": loaded.healthy,
    "verified_status": verified.flush_status,
    "verified_success": verified.success,
    "verified_complete": verified.complete,
    "verified_healthy": verified.healthy,
    "read_blocked": read_blocked,
}}))
"""
        proc = subprocess.run(
            [sys.executable, "-c", reader_code],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        return json.loads(proc.stdout.strip())

    # 1. Deterministic thread interleaving right between abort_check() -> False and os.replace(tmp_path, target)
    interleaved_trace = tmp_path / "interleaved-race.jsonl"
    interleaved_receipt_file = collector_receipt_path(interleaved_trace)
    reached_os_replace = threading.Event()
    close_returned_timeout = threading.Event()
    os_replace_finished = threading.Event()
    snapshots_from_fresh_process: list[dict[str, object]] = []
    real_os_replace = os.replace

    def _interleaved_os_replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        if Path(dst) == interleaved_receipt_file and ".tmp-" in Path(src).name:
            reached_os_replace.set()
            assert close_returned_timeout.wait(timeout=2.0) is True
            # Snapshot state from a brand-new reader process right before real_os_replace executes
            snapshots_from_fresh_process.append(
                _verify_in_fresh_reader_process(interleaved_trace)
            )
            try:
                real_os_replace(src, dst)
            finally:
                # Snapshot state from a brand-new reader process immediately after real_os_replace attempt
                # (before any post-os.replace or Phase 6 code can run!)
                snapshots_from_fresh_process.append(
                    _verify_in_fresh_reader_process(interleaved_trace)
                )
                os_replace_finished.set()
            return
        real_os_replace(src, dst)

    monkeypatch.setattr(os, "replace", _interleaved_os_replace)

    collector = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        log_path=interleaved_trace,
        writer_batch_size=1,
    )
    assert collector.start_writer() is True
    collector.record_queued(
        request_id="req-race-1",
        external_request_id="ext-race-1",
        engine_request_id="eng-race-1",
        monotonic_ns=10_000,
        native_queued_ns=10_000,
        log_stats_enabled=True,
    )
    assert collector.wait_for_writer(timeout_s=1.0) is True

    close_receipt = collector.close(timeout_s=0.02)
    assert reached_os_replace.is_set() is True
    assert close_receipt.flush_status == "TIMEOUT"
    assert close_receipt.success is False
    assert close_receipt.complete is False

    close_returned_timeout.set()
    assert os_replace_finished.wait(timeout=2.0) is True
    monkeypatch.setattr(os, "replace", real_os_replace)

    # Snapshot after worker finishes completely
    snapshots_from_fresh_process.append(_verify_in_fresh_reader_process(interleaved_trace))
    assert len(snapshots_from_fresh_process) == 3
    for snap in snapshots_from_fresh_process:
        assert snap["raw_receipt_status"] == "TIMEOUT"
        assert snap["raw_receipt_success"] is False
        assert snap["raw_abort_exists"] is True
        assert snap["raw_abort_status"] == "TIMEOUT"
        assert snap["loaded_status"] == "TIMEOUT"
        assert snap["loaded_success"] is False
        assert snap["loaded_complete"] is False
        assert snap["verified_status"] == "TIMEOUT"
        assert snap["verified_success"] is False
        assert snap["read_blocked"] is True

    # 2. Subprocess worker interleaves between abort_check() and os.replace(), attempts real os.replace(),
    # and immediately crashes via os._exit(1) before any post-replace or Phase 6 restoration can run.
    crashed_worker_trace = tmp_path / "crashed-worker-race.jsonl"
    worker_code = f"""
import os, sys, threading
from pathlib import Path
sys.path.insert(0, {str(repo_root / "src")!r})
from paper1.vllm_admission import VllmAdmissionCollector, collector_receipt_path

trace = Path({str(crashed_worker_trace)!r})
receipt_file = collector_receipt_path(trace)
real_replace = os.replace
reached_replace = threading.Event()
close_done = threading.Event()

def _crash_right_after_replace(src, dst):
    if Path(dst) == receipt_file and ".tmp-" in Path(src).name:
        reached_replace.set()
        close_done.wait(timeout=2.0)
        try:
            real_replace(src, dst)
        except OSError:
            pass
        os._exit(1)
    return real_replace(src, dst)

os.replace = _crash_right_after_replace

coll = VllmAdmissionCollector(
    clock_domain_id="mono-node-01",
    enabled=True,
    log_path=trace,
    writer_batch_size=1,
)
assert coll.start_writer() is True
coll.record_queued(
    request_id="req-crash-race",
    external_request_id="ext-crash-race",
    engine_request_id="eng-crash-race",
    monotonic_ns=20_000,
    native_queued_ns=20_000,
    log_stats_enabled=True,
)
assert coll.wait_for_writer(timeout_s=1.0) is True
r = coll.close(timeout_s=0.02)
assert r.flush_status == "TIMEOUT"
assert r.success is False
close_done.set()
threading.Event().wait(timeout=2.0)
os._exit(2)
"""
    proc = subprocess.run(
        [sys.executable, "-c", worker_code],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert proc.returncode == 1, f"Unexpected worker returncode={proc.returncode}, stderr={proc.stderr}"

    crash_snap = _verify_in_fresh_reader_process(crashed_worker_trace)
    assert crash_snap["raw_receipt_status"] == "TIMEOUT"
    assert crash_snap["raw_receipt_success"] is False
    assert crash_snap["raw_abort_exists"] is True
    assert crash_snap["raw_abort_status"] == "TIMEOUT"
    assert crash_snap["loaded_status"] == "TIMEOUT"
    assert crash_snap["loaded_success"] is False
    assert crash_snap["loaded_complete"] is False
    assert crash_snap["verified_status"] == "TIMEOUT"
    assert crash_snap["verified_success"] is False
    assert crash_snap["read_blocked"] is True

    # Even if an external actor overwrites <log_path>.receipt.json with a forged COMPLETE receipt,
    # the dedicated abort marker (<log_path>.aborted.json) forces every fresh reader process to reject it.
    abort_marker = collector_abort_marker_path(crashed_worker_trace)
    assert abort_marker.is_file()
    forged_complete = json.loads(abort_marker.read_text(encoding="utf-8"))
    forged_complete["flush_status"] = "COMPLETE"
    forged_complete["complete"] = True
    forged_complete["healthy"] = True
    forged_complete["success"] = True
    forged_complete["write_error"] = None
    forged_complete["trace_sha256"] = "a" * 64
    collector_receipt_path(crashed_worker_trace).write_text(
        json.dumps(forged_complete), encoding="utf-8"
    )
    forged_snap = _verify_in_fresh_reader_process(crashed_worker_trace)
    assert forged_snap["loaded_status"] == "TIMEOUT"
    assert forged_snap["loaded_success"] is False
    assert forged_snap["loaded_complete"] is False
    assert forged_snap["verified_status"] == "TIMEOUT"
    assert forged_snap["verified_success"] is False
    assert forged_snap["read_blocked"] is True
    assert load_collector_receipt(crashed_worker_trace).success is False
    assert verify_collector_trace(crashed_worker_trace).success is False

    # 3a. Exact reviewer counterexample (slow os.replace + slow unlink() cleanup + fresh reader process):
    #     Step 1: Worker pauses right before os.replace().
    #     Step 2: Deadline expires, close() returns TIMEOUT.
    #     Step 3: Cleanup is blocked at unlink().
    #     Step 4: Worker resumes and completes real os.replace().
    #     Step 5: Fresh reader process calls verify_collector_trace() / load_collector_receipt() / read_jsonl_events().
    slow_unlink_trace = tmp_path / "slow-unlink-only-race.jsonl"
    slow_unlink_receipt_file = collector_receipt_path(slow_unlink_trace)
    reached_replace_3a = threading.Event()
    entered_unlink_3a = threading.Event()
    allow_worker_replace_3a = threading.Event()
    worker_replaced_3a = threading.Event()
    release_unlink_3a = threading.Event()
    real_unlink = Path.unlink
    real_write_aborted = _write_aborted_receipt_direct
    snapshots_3a: list[dict[str, object]] = []

    def _replace_3a(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        if Path(dst) == slow_unlink_receipt_file and ".tmp-" in Path(src).name:
            reached_replace_3a.set()
            assert allow_worker_replace_3a.wait(timeout=2.0) is True
            try:
                real_os_replace(src, dst)
            finally:
                snapshots_3a.append(_verify_in_fresh_reader_process(slow_unlink_trace))
                worker_replaced_3a.set()
            return
        real_os_replace(src, dst)

    def _unlink_3a(self_path: Path, missing_ok: bool = False) -> None:
        if self_path.parent == tmp_path and self_path.name.startswith(
            f".{slow_unlink_receipt_file.name}.tmp-"
        ):
            entered_unlink_3a.set()
            assert release_unlink_3a.wait(timeout=2.0) is True
        real_unlink(self_path, missing_ok=missing_ok)

    monkeypatch.setattr(os, "replace", _replace_3a)
    monkeypatch.setattr(Path, "unlink", _unlink_3a)

    coll_3a = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        log_path=slow_unlink_trace,
        writer_batch_size=1,
    )
    assert coll_3a.start_writer() is True
    coll_3a.record_queued(
        request_id="req-comb-3a",
        external_request_id="ext-comb-3a",
        engine_request_id="eng-comb-3a",
        monotonic_ns=25_000,
        native_queued_ns=25_000,
        log_stats_enabled=True,
    )
    assert coll_3a.wait_for_writer(timeout_s=1.0) is True

    r_3a = coll_3a.close(timeout_s=0.02)
    assert reached_replace_3a.is_set() is True
    assert r_3a.flush_status == "TIMEOUT"
    assert r_3a.success is False
    assert r_3a.complete is False
    assert entered_unlink_3a.wait(timeout=1.0) is True

    allow_worker_replace_3a.set()
    assert worker_replaced_3a.wait(timeout=2.0) is True
    assert len(snapshots_3a) == 1
    snap_3a = snapshots_3a[0]
    assert snap_3a["raw_abort_exists"] is True
    assert snap_3a["raw_abort_status"] == "TIMEOUT"
    assert snap_3a["raw_receipt_status"] == "TIMEOUT"
    assert snap_3a["raw_receipt_success"] is False
    assert snap_3a["loaded_status"] == "TIMEOUT"
    assert snap_3a["loaded_success"] is False
    assert snap_3a["loaded_complete"] is False
    assert snap_3a["verified_status"] == "TIMEOUT"
    assert snap_3a["verified_success"] is False
    assert snap_3a["verified_complete"] is False
    assert snap_3a["read_blocked"] is True

    release_unlink_3a.set()
    monkeypatch.setattr(os, "replace", real_os_replace)
    monkeypatch.setattr(Path, "unlink", real_unlink)

    # 3b. Combined delay counterexample (slow os.replace + BOTH unlink() AND abort-marker write blocked):
    combined_trace = tmp_path / "combined-slow-unlink-and-marker.jsonl"
    combined_receipt_file = collector_receipt_path(combined_trace)
    reached_replace_3 = threading.Event()
    entered_unlink_3 = threading.Event()
    entered_marker_3 = threading.Event()
    allow_worker_replace_3 = threading.Event()
    worker_replaced_3 = threading.Event()
    release_cleanup_3 = threading.Event()
    mid_cleanup_snapshots_3: list[dict[str, object]] = []

    def _replace_3(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        if Path(dst) == combined_receipt_file and ".tmp-" in Path(src).name:
            reached_replace_3.set()
            assert allow_worker_replace_3.wait(timeout=2.0) is True
            try:
                real_os_replace(src, dst)
            finally:
                # Fresh reader process inspects right after os.replace() while BOTH unlink()
                # and _write_aborted_receipt_direct() are still blocked!
                mid_cleanup_snapshots_3.append(
                    _verify_in_fresh_reader_process(combined_trace)
                )
                worker_replaced_3.set()
            return
        real_os_replace(src, dst)

    def _unlink_3(self_path: Path, missing_ok: bool = False) -> None:
        if self_path.parent == tmp_path and self_path.name.startswith(
            f".{combined_receipt_file.name}.tmp-"
        ):
            entered_unlink_3.set()
            assert release_cleanup_3.wait(timeout=2.0) is True
        real_unlink(self_path, missing_ok=missing_ok)

    def _write_aborted_3(target_file: Path, receipt_obj: CollectorReceipt) -> None:
        if target_file in {
            combined_receipt_file,
            collector_abort_marker_path(combined_trace),
        }:
            entered_marker_3.set()
            assert release_cleanup_3.wait(timeout=2.0) is True
        real_write_aborted(target_file, receipt_obj)

    monkeypatch.setattr(os, "replace", _replace_3)
    monkeypatch.setattr(Path, "unlink", _unlink_3)
    monkeypatch.setattr(
        vllm_admission_mod, "_write_aborted_receipt_direct", _write_aborted_3
    )

    coll_3 = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        log_path=combined_trace,
        writer_batch_size=1,
    )
    assert coll_3.start_writer() is True
    coll_3.record_queued(
        request_id="req-comb-3",
        external_request_id="ext-comb-3",
        engine_request_id="eng-comb-3",
        monotonic_ns=30_000,
        native_queued_ns=30_000,
        log_stats_enabled=True,
    )
    assert coll_3.wait_for_writer(timeout_s=1.0) is True

    r_3 = coll_3.close(timeout_s=0.02)
    assert reached_replace_3.is_set() is True
    assert r_3.flush_status == "TIMEOUT"
    assert r_3.success is False
    assert r_3.complete is False
    assert entered_unlink_3.wait(timeout=1.0) is True
    assert entered_marker_3.wait(timeout=1.0) is True

    # Let the worker perform real_os_replace(src, dst) while BOTH unlink() and abort marker write are blocked!
    allow_worker_replace_3.set()
    assert worker_replaced_3.wait(timeout=2.0) is True
    assert len(mid_cleanup_snapshots_3) == 1
    mid_snap = mid_cleanup_snapshots_3[0]
    assert mid_snap["raw_abort_exists"] is False
    assert mid_snap["raw_receipt_status"] == "TIMEOUT"
    assert mid_snap["raw_receipt_success"] is False
    assert mid_snap["confirm_size"] == 0
    assert mid_snap["loaded_success"] is False
    assert mid_snap["loaded_complete"] is False
    assert mid_snap["loaded_healthy"] is False
    assert mid_snap["verified_success"] is False
    assert mid_snap["verified_complete"] is False
    assert mid_snap["verified_healthy"] is False
    assert mid_snap["read_blocked"] is True

    # Now release cleanup and verify the final post-cleanup state in a fresh reader process
    release_cleanup_3.set()
    monkeypatch.setattr(os, "replace", real_os_replace)
    monkeypatch.setattr(Path, "unlink", real_unlink)
    monkeypatch.setattr(
        vllm_admission_mod, "_write_aborted_receipt_direct", real_write_aborted
    )

    post_snap_3 = _verify_in_fresh_reader_process(combined_trace)
    assert post_snap_3["loaded_status"] == "TIMEOUT"
    assert post_snap_3["loaded_success"] is False
    assert post_snap_3["loaded_complete"] is False
    assert post_snap_3["verified_status"] == "TIMEOUT"
    assert post_snap_3["verified_success"] is False
    assert post_snap_3["read_blocked"] is True

    # 3c. Post-replace confirmation race (os.replace finishes BEFORE deadline, worker pauses at os.write(confirm_fd),
    #     close() returns TIMEOUT with BOTH unlink() and abort-marker writes blocked, then worker attempts real os.write):
    confirm_race_trace = tmp_path / "confirm-write-race.jsonl"
    confirm_race_receipt_file = collector_receipt_path(confirm_race_trace)
    reached_confirm_write_3c = threading.Event()
    allow_confirm_write_3c = threading.Event()
    finished_confirm_write_3c = threading.Event()
    release_cleanup_3c = threading.Event()
    real_os_write = os.write
    confirm_fd_3c: list[int] = []
    snapshots_3c: list[dict[str, object]] = []

    def _os_write_3c(fd: int, data: bytes | memoryview) -> int:
        if fd in confirm_fd_3c:
            reached_confirm_write_3c.set()
            assert allow_confirm_write_3c.wait(timeout=2.0) is True
            try:
                return real_os_write(fd, data)
            finally:
                snapshots_3c.append(_verify_in_fresh_reader_process(confirm_race_trace))
                finished_confirm_write_3c.set()
        return real_os_write(fd, data)

    def _unlink_3c(self_path: Path, missing_ok: bool = False) -> None:
        if self_path.parent == tmp_path and (
            ".tmp-" in self_path.name or self_path.name.endswith(".confirmed.json")
        ):
            assert release_cleanup_3c.wait(timeout=2.0) is True
        real_unlink(self_path, missing_ok=missing_ok)

    def _write_aborted_3c(target_file: Path, receipt_obj: CollectorReceipt) -> None:
        if target_file in {
            confirm_race_receipt_file,
            collector_abort_marker_path(confirm_race_trace),
        }:
            assert release_cleanup_3c.wait(timeout=2.0) is True
        real_write_aborted(target_file, receipt_obj)

    monkeypatch.setattr(os, "write", _os_write_3c)
    monkeypatch.setattr(Path, "unlink", _unlink_3c)
    monkeypatch.setattr(
        vllm_admission_mod, "_write_aborted_receipt_direct", _write_aborted_3c
    )

    coll_3c = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        log_path=confirm_race_trace,
        writer_batch_size=1,
    )
    assert coll_3c.start_writer() is True
    assert coll_3c._confirm_fd is not None
    confirm_fd_3c.append(coll_3c._confirm_fd)
    coll_3c.record_queued(
        request_id="req-comb-3c",
        external_request_id="ext-comb-3c",
        engine_request_id="eng-comb-3c",
        monotonic_ns=35_000,
        native_queued_ns=35_000,
        log_stats_enabled=True,
    )
    assert coll_3c.wait_for_writer(timeout_s=1.0) is True

    r_3c = coll_3c.close(timeout_s=0.02)
    assert reached_confirm_write_3c.is_set() is True
    assert r_3c.flush_status == "TIMEOUT"
    assert r_3c.success is False
    assert r_3c.complete is False

    allow_confirm_write_3c.set()
    assert finished_confirm_write_3c.wait(timeout=2.0) is True
    assert len(snapshots_3c) == 1
    snap_3c = snapshots_3c[0]
    assert snap_3c["raw_abort_exists"] is False
    assert snap_3c["confirm_size"] == 0
    assert snap_3c["loaded_status"] == "INCOMPLETE"
    assert snap_3c["loaded_success"] is False
    assert snap_3c["loaded_complete"] is False
    assert snap_3c["loaded_healthy"] is False
    assert snap_3c["verified_status"] == "INCOMPLETE"
    assert snap_3c["verified_success"] is False
    assert snap_3c["verified_complete"] is False
    assert snap_3c["verified_healthy"] is False
    assert snap_3c["read_blocked"] is True

    release_cleanup_3c.set()
    monkeypatch.setattr(os, "write", real_os_write)
    monkeypatch.setattr(Path, "unlink", real_unlink)
    monkeypatch.setattr(
        vllm_admission_mod, "_write_aborted_receipt_direct", real_write_aborted
    )

    # 4. Extreme subprocess crash counterexample:
    #    Worker pauses before os.replace(), close() times out, BOTH unlink() AND _write_aborted_receipt_direct()
    #    are blocked, and the worker executes real os.replace() followed immediately by os._exit(1)
    #    before ANY abort marker can be written to disk!
    extreme_crash_trace = tmp_path / "extreme-crash-no-abort-marker.jsonl"
    extreme_code = f"""
import os, sys, threading
from pathlib import Path
sys.path.insert(0, {str(repo_root / "src")!r})
import paper1.vllm_admission as mod
from paper1.vllm_admission import VllmAdmissionCollector, collector_receipt_path

trace = Path({str(extreme_crash_trace)!r})
receipt_file = collector_receipt_path(trace)
real_replace = os.replace
real_unlink = Path.unlink
real_write_aborted = mod._write_aborted_receipt_direct
reached_replace = threading.Event()
close_done = threading.Event()
block_forever = threading.Event()

def _hook_replace(src, dst):
    if Path(dst) == receipt_file and ".tmp-" in Path(src).name:
        reached_replace.set()
        close_done.wait(timeout=2.0)
        real_replace(src, dst)
        os._exit(1)
    return real_replace(src, dst)

def _hook_unlink(self_path, missing_ok=False):
    if ".tmp-" in self_path.name or self_path.name.endswith(".confirmed.json"):
        block_forever.wait(timeout=5.0)
    return real_unlink(self_path, missing_ok=missing_ok)

def _hook_write_aborted(target_file, receipt_obj):
    block_forever.wait(timeout=5.0)
    return real_write_aborted(target_file, receipt_obj)

os.replace = _hook_replace
Path.unlink = _hook_unlink
mod._write_aborted_receipt_direct = _hook_write_aborted

coll = VllmAdmissionCollector(
    clock_domain_id="mono-node-01",
    enabled=True,
    log_path=trace,
    writer_batch_size=1,
)
assert coll.start_writer() is True
coll.record_queued(
    request_id="req-extreme",
    external_request_id="ext-extreme",
    engine_request_id="eng-extreme",
    monotonic_ns=40_000,
    native_queued_ns=40_000,
    log_stats_enabled=True,
)
assert coll.wait_for_writer(timeout_s=1.0) is True
r = coll.close(timeout_s=0.02)
assert r.flush_status == "TIMEOUT"
assert r.success is False
close_done.set()
threading.Event().wait(timeout=2.0)
os._exit(2)
"""
    proc_extreme = subprocess.run(
        [sys.executable, "-c", extreme_code],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert proc_extreme.returncode == 1, (
        f"Unexpected returncode={proc_extreme.returncode}, stderr={proc_extreme.stderr}"
    )

    extreme_snap = _verify_in_fresh_reader_process(extreme_crash_trace)
    assert extreme_snap["raw_abort_exists"] is False
    assert extreme_snap["confirm_size"] == 0
    assert extreme_snap["loaded_success"] is False
    assert extreme_snap["loaded_complete"] is False
    assert extreme_snap["loaded_healthy"] is False
    assert extreme_snap["verified_success"] is False
    assert extreme_snap["verified_complete"] is False
    assert extreme_snap["verified_healthy"] is False
    assert extreme_snap["read_blocked"] is True

    # 5. Direct invariant check: even if <log_path>.receipt.json has a valid COMPLETE payload with matching
    #    SHA-256 and <log_path>.aborted.json does NOT exist, a fresh reader must treat the trace as INCOMPLETE
    #    whenever <log_path>.confirmed.json is missing, 0-byte empty, corrupted, or mismatched.
    unconfirmed_trace = tmp_path / "unconfirmed-complete.jsonl"
    coll_ok = VllmAdmissionCollector(
        clock_domain_id="mono-node-01",
        enabled=True,
        log_path=unconfirmed_trace,
        writer_batch_size=1,
    )
    assert coll_ok.start_writer() is True
    coll_ok.record_queued(
        request_id="req-ok",
        external_request_id="ext-ok",
        engine_request_id="eng-ok",
        monotonic_ns=50_000,
        native_queued_ns=50_000,
        log_stats_enabled=True,
    )
    assert coll_ok.wait_for_writer(timeout_s=1.0) is True
    r_ok = coll_ok.close(timeout_s=1.0)
    assert r_ok.success is True
    confirm_file = collector_confirm_marker_path(unconfirmed_trace)
    valid_confirm_bytes = confirm_file.read_bytes()
    assert len(valid_confirm_bytes) > 0
    assert _verify_in_fresh_reader_process(unconfirmed_trace)["verified_success"] is True

    # (5a) 0-byte empty confirm marker (left when confirm_fd is closed on timeout or abrupt exit)
    confirm_file.write_bytes(b"")
    snap_empty_confirm = _verify_in_fresh_reader_process(unconfirmed_trace)
    assert snap_empty_confirm["loaded_status"] == "INCOMPLETE"
    assert snap_empty_confirm["loaded_success"] is False
    assert snap_empty_confirm["loaded_complete"] is False
    assert snap_empty_confirm["verified_status"] == "INCOMPLETE"
    assert snap_empty_confirm["verified_success"] is False
    assert snap_empty_confirm["read_blocked"] is True

    # (5b) Missing confirm marker
    confirm_file.unlink()
    snap_missing_confirm = _verify_in_fresh_reader_process(unconfirmed_trace)
    assert snap_missing_confirm["loaded_status"] == "INCOMPLETE"
    assert snap_missing_confirm["loaded_success"] is False
    assert snap_missing_confirm["loaded_complete"] is False
    assert snap_missing_confirm["verified_status"] == "INCOMPLETE"
    assert snap_missing_confirm["verified_success"] is False
    assert snap_missing_confirm["read_blocked"] is True

    # (5c) Mismatched confirm marker (e.g. different trace_sha256)
    bad_confirm = json.loads(valid_confirm_bytes.decode("utf-8"))
    bad_confirm["trace_sha256"] = "f" * 64
    confirm_file.write_text(json.dumps(bad_confirm), encoding="utf-8")
    snap_mismatch_confirm = _verify_in_fresh_reader_process(unconfirmed_trace)
    assert snap_mismatch_confirm["loaded_status"] == "INCOMPLETE"
    assert snap_mismatch_confirm["loaded_success"] is False
    assert snap_mismatch_confirm["loaded_complete"] is False
    assert snap_mismatch_confirm["verified_status"] == "INCOMPLETE"
    assert snap_mismatch_confirm["verified_success"] is False
    assert snap_mismatch_confirm["read_blocked"] is True

    # (5d) Corrupted JSON confirm marker
    confirm_file.write_bytes(b"{corrupted-json\n")
    snap_corrupt_confirm = _verify_in_fresh_reader_process(unconfirmed_trace)
    assert snap_corrupt_confirm["loaded_status"] == "INCOMPLETE"
    assert snap_corrupt_confirm["loaded_success"] is False
    assert snap_corrupt_confirm["loaded_complete"] is False
    assert snap_corrupt_confirm["verified_status"] == "INCOMPLETE"
    assert snap_corrupt_confirm["verified_success"] is False
    assert snap_corrupt_confirm["read_blocked"] is True

    # Restoring the valid confirm marker restores verification
    confirm_file.write_bytes(valid_confirm_bytes)
    assert _verify_in_fresh_reader_process(unconfirmed_trace)["verified_success"] is True



def test_t4_counterexample_ghost_running_id_rejected() -> None:
    """Injecting an unknown/unregistered engine ID into running_ids must fail validation and join_state."""
    base_events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    rows = request_fixture("a", "b", "c")
    cfg = config_fixture()

    ghost_engine_id = "chatcmpl-ghost-running-99"
    mutated_events: list[AdmissionEvent] = []
    injected = False
    for ev in base_events:
        if ev.decision_id == "dec-0001":
            # Append ghost ID to running_ids on joint decision dec-0001
            mutated_events.append(
                replace(ev, running_ids=(*ev.running_ids, ghost_engine_id))
            )
            injected = True
        else:
            mutated_events.append(ev)
    assert injected is True

    report = validate_admission_trace(tuple(mutated_events), rows, cfg)
    assert report.valid is False
    assert report.status == "INVALID"
    assert (
        "GHOST_RUNNING_ID" in report.errors
        or "INCONSISTENT_POST_DECISION_STATE" in report.errors
    )

    joined = join_state(rows, report)
    assert len(joined) == 3
    for req in joined:
        assert req.state_qualified is False
        assert req.C_adm is None
        assert req.Q_adm is None
        assert "TRACE_INVALID" in req.disqualification_reasons


def test_t4_counterexample_ghost_waiting_id_rejected() -> None:
    """Injecting an unknown/unregistered engine ID into waiting_ids must fail validation and join_state."""
    base_events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    rows = request_fixture("a", "b", "c")
    cfg = config_fixture()

    ghost_waiting_id = "chatcmpl-ghost-waiting-88"
    mutated_events: list[AdmissionEvent] = []
    injected = False
    for ev in base_events:
        if ev.decision_id == "dec-0001":
            mutated_events.append(
                replace(ev, waiting_ids=(*ev.waiting_ids, ghost_waiting_id))
            )
            injected = True
        else:
            mutated_events.append(ev)
    assert injected is True

    report = validate_admission_trace(tuple(mutated_events), rows, cfg)
    assert report.valid is False
    assert report.status == "INVALID"
    assert (
        "GHOST_WAITING_ID" in report.errors
        or "INCONSISTENT_POST_DECISION_STATE" in report.errors
    )

    joined = join_state(rows, report)
    assert len(joined) == 3
    for req in joined:
        assert req.state_qualified is False
        assert req.C_adm is None
        assert req.Q_adm is None
        assert "TRACE_INVALID" in req.disqualification_reasons


@pytest.mark.parametrize(
    "illegal_event_kind,pre_status",
    [
        ("PREEMPTED", "RUNNING"),
        ("READMITTED", "WAITING"),
        ("FIRST_SCHEDULED", "WAITING"),
        ("COMPLETED", "RUNNING"),
        ("CANCELLED", "RUNNING"),
    ],
)
def test_t4_counterexample_post_terminal_transitions_rejected(
    illegal_event_kind: str,
    pre_status: str,
) -> None:
    """Any event occurring after a request has completed or cancelled must be rejected."""
    base_events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    rows = request_fixture("a", "b", "c")
    cfg = config_fixture()

    comp_ev = next(
        e for e in base_events if e.request_id == "a" and e.event_kind == "COMPLETED"
    )

    post_terminal_ev = AdmissionEvent(
        request_id="a",
        engine_request_id=comp_ev.engine_request_id,
        event_kind=illegal_event_kind,
        decision_id="dec-post-term"
        if illegal_event_kind in {"FIRST_SCHEDULED", "READMITTED"}
        else None,
        monotonic_ns=comp_ev.monotonic_ns + 5_000_000,
        clock_domain_id=comp_ev.clock_domain_id,
        running_ids=(comp_ev.engine_request_id,) if pre_status == "RUNNING" else (),
        waiting_ids=() if pre_status == "RUNNING" else (comp_ev.engine_request_id,),
        preempted_ids=()
        if illegal_event_kind != "PREEMPTED"
        else (comp_ev.engine_request_id,),
        terminal_reason="length"
        if illegal_event_kind in {"COMPLETED", "CANCELLED"}
        else None,
        external_request_id=comp_ev.external_request_id,
        native_scheduled_ns=comp_ev.monotonic_ns + 5_000_000
        if illegal_event_kind in {"FIRST_SCHEDULED", "READMITTED"}
        else None,
        pre_finish_status=pre_status
        if illegal_event_kind in {"COMPLETED", "CANCELLED"}
        else None,
        log_stats_enabled=True,
    )

    mutated = [*base_events, post_terminal_ev]
    report = validate_admission_trace(tuple(mutated), rows, cfg)
    assert report.valid is False
    assert (
        "TRANSITION_AFTER_TERMINAL" in report.errors
        or "ILLEGAL_STATE_TRANSITION" in report.errors
        or "DUPLICATE_TERMINAL_EVENT" in report.errors
        or "DUPLICATE_FIRST_ADMISSION" in report.errors
    )

    joined = join_state(rows, report)
    for req in joined:
        assert req.state_qualified is False
        assert req.C_adm is None
        assert req.Q_adm is None
        assert "TRACE_INVALID" in req.disqualification_reasons


def test_t4_counterexample_premature_readmission_and_invalid_preemption_rejected() -> None:
    """READMITTED without prior PREEMPTED and PREEMPTED without currently RUNNING must be rejected."""
    base_events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    rows = request_fixture("a", "b", "c")
    cfg = config_fixture()

    # Case 4a: Request "a" is scheduled (RUNNING). Inject READMITTED without an intervening PREEMPTED.
    first_a_idx = next(
        i
        for i, e in enumerate(base_events)
        if e.request_id == "a" and e.event_kind == "FIRST_SCHEDULED"
    )
    first_a_ev = base_events[first_a_idx]
    premature_readmit = AdmissionEvent(
        request_id="a",
        engine_request_id=first_a_ev.engine_request_id,
        event_kind="READMITTED",
        decision_id="dec-premature",
        monotonic_ns=first_a_ev.monotonic_ns + 1_000_000,
        clock_domain_id=first_a_ev.clock_domain_id,
        running_ids=first_a_ev.running_ids,
        waiting_ids=first_a_ev.waiting_ids,
        preempted_ids=(),
        terminal_reason=None,
        external_request_id=first_a_ev.external_request_id,
        native_scheduled_ns=first_a_ev.monotonic_ns + 1_000_000,
        log_stats_enabled=True,
    )
    events_4a = [
        *base_events[: first_a_idx + 1],
        premature_readmit,
        *base_events[first_a_idx + 1 :],
    ]
    report_4a = validate_admission_trace(tuple(events_4a), rows, cfg)
    assert report_4a.valid is False
    assert (
        "READMISSION_WITHOUT_PREEMPTION" in report_4a.errors
        or "PREMATURE_READMISSION" in report_4a.errors
        or "ILLEGAL_STATE_TRANSITION" in report_4a.errors
    )

    # Case 4b: Request "c" is WAITING (never admitted). Inject a PREEMPTED event for "c".
    preempt_c = AdmissionEvent(
        request_id="c",
        engine_request_id="chatcmpl-c-engine-2",
        event_kind="PREEMPTED",
        decision_id="dec-invalid-preempt",
        monotonic_ns=1_020_000_000,
        clock_domain_id="mono-node-01",
        running_ids=("chatcmpl-a-engine-0", "chatcmpl-b-engine-1"),
        waiting_ids=("chatcmpl-c-engine-2",),
        preempted_ids=("chatcmpl-c-engine-2",),
        terminal_reason=None,
        external_request_id="chatcmpl-c",
        log_stats_enabled=True,
    )
    events_4b = [*base_events[:5], preempt_c, *base_events[5:]]
    report_4b = validate_admission_trace(tuple(events_4b), rows, cfg)
    assert report_4b.valid is False
    assert (
        "INVALID_PREEMPTION" in report_4b.errors
        or "PREEMPTION_WITHOUT_RUNNING" in report_4b.errors
        or "ILLEGAL_STATE_TRANSITION" in report_4b.errors
    )


def test_t4_counterexample_lingering_request_id_rejected() -> None:
    """A completed or cancelled request that still appears in running_ids or waiting_ids must be rejected."""
    base_events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    rows = request_fixture("a", "b", "c")
    cfg = config_fixture()

    # In decision 2 ("c" is scheduled), request "a" has already completed.
    # Mutate decision 2's FIRST_SCHEDULED event so "a"'s engine ID lingers in running_ids.
    mutated_events: list[AdmissionEvent] = []
    injected = False
    for ev in base_events:
        if ev.decision_id == "dec-0002" and ev.event_kind == "FIRST_SCHEDULED":
            mutated_events.append(
                replace(ev, running_ids=(*ev.running_ids, "chatcmpl-a-engine-0"))
            )
            injected = True
        else:
            mutated_events.append(ev)
    assert injected is True

    report = validate_admission_trace(tuple(mutated_events), rows, cfg)
    assert report.valid is False
    assert (
        "LINGERING_TERMINATED_ID" in report.errors
        or "LINGERING_REQUEST_ID" in report.errors
        or "GHOST_RUNNING_ID" in report.errors
        or "INCONSISTENT_POST_DECISION_STATE" in report.errors
    )


def test_t4_counterexample_silent_disappearance_rejected() -> None:
    """An active running or waiting request that drops from snapshot without transition event must be rejected."""
    base_events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    rows = request_fixture("a", "b", "c")
    cfg = config_fixture()

    # In dec-0001, "a" and "b" were both admitted.
    # Mutate the event for "b" in dec-0001 so running_ids omits "a" (only has "b"),
    # while "a" was never completed, preempted, or cancelled.
    mutated_events: list[AdmissionEvent] = []
    injected = False
    for ev in base_events:
        if ev.decision_id == "dec-0001" and ev.request_id == "b":
            mutated_events.append(
                replace(ev, running_ids=("chatcmpl-b-engine-1",))
            )
            injected = True
        else:
            mutated_events.append(ev)
    assert injected is True

    report = validate_admission_trace(tuple(mutated_events), rows, cfg)
    assert report.valid is False
    assert (
        "SILENT_REQUEST_DISAPPEARANCE" in report.errors
        or "SILENT_ID_DISAPPEARANCE" in report.errors
        or "UNEXPLAINED_ID_DROPPED" in report.errors
        or "INCONSISTENT_POST_DECISION_STATE" in report.errors
    )


def test_t4_atomic_joint_decision_admissions_preemptions_and_resumptions() -> None:
    """Atomic evaluation of schedule step containing preemption, resumption, and new admission."""
    clock_domain = "mono-node-01"
    t0 = 1_000_000_000

    events: list[AdmissionEvent] = [
        # p, r, n queued
        AdmissionEvent(
            request_id="p",
            engine_request_id="eng-p",
            event_kind="QUEUED",
            decision_id=None,
            monotonic_ns=t0,
            clock_domain_id=clock_domain,
            running_ids=(),
            waiting_ids=("eng-p",),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="ext-p",
            native_queued_ns=t0,
            log_stats_enabled=True,
        ),
        AdmissionEvent(
            request_id="r",
            engine_request_id="eng-r",
            event_kind="QUEUED",
            decision_id=None,
            monotonic_ns=t0,
            clock_domain_id=clock_domain,
            running_ids=(),
            waiting_ids=("eng-p", "eng-r"),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="ext-r",
            native_queued_ns=t0,
            log_stats_enabled=True,
        ),
        AdmissionEvent(
            request_id="n",
            engine_request_id="eng-n",
            event_kind="QUEUED",
            decision_id=None,
            monotonic_ns=t0,
            clock_domain_id=clock_domain,
            running_ids=(),
            waiting_ids=("eng-p", "eng-r", "eng-n"),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="ext-n",
            native_queued_ns=t0,
            log_stats_enabled=True,
        ),
        # Initial schedule dec-00: "p" and "r" admitted
        AdmissionEvent(
            request_id="p",
            engine_request_id="eng-p",
            event_kind="FIRST_SCHEDULED",
            decision_id="dec-00",
            monotonic_ns=t0 + 5_000_000,
            clock_domain_id=clock_domain,
            running_ids=("eng-p", "eng-r"),
            waiting_ids=("eng-n",),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="ext-p",
            native_scheduled_ns=t0 + 5_000_000,
            log_stats_enabled=True,
        ),
        AdmissionEvent(
            request_id="r",
            engine_request_id="eng-r",
            event_kind="FIRST_SCHEDULED",
            decision_id="dec-00",
            monotonic_ns=t0 + 5_000_000,
            clock_domain_id=clock_domain,
            running_ids=("eng-p", "eng-r"),
            waiting_ids=("eng-n",),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="ext-r",
            native_scheduled_ns=t0 + 5_000_000,
            log_stats_enabled=True,
        ),
        # Intermediary step: "r" is preempted to waiting queue
        AdmissionEvent(
            request_id="r",
            engine_request_id="eng-r",
            event_kind="PREEMPTED",
            decision_id="dec-01p",
            monotonic_ns=t0 + 10_000_000,
            clock_domain_id=clock_domain,
            running_ids=("eng-p",),
            waiting_ids=("eng-r", "eng-n"),
            preempted_ids=("eng-r",),
            terminal_reason=None,
            external_request_id="ext-r",
            log_stats_enabled=True,
        ),
    ]

    # Atomic joint decision dec-joint:
    # 1. "p" is preempted (running -> waiting)
    # 2. "r" is readmitted (waiting -> running)
    # 3. "n" is first scheduled (waiting -> running)
    joint_snap_running = ("eng-r", "eng-n")
    joint_snap_waiting = ("eng-p",)
    joint_snap_preempted = ("eng-p",)
    joint_t = t0 + 20_000_000

    events.extend(
        [
            AdmissionEvent(
                request_id="p",
                engine_request_id="eng-p",
                event_kind="PREEMPTED",
                decision_id="dec-joint",
                monotonic_ns=joint_t,
                clock_domain_id=clock_domain,
                running_ids=joint_snap_running,
                waiting_ids=joint_snap_waiting,
                preempted_ids=joint_snap_preempted,
                terminal_reason=None,
                external_request_id="ext-p",
                log_stats_enabled=True,
            ),
            AdmissionEvent(
                request_id="r",
                engine_request_id="eng-r",
                event_kind="READMITTED",
                decision_id="dec-joint",
                monotonic_ns=joint_t,
                clock_domain_id=clock_domain,
                running_ids=joint_snap_running,
                waiting_ids=joint_snap_waiting,
                preempted_ids=joint_snap_preempted,
                terminal_reason=None,
                external_request_id="ext-r",
                native_scheduled_ns=joint_t,
                log_stats_enabled=True,
            ),
            AdmissionEvent(
                request_id="n",
                engine_request_id="eng-n",
                event_kind="FIRST_SCHEDULED",
                decision_id="dec-joint",
                monotonic_ns=joint_t,
                clock_domain_id=clock_domain,
                running_ids=joint_snap_running,
                waiting_ids=joint_snap_waiting,
                preempted_ids=joint_snap_preempted,
                terminal_reason=None,
                external_request_id="ext-n",
                native_scheduled_ns=joint_t,
                log_stats_enabled=True,
            ),
        ]
    )

    t_fin = t0 + 50_000_000
    events.extend(
        [
            AdmissionEvent(
                request_id="r",
                engine_request_id="eng-r",
                event_kind="COMPLETED",
                decision_id=None,
                monotonic_ns=t_fin,
                clock_domain_id=clock_domain,
                running_ids=("eng-n",),
                waiting_ids=("eng-p",),
                preempted_ids=(),
                terminal_reason="length",
                external_request_id="ext-r",
                native_output_envelope_ns=t_fin,
                pre_finish_status="RUNNING",
                log_stats_enabled=True,
            ),
            AdmissionEvent(
                request_id="n",
                engine_request_id="eng-n",
                event_kind="COMPLETED",
                decision_id=None,
                monotonic_ns=t_fin + 5_000_000,
                clock_domain_id=clock_domain,
                running_ids=(),
                waiting_ids=("eng-p",),
                preempted_ids=(),
                terminal_reason="length",
                external_request_id="ext-n",
                native_output_envelope_ns=t_fin + 5_000_000,
                pre_finish_status="RUNNING",
                log_stats_enabled=True,
            ),
            AdmissionEvent(
                request_id="p",
                engine_request_id="eng-p",
                event_kind="CANCELLED",
                decision_id=None,
                monotonic_ns=t_fin + 10_000_000,
                clock_domain_id=clock_domain,
                running_ids=(),
                waiting_ids=(),
                preempted_ids=(),
                terminal_reason="abort",
                external_request_id="ext-p",
                pre_finish_status="WAITING",
                log_stats_enabled=True,
            ),
        ]
    )

    rows = (
        RequestRow(
            request_id="p",
            response_id="ext-p",
            engine_request_id="eng-p",
            generation_mode=GenerationMode.NATURAL_EOS,
            output_tokens_max=32,
            output_tokens_actual=0,
            request_status=RequestStatus.CANCELLED,
            finish_reason="abort",
            api_queue_ms=5.0,
            api_ttft_after_schedule_ms=None,
            api_decode_ms=None,
        ),
        RequestRow(
            request_id="r",
            response_id="ext-r",
            engine_request_id="eng-r",
            generation_mode=GenerationMode.FIXED_LENGTH,
            output_tokens_max=32,
            output_tokens_actual=32,
            request_status=RequestStatus.COMPLETED,
            finish_reason="length",
            api_queue_ms=5.0,
            api_ttft_after_schedule_ms=15.0,
            api_decode_ms=30.0,
        ),
        RequestRow(
            request_id="n",
            response_id="ext-n",
            engine_request_id="eng-n",
            generation_mode=GenerationMode.FIXED_LENGTH,
            output_tokens_max=32,
            output_tokens_actual=32,
            request_status=RequestStatus.COMPLETED,
            finish_reason="length",
            api_queue_ms=20.0,
            api_ttft_after_schedule_ms=15.0,
            api_decode_ms=20.0,
        ),
    )

    report = validate_admission_trace(tuple(events), rows, config_fixture())
    assert report.valid is True
    assert report.first_admission["n"].C_adm == 2
    assert report.first_admission["n"].Q_adm == 1
    assert set(report.first_admission["n"].running_ids) == {"eng-r", "eng-n"}
    assert set(report.first_admission["n"].waiting_ids) == {"eng-p"}

    joined = {q.request_id: q for q in join_state(rows, report)}
    assert joined["n"].C_adm == 2
    assert joined["n"].Q_adm == 1
    assert joined["n"].state_qualified is True


def test_t4_preemption_double_counting_avoidance_queue_semantics() -> None:
    """Preempted requests are a subset of waiting_ids; Q_adm must be exactly len(waiting_ids)."""
    base_events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    rows = request_fixture("a", "b", "c")
    cfg = config_fixture()

    preempt_ev = AdmissionEvent(
        request_id="a",
        engine_request_id="chatcmpl-a-engine-0",
        event_kind="PREEMPTED",
        decision_id="dec-p",
        monotonic_ns=1_020_000_000,
        clock_domain_id="mono-node-01",
        running_ids=("chatcmpl-b-engine-1",),
        waiting_ids=("chatcmpl-a-engine-0", "chatcmpl-c-engine-2"),
        preempted_ids=("chatcmpl-a-engine-0",),  # Valid subset of waiting_ids
        terminal_reason=None,
        external_request_id="chatcmpl-a",
        log_stats_enabled=True,
    )
    readmit_ev = AdmissionEvent(
        request_id="a",
        engine_request_id="chatcmpl-a-engine-0",
        event_kind="READMITTED",
        decision_id="dec-r",
        monotonic_ns=1_025_000_000,
        clock_domain_id="mono-node-01",
        running_ids=("chatcmpl-a-engine-0", "chatcmpl-b-engine-1"),
        waiting_ids=("chatcmpl-c-engine-2",),
        preempted_ids=(),
        terminal_reason=None,
        external_request_id="chatcmpl-a",
        native_scheduled_ns=1_025_000_000,
        log_stats_enabled=True,
    )

    valid_events = [*base_events[:5], preempt_ev, readmit_ev, *base_events[5:]]
    report = validate_admission_trace(tuple(valid_events), rows, cfg)
    assert report.valid is True
    assert report.first_admission["a"].Q_adm == 1
    assert report.first_admission["b"].Q_adm == 1

    # Counterexample 8a: preempted_ids contains an ID that is NOT in waiting_ids
    orphan_preempt = replace(
        preempt_ev,
        preempted_ids=("chatcmpl-orphan-engine",),
    )
    bad_events_8a = [*base_events[:5], orphan_preempt, readmit_ev, *base_events[5:]]
    report_8a = validate_admission_trace(tuple(bad_events_8a), rows, cfg)
    assert report_8a.valid is False
    assert "INCONSISTENT_POST_DECISION_STATE" in report_8a.errors

    # Counterexample 8b: preempted_ids overlaps with running_ids
    overlap_preempt = replace(
        preempt_ev,
        preempted_ids=("chatcmpl-b-engine-1",),
    )
    bad_events_8b = [*base_events[:5], overlap_preempt, readmit_ev, *base_events[5:]]
    report_8b = validate_admission_trace(tuple(bad_events_8b), rows, cfg)
    assert report_8b.valid is False
    assert "INCONSISTENT_POST_DECISION_STATE" in report_8b.errors


def test_t4_counterexample_joint_decision_batch_clock_and_timestamp_validation() -> None:
    """Non-first events in joint decision batches (batch[1:]) must be strictly validated.

    Mutating clock_domain_id, monotonic_ns, or log_stats_enabled on batch[1]
    must trigger validation failure and fail closed in join_state.
    """
    base_events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    rows = request_fixture("a", "b", "c")
    cfg = config_fixture()

    batch_1_idx = next(
        i
        for i, e in enumerate(base_events)
        if e.decision_id == "dec-0001"
        and e.request_id == "b"
        and e.event_kind == "FIRST_SCHEDULED"
    )

    # Sub-case 1A: Foreign clock domain on batch[1] -> CLOCK_DOMAIN_MISMATCH
    mutated_clock = list(base_events)
    mutated_clock[batch_1_idx] = replace(
        mutated_clock[batch_1_idx],
        clock_domain_id="foreign-clock-domain-99",
    )
    rep_clock = validate_admission_trace(tuple(mutated_clock), rows, cfg)
    assert rep_clock.valid is False
    assert rep_clock.status == "INVALID"
    assert "CLOCK_DOMAIN_MISMATCH" in rep_clock.errors

    joined_clock = join_state(rows, rep_clock)
    assert len(joined_clock) == 3
    for req in joined_clock:
        assert req.state_qualified is False
        assert req.C_adm is None
        assert req.Q_adm is None
        assert "TRACE_INVALID" in req.disqualification_reasons

    # Sub-case 1B: Negative timestamp on batch[1] -> INVALID_TIMESTAMP
    mutated_ts_neg = list(base_events)
    mutated_ts_neg[batch_1_idx] = replace(
        mutated_ts_neg[batch_1_idx],
        monotonic_ns=-1,
    )
    rep_ts_neg = validate_admission_trace(tuple(mutated_ts_neg), rows, cfg)
    assert rep_ts_neg.valid is False
    assert rep_ts_neg.status == "INVALID"
    assert "INVALID_TIMESTAMP" in rep_ts_neg.errors

    joined_ts_neg = join_state(rows, rep_ts_neg)
    assert len(joined_ts_neg) == 3
    for req in joined_ts_neg:
        assert req.state_qualified is False
        assert req.C_adm is None
        assert req.Q_adm is None
        assert "TRACE_INVALID" in req.disqualification_reasons

    # Sub-case 1C: Non-integer timestamp on batch[1] -> INVALID_TIMESTAMP
    mutated_ts_type = list(base_events)
    mutated_ts_type[batch_1_idx] = replace(
        mutated_ts_type[batch_1_idx],
        monotonic_ns="bad-timestamp-string",
    )
    rep_ts_type = validate_admission_trace(tuple(mutated_ts_type), rows, cfg)
    assert rep_ts_type.valid is False
    assert rep_ts_type.status == "INVALID"
    assert "INVALID_TIMESTAMP" in rep_ts_type.errors

    joined_ts_type = join_state(rows, rep_ts_type)
    assert len(joined_ts_type) == 3
    for req in joined_ts_type:
        assert req.state_qualified is False
        assert req.C_adm is None
        assert req.Q_adm is None
        assert "TRACE_INVALID" in req.disqualification_reasons

    # Sub-case 1D: Missing log_stats on batch[1] -> MISSING_LOG_STATS
    mutated_log = list(base_events)
    mutated_log[batch_1_idx] = replace(
        mutated_log[batch_1_idx],
        log_stats_enabled=False,
    )
    rep_log = validate_admission_trace(tuple(mutated_log), rows, cfg)
    assert rep_log.valid is False
    assert rep_log.status == "INVALID"
    assert "MISSING_LOG_STATS" in rep_log.errors

    joined_log = join_state(rows, rep_log)
    assert len(joined_log) == 3
    for req in joined_log:
        assert req.state_qualified is False
        assert req.C_adm is None
        assert req.Q_adm is None
        assert "TRACE_INVALID" in req.disqualification_reasons


def test_t4_counterexample_spurious_preempted_id_rejected() -> None:
    """Injecting a waiting but non-preempted request into preempted_ids must fail validation and join_state."""
    base_events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    rows = request_fixture("a", "b", "c")
    cfg = config_fixture()

    # Sub-case 2A: Spurious preempted ID in PREEMPTED event snapshot
    preempt_ev_spurious = AdmissionEvent(
        request_id="a",
        engine_request_id="chatcmpl-a-engine-0",
        event_kind="PREEMPTED",
        decision_id="dec-p",
        monotonic_ns=1_020_000_000,
        clock_domain_id="mono-node-01",
        running_ids=("chatcmpl-b-engine-1",),
        waiting_ids=("chatcmpl-a-engine-0", "chatcmpl-c-engine-2"),
        preempted_ids=("chatcmpl-a-engine-0", "chatcmpl-c-engine-2"),  # "c" is spurious!
        terminal_reason=None,
        external_request_id="chatcmpl-a",
        log_stats_enabled=True,
    )
    readmit_ev = AdmissionEvent(
        request_id="a",
        engine_request_id="chatcmpl-a-engine-0",
        event_kind="READMITTED",
        decision_id="dec-r",
        monotonic_ns=1_025_000_000,
        clock_domain_id="mono-node-01",
        running_ids=("chatcmpl-a-engine-0", "chatcmpl-b-engine-1"),
        waiting_ids=("chatcmpl-c-engine-2",),
        preempted_ids=(),
        terminal_reason=None,
        external_request_id="chatcmpl-a",
        native_scheduled_ns=1_025_000_000,
        log_stats_enabled=True,
    )
    trace_2a = [*base_events[:5], preempt_ev_spurious, readmit_ev, *base_events[5:]]
    report_2a = validate_admission_trace(tuple(trace_2a), rows, cfg)

    assert report_2a.valid is False
    assert report_2a.status == "INVALID"
    assert (
        "GHOST_PREEMPTED_ID" in report_2a.errors
        or "INCONSISTENT_POST_DECISION_STATE" in report_2a.errors
    )

    joined_2a = join_state(rows, report_2a)
    assert len(joined_2a) == 3
    for req in joined_2a:
        assert req.state_qualified is False
        assert req.C_adm is None
        assert req.Q_adm is None
        assert "TRACE_INVALID" in req.disqualification_reasons

    # Sub-case 2B: Spurious preempted ID in READMITTED event snapshot
    preempt_ev_clean = replace(
        preempt_ev_spurious,
        preempted_ids=("chatcmpl-a-engine-0",),
    )
    readmit_ev_spurious = replace(
        readmit_ev,
        preempted_ids=("chatcmpl-c-engine-2",),  # "c" is spurious!
    )
    trace_2b = [*base_events[:5], preempt_ev_clean, readmit_ev_spurious, *base_events[5:]]
    report_2b = validate_admission_trace(tuple(trace_2b), rows, cfg)

    assert report_2b.valid is False
    assert report_2b.status == "INVALID"
    assert (
        "GHOST_PREEMPTED_ID" in report_2b.errors
        or "INCONSISTENT_POST_DECISION_STATE" in report_2b.errors
    )

    joined_2b = join_state(rows, report_2b)
    assert len(joined_2b) == 3
    for req in joined_2b:
        assert req.state_qualified is False
        assert req.C_adm is None
        assert req.Q_adm is None
        assert "TRACE_INVALID" in req.disqualification_reasons

    # Sub-case 2C: Silent disappearance of preempted request from preempted_ids
    preempt_ev_omitted = replace(
        preempt_ev_clean,
        preempted_ids=(),  # "a" is preempted in sim, but omitted from snapshot!
    )
    trace_2c = [*base_events[:5], preempt_ev_omitted, readmit_ev, *base_events[5:]]
    report_2c = validate_admission_trace(tuple(trace_2c), rows, cfg)

    assert report_2c.valid is False
    assert report_2c.status == "INVALID"
    assert (
        "SILENT_PREEMPTION_DISAPPEARANCE" in report_2c.errors
        or "INCONSISTENT_POST_DECISION_STATE" in report_2c.errors
    )

    joined_2c = join_state(rows, report_2c)
    assert len(joined_2c) == 3
    for req in joined_2c:
        assert req.state_qualified is False
        assert req.C_adm is None
        assert req.Q_adm is None
        assert "TRACE_INVALID" in req.disqualification_reasons


def test_t4_real_scheduler_replay_synthetic_preemption_cancellation_and_background_requests(
    tmp_path: Path,
) -> None:
    """Replay against real patched vLLM 0.25.0 Scheduler covering multi-request lifecycle.

    Verifies R1–R4 acceptance criteria:
    - Synthetic queueing across multiple concurrent requests.
    - Simultaneous/joint admissions under shared decision_id (client_1, client_2, bg).
    - Untagged background/warm-up request tracked through whole-engine membership.
    - Queued cancellation (client_cq cancelled before first admission).
    - Preemption + readmission (client_2 preempted, re-queued, readmitted).
    - Running cancellation (client_cr admitted, then cancelled while running).
    - Natural completion (client_1, client_2, bg complete upon reaching max_tokens).
    - State qualification via join_state with exact C_adm and Q_adm.
    - Fail-closed qualification when real trace events are corrupted.
    """
    repo_root = Path(__file__).resolve().parents[1]
    upstream_dir = (
        repo_root / "inputs" / "upstream" / "vllm-0.25.0-702f4814-source"
    )
    patch_path = (
        repo_root / "experiments" / "patches" / "vllm-0.25.0-admission.patch"
    )
    prep = prepare_vllm_abc_sources(
        upstream_dir=upstream_dir,
        patch_path=patch_path,
        destination=tmp_path / "abc-trees",
    )

    trace_path = tmp_path / "real-scheduler-replay-events.jsonl"
    with load_patched_vllm_scheduler_harness(prep.c_root) as harness:
        coll = VllmAdmissionCollector(
            clock_domain_id="mono-node-01",
            enabled=True,
            log_path=trace_path,
            writer_batch_size=1,
        )
        sched = harness.create_scheduler(
            max_num_seqs=3,
            log_stats=True,
            collector=coll,
        )

        req1 = harness.create_request(
            "chatcmpl-c1-0", external_req_id="chatcmpl-c1", max_tokens=2
        )
        req2 = harness.create_request(
            "chatcmpl-c2-0", external_req_id="chatcmpl-c2", max_tokens=2
        )
        req_bg = harness.create_request(
            "chatcmpl-bg-0", external_req_id="chatcmpl-bg", max_tokens=2
        )
        req3_cq = harness.create_request(
            "chatcmpl-cq-0", external_req_id="chatcmpl-cq", max_tokens=2
        )
        req4_cr = harness.create_request(
            "chatcmpl-cr-0", external_req_id="chatcmpl-cr", max_tokens=2
        )

        # 1. Enqueue client_1, client_2, background, and client_cq
        sched.add_request(req1)
        sched.add_request(req2)
        sched.add_request(req_bg)
        sched.add_request(req3_cq)

        # 2. Step 1: Simultaneous admission of req1, req2, req_bg (C=3, Q=1)
        out1 = sched.schedule()
        assert len(sched.running) == 3
        assert len(sched.waiting) == 1
        model_out1 = harness.make_model_output(
            out1,
            token_by_req={
                "chatcmpl-c1-0": [10],
                "chatcmpl-c2-0": [20],
                "chatcmpl-bg-0": [30],
            },
        )
        sched.update_from_output(out1, model_out1)

        # 3. Queued cancellation: abort req3_cq while in waiting queue
        sched.finish_requests(
            "chatcmpl-cq-0", harness.RequestStatus.FINISHED_ABORTED
        )
        assert len(sched.waiting) == 0

        # 4. Preemption: preempt req2 into waiting
        import time

        sched.running.remove(req2)
        sched._preempt_request(req2, time.monotonic())
        assert len(sched.running) == 2
        assert len(sched.waiting) == 1

        # 5. Enqueue req4_cr
        sched.add_request(req4_cr)
        assert len(sched.waiting) == 2

        # 6. Step 2: Readmit req2 (resumed requests prioritized), reaches 3 running
        out2 = sched.schedule()
        assert len(sched.running) == 3
        assert len(sched.waiting) == 1
        model_out2 = harness.make_model_output(
            out2,
            token_by_req={
                "chatcmpl-c1-0": [11],
                "chatcmpl-c2-0": [21],
                "chatcmpl-bg-0": [31],
            },
        )
        sched.update_from_output(out2, model_out2)
        # req1 and req_bg completed natural execution (2 tokens reached)

        # 7. Step 3: Schedule remaining waiting req4_cr alongside running req2
        out3 = sched.schedule()
        model_out3 = harness.make_model_output(
            out3,
            token_by_req={
                "chatcmpl-c2-0": [22],
                "chatcmpl-cr-0": [40],
            },
        )
        sched.update_from_output(out3, model_out3)
        # req2 completed natural execution (2 tokens reached)

        # 8. Running cancellation: abort req4_cr while running
        sched.finish_requests(
            "chatcmpl-cr-0", harness.RequestStatus.FINISHED_ABORTED
        )

        assert coll.wait_for_writer(timeout_s=5.0) is True
        sched.shutdown()

    events = VllmAdmissionCollector.read_jsonl_events(trace_path)
    assert len(events) == 16

    # Extract native durations for parity matching in request rows
    def _get_timing(eid: str) -> tuple[float, float]:
        q = next(
            e
            for e in events
            if e.engine_request_id == eid and e.event_kind == "QUEUED"
        )
        fs = next(
            (
                e
                for e in events
                if e.engine_request_id == eid
                and e.event_kind == "FIRST_SCHEDULED"
            ),
            None,
        )
        term = next(
            (
                e
                for e in events
                if e.engine_request_id == eid
                and e.event_kind in {"COMPLETED", "CANCELLED"}
            ),
            None,
        )
        w_ms = (
            (fs.native_scheduled_ns - q.native_queued_ns) / 1e6
            if (fs and fs.native_scheduled_ns and q.native_queued_ns)
            else 0.0
        )
        s_ms = (
            (term.native_output_envelope_ns - fs.native_scheduled_ns) / 1e6
            if (
                fs
                and term
                and fs.native_scheduled_ns
                and term.native_output_envelope_ns
            )
            else 0.0
        )
        return w_ms, s_ms

    w1, s1 = _get_timing("chatcmpl-c1-0")
    w2, s2 = _get_timing("chatcmpl-c2-0")
    w_cr, _ = _get_timing("chatcmpl-cr-0")

    rows = (
        RequestRow(
            request_id="client_1",
            response_id="chatcmpl-c1",
            engine_request_id="chatcmpl-c1-0",
            generation_mode=GenerationMode.FIXED_LENGTH,
            output_tokens_max=2,
            output_tokens_actual=2,
            request_status=RequestStatus.COMPLETED,
            finish_reason="length",
            api_queue_ms=w1,
            api_ttft_after_schedule_ms=s1 / 2.0,
            api_decode_ms=s1 / 2.0,
        ),
        RequestRow(
            request_id="client_2",
            response_id="chatcmpl-c2",
            engine_request_id="chatcmpl-c2-0",
            generation_mode=GenerationMode.FIXED_LENGTH,
            output_tokens_max=2,
            output_tokens_actual=2,
            request_status=RequestStatus.COMPLETED,
            finish_reason="length",
            api_queue_ms=w2,
            api_ttft_after_schedule_ms=s2 / 2.0,
            api_decode_ms=s2 / 2.0,
        ),
        RequestRow(
            request_id="client_cq",
            response_id="chatcmpl-cq",
            engine_request_id="chatcmpl-cq-0",
            generation_mode=GenerationMode.FIXED_LENGTH,
            output_tokens_max=2,
            output_tokens_actual=0,
            request_status=RequestStatus.CANCELLED,
            finish_reason="abort",
        ),
        RequestRow(
            request_id="client_cr",
            response_id="chatcmpl-cr",
            engine_request_id="chatcmpl-cr-0",
            generation_mode=GenerationMode.FIXED_LENGTH,
            output_tokens_max=2,
            output_tokens_actual=1,
            request_status=RequestStatus.CANCELLED,
            finish_reason="abort",
            api_queue_ms=w_cr,
            api_ttft_after_schedule_ms=10.0,
            api_decode_ms=10.0,
        ),
    )

    cfg = AdmissionConfig(
        clock_domain_id="mono-node-01",
        max_num_seqs=3,
        require_log_stats=True,
        upstream_tree_sha256=prep.a_tree_sha256,
        patched_b_tree_sha256=prep.b_tree_sha256,
        patched_c_tree_sha256=prep.c_tree_sha256,
    )

    # Pristine real trace must be valid with zero errors
    report = validate_admission_trace(events, rows, cfg)
    assert report.valid is True
    assert report.status == "VALID"
    assert report.errors == ()

    joined = join_state(rows, report)
    assert len(joined) == 4

    by_id = {q.request_id: q for q in joined}

    # client_1 was admitted in Step 1 (running=3, waiting=1) and completed naturally
    assert by_id["client_1"].state_qualified is True
    assert by_id["client_1"].C_adm == 3
    assert by_id["client_1"].Q_adm == 1
    assert by_id["client_1"].disqualification_reasons == ()

    # client_2 was admitted in Step 1 (running=3, waiting=1), preempted, readmitted, completed
    assert by_id["client_2"].state_qualified is True
    assert by_id["client_2"].C_adm == 3
    assert by_id["client_2"].Q_adm == 1
    assert by_id["client_2"].disqualification_reasons == ()

    # client_cq was cancelled while queued (never scheduled) -> unadmitted, C_adm=None, Q_adm=None
    assert by_id["client_cq"].state_qualified is False
    assert by_id["client_cq"].C_adm is None
    assert by_id["client_cq"].Q_adm is None
    assert "MISSING_ADMISSION_JOIN" in by_id["client_cq"].disqualification_reasons

    # client_cr was admitted in Step 3 (running=1, waiting=0), then cancelled -> preserves snapshot
    assert by_id["client_cr"].state_qualified is False
    assert by_id["client_cr"].C_adm == 1
    assert by_id["client_cr"].Q_adm == 0
    assert "FIXED_LENGTH_SHORTFALL" in by_id["client_cr"].disqualification_reasons

    # Adversarial corruption check 1: Injecting a ghost running ID into the real trace
    bad_events_ghost_running = list(events)
    bad_events_ghost_running[4] = replace(
        bad_events_ghost_running[4],
        running_ids=(*bad_events_ghost_running[4].running_ids, "ghost-runner"),
    )
    rep_ghost = validate_admission_trace(
        tuple(bad_events_ghost_running), rows, cfg
    )
    assert rep_ghost.valid is False
    assert "GHOST_RUNNING_ID" in rep_ghost.errors
    for q in join_state(rows, rep_ghost):
        assert q.state_qualified is False
        assert q.C_adm is None
        assert q.Q_adm is None
        assert "TRACE_INVALID" in q.disqualification_reasons

    # Adversarial corruption check 2: Injecting a ghost waiting ID into the real trace
    bad_events_ghost_waiting = list(events)
    bad_events_ghost_waiting[4] = replace(
        bad_events_ghost_waiting[4],
        waiting_ids=(*bad_events_ghost_waiting[4].waiting_ids, "ghost-waiter"),
    )
    rep_wait = validate_admission_trace(
        tuple(bad_events_ghost_waiting), rows, cfg
    )
    assert rep_wait.valid is False
    assert "GHOST_WAITING_ID" in rep_wait.errors
    for q in join_state(rows, rep_wait):
        assert q.state_qualified is False
        assert q.C_adm is None
        assert q.Q_adm is None
        assert "TRACE_INVALID" in q.disqualification_reasons

    # Adversarial corruption check 3: Corrupting standalone PREEMPTED (decision_id=None) at index 8
    assert events[8].event_kind == "PREEMPTED"
    assert events[8].decision_id is None
    for mut_field, mut_val, expected_err in (
        ("preempted_ids", (), "INCONSISTENT_POST_DECISION_STATE"),
        (
            "preempted_ids",
            ("chatcmpl-c2-0", "chatcmpl-c1-0"),
            "INCONSISTENT_POST_DECISION_STATE",
        ),
        (
            "running_ids",
            ("chatcmpl-c1-0", "chatcmpl-bg-0", "chatcmpl-c2-0"),
            "INCONSISTENT_POST_DECISION_STATE",
        ),
        (
            "running_ids",
            ("chatcmpl-c1-0",),
            "SILENT_REQUEST_DISAPPEARANCE",
        ),
        (
            "waiting_ids",
            (),
            "SILENT_REQUEST_DISAPPEARANCE",
        ),
    ):
        bad_preempt = list(events)
        bad_preempt[8] = replace(bad_preempt[8], **{mut_field: mut_val})
        rep_bad_preempt = validate_admission_trace(
            tuple(bad_preempt), rows, cfg
        )
        assert rep_bad_preempt.valid is False
        assert expected_err in rep_bad_preempt.errors
        for q in join_state(rows, rep_bad_preempt):
            assert q.state_qualified is False
            assert q.C_adm is None
            assert q.Q_adm is None


def test_t4_real_scheduler_in_schedule_kv_preemption_and_preempted_cancellation(
    tmp_path: Path,
) -> None:
    """Verify genuine in-schedule() KV preemption, persistent preempted waiting status, and preempted cancellation."""
    repo_root = Path(__file__).resolve().parents[1]
    upstream_dir = (
        repo_root / "inputs" / "upstream" / "vllm-0.25.0-702f4814-source"
    )
    patch_path = (
        repo_root / "experiments" / "patches" / "vllm-0.25.0-admission.patch"
    )
    prep = prepare_vllm_abc_sources(
        upstream_dir=upstream_dir,
        patch_path=patch_path,
        destination=tmp_path / "abc-trees-kv",
    )

    trace_path = tmp_path / "real-kv-preempt-events.jsonl"
    with load_patched_vllm_scheduler_harness(prep.c_root) as harness:
        coll = VllmAdmissionCollector(
            clock_domain_id="mono-node-01",
            enabled=True,
            log_path=trace_path,
            writer_batch_size=1,
        )
        sched = harness.create_scheduler(
            max_num_seqs=2,
            log_stats=True,
            collector=coll,
        )

        r1 = harness.create_request(
            "chatcmpl-k1-0", external_req_id="chatcmpl-k1", max_tokens=2
        )
        r2 = harness.create_request(
            "chatcmpl-k2-0", external_req_id="chatcmpl-k2", max_tokens=2
        )
        r3 = harness.create_request(
            "chatcmpl-k3-0", external_req_id="chatcmpl-k3", max_tokens=2
        )

        sched.add_request(r1)
        sched.add_request(r2)
        sched.add_request(r3)

        # Step 1: r1 and r2 admitted (C=2, Q=1 with r3 waiting)
        out1 = sched.schedule()
        assert [r.request_id for r in sched.running] == [
            "chatcmpl-k1-0",
            "chatcmpl-k2-0",
        ]
        m1 = harness.make_model_output(
            out1,
            token_by_req={"chatcmpl-k1-0": [10], "chatcmpl-k2-0": [20]},
        )
        sched.update_from_output(out1, m1)

        # Step 2: Force KV cache slot allocation failure once during schedule() ->
        # Scheduler.schedule() genuinely pops r2 and calls _preempt_request(r2, scheduled_timestamp)!
        sched.kv_cache_manager.fail_next_running_allocations = 1
        out2 = sched.schedule()
        assert [r.request_id for r in sched.running] == ["chatcmpl-k1-0"]
        assert [r.request_id for r in sched.waiting] == [
            "chatcmpl-k2-0",
            "chatcmpl-k3-0",
        ]
        m2 = harness.make_model_output(
            out2,
            token_by_req={"chatcmpl-k1-0": [11]},
        )
        sched.update_from_output(out2, m2)
        # r1 finishes (2 tokens), reset_preempted_req_ids was cleared by _update_after_schedule,
        # while r2 remains in waiting with RequestStatus.PREEMPTED!

        # Abort preempted r2 while its status is RequestStatus.PREEMPTED
        sched.finish_requests(
            "chatcmpl-k2-0", harness.RequestStatus.FINISHED_ABORTED
        )

        # Step 3: Schedule r3 and complete it
        out3 = sched.schedule()
        m3 = harness.make_model_output(
            out3,
            token_by_req={"chatcmpl-k3-0": [30]},
        )
        sched.update_from_output(out3, m3)
        out4 = sched.schedule()
        m4 = harness.make_model_output(
            out4,
            token_by_req={"chatcmpl-k3-0": [31]},
        )
        sched.update_from_output(out4, m4)

        assert coll.wait_for_writer(timeout_s=5.0) is True
        sched.shutdown()

    events = VllmAdmissionCollector.read_jsonl_events(trace_path)

    def _timing(eid: str) -> tuple[float, float]:
        q = next(
            e
            for e in events
            if e.engine_request_id == eid and e.event_kind == "QUEUED"
        )
        fs = next(
            e
            for e in events
            if e.engine_request_id == eid and e.event_kind == "FIRST_SCHEDULED"
        )
        term = next(
            (
                e
                for e in events
                if e.engine_request_id == eid and e.event_kind == "COMPLETED"
            ),
            None,
        )
        w = (fs.native_scheduled_ns - q.native_queued_ns) / 1e6
        s = (
            (term.native_output_envelope_ns - fs.native_scheduled_ns) / 1e6
            if term and term.native_output_envelope_ns
            else 0.0
        )
        return w, s

    w1, s1 = _timing("chatcmpl-k1-0")
    w2, _ = _timing("chatcmpl-k2-0")
    w3, s3 = _timing("chatcmpl-k3-0")

    rows = (
        RequestRow(
            request_id="k1",
            response_id="chatcmpl-k1",
            engine_request_id="chatcmpl-k1-0",
            generation_mode=GenerationMode.FIXED_LENGTH,
            output_tokens_max=2,
            output_tokens_actual=2,
            request_status=RequestStatus.COMPLETED,
            finish_reason="length",
            api_queue_ms=w1,
            api_ttft_after_schedule_ms=s1 / 2.0,
            api_decode_ms=s1 / 2.0,
        ),
        RequestRow(
            request_id="k2",
            response_id="chatcmpl-k2",
            engine_request_id="chatcmpl-k2-0",
            generation_mode=GenerationMode.FIXED_LENGTH,
            output_tokens_max=2,
            output_tokens_actual=1,
            request_status=RequestStatus.CANCELLED,
            finish_reason="abort",
            api_queue_ms=w2,
        ),
        RequestRow(
            request_id="k3",
            response_id="chatcmpl-k3",
            engine_request_id="chatcmpl-k3-0",
            generation_mode=GenerationMode.FIXED_LENGTH,
            output_tokens_max=2,
            output_tokens_actual=2,
            request_status=RequestStatus.COMPLETED,
            finish_reason="length",
            api_queue_ms=w3,
            api_ttft_after_schedule_ms=s3 / 2.0,
            api_decode_ms=s3 / 2.0,
        ),
    )
    cfg = AdmissionConfig(
        clock_domain_id="mono-node-01",
        max_num_seqs=2,
        require_log_stats=True,
        upstream_tree_sha256=prep.a_tree_sha256,
        patched_b_tree_sha256=prep.b_tree_sha256,
        patched_c_tree_sha256=prep.c_tree_sha256,
    )
    report = validate_admission_trace(events, rows, cfg)
    assert report.valid is True, f"Unexpected errors: {report.errors}"
    joined = {q.request_id: q for q in join_state(rows, report)}
    assert joined["k1"].state_qualified is True
    assert joined["k1"].C_adm == 2
    assert joined["k1"].Q_adm == 1
    assert joined["k2"].state_qualified is False
    assert joined["k2"].C_adm == 2
    assert joined["k2"].Q_adm == 1
    assert joined["k3"].state_qualified is True
    assert joined["k3"].C_adm == 1
    assert joined["k3"].Q_adm == 0


def test_t4_adversarial_initial_state_silent_drop_truncation_sequence_and_identity() -> None:
    """Verify unexplained initial state, silent drops on QUEUED/COMPLETED, truncated trace, event_seq, and identity chain."""
    base_events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    rows = request_fixture("a", "b", "c")
    cfg = config_fixture()

    # 1. Unexplained non-empty initial running_ids without initial_running_ids evidence -> rejected
    unexplained_init = list(base_events)
    unexplained_init[0] = replace(
        unexplained_init[0], running_ids=("chatcmpl-preexisting-0",)
    )
    rep_unexplained = validate_admission_trace(
        tuple(unexplained_init), rows, cfg
    )
    assert rep_unexplained.valid is False
    assert "UNEXPLAINED_INITIAL_STATE" in rep_unexplained.errors
    assert "GHOST_RUNNING_ID" in rep_unexplained.errors

    # 2. With explicit initial_running_ids evidence and a terminal event for the initial request -> accepted
    init_events: list[AdmissionEvent] = []
    for ev in base_events[:5]:
        init_events.append(
            replace(ev, running_ids=("chatcmpl-init-bg-0", *ev.running_ids))
        )
    init_events.append(
        AdmissionEvent(
            request_id=None,
            engine_request_id="chatcmpl-init-bg-0",
            event_kind="COMPLETED",
            decision_id=None,
            monotonic_ns=1_020_000_000,
            clock_domain_id="mono-node-01",
            running_ids=("chatcmpl-a-engine-0", "chatcmpl-b-engine-1"),
            waiting_ids=("chatcmpl-c-engine-2",),
            preempted_ids=(),
            terminal_reason="length",
            external_request_id="chatcmpl-init-bg",
            native_output_envelope_ns=1_020_000_000,
            pre_finish_status="RUNNING",
            log_stats_enabled=True,
        )
    )
    init_events.extend(base_events[5:])
    rep_with_init = validate_admission_trace(
        tuple(init_events),
        rows,
        config_fixture(initial_running_ids=("chatcmpl-init-bg-0",)),
    )
    assert rep_with_init.valid is True, f"Unexpected errors: {rep_with_init.errors}"

    # 3. Silent disappearance of an already-queued request on a subsequent QUEUED event -> rejected
    silent_drop_on_queued = list(base_events)
    silent_drop_on_queued[1] = replace(
        silent_drop_on_queued[1], waiting_ids=("chatcmpl-b-engine-1",)
    )
    rep_drop_q = validate_admission_trace(
        tuple(silent_drop_on_queued), rows, cfg
    )
    assert rep_drop_q.valid is False
    assert "SILENT_REQUEST_DISAPPEARANCE" in rep_drop_q.errors

    # 4. Silent disappearance of waiting request "c" on COMPLETED event -> rejected
    silent_drop_on_comp = list(base_events)
    silent_drop_on_comp[5] = replace(silent_drop_on_comp[5], waiting_ids=())
    silent_drop_on_comp[6] = replace(silent_drop_on_comp[6], waiting_ids=())
    rep_drop_c = validate_admission_trace(
        tuple(silent_drop_on_comp), rows, cfg
    )
    assert rep_drop_c.valid is False
    assert "SILENT_REQUEST_DISAPPEARANCE" in rep_drop_c.errors

    # 5. Truncated trace: unclosed background request left in waiting at trace end -> rejected
    truncated_bg = [
        *base_events,
        AdmissionEvent(
            request_id=None,
            engine_request_id="chatcmpl-bg-unclosed-0",
            event_kind="QUEUED",
            decision_id=None,
            monotonic_ns=1_110_000_000,
            clock_domain_id="mono-node-01",
            running_ids=(),
            waiting_ids=("chatcmpl-bg-unclosed-0",),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="chatcmpl-bg-unclosed",
            native_queued_ns=1_110_000_000,
            log_stats_enabled=True,
        ),
    ]
    rep_trunc = validate_admission_trace(tuple(truncated_bg), rows, cfg)
    assert rep_trunc.valid is False
    assert "TRUNCATED_TRACE" in rep_trunc.errors
    assert "ABSENT_TERMINAL_EVENT" in rep_trunc.errors

    # 6. Invalid event_seq gap / inversion -> rejected
    seq_events = [
        replace(ev, event_seq=idx if idx != 3 else 99)
        for idx, ev in enumerate(base_events)
    ]
    rep_seq = validate_admission_trace(tuple(seq_events), rows, cfg)
    assert rep_seq.valid is False
    assert "INVALID_EVENT_SEQUENCE" in rep_seq.errors

    # 7. Missing external_request_id when row.response_id is present -> rejected
    missing_ext = list(base_events)
    missing_ext[0] = replace(missing_ext[0], external_request_id=None)
    rep_no_ext = validate_admission_trace(tuple(missing_ext), rows, cfg)
    assert rep_no_ext.valid is False
    assert "IDENTITY_MISMATCH" in rep_no_ext.errors

    # 8. Terminal status mismatch between RequestRow.request_status and terminal event_kind -> rejected
    bad_rows = list(rows)
    bad_rows[0] = replace(bad_rows[0], request_status=RequestStatus.CANCELLED)
    rep_status_mismatch = validate_admission_trace(
        tuple(base_events), tuple(bad_rows), cfg
    )
    assert rep_status_mismatch.valid is False
    assert "TERMINAL_STATUS_MISMATCH" in rep_status_mismatch.errors


def test_t4_backwards_in_time_trace_rejected_and_fails_closed() -> None:
    """Verify backwards-in-time traces (including c at 1.03s after a,b complete at 1.05s) fail closed."""
    base_events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    base_rows = list(request_fixture("a", "b", "c"))
    cfg = config_fixture()

    # Baseline fixed fixture is temporally valid and qualifies all 3 requests
    base_report = validate_admission_trace(tuple(base_events), tuple(base_rows), cfg)
    assert base_report.valid is True
    assert base_report.errors == ()
    base_qualified = {q.request_id: q for q in join_state(tuple(base_rows), base_report)}
    assert all(q.state_qualified for q in base_qualified.values())
    assert base_qualified["a"].C_adm == 2
    assert base_qualified["b"].C_adm == 2
    assert base_qualified["c"].C_adm == 1

    # 1. Exact coordinator counterexample: a, b complete at 1.05s, then c is scheduled at 1.03s and completes at 1.07s
    backwards_events = list(base_events)
    backwards_events[7] = replace(
        backwards_events[7],
        monotonic_ns=1_030_040_000,
        native_scheduled_ns=1_030_000_000,
    )
    backwards_events[8] = replace(
        backwards_events[8],
        monotonic_ns=1_070_000_000,
        native_output_envelope_ns=1_070_000_000,
    )
    backwards_rows = list(base_rows)
    backwards_rows[2] = replace(backwards_rows[2], api_queue_ms=30.0)

    rep_backwards = validate_admission_trace(
        tuple(backwards_events), tuple(backwards_rows), cfg
    )
    assert rep_backwards.valid is False
    assert "INVALID_TIMESTAMP_ORDER" in rep_backwards.errors
    assert "INCONSISTENT_POST_DECISION_STATE" in rep_backwards.errors
    for q in join_state(tuple(backwards_rows), rep_backwards):
        assert q.state_qualified is False
        assert q.C_adm is None
        assert q.Q_adm is None
        assert q.W_ms is None
        assert q.S_ms is None
        assert q.T_ms is None
        assert "TRACE_INVALID" in q.disqualification_reasons

    # 2. Disguised backwards native_scheduled_ns (1.03s) with monotonic post_decision_ns pushed to 1.06s
    disguised_events = list(base_events)
    disguised_events[7] = replace(
        disguised_events[7],
        monotonic_ns=1_060_040_000,
        native_scheduled_ns=1_030_000_000,
    )
    rep_disguised = validate_admission_trace(
        tuple(disguised_events), tuple(backwards_rows), cfg
    )
    assert rep_disguised.valid is False
    assert "INVALID_TIMESTAMP_ORDER" in rep_disguised.errors
    assert "INCONSISTENT_POST_DECISION_STATE" in rep_disguised.errors
    for q in join_state(tuple(backwards_rows), rep_disguised):
        assert q.state_qualified is False
        assert q.C_adm is None
        assert q.Q_adm is None

    # 3. Intra-event inversion: native_scheduled_ns > post-decision monotonic_ns
    inverted_post_events = list(base_events)
    inverted_post_events[7] = replace(
        inverted_post_events[7],
        monotonic_ns=1_059_900_000,
        native_scheduled_ns=1_060_000_000,
    )
    rep_inv_post = validate_admission_trace(
        tuple(inverted_post_events), tuple(base_rows), cfg
    )
    assert rep_inv_post.valid is False
    assert "INVALID_TIMESTAMP_ORDER" in rep_inv_post.errors
    assert "INCONSISTENT_POST_DECISION_STATE" in rep_inv_post.errors
    for q in join_state(tuple(base_rows), rep_inv_post):
        assert q.state_qualified is False
        assert q.C_adm is None
        assert q.Q_adm is None


    # 4. Backwards client_send_ns > server native_queued_ns when shared clock domain is verified
    backwards_client_rows = list(base_rows)
    backwards_client_rows[1] = replace(
        backwards_client_rows[1],
        client_send_ns=1_001_000_000,
        client_clock_domain_id=cfg.clock_domain_id,
    )
    rep_client_send = validate_admission_trace(
        tuple(base_events), tuple(backwards_client_rows), cfg
    )
    assert rep_client_send.valid is False
    assert "INVALID_TIMESTAMP_ORDER" in rep_client_send.errors
    assert "INCONSISTENT_POST_DECISION_STATE" in rep_client_send.errors
    for q in join_state(tuple(backwards_client_rows), rep_client_send):
        assert q.state_qualified is False
        assert q.C_adm is None
        assert q.Q_adm is None
        assert "TRACE_INVALID" in q.disqualification_reasons

    # 5. Multi-request COMPLETED batch where one member's native_output_envelope_ns regresses below its post-decision monotonic_ns
    early_post_events = list(base_events)
    early_post_events[3] = replace(early_post_events[3], monotonic_ns=1_045_000_000)
    early_post_events[4] = replace(early_post_events[4], monotonic_ns=1_045_000_000)
    early_post_events[5] = replace(
        early_post_events[5],
        monotonic_ns=1_050_000_000,
        native_output_envelope_ns=1_044_000_000,
    )
    early_post_rows = list(base_rows)
    early_post_rows[0] = replace(
        early_post_rows[0],
        api_ttft_after_schedule_ms=14.0,
        api_decode_ms=20.0,
    )
    rep_early_env = validate_admission_trace(
        tuple(early_post_events), tuple(early_post_rows), cfg
    )
    assert rep_early_env.valid is False
    assert "INVALID_TIMESTAMP_ORDER" in rep_early_env.errors
    assert "INCONSISTENT_POST_DECISION_STATE" in rep_early_env.errors
    for q in join_state(tuple(early_post_rows), rep_early_env):
        assert q.state_qualified is False
        assert q.C_adm is None
        assert q.Q_adm is None


def test_t4_joint_decision_conflicting_member_timestamps_rejected_and_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify joint decision with conflicting positive member timestamps (and adjusted API durations) fails closed."""
    from paper1.vllm_admission import load_patched_vllm_scheduler_harness

    base_events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    base_rows = list(request_fixture("a", "b", "c"))
    cfg = config_fixture()

    # 1. Exact coordinator counterexample: a at 1.01s and b at 1.02s in the same decision_id="dec-0001",
    #    with b's API durations adjusted to W=20ms, S=30ms so parity would pass if not rejected.
    conflict_both_events = list(base_events)
    conflict_both_events[4] = replace(
        conflict_both_events[4],
        monotonic_ns=1_020_050_000,
        native_scheduled_ns=1_020_000_000,
    )
    conflict_both_rows = list(base_rows)
    conflict_both_rows[1] = replace(
        conflict_both_rows[1],
        api_queue_ms=20.0,
        api_ttft_after_schedule_ms=10.0,
        api_decode_ms=20.0,
    )
    rep_both = validate_admission_trace(
        tuple(conflict_both_events), tuple(conflict_both_rows), cfg
    )
    assert rep_both.valid is False
    assert "INCONSISTENT_DECISION_TIMESTAMP" in rep_both.errors
    assert "INCONSISTENT_POST_DECISION_STATE" in rep_both.errors
    for q in join_state(tuple(conflict_both_rows), rep_both):
        assert q.state_qualified is False
        assert q.C_adm is None
        assert q.Q_adm is None
        assert q.W_ms is None
        assert q.S_ms is None
        assert q.T_ms is None
        assert "TRACE_INVALID" in q.disqualification_reasons

    # 2. Conflicting native_scheduled_ns only (both <= shared monotonic_ns=1_010_050_000) with adjusted API durations
    conflict_native_events = list(base_events)
    conflict_native_events[4] = replace(
        conflict_native_events[4],
        monotonic_ns=1_010_050_000,
        native_scheduled_ns=1_010_020_000,
    )
    conflict_native_rows = list(base_rows)
    conflict_native_rows[1] = replace(
        conflict_native_rows[1],
        api_queue_ms=10.02,
        api_ttft_after_schedule_ms=15.0,
        api_decode_ms=24.98,
    )
    rep_native = validate_admission_trace(
        tuple(conflict_native_events), tuple(conflict_native_rows), cfg
    )
    assert rep_native.valid is False
    assert "INCONSISTENT_DECISION_TIMESTAMP" in rep_native.errors
    assert "INCONSISTENT_POST_DECISION_STATE" in rep_native.errors
    for q in join_state(tuple(conflict_native_rows), rep_native):
        assert q.state_qualified is False
        assert q.C_adm is None
        assert q.Q_adm is None

    # 3. Conflicting post-decision monotonic_ns only (shared native_scheduled_ns=1_010_000_000)
    conflict_post_events = list(base_events)
    conflict_post_events[4] = replace(
        conflict_post_events[4],
        monotonic_ns=1_010_060_000,
        native_scheduled_ns=1_010_000_000,
    )
    rep_post = validate_admission_trace(
        tuple(conflict_post_events), tuple(base_rows), cfg
    )
    assert rep_post.valid is False
    assert "INCONSISTENT_DECISION_TIMESTAMP" in rep_post.errors
    assert "INCONSISTENT_POST_DECISION_STATE" in rep_post.errors
    for q in join_state(tuple(base_rows), rep_post):
        assert q.state_qualified is False
        assert q.C_adm is None
        assert q.Q_adm is None

    # 4. Conflicting timestamps within a joint terminal completion batch (a at 1.05s, b at 1.055s sharing running_ids=())
    conflict_term_events = list(base_events)
    conflict_term_events[6] = replace(
        conflict_term_events[6],
        monotonic_ns=1_055_000_000,
        native_output_envelope_ns=1_055_000_000,
    )
    conflict_term_rows = list(base_rows)
    conflict_term_rows[1] = replace(
        conflict_term_rows[1],
        api_decode_ms=30.0,
    )
    rep_term = validate_admission_trace(
        tuple(conflict_term_events), tuple(conflict_term_rows), cfg
    )
    assert rep_term.valid is False
    assert "INCONSISTENT_DECISION_TIMESTAMP" in rep_term.errors
    assert "INCONSISTENT_POST_DECISION_STATE" in rep_term.errors
    for q in join_state(tuple(conflict_term_rows), rep_term):
        assert q.state_qualified is False
        assert q.C_adm is None
        assert q.Q_adm is None

    # 5. Interleaved PREEMPTED + READMITTED + FIRST_SCHEDULED in the same decision_id with conflicting member timestamps
    #    First build a valid interleaved baseline, then shift c's native_scheduled_ns / monotonic_ns (with adjusted API durations).
    interleaved_snap_run = ("chatcmpl-b-engine-1", "chatcmpl-c-engine-2")
    interleaved_snap_wait = ("chatcmpl-a-engine-0",)
    interleaved_snap_preempt = ("chatcmpl-a-engine-0",)
    interleaved_base = [
        *base_events[:5],
        AdmissionEvent(
            request_id="b",
            engine_request_id="chatcmpl-b-engine-1",
            event_kind="PREEMPTED",
            decision_id="dec-001b",
            monotonic_ns=1_015_000_000,
            clock_domain_id="mono-node-01",
            running_ids=("chatcmpl-a-engine-0",),
            waiting_ids=("chatcmpl-b-engine-1", "chatcmpl-c-engine-2"),
            preempted_ids=("chatcmpl-b-engine-1",),
            terminal_reason=None,
            external_request_id="chatcmpl-b",
            native_scheduled_ns=1_015_000_000,
            log_stats_enabled=True,
        ),
        AdmissionEvent(
            request_id="a",
            engine_request_id="chatcmpl-a-engine-0",
            event_kind="PREEMPTED",
            decision_id="dec-joint-interleaved",
            monotonic_ns=1_020_050_000,
            clock_domain_id="mono-node-01",
            running_ids=interleaved_snap_run,
            waiting_ids=interleaved_snap_wait,
            preempted_ids=interleaved_snap_preempt,
            terminal_reason=None,
            external_request_id="chatcmpl-a",
            native_scheduled_ns=1_020_000_000,
            log_stats_enabled=True,
        ),
        AdmissionEvent(
            request_id="b",
            engine_request_id="chatcmpl-b-engine-1",
            event_kind="READMITTED",
            decision_id="dec-joint-interleaved",
            monotonic_ns=1_020_050_000,
            clock_domain_id="mono-node-01",
            running_ids=interleaved_snap_run,
            waiting_ids=interleaved_snap_wait,
            preempted_ids=interleaved_snap_preempt,
            terminal_reason=None,
            external_request_id="chatcmpl-b",
            native_scheduled_ns=1_020_000_000,
            log_stats_enabled=True,
        ),
        AdmissionEvent(
            request_id="c",
            engine_request_id="chatcmpl-c-engine-2",
            event_kind="FIRST_SCHEDULED",
            decision_id="dec-joint-interleaved",
            monotonic_ns=1_020_050_000,
            clock_domain_id="mono-node-01",
            running_ids=interleaved_snap_run,
            waiting_ids=interleaved_snap_wait,
            preempted_ids=interleaved_snap_preempt,
            terminal_reason=None,
            external_request_id="chatcmpl-c",
            native_scheduled_ns=1_020_000_000,
            log_stats_enabled=True,
        ),
        AdmissionEvent(
            request_id="b",
            engine_request_id="chatcmpl-b-engine-1",
            event_kind="COMPLETED",
            decision_id=None,
            monotonic_ns=1_050_000_000,
            clock_domain_id="mono-node-01",
            running_ids=("chatcmpl-c-engine-2",),
            waiting_ids=("chatcmpl-a-engine-0",),
            preempted_ids=("chatcmpl-a-engine-0",),
            terminal_reason="length",
            external_request_id="chatcmpl-b",
            native_output_envelope_ns=1_050_000_000,
            pre_finish_status="RUNNING",
            log_stats_enabled=True,
        ),
        AdmissionEvent(
            request_id="a",
            engine_request_id="chatcmpl-a-engine-0",
            event_kind="READMITTED",
            decision_id="dec-readmit-a",
            monotonic_ns=1_055_050_000,
            clock_domain_id="mono-node-01",
            running_ids=("chatcmpl-a-engine-0", "chatcmpl-c-engine-2"),
            waiting_ids=(),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="chatcmpl-a",
            native_scheduled_ns=1_055_000_000,
            log_stats_enabled=True,
        ),
        AdmissionEvent(
            request_id="a",
            engine_request_id="chatcmpl-a-engine-0",
            event_kind="COMPLETED",
            decision_id=None,
            monotonic_ns=1_060_000_000,
            clock_domain_id="mono-node-01",
            running_ids=("chatcmpl-c-engine-2",),
            waiting_ids=(),
            preempted_ids=(),
            terminal_reason="length",
            external_request_id="chatcmpl-a",
            native_output_envelope_ns=1_060_000_000,
            pre_finish_status="RUNNING",
            log_stats_enabled=True,
        ),
        AdmissionEvent(
            request_id="c",
            engine_request_id="chatcmpl-c-engine-2",
            event_kind="COMPLETED",
            decision_id=None,
            monotonic_ns=1_065_000_000,
            clock_domain_id="mono-node-01",
            running_ids=(),
            waiting_ids=(),
            preempted_ids=(),
            terminal_reason="length",
            external_request_id="chatcmpl-c",
            native_output_envelope_ns=1_065_000_000,
            pre_finish_status="RUNNING",
            log_stats_enabled=True,
        ),
    ]
    interleaved_rows = list(base_rows)
    interleaved_rows[0] = replace(interleaved_rows[0], api_decode_ms=35.0)
    interleaved_rows[2] = replace(
        interleaved_rows[2],
        api_queue_ms=20.0,
        api_ttft_after_schedule_ms=15.0,
        api_decode_ms=30.0,
    )
    rep_interleaved_ok = validate_admission_trace(
        tuple(interleaved_base), tuple(interleaved_rows), cfg
    )
    assert rep_interleaved_ok.valid is True

    # Shift c's native_scheduled_ns in dec-joint-interleaved to 1.021s (and adjust c's API durations)
    interleaved_conflict = list(interleaved_base)
    interleaved_conflict[8] = replace(
        interleaved_conflict[8],
        native_scheduled_ns=1_021_000_000,
        monotonic_ns=1_021_050_000,
    )
    interleaved_conflict_rows = list(interleaved_rows)
    interleaved_conflict_rows[2] = replace(
        interleaved_conflict_rows[2],
        api_queue_ms=21.0,
        api_ttft_after_schedule_ms=14.0,
        api_decode_ms=30.0,
    )
    rep_interleaved_conflict = validate_admission_trace(
        tuple(interleaved_conflict), tuple(interleaved_conflict_rows), cfg
    )
    assert rep_interleaved_conflict.valid is False
    assert "INCONSISTENT_DECISION_TIMESTAMP" in rep_interleaved_conflict.errors
    assert "INCONSISTENT_POST_DECISION_STATE" in rep_interleaved_conflict.errors
    for q in join_state(tuple(interleaved_conflict_rows), rep_interleaved_conflict):
        assert q.state_qualified is False

    # 6. Split / duplicate decision_id across non-contiguous batches with conflicting timestamps -> rejected
    split_dec_events = list(base_events)
    split_dec_events[7] = replace(split_dec_events[7], decision_id="dec-0001")
    rep_split_dec = validate_admission_trace(
        tuple(split_dec_events), tuple(base_rows), cfg
    )
    assert rep_split_dec.valid is False
    assert "DUPLICATE_DECISION_ID" in rep_split_dec.errors
    assert "INCONSISTENT_DECISION_TIMESTAMP" in rep_split_dec.errors
    assert "INCONSISTENT_POST_DECISION_STATE" in rep_split_dec.errors

    # 6b. Pure-preemption joint batch where first PREEMPTED has native_scheduled_ns and second has None -> rejected
    pure_preempt_events = [
        *base_events[:5],
        AdmissionEvent(
            request_id="a",
            engine_request_id="chatcmpl-a-engine-0",
            event_kind="PREEMPTED",
            decision_id="dec-preempt-both",
            monotonic_ns=1_020_000_000,
            clock_domain_id="mono-node-01",
            running_ids=(),
            waiting_ids=(
                "chatcmpl-a-engine-0",
                "chatcmpl-b-engine-1",
                "chatcmpl-c-engine-2",
            ),
            preempted_ids=("chatcmpl-a-engine-0", "chatcmpl-b-engine-1"),
            terminal_reason=None,
            external_request_id="chatcmpl-a",
            native_scheduled_ns=1_020_000_000,
            log_stats_enabled=True,
        ),
        AdmissionEvent(
            request_id="b",
            engine_request_id="chatcmpl-b-engine-1",
            event_kind="PREEMPTED",
            decision_id="dec-preempt-both",
            monotonic_ns=1_020_000_000,
            clock_domain_id="mono-node-01",
            running_ids=(),
            waiting_ids=(
                "chatcmpl-a-engine-0",
                "chatcmpl-b-engine-1",
                "chatcmpl-c-engine-2",
            ),
            preempted_ids=("chatcmpl-a-engine-0", "chatcmpl-b-engine-1"),
            terminal_reason=None,
            external_request_id="chatcmpl-b",
            native_scheduled_ns=None,
            log_stats_enabled=True,
        ),
        *base_events[5:],
    ]
    rep_pure_preempt = validate_admission_trace(
        tuple(pure_preempt_events), tuple(base_rows), cfg
    )
    assert rep_pure_preempt.valid is False
    assert "INCONSISTENT_DECISION_TIMESTAMP" in rep_pure_preempt.errors
    assert "INCONSISTENT_POST_DECISION_STATE" in rep_pure_preempt.errors

    # 6c. Empty/whitespace decision_id on scheduling decision -> rejected
    empty_dec_events = list(base_events)
    empty_dec_events[3] = replace(empty_dec_events[3], decision_id="   ")
    empty_dec_events[4] = replace(empty_dec_events[4], decision_id="   ")
    rep_empty_dec = validate_admission_trace(
        tuple(empty_dec_events), tuple(base_rows), cfg
    )
    assert rep_empty_dec.valid is False
    assert "MISSING_DECISION_ID" in rep_empty_dec.errors
    assert "INCONSISTENT_POST_DECISION_STATE" in rep_empty_dec.errors

    # 7. Real patched vLLM 0.25.0 Scheduler multi-request finish_requests(["chatcmpl-fa-0", "chatcmpl-fb-0"])
    #    emits a consistent batch monotonic_ns and passes validate_admission_trace.
    repo_root = Path(__file__).resolve().parents[1]
    upstream_dir = repo_root / "inputs" / "upstream" / "vllm-0.25.0-702f4814-source"
    patch_path = repo_root / "experiments" / "patches" / "vllm-0.25.0-admission.patch"
    prep = prepare_vllm_abc_sources(
        upstream_dir=upstream_dir,
        patch_path=patch_path,
        destination=tmp_path / "abc-multi-finish",
    )
    trace_path = tmp_path / "multi-finish-trace.jsonl"
    monkeypatch.setenv("PAPER1_ADMISSION_ENABLED", "1")
    monkeypatch.setenv("PAPER1_ADMISSION_LOG_PATH", str(trace_path))
    monkeypatch.setenv("PAPER1_CLOCK_DOMAIN_ID", "mono-node-01")

    with load_patched_vllm_scheduler_harness(prep.c_root) as harness:
        sched = harness.create_scheduler(max_num_seqs=2, log_stats=True)
        coll = sched._paper1_admission_collector
        req_fa = harness.create_request(
            "chatcmpl-fa-0", external_req_id="chatcmpl-fa", max_tokens=2
        )
        req_fb = harness.create_request(
            "chatcmpl-fb-0", external_req_id="chatcmpl-fb", max_tokens=2
        )
        sched.add_request(req_fa)
        sched.add_request(req_fb)
        sched.finish_requests(
            ["chatcmpl-fa-0", "chatcmpl-fb-0"],
            harness.RequestStatus.FINISHED_ABORTED,
        )
        assert coll.wait_for_writer(timeout_s=5.0) is True
        sched.shutdown()

    multi_finish_events = VllmAdmissionCollector.read_jsonl_events(trace_path)
    cancelled_evs = [e for e in multi_finish_events if e.event_kind == "CANCELLED"]
    assert len(cancelled_evs) == 2
    assert cancelled_evs[0].monotonic_ns <= cancelled_evs[1].monotonic_ns

    multi_finish_rows = (
        RequestRow(
            request_id="fa",
            response_id="chatcmpl-fa",
            engine_request_id="chatcmpl-fa-0",
            generation_mode=GenerationMode.FIXED_LENGTH,
            output_tokens_max=2,
            output_tokens_actual=0,
            request_status=RequestStatus.CANCELLED,
            finish_reason="abort",
        ),
        RequestRow(
            request_id="fb",
            response_id="chatcmpl-fb",
            engine_request_id="chatcmpl-fb-0",
            generation_mode=GenerationMode.FIXED_LENGTH,
            output_tokens_max=2,
            output_tokens_actual=0,
            request_status=RequestStatus.CANCELLED,
            finish_reason="abort",
        ),
    )
    multi_finish_cfg = AdmissionConfig(
        clock_domain_id="mono-node-01",
        max_num_seqs=2,
        require_log_stats=True,
        upstream_tree_sha256=prep.a_tree_sha256,
        patched_b_tree_sha256=prep.b_tree_sha256,
        patched_c_tree_sha256=prep.c_tree_sha256,
    )
    rep_multi_finish = validate_admission_trace(
        multi_finish_events, multi_finish_rows, multi_finish_cfg
    )
    assert rep_multi_finish.valid is True
    assert rep_multi_finish.errors == ()
    for r_id in ("fa", "fb"):
        assert rep_multi_finish.lifecycle_by_request[r_id].cancelled is True
        assert rep_multi_finish.lifecycle_by_request[r_id].cancelled_before_admission is True


def test_t4_collector_preserves_backwards_timestamps_and_validator_fails_closed() -> None:
    """Collector must never clamp/overwrite backwards source timestamps; validator must detect them and fail closed."""

    class _DummyEvent:
        def __init__(self, name: str, timestamp: float) -> None:
            self.type = SimpleNamespace(name=name)
            self.timestamp = timestamp

    class _DummyReq:
        def __init__(
            self,
            request_id: str,
            external_req_id: str,
            *,
            status_name: str = "WAITING",
            queued_ts: float = 2.0,
            finished: bool = False,
        ) -> None:
            self.request_id = request_id
            self.external_req_id = external_req_id
            self.status = SimpleNamespace(name=status_name)
            self.events = [_DummyEvent("QUEUED", queued_ts)]
            self.client_index = 0
            self._finished = finished

        def is_finished(self) -> bool:
            return self._finished

        def get_finished_reason(self) -> str:
            return "length"

    cfg = config_fixture()
    row_a = RequestRow(
        request_id="a",
        response_id="chatcmpl-a",
        engine_request_id="chatcmpl-a-engine-0",
        generation_mode=GenerationMode.FIXED_LENGTH,
        output_tokens_max=32,
        output_tokens_actual=32,
        request_status=RequestStatus.COMPLETED,
        finish_reason="length",
        api_queue_ms=10.0,
        api_ttft_after_schedule_ms=15.0,
        api_decode_ms=25.0,
    )

    # 1.Exact reproduction of Reviewer P1 #1:
    # Previous event at 2_000_000_000 ns (2.0s), then preemption passed in at 1.0s (1_000_000_000 ns).
    # Collector MUST record 1_000_000_000 ns (not clamp to 2_000_000_000 ns), and validator MUST reject it.
    coll = VllmAdmissionCollector(clock_domain_id="mono-node-01", enabled=True)
    coll.register_client_mapping(request_id="a", external_request_id="chatcmpl-a")
    coll.record_queued(
        request_id="a",
        external_request_id="chatcmpl-a",
        engine_request_id="chatcmpl-a-engine-0",
        monotonic_ns=1_990_000_000,
        native_queued_ns=1_990_000_000,
        log_stats_enabled=True,
        running_ids=(),
        waiting_ids=("chatcmpl-a-engine-0",),
    )
    req_a = _DummyReq(
        "chatcmpl-a-engine-0", "chatcmpl-a", status_name="PREEMPTED", queued_ts=1.99
    )
    req_a._paper1_first_admitted = True
    coll._append(
        AdmissionEvent(
            request_id="a",
            engine_request_id="chatcmpl-a-engine-0",
            event_kind="FIRST_SCHEDULED",
            decision_id="dec-0001",
            monotonic_ns=2_000_000_000,
            clock_domain_id="mono-node-01",
            running_ids=("chatcmpl-a-engine-0",),
            waiting_ids=(),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="chatcmpl-a",
            native_scheduled_ns=2_000_000_000,
            log_stats_enabled=True,
        )
    )
    coll.record_preempted_request(
        request=req_a,
        running_reqs=(),
        waiting_reqs=(req_a,),
        skipped_waiting_reqs=(),
        preempted_req_ids=("chatcmpl-a-engine-0",),
        preempted_timestamp=1.0,
        log_stats_enabled=True,
    )
    coll._append(
        AdmissionEvent(
            request_id="a",
            engine_request_id="chatcmpl-a-engine-0",
            event_kind="READMITTED",
            decision_id="dec-0002",
            monotonic_ns=2_010_000_000,
            clock_domain_id="mono-node-01",
            running_ids=("chatcmpl-a-engine-0",),
            waiting_ids=(),
            preempted_ids=(),
            terminal_reason=None,
            external_request_id="chatcmpl-a",
            native_scheduled_ns=2_010_000_000,
            log_stats_enabled=True,
        )
    )
    coll._append(
        AdmissionEvent(
            request_id="a",
            engine_request_id="chatcmpl-a-engine-0",
            event_kind="COMPLETED",
            decision_id=None,
            monotonic_ns=2_040_000_000,
            clock_domain_id="mono-node-01",
            running_ids=(),
            waiting_ids=(),
            preempted_ids=(),
            terminal_reason="length",
            external_request_id="chatcmpl-a",
            native_output_envelope_ns=2_040_000_000,
            pre_finish_status="RUNNING",
            log_stats_enabled=True,
        )
    )
    recorded_events = coll.drain_events()
    preempt_ev = next(e for e in recorded_events if e.event_kind == "PREEMPTED")
    assert preempt_ev.monotonic_ns == 1_000_000_000

    val_preempt = validate_admission_trace(recorded_events, (row_a,), cfg)
    assert val_preempt.valid is False
    assert "INVALID_TIMESTAMP_ORDER" in val_preempt.errors
    assert "INCONSISTENT_POST_DECISION_STATE" in val_preempt.errors
    qual_preempt = join_state((row_a,), val_preempt)
    assert qual_preempt[0].state_qualified is False
    assert qual_preempt[0].C_adm is None
    assert qual_preempt[0].Q_adm is None

    # 2. Collector record_schedule_decision, record_enqueued_request, record_natural_completions
    #    also preserve raw source timestamps without clamping.
    coll2 = VllmAdmissionCollector(clock_domain_id="mono-node-01", enabled=True)
    req_b = _DummyReq(
        "chatcmpl-b-engine-0", "chatcmpl-b", status_name="RUNNING", queued_ts=0.5, finished=True
    )
    coll2.record_enqueued_request(
        request=req_b,
        running_reqs=(),
        waiting_reqs=(req_b,),
        skipped_waiting_reqs=(),
        log_stats_enabled=True,
    )
    coll2.record_schedule_decision(
        scheduled_new_reqs=(req_b,),
        scheduled_resumed_reqs=(),
        running_reqs=(req_b,),
        waiting_reqs=(),
        skipped_waiting_reqs=(),
        preempted_req_ids=(),
        scheduled_timestamp=0.25,
        log_stats_enabled=True,
    )
    coll2.record_natural_completions(
        stopped_running_reqs=(req_b,),
        stopped_preempted_reqs=(),
        engine_core_outputs={0: SimpleNamespace(timestamp=0.10)},
        running_reqs=(),
        waiting_reqs=(),
        skipped_waiting_reqs=(),
        log_stats_enabled=True,
    )
    ev_b = coll2.drain_events()
    assert ev_b[0].native_queued_ns == 500_000_000
    assert ev_b[0].monotonic_ns > 500_000_000
    assert ev_b[1].native_scheduled_ns == 250_000_000
    assert ev_b[2].native_output_envelope_ns == 100_000_000

    # 3. Float-to-ns conversion tolerance check:
    #    Sub-microsecond float rounding jitter (<= 1_000 ns) between float-sourced native_scheduled_ns
    #    and int-sourced monotonic_ns is tolerated, while deviations > 1_000 ns fail closed.
    base_events = list(decision_fixture(queued=("a", "b", "c"), admitted=("a", "b")))
    base_rows = request_fixture("a", "b", "c")

    jitter_ok_events = list(base_events)
    jitter_ok_events[3] = replace(
        jitter_ok_events[3],
        native_scheduled_ns=1_010_000_000,
        monotonic_ns=1_009_999_500,  # 500 ns float rounding jitter (<= 1_000 ns tolerance)
    )
    jitter_ok_events[4] = replace(
        jitter_ok_events[4],
        native_scheduled_ns=1_010_000_000,
        monotonic_ns=1_009_999_500,
    )
    val_jitter_ok = validate_admission_trace(tuple(jitter_ok_events), base_rows, cfg)
    assert val_jitter_ok.valid is True

    jitter_bad_events = list(base_events)
    jitter_bad_events[3] = replace(
        jitter_bad_events[3],
        native_scheduled_ns=1_010_000_000,
        monotonic_ns=1_009_995_000,  # 5_000 ns > 1_000 ns tolerance
    )
    jitter_bad_events[4] = replace(
        jitter_bad_events[4],
        native_scheduled_ns=1_010_000_000,
        monotonic_ns=1_009_995_000,
    )
    val_jitter_bad = validate_admission_trace(tuple(jitter_bad_events), base_rows, cfg)
    assert val_jitter_bad.valid is False
    assert "INVALID_TIMESTAMP_ORDER" in val_jitter_bad.errors


def test_t4_client_clock_offset_without_shared_domain_does_not_invalidate_engine_trace() -> None:
    """Shifting client_send_ns when client and engine clock domains are unverified/separate must not invalidate a valid engine trace."""
    cfg = config_fixture(clock_domain_id="mono-node-01")
    events = decision_fixture(
        queued=("a", "b", "c"), admitted=("a", "b"), clock_domain_id="mono-node-01"
    )
    base_rows = request_fixture("a", "b", "c")

    # 1. Shift client clock forward (+50s) and backward (10ns) with no shared client_clock_domain_id:
    #    Valid engine trace + valid duration parity must remain VALID and state_qualified=True.
    shifted_rows_unverified = tuple(
        replace(r, client_send_ns=50_000_000_000 + idx * 10_000_000)
        for idx, r in enumerate(base_rows)
    )
    val_unverified = validate_admission_trace(events, shifted_rows_unverified, cfg)
    assert val_unverified.valid is True
    assert val_unverified.errors == ()
    qual_unverified = join_state(shifted_rows_unverified, val_unverified)
    assert all(q.state_qualified is True for q in qual_unverified)

    # 2. Separate client clock domain explicitly declared -> still valid via engine timeline + duration parity.
    shifted_rows_separate_dom = tuple(
        replace(
            r,
            client_send_ns=90_000_000_000 + idx * 10_000_000,
            client_clock_domain_id="client-host-monotonic-02",
        )
        for idx, r in enumerate(base_rows)
    )
    val_separate = validate_admission_trace(events, shifted_rows_separate_dom, cfg)
    assert val_separate.valid is True
    assert val_separate.errors == ()

    # 3. When client_clock_domain_id explicitly matches config.clock_domain_id,
    #    client_send_ns > engine QUEUED timestamp IS a causal violation and fails closed.
    same_domain_bad_rows = tuple(
        replace(
            r,
            client_send_ns=50_000_000_000 + idx * 10_000_000,
            client_clock_domain_id="mono-node-01",
        )
        for idx, r in enumerate(base_rows)
    )
    val_same_dom_bad = validate_admission_trace(events, same_domain_bad_rows, cfg)
    assert val_same_dom_bad.valid is False
    assert "INVALID_TIMESTAMP_ORDER" in val_same_dom_bad.errors
    assert "INCONSISTENT_POST_DECISION_STATE" in val_same_dom_bad.errors
    qual_same_dom_bad = join_state(same_domain_bad_rows, val_same_dom_bad)
    assert all(q.state_qualified is False for q in qual_same_dom_bad)


