"""Behavioral tests for the immutable-bundle readiness gate."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from paper1.artifacts import sha256_file
from paper1.readiness import validate_readiness
from paper1.storage import write_run_bundle
from paper1.telemetry import VllmCapabilityRecord
from tests.factories import make_iteration, make_request, make_run


@pytest.fixture
def valid_bundle(tmp_path: Path) -> Path:
    """Create one qualified E0 vLLM bundle without contacting a live server."""
    protocol_path = Path(__file__).parents[1] / "configs" / "protocol-v1.toml"
    capability = VllmCapabilityRecord(
        vllm_version="0.25.0",
        command_line_flags=("--enable-per-request-metrics",),
        endpoint_type="openai.chat.completions",
        streaming_usage_enabled=True,
        usage_bearing_final_chunk_observed=True,
        required_timing_fields_observed=True,
        single_sequence=True,
        version_compatibility_verified=True,
    )
    raw_captures = {
        "linux_release": "NAME=Test Linux\n",
        "nvidia_smi": "GPU test-gpu\n",
        "cuda_version": "CUDA Version 12.8\n",
        "vllm_version": "vLLM 0.25.0\n",
    }
    run = make_run(
        engine_version="0.25.0",
        hardware_json='{"gpu_name":"test-gpu","gpu_uuid":"GPU-test"}',
        power_thermal_settings_json='{"power_limit_w":"300","thermal_state":"nominal"}',
        workload_config_json=json.dumps(
            {
                "phase": "E0",
                "request_count": 1,
                "protocol_digest": sha256_file(protocol_path),
            },
            sort_keys=True,
        ),
        serving_config_json=json.dumps(
            {
                "backend": "VLLM",
                "settings": {"max_num_seqs": "32", "scheduler_policy": "fcfs"},
                "vllm_capability": asdict(capability),
            },
            sort_keys=True,
        ),
        logs_json=json.dumps(raw_captures, sort_keys=True),
        checksums_json=json.dumps(
            {key: hashlib.sha256(value.encode("utf-8")).hexdigest() for key, value in raw_captures.items()},
            sort_keys=True,
        ),
    )
    bundle = tmp_path / "raw" / run.run_id
    write_run_bundle(
        bundle,
        run,
        [make_request(metric_source="vllm.per_request_metrics")],
        [make_iteration(admitted_request_ids=[], admitted_request_count=0)],
    )
    return bundle


@pytest.fixture
def report_root(tmp_path: Path) -> Path:
    return tmp_path / "reports"


@pytest.fixture
def mutate_bundle():
    """Mutate a finalized fixture, restoring checksums unless that is the defect."""

    def mutate(bundle: Path, mutation: str) -> None:
        if mutation == "missing_checksum":
            (bundle / "SHA256SUMS").write_text("", encoding="utf-8")
            return

        if mutation == "wrong_schema":
            _rewrite_parquet_metadata(bundle / "requests.parquet", {b"schema_version": b"9.9.9"})
        elif mutation == "schema_type":
            _rewrite_request_schema(bundle, lambda schema: schema.set(
                schema.get_field_index("deadline_ms"), pa.field("deadline_ms", pa.int64(), nullable=False)
            ))
        elif mutation == "schema_extra":
            table = pq.read_table(bundle / "requests.parquet")
            table = table.append_column("schema_extra", pa.array(["unexpected"]))
            pq.write_table(table, bundle / "requests.parquet")
        elif mutation == "schema_missing":
            table = pq.read_table(bundle / "requests.parquet").drop(["deadline_ms"])
            pq.write_table(table, bundle / "requests.parquet")
        elif mutation == "schema_reordered":
            table = pq.read_table(bundle / "requests.parquet")
            names = list(reversed(table.column_names))
            pq.write_table(table.select(names), bundle / "requests.parquet")
        elif mutation == "schema_nullable":
            _rewrite_request_schema(bundle, lambda schema: schema.set(
                schema.get_field_index("deadline_ms"), pa.field("deadline_ms", pa.float64())
            ))
        elif mutation == "duplicate_request":
            table = pq.read_table(bundle / "requests.parquet")
            duplicated = pa.concat_tables([table, table])
            pq.write_table(duplicated, bundle / "requests.parquet")
            _update_manifest_count(bundle, "requests.parquet", 2)
        elif mutation == "missing_request":
            _rewrite_run_json(bundle, {"request_count": 2})
        elif mutation == "bad_timing":
            table = pq.read_table(bundle / "requests.parquet")
            columns = {name: table.column(name).to_pylist() for name in table.column_names}
            columns["server_total_ms"][0] = 99.0
            pq.write_table(pa.table(columns, schema=table.schema), bundle / "requests.parquet")
        elif mutation == "client_only_vllm":
            table = pq.read_table(bundle / "requests.parquet")
            columns = {name: table.column(name).to_pylist() for name in table.column_names}
            columns["metric_qualification"][0] = "CLIENT_ONLY"
            pq.write_table(pa.table(columns, schema=table.schema), bundle / "requests.parquet")
        else:  # pragma: no cover - callers above enumerate the mutation vocabulary
            raise ValueError(mutation)
        _rewrite_checksums(bundle)

    return mutate


@pytest.mark.parametrize(
    ("mutation", "expected_reason"),
    [
        ("missing_checksum", "checksum verification failed"),
        ("wrong_schema", "schema version mismatch"),
        ("schema_type", "schema version mismatch"),
        ("schema_extra", "schema version mismatch"),
        ("schema_missing", "schema version mismatch"),
        ("schema_reordered", "schema version mismatch"),
        ("schema_nullable", "schema version mismatch"),
        ("duplicate_request", "duplicate request_id"),
        ("missing_request", "attempted/completed accounting mismatch"),
        ("bad_timing", "server timing invariant failed"),
        ("client_only_vllm", "vLLM server timing is not qualified"),
    ],
)
def test_readiness_rejects_invalid_bundle(
    valid_bundle: Path, report_root: Path, mutate_bundle, mutation: str, expected_reason: str
) -> None:
    """Catches each evidence defect without checksum failure masking it."""
    mutate_bundle(valid_bundle, mutation)

    report = validate_readiness(valid_bundle, backend="vllm", report_root=report_root)

    assert report.ready is False
    assert expected_reason in report.reasons


def test_readiness_qualifies_a_complete_vllm_e0_bundle(
    valid_bundle: Path, report_root: Path
) -> None:
    """Catches rejecting a fully evidenced completed vLLM E0 bundle."""
    report = validate_readiness(valid_bundle, backend="vllm", report_root=report_root)

    assert report.ready is True
    assert report.status == "QUALIFIED_MAIN"
    assert json.loads(report.path.read_text(encoding="utf-8"))["ready"] is True
    assert not (valid_bundle / "readiness.json").exists()


@pytest.mark.parametrize(
    ("logs_json", "checksums_json", "expected_reason"),
    [
        (
            json.dumps({"server": "environment/server.log"}),
            json.dumps({"server": "reference"}),
            "environment capture evidence is invalid",
        ),
        (
            json.dumps(
                {
                    "linux_release": "NAME=Test Linux\n",
                    "nvidia_smi": "GPU test-gpu\n",
                    "cuda_version": "CUDA Version 12.8\n",
                    "vllm_version": "vLLM 0.25.0\n",
                },
                sort_keys=True,
            ),
            json.dumps(
                {
                    "linux_release": "reference",
                    "nvidia_smi": "reference",
                    "cuda_version": "reference",
                    "vllm_version": "reference",
                },
                sort_keys=True,
            ),
            "environment capture checksum mismatch",
        ),
        (
            json.dumps(
                {
                    "linux_release": "NAME=Test Linux\n",
                    "nvidia_smi": "GPU test-gpu\n",
                    "cuda_version": "CUDA Version 12.8\n",
                    "vllm_version": "vLLM 0.25.0",
                },
                sort_keys=True,
            ),
            json.dumps(
                {
                    key: hashlib.sha256(value.encode("utf-8")).hexdigest()
                    for key, value in {
                        "linux_release": "NAME=Test Linux\n",
                        "nvidia_smi": "GPU test-gpu\n",
                        "cuda_version": "CUDA Version 12.8\n",
                        "vllm_version": "vLLM 0.25.0",
                    }.items()
                },
                sort_keys=True,
            ),
            "environment capture evidence is invalid",
        ),
    ],
)
def test_readiness_rejects_forged_environment_capture_evidence(
    valid_bundle: Path,
    report_root: Path,
    logs_json: str,
    checksums_json: str,
    expected_reason: str,
) -> None:
    """Catches accepting external references or caller-supplied capture digests."""
    _rewrite_run_fields(valid_bundle, logs_json=logs_json, checksums_json=checksums_json)

    report = validate_readiness(valid_bundle, backend="vllm", report_root=report_root)

    assert report.ready is False
    assert expected_reason in report.reasons


def test_readiness_rejects_duplicate_environment_object_keys(
    valid_bundle: Path, report_root: Path
) -> None:
    """Catches accepting a manually forged bundle whose JSON hides duplicate keys."""
    _rewrite_run_fields(
        valid_bundle,
        hardware_json='{"gpu_name":"test-gpu","gpu_name":"forged-gpu","gpu_uuid":"GPU-test"}',
    )

    report = validate_readiness(valid_bundle, backend="vllm", report_root=report_root)

    assert report.ready is False
    assert "required environment/config fields are invalid" in report.reasons


@pytest.mark.parametrize(
    "capture_reference",
    ["/tmp/file\n", "server.log\n", "./server.txt\r\n", "../capture.json\t\n", "file:///tmp/file\n"],
)
def test_readiness_rejects_whitespace_padded_capture_references(
    valid_bundle: Path, report_root: Path, capture_reference: str
) -> None:
    """Catches a forged bundle bypassing capture-path checks with whitespace."""
    table = pq.read_table(valid_bundle / "run.parquet")
    run = table.to_pylist()[0]
    captures = json.loads(run["logs_json"])
    captures["vllm_version"] = capture_reference
    _rewrite_run_fields(
        valid_bundle,
        logs_json=json.dumps(captures, sort_keys=True),
        checksums_json=json.dumps(
            {key: hashlib.sha256(value.encode("utf-8")).hexdigest() for key, value in captures.items()},
            sort_keys=True,
        ),
    )

    report = validate_readiness(valid_bundle, backend="vllm", report_root=report_root)

    assert report.ready is False
    assert "environment capture evidence is invalid" in report.reasons


def test_readiness_marks_an_validated_mlx_bundle_pilot_only(
    valid_bundle: Path, report_root: Path
) -> None:
    """Catches accidentally promoting an MLX pilot to a main-backend qualification."""
    _rewrite_as_mlx_bundle(valid_bundle)
    report = validate_readiness(valid_bundle, backend="mlx", report_root=report_root)

    assert report.ready is False
    assert report.status == "PILOT_ONLY"
    assert "MLX is pilot-only and not main-ready" in report.reasons


def test_readiness_rejects_a_report_root_inside_the_finalized_bundle(
    valid_bundle: Path, report_root: Path
) -> None:
    """Catches the validator adding a report file to immutable raw evidence."""
    before = {
        path.relative_to(valid_bundle).as_posix(): sha256_file(path)
        for path in valid_bundle.rglob("*")
        if path.is_file()
    }

    with pytest.raises(ValueError, match="outside"):
        validate_readiness(valid_bundle, backend="vllm", report_root=valid_bundle / "reports")

    after = {
        path.relative_to(valid_bundle).as_posix(): sha256_file(path)
        for path in valid_bundle.rglob("*")
        if path.is_file()
    }
    assert after == before
    assert not report_root.exists()


def test_readiness_rejects_a_symlinked_report_root_inside_the_finalized_bundle(
    valid_bundle: Path, report_root: Path
) -> None:
    """Catches bypassing raw-bundle protection through a report-root symlink."""
    report_root.symlink_to(valid_bundle, target_is_directory=True)
    before = sorted(path.relative_to(valid_bundle).as_posix() for path in valid_bundle.rglob("*"))

    with pytest.raises(ValueError, match="outside"):
        validate_readiness(valid_bundle, backend="vllm", report_root=report_root)

    assert sorted(path.relative_to(valid_bundle).as_posix() for path in valid_bundle.rglob("*")) == before


@pytest.mark.parametrize(
    ("capability_change", "engine_version"),
    [
        ({"command_line_flags": ["--enable-per-request-metrics", "--other"]}, "0.25.0"),
        ({"vllm_version": "latest"}, "latest"),
        ({}, "0.24.0"),
    ],
)
def test_readiness_rejects_non_exact_vllm_capability_evidence(
    valid_bundle: Path,
    report_root: Path,
    capability_change: dict[str, object],
    engine_version: str,
) -> None:
    """Catches accepting capability data that merely resembles the qualification record."""
    _rewrite_run_fields(valid_bundle, engine_version=engine_version)
    _rewrite_vllm_capability(valid_bundle, capability_change)

    report = validate_readiness(valid_bundle, backend="vllm", report_root=report_root)

    assert report.ready is False
    assert "vLLM capability evidence is not exact" in report.reasons


def test_readiness_rejects_arbitrary_metric_source_for_completed_vllm_request(
    valid_bundle: Path, report_root: Path
) -> None:
    """Catches treating an arbitrary metric-source label as parser-produced telemetry."""
    _rewrite_request_fields(valid_bundle, metric_source="other.metrics")

    report = validate_readiness(valid_bundle, backend="vllm", report_root=report_root)

    assert report.ready is False
    assert "vLLM server timing is not qualified" in report.reasons


@pytest.mark.parametrize(
    ("field", "value", "expected_reason"),
    [
        ("model_revision", "latest", "model revision is not immutable"),
        ("model_revision", "example-model", "model revision is not immutable"),
        ("driver_version", None, "vLLM environment evidence is invalid"),
        ("hardware_json", "{}", "required environment/config fields are invalid"),
    ],
)
def test_readiness_rejects_incomplete_vllm_environment_evidence(
    valid_bundle: Path, report_root: Path, field: str, value: object, expected_reason: str
) -> None:
    """Catches qualification without immutable platform and configuration evidence."""
    _rewrite_run_fields(valid_bundle, **{field: value})

    report = validate_readiness(valid_bundle, backend="vllm", report_root=report_root)

    assert report.ready is False
    assert expected_reason in report.reasons


def test_readiness_requires_completed_request_client_receive_and_total_timing(
    valid_bundle: Path, report_root: Path
) -> None:
    """Catches a completed request with no client-side completion observation."""
    _rewrite_request_fields(valid_bundle, client_received_ns=None, client_total_ms=None)

    report = validate_readiness(valid_bundle, backend="vllm", report_root=report_root)

    assert report.ready is False
    assert "completed client timing is invalid" in report.reasons


def test_readiness_rejects_inconsistent_deadline_completion_indicators(
    valid_bundle: Path, report_root: Path
) -> None:
    """Catches deadline labels that disagree with their recorded durations."""
    _rewrite_request_fields(valid_bundle, client_deadline_met=False)

    report = validate_readiness(valid_bundle, backend="vllm", report_root=report_root)

    assert report.ready is False
    assert "deadline completion indicator invariant failed" in report.reasons


def test_readiness_rejects_an_mlx_pilot_without_a_successful_token_bearing_completion(
    valid_bundle: Path, report_root: Path
) -> None:
    """Catches a pilot-only result despite every MLX request failing."""
    _rewrite_as_mlx_bundle(valid_bundle)
    _rewrite_request_fields(
        valid_bundle,
        request_status="FAILED",
        censored=True,
        input_tokens=None,
        output_tokens_actual=None,
    )

    report = validate_readiness(valid_bundle, backend="mlx", report_root=report_root)

    assert report.ready is False
    assert report.status == "FAILED"
    assert "MLX requires successful token-bearing completion" in report.reasons


def test_readiness_rejects_an_mlx_bundle_with_a_placeholder_engine_version(
    valid_bundle: Path, report_root: Path
) -> None:
    """Catches accepting a standalone MLX pilot without concrete engine evidence."""
    _rewrite_as_mlx_bundle(valid_bundle)
    _rewrite_run_fields(valid_bundle, engine_version="unknown")

    report = validate_readiness(valid_bundle, backend="mlx", report_root=report_root)

    assert report.ready is False
    assert report.status == "FAILED"
    assert "engine version is not immutable" in report.reasons


def test_readiness_rejects_overlapping_iteration_request_states(
    valid_bundle: Path, report_root: Path
) -> None:
    """Catches ambiguous scheduler state that places a request in two state lists."""
    _rewrite_iteration_fields(valid_bundle, waiting_request_ids=["req-001"], waiting_request_count=1)

    report = validate_readiness(valid_bundle, backend="vllm", report_root=report_root)

    assert report.ready is False
    assert "iteration request states overlap" in report.reasons


def _rewrite_parquet_metadata(path: Path, metadata: dict[bytes, bytes]) -> None:
    table = pq.read_table(path)
    pq.write_table(table.replace_schema_metadata(metadata), path)


def _rewrite_run_json(bundle: Path, workload_config: dict[str, object]) -> None:
    path = bundle / "run.parquet"
    table = pq.read_table(path)
    columns = {name: table.column(name).to_pylist() for name in table.column_names}
    columns["workload_config_json"][0] = json.dumps(workload_config, sort_keys=True)
    pq.write_table(pa.table(columns, schema=table.schema), path)


def _rewrite_request_schema(bundle: Path, mutate) -> None:
    path = bundle / "requests.parquet"
    table = pq.read_table(path)
    schema = mutate(table.schema)
    pq.write_table(pa.Table.from_arrays(table.columns, schema=schema), path)


def _rewrite_run_fields(bundle: Path, **updates: object) -> None:
    path = bundle / "run.parquet"
    table = pq.read_table(path)
    columns = {name: table.column(name).to_pylist() for name in table.column_names}
    for field, value in updates.items():
        columns[field][0] = value
    pq.write_table(pa.table(columns, schema=table.schema), path)
    _rewrite_checksums(bundle)


def _rewrite_request_fields(bundle: Path, **updates: object) -> None:
    path = bundle / "requests.parquet"
    table = pq.read_table(path)
    columns = {name: table.column(name).to_pylist() for name in table.column_names}
    for field, value in updates.items():
        columns[field][0] = value
    pq.write_table(pa.table(columns, schema=table.schema), path)
    _rewrite_checksums(bundle)


def _rewrite_iteration_fields(bundle: Path, **updates: object) -> None:
    path = bundle / "iterations.parquet"
    table = pq.read_table(path)
    columns = {name: table.column(name).to_pylist() for name in table.column_names}
    for field, value in updates.items():
        columns[field][0] = value
    pq.write_table(pa.table(columns, schema=table.schema), path)
    _rewrite_checksums(bundle)


def _rewrite_vllm_capability(bundle: Path, updates: dict[str, object]) -> None:
    path = bundle / "run.parquet"
    table = pq.read_table(path)
    columns = {name: table.column(name).to_pylist() for name in table.column_names}
    serving_config = json.loads(columns["serving_config_json"][0])
    serving_config["vllm_capability"].update(updates)
    columns["serving_config_json"][0] = json.dumps(serving_config, sort_keys=True)
    pq.write_table(pa.table(columns, schema=table.schema), path)
    _rewrite_checksums(bundle)


def _update_manifest_count(bundle: Path, filename: str, count: int) -> None:
    path = bundle / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["parquet_files"][filename]["row_count"] = count
    path.write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")


def _rewrite_as_mlx_bundle(bundle: Path) -> None:
    path = bundle / "run.parquet"
    table = pq.read_table(path)
    columns = {name: table.column(name).to_pylist() for name in table.column_names}
    columns["backend_kind"][0] = "MLX"
    raw_captures = {
        "macos_version": "ProductVersion: 15.0\n",
        "system_info": "Chip: Apple M3\n",
        "mlx_version": "mlx-lm 0.1.0\n",
    }
    columns["hardware_json"][0] = '{"platform":"macOS","chip":"Apple M3"}'
    columns["driver_version"][0] = None
    columns["cuda_version"][0] = None
    columns["power_thermal_settings_json"][0] = '{"power_mode":"default","thermal_state":"nominal"}'
    columns["engine_version"][0] = "mlx-lm-0.1.0"
    columns["serving_config_json"][0] = json.dumps(
        {
            "backend": "MLX",
            "settings": {"context_length": "8192", "generation_mode": "natural_eos"},
        },
        sort_keys=True,
    )
    columns["logs_json"][0] = json.dumps(raw_captures, sort_keys=True)
    columns["checksums_json"][0] = json.dumps(
        {key: hashlib.sha256(value.encode("utf-8")).hexdigest() for key, value in raw_captures.items()},
        sort_keys=True,
    )
    pq.write_table(pa.table(columns, schema=table.schema), path)
    _rewrite_checksums(bundle)


def _rewrite_checksums(bundle: Path) -> None:
    lines = [
        f"{sha256_file(path)}  {path.relative_to(bundle).as_posix()}"
        for path in sorted(bundle.rglob("*"))
        if path.is_file() and path.name not in {"SHA256SUMS", "manifest.json"}
    ]
    (bundle / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
