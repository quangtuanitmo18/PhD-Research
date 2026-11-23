"""Focused regression and contract tests for T5 warm-up clock and schedule pacing."""

from __future__ import annotations

import asyncio
import hashlib
import json
import socket
import threading
import time
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from paper1.backends.base import BackendResult
from paper1.backends.openai_stream import OpenAIStreamingBackend
from paper1.nvidia_campaign import plan_cell_warmup
from paper1.nvidia_contract import ArrivalMode, expand_runs, load_campaign
from paper1.nvidia_runtime import (
    BudgetExceededError,
    NvidiaRuntime,
    WarmupConvergenceError,
    WarmupTimeoutError,
    verify_warmup_result,
)
from paper1.nvidia_workload import (
    AssetBuildConfig,
    PromptSpecRecord,
    ScheduleManifest,
    SnapshotFile,
    SnapshotPath,
    WorkloadBundle,
    build_assets,
    freeze_schedules,
)
from paper1.pilot_workload import canonical_json_bytes
from paper1.records import MetricQualification, RequestStatus
from paper1.workload import RequestSpec
from tests.test_nvidia_evidence import _build_valid_upstream_and_main_manifest
from tests.test_nvidia_runtime import FakeMonotonicClock, _make_valid_release_file

ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN_PATH = ROOT / "configs" / "nvidia-campaign-v1.toml"


class _FixtureTokenizer:
    """Deterministic synthetic tokenizer fixture for offline schedule freeze tests."""

    def apply_chat_template(self, messages: list[dict[str, str]], **kwargs: object) -> list[int]:
        assert kwargs.get("tools") is None
        assert kwargs.get("add_generation_prompt") is True
        return list(range(4 + len(messages[0]["content"].split())))


class _ForbiddenManifestTokenizer:
    """Sentinel class to prove production freeze/collect never instantiates classes named in manifest.json."""

    instantiated = False

    def __init__(self) -> None:
        type(self).instantiated = True

    def apply_chat_template(self, messages: list[dict[str, str]], **kwargs: object) -> list[int]:
        return list(range(4 + len(messages[0]["content"].split())))


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_synthetic_snapshot(root: Path, model_id: str) -> SnapshotPath:
    snap = root / model_id
    snap.mkdir(parents=True, exist_ok=True)
    files = {
        "tokenizer.json": b'{"fixture":true}\n',
        "LICENSE": b"Synthetic fixture license.\n",
        "REVISION": b"synthetic-fixture-v1\n",
    }
    for name, content in files.items():
        (snap / name).write_bytes(content)
    return SnapshotPath(
        path=snap,
        tokenizer=_FixtureTokenizer(),
        provenance_kind="SYNTHETIC_FIXTURE",
        revision="synthetic-fixture-v1",
        files=(
            SnapshotFile("tokenizer.json", "TOKENIZER_INPUT", _sha256_file(snap / "tokenizer.json")),
            SnapshotFile("LICENSE", "LICENSE", _sha256_file(snap / "LICENSE")),
            SnapshotFile("REVISION", "REVISION", _sha256_file(snap / "REVISION")),
        ),
    )


@pytest.fixture(scope="module")
def frozen_schedule_bundle(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """Build and freeze a complete WARMUP+MEASUREMENT schedule via freeze_schedules()."""
    base = tmp_path_factory.mktemp("t5-warmup-frozen-schedules")
    source_root = base / "source"
    source_root.mkdir()
    (source_root / "harness.py").write_text("VALUE = 1\n", encoding="utf-8")
    campaign = load_campaign(CAMPAIGN_PATH)
    asset_cfg = AssetBuildConfig(
        campaign=campaign,
        source_root=source_root,
        source_allowlist=("harness.py",),
        tokenizer_label="synthetic-test-fixture-not-qwen-evidence",
    )
    snapshots = {
        model_id: _make_synthetic_snapshot(base / "snapshots", model_id)
        for model_id in ("main7b", "external3b")
    }
    asset_manifest = build_assets(asset_cfg, snapshots, base / "published-assets")
    lambda_caps = {"main7b": 250.0, "external3b": 250.0}
    sched_manifest: ScheduleManifest = freeze_schedules(
        asset_manifest,
        lambda_caps,
        base / "frozen-schedules",
        synthetic_tokenizers={
            "main7b": _FixtureTokenizer(),
            "external3b": _FixtureTokenizer(),
        },
    )
    rows_by_phase_run: dict[tuple[str, str], list[dict[str, Any]]] = {}
    with sched_manifest.schedule_path.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            rows_by_phase_run.setdefault((row["phase"], row["run_id"]), []).append(row)
    return {
        "campaign": campaign,
        "runs": expand_runs(campaign),
        "asset_manifest": asset_manifest,
        "schedule_manifest": sched_manifest,
        "lambda_caps": lambda_caps,
        "rows_by_phase_run": rows_by_phase_run,
    }


def _make_workload_bundle(
    run_id: str,
    cell_id: str = "C2",
    count: int = 440,
    model_id: str = "main7b",
) -> WorkloadBundle:
    prompts = tuple(
        PromptSpecRecord(
            request_id=f"{run_id}-warmup-{idx:05d}",
            prompt_id=f"prompt-{idx % 8}",
            prompt_text=f"Warmup contract test prompt {idx}",
            input_tokens=64,
            output_tokens_max=16,
            generation_mode="FIXED_LENGTH",
        )
        for idx in range(count)
    )
    return WorkloadBundle(
        run_id=run_id,
        model_id=model_id,
        cell_id=cell_id,
        phase="MEASUREMENT",
        generation_mode="FIXED_LENGTH",
        prompts=prompts,
        warmup_prompts=prompts,
    )


def _make_runtime_context(tmp_path: Path, campaign_id: str) -> tuple[Path, dict[str, Any], dict[str, Any], dict[str, Any]]:
    release_path = _make_valid_release_file(tmp_path)
    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        campaign_id
    )
    auth = {
        "manifest_sha256": main_manifest["manifest_sha256"],
        "run_scope": campaign_id,
        "max_seconds": 3600.0,
        "max_usd": 50.0,
    }
    return release_path, main_manifest, approvals, auth


class _HighBacklogHTTPServer(ThreadingHTTPServer):
    request_queue_size = 128


def _start_loopback_http_server_or_skip(
    handler_cls: type[BaseHTTPRequestHandler],
) -> tuple[ThreadingHTTPServer, threading.Thread, int]:
    """Start a real loopback TCP HTTP server or explicitly skip as BLOCKED (never fall back to in-memory)."""
    try:
        httpd = _HighBacklogHTTPServer(("127.0.0.1", 0), handler_cls)
    except OSError as exc:
        pytest.skip(
            "BLOCKED (TCP loopback acceptance gate NOT satisfied): "
            f"cannot bind loopback TCP socket on 127.0.0.1 ({exc})"
        )
    port = int(httpd.server_address[1])
    srv_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    srv_thread.start()
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1.0):
            pass
    except OSError as exc:
        httpd.shutdown()
        httpd.server_close()
        srv_thread.join(timeout=2.0)
        pytest.skip(
            "BLOCKED (TCP loopback acceptance gate NOT satisfied): "
            f"cannot connect over loopback TCP socket on 127.0.0.1:{port} ({exc})"
        )
    return httpd, srv_thread, port


def _require_loopback_tcp_or_skip() -> None:
    """Fail-fast preflight check that real loopback TCP bind+connect is available, else skip as BLOCKED."""
    httpd, srv_thread, _port = _start_loopback_http_server_or_skip(BaseHTTPRequestHandler)
    httpd.shutdown()
    httpd.server_close()
    srv_thread.join(timeout=2.0)


def test_epoch_invariance_with_prior_campaign_usage(
    tmp_path: Path,
    frozen_schedule_bundle: dict[str, Any],
) -> None:
    """Origins 1000.0 and 10_000_000.0 + prior usage 17.0s produce identical relative schedule dispatch."""
    runs = frozen_schedule_bundle["runs"]
    sched_manifest: ScheduleManifest = frozen_schedule_bundle["schedule_manifest"]
    lambda_caps: dict[str, float] = frozen_schedule_bundle["lambda_caps"]
    e3_run = next(r for r in runs if r.stage == "E3" and r.model_id == "main7b")
    warmup_rows = frozen_schedule_bundle["rows_by_phase_run"][("WARMUP", e3_run.run_id)]
    expected_offsets = [float(r["scheduled_offset_s"]) for r in warmup_rows[:200]]

    def _run_with_origin(initial_epoch: float, label: str) -> tuple[dict[str, Any], list[float]]:
        sub = tmp_path / label
        sub.mkdir(parents=True, exist_ok=True)
        cid = f"p1-nv-epoch-{label}"
        release_path, main_manifest, approvals, auth = _make_runtime_context(sub, cid)
        fake_clock = FakeMonotonicClock(initial=initial_epoch)
        send_rel_times: list[float] = []

        class _DeterministicBackend:
            async def generate(self, spec: RequestSpec) -> BackendResult:
                now_s = fake_clock()
                send_rel_times.append(now_s - (initial_epoch + 17.0))
                s_ns = int(now_s * 1_000_000_000)
                return BackendResult(
                    request_id=spec.request_id,
                    content="tok",
                    input_tokens=spec.expected_input_tokens,
                    output_tokens_actual=spec.output_tokens_max,
                    raw_metrics={
                        "queue_time": 0.001,
                        "prefill_time": 0.002,
                        "decode_time": 0.007,
                        "waiting": 0.0,
                    },
                    client_send_ns=s_ns,
                    client_first_token_ns=s_ns + 3_000_000,
                    client_received_ns=s_ns + 10_000_000,
                    finish_reason="length",
                    request_status=RequestStatus.COMPLETED,
                    metric_qualification=MetricQualification.UNQUALIFIED_SERVER,
                    censored=False,
                    error_type=None,
                )

        bundle = _make_workload_bundle(e3_run.run_id, e3_run.cell_id)
        rt = NvidiaRuntime(
            campaign_id=cid,
            root_dir=sub / "root",
            release_manifest=release_path,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            authorization=auth,
            clock=fake_clock,
            stream_backend=_DeterministicBackend(),
            workload_bundles={e3_run.run_id: bundle, e3_run.cell_id: bundle},
            concrete_schedules={
                "WARMUP": {
                    "manifest_path": str(sched_manifest.manifest_path),
                    "manifest_sha256": sched_manifest.manifest_sha256,
                }
            },
        )
        # Advance 17.0s of prior campaign usage before warm-up starts
        fake_clock.advance(17.0)
        assert rt.watchdog.sync_clock() == pytest.approx(17.0)

        wp = plan_cell_warmup(e3_run, lambda_cap=lambda_caps[e3_run.model_id])
        res = rt.run_warmup(e3_run.run_id, wp)
        return res, send_rel_times

    res_1k, sends_1k = _run_with_origin(1000.0, "origin-1k")
    res_10m, sends_10m = _run_with_origin(10_000_000.0, "origin-10m")

    assert res_1k["phase_origin_mono_s"] == pytest.approx(1017.0)
    assert res_10m["phase_origin_mono_s"] == pytest.approx(10_000_017.0)
    assert res_1k["campaign_elapsed_before_s"] == pytest.approx(17.0)
    assert res_10m["campaign_elapsed_before_s"] == pytest.approx(17.0)
    # Changed 2026-11-23 by the signed warm-up note W-e: the warm-up ends at its fixed length
    # warmup_min = 200 (before the note, W0 kept going 200 -> 250 -> 300 -> 350 and "converged" at 350).
    assert res_1k["warmup_completed"] == res_10m["warmup_completed"] == 200
    assert res_1k["converged"] is True
    assert res_10m["converged"] is True
    assert res_1k["unsent_count"] == res_10m["unsent_count"] == 240
    assert res_1k["unsent_reason"] == res_10m["unsent_reason"] == "CONVERGED"

    obs_1k = res_1k["dispatch_observations"]
    obs_10m = res_10m["dispatch_observations"]
    assert len(obs_1k) == len(obs_10m) == 200
    assert sends_1k == pytest.approx(expected_offsets, abs=1e-9)
    assert sends_10m == pytest.approx(expected_offsets, abs=1e-9)

    for idx in range(200):
        assert obs_1k[idx]["planned_offset_s"] == pytest.approx(expected_offsets[idx], abs=1e-9)
        assert obs_1k[idx]["actual_send_offset_s"] == pytest.approx(
            obs_10m[idx]["actual_send_offset_s"], abs=1e-9
        )
        assert obs_1k[idx]["actual_send_offset_s"] == pytest.approx(expected_offsets[idx], abs=1e-9)
        assert obs_1k[idx]["completion_offset_s"] == pytest.approx(
            obs_10m[idx]["completion_offset_s"], abs=1e-9
        )
        assert obs_1k[idx]["dispatch_lag_s"] == pytest.approx(0.0, abs=1e-9)
        assert obs_10m[idx]["dispatch_lag_s"] == pytest.approx(0.0, abs=1e-9)

    wins_1k = res_1k["windows"]
    wins_10m = res_10m["windows"]
    assert len(wins_1k) == len(wins_10m) == 4
    for w1, w2 in zip(wins_1k, wins_10m, strict=True):
        assert w1["completions"] == w2["completions"] == 50
        assert w1["first_completion_offset_s"] == pytest.approx(
            w2["first_completion_offset_s"], abs=1e-9
        )
        assert w1["last_completion_offset_s"] == pytest.approx(
            w2["last_completion_offset_s"], abs=1e-9
        )
        assert w1["window_span_s"] == pytest.approx(w2["window_span_s"], abs=1e-8)
        assert w1["rps"] == pytest.approx(49.0 / float(w1["window_span_s"]), abs=1e-9)
        assert w1["rps"] == pytest.approx(w2["rps"], rel=1e-7, abs=1e-7)

    assert res_1k["phase_elapsed_s"] == pytest.approx(res_10m["phase_elapsed_s"], abs=1e-9)
    assert res_1k["phase_elapsed_s"] >= expected_offsets[-1] - 1e-9
    assert res_10m["phase_elapsed_s"] >= expected_offsets[-1] - 1e-9
    assert res_1k["campaign_elapsed_after_s"] == pytest.approx(
        17.0 + float(res_1k["phase_elapsed_s"]), abs=1e-9
    )
    assert res_10m["campaign_elapsed_after_s"] == pytest.approx(
        17.0 + float(res_10m["phase_elapsed_s"]), abs=1e-9
    )


def test_real_clock_positive_warmup_schedule(tmp_path: Path) -> None:
    """Real clock positive warm-up: 200 requests at 20 rps synthetic uniform timer schedule."""
    cid = "p1-nv-real-clock-pos"
    release_path, main_manifest, approvals, auth = _make_runtime_context(tmp_path, cid)
    config = load_campaign(CAMPAIGN_PATH)
    e3_run = next(r for r in expand_runs(config) if r.stage == "E3" and r.model_id == "main7b")
    bundle = _make_workload_bundle(e3_run.run_id, e3_run.cell_id)

    sends: list[float] = []
    send_lock = threading.Lock()

    class _RealClockCpuBackend:
        async def generate(self, spec: RequestSpec) -> BackendResult:
            t_mono = time.monotonic()
            with send_lock:
                sends.append(t_mono)
            s_ns = time.monotonic_ns()
            return BackendResult(
                request_id=spec.request_id,
                content="tok",
                input_tokens=spec.expected_input_tokens,
                output_tokens_actual=spec.output_tokens_max,
                raw_metrics={
                    "queue_time": 0.001,
                    "prefill_time": 0.001,
                    "decode_time": 0.003,
                    "waiting": 0.0,
                },
                client_send_ns=s_ns,
                client_first_token_ns=s_ns + 1_000_000,
                client_received_ns=s_ns + 5_000_000,
                finish_reason="length",
                request_status=RequestStatus.COMPLETED,
                metric_qualification=MetricQualification.UNQUALIFIED_SERVER,
                censored=False,
                error_type=None,
            )

    rt = NvidiaRuntime(
        campaign_id=cid,
        root_dir=tmp_path / "root-real-pos",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        clock=time.monotonic,
        stream_backend=_RealClockCpuBackend(),
        workload_bundles={e3_run.run_id: bundle, e3_run.cell_id: bundle},
    )
    wp = {
        **plan_cell_warmup(e3_run, lambda_cap=50.0),
        "warmup_rate_rps": 20.0,
        "arrival_rate_rps": 20.0,
        "warmup_timeout_s": 20.0,
        "synthetic_timer_fixture": True,
        "arrival_offsets_s": [idx * 0.05 for idx in range(220)],
    }
    result = rt.run_warmup(e3_run.run_id, wp)

    # Required assertions in the timer-fixture test; sends is recorded at backend entry.
    assert sends[49] - sends[0] >= 2.40
    assert sends[199] - sends[0] >= 9.90
    assert result["warmup_completed"] >= 200
    assert result["converged"] is True
    assert result["schedule_source"] == "SYNTHETIC_TIMER_FIXTURE"
    assert result["synthetic_timer_fixture"] is True
    assert len(result["dispatch_observations"]) >= 200
    for idx in range(200):
        obs = result["dispatch_observations"][idx]
        assert obs["planned_offset_s"] == pytest.approx(idx * 0.05, abs=1e-9)
        assert obs["actual_send_offset_s"] >= obs["planned_offset_s"] - 1e-4
        assert obs["dispatch_lag_s"] == pytest.approx(
            obs["actual_send_offset_s"] - obs["planned_offset_s"], abs=1e-6
        )


def test_frozen_warmup_offsets_and_identity(
    tmp_path: Path,
    frozen_schedule_bundle: dict[str, Any],
) -> None:
    """Frozen WARMUP schedule preserves nonuniform offsets and rejects wrong/missing identity before dispatch."""
    runs = frozen_schedule_bundle["runs"]
    sched_manifest: ScheduleManifest = frozen_schedule_bundle["schedule_manifest"]
    lambda_caps: dict[str, float] = frozen_schedule_bundle["lambda_caps"]
    e4_run = next(r for r in runs if r.stage == "E4" and r.model_id == "main7b")
    e4_rows = frozen_schedule_bundle["rows_by_phase_run"][("WARMUP", e4_run.run_id)]
    expected_e4_offsets_400 = [float(r["scheduled_offset_s"]) for r in e4_rows[:400]]
    # Verify frozen Poisson offsets are genuinely nonuniform (not i/rate)
    diffs = [expected_e4_offsets_400[i + 1] - expected_e4_offsets_400[i] for i in range(20)]
    assert max(diffs) - min(diffs) > 1e-4

    cid = "p1-nv-frozen-identity"
    release_path, main_manifest, approvals, auth = _make_runtime_context(tmp_path, cid)
    fake_clock = FakeMonotonicClock(initial=2500.0)
    dispatched_ids: list[str] = []

    class _RecordingBackend:
        async def generate(self, spec: RequestSpec) -> BackendResult:
            dispatched_ids.append(spec.request_id)
            s_ns = int(fake_clock() * 1_000_000_000)
            return BackendResult(
                request_id=spec.request_id,
                content="tok",
                input_tokens=spec.expected_input_tokens,
                output_tokens_actual=spec.output_tokens_max,
                raw_metrics={
                    "queue_time": 0.001,
                    "prefill_time": 0.002,
                    "decode_time": 0.005,
                    "waiting": 0.0,
                },
                client_send_ns=s_ns,
                client_first_token_ns=s_ns + 2_000_000,
                client_received_ns=s_ns + 8_000_000,
                finish_reason="length",
                request_status=RequestStatus.COMPLETED,
                metric_qualification=MetricQualification.UNQUALIFIED_SERVER,
                censored=False,
                error_type=None,
            )

    bundle = _make_workload_bundle(e4_run.run_id, e4_run.cell_id)
    rt_ok = NvidiaRuntime(
        campaign_id=cid,
        root_dir=tmp_path / "root-ok",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        clock=fake_clock,
        stream_backend=_RecordingBackend(),
        workload_bundles={e4_run.run_id: bundle, e4_run.cell_id: bundle},
        concrete_schedules={
            "WARMUP": {
                "manifest_path": str(sched_manifest.manifest_path),
                "manifest_sha256": sched_manifest.manifest_sha256,
            }
        },
    )
    wp_e4 = plan_cell_warmup(e4_run, lambda_cap=lambda_caps[e4_run.model_id])
    # Changed 2026-11-23 by the signed warm-up note W-e: the frozen Poisson schedule of E4 seed11, which
    # under W0 "honestly reported non-convergence at 400 completions" (the W1 finding, pinned here before
    # anyone read it as a defect), now ends at its fixed length warmup_min = 200 and passes.
    res_e4 = rt_ok.run_warmup(e4_run.run_id, wp_e4)
    assert isinstance(res_e4, Mapping)
    assert res_e4["schedule_source"] == "FROZEN_WARMUP_SCHEDULE"
    assert res_e4["schedule_manifest_sha256"] == sched_manifest.manifest_sha256
    manifest_json = json.loads(sched_manifest.manifest_path.read_text(encoding="utf-8"))
    assert (
        res_e4["run_schedule_sha256"]
        == manifest_json["run_schedule_sha256"]["WARMUP"][e4_run.run_id]
    )
    assert res_e4["schedule_mapping"] == "E4_WARMUP_STEADY_0_6"
    assert res_e4["planned_count"] == 440
    assert res_e4["warmup_completed"] == 200
    assert res_e4["dispatched_count"] == 200
    assert res_e4["unsent_count"] == 240
    assert res_e4["unsent_reason"] == "CONVERGED"
    assert res_e4["converged"] is True
    assert len(res_e4["windows"]) == 4
    obs_list = res_e4["dispatch_observations"]
    assert len(obs_list) == 200
    assert [o["planned_offset_s"] for o in obs_list] == pytest.approx(
        expected_e4_offsets_400[:200], abs=1e-9
    )
    assert [o["request_id"] for o in obs_list] == [
        f"{e4_run.run_id}-warmup-{idx:05d}" for idx in range(200)
    ]
    assert dispatched_ids == [f"{e4_run.run_id}-warmup-{idx:05d}" for idx in range(200)]

    # Verify locked E4 seed29 converges cleanly at checkpoint 200 with verified frozen schedule
    e4_seed29 = next(
        r for r in runs if r.stage == "E4" and r.model_id == "main7b" and r.run_id.endswith("-seed29")
    )
    e4_s29_rows = frozen_schedule_bundle["rows_by_phase_run"][("WARMUP", e4_seed29.run_id)]
    expected_s29_offsets = [float(r["scheduled_offset_s"]) for r in e4_s29_rows[:200]]
    bundle_s29 = _make_workload_bundle(e4_seed29.run_id, e4_seed29.cell_id)
    dispatched_ids.clear()
    fake_clock = FakeMonotonicClock(initial=2700.0)
    rt_s29 = NvidiaRuntime(
        campaign_id=cid,
        root_dir=tmp_path / "root-ok-s29",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        clock=fake_clock,
        stream_backend=_RecordingBackend(),
        workload_bundles={e4_seed29.run_id: bundle_s29, e4_seed29.cell_id: bundle_s29},
        concrete_schedules={
            "WARMUP": {
                "manifest_path": str(sched_manifest.manifest_path),
                "manifest_sha256": sched_manifest.manifest_sha256,
            }
        },
    )
    wp_s29 = plan_cell_warmup(e4_seed29, lambda_cap=lambda_caps[e4_seed29.model_id])
    res_s29 = rt_s29.run_warmup(e4_seed29.run_id, wp_s29)
    assert res_s29["schedule_source"] == "FROZEN_WARMUP_SCHEDULE"
    assert res_s29["schedule_manifest_sha256"] == sched_manifest.manifest_sha256
    assert (
        res_s29["run_schedule_sha256"]
        == manifest_json["run_schedule_sha256"]["WARMUP"][e4_seed29.run_id]
    )
    assert res_s29["schedule_mapping"] == "E4_WARMUP_STEADY_0_6"
    assert res_s29["planned_count"] == 440
    assert res_s29["dispatched_count"] == 200
    assert res_s29["unsent_count"] == 240
    assert res_s29["unsent_reason"] == "CONVERGED"
    assert [o["planned_offset_s"] for o in res_s29["dispatch_observations"][:200]] == pytest.approx(
        expected_s29_offsets, abs=1e-9
    )
    with pytest.raises(WarmupConvergenceError, match="dispatch_observations"):
        verify_warmup_result(
            {k: v for k, v in res_s29.items() if k != "dispatch_observations"},
            wp_s29,
        )
    for missing_sha_key in ("schedule_manifest_sha256", "run_schedule_sha256"):
        with pytest.raises(WarmupConvergenceError, match=missing_sha_key):
            verify_warmup_result({**res_s29, missing_sha_key: None}, wp_s29)

    # Counterexample 1: Missing WARMUP schedule reference must fail closed before any dispatch
    dispatched_ids.clear()
    rt_missing = NvidiaRuntime(
        campaign_id=cid,
        root_dir=tmp_path / "root-missing",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        clock=FakeMonotonicClock(initial=3000.0),
        stream_backend=_RecordingBackend(),
        workload_bundles={e4_run.run_id: bundle, e4_run.cell_id: bundle},
    )
    with pytest.raises(WarmupConvergenceError, match="WARMUP"):
        rt_missing.run_warmup(e4_run.run_id, wp_e4)
    assert dispatched_ids == []

    # Counterexample 2: Wrong or missing manifest_sha256 must fail closed before any dispatch
    for bad_desc in (
        {"manifest_path": str(sched_manifest.manifest_path)},
        {"manifest_path": str(sched_manifest.manifest_path), "manifest_sha256": "0" * 64},
    ):
        dispatched_ids.clear()
        rt_bad_sha = NvidiaRuntime(
            campaign_id=cid,
            root_dir=tmp_path / f"root-bad-sha-{len(bad_desc)}",
            release_manifest=release_path,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            authorization=auth,
            clock=FakeMonotonicClock(initial=3000.0),
            stream_backend=_RecordingBackend(),
            workload_bundles={e4_run.run_id: bundle, e4_run.cell_id: bundle},
            concrete_schedules={"WARMUP": bad_desc},
        )
        with pytest.raises(WarmupConvergenceError, match="SHA-256|manifest_sha256|WARMUP"):
            rt_bad_sha.run_warmup(e4_run.run_id, wp_e4)
        assert dispatched_ids == []

    # Counterexample 3: Tampered schedule row (wrong mapping E4_MEASUREMENT_PIECEWISE_0_2_1_0 or wrong model)
    tampered_dir = tmp_path / "tampered-schedule"
    tampered_dir.mkdir(parents=True, exist_ok=True)
    tampered_sched_path = tampered_dir / "concrete-open-loop-schedules.jsonl"
    tampered_hasher = hashlib.sha256()
    with tampered_sched_path.open("wb") as out_f:
        for r in e4_rows:
            bad_row = {**r, "schedule_mapping": "E4_MEASUREMENT_PIECEWISE_0_2_1_0"}
            encoded = canonical_json_bytes(bad_row)
            out_f.write(encoded)
            tampered_hasher.update(encoded)
    tampered_manifest = {
        **manifest_json,
        "schedule_sha256": _sha256_file(tampered_sched_path),
        "run_schedule_sha256": {
            **manifest_json["run_schedule_sha256"],
            "WARMUP": {
                **manifest_json["run_schedule_sha256"]["WARMUP"],
                e4_run.run_id: tampered_hasher.hexdigest(),
            },
        },
    }
    tampered_manifest_path = tampered_dir / "manifest.json"
    tampered_manifest_path.write_text(
        json.dumps(tampered_manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    dispatched_ids.clear()
    rt_bad_map = NvidiaRuntime(
        campaign_id=cid,
        root_dir=tmp_path / "root-bad-map",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        clock=FakeMonotonicClock(initial=3000.0),
        stream_backend=_RecordingBackend(),
        workload_bundles={e4_run.run_id: bundle, e4_run.cell_id: bundle},
        concrete_schedules={
            "WARMUP": {
                "manifest_path": str(tampered_manifest_path),
                "manifest_sha256": _sha256_file(tampered_manifest_path),
            }
        },
    )
    with pytest.raises(WarmupConvergenceError, match="E4_WARMUP_STEADY_0_6|schedule_mapping"):
        rt_bad_map.run_warmup(e4_run.run_id, wp_e4)
    assert dispatched_ids == []

    # Counterexample 4: Non-contiguous/out-of-order attempt_index, wrong model_id, non-monotonic offset,
    # wrong request_id, or missing run_schedule_sha256["WARMUP"][run_id] must fail closed before dispatch
    for case_name, row_mutator, omit_run_sha, match_re in (
        (
            "bad-attempt-idx",
            lambda idx, r: {**r, "attempt_index": idx + 2} if idx == 0 else r,
            False,
            "attempt_index",
        ),
        (
            "bad-model-id",
            lambda idx, r: {**r, "model_id": "external3b"} if idx == 0 else r,
            False,
            "model_id",
        ),
        (
            "bad-request-id",
            lambda idx, r: {**r, "request_id": "wrong-run-warmup-00000"} if idx == 0 else r,
            False,
            "request_id",
        ),
        (
            "missing-run-sha",
            lambda _idx, r: r,
            True,
            "run_schedule_sha256",
        ),
    ):
        case_dir = tmp_path / f"tampered-{case_name}"
        case_dir.mkdir(parents=True, exist_ok=True)
        case_sched_path = case_dir / "concrete-open-loop-schedules.jsonl"
        case_hasher = hashlib.sha256()
        with case_sched_path.open("wb") as out_f:
            for idx, r in enumerate(e4_rows):
                mut_r = row_mutator(idx, r)
                encoded = canonical_json_bytes(mut_r)
                out_f.write(encoded)
                case_hasher.update(encoded)
        warmup_sha_dict = dict(manifest_json["run_schedule_sha256"]["WARMUP"])
        if omit_run_sha:
            warmup_sha_dict.pop(e4_run.run_id, None)
        else:
            warmup_sha_dict[e4_run.run_id] = case_hasher.hexdigest()
        case_manifest = {
            **manifest_json,
            "schedule_sha256": _sha256_file(case_sched_path),
            "run_schedule_sha256": {
                **manifest_json["run_schedule_sha256"],
                "WARMUP": warmup_sha_dict,
            },
        }
        case_manifest_path = case_dir / "manifest.json"
        case_manifest_path.write_text(
            json.dumps(case_manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        dispatched_ids.clear()
        rt_bad_case = NvidiaRuntime(
            campaign_id=cid,
            root_dir=tmp_path / f"root-{case_name}",
            release_manifest=release_path,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            authorization=auth,
            clock=FakeMonotonicClock(initial=3000.0),
            stream_backend=_RecordingBackend(),
            workload_bundles={e4_run.run_id: bundle, e4_run.cell_id: bundle},
            concrete_schedules={
                "WARMUP": {
                    "manifest_path": str(case_manifest_path),
                    "manifest_sha256": _sha256_file(case_manifest_path),
                }
            },
        )
        with pytest.raises(WarmupConvergenceError, match=match_re):
            rt_bad_case.run_warmup(e4_run.run_id, wp_e4)
        assert dispatched_ids == []

    # Counterexample 5 (Blocker 2): Raw {"rows": [...]} or {"entries": [...]} without manifest_path + manifest_sha256
    # must fail closed before any dispatch and must never be accepted as FROZEN_WARMUP_SCHEDULE
    for raw_key in ("rows", "entries"):
        dispatched_ids.clear()
        rt_unverified_rows = NvidiaRuntime(
            campaign_id=cid,
            root_dir=tmp_path / f"root-unverified-{raw_key}",
            release_manifest=release_path,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            authorization=auth,
            clock=FakeMonotonicClock(initial=3000.0),
            stream_backend=_RecordingBackend(),
            workload_bundles={e4_seed29.run_id: bundle_s29, e4_seed29.cell_id: bundle_s29},
            concrete_schedules={"WARMUP": {raw_key: e4_s29_rows}},
        )
        with pytest.raises(WarmupConvergenceError, match="WARMUP"):
            rt_unverified_rows.run_warmup(e4_seed29.run_id, wp_s29)
        assert dispatched_ids == []


def test_e2_refills_first_available_slot(tmp_path: Path) -> None:
    """Closed-loop E2 warm-up refills the first available slot immediately without a wave barrier."""
    cid = "p1-nv-e2-refill"
    release_path, main_manifest, approvals, auth = _make_runtime_context(tmp_path, cid)
    config = load_campaign(CAMPAIGN_PATH)
    e2_run = next(
        r for r in expand_runs(config) if r.arrival_mode == ArrivalMode.CLOSED_LOOP and r.client_concurrency == 4
    )
    bundle = _make_workload_bundle(e2_run.run_id, e2_run.cell_id)

    event_lock = threading.Lock()
    send_times: dict[int, float] = {}
    done_times: dict[int, float] = {}

    class _StaggeredE2Backend:
        async def generate(self, spec: RequestSpec) -> BackendResult:
            idx = int(spec.request_id.rsplit("-", 1)[-1].lstrip("a"))
            t_start = time.monotonic()
            with event_lock:
                send_times[idx] = t_start
            # Request 0 finishes fast (12ms); requests 1, 2, 3 take 90ms; subsequent requests take 2ms
            if idx == 0:
                await asyncio.sleep(0.012)
            elif idx in {1, 2, 3}:
                await asyncio.sleep(0.090)
            else:
                await asyncio.sleep(0.002)
            t_end = time.monotonic()
            with event_lock:
                done_times[idx] = t_end
            s_ns = int(t_start * 1_000_000_000)
            e_ns = int(t_end * 1_000_000_000)
            return BackendResult(
                request_id=spec.request_id,
                content="tok",
                input_tokens=spec.expected_input_tokens,
                output_tokens_actual=spec.output_tokens_max,
                raw_metrics={
                    "queue_time": 0.001,
                    "prefill_time": 0.001,
                    "decode_time": 0.003,
                    "waiting": 0.0,
                },
                client_send_ns=s_ns,
                client_first_token_ns=s_ns + 1_000_000,
                client_received_ns=e_ns,
                finish_reason="length",
                request_status=RequestStatus.COMPLETED,
                metric_qualification=MetricQualification.UNQUALIFIED_SERVER,
                censored=False,
                error_type=None,
            )

    rt = NvidiaRuntime(
        campaign_id=cid,
        root_dir=tmp_path / "root-e2-refill",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        clock=time.monotonic,
        stream_backend=_StaggeredE2Backend(),
        workload_bundles={e2_run.run_id: bundle, e2_run.cell_id: bundle},
    )
    wp = plan_cell_warmup(e2_run, lambda_cap=10.0)
    res = rt.run_warmup(e2_run.run_id, wp)
    assert res["converged"] is True
    assert res["warmup_completed"] >= 200
    # Request 4 must be dispatched right after Request 0 completes (~12ms), while 1, 2, 3 are still running (~90ms)
    assert send_times[4] >= done_times[0] - 1e-4
    assert send_times[4] < done_times[1] - 0.030
    assert send_times[4] < done_times[2] - 0.030
    assert send_times[4] < done_times[3] - 0.030


def test_deadline_and_remaining_budget_bound_dispatch(tmp_path: Path) -> None:
    """Offsets crossing phase deadline or remaining campaign budget are never dispatched; prior usage is retained."""
    cid = "p1-nv-deadline-bound"
    release_path, main_manifest, approvals, auth = _make_runtime_context(tmp_path, cid)
    config = load_campaign(CAMPAIGN_PATH)
    e3_run = next(r for r in expand_runs(config) if r.stage == "E3" and r.model_id == "main7b")
    bundle = _make_workload_bundle(e3_run.run_id, e3_run.cell_id)

    # Case A: Phase deadline (0.10s) bounds dispatch while preserving 17.0s prior campaign usage
    clock_a = FakeMonotonicClock(initial=5000.0)
    dispatched_a: list[int] = []

    class _BackendA:
        async def generate(self, spec: RequestSpec) -> BackendResult:
            idx = int(spec.request_id.rsplit("-", 1)[-1].lstrip("a"))
            dispatched_a.append(idx)
            s_ns = int(clock_a() * 1_000_000_000)
            return BackendResult(
                request_id=spec.request_id,
                content="tok",
                input_tokens=spec.expected_input_tokens,
                output_tokens_actual=spec.output_tokens_max,
                raw_metrics={"queue_time": 0.001, "prefill_time": 0.001, "decode_time": 0.003},
                client_send_ns=s_ns,
                client_first_token_ns=s_ns + 1_000_000,
                client_received_ns=s_ns + 5_000_000,
                finish_reason="length",
                request_status=RequestStatus.COMPLETED,
                metric_qualification=MetricQualification.UNQUALIFIED_SERVER,
                censored=False,
                error_type=None,
            )

    rt_a = NvidiaRuntime(
        campaign_id=cid,
        root_dir=tmp_path / "root-deadline-a",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        clock=clock_a,
        stream_backend=_BackendA(),
        workload_bundles={e3_run.run_id: bundle, e3_run.cell_id: bundle},
    )
    clock_a.advance(17.0)
    assert rt_a.watchdog.sync_clock() == pytest.approx(17.0)

    offsets = [0.0, 0.02, 0.04] + [0.50 + i * 0.10 for i in range(197)]
    wp_a = {
        **plan_cell_warmup(e3_run, lambda_cap=10.0),
        "warmup_timeout_s": 0.10,
        "synthetic_timer_fixture": True,
        "arrival_offsets_s": offsets,
    }
    with pytest.raises(WarmupTimeoutError) as exc_a:
        rt_a.run_warmup(e3_run.run_id, wp_a)

    assert dispatched_a == [0, 1, 2]
    ev_a = getattr(exc_a.value, "warmup_evidence", None) or rt_a.last_warmup_result
    assert isinstance(ev_a, Mapping)
    assert ev_a["dispatched_count"] == 3
    assert ev_a["completed_count"] == 3
    assert ev_a["unsent_count"] == len(offsets) - 3
    assert ev_a["unsent_reason"] == "PHASE_DEADLINE_EXCEEDED"
    assert ev_a["campaign_elapsed_before_s"] == pytest.approx(17.0)
    assert ev_a["campaign_elapsed_after_s"] >= 17.04

    # Case B: Remaining campaign budget (max_seconds=17.05 after 17.0s usage -> 0.05s remaining) bounds dispatch
    clock_b = FakeMonotonicClock(initial=9000.0)
    dispatched_b: list[int] = []

    class _BackendB:
        async def generate(self, spec: RequestSpec) -> BackendResult:
            idx = int(spec.request_id.rsplit("-", 1)[-1].lstrip("a"))
            dispatched_b.append(idx)
            s_ns = int(clock_b() * 1_000_000_000)
            return BackendResult(
                request_id=spec.request_id,
                content="tok",
                input_tokens=spec.expected_input_tokens,
                output_tokens_actual=spec.output_tokens_max,
                raw_metrics={"queue_time": 0.001, "prefill_time": 0.001, "decode_time": 0.003},
                client_send_ns=s_ns,
                client_first_token_ns=s_ns + 1_000_000,
                client_received_ns=s_ns + 5_000_000,
                finish_reason="length",
                request_status=RequestStatus.COMPLETED,
                metric_qualification=MetricQualification.UNQUALIFIED_SERVER,
                censored=False,
                error_type=None,
            )

    rt_b = NvidiaRuntime(
        campaign_id=cid,
        root_dir=tmp_path / "root-deadline-b",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization={**auth, "max_seconds": 17.05},
        clock=clock_b,
        stream_backend=_BackendB(),
        workload_bundles={e3_run.run_id: bundle, e3_run.cell_id: bundle},
    )
    clock_b.advance(17.0)
    assert rt_b.watchdog.sync_clock() == pytest.approx(17.0)
    assert rt_b.watchdog.remaining_seconds() == pytest.approx(0.05)

    wp_b = {
        **plan_cell_warmup(e3_run, lambda_cap=10.0),
        "warmup_timeout_s": 10.0,
        "synthetic_timer_fixture": True,
        "arrival_offsets_s": offsets,
    }
    with pytest.raises((WarmupTimeoutError, BudgetExceededError)):
        rt_b.run_warmup(e3_run.run_id, wp_b)

    assert dispatched_b == [0, 1, 2]
    ev_b = rt_b.last_warmup_result
    assert isinstance(ev_b, Mapping)
    assert ev_b["dispatched_count"] == 3
    assert ev_b["unsent_count"] == len(offsets) - 3
    assert ev_b["unsent_reason"] == "CAMPAIGN_BUDGET_EXCEEDED"


def test_warmup_failure_retains_all_dispatched_outcomes(tmp_path: Path) -> None:
    """Timeout/cancellation retains completed, cancelled, and unresolved in-flight outcomes separately."""
    cid = "p1-nv-failure-accounting"
    release_path, main_manifest, approvals, auth = _make_runtime_context(tmp_path, cid)
    config = load_campaign(CAMPAIGN_PATH)
    e3_run = next(r for r in expand_runs(config) if r.stage == "E3" and r.model_id == "main7b")
    bundle = _make_workload_bundle(e3_run.run_id, e3_run.cell_id)

    release_stuck = threading.Event()

    class _MixedOutcomeBackend:
        async def generate(self, spec: RequestSpec) -> BackendResult:
            idx = int(spec.request_id.rsplit("-", 1)[-1].lstrip("a"))
            s_ns = time.monotonic_ns()
            if idx == 0:
                return BackendResult(
                    request_id=spec.request_id,
                    content="tok",
                    input_tokens=spec.expected_input_tokens,
                    output_tokens_actual=spec.output_tokens_max,
                    raw_metrics={"queue_time": 0.001, "prefill_time": 0.001, "decode_time": 0.002},
                    client_send_ns=s_ns,
                    client_first_token_ns=s_ns + 1_000_000,
                    client_received_ns=s_ns + 4_000_000,
                    finish_reason="length",
                    request_status=RequestStatus.COMPLETED,
                    metric_qualification=MetricQualification.UNQUALIFIED_SERVER,
                    censored=False,
                    error_type=None,
                )
            if idx == 1:
                return BackendResult(
                    request_id=spec.request_id,
                    content="",
                    input_tokens=None,
                    output_tokens_actual=None,
                    raw_metrics={},
                    client_send_ns=s_ns,
                    client_first_token_ns=None,
                    client_received_ns=s_ns + 2_000_000,
                    finish_reason=None,
                    request_status=RequestStatus.CANCELLED,
                    metric_qualification=MetricQualification.CLIENT_ONLY,
                    censored=True,
                    error_type="CancelledError",
                )
            # Request 2 blocks past the warmup deadline and cancellation grace window
            release_stuck.wait(timeout=1.5)
            return BackendResult(
                request_id=spec.request_id,
                content="",
                input_tokens=None,
                output_tokens_actual=None,
                raw_metrics={},
                client_send_ns=s_ns,
                client_first_token_ns=None,
                client_received_ns=time.monotonic_ns(),
                finish_reason=None,
                request_status=RequestStatus.TIMED_OUT,
                metric_qualification=MetricQualification.CLIENT_ONLY,
                censored=True,
                error_type="TimeoutError",
            )

    rt = NvidiaRuntime(
        campaign_id=cid,
        root_dir=tmp_path / "root-fail-acc",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        clock=time.monotonic,
        stream_backend=_MixedOutcomeBackend(),
        workload_bundles={e3_run.run_id: bundle, e3_run.cell_id: bundle},
        cancel_grace_s=0.03,
        engine_quiescence_probe=lambda: False,
    )
    offsets = [0.0, 0.01, 0.02] + [0.50 + i * 0.05 for i in range(197)]
    wp = {
        **plan_cell_warmup(e3_run, lambda_cap=10.0),
        "warmup_timeout_s": 0.12,
        "synthetic_timer_fixture": True,
        "arrival_offsets_s": offsets,
    }
    try:
        with pytest.raises((WarmupTimeoutError, WarmupConvergenceError)):
            rt.run_warmup(e3_run.run_id, wp)
    finally:
        release_stuck.set()

    ev = rt.last_warmup_result
    assert isinstance(ev, Mapping)
    assert ev["dispatched_count"] == 3
    assert ev["completed_count"] == 1
    assert ev["cancelled_count"] == 1
    assert ev["unresolved_in_flight_count"] == 1
    assert ev["unsent_count"] == len(offsets) - 3
    obs_by_idx = {int(o["attempt_index"]): o for o in ev["dispatch_observations"]}
    assert set(obs_by_idx) == {0, 1, 2}
    assert obs_by_idx[0]["status"] == "COMPLETED"
    assert obs_by_idx[1]["status"] == "CANCELLED"
    assert obs_by_idx[2]["status"] == "UNRESOLVED_IN_FLIGHT"
    assert rt.watchdog.unsafe_unconfirmed_stop is True
    assert rt.watchdog.stop_confirmed is False


def test_local_http_sse_warmup_end_to_end(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    frozen_schedule_bundle: dict[str, Any],
) -> None:
    """End-to-end warm-up through OpenAIStreamingBackend over real loopback HTTP/SSE sockets."""
    import urllib.request

    server_lock = threading.Lock()
    received_requests: list[dict[str, Any]] = []
    server_mode = {"behavior": "ok"}

    def _serve_sse_post(
        raw_body: bytes,
        req_headers: dict[str, str],
        client_address: tuple[str, int] | None = None,
    ) -> tuple[int, bytes]:
        body_json = json.loads(raw_body.decode("utf-8"))
        norm_headers = {str(k).lower(): str(v) for k, v in req_headers.items()}
        req_id = (
            norm_headers.get("x-request-id")
            or norm_headers.get("x-paper1-request-id")
            or "unknown"
        )
        recv_mono = time.monotonic()
        with server_lock:
            received_requests.append(
                {
                    "request_id": req_id,
                    "recv_mono_s": recv_mono,
                    "max_tokens": body_json.get("max_tokens"),
                    "client_address": client_address,
                }
            )
            mode = server_mode["behavior"]

        if mode == "slow_timeout":
            time.sleep(0.20)

        if mode == "missing_usage":
            bad_chunk = {
                "id": f"chatcmpl-{req_id}",
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": {"content": "tok"}, "finish_reason": "length"}],
            }
            return 200, f"data: {json.dumps(bad_chunk)}\n\ndata: [DONE]\n\n".encode()

        max_tok = int(body_json.get("max_tokens") or 16)
        chunk1 = {
            "id": f"chatcmpl-{req_id}",
            "object": "chat.completion.chunk",
            "model": body_json.get("model", "main7b"),
            "choices": [{"index": 0, "delta": {"role": "assistant", "content": "tok"}, "finish_reason": None}],
        }
        chunk2 = {
            "id": f"chatcmpl-{req_id}",
            "object": "chat.completion.chunk",
            "model": body_json.get("model", "main7b"),
            "choices": [{"index": 0, "delta": {}, "finish_reason": "length"}],
            "usage": {
                "prompt_tokens": 64,
                "completion_tokens": max_tok,
                "total_tokens": 64 + max_tok,
            },
            "metrics": {  # vLLM 0.25.0 PerRequestTimingMetrics names (metric-names note M3)
                "queue_time_ms": 1.0,
                "time_to_first_token_ms": 1.0,
                "generation_time_ms": 3.0,
            },
        }
        payload = (
            f"data: {json.dumps(chunk1)}\n\n"
            f"data: {json.dumps(chunk2)}\n\n"
            "data: [DONE]\n\n"
        ).encode()
        return 200, payload

    class _SseHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length)
            code, payload = _serve_sse_post(
                raw_body,
                dict(self.headers),
                (str(self.client_address[0]), int(self.client_address[1])),
            )
            try:
                self.send_response(code)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(payload)
            except OSError:
                return

    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    orig_urlopen = urllib.request.urlopen
    httpd, srv_thread, port = _start_loopback_http_server_or_skip(_SseHandler)

    try:
        assert urllib.request.urlopen is orig_urlopen
        runs = frozen_schedule_bundle["runs"]
        asset_manifest = frozen_schedule_bundle["asset_manifest"]
        e3_run = next(r for r in runs if r.stage == "E3" and r.model_id == "main7b")

        # Freeze a fast schedule (lambda_cap=400.0 -> rho*lambda_cap >= 80 rps so 200 requests take ~2.5s)
        fast_sched = freeze_schedules(
            asset_manifest,
            {"main7b": 400.0, "external3b": 400.0},
            tmp_path / "fast-sse-schedules",
            synthetic_tokenizers={
                "main7b": _FixtureTokenizer(),
                "external3b": _FixtureTokenizer(),
            },
        )
        base_url = f"http://127.0.0.1:{port}/v1"
        backend = OpenAIStreamingBackend(
            base_url=base_url,
            model="main7b",
            api_key_env=None,
            send_request_id_header=True,
            vllm_mode=True,
            enforce_usage_and_length=True,
            timeout_s=5.0,
            use_http_sse=True,
        )
        cid = "p1-nv-http-sse-e2e"
        release_path, main_manifest, approvals, auth = _make_runtime_context(tmp_path, cid)
        bundle = _make_workload_bundle(e3_run.run_id, e3_run.cell_id)
        rt = NvidiaRuntime(
            campaign_id=cid,
            root_dir=tmp_path / "root-sse-ok",
            release_manifest=release_path,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            authorization=auth,
            clock=time.monotonic,
            stream_backend=backend,
            workload_bundles={e3_run.run_id: bundle, e3_run.cell_id: bundle},
            concrete_schedules={
                "WARMUP": {
                    "manifest_path": str(fast_sched.manifest_path),
                    "manifest_sha256": fast_sched.manifest_sha256,
                }
            },
        )
        wp = plan_cell_warmup(e3_run, lambda_cap=400.0)
        res = rt.run_warmup(e3_run.run_id, wp)

        assert res["converged"] is True
        assert res["warmup_completed"] >= 200
        assert res["schedule_source"] == "FROZEN_WARMUP_SCHEDULE"
        count_after_ok = len(received_requests)
        assert count_after_ok >= 200
        assert len(res["dispatch_observations"]) >= 200
        assert res["max_abs_dispatch_lag_s"] is not None

        # Separate negative transport test: missing usage metadata in SSE stream fails closed
        server_mode["behavior"] = "missing_usage"
        rt_bad = NvidiaRuntime(
            campaign_id=cid,
            root_dir=tmp_path / "root-sse-bad",
            release_manifest=release_path,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            authorization=auth,
            clock=time.monotonic,
            stream_backend=backend,
            workload_bundles={e3_run.run_id: bundle, e3_run.cell_id: bundle},
            concrete_schedules={
                "WARMUP": {
                    "manifest_path": str(fast_sched.manifest_path),
                    "manifest_sha256": fast_sched.manifest_sha256,
                }
            },
        )
        with pytest.raises(WarmupConvergenceError):
            rt_bad.run_warmup(e3_run.run_id, wp)
        assert rt_bad.last_warmup_result is not None
        assert rt_bad.last_warmup_result["dispatched_count"] >= 1
        assert rt_bad.last_warmup_result["failed_count"] >= 1
        count_after_bad = len(received_requests)
        assert count_after_bad > count_after_ok

        # Separate negative transport test: slow SSE response times out
        server_mode["behavior"] = "slow_timeout"
        rt_slow = NvidiaRuntime(
            campaign_id=cid,
            root_dir=tmp_path / "root-sse-slow",
            release_manifest=release_path,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            authorization=auth,
            clock=time.monotonic,
            stream_backend=backend,
            workload_bundles={e3_run.run_id: bundle, e3_run.cell_id: bundle},
            cancel_grace_s=0.02,
            concrete_schedules={
                "WARMUP": {
                    "manifest_path": str(fast_sched.manifest_path),
                    "manifest_sha256": fast_sched.manifest_sha256,
                }
            },
        )
        with pytest.raises(WarmupTimeoutError):
            rt_slow.run_warmup(e3_run.run_id, {**wp, "warmup_timeout_s": 0.06})
        assert rt_slow.last_warmup_result is not None
        assert rt_slow.last_warmup_result["dispatched_count"] >= 1
        assert (
            rt_slow.last_warmup_result["unresolved_in_flight_count"] >= 1
            or rt_slow.last_warmup_result["timed_out_count"] >= 1
        )
        assert len(received_requests) > count_after_bad
        assert all(
            r["client_address"] is not None
            and r["client_address"][0] == "127.0.0.1"
            and r["client_address"][1] > 0
            for r in received_requests
        )
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv_thread.join(timeout=2.0)


def test_in_memory_sse_warmup_transport_and_tcp_gate_skip_when_socket_blocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    frozen_schedule_bundle: dict[str, Any],
) -> None:
    """Keep in-memory SSE transport unit test separate and prove TCP acceptance tests skip as BLOCKED when sockets fail."""
    import io
    import urllib.error
    import urllib.request

    # 1. When TCP socket bind or connect is blocked, BOTH TCP acceptance tests MUST explicitly
    # report BLOCKED/skip and MUST NOT fall back to in-memory or falsely pass the gate.
    with monkeypatch.context() as mp_bind:
        def _blocked_bind(_self: object) -> None:
            raise PermissionError(1, "Operation not permitted")

        mp_bind.setattr(_HighBacklogHTTPServer, "server_bind", _blocked_bind)
        with pytest.raises(
            pytest.skip.Exception,
            match=r"BLOCKED \(TCP loopback acceptance gate NOT satisfied\): cannot bind loopback TCP socket",
        ):
            test_local_http_sse_warmup_end_to_end(
                tmp_path / "blocked-tcp-bind",
                mp_bind,
                frozen_schedule_bundle,
            )
        with pytest.raises(
            pytest.skip.Exception,
            match=r"BLOCKED \(TCP loopback acceptance gate NOT satisfied\): cannot bind loopback TCP socket",
        ):
            test_cli_freeze_and_collect_open_loop_warmup_schedule_end_to_end(
                tmp_path / "blocked-cli-tcp-bind",
                mp_bind,
                frozen_schedule_bundle,
            )

    with monkeypatch.context() as mp_conn:
        cleanup_events: list[str] = []

        class _BoundButUnconnectableServer:
            server_address = ("127.0.0.1", 18098)

            def __init__(self, *_args: object, **_kwargs: object) -> None:
                pass

            def serve_forever(self) -> None:
                return

            def shutdown(self) -> None:
                cleanup_events.append("shutdown")

            def server_close(self) -> None:
                cleanup_events.append("server_close")

        def _blocked_connect(*_args: object, **_kwargs: object) -> object:
            raise PermissionError(1, "Operation not permitted")

        mp_conn.setattr(
            f"{__name__}._HighBacklogHTTPServer",
            _BoundButUnconnectableServer,
        )
        mp_conn.setattr(socket, "create_connection", _blocked_connect)
        with pytest.raises(
            pytest.skip.Exception,
            match=r"BLOCKED \(TCP loopback acceptance gate NOT satisfied\): cannot connect over loopback TCP socket",
        ):
            test_local_http_sse_warmup_end_to_end(
                tmp_path / "blocked-tcp-conn",
                mp_conn,
                frozen_schedule_bundle,
            )
        assert cleanup_events == ["shutdown", "server_close"]
        cleanup_events.clear()
        with pytest.raises(
            pytest.skip.Exception,
            match=r"BLOCKED \(TCP loopback acceptance gate NOT satisfied\): cannot connect over loopback TCP socket",
        ):
            test_cli_freeze_and_collect_open_loop_warmup_schedule_end_to_end(
                tmp_path / "blocked-cli-tcp-conn",
                mp_conn,
                frozen_schedule_bundle,
            )
        assert cleanup_events == ["shutdown", "server_close"]

    # 2. Separate standalone in-memory SSE parser/transport unit test (does not substitute for TCP gate)
    runs = frozen_schedule_bundle["runs"]
    asset_manifest = frozen_schedule_bundle["asset_manifest"]
    e3_run = next(r for r in runs if r.stage == "E3" and r.model_id == "main7b")
    fast_sched = freeze_schedules(
        asset_manifest,
        {"main7b": 400.0, "external3b": 400.0},
        tmp_path / "in-memory-sse-schedules",
        synthetic_tokenizers={
            "main7b": _FixtureTokenizer(),
            "external3b": _FixtureTokenizer(),
        },
    )

    in_mem_requests: list[str] = []
    in_mem_mode = {"behavior": "ok"}
    lock = threading.Lock()

    class _InProcessHttpResponse(io.BytesIO):
        def __init__(self, status: int, body: bytes) -> None:
            super().__init__(body)
            self.status = status

    def _in_memory_urlopen(req: object, timeout: float | None = None) -> object:
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if not str(url).startswith("http://localhost:0/v1/chat/completions"):
            raise urllib.error.URLError("unexpected URL")
        raw_body = getattr(req, "data", None) or b"{}"
        body_json = json.loads(raw_body.decode("utf-8"))
        req_headers = (
            dict(req.header_items()) if hasattr(req, "header_items") else {}  # type: ignore[attr-defined]
        )
        norm_headers = {str(k).lower(): str(v) for k, v in req_headers.items()}
        req_id = (
            norm_headers.get("x-request-id")
            or norm_headers.get("x-paper1-request-id")
            or "unknown"
        )
        with lock:
            in_mem_requests.append(req_id)
            mode = in_mem_mode["behavior"]
        if mode == "missing_usage":
            bad_chunk = {
                "id": f"chatcmpl-{req_id}",
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": {"content": "tok"}, "finish_reason": "length"}],
            }
            return _InProcessHttpResponse(
                200, f"data: {json.dumps(bad_chunk)}\n\ndata: [DONE]\n\n".encode()
            )
        max_tok = int(body_json.get("max_tokens") or 16)
        chunk1 = {
            "id": f"chatcmpl-{req_id}",
            "object": "chat.completion.chunk",
            "model": body_json.get("model", "main7b"),
            "choices": [{"index": 0, "delta": {"role": "assistant", "content": "tok"}, "finish_reason": None}],
        }
        chunk2 = {
            "id": f"chatcmpl-{req_id}",
            "object": "chat.completion.chunk",
            "model": body_json.get("model", "main7b"),
            "choices": [{"index": 0, "delta": {}, "finish_reason": "length"}],
            "usage": {
                "prompt_tokens": 64,
                "completion_tokens": max_tok,
                "total_tokens": 64 + max_tok,
            },
            "metrics": {  # vLLM 0.25.0 PerRequestTimingMetrics names (metric-names note M3)
                "queue_time_ms": 1.0,
                "time_to_first_token_ms": 1.0,
                "generation_time_ms": 3.0,
            },
        }
        payload = (
            f"data: {json.dumps(chunk1)}\n\n"
            f"data: {json.dumps(chunk2)}\n\n"
            "data: [DONE]\n\n"
        ).encode()
        return _InProcessHttpResponse(200, payload)

    with monkeypatch.context() as mp_inmem:
        mp_inmem.setattr(urllib.request, "urlopen", _in_memory_urlopen)
        backend = OpenAIStreamingBackend(
            base_url="http://localhost:0/v1",
            model="main7b",
            api_key_env=None,
            send_request_id_header=True,
            vllm_mode=True,
            enforce_usage_and_length=True,
            timeout_s=5.0,
            use_http_sse=True,
        )
        cid = "p1-nv-inmem-sse-unit"
        release_path, main_manifest, approvals, auth = _make_runtime_context(tmp_path, cid)
        bundle = _make_workload_bundle(e3_run.run_id, e3_run.cell_id)
        rt = NvidiaRuntime(
            campaign_id=cid,
            root_dir=tmp_path / "root-inmem-ok",
            release_manifest=release_path,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            authorization=auth,
            clock=time.monotonic,
            stream_backend=backend,
            workload_bundles={e3_run.run_id: bundle, e3_run.cell_id: bundle},
            concrete_schedules={
                "WARMUP": {
                    "manifest_path": str(fast_sched.manifest_path),
                    "manifest_sha256": fast_sched.manifest_sha256,
                }
            },
        )
        wp = plan_cell_warmup(e3_run, lambda_cap=400.0)
        res = rt.run_warmup(e3_run.run_id, wp)
        assert res["converged"] is True
        assert res["warmup_completed"] >= 200
        assert len(in_mem_requests) >= 200

        in_mem_mode["behavior"] = "missing_usage"
        rt_bad = NvidiaRuntime(
            campaign_id=cid,
            root_dir=tmp_path / "root-inmem-bad",
            release_manifest=release_path,
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            authorization=auth,
            clock=time.monotonic,
            stream_backend=backend,
            workload_bundles={e3_run.run_id: bundle, e3_run.cell_id: bundle},
            concrete_schedules={
                "WARMUP": {
                    "manifest_path": str(fast_sched.manifest_path),
                    "manifest_sha256": fast_sched.manifest_sha256,
                }
            },
        )
        with pytest.raises(WarmupConvergenceError):
            rt_bad.run_warmup(e3_run.run_id, wp)
        assert rt_bad.last_warmup_result is not None
        assert rt_bad.last_warmup_result["failed_count"] >= 1



def test_window_rps_from_completion_timestamps_and_checkpoint_progression(
    tmp_path: Path,
) -> None:
    """Window RPS is computed from completion timestamps (49 / span), ordered by completion time, with 200..400 checkpoints."""
    cid = "p1-nv-win-rps-completion"
    release_path, main_manifest, approvals, auth = _make_runtime_context(tmp_path, cid)
    config = load_campaign(CAMPAIGN_PATH)
    e3_run = next(r for r in expand_runs(config) if r.stage == "E3" and r.model_id == "main7b")
    bundle = _make_workload_bundle(e3_run.run_id, e3_run.cell_id)

    # 1. Counterexample (Blocker 1): 0.49s vs 4.9s window spans (~10x / 90% change) with constant per-request latency
    # Case 1a: Windows 0, 1, 2 have 0.49s span (rps=100.0); Window 3 has 4.90s span (rps=10.0) -> 90% drift at 200;
    # Window 4 also has 4.90s span (rps=10.0) -> 0% drift between Windows 3 and 4 -> converges at checkpoint 250!
    def _build_alternating_offsets(window_spans: list[float]) -> list[float]:
        offsets: list[float] = []
        cursor = 0.0
        for w_idx, span in enumerate(window_spans):
            step = span / 49.0
            for j in range(50):
                offsets.append(cursor + j * step)
            cursor = offsets[-1] + (0.05 if w_idx < len(window_spans) - 1 else 0.0)
        return offsets

    offsets_250_conv = _build_alternating_offsets([0.49, 0.49, 0.49, 4.90, 4.90, 4.90, 4.90, 4.90])
    clock_1a = FakeMonotonicClock(initial=1000.0)

    class _ConstLatencyBackend1a:
        async def generate(self, spec: RequestSpec) -> BackendResult:
            s_ns = int(clock_1a() * 1_000_000_000)
            return BackendResult(
                request_id=spec.request_id,
                content="tok",
                input_tokens=spec.expected_input_tokens,
                output_tokens_actual=spec.output_tokens_max,
                raw_metrics={
                    "queue_time": 0.001,
                    "prefill_time": 0.002,
                    "decode_time": 0.007,
                    "waiting": 0.0,
                },
                client_send_ns=s_ns,
                client_first_token_ns=s_ns + 3_000_000,
                client_received_ns=s_ns + 10_000_000,
                finish_reason="length",
                request_status=RequestStatus.COMPLETED,
                metric_qualification=MetricQualification.UNQUALIFIED_SERVER,
                censored=False,
                error_type=None,
            )

    rt_1a = NvidiaRuntime(
        campaign_id=cid,
        root_dir=tmp_path / "root-1a",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        clock=clock_1a,
        stream_backend=_ConstLatencyBackend1a(),
        workload_bundles={e3_run.run_id: bundle, e3_run.cell_id: bundle},
    )
    wp_1a = {
        **plan_cell_warmup(e3_run, lambda_cap=50.0),
        "warmup_rate_rps": 20.0,
        "arrival_rate_rps": 20.0,
        "warmup_timeout_s": 120.0,
        "synthetic_timer_fixture": True,
        "arrival_offsets_s": offsets_250_conv,
    }
    res_1a = rt_1a.run_warmup(e3_run.run_id, wp_1a)
    # Changed 2026-11-23 by the signed warm-up note W-e: the warm-up ends at warmup_min = 200 whatever the
    # window drift (before the note it went on to 250 because w2 = 100 rps vs w3 = 10 rps drifted 90 %).
    # The window rates are still computed from completion timestamps (49 / span), which is what this
    # test is about, and the drift stays visible as a diagnostic.
    assert res_1a["converged"] is True
    assert res_1a["warmup_completed"] == 200
    assert res_1a["dispatched_count"] == 200
    assert len(res_1a["windows"]) == 4
    assert res_1a["windows"][2]["window_span_s"] == pytest.approx(0.49, abs=1e-9)
    assert res_1a["windows"][2]["rps"] == pytest.approx(100.0, abs=1e-6)
    assert res_1a["windows"][3]["window_span_s"] == pytest.approx(4.90, abs=1e-9)
    assert res_1a["windows"][3]["rps"] == pytest.approx(10.0, abs=1e-6)
    assert verify_warmup_result(res_1a, wp_1a)["relative_rps_drift"] == pytest.approx(0.9, abs=1e-6)

    # Case 1b: Alternating 0.49s and 4.90s spans across all 8 windows (400 completions out of 440 planned) must fail after checkpoint 400
    offsets_400_fail = _build_alternating_offsets(
        [0.49, 4.90, 0.49, 4.90, 0.49, 4.90, 0.49, 4.90, 0.49]
    )[:440]
    clock_1b = FakeMonotonicClock(initial=2000.0)

    class _ConstLatencyBackend1b:
        async def generate(self, spec: RequestSpec) -> BackendResult:
            s_ns = int(clock_1b() * 1_000_000_000)
            return BackendResult(
                request_id=spec.request_id,
                content="tok",
                input_tokens=spec.expected_input_tokens,
                output_tokens_actual=spec.output_tokens_max,
                raw_metrics={
                    "queue_time": 0.001,
                    "prefill_time": 0.002,
                    "decode_time": 0.007,
                    "waiting": 0.0,
                },
                client_send_ns=s_ns,
                client_first_token_ns=s_ns + 3_000_000,
                client_received_ns=s_ns + 10_000_000,
                finish_reason="length",
                request_status=RequestStatus.COMPLETED,
                metric_qualification=MetricQualification.UNQUALIFIED_SERVER,
                censored=False,
                error_type=None,
            )

    rt_1b = NvidiaRuntime(
        campaign_id=cid,
        root_dir=tmp_path / "root-1b",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        clock=clock_1b,
        stream_backend=_ConstLatencyBackend1b(),
        workload_bundles={e3_run.run_id: bundle, e3_run.cell_id: bundle},
    )
    wp_1b = {
        **wp_1a,
        "arrival_offsets_s": offsets_400_fail,
    }
    # Changed 2026-11-23 by the signed warm-up note W-e: alternating spans no longer run the warm-up to
    # 400 and fail it; it ends at warmup_min = 200 (before the note: non-convergence at 400).
    ev_1b = rt_1b.run_warmup(e3_run.run_id, wp_1b)
    assert ev_1b["converged"] is True
    assert ev_1b["warmup_completed"] == 200
    assert ev_1b["unsent_reason"] == "CONVERGED"
    assert len(ev_1b["windows"]) == 4

    # 2. Out-of-order completion timestamps & deterministic tie-break:
    # Request 49 (sent in window 0 at t=0.49s) finishes late at t=1.505s (inside window 2),
    # while Request 50 (sent at t=0.50s) finishes early at t=0.505s (completing window 0!).
    # If partitioned by send/attempt order, window 0 would end at 1.505s (span=1.50s, rps=32.67).
    # When partitioned strictly by completion_offset_s, window 0 ends at 0.505s (span=0.50s, rps=98.0),
    # and windows 2 and 3 both have span=0.49s (rps=100.0) -> converges at 200!
    offsets_ooo = [i * 0.01 for i in range(200)]
    clock_ooo = FakeMonotonicClock(initial=3000.0)

    class _OutOfOrderCompletionBackend:
        async def generate(self, spec: RequestSpec) -> BackendResult:
            idx = int(spec.request_id.rsplit("-", 1)[-1].lstrip("a"))
            s_ns = int(clock_ooo() * 1_000_000_000)
            # Request 49 takes 1.015s (completes at offset 0.49 + 1.015 = 1.505s, tying with request 150!)
            dur_ns = 1_015_000_000 if idx == 49 else 5_000_000
            return BackendResult(
                request_id=spec.request_id,
                content="tok",
                input_tokens=spec.expected_input_tokens,
                output_tokens_actual=spec.output_tokens_max,
                raw_metrics={
                    "queue_time": 0.001,
                    "prefill_time": 0.001,
                    "decode_time": 0.003,
                    "waiting": 0.0,
                },
                client_send_ns=s_ns,
                client_first_token_ns=s_ns + 1_000_000,
                client_received_ns=s_ns + dur_ns,
                finish_reason="length",
                request_status=RequestStatus.COMPLETED,
                metric_qualification=MetricQualification.UNQUALIFIED_SERVER,
                censored=False,
                error_type=None,
            )

    rt_ooo = NvidiaRuntime(
        campaign_id=cid,
        root_dir=tmp_path / "root-ooo",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        clock=clock_ooo,
        stream_backend=_OutOfOrderCompletionBackend(),
        workload_bundles={e3_run.run_id: bundle, e3_run.cell_id: bundle},
    )
    wp_ooo = {
        **wp_1a,
        "arrival_offsets_s": offsets_ooo,
    }
    res_ooo = rt_ooo.run_warmup(e3_run.run_id, wp_ooo)
    assert res_ooo["converged"] is True
    assert res_ooo["warmup_completed"] == 200
    # Window 0's 50th completion is attempt 50 (completed at 0.505s), NOT attempt 49 (completed at 1.505s)
    assert res_ooo["windows"][0]["first_completion_offset_s"] == pytest.approx(0.005, abs=1e-9)
    assert res_ooo["windows"][0]["last_completion_offset_s"] == pytest.approx(0.505, abs=1e-9)
    assert res_ooo["windows"][0]["window_span_s"] == pytest.approx(0.50, abs=1e-9)
    assert res_ooo["windows"][0]["rps"] == pytest.approx(98.0, abs=1e-6)

    # 3. Zero-span window (window_span_s == 0) must never report convergence
    offsets_zero_span = [0.0 for _ in range(400)]
    clock_zero = FakeMonotonicClock(initial=4000.0)

    class _ZeroSpanBackend:
        async def generate(self, spec: RequestSpec) -> BackendResult:
            s_ns = int(clock_zero() * 1_000_000_000)
            return BackendResult(
                request_id=spec.request_id,
                content="tok",
                input_tokens=spec.expected_input_tokens,
                output_tokens_actual=spec.output_tokens_max,
                raw_metrics={"queue_time": 0.001, "prefill_time": 0.001, "decode_time": 0.003, "waiting": 0.0},
                client_send_ns=s_ns,
                client_first_token_ns=s_ns + 1_000_000,
                client_received_ns=s_ns + 5_000_000,
                finish_reason="length",
                request_status=RequestStatus.COMPLETED,
                metric_qualification=MetricQualification.UNQUALIFIED_SERVER,
                censored=False,
                error_type=None,
            )

    rt_zero = NvidiaRuntime(
        campaign_id=cid,
        root_dir=tmp_path / "root-zero",
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=auth,
        clock=clock_zero,
        stream_backend=_ZeroSpanBackend(),
        workload_bundles={e3_run.run_id: bundle, e3_run.cell_id: bundle},
    )
    with pytest.raises(WarmupConvergenceError):
        rt_zero.run_warmup(
            e3_run.run_id,
            {**wp_1a, "arrival_offsets_s": offsets_zero_span},
        )
    assert rt_zero.last_warmup_result is not None
    # Changed 2026-11-23 by the signed warm-up note W-e: "converged" now means "fixed length reached",
    # which it is; the zero-span window evidence is still refused (the raise above).
    assert rt_zero.last_warmup_result["converged"] is True
    assert rt_zero.last_warmup_result["windows"][-1]["window_span_s"] == pytest.approx(0.0, abs=1e-12)
    assert rt_zero.last_warmup_result["windows"][-1]["rps"] == pytest.approx(0.0, abs=1e-12)


def test_cli_freeze_and_collect_open_loop_warmup_schedule_end_to_end(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    frozen_schedule_bundle: dict[str, Any],
) -> None:
    """End-to-end CLI freeze -> collect (runtime_hooks=None) enforces and executes frozen warm-up schedules."""
    import shutil
    import urllib.request
    from dataclasses import asdict

    _require_loopback_tcp_or_skip()

    from paper1.nvidia_calibration import (
        CalibrationConfig,
        DeadlineCalibrationRun,
        ProbeObservation,
        SkeletonSchedule,
        capacity_report_to_dict,
        capacity_search,
        deadline_calibration_to_dict,
        freeze_rates_and_deadlines,
    )
    from paper1.nvidia_commands import campaign_main, prepare_candidate_main_manifest
    from paper1.nvidia_evidence import (
        build_main_manifest,
        validate_approvals,
    )
    from paper1.nvidia_qualification import (
        PINNED_BASE_IMAGE_DIGEST,
        ReleaseExpectation,
        RuntimeEvidence,
        check_runtime,
        make_overhead_fixture,
        preflight_report_to_dict,
        qualification_report_to_dict,
        run_qualification,
    )
    from paper1.vllm_admission import (
        PINNED_VLLM_COMMIT,
        PINNED_VLLM_MANIFEST_SHA256,
        PINNED_VLLM_VERSION,
    )

    synth_asset_manifest = frozen_schedule_bundle["asset_manifest"]
    campaign_cfg = frozen_schedule_bundle["campaign"]
    all_runs = frozen_schedule_bundle["runs"]
    e3_run = next(
        r for r in all_runs if r.run_id == "nvidia-campaign-v1-main7b-E3-RHO060-NATURAL_EOS-seed11"
    )
    open_dev_run = next(
        r
        for r in all_runs
        if r.run_id == "nvidia-campaign-v1-main7b-OPEN-DEV-RHO092-NATURAL_EOS-seed47"
    )
    e4_run = next(r for r in all_runs if r.stage == "E4")
    e5_open_run = next(
        r
        for r in all_runs
        if r.run_id == "nvidia-campaign-v1-external3b-E5-MIX040-NATURAL_EOS-seed47"
    )
    assert open_dev_run.arrival_mode == ArrivalMode.POISSON_RHO
    assert e3_run.arrival_mode == ArrivalMode.POISSON_RHO
    assert e4_run.arrival_mode == ArrivalMode.PERIODIC_POISSON
    assert e5_open_run.arrival_mode == ArrivalMode.POISSON_RHO

    campaigns_root = tmp_path / "campaigns"
    campaign_id = "p1-nv-20261022T120000Z-cli-sched"
    campaign_dir = campaigns_root / campaign_id
    manifest_dir = campaign_dir / "manifest"
    qual_dir = campaign_dir / "qualification"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    qual_dir.mkdir(parents=True, exist_ok=True)
    workload_dir = campaign_dir / "workload"

    # Prepare upstream preflight, qualification, capacity, deadline, and skeleton evidence
    sample_file = manifest_dir / "tracked_cli_sched.txt"
    sample_file.write_text("tracked-cli-sched-v1\n", encoding="utf-8")
    sample_sha = _sha256_file(sample_file)

    release_path = manifest_dir / "release.json"
    release_payload = {
        "schema_version": "paper1-nvidia-release-v1",
        "release_id": "rel-cli-sched-v1",
        "image_digest": PINNED_BASE_IMAGE_DIGEST,
        "vllm_version": PINNED_VLLM_VERSION,
        "vllm_commit": PINNED_VLLM_COMMIT,
        "source_manifest_sha256": PINNED_VLLM_MANIFEST_SHA256,
        "patch_sha256": "a" * 64,
        "source_sha256": "3" * 64,
        "config_sha256": "4" * 64,
        "model_revisions": {"main7b": "rev7", "external3b": "rev3"},
        "file_digests": {"tracked_cli_sched.txt": sample_sha},
    }
    release_path.write_text(json.dumps(release_payload, indent=2), encoding="utf-8")

    rel = ReleaseExpectation(
        release_id="rel-cli-sched-v1",
        image_digest=PINNED_BASE_IMAGE_DIGEST,
        vllm_version=PINNED_VLLM_VERSION,
        vllm_commit=PINNED_VLLM_COMMIT,
        source_manifest_sha256=PINNED_VLLM_MANIFEST_SHA256,
        patch_sha256="a" * 64,
        model_revisions={"main7b": "rev7", "external3b": "rev3"},
    )
    rt_ev = RuntimeEvidence(
        captured_on_gpu_host=True,
        image_digest=PINNED_BASE_IMAGE_DIGEST,
        gpu_count=1,
        gpu_name="NVIDIA A100-SXM4-80GB",
        gpu_uuid="GPU-1111",
        gpu_total_memory_mib=81920,
        mig_mode="Disabled",
        driver_version="550.54.15",
        cuda_runtime_version="12.4",
        torch_version="2.6.0",
        vllm_version=PINNED_VLLM_VERSION,
        harness_python_version="3.12.9",
        vcpu_count=16,
        ram_total_gb=128.0,
        workspace_free_disk_gb=250.0,
        listening_ports=(22,),
        foreign_gpu_pids=(),
        observed_model_revisions={"main7b": "rev7", "external3b": "rev3"},
        gpu_temperature_c=42.0,
        nvidia_smi_sha256="2" * 64,
        vllm_cli_help_sha256="3" * 64,
        effective_serving_config_sha256="4" * 64,
        sanitized_log_excerpt="ok",
        gpu_health_checked=True,
    )
    preflight_rep = check_runtime(rel, rt_ev)
    prov_src = "3" * 64
    prov_cfg = "4" * 64
    prov_rt = preflight_rep.evidence_sha256

    ovh_file = qual_dir / "overhead.json"
    ovh_file.write_text('{"probe": "ok"}\n', encoding="utf-8")
    prov_inv = {"qualification/overhead.json": _sha256_file(ovh_file)}

    fix = make_overhead_fixture(
        cb_ratio=1.01,
        ba_ratio=1.00,
        source_sha256=prov_src,
        config_sha256=prov_cfg,
        runtime_sha256=prov_rt,
        raw_file_inventory=prov_inv,
    )
    qual_rep = run_qualification(fix.config, fix.backend)

    class _Probe:
        def __init__(self, r0: float) -> None:
            self._r0 = r0

        def measure_closed_loop_r0(self) -> float:
            return self._r0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            if rate_rps <= self._r0 * 1.25:
                return ProbeObservation(
                    rate_rps=rate_rps,
                    attempted_requests=1200,
                    completed_requests=1200,
                    model_or_server_errors=0,
                    safety_cap_reached=False,
                    dispatch_lag_p99_s=0.001,
                    window_mean_q=(1.0, 1.1, 1.2, 1.2),
                    resource_samples_count=120,
                )
            return ProbeObservation(
                rate_rps=rate_rps,
                attempted_requests=1200,
                completed_requests=900,
                model_or_server_errors=0,
                safety_cap_reached=False,
                dispatch_lag_p99_s=0.001,
                window_mean_q=(2.0, 8.0, 15.0, 30.0),
                resource_samples_count=120,
            )

    # r0=32 -> lambda_cap_hat=40.0 for main7b (24.0 RPS for RHO060);
    # r0=24 -> lambda_cap_hat=30.0 for external3b (12.0 RPS for MIX040 -> 44.7ms gap across 199->200 checkpoint boundary)
    cap_7b = capacity_search(
        _Probe(32.0),
        CalibrationConfig(
            model_id="main7b",
            operator_cost_approved=True,
            source_sha256=prov_src,
            config_sha256=prov_cfg,
            runtime_sha256=prov_rt,
            raw_file_inventory=prov_inv,
        ),
    )
    cap_3b = capacity_search(
        _Probe(24.0),
        CalibrationConfig(
            model_id="external3b",
            operator_cost_approved=True,
            source_sha256=prov_src,
            config_sha256=prov_cfg,
            runtime_sha256=prov_rt,
            raw_file_inventory=prov_inv,
        ),
    )
    dl_7b = DeadlineCalibrationRun(
        model_id="main7b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1050,
        engine_total_ms=tuple(float(100 + (i % 900)) for i in range(1050)),
        source_sha256=prov_src,
    )
    dl_3b = DeadlineCalibrationRun(
        model_id="external3b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1040,
        engine_total_ms=tuple(float(50 + (i % 450)) for i in range(1040)),
        source_sha256=prov_src,
    )

    # Custom measurement skeleton offsets to verify freeze/collect preserves scenario_freeze["schedules"]
    custom_meas_unit_offsets = (0.045, 0.135, 0.225)
    skel_e3 = SkeletonSchedule(
        run_id=e3_run.run_id,
        model_id=e3_run.model_id,
        stage=e3_run.stage,
        rho_nominal=float(e3_run.rho_nominal or 0.60),
        unit_arrival_offsets_s=custom_meas_unit_offsets,
        skeleton_sha256="a" * 64,
    )
    skel_e5 = SkeletonSchedule(
        run_id=e5_open_run.run_id,
        model_id=e5_open_run.model_id,
        stage=e5_open_run.stage,
        rho_nominal=float(e5_open_run.rho_nominal or 0.75),
        unit_arrival_offsets_s=(0.045, 0.090, 0.135),
        skeleton_sha256="b" * 64,
    )

    (campaign_dir / "preflight.json").write_text(
        json.dumps(preflight_report_to_dict(preflight_rep), indent=2), encoding="utf-8"
    )
    (campaign_dir / "qualification.json").write_text(
        json.dumps(qualification_report_to_dict(qual_rep), indent=2), encoding="utf-8"
    )
    (qual_dir / "capacity-main7b.json").write_text(
        json.dumps(capacity_report_to_dict(cap_7b), indent=2), encoding="utf-8"
    )
    (qual_dir / "capacity-external3b.json").write_text(
        json.dumps(capacity_report_to_dict(cap_3b), indent=2), encoding="utf-8"
    )
    (qual_dir / "deadline-cal-main7b.json").write_text(
        json.dumps(deadline_calibration_to_dict(dl_7b), indent=2), encoding="utf-8"
    )
    (qual_dir / "deadline-cal-external3b.json").write_text(
        json.dumps(deadline_calibration_to_dict(dl_3b), indent=2), encoding="utf-8"
    )
    (qual_dir / "skeletons.json").write_text(
        json.dumps([asdict(skel_e3), asdict(skel_e5)], indent=2), encoding="utf-8"
    )
    (qual_dir / "raw-file-inventory.json").write_text(
        json.dumps(prov_inv, indent=2), encoding="utf-8"
    )

    # 1a. Reject SYNTHETIC_FIXTURE_ONLY workload asset in production (runtime_hooks=None / runtime_hooks={})
    # without ever importing or instantiating adapter_provenance classes from manifest.json!
    _ForbiddenManifestTokenizer.instantiated = False
    shutil.copytree(synth_asset_manifest.root, workload_dir)
    synth_manifest_doc = json.loads((workload_dir / "manifest.json").read_text(encoding="utf-8"))
    for m_row in synth_manifest_doc["snapshot_inputs"].values():
        m_row["adapter_provenance"] = {
            "loader": "supplied_synthetic_fixture_adapter",
            "library": __name__,
            "version": None,
            "adapter_class": "_ForbiddenManifestTokenizer",
            "chat_template_sha256": None,
        }
    (workload_dir / "manifest.json").write_bytes(canonical_json_bytes(synth_manifest_doc))
    (manifest_dir / "runtime-config.json").write_text(
        json.dumps({"workload_dir": "workload"}, indent=2),
        encoding="utf-8",
    )
    for empty_hooks in (None, {}):
        with pytest.raises(ValueError, match="LOCAL_TOKENIZER_INPUTS_CHECKED|LOCAL_TOKENIZER_SNAPSHOT"):
            prepare_candidate_main_manifest(
                campaign_dir,
                campaign_id=campaign_id,
                max_seconds=3600.0,
                max_usd=50.0,
                runtime_hooks=empty_hooks,
                persist_schedules=False,
            )
    dummy_approvals_in = tmp_path / "dummy-approvals-in.json"
    dummy_approvals_in.write_text(
        json.dumps(
            {
                "operator_cost_approved": True,
                "researcher_approval": "sig-researcher-cli",
                "supervisor_approval": "sig-supervisor-cli",
                "manifest_sha256": "1" * 64,
                "max_seconds": 3600.0,
                "max_usd": 50.0,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    assert (
        campaign_main(
            [
                "freeze",
                "--campaign",
                campaign_id,
                "--approvals",
                str(dummy_approvals_in),
                "--root",
                str(campaigns_root),
            ]
        )
        == 2
    )
    # Even if top-level tokenizer_validation and provenance_kind are forged to LOCAL_TOKENIZER_*,
    # untrusted adapter_provenance must still be rejected without importing/instantiating _ForbiddenManifestTokenizer.
    forged_synth_doc = json.loads((workload_dir / "manifest.json").read_text(encoding="utf-8"))
    forged_synth_doc["tokenizer_validation"] = "LOCAL_TOKENIZER_INPUTS_CHECKED"
    for m_row in forged_synth_doc["snapshot_inputs"].values():
        m_row["provenance_kind"] = "LOCAL_TOKENIZER_SNAPSHOT"
    (workload_dir / "manifest.json").write_bytes(canonical_json_bytes(forged_synth_doc))
    for empty_hooks in (None, {}):
        with pytest.raises(ValueError, match="AutoTokenizer.from_pretrained|adapter_provenance"):
            prepare_candidate_main_manifest(
                campaign_dir,
                campaign_id=campaign_id,
                max_seconds=3600.0,
                max_usd=50.0,
                runtime_hooks=empty_hooks,
                persist_schedules=False,
            )
    assert _ForbiddenManifestTokenizer.instantiated is False
    shutil.rmtree(workload_dir)

    # Mock the local tokenizer loader boundary (paper1.nvidia_workload._load_local_tokenizer)
    # and build a genuine LOCAL_TOKENIZER_SNAPSHOT (LOCAL_TOKENIZER_INPUTS_CHECKED) workload asset tree.
    def _mock_load_local_tokenizer(_path: Path) -> tuple[Any, dict[str, object]]:
        return _FixtureTokenizer(), {
            "loader": "AutoTokenizer.from_pretrained",
            "library": "transformers",
            "version": "4.49.0",
            "local_files_only": True,
            "trust_remote_code": False,
            "adapter_class": "_FixtureTokenizer",
            "chat_template_sha256": hashlib.sha256(b"fixture-chat-template-v1").hexdigest(),
        }

    monkeypatch.setattr("paper1.nvidia_workload._load_local_tokenizer", _mock_load_local_tokenizer)
    local_src_root = tmp_path / "local-asset-source"
    local_src_root.mkdir(parents=True, exist_ok=True)
    (local_src_root / "harness.py").write_text("VALUE = 1\n", encoding="utf-8")
    local_snapshots: dict[str, SnapshotPath] = {}
    for model_spec in campaign_cfg.models:
        snap_p = tmp_path / "local-snapshots" / model_spec.model_id
        snap_p.mkdir(parents=True, exist_ok=True)
        (snap_p / "tokenizer.json").write_bytes(b'{"local_snapshot":true}\n')
        (snap_p / "LICENSE").write_bytes(b"Apache-2.0\n")
        (snap_p / "REVISION").write_bytes(f"{model_spec.revision}\n".encode())
        local_snapshots[model_spec.model_id] = SnapshotPath(
            path=snap_p,
            tokenizer=None,
            provenance_kind="LOCAL_TOKENIZER_SNAPSHOT",
            revision=model_spec.revision,
            files=(
                SnapshotFile("tokenizer.json", "TOKENIZER_INPUT", _sha256_file(snap_p / "tokenizer.json")),
                SnapshotFile("LICENSE", "LICENSE", _sha256_file(snap_p / "LICENSE")),
                SnapshotFile("REVISION", "REVISION", _sha256_file(snap_p / "REVISION")),
            ),
        )
    local_asset_manifest = build_assets(
        AssetBuildConfig(
            campaign=campaign_cfg,
            source_root=local_src_root,
            source_allowlist=("harness.py",),
            tokenizer_label="qwen2.5-local-tokenizer-snapshot-v1",
        ),
        local_snapshots,
        workload_dir,
    )
    assert (
        json.loads((workload_dir / "manifest.json").read_text(encoding="utf-8"))["tokenizer_validation"]
        == "LOCAL_TOKENIZER_INPUTS_CHECKED"
    )

    # 1b. Build candidate manifest (including frozen schedule hashes in raw_file_inventory) before freeze;
    # verify independent derivation and bind approvals_in to candidate_manifest["manifest_sha256"].
    (manifest_dir / "runtime-config.json").write_text(
        json.dumps({"workload_dir": "workload"}, indent=2),
        encoding="utf-8",
    )
    sched_dir = qual_dir / "frozen-schedules"
    candidate_manifest, _, _ = prepare_candidate_main_manifest(
        campaign_dir,
        campaign_id=campaign_id,
        max_seconds=3600.0,
        max_usd=50.0,
        operator_cost_approved=True,
        persist_schedules=False,
    )
    assert not sched_dir.exists()

    # Independently derive the candidate manifest via freeze_schedules + freeze_rates_and_deadlines + build_main_manifest
    indep_sched = freeze_schedules(
        local_asset_manifest,
        {"main7b": float(cap_7b.lambda_cap_hat), "external3b": float(cap_3b.lambda_cap_hat)},
        tmp_path / "indep-candidate-schedules",
    )
    indep_inv = {
        **prov_inv,
        "qualification/frozen-schedules/manifest.json": indep_sched.manifest_sha256,
        "qualification/frozen-schedules/concrete-open-loop-schedules.jsonl": indep_sched.schedule_sha256,
        "workload/manifest.json": local_asset_manifest.manifest_sha256,
    }
    indep_freeze = freeze_rates_and_deadlines(
        {"main7b": cap_7b, "external3b": cap_3b},
        {"main7b": dl_7b, "external3b": dl_3b},
        (skel_e3, skel_e5),
        operator_cost_approved=True,
        source_sha256=prov_src,
        config_sha256=prov_cfg,
        runtime_sha256=prov_rt,
        raw_file_inventory=indep_inv,
    )
    indep_candidate_manifest = build_main_manifest(
        campaign_id=campaign_id,
        qualification_report=qual_rep,
        capacity_reports={"main7b": cap_7b, "external3b": cap_3b},
        scenario_freeze=indep_freeze,
        source_sha256=prov_src,
        config_sha256=prov_cfg,
        runtime_sha256=prov_rt,
        raw_file_inventory=indep_inv,
        max_seconds=3600.0,
        max_usd=50.0,
    )
    assert candidate_manifest["manifest_sha256"] == indep_candidate_manifest["manifest_sha256"]
    candidate_manifest_sha = str(candidate_manifest["manifest_sha256"])

    # Reject approval missing manifest_sha256 (must NOT auto-fill manifest_sha256 during freeze)
    unhashed_approvals_in = tmp_path / "unhashed-approvals-in.json"
    unhashed_approvals_in.write_text(
        json.dumps(
            {
                "operator_cost_approved": True,
                "researcher_approval": "sig-researcher-cli",
                "supervisor_approval": "sig-supervisor-cli",
                "max_seconds": 3600.0,
                "max_usd": 50.0,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    assert (
        campaign_main(
            [
                "freeze",
                "--campaign",
                campaign_id,
                "--approvals",
                str(unhashed_approvals_in),
                "--root",
                str(campaigns_root),
            ]
        )
        == 2
    )
    assert not (manifest_dir / "main-manifest.json").exists()
    assert not (manifest_dir / "approvals.json").exists()
    assert not sched_dir.exists()

    # Reject stale approval (bound to a pre-schedule manifest_sha256) during freeze without auto-updating it,
    # including when schedule_dir is nested (empty newly created parent dirs must also be cleaned up on rollback).
    pre_sched_freeze = freeze_rates_and_deadlines(
        {"main7b": cap_7b, "external3b": cap_3b},
        {"main7b": dl_7b, "external3b": dl_3b},
        (skel_e3, skel_e5),
        operator_cost_approved=True,
        source_sha256=prov_src,
        config_sha256=prov_cfg,
        runtime_sha256=prov_rt,
        raw_file_inventory=prov_inv,
    )
    pre_sched_manifest = build_main_manifest(
        campaign_id=campaign_id,
        qualification_report=qual_rep,
        capacity_reports={"main7b": cap_7b, "external3b": cap_3b},
        scenario_freeze=pre_sched_freeze,
        source_sha256=prov_src,
        config_sha256=prov_cfg,
        runtime_sha256=prov_rt,
        raw_file_inventory=prov_inv,
        max_seconds=3600.0,
        max_usd=50.0,
    )
    stale_approvals_in = tmp_path / "stale-approvals-in.json"
    stale_approvals_in.write_text(
        json.dumps(
            {
                "operator_cost_approved": True,
                "researcher_approval": "sig-researcher-cli",
                "supervisor_approval": "sig-supervisor-cli",
                "manifest_sha256": str(pre_sched_manifest["manifest_sha256"]),
                "max_seconds": 3600.0,
                "max_usd": 50.0,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (manifest_dir / "runtime-config.json").write_text(
        json.dumps({"workload_dir": "workload", "schedule_dir": "qualification/nested-parent/frozen-schedules"}, indent=2),
        encoding="utf-8",
    )
    assert (
        campaign_main(
            [
                "freeze",
                "--campaign",
                campaign_id,
                "--approvals",
                str(stale_approvals_in),
                "--root",
                str(campaigns_root),
            ]
        )
        == 2
    )
    assert not (manifest_dir / "main-manifest.json").exists()
    assert not (manifest_dir / "approvals.json").exists()
    assert not (qual_dir / "nested-parent").exists()
    (manifest_dir / "runtime-config.json").write_text(
        json.dumps({"workload_dir": "workload"}, indent=2),
        encoding="utf-8",
    )
    assert (
        campaign_main(
            [
                "freeze",
                "--campaign",
                campaign_id,
                "--approvals",
                str(stale_approvals_in),
                "--root",
                str(campaigns_root),
            ]
        )
        == 2
    )
    assert not (manifest_dir / "main-manifest.json").exists()
    assert not (manifest_dir / "approvals.json").exists()
    assert not sched_dir.exists()

    # Bind approvals_in to the exact candidate manifest_sha256 (which includes schedule hashes)
    approvals_in = tmp_path / "approvals-in.json"
    approvals_in.write_text(
        json.dumps(
            {
                "operator_cost_approved": True,
                "researcher_approval": "sig-researcher-cli",
                "supervisor_approval": "sig-supervisor-cli",
                "manifest_sha256": candidate_manifest_sha,
                "max_seconds": 3600.0,
                "max_usd": 50.0,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    # Reject path traversal ("../outside") and symlinked schedule_dir during freeze even with valid approvals
    (manifest_dir / "runtime-config.json").write_text(
        json.dumps({"workload_dir": "workload", "schedule_dir": "../outside-schedules"}, indent=2),
        encoding="utf-8",
    )
    assert (
        campaign_main(
            [
                "freeze",
                "--campaign",
                campaign_id,
                "--approvals",
                str(approvals_in),
                "--root",
                str(campaigns_root),
            ]
        )
        == 2
    )
    assert not (manifest_dir / "main-manifest.json").exists()

    symlink_sched = qual_dir / "symlink-schedules"
    real_outside = tmp_path / "outside-target"
    real_outside.mkdir(parents=True, exist_ok=True)
    symlink_sched.symlink_to(real_outside)
    (manifest_dir / "runtime-config.json").write_text(
        json.dumps({"workload_dir": "workload", "schedule_dir": "qualification/symlink-schedules"}, indent=2),
        encoding="utf-8",
    )
    assert (
        campaign_main(
            [
                "freeze",
                "--campaign",
                campaign_id,
                "--approvals",
                str(approvals_in),
                "--root",
                str(campaigns_root),
            ]
        )
        == 2
    )
    symlink_sched.unlink()
    (manifest_dir / "runtime-config.json").write_text(
        json.dumps({"workload_dir": "workload"}, indent=2),
        encoding="utf-8",
    )

    # 1c. First valid CLI freeze creates frozen-schedules, main-manifest.json, scenario-freeze.json, approvals.json;
    # second valid CLI freeze reuses all of them without overwriting (preserving exact bytes and inodes).
    rc_freeze = campaign_main(
        [
            "freeze",
            "--campaign",
            campaign_id,
            "--approvals",
            str(approvals_in),
            "--root",
            str(campaigns_root),
        ]
    )
    assert rc_freeze == 0
    sched_manifest_file = sched_dir / "manifest.json"
    sched_jsonl_file = sched_dir / "concrete-open-loop-schedules.jsonl"
    main_manifest_path = manifest_dir / "main-manifest.json"
    approvals_path = manifest_dir / "approvals.json"
    scen_freeze_path = qual_dir / "scenario-freeze.json"
    assert sched_manifest_file.is_file()
    assert sched_jsonl_file.is_file()
    assert main_manifest_path.is_file()
    assert approvals_path.is_file()
    assert scen_freeze_path.is_file()

    orig_manifest_bytes = sched_manifest_file.read_bytes()
    orig_jsonl_bytes = sched_jsonl_file.read_bytes()
    orig_manifest_ino = sched_manifest_file.stat().st_ino
    orig_jsonl_ino = sched_jsonl_file.stat().st_ino
    orig_main_ino = main_manifest_path.stat().st_ino
    orig_app_ino = approvals_path.stat().st_ino
    orig_scen_ino = scen_freeze_path.stat().st_ino

    rc_freeze_rerun = campaign_main(
        [
            "freeze",
            "--campaign",
            campaign_id,
            "--approvals",
            str(approvals_in),
            "--root",
            str(campaigns_root),
        ]
    )
    assert rc_freeze_rerun == 0
    assert sched_manifest_file.read_bytes() == orig_manifest_bytes
    assert sched_jsonl_file.read_bytes() == orig_jsonl_bytes
    assert sched_manifest_file.stat().st_ino == orig_manifest_ino
    assert sched_jsonl_file.stat().st_ino == orig_jsonl_ino
    assert main_manifest_path.stat().st_ino == orig_main_ino
    assert approvals_path.stat().st_ino == orig_app_ino
    assert scen_freeze_path.stat().st_ino == orig_scen_ino

    main_manifest_doc = json.loads(main_manifest_path.read_text(encoding="utf-8"))
    approvals_doc = json.loads(approvals_path.read_text(encoding="utf-8"))

    expected_sched_manifest_sha = _sha256_file(sched_manifest_file)
    expected_sched_jsonl_sha = _sha256_file(sched_jsonl_file)
    expected_workload_manifest_sha = _sha256_file(workload_dir / "manifest.json")

    for inv_map in (
        main_manifest_doc["raw_file_inventory"],
        main_manifest_doc["scenario_freeze"]["raw_file_inventory"],
    ):
        assert inv_map["qualification/frozen-schedules/manifest.json"] == expected_sched_manifest_sha
        assert (
            inv_map["qualification/frozen-schedules/concrete-open-loop-schedules.jsonl"]
            == expected_sched_jsonl_sha
        )
        assert inv_map["workload/manifest.json"] == expected_workload_manifest_sha

    assert main_manifest_doc["manifest_sha256"] == candidate_manifest_sha
    assert approvals_doc["manifest_sha256"] == candidate_manifest_sha
    assert approvals_doc["manifest_sha256"] != pre_sched_manifest["manifest_sha256"]
    validate_approvals(
        approvals_doc,
        manifest_sha256=str(main_manifest_doc["manifest_sha256"]),
        campaign_id=campaign_id,
    )

    # Measurement schedules in scenario_freeze["schedules"] must be preserved, NOT replaced by JSONL rows
    frozen_meas_schedules = main_manifest_doc["scenario_freeze"]["schedules"]
    assert len(frozen_meas_schedules) == 2
    e3_meas_sched = frozen_meas_schedules[e3_run.run_id]
    e3_meas_rate = float(e3_run.rho_nominal or 0.60) * float(cap_7b.lambda_cap_hat)
    assert e3_meas_sched["arrival_offsets_s"] == [
        pytest.approx(u / e3_meas_rate) for u in custom_meas_unit_offsets
    ]

    # 1d. Immutability checks on re-running freeze: tampered schedule bytes, changed capacities,
    # changed source_asset_manifest_sha256, or differing existing main-manifest.json must fail closed (rc == 2) without overwriting
    tampered_jsonl_bytes = orig_jsonl_bytes + b"\n"
    sched_jsonl_file.write_bytes(tampered_jsonl_bytes)
    assert (
        campaign_main(
            [
                "freeze",
                "--campaign",
                campaign_id,
                "--approvals",
                str(approvals_in),
                "--root",
                str(campaigns_root),
            ]
        )
        == 2
    )
    assert sched_jsonl_file.read_bytes() == tampered_jsonl_bytes
    sched_jsonl_file.write_bytes(orig_jsonl_bytes)

    cap_7b_diff = capacity_search(
        _Probe(160.0),
        CalibrationConfig(
            model_id="main7b",
            operator_cost_approved=True,
            source_sha256=prov_src,
            config_sha256=prov_cfg,
            runtime_sha256=prov_rt,
            raw_file_inventory=prov_inv,
        ),
    )
    (qual_dir / "capacity-main7b.json").write_text(
        json.dumps(capacity_report_to_dict(cap_7b_diff), indent=2), encoding="utf-8"
    )
    assert (
        campaign_main(
            [
                "freeze",
                "--campaign",
                campaign_id,
                "--approvals",
                str(approvals_in),
                "--root",
                str(campaigns_root),
            ]
        )
        == 2
    )
    assert sched_manifest_file.read_bytes() == orig_manifest_bytes
    assert sched_jsonl_file.read_bytes() == orig_jsonl_bytes
    (qual_dir / "capacity-main7b.json").write_text(
        json.dumps(capacity_report_to_dict(cap_7b), indent=2), encoding="utf-8"
    )

    bad_sched_manifest_doc = json.loads(orig_manifest_bytes.decode("utf-8"))
    bad_sched_manifest_doc["source_asset_manifest_sha256"] = "f" * 64
    bad_sched_manifest_bytes = json.dumps(bad_sched_manifest_doc, indent=2).encode("utf-8")
    sched_manifest_file.write_bytes(bad_sched_manifest_bytes)
    assert (
        campaign_main(
            [
                "freeze",
                "--campaign",
                campaign_id,
                "--approvals",
                str(approvals_in),
                "--root",
                str(campaigns_root),
            ]
        )
        == 2
    )
    assert sched_manifest_file.read_bytes() == bad_sched_manifest_bytes
    sched_manifest_file.write_bytes(orig_manifest_bytes)

    # Restore valid freeze state before collect tests
    assert (
        campaign_main(
            [
                "freeze",
                "--campaign",
                campaign_id,
                "--approvals",
                str(approvals_in),
                "--root",
                str(campaigns_root),
            ]
        )
        == 0
    )
    saved_main_manifest_bytes = main_manifest_path.read_bytes()
    saved_approvals_bytes = approvals_path.read_bytes()

    # Existing main-manifest.json with different content must NOT be overwritten even if approvals has new manifest_sha256
    pre_sched_bytes = json.dumps(pre_sched_manifest, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    main_manifest_path.write_bytes(pre_sched_bytes)
    signed_new_approvals_in = tmp_path / "signed-new-approvals-in.json"
    signed_new_approvals_in.write_text(
        json.dumps(approvals_doc, indent=2),
        encoding="utf-8",
    )
    assert (
        campaign_main(
            [
                "freeze",
                "--campaign",
                campaign_id,
                "--approvals",
                str(signed_new_approvals_in),
                "--root",
                str(campaigns_root),
            ]
        )
        == 2
    )
    assert main_manifest_path.read_bytes() == pre_sched_bytes
    main_manifest_path.write_bytes(saved_main_manifest_bytes)

    # 2. Start loopback HTTP/SSE server for CLI collect (runtime_hooks=None)
    server_lock = threading.Lock()
    http_requests: list[dict[str, Any]] = []
    req_counter = {"seq": 0}
    adm_log_path = tmp_path / "c-admission-trace-cli.jsonl"
    adm_log_path.write_text("", encoding="utf-8")
    clock_domain_id = "host-monotonic:cli-sched-node"

    def _append_measurement_admission_events(
        *,
        req_id: str,
        eng_id: str,
        resp_id: str,
        fin_reason: str,
    ) -> None:
        with server_lock:
            base_seq = int(req_counter.get("adm_seq", 0))
            dec_idx = int(req_counter.get("adm_dec", 0)) + 1
            req_counter["adm_seq"] = base_seq + 3
            req_counter["adm_dec"] = dec_idx
            t0 = max(
                time.perf_counter_ns() + 1_000_000,
                int(req_counter.get("next_ns", 0)),
            )
            req_counter["next_ns"] = t0 + 10_000_000
            rows = [
                {
                    "request_id": req_id,
                    "engine_request_id": eng_id,
                    "event_kind": "QUEUED",
                    "decision_id": None,
                    "monotonic_ns": t0,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [],
                    "waiting_ids": [eng_id],
                    "preempted_ids": [],
                    "terminal_reason": None,
                    "external_request_id": resp_id,
                    "native_queued_ns": t0,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": None,
                    "pre_finish_status": None,
                    "log_stats_enabled": True,
                    "event_seq": base_seq,
                },
                {
                    "request_id": req_id,
                    "engine_request_id": eng_id,
                    "event_kind": "FIRST_SCHEDULED",
                    "decision_id": f"dec-{dec_idx:06d}",
                    "monotonic_ns": t0 + 2_000_000,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [eng_id],
                    "waiting_ids": [],
                    "preempted_ids": [],
                    "terminal_reason": None,
                    "external_request_id": resp_id,
                    "native_queued_ns": None,
                    "native_scheduled_ns": t0 + 2_000_000,
                    "native_output_envelope_ns": None,
                    "pre_finish_status": None,
                    "log_stats_enabled": True,
                    "event_seq": base_seq + 1,
                },
                {
                    "request_id": req_id,
                    "engine_request_id": eng_id,
                    "event_kind": "COMPLETED",
                    "decision_id": None,
                    "monotonic_ns": t0 + 8_000_000,
                    "clock_domain_id": clock_domain_id,
                    "running_ids": [],
                    "waiting_ids": [],
                    "preempted_ids": [],
                    "terminal_reason": fin_reason,
                    "external_request_id": resp_id,
                    "native_queued_ns": None,
                    "native_scheduled_ns": None,
                    "native_output_envelope_ns": t0 + 8_000_000,
                    "pre_finish_status": "RUNNING",
                    "log_stats_enabled": True,
                    "event_seq": base_seq + 2,
                },
            ]
            with adm_log_path.open("a", encoding="utf-8") as f:
                for row in rows:
                    f.write(json.dumps(row, sort_keys=True) + "\n")

    def _serve_http_request(
        method: str,
        path: str,
        raw_body: bytes,
        req_headers: dict[str, str],
        client_address: tuple[str, int] | None = None,
    ) -> tuple[int, bytes]:
        norm_headers = {str(k).lower(): str(v) for k, v in req_headers.items()}
        req_id = (
            norm_headers.get("x-request-id")
            or norm_headers.get("x-paper1-request-id")
            or "unknown"
        )
        with server_lock:
            http_requests.append(
                {
                    "method": method,
                    "path": path,
                    "request_id": req_id,
                    "recv_mono_s": time.monotonic(),
                    "client_address": client_address,
                }
            )
            req_counter["seq"] += 1
            seq_num = req_counter["seq"]

        if method == "GET" and path.startswith("/health"):
            return 200, b'{"status":"ok"}'
        if method == "GET" and path.startswith("/metrics"):
            metrics_text = (
                b"vllm:num_requests_running 0.0\n"
                b"vllm:num_requests_waiting 0.0\n"
                b"vllm:gpu_cache_usage_perc 0.0\n"
            )
            return 200, metrics_text
        if method == "POST" and path.startswith("/v1/chat/completions"):
            req_json = json.loads(raw_body.decode("utf-8"))
            max_toks = int(req_json.get("max_tokens") or 16)
            ignore_eos = bool(req_json.get("ignore_eos", False))
            fin_reason = "length" if ignore_eos else "stop"
            out_toks = max_toks if ignore_eos else min(max(1, max_toks - 1), 16)
            resp_id = f"chatcmpl-cli-{seq_num}"
            eng_id = f"eng-cli-{seq_num}"

            if "-warmup-" not in req_id:
                _append_measurement_admission_events(
                    req_id=req_id,
                    eng_id=eng_id,
                    resp_id=resp_id,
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
                "usage": {
                    "prompt_tokens": 64,
                    "completion_tokens": out_toks,
                    "total_tokens": 64 + out_toks,
                },
                "metrics": {  # vLLM 0.25.0 PerRequestTimingMetrics names (metric-names note M3)
                    "queue_time_ms": 2.0,
                    "time_to_first_token_ms": 2.0,
                    "generation_time_ms": 4.0,
                },
            }
            sse_payload = (
                f"data: {json.dumps(chunk1)}\n\n"
                f"data: {json.dumps(chunk2)}\n\n"
                "data: [DONE]\n\n"
            ).encode()
            return 200, sse_payload
        return 404, b""

    class _LocalVllmHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            code, payload = _serve_http_request(
                "GET",
                self.path,
                b"",
                dict(self.headers),
                (str(self.client_address[0]), int(self.client_address[1])),
            )
            try:
                self.send_response(code)
                self.end_headers()
                if payload:
                    self.wfile.write(payload)
            except OSError:
                return

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length)
            code, payload = _serve_http_request(
                "POST",
                self.path,
                raw_body,
                dict(self.headers),
                (str(self.client_address[0]), int(self.client_address[1])),
            )
            try:
                self.send_response(code)
                if code == 200 and self.path.startswith("/v1/chat/completions"):
                    self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                if payload:
                    self.wfile.write(payload)
            except OSError:
                return

    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    orig_urlopen = urllib.request.urlopen
    httpd, srv_thread, port = _start_loopback_http_server_or_skip(_LocalVllmHandler)

    try:
        assert urllib.request.urlopen is orig_urlopen
        base_url = f"http://127.0.0.1:{port}/v1"

        def _write_collect_runtime_cfg(run_ids: list[str], extra: Mapping[str, Any] | None = None) -> None:
            cfg: dict[str, Any] = {
                "base_url": base_url,
                "clock_domain_id": clock_domain_id,
                "client_clock_domain_id": clock_domain_id,
                "c_admission_log_path": str(adm_log_path),
                "a_source_manifest": {"core.py": "a" * 64},
                "b_source_manifest": {"core.py": "b" * 64},
                "c_source_manifest": {"core.py": "b" * 64},
                "workload_dir": "workload",
                "schedule_dir": "qualification/frozen-schedules",
                "run_ids": run_ids,
                "attempt_budget_override": 2,
                "completion_target_override": 2,
            }
            if extra:
                cfg.update(extra)
            (manifest_dir / "runtime-config.json").write_text(
                json.dumps(cfg, indent=2), encoding="utf-8"
            )

        def _run_collect() -> int:
            (campaigns_root / ".consumed-authorizations.json").unlink(missing_ok=True)
            return campaign_main(
                [
                    "collect",
                    "--campaign",
                    campaign_id,
                    "--manifest",
                    str(main_manifest_path),
                    "--release",
                    str(release_path),
                    "--root",
                    str(campaigns_root),
                ]
            )

        # 2a. Missing schedule hashes in main-manifest.json["raw_file_inventory"] MUST be blocked
        # BEFORE the first HTTP request for ALL open-loop runs (OPEN-DEV, E3, E4, and E5 queue runs),
        # even when runtime-config.json explicitly supplies schedule_dir and concrete_schedules!
        no_sched_manifest_bytes = json.dumps(pre_sched_manifest, indent=2).encode("utf-8")
        no_sched_approvals_bytes = json.dumps(
            {
                "operator_cost_approved": True,
                "researcher_approval": "sig-researcher-cli",
                "supervisor_approval": "sig-supervisor-cli",
                "manifest_sha256": str(pre_sched_manifest["manifest_sha256"]),
                "max_seconds": 3600.0,
                "max_usd": 50.0,
            },
            indent=2,
        ).encode("utf-8")
        main_manifest_path.write_bytes(no_sched_manifest_bytes)
        approvals_path.write_bytes(no_sched_approvals_bytes)

        for candidate_open_run in (open_dev_run, e3_run, e4_run, e5_open_run):
            http_requests.clear()
            _write_collect_runtime_cfg(
                [candidate_open_run.run_id],
                extra={
                    "concrete_schedules": {
                        "WARMUP": {
                            "manifest_path": "qualification/frozen-schedules/manifest.json",
                            "manifest_sha256": expected_sched_manifest_sha,
                        }
                    }
                },
            )
            assert _run_collect() == 2
            assert http_requests == []

        # Partial schedule hash in raw_file_inventory (only manifest.json without concrete-open-loop-schedules.jsonl) must also fail
        partial_inv = {
            **prov_inv,
            "qualification/frozen-schedules/manifest.json": expected_sched_manifest_sha,
            "workload/manifest.json": expected_workload_manifest_sha,
        }
        partial_freeze = freeze_rates_and_deadlines(
            {"main7b": cap_7b, "external3b": cap_3b},
            {"main7b": dl_7b, "external3b": dl_3b},
            (skel_e3, skel_e5),
            operator_cost_approved=True,
            source_sha256=prov_src,
            config_sha256=prov_cfg,
            runtime_sha256=prov_rt,
            raw_file_inventory=partial_inv,
        )
        partial_main = build_main_manifest(
            campaign_id=campaign_id,
            qualification_report=qual_rep,
            capacity_reports={"main7b": cap_7b, "external3b": cap_3b},
            scenario_freeze=partial_freeze,
            source_sha256=prov_src,
            config_sha256=prov_cfg,
            runtime_sha256=prov_rt,
            raw_file_inventory=partial_inv,
            max_seconds=3600.0,
            max_usd=50.0,
        )
        main_manifest_path.write_text(json.dumps(partial_main, indent=2), encoding="utf-8")
        approvals_path.write_text(
            json.dumps({**approvals_doc, "manifest_sha256": str(partial_main["manifest_sha256"])}, indent=2),
            encoding="utf-8",
        )
        http_requests.clear()
        _write_collect_runtime_cfg([e3_run.run_id])
        assert _run_collect() == 2
        assert http_requests == []

        # Restore valid manifest & approvals
        main_manifest_path.write_bytes(saved_main_manifest_bytes)
        approvals_path.write_bytes(saved_approvals_bytes)

        # Conflicting or wrong concrete_schedules["WARMUP"] in runtime-config.json (even when schedule_dir is also present) must fail
        for bad_cs in (
            {
                "WARMUP": {
                    "manifest_path": "qualification/other-schedules/manifest.json",
                    "manifest_sha256": expected_sched_manifest_sha,
                }
            },
            {
                "WARMUP": {
                    "manifest_path": "qualification/frozen-schedules/manifest.json",
                    "manifest_sha256": "0" * 64,
                }
            },
        ):
            http_requests.clear()
            _write_collect_runtime_cfg([e3_run.run_id], extra={"concrete_schedules": bad_cs})
            assert _run_collect() == 2
            assert http_requests == []

        # Tampered file inside workload/workloads/ (without modifying workload/manifest.json) must fail before first HTTP request
        warmup_skel_path = workload_dir / "workloads" / "warmup-open-skeleton.jsonl"
        orig_warmup_skel_bytes = warmup_skel_path.read_bytes()
        warmup_skel_path.write_bytes(orig_warmup_skel_bytes + b"\n")
        http_requests.clear()
        _write_collect_runtime_cfg([e3_run.run_id])
        assert _run_collect() == 2
        assert http_requests == []
        warmup_skel_path.write_bytes(orig_warmup_skel_bytes)

        # Forged adapter_provenance in workload/manifest.json (even if signed in main-manifest.json and FrozenScheduleManifest)
        # MUST be blocked during collect before the first HTTP request without instantiating _ForbiddenManifestTokenizer
        orig_wl_manifest_bytes = (workload_dir / "manifest.json").read_bytes()
        forged_wl_doc = json.loads(orig_wl_manifest_bytes.decode("utf-8"))
        for m_row in forged_wl_doc["snapshot_inputs"].values():
            m_row["adapter_provenance"] = {
                "loader": "supplied_synthetic_fixture_adapter",
                "library": __name__,
                "version": None,
                "adapter_class": "_ForbiddenManifestTokenizer",
                "chat_template_sha256": None,
            }
        forged_wl_bytes = canonical_json_bytes(forged_wl_doc)
        forged_wl_sha = hashlib.sha256(forged_wl_bytes).hexdigest()
        (workload_dir / "manifest.json").write_bytes(forged_wl_bytes)
        forged_sched_doc = json.loads(orig_manifest_bytes.decode("utf-8"))
        forged_sched_doc["source_asset_manifest_sha256"] = forged_wl_sha
        forged_sched_bytes = canonical_json_bytes(forged_sched_doc)
        forged_sched_sha = hashlib.sha256(forged_sched_bytes).hexdigest()
        sched_manifest_file.write_bytes(forged_sched_bytes)
        forged_inv = {
            **main_manifest_doc["raw_file_inventory"],
            "qualification/frozen-schedules/manifest.json": forged_sched_sha,
            "workload/manifest.json": forged_wl_sha,
        }
        forged_freeze = freeze_rates_and_deadlines(
            {"main7b": cap_7b, "external3b": cap_3b},
            {"main7b": dl_7b, "external3b": dl_3b},
            (skel_e3, skel_e5),
            operator_cost_approved=True,
            source_sha256=prov_src,
            config_sha256=prov_cfg,
            runtime_sha256=prov_rt,
            raw_file_inventory=forged_inv,
        )
        forged_main = build_main_manifest(
            campaign_id=campaign_id,
            qualification_report=qual_rep,
            capacity_reports={"main7b": cap_7b, "external3b": cap_3b},
            scenario_freeze=forged_freeze,
            source_sha256=prov_src,
            config_sha256=prov_cfg,
            runtime_sha256=prov_rt,
            raw_file_inventory=forged_inv,
            max_seconds=3600.0,
            max_usd=50.0,
        )
        main_manifest_path.write_text(json.dumps(forged_main, indent=2), encoding="utf-8")
        approvals_path.write_text(
            json.dumps({**approvals_doc, "manifest_sha256": str(forged_main["manifest_sha256"])}, indent=2),
            encoding="utf-8",
        )
        _ForbiddenManifestTokenizer.instantiated = False
        http_requests.clear()
        _write_collect_runtime_cfg([e3_run.run_id])
        assert _run_collect() == 2
        assert http_requests == []
        assert _ForbiddenManifestTokenizer.instantiated is False
        (workload_dir / "manifest.json").write_bytes(orig_wl_manifest_bytes)
        sched_manifest_file.write_bytes(orig_manifest_bytes)
        main_manifest_path.write_bytes(saved_main_manifest_bytes)
        approvals_path.write_bytes(saved_approvals_bytes)

        # 2b. Tampered schedule JSONL on disk MUST be blocked before the first HTTP request
        http_requests.clear()
        _write_collect_runtime_cfg([e3_run.run_id])
        sched_jsonl_file.write_bytes(orig_jsonl_bytes + b"\n")
        assert _run_collect() == 2
        assert http_requests == []
        sched_jsonl_file.write_bytes(orig_jsonl_bytes)

        # 2c. Wrong model_id, wrong phase, or tampered prompt_id in schedule rows (even if signed in main-manifest.json)
        # MUST be blocked before the first HTTP request
        for corrupt_field, corrupt_val in (
            ("model_id", "external3b"),
            ("phase", "MEASUREMENT"),
            ("prompt_id", "main7b-tampered-prompt-id"),
        ):
            corrupted_lines: list[bytes] = []
            phase_counts: dict[str, int] = {}
            run_digests: dict[str, dict[str, Any]] = {}
            for raw_line in orig_jsonl_bytes.splitlines(keepends=True):
                if not raw_line:
                    continue
                row = json.loads(raw_line.decode("utf-8"))
                if row["run_id"] == e3_run.run_id and row["phase"] == "WARMUP":
                    row[corrupt_field] = corrupt_val
                    new_line = canonical_json_bytes(row)
                else:
                    new_line = raw_line
                corrupted_lines.append(new_line)
                ph = str(row["phase"])
                rid = str(row["run_id"])
                phase_counts[ph] = phase_counts.get(ph, 0) + 1
                dig = run_digests.setdefault(ph, {}).setdefault(rid, hashlib.sha256())
                dig.update(new_line)
            corrupt_jsonl_bytes = b"".join(corrupted_lines)
            corrupt_jsonl_sha = hashlib.sha256(corrupt_jsonl_bytes).hexdigest()
            corrupt_sched_manifest = json.loads(orig_manifest_bytes.decode("utf-8"))
            corrupt_sched_manifest["schedule_sha256"] = corrupt_jsonl_sha
            corrupt_sched_manifest["phase_counts"] = dict(sorted(phase_counts.items()))
            corrupt_sched_manifest["run_schedule_sha256"] = {
                ph: {rid: d.hexdigest() for rid, d in sorted(dmap.items())}
                for ph, dmap in sorted(run_digests.items())
            }
            corrupt_manifest_bytes = canonical_json_bytes(corrupt_sched_manifest)
            corrupt_manifest_sha = hashlib.sha256(corrupt_manifest_bytes).hexdigest()

            sched_jsonl_file.write_bytes(corrupt_jsonl_bytes)
            sched_manifest_file.write_bytes(corrupt_manifest_bytes)
            corrupt_inv = {
                **main_manifest_doc["raw_file_inventory"],
                "qualification/frozen-schedules/manifest.json": corrupt_manifest_sha,
                "qualification/frozen-schedules/concrete-open-loop-schedules.jsonl": corrupt_jsonl_sha,
            }
            corrupt_freeze = freeze_rates_and_deadlines(
                {"main7b": cap_7b, "external3b": cap_3b},
                {"main7b": dl_7b, "external3b": dl_3b},
                (skel_e3, skel_e5),
                operator_cost_approved=True,
                source_sha256=prov_src,
                config_sha256=prov_cfg,
                runtime_sha256=prov_rt,
                raw_file_inventory=corrupt_inv,
            )
            corrupt_main = build_main_manifest(
                campaign_id=campaign_id,
                qualification_report=qual_rep,
                capacity_reports={"main7b": cap_7b, "external3b": cap_3b},
                scenario_freeze=corrupt_freeze,
                source_sha256=prov_src,
                config_sha256=prov_cfg,
                runtime_sha256=prov_rt,
                raw_file_inventory=corrupt_inv,
                max_seconds=3600.0,
                max_usd=50.0,
            )
            main_manifest_path.write_text(json.dumps(corrupt_main, indent=2), encoding="utf-8")
            approvals_path.write_text(
                json.dumps(
                    {
                        **approvals_doc,
                        "manifest_sha256": str(corrupt_main["manifest_sha256"]),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            http_requests.clear()
            _write_collect_runtime_cfg([e3_run.run_id])
            assert _run_collect() == 2
            assert http_requests == []

        sched_jsonl_file.write_bytes(orig_jsonl_bytes)
        sched_manifest_file.write_bytes(orig_manifest_bytes)
        main_manifest_path.write_bytes(saved_main_manifest_bytes)
        approvals_path.write_bytes(saved_approvals_bytes)

        # 2d. Stale approval in approvals.json MUST be blocked before the first HTTP request
        http_requests.clear()
        _write_collect_runtime_cfg([e3_run.run_id])
        approvals_path.write_bytes(no_sched_approvals_bytes)
        assert _run_collect() == 2
        assert http_requests == []
        approvals_path.write_bytes(saved_approvals_bytes)

        # 2e. Positive end-to-end CLI collect (runtime_hooks=None) over loopback HTTP/SSE
        # for both E3 (main7b) and E5 open-loop queue run (external3b MIX040)
        http_requests.clear()
        _write_collect_runtime_cfg([e3_run.run_id, e5_open_run.run_id])
        rc_collect = _run_collect()
        assert rc_collect == 0
        assert len(http_requests) > 0
        assert all(
            r["client_address"] is not None
            and r["client_address"][0] == "127.0.0.1"
            and r["client_address"][1] > 0
            for r in http_requests
        )

        sched_manifest_json = json.loads(orig_manifest_bytes.decode("utf-8"))
        for target_run in (e3_run, e5_open_run):
            warmup_posts = [
                r
                for r in http_requests
                if r["method"] == "POST"
                and str(r["request_id"]).startswith(f"{target_run.run_id}-warmup-")
            ]
            meas_posts = [
                r
                for r in http_requests
                if r["method"] == "POST"
                and str(r["request_id"]).startswith(f"{target_run.run_id}-measurement-")
            ]
            assert len(warmup_posts) >= 200
            assert len(meas_posts) == 2

            run_warmup_ev_path = campaign_dir / "runs" / target_run.run_id / "warmup-evidence.json"
            assert run_warmup_ev_path.is_file()
            warmup_ev_doc = json.loads(run_warmup_ev_path.read_text(encoding="utf-8"))
            warmup_ev = warmup_ev_doc["warmup_evidence"]
            assert warmup_ev["converged"] is True
            assert warmup_ev["schedule_source"] == "FROZEN_WARMUP_SCHEDULE"
            assert warmup_ev["schedule_manifest_sha256"] == expected_sched_manifest_sha
            assert (
                warmup_ev["run_schedule_sha256"]
                == sched_manifest_json["run_schedule_sha256"]["WARMUP"][target_run.run_id]
            )
            assert len(warmup_ev["dispatch_observations"]) == len(warmup_posts)

            # Verify planned offsets in dispatch_observations match the frozen warm-up rows on disk
            expected_rows = [
                json.loads(line.decode("utf-8"))
                for line in orig_jsonl_bytes.splitlines()
                if json.loads(line.decode("utf-8"))["run_id"] == target_run.run_id
                and json.loads(line.decode("utf-8"))["phase"] == "WARMUP"
            ]
            for idx, obs in enumerate(warmup_ev["dispatch_observations"]):
                assert obs["request_id"] == expected_rows[idx]["request_id"]
                assert obs["planned_offset_s"] == pytest.approx(
                    float(expected_rows[idx]["scheduled_offset_s"]), abs=1e-9
                )

            # Verify measurement observations used the approved scenario_freeze["schedules"] offsets
            obs_doc = json.loads(
                (campaign_dir / "runs" / target_run.run_id / "observations.json").read_text(
                    encoding="utf-8"
                )
            )
            assert len(obs_doc["observations"]) == 2
            if target_run.run_id == e3_run.run_id:
                e3_meas_rate = float(e3_run.rho_nominal or 0.60) * float(cap_7b.lambda_cap_hat)
                assert obs_doc["observations"][0]["scheduled_offset_s"] == pytest.approx(
                    round(custom_meas_unit_offsets[0] / e3_meas_rate, 6), abs=1e-6
                )
                assert obs_doc["observations"][1]["scheduled_offset_s"] == pytest.approx(
                    round(custom_meas_unit_offsets[1] / e3_meas_rate, 6), abs=1e-6
                )
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv_thread.join(timeout=2.0)




def _we_backend(clock: FakeMonotonicClock, *, cold_until: int = 0, cold_factor: float = 1.0):
    """A warm (or initially cold) engine: Poisson-scheduled requests of varied length; decode time per
    token 10 ms with +-20 % noise, times cold_factor for the first cold_until requests."""
    import random as _random

    rng = _random.Random(11)
    count = {"n": 0}

    class _Backend:
        async def generate(self, spec: RequestSpec) -> BackendResult:
            idx = count["n"]
            count["n"] += 1
            n_out = rng.choice((32, 96, 128, 256, 400))
            tpt_ms = 10.0 * rng.uniform(0.8, 1.2) * (cold_factor if idx < cold_until else 1.0)
            ttft_ms = 20.0 + rng.uniform(0.0, 200.0)  # prefill and queueing vary a lot with load
            s_ns = int(clock() * 1_000_000_000)
            first_ns = s_ns + int(ttft_ms * 1e6)
            recv_ns = first_ns + int(tpt_ms * (n_out - 1) * 1e6)
            return BackendResult(
                request_id=spec.request_id, content="tok", input_tokens=spec.expected_input_tokens,
                output_tokens_actual=n_out,
                raw_metrics={"queue_time": 0.0, "prefill_time": ttft_ms / 1000.0,
                             "decode_time": tpt_ms * (n_out - 1) / 1000.0, "waiting": 0.0},
                client_send_ns=s_ns, client_first_token_ns=first_ns, client_received_ns=recv_ns,
                finish_reason="length", request_status=RequestStatus.COMPLETED,
                metric_qualification=MetricQualification.UNQUALIFIED_SERVER, censored=False, error_type=None,
            )

    return _Backend()


def _we_runtime(tmp_path, frozen_schedule_bundle, label, backend_factory):
    runs = frozen_schedule_bundle["runs"]
    sched_manifest = frozen_schedule_bundle["schedule_manifest"]
    e3_run = next(r for r in runs if r.stage == "E3" and r.model_id == "main7b")
    cid = f"p1-nv-we-{label}"
    (tmp_path / label).mkdir(parents=True, exist_ok=True)
    release_path, main_manifest, approvals, auth = _make_runtime_context(tmp_path / label, cid)
    clock = FakeMonotonicClock(initial=5000.0)
    bundle = _make_workload_bundle(e3_run.run_id, e3_run.cell_id)
    rt = NvidiaRuntime(
        campaign_id=cid, root_dir=tmp_path / label / "root", release_manifest=release_path,
        verified_manifest=main_manifest, verified_approvals=approvals, authorization=auth, clock=clock,
        stream_backend=backend_factory(clock), workload_bundles={e3_run.run_id: bundle, e3_run.cell_id: bundle},
        concrete_schedules={"WARMUP": {"manifest_path": str(sched_manifest.manifest_path),
                                       "manifest_sha256": sched_manifest.manifest_sha256}},
    )
    wp = plan_cell_warmup(e3_run, lambda_cap=frozen_schedule_bundle["lambda_caps"][e3_run.model_id])
    return rt, e3_run, wp


def test_w_e_real_warmup_on_a_warm_engine_ends_at_warmup_min_and_passes(tmp_path, frozen_schedule_bundle) -> None:
    """Signed note W-e (2026-11-23): the real run_warmup on a frozen Poisson WARMUP schedule, varied output
    lengths and noisy prefill/queueing: it stops at warmup_min, the warmth gate passes, and the window
    drifts (large here: latency and rate vary by construction) are diagnostics only."""
    rt, run, wp = _we_runtime(tmp_path, frozen_schedule_bundle, "warm", lambda c: _we_backend(c))
    res = rt.run_warmup(run.run_id, wp)
    assert res["warmup_completed"] == wp["warmup_min"] == 200 and res["converged"] is True
    assert all(w["median_per_token_ms"] is not None for w in res["windows"])
    verified = verify_warmup_result(res, wp)
    assert verified["engine_warmth_gate"] == "PASSED" and verified["drift_role"] == "DIAGNOSTIC_ONLY"
    assert verified["engine_warmth_ratio"] == pytest.approx(1.0, abs=0.15)
    assert verified["warmup_rule"].startswith("W-e")


def test_w_e_real_warmup_on_a_cold_engine_is_refused(tmp_path, frozen_schedule_bundle) -> None:
    """The same path with the first 60 requests decoding 3x slower: WARMUP_ENGINE_NOT_WARM."""
    rt, run, wp = _we_runtime(tmp_path, frozen_schedule_bundle, "cold",
                              lambda c: _we_backend(c, cold_until=60, cold_factor=3.0))
    with pytest.raises(WarmupConvergenceError, match="WARMUP_ENGINE_NOT_WARM") as exc:
        rt.run_warmup(run.run_id, wp)  # run_warmup verifies its own result
    assert getattr(exc.value, "reason_code", None) == "WARMUP_ENGINE_NOT_WARM"
    assert rt.last_warmup_result["warmup_completed"] == 200
