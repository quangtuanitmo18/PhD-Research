"""Sample-size record 2026-12-04 §6D.5 F1: the harness seals each Condition C session trace once the
server process group is confirmed dead (every stop path) and ``stop-owned`` seals left-over sessions.

Synthetic: a sleeper child in its own session stands in for the server; the 3-request trace is synthetic.
"""

from __future__ import annotations

import hashlib
import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from paper1 import nvidia_runtime as rt
from paper1.nvidia_raw_evidence import admission_session_status
from paper1.vllm_admission import (
    AdmissionEvent,
    _serialize_event_bytes,
    admission_seal_path,
    collector_receipt_path,
    load_admission_seal,
)

CAMPAIGN_ID = "main-v4-seal-test"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _trace_bytes() -> bytes:
    lines: list[bytes] = []
    seq = 0
    for rid in ("r0", "r1", "r2"):
        for kind in ("QUEUED", "FIRST_SCHEDULED", "COMPLETED"):
            ev = AdmissionEvent(
                request_id=rid,
                engine_request_id=f"eng-{rid}",
                event_kind=kind,
                decision_id=None,
                monotonic_ns=1_000 + seq,
                clock_domain_id="synthetic-clock",
                running_ids=(),
                waiting_ids=(),
                preempted_ids=(),
                terminal_reason="stop" if kind == "COMPLETED" else None,
                event_seq=seq,
            )
            lines.append(_serialize_event_bytes(ev))
            seq += 1
    return b"".join(lines)


_CHILD = (
    "import sys, time, pathlib\n"
    "pathlib.Path(sys.argv[1]).write_bytes(pathlib.Path(sys.argv[2]).read_bytes())\n"
    "pathlib.Path(sys.argv[3]).touch()\n"
    "time.sleep(120)\n"
)


@pytest.fixture
def procs():
    started: list[subprocess.Popen] = []
    yield started
    for p in started:
        if p.poll() is None:
            p.kill()
            p.wait()


def _manager_with_server(tmp_path: Path, procs: list, *, admission: bool = True):
    campaign = tmp_path / CAMPAIGN_ID
    trace = campaign / "logs" / "admission" / "admission-main7b-c.jsonl"
    trace.parent.mkdir(parents=True)
    source = tmp_path / "synthetic-trace.bin"
    source.write_bytes(_trace_bytes())
    ready = tmp_path / "ready"
    target = trace if admission else tmp_path / "unused.jsonl"
    proc = subprocess.Popen(
        [sys.executable, "-c", _CHILD, str(target), str(source), str(ready)],
        start_new_session=True,
    )
    procs.append(proc)
    import time

    t0 = time.monotonic()
    while not ready.exists():
        assert proc.poll() is None and time.monotonic() - t0 < 30
        time.sleep(0.01)
    mgr = rt.SingleGpuServerLifecycleManager(
        campaign,
        {"term_timeout_s": 2.0, "kill_timeout_s": 2.0, "port_release_timeout_s": 2.0},
        port=_free_port(),
    )
    mgr.active_proc = proc
    mgr.active_pid = proc.pid
    mgr.active_pgid = rt.get_process_pgid(proc.pid) or proc.pid
    mgr.active_start_identity = rt.get_process_start_identity(proc.pid)
    mgr.running_processes = ["main7b-C"]
    mgr.port_bound = True
    if admission:
        mgr.active_admission_log_path = str(trace)
    return mgr, trace, proc


def test_drain_stop_writes_a_sealed_seal(tmp_path: Path, procs: list) -> None:
    mgr, trace, proc = _manager_with_server(tmp_path, procs)

    mgr._terminate_owned_process_and_release_port("main7b-C", stop_mode="drain")

    assert proc.poll() is not None
    seal = load_admission_seal(trace)
    assert seal is not None
    assert seal["status"] == "SEALED"
    assert seal["stop_mode"] == "drain"
    assert mgr.last_admission_seal is not None
    assert mgr.last_admission_seal["trace_sha256"] == hashlib.sha256(trace.read_bytes()).hexdigest()
    assert mgr.admission_seal_errors == []
    assert f"admission_seal status=SEALED trace={trace.name}" in mgr.transition_log
    assert mgr.active_admission_log_path is None


def test_stop_without_drain_marks_the_seal_no_drain(tmp_path: Path, procs: list) -> None:
    mgr, trace, _proc = _manager_with_server(tmp_path, procs)

    mgr.stop_without_drain()

    seal = load_admission_seal(trace)
    assert seal is not None
    assert seal["stop_mode"] == "no_drain"
    assert seal["status"] == "SEALED"


def test_drain_and_stop_marks_the_seal_drain(tmp_path: Path, procs: list, monkeypatch) -> None:
    mgr, trace, _proc = _manager_with_server(tmp_path, procs)
    monkeypatch.setattr(mgr, "quiesce_and_drain", lambda timeout_s: None)

    mgr.drain_and_stop()

    seal = load_admission_seal(trace)
    assert seal is not None
    assert seal["stop_mode"] == "drain"


def test_a_failed_drain_marks_the_seal_drain_failed(tmp_path: Path, procs: list, monkeypatch) -> None:
    mgr, trace, _proc = _manager_with_server(tmp_path, procs)

    def failing(timeout_s):
        raise rt.DrainFailureError("synthetic drain failure")

    monkeypatch.setattr(mgr, "quiesce_and_drain", failing)

    with pytest.raises(rt.DrainFailureError):
        mgr.drain_and_stop()

    seal = load_admission_seal(trace)
    assert seal is not None
    assert seal["stop_mode"] == "drain_failed"


def test_a_seal_error_does_not_fail_the_stop(tmp_path: Path, procs: list) -> None:
    mgr, trace, proc = _manager_with_server(tmp_path, procs)
    admission_seal_path(trace).write_text("{}", encoding="utf-8")

    mgr._terminate_owned_process_and_release_port("main7b-C", stop_mode="drain")

    assert proc.poll() is not None
    assert mgr.admission_seal_errors
    assert mgr.last_admission_seal is None
    assert any(
        line == f"admission_seal_error trace={trace.name} error=FileExistsError"
        for line in mgr.transition_log
    )
    assert f"port_released port={mgr.port}" in mgr.transition_log
    assert mgr.port_bound is False


def test_no_seal_without_an_admission_path(tmp_path: Path, procs: list) -> None:
    mgr, trace, _proc = _manager_with_server(tmp_path, procs, admission=False)

    mgr._terminate_owned_process_and_release_port("main7b-A", stop_mode="drain")

    assert not admission_seal_path(trace).exists()
    assert mgr.last_admission_seal is None
    assert mgr.admission_seal_errors == []
    assert not any(line.startswith("admission_seal") for line in mgr.transition_log)


def test_stop_owned_seals_left_over_sessions(tmp_path: Path) -> None:
    campaign = tmp_path / CAMPAIGN_ID
    trace = campaign / "logs" / "admission" / "admission-main7b-c.jsonl"
    trace.parent.mkdir(parents=True)
    trace.write_bytes(_trace_bytes())
    collector_receipt_path(trace).write_text(json.dumps({"flush_status": "IN_PROGRESS"}), encoding="utf-8")

    report = rt.stop_owned_campaign(campaign, campaign_id=CAMPAIGN_ID)

    assert report["terminated_via"] == "NONE"
    assert admission_session_status(trace) == "SEALED"
    seal = load_admission_seal(trace)
    assert seal is not None
    assert seal["stop_mode"] == "stop_owned"
    assert seal["collector_receipt_flush_status"] == "IN_PROGRESS"


def test_a_seal_file_claims_the_trace_name(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs" / "admission"
    log_dir.mkdir(parents=True)
    (log_dir / "admission-main7b-c.jsonl.seal.json").write_text("{}", encoding="utf-8")

    assert rt.condition_c_admission_log_path_for_start(log_dir, "main7b") == log_dir / "admission-main7b-c-2.jsonl"
