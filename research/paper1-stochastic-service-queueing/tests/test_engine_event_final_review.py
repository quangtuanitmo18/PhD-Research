"""Cross-task review regressions: real boundaries, fake transport/processes only."""

import hashlib
import importlib.metadata
import io
import json
import sys
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from paper1 import engine_event_commands as commands
from paper1.engine_event_artifacts import finalize_event_bundle, validate_event_bundle
from paper1.engine_event_validation import validate_engine_events
from tests.engine_event_fixtures import complete_fixture
from tests.test_engine_event_artifacts import _event_dict, _inputs, _publish
from tests.test_engine_event_launcher import FakeProcess, _clock, _launcher_module, _manifest


def test_early_enqueue_resolves_from_completed_join_without_raw_mutation():
    fixture = complete_fixture()
    fixture["events"] = [
        replace(e, attempt_id=None, server_request_id=None)
        if e.kind == "ENGINE_ENQUEUED" else e for e in fixture["events"]
    ]
    report = validate_engine_events(**fixture)
    assert report.status == "ENGINE_EVENT_SMOKE_VERIFIED", report.reasons
    assert all(e.attempt_id is None for e in fixture["events"] if e.kind == "ENGINE_ENQUEUED")


def test_http_disconnect_with_known_engine_identity_preserves_engine_state():
    fixture = complete_fixture()
    fixture["events"] = [
        replace(e, kind="REQUEST_TERMINATED", epoch=0, engine_uid=27,
                payload={"outcome": "disconnect", "reason_code": "http_disconnect"})
        if e.kind == "HTTP_STREAM_FINISHED" and e.attempt_id == "attempt-27" else e
        for e in fixture["events"]
    ]
    fixture["client_rows"][-1]["status"] = "HTTP_ERROR"
    report = validate_engine_events(**fixture)
    assert report.status == "FAILED_SMOKE", report.reasons
    assert report.capabilities["admission_state_consistency"] is True
    assert report.metrics[-1]["engine_completed"] is True


@pytest.mark.parametrize("corruption", ["raw999", "raw8", "input999", "expected999", "cap999", "finish"])
def test_bundle_independently_rejects_impossible_token_evidence(tmp_path, corruption):
    fixture, run, collection, server, preparation, workload = _inputs(tmp_path)
    # Pinned batchable path emits every raw token, including blank-text EOS.
    events = [replace(e, payload={"raw_generation_token_count": 7, "finish_reason": "stop"})
              if e.kind == "GENERATION_FINISHED" else e for e in fixture["events"]]
    if corruption.startswith("raw"):
        count = int(corruption[3:])
        events = [replace(e, payload={"raw_generation_token_count": count, "finish_reason": "stop"})
                  if e.kind == "GENERATION_FINISHED" else e for e in events]
    else:
        field = {"input999": "input_tokens", "expected999": "expected_input_tokens",
                 "cap999": "output_tokens_max", "finish": "finish_reason"}[corruption]
        collection = replace(collection, rows=tuple(
            row.model_copy(update={field: "length" if corruption == "finish" else 999})
            for row in collection.rows))
    (server / "events.jsonl").write_text("".join(
        json.dumps(_event_dict(e)) + "\n" for e in events))
    output = finalize_event_bundle(
        run=run, collection=collection, server_staging=server,
        preparation_manifest=preparation, workload_manifest=workload, output_dir=tmp_path / "raw")
    report = validate_event_bundle(output, tmp_path / "reports")
    assert report.status == "INVALID_EVIDENCE", report.reasons
    assert "INVALID_TOKEN_COUNTS" in report.reasons


def test_markdown_report_binds_same_raw_manifest_as_json(tmp_path):
    output = _publish(tmp_path)
    validate_event_bundle(output, tmp_path / "reports")
    payload = json.loads((tmp_path / "reports/run-synthetic-engine-events.json").read_text())
    markdown = (tmp_path / "reports/run-synthetic-engine-events.md").read_text()
    assert payload["source_manifest_sha256"] in markdown
    assert payload["event_schema_version"] in markdown


@pytest.mark.parametrize("metal", ["9.99.0", None])
def test_preparation_reads_actual_separate_metal_distribution(monkeypatch, metal):
    def metadata(name):
        if name == "mlx-metal":
            if metal is None:
                raise importlib.metadata.PackageNotFoundError(name)
            return metal
        return {"mlx": "0.32.2", "mlx-lm": "0.31.3", "transformers": "5.17.0"}[name]
    monkeypatch.setattr(commands, "version", metadata)
    if metal is None:
        with pytest.raises(ValueError, match="metadata"):
            commands._installed_runtime_versions()
    else:
        assert commands._installed_runtime_versions()["mlx_metal"] == "9.99.0"


def test_live_attestation_rejects_self_consistent_synthetic_recipe(tmp_path):
    path = _manifest(tmp_path, synthetic_recipe=True)
    config = commands.load_preparation_manifest(path, require_live=True)
    with pytest.raises(ValueError, match="pinned|recipe"):
        commands.attest_prepared_inputs(config)


@pytest.mark.parametrize("mutation", ["aggregate", "patched-server", "patch", "recorder"])
def test_live_attestation_rejects_rehashed_stale_recipe(tmp_path, mutation):
    config = json.loads(_manifest(tmp_path).read_text())
    source_path = Path(config["isolated_source_manifest"])
    source = json.loads(source_path.read_text())
    if mutation == "aggregate":
        source["patched_package_sha256"] = "c" * 64
    else:
        name = {"patched-server": "mlx_lm/server.py", "patch": "applied.patch",
                "recorder": "mlx_lm/_paper1_events.py"}[mutation]
        path = Path(config["isolated_source"]) / name
        path.write_bytes(path.read_bytes() + b"\n# stale variant\n")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        source["output_files"][name] = digest
        if name.startswith("mlx_lm/"):
            source["patched_files"][name.removeprefix("mlx_lm/")] = digest
            source["patched_package_sha256"] = hashlib.sha256(
                commands._json_bytes(source["patched_files"])).hexdigest()
        if mutation == "patch":
            source["patch_sha256"] = digest
        elif mutation == "recorder":
            source["runtime_sha256"] = digest
    source_path.write_text(json.dumps(source))
    config["source_manifest_sha256"] = hashlib.sha256(source_path.read_bytes()).hexdigest()
    config["source_provenance"] = commands._source_provenance(source)
    with pytest.raises(ValueError, match="pinned source recipe"):
        commands.attest_prepared_inputs(config)


@pytest.mark.parametrize("finish_reason", ["length", "stop"])
def test_pinned_path_valid_cap_and_eos_at_cap_are_accepted(finish_reason):
    fixture = complete_fixture()
    fixture["events"] = [
        replace(e, payload={"raw_generation_token_count": 32, "finish_reason": finish_reason})
        if e.kind == "GENERATION_FINISHED" else
        replace(e, payload={"emitted_completion_tokens": 32})
        if e.kind == "HTTP_STREAM_FINISHED" else e for e in fixture["events"]]
    for row in fixture["client_rows"]:
        row.update(completion_tokens=32, finish_reason=finish_reason)
    report = validate_engine_events(**fixture)
    assert report.status == "ENGINE_EVENT_SMOKE_VERIFIED", report.reasons


def test_nonzero_server_exit_is_not_successful_cleanup():
    launcher = _launcher_module()
    process = FakeProcess("server", returncode=7)
    assert launcher._stop_server(process, 60, _clock(), lambda _: None) is False
    assert process.waited and process.returncode == 7


@pytest.mark.parametrize("metal", ["9.99.0", None])
def test_launch_runtime_reads_separate_metal_distribution(tmp_path, monkeypatch, metal):
    launcher = _launcher_module()
    config = json.loads(_manifest(tmp_path).read_text())
    monkeypatch.setitem(sys.modules, "mlx_lm", SimpleNamespace(__file__="fake-package"))

    def metadata(name):
        if name == "mlx-metal":
            if metal is None:
                raise importlib.metadata.PackageNotFoundError(name)
            return metal
        return {"mlx": "0.32.2", "mlx-lm": "0.31.3", "transformers": "5.17.0"}[name]

    def run(argv, **kwargs):
        output = io.StringIO()
        try:
            with redirect_stdout(output):
                exec(argv[-1], {})  # noqa: S102 - actual attestation code, fake metadata/module
        except importlib.metadata.PackageNotFoundError:
            return SimpleNamespace(returncode=1, stdout="")
        return SimpleNamespace(returncode=0, stdout=output.getvalue())

    monkeypatch.setattr(importlib.metadata, "version", metadata)
    monkeypatch.setattr(launcher.subprocess, "run", run)
    if metal is None:
        with pytest.raises(ValueError, match="attestation"):
            launcher._attest_runtime(config)
    else:
        assert launcher._attest_runtime(config)["runtime_versions"]["mlx_metal"] == "9.99.0"
