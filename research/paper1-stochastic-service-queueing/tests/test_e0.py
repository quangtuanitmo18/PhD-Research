import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from paper1.artifacts import sha256_file
from paper1.e0 import E0Config, EnvironmentEvidence, run_e0
from paper1.protocol import load_protocol_snapshot
from paper1.readiness import validate_readiness
from paper1.records import BackendKind, RequestStatus
from tests.fakes import E0FakeBackend, run_e0_with_backend, valid_vllm_metrics


def test_vllm_e0_requires_server_metrics(tmp_path) -> None:
    """Catches certifying a main backend without qualified server timing."""
    report = run_e0_with_backend(tmp_path, backend="vllm", metrics=None)

    assert report.status == "FAILED"
    assert "qualified server timing" in report.reasons


def test_mlx_e0_is_explicitly_pilot_only(tmp_path) -> None:
    """Catches promoting an MLX result to a main-experiment qualification."""
    report = run_e0_with_backend(tmp_path, backend="mlx", metrics=None)

    assert report.status == "PILOT_ONLY"


def test_vllm_e0_passes_with_consistent_metrics(tmp_path) -> None:
    """Catches rejecting a fully evidenced, internally consistent vLLM probe."""
    report = run_e0_with_backend(tmp_path, backend="vllm", metrics=valid_vllm_metrics())

    assert report.status == "QUALIFIED_MAIN"


def test_mlx_e0_bundle_validates_as_pilot_only_without_raw_bundle_mutation(tmp_path: Path) -> None:
    """Catches E0 producing a pilot bundle that its own readiness gate rejects."""
    e0_report = run_e0_with_backend(tmp_path / "raw", backend="mlx", metrics=None)

    assert e0_report.run_dir is not None
    raw_checksums_before = {
        path.relative_to(e0_report.run_dir).as_posix(): sha256_file(path)
        for path in e0_report.run_dir.rglob("*")
        if path.is_file()
    }
    readiness = validate_readiness(
        e0_report.run_dir,
        backend="mlx",
        report_root=tmp_path / "reports",
    )

    assert readiness.ready is False
    assert readiness.status == "PILOT_ONLY"
    assert {
        path.relative_to(e0_report.run_dir).as_posix(): sha256_file(path)
        for path in e0_report.run_dir.rglob("*")
        if path.is_file()
    } == raw_checksums_before


def test_vllm_e0_bundle_validates_as_main_ready(tmp_path: Path) -> None:
    """Catches E0 producing qualified vLLM evidence that readiness cannot consume."""
    e0_report = run_e0_with_backend(tmp_path / "raw", backend="vllm", metrics=valid_vllm_metrics())

    assert e0_report.status == "QUALIFIED_MAIN"
    assert e0_report.run_dir is not None
    readiness = validate_readiness(
        e0_report.run_dir,
        backend="vllm",
        report_root=tmp_path / "reports",
    )

    assert readiness.ready is True
    assert readiness.status == "QUALIFIED_MAIN"


def test_e0_requires_environment_evidence_before_dispatching_requests(tmp_path: Path) -> None:
    """Catches E0 running requests before immutable environment evidence is supplied."""
    backend = E0FakeBackend(None)
    report = run_e0(
        replace(_config(tmp_path, backend=backend, backend_kind=BackendKind.MLX), environment=None)
    )

    assert report.status == "FAILED"
    assert "environment evidence is required" in report.reasons
    assert backend.specs == []


def test_e0_rejects_unverifiable_log_references_before_dispatch(tmp_path: Path) -> None:
    """Catches accepting caller-supplied log/checksum references instead of raw captures."""
    backend = E0FakeBackend(None)
    config = _config(tmp_path, backend=backend, backend_kind=BackendKind.MLX)
    assert config.environment is not None
    report = run_e0(
        replace(config, environment=replace(config.environment, raw_captures={"server": "server.log"}))
    )

    assert report.status == "FAILED"
    assert "environment capture evidence is invalid" in report.reasons
    assert backend.specs == []


def test_e0_rejects_capture_without_raw_command_output(tmp_path: Path) -> None:
    """Catches treating a bare value as a captured command result."""
    backend = E0FakeBackend(None)
    config = _config(tmp_path, backend=backend, backend_kind=BackendKind.MLX)
    assert config.environment is not None
    raw_captures = dict(config.environment.raw_captures)
    raw_captures["mlx_version"] = "mlx-lm 0.1.0"

    report = run_e0(replace(config, environment=replace(config.environment, raw_captures=raw_captures)))

    assert report.status == "FAILED"
    assert "environment capture evidence is invalid" in report.reasons
    assert backend.specs == []


def test_e0_embeds_allowlisted_raw_captures_with_computed_digests(tmp_path: Path) -> None:
    """Catches publishing external references or caller-supplied capture digests."""
    config = _config(tmp_path, backend=E0FakeBackend(None), backend_kind=BackendKind.MLX)
    assert config.environment is not None
    report = run_e0(config)

    assert report.run_dir is not None
    run = pq.read_table(report.run_dir / "run.parquet").to_pylist()[0]
    assert json.loads(run["logs_json"]) == config.environment.raw_captures
    assert json.loads(run["checksums_json"]) == {
        key: hashlib.sha256(value.encode("utf-8")).hexdigest()
        for key, value in config.environment.raw_captures.items()
    }


def test_e0_persists_canonical_environment_json_from_validated_evidence(tmp_path: Path) -> None:
    """Catches copying noncanonical manifest JSON directly into the run bundle."""
    config = _config(tmp_path, backend=E0FakeBackend(None), backend_kind=BackendKind.MLX)
    assert config.environment is not None
    environment = replace(
        config.environment,
        hardware_json='{"platform":"macOS","chip":"Apple M3"}',
        power_thermal_settings_json='{"thermal_state":"nominal","power_mode":"default"}',
        serving_config_json='{"generation_mode":"natural_eos","context_length":"8192"}',
    )

    report = run_e0(replace(config, environment=environment))

    assert report.run_dir is not None
    run = pq.read_table(report.run_dir / "run.parquet").to_pylist()[0]
    assert run["hardware_json"] == '{"chip":"Apple M3","platform":"macOS"}'
    assert run["power_thermal_settings_json"] == '{"power_mode":"default","thermal_state":"nominal"}'
    assert json.loads(run["serving_config_json"])["settings"] == {
        "context_length": "8192",
        "generation_mode": "natural_eos",
    }


@pytest.mark.parametrize(
    "capture_reference",
    ["/tmp/file\n", "server.log\n", "./server.txt\r\n", "../capture.json\t\n", "file:///tmp/file\n"],
)
def test_e0_rejects_whitespace_padded_capture_references_before_dispatch(
    tmp_path: Path, capture_reference: str
) -> None:
    """Catches trailing whitespace disguising a path as raw command output."""
    backend = E0FakeBackend(None)
    config = _config(tmp_path, backend=backend, backend_kind=BackendKind.MLX)
    assert config.environment is not None
    raw_captures = dict(config.environment.raw_captures)
    raw_captures["mlx_version"] = capture_reference

    report = run_e0(replace(config, environment=replace(config.environment, raw_captures=raw_captures)))

    assert report.status == "FAILED"
    assert "environment capture evidence is invalid" in report.reasons
    assert backend.specs == []


def test_e0_persists_each_attempt_with_fixed_smoke_parameters(tmp_path: Path) -> None:
    """Catches a smoke run that drops burst attempts or changes its fixed workload."""
    backend = E0FakeBackend(None)
    report = run_e0(
        _config(tmp_path, backend=backend, backend_kind=BackendKind.MLX, request_count=4)
    )

    assert report.status == "PILOT_ONLY"
    assert report.attempted_requests == 4
    assert len({spec.request_id for spec in backend.specs}) == 4
    assert all(spec.output_tokens_max == 16 for spec in backend.specs)
    assert all(spec.temperature == 0.0 for spec in backend.specs)
    assert all(spec.deadline_ms == 1_000.0 for spec in backend.specs)
    assert all(spec.prompt == "Reply with the number one." for spec in backend.specs)

    assert report.run_dir is not None
    requests = pq.read_table(report.run_dir / "requests.parquet")
    run = pq.read_table(report.run_dir / "run.parquet").to_pylist()[0]
    manifest = json.loads((report.run_dir / "manifest.json").read_text())
    assert requests.num_rows == 4
    assert run["started_at"] < run["measurement_window_start_at"]
    assert run["measurement_window_end_at"] <= run["finished_at"]
    assert manifest["parquet_files"]["requests.parquet"]["row_count"] == 4
    assert "Reply with the number one." not in (report.run_dir / "manifest.json").read_text()


def test_e0_retains_a_failed_burst_attempt_in_the_final_bundle(tmp_path: Path) -> None:
    """Catches filtering failed attempts before the immutable E0 bundle is written."""
    run_id = "e0-failure-retention"
    backend = E0FakeBackend(None, failed_request_ids={f"{run_id}-burst-1"})
    report = run_e0(
        _config(
            tmp_path,
            backend=backend,
            backend_kind=BackendKind.MLX,
            request_count=4,
            run_id=run_id,
        )
    )

    assert report.run_dir is not None
    assert pq.read_table(report.run_dir / "requests.parquet").column("request_status").to_pylist() == [
        "COMPLETED",
        "COMPLETED",
        "REJECTED",
        "COMPLETED",
    ]


def test_e0_does_not_qualify_when_no_request_provides_token_usage(tmp_path: Path) -> None:
    """Catches a pilot qualification with no completed sanity observation."""
    run_id = "e0-no-usage"
    report = run_e0(
        _config(
            tmp_path,
            backend=E0FakeBackend(
                None,
                failed_request_ids={
                    f"{run_id}-sanity",
                    f"{run_id}-burst-0",
                    f"{run_id}-burst-1",
                    f"{run_id}-burst-2",
                },
            ),
            backend_kind=BackendKind.MLX,
            run_id=run_id,
        )
    )

    assert report.status == "FAILED"
    assert "token usage" in report.reasons


def test_e0_rejects_a_model_missing_from_the_live_models_probe(tmp_path: Path) -> None:
    """Catches beginning a run for a model that the server did not advertise."""
    report = run_e0(
        _config(
            tmp_path,
            backend=E0FakeBackend(None),
            backend_kind=BackendKind.MLX,
            models_probe=lambda: ("different-model",),
        )
    )

    assert report.status == "FAILED"
    assert report.run_dir is None
    assert "model identifier is not available from /models" in report.reasons


def test_vllm_e0_requires_explicit_parser_version_compatibility_evidence(tmp_path: Path) -> None:
    """Catches treating field-shaped metrics as proof of parser-version compatibility."""
    report = run_e0(
        _config(
            tmp_path,
            backend=E0FakeBackend(valid_vllm_metrics()),
            backend_kind=BackendKind.VLLM,
            vllm_version_compatibility_verified=False,
        )
    )

    assert report.status == "FAILED"
    assert "qualified server timing" in report.reasons
    assert report.capability is not None
    assert report.capability.version_compatibility_verified is False


def test_vllm_e0_rejects_failed_sanity_probe_with_residual_metrics(tmp_path: Path) -> None:
    """Catches qualifying metrics that came from a failed probe response."""

    class FailedSanityProbeBackend(E0FakeBackend):
        async def generate(self, spec):
            result = await super().generate(spec)
            if spec.request_id.endswith("-sanity"):
                return replace(
                    result,
                    request_status=RequestStatus.FAILED,
                    censored=True,
                    error_type="ProtocolError",
                )
            return result

    report = run_e0(
        _config(
            tmp_path,
            backend=FailedSanityProbeBackend(valid_vllm_metrics()),
            backend_kind=BackendKind.VLLM,
        )
    )

    assert report.status == "FAILED"
    assert "qualified server timing" in report.reasons
    assert report.capability is not None
    assert report.capability.usage_bearing_final_chunk_observed is False


def test_e0_rejects_whitespace_only_run_id_before_path_use(tmp_path: Path) -> None:
    """Catches creating a bundle whose run ID is only whitespace."""
    report = run_e0(
        _config(
            tmp_path,
            backend=E0FakeBackend(None),
            backend_kind=BackendKind.MLX,
            run_id="   ",
        )
    )

    assert report.status == "FAILED"
    assert report.run_dir is None
    assert "run ID must be a unique filename" in report.reasons


def test_e0_attests_the_protocol_snapshot_loaded_before_the_path_changes(
    tmp_path: Path, monkeypatch
) -> None:
    """Catches hashing a protocol path after its validated bytes have changed."""
    protocol_path = tmp_path / "protocol-v1.toml"
    source_protocol = Path(__file__).parents[1] / "configs" / "protocol-v1.toml"
    protocol_path.write_bytes(source_protocol.read_bytes())
    original_digest = __import__("hashlib").sha256(protocol_path.read_bytes()).hexdigest()
    original_loader = load_protocol_snapshot

    def load_then_mutate(path: Path):
        snapshot = original_loader(path)
        path.write_text('schema_version = "changed"\n', encoding="utf-8")
        return snapshot

    monkeypatch.setattr("paper1.e0.load_protocol_snapshot", load_then_mutate)
    config = _config(tmp_path, backend=E0FakeBackend(None), backend_kind=BackendKind.MLX)
    config = replace(config, protocol_path=protocol_path)

    report = run_e0(config)

    assert report.status == "PILOT_ONLY"
    assert report.run_dir is not None
    workload = json.loads(pq.read_table(report.run_dir / "run.parquet").to_pylist()[0]["workload_config_json"])
    assert workload["protocol_digest"] == original_digest


def _config(
    tmp_path: Path,
    *,
    backend: E0FakeBackend,
    backend_kind: BackendKind,
    request_count: int = 4,
    run_id: str = "e0-test-run",
    models_probe=lambda: ("unit-test-model",),
    vllm_version_compatibility_verified: bool = True,
) -> E0Config:
    is_vllm = backend_kind is BackendKind.VLLM
    return E0Config(
        backend=backend,
        backend_kind=backend_kind,
        model="unit-test-model",
        protocol_path=Path(__file__).parents[1] / "configs" / "protocol-v1.toml",
        output_root=tmp_path,
        seed=11,
        request_count=request_count,
        models_probe=models_probe,
        run_id=run_id,
        vllm_version="0.25.0",
        vllm_command_line_flags=("--enable-per-request-metrics",),
        vllm_version_compatibility_verified=vllm_version_compatibility_verified,
        environment=EnvironmentEvidence(
            model_revision="unit-test-revision",
            hardware_json=(
                '{"gpu_name":"test-gpu","gpu_uuid":"GPU-test"}'
                if is_vllm
                else '{"platform":"macOS","chip":"Apple M3"}'
            ),
            os_version="test-os",
            driver_version="570.00" if is_vllm else None,
            cuda_version="12.8" if is_vllm else None,
            power_thermal_settings_json=(
                '{"power_limit_w":"300","thermal_state":"nominal"}'
                if is_vllm
                else '{"power_mode":"default","thermal_state":"nominal"}'
            ),
            engine_version="0.25.0" if is_vllm else "mlx-lm-0.1.0",
            serving_config_json=(
                '{"max_num_seqs":"32","scheduler_policy":"fcfs"}'
                if is_vllm
                else '{"context_length":"8192","generation_mode":"natural_eos"}'
            ),
            raw_captures=(
                {
                    "linux_release": "NAME=Test Linux\n",
                    "nvidia_smi": "GPU test-gpu\n",
                    "cuda_version": "CUDA Version 12.8\n",
                    "vllm_version": "vLLM 0.25.0\n",
                }
                if is_vllm
                else {
                    "macos_version": "ProductVersion: 15.0\n",
                    "system_info": "Chip: Apple M3\n",
                    "mlx_version": "mlx-lm 0.1.0\n",
                }
            ),
        ),
    )
