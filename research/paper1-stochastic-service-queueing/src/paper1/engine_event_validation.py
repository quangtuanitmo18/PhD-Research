"""Offline v1 checks; no engine imports, client-clock subtraction, or raw writes.

The manifest carries pinned runtime/settings and source_provenance digests compared
with verified_source_provenance supplied by the bundle/source verifier. This pure
function cannot hash unavailable source bytes or replace source-location review.
Execution uses explicit planned/setup/smoke/attempted/terminal/undispatched ID lists,
stop_reasons, hard_crash and recorder_health. Client rows use request_id, phase,
status, server_request_id, frozen expected_input_tokens/output_tokens_max, observed
input_tokens/completion_tokens/finish_reason and filtered_control_tokens (zero for
the pinned batchable path). Unknown derived client metrics are ignored.
"""

from __future__ import annotations

import itertools
import math
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from paper1.engine_event_runtime import (
    EVENT_SCHEMA_VERSION,
    EVENT_SEMANTICS_VERSION,
    INSTRUMENTATION_VERSION,
    EngineEvent,
)

_VERSIONS = {
    "instrumentation_version": INSTRUMENTATION_VERSION,
    "event_semantics_version": EVENT_SEMANTICS_VERSION,
    "event_schema_version": EVENT_SCHEMA_VERSION,
}
_ORDER = (
    "FRONTEND_SUBMITTED",
    "ENGINE_ENQUEUED",
    "FIRST_ADMITTED",
    "FIRST_TOKEN_READY",
    "GENERATION_FINISHED",
    "HTTP_STREAM_FINISHED",
)
_ENGINE = {
    "ENGINE_ENQUEUED",
    "FIRST_ADMITTED",
    "FIRST_TOKEN_READY",
    "GENERATION_FINISHED",
    "ADMISSION_SNAPSHOT",
}
_IDENTITY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", re.ASCII)
_HASH = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class EngineValidationReport:
    status: str
    reasons: tuple[str, ...]
    capabilities: dict[str, object]
    metrics: tuple[dict[str, object], ...]


def _integer(value, minimum=0):
    return type(value) is int and value >= minimum


def _identity(value):
    return isinstance(value, str) and _IDENTITY.fullmatch(value) is not None


def _mapping(value):
    return value if isinstance(value, Mapping) else {}


def _ids(value):
    return (
        isinstance(value, (list, tuple))
        and all(_identity(v) for v in value)
        and len(set(value)) == len(value)
    )


def _manifest_reasons(manifest):
    reasons = set()
    if any(manifest.get(k) != v for k, v in _VERSIONS.items()):
        reasons.add("INCOMPATIBLE_VERSION")
    if (
        manifest.get("logger_enabled") is not True
        or manifest.get("logger_buffer_mode") != "bounded_memory_end_flush"
        or manifest.get("logger_buffer_capacity_events") != 8192
    ):
        reasons.add("INVALID_RECORDER_CONFIG")
    if manifest.get("supported_path") != "single_process_batchable_text_chat" or manifest.get(
        "scheduler_config"
    ) != {
        "decode_concurrency": 4,
        "prompt_concurrency": 1,
        "prefill_step": 512,
        "prompt_cache_capacity": 0,
    }:
        reasons.add("UNSUPPORTED_PATH")
    runtime = {
        "mlx_version": "0.32.2",
        "mlx_metal_version": "0.32.2",
        "mlx_lm_version": "0.31.3",
        "model_revision": "4f83f8f146fdf28b512a06562b671d7af4fab457",
    }
    if any(manifest.get(k) != v for k, v in runtime.items()):
        reasons.add("INCOMPATIBLE_RUNTIME")
    clock = _mapping(manifest.get("clock_domain"))
    resolution = clock.get("resolution_ns")
    if (
        not _identity(manifest.get("run_id"))
        or not _identity(manifest.get("server_instance_id"))
        or clock.get("server_instance_id") != manifest.get("server_instance_id")
        or clock.get("primitive") != "time.perf_counter_ns"
        or type(resolution) not in {int, float}
        or not math.isfinite(resolution)
        or resolution <= 0
    ):
        reasons.add("INVALID_CLOCK_DOMAIN")
    source = _mapping(manifest.get("source_provenance"))
    keys = {
        "original_server_sha256",
        "original_generate_sha256",
        "patch_sha256",
        "patched_source_sha256",
        "recorder_sha256",
    }
    if (
        set(source) != keys
        or source != manifest.get("verified_source_provenance")
        or any(not isinstance(v, str) or not _HASH.fullmatch(v) for v in source.values())
        or source.get("original_server_sha256")
        != "cdfcb4ac848636f9927851a0ec7a951584526530cb7832ba58049e4a9144db8b"
        or source.get("original_generate_sha256")
        != "270778ad53eaca55a8533d82e6752660fe5d2605c4aa0879b48a50a91f69345f"
    ):
        reasons.add("SOURCE_MISMATCH")
    return reasons


def _event_shape(event):
    """Recheck untrusted objects independently of the producer constructor."""
    if not isinstance(event, EngineEvent) or not isinstance(event.payload, Mapping):
        return False
    if (
        event.kind not in {*_ORDER, "REQUEST_TERMINATED", "ADMISSION_SNAPSHOT"}
        or not _identity(event.producer_id)
        or not _integer(event.producer_seq, 1)
        or not _integer(event.timestamp_ns)
    ):
        return False
    for value in (event.epoch, event.engine_uid, event.engine_step_id, event.admission_decision_id):
        if value is not None and not _integer(value):
            return False
    p = event.payload
    fields = {
        "FRONTEND_SUBMITTED": set(),
        "ENGINE_ENQUEUED": set(),
        "FIRST_ADMITTED": {"C_adm", "Q_adm"},
        "ADMISSION_SNAPSHOT": {
            "C_adm",
            "Q_adm",
            "active_uids",
            "waiting_uids",
            "newly_admitted_uids",
        },
        "FIRST_TOKEN_READY": {"raw_generation_token_count"},
        "GENERATION_FINISHED": {"raw_generation_token_count", "finish_reason"},
        "HTTP_STREAM_FINISHED": {"emitted_completion_tokens"},
        "REQUEST_TERMINATED": {"outcome", "reason_code"},
    }[event.kind]
    if event.kind in {"FRONTEND_SUBMITTED", "ENGINE_ENQUEUED"}:
        if set(p) - {"prompt_hash"}:
            return False
    elif set(p) != fields:
        return False
    for name in {"C_adm", "Q_adm", "emitted_completion_tokens"} & set(p):
        if not _integer(p[name]):
            return False
    if "raw_generation_token_count" in p and not _integer(p["raw_generation_token_count"], 1):
        return False
    for name in {"active_uids", "waiting_uids", "newly_admitted_uids"} & set(p):
        uids = p[name]
        if (
            not isinstance(uids, (list, tuple))
            or any(not _integer(v) for v in uids)
            or len(set(uids)) != len(uids)
        ):
            return False
    return all(_identity(p[k]) for k in {"outcome", "reason_code", "finish_reason"} & set(p))


def _accounting(execution, rows):
    reasons = set()
    names = (
        "planned_request_ids",
        "setup_request_ids",
        "smoke_request_ids",
        "attempted_request_ids",
        "terminal_request_ids",
        "undispatched_request_ids",
    )
    sets = {}
    for name in names:
        values = execution.get(name)
        if not _ids(values):
            reasons.add("INVALID_EXECUTION_COUNTS")
            values = []
        sets[name] = set(values)
    planned, setup, smoke, attempted, terminal, undispatched = (sets[k] for k in names)
    if (
        len(planned) != 28
        or len(setup) != 4
        or len(smoke) != 24
        or setup & smoke
        or setup | smoke != planned
        or attempted & undispatched
        or attempted | undispatched != planned
        or not terminal <= attempted
    ):
        reasons.add("INVALID_EXECUTION_COUNTS")
    stops = execution.get("stop_reasons")
    if (
        not isinstance(stops, (list, tuple))
        or any(not _identity(x) for x in stops)
        or type(execution.get("hard_crash")) is not bool
    ):
        reasons.add("INVALID_EXECUTION_COUNTS")
    row_ids = [r.get("request_id") for r in rows]
    if not _ids(row_ids) or set(row_ids) != attempted:
        reasons.add("INVALID_EXECUTION_COUNTS")
    row_terminal = set()
    for row in rows:
        status, rid = row.get("status"), row.get("request_id")
        if status not in {
            "SUCCESS",
            "HTTP_ERROR",
            "CANCELLED",
            "REJECTED",
            "ENGINE_ERROR",
            "INCOMPLETE",
        }:
            reasons.add("INVALID_CLIENT_OUTCOME")
        if status != "INCOMPLETE":
            row_terminal.add(rid)
        phase = row.get("phase")
        if (rid in setup and phase != "SETUP") or (
            rid in smoke and phase not in {"SEQUENTIAL", "BURST"}
        ):
            reasons.add("INVALID_EXECUTION_COUNTS")
    if row_terminal != terminal:
        reasons.add("INVALID_EXECUTION_COUNTS")
    partial = bool(stops) or execution.get("hard_crash") is True
    if not partial and (undispatched or terminal != attempted):
        reasons.add("INVALID_EXECUTION_COUNTS")
    return reasons, partial


def _identity_index(events, joins, rows, manifest):
    reasons, index, seen = set(), {}, defaultdict(set)
    row_by_id = {r.get("request_id"): r for r in rows}
    joined, attempt_rows = set(), {}
    for join in joins:
        attempt = join.get("attempt_id")
        if not _identity(attempt) or attempt in index:
            reasons.add("INVALID_IDENTITY")
            continue
        index[attempt] = join
        if any(join.get(k) != manifest.get(k) for k in ("run_id", "server_instance_id")):
            reasons.add("INVALID_IDENTITY")
        harness, server = join.get("harness_request_id"), join.get("server_request_id")
        engine = (join.get("epoch"), join.get("engine_uid"))
        for name, value in (("harness", harness), ("server", server), ("engine", engine)):
            absent = value is None if name != "engine" else value == (None, None)
            valid = _identity(value) if name != "engine" else all(_integer(v) for v in value)
            if not absent and (not valid or value in seen[name]):
                reasons.add("INVALID_IDENTITY")
            if not absent:
                seen[name].add(value)
        row = row_by_id.get(harness)
        if row is None and harness is None and join.get("rejection_reason"):
            candidates = [r for r in rows if r.get("attempt_id") == attempt]
            row = candidates[0] if len(candidates) == 1 else None
        if row is None:
            reasons.add("INVALID_IDENTITY")
        else:
            if row["request_id"] in joined or (
                row.get("attempt_id") is not None and row["attempt_id"] != attempt
            ):
                reasons.add("INVALID_IDENTITY")
            joined.add(row["request_id"])
            attempt_rows[attempt] = row
            if row.get("server_request_id") != server:
                reasons.add("INVALID_IDENTITY")
            if row.get("status") == "SUCCESS" and (
                harness is None or server is None or engine == (None, None)
            ):
                reasons.add("INVALID_IDENTITY")
    if joined != set(row_by_id) or len(joins) != len(rows):
        reasons.add("INVALID_IDENTITY")
    engine_joins = defaultdict(list)
    for join in index.values():
        key = tuple(join.get(k) for k in ("run_id", "server_instance_id", "epoch", "engine_uid"))
        engine_joins[key].append(join)
    resolved_events = []
    for event in events:
        # Enqueue precedes bind(uid, request). Resolve only a unique full-domain
        # join, in an in-memory view; the original raw records remain untouched.
        if event.attempt_id is None and event.kind in _ENGINE - {"ADMISSION_SNAPSHOT"}:
            key = (event.run_id, event.server_instance_id, event.epoch, event.engine_uid)
            candidates = engine_joins.get(key, ())
            if len(candidates) == 1 and event.epoch is not None and event.engine_uid is not None:
                event = replace(event, attempt_id=candidates[0]["attempt_id"])
        resolved_events.append(event)
        if event.kind == "ADMISSION_SNAPSHOT":
            if event.attempt_id is not None or event.engine_uid is not None:
                reasons.add("INVALID_IDENTITY")
            continue
        join = index.get(event.attempt_id)
        if join is None:
            reasons.add("INVALID_IDENTITY")
            continue
        if event.server_request_id is not None and event.server_request_id != join.get(
            "server_request_id"
        ):
            reasons.add("INVALID_IDENTITY")
        if (event.kind in _ENGINE or event.engine_uid is not None or event.epoch is not None) and (
            event.epoch, event.engine_uid
        ) != (join.get("epoch"), join.get("engine_uid")):
            reasons.add("INVALID_IDENTITY")
        if event.kind in _ENGINE and (event.engine_uid is None or event.epoch is None):
            reasons.add("INVALID_IDENTITY")
        if event.kind in _ENGINE and (
            join.get("server_request_id") is None or join.get("harness_request_id") is None
        ):
            reasons.add("INVALID_IDENTITY")
    return reasons, index, attempt_rows, resolved_events


def _after(a, b):
    """Only a common producer can resolve tied monotonic timestamps."""
    return a.timestamp_ns > b.timestamp_ns or (
        a.timestamp_ns == b.timestamp_ns
        and a.producer_id == b.producer_id
        and a.producer_seq > b.producer_seq
    )


def _lifecycle(events, joins, attempt_rows, partial):
    reasons, metrics, intervals, outcomes = set(), [], [], set()
    complete, removal_known = True, True
    grouped = defaultdict(dict)
    for event in events:
        if event.kind == "ADMISSION_SNAPSHOT":
            continue
        if event.kind in grouped[event.attempt_id]:
            reasons.add("DUPLICATE_EVENT")
        grouped[event.attempt_id][event.kind] = event
    for attempt, join in joins.items():
        row = attempt_rows.get(attempt, {})
        trace = grouped[join.get("attempt_id")]
        status = row.get("status")
        success = status == "SUCCESS"
        termination = trace.get("REQUEST_TERMINATED")
        finish, admission, enqueue = (
            trace.get(k) for k in ("GENERATION_FINISHED", "FIRST_ADMITTED", "ENGINE_ENQUEUED")
        )
        if finish and finish.payload["finish_reason"] not in {"stop", "length"}:
            reasons.add("INVALID_LIFECYCLE")
            finish = None
        ordered = [trace[k] for k in _ORDER if k in trace]
        if any(_after(a, b) for i, a in enumerate(ordered) for b in ordered[i + 1:]):
            reasons.add("INVALID_TIMING")
        for downstream, required in (
            ("ENGINE_ENQUEUED", _ORDER[:1]),
            ("FIRST_ADMITTED", _ORDER[:2]),
            ("FIRST_TOKEN_READY", _ORDER[:3]),
            ("GENERATION_FINISHED", _ORDER[:4]),
            ("HTTP_STREAM_FINISHED", _ORDER[:5]),
        ):
            if downstream in trace and any(k not in trace for k in required):
                reasons.add("MISSING_REQUIRED_EVENT")
        if success and (any(k not in trace for k in _ORDER) or termination):
            reasons.add("MISSING_REQUIRED_EVENT")
        if termination:
            outcomes.add(termination.payload["outcome"])
            if any(_after(e, termination) for e in ordered):
                reasons.add("INVALID_TIMING")
            if "HTTP_STREAM_FINISHED" in trace:
                reasons.add("INVALID_LIFECYCLE")
        elif not success and not (partial and status == "INCOMPLETE"):
            reasons.add("MISSING_TERMINAL_OUTCOME")
        if not finish:
            complete = False
        precise_termination = (
            termination is not None
            and termination.epoch is not None
            and termination.engine_step_id is not None
        )
        if enqueue and not finish and not precise_termination:
            removal_known = False
        metric = {
            "request_id": row.get("request_id"),
            "client_success": success,
            "engine_completed": finish is not None,
            "outcome": status,
            "W_engine_ms": None,
            "S_res_ms": None,
            "T_engine_ms": None,
            "frontend_to_engine_ms": None,
            "enqueue_to_first_token_ms": None,
            "admission_to_first_token_ms": None,
            "cancelled_exposure_ms": None,
        }
        if enqueue and "FRONTEND_SUBMITTED" in trace:
            metric["frontend_to_engine_ms"] = (
                enqueue.timestamp_ns - trace["FRONTEND_SUBMITTED"].timestamp_ns
            ) / 1_000_000
        if enqueue and admission:
            queue_ns = admission.timestamp_ns - enqueue.timestamp_ns
            if queue_ns < 0:
                reasons.add("INVALID_TIMING")
            metric["W_engine_ms"] = queue_ns / 1_000_000
            if finish:
                service_ns = finish.timestamp_ns - admission.timestamp_ns
                total_ns = finish.timestamp_ns - enqueue.timestamp_ns
                if min(queue_ns, service_ns, total_ns) < 0 or total_ns != queue_ns + service_ns:
                    reasons.add("INVALID_TIMING")
                metric.update(S_res_ms=service_ns / 1_000_000, T_engine_ms=total_ns / 1_000_000)
                intervals.append(
                    (
                        join.get("epoch"),
                        join.get("engine_uid"),
                        enqueue.timestamp_ns,
                        admission.timestamp_ns,
                        finish.timestamp_ns,
                        admission.admission_decision_id,
                    )
                )
            elif precise_termination:
                metric["cancelled_exposure_ms"] = (
                    termination.timestamp_ns - admission.timestamp_ns
                ) / 1_000_000
        first = trace.get("FIRST_TOKEN_READY")
        expected, cap = row.get("expected_input_tokens"), row.get("output_tokens_max")
        observed_input, usage = row.get("input_tokens"), row.get("completion_tokens")
        if (
            not _integer(expected) or expected not in {64, 256}
            or not _integer(cap) or cap != 32
            or (observed_input is not None and (
                not _integer(observed_input) or observed_input != expected))
            or (usage is not None and (not _integer(usage) or usage > 32))
            or (success and (observed_input is None or usage is None))
        ):
            reasons.add("INVALID_TOKEN_COUNTS")
        if finish and (
            finish.payload["raw_generation_token_count"] > 32
            or (finish.payload["finish_reason"] == "length"
                and finish.payload["raw_generation_token_count"] != 32)
        ):
            reasons.add("INVALID_TOKEN_COUNTS")
        if first and first.payload["raw_generation_token_count"] != 1:
            reasons.add("INVALID_TOKEN_COUNTS")
        if first and enqueue and admission:
            metric.update(
                enqueue_to_first_token_ms=(first.timestamp_ns - enqueue.timestamp_ns) / 1_000_000,
                admission_to_first_token_ms=(first.timestamp_ns - admission.timestamp_ns)
                / 1_000_000,
            )
        if (
            finish
            and first
            and finish.payload["raw_generation_token_count"]
            < first.payload["raw_generation_token_count"]
        ):
            reasons.add("INVALID_TOKEN_COUNTS")
        if success and finish and "HTTP_STREAM_FINISHED" in trace:
            emitted = trace["HTTP_STREAM_FINISHED"].payload["emitted_completion_tokens"]
            filtered = row.get("filtered_control_tokens")
            if (
                not _integer(usage)
                or not _integer(filtered) or filtered != 0
                or usage != emitted
                or row.get("finish_reason") != finish.payload["finish_reason"]
                # Pinned batchable server blanks control text, not tokens:
                # every gen.token contributes to HTTP/client usage, including EOS.
                or finish.payload["raw_generation_token_count"] != emitted
            ):
                reasons.add("INVALID_TOKEN_COUNTS")
        metrics.append(metric)
    return reasons, metrics, intervals, outcomes, complete, removal_known


def _state(events):
    reasons = set()
    decisions = defaultdict(list)
    epochs = defaultdict(list)
    for event in events:
        if event.kind in {"FIRST_ADMITTED", "ADMISSION_SNAPSHOT"}:
            if event.admission_decision_id is None:
                reasons.add("INVALID_ADMISSION_STATE")
            decisions[event.epoch, event.admission_decision_id].append(event)
        elif event.admission_decision_id is not None:
            reasons.add("INVALID_ADMISSION_STATE")
        if event.kind in _ENGINE or (
            event.kind == "REQUEST_TERMINATED" and event.epoch is not None
            and event.engine_step_id is not None
        ):
            epochs[event.epoch].append(event)
        if event.kind in {"FRONTEND_SUBMITTED", "ENGINE_ENQUEUED", "HTTP_STREAM_FINISHED"}:
            if event.engine_step_id is not None:
                reasons.add("INVALID_STEP_SEQUENCE")
        elif event.kind != "REQUEST_TERMINATED" and not _integer(event.engine_step_id):
            reasons.add("INVALID_STEP_SEQUENCE")
    for group in decisions.values():
        admissions = [e for e in group if e.kind == "FIRST_ADMITTED"]
        snapshots = [e for e in group if e.kind == "ADMISSION_SNAPSHOT"]
        if len(snapshots) != 1 or not admissions:
            reasons.add("INVALID_ADMISSION_STATE")
            continue
        snapshot = snapshots[0]
        p = snapshot.payload
        first_seq = min(e.producer_seq for e in group)
        last_seq = max(e.producer_seq for e in group)
        if (
            len({(e.engine_step_id, e.producer_id) for e in group}) != 1
            or {e.engine_uid for e in admissions} != set(p["newly_admitted_uids"])
            or len(admissions) != len(p["newly_admitted_uids"])
            or any(
                e.producer_id == snapshot.producer_id
                and first_seq < e.producer_seq < last_seq
                and (e.epoch, e.admission_decision_id) !=
                    (snapshot.epoch, snapshot.admission_decision_id)
                for e in events
            )
            or any(
                e.payload["C_adm"] != p["C_adm"] or e.payload["Q_adm"] != p["Q_adm"]
                for e in admissions
            )
        ):
            reasons.add("INVALID_ADMISSION_STATE")
    for epoch, stream in epochs.items():
        if epoch is None or len({e.producer_id for e in stream}) != 1:
            reasons.add("INVALID_ADMISSION_STATE")
        stream.sort(key=lambda e: (e.timestamp_ns, e.producer_seq))
        waiting, active, ended, applied = set(), set(), set(), set()
        last_step, last_decision = -1, -1
        for event in stream:
            uid, kind = event.engine_uid, event.kind
            if event.engine_step_id is not None:
                if event.engine_step_id < last_step:
                    reasons.add("INVALID_STEP_SEQUENCE")
                last_step = event.engine_step_id
            if kind == "ENGINE_ENQUEUED":
                if uid in waiting | active | ended:
                    reasons.add("INVALID_ADMISSION_STATE")
                waiting.add(uid)
            elif kind in {"FIRST_ADMITTED", "ADMISSION_SNAPSHOT"}:
                decision = event.admission_decision_id
                if decision in applied:
                    continue
                applied.add(decision)
                if decision is None or decision <= last_decision:
                    reasons.add("INVALID_ADMISSION_STATE")
                else:
                    last_decision = decision
                snapshots = [
                    e for e in decisions[epoch, decision] if e.kind == "ADMISSION_SNAPSHOT"
                ]
                if len(snapshots) != 1:
                    continue
                p = snapshots[0].payload
                new = set(p["newly_admitted_uids"])
                if not new <= waiting or new & (active | ended):
                    reasons.add("INVALID_ADMISSION_STATE")
                waiting -= new
                active |= new
                if (
                    set(p["active_uids"]) != active
                    or set(p["waiting_uids"]) != waiting
                    or active & waiting
                    or p["C_adm"] != len(active)
                    or p["Q_adm"] != len(waiting)
                ):
                    reasons.add("INVALID_ADMISSION_STATE")
            elif kind in {"FIRST_TOKEN_READY", "GENERATION_FINISHED"}:
                if uid not in active:
                    reasons.add("INVALID_ADMISSION_STATE")
                if kind == "GENERATION_FINISHED":
                    active.discard(uid)
                    ended.add(uid)
            elif kind == "REQUEST_TERMINATED":
                if event.engine_step_id is not None:
                    waiting.discard(uid)
                    active.discard(uid)
                    ended.add(uid)
    return reasons


def validate_engine_events(
    events: Sequence[EngineEvent],
    joins: Sequence[Mapping[str, object]],
    manifest: Mapping[str, object],
    execution: Mapping[str, object],
    client_rows: Sequence[Mapping[str, object]],
) -> EngineValidationReport:
    """Validate independent gates, retaining failed/partial metrics without repair."""
    caps = {
        "identity_joins": False,
        "completed_request_engine_time": False,
        "admission_state_consistency": False,
        "observed_overlap": False,
        "queued_while_active": False,
        "error_cancellation_accounting": False,
        "observed_error_outcomes": (),
        "source_clock_recorder_integrity": False,
        "telemetry_overhead": "NOT_ASSESSED",
    }
    if manifest.get("logger_enabled") is False and not events:
        return EngineValidationReport("INCONCLUSIVE_COVERAGE", ("LOGGER_DISABLED",), caps, ())
    reasons = _manifest_reasons(manifest)
    integrity = set(reasons)
    valid_events = []
    producers = defaultdict(list)
    for event in events:
        if not _event_shape(event):
            integrity.add("INVALID_EVENT_SCHEMA")
            continue
        valid_events.append(event)
        if any(getattr(event, k) != manifest.get(k) for k in _VERSIONS):
            integrity.add("INCOMPATIBLE_VERSION")
        if any(getattr(event, k) != manifest.get(k) for k in ("run_id", "server_instance_id")):
            integrity.add("INVALID_CLOCK_DOMAIN")
        producers[event.producer_id].append(event)
    for stream in producers.values():
        stream.sort(key=lambda e: e.producer_seq)
        if len({e.producer_seq for e in stream}) != len(stream):
            integrity.add("INVALID_PRODUCER_SEQUENCE")
        if any(a.timestamp_ns > b.timestamp_ns for a, b in itertools.pairwise(stream)):
            integrity.add("INVALID_TIMING")
    health = _mapping(execution.get("recorder_health"))
    if (
        health.get("enabled") is not True
        or health.get("buffer_capacity_events") != 8192
        or not _integer(health.get("overflow_count"))
        or health.get("overflow_count") != 0
        or not _integer(health.get("recorder_error_count"))
        or health.get("recorder_error_count") != 0
        or health.get("flush_failed") is not False
        or not _integer(health.get("event_count"))
        or not _integer(health.get("join_count"))
        or health.get("event_count") != len(events)
        or health.get("join_count") != len(joins)
        or len(events) > 8192
    ):
        integrity.add("RECORDER_INTEGRITY_FAILURE")
    if health.get("flushed") is not True and not execution.get("hard_crash"):
        integrity.add("RECORDER_INTEGRITY_FAILURE")
    account, partial = _accounting(execution, client_rows)
    identity, index, attempt_rows, resolved_events = _identity_index(
        valid_events, joins, client_rows, manifest
    )
    lifecycle, metrics, intervals, outcomes, complete, removal_known = _lifecycle(
        resolved_events, index, attempt_rows, partial
    )
    state = _state(valid_events)
    caps.update(
        identity_joins=not identity,
        completed_request_engine_time=complete and not lifecycle and bool(client_rows),
        admission_state_consistency=not state and removal_known and bool(valid_events),
        error_cancellation_accounting=not lifecycle and not account,
        observed_error_outcomes=tuple(sorted(outcomes)),
        source_clock_recorder_integrity=not integrity and health.get("flushed") is True,
    )
    if not (identity or state or lifecycle or integrity) and removal_known:
        decision_start = {}
        for event in valid_events:
            if event.kind in {"FIRST_ADMITTED", "ADMISSION_SNAPSHOT"}:
                key = event.epoch, event.admission_decision_id
                decision_start[key] = min(decision_start.get(key, event.timestamp_ns),
                                          event.timestamp_ns)
        for a in intervals:
            for b in intervals:
                if a[:2] == b[:2] or a[0] != b[0]:
                    continue
                if max(a[3], b[3]) < min(a[4], b[4]):
                    caps["observed_overlap"] = True
                # A group's earliest record is a conservative end for its queue
                # interval; later per-member recorder skew is not queue evidence.
                queue_end = decision_start[a[0], a[5]]
                if a[5] != b[5] and max(a[2], b[3]) < min(queue_end, b[4]):
                    caps["queued_while_active"] = True
    caps["capability_reasons"] = {
        "identity": tuple(sorted(identity)),
        "engine_time": tuple(sorted(lifecycle)),
        "state": tuple(
            sorted(state | ({"REMOVAL_TIMING_UNAVAILABLE"} if not removal_known else set()))
        ),
        "integrity": tuple(sorted(integrity)),
        "execution": tuple(sorted(account)),
    }
    invalid = integrity | account | identity | lifecycle | state
    reasons |= invalid
    if invalid:
        status = "INVALID_EVIDENCE"
    elif partial:
        status = "STOPPED_PARTIAL"
        reasons.add("INCOMPLETE_EXECUTION")
    elif any(r.get("status") != "SUCCESS" for r in client_rows):
        status = "FAILED_SMOKE"
        reasons.add("UNSUCCESSFUL_ATTEMPT")
    elif not (caps["observed_overlap"] and caps["queued_while_active"]):
        status = "INCONCLUSIVE_COVERAGE"
        reasons.add("MISSING_OVERLAP_OR_QUEUE_WITNESS")
    else:
        status = "ENGINE_EVENT_SMOKE_VERIFIED"
    return EngineValidationReport(status, tuple(sorted(reasons)), caps, tuple(metrics))
