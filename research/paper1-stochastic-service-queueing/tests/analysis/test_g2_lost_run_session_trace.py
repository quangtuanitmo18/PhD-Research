"""Item 63 (F2; reviewer round-17 ruling, Category A under the signed G2 addendum §3): the lost run's admission trace
read from the sealed session trace in the export when no per-run segment was cut.

R2 run 4 (2026-12-15): the forced loss ended DEV run RHO040 seed 47 at an unconfirmed stop; no
``evidence/admission-trace.jsonl`` segment was cut, so G2's descriptive block said ``read: false`` ("no
admission-trace sidecar"), while the sealed session log ``logs/admission/admission-main7b-c-16.jsonl`` holds the run's
lines. Ruling: (1) read the lost run's rows from that sealed session trace (seal checked) and compute the four counts
with G2's own ``k_semantics``; (2) if the trace cannot be tied uniquely to the run: NOT_AVAILABLE with the reason;
never in the gate; (3) test on the run-4 tree (done on a copy in the Mac rerun; these tests are synthetic).

The segment is cut as the pod cuts it (``nvidia_commands._trace_segment_start``: the mark is taken after the warmup,
at measurement start; the segment runs to the end of the run): from the line after the run's last warmup event to the
end of the sealed log, every line naming one of the run's measurement requests. No FINAL data.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from analysis.preregistered import wp5_gates as w
from paper1.vllm_admission import EVENT_SCHEMA_VERSION as EVENT_SCHEMA

DEV = "nvidia-campaign-v4-dev"
LOST = f"{DEV}-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed47"
OTHER = f"{DEV}-main7b-OPEN-DEV-RHO092-NATURAL_EOS-seed47"


def _ev(seq: int, t: int, kind: str, ext: str, *, decision: str | None = None, running=(), waiting=()) -> dict:
    return {"event_seq": seq, "monotonic_ns": t, "event_kind": kind, "external_request_id": ext,
            "engine_request_id": f"{ext}-e", "decision_id": decision, "running_ids": list(running),
            "waiting_ids": list(waiting), "preempted_ids": [], "schema_version": EVENT_SCHEMA}


def _measurement(run_id: str, n: int, start_seq: int, t0: int, *, blocked: int) -> list[dict]:
    """n requests: QUEUED then FIRST_SCHEDULED (one decision each) then COMPLETED; the first ``blocked`` decisions
    leave a request waiting with fewer than K running."""
    out = []
    seq, t = start_seq, t0
    for i in range(n):
        ext = f"chatcmpl-{run_id}-measurement-{i:05d}"
        out.append(_ev(seq, t, "QUEUED", ext, waiting=[f"{ext}-e"]))
        seq, t = seq + 1, t + 10
        out.append(_ev(seq, t, "FIRST_SCHEDULED", ext, decision=f"d{seq}", running=[f"{ext}-e"],
                       waiting=["someone-e"] if i < blocked else []))
        seq, t = seq + 1, t + 10
        out.append(_ev(seq, t, "COMPLETED", ext))
        seq, t = seq + 1, t + 10
    return out


def _warmup(run_id: str, n: int, start_seq: int, t0: int) -> list[dict]:
    out = []
    for i in range(n):
        ext = f"chatcmpl-{run_id}-warmup-{i:05d}"
        out += [_ev(start_seq + 2 * i, t0 + 20 * i, "QUEUED", ext, waiting=[f"{ext}-e"]),
                _ev(start_seq + 2 * i + 1, t0 + 20 * i + 10, "COMPLETED", ext)]
    return out


def _session(campaign: Path, name: str, events: list[dict], *, seal: bool = True, seal_sha: str | None = None,
             status: str = "SEALED") -> Path:
    d = campaign / "logs" / "admission"
    d.mkdir(parents=True, exist_ok=True)
    path = d / name
    data = b"".join(json.dumps(e).encode() + b"\n" for e in events)
    path.write_bytes(data)
    if seal:
        (d / f"{name}.seal.json").write_text(json.dumps({
            "schema_version": "paper1-admission-seal-v1", "status": status, "trace_name": name,
            "trace_sha256": seal_sha or hashlib.sha256(data).hexdigest(), "size_bytes": len(data),
            "line_count": len(events), "defects": []}))
    return path


def _standard(campaign: Path, **kw) -> list[dict]:
    events = _measurement(OTHER, 4, 0, 1_000, blocked=0)
    events += _warmup(LOST, 3, len(events), 5_000)
    events += _measurement(LOST, 6, len(events), 9_000, blocked=2)
    _session(campaign, "admission-main7b-c-16.jsonl", events, **kw)
    return events


def test_the_lost_runs_counts_come_from_the_sealed_session_log(tmp_path: Path) -> None:
    events = _standard(tmp_path)
    got = w.lost_run_session_trace(tmp_path, LOST, "main7b")
    assert got["read"] is True and got["source"] == w.LOST_TRACE_SOURCE_SESSION_LOG
    assert got["session_log"] == "logs/admission/admission-main7b-c-16.jsonl"
    seg = [e for e in events if f"{LOST}-measurement-" in e["external_request_id"]]
    want = w.k_semantics(seg, initial_running_ids=())
    assert (got["decisions"], got["blocked_decisions"], got["max_running"]) == (
        want["decisions"], want["blocked_decisions"], want["max_running"]) == (6, 2, 1)
    assert got["segment"] == {"first_event_seq": seg[0]["event_seq"], "last_event_seq": seg[-1]["event_seq"],
                              "lines": len(seg)}
    assert got["trace_sha256"] == hashlib.sha256(
        (tmp_path / "logs" / "admission" / "admission-main7b-c-16.jsonl").read_bytes()).hexdigest()
    # the fourth count (reviewer round-19 ruling item 67): trace-derived, labelled; no PREEMPTED event here -> 0
    assert got["preempted_attempts"] == 0
    assert got["preempted_attempts_source"] == "trace-derived; not the definition of G2 (c)"


def test_a_seal_that_does_not_match_the_log_is_not_available(tmp_path: Path) -> None:
    _standard(tmp_path, seal_sha="0" * 64)
    got = w.lost_run_session_trace(tmp_path, LOST, "main7b")
    assert got["read"] is False and got["status"] == "NOT_AVAILABLE" and "seal" in got["reason"]


def test_an_unsealed_log_is_not_available(tmp_path: Path) -> None:
    _standard(tmp_path, seal=False)
    got = w.lost_run_session_trace(tmp_path, LOST, "main7b")
    assert got["status"] == "NOT_AVAILABLE" and "seal" in got["reason"]


def test_a_run_named_in_two_session_logs_is_not_available(tmp_path: Path) -> None:
    _standard(tmp_path)
    _session(tmp_path, "admission-main7b-c-17.jsonl", _measurement(LOST, 1, 0, 50_000, blocked=0))
    got = w.lost_run_session_trace(tmp_path, LOST, "main7b")
    assert got["status"] == "NOT_AVAILABLE" and "more than one" in got["reason"]


def test_another_runs_line_inside_the_segment_is_not_available(tmp_path: Path) -> None:
    events = _warmup(LOST, 2, 0, 1_000)
    events += _measurement(LOST, 2, len(events), 5_000, blocked=0)
    events += _measurement(OTHER, 1, len(events), 9_000, blocked=0)
    _session(tmp_path, "admission-main7b-c-16.jsonl", events)
    got = w.lost_run_session_trace(tmp_path, LOST, "main7b")
    assert got["status"] == "NOT_AVAILABLE" and OTHER in got["reason"]


def test_a_run_named_in_no_session_log_is_not_available(tmp_path: Path) -> None:
    _session(tmp_path, "admission-main7b-c-16.jsonl", _measurement(OTHER, 2, 0, 1_000, blocked=0))
    got = w.lost_run_session_trace(tmp_path, LOST, "main7b")
    assert got["status"] == "NOT_AVAILABLE" and "no sealed session log" in got["reason"]


def test_g2_falls_back_to_the_session_log_and_never_gates(tmp_path: Path) -> None:
    """``_lost_run_trace`` (the G2 descriptive block): a bundle without a trace sidecar (EARLY_RETURN, the run-4
    shape) is read from the sealed session log; the per-run sidecar keeps priority when present."""
    _standard(tmp_path)
    run_dir = tmp_path / "raw" / LOST
    run_dir.mkdir(parents=True)
    bundle = json.dumps({"outcome": {"observations": [], "raw_evidence": {
        "status": "RAW_CAPTURE_MISSING", "missing_reason": "EARLY_RETURN", "sidecars": {}}}}).encode()
    (run_dir / "bundle.json").write_bytes(bundle)
    entry = {"status": "PARTIAL", "reason": "BUDGET_CEILING_EXCEEDED", "model_id": "main7b",
             "bundle_sha256": hashlib.sha256(bundle).hexdigest()}
    got = w._lost_run_trace(tmp_path, LOST, entry)
    assert got["read"] is True and got["source"] == w.LOST_TRACE_SOURCE_SESSION_LOG
    assert got["per_run_segment"] == "no admission-trace sidecar"
    assert (got["decisions"], got["blocked_decisions"]) == (6, 2)
    # no session log either: the sidecar reason stays first in the reason (G2 addendum test reads it)
    (tmp_path / "logs" / "admission" / "admission-main7b-c-16.jsonl").unlink()
    gone = w._lost_run_trace(tmp_path, LOST, entry)
    assert gone["read"] is False and gone["reason"].startswith("no admission-trace sidecar")
    assert gone["status"] == "NOT_AVAILABLE"


# --- Reviewer round-19 ruling item 67: the preempted count of the lost run from its trace segment ---------------


def test_the_preempted_count_is_the_distinct_request_ids_with_a_preempted_event(tmp_path: Path) -> None:
    events = _measurement(OTHER, 2, 0, 1_000, blocked=0)
    events += _warmup(LOST, 2, len(events), 5_000)
    seg = _measurement(LOST, 5, len(events), 9_000, blocked=0)
    m0, m3 = f"chatcmpl-{LOST}-measurement-00000", f"chatcmpl-{LOST}-measurement-00003"
    t_last = seg[-1]["monotonic_ns"]
    # request 0 preempted twice, request 3 once: 2 distinct request ids (3 PREEMPTED events)
    pre = [_ev(len(events) + len(seg) + i, t_last + 10 * (i + 1), "PREEMPTED", ext)
           for i, ext in enumerate((m0, m3, m0))]
    # a PREEMPTED event of the warmup (before the segment) and of another run's log are not counted
    events = events[:-1] + [_ev(events[-1]["event_seq"], events[-1]["monotonic_ns"], "PREEMPTED",
                                f"chatcmpl-{LOST}-warmup-00001")] + seg + pre
    _session(tmp_path, "admission-main7b-c-16.jsonl", events)
    got = w.lost_run_session_trace(tmp_path, LOST, "main7b")
    assert got["read"] is True and got["preempted_attempts"] == 2
    assert got["preempted_attempts_source"] == w.LOST_TRACE_PREEMPTED_LABEL
    assert "not the definition of G2 (c)" in got["preempted_attempts_note"]
    assert w.preempted_requests_in_segment(seg + pre) == (2, None)


def test_the_preempted_count_is_null_with_a_reason_when_the_trace_has_no_such_event_type(tmp_path: Path) -> None:
    old = [{k: v for k, v in e.items() if k != "schema_version"} | {"schema_version": "paper1-vllm-admission-event-v1"}
           for e in _measurement(LOST, 3, 0, 1_000, blocked=0)]
    count, reason = w.preempted_requests_in_segment(old)
    assert count is None and "does not carry the PREEMPTED event type" in reason
    _session(tmp_path, "admission-main7b-c-16.jsonl", old)
    got = w.lost_run_session_trace(tmp_path, LOST, "main7b")
    assert got["read"] is True and got["preempted_attempts"] is None
    assert "does not carry the PREEMPTED event type" in got["preempted_attempts_note"]
