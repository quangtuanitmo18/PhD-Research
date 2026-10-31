"""Immutable auxiliary publication and offline validation for MLX engine events.

This module intentionally keeps derived values outside the v1 Parquet schema.  It
does not launch an engine, infer missing endpoints from client clocks, or promote
an MLX engineering bundle to main-study evidence.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import ValidationError

from paper1.artifacts import sha256_file, write_json_atomic
from paper1.engine_event_runtime import EngineEvent
from paper1.engine_event_smoke import SmokeCollection, read_staging_record
from paper1.engine_event_validation import EngineValidationReport, validate_engine_events
from paper1.json_evidence import DuplicateJsonKeyError, strict_json_loads
from paper1.records import MetricQualification, RequestRecord, RequestStatus, RunRecord
from paper1.storage import write_run_bundle

_REQUIRED_SERVER = (
    "events.jsonl",
    "joins.json",
    "recorder-health.json",
    "instrumentation-manifest.json",
    "execution-summary.json",
)
_SAFE_REPORT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", re.ASCII)
_SERVER_FIELDS = (
    "admitted_concurrency",
    "admitted_queue_length",
    "server_queue_ms",
    "server_service_ms",
    "server_total_ms",
    "server_deadline_met",
    "server_ttft_after_schedule_ms",
    "server_decode_ms",
    "server_tpot_ms",
)


def finalize_event_bundle(
    *,
    run: RunRecord,
    collection: SmokeCollection,
    server_staging: Path,
    preparation_manifest: Path,
    workload_manifest: Path,
    output_dir: Path,
) -> Path:
    """Publish one new ENGINE_EVENT_DEBUG bundle after the launcher collected flush state.

    The interface deliberately receives a completed ``SmokeCollection`` rather
    than a client-staging directory.  A launcher recovering killed-client state
    must first use Task 5's ``read_staging_record`` boundary and construct that
    collection; this function never parses client staging JSON directly.
    """
    _validate_publication_inputs(run, collection)
    _verify_optional_client_staging(Path(server_staging), collection)
    preparation_bytes, preparation = _load_json_bytes(Path(preparation_manifest))
    workload_bytes, workload = _load_json_bytes(Path(workload_manifest))
    staged, missing = _load_server_staging(Path(server_staging))
    reasons = _prepublication_reasons(preparation, workload, staged, missing)
    status = {
        "scope": "ENGINE_EVENT_DEBUG",
        "preparation_manifest_sha256": hashlib.sha256(preparation_bytes).hexdigest(),
        "workload_manifest_sha256": hashlib.sha256(workload_bytes).hexdigest(),
        "harness_response_ids": dict(collection.response_ids),
        "missing_server_artifacts": list(missing),
        "prepublication_reasons": sorted(reasons),
        "server_flush_observed": "recorder-health.json" in staged,
    }
    artifacts: dict[str, bytes] = {
        "evidence/preparation-manifest.json": preparation_bytes,
        "evidence/workload.json": workload_bytes,
        "evidence/publication-status.json": _json_bytes(status),
    }
    mapping = {
        "events.jsonl": "evidence/engine-events.jsonl",
        "joins.json": "evidence/request-joins.json",
        "instrumentation-manifest.json": "evidence/instrumentation-manifest.json",
        "execution-summary.json": "evidence/execution-summary.json",
        "recorder-health.json": "evidence/recorder-health.json",
    }
    for name, target in mapping.items():
        if name in staged:
            artifacts[target] = staged[name]
    write_run_bundle(Path(output_dir), run, collection.rows, (), artifacts=artifacts)
    return Path(output_dir)


def validate_event_bundle(run_dir: Path, report_root: Path) -> EngineValidationReport:
    """Validate immutable auxiliary evidence and write derived reports outside raw data."""
    bundle, root = Path(run_dir), Path(report_root)
    _require_safe_report_root(bundle, root)
    reasons: set[str] = set()
    if not _verify_raw_bundle(bundle):
        reasons.add("RAW_CHECKSUM_FAILURE")
    run, rows = _load_raw_records(bundle, reasons)
    payloads = _load_published_artifacts(bundle, reasons)
    if run is None:
        report = EngineValidationReport("INVALID_EVIDENCE", tuple(sorted(reasons)), {}, ())
    else:
        report = _validate_payloads(run, rows, payloads, reasons)
    _write_report(root, run.run_id if run is not None else bundle.name, bundle, report)
    return report


def _validate_publication_inputs(run: RunRecord, collection: SmokeCollection) -> None:
    if not isinstance(run, RunRecord) or not isinstance(collection, SmokeCollection):
        raise TypeError("run and collection must use their declared contracts")
    if run.backend_kind.value != "MLX":
        raise ValueError("engine-event publication is restricted to MLX engineering evidence")
    if run.arrival_process != "engine_event_debug_grouped_smoke":
        raise ValueError("arrival_process must identify grouped engine-event smoke")
    try:
        scope = strict_json_loads(run.workload_config_json).get("scope")
    except (AttributeError, json.JSONDecodeError, DuplicateJsonKeyError):
        scope = None
    if scope != "ENGINE_EVENT_DEBUG":
        raise ValueError("workload scope must be ENGINE_EVENT_DEBUG")
    ids = [row.request_id for row in collection.rows]
    if len(ids) != len(set(ids)) or any(row.run_id != run.run_id for row in collection.rows):
        raise ValueError("collection rows must be unique and belong to the run")
    if set(collection.response_ids) - set(ids):
        raise ValueError("response IDs must belong to collected rows")
    for row in collection.rows:
        if row.metric_qualification is not MetricQualification.CLIENT_ONLY or any(
            getattr(row, field) is not None for field in _SERVER_FIELDS
        ):
            raise ValueError("engine-event publication must retain client-only Parquet rows")


def _load_server_staging(path: Path) -> tuple[dict[str, bytes], tuple[str, ...]]:
    if path.is_symlink() or not path.is_dir():
        raise ValueError("server staging must be a real directory")
    staged: dict[str, bytes] = {}
    missing: list[str] = []
    for name in _REQUIRED_SERVER:
        candidate = path / name
        if not candidate.exists():
            missing.append(name)
            continue
        if candidate.is_symlink() or not candidate.is_file():
            missing.append(name)
            continue
        staged[name] = candidate.read_bytes()
    return staged, tuple(missing)


def _verify_optional_client_staging(server_staging: Path, collection: SmokeCollection) -> None:
    """Bind an available recovered client snapshot through Task 5's checked reader.

    The public Task 6 interface still permits a launcher to pass the in-memory
    collection directly.  When it has retained ``client-staging/collection.json``
    below the server-staging root, the barrier-aware reader is mandatory and the
    saved snapshot must exactly describe that collection.
    """
    client_staging = server_staging / "client-staging"
    if not client_staging.exists():
        return
    published = read_staging_record(client_staging, "collection.json")
    expected = {
        "rows": [row.model_dump(mode="json") for row in collection.rows],
        "response_ids": collection.response_ids,
        "completed_order": collection.completed_order,
        "stop_reasons": collection.stop_reasons,
        "undispatched_ids": collection.undispatched_ids,
        "started_at": collection.started_at.isoformat(),
        "finished_at": collection.finished_at.isoformat(),
        "offered_concurrency_semantics": "client_outstanding_at_dispatch_not_engine_admission",
    }
    if published != expected:
        raise ValueError("client staging does not exactly match the collected evidence")


def _load_json_bytes(path: Path) -> tuple[bytes, dict[str, Any]]:
    if path.is_symlink() or not path.is_file():
        raise ValueError("frozen manifest must be a regular file")
    raw = path.read_bytes()
    try:
        decoded = strict_json_loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError, DuplicateJsonKeyError) as exc:
        raise ValueError("frozen manifest must be strict JSON") from exc
    if type(decoded) is not dict:
        raise ValueError("frozen manifest must be a JSON object")
    return raw, decoded


def _prepublication_reasons(
    preparation: Mapping[str, Any], workload: Mapping[str, Any], staged: Mapping[str, bytes], missing: Sequence[str]
) -> set[str]:
    reasons: set[str] = set()
    if missing:
        reasons.add("MISSING_SERVER_ARTIFACT")
    if not isinstance(workload.get("attempts"), list):
        reasons.add("INVALID_WORKLOAD_MANIFEST")
    try:
        instrumentation = strict_json_loads(staged["instrumentation-manifest.json"].decode("utf-8"))
    except (KeyError, UnicodeError, json.JSONDecodeError, DuplicateJsonKeyError):
        instrumentation = None
    if not isinstance(instrumentation, dict) or (
        preparation.get("source_provenance") != instrumentation.get("source_provenance")
    ):
        reasons.add("SOURCE_MISMATCH")
    return reasons


def _verify_raw_bundle(bundle: Path) -> bool:
    try:
        if bundle.is_symlink() or not bundle.is_dir():
            return False
        checksums = (bundle / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
        declared: dict[str, str] = {}
        for line in checksums:
            digest, relative = line.split("  ", 1)
            candidate = bundle / relative
            if (
                len(digest) != 64
                or any(c not in "0123456789abcdef" for c in digest)
                or relative in declared
                or candidate.is_symlink()
                or not candidate.is_file()
            ):
                return False
            declared[relative] = digest
        actual = {
            item.relative_to(bundle).as_posix()
            for item in bundle.rglob("*")
            if item.is_file() and item.name not in {"manifest.json", "SHA256SUMS"}
        }
        return actual == set(declared) and all(
            sha256_file(bundle / relative) == digest for relative, digest in declared.items()
        )
    except (OSError, UnicodeError, ValueError):
        return False


def _load_raw_records(bundle: Path, reasons: set[str]) -> tuple[RunRecord | None, list[RequestRecord]]:
    try:
        run_rows = pq.read_table(bundle / "run.parquet").to_pylist()
        request_rows = pq.read_table(bundle / "requests.parquet").to_pylist()
        if len(run_rows) != 1:
            raise ValueError("expected exactly one run")
        return RunRecord.model_validate(run_rows[0]), [RequestRecord.model_validate(row) for row in request_rows]
    except (OSError, ValueError, TypeError, ValidationError, pa.ArrowException):
        reasons.add("RAW_RECORD_FAILURE")
        return None, []


def _load_published_artifacts(bundle: Path, reasons: set[str]) -> dict[str, Any]:
    names = {
        "events": "engine-events.jsonl",
        "joins": "request-joins.json",
        "instrumentation": "instrumentation-manifest.json",
        "execution": "execution-summary.json",
        "health": "recorder-health.json",
        "workload": "workload.json",
        "preparation": "preparation-manifest.json",
        "publication": "publication-status.json",
    }
    result: dict[str, Any] = {}
    for key, name in names.items():
        path = bundle / "evidence" / name
        try:
            if path.is_symlink() or not path.is_file():
                raise OSError("absent artifact")
            raw = path.read_bytes()
            if key == "events":
                result[key] = [strict_json_loads(line) for line in raw.decode("utf-8").splitlines() if line]
            else:
                result[key] = strict_json_loads(raw.decode("utf-8"))
                if key == "preparation":
                    result["preparation_sha256"] = hashlib.sha256(raw).hexdigest()
                elif key == "workload":
                    result["workload_sha256"] = hashlib.sha256(raw).hexdigest()
        except (OSError, UnicodeError, json.JSONDecodeError, DuplicateJsonKeyError):
            reasons.add("MISSING_OR_INVALID_ARTIFACT")
    return result


def _validate_payloads(
    run: RunRecord, rows: Sequence[RequestRecord], payloads: Mapping[str, Any], reasons: set[str]
) -> EngineValidationReport:
    expected = {
        "events", "joins", "instrumentation", "execution", "health", "workload",
        "preparation", "publication", "preparation_sha256", "workload_sha256",
    }
    if set(payloads) != expected:
        return EngineValidationReport("INVALID_EVIDENCE", tuple(sorted(reasons)), {}, ())
    shape_contracts = {
        "events": list,
        "joins": list,
        "instrumentation": dict,
        "execution": dict,
        "health": dict,
        "workload": dict,
        "preparation": dict,
        "publication": dict,
    }
    for key, expected_type in shape_contracts.items():
        if not isinstance(payloads[key], expected_type):
            reasons.add("INVALID_ARTIFACT_SHAPE")
    publication = payloads["publication"]
    if not isinstance(publication, dict) or publication.get("scope") != "ENGINE_EVENT_DEBUG":
        reasons.add("INVALID_PUBLICATION_STATUS")
    if isinstance(publication, dict) and publication.get("missing_server_artifacts"):
        reasons.add("MISSING_SERVER_ARTIFACT")
    if not _validate_publication_bindings(run, rows, payloads):
        reasons.add("INVALID_PUBLICATION_BINDING")
    if (
        payloads["preparation_sha256"] != publication.get("preparation_manifest_sha256")
        if isinstance(publication, dict)
        else True
    ) or (
        payloads["workload_sha256"] != publication.get("workload_manifest_sha256")
        if isinstance(publication, dict)
        else True
    ):
        reasons.add("FROZEN_INPUT_DIGEST_MISMATCH")
    try:
        scope = strict_json_loads(run.workload_config_json).get("scope")
    except (AttributeError, json.JSONDecodeError, DuplicateJsonKeyError):
        scope = None
    if (
        run.backend_kind.value != "MLX"
        or scope != "ENGINE_EVENT_DEBUG"
        or run.arrival_process != "engine_event_debug_grouped_smoke"
        or any(
            row.metric_qualification is not MetricQualification.CLIENT_ONLY
            or any(getattr(row, field) is not None for field in _SERVER_FIELDS)
            for row in rows
        )
    ):
        reasons.add("INVALID_ENGINE_CONTRACT")
    try:
        events = [EngineEvent(**item) for item in payloads["events"]]
    except (TypeError, ValueError):
        reasons.add("INVALID_EVENT_SCHEMA")
        events = []
    execution = dict(payloads["execution"]) if isinstance(payloads["execution"], dict) else {}
    if execution.get("recorder_health") != payloads["health"]:
        reasons.add("RECORDER_INTEGRITY_FAILURE")
    client_rows = _validator_client_rows(rows, payloads, reasons)
    base = validate_engine_events(
        events, payloads["joins"] if isinstance(payloads["joins"], list) else [],
        payloads["instrumentation"] if isinstance(payloads["instrumentation"], dict) else {},
        execution, client_rows,
    )
    combined = set(base.reasons) | reasons
    status = base.status if not reasons else "INVALID_EVIDENCE"
    return EngineValidationReport(status, tuple(sorted(combined)), base.capabilities, base.metrics)


def _validate_publication_bindings(
    run: RunRecord, rows: Sequence[RequestRecord], payloads: Mapping[str, Any]
) -> bool:
    publication, preparation, instrumentation = (
        payloads["publication"], payloads["preparation"], payloads["instrumentation"]
    )
    if not all(isinstance(item, dict) for item in (publication, preparation, instrumentation)):
        return False
    if preparation.get("source_provenance") != instrumentation.get("source_provenance"):
        return False
    ids = publication.get("harness_response_ids")
    if not isinstance(ids, dict) or set(ids) - {row.request_id for row in rows}:
        return False
    workload = payloads["workload"]
    if not isinstance(workload, dict) or not isinstance(workload.get("attempts"), list):
        return False
    return run.arrival_process == "engine_event_debug_grouped_smoke"


def _validator_client_rows(
    rows: Sequence[RequestRecord], payloads: Mapping[str, Any], reasons: set[str]
) -> list[dict[str, object]]:
    workload = payloads["workload"] if isinstance(payloads["workload"], dict) else {}
    publication = payloads["publication"] if isinstance(payloads["publication"], dict) else {}
    attempts = {
        item.get("request_id"): item
        for item in workload.get("attempts", [])
        if isinstance(item, dict)
    }
    response_ids = publication.get("harness_response_ids", {})
    if len(attempts) != len(workload.get("attempts", [])):
        reasons.add("INVALID_TOKEN_COUNTS")
    status_map = {
        RequestStatus.COMPLETED: "SUCCESS",
        RequestStatus.HTTP_ERROR: "HTTP_ERROR",
        RequestStatus.CANCELLED: "CANCELLED",
        RequestStatus.REJECTED: "REJECTED",
        RequestStatus.FAILED: "ENGINE_ERROR",
        RequestStatus.TIMED_OUT: "INCOMPLETE",
        RequestStatus.CONNECTION_ERROR: "INCOMPLETE",
    }
    result = []
    for row in rows:
        emitted = row.output_tokens_actual
        attempt = attempts.get(row.request_id, {})
        if (row.expected_input_tokens != attempt.get("expected_input_tokens")
                or row.output_tokens_max != attempt.get("output_tokens_max")):
            reasons.add("INVALID_TOKEN_COUNTS")
        result.append({
            "request_id": row.request_id,
            "phase": attempt.get("phase"),
            "status": status_map[row.request_status],
            "server_request_id": response_ids.get(row.request_id) if isinstance(response_ids, dict) else None,
            "input_tokens": row.input_tokens,
            "expected_input_tokens": attempt.get("expected_input_tokens"),
            "output_tokens_max": attempt.get("output_tokens_max"),
            "completion_tokens": emitted,
            "finish_reason": row.finish_reason,
            "filtered_control_tokens": 0,
        })
    return result


def _require_safe_report_root(bundle: Path, root: Path) -> None:
    if bundle.is_symlink() or any(path.is_symlink() for path in (root, *root.parents)):
        raise ValueError("raw bundle and report root must not be symlinks")
    raw = bundle.resolve()
    target = root.resolve()
    if target == raw or raw in target.parents:
        raise ValueError("reports must be written outside raw bundle")
    root.mkdir(parents=True, exist_ok=True)


def _write_report(root: Path, run_id: str, bundle: Path, report: EngineValidationReport) -> None:
    report_id = run_id if _SAFE_REPORT_ID.fullmatch(run_id) else "invalid-run-id"
    payload = {
        "event_schema_version": "paper1.mlx_engine_events.v1",
        "source_manifest_sha256": hashlib.sha256((bundle / "manifest.json").read_bytes()).hexdigest()
        if (bundle / "manifest.json").is_file() else None,
        "status": report.status,
        "reasons": list(report.reasons),
        "capabilities": report.capabilities,
        "metrics": list(report.metrics),
        "qualification": "ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN",
    }
    write_json_atomic(root / f"{report_id}-engine-events.json", payload)
    lines = [
        "# Engine-event offline validation",
        "",
        f"Status: `{report.status}`",
        "",
        f"Raw manifest SHA-256: `{payload['source_manifest_sha256']}`",
        f"Event schema: `{payload['event_schema_version']}`",
        "",
        "This is ENGINE_EVENT_DEBUG engineering evidence only; it is not QUALIFIED_MAIN.",
        "",
        "## Reasons",
        "",
        *([f"- `{reason}`" for reason in report.reasons] or ["- none"]),
        "",
        "## Per-request derived values",
        "",
        "| request_id | W_engine_ms | S_res_ms | T_engine_ms | outcome |",
        "| --- | ---: | ---: | ---: | --- |",
    ]
    lines.extend(
        f"| {item.get('request_id')} | {item.get('W_engine_ms')} | {item.get('S_res_ms')} | {item.get('T_engine_ms')} | {item.get('outcome')} |"
        for item in report.metrics
    )
    _write_text_atomic(root / f"{report_id}-engine-events.md", "\n".join(lines) + "\n")


def _json_bytes(value: Mapping[str, object]) -> bytes:
    return json.dumps(value, allow_nan=False, separators=(",", ":"), sort_keys=True).encode("utf-8")


def _write_text_atomic(path: Path, content: str) -> None:
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
