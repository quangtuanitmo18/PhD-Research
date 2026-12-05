"""Sample-size record 2026-12-04 §6D.5 F1: the harness seals a Condition C session trace from the file.

All traces here are synthetic (three requests, QUEUED / FIRST_SCHEDULED / COMPLETED each).
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from paper1.vllm_admission import (
    ADMISSION_SEAL_SCHEMA,
    SEAL_STOP_MODES,
    AdmissionEvent,
    _serialize_event_bytes,
    admission_seal_path,
    collector_receipt_path,
    load_admission_seal,
    seal_trace_from_file,
)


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


def _trace_lines() -> list[bytes]:
    lines: list[bytes] = []
    seq = 0
    for rid in ("r0", "r1", "r2"):
        for kind in ("QUEUED", "FIRST_SCHEDULED", "COMPLETED"):
            lines.append(_serialize_event_bytes(_event(seq, rid, kind)))
            seq += 1
    return lines


def _write_trace(path: Path, lines: list[bytes]) -> bytes:
    data = b"".join(lines)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return data


def _trace_path(tmp_path: Path, name: str = "admission-main7b-c.jsonl") -> Path:
    return tmp_path / "camp" / "logs" / "admission" / name


def test_a_complete_drained_trace_is_sealed(tmp_path: Path) -> None:
    trace = _trace_path(tmp_path)
    data = _write_trace(trace, _trace_lines())

    seal = seal_trace_from_file(trace, stop_mode="drain", utc="2026-12-05T00:00:00Z")

    assert seal["schema_version"] == ADMISSION_SEAL_SCHEMA
    assert seal["sealed_by"] == "harness-post-stop"
    assert seal["status"] == "SEALED"
    assert seal["defects"] == []
    assert seal["stop_mode"] == "drain"
    assert seal["trace_name"] == trace.name
    assert seal["line_count"] == 9
    assert seal["last_event_seq"] == 8
    assert seal["requests"] == 3
    assert seal["requests_without_terminal"] == 0
    assert seal["requests_with_extra_terminal"] == 0
    assert seal["size_bytes"] == len(data)
    assert seal["trace_sha256"] == hashlib.sha256(data).hexdigest()
    assert seal["dropped_count"] == "unattested"
    assert seal["captured_count"] is None
    assert seal["collector_receipt_flush_status"] == "MISSING"
    assert seal["utc"] == "2026-12-05T00:00:00Z"
    assert admission_seal_path(trace) == trace.with_name(f"{trace.name}.seal.json")
    assert admission_seal_path(trace).is_file()
    assert load_admission_seal(trace) == seal


def test_a_kill_mid_line_fails_the_seal(tmp_path: Path) -> None:
    trace = _trace_path(tmp_path)
    lines = _trace_lines()
    lines[-1] = lines[-1].rstrip(b"\n")
    _write_trace(trace, lines)

    seal = seal_trace_from_file(trace, stop_mode="no_drain")

    assert "TRUNCATED_LAST_LINE" in seal["defects"]
    assert seal["status"] == "SEAL_FAILED"


def test_a_gap_in_event_seq_fails_the_seal(tmp_path: Path) -> None:
    trace = _trace_path(tmp_path)
    lines = _trace_lines()
    del lines[3]
    _write_trace(trace, lines)

    seal = seal_trace_from_file(trace, stop_mode="drain")

    assert "EVENT_SEQ_NOT_CONTIGUOUS" in seal["defects"]
    assert seal["status"] == "SEAL_FAILED"


def test_an_invalid_json_line_fails_the_seal(tmp_path: Path) -> None:
    trace = _trace_path(tmp_path)
    lines = _trace_lines()
    lines[4] = b"{not json\n"
    _write_trace(trace, lines)

    seal = seal_trace_from_file(trace, stop_mode="drain")

    assert "INVALID_JSON_LINE" in seal["defects"]
    assert seal["status"] == "SEAL_FAILED"


def test_open_requests_fail_only_a_drained_stop(tmp_path: Path) -> None:
    # Reviewer ruling (3): a non-drained stop records the open requests and stays SEALED.
    lines = _trace_lines()[:-1]
    drained = _trace_path(tmp_path, "admission-main7b-c.jsonl")
    _write_trace(drained, lines)
    seal = seal_trace_from_file(drained, stop_mode="drain")
    assert seal["status"] == "SEAL_FAILED"
    assert "MISSING_TERMINAL_EVENT" in seal["defects"]
    assert seal["requests_without_terminal"] == 1

    not_drained = _trace_path(tmp_path, "admission-main7b-c-2.jsonl")
    _write_trace(not_drained, lines)
    seal = seal_trace_from_file(not_drained, stop_mode="no_drain")
    assert seal["status"] == "SEALED"
    assert seal["defects"] == []
    assert seal["requests_without_terminal"] == 1


def test_two_terminal_events_fail_the_seal(tmp_path: Path) -> None:
    trace = _trace_path(tmp_path)
    lines = _trace_lines()
    lines.append(_serialize_event_bytes(_event(9, "r1", "COMPLETED")))
    _write_trace(trace, lines)

    seal = seal_trace_from_file(trace, stop_mode="no_drain")

    assert "EXTRA_TERMINAL_EVENT" in seal["defects"]
    assert seal["requests_with_extra_terminal"] == 1
    assert seal["status"] == "SEAL_FAILED"


def test_an_empty_trace_is_sealed_with_zero_lines(tmp_path: Path) -> None:
    trace = _trace_path(tmp_path)
    _write_trace(trace, [])

    seal = seal_trace_from_file(trace, stop_mode="drain")

    assert seal["status"] == "SEALED"
    assert seal["line_count"] == 0
    assert seal["last_event_seq"] is None
    assert seal["requests"] == 0
    assert seal["size_bytes"] == 0


def test_a_missing_trace_fails_the_seal(tmp_path: Path) -> None:
    trace = _trace_path(tmp_path)
    trace.parent.mkdir(parents=True)

    seal = seal_trace_from_file(trace, stop_mode="startup_failure")

    assert seal["status"] == "SEAL_FAILED"
    assert seal["defects"] == ["TRACE_MISSING"]
    assert seal["trace_sha256"] is None


def test_a_second_seal_is_refused(tmp_path: Path) -> None:
    trace = _trace_path(tmp_path)
    _write_trace(trace, _trace_lines())
    first = seal_trace_from_file(trace, stop_mode="drain")
    before = admission_seal_path(trace).read_bytes()

    with pytest.raises(FileExistsError):
        seal_trace_from_file(trace, stop_mode="no_drain")

    assert admission_seal_path(trace).read_bytes() == before
    assert load_admission_seal(trace) == first


def test_unknown_stop_mode_is_refused(tmp_path: Path) -> None:
    trace = _trace_path(tmp_path)
    _write_trace(trace, _trace_lines())

    with pytest.raises(ValueError):
        seal_trace_from_file(trace, stop_mode="graceful")

    assert not admission_seal_path(trace).exists()
    assert "graceful" not in SEAL_STOP_MODES


def test_a_symlinked_trace_is_refused(tmp_path: Path) -> None:
    real = tmp_path / "real.jsonl"
    _write_trace(real, _trace_lines())
    trace = _trace_path(tmp_path)
    trace.parent.mkdir(parents=True)
    trace.symlink_to(real)

    with pytest.raises(OSError):
        seal_trace_from_file(trace, stop_mode="drain")

    assert not admission_seal_path(trace).exists()


def test_the_collector_receipt_is_left_untouched(tmp_path: Path) -> None:
    trace = _trace_path(tmp_path)
    _write_trace(trace, _trace_lines())
    receipt = collector_receipt_path(trace)
    receipt.write_text(json.dumps({"flush_status": "IN_PROGRESS"}), encoding="utf-8")
    os.utime(receipt, ns=(1_700_000_000_000_000_000, 1_700_000_000_000_000_000))
    before_bytes = receipt.read_bytes()
    before_mtime = receipt.stat().st_mtime_ns

    seal = seal_trace_from_file(trace, stop_mode="drain")

    assert seal["collector_receipt_flush_status"] == "IN_PROGRESS"
    assert receipt.read_bytes() == before_bytes
    assert receipt.stat().st_mtime_ns == before_mtime


def test_no_seal_returns_none(tmp_path: Path) -> None:
    trace = _trace_path(tmp_path)
    _write_trace(trace, _trace_lines())

    assert load_admission_seal(trace) is None


def test_a_crash_mid_write_leaves_no_seal_and_no_temp_file(tmp_path: Path, monkeypatch) -> None:
    # Review m3: the seal is published atomically, so a crash never leaves a truncated seal that
    # would block a later seal for good.
    trace = _trace_path(tmp_path)
    _write_trace(trace, _trace_lines())
    real_fsync = os.fsync
    calls = {"n": 0}

    def failing_fsync(fd: int) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("synthetic crash during the seal write")
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", failing_fsync)
    with pytest.raises(OSError):
        seal_trace_from_file(trace, stop_mode="drain")
    monkeypatch.setattr(os, "fsync", real_fsync)

    assert not admission_seal_path(trace).exists()
    assert sorted(p.name for p in trace.parent.iterdir()) == [trace.name]
    assert seal_trace_from_file(trace, stop_mode="drain")["status"] == "SEALED"
    assert sorted(p.name for p in trace.parent.iterdir()) == sorted(
        [trace.name, admission_seal_path(trace).name]
    )
