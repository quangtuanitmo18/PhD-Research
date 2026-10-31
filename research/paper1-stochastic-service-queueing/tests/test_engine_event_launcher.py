"""Task 7 launcher safety tests; every process/network boundary is injected."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

MODEL_REVISION = "4f83f8f146fdf28b512a06562b671d7af4fab457"
RUNTIME_VERSIONS = {
    "mlx": "0.32.2",
    "mlx_metal": "0.32.2",
    "mlx_lm": "0.31.3",
    "transformers": "5.17.0",
}


def _launcher_module():
    path = Path("experiments/run_mlx_event_smoke.py")
    spec = importlib.util.spec_from_file_location("experiments.run_mlx_event_smoke", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    # Existing fake-clock tests run real offline functions in this process;
    # dedicated worker tests below exercise real spawn/kill/deadline behavior.
    module.run_owned = lambda function, args, kwargs, **_options: function(*args, **kwargs)
    return module


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest(tmp_path: Path, *, synthetic_recipe=False, **overrides: object) -> Path:
    prepared = tmp_path / "prepared"
    prepared.mkdir()
    source = tmp_path / "source" / "mlx_lm"
    source.mkdir(parents=True)
    (source / "server.py").write_text("original-server\n", encoding="utf-8")
    (source / "generate.py").write_text("original-generate\n", encoding="utf-8")
    isolated = prepared / "isolated-source"
    package = isolated / "mlx_lm"
    package.mkdir(parents=True)
    for name, content in {
        "mlx_lm/__init__.py": "__version__ = '0.31.3'\n",
        "mlx_lm/server.py": "patched-server\n",
        "mlx_lm/generate.py": "patched-generate\n",
        "mlx_lm/_paper1_events.py": "recorder\n",
        "LICENSE": "license\n",
        "applied.patch": "patch\n",
    }.items():
        path = isolated / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    output_files = {
        path.relative_to(isolated).as_posix(): _sha(path)
        for path in sorted(isolated.rglob("*"))
        if path.is_file()
    }
    provenance = {
        "original_server_sha256": _sha(source / "server.py"),
        "original_generate_sha256": _sha(source / "generate.py"),
        "patch_sha256": _sha(isolated / "applied.patch"),
        "patched_source_sha256": "c" * 64,
        "recorder_sha256": _sha(package / "_paper1_events.py"),
    }
    source_manifest_payload = {
        "instrumentation_version": "mlx-int-v1",
        "mlx_lm_version": "0.31.3",
        "original_files": {
            "server.py": provenance["original_server_sha256"],
            "generate.py": provenance["original_generate_sha256"],
        },
        "patched_package_sha256": provenance["patched_source_sha256"],
        "runtime_sha256": provenance["recorder_sha256"],
        "patch_sha256": provenance["patch_sha256"],
        "output_files": output_files,
    }
    source_manifest = isolated / "manifest.json"
    source_manifest.write_text(json.dumps(source_manifest_payload, sort_keys=True), encoding="utf-8")

    if not synthetic_recipe:
        # Default lifecycle fixtures exercise the real pinned recipe. Only the
        # explicit negative-test seam above retains synthetic executable bytes.
        from paper1.engine_event_commands import _source_provenance
        from paper1.engine_event_source import prepare_engine_copy

        root = Path(__file__).resolve().parents[1]
        installed = root / ".venv-mlx/lib/python3.12/site-packages/mlx_lm"
        for name in ("server.py", "generate.py"):
            (source / name).write_bytes((installed / name).read_bytes())
        (source / "__init__.py").write_text("__version__ = '0.31.3'\n")
        license_path = source.parent / "mlx_lm-0.31.3.dist-info/licenses/LICENSE"
        license_path.parent.mkdir(parents=True)
        license_path.write_text("test license\n")
        isolated = prepared / "pinned-isolated-source"
        source_manifest = prepare_engine_copy(
            source, isolated, root / "experiments/patches/mlx-lm-0.31.3-engine-events.patch",
            root / "src/paper1/engine_event_runtime.py")
        provenance = _source_provenance(json.loads(source_manifest.read_text()))

    model = tmp_path / MODEL_REVISION
    model.mkdir()
    (model / "config.json").write_text("{}\n", encoding="utf-8")
    (model / "tokenizer.json").write_text("{}\n", encoding="utf-8")
    model_inventory = {
        path.name: {"sha256": _sha(path), "size": path.stat().st_size}
        for path in sorted(model.iterdir())
    }
    attempts = []
    conditions = (
        (64, "SUMMARIZE_NOTES"),
        (64, "LIST_PROPERTIES"),
        (256, "SUMMARIZE_NOTES"),
        (256, "LIST_PROPERTIES"),
    )
    for index in range(28):
        phase = "SETUP" if index < 4 else "SEQUENTIAL" if index < 16 else "BURST"
        input_tokens, family = conditions[index % 4]
        prompt = f"prompt-{index}"
        attempts.append(
            {
                "request_id": f"mei-v1-seed-11-{phase.lower()}-{index:02d}",
                "phase": phase,
                "family": family,
                "group_index": index // 4,
                "sequence_index": index,
                "workload_cell_id": f"mei-v1-lin-{input_tokens}__{family.lower()}__loutmax-32",
                "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                "prompt": prompt,
                "expected_input_tokens": input_tokens,
                "output_tokens_max": 32,
                "generation_mode": "NATURAL_EOS",
                "temperature": 0,
                "deadline_ms": 60000,
            }
        )
    workload = prepared / "workload.json"
    workload.write_text(json.dumps({"workload_version": "mei-v1", "scope": "ENGINE_EVENT_DEBUG", "seed": 11, "attempts": attempts}, sort_keys=True), encoding="utf-8")
    run_root = prepared / "live-run"
    authorized_at = datetime.now(UTC)
    captured_at = authorized_at - timedelta(seconds=1)
    payload: dict[str, object] = {
        "schema_version": "paper1.mei.prepare.v1",
        "approved_phase": "ENGINE_EVENT_SMOKE",
        "live_authorized": True,
        "authorized_at_utc": authorized_at.isoformat(),
        "enabled": True,
        "run_id": "mei-run-test",
        "seed": 11,
        "prepared_dir": str(prepared.resolve()),
        "source_package": str(source.resolve()),
        "isolated_source": str(isolated.resolve()),
        "isolated_source_manifest": str(source_manifest.resolve()),
        "source_manifest_sha256": _sha(source_manifest),
        "model_snapshot": str(model.resolve()),
        "model_revision": MODEL_REVISION,
        "model_inventory": model_inventory,
        "workload_manifest": str(workload.resolve()),
        "inventory_sha256": _sha(workload),
        "source_provenance": provenance,
        "instrumentation_version": "mlx-int-v1",
        "event_semantics_version": "p1-mei-events-v1",
        "event_schema_version": "paper1.mlx_engine_events.v1",
        "runtime_versions": RUNTIME_VERSIONS,
        "scheduler_config": {
            "decode_concurrency": 4,
            "prompt_concurrency": 1,
            "prefill_step_size": 512,
            "prompt_cache_size": 0,
            "temperature": 0,
            "max_tokens": 512,
            "serving_path": "single_process_batchable_chat",
        },
        "logger_config": {
            "enabled": True,
            "buffer_mode": "bounded_memory_end_flush",
            "buffer_capacity_events": 8192,
            "max_log_bytes": 1_048_576,
        },
        "clock_contract": {"primitive": "time.perf_counter_ns", "domain": "server_instance"},
        "environment_evidence": {
            "captured_at_utc": captured_at.isoformat(),
            "hardware_json": '{"chip":"Apple"}',
            "os_version": "macOS",
            "power_thermal_settings_json": '{"ac_power":true,"low_power_mode":false,"thermal_warning":false}',
        },
        "paths": {
            "run_root": str(run_root.resolve()),
            "server_staging": str((run_root / "server-staging").resolve()),
            "client_staging": str((run_root / "client-staging").resolve()),
            "stop_file": str((run_root / "stop-requested").resolve()),
            "raw_output_dir": str((run_root / "raw/mei-run-test").resolve()),
            "report_root": str((run_root / "reports").resolve()),
        },
        "server": {
            "host": "127.0.0.1",
            "port": 8080,
            "base_url": "http://127.0.0.1:8080/v1",
            "request_timeout_s": 120,
            "readiness_timeout_s": 180,
            "client_timeout_s": 600,
            "cleanup_timeout_s": 60,
            "total_timeout_s": 900,
            "power_poll_interval_s": 30,
        },
    }
    payload.update(overrides)
    path = prepared / "manifest.json"
    path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    return path


class FakeProcess:
    def __init__(self, name: str, *, return_after_polls: int | None = None, returncode: int = 0, on_signal=None):
        self.name = name
        self.pid = 10_000 + id(self) % 10_000
        self.return_after_polls = return_after_polls
        self.returncode = None
        self._final_returncode = returncode
        self.polls = 0
        self.signals: list[int] = []
        self.terminated = False
        self.killed = False
        self.waited = False
        self.on_signal = on_signal

    def poll(self):
        self.polls += 1
        if self.return_after_polls is not None and self.polls >= self.return_after_polls:
            self.returncode = self._final_returncode
        return self.returncode

    def wait(self, timeout=None):
        self.waited = True
        if self.returncode is None:
            self.returncode = self._final_returncode
        return self.returncode

    def send_signal(self, signum: int):
        self.signals.append(signum)
        if self.on_signal is not None:
            self.on_signal()
        self.returncode = self._final_returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9


def _clock(step: float = 1.0):
    state = {"now": 0.0}

    def value() -> float:
        state["now"] += step
        return state["now"]

    return value


def _collection_payload(*, partial: bool = False) -> dict[str, object]:
    return {
        "rows": [],
        "response_ids": {},
        "completed_order": [],
        "stop_reasons": ["stop_requested"] if partial else [],
        "undispatched_ids": ["mei-v1-seed-11-burst-27"] if partial else [],
        "started_at": "2026-09-23T00:00:00+00:00",
        "finished_at": "2026-09-23T00:01:00+00:00",
        "offered_concurrency_semantics": "client_outstanding_at_dispatch_not_engine_admission",
    }


def _runtime_attestation(config):
    return {
        "imported_mlx_lm": str((Path(config["isolated_source"]) / "mlx_lm/__init__.py").resolve()),
        "runtime_versions": RUNTIME_VERSIONS,
    }


def test_launcher_requires_explicit_confirmation():
    result = subprocess.run(
        [sys.executable, "experiments/run_mlx_event_smoke.py"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode != 0
    assert "--confirm-engine-event-smoke" in result.stderr


@pytest.mark.parametrize(
    "run_id",
    ["../escape", "/tmp/escape", "bad/name", "bad\\name", ".", ""],
)
def test_live_manifest_rejects_unsafe_run_id_before_process_launch(tmp_path: Path, run_id: str):
    launcher = _launcher_module()
    manifest = _manifest(tmp_path, run_id=run_id)
    launches = []

    assert launcher.main(
        ["--manifest", str(manifest), "--confirm-engine-event-smoke"],
        popen=lambda *args, **kwargs: launches.append((args, kwargs)),
        port_in_use=lambda _port: False,
        attest_runtime=_runtime_attestation,
    ) == 2
    assert launches == []


@pytest.mark.parametrize(
    ("mutation", "value"),
    [
        ("approved_phase", "prepared"),
        ("live_authorized", False),
        ("instrumentation_version", "wrong"),
        ("model_revision", "wrong"),
    ],
)
def test_live_manifest_requires_authorization_versions_and_attestation(
    tmp_path: Path, mutation: str, value: object
):
    launcher = _launcher_module()
    manifest = _manifest(tmp_path, **{mutation: value})
    launches = []
    assert launcher.main(
        ["--manifest", str(manifest), "--confirm-engine-event-smoke"],
        popen=lambda *args, **kwargs: launches.append((args, kwargs)),
        port_in_use=lambda _port: False,
        attest_runtime=_runtime_attestation,
    ) == 2
    assert launches == []


def test_preflight_rehashes_source_model_and_verifies_actual_import(tmp_path: Path):
    launcher = _launcher_module()
    manifest = _manifest(tmp_path)
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    (Path(payload["model_snapshot"]) / "config.json").write_text("tampered", encoding="utf-8")
    launches = []
    assert launcher.main(
        ["--manifest", str(manifest), "--confirm-engine-event-smoke"],
        popen=lambda *args, **kwargs: launches.append((args, kwargs)),
        port_in_use=lambda _port: False,
        attest_runtime=_runtime_attestation,
    ) == 2
    assert launches == []


def test_runtime_import_cannot_mutate_attested_source_with_bytecode(tmp_path: Path):
    from paper1.engine_event_commands import attest_prepared_inputs

    launcher = _launcher_module()
    manifest = _manifest(tmp_path)
    config = launcher.load_preparation_manifest(manifest, require_live=True)
    launcher._verify_runtime_attestation(config, launcher._attest_runtime(config))
    attest_prepared_inputs(config)
    assert not list(Path(config["isolated_source"]).rglob("__pycache__"))


@pytest.mark.parametrize("case", ["old", "future", "before-capture", "non-utc"])
def test_authorization_time_must_be_fresh_ordered_and_nonfuture(tmp_path: Path, case: str):
    from paper1.engine_event_commands import load_preparation_manifest

    manifest = _manifest(tmp_path)
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    reference = datetime.now(UTC)
    captured = reference - timedelta(minutes=5)
    authorized = reference - timedelta(minutes=1)
    if case == "old":
        authorized = reference - timedelta(hours=2)
    elif case == "future":
        authorized = reference + timedelta(minutes=1)
    elif case == "non-utc":
        authorized = authorized.astimezone(timezone(timedelta(hours=7)))
    else:
        authorized = captured - timedelta(seconds=1)
    payload["environment_evidence"]["captured_at_utc"] = captured.isoformat()
    payload["authorized_at_utc"] = authorized.isoformat()
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="authorization"):
        load_preparation_manifest(manifest, require_live=True, now=reference)


def test_server_argv_is_exact_pinned_scheduler_and_offline_env(tmp_path: Path):
    launcher = _launcher_module()
    manifest = _manifest(tmp_path)
    config = launcher.load_preparation_manifest(manifest, require_live=True)
    command = launcher._server_command(config, Path(config["paths"]["server_staging"]))
    env = launcher._server_env(config, Path(config["paths"]["server_staging"]))

    assert "--trust-remote-code" not in command
    assert command[command.index("--decode-concurrency") + 1] == "4"
    assert command[command.index("--prompt-concurrency") + 1] == "1"
    assert command[command.index("--prefill-step-size") + 1] == "512"
    assert command[command.index("--prompt-cache-size") + 1] == "0"
    assert env["HF_HUB_OFFLINE"] == env["TRANSFORMERS_OFFLINE"] == "1"
    assert env["PAPER1_MEI_ENABLED"] == "1"
    assert env["PYTHONPATH"].split(":", 1)[0] == config["isolated_source"]


@pytest.mark.parametrize("server_code", [0, 7])
def test_success_orders_flush_postcheck_publish_then_validate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, server_code):
    launcher = _launcher_module()
    manifest = _manifest(tmp_path)
    order: list[str] = []
    server = FakeProcess("server", returncode=server_code, on_signal=lambda: order.append("server-flushed"))
    client = FakeProcess("client", return_after_polls=1, returncode=0)
    launches = iter((server, client))
    collection = SimpleNamespace(
        rows=tuple(SimpleNamespace(request_status=SimpleNamespace(value="COMPLETED")) for _ in range(28)),
        stop_reasons=(), undispatched_ids=(),
    )
    monkeypatch.setattr(launcher, "_recover_collection", lambda *_args, **_kwargs: collection)
    monkeypatch.setattr(launcher, "_run_record_from_manifest", lambda *_args, **_kwargs: "run")
    monkeypatch.setattr(launcher, "_write_launcher_server_artifacts", lambda *_args, **_kwargs: order.append("launcher-artifacts"))

    def publish(**_kwargs):
        assert server.waited
        assert "post" in order
        order.append("publish")
        return tmp_path / "bundle"

    monkeypatch.setattr(launcher, "finalize_event_bundle", publish)
    monkeypatch.setattr(
        launcher,
        "validate_event_bundle",
        lambda *_args: order.append("validate") or SimpleNamespace(status="ENGINE_EVENT_SMOKE_VERIFIED", reasons=()),
    )

    def power(stage):
        order.append(stage)
        return {"ac_power": True, "low_power_mode": False, "thermal_warning": False}

    result = launcher.main(
        ["--manifest", str(manifest), "--confirm-engine-event-smoke"],
        popen=lambda *_args, **_kwargs: next(launches),
        port_in_use=lambda _port: False,
        wait_ready=lambda *_args, **_kwargs: True,
        check_power=power,
        attest_runtime=_runtime_attestation,
        clock=_clock(),
        sleep=lambda _seconds: None,
    )
    assert result == (0 if server_code == 0 else 2)
    assert order.index("server-flushed") < order.index("post") < order.index("publish") < order.index("validate")
    assert server.signals == [signal.SIGINT]


def test_power_loss_during_client_sets_shared_stop_and_retains_partial(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    launcher = _launcher_module()
    manifest = _manifest(tmp_path)
    config = json.loads(manifest.read_text(encoding="utf-8"))
    server = FakeProcess("server")
    client = FakeProcess("client", return_after_polls=5, returncode=0)
    launches = iter((server, client))
    samples = []
    published = []
    monkeypatch.setattr(launcher, "_recover_collection", lambda *_args, **_kwargs: "partial")
    monkeypatch.setattr(launcher, "_run_record_from_manifest", lambda *_args, **_kwargs: "run")
    monkeypatch.setattr(launcher, "_write_launcher_server_artifacts", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(launcher, "finalize_event_bundle", lambda **kwargs: published.append(kwargs["collection"]) or tmp_path / "bundle")
    monkeypatch.setattr(launcher, "validate_event_bundle", lambda *_args: SimpleNamespace(status="STOPPED_PARTIAL", reasons=()))

    def power(stage):
        samples.append(stage)
        ok = stage != "sample"
        return {"ac_power": ok, "low_power_mode": False, "thermal_warning": False}

    assert launcher.main(
        ["--manifest", str(manifest), "--confirm-engine-event-smoke"],
        popen=lambda *_args, **_kwargs: next(launches),
        port_in_use=lambda _port: False,
        wait_ready=lambda *_args, **_kwargs: True,
        check_power=power,
        attest_runtime=_runtime_attestation,
        clock=_clock(step=31),
        sleep=lambda _seconds: None,
    ) == 2
    assert "sample" in samples
    assert Path(config["paths"]["stop_file"]).is_file()
    assert published == ["partial"]


@pytest.mark.parametrize("failure", ["readiness", "server-exit", "client-timeout", "log-overflow"])
def test_all_started_failure_paths_cleanup_and_publish_retained_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
):
    launcher = _launcher_module()
    manifest = _manifest(tmp_path)
    server = FakeProcess("server", return_after_polls=2, returncode=3) if failure == "server-exit" else FakeProcess("server")
    client = FakeProcess("client") if failure == "client-timeout" else FakeProcess("client", return_after_polls=1)
    launches: list[FakeProcess] = []
    published = []
    monkeypatch.setattr(launcher, "_recover_collection", lambda *_args, **_kwargs: "partial")
    monkeypatch.setattr(launcher, "_run_record_from_manifest", lambda *_args, **_kwargs: "run")
    monkeypatch.setattr(launcher, "_write_launcher_server_artifacts", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(launcher, "finalize_event_bundle", lambda **_kwargs: published.append(True) or tmp_path / "bundle")
    monkeypatch.setattr(launcher, "validate_event_bundle", lambda *_args: SimpleNamespace(status="INVALID_EVIDENCE", reasons=()))

    def popen(*_args, **_kwargs):
        process = server if not launches else client
        launches.append(process)
        return process

    wait_ready = (lambda *_args, **_kwargs: failure != "readiness")
    log_size = (lambda _paths: 2_000_000 if failure == "log-overflow" else 0)
    now = [0.0]
    assert launcher.main(
        ["--manifest", str(manifest), "--confirm-engine-event-smoke"],
        popen=popen,
        port_in_use=lambda _port: False,
        wait_ready=wait_ready,
        check_power=lambda _stage: {"ac_power": True, "low_power_mode": False, "thermal_warning": False},
        attest_runtime=_runtime_attestation,
        log_size=log_size,
        clock=lambda: now[0],
        sleep=lambda _seconds: now.__setitem__(0, now[0] + 1),
    ) == 2
    assert server.waited
    assert published == [True]


def test_readiness_phase_samples_power_and_stops_before_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    launcher = _launcher_module()
    manifest = _manifest(tmp_path)
    server = FakeProcess("server")
    launches = []
    published = []
    samples = []
    monkeypatch.setattr(launcher, "_recover_collection", lambda *_a, **_k: "partial")
    monkeypatch.setattr(launcher, "_run_record_from_manifest", lambda *_a, **_k: "run")
    monkeypatch.setattr(launcher, "_write_launcher_server_artifacts", lambda *_a, **_k: None)
    monkeypatch.setattr(launcher, "finalize_event_bundle", lambda **_k: published.append(True) or tmp_path / "bundle")
    monkeypatch.setattr(launcher, "validate_event_bundle", lambda *_a: SimpleNamespace(status="STOPPED_PARTIAL", reasons=()))

    def power(stage):
        samples.append(stage)
        return {"ac_power": stage != "sample", "low_power_mode": False, "thermal_warning": False}

    assert launcher.main(
        ["--manifest", str(manifest), "--confirm-engine-event-smoke"],
        popen=lambda *_a, **_k: launches.append(server) or server,
        port_in_use=lambda _p: False,
        wait_ready=lambda *_a, **_k: False,
        check_power=power,
        attest_runtime=_runtime_attestation,
        clock=_clock(step=31),
        sleep=lambda _s: None,
    ) == 2
    assert len(launches) == 1
    assert published == [True]
    assert "sample" in samples


def test_partial_recovery_uses_checked_per_attempt_ledger(tmp_path: Path):
    launcher = _launcher_module()
    client = tmp_path / "client"
    client.mkdir()
    workload = {
        "run_id": "mei-run-test",
        "seed": 11,
        "started_at": "2026-09-23T00:00:00+00:00",
        "attempts": [{"request_id": "r1"}, {"request_id": "r2"}, {"request_id": "r3"}],
    }
    (client / "workload.json").write_text(json.dumps(workload), encoding="utf-8")
    (client / "dispatch-r1.json").write_text(json.dumps({"request_id": "r1"}), encoding="utf-8")
    (client / "dispatch-r3.json").write_text(json.dumps({"request_id": "r3"}), encoding="utf-8")
    row = {
        "schema_version": "1.0.0", "run_id": "mei-run-test", "request_id": "r1", "seed": 11,
        "workload_cell_id": "cell", "input_tokens": 64, "expected_input_tokens": 64,
        "output_tokens_max": 32, "deadline_ms": 60000, "output_tokens_actual": 1,
        "offered_concurrency": 1, "admitted_concurrency": None, "admitted_queue_length": None,
        "request_status": "COMPLETED", "finish_reason": "stop", "client_send_ns": 1,
        "client_first_token_ns": 2, "client_received_ns": 3, "client_ttft_ms": 0.000001,
        "client_total_ms": 0.000002, "client_deadline_met": True, "server_queue_ms": None,
        "server_service_ms": None, "server_total_ms": None, "server_deadline_met": None,
        "server_ttft_after_schedule_ms": None, "server_decode_ms": None, "server_tpot_ms": None,
        "metric_source": "client.only", "metric_qualification": "CLIENT_ONLY", "censored": False,
        "error_type": None,
    }
    (client / "result-r1.json").write_text(json.dumps({"row": row, "completion_index": 0, "response_id": "resp-1"}), encoding="utf-8")
    calls = []
    original = launcher.read_staging_record

    def checked(path, name):
        calls.append(name)
        return original(path, name)

    launcher.read_staging_record = checked
    reasons: list[str] = []
    collection = launcher._recover_collection(client, reasons, workload_manifest=None)
    assert [row.request_id for row in collection.rows] == ["r1"]
    assert collection.undispatched_ids == ("r2",)
    assert calls == [
        "collection.json", "workload.json", "dispatch-r1.json", "result-r1.json",
        "dispatch-r2.json", "dispatch-r3.json", "result-r3.json",
    ]
    assert "missing_client_collection" in reasons
    ledger = launcher._client_ledger_state(client, workload)
    assert ledger["attempted_request_ids"] == ["r1", "r3"]
    assert ledger["unresolved_request_ids"] == ["r3"]


def test_interrupt_retains_evidence_and_preserves_signal_exit_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    launcher = _launcher_module()
    manifest = _manifest(tmp_path)
    server = FakeProcess("server")
    client = FakeProcess("client")
    interruption = launcher.InterruptionState()
    interruption.request(signal.SIGTERM, None)
    published = []
    monkeypatch.setattr(launcher, "_recover_collection", lambda *_args, **_kwargs: "partial")
    monkeypatch.setattr(launcher, "_run_record_from_manifest", lambda *_args, **_kwargs: "run")
    monkeypatch.setattr(launcher, "_write_launcher_server_artifacts", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(launcher, "finalize_event_bundle", lambda **_kwargs: published.append(True) or tmp_path / "bundle")
    monkeypatch.setattr(launcher, "validate_event_bundle", lambda *_args: SimpleNamespace(status="STOPPED_PARTIAL", reasons=()))
    launches = iter((server, client))
    assert launcher.main(
        ["--manifest", str(manifest), "--confirm-engine-event-smoke"],
        popen=lambda *_args, **_kwargs: next(launches),
        port_in_use=lambda _port: False,
        wait_ready=lambda *_args, **_kwargs: True,
        check_power=lambda _stage: {"ac_power": True, "low_power_mode": False, "thermal_warning": False},
        attest_runtime=_runtime_attestation,
        interruption=interruption,
        clock=_clock(),
        sleep=lambda _seconds: None,
    ) == 143
    assert published == [True]
    assert server.waited


def test_status_record_separates_execution_integrity_and_coverage(tmp_path: Path):
    launcher = _launcher_module()
    manifest = _manifest(tmp_path)
    config = launcher.load_preparation_manifest(manifest, require_live=True)
    collection = SimpleNamespace(rows=(), stop_reasons=("stop_requested",), undispatched_ids=("r",), started_at=datetime.now(UTC), finished_at=datetime.now(UTC))
    run = launcher._run_record_from_manifest(
        config,
        collection=collection,
        execution_status="STOPPED_PARTIAL",
        integrity_status="INVALID_EVIDENCE",
        coverage_status="NOT_ASSESSED",
        power_samples=[{"stage": "pre", "ac_power": True}],
        reasons=["power_loss"],
    )
    assert run.run_status.value == "ABORTED"
    workload = json.loads(run.workload_config_json)
    assert workload["execution_status"] == "STOPPED_PARTIAL"
    assert workload["integrity_status"] == "INVALID_EVIDENCE"
    assert workload["coverage_status"] == "NOT_ASSESSED"
    assert json.loads(run.power_thermal_settings_json)["samples"][0]["stage"] == "pre"
    assert launcher._summary_status(
        "STOPPED_PARTIAL", "VALID_PARTIAL", "NOT_ASSESSED", "STOPPED_PARTIAL"
    ) == "STOPPED_PARTIAL"
    collector_stopped = SimpleNamespace(undispatched_ids=(), stop_reasons=("phase_timeout",))
    assert launcher._execution_status((), None, 0, collector_stopped) == "STOPPED_PARTIAL"
    failed = SimpleNamespace(
        rows=(SimpleNamespace(request_status=SimpleNamespace(value="HTTP_ERROR")),),
        stop_reasons=(), undispatched_ids=(),
    )
    assert launcher._execution_status([], None, 0, failed) == "FAILED_SMOKE"
    assert launcher._summary_status(
        "COMPLETED", "PENDING_OFFLINE_VALIDATION", "COMPLETE", "FAILED_SMOKE"
    ) == "FAILED_SMOKE"


@pytest.mark.parametrize("status", ["HTTP_ERROR", "CANCELLED", "REJECTED", "FAILED", "TIMED_OUT", "CONNECTION_ERROR"])
def test_every_unsuccessful_row_prevents_completed_execution(status):
    launcher = _launcher_module()
    collection = SimpleNamespace(
        rows=(SimpleNamespace(request_status=SimpleNamespace(value=status)),),
        stop_reasons=(), undispatched_ids=(),
    )
    assert launcher._execution_status([], None, 0, collection) == "FAILED_SMOKE"


def test_bounded_log_capture_hard_caps_combined_bytes(tmp_path: Path):
    launcher = _launcher_module()
    budget = launcher._BoundedLogBudget(10)
    first = launcher._start_bounded_log_capture(io.BytesIO(b"abcdefgh"), tmp_path / "a.log", budget)
    second = launcher._start_bounded_log_capture(io.BytesIO(b"ijklmnop"), tmp_path / "b.log", budget)
    assert first is not None and second is not None
    first.join(timeout=1)
    second.join(timeout=1)
    assert (tmp_path / "a.log").stat().st_size + (tmp_path / "b.log").stat().st_size == 10
    assert budget.overflow is True


def test_capture_shutdown_does_not_wait_for_an_owned_pipe_eof(tmp_path: Path):
    launcher = _launcher_module()
    budget = launcher._BoundedLogBudget(10)
    read_fd, write_fd = os.pipe()
    stream = os.fdopen(read_fd, "rb")
    thread = launcher._start_bounded_log_capture(stream, tmp_path / "pipe.log", budget)
    try:
        budget.stop.set()
        thread.join(timeout=1)
        assert not thread.is_alive()
        assert stream.closed
    finally:
        os.close(write_fd)
        thread.join(timeout=1)


def test_owned_wait_never_gets_a_fresh_budget_after_global_deadline():
    launcher = _launcher_module()
    now = [0.0]
    waits = []

    class Stubborn(FakeProcess):
        def terminate(self):
            self.terminated = True

        def send_signal(self, signum):
            self.signals.append(signum)

        def wait(self, timeout=None):
            waits.append((now[0], timeout))
            assert timeout <= max(0.0, 0.12 - now[0])
            if self.returncode is None:
                now[0] += timeout
                raise subprocess.TimeoutExpired("fake", timeout)
            return self.returncode

    client, server = Stubborn("client"), Stubborn("server")
    for process, stop in ((client, launcher._stop_client), (server, launcher._stop_server)):
        stop(process, 0.12, lambda: now[0], lambda seconds: now.__setitem__(0, now[0] + seconds))
    assert client.killed and server.killed
    assert now[0] <= 0.12


@pytest.mark.parametrize("phase", ["readiness", "client"])
def test_monitors_observe_capture_overflow_even_when_disk_is_at_cap(tmp_path, phase):
    launcher = _launcher_module()
    budget = launcher._BoundedLogBudget(4)
    budget.retain(b"over-cap")
    reasons = []
    common = {
        "server": FakeProcess("server"), "total_deadline": 900, "power_interval_s": 30,
        "check_power": lambda _stage: True, "power_samples": [], "log_paths": (), "log_limit": 4,
        "log_size": lambda _paths: launcher._captured_log_size((), budget, lambda _paths: 4),
        "interruption": launcher.InterruptionState(), "stop_file": tmp_path / "stop", "reasons": reasons,
        "clock": lambda: 0.0, "sleep": lambda _seconds: None,
    }
    if phase == "readiness":
        assert launcher._watch_readiness(
            **common, wait_ready=lambda *_args: pytest.fail("overflow must stop readiness"),
            base_url="unused", model_snapshot=tmp_path, readiness_timeout_s=180,
        ) is False
    else:
        assert launcher._monitor_client(
            **common, client=FakeProcess("client", return_after_polls=1), client_timeout_s=600,
        ) is None
    assert reasons == ["log_overflow"] and (tmp_path / "stop").is_file()


def test_readiness_rechecks_watchdog_after_ready_probe(tmp_path):
    launcher = _launcher_module()
    now = [0.0]
    reasons = []

    def ready(*_args):
        now[0] = 901
        return True

    assert launcher._watch_readiness(
        server=FakeProcess("server"), wait_ready=ready, base_url="unused", model_snapshot=tmp_path,
        readiness_timeout_s=180, total_deadline=900, power_interval_s=30,
        check_power=lambda _stage: True, power_samples=[], log_paths=(), log_limit=4,
        log_size=lambda _paths: 0, interruption=launcher.InterruptionState(),
        stop_file=tmp_path / "stop", reasons=reasons, clock=lambda: now[0], sleep=lambda _: None,
    ) is False
    assert "total_timeout" in reasons


def test_repeated_parent_signals_stay_installed_through_publication(tmp_path, monkeypatch, capsys):
    launcher = _launcher_module()
    manifest = _manifest(tmp_path)
    originals = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    observed = []
    server = FakeProcess("server")

    def ready(*_args):
        signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
        return False

    def publish(**_kwargs):
        signal.getsignal(signal.SIGINT)(signal.SIGINT, None)
        observed.append("published")
        return tmp_path / "bundle"

    monkeypatch.setattr(launcher, "finalize_event_bundle", publish)
    monkeypatch.setattr(launcher, "validate_event_bundle", lambda *_: SimpleNamespace(status="INVALID_EVIDENCE", reasons=()))
    assert launcher.main(
        ["--manifest", str(manifest), "--confirm-engine-event-smoke"],
        popen=lambda *_args, **_kwargs: server, port_in_use=lambda _: False,
        wait_ready=ready, check_power=lambda _: True, attest_runtime=_runtime_attestation,
        clock=_clock(), sleep=lambda _: None,
    ) == 143
    assert observed == ["published"]
    assert "repeated_signal_retained" in capsys.readouterr().out
    assert {s: signal.getsignal(s) for s in originals} == originals


def test_preflight_deadline_stops_before_runtime_import(tmp_path, monkeypatch):
    launcher = _launcher_module()
    manifest = _manifest(tmp_path)
    now = [0.0]
    monkeypatch.setattr(launcher, "attest_prepared_inputs", lambda _: now.__setitem__(0, 901))
    assert launcher.main(
        ["--manifest", str(manifest), "--confirm-engine-event-smoke"],
        attest_runtime=lambda _: pytest.fail("runtime import after global deadline"),
        popen=lambda *_args, **_kwargs: pytest.fail("child after global deadline"),
        clock=lambda: now[0],
    ) == 2


def test_publication_deadline_never_starts_validation_or_verifies(tmp_path, monkeypatch, capsys):
    launcher = _launcher_module()
    manifest = _manifest(tmp_path)
    now = [0.0]
    launches = iter((FakeProcess("server"), FakeProcess("client", return_after_polls=1)))

    def publish(**_kwargs):
        now[0] = 901
        return tmp_path / "retained-bundle"

    monkeypatch.setattr(launcher, "finalize_event_bundle", publish)
    monkeypatch.setattr(launcher, "validate_event_bundle", lambda *_: pytest.fail("validation after deadline"))
    assert launcher.main(
        ["--manifest", str(manifest), "--confirm-engine-event-smoke"],
        popen=lambda *_args, **_kwargs: next(launches), port_in_use=lambda _: False,
        wait_ready=lambda *_: True, check_power=lambda _: True, attest_runtime=_runtime_attestation,
        clock=lambda: now[0], sleep=lambda _: None,
    ) == 2
    output = capsys.readouterr().out
    assert "total_timeout" in output and "retained-bundle" in output


def test_power_subcommands_share_remaining_lifecycle_budget(monkeypatch):
    launcher = _launcher_module()
    now = [898.0]
    timeouts = []

    def run(_cmd, **kwargs):
        timeouts.append(kwargs["timeout"])
        now[0] += 1
        return SimpleNamespace(returncode=0, stdout="AC Power\nNo thermal warning")

    monkeypatch.setattr(launcher.subprocess, "run", run)
    with pytest.raises(TimeoutError):
        launcher._check_power("post", deadline=900, clock=lambda: now[0])
    assert timeouts == [2.0, 1.0]


@pytest.mark.parametrize(
    ("thermal_stdout", "expected"),
    [
        (
            "Error:Failed to get thermal warning level with error code 0xe00002bc\n",
            None,
        ),
        ("Note: No thermal warning level has been recorded\n", None),
        ("Thermal warning level: 1\n", True),
        ("Thermal warning level: 0\n", False),
    ],
)
def test_power_check_preserves_thermal_warning_tristate(monkeypatch, thermal_stdout, expected):
    launcher = _launcher_module()
    outputs = iter(("Now drawing from 'AC Power'\n", "lowpowermode 0\n", thermal_stdout))

    monkeypatch.setattr(
        launcher.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout=next(outputs)),
    )

    assert launcher._check_power("pre")["thermal_warning"] is expected


@pytest.mark.parametrize(
    ("sample", "expected"),
    [
        ({"ac_power": True, "low_power_mode": False, "thermal_warning": None}, True),
        ({"ac_power": True, "low_power_mode": False, "thermal_warning": False}, True),
        ({"ac_power": True, "low_power_mode": False, "thermal_warning": True}, False),
        ({"ac_power": False, "low_power_mode": False, "thermal_warning": None}, False),
        ({"ac_power": True, "low_power_mode": True, "thermal_warning": None}, False),
    ],
)
def test_power_safety_stops_only_for_unsafe_observations(sample, expected):
    launcher = _launcher_module()

    assert launcher._power_is_safe(sample) is expected


@pytest.mark.parametrize(
    ("power", "allowed"),
    [
        ({"ac_power": True, "low_power_mode": False, "thermal_warning": None}, True),
        ({"ac_power": True, "low_power_mode": False, "thermal_warning": True}, False),
        ({"ac_power": True, "low_power_mode": True, "thermal_warning": None}, False),
    ],
)
def test_live_manifest_uses_the_same_power_safety_policy(tmp_path, power, allowed):
    from paper1.engine_event_commands import load_preparation_manifest

    manifest = _manifest(tmp_path)
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["environment_evidence"]["power_thermal_settings_json"] = json.dumps(power)
    manifest.write_text(json.dumps(payload), encoding="utf-8")

    if allowed:
        assert load_preparation_manifest(manifest, require_live=True) == payload
    else:
        with pytest.raises(ValueError, match="power state is unsafe"):
            load_preparation_manifest(manifest, require_live=True)


def test_repeated_signal_escalates_owned_wait_without_spending_new_budget():
    launcher = _launcher_module()

    class Stubborn(FakeProcess):
        def wait(self, timeout=None):
            assert self.killed and timeout == 0.1
            return -9

    process = Stubborn("server")
    state = launcher.InterruptionState()
    state.request(signal.SIGTERM, None)
    state.request(signal.SIGINT, None)
    assert launcher._bounded_wait(
        process, 60, lambda: 0.0, lambda _: pytest.fail("no sleeping after repeated signal"),
        stop_wait=lambda: state.count > 1,
    ) is False
    assert process.killed and state.signum == signal.SIGTERM


def test_main_shares_one_cleanup_deadline_between_both_children(tmp_path, monkeypatch):
    launcher = _launcher_module()
    manifest = _manifest(tmp_path)
    now = [0.0]
    deadlines = []
    launches = iter((FakeProcess("server"), FakeProcess("client", return_after_polls=1)))
    stop_client, stop_server = launcher._stop_client, launcher._stop_server

    def client_stop(process, deadline, clock, sleep, **kwargs):
        deadlines.append(deadline)
        result = stop_client(process, deadline, clock, sleep, **kwargs)
        now[0] += 4
        return result

    def server_stop(process, deadline, clock, sleep, **kwargs):
        deadlines.append(deadline)
        return stop_server(process, deadline, clock, sleep, **kwargs)

    monkeypatch.setattr(launcher, "_stop_client", client_stop)
    monkeypatch.setattr(launcher, "_stop_server", server_stop)
    assert launcher.main(
        ["--manifest", str(manifest), "--confirm-engine-event-smoke"],
        popen=lambda *_args, **_kwargs: next(launches), port_in_use=lambda _: False,
        wait_ready=lambda *_: True, check_power=lambda _: True, attest_runtime=_runtime_attestation,
        clock=lambda: now[0], sleep=lambda _: None,
    ) == 2
    assert deadlines == [60.0, 60.0]


@pytest.mark.parametrize("failure", [None, "post-power", "validation-timeout", "late-signal", "client-error", "blocked-validation", "server-exit"])
def test_real_summary_writer_can_pass_real_validator_for_nominal_fixture(tmp_path: Path, monkeypatch, failure):
    from paper1.engine_event_artifacts import finalize_event_bundle, validate_event_bundle
    from paper1.engine_event_smoke import serialize_collection
    from tests.test_engine_event_artifacts import _inputs

    launcher = _launcher_module()
    fixture, run, collection, server, preparation, workload = _inputs(tmp_path)
    old_instance = fixture["manifest"]["server_instance_id"]
    new_instance = f"{run.run_id}-server"
    (server / "events.jsonl").write_text(
        (server / "events.jsonl").read_text(encoding="utf-8").replace(old_instance, new_instance),
        encoding="utf-8",
    )
    (server / "joins.json").write_text(
        (server / "joins.json").read_text(encoding="utf-8").replace(old_instance, new_instance),
        encoding="utf-8",
    )
    (server / "instrumentation-manifest.json").unlink()
    (server / "execution-summary.json").unlink()
    client = tmp_path / "client-staging"
    client.mkdir()
    workload_payload = json.loads(workload.read_text(encoding="utf-8"))
    for index, row in enumerate(collection.rows):
        (client / f"dispatch-{row.request_id}.json").write_text(
            json.dumps({"request_id": row.request_id}), encoding="utf-8"
        )
        (client / f"result-{row.request_id}.json").write_text(
            json.dumps({"row": row.model_dump(mode="json"), "completion_index": index}),
            encoding="utf-8",
        )
    config = {
        "run_id": run.run_id,
        "workload_manifest": str(workload),
        "logger_config": {"enabled": True, "buffer_mode": "bounded_memory_end_flush", "buffer_capacity_events": 8192},
        "clock_contract": {"primitive": "time.perf_counter_ns"},
        "source_provenance": fixture["manifest"]["source_provenance"],
        "instrumentation_version": "mlx-int-v1",
        "event_semantics_version": "p1-mei-events-v1",
        "event_schema_version": "paper1.mlx_engine_events.v1",
        "runtime_versions": RUNTIME_VERSIONS,
        "model_revision": MODEL_REVISION,
        "scheduler_config": {"decode_concurrency": 4, "prompt_concurrency": 1, "prefill_step_size": 512, "prompt_cache_size": 0},
    }
    ledger = launcher._client_ledger_state(client, workload_payload)
    launcher._write_launcher_server_artifacts(
        config, server, client, collection=collection, ledger=ledger, reasons=(), cleanup_ok=True
    )
    output = finalize_event_bundle(
        run=run, collection=collection, server_staging=server,
        preparation_manifest=preparation, workload_manifest=workload,
        output_dir=tmp_path / "raw",
    )
    report = validate_event_bundle(output, tmp_path / "reports")
    assert report.status == "ENGINE_EVENT_SMOKE_VERIFIED", report.reasons

    # Drive the full parent lifecycle with fake children but the real checked
    # recovery, RunRecord, summary writer, immutable publisher and validator.
    (server / "instrumentation-manifest.json").unlink()
    (server / "execution-summary.json").unlink()
    launch_fixture = tmp_path / "launch-fixture"
    if failure == "client-error":
        from dataclasses import replace

        from paper1.records import RequestStatus

        failed_row = collection.rows[-1].model_copy(update={"request_status": RequestStatus.HTTP_ERROR})
        collection = replace(collection, rows=(*collection.rows[:-1], failed_row))
        result_path = client / f"result-{failed_row.request_id}.json"
        result_payload = json.loads(result_path.read_text())
        result_payload["row"] = failed_row.model_dump(mode="json")
        result_path.write_text(json.dumps(result_payload))
        events_path = server / "events.jsonl"
        events = [json.loads(line) for line in events_path.read_text().splitlines()]
        terminal = next(e for e in events if e["kind"] == "HTTP_STREAM_FINISHED" and e["attempt_id"] == "attempt-27")
        terminal["kind"] = "REQUEST_TERMINATED"
        terminal["payload"] = {"outcome": "disconnect", "reason_code": "client_disconnected"}
        events_path.write_text("".join(json.dumps(e) + "\n" for e in events))
    launch_fixture.mkdir()
    launch_manifest = _manifest(launch_fixture)
    live_config = launcher.load_preparation_manifest(launch_manifest, require_live=True)
    live_config.update({
        "run_id": run.run_id, "workload_manifest": str(workload),
        "source_provenance": fixture["manifest"]["source_provenance"],
    })
    live_config["paths"]["server_staging"] = str(server)
    monkeypatch.setattr(launcher, "load_preparation_manifest", lambda *_args, **_kwargs: live_config)
    monkeypatch.setattr(launcher, "attest_prepared_inputs", lambda _: None)
    launches = []

    def launch(*_args, **_kwargs):
        if not launches:
            process = FakeProcess("server", returncode=7 if failure == "server-exit" else 0)
        else:
            staging = Path(live_config["paths"]["client_staging"])
            staging.mkdir()
            serialize_collection(collection, staging)
            for file in client.iterdir():
                (staging / file.name).write_bytes(file.read_bytes())
            process = FakeProcess("client", return_after_polls=1)
        launches.append(process)
        return process

    now = [0.0]
    real_validate = launcher.validate_event_bundle

    def validate(*args):
        result = real_validate(*args)
        if failure == "validation-timeout":
            now[0] = 901
        elif failure == "late-signal":
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
        return result

    monkeypatch.setattr(launcher, "validate_event_bundle", validate)
    if failure in {None, "blocked-validation"}:
        from paper1.engine_event_workers import run_owned

        def supervise(function, args, kwargs, **_options):
            if function.__name__ != "_retain_and_validate":
                return function(*args, **kwargs)
            deadline = time.monotonic() + (1.5 if failure else 5)
            kwargs = {**kwargs, "deadline": deadline, "clock": time.monotonic}
            if failure is None:
                return run_owned(function, args, kwargs, deadline=deadline)
            return run_owned(
                _blocked_offline_phase,
                (function.__name__, args, kwargs, "validation-after-report"), {}, deadline=deadline,
            )

        launcher.run_owned = supervise
    started = time.monotonic()
    result = launcher.main(
        ["--manifest", str(preparation), "--confirm-engine-event-smoke"],
        popen=launch, port_in_use=lambda _: False, wait_ready=lambda *_: True,
        check_power=lambda stage: not (failure == "post-power" and stage == "post"),
        attest_runtime=_runtime_attestation,
        clock=lambda: now[0], sleep=lambda _: None,
    )
    assert result == (143 if failure == "late-signal" else 2 if failure else 0)
    if failure == "blocked-validation":
        assert time.monotonic() - started < 2.5
    assert len(launches) == 2 and all(process.waited for process in launches)
    saved = json.loads((Path(live_config["paths"]["raw_output_dir"]) / "evidence/execution-summary.json").read_text())
    assert len(saved["attempted_request_ids"]) == 28
    assert len(saved["terminal_request_ids"]) == 28
    assert saved["unresolved_request_ids"] == saved["undispatched_request_ids"] == []
    assert saved["server_exit_code"] == (7 if failure == "server-exit" else 0)
    report_root = Path(live_config["paths"]["report_root"])
    external = json.loads((report_root / f"{run.run_id}-engine-events.json").read_text())
    if failure:
        expected = {"post-power": "power_postcheck_failed", "validation-timeout": "total_timeout", "late-signal": "interrupted", "client-error": "UNSUCCESSFUL_ATTEMPT", "blocked-validation": "total_timeout", "server-exit": "owned_child_cleanup_failed"}[failure]
        assert external["status"] != "ENGINE_EVENT_SMOKE_VERIFIED"
        assert expected in external["reasons"]
        assert expected in external["execution_summary"]["stop_reasons"]
        if failure == "post-power":
            assert expected in saved["stop_reasons"]
            assert saved["execution_status"] != "COMPLETED"
        if failure == "client-error":
            assert external["status"] == "FAILED_SMOKE"
    else:
        assert external["status"] == "ENGINE_EVENT_SMOKE_VERIFIED"
        assert external["source_manifest_sha256"] == _sha(Path(live_config["paths"]["raw_output_dir"]) / "manifest.json")


def _blocking_offline_worker():
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    time.sleep(30)


def test_owned_worker_enforces_wall_clock_deadline_without_waiting_for_work():
    from paper1.engine_event_workers import run_owned

    started = time.monotonic()
    with pytest.raises(TimeoutError):
        run_owned(_blocking_offline_worker, (), {}, deadline=started + 0.6)
    assert time.monotonic() - started < 1.5


def _blocked_offline_phase(name, args, kwargs, phase):
    from experiments import run_mlx_event_smoke as launcher

    if phase == "validation-after-report":
        validate = launcher.validate_event_bundle

        def blocked_validate(*call_args):
            result = validate(*call_args)
            assert result.status == "ENGINE_EVENT_SMOKE_VERIFIED"
            _blocking_offline_worker()
            return result

        launcher.validate_event_bundle = blocked_validate
        return getattr(launcher, name)(*args, **kwargs)
    target = {
        "hashing": "attest_prepared_inputs", "recovery": "_recover_collection",
        "publication": "finalize_event_bundle", "validation": "validate_event_bundle",
    }[phase]
    setattr(launcher, target, lambda *_args, **_kwargs: _blocking_offline_worker())
    return getattr(launcher, name)(*args, **kwargs)


@pytest.mark.parametrize("phase", ["hashing", "recovery", "publication", "validation"])
def test_parent_bounds_blocking_offline_phases_and_never_commits_verified(tmp_path, phase):
    from paper1.engine_event_workers import run_owned

    launcher = _launcher_module()
    manifest = _manifest(tmp_path)
    config = json.loads(manifest.read_text())
    launches = []

    def supervise(function, args, kwargs, **options):
        target = "_preflight_files" if phase == "hashing" else "_retain_and_validate"
        if function.__name__ != target:
            return function(*args, **kwargs)
        deadline = time.monotonic() + 1.2
        if "deadline" in kwargs:
            kwargs = {**kwargs, "deadline": deadline, "clock": time.monotonic}
        return run_owned(
            _blocked_offline_phase, (function.__name__, args, kwargs, phase), {}, deadline=deadline
        )

    launcher.run_owned = supervise

    def launch(*_args, **_kwargs):
        process = FakeProcess("server" if not launches else "client", return_after_polls=None if not launches else 1)
        launches.append(process)
        return process

    started = time.monotonic()
    assert launcher.main(
        ["--manifest", str(manifest), "--confirm-engine-event-smoke"],
        popen=launch, port_in_use=lambda _: False, wait_ready=lambda *_: True,
        check_power=lambda _: True, attest_runtime=_runtime_attestation,
    ) == 2
    assert time.monotonic() - started < 2.5
    if phase == "hashing":
        assert launches == []
    else:
        assert len(launches) == 2 and all(p.waited for p in launches)
        saved = json.loads((Path(config["paths"]["report_root"]) / f"{config['run_id']}-engine-events.json").read_text())
        assert saved["status"] == "INVALID_EVIDENCE"
        assert "total_timeout" in saved["reasons"]
        assert "total_timeout" in saved["execution_summary"]["stop_reasons"]


def test_real_spawned_workers_retain_missing_flush_as_invalid(tmp_path):
    from paper1.engine_event_workers import run_owned

    launcher = _launcher_module()
    launcher.run_owned = run_owned
    manifest = _manifest(tmp_path)
    config = json.loads(manifest.read_text())
    launches = iter((FakeProcess("server"), FakeProcess("client", return_after_polls=1)))
    assert launcher.main(
        ["--manifest", str(manifest), "--confirm-engine-event-smoke"],
        popen=lambda *_args, **_kwargs: next(launches), port_in_use=lambda _: False,
        wait_ready=lambda *_: True, check_power=lambda _: True, attest_runtime=_runtime_attestation,
    ) == 2
    report = json.loads((Path(config["paths"]["report_root"]) / f"{config['run_id']}-engine-events.json").read_text())
    assert report["status"] == "INVALID_EVIDENCE"
    assert Path(config["paths"]["raw_output_dir"]).is_dir()


def test_signal_after_atomic_report_commit_does_not_rewrite_committed_snapshot(tmp_path, monkeypatch):
    launcher = _launcher_module()
    config = json.loads(_manifest(tmp_path).read_text())
    launcher._claim_run_root(config)
    launcher._stage_lifecycle_candidates(
        config, reasons=(), summary={"execution_status": "COMPLETED"},
        status="ENGINE_EVENT_SMOKE_VERIFIED",
    )
    state = launcher.InterruptionState()
    replace = launcher.os.replace

    def interrupted_replace(source, target):
        replace(source, target)
        state.request(signal.SIGTERM, None)

    monkeypatch.setattr(launcher.os, "replace", interrupted_replace)
    assert launcher._commit_report(config, "outcome", state, 900, lambda: 0) == "interrupted"
    report = json.loads((Path(config["paths"]["report_root"]) / f"{config['run_id']}-engine-events.json").read_text())
    assert report["status"] == "ENGINE_EVENT_SMOKE_VERIFIED"
    assert report["execution_summary"]["stop_reasons"] == []


def test_interruption_does_not_erase_a_worker_timeout_from_saved_report(tmp_path):
    launcher = _launcher_module()
    config = json.loads(_manifest(tmp_path).read_text())
    launcher._claim_run_root(config)
    state = launcher.InterruptionState()
    state.request(signal.SIGTERM, None)
    assert launcher._commit_report(config, "timeout-interrupted", state, 900, lambda: 0) == "timeout-interrupted"
    report = json.loads((Path(config["paths"]["report_root"]) / f"{config['run_id']}-engine-events.json").read_text())
    assert report["execution_summary"]["stop_reasons"] == ["interrupted", "total_timeout"]


def _blocked_canonical_replace(source, destination, marker, replace_first):
    if replace_first:
        os.replace(source, destination)
    Path(marker).write_text(str(os.getpid()))
    _blocking_offline_worker()


def test_owned_worker_does_not_start_after_commit_cancellation(monkeypatch):
    from paper1 import engine_event_workers as workers

    monkeypatch.setattr(
        workers.multiprocessing, "get_context",
        lambda *_args: pytest.fail("cancelled commit must not start another child"),
    )
    with pytest.raises(InterruptedError):
        workers.run_owned(time.sleep, (30,), {}, deadline=time.monotonic() + 1, cancelled=lambda: True)


@pytest.mark.parametrize("replace_first", [False, True])
def test_canonical_report_commit_cannot_outlive_global_deadline(tmp_path, monkeypatch, replace_first):
    """A filesystem stall before or after rename must not trap the parent."""
    launcher = _launcher_module()
    config = json.loads(_manifest(tmp_path).read_text())
    launcher._claim_run_root(config)
    launcher._stage_lifecycle_candidates(
        config, reasons=(), summary={"execution_status": "COMPLETED"},
        status="ENGINE_EVENT_SMOKE_VERIFIED",
    )
    root = Path(config["paths"]["report_root"])
    target = root / f"{config['run_id']}-engine-events.json"
    replace = os.replace
    marker = tmp_path / "commit-worker-pid"

    from paper1.engine_event_workers import run_owned

    def supervise(function, args, kwargs, **options):
        return run_owned(
            _blocked_canonical_replace, (*args, str(marker), replace_first), kwargs, **options,
        )

    launcher.run_owned = supervise

    def blocked_replace(source, destination):
        if Path(source).name == "outcome.json":
            if replace_first:
                replace(source, destination)
            time.sleep(2)
            if replace_first:
                return
        replace(source, destination)

    monkeypatch.setattr(launcher.os, "replace", blocked_replace)
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        launcher._commit_report(
            config, "outcome", launcher.InterruptionState(), started + 1.5, time.monotonic,
        )
    elapsed = time.monotonic() - started
    assert elapsed < 1.5, "canonical commit escaped the absolute global deadline"
    assert marker.exists(), "the owned commit worker did not reach the blocked operation"
    with pytest.raises(ProcessLookupError):
        os.kill(int(marker.read_text()), 0)
    if replace_first:
        report = json.loads(target.read_text())
        assert report["status"] == "ENGINE_EVENT_SMOKE_VERIFIED"
    else:
        assert not target.exists()


@pytest.mark.parametrize("replace_first", [False, True])
@pytest.mark.parametrize("stop", ["timeout", "signal"])
def test_main_commit_worker_stop_is_nonzero_and_reaps_only_owned_child(
    tmp_path, monkeypatch, replace_first, stop,
):
    from paper1.engine_event_workers import run_owned

    launcher = _launcher_module()
    manifest = _manifest(tmp_path)
    config = json.loads(manifest.read_text())
    state = launcher.InterruptionState()
    marker = tmp_path / "commit-worker-pid"
    offset = [0.0]
    clock = lambda: time.monotonic() + offset[0]
    old_replace = os.replace

    def late_parent_replace(source, destination):
        # This is the RED path: before the fix the parent blocks here.
        if Path(source).name == "outcome.json":
            if replace_first:
                old_replace(source, destination)
            if stop == "signal":
                state.request(signal.SIGTERM, None)
            time.sleep(2)
            if replace_first:
                return
        old_replace(source, destination)

    def supervise(function, args, kwargs, **options):
        if function.__name__ == "_retain_and_validate":
            launcher._stage_lifecycle_candidates(
                config, reasons=(), summary={"execution_status": "COMPLETED"},
                status="ENGINE_EVENT_SMOKE_VERIFIED",
            )
            offset[0] = 898.5
            return {"status": "ENGINE_EVENT_SMOKE_VERIFIED", "reasons": [], "run_dir": None}
        if function.__name__ == "replace_report":
            cancelled = options["cancelled"]

            def interrupt_when_blocked():
                if stop == "signal" and marker.exists() and state.signum is None:
                    state.request(signal.SIGTERM, None)
                return cancelled()

            return run_owned(
                _blocked_canonical_replace, (*args, str(marker), replace_first), kwargs,
                **{**options, "cancelled": interrupt_when_blocked},
            )
        return function(*args, **kwargs)

    launcher.run_owned = supervise
    monkeypatch.setattr(launcher.os, "replace", late_parent_replace)
    launches = [FakeProcess("server"), FakeProcess("client", return_after_polls=1)]
    processes = iter(launches)
    # An unrelated, harmless stdlib process must survive all owned escalation.
    unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        started = time.monotonic()
        result = launcher.main(
            ["--manifest", str(manifest), "--confirm-engine-event-smoke"],
            interruption=state, popen=lambda *_args, **_kwargs: next(processes),
            port_in_use=lambda _: False, wait_ready=lambda *_: True,
            check_power=lambda _: True, attest_runtime=_runtime_attestation,
            clock=clock, sleep=lambda _: None,
        )
        assert result == (143 if stop == "signal" else 2)
        assert time.monotonic() - started < 1.5
        assert all(process.waited for process in launches)
        assert unrelated.poll() is None
        assert marker.exists()
        with pytest.raises(ProcessLookupError):
            os.kill(int(marker.read_text()), 0)
        canonical = Path(config["paths"]["report_root"]) / f"{config['run_id']}-engine-events.json"
        if replace_first:
            assert json.loads(canonical.read_text())["status"] == "ENGINE_EVENT_SMOKE_VERIFIED"
        else:
            assert not canonical.exists()
    finally:
        unrelated.terminate()
        unrelated.wait(timeout=5)
