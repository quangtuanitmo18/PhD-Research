"""Behavioral tests for the immutable-bundle readiness gate."""

from __future__ import annotations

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
    run = make_run(
        workload_config_json=json.dumps(
            {
                "phase": "E0",
                "request_count": 1,
                "protocol_digest": sha256_file(protocol_path),
            },
            sort_keys=True,
        ),
        serving_config_json=json.dumps(
            {"backend": "VLLM", "vllm_capability": asdict(capability)}, sort_keys=True
        ),
    )
    bundle = tmp_path / "raw" / run.run_id
    write_run_bundle(bundle, run, [make_request()], [make_iteration()])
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


def test_readiness_marks_an_validated_mlx_bundle_pilot_only(
    valid_bundle: Path, report_root: Path
) -> None:
    """Catches accidentally promoting an MLX pilot to a main-backend qualification."""
    _rewrite_as_mlx_bundle(valid_bundle)
    report = validate_readiness(valid_bundle, backend="mlx", report_root=report_root)

    assert report.ready is False
    assert report.status == "PILOT_ONLY"
    assert "MLX is pilot-only and not main-ready" in report.reasons


def _rewrite_parquet_metadata(path: Path, metadata: dict[bytes, bytes]) -> None:
    table = pq.read_table(path)
    pq.write_table(table.replace_schema_metadata(metadata), path)


def _rewrite_run_json(bundle: Path, workload_config: dict[str, object]) -> None:
    path = bundle / "run.parquet"
    table = pq.read_table(path)
    columns = {name: table.column(name).to_pylist() for name in table.column_names}
    columns["workload_config_json"][0] = json.dumps(workload_config, sort_keys=True)
    pq.write_table(pa.table(columns, schema=table.schema), path)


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
    columns["serving_config_json"][0] = json.dumps({"backend": "MLX"}, sort_keys=True)
    pq.write_table(pa.table(columns, schema=table.schema), path)
    _rewrite_checksums(bundle)


def _rewrite_checksums(bundle: Path) -> None:
    lines = [
        f"{sha256_file(path)}  {path.relative_to(bundle).as_posix()}"
        for path in sorted(bundle.rglob("*"))
        if path.is_file() and path.name not in {"SHA256SUMS", "manifest.json"}
    ]
    (bundle / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
