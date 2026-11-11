"""Raw-evidence persistence tests (spec 2026-11-09-nvidia-raw-evidence-persistence)."""

from __future__ import annotations

import json
import math
import os
import shutil
import sys
from pathlib import Path

import pytest

from tests.raw_evidence_dryrun import ABSENT, canon, run_dryrun_campaign

GOLDEN_PATH = Path(__file__).parent / "fixtures" / "raw_evidence" / "golden-pre-v13.json"


def _observation_keys(outcome: dict) -> list[str]:
    obs = outcome.get("observations") or []
    keys: set[str] = set()
    for o in obs:
        keys.update(o.keys())
    return sorted(keys)


def _snapshot(tmp_path: Path) -> dict:
    dry = run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=2)
    snap: dict[str, dict] = {}
    for run_dir in dry.run_dirs:
        # bundle.json holds the full outcome; observations.json is a reduced copy without admission_valid.
        outcome = json.loads((run_dir / "bundle.json").read_text(encoding="utf-8"))["outcome"]
        snap[run_dir.name] = {
            "request_rows_canon": canon(outcome["request_rows"]),
            "status": outcome["status"],
            "admission_valid": outcome.get("admission_valid"),
            "observation_keys": _observation_keys(outcome),
        }
    return snap


def test_golden_pre_v13_request_rows_capture(tmp_path: Path) -> None:
    snap = _snapshot(tmp_path)
    if os.environ.get("P1_UPDATE_GOLDEN") == "1":
        GOLDEN_PATH.parent.mkdir(parents=True, exist_ok=True)
        GOLDEN_PATH.write_text(
            json.dumps(snap, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    assert snap == golden


def _bundle_outcome(run_dir: Path) -> dict:
    return json.loads((run_dir / "bundle.json").read_text(encoding="utf-8"))["outcome"]


def test_golden_admission_valid_is_a_real_boolean() -> None:
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    assert golden
    for entry in golden.values():
        assert isinstance(entry["admission_valid"], bool)
        assert entry["status"] == "COMPLETE"


def test_harness_per_run_traces_are_read_by_runtime(tmp_path: Path) -> None:
    dry = run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=2, shared_trace=False)
    trace_dir = tmp_path / "per-run-admission"
    for run_dir in dry.run_dirs:
        run_id = run_dir.name
        trace = trace_dir / f"{run_id}.jsonl"
        assert trace.is_file()
        text = trace.read_text(encoding="utf-8")
        assert text.count(f"{run_id}-req-0") > 0 and text.count(f"{run_id}-req-1") > 0
        for other in dry.run_dirs:
            if other != run_dir:
                assert other.name not in text
        # the shared file must not hold this run's events, so rows can only come from the dir
        assert run_id not in dry.trace_path.read_text(encoding="utf-8")
        outcome = _bundle_outcome(run_dir)
        assert outcome["status"] == "COMPLETE"
        assert len(outcome["request_rows"]) == 2
        for row in outcome["request_rows"]:
            assert row["state_qualified"] is True
            assert row["C_adm"] is not None


def test_harness_crlf_trace_lines_end_in_crlf_and_run_completes(tmp_path: Path) -> None:
    dry = run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=2, crlf_trace=True)
    raw = dry.trace_path.read_bytes()
    assert raw
    assert raw.count(b"\n") == raw.count(b"\r\n")
    assert raw.endswith(b"\r\n")
    for run_dir in dry.run_dirs:
        assert _bundle_outcome(run_dir)["status"] == "COMPLETE"


def test_harness_sends_every_mean_itl_variant(tmp_path: Path) -> None:
    variants = (12.5, -5.0, float("nan"), True, None, ABSENT)
    # 2 measurement requests per run, so 3 runs cover all 6 variants once.
    dry = run_dryrun_campaign(tmp_path, mean_itl_variants=variants, runs=3)
    expected_ids = [f"{run_dir.name}-req-{i}" for run_dir in dry.run_dirs for i in range(2)]
    assert sorted(dry.sent_metrics) == sorted(expected_ids)
    assert sorted(dry.sent_usage) == sorted(expected_ids)
    for idx, req_id in enumerate(expected_ids):
        sent = dry.sent_metrics[req_id]
        variant = variants[idx % len(variants)]
        assert dry.sent_usage[req_id]["completion_tokens"] is not None
        if variant is ABSENT:
            assert "mean_itl_ms" not in sent
        elif isinstance(variant, float) and math.isnan(variant):
            assert math.isnan(sent["mean_itl_ms"])
        else:
            assert sent["mean_itl_ms"] == variant
            assert type(sent["mean_itl_ms"]) is type(variant) or variant is None


def test_sse_final_metadata_keeps_usage_verbatim() -> None:
    from paper1.backends.openai_stream import OpenAIStreamingBackend, _parse_sse_chunk_dict

    usage = {
        "prompt_tokens": 64,
        "completion_tokens": 7,
        "total_tokens": 71,
        "prompt_tokens_details": None,
        "x_extra": 1,
    }
    chunk = _parse_sse_chunk_dict({"id": "c1", "choices": [], "usage": usage})
    input_tokens, output_tokens, _metrics, raw_usage = OpenAIStreamingBackend._final_metadata(chunk)
    assert (input_tokens, output_tokens) == (64, 7)
    assert raw_usage == usage
    assert list(raw_usage) == list(usage)
    assert raw_usage is not usage

    no_usage = _parse_sse_chunk_dict({"id": "c2", "choices": []})
    assert OpenAIStreamingBackend._final_metadata(no_usage)[3] is None
    assert OpenAIStreamingBackend._final_metadata(None) == (None, None, {}, None)


def test_final_metadata_sdk_usage_uses_model_dump_exclude_unset() -> None:
    from types import SimpleNamespace

    from paper1.backends.openai_stream import OpenAIStreamingBackend

    class _Usage:
        prompt_tokens = 3
        completion_tokens = 4

        def model_dump(self, *, exclude_unset: bool = False) -> dict[str, object]:
            assert exclude_unset is True
            return {"prompt_tokens": 3, "completion_tokens": 4}

    chunk = SimpleNamespace(usage=_Usage(), model_extra={}, metrics=None)
    assert OpenAIStreamingBackend._final_metadata(chunk)[3] == {
        "prompt_tokens": 3,
        "completion_tokens": 4,
    }
    chunk2 = SimpleNamespace(usage=SimpleNamespace(prompt_tokens=1, completion_tokens=2))
    assert OpenAIStreamingBackend._final_metadata(chunk2)[3] is None


def test_backend_result_raw_usage_defaults_none() -> None:
    from paper1.backends.base import BackendResult

    result = BackendResult(request_id="r", content="", input_tokens=None, output_tokens_actual=None)
    assert result.raw_usage is None


# --- Task 3: pure admission-trace byte parser -------------------------------------------------
#
# The golden below was captured from the PRE-refactor ``_read_admission_events_from_disk`` (ruling P2).
# The traces are produced by ``run_dryrun_campaign`` (one LF run, one ``crlf_trace=True`` run), trimmed
# to the two collected runs plus a few probe events and renumbered, so that the fixture is small and
# deterministic.  Cases without a receipt use the live ``allow_incomplete`` path; cases with a receipt
# carry a final receipt and a confirmation marker hand-built from the trace bytes (the dry-run harness
# does not run a real collector, so it leaves no receipt).  Regenerate only with
# ``P1_UPDATE_GOLDEN_EVENTS=1`` and only from the pre-refactor reader.

EVENTS_GOLDEN_PATH = (
    Path(__file__).parent / "fixtures" / "raw_evidence" / "golden-pre-v13-events.json"
)
_PROBE_EVENTS_KEPT = 6

# Golden cases whose pre-v13 result is intentionally no longer reproduced.  The golden file is
# the historical capture and stays untouched; the replay checks the new result instead.
# fallback_all_non_probe_events: with a request-ID prefix that matches no event, the pre-v13
# reader attached ALL non-probe events (other runs' events in a shared trace); since the
# I-1 follow-up (researcher approval 2026-11-11) it raises "no matching ..." instead.
_INTENDED_GOLDEN_DEVIATIONS = {
    "fallback_all_non_probe_events": "no matching Condition C admission events found in <TRACE>",
}


def _assert_golden_result(name: str, result: dict, expected: dict) -> None:
    if name in _INTENDED_GOLDEN_DEVIATIONS:
        assert "events" in expected, name  # the historical capture really was the fallback
        assert result.get("error") == "ValueError", name
        assert str(result.get("message", "")).startswith(_INTENDED_GOLDEN_DEVIATIONS[name]), name
        return
    assert result == expected, name


def _trim_trace(raw: bytes, run_ids: list[str]) -> bytes:
    eol = "\r\n" if b"\r\n" in raw else "\n"
    kept: list[dict] = []
    probes = 0
    for line in raw.decode("utf-8").splitlines():
        d = json.loads(line)
        rid = d["request_id"] or ""
        if any(rid.startswith(f"{r}-") for r in run_ids):
            kept.append(d)
        elif probes < _PROBE_EVENTS_KEPT:
            probes += 1
            kept.append(d)
    out = []
    for idx, d in enumerate(kept):
        d["event_seq"] = idx
        out.append(json.dumps(d, sort_keys=True) + eol)
    return "".join(out).encode("utf-8")


def _null_request_ids(raw: bytes) -> bytes:
    eol = "\r\n" if b"\r\n" in raw else "\n"
    out = []
    for line in raw.decode("utf-8").splitlines():
        d = json.loads(line)
        if not (d["request_id"] or "").startswith(("qual-", "state-", "warmup-")):
            d["request_id"] = None
        out.append(json.dumps(d, sort_keys=True) + eol)
    return "".join(out).encode("utf-8")


def _receipt_bytes_for(trace: bytes) -> bytes:
    import hashlib

    from paper1.vllm_admission import (
        INSTRUMENTATION_VERSION,
        RECEIPT_SCHEMA_VERSION,
    )

    count = sum(1 for ln in trace.splitlines() if ln.strip())
    payload = {
        "schema_version": RECEIPT_SCHEMA_VERSION,
        "instrumentation_version": INSTRUMENTATION_VERSION,
        "clock_domain_id": "host-monotonic:local-vllm",
        "enabled": True,
        "captured_count": count,
        "persisted_count": count,
        "dropped_count": 0,
        "overflowed": False,
        "healthy": True,
        "complete": True,
        "success": True,
        "flush_status": "COMPLETE",
        "trace_sha256": hashlib.sha256(trace).hexdigest(),
        "write_error": None,
    }
    return json.dumps(payload, sort_keys=True).encode("utf-8")


_NONASCII_TEXT = "завершено — ✓ 完了"


def _strip_final_eol(raw: bytes) -> bytes:
    """Drop the last line's terminator (a partially written, unterminated final line)."""
    return raw[:-2] if raw.endswith(b"\r\n") else raw[:-1]


def _with_non_ascii(raw: bytes) -> bytes:
    """Write run events with non-ASCII ``terminal_reason`` text, as raw UTF-8 (ensure_ascii=False)."""
    out = []
    for line in raw.decode("utf-8").splitlines():
        d = json.loads(line)
        if (d["request_id"] or "").startswith("nvidia-campaign-"):
            d["terminal_reason"] = _NONASCII_TEXT
        out.append(json.dumps(d, sort_keys=True, ensure_ascii=False) + "\n")
    return "".join(out).encode("utf-8")


_IN_PROGRESS_OVERRIDES = {
    "in_progress": {},
    "in_progress_unhealthy": {"healthy": False},
    "in_progress_overflowed": {"overflowed": True},
    "in_progress_complete": {"complete": True},
    "in_progress_write_error": {"write_error": "disk full"},
}


def _receipt_for_case(case: dict, trace: bytes) -> bytes | None:
    kind = case.get("receipt_kind") or ("final" if case["receipt"] else "none")
    if kind == "none":
        return None
    if kind == "final":
        return _receipt_bytes_for(trace)
    if kind == "final_bad_sha":
        payload = json.loads(_receipt_bytes_for(trace))
        payload["trace_sha256"] = "0" * 64
        return json.dumps(payload, sort_keys=True).encode("utf-8")
    if kind in _IN_PROGRESS_OVERRIDES:
        payload = json.loads(_receipt_bytes_for(trace))
        payload.update(
            flush_status="IN_PROGRESS",
            complete=False,
            success=False,
            healthy=True,
            trace_sha256=None,
        )
        payload.update(_IN_PROGRESS_OVERRIDES[kind])
        return json.dumps(payload, sort_keys=True).encode("utf-8")
    return {
        "corrupt_json": b"{not json",
        "corrupt_nonmapping": b"[1, 2]",
        "corrupt_bytes": b"\xff\xfe\x00",
    }[kind]


def _extra_events_cases(trace_texts: dict[str, str]) -> tuple[dict[str, dict], dict[str, str]]:
    """Cases added after the first golden: derived from the stored LF/CRLF traces, no harness run."""
    lf = trace_texts["lf"].encode("utf-8")
    crlf = trace_texts["crlf"].encode("utf-8")
    run_id = json.loads(lf.decode().splitlines()[-1])["request_id"].rsplit("-req-", 1)[0]
    traces = {
        "lf_no_final_eol": _strip_final_eol(lf),
        "crlf_no_final_eol": _strip_final_eol(crlf),
        "lf_non_ascii": _with_non_ascii(lf),
    }
    pre = f"{run_id}-"
    base = {"run_id": run_id, "prefix": pre}
    cases = {
        "lf_no_final_eol_no_receipt": {"trace": "lf_no_final_eol", "receipt": False, **base},
        "crlf_no_final_eol_no_receipt": {"trace": "crlf_no_final_eol", "receipt": False, **base},
        "lf_no_final_eol_final_receipt_error": {
            "trace": "lf_no_final_eol", "receipt": True, **base,
        },
        "lf_no_final_eol_in_progress_receipt": {
            "trace": "lf_no_final_eol", "receipt": True, "receipt_kind": "in_progress", **base,
        },
        "non_ascii_no_receipt": {"trace": "lf_non_ascii", "receipt": False, **base},
        "non_ascii_final_receipt": {"trace": "lf_non_ascii", "receipt": True, **base},
        "final_receipt_bad_sha_error": {
            "trace": "lf", "receipt": True, "receipt_kind": "final_bad_sha", **base,
        },
    }  # fmt: skip
    for kind in _IN_PROGRESS_OVERRIDES:
        cases[f"receipt_{kind}"] = {"trace": "lf", "receipt": True, "receipt_kind": kind, **base}
    for kind in ("corrupt_json", "corrupt_nonmapping", "corrupt_bytes"):
        cases[f"receipt_{kind}_error"] = {
            "trace": "lf", "receipt": True, "receipt_kind": kind, **base,
        }  # fmt: skip
    # Disk-only states: an abort marker and a missing confirmation marker are invisible to bytes.
    cases["disk_only_abort_marker_error"] = {
        "trace": "lf", "receipt": False, "abort_marker": True, "disk_only": True, **base,
    }  # fmt: skip
    cases["disk_only_final_receipt_missing_confirm_error"] = {
        "trace": "lf", "receipt": True, "confirm": False, "disk_only": True, **base,
    }  # fmt: skip
    return cases, {k: v.decode("utf-8") for k, v in traces.items()}


def _client_requests_for(trace: bytes, run_id: str) -> list[dict]:
    rows: dict[str, dict] = {}
    for line in trace.decode("utf-8").splitlines():
        d = json.loads(line)
        # request ids may have been nulled; the run's events are identified by external id order
        rid = d["request_id"]
        if rid is None or rid.startswith(f"{run_id}-"):
            rows.setdefault(
                d["external_request_id"],
                {"response_id": d["external_request_id"], "engine_request_id": None},
            )
    out = []
    for idx, row in enumerate(rows.values()):
        out.append({"request_id": f"{run_id}-req-{idx}", **row})
    out.append({"request_id": f"{run_id}-req-orphan", "response_id": "chatcmpl-absent"})
    return out


def _events_json(events) -> list:
    import dataclasses

    return json.loads(json.dumps([dataclasses.asdict(e) for e in events], sort_keys=True))


def _build_events_cases() -> tuple[dict[str, dict], dict[str, str]]:
    """Run the harness twice (LF, CRLF) and return (cases, trace_texts)."""
    import tempfile

    traces: dict[str, bytes] = {}
    run_ids: list[str] = []
    with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
        lf = run_dryrun_campaign(Path(d1), mean_itl_variants=(12.5,), runs=2)
        crlf = run_dryrun_campaign(Path(d2), mean_itl_variants=(12.5,), runs=2, crlf_trace=True)
        run_ids = [p.name for p in lf.run_dirs]
        assert run_ids == [p.name for p in crlf.run_dirs]
        traces["lf"] = _trim_trace(lf.trace_path.read_bytes(), run_ids)
        traces["crlf"] = _trim_trace(crlf.trace_path.read_bytes(), run_ids)
    traces["lf_nullid"] = _null_request_ids(traces["lf"])
    r0, r1 = run_ids
    cases = {
        "lf_no_receipt_prefix": {"trace": "lf", "receipt": False, "run_id": r0, "prefix": f"{r0}-"},
        "lf_receipt_prefix_client_requests": {
            "trace": "lf", "receipt": True, "run_id": r0, "prefix": f"{r0}-", "client_requests": True,
        },
        "crlf_no_receipt_prefix_client_requests": {
            "trace": "crlf", "receipt": False, "run_id": r1, "prefix": f"{r1}-", "client_requests": True,
        },
        "crlf_receipt_prefix": {"trace": "crlf", "receipt": True, "run_id": r1, "prefix": f"{r1}-"},
        "nullid_no_receipt_client_requests": {
            "trace": "lf_nullid", "receipt": False, "run_id": r0, "prefix": f"{r0}-",
            "client_requests": True,
        },
        "nullid_receipt_target_ids": {
            "trace": "lf_nullid", "receipt": True, "run_id": r0,
            "targets": [f"{r0}-req-0", f"{r0}-req-1"], "client_requests": True,
        },
        "fallback_all_non_probe_events": {
            "trace": "lf", "receipt": False, "run_id": r0, "prefix": "no-such-run-",
        },
        "no_prefix_no_target": {"trace": "lf", "receipt": True, "run_id": r0},
        "error_no_matching_target": {
            "trace": "lf", "receipt": False, "run_id": r0, "targets": ["zzz-req-0"],
        },
    }  # fmt: skip
    return cases, {k: v.decode("utf-8") for k, v in traces.items()}


def _case_inputs(case: dict, trace_texts: dict[str, str]):
    trace = trace_texts[case["trace"]].encode("utf-8")
    receipt = _receipt_for_case(case, trace)
    cr = _client_requests_for(trace, case["run_id"]) if case.get("client_requests") else None
    return trace, receipt, cr


def _case_kwargs(case: dict) -> dict:
    return {
        "request_id_prefix": case.get("prefix"),
        "target_request_ids": set(case["targets"]) if case.get("targets") else None,
    }


def _run_disk_reader(case: dict, trace_texts: dict[str, str], root: Path):
    from paper1.nvidia_commands import _read_admission_events_from_disk
    from paper1.vllm_admission import (
        collector_abort_marker_path,
        collector_confirm_marker_path,
        collector_receipt_path,
    )

    trace, receipt, cr = _case_inputs(case, trace_texts)
    case_dir = root / "adm"
    case_dir.mkdir(parents=True)
    trace_path = case_dir / f"{case['run_id']}.jsonl"
    trace_path.write_bytes(trace)
    if receipt is not None:
        collector_receipt_path(trace_path).write_bytes(receipt)
        if case.get("confirm", True):
            collector_confirm_marker_path(trace_path).write_bytes(receipt)
    if case.get("abort_marker"):
        collector_abort_marker_path(trace_path).write_bytes(b"{}")
    try:
        events = _read_admission_events_from_disk(
            {"c_admission_log_dir": str(case_dir)},
            root,
            run_id=case["run_id"],
            client_requests=cr,
            **_case_kwargs(case),
        )
    except ValueError as exc:
        message = str(exc).replace(str(trace_path), "<TRACE>")
        return {"error": type(exc).__name__, "message": message}, cr, ()
    return {"events": _events_json(events)}, cr, events


def test_golden_pre_v13_events_capture(tmp_path: Path) -> None:
    if os.environ.get("P1_UPDATE_GOLDEN_EVENTS") == "1":
        # Only ever run against the PRE-refactor reader (ruling P2).
        import paper1.nvidia_commands as _nc

        assert not hasattr(_nc, "parse_admission_trace_bytes"), (
            "capture needs the pre-refactor code"
        )
        if EVENTS_GOLDEN_PATH.exists():
            # append mode: existing traces and cases stay untouched
            golden = json.loads(EVENTS_GOLDEN_PATH.read_text(encoding="utf-8"))
            new_cases, new_traces = _extra_events_cases(golden["traces"])
            golden["traces"].update(new_traces)
            cases = {k: v for k, v in new_cases.items() if k not in golden["cases"]}
        else:
            cases, first_traces = _build_events_cases()
            golden = {"traces": first_traces, "cases": {}}
        for name, case in cases.items():
            result, cr, _ev = _run_disk_reader(case, golden["traces"], tmp_path / name)
            golden["cases"][name] = {
                "spec": case,
                "result": result,
                "client_requests_after": cr,
            }
        EVENTS_GOLDEN_PATH.write_text(
            json.dumps(golden, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    golden = json.loads(EVENTS_GOLDEN_PATH.read_text(encoding="utf-8"))
    assert len(golden["cases"]) >= 9
    assert set(_extra_events_cases(golden["traces"])[0]) <= set(golden["cases"])
    # the live reader must keep producing exactly the pre-refactor output
    for name, entry in golden["cases"].items():
        result, cr, _ev = _run_disk_reader(
            entry["spec"], golden["traces"], tmp_path / f"replay-{name}"
        )
        _assert_golden_result(name, result, entry["result"])
        assert cr == entry["client_requests_after"], name


def test_bytes_parser_equals_disk_reader_on_dryrun_trace(tmp_path: Path) -> None:
    import dataclasses

    from paper1.nvidia_commands import parse_admission_trace_bytes

    golden = json.loads(EVENTS_GOLDEN_PATH.read_text(encoding="utf-8"))
    covered = {"receipt": set(), "crlf": False, "client_requests": False, "error": False}
    kinds: set[str] = set()
    for name, entry in golden["cases"].items():
        case = entry["spec"]
        trace, receipt, cr_bytes_side = _case_inputs(case, golden["traces"])
        disk_result, cr_disk, disk_events = _run_disk_reader(
            case, golden["traces"], tmp_path / name
        )
        _assert_golden_result(name, disk_result, entry["result"])
        if case.get("disk_only"):
            # abort / confirmation markers exist only on disk; the bytes parser cannot see them
            assert "error" in disk_result, name
            continue
        kwargs = _case_kwargs(case)
        label = f"golden:{name}"
        try:
            parsed = parse_admission_trace_bytes(
                trace, receipt, client_requests=cr_bytes_side, source_label=label, **kwargs
            )
        except ValueError as exc:
            assert "error" in disk_result, name
            assert type(exc).__name__ == disk_result["error"], name
            assert str(exc).replace(label, "<TRACE>") == disk_result["message"], name
            covered["error"] = True
            kinds.add("error:" + (case.get("receipt_kind") or "plain"))
            continue
        assert "events" in disk_result, name
        assert _events_json(parsed) == disk_result["events"] == entry["result"]["events"], name
        assert [dataclasses.astuple(e) for e in parsed] == [
            dataclasses.astuple(e) for e in disk_events
        ], name
        assert cr_bytes_side == cr_disk == entry["client_requests_after"], name
        covered["receipt"].add(receipt is not None)
        covered["crlf"] |= case["trace"].startswith("crlf")
        covered["client_requests"] |= cr_bytes_side is not None
        kinds.add("ok:" + (case.get("receipt_kind") or "plain") + ":" + case["trace"])
    assert covered == {
        "receipt": {True, False},
        "crlf": True,
        "client_requests": True,
        "error": True,
    }
    # receipt-state classification and trace-shape coverage
    assert {
        "ok:in_progress:lf",
        "ok:in_progress:lf_no_final_eol",
        "ok:plain:lf_no_final_eol",
        "ok:plain:crlf_no_final_eol",
        "ok:plain:lf_non_ascii",
        "error:in_progress_unhealthy",
        "error:in_progress_overflowed",
        "error:in_progress_complete",
        "error:in_progress_write_error",
        "error:corrupt_json",
        "error:corrupt_nonmapping",
        "error:corrupt_bytes",
        "error:final_bad_sha",
    } <= kinds
    assert _NONASCII_TEXT in json.dumps(golden["cases"]["non_ascii_no_receipt"], ensure_ascii=False)


def test_bytes_parser_rejects_invalid_utf8() -> None:
    import pytest

    from paper1.nvidia_commands import parse_admission_trace_bytes

    with pytest.raises(UnicodeDecodeError):
        parse_admission_trace_bytes(b"\xff\n", None)


# ---------------------------------------------------------------------------
# Task 4: write_once and client_clock_descriptor primitives
# ---------------------------------------------------------------------------

# Engine clock domain id stamped on events by tests/raw_evidence_dryrun.py (the local
# `clock_domain_id` inside run_dryrun_campaign); it is not a module constant, so mirrored verbatim.
_DRYRUN_ENGINE_CLOCK_DOMAIN_ID = "host-monotonic:local-vllm"


def test_write_once_refuses_existing_and_symlink(tmp_path: Path) -> None:
    import pytest

    from paper1.nvidia_raw_evidence import write_once

    target = tmp_path / "a" / "b" / "file.bin"
    write_once(target, b"first")
    with pytest.raises(FileExistsError):
        write_once(target, b"second")
    assert target.read_bytes() == b"first"

    victim = tmp_path / "victim.bin"
    victim.write_bytes(b"untouched")
    link = tmp_path / "link.bin"
    link.symlink_to(victim)
    with pytest.raises(FileExistsError):
        write_once(link, b"overwrite")
    assert victim.read_bytes() == b"untouched"

    dangling = tmp_path / "dangling.bin"
    dangling.symlink_to(tmp_path / "nowhere.bin")
    with pytest.raises(FileExistsError):
        write_once(dangling, b"x")
    assert not (tmp_path / "nowhere.bin").exists()


def test_write_once_returns_sha256_mode_and_rejects_non_bytes(tmp_path: Path) -> None:
    import hashlib
    import stat

    import pytest

    from paper1.nvidia_raw_evidence import write_once

    data = b"raw evidence \x00\xff" * 1000
    path = tmp_path / "x.bin"
    assert write_once(path, data) == hashlib.sha256(data).hexdigest()
    assert path.read_bytes() == data
    umask = os.umask(0)
    os.umask(umask)
    assert stat.S_IMODE(path.stat().st_mode) == 0o644 & ~umask
    for bad in ("text", bytearray(b"x"), None):
        with pytest.raises(TypeError):
            write_once(tmp_path / "bad.bin", bad)  # type: ignore[arg-type]
        assert not (tmp_path / "bad.bin").exists()


def test_write_once_handles_short_writes(tmp_path: Path, monkeypatch) -> None:
    from paper1 import nvidia_raw_evidence as nvidia_evidence

    real_write = os.write

    def short_write(fd: int, data) -> int:
        return real_write(fd, bytes(data)[:3])

    monkeypatch.setattr(nvidia_evidence.os, "write", short_write)
    path = tmp_path / "short.bin"
    nvidia_evidence.write_once(path, b"0123456789")
    assert path.read_bytes() == b"0123456789"


def test_client_clock_descriptor_shape_and_stability() -> None:
    from paper1.nvidia_raw_evidence import RAW_EVIDENCE_SCHEMA, client_clock_descriptor

    assert RAW_EVIDENCE_SCHEMA == "paper1-nvidia-raw-evidence-v1"
    first = client_clock_descriptor()
    second = client_clock_descriptor()
    assert first == second
    assert first["source"] == "time.perf_counter_ns"
    for key in ("perf_counter_info", "monotonic_info"):
        info = first[key]
        assert isinstance(info, dict)
        assert set(info) == {"implementation", "monotonic", "adjustable", "resolution"}
    assert first["pid"] == os.getpid()
    boot_id = first["host_boot_id"]
    assert boot_id is None or (isinstance(boot_id, str) and boot_id)
    assert first["domain_id"] == f"perf_counter:{boot_id or 'unknown-boot'}:{os.getpid()}"
    assert first["domain_id"]
    assert first["domain_id"] != _DRYRUN_ENGINE_CLOCK_DOMAIN_ID


def test_client_clock_descriptor_boot_id_failure_returns_none(monkeypatch) -> None:
    import subprocess

    from paper1 import nvidia_raw_evidence as nvidia_evidence

    def boom(*args, **kwargs):
        raise OSError("no sysctl")

    monkeypatch.setattr(subprocess, "run", boom)
    assert nvidia_evidence._read_boot_id_uncached(platform="darwin") is None
    monkeypatch.setattr(nvidia_evidence.Path, "read_text", boom)
    assert nvidia_evidence._read_boot_id_uncached(platform="linux") is None


# ---------------------------------------------------------------------------
# Task 5: runtime capture of raw evidence (G1-G5)
# ---------------------------------------------------------------------------


def _record_execute_run(monkeypatch, *, on_return=None) -> list[dict]:
    """Wrap NvidiaRuntime.execute_run; record (run_plan, shallow copy of the returned dict)."""
    from paper1.nvidia_runtime import NvidiaRuntime

    real = NvidiaRuntime.execute_run
    calls: list[dict] = []

    def wrapper(self, run_plan, adapter_kind):
        result = real(self, run_plan, adapter_kind)
        entry = {"run_plan": run_plan, "result": dict(result)}
        if on_return is not None:
            on_return(entry)
        calls.append(entry)
        return result

    monkeypatch.setattr(NvidiaRuntime, "execute_run", wrapper)
    return calls


def _record_trace_parses(monkeypatch, *, after_record=None) -> list[dict]:
    """Wrap nvidia_commands.parse_admission_trace_bytes; record the exact bytes it was given."""
    import paper1.nvidia_commands as nc

    real = nc.parse_admission_trace_bytes
    seen: list[dict] = []

    def wrapper(trace_bytes, receipt_bytes, **kwargs):
        entry = {
            "trace_bytes": trace_bytes,
            "receipt_bytes": receipt_bytes,
            "source_label": kwargs.get("source_label"),
        }
        seen.append(entry)
        if after_record is not None:
            after_record(entry)
        return real(trace_bytes, receipt_bytes, **kwargs)

    monkeypatch.setattr(nc, "parse_admission_trace_bytes", wrapper)
    return seen


def _assert_no_tuples(obj) -> None:
    assert not isinstance(obj, tuple), obj
    if isinstance(obj, dict):
        for v in obj.values():
            _assert_no_tuples(v)
    elif isinstance(obj, list):
        for v in obj:
            _assert_no_tuples(v)


def _expected_run_plan_fields(run_plan) -> dict:
    gm = getattr(run_plan, "generation_mode", "FIXED_LENGTH")
    return {
        "run_id": run_plan.run_id,
        "generation_mode": getattr(gm, "value", gm),
        "output_max_tokens": getattr(run_plan, "output_max_tokens", None) or 256,
    }


def test_execute_run_outcome_carries_raw_evidence(tmp_path: Path, monkeypatch) -> None:
    import dataclasses

    from paper1.nvidia_raw_evidence import RAW_EVIDENCE_SCHEMA, client_clock_descriptor
    from paper1.vllm_admission import AdmissionConfig

    trace_path = tmp_path / "condition-c-admission.jsonl"  # the harness's shared trace path
    parses = _record_trace_parses(monkeypatch)
    calls = _record_execute_run(
        monkeypatch,
        on_return=lambda e: e.update(file_bytes_at_return=trace_path.read_bytes()),
    )
    dry = run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=2)
    assert dry.trace_path == trace_path
    assert [c["run_plan"].run_id for c in calls] == [d.name for d in dry.run_dirs]
    run_parses = [p for p in parses if p["source_label"] == str(trace_path)]
    descriptor = client_clock_descriptor()
    for call, run_dir in zip(calls, dry.run_dirs, strict=True):
        result = call["result"]
        raw = result["raw_evidence"]
        assert raw["schema_version"] == RAW_EVIDENCE_SCHEMA
        assert raw["status"] == "CAPTURED"
        assert raw["missing_reason"] is None
        assert raw["admission_trace_source_path"] == str(trace_path)
        assert raw["client_clock"] == descriptor
        domain_id = raw["client_clock"]["domain_id"]
        assert isinstance(domain_id, str) and domain_id
        assert raw["run_plan_fields"] == _expected_run_plan_fields(call["run_plan"])
        cfg = raw["admission_config"]
        _assert_no_tuples(cfg)
        assert json.loads(json.dumps(cfg)) == cfg
        assert set(cfg) == {f.name for f in dataclasses.fields(AdmissionConfig)}

        blobs = result["_raw_evidence_blobs"]
        # the harness writes no receipt; the output-text blob is always added (spec §8.4)
        assert set(blobs) == {"admission-trace.jsonl", "output-text.jsonl.gz"}
        blob = blobs["admission-trace.jsonl"]
        assert type(blob) is bytes
        # the run's own segment of the shared trace (spec addendum 2026-11-11)
        seg = raw["admission_trace_segment"]
        off = seg["byte_offset"]
        assert call["file_bytes_at_return"][off : off + len(blob)] == blob
        assert call["file_bytes_at_return"][off:] == blob
        # qualification/warm-up events precede every run on the shared trace; each run's
        # segment starts after the previous run's (no earlier run's events are copied)
        assert off > 0 and seg["first_event_seq"] > 0
        if call is not calls[0]:
            assert off > calls[0]["result"]["raw_evidence"]["admission_trace_segment"]["byte_offset"]
        # capture, then parse: the persisted bytes are exactly the bytes the parser was given
        assert any(p["trace_bytes"] is blob or p["trace_bytes"] == blob for p in run_parses)
        assert f"{call['run_plan'].run_id}-req-0".encode() in blob

        observations = result["observations"]
        assert observations
        probe_values = set()
        for obs in observations:
            assert obs["client_clock"] == "run"
            assert "usage" in obs
            probe_values.add(obs.get("client_clock_domain_id"))
            # Gap 5 unchanged: the descriptor never becomes client_clock_domain_id
            assert obs.get("client_clock_domain_id") != descriptor["domain_id"]
            if (
                obs["completed"] is True
                and obs["request_status"] == "COMPLETED"
                and obs["transport_completed"] is True
            ):
                assert obs["usage"] == dry.sent_usage[obs["request_id"]]
                assert canon(obs["usage"]) == canon(dry.sent_usage[obs["request_id"]])
        assert probe_values == {raw["client_clock_probe_value"]}

        # bundle.json carries the JSON metadata plus sidecar digests; the bytes never reach JSON
        outcome = _bundle_outcome(run_dir)
        assert "_raw_evidence_blobs" not in outcome
        assert {k: v for k, v in outcome["raw_evidence"].items() if k != "sidecars"} == raw
        assert outcome["request_rows"] == result["request_rows"]


def test_late_trace_append_does_not_change_captured_bytes(tmp_path: Path, monkeypatch) -> None:
    per_run_dir = tmp_path / "per-run-admission"
    late_line = b'{"late_append": true}\n'

    def _append_while_parsing(entry: dict) -> None:
        # The collector keeps appending after the hook has read the bytes (G5).
        label = entry["source_label"] or ""
        if label.startswith(str(per_run_dir)):
            entry["pre_append"] = Path(label).read_bytes()
            with open(label, "ab") as fh:
                fh.write(late_line)

    parses = _record_trace_parses(monkeypatch, after_record=_append_while_parsing)
    calls = _record_execute_run(monkeypatch)
    dry = run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=2, shared_trace=False)
    assert len(calls) == len(dry.run_dirs) == 2
    for call, run_dir in zip(calls, dry.run_dirs, strict=True):
        run_id = call["run_plan"].run_id
        trace = per_run_dir / f"{run_id}.jsonl"
        result = call["result"]
        assert result["status"] == "COMPLETE"
        assert result["admission_valid"] is True
        assert result["raw_evidence"]["admission_trace_source_path"] == str(trace)
        blob = result["_raw_evidence_blobs"]["admission-trace.jsonl"]
        parsed = [p for p in parses if p["source_label"] == str(trace)]
        assert len(parsed) == 1
        assert blob == parsed[0]["trace_bytes"] == parsed[0]["pre_append"]
        now = trace.read_bytes()
        assert now == blob + late_line
        assert late_line not in blob
        # stored rows come from the captured bytes, not from the grown file
        assert _bundle_outcome(run_dir)["request_rows"] == result["request_rows"]
        assert len(result["request_rows"]) == 2


def _force_collector(monkeypatch, make) -> None:
    """Replace the admission_collector NvidiaRuntime receives from campaign_main."""
    from paper1.nvidia_runtime import NvidiaRuntime

    real_init = NvidiaRuntime.__init__

    def init(self, *args, **kwargs):
        kwargs["admission_collector"] = make(kwargs.get("admission_collector"))
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(NvidiaRuntime, "__init__", init)


def test_two_tuple_hook_marks_raw_capture_missing(tmp_path: Path, monkeypatch) -> None:
    def make(prod):
        assert prod is not None

        def two_tuple_hook(run_id, client_requests=None):
            events, cfg, *_rest = prod(run_id, client_requests)
            return events, cfg

        return two_tuple_hook

    _force_collector(monkeypatch, make)
    calls = _record_execute_run(monkeypatch)
    dry = run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=2)
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    for call, run_dir in zip(calls, dry.run_dirs, strict=True):
        result = call["result"]
        raw = result["raw_evidence"]
        assert raw["status"] == "RAW_CAPTURE_MISSING"
        assert raw["missing_reason"] == "HOOK_TWO_TUPLE"
        assert raw["admission_trace_source_path"] is None
        assert raw["admission_config"] is not None  # the 2-tuple still hands over the config
        assert raw["run_plan_fields"] == _expected_run_plan_fields(call["run_plan"])
        # no admission blob; the output-text blob is independent of it (spec §8.4, Task 7B)
        assert set(result["_raw_evidence_blobs"]) == {"output-text.jsonl.gz"}
        # status and joined rows are unchanged versus the pre-v13 golden
        assert result["status"] == golden[run_dir.name]["status"]
        assert result["admission_valid"] == golden[run_dir.name]["admission_valid"]
        assert canon(result["request_rows"]) == golden[run_dir.name]["request_rows_canon"]
        bundle_raw = _bundle_outcome(run_dir)["raw_evidence"]
        assert set(bundle_raw.pop("sidecars")) == {"output-text.jsonl.gz"}  # spec OT6/OT7
        assert bundle_raw == raw


def test_no_admission_collector_records_raw_capture_missing(tmp_path: Path, monkeypatch) -> None:
    from paper1.nvidia_raw_evidence import RAW_EVIDENCE_SCHEMA, client_clock_descriptor

    _force_collector(monkeypatch, lambda _prod: None)
    calls = _record_execute_run(monkeypatch)
    dry = run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=2)
    assert len(calls) == 2
    for call, run_dir in zip(calls, dry.run_dirs, strict=True):
        result = call["result"]
        assert "request_rows" not in result
        # no admission blob; the output-text blob is independent of it (spec §8.4, Task 7B)
        assert set(result["_raw_evidence_blobs"]) == {"output-text.jsonl.gz"}
        assert result["raw_evidence"]["output_text"]["status"] == "CAPTURED"
        assert {k: v for k, v in result["raw_evidence"].items() if k != "output_text"} == {
            "schema_version": RAW_EVIDENCE_SCHEMA,
            "status": "RAW_CAPTURE_MISSING",
            "admission_config": None,
            "client_clock_probe_value": None,
            "client_clock": client_clock_descriptor(),
            "run_plan_fields": _expected_run_plan_fields(call["run_plan"]),
            "admission_trace_source_path": None,
            "missing_reason": "NO_COLLECTOR",
        }
        for obs in result["observations"]:
            assert obs["client_clock"] == "run"
            assert obs["usage"] == dry.sent_usage[obs["request_id"]]
        bundle_raw = _bundle_outcome(run_dir)["raw_evidence"]
        assert set(bundle_raw.pop("sidecars")) == {"output-text.jsonl.gz"}  # spec OT6/OT7
        assert bundle_raw == result["raw_evidence"]


def _run_disk_capture(case: dict, trace_texts: dict[str, str], root: Path):
    from paper1.nvidia_commands import _capture_admission_events_from_disk
    from paper1.vllm_admission import (
        collector_abort_marker_path,
        collector_confirm_marker_path,
        collector_receipt_path,
    )

    trace, receipt, cr = _case_inputs(case, trace_texts)
    case_dir = root / "adm"
    case_dir.mkdir(parents=True)
    trace_path = case_dir / f"{case['run_id']}.jsonl"
    trace_path.write_bytes(trace)
    if receipt is not None:
        collector_receipt_path(trace_path).write_bytes(receipt)
        if case.get("confirm", True):
            collector_confirm_marker_path(trace_path).write_bytes(receipt)
    if case.get("abort_marker"):
        collector_abort_marker_path(trace_path).write_bytes(b"{}")
    try:
        events, capture = _capture_admission_events_from_disk(
            {"c_admission_log_dir": str(case_dir)},
            root,
            run_id=case["run_id"],
            client_requests=cr,
            **_case_kwargs(case),
        )
    except ValueError as exc:
        message = str(exc).replace(str(trace_path), "<TRACE>")
        return {"error": type(exc).__name__, "message": message}, cr, None, trace_path
    return {"events": _events_json(events)}, cr, capture, trace_path


def test_disk_capture_matches_reader_golden_and_returns_parsed_bytes(tmp_path: Path) -> None:
    from paper1.vllm_admission import collector_receipt_path

    golden = json.loads(EVENTS_GOLDEN_PATH.read_text(encoding="utf-8"))
    seen_ok = seen_disk_only = 0
    for name, entry in golden["cases"].items():
        result, cr, capture, trace_path = _run_disk_capture(
            entry["spec"], golden["traces"], tmp_path / name
        )
        # same events / errors / reconciled client requests as the pre-refactor reader
        _assert_golden_result(name, result, entry["result"])
        assert cr == entry["client_requests_after"], name
        if entry["spec"].get("disk_only"):
            assert capture is None, name  # abort / confirm markers still checked on disk
            seen_disk_only += 1
        if capture is None:
            continue
        seen_ok += 1
        # "segment" added by the 2026-11-11 addendum; no mark here, so the whole file
        assert set(capture) == {"trace_bytes", "receipt_bytes", "source_path", "segment"}, name
        assert capture["segment"] is None, name
        assert capture["trace_bytes"] == trace_path.read_bytes(), name
        assert capture["source_path"] == str(trace_path), name
        receipt_file = collector_receipt_path(trace_path)
        if receipt_file.is_file():
            assert capture["receipt_bytes"] == receipt_file.read_bytes(), name
        else:
            assert capture["receipt_bytes"] is None, name
    assert seen_ok >= 5 and seen_disk_only == 2


# ---- Task 6: write-once bundle commit with digest-bound sidecars ----


def _bare_runner(root: Path):
    from paper1.nvidia_campaign import CampaignRunner

    runner = object.__new__(CampaignRunner)
    runner.root_dir = root
    runner.campaign_id = "p1-nv-test"
    return runner


def _fake_run(split: str = "TRAIN", run_id: str = "run-x"):
    from types import SimpleNamespace

    return SimpleNamespace(
        run_id=run_id, split=split, model_id="m", stage="main", cell_id="c", replicate_seed=1
    )


def _commit_outcome(*, receipt: bool = True, status: str = "CAPTURED") -> dict:
    outcome: dict = {
        "status": "COMPLETE",
        "completed_count": 0,
        "observations": [],
        "raw_evidence": {"schema_version": "paper1-nvidia-raw-evidence-v1", "status": status},
    }
    if status == "CAPTURED":
        blobs = {"admission-trace.jsonl": b'{"a": 1}\n\xe2\x82\xac\n'}
        if receipt:
            blobs["admission-receipt.json"] = b'{"receipt": true}'
        outcome["_raw_evidence_blobs"] = blobs
    return outcome


def _commit(runner, run, outcome):
    return runner._commit_run_bundle(run, outcome, {"w": 1}, {"d": 1})


def test_commit_writes_sidecars_then_bundle_and_records_digests(tmp_path: Path) -> None:
    import hashlib

    runner = _bare_runner(tmp_path)
    outcome = _commit_outcome()
    bundle_sha = _commit(runner, _fake_run(), outcome)
    assert "_raw_evidence_blobs" in outcome  # caller's outcome is untouched
    assert "sidecars" not in outcome["raw_evidence"]
    bundle_dir = tmp_path / "raw" / "run-x"
    bundle_bytes = (bundle_dir / "bundle.json").read_bytes()
    assert hashlib.sha256(bundle_bytes).hexdigest() == bundle_sha
    sidecars = json.loads(bundle_bytes)["outcome"]["raw_evidence"]["sidecars"]
    assert set(sidecars) == {"admission-trace.jsonl", "admission-receipt.json"}
    for name, rec in sidecars.items():
        data = (bundle_dir / "evidence" / name).read_bytes()
        assert rec == {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
        assert (bundle_dir / "evidence" / name).stat().st_mode & 0o777 == 0o644
    assert b"_raw_evidence_blobs" not in bundle_bytes
    mtimes = [(bundle_dir / "evidence" / n).stat().st_mtime_ns for n in sidecars]
    assert max(mtimes) <= (bundle_dir / "bundle.json").stat().st_mtime_ns


def test_commit_without_receipt_or_capture(tmp_path: Path) -> None:
    runner = _bare_runner(tmp_path)
    _commit(runner, _fake_run(run_id="r1"), _commit_outcome(receipt=False))
    sc = _bundle_outcome(tmp_path / "raw" / "r1")["raw_evidence"]["sidecars"]
    assert set(sc) == {"admission-trace.jsonl"}
    _commit(runner, _fake_run(run_id="r2"), _commit_outcome(status="RAW_CAPTURE_MISSING"))
    assert not (tmp_path / "raw" / "r2" / "evidence").exists()
    assert "sidecars" not in _bundle_outcome(tmp_path / "raw" / "r2")["raw_evidence"]
    early = {"status": "COMPLETE", "completed_count": 0, "observations": []}
    _commit(runner, _fake_run(run_id="r3"), early)
    assert "raw_evidence" not in _bundle_outcome(tmp_path / "raw" / "r3")


def test_second_commit_of_same_run_raises(tmp_path: Path) -> None:
    import pytest

    runner = _bare_runner(tmp_path)
    _commit(runner, _fake_run(), _commit_outcome())
    bundle_dir = tmp_path / "raw" / "run-x"
    before = {p: p.read_bytes() for p in bundle_dir.rglob("*") if p.is_file()}
    with pytest.raises(FileExistsError):
        _commit(runner, _fake_run(), _commit_outcome())
    assert before == {p: p.read_bytes() for p in bundle_dir.rglob("*") if p.is_file()}


def test_orphan_sidecars_block_retry(tmp_path: Path) -> None:
    import pytest

    runner = _bare_runner(tmp_path)
    evidence = tmp_path / "raw" / "run-x" / "evidence"
    evidence.mkdir(parents=True)
    (evidence / "admission-trace.jsonl").write_bytes(b"orphan")
    with pytest.raises(FileExistsError):
        _commit(runner, _fake_run(), _commit_outcome())
    assert not (tmp_path / "raw" / "run-x" / "bundle.json").exists()
    assert (evidence / "admission-trace.jsonl").read_bytes() == b"orphan"


def test_final_split_commits_under_sealed_final(tmp_path: Path) -> None:
    runner = _bare_runner(tmp_path)
    _commit(runner, _fake_run(split="FINAL", run_id="fin"), _commit_outcome())
    base = tmp_path / "sealed-final" / "fin"
    assert (base / "bundle.json").is_file()
    assert (base / "evidence" / "admission-trace.jsonl").is_file()
    assert (base / "evidence" / "admission-receipt.json").is_file()
    assert not (tmp_path / "raw" / "fin").exists()


# ---- Task 7: offline verification and bit-for-bit rebuild (AC1, AC2, AC3, AC4) ----

_TRACE = "admission-trace.jsonl"
_RECEIPT = "admission-receipt.json"


def _is_completed(obs: dict) -> bool:
    # spec section 4 definition of a completed request
    return (
        obs.get("completed") is True
        and obs.get("request_status") == "COMPLETED"
        and obs.get("transport_completed") is True
    )


@pytest.fixture(scope="module")
def dry_lf(tmp_path_factory):
    """One shared LF dry run (2 runs, shared trace). Tests copy run dirs before changing them."""
    return run_dryrun_campaign(
        tmp_path_factory.mktemp("dry-lf"), mean_itl_variants=(12.5,), runs=2, shared_trace=True
    )


def _copy_bundle(run_dir: Path, dest_root: Path) -> Path:
    dest = dest_root / "copies" / run_dir.name
    shutil.copytree(run_dir, dest)
    return dest


def _rewrite_bundle(bundle_dir: Path, mutate) -> None:
    path = bundle_dir / "bundle.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    mutate(payload)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _flip_one_byte(path: Path, offset: int = 0) -> None:
    data = bytearray(path.read_bytes())
    data[offset] ^= 0x01
    path.write_bytes(bytes(data))


def _assert_rebuild_matches(run_dir: Path) -> None:
    from paper1.nvidia_raw_evidence import canonical_json, reconstruct_run_evidence

    outcome = _bundle_outcome(run_dir)
    rebuilt = reconstruct_run_evidence(run_dir)
    assert rebuilt.request_rows, run_dir.name  # never a vacuous comparison
    assert canonical_json(rebuilt.request_rows) == canonical_json(outcome["request_rows"])
    assert type(rebuilt.admission_valid) is bool
    assert rebuilt.admission_valid is outcome["admission_valid"]
    assert canonical_json(rebuilt.admission_errors) == canonical_json(outcome["admission_errors"])


def test_canonical_json_is_spec_canon() -> None:
    from paper1.nvidia_raw_evidence import canonical_json

    obj = {"b": [1.0, 0.1 + 0.2, None, True], "a": "é", "c": {"z": 1, "y": 2}}
    assert canonical_json(obj) == canon(obj)
    assert canonical_json(obj) == json.dumps(
        obj, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    with pytest.raises(ValueError):
        canonical_json([float("nan")])


def test_rebuild_matches_stored_rows_bit_for_bit(dry_lf) -> None:
    assert len(dry_lf.run_dirs) == 2
    for run_dir in dry_lf.run_dirs:
        outcome = _bundle_outcome(run_dir)
        assert outcome["raw_evidence"]["status"] == "CAPTURED"
        assert len(outcome["request_rows"]) == 2
        _assert_rebuild_matches(run_dir)


def test_mean_itl_variants_stored_verbatim(tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import verify_run_evidence

    variants = (12.5, -5.0, float("nan"), True, None, ABSENT)
    dry = run_dryrun_campaign(tmp_path, mean_itl_variants=variants, runs=3)
    seen: dict[str, str] = {}
    for run_dir in dry.run_dirs:
        # json.loads accepts the NaN literal that bundle.json (allow_nan=True) may hold
        outcome = json.loads((run_dir / "bundle.json").read_text(encoding="utf-8"))["outcome"]
        for obs in outcome["observations"]:
            if not _is_completed(obs):
                continue
            sent = dry.sent_metrics[obs["request_id"]]
            stored = obs["raw_metrics"]
            assert set(stored) == set(sent), obs["request_id"]
            for key, sent_val in sent.items():
                assert type(stored[key]) is type(sent_val), (obs["request_id"], key)
                assert repr(stored[key]) == repr(sent_val), (obs["request_id"], key)
            seen[obs["request_id"]] = (
                repr(stored["mean_itl_ms"]) if "mean_itl_ms" in stored else "<absent>"
            )
        report = verify_run_evidence(run_dir)
        assert report.errors == ()
        _assert_rebuild_matches(run_dir)
    assert sorted(seen.values()) == sorted(["12.5", "-5.0", "nan", "True", "None", "<absent>"])


def test_verify_reports_complete_evidence(dry_lf) -> None:
    from paper1.nvidia_raw_evidence import EvidenceReport, verify_run_evidence

    for run_dir in dry_lf.run_dirs:
        expected = sum(1 for o in _bundle_outcome(run_dir)["observations"] if _is_completed(o))
        assert expected == 2
        report = verify_run_evidence(run_dir)
        assert isinstance(report, EvidenceReport)
        assert report.errors == ()
        assert report.ok is True
        assert report.completed_count == expected
        assert verify_run_evidence(run_dir) == report  # deterministic


def test_verify_flags_incomplete_request_fields(dry_lf, tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import verify_run_evidence

    bundle = _copy_bundle(dry_lf.run_dirs[0], tmp_path)
    outcome = _bundle_outcome(bundle)
    rid0 = outcome["observations"][0]["request_id"]
    rid1 = outcome["observations"][1]["request_id"]

    def mutate(payload: dict) -> None:
        o0, o1 = payload["outcome"]["observations"][:2]
        o0["raw_metrics"] = None
        del o0["usage"]["completion_tokens"]
        del o0["finish_reason"]
        o0["first_token_ns"] = float(o0["first_token_ns"])
        o1["usage"] = "not-a-mapping"
        o1["client_send_ns"] = True  # bool is not int evidence
        del o1["completion_ns"]
        o1["client_clock"] = "elsewhere"

    _rewrite_bundle(bundle, mutate)
    report = verify_run_evidence(bundle)
    assert report.ok is False
    assert report.completed_count == 2
    expected_prefix = (
        f"INCOMPLETE_REQUEST_EVIDENCE:{rid0}:raw_metrics",
        f"INCOMPLETE_REQUEST_EVIDENCE:{rid0}:usage.completion_tokens",
        f"INCOMPLETE_REQUEST_EVIDENCE:{rid0}:finish_reason",
        f"INCOMPLETE_REQUEST_EVIDENCE:{rid0}:first_token_ns",
        f"INCOMPLETE_REQUEST_EVIDENCE:{rid1}:usage",
        f"INCOMPLETE_REQUEST_EVIDENCE:{rid1}:client_send_ns",
        f"INCOMPLETE_REQUEST_EVIDENCE:{rid1}:completion_ns",
        f"INCOMPLETE_REQUEST_EVIDENCE:{rid1}:client_clock",
    )
    assert report.errors[: len(expected_prefix)] == expected_prefix
    assert not any(e.startswith("MISSING_ENGINE_EVENT") for e in report.errors)
    assert verify_run_evidence(bundle) == report


def test_verify_flags_missing_run_level_client_clock(dry_lf, tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import verify_run_evidence

    bundle = _copy_bundle(dry_lf.run_dirs[0], tmp_path)
    _rewrite_bundle(
        bundle, lambda p: p["outcome"]["raw_evidence"]["client_clock"].update(domain_id="")
    )
    report = verify_run_evidence(bundle)
    rids = [o["request_id"] for o in _bundle_outcome(bundle)["observations"] if _is_completed(o)]
    assert report.errors == tuple(f"INCOMPLETE_REQUEST_EVIDENCE:{r}:client_clock" for r in rids)


def _rewrite_trace_sidecar(bundle: Path, transform) -> None:
    import hashlib

    trace = bundle / "evidence" / _TRACE
    new = transform(trace.read_bytes())
    trace.write_bytes(new)
    _rewrite_bundle(
        bundle,
        lambda p: p["outcome"]["raw_evidence"]["sidecars"].__setitem__(
            _TRACE, {"sha256": hashlib.sha256(new).hexdigest(), "bytes": len(new)}
        ),
    )


def test_verify_flags_missing_engine_events(dry_lf, tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import verify_run_evidence

    bundle = _copy_bundle(dry_lf.run_dirs[0], tmp_path)
    rid0, rid1 = [o["request_id"] for o in _bundle_outcome(bundle)["observations"][:2]]

    def drop_events(raw: bytes) -> bytes:
        # Re-label (not delete) rid0's FIRST_SCHEDULED and terminal events onto an unrelated
        # request id, so the trace still parses and the remaining evidence is attributable.
        out = []
        for line in raw.splitlines(keepends=True):
            obj = json.loads(line)
            if obj.get("request_id") == rid0 and obj.get("event_kind") in {
                "FIRST_SCHEDULED",
                "COMPLETED",
            }:
                obj["request_id"] = "zz-unrelated-req"
                obj["external_request_id"] = "zz-unrelated-resp"
                obj["engine_request_id"] = "zz-unrelated-eng"
                line = (json.dumps(obj, sort_keys=True) + "\n").encode()
            out.append(line)
        return b"".join(out)

    _rewrite_trace_sidecar(bundle, drop_events)
    report = verify_run_evidence(bundle)
    assert report.ok is False
    assert f"MISSING_ENGINE_EVENT:{rid0}:FIRST_SCHEDULED" in report.errors
    assert f"MISSING_ENGINE_EVENT:{rid0}:TERMINAL" in report.errors
    assert f"MISSING_ENGINE_EVENT:{rid0}:QUEUED" not in report.errors
    assert not any(e.startswith(f"MISSING_ENGINE_EVENT:{rid1}:") for e in report.errors)
    assert not any(e.startswith("SIDECAR_") for e in report.errors)


def test_verify_detects_one_byte_tamper(dry_lf, tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import reconstruct_run_evidence, verify_run_evidence

    # dry-run bundle: the harness writes no receipt, so the trace is its only sidecar
    bundle = _copy_bundle(dry_lf.run_dirs[0], tmp_path / "dry")
    _flip_one_byte(bundle / "evidence" / _TRACE, offset=17)
    report = verify_run_evidence(bundle)
    assert report.ok is False
    assert f"SIDECAR_DIGEST_MISMATCH:{_TRACE}" in report.errors
    assert "REBUILD_SKIPPED_DIGEST" in report.errors
    assert "REBUILD_MISMATCH" not in report.errors
    assert report.completed_count == 2
    with pytest.raises(ValueError, match="SIDECAR_DIGEST_MISMATCH"):
        reconstruct_run_evidence(bundle)

    # committed bundle holding both sidecars: flip one byte in each in turn
    runner = _bare_runner(tmp_path / "bare")
    _commit(runner, _fake_run(run_id="both"), _commit_outcome(receipt=True))
    source = tmp_path / "bare" / "raw" / "both"
    for name, other in ((_TRACE, _RECEIPT), (_RECEIPT, _TRACE)):
        copy = tmp_path / f"flip-{name}"
        shutil.copytree(source, copy)
        _flip_one_byte(copy / "evidence" / name)
        rep = verify_run_evidence(copy)
        assert rep.ok is False
        assert f"SIDECAR_DIGEST_MISMATCH:{name}" in rep.errors
        assert f"SIDECAR_DIGEST_MISMATCH:{other}" not in rep.errors
        assert "REBUILD_SKIPPED_DIGEST" in rep.errors
        # a truncated or missing sidecar is reported, never raised
        (copy / "evidence" / other).unlink()
        rep2 = verify_run_evidence(copy)
        assert f"SIDECAR_DIGEST_MISMATCH:{name}" in rep2.errors
        assert f"SIDECAR_MISSING:{other}" in rep2.errors
        assert rep2.errors.index(f"SIDECAR_DIGEST_MISMATCH:{name}") >= 0
        assert verify_run_evidence(copy) == rep2

    # a length-only change (appended byte) is caught too
    grown = tmp_path / "grown"
    shutil.copytree(source, grown)
    with open(grown / "evidence" / _RECEIPT, "ab") as fh:
        fh.write(b" ")
    assert f"SIDECAR_DIGEST_MISMATCH:{_RECEIPT}" in verify_run_evidence(grown).errors


def test_verify_flags_unrecorded_and_unknown_sidecars(dry_lf, tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import verify_run_evidence

    bundle = _copy_bundle(dry_lf.run_dirs[0], tmp_path)
    (bundle / "evidence" / _RECEIPT).write_bytes(b'{"planted": true}')
    report = verify_run_evidence(bundle)
    assert report.errors == (f"UNRECORDED_SIDECAR:{_RECEIPT}",)

    escape = tmp_path / "outside.txt"
    escape.write_bytes(b"outside")
    bundle2 = _copy_bundle(dry_lf.run_dirs[1], tmp_path / "b2")
    _rewrite_bundle(
        bundle2,
        lambda p: p["outcome"]["raw_evidence"]["sidecars"].__setitem__(
            "../../../outside.txt", {"sha256": "0" * 64, "bytes": 7}
        ),
    )
    report2 = verify_run_evidence(bundle2)
    assert report2.ok is False
    assert "SIDECAR_UNKNOWN:../../../outside.txt" in report2.errors


def test_verify_rejects_zero_completed_run(dry_lf, tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import verify_run_evidence

    bundle = _copy_bundle(dry_lf.run_dirs[0], tmp_path)

    def none_completed(payload: dict) -> None:
        for obs in payload["outcome"]["observations"]:
            obs["completed"] = False
            obs["request_status"] = "FAILED"
            obs["transport_completed"] = False

    _rewrite_bundle(bundle, none_completed)
    report = verify_run_evidence(bundle)
    assert report.ok is False
    assert report.completed_count == 0
    assert "NO_COMPLETED_REQUESTS" in report.errors
    assert not any(e.startswith("INCOMPLETE_REQUEST_EVIDENCE") for e in report.errors)

    # one observation completed per transport but not per status: still not "completed"
    bundle2 = _copy_bundle(dry_lf.run_dirs[1], tmp_path / "b2")
    _rewrite_bundle(
        bundle2,
        lambda p: [o.update(transport_completed=False) for o in p["outcome"]["observations"]],
    )
    assert "NO_COMPLETED_REQUESTS" in verify_run_evidence(bundle2).errors


def test_verify_reports_raw_capture_missing_runs(tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import reconstruct_run_evidence, verify_run_evidence

    runner = _bare_runner(tmp_path)
    # early-return run: no raw_evidence key at all (Task 6 carry-forward)
    early = {"status": "COMPLETE", "completed_count": 0, "observations": []}
    _commit(runner, _fake_run(run_id="early"), early)
    rep = verify_run_evidence(tmp_path / "raw" / "early")
    assert rep.ok is False
    assert rep.errors == ("RAW_CAPTURE_MISSING", "NO_COMPLETED_REQUESTS", "OUTPUT_TEXT_MISSING")
    with pytest.raises(ValueError, match="RAW_CAPTURE_MISSING"):
        reconstruct_run_evidence(tmp_path / "raw" / "early")

    _commit(runner, _fake_run(run_id="miss"), _commit_outcome(status="RAW_CAPTURE_MISSING"))
    rep2 = verify_run_evidence(tmp_path / "raw" / "miss")
    assert rep2.ok is False
    assert rep2.errors[0] == "RAW_CAPTURE_MISSING"
    with pytest.raises(ValueError, match="RAW_CAPTURE_MISSING"):
        reconstruct_run_evidence(tmp_path / "raw" / "miss")


def test_verify_reports_orphan_sidecars(dry_lf, tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import verify_run_evidence

    orphan = tmp_path / "orphan-run"
    (orphan / "evidence").mkdir(parents=True)
    (orphan / "evidence" / _TRACE).write_bytes(b"partial")
    rep = verify_run_evidence(orphan)
    assert rep == type(rep)(ok=False, errors=("ORPHAN_SIDECARS_NO_BUNDLE",), completed_count=0)

    # a real bundle whose bundle.json is gone (crash between sidecars and bundle.json)
    bundle = _copy_bundle(dry_lf.run_dirs[0], tmp_path)
    (bundle / "bundle.json").unlink()
    assert verify_run_evidence(bundle).errors == ("ORPHAN_SIDECARS_NO_BUNDLE",)

    empty = tmp_path / "empty-run"
    empty.mkdir()
    assert verify_run_evidence(empty).errors == ("BUNDLE_MISSING",)

    broken = tmp_path / "broken-run"
    broken.mkdir()
    (broken / "bundle.json").write_bytes(b"{not json")
    assert verify_run_evidence(broken).errors == ("BUNDLE_UNREADABLE",)


def test_crlf_trace_round_trip(tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import verify_run_evidence

    dry = run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=2, crlf_trace=True)
    final_trace = dry.trace_path.read_bytes()
    assert final_trace.count(b"\n") == final_trace.count(b"\r\n") > 0
    sidecars = [d / "evidence" / _TRACE for d in dry.run_dirs]
    for sidecar, run_dir in zip(sidecars, dry.run_dirs, strict=True):
        data = sidecar.read_bytes()
        assert data.count(b"\n") == data.count(b"\r\n") > 0  # CRLF kept byte for byte
        # exactly the run's segment of what the shared trace held at capture (addendum 2026-11-11)
        seg = _bundle_outcome(run_dir)["raw_evidence"]["admission_trace_segment"]
        off = seg["byte_offset"]
        assert final_trace[off : off + len(data)] == data
        assert verify_run_evidence(run_dir).errors == ()
        _assert_rebuild_matches(run_dir)
    last_off = _bundle_outcome(dry.run_dirs[-1])["raw_evidence"]["admission_trace_segment"]
    assert final_trace[last_off["byte_offset"] :] == sidecars[-1].read_bytes()


def test_verify_and_rebuild_read_only_the_moved_bundle_dir(dry_lf, tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import reconstruct_run_evidence, verify_run_evidence

    moved = tmp_path / "fresh-location" / "bundle-copy"
    shutil.copytree(dry_lf.run_dirs[1], moved)
    # warm-up call outside the guard so lazy imports do not count as bundle reads
    assert verify_run_evidence(moved).ok is True

    events: list[tuple[str, tuple]] = []
    watched = {"open", "os.listdir", "os.scandir", "glob.glob", "glob.glob/2"}
    forbidden_prefixes = ("socket.", "subprocess.", "urllib.", "http.client.", "os.system")
    if not _AUDIT_STATE["installed"]:
        sys.addaudithook(_audit_hook)  # cannot be removed; a no-op while "sink" is None
        _AUDIT_STATE["installed"] = True
    _AUDIT_STATE["sink"] = events
    try:
        report = verify_run_evidence(moved)
        rebuilt = reconstruct_run_evidence(moved)
    finally:
        _AUDIT_STATE["sink"] = None
    assert report.ok is True and report.completed_count == 2
    assert rebuilt.request_rows == _bundle_outcome(moved)["request_rows"]

    root = os.path.realpath(moved)
    touched = []
    for name, args in events:
        assert not name.startswith(forbidden_prefixes), (name, args)
        if name in watched:
            target = args[0]
            if isinstance(target, int) or target is None:
                continue  # fd-relative access to an already-open in-bundle path
            path = os.path.realpath(os.fsdecode(target))
            touched.append(path)
            assert path == root or path.startswith(root + os.sep), (name, path)
    assert any(p.endswith("bundle.json") for p in touched)
    assert any(p.endswith(_TRACE) for p in touched)


_AUDIT_STATE: dict = {"sink": None, "installed": False}


def _audit_hook(event: str, args: tuple) -> None:
    sink = _AUDIT_STATE["sink"]
    if sink is not None:
        sink.append((event, args))


# ---- Task 7 fix round 1: shared join helper, rebuild-mismatch detection ----


def _rows_of(joined) -> list[dict]:
    from paper1.nvidia_runtime import request_row_to_dict

    return [request_row_to_dict(qr) for qr in joined]


def test_live_and_replay_share_join_on_invalid_trace(tmp_path: Path, monkeypatch) -> None:
    import dataclasses

    import paper1.nvidia_runtime as nr
    from paper1.nvidia_raw_evidence import (
        canonical_json,
        reconstruct_run_evidence,
        verify_run_evidence,
    )

    def make(prod):
        def mismatched_clock_hook(run_id, client_requests=None):
            # The engine clock domain in the config differs from every trace event: the live
            # join must fail validation (CLOCK_DOMAIN_MISMATCH) on a fully captured trace.
            events, cfg, raw_capture = prod(run_id, client_requests)
            return (
                events,
                dataclasses.replace(cfg, clock_domain_id="other-engine-clock"),
                raw_capture,
            )

        return mismatched_clock_hook

    _force_collector(monkeypatch, make)
    real_join = nr._join_admission
    calls: list[dict] = []
    phase = {"name": "live"}

    def spy(events, req_rows, admission_cfg):
        out = real_join(events, req_rows, admission_cfg)
        _events, joined, trace_invalid, adm_valid, adm_errors = out
        calls.append(
            {
                "phase": phase["name"],
                "rows": _rows_of(joined),
                "trace_invalid": trace_invalid,
                "adm_valid": adm_valid,
                "adm_errors": list(adm_errors),
            }
        )
        return out

    monkeypatch.setattr(nr, "_join_admission", spy)
    with pytest.raises(RuntimeError, match="collect rc="):  # the invalid run fails collect
        run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=2)
    bundles = sorted((tmp_path / "campaigns").glob("*/raw/*/bundle.json"))
    assert len(bundles) == 1
    bundle = bundles[0].parent
    live = [c for c in calls if c["phase"] == "live"]
    assert len(live) == 1  # execute_run went through the shared helper

    outcome = _bundle_outcome(bundle)
    assert outcome["status"] == "FAILED"
    assert outcome["reason"] == "ADMISSION_TRACE_INVALID"
    assert outcome["admission_valid"] is False
    assert outcome["admission_errors"] == ["CLOCK_DOMAIN_MISMATCH"]
    assert outcome["raw_evidence"]["status"] == "CAPTURED"

    phase["name"] = "replay"
    rebuilt = reconstruct_run_evidence(bundle)
    replay = [c for c in calls if c["phase"] == "replay"]
    assert len(replay) == 1  # the offline rebuild went through the same helper object
    assert canonical_json(replay[0]) == canonical_json({**live[0], "phase": "replay"})
    assert live[0]["trace_invalid"] is True and live[0]["adm_valid"] is False
    assert rebuilt.admission_valid is False
    assert rebuilt.admission_errors == outcome["admission_errors"]
    assert canonical_json(rebuilt.request_rows) == canonical_json(outcome["request_rows"])
    # complete, reproducible evidence of an invalid run is still conforming evidence
    assert verify_run_evidence(bundle).errors == ()


def test_replay_exception_path_matches_execute_run_handler(dry_lf, tmp_path: Path) -> None:
    import paper1.nvidia_commands as nc
    import paper1.nvidia_runtime as nr
    from paper1.nvidia_raw_evidence import reconstruct_run_evidence, verify_run_evidence

    assert nr.ADMISSION_JOIN_EXCEPTIONS == (ValueError, OSError, KeyError, TypeError)
    assert nr._failed_admission_join(KeyError("k")) == ((), (), True, False, ["'k'"])

    bundle = _copy_bundle(dry_lf.run_dirs[0], tmp_path)
    _rewrite_trace_sidecar(bundle, lambda raw: raw + b"[1, 2]\n")  # not a JSONL object
    raw_ev = _bundle_outcome(bundle)["raw_evidence"]
    with pytest.raises(ValueError) as direct:
        nc.parse_admission_trace_bytes(
            (bundle / "evidence" / _TRACE).read_bytes(),
            None,
            request_id_prefix=f"{raw_ev['run_plan_fields']['run_id']}-",
            source_label=raw_ev["admission_trace_source_path"],
        )
    rebuilt = reconstruct_run_evidence(bundle)
    assert rebuilt.request_rows == []
    assert rebuilt.admission_valid is False
    assert rebuilt.admission_errors == [str(direct.value)]
    assert verify_run_evidence(bundle).errors[-1] == "REBUILD_MISMATCH"


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("w_ms_one_ulp", ("REBUILD_MISMATCH",)),
        ("w_ms_nan", ("REBUILD_MISMATCH",)),
        ("admission_valid_flipped", ("REBUILD_MISMATCH",)),
        ("admission_errors_changed", ("REBUILD_MISMATCH",)),
        ("request_row_dropped", ("REBUILD_MISMATCH",)),
        ("run_plan_fields_corrupt", ("REBUILD_FAILED:ValueError",)),
        ("admission_config_corrupt", ("REBUILD_FAILED:ValueError",)),
    ],
)
def test_verify_detects_stored_outcome_mismatch(dry_lf, tmp_path: Path, case, expected) -> None:
    from paper1.nvidia_raw_evidence import verify_run_evidence

    bundle = _copy_bundle(dry_lf.run_dirs[0], tmp_path)  # bundle.json is 0o644; edit the copy
    assert verify_run_evidence(bundle).errors == ()

    def mutate(payload: dict) -> None:
        outcome = payload["outcome"]
        row = outcome["request_rows"][1]
        if case == "w_ms_one_ulp":
            row["W_ms"] = math.nextafter(row["W_ms"], math.inf)
        elif case == "w_ms_nan":
            row["W_ms"] = float("nan")
        elif case == "admission_valid_flipped":
            outcome["admission_valid"] = not outcome["admission_valid"]
        elif case == "admission_errors_changed":
            outcome["admission_errors"] = [*outcome["admission_errors"], "INJECTED"]
        elif case == "request_row_dropped":
            outcome["request_rows"].pop()
        elif case == "run_plan_fields_corrupt":
            del outcome["raw_evidence"]["run_plan_fields"]["output_max_tokens"]
        elif case == "admission_config_corrupt":
            outcome["raw_evidence"]["admission_config"]["not_a_field"] = 1
        else:  # pragma: no cover
            raise AssertionError(case)

    _rewrite_bundle(bundle, mutate)
    report = verify_run_evidence(bundle)
    assert report.errors == expected  # sidecar digests untouched: only the rebuild fails
    assert report.ok is False
    assert report.completed_count == 2


# ---- Final fix wave: parse failures keep captured bytes, missing_reason, write_once fsync ----


def _committed_bundles(tmp_path: Path) -> list[Path]:
    return [b.parent for b in sorted((tmp_path / "campaigns").glob("*/raw/*/bundle.json"))]


def test_parse_failure_keeps_captured_bytes_and_rebuilds(tmp_path: Path, monkeypatch) -> None:
    import paper1.nvidia_commands as nc
    from paper1.nvidia_raw_evidence import reconstruct_run_evidence, verify_run_evidence

    trace_path = tmp_path / "condition-c-admission.jsonl"  # the harness's shared trace
    torn_tail = b'{"truncated": '  # a collector crash mid-line: the parse raises

    def make(prod):
        def tearing_hook(run_id, client_requests=None):
            with open(trace_path, "ab") as fh:
                fh.write(torn_tail)
            return prod(run_id, client_requests)

        return tearing_hook

    _force_collector(monkeypatch, make)
    with pytest.raises(RuntimeError, match="collect rc="):  # the failed run stops collect
        run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=2)
    bundles = _committed_bundles(tmp_path)
    assert len(bundles) == 1
    bundle = bundles[0]
    outcome = _bundle_outcome(bundle)
    raw = outcome["raw_evidence"]
    sidecar = (bundle / "evidence" / _TRACE).read_bytes()

    # live result unchanged versus before the fix: same message, invalid admission, FAILED
    with pytest.raises(ValueError) as direct:
        nc.parse_admission_trace_bytes(
            sidecar,
            None,
            request_id_prefix=f"{raw['run_plan_fields']['run_id']}-",
            source_label=str(trace_path),
        )
    assert outcome["status"] == "FAILED"
    assert outcome["reason"] == "ADMISSION_TRACE_INVALID"
    assert outcome["admission_valid"] is False
    assert outcome["admission_errors"] == [str(direct.value)]
    assert outcome["request_rows"] == []

    # ... but the bytes that failed to parse are now persisted, digest-bound
    assert raw["status"] == "CAPTURED"
    assert raw["missing_reason"] is None
    assert raw["admission_trace_source_path"] == str(trace_path)
    assert raw["admission_config"] is not None  # carried on AdmissionParseError
    assert set(raw["sidecars"]) == {_TRACE, "output-text.jsonl.gz"}  # spec OT5/OT7
    assert sidecar.endswith(torn_tail)
    assert trace_path.read_bytes().startswith(sidecar)

    # AC3 on a failed-parse run: the replay hits the same parser exception
    rebuilt = reconstruct_run_evidence(bundle)
    assert rebuilt.request_rows == []
    assert rebuilt.admission_valid is False
    assert rebuilt.admission_errors == outcome["admission_errors"]
    report = verify_run_evidence(bundle)
    rids = [o["request_id"] for o in outcome["observations"] if _is_completed(o)]
    assert len(rids) == 2
    # Fail-closed AC1: an unparseable trace attributes no engine events to any request; the
    # rebuild itself matches (no REBUILD_* and no SIDECAR_*/RAW_CAPTURE_MISSING code).
    assert report.errors == tuple(
        f"MISSING_ENGINE_EVENT:{rid}:{kind}"
        for rid in rids
        for kind in ("QUEUED", "FIRST_SCHEDULED", "TERMINAL")
    )


def test_admission_parse_error_keeps_message_and_bytes(tmp_path: Path) -> None:
    from paper1.nvidia_commands import (
        AdmissionParseError,
        _capture_admission_events_from_disk,
        _read_admission_capture,
    )

    adm = tmp_path / "adm"
    adm.mkdir()
    trace = adm / "run-x.jsonl"
    trace.write_bytes(b"\xff\xfe not utf-8\n")
    capture = _read_admission_capture({"c_admission_log_dir": str(adm)}, None, run_id="run-x")
    assert capture == {
        "trace_bytes": trace.read_bytes(),
        "receipt_bytes": None,
        "source_path": str(trace),
        "segment": None,  # no mark: whole file (spec addendum 2026-11-11)
    }
    # the plain reader keeps the parser's own exception type (reader golden unchanged)
    with pytest.raises(UnicodeDecodeError):
        _capture_admission_events_from_disk({"c_admission_log_dir": str(adm)}, None, run_id="run-x")
    err = AdmissionParseError("msg", raw_capture=capture, admission_config=None)
    assert isinstance(err, ValueError) and str(err) == "msg"
    assert err.raw_capture is capture


def test_missing_reason_malformed_capture(tmp_path: Path, monkeypatch) -> None:
    from paper1.nvidia_raw_evidence import verify_run_evidence

    state = {"n": 0}

    def make(prod):
        def hook(run_id, client_requests=None):
            state["n"] += 1
            events, cfg, capture = prod(run_id, client_requests)
            bad = {
                **capture,
                "trace_bytes": capture["trace_bytes"].decode("utf-8"),
            }  # str, not bytes
            if state["n"] == 1:
                return events, cfg, bad  # run 1: malformed capture in the 3-tuple, join succeeds
            err = ValueError("hook failed after reading")  # run 2: malformed capture on the error
            err.raw_capture = bad
            raise err

        return hook

    _force_collector(monkeypatch, make)
    calls = _record_execute_run(monkeypatch)
    with pytest.raises(RuntimeError, match="collect rc="):
        run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=2)
    assert len(calls) == 2
    first, second = (c["result"] for c in calls)
    assert first["status"] == "COMPLETE" and first["admission_valid"] is True
    assert second["status"] == "FAILED"
    assert second["admission_errors"] == ["hook failed after reading"]
    for result in (first, second):
        raw = result["raw_evidence"]
        assert raw["status"] == "RAW_CAPTURE_MISSING"
        assert raw["missing_reason"] == "MALFORMED_RAW_CAPTURE"
        assert raw["admission_trace_source_path"] is None
        # no admission blob; the output-text blob is independent of it (spec §8.4, Task 7B)
        assert set(result["_raw_evidence_blobs"]) == {"output-text.jsonl.gz"}
    for bundle in _committed_bundles(tmp_path):
        # only the output-text sidecar, never an admission one (spec OT6)
        assert sorted(os.listdir(bundle / "evidence")) == ["output-text.jsonl.gz"]
        assert verify_run_evidence(bundle).errors[0] == "RAW_CAPTURE_MISSING"  # fail-closed


def test_missing_reason_hook_raised_before_read(tmp_path: Path, monkeypatch) -> None:
    from paper1.nvidia_raw_evidence import verify_run_evidence
    from paper1.vllm_admission import collector_abort_marker_path

    trace_path = tmp_path / "condition-c-admission.jsonl"

    def make(prod):
        def aborting_hook(run_id, client_requests=None):
            collector_abort_marker_path(trace_path).write_bytes(b"{}")
            try:
                return prod(run_id, client_requests)  # raises before any byte is read
            finally:
                collector_abort_marker_path(trace_path).unlink()

        return aborting_hook

    _force_collector(monkeypatch, make)
    calls = _record_execute_run(monkeypatch)
    with pytest.raises(RuntimeError, match="collect rc="):
        run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=2)
    assert len(calls) == 1
    result = calls[0]["result"]
    raw = result["raw_evidence"]
    assert result["status"] == "FAILED"
    assert result["admission_errors"] == [f"Admission trace {trace_path} has abort marker"]
    assert raw["status"] == "RAW_CAPTURE_MISSING"
    assert raw["missing_reason"] == "HOOK_RAISED"
    assert raw["admission_config"] is None  # the hook never returned
    # no admission blob; the output-text blob is independent of it (spec §8.4, Task 7B)
    assert set(result["_raw_evidence_blobs"]) == {"output-text.jsonl.gz"}
    (bundle,) = _committed_bundles(tmp_path)
    bundle_raw = _bundle_outcome(bundle)["raw_evidence"]
    assert set(bundle_raw.pop("sidecars")) == {"output-text.jsonl.gz"}  # spec OT6/OT7
    assert bundle_raw == raw
    assert verify_run_evidence(bundle).errors[0] == "RAW_CAPTURE_MISSING"


def test_missing_reason_values_are_documented() -> None:
    from paper1.nvidia_runtime import _RAW_EVIDENCE_MISSING_REASONS

    assert _RAW_EVIDENCE_MISSING_REASONS == {
        "NO_COLLECTOR",
        "HOOK_TWO_TUPLE",
        "MALFORMED_RAW_CAPTURE",
        "HOOK_RAISED",
        "EARLY_RETURN",
    }


def test_write_once_fsyncs_file_and_parent_dir(tmp_path: Path, monkeypatch) -> None:
    import stat

    from paper1.nvidia_raw_evidence import write_once

    real_fsync = os.fsync
    synced: list[tuple[int, int, bool]] = []

    def spy(fd: int) -> None:
        st = os.fstat(fd)
        synced.append((st.st_dev, st.st_ino, stat.S_ISDIR(st.st_mode)))
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", spy)
    target = tmp_path / "sub" / "evidence.bin"
    write_once(target, b"payload")
    file_st, dir_st = target.stat(), target.parent.stat()
    assert synced == [
        (file_st.st_dev, file_st.st_ino, False),
        (dir_st.st_dev, dir_st.st_ino, True),
    ]


# ---------------------------------------------------------------------------
# Task 7A: output-text sidecar codec
# ---------------------------------------------------------------------------


def _ot_entry(index: int, rid: str) -> dict:
    return {
        "request_index": index,
        "request_id": rid,
        "request_status": "COMPLETED",
        "finish_reason": "length",
        "generation_mode": "NATURAL_EOS",
        "output_tokens_actual": 5 + index,
    }


@pytest.mark.parametrize("text", ["", "tok!", "Привет 世界 🙂", "a\r\nb\tc d\x00e", "x\ud800y"])
def test_output_text_record_hashes_exact_text(text: str) -> None:
    import hashlib

    from paper1.nvidia_raw_evidence import (
        build_output_text_record,
        decode_output_text_sidecar,
        encode_output_text_sidecar,
    )

    rec = build_output_text_record(_ot_entry(0, "r0"), text)
    raw = text.encode("utf-8", "surrogatepass")
    assert rec["capture"] == "STREAM_CONTENT"
    assert rec["output_text_sha256"] == hashlib.sha256(raw).hexdigest()
    assert rec["output_text_utf8_bytes"] == len(raw)
    assert rec["finish_reason"] == "length"
    assert rec["output_tokens_actual"] == 5
    back = decode_output_text_sidecar(encode_output_text_sidecar([rec])[0])[0]["output_text"]
    assert back == text
    assert repr(back) == repr(text)


@pytest.mark.parametrize("bad", [None, b"x"])
def test_output_text_record_absent_when_text_missing(bad: object) -> None:
    from paper1.nvidia_raw_evidence import build_output_text_record, encode_output_text_sidecar

    rec = build_output_text_record({"request_index": 1, "request_id": "r"}, bad)
    assert rec["capture"] == "ABSENT"
    assert rec["output_text"] is None
    assert rec["output_text_sha256"] is None
    assert rec["output_text_utf8_bytes"] is None
    assert rec["finish_reason"] is None
    _, meta = encode_output_text_sidecar([rec])
    assert meta["absent_count"] == 1
    assert meta["status"] == "PARTIAL_CAPTURE"


def test_encode_is_sorted_canonical_and_deterministic() -> None:
    import gzip
    import hashlib

    from paper1.nvidia_raw_evidence import build_output_text_record, encode_output_text_sidecar

    recs = [
        build_output_text_record(_ot_entry(i, rid), f"text {i} é")
        for i, rid in [(3, "c"), (0, "a"), (2, "dup"), (4, "d"), (1, "dup")]
    ]
    gz1, meta1 = encode_output_text_sidecar(recs)
    gz2, meta2 = encode_output_text_sidecar(list(reversed(recs)))
    assert gz1 == gz2 and meta1 == meta2
    assert gz1[4:8] == b"\x00\x00\x00\x00"
    data = gzip.decompress(gz1)
    data.decode("ascii")
    lines = data.split(b"\n")
    assert lines.pop() == b""
    parsed = [json.loads(ln) for ln in lines]
    for ln, rec in zip(lines, parsed, strict=True):
        assert ln.decode() == json.dumps(
            rec, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        )
    keys = [(r["request_index"], r["request_id"]) for r in parsed]
    assert keys == sorted(keys)
    assert [k for k in keys if k[1] == "dup"] == [(1, "dup"), (2, "dup")]
    assert meta1["uncompressed_sha256"] == hashlib.sha256(data).hexdigest()
    assert meta1["uncompressed_bytes"] == len(data)
    assert meta1["record_count"] == 5
    assert meta1["status"] == "CAPTURED"
    assert meta1["schema_version"] == "paper1-nvidia-output-text-v1"
    assert meta1["path"] == "evidence/output-text.jsonl.gz"
    assert meta1["compression"] == "gzip-9-mtime0"


def test_encode_tolerates_none_index_or_id() -> None:
    from paper1.nvidia_raw_evidence import build_output_text_record, encode_output_text_sidecar

    recs = [
        build_output_text_record({"request_index": 1, "request_id": "a"}, "x"),
        build_output_text_record({"request_index": None, "request_id": "b"}, "y"),
        build_output_text_record({"request_index": 1, "request_id": None}, "z"),
    ]
    assert encode_output_text_sidecar(recs) == encode_output_text_sidecar(recs[::-1])


def test_encode_empty_run_gives_valid_empty_sidecar() -> None:
    from paper1.nvidia_raw_evidence import decode_output_text_sidecar, encode_output_text_sidecar

    gz, meta = encode_output_text_sidecar([])
    assert decode_output_text_sidecar(gz) == []
    assert meta["record_count"] == 0
    assert meta["absent_count"] == 0
    assert meta["status"] == "CAPTURED"


def test_decode_rejects_malformed() -> None:
    import gzip

    from paper1.nvidia_raw_evidence import decode_output_text_sidecar

    good = b'{"a":1}'
    for bad in (
        b"not gzip at all",
        gzip.compress(b"{bad\n"),
        gzip.compress(good),
        gzip.compress(good + b"\n")[:-6],
        gzip.compress(b"\xff\xfe\n"),
        gzip.compress(b"[1]\n"),
        gzip.compress(b'{"a":NaN}\n'),
        gzip.compress(b'{"a":-Infinity}\n'),
    ):
        with pytest.raises(ValueError):
            decode_output_text_sidecar(bad)


def test_decode_rejects_every_single_byte_body_corruption() -> None:
    from paper1.nvidia_raw_evidence import (
        build_output_text_record,
        decode_output_text_sidecar,
        encode_output_text_sidecar,
    )

    recs = [build_output_text_record(_ot_entry(i, f"r{i}"), f"text {i} " * 20) for i in range(6)]
    gz, _ = encode_output_text_sidecar(recs)
    for pos in range(10, len(gz) - 8):
        bad = bytearray(gz)
        bad[pos] ^= 0x55
        with pytest.raises(ValueError):
            decode_output_text_sidecar(bytes(bad))


# ---------------------------------------------------------------------------
# Task 7B: runtime capture of output text (spec §8, OT1-OT4, OT6)
# ---------------------------------------------------------------------------

_OT_SCRIPT = ("tok", "Привет ", "世界🙂", "\n", "\ud800", "")


def _ot_release_file(tmp_path: Path) -> Path:
    """Copy of tests/test_nvidia_runtime.py::_make_valid_release_file (pinned file)."""
    import hashlib

    sample_file = tmp_path / "sample_tracked.txt"
    sample_file.write_text("paper1-release-fixture\n", encoding="utf-8")
    digest = hashlib.sha256(sample_file.read_bytes()).hexdigest()
    release_path = tmp_path / "release.json"
    release_path.write_text(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-release-v1",
                "release_id": "rel-test-v1",
                "file_digests": {"sample_tracked.txt": digest},
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    return release_path


class _OtFakeClock:
    """Copy of tests/test_nvidia_runtime.py::FakeMonotonicClock (pinned file)."""

    def __init__(self, initial: float = 1000.0) -> None:
        self.current = float(initial)

    def __call__(self) -> float:
        return self.current

    def advance(self, seconds: float) -> float:
        self.current += float(seconds)
        return self.current


def _ot_runtime(tmp_path: Path, campaign_id: str, **kwargs):
    """NvidiaRuntime built like the budget-watchdog test in tests/test_nvidia_runtime.py."""
    from paper1.nvidia_runtime import NvidiaRuntime, default_converged_warmup_windows
    from tests.test_nvidia_evidence import _build_valid_upstream_and_main_manifest

    release_path = _ot_release_file(tmp_path)
    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        campaign_id
    )
    return NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=tmp_path / "campaigns",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization={
            "manifest_sha256": main_manifest["manifest_sha256"],
            "run_scope": campaign_id,
            "max_seconds": 100.0,
            "max_usd": 50.0,
        },
        warmup_runner=lambda _r, _p, _t: {
            "warmup_completed": 200,
            "converged": True,
            "windows": default_converged_warmup_windows(),
        },
        drain_probe=lambda _r, _t: {
            "active_after_drain": 0,
            "waiting_after_drain": 0,
            "drained": True,
        },
        **kwargs,
    )


def _ot_records(result: dict) -> list[dict]:
    from paper1.nvidia_raw_evidence import OUTPUT_TEXT_SIDECAR, decode_output_text_sidecar

    return decode_output_text_sidecar(result["_raw_evidence_blobs"][OUTPUT_TEXT_SIDECAR])


def _ot_keys(items) -> list[tuple[object, object]]:
    return sorted((x["request_index"], x["request_id"]) for x in items)


@pytest.mark.parametrize(
    "status",
    ["COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT", "HTTP_ERROR", "CONNECTION_ERROR"],
)
def test_dispatcher_carries_output_text_for_every_status(tmp_path: Path, status: str) -> None:
    from paper1.backends.base import BackendResult
    from paper1.nvidia_contract import expand_runs, load_campaign
    from paper1.records import RequestStatus

    run = expand_runs(load_campaign(Path("configs/nvidia-campaign-v1.toml")))[0]

    class _Backend:
        async def generate(self, spec):
            return BackendResult(
                request_id=spec.request_id,
                content="ab",
                input_tokens=64,
                output_tokens_actual=spec.output_tokens_max,
                client_send_ns=1_000,
                client_first_token_ns=2_000,
                client_received_ns=3_000,
                finish_reason="length",
                request_status=RequestStatus(status),
            )

    runtime = _ot_runtime(
        tmp_path,
        "p1-nv-t7b-dispatch",
        stream_backend=_Backend(),
        workload_bundles={
            run.run_id: [
                {
                    "request_id": f"{run.run_id}-req-0",
                    "prompt_id": "p0",
                    "prompt_text": "prompt zero",
                    "input_tokens": 64,
                    "output_tokens_max": 16,
                    "generation_mode": run.generation_mode.value,
                }
            ]
        },
    )
    resp = runtime._build_stream_dispatcher()(run, 0, 30.0)
    assert resp["request_status"] == status
    assert resp["_output_text"] == "ab"


def _chunk(text: str) -> object:
    from paper1.backends.openai_stream import _parse_sse_chunk_dict

    return _parse_sse_chunk_dict(
        {
            "id": "chatcmpl-ot",
            "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}],
        }
    )


def _api_status_error() -> Exception:
    from types import SimpleNamespace

    from openai import APIStatusError

    fake_req = SimpleNamespace(method="POST", url="http://127.0.0.1:1/v1/chat/completions")
    fake_resp = SimpleNamespace(status_code=500, request=fake_req, headers={})
    return APIStatusError("HTTP 500: boom", response=fake_resp, body=None)


def _cancelled_error() -> BaseException:
    import asyncio

    return asyncio.CancelledError()


def _api_connection_error() -> Exception:
    from types import SimpleNamespace

    from openai import APIConnectionError

    fake_req = SimpleNamespace(method="POST", url="http://127.0.0.1:1/v1/chat/completions")
    return APIConnectionError(request=fake_req)


@pytest.mark.parametrize(
    ("k", "make_exc", "before_stream", "expected"),
    [
        (2, lambda: TimeoutError("read timed out"), False, "TIMED_OUT"),
        (3, _api_connection_error, False, "CONNECTION_ERROR"),
        (1, _cancelled_error, False, "CANCELLED"),
        (0, _api_status_error, True, "HTTP_ERROR"),
    ],
)
def test_backend_failure_paths_keep_partial_content(k, make_exc, before_stream, expected) -> None:
    """Characterisation of existing backend behaviour (spec §8.2): passes before Task 7B."""
    import asyncio

    from paper1.backends.openai_stream import OpenAIStreamingBackend
    from paper1.records import GenerationMode, RequestStatus
    from paper1.workload import RequestSpec

    deltas = ("tok", "Привет ", "世界🙂", "\n")
    backend = OpenAIStreamingBackend(
        base_url="http://127.0.0.1:1/v1",
        model="main7b",
        api_key_env=None,
        enforce_usage_and_length=True,
    )

    async def _factory(**_payload):
        if before_stream:
            raise make_exc()

        async def _gen():
            for d in deltas[:k]:
                yield _chunk(d)
            raise make_exc()

        return _gen()

    backend._stream_factory = _factory
    spec = RequestSpec(
        request_id="ot-req-0",
        prompt="p",
        expected_input_tokens=8,
        output_tokens_max=16,
        generation_mode=GenerationMode.FIXED_LENGTH,
        temperature=0.0,
        deadline_ms=30_000.0,
    )
    result = asyncio.run(backend.generate(spec))
    assert result.request_status is RequestStatus(expected)
    assert result.content == "".join(deltas[:k])


def test_output_text_sidecar_one_record_per_observation(tmp_path: Path, monkeypatch) -> None:
    import gzip
    import hashlib

    from paper1.nvidia_raw_evidence import OUTPUT_TEXT_SIDECAR

    calls = _record_execute_run(monkeypatch)
    dry = run_dryrun_campaign(
        tmp_path, mean_itl_variants=(12.5,), runs=4, content_script=lambda _rid: _OT_SCRIPT
    )
    assert len(calls) == 4
    modes: set[str] = set()
    for call, run_dir in zip(calls, dry.run_dirs, strict=True):
        result = call["result"]
        observations = result["observations"]
        assert observations
        for obs in observations:
            assert "_output_text" not in obs
            modes.add(obs["generation_mode"])
        blob = result["_raw_evidence_blobs"][OUTPUT_TEXT_SIDECAR]
        meta = result["raw_evidence"]["output_text"]
        assert meta["status"] == "CAPTURED"
        assert meta["record_count"] == len(observations)
        assert meta["absent_count"] == 0
        assert meta["uncompressed_sha256"] == hashlib.sha256(gzip.decompress(blob)).hexdigest()
        records = _ot_records(result)
        assert _ot_keys(records) == _ot_keys(observations)
        by_key = {(o["request_index"], o["request_id"]): o for o in observations}
        for rec in records:
            obs = by_key[(rec["request_index"], rec["request_id"])]
            expected = "".join(dry.sent_deltas[rec["request_id"]])
            assert dry.sent_deltas[rec["request_id"]] == _OT_SCRIPT
            assert rec["capture"] == "STREAM_CONTENT"
            assert rec["output_text"] == expected
            assert repr(rec["output_text"]) == repr(expected)
            raw = expected.encode("utf-8", "surrogatepass")
            assert rec["output_text_sha256"] == hashlib.sha256(raw).hexdigest()
            assert rec["output_text_utf8_bytes"] == len(raw)
            for field in ("request_status", "finish_reason", "generation_mode"):
                assert rec[field] == obs[field]
            assert rec["output_tokens_actual"] == obs.get("output_tokens_actual")
            if rec["generation_mode"] == "FIXED_LENGTH":
                assert rec["finish_reason"] == "length"
        assert b'"_output_text"' not in (run_dir / "bundle.json").read_bytes()
        assert b'"_output_text"' not in (run_dir / "observations.json").read_bytes()
    assert modes == {"FIXED_LENGTH", "NATURAL_EOS"}


def test_stream_cut_keeps_partial_text(tmp_path: Path, monkeypatch) -> None:
    from paper1.nvidia_contract import expand_runs, load_campaign

    first = expand_runs(load_campaign(Path("configs/nvidia-campaign-v1.toml")))[0].run_id
    cuts = {f"{first}-req-0": 2, f"{first}-req-1": 0}
    calls = _record_execute_run(monkeypatch)
    try:
        run_dryrun_campaign(
            tmp_path,
            mean_itl_variants=(12.5,),
            runs=1,
            content_script=lambda _rid: _OT_SCRIPT,
            stream_cut=cuts.get,
        )
    except RuntimeError as exc:  # a FAILED run makes collect exit non-zero
        assert "collect rc=" in str(exc)
    assert calls and calls[0]["run_plan"].run_id == first
    result = calls[0]["result"]
    records = {r["request_id"]: r for r in _ot_records(result)}
    assert _ot_keys(records.values()) == _ot_keys(result["observations"])
    obs_by_id = {o["request_id"]: o for o in result["observations"]}
    for rid, k in cuts.items():
        rec = records[rid]
        assert rec["request_status"] != "COMPLETED"
        assert rec["request_status"] == obs_by_id[rid]["request_status"]
        assert rec["capture"] == "STREAM_CONTENT"
        assert rec["output_text"] == "".join(_OT_SCRIPT[:k])
    assert result["raw_evidence"]["output_text"]["status"] == "CAPTURED"


def _ot_dispatch_run(
    tmp_path: Path, *, attempt_budget: int = 10, disconnect_at: int | None = None
) -> dict:
    """Setup of the budget-watchdog test in tests/test_nvidia_runtime.py (copied, not imported).

    Each request costs 30 s of a 100 s budget, so ``attempt_budget=10`` stops after 4 requests
    (PARTIAL early return) and ``attempt_budget=2`` reaches the final return (COMPLETE).
    ``disconnect_at`` makes the dispatcher raise ConnectionError for that request index.
    """
    from dataclasses import replace

    from paper1.nvidia_contract import expand_runs, load_campaign

    clock = _OtFakeClock(1000.0)

    def _dispatcher(_run, req_idx: int, _timeout_s: float) -> dict[str, object]:
        clock.advance(15.0)
        if req_idx == disconnect_at:
            raise ConnectionError("server closed the connection")
        return {
            "status": "ok",
            "completed": True,
            "await_advance_s": 15.0,
            "_output_text": f"text-{req_idx}",
        }

    runtime = _ot_runtime(
        tmp_path,
        "p1-nv-t7b-midrun-budget",
        request_dispatcher=_dispatcher,
        clock=clock,
        hourly_rate_usd=3.60,
    )
    base_run = expand_runs(load_campaign(Path("configs/nvidia-campaign-v1.toml")))[0]
    short_run = replace(
        base_run, attempt_budget=attempt_budget, completion_target=min(8, attempt_budget)
    )
    runtime.restart_server(short_run.model_id, short_run.replicate_seed)
    clock.advance(2.0)
    runtime.run_warmup(
        short_run.run_id, {"warmup_mode": "sequential", "reset_e4_phase_zero": False}
    )
    clock.advance(2.0)
    assert runtime.drain_queue(short_run.run_id)["drained"] is True
    clock.advance(2.0)
    return runtime.execute_run(short_run, "sequential_s0")


def test_partial_early_return_carries_output_text(tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import OUTPUT_TEXT_SIDECAR, RAW_EVIDENCE_SCHEMA

    outcome = _ot_dispatch_run(tmp_path)
    assert outcome["status"] == "PARTIAL"
    assert outcome["reason"] == "BUDGET_CEILING_EXCEEDED"
    raw = outcome["raw_evidence"]
    assert set(raw) == {"schema_version", "status", "missing_reason", "client_clock", "output_text"}
    assert raw["missing_reason"] == "EARLY_RETURN"
    assert str(raw["client_clock"]["domain_id"]).startswith("perf_counter:")
    assert raw["schema_version"] == RAW_EVIDENCE_SCHEMA
    assert raw["status"] == "RAW_CAPTURE_MISSING"
    assert set(outcome["_raw_evidence_blobs"]) == {OUTPUT_TEXT_SIDECAR}
    observations = outcome["observations"]
    assert len(observations) == 4
    records = _ot_records(outcome)
    assert _ot_keys(records) == _ot_keys(observations)
    for rec in records:
        assert rec["capture"] == "STREAM_CONTENT"
        assert rec["output_text"] == f"text-{rec['request_index']}"
    assert raw["output_text"]["status"] == "CAPTURED"
    assert raw["output_text"]["record_count"] == 4
    for obs in observations:
        assert "_output_text" not in obs
    partial = Path(str(outcome["partial_artifact_path"])).read_bytes()
    assert b'"_output_text"' not in partial


def test_client_disconnect_record_is_absent_and_others_kept(tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import OUTPUT_TEXT_SIDECAR

    outcome = _ot_dispatch_run(tmp_path, disconnect_at=1)
    assert outcome["status"] == "PARTIAL"
    assert outcome["reason"] == "CLIENT_DISCONNECTED"
    raw = outcome["raw_evidence"]
    assert set(raw) == {"schema_version", "status", "missing_reason", "client_clock", "output_text"}
    assert raw["missing_reason"] == "EARLY_RETURN"
    assert str(raw["client_clock"]["domain_id"]).startswith("perf_counter:")
    assert raw["status"] == "RAW_CAPTURE_MISSING"
    assert set(outcome["_raw_evidence_blobs"]) == {OUTPUT_TEXT_SIDECAR}
    meta = raw["output_text"]
    assert meta["status"] == "PARTIAL_CAPTURE"
    assert meta["absent_count"] == 1
    observations = outcome["observations"]
    assert [o["request_index"] for o in observations] == [0, 1]
    records = {r["request_index"]: r for r in _ot_records(outcome)}
    assert _ot_keys(records.values()) == _ot_keys(observations)
    assert records[0]["capture"] == "STREAM_CONTENT"
    assert records[0]["output_text"] == "text-0"
    absent = records[1]
    assert absent["capture"] == "ABSENT"
    assert absent["output_text"] is None
    assert absent["output_text_sha256"] is None
    assert absent["output_text_utf8_bytes"] is None


@pytest.mark.parametrize(
    ("attempt_budget", "status", "reason", "n_obs"),
    [(10, "PARTIAL", "BUDGET_CEILING_EXCEEDED", 4), (2, "COMPLETE", "OK", 2)],
)
@pytest.mark.parametrize("exc_type", [ValueError, TypeError])
def test_output_text_encode_failure_keeps_run(
    tmp_path: Path, monkeypatch, attempt_budget, status, reason, n_obs, exc_type
) -> None:
    import paper1.nvidia_raw_evidence as nre

    def _boom(_records):
        raise exc_type("Out of range float values are not JSON compliant: nan")

    monkeypatch.setattr(nre, "encode_output_text_sidecar", _boom)
    outcome = _ot_dispatch_run(tmp_path, attempt_budget=attempt_budget)
    assert outcome["status"] == status
    assert outcome["reason"] == reason
    assert len(outcome["observations"]) == n_obs
    assert nre.OUTPUT_TEXT_SIDECAR not in outcome.get("_raw_evidence_blobs", {})
    assert outcome["raw_evidence"]["status"] == "RAW_CAPTURE_MISSING"
    assert outcome["raw_evidence"]["output_text"] == {
        "schema_version": "paper1-nvidia-output-text-v1",
        "path": "evidence/output-text.jsonl.gz",
        "status": "MISSING",
        "missing_reason": "ENCODE_FAILED",
        "error": f"{exc_type.__name__}: Out of range float values are not JSON compliant: nan",
    }
    for obs in outcome["observations"]:
        assert "_output_text" not in obs


def test_output_text_independent_of_admission_capture(tmp_path: Path, monkeypatch) -> None:
    from paper1.nvidia_raw_evidence import OUTPUT_TEXT_SIDECAR

    def make(prod):
        def two_tuple_hook(run_id, client_requests=None):
            events, cfg, *_rest = prod(run_id, client_requests)
            return events, cfg

        return two_tuple_hook

    _force_collector(monkeypatch, make)
    calls = _record_execute_run(monkeypatch)
    run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=2)
    assert len(calls) == 2
    for call in calls:
        result = call["result"]
        raw = result["raw_evidence"]
        assert raw["status"] == "RAW_CAPTURE_MISSING"
        assert raw["missing_reason"] == "HOOK_TWO_TUPLE"
        assert raw["output_text"]["status"] == "CAPTURED"
        assert set(result["_raw_evidence_blobs"]) == {OUTPUT_TEXT_SIDECAR}
        records = _ot_records(result)
        assert _ot_keys(records) == _ot_keys(result["observations"])
        assert {r["output_text"] for r in records} == {"tok!"}  # the harness's default deltas


# ---------------------------------------------------------------------------
# Task 7C: commit and offline verification of the output-text sidecar (OT5, OT8)
# ---------------------------------------------------------------------------

_OT = "output-text.jsonl.gz"


def _ot_commit_outcome(*, status: str = "CAPTURED") -> dict:
    """A committable outcome whose blobs carry an output-text sidecar built by the 7A codec."""
    from paper1.nvidia_raw_evidence import build_output_text_record, encode_output_text_sidecar

    obs = [_ot_entry(0, "run-x-req-0"), _ot_entry(1, "run-x-req-1")]
    records = [build_output_text_record(o, f"text-{i}") for i, o in enumerate(obs)]
    blob, meta = encode_output_text_sidecar(records)
    outcome = _commit_outcome(status=status)
    outcome["observations"] = obs
    outcome["raw_evidence"]["output_text"] = meta
    outcome["_raw_evidence_blobs"] = {
        **outcome.get("_raw_evidence_blobs", {}),
        # admission blobs present but not CAPTURED must still not be written (Task 6 condition)
        **({} if status == "CAPTURED" else {_TRACE: b"not-captured\n"}),
        _OT: blob,
    }
    return outcome


def test_commit_writes_output_text_sidecar_before_bundle(tmp_path: Path, monkeypatch) -> None:
    import hashlib

    import paper1.nvidia_raw_evidence as nre

    order: list[str] = []
    real = nre.write_once

    def spy(path, data):
        order.append(Path(path).name)
        return real(path, data)

    monkeypatch.setattr(nre, "write_once", spy)
    runner = _bare_runner(tmp_path)
    outcome = _ot_commit_outcome()
    _commit(runner, _fake_run(), outcome)
    bundle_dir = tmp_path / "raw" / "run-x"
    blob = outcome["_raw_evidence_blobs"][_OT]
    on_disk = (bundle_dir / "evidence" / _OT).read_bytes()
    assert on_disk == blob
    sidecars = _bundle_outcome(bundle_dir)["raw_evidence"]["sidecars"]
    assert sidecars[_OT] == {"sha256": hashlib.sha256(blob).hexdigest(), "bytes": len(blob)}
    assert set(sidecars) == {_TRACE, _RECEIPT, _OT}
    assert _OT in order and "bundle.json" in order
    assert order.index(_OT) < order.index("bundle.json")
    assert order[-1] == "bundle.json"
    runs_dir = tmp_path / "runs" / "run-x"
    assert runs_dir.is_dir()
    assert not any("output-text" in p.name for p in runs_dir.rglob("*"))
    assert "sidecars" not in outcome["raw_evidence"]  # the caller's outcome is untouched
    with pytest.raises(FileExistsError):  # OT5: a second commit never overwrites
        _commit(runner, _fake_run(), _ot_commit_outcome())
    assert (bundle_dir / "evidence" / _OT).read_bytes() == on_disk


def test_commit_writes_output_text_when_admission_capture_missing(tmp_path: Path) -> None:
    import hashlib

    runner = _bare_runner(tmp_path)
    outcome = _ot_commit_outcome(status="RAW_CAPTURE_MISSING")
    _commit(runner, _fake_run(), outcome)
    bundle_dir = tmp_path / "raw" / "run-x"
    assert sorted(os.listdir(bundle_dir / "evidence")) == [_OT]
    blob = outcome["_raw_evidence_blobs"][_OT]
    raw = _bundle_outcome(bundle_dir)["raw_evidence"]
    assert raw["status"] == "RAW_CAPTURE_MISSING"
    assert raw["sidecars"] == {
        _OT: {"sha256": hashlib.sha256(blob).hexdigest(), "bytes": len(blob)}
    }
    assert raw["output_text"]["status"] == "CAPTURED"


def _ot_sidecar_records(bundle: Path) -> list[dict]:
    from paper1.nvidia_raw_evidence import decode_output_text_sidecar

    return decode_output_text_sidecar((bundle / "evidence" / _OT).read_bytes())


def _ot_lines(records: list[dict]) -> bytes:
    return "".join(
        json.dumps(r, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
        + "\n"
        for r in records
    ).encode("ascii")


def _rewrite_ot_sidecar(bundle: Path, gz: bytes, *, meta_from: bytes | None = None) -> None:
    """Replace the output-text file and patch its sidecar digest in bundle.json to match.

    With ``meta_from`` (the uncompressed bytes) the metadata digests are patched too, so only the
    record-level checks can catch the change.
    """
    import hashlib

    (bundle / "evidence" / _OT).write_bytes(gz)

    def mutate(p: dict) -> None:
        raw = p["outcome"]["raw_evidence"]
        raw["sidecars"][_OT] = {"sha256": hashlib.sha256(gz).hexdigest(), "bytes": len(gz)}
        if meta_from is not None:
            raw["output_text"]["uncompressed_sha256"] = hashlib.sha256(meta_from).hexdigest()
            raw["output_text"]["uncompressed_bytes"] = len(meta_from)

    _rewrite_bundle(bundle, mutate)


def _gz(data: bytes) -> bytes:
    import gzip

    return gzip.compress(data, compresslevel=9, mtime=0)


def _ot_corruptions(source: Path, dest_root: Path) -> dict[str, Path]:
    """Spec OT5 corruptions (brief 7C Step 3 a-d), each on its own copy of ``source``."""
    out: dict[str, Path] = {}
    a = _copy_bundle(source, dest_root / "a")
    _flip_one_byte(a / "evidence" / _OT, offset=len((a / "evidence" / _OT).read_bytes()) // 2)
    out["a"] = a

    b = _copy_bundle(source, dest_root / "b")
    recs = _ot_sidecar_records(b)
    text = recs[0]["output_text"]
    recs[0]["output_text"] = text[:-1] + ("?" if text[-1:] != "?" else "!")
    _rewrite_ot_sidecar(b, _gz(_ot_lines(recs)))
    out["b"] = b

    c = _copy_bundle(source, dest_root / "c")
    _rewrite_ot_sidecar(c, _gz(_ot_lines(_ot_sidecar_records(c)[1:])))
    out["c"] = c

    d = _copy_bundle(source, dest_root / "d")
    (d / "evidence" / _OT).unlink()
    out["d"] = d
    return out


def _ot_codes(errors) -> tuple[str, ...]:
    """The output-text-related subset of verifier errors, in report order."""
    return tuple(e for e in errors if e.startswith("OUTPUT_TEXT_") or e.endswith(f":{_OT}"))


def test_verify_output_text_tamper(dry_lf, tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import verify_run_evidence

    source = dry_lf.run_dirs[0]
    assert verify_run_evidence(source).errors == ()
    rid0 = _ot_sidecar_records(source)[0]["request_id"]
    cases = _ot_corruptions(source, tmp_path)

    expected = {
        # tampered bytes are never decoded: no OUTPUT_TEXT_* code
        "a": (f"SIDECAR_DIGEST_MISMATCH:{_OT}",),
        "b": ("OUTPUT_TEXT_CONTENT_DIGEST_MISMATCH", f"OUTPUT_TEXT_RECORD_DIGEST_MISMATCH:{rid0}"),
        "c": ("OUTPUT_TEXT_CONTENT_DIGEST_MISMATCH", "OUTPUT_TEXT_RECORD_SET_MISMATCH"),
        "d": (f"SIDECAR_MISSING:{_OT}",),
    }
    for case, codes in expected.items():
        rep = verify_run_evidence(cases[case])
        assert rep.ok is False, case
        assert _ot_codes(rep.errors) == codes, (case, rep.errors)
        assert not any(e.startswith("REBUILD_") for e in rep.errors), case  # Ruling P16
    for bundle in cases.values():
        assert verify_run_evidence(bundle) == verify_run_evidence(bundle)  # deterministic


def _ot_rewrite_records(bundle: Path, mutate_records) -> None:
    """Change records, then patch every digest (file and metadata) so they agree again."""
    recs = _ot_sidecar_records(bundle)
    mutate_records(recs)
    data = _ot_lines(recs)
    _rewrite_ot_sidecar(bundle, _gz(data), meta_from=data)


def test_verify_output_text_record_level_codes(dry_lf, tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import verify_run_evidence

    source = dry_lf.run_dirs[0]
    rid0 = _ot_sidecar_records(source)[0]["request_id"]

    # an ABSENT record is never accepted silently, even with consistent metadata
    absent = _copy_bundle(source, tmp_path / "absent")

    def make_absent(recs: list[dict]) -> None:
        recs[0].update(
            capture="ABSENT", output_text=None, output_text_sha256=None, output_text_utf8_bytes=None
        )

    _ot_rewrite_records(absent, make_absent)
    _rewrite_bundle(
        absent,
        lambda p: p["outcome"]["raw_evidence"]["output_text"].update(
            absent_count=1, status="PARTIAL_CAPTURE"
        ),
    )
    assert verify_run_evidence(absent).errors == (f"OUTPUT_TEXT_ABSENT:{rid0}",)

    # the four copied observation fields must agree with bundle.json
    changed = {
        "request_status": "FAILED",
        "finish_reason": "stop-x",
        "generation_mode": "OTHER_MODE",
        "output_tokens_actual": 999999,
    }
    for field, value in changed.items():
        bundle = _copy_bundle(source, tmp_path / f"field-{field}")
        _ot_rewrite_records(bundle, lambda recs, f=field, v=value: recs[0].__setitem__(f, v))
        assert verify_run_evidence(bundle).errors == (
            f"OUTPUT_TEXT_FIELD_MISMATCH:{rid0}:{field}",
        ), field

    # records re-ordered (sorted order is part of the record-set contract, spec OT1)
    reordered = _copy_bundle(source, tmp_path / "reordered")
    _ot_rewrite_records(reordered, lambda recs: recs.reverse())
    assert verify_run_evidence(reordered).errors == ("OUTPUT_TEXT_RECORD_SET_MISMATCH",)

    # metadata counts disagree with the content
    counts = _copy_bundle(source, tmp_path / "counts")
    _rewrite_bundle(
        counts, lambda p: p["outcome"]["raw_evidence"]["output_text"].update(record_count=99)
    )
    assert verify_run_evidence(counts).errors == ("OUTPUT_TEXT_CONTENT_DIGEST_MISMATCH",)


def test_verify_output_text_missing_and_undecodable(dry_lf, tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import verify_run_evidence

    source = dry_lf.run_dirs[0]

    # encode failed at run time (7B): metadata MISSING, no sidecar recorded or written
    encode_failed = _copy_bundle(source, tmp_path / "encode-failed")
    (encode_failed / "evidence" / _OT).unlink()

    def mark_missing(p: dict) -> None:
        raw = p["outcome"]["raw_evidence"]
        del raw["sidecars"][_OT]
        raw["output_text"] = {
            "schema_version": "paper1-nvidia-output-text-v1",
            "path": "evidence/output-text.jsonl.gz",
            "status": "MISSING",
            "missing_reason": "ENCODE_FAILED",
            "error": "ValueError: nan",
        }

    _rewrite_bundle(encode_failed, mark_missing)
    assert verify_run_evidence(encode_failed).errors == ("OUTPUT_TEXT_MISSING",)

    # no output_text metadata at all (the sidecar itself still verifies by digest)
    no_meta = _copy_bundle(source, tmp_path / "no-meta")
    _rewrite_bundle(no_meta, lambda p: p["outcome"]["raw_evidence"].pop("output_text"))
    assert verify_run_evidence(no_meta).errors == ("OUTPUT_TEXT_MISSING",)

    # metadata says CAPTURED but bundle.json records no sidecar
    unrecorded = _copy_bundle(source, tmp_path / "unrecorded")
    _rewrite_bundle(unrecorded, lambda p: p["outcome"]["raw_evidence"]["sidecars"].pop(_OT))
    rep = verify_run_evidence(unrecorded)
    assert f"SIDECAR_MISSING:{_OT}" in rep.errors
    assert f"UNRECORDED_SIDECAR:{_OT}" in rep.errors

    # unknown metadata schema
    schema = _copy_bundle(source, tmp_path / "schema")
    _rewrite_bundle(
        schema,
        lambda p: p["outcome"]["raw_evidence"]["output_text"].update(schema_version="v0"),
    )
    assert verify_run_evidence(schema).errors == ("OUTPUT_TEXT_METADATA_INVALID:schema_version",)

    # undecodable content whose digests were all patched to match: an error code, never a raise
    for name, payload, meta_from in (
        ("not-gzip", b"plain bytes", None),
        ("not-json", _gz(b"not json\n"), b"not json\n"),
        ("no-final-newline", _gz(b"{}"), b"{}"),
    ):
        bundle = _copy_bundle(source, tmp_path / name)
        _rewrite_ot_sidecar(bundle, payload, meta_from=meta_from)
        rep = verify_run_evidence(bundle)
        assert rep.ok is False, name
        assert rep.errors[-1] == "OUTPUT_TEXT_UNDECODABLE", (name, rep.errors)
        assert not any(e.startswith("SIDECAR_") for e in rep.errors), name


def test_output_text_labels_disambiguate_duplicate_request_ids(tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import (
        _output_texts_by_key,
        build_output_text_record,
        encode_output_text_sidecar,
        verify_run_evidence,
    )

    obs = [_ot_entry(0, "dup"), _ot_entry(1, "dup"), _ot_entry(2, "solo")]
    records = [build_output_text_record(o, f"t{o['request_index']}") for o in obs]
    assert _output_texts_by_key(records) == {"dup#0": "t0", "dup#1": "t1", "solo": "t2"}

    records[1]["finish_reason"] = "changed"
    blob, meta = encode_output_text_sidecar(records)
    outcome = {
        "status": "COMPLETE",
        "completed_count": 0,
        "observations": obs,
        "raw_evidence": {
            "schema_version": "paper1-nvidia-raw-evidence-v1",
            "status": "RAW_CAPTURE_MISSING",
            "output_text": meta,
        },
        "_raw_evidence_blobs": {_OT: blob},
    }
    _commit(_bare_runner(tmp_path), _fake_run(), outcome)
    errors = verify_run_evidence(tmp_path / "raw" / "run-x").errors
    assert "OUTPUT_TEXT_FIELD_MISMATCH:dup#1:finish_reason" in errors
    assert not any(e.startswith("OUTPUT_TEXT_FIELD_MISMATCH:dup#0") for e in errors)


def _bundle_for_run(root: Path, run_id: str) -> Path:
    (path,) = [p.parent for p in root.rglob("bundle.json") if p.parent.name == run_id]
    return path


def _load_isolated(bundle: Path, dest: Path) -> dict:
    """Copy ``bundle`` alone to a fresh directory and load its texts under the audit guard."""
    from paper1.nvidia_raw_evidence import load_output_texts

    moved = dest / "fresh" / "only-bundle"
    shutil.copytree(bundle, moved)
    load_output_texts(moved)  # warm-up outside the guard (lazy imports)
    events: list[tuple[str, tuple]] = []
    if not _AUDIT_STATE["installed"]:
        sys.addaudithook(_audit_hook)
        _AUDIT_STATE["installed"] = True
    _AUDIT_STATE["sink"] = events
    try:
        texts = load_output_texts(moved)
    finally:
        _AUDIT_STATE["sink"] = None
    root = os.path.realpath(moved)
    forbidden = ("socket.", "subprocess.", "urllib.", "http.client.", "os.system")
    touched = []
    for name, args in events:
        assert not name.startswith(forbidden), (name, args)
        if name in {"open", "os.listdir", "os.scandir", "glob.glob", "glob.glob/2"}:
            target = args[0]
            if isinstance(target, int) or target is None:
                continue
            path = os.path.realpath(os.fsdecode(target))
            touched.append(path)
            assert path == root or path.startswith(root + os.sep), (name, path)
    assert any(p.endswith(_OT) for p in touched)
    return texts


def test_load_output_texts_offline(tmp_path: Path) -> None:
    from paper1.nvidia_contract import expand_runs, load_campaign
    from paper1.nvidia_raw_evidence import load_output_texts, verify_run_evidence

    # 7B Step 3: scripted deltas on a COMPLETE run
    dry = run_dryrun_campaign(
        tmp_path / "scripted",
        mean_itl_variants=(12.5,),
        runs=2,
        content_script=lambda _rid: _OT_SCRIPT,
    )
    bundle = dry.run_dirs[0]
    obs = _bundle_outcome(bundle)["observations"]
    texts = _load_isolated(bundle, tmp_path / "iso-scripted")
    expected = {o["request_id"]: "".join(dry.sent_deltas[o["request_id"]]) for o in obs}
    assert texts == expected
    assert all(t == "".join(_OT_SCRIPT) for t in texts.values())
    assert {k: repr(v) for k, v in texts.items()} == {k: repr(v) for k, v in expected.items()}

    # 7B Step 4: stream cut after k deltas (FAILED run; the cut requests are not completed)
    first = expand_runs(load_campaign(Path("configs/nvidia-campaign-v1.toml")))[0].run_id
    cuts = {f"{first}-req-0": 2, f"{first}-req-1": 0}
    try:
        run_dryrun_campaign(
            tmp_path / "cut",
            mean_itl_variants=(12.5,),
            runs=1,
            content_script=lambda _rid: _OT_SCRIPT,
            stream_cut=cuts.get,
        )
    except RuntimeError as exc:
        assert "collect rc=" in str(exc)
    cut_bundle = _bundle_for_run(tmp_path / "cut", first)
    # Both requests are cut, so the run has no completed request and is not conforming, but
    # its text evidence is intact: the loader returns the cut texts (Ruling P15, spec OT3/OT8).
    assert verify_run_evidence(cut_bundle).errors == ("NO_COMPLETED_REQUESTS",)
    cut_texts = _load_isolated(cut_bundle, tmp_path / "iso-cut")
    assert cut_texts == {rid: "".join(_OT_SCRIPT[:k]) for rid, k in cuts.items()}
    assert cut_texts[f"{first}-req-1"] == ""
    assert cut_texts[f"{first}-req-0"] == "tokПривет "

    # every OT5 corruption makes the loader raise, naming the verifier code
    for case, corrupted in _ot_corruptions(bundle, tmp_path / "corrupt").items():
        with pytest.raises(ValueError, match="OUTPUT_TEXT_|SIDECAR_") as info:
            load_output_texts(corrupted)
        assert str(verify_run_evidence(corrupted).errors[0]) in str(info.value), case


def test_load_output_texts_raw_capture_missing_run_loads(tmp_path: Path, monkeypatch) -> None:
    from paper1.nvidia_raw_evidence import load_output_texts, verify_run_evidence

    def make(prod):
        def two_tuple_hook(run_id, client_requests=None):
            events, cfg, *_rest = prod(run_id, client_requests)
            return events, cfg

        return two_tuple_hook

    _force_collector(monkeypatch, make)
    dry = run_dryrun_campaign(tmp_path, mean_itl_variants=(12.5,), runs=1)
    (bundle,) = dry.run_dirs
    report = verify_run_evidence(bundle)
    assert report.ok is False
    assert report.errors[0] == "RAW_CAPTURE_MISSING"
    assert not any(e.startswith("OUTPUT_TEXT_") for e in report.errors)
    obs = _bundle_outcome(bundle)["observations"]
    assert load_output_texts(bundle) == {o["request_id"]: "tok!" for o in obs}


def test_load_output_texts_partial_capture_maps_absent_to_none(tmp_path: Path) -> None:
    from paper1.nvidia_raw_evidence import load_output_texts, verify_run_evidence

    (tmp_path / "rt").mkdir()
    outcome = _ot_dispatch_run(tmp_path / "rt", disconnect_at=1)  # PARTIAL, record 1 ABSENT
    assert outcome["raw_evidence"]["output_text"]["status"] == "PARTIAL_CAPTURE"
    run_id = str(outcome["run_id"])
    _commit(_bare_runner(tmp_path / "c"), _fake_run(run_id=run_id), outcome)
    bundle = tmp_path / "c" / "raw" / run_id
    rid = {o["request_index"]: o["request_id"] for o in outcome["observations"]}
    errors = verify_run_evidence(bundle).errors
    assert f"OUTPUT_TEXT_ABSENT:{rid[1]}" in errors  # never accepted as a conforming run
    assert load_output_texts(bundle) == {rid[0]: "text-0", rid[1]: None}


def test_blocks_text_load_predicate() -> None:
    from paper1.nvidia_raw_evidence import blocks_text_load

    blocking = [
        "OUTPUT_TEXT_MISSING",
        "OUTPUT_TEXT_METADATA_INVALID:schema_version",
        "OUTPUT_TEXT_UNDECODABLE",
        "OUTPUT_TEXT_CONTENT_DIGEST_MISMATCH",
        "OUTPUT_TEXT_RECORD_SET_MISMATCH",
        "OUTPUT_TEXT_RECORD_DIGEST_MISMATCH:r1",
        "OUTPUT_TEXT_FIELD_MISMATCH:r1:finish_reason",
        "OUTPUT_TEXT_DUPLICATE_KEY",
        f"SIDECAR_DIGEST_MISMATCH:{_OT}",
        f"SIDECAR_MISSING:{_OT}",
        f"SIDECAR_UNKNOWN:{_OT}",
        f"UNRECORDED_SIDECAR:{_OT}",
        "BUNDLE_MISSING",
        "BUNDLE_UNREADABLE",
        "ORPHAN_SIDECARS_NO_BUNDLE",
        "RAW_EVIDENCE_SCHEMA_UNSUPPORTED:v0",
    ]
    not_blocking = [
        "OUTPUT_TEXT_ABSENT:r1",
        "NO_COMPLETED_REQUESTS",
        "RAW_CAPTURE_MISSING",
        "INCOMPLETE_REQUEST_EVIDENCE:r1:usage",
        "MISSING_ENGINE_EVENT:r1:QUEUED",
        "REBUILD_MISMATCH",
        "REBUILD_SKIPPED_DIGEST",
        "REBUILD_FAILED:ValueError",
        f"SIDECAR_DIGEST_MISMATCH:{_TRACE}",
        f"SIDECAR_MISSING:{_RECEIPT}",
        f"UNRECORDED_SIDECAR:{_RECEIPT}",
        "SIDECAR_UNKNOWN:../../../outside.txt",
    ]
    assert [c for c in blocking if not blocks_text_load(c)] == []
    assert [c for c in not_blocking if blocks_text_load(c)] == []


def test_output_text_tamper_does_not_skip_admission_rebuild(dry_lf, tmp_path: Path) -> None:
    """Ruling P16: output-text corruption fails verification by its own codes only."""
    from paper1.nvidia_raw_evidence import verify_run_evidence

    source = dry_lf.run_dirs[0]
    assert _bundle_outcome(source)["raw_evidence"]["status"] == "CAPTURED"
    flipped = _copy_bundle(source, tmp_path / "flipped")
    _flip_one_byte(flipped / "evidence" / _OT, offset=20)
    rep = verify_run_evidence(flipped)
    assert rep.errors == (f"SIDECAR_DIGEST_MISMATCH:{_OT}",)
    assert "REBUILD_SKIPPED_DIGEST" not in rep.errors
    assert rep.completed_count == 2
    _assert_rebuild_matches(flipped)  # reconstruct_run_evidence does not raise

    deleted = _copy_bundle(source, tmp_path / "deleted")
    (deleted / "evidence" / _OT).unlink()
    assert verify_run_evidence(deleted).errors == (f"SIDECAR_MISSING:{_OT}",)
    _assert_rebuild_matches(deleted)


def _ot_bare_bundle(root: Path, keyed_texts: list[tuple[int, str, str]]) -> Path:
    """Commit a RAW_CAPTURE_MISSING bundle with one observation and text per (index, id, text)."""
    from paper1.nvidia_raw_evidence import build_output_text_record, encode_output_text_sidecar

    obs = [_ot_entry(i, rid) for i, rid, _t in keyed_texts]
    records = [build_output_text_record(o, t) for o, (_i, _r, t) in zip(obs, keyed_texts)]
    blob, meta = encode_output_text_sidecar(records)
    outcome = {
        "status": "COMPLETE",
        "completed_count": 0,
        "observations": obs,
        "raw_evidence": {
            "schema_version": "paper1-nvidia-raw-evidence-v1",
            "status": "RAW_CAPTURE_MISSING",
            "output_text": meta,
        },
        "_raw_evidence_blobs": {_OT: blob},
    }
    _commit(_bare_runner(root), _fake_run(), outcome)
    return root / "raw" / "run-x"


@pytest.mark.parametrize(
    "keyed_texts",
    [
        pytest.param([(0, "a", "first"), (0, "a", "second")], id="repeated-join-key"),
        pytest.param([(0, "a", "x0"), (1, "a", "x1"), (2, "a#1", "x2")], id="label-collision"),
    ],
)
def test_output_text_duplicate_key_blocks_load(tmp_path: Path, keyed_texts) -> None:
    from paper1.nvidia_raw_evidence import (
        _output_texts_by_key,
        build_output_text_record,
        load_output_texts,
        verify_run_evidence,
    )

    bundle = _ot_bare_bundle(tmp_path, keyed_texts)
    errors = verify_run_evidence(bundle).errors
    assert _ot_codes(errors) == ("OUTPUT_TEXT_DUPLICATE_KEY",)
    with pytest.raises(ValueError, match="OUTPUT_TEXT_DUPLICATE_KEY"):
        load_output_texts(bundle)
    # final guard in the key builder itself: a text is never dropped silently
    records = [build_output_text_record(_ot_entry(i, r), t) for i, r, t in keyed_texts]
    with pytest.raises(ValueError, match="OUTPUT_TEXT_DUPLICATE_KEY"):
        _output_texts_by_key(records)


# --- Release v13: import closure of the release-tracked paper1 modules (Task 9) ---

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _paper1_module_files(dotted: str) -> list[str]:
    """Repo-relative files Python loads for ``dotted`` (its parent packages included)."""
    parts = dotted.split(".")
    if parts[0] != "paper1":
        return []
    files: list[str] = []
    for depth in range(1, len(parts) + 1):
        base = "src/" + "/".join(parts[:depth])
        for candidate in (f"{base}.py", f"{base}/__init__.py"):
            if (_REPO_ROOT / candidate).is_file():
                files.append(candidate)
                break
    return files


def _module_name_of(relpath: str) -> tuple[str, bool]:
    """(dotted module name, is_package) for a ``src/paper1/...`` file."""
    parts = relpath[len("src/") : -len(".py")].split("/")
    if parts[-1] == "__init__":
        return ".".join(parts[:-1]), True
    return ".".join(parts), False


def _imported_paper1_files(relpath: str) -> set[str]:
    import ast

    tree = ast.parse((_REPO_ROOT / relpath).read_text(encoding="utf-8"), filename=relpath)
    module_name, is_package = _module_name_of(relpath)
    package_parts = module_name.split(".") if is_package else module_name.split(".")[:-1]
    found: set[str] = set()
    for node in ast.walk(tree):  # module-level AND function-level imports
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.update(_paper1_module_files(alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                anchor = package_parts[: len(package_parts) - (node.level - 1)]
                base = ".".join([*anchor, *([node.module] if node.module else [])])
            else:
                base = node.module or ""
            if base != "paper1" and not base.startswith("paper1."):
                continue
            found.update(_paper1_module_files(base))
            for alias in node.names:  # ``from paper1 import nvidia_raw_evidence``
                found.update(_paper1_module_files(f"{base}.{alias.name}"))
    return found


def test_release_tracked_modules_import_closure() -> None:
    from paper1.nvidia_release import REQUIRED_RELEASE_SOURCE_FILES

    tracked = set(REQUIRED_RELEASE_SOURCE_FILES)
    assert "src/paper1/nvidia_raw_evidence.py" in tracked
    tracked_modules = sorted(
        f for f in tracked if f.startswith("src/paper1/") and f.endswith(".py")
    )
    assert "src/paper1/nvidia_runtime.py" in tracked_modules
    missing: dict[str, list[str]] = {}
    for relpath in tracked_modules:
        untracked = sorted(_imported_paper1_files(relpath) - tracked)
        if untracked:
            missing[relpath] = untracked
    assert missing == {}, f"release-tracked modules import untracked paper1 files: {missing}"


def test_release_import_closure_helper_resolves_all_import_forms() -> None:
    runtime = _imported_paper1_files("src/paper1/nvidia_runtime.py")
    assert "src/paper1/nvidia_raw_evidence.py" in runtime  # from paper1 import X as _x
    assert "src/paper1/nvidia_evidence.py" in runtime  # from paper1.X import Y
    raw = _imported_paper1_files("src/paper1/nvidia_raw_evidence.py")
    assert "src/paper1/vllm_admission.py" in raw  # function-level import
    assert "src/paper1/nvidia_commands.py" in raw  # function-level ``from paper1 import a, b``
    assert "src/paper1/backends/base.py" in _imported_paper1_files(
        "src/paper1/backends/__init__.py"
    )  # relative import inside a package
    assert "src/paper1/records.py" in _imported_paper1_files("src/paper1/workload.py")


def test_dryrun_runs_store_their_own_trace_segment(dry_lf) -> None:
    """Spec addendum 2026-11-11: run 2 on the shared trace stores only its own segment."""
    from paper1.nvidia_raw_evidence import reconstruct_run_evidence, verify_run_evidence

    full = dry_lf.trace_path.read_bytes()
    segments = []
    for run_dir in dry_lf.run_dirs:
        outcome = _bundle_outcome(run_dir)
        raw = outcome["raw_evidence"]
        assert raw["status"] == "CAPTURED"
        seg = raw["admission_trace_segment"]
        sidecar = (run_dir / "evidence" / _TRACE).read_bytes()
        # the sidecar is exactly the trace bytes from the marked offset (integrity chain)
        assert full[seg["byte_offset"] : seg["byte_offset"] + len(sidecar)] == sidecar
        assert seg["first_event_seq"] == full[: seg["byte_offset"]].count(b"\n")
        assert verify_run_evidence(run_dir).errors == ()
        rebuilt = reconstruct_run_evidence(run_dir)
        assert rebuilt.request_rows == outcome["request_rows"]
        segments.append((seg, len(sidecar)))
    (first, _n0), (second, n1) = segments
    assert second["byte_offset"] > first["byte_offset"]
    assert second["first_event_seq"] > 0
    assert n1 < len(full)  # run 2 no longer copies run 1's events


@pytest.mark.parametrize("mark_fails", [False, True])
def test_execute_run_marks_the_trace_before_the_first_request(
    tmp_path: Path, mark_fails: bool
) -> None:
    """Spec addendum 2026-11-11: the mark precedes dispatch; a failed mark is recorded."""
    from dataclasses import replace

    from paper1.nvidia_contract import expand_runs, load_campaign

    order: list[str] = []
    clock = _OtFakeClock(1000.0)

    def _dispatcher(_run, req_idx: int, _timeout_s: float) -> dict[str, object]:
        order.append(f"dispatch-{req_idx}")
        clock.advance(15.0)
        return {"status": "ok", "completed": True, "await_advance_s": 15.0}

    def _collector(run_id: str):
        order.append("capture")
        raise ValueError("no trace in this test")

    def _mark(run_id: str) -> None:
        order.append("mark")
        if mark_fails:
            raise OSError("trace not readable")

    _collector.mark_run_start = _mark  # type: ignore[attr-defined]
    runtime = _ot_runtime(
        tmp_path,
        "p1-nv-seg-mark",
        request_dispatcher=_dispatcher,
        clock=clock,
        hourly_rate_usd=3.60,
        admission_collector=_collector,
    )
    base_run = expand_runs(load_campaign(Path("configs/nvidia-campaign-v1.toml")))[0]
    run = replace(base_run, attempt_budget=2, completion_target=2)
    runtime.restart_server(run.model_id, run.replicate_seed)
    clock.advance(2.0)
    runtime.run_warmup(run.run_id, {"warmup_mode": "sequential", "reset_e4_phase_zero": False})
    clock.advance(2.0)
    assert runtime.drain_queue(run.run_id)["drained"] is True
    clock.advance(2.0)
    outcome = runtime.execute_run(run, "sequential_s0")

    assert order[0] == "mark"
    assert order.index("mark") < order.index("dispatch-0") < order.index("capture")
    raw = outcome["raw_evidence"]
    assert raw["missing_reason"] == "HOOK_RAISED"
    if mark_fails:
        assert raw["admission_trace_segment_mark_error"] == "OSError: trace not readable"
    else:
        assert "admission_trace_segment_mark_error" not in raw
