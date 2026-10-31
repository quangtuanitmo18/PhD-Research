"""Independent, synthetic v1 evidence; never imports the validator or recorder."""

from collections import defaultdict
from dataclasses import replace

from paper1.engine_event_runtime import EngineEvent


def complete_fixture():
    """Four setup, twelve sequential, three drained four-request burst groups.

    Fake source digests describe synthetic evidence, not a reviewed live engine.
    The first burst's A/B endpoints in ms are (1,2,3,8)/(4,5,6,9).
    """
    instance = "00000000-0000-4000-8000-000000000001"
    versions = {
        "instrumentation_version": "mlx-int-v1",
        "event_semantics_version": "p1-mei-events-v1",
        "event_schema_version": "paper1.mlx_engine_events.v1",
    }
    provenance = {
        "original_server_sha256": "cdfcb4ac848636f9927851a0ec7a951584526530cb7832ba58049e4a9144db8b",
        "original_generate_sha256": "270778ad53eaca55a8533d82e6752660fe5d2605c4aa0879b48a50a91f69345f",
        "patch_sha256": "a" * 64,
        "patched_source_sha256": "b" * 64,
        "recorder_sha256": "c" * 64,
    }
    manifest = dict(
        **versions,
        run_id="run-synthetic",
        server_instance_id=instance,
        logger_enabled=True,
        logger_buffer_mode="bounded_memory_end_flush",
        logger_buffer_capacity_events=8192,
        clock_domain={
            "server_instance_id": instance,
            "primitive": "time.perf_counter_ns",
            "resolution_ns": 1,
        },
        source_provenance=provenance,
        verified_source_provenance=dict(provenance),
        supported_path="single_process_batchable_text_chat",
        mlx_version="0.32.2",
        mlx_metal_version="0.32.2",
        mlx_lm_version="0.31.3",
        model_revision="4f83f8f146fdf28b512a06562b671d7af4fab457",
        scheduler_config={
            "decode_concurrency": 4,
            "prompt_concurrency": 1,
            "prefill_step": 512,
            "prompt_cache_capacity": 0,
        },
    )
    events, joins, rows = [], [], []

    def event(kind, ms, uid=None, decision=None, payload=None):
        frontend = kind in {"FRONTEND_SUBMITTED", "HTTP_STREAM_FINISHED"}
        events.append(
            EngineEvent(
                **versions,
                run_id="run-synthetic",
                server_instance_id=instance,
                producer_id=f"http-{uid}" if frontend else "engine-0",
                producer_seq=1,
                timestamp_ns=ms * 1_000_000,
                kind=kind,
                attempt_id=f"attempt-{uid}" if uid is not None else None,
                server_request_id=f"response-{uid}" if uid is not None else None,
                epoch=None if frontend else 0,
                engine_uid=None if frontend else uid,
                engine_step_id=None if frontend or kind == "ENGINE_ENQUEUED" else ms * 10,
                admission_decision_id=decision,
                payload=payload or {},
            )
        )

    def request(uid, phase, origin, times):
        enqueue, _admission, first, finish = times
        joins.append(
            {
                "run_id": "run-synthetic",
                "server_instance_id": instance,
                "attempt_id": f"attempt-{uid}",
                "harness_request_id": f"request-{uid}",
                "server_request_id": f"response-{uid}",
                "epoch": 0,
                "engine_uid": uid,
                "rejection_reason": None,
            }
        )
        rows.append(
            {
                "request_id": f"request-{uid}",
                "phase": phase,
                "status": "SUCCESS",
                "server_request_id": f"response-{uid}",
                "completion_tokens": 7,
                "finish_reason": "stop",
                "filtered_control_tokens": 0,
                "input_tokens": 64 if uid % 2 == 0 else 256,
                "expected_input_tokens": 64 if uid % 2 == 0 else 256,
                "output_tokens_max": 32,
            }
        )
        event("FRONTEND_SUBMITTED", origin, uid)
        event("ENGINE_ENQUEUED", origin + enqueue, uid)
        event("FIRST_TOKEN_READY", origin + first, uid, payload={"raw_generation_token_count": 1})
        event(
            "GENERATION_FINISHED",
            origin + finish,
            uid,
            payload={"raw_generation_token_count": 7, "finish_reason": "stop"},
        )
        event(
            "HTTP_STREAM_FINISHED",
            origin + finish + 1,
            uid,
            payload={"emitted_completion_tokens": 7},
        )

    def admit(ms, decision, new, active):
        for uid in new:
            event("FIRST_ADMITTED", ms, uid, decision, {"C_adm": len(active), "Q_adm": 0})
        event(
            "ADMISSION_SNAPSHOT",
            ms,
            decision=decision,
            payload={
                "C_adm": len(active),
                "Q_adm": 0,
                "active_uids": active,
                "waiting_uids": [],
                "newly_admitted_uids": new,
            },
        )

    for uid in range(16):
        origin = uid * 20
        request(uid, "SETUP" if uid < 4 else "SEQUENTIAL", origin, (1, 2, 3, 8))
        admit(origin + 2, uid + 1, [uid], [uid])
    for group in range(3):
        origin, a = 400 + group * 30, 16 + group * 4
        request(a, "BURST", origin, (1, 2, 3, 8))
        request(a + 1, "BURST", origin, (4, 5, 6, 9))
        request(a + 2, "BURST", origin, (4, 5, 6, 7))
        request(a + 3, "BURST", origin, (4, 5, 6, 7))
        admit(origin + 2, 17 + group * 2, [a], [a])
        admit(origin + 5, 18 + group * 2, [a + 1, a + 2, a + 3], list(range(a, a + 4)))
    events.sort(key=lambda e: (e.timestamp_ns, e.kind == "ADMISSION_SNAPSHOT"))
    sequences = defaultdict(int)
    for i, e in enumerate(events):
        sequences[e.producer_id] += 1
        events[i] = replace(e, producer_seq=sequences[e.producer_id])
    ids = [r["request_id"] for r in rows]
    execution = {
        "planned_request_ids": ids[:],
        "setup_request_ids": ids[:4],
        "smoke_request_ids": ids[4:],
        "attempted_request_ids": ids[:],
        "terminal_request_ids": ids[:],
        "undispatched_request_ids": [],
        "stop_reasons": [],
        "hard_crash": False,
        "recorder_health": {
            "enabled": True,
            "buffer_capacity_events": 8192,
            "overflow_count": 0,
            "recorder_error_count": 0,
            "flush_failed": False,
            "flushed": True,
            "event_count": len(events),
            "join_count": len(joins),
        },
    }
    return {
        "events": events,
        "joins": joins,
        "manifest": manifest,
        "execution": execution,
        "client_rows": rows,
    }


def partial_fixture(count=4):
    fixture = complete_fixture()
    fixture["events"] = [e for e in fixture["events"] if e.timestamp_ns < count * 20_000_000]
    fixture["joins"] = fixture["joins"][:count]
    fixture["client_rows"] = fixture["client_rows"][:count]
    execution = fixture["execution"]
    execution.update(
        attempted_request_ids=execution["planned_request_ids"][:count],
        terminal_request_ids=execution["planned_request_ids"][:count],
        undispatched_request_ids=execution["planned_request_ids"][count:],
        stop_reasons=["user_interruption"],
    )
    refresh_counts(fixture)
    return fixture


def refresh_counts(fixture):
    fixture["execution"]["recorder_health"].update(
        event_count=len(fixture["events"]), join_count=len(fixture["joins"])
    )
