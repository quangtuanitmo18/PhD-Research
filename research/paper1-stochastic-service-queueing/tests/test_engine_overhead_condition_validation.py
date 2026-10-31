"""Mutation tests for the independent exact C validator and strict reports."""

import importlib
import json
from collections import defaultdict
from dataclasses import FrozenInstanceError
from hashlib import sha256

import pytest

from paper1.engine_overhead_prepare import load_overhead_manifest
from tests.engine_overhead_condition_fixtures import (
    condition_inputs,
    publish_fixture,
    rewrite_bundle,
)
from tests.test_engine_overhead_artifacts import _prepared  # noqa: F401
from tests.test_engine_overhead_prepare import (
    _prepare,
    fake_runtime_installation,  # noqa: F401
    preparation_inputs,  # noqa: F401
)


def module():
    return importlib.import_module("paper1.engine_overhead_condition_validation")


def assert_published_invalid(m, bundle, root):
    report = m.validate_overhead_condition_bundle(bundle.path, root)
    assert report.status == "INVALID_EVIDENCE"
    path = root / f"{report.run_id}-condition-validation.json"
    assert path.is_file()
    digest = sha256(path.read_bytes()).hexdigest()
    assert m.load_overhead_condition_report(
        path, bundle.path, expected_report_sha256=digest) == report
    return report


async def test_nested_c_source_tree_attests_traversal_inventory(request, tmp_path):
    """Break caught: lexical execution hashes must not redefine the source-tree digest order."""
    source, _ = request.getfixturevalue("preparation_inputs")
    template = source / "chat_templates/chatml.py"
    template.parent.mkdir()
    template.write_text("CHAT_TEMPLATE = 'fixture'\n", encoding="utf-8")
    manifest = _prepare((source, _), tmp_path / "prepared")
    prepared = (manifest, load_overhead_manifest(manifest))
    m = module()
    bundle = publish_fixture(*await condition_inputs(prepared))
    root = tmp_path / "reports"
    root.mkdir()

    report = m.validate_overhead_condition_bundle(bundle.path, root)

    assert report.status == "OVERHEAD_CONDITION_VERIFIED", report.reasons


async def test_attested_overflow_timestamps_publish_reloadable_invalid_report(prepared, tmp_path):
    from paper1.engine_event_runtime import EngineEvent
    from paper1.engine_overhead_artifacts import attest_condition_bundle

    m = module()
    kwargs, events, joins, health = await condition_inputs(prepared)
    for event in events:
        event["timestamp_ns"] *= 10**400
        EngineEvent(**event)  # The raw event schema accepts arbitrary nonnegative integers.
    bundle = publish_fixture(kwargs, events, joins, health)
    assert attest_condition_bundle(bundle.path) == bundle
    root = tmp_path / "reports"
    root.mkdir()
    report = assert_published_invalid(m, bundle, root)
    assert "INVALID_ENGINE_NUMERIC_RANGE" in report.reasons
    assert report.metrics == ()
    assert report.capabilities.completed_request_engine_time is False
    assert report.capabilities.source_clock_recorder_integrity is False
    assert report.observed_overlap is report.queued_while_active is False


@pytest.mark.parametrize("finish,count", [("stop", 1), ("stop", 32), ("length", 32)])
async def test_exact_stop_length_boundaries_and_unbound_enqueue(prepared, tmp_path, finish, count):
    m = module()
    kwargs, events, joins, health = await condition_inputs(prepared)
    for e in events:
        if e["kind"] == "GENERATION_FINISHED":
            e["payload"].update(finish_reason=finish, raw_generation_token_count=count)
        elif e["kind"] == "HTTP_STREAM_FINISHED":
            e["payload"]["emitted_completion_tokens"] = count
        elif e["kind"] == "ENGINE_ENQUEUED":
            e["attempt_id"] = e["server_request_id"] = None
    bundle = publish_fixture(kwargs, events, joins, health)
    rows = [json.loads(line) for line in (bundle.path / "requests.jsonl").read_bytes().splitlines()]
    for row in rows:
        row.update(finish_reason=finish, output_tokens_actual=count)
    rewrite_bundle(bundle, "requests.jsonl", rows)
    root = tmp_path / "reports"
    root.mkdir()
    report = m.validate_overhead_condition_bundle(bundle.path, root)
    assert report.status == "OVERHEAD_CONDITION_VERIFIED", report.reasons


async def test_missing_endpoint_retains_explicit_nullable_durations(prepared, tmp_path):
    m = module()
    kwargs, events, joins, health = await condition_inputs(prepared)
    events = [e for e in events if not (e["kind"] == "GENERATION_FINISHED" and e["engine_uid"] == 0)]
    health["event_count"] = len(events)
    bundle = publish_fixture(kwargs, events, joins, health)
    root = tmp_path / "reports"
    root.mkdir()
    report = m.validate_overhead_condition_bundle(bundle.path, root)
    assert report.status == "INVALID_EVIDENCE"
    metric = report.metrics[0].to_payload()
    assert metric["S_res_ms"] is metric["T_engine_ms"] is None
    assert metric["W_engine_ms"] == 1
    assert len(metric) == 7


@pytest.mark.parametrize("attack", ["digest", "identity", "metric", "coverage", "capability"])
async def test_resigned_report_cannot_lie_about_bound_bundle(prepared, tmp_path, attack):
    m = module()
    bundle = publish_fixture(*await condition_inputs(prepared))
    root = tmp_path / "reports"
    root.mkdir()
    report = m.validate_overhead_condition_bundle(bundle.path, root)
    payload = report.to_payload()
    if attack == "digest":
        payload["condition_bundle_manifest_sha256"] = "0" * 64
    elif attack == "identity":
        payload.update(study_id="other", run_id="mei-oh-v1-other-b1-o3-C")
    elif attack == "metric":
        payload["metrics"][0]["W_engine_ms"] = 2
    elif attack == "coverage":
        payload["observed_overlap"] = False
    else:
        payload["capabilities"]["identity_joins"] = False
    path = root / f"{report.run_id}-condition-validation.json"
    path.chmod(0o644)
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    path.write_bytes(raw)
    with pytest.raises(ValueError):
        m.load_overhead_condition_report(path, bundle.path, expected_report_sha256=sha256(raw).hexdigest())


async def test_nested_report_keys_nonfinite_durations_and_mutability_rejected(prepared, tmp_path):
    m = module()
    bundle = publish_fixture(*await condition_inputs(prepared))
    root = tmp_path / "reports"
    root.mkdir()
    report = m.validate_overhead_condition_bundle(bundle.path, root)
    for container in ["capabilities", "metrics"]:
        target = report.to_payload()[container]
        keys = target if container == "capabilities" else target[0]
        for key in [*keys, "extra"]:
            wrong = report.to_payload()
            target = wrong[container] if container == "capabilities" else wrong[container][0]
            if key == "extra":
                target[key] = 1
            else:
                target.pop(key)
            with pytest.raises((TypeError, ValueError)):
                m.OverheadConditionValidationReport.from_payload(wrong)
    for value in [-1, float("inf"), float("nan"), "1"]:
        wrong = report.to_payload()
        wrong["metrics"][0]["W_engine_ms"] = value
        with pytest.raises(ValueError):
            m.OverheadConditionValidationReport.from_payload(wrong)
    with pytest.raises(FrozenInstanceError):
        report.capabilities.identity_joins = False
    with pytest.raises(FrozenInstanceError):
        report.status = "INVALID_EVIDENCE"


async def test_report_symlink_ancestors_and_existing_destination_are_preserved(prepared, tmp_path):
    m = module()
    bundle = publish_fixture(*await condition_inputs(prepared))
    root = tmp_path / "reports"
    root.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(root, target_is_directory=True)
    with pytest.raises(OSError):
        m.validate_overhead_condition_bundle(bundle.path, alias)
    sentinel = tmp_path / "sentinel"
    sentinel.write_bytes(b"do not overwrite")
    path = root / f"{bundle.path.name}-condition-validation.json"
    path.symlink_to(sentinel)
    with pytest.raises(FileExistsError):
        m.validate_overhead_condition_bundle(bundle.path, root)
    assert sentinel.read_bytes() == b"do not overwrite"
    assert list(root.iterdir()) == [path]


async def test_overlap_without_queue_witness_is_still_verified(prepared, tmp_path):
    m = module()
    kwargs, events, joins, health = await condition_inputs(prepared)
    admissions = {e["engine_uid"]: e["timestamp_ns"] for e in events if e["kind"] == "FIRST_ADMITTED"}
    for e in events:
        if e["kind"] == "ENGINE_ENQUEUED":
            e["timestamp_ns"] = admissions[e["engine_uid"]]
    events.sort(key=lambda e: (e["timestamp_ns"], e["kind"] != "ENGINE_ENQUEUED", e["producer_seq"]))
    sequences = defaultdict(int)
    for e in events:
        sequences[e["producer_id"]] += 1
        e["producer_seq"] = sequences[e["producer_id"]]
    bundle = publish_fixture(kwargs, events, joins, health)
    root = tmp_path / "reports"
    root.mkdir()
    report = m.validate_overhead_condition_bundle(bundle.path, root)
    assert report.status == "OVERHEAD_CONDITION_VERIFIED", report.reasons
    assert report.observed_overlap is True
    assert report.queued_while_active is False


@pytest.mark.parametrize("coverage", [True, False])
async def test_exact_c_status_metrics_coverage_and_report_reload(prepared, tmp_path, coverage):
    m = module()
    bundle = publish_fixture(*await condition_inputs(prepared, coverage=coverage))
    root = tmp_path / "reports"
    root.mkdir()
    report = m.validate_overhead_condition_bundle(bundle.path, root)
    assert report.status == "OVERHEAD_CONDITION_VERIFIED", report.reasons
    assert report.observed_overlap is coverage
    assert report.queued_while_active is coverage
    assert len(report.metrics) == 16
    metric = report.metrics[0]
    assert (metric.W_engine_ms, metric.S_res_ms, metric.T_engine_ms) == (1, 6, 7)
    assert (metric.frontend_to_engine_ms, metric.enqueue_to_first_token_ms,
            metric.admission_to_first_token_ms) == (1, 2, 1)
    assert all(report.capabilities.to_payload().values())
    assert report.condition_bundle_manifest_sha256 == bundle.condition_bundle_manifest_sha256
    path = root / f"{report.run_id}-condition-validation.json"
    raw = path.read_bytes()
    assert raw == report.to_json_bytes()
    digest = sha256(raw).hexdigest()
    assert m.load_overhead_condition_report(path, bundle.path, expected_report_sha256=digest) == report
    assert m.OverheadConditionValidationReport.from_json_bytes(raw) == report
    with pytest.raises(FrozenInstanceError):
        metric.W_engine_ms = 4
    with pytest.raises(FileExistsError):
        m.validate_overhead_condition_bundle(bundle.path, root)
    with pytest.raises(ValueError):
        m.load_overhead_condition_report(path, bundle.path, expected_report_sha256="0" * 64)


@pytest.mark.parametrize("attack", [
    "missing", "duplicate", "version", "instance", "run", "producer", "time", "step",
    "state", "snapshot", "first_count", "finish_count", "finish_reason", "length_short",
    "http_count", "join", "join_extra", "join_missing", "prompt", "generated_content",
    "overflow", "flush", "health_count", "health_extra", "raw_extra", "termination",
])
async def test_event_and_recorder_mutations_are_invalid(prepared, tmp_path, attack):
    m = module()
    kwargs, events, joins, health = await condition_inputs(prepared)
    event = lambda kind: next(e for e in events if e["kind"] == kind)
    if attack == "missing":
        events.remove(event("FIRST_TOKEN_READY"))
    elif attack == "duplicate":
        events.append(dict(event("FIRST_TOKEN_READY")))
    elif attack in {"version", "instance", "run", "producer", "time", "step"}:
        field, value = {"version": ("event_semantics_version", "wrong"),
                        "instance": ("server_instance_id", "wrong"), "run": ("run_id", "wrong"),
                        "producer": ("producer_seq", 1), "time": ("timestamp_ns", 0),
                        "step": ("engine_step_id", -1)}[attack]
        event("GENERATION_FINISHED")[field] = value
    elif attack == "state":
        event("ADMISSION_SNAPSHOT")["payload"]["active_uids"] = []
    elif attack == "snapshot":
        events.remove(event("ADMISSION_SNAPSHOT"))
    elif attack in {"first_count", "finish_count", "length_short", "finish_reason", "http_count"}:
        kind = "FIRST_TOKEN_READY" if attack == "first_count" else "HTTP_STREAM_FINISHED" if attack == "http_count" else "GENERATION_FINISHED"
        payload = event(kind)["payload"]
        if attack in {"finish_reason", "length_short"}:
            payload["finish_reason"] = "eos" if attack == "finish_reason" else "length"
        else:
            payload["emitted_completion_tokens" if attack == "http_count" else "raw_generation_token_count"] = 2
    elif attack == "join":
        joins[0]["server_request_id"] = joins[1]["server_request_id"]
    elif attack == "join_extra":
        joins.append(dict(joins[0]))
    elif attack == "join_missing":
        joins.pop()
    elif attack == "prompt":
        event("ENGINE_ENQUEUED")["payload"]["prompt_hash"] = "0" * 64
    elif attack == "generated_content":
        event("FRONTEND_SUBMITTED")["payload"]["content"] = "DO_NOT_RETAIN"
    elif attack == "overflow":
        health["overflow_count"] = 1
    elif attack == "flush":
        health["flushed"] = False
    elif attack == "health_extra":
        health["extra"] = True
    elif attack == "raw_extra":
        event("FRONTEND_SUBMITTED")["extra"] = True
    elif attack == "termination":
        event("HTTP_STREAM_FINISHED").update(kind="REQUEST_TERMINATED", payload={"outcome": "CANCELLED", "reason_code": "cancel"})
    health.update(event_count=len(events), join_count=len(joins))
    if attack == "health_count":
        health["event_count"] += 1
    bundle = publish_fixture(kwargs, events, joins, health)
    root = tmp_path / "reports"
    root.mkdir()
    report = m.validate_overhead_condition_bundle(bundle.path, root)
    assert report.status == "INVALID_EVIDENCE"
    assert report.reasons


async def test_every_report_field_is_required_strict_and_immutable(prepared, tmp_path):
    m = module()
    bundle = publish_fixture(*await condition_inputs(prepared))
    root = tmp_path / "reports"
    root.mkdir()
    report = m.validate_overhead_condition_bundle(bundle.path, root)
    payload = report.to_payload()
    for field in payload:
        missing = dict(payload)
        missing.pop(field)
        with pytest.raises((ValueError, TypeError)):
            m.OverheadConditionValidationReport.from_payload(missing)
        wrong = dict(payload, **{field: None})
        with pytest.raises((ValueError, TypeError)):
            m.OverheadConditionValidationReport.from_payload(wrong)
    for field, value in [("extra", 1), ("schema_version", "wrong"), ("study_id", "other"),
                         ("run_id", "other"), ("block_index", True), ("order_position", 1),
                         ("condition", "A"), ("condition", "B"),
                         ("condition_bundle_manifest_sha256", "wrong"), ("status", "ENGINE_EVENT_SMOKE_VERIFIED"),
                         ("reasons", ["bad"]), ("observed_overlap", 1), ("queued_while_active", 0),
                         ("published_at_utc", "yesterday")]:
        with pytest.raises((ValueError, TypeError)):
            m.OverheadConditionValidationReport.from_payload(dict(payload, **{field: value}))
    for field in payload["capabilities"]:
        wrong = report.to_payload()
        wrong["capabilities"][field] = 1
        with pytest.raises((ValueError, TypeError)):
            m.OverheadConditionValidationReport.from_payload(wrong)
    for field in payload["metrics"][0]:
        wrong = report.to_payload()
        wrong["metrics"][0][field] = True
        with pytest.raises((ValueError, TypeError)):
            m.OverheadConditionValidationReport.from_payload(wrong)
    raw = report.to_json_bytes()
    for bad in [json.dumps(payload, indent=2).encode(), raw.replace(b'{', b'{"status":"x",', 1)]:
        with pytest.raises(ValueError):
            m.OverheadConditionValidationReport.from_json_bytes(bad)


async def test_report_cannot_be_published_under_any_raw_bundle_root(prepared):
    m = module()
    bundle = publish_fixture(*await condition_inputs(prepared))
    for root in [bundle.path, bundle.path.parent, bundle.path / "engine"]:
        with pytest.raises(ValueError):
            m.validate_overhead_condition_bundle(bundle.path, root)


async def test_checksum_tampering_fails_closed_before_report(prepared, tmp_path):
    m = module()
    bundle = publish_fixture(*await condition_inputs(prepared))
    event = bundle.path / "engine/events.jsonl"
    event.chmod(0o644)
    event.write_bytes(event.read_bytes() + b"\n")
    root = tmp_path / "reports"
    root.mkdir()
    with pytest.raises(ValueError):
        m.validate_overhead_condition_bundle(bundle.path, root)
    assert list(root.iterdir()) == []


@pytest.mark.parametrize("attack", ["missing", "extra", "duplicate", "phase", "group", "order",
                                   "client_order", "source_hash", "source_tree", "module_hash",
                                   "counts", "retry", "flush", "row_finish", "row_length"])
async def test_resigned_accounting_source_and_row_mutations_fail_closed(prepared, tmp_path, attack):
    m = module()
    bundle = publish_fixture(*await condition_inputs(prepared))
    if attack in {"source_hash", "module_hash", "counts", "retry", "flush"}:
        name = "condition-execution.json"
        payload = json.loads((bundle.path / name).read_bytes())
        if attack == "source_hash":
            payload["protected_source_hashes"][0]["sha256"] = "0" * 64
        elif attack == "module_hash":
            payload["resolved_module_paths"][0]["sha256"] = "0" * 64
        elif attack == "counts":
            payload["setup_count"] = 3
        elif attack == "retry":
            payload["attempted_pair_keys"].append(payload["attempted_pair_keys"][0])
        else:
            payload["engine_flush_complete"] = False
    elif attack == "source_tree":
        name = "manifest.json"
        payload = json.loads((bundle.path / name).read_bytes())
        payload["source_tree_sha256"] = "0" * 64
    else:
        name = "requests.jsonl"
        payload = [json.loads(line) for line in (bundle.path / name).read_bytes().splitlines()]
        if attack == "missing":
            payload.pop()
        elif attack in {"extra", "duplicate"}:
            payload.append(dict(payload[0]))
        elif attack == "phase":
            payload[0]["phase"] = "SEQUENTIAL"
        elif attack == "group":
            payload[8]["burst_group"] = 2
        elif attack == "order":
            payload[1]["sequence_index"] = 0
        elif attack == "client_order":
            payload[1]["client_send_ns"] = 101
        elif attack == "row_finish":
            payload[0]["finish_reason"] = "eos"
        else:
            payload[0]["finish_reason"] = "length"
    rewrite_bundle(bundle, name, payload)
    root = tmp_path / "reports"
    root.mkdir()
    if attack in {"source_hash", "source_tree", "module_hash", "client_order", "row_length", "order"}:
        from paper1.engine_overhead_artifacts import attest_condition_bundle

        attest_condition_bundle(bundle.path)
        assert_published_invalid(m, bundle, root)
    else:
        with pytest.raises((ValueError, TypeError)):
            m.validate_overhead_condition_bundle(bundle.path, root)
        assert list(root.iterdir()) == []
