"""Construct-validity tests for CAP-CAL / DEADLINE-CAL (methodology revision 2026-11-01).

These tests pin the calibration contract: lambda_cap_hat and the deadline grid must be measured
on the MIX1 / NATURAL_EOS / non-FINAL workload that the open-loop cells execute; R0 must be a
genuine closed-loop C16 throughput; Poisson probes must stay open-loop up to the outstanding cap.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any

import pytest

from paper1.nvidia_calibration import (
    DEADLINE_CAL_RHO,
    CalibrationConfig,
    CapCalWorkloadError,
    ProbeObservation,
    capacity_search,
    dispatch_scheduled_requests,
    measure_closed_loop_throughput,
    resolve_calibration_outstanding_cap,
    resolve_calibration_request_timeout_s,
    run_deadline_calibration,
    select_cap_cal_prompt_pool,
    tokenizers_equivalent_by_receipt,
)
from paper1.nvidia_workload import PromptSpecRecord, WorkloadBundle

MIX1 = ((64, 32), (256, 128), (1024, 256), (4096, 512))


def _bundle(
    run_id: str,
    model_id: str,
    mode: str,
    split: str,
    marks: tuple[tuple[int, int], ...] = MIX1,
    n: int = 8,
) -> WorkloadBundle:
    prompts = tuple(
        PromptSpecRecord(
            request_id=f"{run_id}-{i}",
            prompt_id=f"{run_id}-p{i}",
            prompt_text=f"prompt {run_id} {i}",
            input_tokens=marks[i % len(marks)][0],
            output_tokens_max=marks[i % len(marks)][1],
            generation_mode=mode,
            split=split,
        )
        for i in range(n)
    )
    return WorkloadBundle(
        run_id=run_id,
        model_id=model_id,
        cell_id=run_id,
        phase="MEASUREMENT",
        generation_mode=mode,
        prompts=prompts,
    )


def _dev_like_bundles() -> dict[str, WorkloadBundle]:
    bundles = [
        # Alphabetically first, but single-mark E1 FIXED_LENGTH: must never be used.
        _bundle("a-main7b-E1-P02-FIXED_LENGTH-seed11", "main7b", "FIXED_LENGTH", "TRAIN", ((64, 32),)),
        _bundle("a-main7b-E1-P02-NATURAL_EOS-seed11", "main7b", "NATURAL_EOS", "TRAIN", ((64, 32),)),
        # FINAL MIX1 bundle: must never be used.
        _bundle("b-main7b-E3-RHO040-NATURAL_EOS-seed29", "main7b", "NATURAL_EOS", "FINAL"),
        # SELECTION before TRAIN alphabetically: TRAIN must still win.
        _bundle("c-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed47", "main7b", "NATURAL_EOS", "SELECTION"),
        _bundle("d-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11", "main7b", "NATURAL_EOS", "TRAIN"),
    ]
    return {b.run_id: b for b in bundles}


def test_cap_cal_pool_uses_mix1_natural_eos_train_bundle_of_same_model() -> None:
    pool, fp = select_cap_cal_prompt_pool(_dev_like_bundles(), "main7b")
    assert fp["source"] == "WORKLOAD_BUNDLE"
    assert fp["source_ref"] == "d-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11"
    assert fp["source_split"] == "TRAIN"
    assert fp["workload_id"] == "MIX1"
    assert fp["generation_mode"] == "NATURAL_EOS"
    assert fp["cross_model_tokenizer_equivalent"] is False
    assert fp["mark_counts"] == {"1024x256": 2, "256x128": 2, "4096x512": 2, "64x32": 2}
    assert len(fp["prompt_pool_sha256"]) == 64
    assert {(p["input_tokens"], p["output_tokens_max"]) for p in pool} == set(MIX1)
    assert all(p["split"] == "TRAIN" for p in pool)
    # Deterministic fingerprint
    _, fp_again = select_cap_cal_prompt_pool(_dev_like_bundles(), "main7b")
    assert fp_again == fp


def test_cap_cal_pool_never_falls_back_to_arbitrary_or_final_bundles() -> None:
    only_bad = {
        k: v
        for k, v in _dev_like_bundles().items()
        if not k.startswith(("c-", "d-"))
    }
    with pytest.raises(CapCalWorkloadError, match="no construct-valid CAP-CAL prompt pool"):
        select_cap_cal_prompt_pool(only_bad, "main7b")
    # Bare prompt rows (no workload identity) are rejected rather than silently used.
    with pytest.raises(CapCalWorkloadError):
        select_cap_cal_prompt_pool(
            {"default": [{"prompt_text": "x", "input_tokens": 64, "output_tokens_max": 32}]},
            "main7b",
        )


def test_cap_cal_cross_model_pool_requires_tokenizer_equivalence() -> None:
    bundles = _dev_like_bundles()
    with pytest.raises(CapCalWorkloadError):
        select_cap_cal_prompt_pool(bundles, "external3b")
    with pytest.raises(CapCalWorkloadError):
        select_cap_cal_prompt_pool(bundles, "external3b", tokenizer_equivalent=lambda a, b: False)
    pool, fp = select_cap_cal_prompt_pool(
        bundles, "external3b", tokenizer_equivalent=lambda a, b: (a, b) == ("main7b", "external3b")
    )
    assert fp["target_model_id"] == "external3b"
    assert fp["source_model_id"] == "main7b"
    assert fp["cross_model_tokenizer_equivalent"] is True
    assert fp["source_split"] == "TRAIN"
    assert pool


def test_explicit_cap_cal_bundle_rejects_final_and_fixed_length() -> None:
    rows = [
        {"prompt_text": f"x-{in_t}x{out_t}", "input_tokens": in_t, "output_tokens_max": out_t}
        for in_t, out_t in MIX1
    ]
    pool, fp = select_cap_cal_prompt_pool({"cap_cal": rows}, "main7b")
    assert fp["source"] == "EXPLICIT_CAP_CAL_BUNDLE"
    assert fp["distribution_rule"] == "UNIFORM_4_MARK_MIX1"
    assert fp["mark_counts"] == {"1024x256": 1, "256x128": 1, "4096x512": 1, "64x32": 1}
    assert pool[0]["generation_mode"] == "NATURAL_EOS"
    with pytest.raises(CapCalWorkloadError, match="FINAL"):
        select_cap_cal_prompt_pool(
            {"cap_cal": [{**r, "split": "FINAL"} for r in rows]}, "main7b"
        )
    with pytest.raises(CapCalWorkloadError, match="NATURAL_EOS"):
        select_cap_cal_prompt_pool(
            {"cap_cal:main7b": [{**r, "generation_mode": "FIXED_LENGTH"} for r in rows]},
            "main7b",
        )


def _receipt(tok_7b: str, tok_3b: str) -> dict[str, Any]:
    def snap(tok: str) -> dict[str, Any]:
        files = [
            {"path": name, "role": "TOKENIZER_INPUT", "sha256": (tok if name == "tokenizer.json" else "b" * 64)}
            for name in ("tokenizer.json", "vocab.json", "merges.txt", "tokenizer_config.json")
        ]
        files.append({"path": "config.json", "role": "TOKENIZER_INPUT", "sha256": tok[::-1]})
        return {"files": files, "adapter_provenance": {"chat_template_sha256": "c" * 64}}

    return {"snapshot_inputs": {"main7b": snap(tok_7b), "external3b": snap(tok_3b)}}


def test_tokenizer_equivalence_is_proven_from_receipt_digests() -> None:
    assert tokenizers_equivalent_by_receipt(_receipt("a" * 64, "a" * 64), "main7b", "external3b")
    assert not tokenizers_equivalent_by_receipt(_receipt("a" * 64, "d" * 64), "main7b", "external3b")
    assert not tokenizers_equivalent_by_receipt({"snapshot_inputs": {}}, "main7b", "external3b")


def test_calibration_limits_default_to_campaign_values() -> None:
    assert resolve_calibration_request_timeout_s({}) == 300.0
    assert resolve_calibration_request_timeout_s({"limits": {"request_timeout_s": 120}}) == 120.0
    assert resolve_calibration_request_timeout_s({"request_timeout_s": 60}) == 60.0
    assert resolve_calibration_outstanding_cap({}) == 512
    assert resolve_calibration_outstanding_cap({"outstanding_cap": 64}) == 64
    with pytest.raises(ValueError):
        resolve_calibration_outstanding_cap({"outstanding_cap": 0})


def test_open_loop_dispatch_is_not_bounded_by_a_small_thread_pool() -> None:
    """40 slow concurrent requests are all in flight together (old probe capped at 32)."""
    release = threading.Event()

    def _slow(spec: int) -> int:
        release.wait(timeout=5.0)
        return spec

    items = [(i, 0.0) for i in range(40)]
    timer = threading.Timer(0.3, release.set)
    timer.start()
    out = dispatch_scheduled_requests(_slow, items, time_scale=0.0, outstanding_cap=512)
    timer.cancel()
    assert out.safety_cap_reached is False
    assert out.peak_in_flight == 40
    assert list(out.results) == list(range(40))


def test_open_loop_dispatch_reports_generator_cap_instead_of_blocking() -> None:
    release = threading.Event()

    def _slow(spec: int) -> int:
        release.wait(timeout=5.0)
        return spec

    items = [(i, 0.0) for i in range(10)]
    timer = threading.Timer(0.2, release.set)
    timer.start()
    out = dispatch_scheduled_requests(_slow, items, time_scale=0.0, outstanding_cap=3)
    timer.cancel()
    assert out.safety_cap_reached is True
    assert out.peak_in_flight == 3
    assert out.results[:3] == (0, 1, 2)
    assert all(r is None for r in out.results[3:])
    assert all(a is None for a in out.actual_send_offsets_s[3:])


@dataclass
class _SlotServer:
    """Fake batching server: ``slots`` requests progress in parallel, each takes ``service_s``."""

    slots: int
    service_s: float

    def __post_init__(self) -> None:
        self._sem = threading.Semaphore(self.slots)

    def run(self, _idx: int) -> bool:
        with self._sem:
            time.sleep(self.service_s)
        return True


def test_closed_loop_c16_r0_measures_batching_throughput_not_single_request_rate() -> None:
    server = _SlotServer(slots=16, service_s=0.02)
    c16 = measure_closed_loop_throughput(
        server.run, concurrency=16, warmup_seconds=0.05, window_seconds=0.4
    )
    c1 = measure_closed_loop_throughput(
        server.run, concurrency=1, warmup_seconds=0.05, window_seconds=0.4
    )
    assert c16.peak_in_flight == 16
    assert c1.peak_in_flight == 1
    # True capacity is 16 / 0.02 = 800 rps; the sequential rate is ~50 rps.
    assert c16.throughput_rps > 8.0 * c1.throughput_rps
    assert 400.0 < c16.throughput_rps <= 820.0


def test_sequential_r0_cannot_bracket_capacity_but_closed_loop_c16_can() -> None:
    """Regression for the reviewed defect: ladder <= 2*R0 never reaches a 16-slot capacity."""
    true_capacity = 800.0  # 16 slots / 0.02 s

    class _ThresholdProbe:
        def __init__(self, r0: float) -> None:
            self.r0 = r0

        def measure_closed_loop_r0(self) -> float:
            return self.r0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            ok = rate_rps <= true_capacity
            return ProbeObservation(
                rate_rps=rate_rps,
                attempted_requests=1000,
                completed_requests=1000 if ok else 700,
                model_or_server_errors=0,
                safety_cap_reached=False,
                dispatch_lag_p99_s=0.0,
                window_mean_q=(0.0, 0.0, 0.0, 0.0) if ok else (1.0, 10.0, 40.0, 90.0),
                resource_samples_count=120,
            )

    cfg = CalibrationConfig(model_id="main7b", operator_cost_approved=True)
    server = _SlotServer(slots=16, service_s=0.02)
    r0_seq = measure_closed_loop_throughput(
        server.run, concurrency=1, warmup_seconds=0.05, window_seconds=0.3
    ).throughput_rps
    r0_c16 = measure_closed_loop_throughput(
        server.run, concurrency=16, warmup_seconds=0.05, window_seconds=0.3
    ).throughput_rps
    assert capacity_search(_ThresholdProbe(r0_seq), cfg).status == "CAPACITY_UNRESOLVED"
    rep = capacity_search(_ThresholdProbe(r0_c16), cfg)
    assert rep.status == "RESOLVED"
    assert rep.lambda_cap_hat is not None
    assert 0.8 * true_capacity <= rep.lambda_cap_hat <= true_capacity


class _FakeResult:
    def __init__(self) -> None:
        from paper1.records import RequestStatus

        now_ns = time.time_ns()
        self.request_status = RequestStatus.COMPLETED
        self.raw_metrics = {
            "queue_time_ms": 1.0,  # vLLM 0.25.0 names (metric-names note M3)
            "time_to_first_token_ms": 5.0,
            "generation_time_ms": 40.0,
        }
        self.client_send_ns = now_ns
        self.client_received_ns = now_ns + 46_000_000
        self.output_tokens_actual = 16
        self.finish_reason = "stop"


@pytest.fixture
def fake_backend(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    from paper1.backends.openai_stream import OpenAIStreamingBackend

    state: dict[str, Any] = {"specs": [], "in_flight": 0, "peak": 0, "kwargs": []}
    lock = threading.Lock()

    class _Backend:
        def __init__(self, **kwargs: object) -> None:
            state["kwargs"].append(kwargs)

        async def generate(self, spec: Any) -> Any:
            with lock:
                state["specs"].append(spec)
                state["in_flight"] += 1
                state["peak"] = max(state["peak"], state["in_flight"])
            time.sleep(0.005)  # noqa: ASYNC251 - mirrors the blocking urllib SSE backend
            with lock:
                state["in_flight"] -= 1
            return _FakeResult()

        @classmethod
        def from_generation_contract(cls, **kwargs: object) -> _Backend:
            return cls(**kwargs)

    monkeypatch.setattr(OpenAIStreamingBackend, "from_generation_contract", _Backend.from_generation_contract)
    monkeypatch.setattr(
        "paper1.nvidia_commands._fetch_prometheus_metrics",
        lambda base_url, timeout_s=5.0: {"drained": True, "waiting": 0.0, "running": 0.0},
    )
    return state


def test_live_r0_is_closed_loop_c16_on_cap_cal_pool(fake_backend: dict[str, Any]) -> None:
    from paper1.nvidia_commands import _LiveCapProbe

    probe = _LiveCapProbe(
        "main7b",
        "http://127.0.0.1:8000/v1",
        runtime_cfg={
            "workload_bundles": _dev_like_bundles(),
            "r0_warmup_s": 0.02,
            "r0_window_s": 0.2,
            "r0_drain_timeout_s": 0.5,
        },
    )
    r0 = probe.measure_closed_loop_r0()
    assert r0 > 0.0
    ev = probe.last_r0_evidence
    assert ev is not None
    assert ev["method"] == "CLOSED_LOOP"
    assert ev["concurrency"] == 16
    assert ev["peak_in_flight"] == 16
    assert fake_backend["peak"] == 16
    specs = fake_backend["specs"]
    assert all(s.generation_mode.value == "NATURAL_EOS" for s in specs)
    assert {(s.expected_input_tokens, s.output_tokens_max) for s in specs} <= set(MIX1)
    assert all(s.deadline_ms == 300_000.0 for s in specs)
    assert fake_backend["kwargs"][-1]["timeout_s"] == 300.0
    assert probe.workload_fingerprint is not None
    assert probe.workload_fingerprint["source_ref"] == "d-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11"


def test_live_deadline_cal_is_poisson_at_rho_040_of_lambda_cap(fake_backend: dict[str, Any]) -> None:
    from paper1.nvidia_commands import _LiveCapProbe, _LiveDeadlineProbe

    cap_probe = _LiveCapProbe(
        "main7b",
        "http://127.0.0.1:8000/v1",
        runtime_cfg={
            "workload_bundles": _dev_like_bundles(),
            "deadline_cal_time_scale": 0.0,
            "allow_compressed_calibration_time": True,
            "outstanding_cap": 2048,
            "deadline_cal_drain_timeout_s": 0.5,
        },
    )
    dl_probe = _LiveDeadlineProbe(cap_probe)
    with pytest.raises(ValueError, match="requires a resolved lambda_cap"):
        dl_probe("main7b", 101, 1100)
    dl_probe.set_lambda_cap(10.0)
    run = run_deadline_calibration(model_id="main7b", probe_runner=dl_probe, source_sha256="")
    assert dl_probe.last_rate_rps == pytest.approx(DEADLINE_CAL_RHO * 10.0)
    assert run.attempted_requests == 1100
    assert run.completed_requests == 1100
    specs = fake_backend["specs"]
    assert len(specs) == 1100
    assert all(s.request_id.startswith("dlcal-main7b-") for s in specs)
    assert all(s.generation_mode.value == "NATURAL_EOS" for s in specs)
    with pytest.raises(ValueError, match="cannot run model"):
        dl_probe("external3b", 101, 1100)


def test_deadline_cal_rejects_generator_cap_and_compressed_time(fake_backend: dict[str, Any]) -> None:
    """Review round 1 (P1-a): a capped or burst DEADLINE-CAL must never produce a deadline grid."""
    from paper1.nvidia_calibration import PilotRunEvidence
    from paper1.nvidia_commands import _LiveCapProbe, _LiveDeadlineProbe

    capped = PilotRunEvidence(
        stage="DEADLINE-CAL",
        model_id="main7b",
        requests=[
            {"completed": True, "http_error": False, "engine_total_ms": 50.0} for _ in range(1100)
        ],
        seed=101,
        safety_cap_reached=True,
    )
    with pytest.raises(ValueError, match="outstanding cap"):
        run_deadline_calibration(model_id="main7b", runner=lambda *_a: capped)

    burst_probe = _LiveDeadlineProbe(
        _LiveCapProbe(
            "main7b",
            "http://127.0.0.1:8000/v1",
            runtime_cfg={"workload_bundles": _dev_like_bundles(), "deadline_cal_time_scale": 0.0},
        )
    )
    burst_probe.set_lambda_cap(10.0)
    with pytest.raises(ValueError, match="real time"):
        burst_probe("main7b", 101, 1100)
    assert fake_backend["specs"] == []


def test_explicit_cap_cal_bundle_must_carry_mix1_marks_and_non_final_bundle_split() -> None:
    row = {"prompt_text": "x", "input_tokens": 10, "output_tokens_max": 16}
    with pytest.raises(CapCalWorkloadError, match="MIX1"):
        select_cap_cal_prompt_pool({"cap_cal": [row]}, "main7b")
    final_bundle = _bundle("explicit", "main7b", "NATURAL_EOS", "")
    final_bundle_with_split = {"prompts": list(final_bundle.prompts), "split": "FINAL"}
    with pytest.raises(CapCalWorkloadError, match="FINAL"):
        select_cap_cal_prompt_pool({"cap_cal": final_bundle_with_split}, "main7b")


def test_legacy_sequential_r0_keys_do_not_truncate_closed_loop(fake_backend: dict[str, Any]) -> None:
    from paper1.nvidia_commands import _LiveCapProbe

    probe = _LiveCapProbe(
        "main7b",
        "http://127.0.0.1:8000/v1",
        runtime_cfg={
            "workload_bundles": _dev_like_bundles(),
            "r0_requests": 2,
            "r0_warmup_s": 0.0,
            "r0_window_s": 0.1,
            "r0_drain_timeout_s": 0.5,
        },
    )
    probe.measure_closed_loop_r0()
    ev = probe.last_r0_evidence
    assert ev is not None
    assert ev["issued_requests"] > 2
    assert ev["truncated_by_max_requests"] is False


def test_closed_loop_reports_truncation_by_request_ceiling_even_during_warmup() -> None:
    """Review round 2 (P2): a ceiling hit inside warm-up must be flagged as truncation."""
    server = _SlotServer(slots=16, service_s=0.002)
    thr = measure_closed_loop_throughput(
        server.run, concurrency=4, warmup_seconds=5.0, window_seconds=0.1, max_requests=8
    )
    assert thr.truncated_by_max_requests is True
    full = measure_closed_loop_throughput(
        server.run, concurrency=4, warmup_seconds=0.0, window_seconds=0.1
    )
    assert full.truncated_by_max_requests is False


def test_deadline_cal_rejects_missing_engine_telemetry_and_never_uses_client_latency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ChatGPT review P1-1: missing engine phase timings must not substitute client latency."""
    from paper1.backends.openai_stream import OpenAIStreamingBackend
    from paper1.nvidia_commands import _LiveCapProbe, _LiveDeadlineProbe
    from paper1.records import RequestStatus

    class _NoEngineMetricsResult:
        def __init__(self) -> None:
            now_ns = time.time_ns()
            self.request_status = RequestStatus.COMPLETED
            self.raw_metrics = {}
            self.client_send_ns = now_ns
            self.client_received_ns = now_ns + 1_000_000_000  # 1000 ms client latency
            self.output_tokens_actual = 16
            self.finish_reason = "stop"

    class _NoEngineBackend:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def generate(self, _spec: Any) -> Any:
            return _NoEngineMetricsResult()

        @classmethod
        def from_generation_contract(cls, **kwargs: object) -> _NoEngineBackend:
            return cls(**kwargs)

    monkeypatch.setattr(
        OpenAIStreamingBackend,
        "from_generation_contract",
        _NoEngineBackend.from_generation_contract,
    )
    monkeypatch.setattr(
        "paper1.nvidia_commands._fetch_prometheus_metrics",
        lambda base_url, timeout_s=5.0: {"drained": True, "waiting": 0.0, "running": 0.0},
    )

    cap_probe = _LiveCapProbe(
        "main7b",
        "http://127.0.0.1:8000/v1",
        runtime_cfg={
            "workload_bundles": _dev_like_bundles(),
            "deadline_cal_time_scale": 0.0,
            "allow_compressed_calibration_time": True,
            "outstanding_cap": 2048,
            "deadline_cal_drain_timeout_s": 0.5,
        },
    )
    dl_probe = _LiveDeadlineProbe(cap_probe)
    dl_probe.set_lambda_cap(10.0)
    ev = dl_probe("main7b", 101, 4)
    assert [r["engine_total_ms"] for r in ev.requests] == [None, None, None, None]
    assert [r["status"] for r in ev.requests] == ["missing_engine_telemetry"] * 4
    assert all(r["client_e2e_ms"] == pytest.approx(1000.0) for r in ev.requests)

    with pytest.raises(ValueError, match="missing valid engine telemetry"):
        run_deadline_calibration(
            model_id="main7b",
            probe_runner=dl_probe,
            source_sha256="",
        )

    # Also verify the Mapping path rejects rows flagged as missing engine telemetry.
    with pytest.raises(ValueError, match="missing valid engine telemetry"):
        run_deadline_calibration(
            model_id="main7b",
            runner=lambda *_a: {
                "stage": "DEADLINE-CAL",
                "model_id": "main7b",
                "seed": 101,
                "attempted_requests": 1100,
                "completed_requests": 1100,
                "engine_total_ms": [1000.0] * 1100,
                "requests": [
                    {
                        "completed": True,
                        "http_error": False,
                        "status": "missing_engine_telemetry",
                        "engine_total_ms": None,
                        "client_e2e_ms": 1000.0,
                    }
                    for _ in range(1100)
                ],
            },
        )


def test_dispatch_scheduled_requests_captures_worker_startup_delay_in_send_offset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ChatGPT review P1-2: worker startup/scheduling lag must appear in actual_send_offsets_s."""
    import concurrent.futures

    from paper1.nvidia_calibration import (
        PilotRunEvidence,
        _probe_observation_from_raw_evidence,
        evaluate_probe_pass,
    )

    real_pool = concurrent.futures.ThreadPoolExecutor

    class _SlowStartExecutor(real_pool):
        def submit(self, fn: Any, /, *args: Any, **kwargs: Any) -> Any:
            def _delayed() -> Any:
                time.sleep(0.085)  # ~85 ms worker startup / scheduling delay
                return fn(*args, **kwargs)

            return super().submit(_delayed)

    monkeypatch.setattr(concurrent.futures, "ThreadPoolExecutor", _SlowStartExecutor)

    cb_starts: list[float] = []
    t_ref = time.perf_counter()

    def _run_one(spec: int) -> int:
        cb_starts.append(time.perf_counter() - t_ref)
        return spec

    out = dispatch_scheduled_requests(
        _run_one,
        [(0, 0.0), (1, 0.01), (2, 0.02), (3, 0.03)],
        time_scale=1.0,
        outstanding_cap=8,
    )
    assert out.submit_wall_offsets_s[0] is not None
    assert out.raw_wall_offsets_s[0] is not None
    assert out.actual_send_offsets_s[0] is not None
    # Submit happened immediately (< 25 ms), whereas worker send started after ~85 ms.
    assert out.submit_wall_offsets_s[0] < 0.025
    assert out.raw_wall_offsets_s[0] >= 0.075
    assert out.actual_send_offsets_s[0] >= 0.075

    # And when evaluated as a CAP-CAL probe, the 85 ms worker delay exceeds the 25 ms lag threshold.
    ev = PilotRunEvidence(
        stage="CAP-CAL",
        model_id="main7b",
        requests=[
            {
                "request_id": f"r-{i}",
                "completed": True,
                "http_error": False,
                "status": "ok",
                "scheduled_offset_s": sched_s,
                "send_start_s": send_s,
            }
            for i, ((_, sched_s), send_s) in enumerate(
                zip([(0, 0.0), (1, 0.01), (2, 0.02), (3, 0.03)], out.actual_send_offsets_s, strict=True)
            )
        ],
        telemetry_samples=[
            {
                "elapsed_s": i / 120.0,
                "waiting": 0.0,
                "running": 0.0,
                "gpu_cache_usage_perc": 0.1,
            }
            for i in range(120)
        ],
        elapsed_seconds=1.0,
        rate_rps=4.0,
        seed=101,
    )
    obs = _probe_observation_from_raw_evidence(
        rate_rps=4.0, raw=ev, window_seconds=1.0, subwindow_seconds=0.25
    )
    assert obs.dispatch_lag_p99_s >= 0.075
    verdict = evaluate_probe_pass(obs, window_seconds=1.0, subwindow_seconds=0.25)
    assert verdict.passed is False
    assert "DISPATCH_LAG_EXCEEDED" in verdict.reasons


def test_select_cap_cal_prompt_pool_rejects_single_mark_subset_and_skewed_mix1() -> None:
    """ChatGPT review P1-3: a 1-mark or skewed subset must never be labelled MIX1."""
    single_mark = [{"prompt_text": "only-64x32", "input_tokens": 64, "output_tokens_max": 32}]
    with pytest.raises(CapCalWorkloadError, match="missing required MIX1 marks"):
        select_cap_cal_prompt_pool({"cap_cal": single_mark}, "main7b")

    two_marks = [
        {"prompt_text": "a", "input_tokens": 64, "output_tokens_max": 32},
        {"prompt_text": "b", "input_tokens": 256, "output_tokens_max": 128},
    ]
    with pytest.raises(CapCalWorkloadError, match="missing required MIX1 marks"):
        select_cap_cal_prompt_pool({"cap_cal": two_marks}, "main7b")

    # Prepared bundle with only 2 of the 4 MIX1 marks is also rejected.
    partial_bundle = _bundle(
        "d-main7b-PARTIAL",
        "main7b",
        "NATURAL_EOS",
        "TRAIN",
        marks=((64, 32), (256, 128)),
        n=4,
    )
    with pytest.raises(CapCalWorkloadError, match="no construct-valid CAP-CAL prompt pool"):
        select_cap_cal_prompt_pool({"b0": partial_bundle}, "main7b")

    # All 4 marks present, but heavily skewed (97 of 64x32 and 1 of each other mark).
    skewed = [
        {"prompt_text": f"s-{i}", "input_tokens": 64, "output_tokens_max": 32}
        for i in range(97)
    ] + [
        {"prompt_text": "m2", "input_tokens": 256, "output_tokens_max": 128},
        {"prompt_text": "m3", "input_tokens": 1024, "output_tokens_max": 256},
        {"prompt_text": "m4", "input_tokens": 4096, "output_tokens_max": 512},
    ]
    with pytest.raises(CapCalWorkloadError, match="violates MIX1 uniform 4-mark distribution"):
        select_cap_cal_prompt_pool({"cap_cal": skewed}, "main7b")


def test_select_prompt_item_rejects_final_and_matches_regime_token_length() -> None:
    """Operational fallback review: qualification prompt selection must never pick FINAL bundles and must match target token length."""
    from paper1.nvidia_commands import _select_prompt_item

    bundles = _dev_like_bundles()
    for regime_id, in_tok, out_max in (("O1", 256, 128), ("O2", 1024, 256), ("O3", 4096, 512)):
        chosen = _select_prompt_item(
            bundles,
            f"qual-main7b-{regime_id}",
            "main7b",
            idx=0,
            default_in_tok=in_tok,
            default_out_max=out_max,
            default_mode="FIXED_LENGTH",
        )
        assert chosen["input_tokens"] == in_tok
        assert chosen["output_tokens_max"] == out_max
        assert "b-main7b-E3-RHO040-NATURAL_EOS-seed29" not in chosen["prompt_id"]
        assert chosen["prompt_id"].startswith("d-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11-p")

    final_only = {
        "a-external3b-E5-FINAL": _bundle("a-external3b-E5-FINAL", "external3b", "NATURAL_EOS", "FINAL")
    }
    with pytest.raises(ValueError, match="refusing FINAL prompt selection"):
        _select_prompt_item(final_only, "qual-main7b-O1", "main7b", idx=0, default_in_tok=256, default_out_max=128)


# ---------------------------------------------------------------------------
# Task 12 / Task 7: real-prompt (p1a-v1) pools are marked by L-bin and checked against the
# frozen MIX1 family weights; v2 (synthetic, exact-count) pools stay byte-identical.
# ---------------------------------------------------------------------------

# Fingerprint of select_cap_cal_prompt_pool(_dev_like_bundles(), "main7b") computed from the code
# at e0b37ed (before the L-bin / family-weights change): sha256 of the canonical JSON
# (sort_keys, separators (",", ":")) of the fingerprint dict.
_V2_DEV_LIKE_FINGERPRINT_SHA256 = "5dc680b91bfe5db02d9f93e11e1493f109b46b5cc3ae92ca852d51232cf27d1d"
_V2_DEV_LIKE_POOL_SHA256 = "a69521f02cab6b6e331a38613282ab0164358c64fa988602259285d0f57c36fe"
# Same for the explicit 4-row cap_cal bundle of test_explicit_cap_cal_bundle_rejects_final_and_fixed_length.
_V2_EXPLICIT_FINGERPRINT_SHA256 = "7108432ac1fa0dd068272ee1c453885b27f290745ccc13476d0882a1bb5b64a2"


def _canonical_sha(value: Any) -> str:
    import hashlib
    import json

    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _real_bundle(
    run_id: str,
    families_by_mark: dict[tuple[int, int], list[str]],
    *,
    model_id: str = "main7b",
    split: str = "TRAIN",
    with_bin: bool = True,
) -> WorkloadBundle:
    prompts = []
    i = 0
    for (l_bin, out_max), families in families_by_mark.items():
        for family in families:
            # Real l_tokens differ from the bin label (in-bin, not exact).
            prompts.append(
                PromptSpecRecord(
                    request_id=f"{run_id}-{i}",
                    prompt_id=f"{run_id}-p{i}",
                    prompt_text=f"real prompt {run_id} {i}",
                    input_tokens=l_bin - 3 - (i % 5),
                    output_tokens_max=out_max,
                    generation_mode="NATURAL_EOS",
                    split=split,
                    l_bin=l_bin if with_bin else None,
                    family=family if with_bin else None,
                    prompt_source="p1a-v1" if with_bin else None,
                )
            )
            i += 1
    return WorkloadBundle(
        run_id=run_id,
        model_id=model_id,
        cell_id=run_id,
        phase="MEASUREMENT",
        generation_mode="NATURAL_EOS",
        prompts=tuple(prompts),
    )


def _weights(per_mark: dict[str, float]) -> dict[str, Any]:
    return {
        "schema_version": "p1a-mix1-weights-v1",
        "marks": {f"{a}|{b}": dict(per_mark) for a, b in MIX1},
        "family_shares_pool": dict(per_mark),
        "bindings": {"slice_manifest_sha256": "0" * 64, "labels_sha256": "1" * 64},
    }


def test_cap_cal_v2_pool_unchanged() -> None:
    _, fp = select_cap_cal_prompt_pool(_dev_like_bundles(), "main7b")
    assert _canonical_sha(fp) == _V2_DEV_LIKE_FINGERPRINT_SHA256
    assert fp["prompt_pool_sha256"] == _V2_DEV_LIKE_POOL_SHA256
    assert fp["schema_version"] == "paper1-cap-cal-workload-v1"
    assert fp["distribution_rule"] == "UNIFORM_4_MARK_MIX1"
    assert "mix1_weights_sha256" not in fp and "family_counts_by_mark" not in fp
    rows = [
        {"prompt_text": f"x-{in_t}x{out_t}", "input_tokens": in_t, "output_tokens_max": out_t}
        for in_t, out_t in MIX1
    ]
    pool, fp_explicit = select_cap_cal_prompt_pool({"cap_cal": rows}, "main7b")
    assert _canonical_sha(fp_explicit) == _V2_EXPLICIT_FINGERPRINT_SHA256
    assert all(p["l_bin"] is None and p["family"] is None and p["prompt_source"] is None for p in pool)


def test_cap_cal_accepts_real_pool_by_bin() -> None:
    bundle = _real_bundle("d-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11", {m: ["F1", "F2"] for m in MIX1})
    # Exact (input_tokens, output_tokens_max) marks are not MIX1 marks: only the bin makes it MIX1.
    assert all(p.input_tokens != p.l_bin for p in bundle.prompts)
    weights = _weights({"F1": 0.5, "F2": 0.5})
    pool, fp = select_cap_cal_prompt_pool({bundle.run_id: bundle}, "main7b", mix1_weights=weights)
    assert fp["mark_counts"] == {"1024x256": 2, "256x128": 2, "4096x512": 2, "64x32": 2}
    assert fp["schema_version"] == "paper1-cap-cal-workload-v2"
    assert {(p["l_bin"], p["output_tokens_max"]) for p in pool} == set(MIX1)
    assert {p["family"] for p in pool} == {"F1", "F2"}
    assert {p["prompt_source"] for p in pool} == {"p1a-v1"}
    # The real serving count is kept as input_tokens (runtime expected_input_tokens).
    assert all(p["input_tokens"] < p["l_bin"] for p in pool)


def test_cap_cal_bin_pool_without_weights_never_fails_open() -> None:
    """Review I2: an L-bin pool without MIX1 weights never takes the v1 fingerprint shape."""
    bundle = _real_bundle("d-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11", {m: ["F1", "F2"] for m in MIX1})
    # Prepared-bundle path: the bin bundle is not eligible, and the error names the weights file.
    with pytest.raises(ValueError, match="no construct-valid.*mix1-weights.json"):
        select_cap_cal_prompt_pool({bundle.run_id: bundle}, "main7b")
    # Explicit path: refused outright.
    with pytest.raises(ValueError, match="explicit CAP-CAL bundle 'cap_cal'.*mix1-weights.json"):
        select_cap_cal_prompt_pool({"cap_cal": list(bundle.prompts)}, "main7b")


def test_cap_cal_rejects_mixed_mark_kinds() -> None:
    rows = [
        {"prompt_text": "a", "input_tokens": 61, "output_tokens_max": 32, "l_bin": 64, "family": "F1"},
        {"prompt_text": "b", "input_tokens": 256, "output_tokens_max": 128},
        {"prompt_text": "c", "input_tokens": 1000, "output_tokens_max": 256, "l_bin": 1024, "family": "F1"},
        {"prompt_text": "d", "input_tokens": 4096, "output_tokens_max": 512},
    ]
    with pytest.raises(ValueError, match="explicit CAP-CAL bundle 'cap_cal'.*mixes"):
        select_cap_cal_prompt_pool({"cap_cal": rows}, "main7b")


def test_cap_cal_family_weights_checked() -> None:
    run_id = "d-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11"
    equal = _weights({"F1": 0.5, "F2": 0.5})

    # Pass: two prompts per mark, one per family, equal weights.
    bundle = _real_bundle(run_id, {m: ["F1", "F2"] for m in MIX1})
    _, fp = select_cap_cal_prompt_pool({run_id: bundle}, "main7b", mix1_weights=equal)
    assert fp["schema_version"] == "paper1-cap-cal-workload-v2"
    assert fp["distribution_rule"] == "UNIFORM_4_MARK_MIX1_FAMILY_WEIGHTED"
    assert fp["mix1_weights_sha256"] == _canonical_sha(equal)
    assert fp["family_counts_by_mark"] == {
        f"{a}x{b}": {"F1": 1, "F2": 1} for a, b in sorted(MIX1)
    }
    _, fp_again = select_cap_cal_prompt_pool({run_id: bundle}, "main7b", mix1_weights=equal)
    assert fp_again == fp
    # The same bin pool without weights is never fingerprinted (review I2: no fail-open).
    with pytest.raises(ValueError, match="mix1-weights.json"):
        select_cap_cal_prompt_pool({run_id: bundle}, "main7b")

    # Pass with N >= 32 per mark inside the 4-sigma band (21/19 against 0.5/0.5).
    big = _real_bundle(run_id, {m: ["F1"] * 21 + ["F2"] * 19 for m in MIX1})
    _, fp_big = select_cap_cal_prompt_pool({run_id: big}, "main7b", mix1_weights=equal)
    assert fp_big["family_counts_by_mark"]["64x32"] == {"F1": 21, "F2": 19}

    def explicit(families_by_mark: dict[tuple[int, int], list[str]]) -> list[PromptSpecRecord]:
        return list(_real_bundle(run_id, families_by_mark).prompts)

    # Fail: N >= 32 per mark, skewed outside the band (36/4 against 0.5/0.5).
    skewed = explicit({m: ["F1"] * 36 + ["F2"] * 4 for m in MIX1})
    with pytest.raises(ValueError, match="family"):
        select_cap_cal_prompt_pool({"cap_cal": skewed}, "main7b", mix1_weights=equal)
    # Fail: small n, count off the expected n*w by 1 or more (2/2 against 0.75/0.25).
    with pytest.raises(ValueError, match="family"):
        select_cap_cal_prompt_pool(
            {"cap_cal": explicit({m: ["F1", "F1", "F2", "F2"] for m in MIX1})},
            "main7b",
            mix1_weights=_weights({"F1": 0.75, "F2": 0.25}),
        )
    # Fail: a pool family that the weights do not name.
    with pytest.raises(ValueError, match="F3"):
        select_cap_cal_prompt_pool(
            {"cap_cal": explicit({m: ["F1", "F3"] for m in MIX1})}, "main7b", mix1_weights=equal
        )
    # Fail: a weighted family absent from the pool where the tolerance refuses it (n*w = 1).
    with pytest.raises(ValueError, match=r"violates MIX1 family weights on mark 64\|32 for N=2"):
        select_cap_cal_prompt_pool(
            {"cap_cal": explicit({m: ["F1", "F1"] for m in MIX1})}, "main7b", mix1_weights=equal
        )
    # Pass (review I1): a weighted family absent where the tolerance accepts it (n*w = 0.2 < 1).
    _, fp_small = select_cap_cal_prompt_pool(
        {"cap_cal": explicit({m: ["F1", "F1"] for m in MIX1})},
        "main7b",
        mix1_weights=_weights({"F1": 0.9, "F2": 0.1}),
    )
    assert fp_small["family_counts_by_mark"]["64x32"] == {"F1": 2}
    # Pass (review I1, D3-like weights): F5 at 1 % absent from 50 prompts per mark is inside
    # the 4-sigma band (tol about 0.056).
    d3 = _weights({"F1": 0.10, "F2": 0.08, "F3": 0.42, "F4": 0.39, "F5": 0.01})
    d3_families = ["F1"] * 5 + ["F2"] * 4 + ["F3"] * 21 + ["F4"] * 20
    _, fp_d3 = select_cap_cal_prompt_pool(
        {"cap_cal": explicit({m: d3_families for m in MIX1})}, "main7b", mix1_weights=d3
    )
    assert "F5" not in fp_d3["family_counts_by_mark"]["4096x512"]
    # Fail: weights given but the pool carries no l_bin (a v2 synthetic pool).
    rows = [
        {"prompt_text": f"x-{in_t}x{out_t}", "input_tokens": in_t, "output_tokens_max": out_t}
        for in_t, out_t in MIX1
    ]
    with pytest.raises(ValueError, match="l_bin"):
        select_cap_cal_prompt_pool({"cap_cal": rows}, "main7b", mix1_weights=equal)
    # A prepared v2 bundle with weights given is never selected.
    with pytest.raises(ValueError, match="no construct-valid CAP-CAL prompt pool"):
        select_cap_cal_prompt_pool(_dev_like_bundles(), "main7b", mix1_weights=equal)


def test_load_mix1_weights_from_workload_root(tmp_path: Any) -> None:
    import json

    from paper1.nvidia_commands import _load_mix1_weights

    assert _load_mix1_weights(tmp_path) is None
    slice_dir = tmp_path / "workloads" / "slice"
    slice_dir.mkdir(parents=True)
    body = _weights({"F1": 0.5, "F2": 0.5})
    (slice_dir / "mix1-weights.json").write_text(json.dumps(body), encoding="utf-8")
    assert _load_mix1_weights(tmp_path) == body
    # Same workloads-dir resolution as load_workload_bundles_from_dir (campaign "workload" dir).
    nested = tmp_path / "campaign" / "workload" / "workloads" / "slice"
    nested.mkdir(parents=True)
    (nested / "mix1-weights.json").write_text(json.dumps(body), encoding="utf-8")
    assert _load_mix1_weights(tmp_path / "campaign") == body
    (slice_dir / "mix1-weights.json").write_text(
        json.dumps({**body, "schema_version": "other"}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="p1a-mix1-weights-v1"):
        _load_mix1_weights(tmp_path)


def _write_workload_dir(root: Any, *, weights: dict[str, Any] | None) -> None:
    """Write a minimal real workload tree that load_workload_bundles_from_dir can read."""
    import json

    wdir = root / "workloads"
    wdir.mkdir(parents=True)
    bank = [
        {
            "prompt_id": "p0",
            "prompt_text": "hello",
            "expected_input_tokens": 64,
            "output_tokens_max": 32,
            "split": "TRAIN",
        }
    ]
    (wdir / "prompt-bank.json").write_text(json.dumps(bank), encoding="utf-8")
    inv = {"run_id": "r0", "attempt_index": 0, "prompt_id": "p0", "request_id": "r0-0"}
    (wdir / "measurement-closed-inventory.jsonl").write_text(json.dumps(inv) + "\n", encoding="utf-8")
    if weights is not None:
        (wdir / "slice").mkdir()
        (wdir / "slice" / "mix1-weights.json").write_text(json.dumps(weights), encoding="utf-8")


def test_bundles_and_dir_loader_reports_the_directory_it_read(tmp_path: Any) -> None:
    """Review I3: the weights come from the directory the bundles were read from."""
    import json

    from paper1.nvidia_commands import _load_workload_bundles_and_dir_from_cfg

    (tmp_path / "empty").mkdir()
    _write_workload_dir(tmp_path / "empty", weights=None)
    (tmp_path / "empty" / "workloads" / "prompt-bank.json").unlink()  # exists, yields no bundles
    _write_workload_dir(tmp_path / "assets", weights=None)
    cfg = {"workload_dir": "empty", "asset_root": "assets"}
    bundles, root = _load_workload_bundles_and_dir_from_cfg(cfg, tmp_path)
    assert "r0" in bundles and root == (tmp_path / "assets").resolve()
    # Inline mapping and JSON-file sources have no asset directory.
    _, root_inline = _load_workload_bundles_and_dir_from_cfg({"workload_bundles": {"x": []}}, tmp_path)
    assert root_inline is None
    (tmp_path / "bundles.json").write_text(json.dumps({"x": []}), encoding="utf-8")
    _, root_json = _load_workload_bundles_and_dir_from_cfg({"workload_bundles_path": "bundles.json"}, tmp_path)
    assert root_json is None


def test_live_cap_probe_reads_weights_from_the_bundle_directory(tmp_path: Any, monkeypatch: Any) -> None:
    import paper1.nvidia_calibration as cal
    from paper1.nvidia_commands import _LiveCapProbe

    good = _weights({"F1": 0.5, "F2": 0.5})
    decoy = _weights({"F1": 0.25, "F2": 0.75})
    # "empty" exists and carries a decoy weights file but yields no bundles; the loader falls
    # through to "assets", so the weights must come from "assets" too.
    _write_workload_dir(tmp_path / "empty", weights=decoy)
    (tmp_path / "empty" / "workloads" / "prompt-bank.json").unlink()
    _write_workload_dir(tmp_path / "assets", weights=good)
    # A campaign "workload" dir with weights must not leak into an inline-bundles config.
    _write_workload_dir(tmp_path / "workload", weights=decoy)
    seen: dict[str, Any] = {}

    def spy(bundles: Any, model_id: str, **kwargs: Any) -> Any:
        seen["bundles"] = bundles
        seen.update(kwargs)
        return ({"prompt_text": "x"},), {"schema_version": "stub"}

    monkeypatch.setattr(cal, "select_cap_cal_prompt_pool", spy)
    cfg = {"workload_dir": "empty", "asset_root": "assets"}
    _LiveCapProbe("main7b", "http://127.0.0.1:1", runtime_cfg=cfg, campaign_dir=tmp_path).prompt_pool()
    assert "r0" in seen["bundles"] and seen["mix1_weights"] == good
    seen.clear()
    inline = {"workload_bundles": {"cap_cal": [{"prompt_text": "x"}]}}
    _LiveCapProbe("main7b", "http://127.0.0.1:1", runtime_cfg=inline, campaign_dir=tmp_path).prompt_pool()
    assert seen["mix1_weights"] is None


def test_load_mix1_weights_requires_exact_marks_and_unit_sums(tmp_path: Any) -> None:
    """Review M4."""
    import json

    from paper1.nvidia_commands import _load_mix1_weights

    path = tmp_path / "workloads" / "slice" / "mix1-weights.json"
    path.parent.mkdir(parents=True)
    body = _weights({"F1": 0.5, "F2": 0.5})
    extra = {**body, "marks": {**body["marks"], "128|64": {"F1": 1.0}}}
    path.write_text(json.dumps(extra), encoding="utf-8")
    with pytest.raises(ValueError, match="marks must be exactly"):
        _load_mix1_weights(tmp_path)
    missing = {**body, "marks": {k: v for k, v in body["marks"].items() if k != "4096|512"}}
    path.write_text(json.dumps(missing), encoding="utf-8")
    with pytest.raises(ValueError, match="marks must be exactly"):
        _load_mix1_weights(tmp_path)
    bad_sum = {**body, "marks": {**body["marks"], "64|32": {"F1": 0.5, "F2": 0.6}}}
    path.write_text(json.dumps(bad_sum), encoding="utf-8")
    with pytest.raises(ValueError, match="sum to"):
        _load_mix1_weights(tmp_path)
    near = {**body, "marks": {**body["marks"], "64|32": {"F1": 0.5, "F2": 0.5 + 5e-10}}}
    path.write_text(json.dumps(near), encoding="utf-8")
    assert _load_mix1_weights(tmp_path) == near


def test_cap_cal_prepared_bundle_failing_weights_is_skipped() -> None:
    """Review M2: the prepared-bundle search skips a weights-failing bundle."""
    equal = _weights({"F1": 0.5, "F2": 0.5})
    # Alphabetically first TRAIN bundle, skewed outside the 4-sigma band: skipped.
    bad = _real_bundle("a-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11", {m: ["F1"] * 36 + ["F2"] * 4 for m in MIX1})
    good = _real_bundle("b-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed13", {m: ["F1", "F2"] for m in MIX1})
    _, fp = select_cap_cal_prompt_pool({bad.run_id: bad, good.run_id: good}, "main7b", mix1_weights=equal)
    assert fp["source_ref"] == good.run_id
    assert fp["distribution_rule"] == "UNIFORM_4_MARK_MIX1_FAMILY_WEIGHTED"
    # Control: an unskewed bundle under the first name wins, so the skip above is due to the weights.
    good_a = _real_bundle(bad.run_id, {m: ["F1", "F2"] for m in MIX1})
    _, fp_first = select_cap_cal_prompt_pool(
        {good_a.run_id: good_a, good.run_id: good}, "main7b", mix1_weights=equal
    )
    assert fp_first["source_ref"] == bad.run_id
    # None qualifies: every prepared bundle fails the weights check.
    bad2 = _real_bundle("c-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed17", {m: ["F2"] * 36 + ["F1"] * 4 for m in MIX1})
    with pytest.raises(ValueError, match="no construct-valid CAP-CAL prompt pool.*family weights"):
        select_cap_cal_prompt_pool({bad.run_id: bad, bad2.run_id: bad2}, "main7b", mix1_weights=equal)
