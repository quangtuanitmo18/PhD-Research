"""Offline publication and revalidation tests for auxiliary engine evidence."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from paper1.engine_event_smoke import SmokeCollection, read_staging_record, serialize_collection
from paper1.records import MetricQualification, RequestStatus
from tests.engine_event_fixtures import complete_fixture
from tests.factories import make_request, make_run


def _json(path: Path, value: object) -> Path:
    path.write_text(json.dumps(value, sort_keys=True), encoding="utf-8")
    return path


def _event_dict(event) -> dict[str, object]:
    return {
        "instrumentation_version": event.instrumentation_version,
        "event_semantics_version": event.event_semantics_version,
        "event_schema_version": event.event_schema_version,
        "run_id": event.run_id,
        "server_instance_id": event.server_instance_id,
        "producer_id": event.producer_id,
        "producer_seq": event.producer_seq,
        "timestamp_ns": event.timestamp_ns,
        "kind": event.kind,
        "attempt_id": event.attempt_id,
        "server_request_id": event.server_request_id,
        "epoch": event.epoch,
        "engine_uid": event.engine_uid,
        "engine_step_id": event.engine_step_id,
        "admission_decision_id": event.admission_decision_id,
        "payload": dict(event.payload),
    }


def _inputs(tmp_path: Path):
    fixture = complete_fixture()
    server = tmp_path / "server-staging"
    server.mkdir()
    (server / "events.jsonl").write_text(
        "".join(json.dumps(_event_dict(event), sort_keys=True) + "\n" for event in fixture["events"]),
        encoding="utf-8",
    )
    _json(server / "joins.json", fixture["joins"])
    _json(server / "recorder-health.json", fixture["execution"]["recorder_health"])
    _json(server / "instrumentation-manifest.json", fixture["manifest"])
    _json(server / "execution-summary.json", fixture["execution"])

    attempts = []
    rows = []
    response_ids = {}
    for index, source in enumerate(fixture["client_rows"]):
        request_id = source["request_id"]
        phase = source["phase"]
        attempts.append({
            "request_id": request_id,
            "phase": phase,
            "expected_input_tokens": 64 if index % 2 == 0 else 256,
            "output_tokens_max": 32,
            "prompt_sha256": hashlib.sha256(request_id.encode()).hexdigest(),
        })
        response_ids[request_id] = source["server_request_id"]
        rows.append(make_request(
            run_id="run-synthetic",
            request_id=request_id,
            workload_cell_id=f"mei-{index}",
            input_tokens=64 if index % 2 == 0 else 256,
            expected_input_tokens=64 if index % 2 == 0 else 256,
            output_tokens_max=32,
            output_tokens_actual=source["completion_tokens"],
            request_status=RequestStatus.COMPLETED,
            metric_qualification=MetricQualification.CLIENT_ONLY,
            metric_source="client.only",
            admitted_concurrency=None,
            admitted_queue_length=None,
            server_queue_ms=None,
            server_service_ms=None,
            server_total_ms=None,
            server_deadline_met=None,
            server_ttft_after_schedule_ms=None,
            server_decode_ms=None,
            server_tpot_ms=None,
        ))
    collection = SmokeCollection(
        rows=tuple(rows), response_ids=response_ids,
        completed_order=tuple(response_ids), stop_reasons=(), undispatched_ids=(),
        started_at=datetime(2026, 9, 23, tzinfo=UTC),
        finished_at=datetime(2026, 9, 23, 0, 1, tzinfo=UTC),
    )
    preparation = _json(tmp_path / "preparation.json", {
        "source_provenance": fixture["manifest"]["source_provenance"],
        "environment": {"platform": "macOS", "chip": "M4 Pro"},
        "budget": {"wall_clock_seconds": 600},
    })
    workload = _json(tmp_path / "workload.json", {"attempts": attempts, "seed": 11})
    run = make_run(
        run_id="run-synthetic", backend_kind="MLX", model_revision=fixture["manifest"]["model_revision"],
        arrival_process="engine_event_debug_grouped_smoke", target_load=0.0,
        workload_config_json='{"scope":"ENGINE_EVENT_DEBUG"}',
    )
    return fixture, run, collection, server, preparation, workload


def _publish(tmp_path: Path):
    from paper1.engine_event_artifacts import finalize_event_bundle

    _fixture, run, collection, server, preparation, workload = _inputs(tmp_path)
    output = tmp_path / "raw"
    return finalize_event_bundle(
        run=run, collection=collection, server_staging=server,
        preparation_manifest=preparation, workload_manifest=workload, output_dir=output,
    )


def _replace_artifact_preserving_raw_checksums(run_dir: Path, name: str, value: object) -> None:
    path = run_dir / "evidence" / name
    path.write_text(json.dumps(value, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    checksum_path = run_dir / "SHA256SUMS"
    lines = []
    for line in checksum_path.read_text(encoding="utf-8").splitlines():
        digest, relative = line.split("  ", 1)
        if relative == f"evidence/{name}":
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {relative}")
    checksum_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _refresh_checksum(run_dir: Path, relative: str) -> None:
    path = run_dir / relative
    checksum_path = run_dir / "SHA256SUMS"
    lines = []
    for line in checksum_path.read_text(encoding="utf-8").splitlines():
        digest, candidate = line.split("  ", 1)
        if candidate == relative:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {candidate}")
    checksum_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_reports_cannot_target_raw_bundle(tmp_path: Path):
    from paper1.engine_event_artifacts import validate_event_bundle

    run_dir = tmp_path / "raw"
    run_dir.mkdir()
    with pytest.raises(ValueError, match="raw"):
        validate_event_bundle(run_dir, run_dir / "reports")


def test_publishes_all_28_client_only_rows_and_independent_report(tmp_path: Path):
    from paper1.engine_event_artifacts import validate_event_bundle

    run_dir = _publish(tmp_path)
    report = validate_event_bundle(run_dir, tmp_path / "reports")

    assert run_dir == tmp_path / "raw"
    assert len(report.metrics) == 28
    assert report.status == "ENGINE_EVENT_SMOKE_VERIFIED", report.reasons
    assert all(row["W_engine_ms"] is not None for row in report.metrics)
    assert (run_dir / "evidence/engine-events.jsonl").exists()
    assert (tmp_path / "reports/run-synthetic-engine-events.json").exists()
    assert (tmp_path / "reports/run-synthetic-engine-events.md").exists()


def test_revalidation_does_not_mutate_raw_and_binds_manifest_digest(tmp_path: Path):
    from paper1.engine_event_artifacts import validate_event_bundle

    run_dir = _publish(tmp_path)
    original = (run_dir / "SHA256SUMS").read_bytes()
    report = validate_event_bundle(run_dir, tmp_path / "reports")
    payload = json.loads((tmp_path / "reports/run-synthetic-engine-events.json").read_text())

    assert (run_dir / "SHA256SUMS").read_bytes() == original
    assert payload["source_manifest_sha256"] == hashlib.sha256(
        (run_dir / "manifest.json").read_bytes()
    ).hexdigest()
    assert payload["status"] == report.status


def test_missing_server_artifact_is_preserved_but_never_verified(tmp_path: Path):
    from paper1.engine_event_artifacts import finalize_event_bundle, validate_event_bundle

    _fixture, run, collection, server, preparation, workload = _inputs(tmp_path)
    (server / "events.jsonl").unlink()
    output = finalize_event_bundle(
        run=run, collection=collection, server_staging=server,
        preparation_manifest=preparation, workload_manifest=workload, output_dir=tmp_path / "raw",
    )
    report = validate_event_bundle(output, tmp_path / "reports")

    publication = json.loads((output / "evidence/publication-status.json").read_text())
    assert "events.jsonl" in publication["missing_server_artifacts"]
    assert report.status != "ENGINE_EVENT_SMOKE_VERIFIED"


def test_source_mismatch_or_orphan_join_or_token_mismatch_is_invalid(tmp_path: Path):
    from paper1.engine_event_artifacts import finalize_event_bundle, validate_event_bundle

    for name, mutate in (
        ("source", lambda fixture: fixture["manifest"]["source_provenance"].__setitem__("patch_sha256", "d" * 64)),
        ("orphan", lambda fixture: fixture["joins"].__setitem__(0, dict(fixture["joins"][0], harness_request_id="orphan"))),
        ("tokens", lambda fixture: fixture["client_rows"][0].__setitem__("completion_tokens", 99)),
    ):
        directory = tmp_path / name
        directory.mkdir()
        fixture, run, collection, server, preparation, workload = _inputs(directory)
        mutate(fixture)
        if name == "source":
            _json(server / "instrumentation-manifest.json", fixture["manifest"])
        elif name == "orphan":
            _json(server / "joins.json", fixture["joins"])
        else:
            row = collection.rows[0].model_copy(update={"output_tokens_actual": 99})
            collection = SmokeCollection(
                rows=(row, *collection.rows[1:]), response_ids=collection.response_ids,
                completed_order=collection.completed_order, stop_reasons=collection.stop_reasons,
                undispatched_ids=collection.undispatched_ids, started_at=collection.started_at,
                finished_at=collection.finished_at,
            )
        output = finalize_event_bundle(
            run=run, collection=collection, server_staging=server,
            preparation_manifest=preparation, workload_manifest=workload, output_dir=directory / "raw",
        )
        assert validate_event_bundle(output, directory / "reports").status == "INVALID_EVIDENCE"


def test_missing_response_id_and_client_staging_pending_are_never_accepted(tmp_path: Path):
    from paper1.engine_event_artifacts import finalize_event_bundle, validate_event_bundle

    _fixture, run, collection, server, preparation, workload = _inputs(tmp_path)
    response_ids = dict(collection.response_ids)
    response_ids.pop(collection.rows[0].request_id)
    collection = SmokeCollection(
        rows=collection.rows, response_ids=response_ids, completed_order=collection.completed_order,
        stop_reasons=collection.stop_reasons, undispatched_ids=collection.undispatched_ids,
        started_at=collection.started_at, finished_at=collection.finished_at,
    )
    client_staging = tmp_path / "client-staging"
    serialize_collection(collection, client_staging)
    assert read_staging_record(client_staging, "collection.json")["response_ids"] == response_ids
    (client_staging / ".collection.json.pending").touch()
    with pytest.raises(ValueError, match="pending"):
        read_staging_record(client_staging, "collection.json")
    output = finalize_event_bundle(
        run=run, collection=collection, server_staging=server,
        preparation_manifest=preparation, workload_manifest=workload, output_dir=tmp_path / "raw",
    )
    assert validate_event_bundle(output, tmp_path / "reports").status == "INVALID_EVIDENCE"


def test_embedded_client_staging_is_loaded_only_through_checked_reader(tmp_path: Path):
    from paper1.engine_event_artifacts import finalize_event_bundle

    _fixture, run, collection, server, preparation, workload = _inputs(tmp_path)
    client_staging = server / "client-staging"
    serialize_collection(collection, client_staging)
    (client_staging / ".collection.json.pending").touch()
    with pytest.raises(ValueError, match="pending"):
        finalize_event_bundle(
            run=run, collection=collection, server_staging=server,
            preparation_manifest=preparation, workload_manifest=workload, output_dir=tmp_path / "raw",
        )


def test_rejects_existing_raw_target_and_report_root_symlink_escape(tmp_path: Path):
    from paper1.engine_event_artifacts import validate_event_bundle

    run_dir = _publish(tmp_path)
    with pytest.raises(FileExistsError):
        _publish(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    link = tmp_path / "reports"
    link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        validate_event_bundle(run_dir, link)


def test_rejects_report_root_below_a_symlinked_ancestor(tmp_path: Path):
    from paper1.engine_event_artifacts import validate_event_bundle

    run_dir = _publish(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    link = tmp_path / "reports-link"
    link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        validate_event_bundle(run_dir, link / "nested" / "reports")


@pytest.mark.parametrize(
    ("name", "value"),
    (("publication-status.json", []), ("workload.json", [])),
)
def test_malformed_top_level_artifact_shape_is_invalid_not_a_crash(
    tmp_path: Path, name: str, value: object
):
    from paper1.engine_event_artifacts import validate_event_bundle

    run_dir = _publish(tmp_path)
    _replace_artifact_preserving_raw_checksums(run_dir, name, value)
    report = validate_event_bundle(run_dir, tmp_path / "reports")

    assert report.status == "INVALID_EVIDENCE"
    assert "INVALID_ARTIFACT_SHAPE" in report.reasons


def test_tampered_frozen_input_digest_is_invalid(tmp_path: Path):
    from paper1.engine_event_artifacts import validate_event_bundle

    run_dir = _publish(tmp_path)
    workload = json.loads((run_dir / "evidence/workload.json").read_text())
    workload["seed"] = 999
    _replace_artifact_preserving_raw_checksums(run_dir, "workload.json", workload)
    report = validate_event_bundle(run_dir, tmp_path / "reports")

    assert report.status == "INVALID_EVIDENCE"
    assert "FROZEN_INPUT_DIGEST_MISMATCH" in report.reasons


def test_offline_validation_rechecks_mlx_backend_contract(tmp_path: Path):
    from paper1.engine_event_artifacts import validate_event_bundle

    run_dir = _publish(tmp_path)
    run_table = pq.read_table(run_dir / "run.parquet").to_pylist()
    mutated = run_table[0]
    mutated["backend_kind"] = "VLLM"
    pq.write_table(pa.Table.from_pylist(run_table, schema=pq.read_schema(run_dir / "run.parquet")), run_dir / "run.parquet")
    _refresh_checksum(run_dir, "run.parquet")
    report = validate_event_bundle(run_dir, tmp_path / "reports")

    assert report.status == "INVALID_EVIDENCE"
    assert "INVALID_ENGINE_CONTRACT" in report.reasons


def test_offline_validation_rechecks_engine_debug_scope(tmp_path: Path):
    from paper1.engine_event_artifacts import validate_event_bundle

    run_dir = _publish(tmp_path)
    run_table = pq.read_table(run_dir / "run.parquet").to_pylist()
    run_table[0]["workload_config_json"] = '{"scope":"QUALIFIED_MAIN"}'
    pq.write_table(pa.Table.from_pylist(run_table, schema=pq.read_schema(run_dir / "run.parquet")), run_dir / "run.parquet")
    _refresh_checksum(run_dir, "run.parquet")
    report = validate_event_bundle(run_dir, tmp_path / "reports")

    assert report.status == "INVALID_EVIDENCE"
    assert "INVALID_ENGINE_CONTRACT" in report.reasons


def test_offline_validation_rechecks_client_only_null_server_fields(tmp_path: Path):
    from paper1.engine_event_artifacts import validate_event_bundle

    run_dir = _publish(tmp_path)
    request_table = pq.read_table(run_dir / "requests.parquet").to_pylist()
    request_table[0]["metric_qualification"] = "QUALIFIED_SERVER"
    request_table[0]["server_queue_ms"] = 1.0
    pq.write_table(pa.Table.from_pylist(request_table, schema=pq.read_schema(run_dir / "requests.parquet")), run_dir / "requests.parquet")
    _refresh_checksum(run_dir, "requests.parquet")
    report = validate_event_bundle(run_dir, tmp_path / "reports")

    assert report.status == "INVALID_EVIDENCE"
    assert "INVALID_ENGINE_CONTRACT" in report.reasons
