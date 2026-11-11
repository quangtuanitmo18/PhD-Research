"""Per-run Condition C trace segments (raw-evidence spec addendum 2026-11-11).

One trace file per server start holds many runs.  Each run marks where its segment starts
(byte offset after the last complete line, next event_seq), the capture reads only that
segment, and the parser checks event_seq contiguity from the marked value.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from paper1.nvidia_commands import (
    _make_production_admission_collector,
    _read_admission_capture,
    _trace_segment_start,
    parse_admission_trace_bytes,
)
from paper1.vllm_admission import (
    VllmAdmissionCollector,
    verify_collector_trace_segment_bytes,
)
from tests.test_nvidia_raw_evidence import _receipt_bytes_for

_GOLDEN = Path(__file__).parent / "fixtures" / "raw_evidence" / "golden-pre-v13-events.json"


def _golden() -> tuple[list[bytes], str, str]:
    """Lines (with EOL) of the shared two-run LF dry-run trace, and its two run ids."""
    g = json.loads(_GOLDEN.read_text(encoding="utf-8"))
    lines = g["traces"]["lf"].encode("utf-8").splitlines(keepends=True)
    r0 = g["cases"]["lf_no_receipt_prefix"]["spec"]["run_id"]
    r1 = g["cases"]["crlf_receipt_prefix"]["spec"]["run_id"]
    return lines, r0, r1


def _split_before_run(lines: list[bytes], run_id: str) -> int:
    """Index of the first line mentioning ``run_id``: no earlier line belongs to that run."""
    for i, ln in enumerate(lines):
        if run_id.encode() in ln:
            return i
    raise AssertionError(f"{run_id} not in trace")


def _astuples(events) -> list[tuple]:
    return [dataclasses.astuple(e) for e in events]


def test_segment_start_is_after_the_last_complete_line(tmp_path: Path) -> None:
    lines, _r0, _r1 = _golden()
    trace = tmp_path / "t.jsonl"
    trace.write_bytes(b"")
    assert _trace_segment_start(trace) == {"byte_offset": 0, "first_event_seq": 0}
    body = b"".join(lines[:3])
    trace.write_bytes(body + lines[3][:10])  # a partial 4th line is not part of the prefix
    expected = {"byte_offset": len(body), "first_event_seq": 3}
    assert _trace_segment_start(trace) == expected
    # a tail window shorter than one line falls back to a full scan with the same answer
    assert _trace_segment_start(trace, window=8) == expected


def test_reader_checks_contiguity_from_first_event_seq() -> None:
    lines, _r0, _r1 = _golden()
    segment = b"".join(lines[2:5]).decode("utf-8")
    events = VllmAdmissionCollector.read_jsonl_events_from_text(
        segment, allow_incomplete=True, first_event_seq=2
    )
    assert [e.event_seq for e in events] == [2, 3, 4]
    with pytest.raises(ValueError, match="Non-contiguous event_seq"):
        VllmAdmissionCollector.read_jsonl_events_from_text(segment, allow_incomplete=True)


def test_segment_parse_equals_full_parse_for_the_later_run() -> None:
    lines, _r0, r1 = _golden()
    k = _split_before_run(lines, r1)
    assert k > 0
    full = parse_admission_trace_bytes(b"".join(lines), None, request_id_prefix=f"{r1}-")
    seg = parse_admission_trace_bytes(
        b"".join(lines[k:]), None, request_id_prefix=f"{r1}-", first_event_seq=k
    )
    assert _astuples(seg) == _astuples(full)
    # zero offset is the unchanged whole-file path
    assert _astuples(
        parse_admission_trace_bytes(
            b"".join(lines), None, request_id_prefix=f"{r1}-", first_event_seq=0
        )
    ) == _astuples(full)


def test_segment_with_final_receipt_checks_count_not_whole_file_sha() -> None:
    lines, _r0, r1 = _golden()
    k = _split_before_run(lines, r1)
    full_bytes = b"".join(lines)
    receipt = _receipt_bytes_for(full_bytes)
    segment = b"".join(lines[k:])
    ok = verify_collector_trace_segment_bytes(segment, receipt, first_event_seq=k)
    assert ok.success
    bad_count = verify_collector_trace_segment_bytes(segment, receipt, first_event_seq=k + 1)
    assert not bad_count.success and "count" in str(bad_count.write_error)
    cut = verify_collector_trace_segment_bytes(segment[:-1], receipt, first_event_seq=k)
    assert not cut.success

    seg_events = parse_admission_trace_bytes(
        segment, receipt, request_id_prefix=f"{r1}-", first_event_seq=k
    )
    full_events = parse_admission_trace_bytes(full_bytes, receipt, request_id_prefix=f"{r1}-")
    assert _astuples(seg_events) == _astuples(full_events)
    with pytest.raises(ValueError, match="not complete/healthy"):
        parse_admission_trace_bytes(
            segment, receipt, request_id_prefix=f"{r1}-", first_event_seq=k + 1
        )


def _hook(trace: Path):
    rt_cfg = {"c_admission_log_path": str(trace)}
    return _make_production_admission_collector(rt_cfg, trace.parent, object(), {})


def test_hook_marks_then_captures_only_the_runs_segment(tmp_path: Path) -> None:
    lines, _r0, r1 = _golden()
    k = _split_before_run(lines, r1)
    trace = tmp_path / "admission-main7b-c.jsonl"
    trace.write_bytes(b"".join(lines[:k]))  # earlier runs on the same server start
    hook = _hook(trace)
    hook.mark_run_start(r1)
    with trace.open("ab") as fh:  # this run's events arrive after the mark
        fh.write(b"".join(lines[k:]))

    events, _cfg, capture = hook(r1, None)
    assert capture["trace_bytes"] == b"".join(lines[k:])
    assert capture["segment"] == {"byte_offset": len(b"".join(lines[:k])), "first_event_seq": k}
    assert capture["source_path"] == str(trace)
    full = parse_admission_trace_bytes(b"".join(lines), None, request_id_prefix=f"{r1}-")
    assert _astuples(events) == _astuples(full)


def test_hook_without_mark_reads_the_whole_file(tmp_path: Path) -> None:
    lines, _r0, r1 = _golden()
    trace = tmp_path / "admission-main7b-c.jsonl"
    trace.write_bytes(b"".join(lines))
    _events, _cfg, capture = _hook(trace)(r1, None)
    assert capture["trace_bytes"] == b"".join(lines)
    assert capture["segment"] is None


def test_capture_rejects_a_segment_from_another_trace_or_a_torn_boundary(tmp_path: Path) -> None:
    lines, _r0, _r1 = _golden()
    trace = tmp_path / "a.jsonl"
    trace.write_bytes(b"".join(lines))
    cfg = {"c_admission_log_path": str(trace)}
    other = {"source_path": str(tmp_path / "b.jsonl"), "byte_offset": 0, "first_event_seq": 0}
    with pytest.raises(ValueError, match="marked .* trace"):
        _read_admission_capture(cfg, tmp_path, segment_start=other)
    torn = {"source_path": str(trace), "byte_offset": len(lines[0]) - 1, "first_event_seq": 1}
    with pytest.raises(ValueError, match="line boundary"):
        _read_admission_capture(cfg, tmp_path, segment_start=torn)
    beyond = {"source_path": str(trace), "byte_offset": 10**9, "first_event_seq": 99}
    with pytest.raises(ValueError, match="shorter than"):
        _read_admission_capture(cfg, tmp_path, segment_start=beyond)


def test_failed_remark_drops_a_stale_mark_and_reads_the_whole_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import paper1.nvidia_commands as cmd_mod

    lines, _r0, r1 = _golden()
    k = _split_before_run(lines, r1)
    trace = tmp_path / "admission-main7b-c.jsonl"
    trace.write_bytes(b"".join(lines[:k]))
    hook = _hook(trace)
    hook.mark_run_start(r1)  # e.g. a run that then returned PARTIAL early (mark never popped)
    with trace.open("ab") as fh:
        fh.write(b"".join(lines[k:]))

    def _boom(_path, **_kw):
        raise OSError("cannot stat trace")

    monkeypatch.setattr(cmd_mod, "_trace_segment_start", _boom)
    with pytest.raises(OSError):
        hook.mark_run_start(r1)  # the retry of the same run fails to mark
    _events, _cfg, capture = hook(r1, None)
    assert capture["segment"] is None
    assert capture["trace_bytes"] == b"".join(lines)


def test_name_resolved_mark_on_another_file_falls_back_to_whole_file(tmp_path: Path) -> None:
    """Per-run trace files (c_admission_log_dir) appear only after the mark was taken."""
    lines, _r0, r1 = _golden()
    shared = tmp_path / "shared.jsonl"
    shared.write_bytes(b"".join(lines[:3]))
    per_run_dir = tmp_path / "per-run"
    per_run_dir.mkdir()
    rt_cfg = {"c_admission_log_dir": str(per_run_dir), "c_admission_log_path": str(shared)}
    hook = _make_production_admission_collector(rt_cfg, tmp_path, object(), {})
    hook.mark_run_start(r1)  # resolves to the shared file: the per-run file does not exist yet
    own = per_run_dir / f"{r1}.jsonl"
    own.write_bytes(b"".join(lines))
    _events, _cfg, capture = hook(r1, None)
    assert capture["source_path"] == str(own)
    assert capture["segment"] is None
    assert capture["trace_bytes"] == b"".join(lines)


def test_live_server_restart_between_mark_and_capture_fails_the_capture(tmp_path: Path) -> None:
    from types import SimpleNamespace

    lines, _r0, r1 = _golden()
    first = tmp_path / "admission-main7b-c.jsonl"
    first.write_bytes(b"".join(lines[:3]))
    live = SimpleNamespace(active_admission_log_path=str(first), active_model="main7b")
    hook = _make_production_admission_collector(
        {"lifecycle_manager": live}, tmp_path, object(), {r1: "main7b"}
    )
    hook.mark_run_start(r1)
    second = tmp_path / "admission-main7b-c-2.jsonl"
    second.write_bytes(b"".join(lines))
    live.active_admission_log_path = str(second)  # the server was restarted mid-run
    with pytest.raises(ValueError, match="spans two server starts"):
        hook(r1, None)


def test_segment_start_rejects_a_last_line_that_is_not_an_event_object(tmp_path: Path) -> None:
    trace = tmp_path / "t.jsonl"
    trace.write_bytes(b"[1, 2]\n")
    with pytest.raises(ValueError, match="no valid event_seq"):
        _trace_segment_start(trace)
    # the full-scan fallback counts non-blank lines, like the reader
    lines, _r0, _r1 = _golden()
    trace.write_bytes(lines[0] + b"\n" + lines[1])
    assert _trace_segment_start(trace, window=4)["first_event_seq"] == 2
