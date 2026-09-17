import json
from pathlib import Path

from paper1.cli import build_parser, main
from paper1.e0 import QualificationReport


def test_e0_cli_accepts_the_declared_public_arguments(tmp_path: Path) -> None:
    """Catches the E0 entry point omitting a required public configuration input."""
    args = build_parser().parse_args(
        [
            "e0",
            "--base-url",
            "http://127.0.0.1:8080/v1",
            "--model",
            "test-model",
            "--backend",
            "mlx",
            "--protocol",
            "configs/protocol-v1.toml",
            "--seed",
            "11",
            "--requests",
            "20",
            "--output-root",
            str(tmp_path),
        ]
    )

    assert args.command == "e0"
    assert args.model == "test-model"
    assert args.output_root == tmp_path


def test_vllm_cli_passes_valid_server_manifest_evidence_to_e0(
    tmp_path: Path, monkeypatch
) -> None:
    manifest_path = tmp_path / "server-manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "vllm_version": "0.25.0",
                "command_line_flags": ["--enable-per-request-metrics"],
                "parser_identifier": "vllm-per-request-metrics-v1",
                "version_compatibility_verified": True,
            }
        )
    )
    captured = {}

    def fake_run_e0(config):
        captured["config"] = config
        return QualificationReport(
            status="QUALIFIED_MAIN",
            reasons=(),
            run_id="e0-test",
            run_dir=None,
            attempted_requests=0,
        )

    monkeypatch.setattr("paper1.cli.run_e0", fake_run_e0)
    monkeypatch.setattr("paper1.cli._probe_models", lambda *_args: ("test-model",))

    exit_code = main(
        [
            "e0",
            "--base-url",
            "http://127.0.0.1:8080/v1",
            "--model",
            "test-model",
            "--backend",
            "vllm",
            "--protocol",
            "configs/protocol-v1.toml",
            "--seed",
            "11",
            "--output-root",
            str(tmp_path / "raw"),
            "--server-manifest",
            str(manifest_path),
        ]
    )

    assert exit_code == 0
    config = captured["config"]
    assert config.vllm_version == "0.25.0"
    assert config.vllm_command_line_flags == ("--enable-per-request-metrics",)
    assert config.vllm_parser_identifier == "vllm-per-request-metrics-v1"
    assert config.vllm_version_compatibility_verified is True


def test_vllm_cli_without_server_manifest_fails_closed(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(
        "paper1.cli.run_e0",
        lambda *_args: (_ for _ in ()).throw(AssertionError("must not run without evidence")),
    )

    exit_code = main(
        [
            "e0",
            "--base-url",
            "http://127.0.0.1:8080/v1",
            "--model",
            "test-model",
            "--backend",
            "vllm",
            "--protocol",
            "configs/protocol-v1.toml",
            "--seed",
            "11",
            "--output-root",
            str(tmp_path / "raw"),
        ]
    )

    assert exit_code == 2
    output = capsys.readouterr().out
    assert "E0 status: FAILED" in output
    assert "server manifest" in output
    assert "test-model" not in output


def test_vllm_cli_rejects_invalid_server_manifest_without_printing_contents(
    tmp_path: Path, capsys
) -> None:
    manifest_path = tmp_path / "server-manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "vllm_version": "0.25.0",
                "command_line_flags": ["--enable-per-request-metrics"],
                "parser_identifier": "vllm-per-request-metrics-v1",
                "version_compatibility_verified": "true",
                "secret": "do-not-print",
            }
        )
    )

    exit_code = main(
        [
            "e0",
            "--base-url",
            "http://127.0.0.1:8080/v1",
            "--model",
            "test-model",
            "--backend",
            "vllm",
            "--protocol",
            "configs/protocol-v1.toml",
            "--seed",
            "11",
            "--output-root",
            str(tmp_path / "raw"),
            "--server-manifest",
            str(manifest_path),
        ]
    )

    assert exit_code == 2
    output = capsys.readouterr().out
    assert "E0 status: FAILED" in output
    assert "server manifest" in output
    assert "do-not-print" not in output
