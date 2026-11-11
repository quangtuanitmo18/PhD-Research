"""I-1 (v13): the Condition C trace the server writes is the trace the readers resolve.

The lifecycle manager picks a fresh trace file per Condition C start (the admission writer
never reuses an existing path) and records it; ``_resolve_admission_log_path`` and the
``collect`` admission hook read exactly that file.  Runtime config is the one
``prepare-operator-inputs.py`` writes: ``admission_log_dir`` only, no ``c_admission_log_path``.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import paper1.nvidia_commands as cmd_mod
import paper1.nvidia_runtime as rt_mod
from paper1.nvidia_commands import (
    _make_production_admission_collector,
    _resolve_admission_log_path,
)
from paper1.nvidia_runtime import (
    SingleGpuServerLifecycleManager,
    condition_c_admission_log_path_for_start,
)
from paper1.vllm_admission import collector_confirm_marker_path, collector_receipt_path


def _operator_runtime_cfg(adm_dir: Path) -> dict[str, object]:
    # the two admission-relevant keys of prepare-operator-inputs.py's runtime-config.json
    return {"admission_log_dir": str(adm_dir), "single_gpu_lifecycle": True}


@pytest.fixture
def fake_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rt_mod, "_check_http_health", lambda base_url, timeout_s=1.0: True)
    monkeypatch.setattr(
        rt_mod,
        "_fetch_prometheus_metrics",
        lambda base_url, timeout_s=2.0: {"drained": True, "running": 0.0, "waiting": 0.0},
    )
    monkeypatch.setattr(rt_mod, "is_process_alive", lambda _pid: False)


def _manager(tmp_path: Path, adm_dir: Path, port: int) -> SingleGpuServerLifecycleManager:
    campaign_dir = tmp_path / "campaign"
    campaign_dir.mkdir(parents=True, exist_ok=True)
    cfg = _operator_runtime_cfg(adm_dir)
    cfg["server_spawn_hook"] = lambda model_id, cond: {"pid": 4242}
    return SingleGpuServerLifecycleManager(campaign_dir=campaign_dir, port=port, runtime_cfg=cfg)


def _server_writes_trace(mgr: SingleGpuServerLifecycleManager) -> Path:
    """Stand-in for the patched vLLM writer: create the trace at the path the server was given."""
    assert mgr.active_admission_log_path is not None
    path = Path(mgr.active_admission_log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")
    collector_receipt_path(path).write_text("{}", encoding="utf-8")
    return path


def test_fresh_trace_path_per_condition_c_start(tmp_path: Path) -> None:
    adm = tmp_path / "admission"
    first = condition_c_admission_log_path_for_start(adm, "main7b")
    assert first == adm / "admission-main7b-c.jsonl"
    adm.mkdir()
    first.write_text("", encoding="utf-8")
    second = condition_c_admission_log_path_for_start(adm, "main7b")
    assert second == adm / "admission-main7b-c-2.jsonl"
    # a sidecar alone (e.g. a confirm marker left by a crashed start) also claims the name
    collector_confirm_marker_path(second).write_text("", encoding="utf-8")
    assert condition_c_admission_log_path_for_start(adm, "main7b") == (
        adm / "admission-main7b-c-3.jsonl"
    )
    assert condition_c_admission_log_path_for_start(adm, "external3b") == (
        adm / "admission-external3b-c.jsonl"
    )


def test_explicit_c_admission_log_path_is_kept(tmp_path: Path) -> None:
    explicit = tmp_path / "fixed.jsonl"
    explicit.write_text("", encoding="utf-8")
    mgr = SingleGpuServerLifecycleManager(
        campaign_dir=tmp_path,
        port=18120,
        runtime_cfg={"admission_log_dir": str(tmp_path), "c_admission_log_path": str(explicit)},
    )
    _cmd, env = mgr._build_server_command("main7b", "C")
    assert env["PAPER1_ADMISSION_LOG_PATH"] == str(explicit)


def test_reader_resolves_the_trace_each_server_start_writes(tmp_path: Path, fake_server) -> None:
    adm = tmp_path / "admission"
    mgr = _manager(tmp_path, adm, 18121)
    reader_cfg: dict[str, object] = {**_operator_runtime_cfg(adm), "lifecycle_manager": mgr}

    mgr.start_server("main7b", "C")  # e.g. a qualify block
    first = _server_writes_trace(mgr)
    assert first == adm / "admission-main7b-c.jsonl"
    assert (
        _resolve_admission_log_path(reader_cfg, mgr.campaign_dir, model_id="main7b", run_id="run-q")
        == first
    )
    mgr.stop_server()
    assert mgr.active_admission_log_path is None

    mgr.start_server("main7b", "B")  # B writes no admission trace
    assert mgr.active_admission_log_path is None
    mgr.stop_server()

    mgr.start_server("main7b", "C")  # e.g. collect, after qualify left the first trace behind
    second = _server_writes_trace(mgr)
    assert second == adm / "admission-main7b-c-2.jsonl"
    assert (
        _resolve_admission_log_path(reader_cfg, mgr.campaign_dir, model_id="main7b", run_id="run-1")
        == second
    )
    # the qualification readers pass model_id and candidate names; the live trace still wins
    assert (
        _resolve_admission_log_path(
            reader_cfg,
            mgr.campaign_dir,
            model_id="main7b",
            candidate_names=("qual-main7b-R1-C-b0.jsonl",),
        )
        == second
    )
    mgr.stop_server()


def test_reader_ignores_live_trace_of_another_model(tmp_path: Path) -> None:
    adm = tmp_path / "admission"
    adm.mkdir()
    legacy = adm / "admission-external3b.jsonl"
    legacy.write_text("", encoding="utf-8")
    live = SimpleNamespace(
        active_admission_log_path=str(adm / "admission-main7b-c.jsonl"), active_model="main7b"
    )
    cfg = {**_operator_runtime_cfg(adm), "lifecycle_manager": live}
    assert _resolve_admission_log_path(cfg, tmp_path, model_id="external3b") == legacy


def test_collect_hook_reads_the_run_models_live_trace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adm = tmp_path / "admission"
    adm.mkdir()
    (adm / "admission-main7b-c.jsonl").write_text("", encoding="utf-8")  # stale, from qualify
    live_path = adm / "admission-main7b-c-2.jsonl"
    live_path.write_text("", encoding="utf-8")
    live = SimpleNamespace(active_admission_log_path=str(live_path), active_model="main7b")
    rt_cfg = {**_operator_runtime_cfg(adm), "lifecycle_manager": live}

    calls: list[dict[str, object]] = []

    def _capture(runtime_cfg, campaign_dir=None, *, segment_start=None, **kwargs):
        calls.append(kwargs)
        path = _resolve_admission_log_path(runtime_cfg, campaign_dir, **kwargs)
        return {
            "trace_bytes": b"",
            "receipt_bytes": None,
            "source_path": str(path),
            "segment": None,
        }

    monkeypatch.setattr(cmd_mod, "_read_admission_capture", _capture)
    monkeypatch.setattr(cmd_mod, "parse_admission_trace_bytes", lambda *a, **k: ())
    adm_cfg = object()
    hook = _make_production_admission_collector(rt_cfg, tmp_path, adm_cfg, {"run-1": "main7b"})

    events, cfg_out, raw_capture = hook("run-1", [])
    assert events == ()
    assert cfg_out is adm_cfg
    assert raw_capture["source_path"] == str(live_path)
    assert calls == [{"model_id": "main7b", "run_id": "run-1"}]


def test_prefix_without_matching_events_fails_instead_of_taking_other_runs() -> None:
    """One trace per server start holds several runs: a run never gets another run's events."""
    import json

    from paper1.nvidia_commands import parse_admission_trace_bytes

    golden_path = Path(__file__).parent / "fixtures" / "raw_evidence" / "golden-pre-v13-events.json"
    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    trace = golden["traces"]["lf"].encode("utf-8")  # shared dry-run trace of two runs
    r0 = golden["cases"]["lf_no_receipt_prefix"]["spec"]["run_id"]
    r1 = golden["cases"]["crlf_receipt_prefix"]["spec"]["run_id"]
    assert r0 != r1

    own = parse_admission_trace_bytes(trace, None, request_id_prefix=f"{r1}-")
    assert own and all(str(ev.request_id).startswith(f"{r1}-") for ev in own)

    with pytest.raises(ValueError, match="no matching Condition C admission events"):
        parse_admission_trace_bytes(trace, None, request_id_prefix="run-with-no-admitted-req-")
