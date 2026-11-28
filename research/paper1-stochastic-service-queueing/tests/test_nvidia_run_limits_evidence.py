"""Run-limits D1/D2: generation parameters sent (no prompt text) and gate/persist timings, as evidence.

Diagnostic only. Nothing reads these files back in a verifier, export or analysis step, so evidence
written before they existed loads, verifies and reports unchanged.
"""

from __future__ import annotations

import asyncio
import io
import json
from pathlib import Path

from paper1 import nvidia_runtime as runtime_mod
from paper1.backends import openai_stream
from paper1.generation_evidence import (
    GENERATION_PARAM_FIELDS,
    GENERATION_PARAMS_SCHEMA,
    GenerationParamsRecorder,
    wire_generation_params,
)
from paper1.records import GenerationMode
from paper1.workload import RequestSpec
from tests.test_nvidia_v4_send_pacing import _collect_three_runs

SECRET_PROMPT = "SECRET-PROMPT-TEXT-0xBEEF"


def _payload(mode: str = "NATURAL_EOS", max_tokens: int = 64, prompt: str = SECRET_PROMPT) -> dict:
    extra = {"ignore_eos": False} if mode == "NATURAL_EOS" else {"ignore_eos": True, "min_tokens": max_tokens}
    return {
        "model": "m",
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.0,
        "n": 1,
        "stream": True,
        "stream_options": {"include_usage": True},
        "seed": 7,
        "extra_body": extra,
        "extra_headers": {"X-Request-Id": "r"},
    }


def test_wire_params_merge_extra_body_and_drop_messages_and_headers() -> None:
    got = wire_generation_params(_payload("FIXED_LENGTH"))
    assert "messages" not in got and "extra_headers" not in got and "extra_body" not in got
    assert got["ignore_eos"] is True and got["min_tokens"] == 64 and got["max_tokens"] == 64
    assert SECRET_PROMPT not in json.dumps(got)


def test_identical_bodies_have_no_deviations() -> None:
    rec = GenerationParamsRecorder()
    for _ in range(5):
        rec.record(_payload(), "NATURAL_EOS")
    s = rec.summary()
    assert s["schema_version"] == GENERATION_PARAMS_SCHEMA and s["status"] == "CAPTURED"
    assert s["request_count"] == 5
    assert all(v == 0 for v in s["deviation_counts"].values())
    assert set(GENERATION_PARAM_FIELDS) <= set(s["deviation_counts"])
    first = s["first_request_params"]
    assert "min_tokens" not in first and first["ignore_eos"] is False
    assert s["field_present_counts"]["min_tokens"] == 0 and s["field_present_counts"]["ignore_eos"] == 5


def test_one_deviating_body_is_counted_for_its_field_only() -> None:
    rec = GenerationParamsRecorder()
    for i in range(4):
        rec.record(_payload(max_tokens=128 if i == 2 else 64), "NATURAL_EOS")
    s = rec.summary()
    assert s["deviation_counts"]["max_tokens"] == 1
    assert sum(s["deviation_counts"].values()) == 1
    assert s["by_mode"]["NATURAL_EOS"]["deviation_counts"]["max_tokens"] == 1


def test_a_field_that_appears_in_a_later_request_is_a_deviation() -> None:
    rec = GenerationParamsRecorder()
    rec.record(_payload(), "NATURAL_EOS")
    leaked = _payload()
    leaked["extra_body"]["min_tokens"] = 5
    rec.record(leaked, "NATURAL_EOS")
    s = rec.summary()
    assert s["deviation_counts"]["min_tokens"] == 1 and s["field_present_counts"]["min_tokens"] == 1


def test_both_modes_are_counted_separately() -> None:
    rec = GenerationParamsRecorder()
    for _ in range(3):
        rec.record(_payload("NATURAL_EOS"), "NATURAL_EOS")
    for _ in range(2):
        rec.record(_payload("FIXED_LENGTH"), "FIXED_LENGTH")
    s = rec.summary()
    nat, fix = s["by_mode"]["NATURAL_EOS"], s["by_mode"]["FIXED_LENGTH"]
    assert nat["request_count"] == 3 and fix["request_count"] == 2
    assert all(v == 0 for v in nat["deviation_counts"].values())
    assert all(v == 0 for v in fix["deviation_counts"].values())
    assert "min_tokens" not in nat["first_request_params"] and nat["first_request_params"]["ignore_eos"] is False
    assert fix["first_request_params"]["min_tokens"] == 64 and fix["first_request_params"]["ignore_eos"] is True
    # against the first request of the run, the other mode's fields differ
    assert s["deviation_counts"]["ignore_eos"] == 2 and s["deviation_counts"]["min_tokens"] == 2
    rec.reset()
    assert rec.summary()["status"] == "NO_REQUESTS"


def test_summary_stores_no_prompt_text() -> None:
    rec = GenerationParamsRecorder()
    rec.record(_payload(), "NATURAL_EOS")
    rec.record(_payload(prompt=SECRET_PROMPT + "-2"), "NATURAL_EOS")
    text = json.dumps(rec.summary())
    assert "SECRET-PROMPT" not in text and "messages" not in text
    assert rec.summary()["prompt_text_stored"] is False


def _spec(mode: GenerationMode, n: int = 16) -> RequestSpec:
    return RequestSpec(request_id="r-1", prompt=SECRET_PROMPT, expected_input_tokens=3, output_tokens_max=n,
                       generation_mode=mode, temperature=0.0, deadline_ms=1000.0)


def test_production_backend_records_what_it_sends_without_changing_it(monkeypatch) -> None:
    sent: list[dict] = []

    def fake_open(req, _timeout):
        sent.append(json.loads(req.data))
        chunks = [
            {"id": "c", "choices": [{"index": 0, "delta": {"content": "hi"}, "finish_reason": None}]},
            {"id": "c", "choices": [{"index": 0, "delta": {"content": ""}, "finish_reason": "stop"}],
             "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4}},
        ]
        return io.BytesIO("".join(f"data: {json.dumps(c)}\n\n" for c in chunks).encode() + b"data: [DONE]\n\n")

    monkeypatch.setattr(openai_stream, "_open_urllib_sse_stream", fake_open)
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://127.0.0.1:9/v1", model="m", api_key_env=None, use_http_sse=True, vllm_mode=True,
        top_p=1.0, seed=3,
    )
    for mode in (GenerationMode.NATURAL_EOS, GenerationMode.NATURAL_EOS, GenerationMode.FIXED_LENGTH):
        asyncio.run(backend.generate(_spec(mode)))
    s = backend.generation_params_recorder.summary()
    nat = s["by_mode"]["NATURAL_EOS"]
    assert nat["request_count"] == 2 and "min_tokens" not in nat["first_request_params"]
    assert nat["first_request_params"]["ignore_eos"] is False
    assert s["by_mode"]["FIXED_LENGTH"]["first_request_params"]["min_tokens"] == 16
    # the recorded dict is exactly the wire body minus messages
    wire = dict(sent[0])
    wire.pop("messages")
    assert nat["first_request_params"] == wire
    assert sent[0]["messages"] == [{"role": "user", "content": SECRET_PROMPT}]
    assert SECRET_PROMPT not in json.dumps(s)


def test_a_failing_recorder_does_not_stop_the_send(monkeypatch) -> None:
    def fake_open(_req, _timeout):
        return io.BytesIO(b"data: [DONE]\n\n")

    monkeypatch.setattr(openai_stream, "_open_urllib_sse_stream", fake_open)
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://127.0.0.1:9/v1", model="m", api_key_env=None, use_http_sse=True
    )

    class Boom:
        def record(self, *_a):
            raise RuntimeError("evidence broke")

    backend.generation_params_recorder = Boom()
    stream = asyncio.run(backend._create_stream(_spec(GenerationMode.NATURAL_EOS)))
    assert stream is not None


def test_watchdog_persist_is_timed_and_drained(tmp_path: Path) -> None:
    wd_cls = next(c for c in vars(runtime_mod).values() if isinstance(c, type) and hasattr(c, "drain_persist_timings"))
    class _Wd(wd_cls):  # type: ignore[misc, valid-type]
        usage_path = property(lambda self: self._usage)

    holder = object.__new__(_Wd)  # no __init__: persist timing must not break such a watchdog
    holder._lock = __import__("threading").RLock()
    holder._usage = tmp_path / "budget-usage.json"
    holder.cumulative_elapsed_seconds = 0.0
    holder._load_persisted_elapsed_seconds = lambda **_k: 0.0
    holder.snapshot = lambda: {"a": 1}
    assert holder.persist() == {"a": 1}
    assert holder.drain_persist_timings() == ([], 0)  # nothing recorded without __init__, no error
    holder._persist_timings = []
    holder._persist_timings_dropped = 0
    holder.persist()
    holder.persist()
    calls, dropped = holder.drain_persist_timings()
    assert len(calls) == 2 and dropped == 0
    assert all(d >= 0 and start > 0 for start, d in calls)
    assert holder.drain_persist_timings() == ([], 0)


def test_a_run_writes_generation_params_and_gate_and_persist_timings(tmp_path: Path) -> None:
    campaign_dir, chosen, _engine, collect = _collect_three_runs(tmp_path, attempts=6)
    assert collect() == 0
    for run_id in chosen:
        raw = campaign_dir / "raw" / run_id
        gen = json.loads((raw / "generation-params.json").read_text("utf-8"))
        assert gen["run_id"] == run_id and gen["diagnostic_only"] is True
        assert gen["status"] == "NOT_CAPTURED"  # the rehearsal engine is not the production backend
        assert gen["prompt_text_stored"] is False
        timing = json.loads((raw / "run-timings.json").read_text("utf-8"))
        assert timing["schema_version"] == runtime_mod.RUN_TIMINGS_SCHEMA and timing["run_id"] == run_id
        gate = timing["gate"]
        assert gate["enabled"] is True and gate["request_count"] == 6
        for row in gate["requests"]:
            assert row["handover_to_gate_ns"] == row["gate_arrival_ns"] - row["handover_ns"] > 0
            assert row["gate_wait_ns"] >= 0
            # handed over a lead (0.25 s) ahead: it reaches its gate well before its send time
            assert row["slack_s"] > 0.0
            assert row["handover_to_gate_ns"] < 0.25e9
        assert gate["max_handover_to_gate_ns"] == max(r["handover_to_gate_ns"] for r in gate["requests"])
        persist = timing["persist"]
        assert persist["call_count"] == persist["recorded_count"] >= 1 and persist["dropped_count"] == 0
        assert persist["total_ns"] == sum(d for _s, d in persist["calls"])
        assert persist["max_ns"] == max(d for _s, d in persist["calls"])
        # D4 (note 2026-11-28 §7): run-timings v2 keeps the v1 keys and adds the writer's evidence
        assert timing["schema_version"] == "paper1-nvidia-run-timings-v2"
        assert set(persist["by_kind"]) == {"writer", "now", "now_in_caller"}
        for row in persist["by_kind"].values():
            assert set(row) == {"count", "total_ns", "max_ns"}
            assert row["count"] >= 0 and row["total_ns"] >= 0
        assert persist["by_kind"]["now"]["count"] >= 1  # the stage boundary is a synchronous write
        assert persist["record_age_max_ms"] >= 0.0
        assert persist["writes_coalesced"] >= 0
        assert persist["writer_errors"] == 0
        assert persist["writer_error_first"] is None and persist["writer_error_last"] is None
        assert persist["writer_dead"] == 0
        # the observation rows are untouched by the new evidence
        outcome = json.loads((raw / "bundle.json").read_text("utf-8"))["outcome"]
        assert all("handover_to_gate_ns" not in o and "gate_wait_ns" not in o for o in outcome["observations"])


def test_a_run_with_a_recording_backend_writes_the_d1_block(tmp_path: Path, monkeypatch) -> None:
    from tests.v4_pilot_collect_fixtures import FakeEngine

    real_generate = FakeEngine.generate
    rec = GenerationParamsRecorder()

    async def generate(self, spec):
        rec.record(
            {"model": "m", "messages": [{"role": "user", "content": SECRET_PROMPT}],
             "max_tokens": spec.output_tokens_max, "temperature": 0.0, "n": 1, "stream": True,
             "stream_options": {"include_usage": True},
             "extra_body": {"ignore_eos": False}},
            spec.generation_mode.value,
        )
        return await real_generate(self, spec)

    monkeypatch.setattr(FakeEngine, "generate", generate)
    monkeypatch.setattr(FakeEngine, "generation_params_recorder", rec, raising=False)
    campaign_dir, chosen, _engine, collect = _collect_three_runs(tmp_path, attempts=5)
    assert collect() == 0
    for run_id in chosen:  # reset at each run start: each file counts that run's requests only
        gen = json.loads((campaign_dir / "raw" / run_id / "generation-params.json").read_text("utf-8"))
        assert gen["status"] == "CAPTURED" and gen["request_count"] == 5
        assert "min_tokens" not in gen["first_request_params"] and gen["first_request_params"]["ignore_eos"] is False
        assert "messages" not in json.dumps(gen) and "SECRET" not in json.dumps(gen)


def test_evidence_without_the_new_files_still_reports(tmp_path: Path) -> None:
    """Rental-1 style evidence has neither file: removing them from a fresh collect changes nothing
    the verifier or the report reads."""
    from analysis.preregistered import measurement_report_v4 as report_mod
    from paper1 import nvidia_raw_evidence as raw_evidence
    from tests.v4_pilot_collect_fixtures import run_pilot_rehearsal

    rehearsal = run_pilot_rehearsal(tmp_path, attempts=4)
    assert rehearsal.collect_rc == 0
    with_files = report_mod.build_report(rehearsal.campaign_dir, rehearsal.asset_root)
    for run_dir in (rehearsal.campaign_dir / "raw").iterdir():
        for name in ("generation-params.json", "run-timings.json"):
            assert (run_dir / name).exists()
            (run_dir / name).unlink()
        assert raw_evidence.verify_run_evidence(run_dir).ok
    without = report_mod.build_report(rehearsal.campaign_dir, rehearsal.asset_root)
    assert json.dumps(with_files["summary"], sort_keys=True) == json.dumps(without["summary"], sort_keys=True)


def test_generation_params_are_recorded_after_the_send_stamp(monkeypatch) -> None:
    order: list[str] = []

    def fake_open(_req, _timeout):
        order.append("transport")
        return io.BytesIO(b"data: [DONE]\n\n")

    real_stamp = openai_stream.stamp_send

    def stamp() -> object:
        order.append("stamp")
        return real_stamp()

    monkeypatch.setattr(openai_stream, "_open_urllib_sse_stream", fake_open)
    monkeypatch.setattr(openai_stream, "stamp_send", stamp)
    backend = openai_stream.OpenAIStreamingBackend(
        base_url="http://127.0.0.1:9/v1", model="m", api_key_env=None, use_http_sse=True, vllm_mode=True
    )
    inner = backend.generation_params_recorder

    class Spy:
        def record(self, payload, mode):
            order.append("record")
            inner.record(payload, mode)

    backend.generation_params_recorder = Spy()
    asyncio.run(backend._create_stream(_spec(GenerationMode.NATURAL_EOS)))
    assert order.index("stamp") < order.index("record")
    assert order.index("transport") < order.index("record")
    s = inner.summary()
    assert s["request_count"] == 1 and SECRET_PROMPT not in json.dumps(s)


def test_nothing_runs_between_the_gate_wait_and_the_send_stamp(tmp_path: Path, monkeypatch) -> None:
    import threading

    from paper1.backends import base as base_mod

    local = threading.local()
    seen = {"windows": 0, "violations": 0}
    real_time = runtime_mod.time

    class _Proxy:
        def __init__(self, on_call):
            self._on_call = on_call

        def __getattr__(self, name):
            return getattr(real_time, name)

        def perf_counter_ns(self):
            self._on_call()
            return real_time.perf_counter_ns()

    def runtime_call() -> None:  # any perf_counter_ns taken by the runtime inside the window
        if getattr(local, "window", False):
            seen["violations"] += 1

    def stamp_call() -> None:  # the send stamp closes the window
        if getattr(local, "window", False):
            local.window = False
            seen["windows"] += 1

    real_wait = runtime_mod.wait_until_send_time

    def wait(*a, **k):
        out = real_wait(*a, **k)
        local.window = True
        return out

    monkeypatch.setattr(runtime_mod, "wait_until_send_time", wait)
    monkeypatch.setattr(runtime_mod, "time", _Proxy(runtime_call))
    monkeypatch.setattr(base_mod, "time", _Proxy(stamp_call))
    campaign_dir, chosen, _engine, collect = _collect_three_runs(tmp_path, attempts=4)
    assert collect() == 0
    assert seen["windows"] >= 4 and seen["violations"] == 0
    timing = json.loads((campaign_dir / "raw" / chosen[0] / "run-timings.json").read_text("utf-8"))
    assert all(r["gate_wait_ns"] is not None and r["gate_wait_ns"] >= 0 for r in timing["gate"]["requests"])
