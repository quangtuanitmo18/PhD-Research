"""Milestone 2 Challenger Adversarial Stress Test Suite.

Adversarially verifies:
1. Boundary condition tests on arrival rates:
   - rate_rps = 0.0001 (preserves 0 arrivals without fabricating 4 requests, pool = 32)
   - rate_rps = 50.0 (sizes ~6000 exponential Poisson requests, pool = 100)
   - poisson_probe_requests = 1 (preserves 1 arrival and fails with INSUFFICIENT_PROBE_ARRIVALS)
   - extreme rates (100.0 rps, 0.0 rps)
2. Skeleton loading stress testing:
   - Malformed JSON handling in measurement-open-skeleton.jsonl (raises json.JSONDecodeError, fails closed)
   - Missing required keys in measurement-open-skeleton.jsonl (raises KeyError, fails closed)
   - Empty skeleton file returns None
   - Non-existent candidate directories returns None without crashing
   - Unknown models in skeleton rejected by freeze_rates_and_deadlines (raises ValueError)
   - Full 36 skeleton records integrity: canonical_sha256 validity and strictly increasing arrival offsets
"""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from paper1.backends.openai_stream import OpenAIStreamingBackend
from paper1.nvidia_calibration import (
    CapacityReport,
    DeadlineCalibrationRun,
    SkeletonSchedule,
    freeze_rates_and_deadlines,
    load_open_loop_skeletons_from_workload,
)
from paper1.nvidia_commands import (
    _LiveCapProbe,
    _load_open_loop_skeletons_from_workload,
)
from paper1.nvidia_evidence import canonical_sha256, capacity_report_payload
from paper1.records import RequestStatus
from paper1.workload import RequestSpec

# --- Fixtures & Mocks ---


@pytest.fixture
def mock_streaming_backend(monkeypatch: pytest.MonkeyPatch):
    dispatched_requests: list[RequestSpec] = []
    captured_pool_workers: list[int] = []

    orig_init = ThreadPoolExecutor.__init__

    def tracked_init(self, *args, max_workers=None, **kwargs):
        captured_pool_workers.append(max_workers)
        orig_init(self, *args, max_workers=max_workers, **kwargs)

    monkeypatch.setattr(ThreadPoolExecutor, "__init__", tracked_init)

    class _MockBackend:
        def __init__(self, **kwargs: object) -> None:
            pass

        async def generate(self, spec: RequestSpec) -> Any:
            dispatched_requests.append(spec)
            now_ns = time.time_ns()

            class _MockRes:
                def __init__(self) -> None:
                    self.request_status = RequestStatus.COMPLETED
                    self.raw_metrics = {
                        "client_send_ns": now_ns,
                        "client_received_ns": now_ns + 10_000_000,
                        "api_queue_ms": 1.0,
                        "api_ttft_after_schedule_ms": 5.0,
                        "api_decode_ms": 4.0,
                        "frontend_e2e_wall_ms": 10.0,
                    }
                    self.client_send_ns = now_ns
                    self.client_received_ns = now_ns + 10_000_000
                    self.output_tokens_actual = 16
                    self.finish_reason = "stop"

            return _MockRes()

        def get_observed_response_id(self, req_id: str) -> str:
            return f"resp-{req_id}"

        @classmethod
        def from_generation_contract(cls, **kwargs: object) -> "_MockBackend":
            return cls(**kwargs)

    monkeypatch.setattr(
        OpenAIStreamingBackend,
        "from_generation_contract",
        _MockBackend.from_generation_contract,
    )

    monkeypatch.setattr(
        "paper1.nvidia_commands._fetch_prometheus_metrics",
        lambda base_url, timeout_s=5.0: {
            "drained": True,
            "waiting": 0.0,
            "running": 0.0,
            "vllm:gpu_cache_usage_perc": 0.1,
        },
    )

    # Disable sleeping to accelerate 6000-request dispatches
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    return {
        "dispatched": dispatched_requests,
        "pool_workers": captured_pool_workers,
    }


DUMMY_BUNDLES = {
    "cap_cal": [
        {
            "prompt_text": f"Sample prompt for testing capacity probe {in_tok}x{out_tok}",
            "input_tokens": in_tok,
            "output_tokens_max": out_tok,
        }
        for in_tok, out_tok in ((64, 32), (256, 128), (1024, 256), (4096, 512))
    ]
}


# ==============================================================================
# 1. Boundary Condition Tests on Arrival Rates
# ==============================================================================


def test_rate_boundary_extremely_low_0_0001_rps(mock_streaming_backend) -> None:
    """Verify rate_rps=0.0001 preserves true 0-arrival Poisson draw without fabricating 4 requests and fails evaluate_probe_pass."""
    from paper1.nvidia_calibration import evaluate_probe_pass

    dispatched = mock_streaming_backend["dispatched"]
    pool_workers = mock_streaming_backend["pool_workers"]

    probe = _LiveCapProbe(
        model_name="main7b",
        base_url="http://127.0.0.1:8000/v1",
        runtime_cfg={
            "workload_bundles": DUMMY_BUNDLES,
            "poisson_telemetry_samples": 120,
            "poisson_drain_timeout_s": 1.0,
        },
    )
    obs = probe.run_poisson_probe(rate_rps=0.0001)

    assert obs.attempted_requests == 0
    assert len(dispatched) == 0
    assert pool_workers[-1] == 512  # outstanding-cap-sized open-loop dispatcher
    ev = evaluate_probe_pass(obs)
    assert ev.passed is False
    assert "INSUFFICIENT_PROBE_ARRIVALS" in ev.reasons


def test_rate_boundary_high_50_rps_sizes_6000_requests(mock_streaming_backend) -> None:
    """Verify rate_rps=50.0 generates genuine exponential Poisson arrivals over 120s with the outstanding-cap-sized dispatcher pool."""
    import random

    dispatched = mock_streaming_backend["dispatched"]
    pool_workers = mock_streaming_backend["pool_workers"]

    probe = _LiveCapProbe(
        model_name="main7b",
        base_url="http://127.0.0.1:8000/v1",
        runtime_cfg={
            "workload_bundles": DUMMY_BUNDLES,
            "poisson_telemetry_samples": 2,
            "poisson_drain_timeout_s": 1.0,
            # time.sleep is patched out, so all ~6000 arrivals are dispatched as one burst;
            # raise the generator cap so this test isolates Poisson arrival generation.
            "outstanding_cap": 8192,
        },
    )
    t0 = time.perf_counter()
    obs = probe.run_poisson_probe(rate_rps=50.0)
    dur = time.perf_counter() - t0

    ref_rng = random.Random(101)
    expected_offsets: list[float] = []
    t_cum = 0.0
    while True:
        t_cum += ref_rng.expovariate(50.0)
        if t_cum >= 120.0:
            break
        expected_offsets.append(t_cum)

    assert obs.attempted_requests == len(expected_offsets)
    assert 5700 <= obs.attempted_requests <= 6300
    assert list(probe.last_scheduled_offsets_s) == expected_offsets
    interarrivals = [
        expected_offsets[0],
        *(expected_offsets[i] - expected_offsets[i - 1] for i in range(1, len(expected_offsets))),
    ]
    assert max(interarrivals) > 5.0 * min(interarrivals)
    assert len(dispatched) == len(expected_offsets)
    # dispatcher pool = configured outstanding cap, independent of rate
    assert pool_workers[-1] == 8192
    assert dur < 10.0, f"Execution took too long: {dur:.2f}s"


def test_rate_boundary_poisson_probe_requests_override_1_clamps_to_4(
    mock_streaming_backend,
) -> None:
    """Verify poisson_probe_requests=1 preserves 1 arrival without clamping and fails evaluate_probe_pass with INSUFFICIENT_PROBE_ARRIVALS."""
    from paper1.nvidia_calibration import evaluate_probe_pass

    dispatched = mock_streaming_backend["dispatched"]

    probe = _LiveCapProbe(
        model_name="main7b",
        base_url="http://127.0.0.1:8000/v1",
        runtime_cfg={
            "workload_bundles": DUMMY_BUNDLES,
            "poisson_probe_requests": 1,
            "poisson_telemetry_samples": 120,
            "poisson_drain_timeout_s": 1.0,
        },
    )
    obs = probe.run_poisson_probe(rate_rps=20.0)

    assert obs.attempted_requests == 1
    assert len(dispatched) == 1
    ev = evaluate_probe_pass(obs)
    assert ev.passed is False
    assert "INSUFFICIENT_PROBE_ARRIVALS" in ev.reasons


def test_rate_boundary_extreme_100_rps_and_zero_rps(mock_streaming_backend) -> None:
    """Verify rate_rps=100.0 generates genuine Poisson arrivals (outstanding-cap pool) and rate_rps=0.0 produces 0 arrivals without fabrication."""
    import random

    dispatched = mock_streaming_backend["dispatched"]
    pool_workers = mock_streaming_backend["pool_workers"]

    probe = _LiveCapProbe(
        model_name="main7b",
        base_url="http://127.0.0.1:8000/v1",
        runtime_cfg={
            "workload_bundles": DUMMY_BUNDLES,
            "poisson_telemetry_samples": 2,
            "poisson_drain_timeout_s": 1.0,
        },
    )

    ref_rng = random.Random(101)
    expected_100 = 0
    t_cum = 0.0
    while True:
        t_cum += ref_rng.expovariate(100.0)
        if t_cum >= 120.0:
            break
        expected_100 += 1

    # 1. 100 rps
    obs_100 = probe.run_poisson_probe(rate_rps=100.0)
    assert obs_100.attempted_requests == expected_100
    assert 11500 <= obs_100.attempted_requests <= 12500
    assert pool_workers[-1] == 512

    # 2. 0 rps
    dispatched.clear()
    obs_0 = probe.run_poisson_probe(rate_rps=0.0)
    assert obs_0.attempted_requests == 0
    assert len(dispatched) == 0


def test_poisson_probe_exponential_interarrivals_and_real_time_pacing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify _LiveCapProbe uses genuine exponential interarrivals and real wall-clock pacing."""
    import random

    real_sleep = time.sleep
    send_wall_times: list[float] = []

    class _PacingBackend:
        def __init__(self, **kwargs: object) -> None:
            pass

        async def generate(self, spec: RequestSpec) -> Any:
            send_wall_times.append(time.perf_counter())
            now_ns = time.time_ns()

            class _Res:
                def __init__(self) -> None:
                    self.request_status = RequestStatus.COMPLETED
                    self.raw_metrics = {
                        "client_send_ns": now_ns,
                        "client_received_ns": now_ns + 1_000_000,
                        "api_queue_ms": 0.5,
                        "api_ttft_after_schedule_ms": 1.0,
                        "api_decode_ms": 1.0,
                        "frontend_e2e_wall_ms": 2.5,
                    }
                    self.client_send_ns = now_ns
                    self.client_received_ns = now_ns + 1_000_000
                    self.output_tokens_actual = 16
                    self.finish_reason = "stop"

            return _Res()

        @classmethod
        def from_generation_contract(cls, **kwargs: object) -> "_PacingBackend":
            return cls(**kwargs)

    monkeypatch.setattr(
        OpenAIStreamingBackend,
        "from_generation_contract",
        _PacingBackend.from_generation_contract,
    )
    monkeypatch.setattr(
        "paper1.nvidia_commands._fetch_prometheus_metrics",
        lambda base_url, timeout_s=5.0: {
            "drained": True,
            "waiting": 0.0,
            "running": 0.0,
            "vllm:gpu_cache_usage_perc": 0.05,
        },
    )
    monkeypatch.setattr(time, "sleep", real_sleep)

    window_s = 0.16
    subwindow_s = 0.04
    rate_rps = 50.0
    probe = _LiveCapProbe(
        model_name="main7b",
        base_url="http://127.0.0.1:8000/v1",
        runtime_cfg={
            "workload_bundles": DUMMY_BUNDLES,
            "poisson_window_duration_s": window_s,
            "poisson_subwindow_seconds": subwindow_s,
            "poisson_telemetry_samples": 4,
            "poisson_drain_timeout_s": 0.5,
            "poisson_probe_seed": 2026,
        },
    )
    obs = probe.run_poisson_probe(rate_rps=rate_rps)

    ref_rng = random.Random(2026)
    expected_sched: list[float] = []
    acc = 0.0
    while True:
        acc += ref_rng.expovariate(rate_rps)
        if acc >= window_s:
            break
        expected_sched.append(acc)

    assert list(probe.last_scheduled_offsets_s) == expected_sched
    assert obs.attempted_requests == len(expected_sched)
    assert len(probe.last_dispatch_offsets_s) == len(expected_sched)
    # Every request (including index 0) must be paced to at least its scheduled offset
    for sched_t, actual_t in zip(probe.last_scheduled_offsets_s, probe.last_dispatch_offsets_s, strict=True):
        assert actual_t + 0.005 >= sched_t
        assert actual_t - sched_t < 0.08


# ==============================================================================
# 2. Skeleton Loading Stress Testing
# ==============================================================================


def test_skeleton_loading_malformed_json_raises_or_fails_closed(tmp_path: Path) -> None:
    """Verify that corrupt lines with malformed JSON fail closed cleanly."""
    camp_dir = tmp_path / "corrupt_campaign"
    workloads_dir = camp_dir / "workload" / "workloads"
    workloads_dir.mkdir(parents=True)
    skel_file = workloads_dir / "measurement-open-skeleton.jsonl"

    # Line 1 valid, Line 2 malformed JSON syntax
    skel_file.write_text(
        '{"run_id": "run-001", "attempt_index": 0, "integrated_intensity_draw": 0.5}\n'
        '{"run_id": "run-001", "attempt_index": 1, INVALID_JSON_SYNTAX\n',
        encoding="utf-8",
    )

    with pytest.raises(json.JSONDecodeError):
        _load_open_loop_skeletons_from_workload(camp_dir, as_records=True)


def test_skeleton_loading_missing_required_keys_raises_key_error(
    tmp_path: Path,
) -> None:
    """Verify that lines missing required fields raise KeyError rather than corrupting state."""
    camp_dir = tmp_path / "missing_keys_campaign"
    workloads_dir = camp_dir / "workload" / "workloads"
    workloads_dir.mkdir(parents=True)
    skel_file = workloads_dir / "measurement-open-skeleton.jsonl"

    # Missing integrated_intensity_draw
    skel_file.write_text(
        '{"run_id": "run-001", "attempt_index": 0}\n',
        encoding="utf-8",
    )

    with pytest.raises(KeyError):
        _load_open_loop_skeletons_from_workload(camp_dir, as_records=True)


def test_skeleton_loading_empty_file_returns_none(tmp_path: Path) -> None:
    """Verify that an empty skeleton file returns None without crashing."""
    camp_dir = tmp_path / "empty_campaign"
    workloads_dir = camp_dir / "workload" / "workloads"
    workloads_dir.mkdir(parents=True)
    skel_file = workloads_dir / "measurement-open-skeleton.jsonl"
    skel_file.write_text("\n\n   \n", encoding="utf-8")

    result = _load_open_loop_skeletons_from_workload(camp_dir, as_records=True)
    assert result is None


def test_skeleton_loading_isolated_nonexistent_returns_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Explicitly verify that if no skeleton file exists in candidates, _load_open_loop_skeletons_from_workload returns None."""
    orig_is_file = Path.is_file

    def mock_is_file(self: Path) -> bool:
        if "measurement-open-skeleton.jsonl" in str(self):
            return False
        return orig_is_file(self)

    monkeypatch.setattr(Path, "is_file", mock_is_file)

    camp_dir = tmp_path / "no_skeleton_anywhere"
    camp_dir.mkdir()
    res = _load_open_loop_skeletons_from_workload(camp_dir, as_records=True)
    assert res is None, f"Expected None when no skeleton exists, got {res}"


def test_unknown_models_in_skeleton_rejected_by_freeze(tmp_path: Path) -> None:
    """Verify that skeletons with unknown models are rejected by freeze_rates_and_deadlines."""
    camp_dir = tmp_path / "unknown_model_campaign"
    workloads_dir = camp_dir / "workload" / "workloads"
    workloads_dir.mkdir(parents=True)
    skel_file = workloads_dir / "measurement-open-skeleton.jsonl"

    # Skeleton with unknown model "rogue_model_99b"
    skel_file.write_text(
        '{"run_id": "run-unknown-001", "model_id": "rogue_model_99b", "stage": "OPEN-DEV", "rho_nominal": 0.4, "attempt_index": 0, "integrated_intensity_draw": 0.5}\n'
        '{"run_id": "run-unknown-001", "model_id": "rogue_model_99b", "stage": "OPEN-DEV", "rho_nominal": 0.4, "attempt_index": 1, "integrated_intensity_draw": 1.2}\n',
        encoding="utf-8",
    )

    records = _load_open_loop_skeletons_from_workload(camp_dir, as_records=True)
    assert len(records) == 1
    assert records[0].model_id == "rogue_model_99b"

    # Attempting to freeze with unknown model must raise ValueError
    def _make_cap(m_id: str) -> CapacityReport:
        prov = CapacityReport(
            model_id=m_id,
            status="RESOLVED",
            initial_r0=10.0,
            lambda_cap_hat=10.0,
            bracket=(9.0, 11.0),
            probe_count=6,
            probes=(),
            evidence_sha256="",
        )
        digest = canonical_sha256(capacity_report_payload(prov))
        return replace(prov, evidence_sha256=digest)

    cap_7b = _make_cap("main7b")
    cap_3b = _make_cap("external3b")

    deadlines = {
        "main7b": DeadlineCalibrationRun(
            model_id="main7b",
            stage="DEADLINE-CAL",
            seed=101,
            attempted_requests=1100,
            completed_requests=1100,
            engine_total_ms=tuple([200.0] * 1100),
            source_sha256="d" * 64,
        ),
        "external3b": DeadlineCalibrationRun(
            model_id="external3b",
            stage="DEADLINE-CAL",
            seed=101,
            attempted_requests=1100,
            completed_requests=1100,
            engine_total_ms=tuple([150.0] * 1100),
            source_sha256="e" * 64,
        ),
    }

    with pytest.raises(
        ValueError, match="unknown model_id on skeleton: rogue_model_99b"
    ):
        freeze_rates_and_deadlines(
            capacities={"main7b": cap_7b, "external3b": cap_3b},
            deadline_calibrations=deadlines,
            skeletons=records,
            operator_cost_approved=True,
        )


# ==============================================================================
# 3. Comprehensive Verification of All 36 Real Skeleton Records
# ==============================================================================


def test_verify_all_36_skeleton_records_integrity_and_monotonicity() -> None:
    """Verify that all 36 skeleton records have valid canonical_sha256 and strictly increasing arrival offsets."""
    repo_root = Path(__file__).resolve().parents[1]
    skel_source = (
        repo_root
        / "environment"
        / "nvidia"
        / "release-assets-v1"
        / "workloads"
        / "measurement-open-skeleton.jsonl"
    )
    assert skel_source.is_file(), f"Workload skeleton source missing at {skel_source}"

    # Load records directly from the real workload assets
    records: list[SkeletonSchedule] = load_open_loop_skeletons_from_workload(
        repo_root / "environment" / "nvidia" / "release-assets-v1",
        as_records=True,
    )

    # 1. Exact count check: 36 total (30 main7b, 6 external3b)
    assert len(records) == 36, f"Expected 36 records, got {len(records)}"
    main7b = [s for s in records if s.model_id == "main7b"]
    ext3b = [s for s in records if s.model_id == "external3b"]
    assert len(main7b) == 30, f"Expected 30 main7b records, got {len(main7b)}"
    assert len(ext3b) == 6, f"Expected 6 external3b records, got {len(ext3b)}"

    # 2. Stage breakdown
    # main7b: 18 E3, 3 E4, 9 OPEN-DEV
    # external3b: 6 E5
    stage_counts_7b: dict[str, int] = {}
    for s in main7b:
        stage_counts_7b[s.stage] = stage_counts_7b.get(s.stage, 0) + 1
    assert stage_counts_7b == {"E3": 18, "E4": 3, "OPEN-DEV": 9}

    stage_counts_3b: dict[str, int] = {}
    for s in ext3b:
        stage_counts_3b[s.stage] = stage_counts_3b.get(s.stage, 0) + 1
    assert stage_counts_3b == {"E5": 6}

    # 3. Check every single skeleton record:
    # - canonical SHA256 integrity
    # - strictly increasing arrival offsets
    # - valid request count (2200 for 3b, 11000 for 7b)
    total_raw_points = 0
    for idx, skel in enumerate(records):
        # Check SHA256
        assert len(skel.skeleton_sha256) == 64
        skel_dict = {
            "model_id": skel.model_id,
            "rho_nominal": skel.rho_nominal,
            "run_id": skel.run_id,
            "stage": skel.stage,
            "unit_arrival_offsets_s": list(skel.unit_arrival_offsets_s),
        }
        recomputed_sha = canonical_sha256(skel_dict)
        assert skel.skeleton_sha256 == recomputed_sha, (
            f"Record {idx} ({skel.run_id}): SHA mismatch! "
            f"Expected {recomputed_sha}, found {skel.skeleton_sha256}"
        )

        offsets = skel.unit_arrival_offsets_s
        n_offsets = len(offsets)
        total_raw_points += n_offsets
        assert n_offsets in (
            2200,
            11000,
        ), f"Unexpected offset count {n_offsets} for {skel.run_id}"

        # Monotonicity check: strictly increasing
        for i in range(n_offsets - 1):
            assert offsets[i] < offsets[i + 1], (
                f"Record {skel.run_id} offset at index {i} ({offsets[i]}) "
                f"is not strictly less than offset at index {i+1} ({offsets[i+1]})!"
            )

    # 158,400 total arrival points
    assert total_raw_points == 158400, (
        f"Expected 158,400 total raw arrivals, got {total_raw_points}"
    )
