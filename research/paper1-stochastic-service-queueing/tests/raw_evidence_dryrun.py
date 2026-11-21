"""Offline dry-run harness for NVIDIA raw-evidence tests (fake local HTTP backend only).

The server, admission-trace writer and CLI sequence are copied from
``tests/test_nvidia_campaign.py::test_t5_remediation_local_http_server_production_except_qualify``
(that file is digest-pinned and must not be edited or imported-from).
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from paper1.nvidia_commands import campaign_main, prepare_candidate_main_manifest
from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_evidence import build_stage_manifest
from paper1.nvidia_qualification import PINNED_BASE_IMAGE_DIGEST
from paper1.vllm_admission import (
    PINNED_VLLM_COMMIT,
    PINNED_VLLM_MANIFEST_SHA256,
    PINNED_VLLM_VERSION,
)

REQUESTS_PER_RUN = 2  # collect() is driven with completion_target_override=2

ABSENT = object()  # sentinel for mean_itl_variants: omit the key from the server metrics


@dataclass(frozen=True)
class DryRun:
    campaign_dir: Path
    run_dirs: tuple[Path, ...]
    trace_path: Path
    sent_metrics: dict[str, dict[str, object]]
    sent_usage: dict[str, dict[str, object]]
    # measurement request id -> content deltas actually streamed (only scripted requests)
    sent_deltas: dict[str, tuple[str, ...]] = field(default_factory=dict)


def canon(x: object) -> str:
    """Spec AC3 canonical JSON."""
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False)


def run_dryrun_campaign(
    tmp_path: Path,
    *,
    mean_itl_variants: Sequence[object],
    runs: int = 2,
    shared_trace: bool = True,
    crlf_trace: bool = False,
    content_script: Callable[[str], Sequence[str] | None] | None = None,
    stream_cut: Callable[[str], int | None] | None = None,
) -> DryRun:
    """Run preflight/qualify/estimate/freeze/collect against a local fake vLLM server.

    Limit (2026-11-21): qualify uses the ``qualify_backend`` hook with a qualifying overhead fixture;
    every other step runs the production path. The fake server speaks vLLM 0.25.0's real stream
    format (final usage chunk with ``choices: []``, real PerRequestTimingMetrics names only).

    The first ``runs`` runs of the v1 campaign expansion are collected.  All runs append to
    one trace file (``shared_trace``) or, if False, to per-run files in ``c_admission_log_dir``.

    For a measurement request (warmup excluded), ``content_script(req_id)`` may return content
    deltas: the server then streams one chunk per delta (the first also has ``"role"``) followed
    by the usual final chunk (finish reason, usage, metrics) with ``"content": ""``.  If
    ``stream_cut(req_id)`` returns ``k`` for a scripted request, only the first ``k`` delta
    chunks are sent and the connection is closed (no final chunk, no ``[DONE]``).  With both
    ``None`` the server output is byte-identical to the unscripted harness.
    """
    if not mean_itl_variants:
        raise ValueError("mean_itl_variants must be non-empty")
    mean_itl_variants = tuple(mean_itl_variants)
    orig_urlopen = urllib.request.urlopen
    try:
        return _run(
            tmp_path,
            mean_itl_variants,
            runs,
            shared_trace,
            crlf_trace,
            content_script,
            stream_cut,
        )
    finally:
        urllib.request.urlopen = orig_urlopen


def _run(
    tmp_path: Path,
    mean_itl_variants: tuple[object, ...],
    runs: int,
    shared_trace: bool,
    crlf_trace: bool,
    content_script: Callable[[str], Sequence[str] | None] | None,
    stream_cut: Callable[[str], int | None] | None,
) -> DryRun:
    selected_runs = expand_runs(load_campaign(Path("configs/nvidia-campaign-v1.toml")))[:runs]
    if len(selected_runs) != runs:
        raise ValueError(f"campaign expansion has fewer than {runs} runs")
    server_counts = {"health": 0, "metrics": 0, "chat": 0}
    run_positions = {r.run_id: i for i, r in enumerate(selected_runs)}
    sent_metrics: dict[str, dict[str, object]] = {}
    sent_usage: dict[str, dict[str, object]] = {}
    sent_deltas: dict[str, tuple[str, ...]] = {}
    captured_chat_prompts: list[str] = []
    count_lock = threading.Lock()
    trace_lock = threading.Lock()
    m01_lock = threading.Lock()
    m01_pair: dict[str, dict[str, object]] = {}
    m01_server_barrier = threading.Barrier(2, timeout=0.5)
    m01_written_evt = threading.Event()

    adm_log_path = tmp_path / "condition-c-admission.jsonl"
    trace_eol = "\r\n" if crlf_trace else "\n"
    per_run_trace_dir = tmp_path / "per-run-admission"
    if not shared_trace:
        per_run_trace_dir.mkdir(parents=True, exist_ok=True)

    def _trace_file_for(req_id: str) -> Path:
        if shared_trace or "-req-" not in req_id or req_id.startswith(("qual-", "state-")):
            return adm_log_path
        return per_run_trace_dir / f"{req_id.rsplit('-req-', 1)[0]}.jsonl"

    clock_domain_id = "host-monotonic:local-vllm"
    per_file_state: dict[Path, dict[str, object]] = {}

    def _state_for(req_id: str) -> dict[str, object]:
        # A per-run trace file is a standalone log: its event_seq/decision ids start at 0.
        f = _trace_file_for(req_id)
        if f == adm_log_path:
            return trace_state
        return per_file_state.setdefault(f, {"seq": 0, "dec": 0, "next_ns": 0, "corrupt": False})

    trace_state: dict[str, object] = {
        "seq": 0,
        "dec": 0,
        "next_ns": 0,
        "corrupt": False,
    }

    def _append_overlapped_pair_events(
        r0: Mapping[str, object],
        r1: Mapping[str, object],
    ) -> None:
        with trace_lock:
            seq = int(trace_state["seq"])  # type: ignore[arg-type]
            dec = int(trace_state["dec"])  # type: ignore[arg-type]
            base_ns = max(
                time.perf_counter_ns() + 1_000_000,
                int(trace_state["next_ns"]),  # type: ignore[arg-type]
            )
            id0, eng0, ext0 = str(r0["req_id"]), str(r0["eng_id"]), str(r0["resp_id"])
            id1, eng1, ext1 = str(r1["req_id"]), str(r1["eng_id"]), str(r1["resp_id"])
            dec_ms0 = float(r0["dec_ms"])  # type: ignore[arg-type]
            dec_ms1 = float(r1["dec_ms"])  # type: ignore[arg-type]
            fin0 = str(r0["fin_reason"])
            fin1 = str(r1["fin_reason"])

            q0 = base_ns
            sch0 = q0 + 10_000_000
            q1 = sch0 + 1_000_000
            sch1 = q1 + 10_000_000
            s0_ns = round((10.0 + dec_ms0) * 1_000_000.0)
            s1_ns = round((10.0 + dec_ms1) * 1_000_000.0)
            cmp0 = max(sch1 + 1_000_000, sch0 + s0_ns)
            cmp1 = max(cmp0 + 1_000_000, sch1 + s1_ns)

            evs = [
                {
                    "request_id": id0,
                    "engine_request_id": eng0,
                    "event_kind": "QUEUED",
                    "decision_id": None,
                    "monotonic_ns": q0,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [],
                    "waiting_ids": [eng0],
                    "preempted_ids": [],
                    "terminal_reason": None,
                    "external_request_id": ext0,
                    "native_queued_ns": q0,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": None,
                    "pre_finish_status": None,
                    "log_stats_enabled": True,
                    "event_seq": seq,
                },
                {
                    "request_id": id0,
                    "engine_request_id": eng0,
                    "event_kind": "FIRST_SCHEDULED",
                    "decision_id": f"dec-{dec + 1:06d}",
                    "monotonic_ns": sch0,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [eng0],
                    "waiting_ids": [],
                    "preempted_ids": [],
                    "terminal_reason": None,
                    "external_request_id": ext0,
                    "native_queued_ns": None,
                    "native_scheduled_ns": sch0,
                    "native_output_envelope_ns": None,
                    "pre_finish_status": None,
                    "log_stats_enabled": True,
                    "event_seq": seq + 1,
                },
                {
                    "request_id": id1,
                    "engine_request_id": eng1,
                    "event_kind": "QUEUED",
                    "decision_id": None,
                    "monotonic_ns": q1,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [eng0],
                    "waiting_ids": [eng1],
                    "preempted_ids": [],
                    "terminal_reason": None,
                    "external_request_id": ext1,
                    "native_queued_ns": q1,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": None,
                    "pre_finish_status": None,
                    "log_stats_enabled": True,
                    "event_seq": seq + 2,
                },
                {
                    "request_id": id1,
                    "engine_request_id": eng1,
                    "event_kind": "FIRST_SCHEDULED",
                    "decision_id": f"dec-{dec + 2:06d}",
                    "monotonic_ns": sch1,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [eng0, eng1],
                    "waiting_ids": [],
                    "preempted_ids": [],
                    "terminal_reason": None,
                    "external_request_id": ext1,
                    "native_queued_ns": None,
                    "native_scheduled_ns": sch1,
                    "native_output_envelope_ns": None,
                    "pre_finish_status": None,
                    "log_stats_enabled": True,
                    "event_seq": seq + 3,
                },
                {
                    "request_id": id0,
                    "engine_request_id": eng0,
                    "event_kind": "COMPLETED",
                    "decision_id": None,
                    "monotonic_ns": cmp0,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [eng1],
                    "waiting_ids": [],
                    "preempted_ids": [],
                    "terminal_reason": fin0,
                    "external_request_id": ext0,
                    "native_queued_ns": None,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": cmp0,
                    "pre_finish_status": "RUNNING",
                    "log_stats_enabled": True,
                    "event_seq": seq + 4,
                },
                {
                    "request_id": id1,
                    "engine_request_id": eng1,
                    "event_kind": "COMPLETED",
                    "decision_id": None,
                    "monotonic_ns": cmp1,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [],
                    "waiting_ids": [],
                    "preempted_ids": [],
                    "terminal_reason": fin1,
                    "external_request_id": ext1,
                    "native_queued_ns": None,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": cmp1,
                    "pre_finish_status": "RUNNING",
                    "log_stats_enabled": True,
                    "event_seq": seq + 5,
                },
            ]
            with adm_log_path.open("a", encoding="utf-8", newline="") as fh:
                for ev in evs:
                    fh.write(json.dumps(ev, sort_keys=True) + trace_eol)
            trace_state["seq"] = seq + 6
            trace_state["dec"] = dec + 2
            trace_state["next_ns"] = cmp1 + 1_000_000

    def _append_single_req_events(
        *,
        req_id: str,
        eng_id: str,
        resp_id: str,
        w_ms: float,
        ttft_ms: float,
        dec_ms: float,
        fin_reason: str,
    ) -> None:
        with trace_lock:
            ts = _state_for(req_id)
            seq = int(ts["seq"])  # type: ignore[arg-type]
            dec = int(ts["dec"])  # type: ignore[arg-type]
            base_ns = max(
                time.perf_counter_ns() + 1_000_000,
                int(ts["next_ns"]),  # type: ignore[arg-type]
            )
            q_ns = base_ns
            sch_ns = q_ns + round(w_ms * 1_000_000.0)
            cmp_ns = sch_ns + round((ttft_ms + dec_ms) * 1_000_000.0)
            if bool(ts.get("corrupt")):
                # Emit COMPLETED without FIRST_SCHEDULED to trigger ADMISSION_TRACE_INVALID
                bad_ev = {
                    "request_id": req_id,
                    "engine_request_id": eng_id,
                    "event_kind": "COMPLETED",
                    "decision_id": None,
                    "monotonic_ns": cmp_ns,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [],
                    "waiting_ids": [],
                    "preempted_ids": [],
                    "terminal_reason": fin_reason,
                    "external_request_id": resp_id,
                    "native_queued_ns": None,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": cmp_ns,
                    "pre_finish_status": "RUNNING",
                    "log_stats_enabled": True,
                    "event_seq": seq,
                }
                with _trace_file_for(req_id).open("a", encoding="utf-8", newline="") as fh:
                    fh.write(json.dumps(bad_ev, sort_keys=True) + trace_eol)
                ts["seq"] = seq + 1
                ts["next_ns"] = cmp_ns + 1_000_000
                return

            evs = [
                {
                    "request_id": req_id,
                    "engine_request_id": eng_id,
                    "event_kind": "QUEUED",
                    "decision_id": None,
                    "monotonic_ns": q_ns,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [],
                    "waiting_ids": [eng_id],
                    "preempted_ids": [],
                    "terminal_reason": None,
                    "external_request_id": resp_id,
                    "native_queued_ns": q_ns,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": None,
                    "pre_finish_status": None,
                    "log_stats_enabled": True,
                    "event_seq": seq,
                },
                {
                    "request_id": req_id,
                    "engine_request_id": eng_id,
                    "event_kind": "FIRST_SCHEDULED",
                    "decision_id": f"dec-{dec + 1:06d}",
                    "monotonic_ns": sch_ns,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [eng_id],
                    "waiting_ids": [],
                    "preempted_ids": [],
                    "terminal_reason": None,
                    "external_request_id": resp_id,
                    "native_queued_ns": None,
                    "native_scheduled_ns": sch_ns,
                    "native_output_envelope_ns": None,
                    "pre_finish_status": None,
                    "log_stats_enabled": True,
                    "event_seq": seq + 1,
                },
                {
                    "request_id": req_id,
                    "engine_request_id": eng_id,
                    "event_kind": "COMPLETED",
                    "decision_id": None,
                    "monotonic_ns": cmp_ns,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [],
                    "waiting_ids": [],
                    "preempted_ids": [],
                    "terminal_reason": fin_reason,
                    "external_request_id": resp_id,
                    "native_queued_ns": None,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": cmp_ns,
                    "pre_finish_status": "RUNNING",
                    "log_stats_enabled": True,
                    "event_seq": seq + 2,
                },
            ]
            with _trace_file_for(req_id).open("a", encoding="utf-8", newline="") as fh:
                for ev in evs:
                    fh.write(json.dumps(ev, sort_keys=True) + trace_eol)
            ts["seq"] = seq + 3
            ts["dec"] = dec + 1
            ts["next_ns"] = cmp_ns + 1_000_000

    cap_metrics_state: dict[str, object] = {
        "active": False,
        "model": "main7b",
        "rate": 0.0,
        "poll_idx": 0,
    }
    warmup_pacing_state: dict[str, float] = {"origin_s": 0.0, "step": 0.0}
    r0_slot = threading.Semaphore(1)

    def _serve_http_request(
        method: str,
        path: str,
        body_bytes: bytes,
        headers: Mapping[str, str] | None = None,
    ) -> tuple[int, bytes]:
        if method == "GET" and path.startswith("/health"):
            with count_lock:
                server_counts["health"] += 1
            return 200, b'{"status":"ok"}\n'
        if method == "GET" and path.startswith("/metrics"):
            running_q = 0
            waiting_q = 0
            with count_lock:
                server_counts["metrics"] += 1
                if bool(cap_metrics_state.get("active")):
                    p_idx = int(cap_metrics_state["poll_idx"])  # type: ignore[arg-type]
                    cap_metrics_state["poll_idx"] = p_idx + 1
                    if p_idx + 1 >= 120:
                        cap_metrics_state["active"] = False
                    c_model = str(cap_metrics_state.get("model", "main7b"))
                    c_rate = float(cap_metrics_state.get("rate", 0.0))  # type: ignore[arg-type]
                    cap_limit = 10.0 if c_model == "main7b" else 20.0
                    drift = max(0.0, c_rate - cap_limit)
                    running_q = 1
                    waiting_q = round(drift * (p_idx + 0.5))
            return (
                200,
                (
                    f"# HELP vllm:num_requests_running Running requests\n"
                    f"vllm:num_requests_running {running_q}\n"
                    f"# HELP vllm:num_requests_waiting Waiting requests\n"
                    f"vllm:num_requests_waiting {waiting_q}\n"
                ).encode(),
            )
        if method == "GET" and path.startswith("/v1/models"):
            return (
                200,
                json.dumps(
                    {
                        "object": "list",
                        "data": [{"id": "main7b"}, {"id": "external3b"}],
                    }
                ).encode("utf-8"),
            )
        if method == "POST" and path.startswith("/v1/chat/completions"):
            req_json = json.loads(body_bytes.decode("utf-8"))
            msgs = req_json.get("messages") or []
            prompt_str = str(msgs[0].get("content", "")) if msgs else ""
            max_toks = int(req_json.get("max_tokens", 16))
            ignore_eos = bool(req_json.get("ignore_eos", False))
            hdrs = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
            req_id = hdrs.get("x-request-id", "")

            if req_id.startswith("warmup-") or "-warmup-" in req_id:
                with count_lock:
                    if req_id.endswith(("-a0000", "-warmup-00000", "-0")):
                        warmup_pacing_state["origin_s"] = time.monotonic()
                        warmup_pacing_state["step"] = 1.0
                    else:
                        if warmup_pacing_state["origin_s"] <= 0.0:
                            warmup_pacing_state["origin_s"] = time.monotonic()
                        warmup_pacing_state["step"] += 1.0
                    target_mono = (
                        warmup_pacing_state["origin_s"] + warmup_pacing_state["step"] * 0.006
                    )
                sleep_dur = target_mono - time.monotonic()
                if sleep_dur > 0.0:
                    time.sleep(sleep_dur)

            with count_lock:
                server_counts["chat"] += 1
                captured_chat_prompts.append(prompt_str)
                seq_num = server_counts["chat"]
                owner_id, _, tail_idx = req_id.rpartition("-req-")
                if "-warmup-" not in req_id and owner_id in run_positions and tail_idx.isdigit():
                    # deterministic ids for measurement requests (golden stability)
                    seq_num = 1_000_000 + run_positions[owner_id] * REQUESTS_PER_RUN + int(tail_idx)
                if req_id.startswith("cap-") and req_id.endswith("-0"):
                    parts = req_id.split("-")
                    if len(parts) >= 4:
                        cap_metrics_state["active"] = True
                        cap_metrics_state["model"] = parts[1]
                        cap_metrics_state["rate"] = float(parts[2])
                        cap_metrics_state["poll_idx"] = 0

            if ignore_eos:
                out_toks = max_toks
                fin_reason = "length"
            else:
                out_toks = min(max(1, max_toks - 1), 16 + (seq_num % 48))
                fin_reason = "stop"

            resp_id = f"chatcmpl-live-{seq_num}"
            eng_id = f"eng-live-{seq_num}"
            w_ms = 10.0
            ttft_ms = 10.0
            dec_ms = 50.0
            _e2e_ms = 80.0

            if req_id.startswith("qual-"):
                b_idx = 0
                for part in req_id.split("-"):
                    if part.startswith("b") and part[1:].isdigit():
                        b_idx = int(part[1:])
                        break
                base_ms = 100.0 + b_idx * 0.1
                cond_lat_ms = base_ms * (1.01 if "-C-b" in req_id else 1.00)
                dec_ms = cond_lat_ms - 30.0
                _e2e_ms = cond_lat_ms
            elif req_id.startswith("dlcal-"):
                tail = req_id.rsplit("-", 1)[-1]
                dl_idx = int(tail) if tail.isdigit() else seq_num
                base_lat = 100.0 if "main7b" in req_id else 50.0
                ttft_ms = 15.0
                dec_ms = base_lat + float(dl_idx % 400)
                _e2e_ms = w_ms + ttft_ms + dec_ms
            elif req_id.startswith("r0-"):
                # Emulate a one-slot engine so the closed-loop C16 R0 measures wall-clock
                # capacity (~10 rps main7b, ~20 rps external3b) like the metrics model below.
                with r0_slot:
                    time.sleep(0.1 if "main7b" in req_id else 0.05)
                w_ms = 5.0
                ttft_ms = 10.0
                if "external3b" in req_id:
                    dec_ms = 47.5
                    _e2e_ms = 62.5
                else:
                    dec_ms = 110.0
                    _e2e_ms = 125.0

            is_qual_pair = req_id.startswith("qual-") and req_id.endswith(("-m0", "-m1"))
            is_state_pair = req_id.startswith("state-req-") and req_id.endswith(("-0", "-1"))
            if is_qual_pair or is_state_pair:
                slot = "m0" if req_id.endswith(("-m0", "-0")) else "m1"
                emit_c = ("-C-b" in req_id) or is_state_pair
                if emit_c:
                    with m01_lock:
                        m01_pair[slot] = {
                            "req_id": req_id,
                            "eng_id": eng_id,
                            "resp_id": resp_id,
                            "dec_ms": dec_ms,
                            "fin_reason": fin_reason,
                        }
                try:
                    m01_server_barrier.wait()
                except threading.BrokenBarrierError:
                    pass
                if emit_c:
                    if slot == "m0":
                        with m01_lock:
                            r0_info = dict(m01_pair["m0"])
                            r1_info = dict(m01_pair["m1"])
                        _append_overlapped_pair_events(r0_info, r1_info)
                        m01_written_evt.set()
                    else:
                        m01_written_evt.wait(timeout=0.5)
                        m01_written_evt.clear()
            elif (
                (req_id.startswith("qual-") and "-C-b" in req_id and "-m" in req_id)
                or req_id.startswith("state-")
                or ("-req-" in req_id and not req_id.startswith("warmup-"))
            ):
                _append_single_req_events(
                    req_id=req_id,
                    eng_id=eng_id,
                    resp_id=resp_id,
                    w_ms=w_ms,
                    ttft_ms=ttft_ms,
                    dec_ms=dec_ms,
                    fin_reason=fin_reason,
                )

            chunk1 = {
                "id": resp_id,
                "object": "chat.completion.chunk",
                "model": req_json.get("model", "main7b"),
                "choices": [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": "tok"},
                        "finish_reason": None,
                    }
                ],
            }
            chunk2 = {
                "id": resp_id,
                "object": "chat.completion.chunk",
                "model": req_json.get("model", "main7b"),
                "choices": [
                    {
                        "index": 0,
                        "delta": {"content": "!"},
                        "finish_reason": fin_reason,
                    }
                ],
            }
            # vLLM 0.25.0 shape (signed metric-names note M3): a separate final usage chunk with
            # choices [] carries usage and PerRequestTimingMetrics under the real names only.
            usage_chunk = {
                "id": resp_id,
                "object": "chat.completion.chunk",
                "model": req_json.get("model", "main7b"),
                "choices": [],
                "usage": {
                    "prompt_tokens": 64,
                    "completion_tokens": out_toks,
                    "total_tokens": 64 + out_toks,
                },
                "metrics": {
                    "queue_time_ms": w_ms,
                    "time_to_first_token_ms": ttft_ms,
                    "generation_time_ms": dec_ms,
                },
            }
            deltas: tuple[str, ...] | None = None
            cut: int | None = None
            if "-warmup-" not in req_id and "-req-" in req_id:
                owner, _, req_suffix = req_id.rpartition("-req-")
                if owner in run_positions and req_suffix.isdigit():
                    meas_idx = run_positions[owner] * REQUESTS_PER_RUN + int(req_suffix)
                    variant = mean_itl_variants[meas_idx % len(mean_itl_variants)]
                    if variant is not ABSENT:
                        usage_chunk["metrics"]["mean_itl_ms"] = variant
                    if content_script is not None:
                        scripted = content_script(req_id)
                        deltas = tuple(scripted) if scripted is not None else None
                    if stream_cut is not None:
                        cut = stream_cut(req_id)
                    if cut is not None and deltas is None:
                        raise ValueError(f"stream_cut for {req_id} needs scripted deltas")
                    if cut is None:  # metrics/usage are only "sent" with the final chunk
                        with count_lock:
                            sent_metrics[req_id] = copy.deepcopy(usage_chunk["metrics"])
                            sent_usage[req_id] = copy.deepcopy(usage_chunk["usage"])
            if deltas is None:
                sse_payload = (
                    f"data: {json.dumps(chunk1)}\n\ndata: {json.dumps(chunk2)}\n\n"
                    f"data: {json.dumps(usage_chunk)}\n\ndata: [DONE]\n\n"
                ).encode()
                return 200, sse_payload
            sent = deltas if cut is None else deltas[:cut]
            with count_lock:
                sent_deltas[req_id] = sent
            frames = []
            for pos, text in enumerate(sent):
                delta = {"role": "assistant", "content": text} if pos == 0 else {"content": text}
                frames.append(
                    {
                        "id": resp_id,
                        "object": "chat.completion.chunk",
                        "model": req_json.get("model", "main7b"),
                        "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
                    }
                )
            if cut is None:
                chunk2["choices"][0]["delta"] = {"content": ""}
                frames.append(chunk2)
                frames.append(usage_chunk)
            body = "".join(f"data: {json.dumps(frame)}\n\n" for frame in frames)
            if cut is None:
                body += "data: [DONE]\n\n"
            return 200, body.encode()
        return 404, b""

    class _LocalVllmHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            code, payload = _serve_http_request("GET", self.path, b"", dict(self.headers))
            self.send_response(code)
            self.end_headers()
            if payload:
                self.wfile.write(payload)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length)
            code, payload = _serve_http_request("POST", self.path, raw_body, dict(self.headers))
            self.send_response(code)
            if code == 200:
                if self.path.startswith("/v1/chat/completions"):
                    self.send_header("Content-Type", "text/event-stream")
                else:
                    self.send_header("Content-Type", "application/json")
            self.end_headers()
            if payload:
                self.wfile.write(payload)

    class _HighBacklogHTTPServer(ThreadingHTTPServer):
        request_queue_size = 128

    httpd: ThreadingHTTPServer | None = None
    port = 18089
    try:
        httpd = _HighBacklogHTTPServer(("127.0.0.1", 0), _LocalVllmHandler)
        port = httpd.server_address[1]
        srv_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        srv_thread.start()
    except OSError:
        httpd = None

    orig_urlopen = urllib.request.urlopen
    target_prefix = f"http://127.0.0.1:{port}"

    class _InProcessHttpResponse(io.BytesIO):
        def __init__(self, status: int, body: bytes) -> None:
            super().__init__(body)
            self.status = status

    def _sandbox_aware_urlopen(req: object, timeout: float | None = None) -> object:
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if httpd is not None:
            try:
                return orig_urlopen(req, timeout=timeout)
            except urllib.error.URLError as exc:
                if not isinstance(getattr(exc, "reason", None), PermissionError):
                    raise
        if not str(url).startswith(target_prefix):
            raise urllib.error.URLError("connection refused")
        path = str(url)[len(target_prefix) :] or "/"
        method = getattr(req, "get_method", lambda: "GET")()
        body = getattr(req, "data", None) or b""
        req_headers = (
            dict(req.header_items()) if hasattr(req, "header_items") else {}  # type: ignore[attr-defined]
        )
        code, payload = _serve_http_request(method, path, body, req_headers)
        if code != 200:
            raise urllib.error.HTTPError(str(url), code, "Not Found", {}, None)  # type: ignore[arg-type]
        return _InProcessHttpResponse(code, payload)

    urllib.request.urlopen = _sandbox_aware_urlopen  # restored by run_dryrun_campaign

    try:
        base_url = f"http://127.0.0.1:{port}/v1"
        campaign_id = "p1-nv-20261019T180000Z-live"
        campaigns_root = tmp_path / "campaigns"
        campaign_dir = campaigns_root / campaign_id
        manifest_dir = campaign_dir / "manifest"
        manifest_dir.mkdir(parents=True, exist_ok=True)

        sample_file = tmp_path / "tracked_live.txt"
        sample_file.write_text("tracked-live-v1\n", encoding="utf-8")
        sample_sha = hashlib.sha256(sample_file.read_bytes()).hexdigest()

        release_path = tmp_path / "release.json"
        release_payload = {
            "schema_version": "paper1-nvidia-release-v1",
            "release_id": "rel-live-v1",
            "image_digest": PINNED_BASE_IMAGE_DIGEST,
            "vllm_version": PINNED_VLLM_VERSION,
            "vllm_commit": PINNED_VLLM_COMMIT,
            "source_manifest_sha256": PINNED_VLLM_MANIFEST_SHA256,
            "patch_sha256": "a" * 64,
            "source_sha256": "b" * 64,
            "config_sha256": "1" * 64,
            "model_revisions": {"main7b": "rev7", "external3b": "rev3"},
            "file_digests": {"tracked_live.txt": sample_sha},
        }
        release_path.write_text(json.dumps(release_payload, indent=2), encoding="utf-8")

        probe_outputs = {
            "uname -s": "Linux",
            "uname -m": "x86_64",
            "python": "3.12.9",
            "vcpu": "24",
            "ram_gb": "128.0",
            "free_disk_gb": "200.0",
            "ports": "22",
            "foreign-gpu-pids": "",
            "model-revisions": json.dumps({"main7b": "rev7", "external3b": "rev3"}),
            "image-digest": PINNED_BASE_IMAGE_DIGEST,
            "vllm-version": PINNED_VLLM_VERSION,
            "torch-version": "2.6.0+cu124",
            "cuda-runtime": "12.4",
            "nvidia-smi": (
                "driver_version=550.54.15\n"
                "gpu_count=1\n"
                "gpu_name=NVIDIA A100-SXM4-80GB\n"
                "gpu_uuid=GPU-1111\n"
                "memory_total_mib=81920\n"
                "mig_mode=Disabled\n"
                "temperature_c=41.0\n"
            ),
            "vllm --help=all": (
                "--served-model-name --dtype --tensor-parallel-size --pipeline-parallel-size "
                "--max-model-len --max-num-seqs --max-num-batched-tokens --gpu-memory-utilization "
                "--kv-cache-dtype --scheduling-policy --no-async-scheduling --enable-chunked-prefill "
                "--no-enable-prefix-caching --generation-config --seed --enable-per-request-metrics"
            ),
            "serving-config": "vllm serve --scheduling-policy fcfs --max-model-len 8192",
            "log-excerpt": "INFO vllm ready",
        }

        runtime_cfg: dict[str, object] = {
            "base_url": base_url,
            "clock_domain_id": clock_domain_id,
            "client_clock_domain_id": clock_domain_id,
            "r0_probe_requests": 8,
            "r0_max_requests": 8,
            "r0_warmup_s": 0.0,
            "poisson_probe_requests": 8,
            "deadline_cal_time_scale": 0.002,
            "allow_compressed_calibration_time": True,
            "outstanding_cap": 1024,
            "run_ids": [r.run_id for r in selected_runs],
            "attempt_budget_override": 2,
            "completion_target_override": 2,
            "skeletons": [
                {
                    "run_id": "E3-rho040-s11",
                    "model_id": "main7b",
                    "stage": "E3",
                    "rho_nominal": 0.40,
                    "unit_arrival_offsets_s": [0.1, 0.2, 0.3, 0.4],
                    "skeleton_sha256": "a" * 64,
                }
            ],
            "workload_bundles": {
                "cap_cal": [
                    {
                        "prompt_id": f"cap-cal-{i}",
                        "prompt_text": f"CAP-CAL MIX1 prompt {i}",
                        "input_tokens": mark[0],
                        "output_tokens_max": mark[1],
                        "generation_mode": "NATURAL_EOS",
                        "split": "TRAIN",
                    }
                    for i, mark in enumerate(((64, 32), (256, 128), (1024, 256), (4096, 512)))
                ],
                **{
                    r.run_id: [
                        {
                            "request_id": f"{r.run_id}-req-0",
                            "prompt_id": "live-prompt-0",
                            "prompt_text": "Live production bound prompt zero",
                            "input_tokens": 64,
                            "output_tokens_max": int(r.output_max_tokens or 16),
                            "generation_mode": r.generation_mode.value,
                        },
                        {
                            "request_id": f"{r.run_id}-req-1",
                            "prompt_id": "live-prompt-1",
                            "prompt_text": "Live production bound prompt one",
                            "input_tokens": 64,
                            "output_tokens_max": int(r.output_max_tokens or 16),
                            "generation_mode": r.generation_mode.value,
                        },
                    ]
                    for r in selected_runs
                },
            },
        }
        runtime_cfg["c_admission_log_path"] = str(adm_log_path)
        if not shared_trace:
            runtime_cfg["c_admission_log_dir"] = str(per_run_trace_dir)
        runtime_cfg["a_source_manifest"] = {"core.py": "a" * 64}
        runtime_cfg["b_source_manifest"] = {"core.py": "b" * 64}
        runtime_cfg["c_source_manifest"] = {"core.py": "b" * 64}
        b_adm_log_path = tmp_path / "b-admission-trace.jsonl"
        b_adm_log_path.write_text("", encoding="utf-8")
        runtime_cfg["b_admission_log_path"] = str(b_adm_log_path)
        (manifest_dir / "runtime-config.json").write_text(
            json.dumps(runtime_cfg, indent=2), encoding="utf-8"
        )

        def _cli(*argv: str) -> int:
            return campaign_main(list(argv))

        import paper1.nvidia_qualification as _nq

        orig_probe = _nq.make_system_probe_runner
        _nq.make_system_probe_runner = lambda **_kwargs: lambda cmd: str(probe_outputs.get(cmd, ""))
        try:
            rc = _cli(
                "preflight", "--release", str(release_path),
                "--campaign", campaign_id, "--root", str(campaigns_root),
            )  # fmt: skip
            if rc != 0:
                raise RuntimeError(f"dry-run preflight rc={rc}")
            pf_json = json.loads((campaign_dir / "preflight.json").read_text(encoding="utf-8"))
            runtime_sha = str(pf_json["evidence_sha256"])

            def _auth(scope: str, name: str, max_seconds: float, max_usd: float) -> Path:
                manifest = build_stage_manifest(
                    campaign_id=campaign_id,
                    stage_scope=scope,
                    source_sha256="b" * 64,
                    config_sha256="1" * 64,
                    runtime_sha256=runtime_sha,
                    max_seconds=max_seconds,
                    max_usd=max_usd,
                )
                path = tmp_path / name
                path.write_text(
                    json.dumps({**manifest, "run_scope": campaign_id}, indent=2),
                    encoding="utf-8",
                )
                return path

            qual_auth = _auth("qualify", "qual-auth-live.json", 1800.0, 10.0)
            # The ONLY non-production step of this dry-run (review 2026-11-21, option 1): qualify's
            # overhead measurements come from a qualifying fixture via the qualify_backend hook. Real
            # vLLM sends no end-to-end time, so qualify measures client timestamps; an in-process fake
            # is too noisy for the signed 5 % A/B/C gates. Production qualify is covered by the T3
            # chain test (separate-process fake server with a real queue), where no hook is allowed.
            from paper1.nvidia_qualification import make_overhead_fixture

            rc = campaign_main(
                ["qualify", "--campaign", campaign_id, "--root", str(campaigns_root),
                 "--authorization", str(qual_auth)],
                runtime_hooks={"qualify_backend": make_overhead_fixture(cb_ratio=1.01, ba_ratio=1.00).backend},
            )  # fmt: skip
            if rc != 0:
                raise RuntimeError(f"dry-run qualify rc={rc}")
            # Production qualify leaves its condition-C and state-probe events on the shared trace
            # before collect; the hooked qualify does not. Send two real state-probe requests so the
            # trace keeps that shape (runs' segments start after earlier events).
            # The fake serves a state pair (-0/-1) as two overlapping requests that meet at a barrier,
            # so the two are sent concurrently, as the production state probe does.
            def _pre_state_request(pre_idx: int) -> None:
                pre_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/v1/chat/completions",
                    data=json.dumps({"model": "main7b", "messages": [{"role": "user", "content": "state"}],
                                     "max_tokens": 16, "stream": True, "ignore_eos": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "X-Request-Id": f"state-req-prequal-{pre_idx}"},
                )
                with urllib.request.urlopen(pre_req, timeout=30) as pre_resp:
                    pre_resp.read()

            pre_threads = [threading.Thread(target=_pre_state_request, args=(i,)) for i in range(2)]
            for th in pre_threads:
                th.start()
            for th in pre_threads:
                th.join(timeout=30)
            est_auth = _auth("estimate", "est-auth-live.json", 3600.0, 15.0)
            rc = _cli(
                "estimate", "--campaign", campaign_id, "--root", str(campaigns_root),
                "--authorization", str(est_auth),
            )  # fmt: skip
            if rc != 0:
                raise RuntimeError(f"dry-run estimate rc={rc}")

            candidate_manifest, _, _ = prepare_candidate_main_manifest(
                campaign_dir,
                campaign_id=campaign_id,
                max_seconds=3600.0,
                max_usd=50.0,
                operator_cost_approved=True,
                persist_schedules=False,
            )
            approvals_in = tmp_path / "approvals-live.json"
            approvals_in.write_text(
                json.dumps(
                    {
                        "operator_cost_approved": True,
                        "researcher_approval": "sig-researcher-live",
                        "supervisor_approval": "sig-supervisor-live",
                        "max_seconds": 3600.0,
                        "max_usd": 50.0,
                        "manifest_sha256": str(candidate_manifest["manifest_sha256"]),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            rc = _cli(
                "freeze", "--campaign", campaign_id, "--approvals", str(approvals_in),
                "--root", str(campaigns_root),
            )  # fmt: skip
            if rc != 0:
                raise RuntimeError(f"dry-run freeze rc={rc}")
            main_manifest_path = campaign_dir / "main.json"
            rc = _cli(
                "collect", "--campaign", campaign_id, "--manifest", str(main_manifest_path),
                "--root", str(campaigns_root),
            )  # fmt: skip
            if rc != 0:
                raise RuntimeError(f"dry-run collect rc={rc}")
        finally:
            _nq.make_system_probe_runner = orig_probe

        run_dirs: list[Path] = []
        for r in selected_runs:
            d = campaign_dir / "raw" / r.run_id
            if not (d / "observations.json").is_file():
                d = campaign_dir / "sealed-final" / r.run_id
            run_dirs.append(d)
        return DryRun(
            campaign_dir=campaign_dir,
            run_dirs=tuple(run_dirs),
            trace_path=adm_log_path,
            sent_metrics=sent_metrics,
            sent_usage=sent_usage,
            sent_deltas=sent_deltas,
        )
    finally:
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()
