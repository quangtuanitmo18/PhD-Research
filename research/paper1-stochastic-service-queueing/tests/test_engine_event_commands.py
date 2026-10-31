"""Offline command tests for Task 7 preparation, collection, and validation."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from paper1.cli import build_parser, main
from tests.test_engine_event_launcher import MODEL_REVISION, _manifest


def _source_tree(tmp_path: Path) -> Path:
    source = tmp_path / "site-packages" / "mlx_lm"
    source.mkdir(parents=True)
    (source.parent / "mlx_lm-0.31.3.dist-info/licenses").mkdir(parents=True)
    (source / "server.py").write_text("server", encoding="utf-8")
    (source / "generate.py").write_text("generate", encoding="utf-8")
    (source.parent / "mlx_lm-0.31.3.dist-info/licenses/LICENSE").write_text("license", encoding="utf-8")
    return source


def _model_snapshot(tmp_path: Path) -> Path:
    model = tmp_path / MODEL_REVISION
    model.mkdir()
    (model / "tokenizer.json").write_text("{}", encoding="utf-8")
    (model / "config.json").write_text("{}", encoding="utf-8")
    return model


def test_commands_register_without_import_or_live_side_effects(capsys: pytest.CaptureFixture[str]):
    parser = build_parser()
    with pytest.raises(SystemExit) as exc:
        parser.parse_args(["mei-collect", "--help"])
    assert exc.value.code == 0
    assert "mei-prepare" in parser.format_help()
    assert "--confirm-engine-event-smoke" in capsys.readouterr().out


def test_prepare_creates_attested_draft_that_is_not_live_authorization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from paper1 import engine_event_commands as commands

    def fake_prepare(_source: Path, destination: Path, _patch: Path, _runtime: Path) -> Path:
        package = destination / "mlx_lm"
        package.mkdir(parents=True)
        files = {
            "mlx_lm/server.py": b"patched-server",
            "mlx_lm/generate.py": b"patched-generate",
            "mlx_lm/_paper1_events.py": b"runtime",
            "LICENSE": b"license",
            "applied.patch": b"patch",
        }
        for name, raw in files.items():
            path = destination / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        payload = {
            "original_files": {"server.py": "a" * 64, "generate.py": "b" * 64},
            "patched_package_sha256": "c" * 64,
            "runtime_sha256": hashlib.sha256(files["mlx_lm/_paper1_events.py"]).hexdigest(),
            "patch_sha256": hashlib.sha256(files["applied.patch"]).hexdigest(),
            "output_files": {
                name: hashlib.sha256(raw).hexdigest() for name, raw in files.items()
            },
        }
        manifest = destination / "manifest.json"
        manifest.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
        return manifest

    class Tokenizer:
        def apply_chat_template(self, messages, **_kwargs):
            return messages[0]["content"].split()

    monkeypatch.setattr(commands, "prepare_engine_copy", fake_prepare)
    monkeypatch.setattr(commands, "_load_event_tokenizer", lambda _path: Tokenizer())
    monkeypatch.setattr(commands, "count_chat_input_tokens", lambda _tok, text: len(text.split()))
    monkeypatch.setattr(
        commands,
        "_installed_runtime_versions",
        lambda: {"mlx": "0.32.2", "mlx_metal": "0.32.2", "mlx_lm": "0.31.3", "transformers": "5.17.0"},
    )
    source, model, output = _source_tree(tmp_path), _model_snapshot(tmp_path), tmp_path / "prepared"
    assert main(["mei-prepare", "--source-package", str(source), "--model-snapshot", str(model), "--output-dir", str(output)]) == 0
    payload = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    workload = json.loads((output / "workload.json").read_text(encoding="utf-8"))
    assert payload["approved_phase"] == "PREPARED_NOT_AUTHORIZED"
    assert payload["live_authorized"] is False
    assert payload["environment_evidence"] is None
    assert payload["instrumentation_version"] == "mlx-int-v1"
    assert payload["runtime_versions"]["mlx_lm"] == "0.31.3"
    assert len(payload["model_inventory"]) == 2
    assert len(workload["attempts"]) == 28
    commands.load_preparation_manifest(output / "manifest.json", require_live=False)
    with pytest.raises(ValueError, match="authorized"):
        commands.load_preparation_manifest(output / "manifest.json", require_live=True)


def test_manifest_rejects_missing_real_source_hash_instead_of_zero_default(tmp_path: Path):
    from paper1 import engine_event_commands as commands

    manifest = _manifest(tmp_path)
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["source_provenance"].pop("patch_sha256")
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="provenance"):
        commands.load_preparation_manifest(manifest, require_live=True)


def test_collect_uses_shared_stop_file_and_only_client_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from paper1 import engine_event_commands as commands

    manifest = _manifest(tmp_path)
    config = commands.load_preparation_manifest(manifest, require_live=True)
    captured = {}

    class Backend:
        async def generate(self, _spec):  # pragma: no cover - fake collect owns the test
            raise AssertionError

    async def fake_collect(plan, backend, **kwargs):
        captured["plan"] = plan
        captured["backend"] = backend
        captured["before"] = kwargs["stop_requested"]()
        Path(config["paths"]["stop_file"]).touch()
        captured["after"] = kwargs["stop_requested"]()
        return "collection"

    def fake_serialize(_collection, client_staging):
        (client_staging / "collection.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr(commands, "OpenAIStreamingBackend", lambda *_args, **_kwargs: Backend())
    monkeypatch.setattr(commands, "collect_event_smoke", fake_collect)
    monkeypatch.setattr(commands, "serialize_collection", fake_serialize)
    staging = Path(config["paths"]["client_staging"])
    assert main(["mei-collect", "--manifest", str(manifest), "--staging-root", str(staging), "--confirm-engine-event-smoke"]) == 0
    assert captured["before"] is False and captured["after"] is True
    assert isinstance(captured["backend"], Backend)
    assert (staging / "collection.json").is_file()


def test_validate_engine_events_is_offline_task6_delegation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    from paper1 import engine_event_commands as commands

    calls = []
    monkeypatch.setattr(
        commands,
        "validate_event_bundle",
        lambda run, reports: calls.append((run, reports)) or SimpleNamespace(status="INVALID_EVIDENCE", reasons=("MISSING_SERVER_ARTIFACT",)),
    )
    run, reports = tmp_path / "raw", tmp_path / "reports"
    assert main(["validate-engine-events", "--run-dir", str(run), "--report-root", str(reports)]) == 2
    assert calls == [(run, reports)]
    assert "INVALID_EVIDENCE" in capsys.readouterr().out


@pytest.mark.parametrize("failure", ["changed", "invalid", "reused"])
def test_real_collect_stops_on_bridge_failure_and_retains_observed_ids(tmp_path, monkeypatch, failure):
    from paper1 import engine_event_commands as commands
    from paper1.backends.openai_stream import OpenAIStreamingBackend
    from paper1.engine_event_smoke import read_staging_record
    from tests.fakes import FakeAsyncStream, FakeChoice, FakeChunk, FakeDelta, FakeUsage

    manifest = _manifest(tmp_path)
    config = commands.load_preparation_manifest(manifest, require_live=True)
    plan = commands._load_smoke_plan(Path(config["workload_manifest"]))
    dispatched = []

    def backend(*args, **kwargs):
        value = OpenAIStreamingBackend(*args, **kwargs)

        async def stream(**payload):
            index = len(dispatched)
            dispatched.append(payload["extra_headers"]["X-Paper1-Request-ID"])
            response_id = "response-first" if failure == "reused" else f"response-{index}"
            last_id = ("different" if failure == "changed" else "bad id") if index == 0 and failure != "reused" else response_id
            return FakeAsyncStream([
                FakeChunk([FakeChoice(FakeDelta("retained"), "stop")], id=response_id),
                FakeChunk([], FakeUsage(plan[index].spec.expected_input_tokens, 1), id=last_id),
            ])

        value._stream_factory = stream
        return value

    monkeypatch.setattr(commands, "OpenAIStreamingBackend", backend)
    staging = Path(config["paths"]["client_staging"])
    main(["mei-collect", "--manifest", str(manifest), "--staging-root", str(staging), "--confirm-engine-event-smoke"])
    result = read_staging_record(staging, "collection.json")
    assert len(dispatched) == (2 if failure == "reused" else 1)
    assert "response_id_bridge_failure" in result["stop_reasons"]
    assert result["rows"][-1]["error_type"] == "ResponseIdBridgeError"
    assert result["response_ids"][dispatched[0]] == ("response-first" if failure == "reused" else "response-0")
    assert Path(config["paths"]["stop_file"]).exists()
