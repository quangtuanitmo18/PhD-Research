"""Sample-size record 2026-12-04 §6D.5 F3 (and 6D.12 item 3): admission session discovery, seal status,
segment-equals-slice check, and the visible post-stop check in qualify. Synthetic campaign trees only.
"""

from __future__ import annotations

import json
from pathlib import Path

from paper1.nvidia_campaign import SEALED_FINAL_ADMISSION_LOG_SUBDIR
from paper1.nvidia_raw_evidence import (
    admission_session_status,
    admission_session_traces,
    seal_unsealed_admission_sessions,
)
from paper1.vllm_admission import (
    AdmissionEvent,
    _serialize_event_bytes,
    collector_receipt_path,
    seal_trace_from_file,
)

CAMPAIGN_ID = "main-v4-synthetic"


def _event(seq: int, rid: str, kind: str) -> AdmissionEvent:
    return AdmissionEvent(
        request_id=rid,
        engine_request_id=f"eng-{rid}",
        event_kind=kind,
        decision_id=None,
        monotonic_ns=1_000_000 + seq,
        clock_domain_id="synthetic-clock",
        running_ids=(),
        waiting_ids=(),
        preempted_ids=(),
        terminal_reason="stop" if kind == "COMPLETED" else None,
        external_request_id=f"ext-{rid}",
        event_seq=seq,
    )


def _trace_bytes(rids: tuple[str, ...] = ("r0", "r1", "r2"), start: int = 0) -> bytes:
    lines: list[bytes] = []
    seq = start
    for rid in rids:
        for kind in ("QUEUED", "FIRST_SCHEDULED", "COMPLETED"):
            lines.append(_serialize_event_bytes(_event(seq, rid, kind)))
            seq += 1
    return b"".join(lines)


def _session(campaign: Path, rel_dir: str, name: str, data: bytes | None = None) -> Path:
    trace = campaign / rel_dir / name
    trace.parent.mkdir(parents=True, exist_ok=True)
    trace.write_bytes(_trace_bytes() if data is None else data)
    collector_receipt_path(trace).write_text(
        json.dumps({"flush_status": "IN_PROGRESS"}), encoding="utf-8"
    )
    return trace


def _campaign(tmp_path: Path) -> Path:
    root = tmp_path / CAMPAIGN_ID
    root.mkdir(parents=True, exist_ok=True)
    return root


def test_only_session_traces_with_a_receipt_are_listed(tmp_path: Path) -> None:
    root = _campaign(tmp_path)
    session = _session(root, "logs/admission", "admission-main7b-c.jsonl")
    final_session = _session(root, SEALED_FINAL_ADMISSION_LOG_SUBDIR, "admission-main7b-c-2.jsonl")
    sidecar = root / "raw" / "run-1" / "evidence" / "admission-trace.jsonl"
    sidecar.parent.mkdir(parents=True)
    sidecar.write_bytes(_trace_bytes())
    no_receipt = root / "logs" / "admission" / "admission-main7b-c-3.jsonl"
    no_receipt.write_bytes(_trace_bytes())

    assert admission_session_traces(root) == sorted([session, final_session])
    assert admission_session_traces(root, include_sealed_final=False) == [session]


def test_a_symlinked_session_is_not_listed(tmp_path: Path) -> None:
    root = _campaign(tmp_path)
    real = _session(tmp_path / "elsewhere", "x", "admission-main7b-c.jsonl")
    link = root / "logs" / "admission" / "admission-main7b-c.jsonl"
    link.parent.mkdir(parents=True)
    link.symlink_to(real)
    collector_receipt_path(link).write_text("{}", encoding="utf-8")

    assert admission_session_traces(root) == []


def test_status_follows_the_seal(tmp_path: Path) -> None:
    root = _campaign(tmp_path)
    trace = _session(root, "logs/admission", "admission-main7b-c.jsonl")

    assert admission_session_status(trace) == "UNSEALED"
    seal_trace_from_file(trace, stop_mode="drain")
    assert admission_session_status(trace) == "SEALED"
    with trace.open("ab") as handle:
        handle.write(_serialize_event_bytes(_event(9, "r9", "QUEUED")))
    assert admission_session_status(trace) == "SEAL_STALE"


def test_a_failed_seal_is_reported(tmp_path: Path) -> None:
    root = _campaign(tmp_path)
    trace = _session(root, "logs/admission", "admission-main7b-c.jsonl", _trace_bytes()[:-1])
    seal_trace_from_file(trace, stop_mode="no_drain")

    assert admission_session_status(trace) == "SEAL_FAILED"


def test_seal_unsealed_sessions_seals_only_the_unsealed_ones(tmp_path: Path) -> None:
    root = _campaign(tmp_path)
    sealed = _session(root, "logs/admission", "admission-main7b-c.jsonl")
    seal_trace_from_file(sealed, stop_mode="drain")
    open_one = _session(root, "logs/admission", "admission-main7b-c-2.jsonl")
    open_final = _session(root, SEALED_FINAL_ADMISSION_LOG_SUBDIR, "admission-main7b-c-3.jsonl")

    names = seal_unsealed_admission_sessions(root, stop_mode="stop_owned")

    assert sorted(names) == sorted([open_one.name, open_final.name])
    assert admission_session_status(open_one) == "SEALED"
    assert admission_session_status(open_final) == "SEALED"
    assert seal_unsealed_admission_sessions(root, stop_mode="stop_owned") == []
