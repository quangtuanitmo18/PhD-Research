"""Offline, append-only exporter for the accepted V10 MLX timing evidence.

The module deliberately reads only the six accepted C-condition bundles and
their bound reports.  It does not start a server, import MLX, or inspect legacy
CLIENT_ONLY evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

EXPORTER_VERSION = "mlx-instrumented-v1-exporter.1"
ROW_SCHEMA = "paper1.mlx_instrumented_timing.v1"
MANIFEST_SCHEMA = "paper1.mlx_instrumented_timing_manifest.v1"
EVIDENCE_CLASS = "mlx-instrumented-v1"
V10_ROOT_NAME = "mei-overhead-prepared-20261012-seed11-v10"

_ROOT_DIGESTS = {
    "manifest.json": "a03f2a38865756f53c3c38ea4571822bd4629791a2c1308b603d93872d7d6127",
    "workload.json": "49abcb3818b7ca5dcfddef21c64aa3e2df68e931bb53c7067749e257dcc20fe4",
    "live/lifecycle/lifecycle.json": (
        "bc886c05163fd6839655638f1f04b26e42359b8505966fb75c39300a19472319"
    ),
    "reports/aggregate/aggregate.json": (
        "d4d5dba803a0cc3cbcfde7bf12f3292982c3835f9d7312d52067a533b43d828b"
    ),
}
_C_SOURCES = (
    ("mei-oh-v1-mei-overhead-b1-o3-C", "36058dd3598d326301535061c8f8f6a080af28157d1a0c97442f8ca3c47362d0",
     "7e441cb9a3ddec9b5460846869439c716c9e941a225b1db45f930fe3ea8c7b57"),
    ("mei-oh-v1-mei-overhead-b2-o2-C", "d8a8ba05f9d89ef33bcad0406469c5e8306c769bef57da1736a2c003a77670f7",
     "f843091d58478f1a74396a1fa5788af95f8709cdb771a0d21db0ddb0c3ddc826"),
    ("mei-oh-v1-mei-overhead-b3-o3-C", "ac5ca58c33e3ad5eab90c6df5beb9d8a9f476dbe8daf17efbfecba1e76e7a467",
     "f61aa6c29afccfe6827cafe956074370daa5b44e55fdd76ffb1d9d567724d00e"),
    ("mei-oh-v1-mei-overhead-b4-o2-C", "d9dc6a2674a5edb034ef55db2f294c5aaec04ba1380d0f816a3acaa57438b160",
     "6a48a09d6902dc47504d2ac468978add598e07e48bbe376666afcedd92078c4f"),
    ("mei-oh-v1-mei-overhead-b5-o1-C", "2b654e128726fcd53b5707a3f759ada406a5cfe72174f3ebdd63fe18b0c4c1d5",
     "3b386dbdf79dc2622a548fdb5c3a4b7c1bd79e0a3aff10ad9161594ba2260b9f"),
    ("mei-oh-v1-mei-overhead-b6-o1-C", "59c9224f07190683dfca2b21c3555c6703e07e041131a77c57512abefb7b6825",
     "8ab971c2ce1c5808e5875aad7aaa2347dbc295df8ce2bd680a626d8086a7dabf"),
)
_TRACE_KINDS = (
    "FRONTEND_SUBMITTED",
    "ENGINE_ENQUEUED",
    "ADMISSION_SNAPSHOT",
    "FIRST_ADMITTED",
    "FIRST_TOKEN_READY",
    "GENERATION_FINISHED",
    "HTTP_STREAM_FINISHED",
)


def _canonical_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _read_bytes(root: Path, relative_path: str) -> bytes:
    path = root / relative_path
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"missing or unsafe source artifact: {relative_path}")
    return path.read_bytes()


def _read_json_value(root: Path, relative_path: str) -> Any:
    raw = _read_bytes(root, relative_path)
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ValueError(f"invalid JSON: {relative_path}") from error
    return payload


def _read_json(root: Path, relative_path: str) -> dict[str, Any]:
    payload = _read_json_value(root, relative_path)
    if type(payload) is not dict:
        raise ValueError(f"JSON object required: {relative_path}")
    return payload


def _read_jsonl(root: Path, relative_path: str) -> list[dict[str, Any]]:
    raw = _read_bytes(root, relative_path)
    if not raw.endswith(b"\n"):
        raise ValueError(f"JSONL needs a final newline: {relative_path}")
    rows: list[dict[str, Any]] = []
    for number, line in enumerate(raw.splitlines(), start=1):
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"invalid JSONL at {relative_path}:{number}") from error
        if type(payload) is not dict or line + b"\n" != _canonical_bytes(payload):
            raise ValueError(f"non-canonical JSONL at {relative_path}:{number}")
        rows.append(payload)
    return rows


def _require(value: object, message: str) -> None:
    if not value:
        raise ValueError(message)


def _finite_nonnegative(value: object, name: str) -> float:
    if type(value) not in {int, float} or not math.isfinite(value) or value < 0:
        raise ValueError(f"invalid {name}")
    return float(value)


def _source_digest(root: Path, relative_path: str) -> str:
    return _sha256(_read_bytes(root, relative_path))


def _verify_root_gate(root: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    resolved = root.resolve()
    if resolved.name != V10_ROOT_NAME:
        raise ValueError("exporter accepts only the accepted V10 source root")
    for relative_path, digest in _ROOT_DIGESTS.items():
        if _source_digest(resolved, relative_path) != digest:
            raise ValueError(f"V10 audit digest mismatch: {relative_path}")
    manifest = _read_json(resolved, "manifest.json")
    lifecycle = _read_json(resolved, "live/lifecycle/lifecycle.json")
    aggregate = _read_json(resolved, "reports/aggregate/aggregate.json")
    _require(manifest.get("schema_version") == "paper1.mei_overhead.prepare.v3", "wrong V10 manifest")
    _require(lifecycle.get("schema_version") == "paper1.mei_overhead.lifecycle.v1", "wrong lifecycle")
    _require(lifecycle.get("lifecycle_outcome") == "COMPLETE", "lifecycle is not complete")
    _require(lifecycle.get("attempted_launches") == lifecycle.get("completed_launches") == 18,
             "lifecycle launch accounting failed")
    _require(lifecycle.get("retries") == lifecycle.get("replacements") == lifecycle.get("extra_blocks") == 0,
             "lifecycle contains retries, replacements, or extra blocks")
    _require(not lifecycle.get("stop_reasons") and not lifecycle.get("deadline_exhausted"),
             "lifecycle has a stop or exhausted deadline")
    _require(lifecycle.get("listener_released") is True and lifecycle.get("no_owned_processes") is True,
             "lifecycle cleanup gate failed")
    _require(aggregate.get("schema_version") == "paper1.mei_overhead.aggregate.v1", "wrong aggregate")
    _require(aggregate.get("status") == "ACCEPTED" and aggregate.get("coverage_sufficient") is True,
             "aggregate is not accepted")
    _require(not aggregate.get("integrity_results"), "aggregate integrity results are nonempty")
    _require(aggregate.get("preparation_manifest_sha256") == _ROOT_DIGESTS["manifest.json"],
             "aggregate preparation binding failed")
    _require(aggregate.get("lifecycle_record_sha256") == _ROOT_DIGESTS["live/lifecycle/lifecycle.json"],
             "aggregate lifecycle binding failed")
    _require(aggregate.get("lifecycle_outcome") == "COMPLETE", "aggregate lifecycle outcome failed")
    _require(aggregate.get("overlap_count") == aggregate.get("queue_count") == 6,
             "aggregate coverage witness count failed")
    return manifest, lifecycle, aggregate


def _expected_aggregate_bindings(aggregate: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    reports = {item["run_id"]: item["sha256"] for item in aggregate.get("c_validation_report_sha256", [])}
    bundles = {item["run_id"]: item["sha256"] for item in aggregate.get("condition_bundle_manifest_sha256", [])}
    expected_reports = {run_id: report for run_id, report, _ in _C_SOURCES}
    expected_bundles = {run_id: bundle for run_id, _, bundle in _C_SOURCES}
    if reports != expected_reports or {key: bundles.get(key) for key in expected_bundles} != expected_bundles:
        raise ValueError("aggregate C report or bundle bindings do not match the V10 audit")
    return reports, bundles


def _verify_bundle_inventory(root: Path, bundle_path: str, bundle: dict[str, Any], expected: str) -> None:
    _require(_source_digest(root, f"{bundle_path}/manifest.json") == expected,
             "bundle manifest digest mismatch")
    files = bundle.get("files")
    _require(type(files) is list and len(files) == 6, "unexpected C bundle inventory")
    paths = {item.get("relative_path") for item in files if type(item) is dict}
    expected_paths = {
        "collection.json", "condition-execution.json", "requests.jsonl", "engine/events.jsonl",
        "engine/joins.json", "engine/recorder-health.json",
    }
    _require(paths == expected_paths, "unexpected C bundle inventory paths")
    for item in files:
        relative_path, digest, size = item.get("relative_path"), item.get("sha256"), item.get("size_bytes")
        raw = _read_bytes(root, f"{bundle_path}/{relative_path}")
        _require(type(size) is int and len(raw) == size and _sha256(raw) == digest,
                 f"C bundle inventory digest mismatch: {relative_path}")


def _row_from_trace(
    request: dict[str, Any],
    join: dict[str, Any],
    metric: dict[str, Any],
    trace: dict[str, dict[str, Any]],
    snapshot: dict[str, Any],
    report_digest: str,
    bundle_digest: str,
    bundle_path: str,
    report_path: str,
) -> dict[str, Any]:
    phase = request.get("phase")
    dispatch_mode = request.get("dispatch_mode")
    is_setup = phase == "SETUP"
    sequential = not is_setup and dispatch_mode == "SEQUENTIAL"
    burst = not is_setup and dispatch_mode == "BURST"
    _require(is_setup or sequential or burst, "invalid phase or dispatch mode")
    _require(request.get("condition") == "C" and request.get("status") == "COMPLETED", "bad C request")
    _require(request.get("error_type") is None, "completed C request has an error")
    _require(request.get("generation_mode") == "NATURAL_EOS", "unexpected generation mode")
    _require(request.get("finish_reason") == "length", "uncensored output cannot be exported")
    _require(request.get("output_tokens_actual") == request.get("output_tokens_max") == 32,
             "V10 output cap invariant failed")
    enqueue = trace["ENGINE_ENQUEUED"]["timestamp_ns"]
    admitted = trace["FIRST_ADMITTED"]["timestamp_ns"]
    finished = trace["GENERATION_FINISHED"]["timestamp_ns"]
    for value, name in ((enqueue, "enqueue"), (admitted, "admission"), (finished, "finish")):
        _require(type(value) is int and value >= 0, f"invalid {name} timestamp")
    _require(enqueue <= admitted <= finished, "engine timestamps are not ordered")
    first_state = trace["FIRST_ADMITTED"].get("payload")
    snapshot_state = snapshot.get("payload")
    _require(type(first_state) is dict and type(snapshot_state) is dict, "missing admission state")
    c_adm, q_adm = first_state.get("C_adm"), first_state.get("Q_adm")
    _require(type(c_adm) is int and type(q_adm) is int and c_adm > 0 and q_adm >= 0,
             "invalid admission state")
    _require((c_adm, q_adm) == (snapshot_state.get("C_adm"), snapshot_state.get("Q_adm")),
             "admission state does not match snapshot")
    _require(join.get("attempt_id") == trace["FIRST_ADMITTED"].get("attempt_id"), "attempt join failed")
    _require(join.get("server_request_id") == request.get("response_id"), "response join failed")
    _require(join.get("engine_uid") == trace["FIRST_ADMITTED"].get("engine_uid"), "engine UID join failed")
    _require(join.get("epoch") == trace["FIRST_ADMITTED"].get("epoch"), "epoch join failed")
    computed = {
        "W_engine_ms": (admitted - enqueue) / 1_000_000,
        "S_res_ms": (finished - admitted) / 1_000_000,
        "T_engine_ms": (finished - enqueue) / 1_000_000,
    }
    for name, value in computed.items():
        _finite_nonnegative(metric.get(name), name)
        _require(abs(metric[name] - value) <= 1e-6, f"reported {name} does not match event trace")
    _require(abs(computed["T_engine_ms"] - computed["W_engine_ms"] - computed["S_res_ms"]) <= 1e-9,
             "T=W+S invariant failed")
    client_start, client_end = request.get("client_send_ns"), request.get("client_received_ns")
    _require(type(client_start) is int and type(client_end) is int and client_end >= client_start,
             "invalid client timestamps")
    return {
        "C_adm": c_adm,
        "Q_adm": q_adm,
        "S_res_ms": metric["S_res_ms"],
        "T_engine_ms": metric["T_engine_ms"],
        "W_engine_ms": metric["W_engine_ms"],
        "attempt_id": join["attempt_id"],
        "block_index": request["block_index"],
        "burst_group": request["burst_group"],
        "cell_id": request["cell_id"],
        "client_total_ms": (client_end - client_start) / 1_000_000,
        "complete_engine_trace": True,
        "condition": "C",
        "dispatch_mode": dispatch_mode,
        "engine_enqueued_ns": enqueue,
        "engine_uid": join["engine_uid"],
        "epoch": join["epoch"],
        "evidence_class": EVIDENCE_CLASS,
        "expected_input_tokens": request["expected_input_tokens"],
        "family": request["family"],
        "finish_reason": request["finish_reason"],
        "input_tokens": request["input_tokens"],
        "is_setup": is_setup,
        "order_position": request["order_position"],
        "output_length_censored": True,
        "output_tokens_actual": request["output_tokens_actual"],
        "output_tokens_max": request["output_tokens_max"],
        "pair_key": request["pair_key"],
        "phase": phase,
        "prompt_sha256": request["prompt_sha256"],
        "request_error_type": request["error_type"],
        "request_status": request["status"],
        "run_id": request["run_id"],
        "schema_version": ROW_SCHEMA,
        "sequence_index": request["sequence_index"],
        "server_instance_id": join["server_instance_id"],
        "server_request_id": join["server_request_id"],
        "service_sequential_candidate": sequential,
        "source_bundle_manifest_sha256": bundle_digest,
        "source_bundle_relative_path": bundle_path,
        "source_c_validation_report_relative_path": report_path,
        "source_c_validation_report_sha256": report_digest,
        "study_id": request["study_id"],
        "time_complete": True,
        "waiting_burst_candidate": burst,
    }


def _rows_for_bundle(
    root: Path,
    run_id: str,
    report_digest: str,
    bundle_digest: str,
) -> list[dict[str, Any]]:
    bundle_path = f"live/condition-bundles/{run_id}"
    report_path = f"reports/{run_id}-condition-validation.json"
    report = _read_json(root, report_path)
    bundle = _read_json(root, f"{bundle_path}/manifest.json")
    _require(_source_digest(root, report_path) == report_digest, "C report digest mismatch")
    _require(report.get("schema_version") == "paper1.mlx_engine_overhead_condition.v1", "wrong C report")
    _require(report.get("run_id") == run_id == bundle.get("run_id"), "C run identity mismatch")
    _require(report.get("condition") == bundle.get("condition") == "C", "non-C source used")
    _require(report.get("status") == "OVERHEAD_CONDITION_VERIFIED" and not report.get("reasons"),
             "C report is not verified")
    _require(all(report.get("capabilities", {}).values()) and len(report["capabilities"]) == 5,
             "C report capability gate failed")
    _require(report.get("condition_bundle_manifest_sha256") == bundle_digest, "report-to-bundle binding failed")
    _verify_bundle_inventory(root, bundle_path, bundle, bundle_digest)
    collection = _read_json(root, f"{bundle_path}/collection.json")
    execution = _read_json(root, f"{bundle_path}/condition-execution.json")
    health = _read_json(root, f"{bundle_path}/engine/recorder-health.json")
    _require(not collection.get("stop_reasons") and not collection.get("undispatched_pair_keys"),
             "collection is incomplete")
    _require(execution.get("attempted_count") == execution.get("terminal_count") == 16,
             "condition execution count failed")
    _require(execution.get("failed_count") == execution.get("undispatched_count") == 0,
             "condition execution failure accounting failed")
    _require(not execution.get("failed_pair_keys") and not execution.get("undispatched_pair_keys")
             and not execution.get("stop_reasons"), "condition execution has unresolved attempts")
    _require(execution.get("cleanup_complete") is True and execution.get("listener_released") is True
             and execution.get("engine_flush_complete") is True, "condition cleanup gate failed")
    _require(health.get("enabled") is True and health.get("sealed") is True and health.get("flushed") is True,
             "recorder was not sealed and flushed")
    _require(health.get("overflow_count") == health.get("recorder_error_count") == 0
             and health.get("flush_failed") is False and health.get("flush_error") is None,
             "recorder health gate failed")
    requests = _read_jsonl(root, f"{bundle_path}/requests.jsonl")
    events = _read_jsonl(root, f"{bundle_path}/engine/events.jsonl")
    joins = _read_json_value(root, f"{bundle_path}/engine/joins.json")
    _require(type(joins) is list, "joins must be an array")
    _require(len(requests) == len(joins) == len(report.get("metrics", [])) == 16, "C row count failed")
    _require(health.get("attempt_count") == health.get("join_count") == 16 and health.get("event_count") == 112,
             "recorder count gate failed")
    _require(len(events) == 112, "event count does not match recorder health")
    requests_by_pair = {row.get("pair_key"): row for row in requests}
    joins_by_pair = {row.get("harness_request_id"): row for row in joins}
    metrics_by_pair = {row.get("pair_key"): row for row in report["metrics"]}
    _require(len(requests_by_pair) == len(joins_by_pair) == len(metrics_by_pair) == 16,
             "duplicate request, join, or metric identity")
    _require(set(requests_by_pair) == set(joins_by_pair) == set(metrics_by_pair), "pair-key join mismatch")
    joins_by_engine = {(row.get("epoch"), row.get("engine_uid")): row for row in joins}
    _require(len(joins_by_engine) == 16, "duplicate engine identity")
    events_by_engine: dict[tuple[object, object], list[dict[str, Any]]] = defaultdict(list)
    snapshots: dict[object, dict[str, Any]] = {}
    frontend_events: dict[object, dict[str, Any]] = {}
    for event in events:
        _require(event.get("run_id") == run_id and event.get("server_instance_id") == run_id,
                 "event source identity mismatch")
        if event.get("kind") == "FRONTEND_SUBMITTED":
            response_id = event.get("server_request_id")
            _require(response_id not in frontend_events, "duplicate frontend submission")
            frontend_events[response_id] = event
        elif event.get("kind") == "ADMISSION_SNAPSHOT":
            decision = event.get("admission_decision_id")
            _require(decision not in snapshots, "duplicate admission snapshot")
            snapshots[decision] = event
        else:
            events_by_engine[(event.get("epoch"), event.get("engine_uid"))].append(event)
    _require(len(snapshots) == 16, "admission snapshot count failed")
    _require(len(frontend_events) == 16, "frontend submission count failed")
    rows: list[dict[str, Any]] = []
    for pair_key, request in requests_by_pair.items():
        join = joins_by_pair[pair_key]
        key = (join.get("epoch"), join.get("engine_uid"))
        grouped = events_by_engine.get(key, [])
        trace = {event.get("kind"): event for event in grouped}
        _require(len(grouped) == 5 and set(trace) == set(_TRACE_KINDS) - {
            "ADMISSION_SNAPSHOT", "FRONTEND_SUBMITTED"
        },
                 "incomplete or duplicate engine trace")
        frontend = frontend_events.get(join["server_request_id"])
        _require(frontend is not None and frontend.get("attempt_id") == join["attempt_id"],
                 "frontend submission identity mismatch")
        first = trace["FIRST_ADMITTED"]
        snapshot = snapshots.get(first.get("admission_decision_id"))
        _require(snapshot is not None and join["engine_uid"] in snapshot.get("payload", {}).get("newly_admitted_uids", []),
                 "admission snapshot identity mismatch")
        rows.append(_row_from_trace(request, join, metrics_by_pair[pair_key], trace, snapshot, report_digest,
                                    bundle_digest, bundle_path, report_path))
    return rows


def _assert_population(rows: list[dict[str, Any]]) -> None:
    _require(len(rows) == 96 and len({row["pair_key"] for row in rows}) == 96, "V10 row population failed")
    counts = Counter(
        (row["is_setup"], row["service_sequential_candidate"], row["waiting_burst_candidate"])
        for row in rows
    )
    _require(counts == Counter({(True, False, False): 24, (False, True, False): 24,
                                (False, False, True): 48}), "V10 eligibility count failed")
    _require(all(row["output_length_censored"] and row["complete_engine_trace"] and row["time_complete"]
                 for row in rows), "completeness or censoring gate failed")
    state_counts = Counter((row["C_adm"], row["Q_adm"]) for row in rows)
    _require(state_counts == Counter({(1, 0): 48, (1, 3): 12, (2, 2): 12, (3, 1): 12, (4, 0): 12}),
             "admission-state support failed")


def _build_export(source_root: Path) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    source_root = source_root.resolve()
    _, _, aggregate = _verify_root_gate(source_root)
    _expected_aggregate_bindings(aggregate)
    rows = [row for run_id, report, bundle in _C_SOURCES
            for row in _rows_for_bundle(source_root, run_id, report, bundle)]
    rows.sort(key=lambda row: (row["block_index"], row["sequence_index"]))
    _assert_population(rows)
    timing_bytes = b"".join(_canonical_bytes(row) for row in rows)
    exporter_path = Path(__file__).resolve()
    manifest = {
        "evidence_class": EVIDENCE_CLASS,
        "exporter": {
            "relative_path": "src/paper1/mlx_instrumented_timing_export.py",
            "sha256": _sha256(exporter_path.read_bytes()),
            "version": EXPORTER_VERSION,
        },
        "output": {"timing_rows": {"path": "timing-rows.jsonl", "sha256": _sha256(timing_bytes),
                                    "size_bytes": len(timing_bytes)}},
        "population": {"total": 96, "setup": 24, "measured_sequential": 24, "measured_burst": 48,
                       "all_complete": True, "all_output_length_censored": True},
        "schema_version": MANIFEST_SCHEMA,
        "source": {
            "aggregate": {"path": "reports/aggregate/aggregate.json",
                          "sha256": _ROOT_DIGESTS["reports/aggregate/aggregate.json"]},
            "bundle_manifests": [{"path": f"live/condition-bundles/{run_id}/manifest.json", "run_id": run_id,
                                  "sha256": bundle} for run_id, _, bundle in _C_SOURCES],
            "c_validation_reports": [{"path": f"reports/{run_id}-condition-validation.json", "run_id": run_id,
                                      "sha256": report} for run_id, report, _ in _C_SOURCES],
            "lifecycle": {"path": "live/lifecycle/lifecycle.json",
                          "sha256": _ROOT_DIGESTS["live/lifecycle/lifecycle.json"]},
            "preparation_manifest": {"path": "manifest.json", "sha256": _ROOT_DIGESTS["manifest.json"]},
            "root_path": str(source_root),
            "root_name": source_root.name,
            "workload": {"path": "workload.json", "sha256": _ROOT_DIGESTS["workload.json"]},
        },
    }
    readme = _readme(source_root)
    return rows, manifest, readme


def _readme(source_root: Path) -> str:
    return f"""# V10 MLX instrumented timing export\n\nThis append-only table is `mlx-instrumented-v1` auxiliary Mac/MLX pilot evidence. It is not `QUALIFIED_MAIN`, is not an uncapped natural-output service-time distribution, and does not support a stationary queueing claim.\n\n- Source root: `{source_root}`\n- Rows: 96 total: 24 `SETUP`, 24 measured sequential service candidates, 48 measured burst waiting candidates.\n- Every row has a complete engine trace and a length-censored 32-token output.\n- Provenance: `manifest.json` binds the V10 preparation/lifecycle/aggregate records, the six C reports and bundle manifests, exporter digest, and table digest.\n\nUse `python -m paper1.mlx_instrumented_timing_export verify results/derived/mei-v10-mlx-instrumented-v1` before consuming this table. Do not append it to legacy `CLIENT_ONLY` records.\n"""


def _summary(manifest: dict[str, Any]) -> dict[str, Any]:
    return {"row_count": manifest["population"]["total"],
            "timing_rows_sha256": manifest["output"]["timing_rows"]["sha256"]}


def export_v10_timing(source_root: Path, destination: Path) -> dict[str, Any]:
    """Verify frozen V10 evidence and publish the three canonical files without replacement."""
    destination = destination.resolve()
    if destination.exists():
        raise FileExistsError(f"append-only destination already exists: {destination}")
    rows, manifest, readme = _build_export(source_root)
    destination.mkdir(parents=True)
    (destination / "timing-rows.jsonl").write_bytes(b"".join(_canonical_bytes(row) for row in rows))
    (destination / "manifest.json").write_bytes(_canonical_bytes(manifest))
    (destination / "README.md").write_text(readme, encoding="utf-8")
    return _summary(manifest)


def verify_export(destination: Path) -> dict[str, Any]:
    """Rebuild and byte-compare an export; this rejects evidence or output tampering."""
    destination = destination.resolve()
    expected_names = {"README.md", "manifest.json", "timing-rows.jsonl"}
    _require(destination.is_dir() and {path.name for path in destination.iterdir()} == expected_names,
             "export must contain exactly the three published files")
    manifest = _read_json(destination, "manifest.json")
    _require(manifest.get("schema_version") == MANIFEST_SCHEMA and manifest.get("evidence_class") == EVIDENCE_CLASS,
             "wrong export manifest schema")
    source_root = Path(manifest.get("source", {}).get("root_path", ""))
    rows, expected_manifest, expected_readme = _build_export(source_root)
    expected_rows = b"".join(_canonical_bytes(row) for row in rows)
    actual_rows = _read_bytes(destination, "timing-rows.jsonl")
    _require(actual_rows == expected_rows, "timing rows are not canonical reconstructed V10 rows")
    _require(_sha256(actual_rows) == manifest.get("output", {}).get("timing_rows", {}).get("sha256"),
             "timing row digest mismatch")
    _require(manifest == expected_manifest, "manifest does not match reconstructed provenance")
    _require(_read_bytes(destination, "README.md") == expected_readme.encode(), "README provenance mismatch")
    return _summary(manifest)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    export_parser = subparsers.add_parser("export", help="verify V10 and publish a no-replace export")
    export_parser.add_argument("source_root", type=Path)
    export_parser.add_argument("destination", type=Path)
    verify_parser = subparsers.add_parser("verify", help="verify an existing export")
    verify_parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    result = export_v10_timing(args.source_root, args.destination) if args.command == "export" else verify_export(args.destination)
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    main()
