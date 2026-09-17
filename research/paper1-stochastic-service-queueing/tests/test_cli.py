import json
from pathlib import Path

import pytest

from paper1.cli import build_parser, main
from paper1.e0 import QualificationReport
from paper1.readiness import ReadinessReport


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
            "--environment-manifest",
            str(tmp_path / "environment.json"),
        ]
    )

    assert args.command == "e0"
    assert args.model == "test-model"
    assert args.output_root == tmp_path
    assert args.environment_manifest == tmp_path / "environment.json"


def test_readiness_cli_reports_the_external_report_without_writing_raw_bundle(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """Catches the public readiness command bypassing the read-only validator boundary."""
    captured = {}
    report_path = tmp_path / "results" / "reports" / "e0-test-readiness.json"

    def fake_validate(run_dir: Path, *, backend: str) -> ReadinessReport:
        captured["run_dir"] = run_dir
        captured["backend"] = backend
        return ReadinessReport(False, "PILOT_ONLY", ("MLX is pilot-only and not main-ready",), "e0-test", report_path)

    monkeypatch.setattr("paper1.cli.validate_readiness", fake_validate)
    run_dir = tmp_path / "data" / "raw" / "e0-test"
    exit_code = main(["validate-readiness", "--run-dir", str(run_dir), "--backend", "mlx"])

    assert exit_code == 0
    assert captured == {"run_dir": run_dir, "backend": "mlx"}
    output = capsys.readouterr().out
    assert "Readiness status: PILOT_ONLY" in output
    assert str(report_path) in output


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
    environment_path = tmp_path / "environment.json"
    environment_path.write_text(json.dumps(_environment_manifest_payload()))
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
            "--environment-manifest",
            str(environment_path),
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
    assert config.environment is not None
    assert config.environment.model_revision == "unit-test-revision"


def test_e0_cli_rejects_nested_duplicate_environment_keys_without_exposing_payload(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """Catches accepting a duplicate-key secret hidden inside environment JSON."""
    environment_path = tmp_path / "environment.json"
    environment_path.write_text(
        json.dumps(
            _environment_manifest_payload()
            | {
                "hardware_json": (
                    '{"gpu_name":"test-gpu","gpu_name":"Authorization: Bearer secret-value",'
                    '"gpu_uuid":"GPU-test"}'
                )
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "paper1.cli.run_e0",
        lambda *_args: (_ for _ in ()).throw(AssertionError("duplicate manifest must not reach E0")),
    )

    exit_code = main(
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
            "--output-root",
            str(tmp_path / "raw"),
            "--environment-manifest",
            str(environment_path),
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 2
    assert "valid environment manifest evidence is required" in captured.out
    assert "secret-value" not in captured.out
    assert "secret-value" not in captured.err
    assert not (tmp_path / "raw").exists()


def test_e0_cli_rejects_duplicate_outer_environment_keys_without_exposing_payload(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """Catches duplicate keys in the manifest object before nested evidence is read."""
    environment_path = tmp_path / "environment.json"
    environment_path.write_text(
        '{"model_revision":"unit-test-revision","model_revision":"secret-value"}',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "paper1.cli.run_e0",
        lambda *_args: (_ for _ in ()).throw(AssertionError("duplicate manifest must not reach E0")),
    )

    exit_code = main(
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
            "--output-root",
            str(tmp_path / "raw"),
            "--environment-manifest",
            str(environment_path),
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 2
    assert "valid environment manifest evidence is required" in captured.out
    assert "secret-value" not in captured.out
    assert "secret-value" not in captured.err
    assert not (tmp_path / "raw").exists()


def _environment_manifest_payload() -> dict[str, object]:
    return {
        "model_revision": "unit-test-revision",
        "hardware_json": '{"gpu_name":"test-gpu","gpu_uuid":"GPU-test"}',
        "os_version": "test-os",
        "driver_version": "570.00",
        "cuda_version": "12.8",
        "power_thermal_settings_json": '{"power_limit_w":"300","thermal_state":"nominal"}',
        "engine_version": "0.25.0",
        "serving_config_json": '{"max_num_seqs":"32","scheduler_policy":"fcfs"}',
        "raw_captures": {
            "linux_release": "NAME=Test Linux\n",
            "nvidia_smi": "GPU test-gpu\n",
            "cuda_version": "CUDA Version 12.8\n",
            "vllm_version": "vLLM 0.25.0\n",
        },
    }


@pytest.mark.parametrize(
    "flags",
    [
        [],
        ["--enable-per-request-metrics", "--enable-per-request-metrics"],
    ],
)
def test_vllm_cli_rejects_empty_or_duplicate_qualification_flags(
    tmp_path: Path, monkeypatch, capsys, flags: list[str]
) -> None:
    manifest_path = tmp_path / "server-manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "vllm_version": "0.25.0",
                "command_line_flags": flags,
                "parser_identifier": "vllm-per-request-metrics-v1",
                "version_compatibility_verified": True,
            }
        )
    )

    def fail_if_e0_runs(*_args):
        raise AssertionError("invalid qualification flags must be rejected before E0")

    monkeypatch.setattr("paper1.cli.run_e0", fail_if_e0_runs)
    output_root = tmp_path / "raw"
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
            str(output_root),
            "--server-manifest",
            str(manifest_path),
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 2
    assert "E0 status: FAILED" in captured.out
    assert captured.err == ""
    assert not output_root.exists()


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


@pytest.mark.parametrize(
    ("flags", "secret"),
    [
        (["--api-key=sk-inline-123"], "sk-inline-123"),
        (["--api-key", "sk-split-123"], "sk-split-123"),
        (["--authorization=Bearer inline-auth"], "inline-auth"),
        (["--authorization", "Bearer split-auth"], "split-auth"),
        (["--header", "Authorization: Bearer split-header"], "split-header"),
        (["-H", "header-secret"], "header-secret"),
        (["--token=token-inline"], "token-inline"),
        (["--password", "password-split"], "password-split"),
        (["--secret=secret-inline"], "secret-inline"),
        (["--enable-per-request-metrics=true"], "enable-value-secret"),
        (["--enable-per-request-metrics", "value-secret"], "value-secret"),
        (["--unknown-flag"], "unknown-flag"),
        (["--model", "model-secret"], "model-secret"),
        (["positional-secret"], "positional-secret"),
    ],
)
def test_vllm_cli_rejects_credential_bearing_flags_without_leaking_them(
    tmp_path: Path, monkeypatch, capsys, flags: list[str], secret: str
) -> None:
    manifest_path = tmp_path / "server-manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "vllm_version": "0.25.0",
                "command_line_flags": flags,
                "parser_identifier": "vllm-per-request-metrics-v1",
                "version_compatibility_verified": True,
            }
        )
    )

    def fail_if_e0_runs(*_args):
        raise AssertionError("credential-bearing manifest must be rejected before E0")

    monkeypatch.setattr("paper1.cli.run_e0", fail_if_e0_runs)
    output_root = tmp_path / "raw"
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
            str(output_root),
            "--server-manifest",
            str(manifest_path),
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 2
    assert "E0 status: FAILED" in captured.out
    assert secret not in captured.out
    assert secret not in captured.err
    assert not output_root.exists()
