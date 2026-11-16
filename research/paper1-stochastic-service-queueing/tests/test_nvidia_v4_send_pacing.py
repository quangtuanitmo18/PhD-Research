"""Open-loop send pacing of campaign v4 (generator latency fix, signed 2026-11-16).

A request is handed to its worker a lead before its scheduled time; the worker prepares it and
waits at the send gate, which the backend passes as its last statement before the transport.
Also here: the ledger is parsed once per version (it was parsed for every request), ``collect``
verifies each v4 bundle right after its run, and an inconclusive sampler pair does not block.
"""

from __future__ import annotations

import asyncio
import io
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from analysis.preregistered import measurement_report_v4 as report_mod
from analysis.preregistered.measurement_checks_v4 import quantile_higher
from paper1 import nvidia_commands as cmds
from paper1 import nvidia_raw_evidence as raw_evidence
from paper1 import nvidia_runtime as runtime_mod
from paper1.backends import openai_stream
from paper1.backends.base import SEND_GATE, SendGate, sent_ns, stamp_send
from paper1.nvidia_runtime import SendAbortedError, wait_until_send_time
from paper1.records import GenerationMode, RequestStatus
from paper1.workload import RequestSpec
from tests.v4_pilot_collect_fixtures import (
    PILOT,
    FakeEngine,
    SamplerLog,
    collect_hooks,
    seat_and_freeze,
)


def test_wait_reaches_the_time_and_not_much_more() -> None:
    target = time.monotonic() + 0.06
    wait_until_send_time(time.monotonic, target, threading.Event())
    late = time.monotonic() - target
    assert 0.0 <= late < 0.005  # typically microseconds; the bound only catches a 10 ms step
    before = time.monotonic()
    wait_until_send_time(time.monotonic, before - 1.0, threading.Event())  # already past: no wait
    assert time.monotonic() - before < 0.005


def test_wait_stops_with_an_error_when_the_run_is_aborted() -> None:
    aborted = threading.Event()
    aborted.set()
    with pytest.raises(SendAbortedError):
        wait_until_send_time(time.monotonic, time.monotonic() + 5.0, aborted)


def test_gate_stamps_after_its_wait_and_only_inside_its_context() -> None:
    assert stamp_send() is None and sent_ns(7) == 7  # no gate: nothing changes for the caller
    order: list[str] = []
    gate = SendGate(lambda: order.append("waited"))
    token = SEND_GATE.set(gate)
    try:
        before = time.perf_counter_ns()
        stamp = stamp_send()
        assert order == ["waited"] and stamp == gate.stamp_ns and stamp >= before
        assert sent_ns(7) == stamp
    finally:
        SEND_GATE.reset(token)
    assert sent_ns(7) == 7


def _sse_response() -> io.BytesIO:
    chunks = [
        {"id": "chatcmpl-abc123", "choices": [{"index": 0, "delta": {"content": "hi"}, "finish_reason": None}]},
        {"id": "chatcmpl-abc123", "choices": [{"index": 0, "delta": {"content": ""}, "finish_reason": "stop"}],
         "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4}},
    ]
    return io.BytesIO("".join(f"data: {json.dumps(c)}\n\n" for c in chunks).encode() + b"data: [DONE]\n\n")


def _spec() -> RequestSpec:
    return RequestSpec(request_id="r-1", prompt="p", expected_input_tokens=3, output_tokens_max=4,
                       generation_mode=GenerationMode.NATURAL_EOS, temperature=0.0, deadline_ms=1000.0)


def test_production_backend_passes_the_gate_right_before_the_transport(monkeypatch) -> None:
    events: list[tuple[str, int]] = []

    def fake_open(_req, _timeout):
        events.append(("open", time.perf_counter_ns()))
        return _sse_response()

    monkeypatch.setattr(openai_stream, "_open_urllib_sse_stream", fake_open)
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://127.0.0.1:9/v1", model="main7b", api_key_env=None, use_http_sse=True, vllm_mode=True,
        send_request_id_header=True,
    )
    assert backend.honours_send_gate is True

    def wait() -> None:
        time.sleep(0.02)
        events.append(("gate", time.perf_counter_ns()))

    gate = SendGate(wait)
    token = SEND_GATE.set(gate)
    try:
        entered = time.perf_counter_ns()
        result = asyncio.run(backend.generate(_spec()))
    finally:
        SEND_GATE.reset(token)
    assert result.request_status is RequestStatus.COMPLETED
    assert [name for name, _t in events] == ["gate", "open"]
    # the stamp is taken after the wait and before the transport call, not at entry
    assert result.client_send_ns == gate.stamp_ns
    assert events[0][1] <= result.client_send_ns <= events[1][1]
    assert result.client_send_ns - entered >= 20_000_000
    # without a gate the stamp is the entry stamp, as before
    events.clear()
    entered = time.perf_counter_ns()
    plain = asyncio.run(backend.generate(_spec()))
    assert entered <= plain.client_send_ns <= events[0][1]


def test_a_failed_send_keeps_the_gate_stamp(monkeypatch) -> None:
    def refuse(_req, _timeout):
        raise TimeoutError("no server")

    monkeypatch.setattr(openai_stream, "_open_urllib_sse_stream", refuse)
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://127.0.0.1:9/v1", model="m", api_key_env=None, use_http_sse=True
    )
    gate = SendGate()
    token = SEND_GATE.set(gate)
    try:
        result = asyncio.run(backend.generate(_spec()))
    finally:
        SEND_GATE.reset(token)
    assert result.request_status is not RequestStatus.COMPLETED
    assert result.client_send_ns == gate.stamp_ns


def test_the_ledger_is_parsed_once_per_version(tmp_path: Path, monkeypatch) -> None:
    watchdog_cls = next(c for c in vars(runtime_mod).values()
                        if isinstance(c, type) and hasattr(c, "_read_ledger_once_per_version"))
    ledger = tmp_path / "campaign-ledger.json"
    ledger.write_text(json.dumps({"state": "COLLECTING", "runs": {}}), encoding="utf-8")
    holder = SimpleNamespace(ledger_path=ledger)
    parses = {"n": 0}
    real_loads = json.loads

    def counting_loads(text, *a, **k):
        parses["n"] += 1
        return real_loads(text, *a, **k)

    monkeypatch.setattr(runtime_mod.json, "loads", counting_loads)
    first = watchdog_cls._read_ledger_once_per_version(holder)
    for _ in range(50):
        assert watchdog_cls._read_ledger_once_per_version(holder) is first
    assert parses["n"] == 1 and first == {"state": "COLLECTING", "runs": {}}
    tmp = tmp_path / "ledger.tmp"  # replaced as the runner does it: a new file under the old name
    tmp.write_text(json.dumps({"state": "PARTIAL", "runs": {"r": {}}}), encoding="utf-8")
    tmp.replace(ledger)
    assert watchdog_cls._read_ledger_once_per_version(holder) == {"state": "PARTIAL", "runs": {"r": {}}}
    assert parses["n"] == 2


def _collect_three_runs(tmp_path: Path, attempts: int = 4):
    seeded, campaign_dir, _toml, runs, hooks, trace_path = seat_and_freeze(tmp_path, attempts=attempts)
    chosen = [r.run_id for r in runs if r.rho_nominal is not None][:3]
    config_path = campaign_dir / "manifest" / "runtime-config.json"
    config = json.loads(config_path.read_text("utf-8"))
    config["run_ids"] = chosen
    config_path.write_text(json.dumps(config), encoding="utf-8")
    engine, sampler = FakeEngine(trace_path), SamplerLog()
    all_hooks = collect_hooks(seeded, campaign_dir, runs, hooks, engine, sampler)
    argv = ["collect", "--campaign", PILOT, "--root", str(seeded.root), "--manifest", str(campaign_dir / "main.json")]
    return campaign_dir, chosen, engine, lambda: cmds.campaign_main(argv, runtime_hooks=all_hooks)


def test_collect_stops_at_the_first_v4_bundle_that_does_not_verify(tmp_path: Path, monkeypatch) -> None:
    campaign_dir, chosen, engine, collect = _collect_three_runs(tmp_path)
    real_verify = raw_evidence.verify_run_evidence
    verified: list[str] = []

    def verify(bundle_dir: Path):
        verified.append(Path(bundle_dir).name)
        report = real_verify(bundle_dir)
        assert report.ok, report.errors  # the bundles of the rehearsal are valid
        if len(verified) == 2:  # the second run's bundle is declared broken
            return raw_evidence.EvidenceReport(ok=False, errors=("MEASUREMENT_ORIGIN_MISSING",), completed_count=0)
        return report

    monkeypatch.setattr(raw_evidence, "verify_run_evidence", verify)
    assert collect() == 2
    ledger = json.loads((campaign_dir / "manifest" / "campaign-ledger.json").read_text("utf-8"))["runs"]
    statuses = [(ledger[v]["status"], ledger[v].get("reason")) for v in verified]
    assert statuses == [("COMPLETE", "OK"), ("FAILED", "RAW_EVIDENCE_INVALID:MEASUREMENT_ORIGIN_MISSING")]
    assert len(verified) == 2  # the third run was not started
    not_run = [r for r in chosen if r not in verified]
    assert len(not_run) == 1 and ledger[not_run[0]]["status"] == "PLANNED_NOT_STARTED"
    sent_runs = {r["request_id"].rsplit("-measurement-", 1)[0] for r in engine.requests}
    assert sent_runs == set(verified)


def test_open_loop_runs_are_paced_by_the_gate_and_sent_on_time(tmp_path: Path) -> None:
    """Acceptance of the fix on this machine with the fake engine. Timing test: the limits are
    the signed ones (p99 below 2 ms, minimum below 0.5 ms per run), on 110 requests per run so
    that the p99 (the 109th smallest lag) is not the maximum: one isolated late send in a run,
    which this machine shows in about one run of three (decision record section 9), does not
    decide the test, exactly as it does not decide M4."""
    campaign_dir, chosen, _engine, collect = _collect_three_runs(tmp_path, attempts=110)
    assert collect() == 0
    for run_id in chosen:
        outcome = json.loads((campaign_dir / "raw" / run_id / "bundle.json").read_text("utf-8"))["outcome"]
        pacing = outcome["send_pacing"]
        assert pacing["mode"] == "LEAD_GATE" and pacing["lead_s"] == 0.25
        # every request was prepared before its send time, with slack to spare
        assert pacing["late_at_gate"] == 0 and 0.0 < pacing["min_gate_slack_s"] <= 0.25
        origin = outcome["measurement_origin_ns"]
        lags = sorted((o["client_send_ns"] - origin) / 1e6 - 1000.0 * o["scheduled_offset_s"]
                      for o in outcome["observations"])
        assert lags[0] >= 0.0, run_id  # never before the scheduled time
        assert lags[0] < 0.5, (run_id, lags[0])
        assert lags[len(lags) // 2] < 0.5, (run_id, lags[len(lags) // 2])
        assert quantile_higher(lags, 0.99) < 2.0, (run_id, lags[-5:])
        assert quantile_higher(lags, 0.99) == lags[108] and len(lags) == 110


def test_an_inconclusive_sampler_pair_is_reported_and_does_not_block(tmp_path: Path, monkeypatch) -> None:
    from tests.v4_pilot_collect_fixtures import run_pilot_rehearsal

    rehearsal = run_pilot_rehearsal(tmp_path, attempts=4)
    assert rehearsal.collect_rc == 0
    real = report_mod.mc.sampler_pair

    def as_status(status: str):
        def fake(*args, **kwargs):
            return {**real(*args, **kwargs), "status": status}

        return fake

    monkeypatch.setattr(report_mod.mc, "sampler_pair", as_status("INCONCLUSIVE"))
    report = report_mod.build_report(rehearsal.campaign_dir, rehearsal.asset_root)
    pair = next(c for c in report["campaign_checks"] if c["check"] == "SAMPLER_PAIR")
    assert pair["outcome"] == "FAIL" and pair["blocking"] is False
    assert pair["details"]["status"] == "INCONCLUSIVE" and "the sampler stays on; not blocking" in pair["reason"]
    assert "campaign:SAMPLER_PAIR" not in report["summary"]["blocking_failures"]
    monkeypatch.setattr(report_mod.mc, "sampler_pair", as_status("FAIL"))
    failed = report_mod.build_report(rehearsal.campaign_dir, rehearsal.asset_root)
    pair = next(c for c in failed["campaign_checks"] if c["check"] == "SAMPLER_PAIR")
    assert pair["outcome"] == "FAIL" and pair["blocking"] is True
    assert "campaign:SAMPLER_PAIR" in failed["summary"]["blocking_failures"]


def test_requests_that_reach_the_gate_late_are_counted_and_still_sent(tmp_path: Path, monkeypatch) -> None:
    # No lead: every request is handed over at its send time, so it reaches its gate late.
    monkeypatch.setattr(runtime_mod, "SEND_LEAD_S", 0.0)
    campaign_dir, chosen, engine, collect = _collect_three_runs(tmp_path, attempts=6)
    assert collect() == 0
    for run_id in chosen:
        outcome = json.loads((campaign_dir / "raw" / run_id / "bundle.json").read_text("utf-8"))["outcome"]
        pacing = outcome["send_pacing"]
        assert pacing["late_at_gate"] == 6 and pacing["min_gate_slack_s"] <= 0.0
        assert outcome["completed_count"] == 6  # late, not dropped
        origin = outcome["measurement_origin_ns"]
        assert all(o["client_send_ns"] - origin > o["scheduled_offset_s"] * 1e9 for o in outcome["observations"])
    assert len(engine.requests) == 18


def test_values_from_the_cached_ledger_equal_a_fresh_parse_throughout_a_collect(tmp_path: Path, monkeypatch) -> None:
    watchdog_cls = next(c for c in vars(runtime_mod).values()
                        if isinstance(c, type) and hasattr(c, "_read_ledger_once_per_version"))
    real_cached = watchdog_cls._read_ledger_once_per_version
    real_load = watchdog_cls._load_persisted_elapsed_seconds
    seen = {"reads": 0, "versions": set(), "loads": 0}

    def checked_read(self):
        ledger = real_cached(self)
        fresh = json.loads(self.ledger_path.read_text(encoding="utf-8"))
        assert ledger == fresh  # the cache never serves an older ledger
        seen["reads"] += 1
        seen["versions"].add(json.dumps(fresh.get("runs"), sort_keys=True))
        return ledger

    def checked_load(self, *, recover_uncheckpointed: bool = False):
        cached_value = real_load(self, recover_uncheckpointed=recover_uncheckpointed)
        self._ledger_cache = None  # force the parse the old code did on every call
        assert real_load(self, recover_uncheckpointed=recover_uncheckpointed) == cached_value
        seen["loads"] += 1
        return cached_value

    monkeypatch.setattr(watchdog_cls, "_read_ledger_once_per_version", checked_read)
    monkeypatch.setattr(watchdog_cls, "_load_persisted_elapsed_seconds", checked_load)
    _campaign_dir, _chosen, _engine, collect = _collect_three_runs(tmp_path)
    assert collect() == 0
    assert seen["loads"] > 20 and seen["reads"] > 20  # every request persists twice
    assert len(seen["versions"]) >= 3  # the ledger changed at the run boundaries in between
