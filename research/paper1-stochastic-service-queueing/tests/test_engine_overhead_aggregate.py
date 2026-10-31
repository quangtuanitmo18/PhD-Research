"""Worker staging boundaries for independent aggregate validation."""

import json
import signal
import time
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest

from paper1 import engine_overhead_aggregate as aggregate
from paper1.engine_event_runtime import _event_to_dict
from paper1.engine_overhead_artifacts import publish_condition_bundle
from paper1.engine_overhead_collection import collect_overhead_condition
from paper1.engine_overhead_condition_validation import validate_overhead_condition_bundle
from paper1.engine_overhead_evidence import (
    ConditionExecution,
    LifecycleConditionRef,
    LifecycleRecord,
    LifecycleState,
    PowerSample,
)
from paper1.engine_overhead_reports import AGGREGATE_SCHEMA_VERSION, AggregateOverheadReport
from paper1.engine_overhead_workload import OverheadCondition
from tests.engine_event_fixtures import complete_fixture
from tests.engine_overhead_condition_fixtures import rewrite_bundle
from tests.test_engine_overhead_artifacts import _prepared  # noqa: F401
from tests.test_engine_overhead_collection import Backend
from tests.test_engine_overhead_evidence import _execution_payload
from tests.test_engine_overhead_prepare import (  # noqa: F401
    fake_runtime_installation,
    preparation_inputs,
)


# Break caught: a worker staging below the canonical report root could publish
# files visible as canonical evidence before parent verification.
def test_worker_staging_cannot_be_inside_canonical_report_root(tmp_path, monkeypatch) -> None:
    class Preparation:
        def __init__(self) -> None:
            self.paths = {
                "report_root": str(tmp_path / "reports"),
                "staging_root": str(tmp_path / "staging"),
            }

    monkeypatch.setattr(aggregate, "load_overhead_manifest", lambda _: Preparation())
    (tmp_path / "staging").mkdir()
    with pytest.raises(ValueError):
        aggregate.stage_independent_overhead_report(
            tmp_path / "missing-manifest.json", None, tmp_path / "reports" / "worker"
        )


# Break caught: publishing worker-produced bytes without a parent re-open would
# allow a staged JSON/Markdown swap to become canonical evidence.
def test_parent_reopens_then_exclusively_publishes_staged_report(tmp_path, monkeypatch) -> None:
    root = tmp_path / "reports"
    root.mkdir()

    class Preparation:
        def __init__(self) -> None:
            self.paths = {"report_root": str(root), "staging_root": str(tmp_path / "staging")}

    report = AggregateOverheadReport(
        AGGREGATE_SCHEMA_VERSION, "study", "a" * 64, None, None, (), (),
        ("INVALID_LIFECYCLE_EVIDENCE",), (), (), 0, 0, False,
        ("mandatory evidence failed",), "INVALID_EVIDENCE", ("No statistics.",),
        datetime(2026, 9, 29, tzinfo=UTC),
    )
    monkeypatch.setattr(aggregate, "load_overhead_manifest", lambda _: Preparation())
    monkeypatch.setattr(aggregate, "_build_report", lambda *args: report)
    (tmp_path / "staging").mkdir()

    staged = aggregate.stage_independent_overhead_report(tmp_path / "manifest", None, tmp_path / "staging" / "worker")
    staged.markdown_path.write_text("tampered\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Markdown"):
        aggregate.verify_staged_overhead_report(staged, manifest_path=tmp_path / "manifest", lifecycle_record_path=None)

    staged = aggregate.stage_independent_overhead_report(tmp_path / "manifest", None, tmp_path / "staging" / "worker-2")
    verified = aggregate.verify_staged_overhead_report(
        staged, manifest_path=tmp_path / "manifest", lifecycle_record_path=None
    )
    published = aggregate.publish_verified_overhead_report(verified, root)
    assert published.status == "INVALID_EVIDENCE"
    assert published.json_path.is_file() and published.markdown_path.is_file()
    with pytest.raises(FileExistsError):
        aggregate.publish_verified_overhead_report(verified, root)


# Break caught: replacing a verified worker directory with a symlink must not
# publish an attacker-controlled directory into the canonical report root.
def test_publication_rejects_post_verify_leaf_symlink_swap(tmp_path, monkeypatch) -> None:
    root, staging_root = tmp_path / "reports", tmp_path / "staging"
    root.mkdir()
    staging_root.mkdir()

    class Preparation:
        def __init__(self) -> None:
            self.paths = {"report_root": str(root), "staging_root": str(staging_root)}

    report = AggregateOverheadReport(
        AGGREGATE_SCHEMA_VERSION, "study", "a" * 64, None, None, (), (),
        ("INVALID_LIFECYCLE_EVIDENCE",), (), (), 0, 0, False,
        ("mandatory evidence failed",), "INVALID_EVIDENCE", ("No statistics.",),
        datetime(2026, 9, 29, tzinfo=UTC),
    )
    monkeypatch.setattr(aggregate, "load_overhead_manifest", lambda _: Preparation())
    monkeypatch.setattr(aggregate, "_build_report", lambda *args: report)
    staged = aggregate.stage_independent_overhead_report(tmp_path / "manifest", None, staging_root / "worker")
    verified = aggregate.verify_staged_overhead_report(
        staged, manifest_path=tmp_path / "manifest", lifecycle_record_path=None
    )
    moved = staging_root / "moved"
    staged.path.rename(moved)
    staged.path.symlink_to(moved, target_is_directory=True)
    with pytest.raises(ValueError, match="unsafe"):
        aggregate.publish_verified_overhead_report(verified, root)
    assert not (root / "aggregate").exists()


# Break caught: a leaf replacement injected at the exact rename boundary must
# not leave the replacement published after the function rejects the race.
def test_publication_rename_boundary_swap_leaves_no_canonical_entry(tmp_path, monkeypatch) -> None:
    root, staging_root = tmp_path / "reports", tmp_path / "staging"
    root.mkdir()
    staging_root.mkdir()

    class Preparation:
        def __init__(self) -> None:
            self.paths = {"report_root": str(root), "staging_root": str(staging_root)}

    report = AggregateOverheadReport(
        AGGREGATE_SCHEMA_VERSION, "study", "a" * 64, None, None, (), (),
        ("INVALID_LIFECYCLE_EVIDENCE",), (), (), 0, 0, False,
        ("mandatory evidence failed",), "INVALID_EVIDENCE", ("No statistics.",),
        datetime(2026, 9, 29, tzinfo=UTC),
    )
    monkeypatch.setattr(aggregate, "load_overhead_manifest", lambda _: Preparation())
    monkeypatch.setattr(aggregate, "_build_report", lambda *args: report)
    staged = aggregate.stage_independent_overhead_report(tmp_path / "manifest", None, staging_root / "worker")
    verified = aggregate.verify_staged_overhead_report(
        staged, manifest_path=tmp_path / "manifest", lifecycle_record_path=None
    )
    real_rename = aggregate._rename_no_replace

    def swap(source_fd, source, destination_fd, destination, *, source_guard):
        replacement = staging_root / "replacement"
        replacement.mkdir()
        (replacement / "foreign").write_text("foreign")
        staged.path.rename(staging_root / "verified")
        replacement.rename(staged.path)
        real_rename(
            source_fd, source, destination_fd, destination, source_guard=source_guard,
        )

    monkeypatch.setattr(aggregate, "_rename_no_replace", swap)
    with pytest.raises(ValueError, match="identity"):
        aggregate.publish_verified_overhead_report(verified, root)
    assert not (root / "aggregate").exists()


# Break caught: an authorized staging path that crosses a symlink ancestor must
# be rejected before the worker can create any file below canonical reports.
def test_staging_symlink_ancestor_cannot_create_canonical_output(tmp_path, monkeypatch) -> None:
    root, alias = tmp_path / "reports", tmp_path / "staging-alias"
    root.mkdir()
    alias.symlink_to(root, target_is_directory=True)

    class Preparation:
        def __init__(self) -> None:
            self.paths = {"report_root": str(root), "staging_root": str(alias)}

    monkeypatch.setattr(aggregate, "load_overhead_manifest", lambda _: Preparation())
    with pytest.raises(OSError):
        aggregate.stage_independent_overhead_report(tmp_path / "manifest", None, alias / "worker")
    assert list(root.iterdir()) == []


async def _publish_finalized_fixture(preparation) -> Path:
    """Publish all 18 synthetic bundles and six independently valid C reports."""
    _, prepared = preparation
    report_root = Path(prepared.paths["report_root"])
    bundle_digests: dict[str, str] = {}
    c_digests: dict[str, str] = {}
    for run in prepared.plan.runs:
        stage = Path(prepared.paths["staging_root"]) / run.run_id
        client = stage / "client"
        stage.mkdir(parents=True)
        response_ids = {}
        collection = await collect_overhead_condition(
            run, Backend(response_ids), staging_dir=client, response_ids=response_ids,
            stop_requested=lambda: False, condition_deadline=time.monotonic() + 2,
        )
        payload = _execution_payload(run.condition.value)
        keys = [attempt.pair_key for attempt in run.attempts]
        payload.update(
            study_id=prepared.study_id, run_id=run.run_id, block_index=run.block_index,
            order_position=run.order_position, planned_pair_keys=keys, attempted_pair_keys=keys,
            terminal_pair_keys=keys, started_at_utc=collection.started_at_utc,
            finished_at_utc=collection.finished_at_utc,
        )
        post_power = dict(payload["power_samples"][0])
        post_power.update(stage="POST_CONDITION", monotonic_ns=2)
        payload["power_samples"].append(post_power)
        source = getattr(prepared.source_preparation, f"{run.condition.value.lower()}_root")
        protected = [item for item in prepared.source_preparation.protected_files if item.condition == run.condition.value]
        payload["source_root"] = str(source)
        payload["protected_source_hashes"] = [{
            "relative_path": item.relative_path, "sha256": item.sha256, "size_bytes": item.size_bytes,
        } for item in protected]
        module = next(item for item in protected if item.relative_path.endswith("__init__.py"))
        payload["resolved_module_paths"] = [{
            "module_name": "mlx_lm", "resolved_path": str(source / module.relative_path), "sha256": module.sha256,
        }]
        if run.condition is not OverheadCondition.A:
            environment = {entry["name"]: entry for entry in payload["instrumentation_environment"]}
            environment["PAPER1_MEI_RUN_ID"]["value"] = run.run_id
            environment["PAPER1_MEI_SERVER_INSTANCE_ID"]["value"] = run.run_id
            environment["PAPER1_MEI_STAGING_DIR"]["value"] = str(stage / "engine")
        engine = None
        if run.condition is OverheadCondition.C:
            engine = stage / "engine"
            engine.mkdir()
            environment = {entry["name"]: entry for entry in payload["instrumentation_environment"]}
            fixture = complete_fixture()
            rows = collection.rows
            selected = set(list(range(8)) + list(range(16, 24)))
            by_uid = dict(zip(list(range(8)) + list(range(16, 24)), rows, strict=True))
            instance = environment["PAPER1_MEI_SERVER_INSTANCE_ID"]["value"]
            events = []
            for event in fixture["events"]:
                uid = event.engine_uid
                if uid is None and event.attempt_id is not None:
                    uid = int(event.attempt_id.split("-")[-1])
                if event.kind == "ADMISSION_SNAPSHOT":
                    if not set(event.payload["active_uids"]) <= selected:
                        continue
                elif uid not in selected:
                    continue
                event_payload = dict(event.payload)
                if event.kind == "GENERATION_FINISHED":
                    event_payload["raw_generation_token_count"] = 3
                elif event.kind == "HTTP_STREAM_FINISHED":
                    event_payload["emitted_completion_tokens"] = 3
                elif event.kind in {"FRONTEND_SUBMITTED", "ENGINE_ENQUEUED"}:
                    event_payload["prompt_hash"] = by_uid[uid].prompt_sha256
                events.append(_event_to_dict(replace(
                    event, run_id=run.run_id, server_instance_id=instance,
                    server_request_id=by_uid[uid].response_id if uid is not None else None,
                    payload=event_payload,
                )))
            joins = []
            for uid in list(range(8)) + list(range(16, 24)):
                join = dict(fixture["joins"][uid])
                join.update(run_id=run.run_id, server_instance_id=instance,
                            harness_request_id=by_uid[uid].pair_key, server_request_id=by_uid[uid].response_id)
                joins.append(join)
            health = dict(fixture["execution"]["recorder_health"])
            health.update(event_count=len(events), join_count=16, attempt_count=16, epoch_count=1,
                          instrumentation_version="mlx-int-v1", event_semantics_version="p1-mei-events-v1",
                          event_schema_version="paper1.mlx_engine_events.v1", stop_requested=False,
                          sealed=True, flush_error=None)
            (engine / "events.jsonl").write_bytes(b"".join(
                json.dumps(event).encode() + b"\n" for event in events
            ))
            (engine / "joins.json").write_bytes(json.dumps(joins).encode() + b"\n")
            (engine / "recorder-health.json").write_bytes(json.dumps(health).encode() + b"\n")
        bundle = publish_condition_bundle(
            preparation=prepared, collection=collection, execution=ConditionExecution.from_payload(payload),
            client_staging=client, engine_staging=engine,
            condition_bundle_dir=Path(prepared.paths["condition_bundle_root"]) / run.run_id,
        )
        bundle_digests[run.run_id] = bundle.condition_bundle_manifest_sha256
        if run.condition is OverheadCondition.C:
            report = validate_overhead_condition_bundle(bundle.path, report_root)
            assert report.status == "OVERHEAD_CONDITION_VERIFIED", report.reasons
            c_digests[run.run_id] = sha256(
                (report_root / f"{run.run_id}-condition-validation.json").read_bytes()
            ).hexdigest()
    refs = tuple(LifecycleConditionRef(
        run_id=run.run_id, block_index=run.block_index, order_position=run.order_position,
        condition=run.condition,
        state=LifecycleState.C_VALIDATED if run.condition is OverheadCondition.C else LifecycleState.BUNDLE_PUBLISHED,
        condition_bundle=f"live/condition-bundles/{run.run_id}",
        condition_bundle_manifest_sha256=bundle_digests[run.run_id],
        c_validation_report=(f"reports/{run.run_id}-condition-validation.json" if run.condition is OverheadCondition.C else None),
        c_validation_report_sha256=(c_digests[run.run_id] if run.condition is OverheadCondition.C else None),
    ) for run in prepared.plan.runs)
    manifest_sha = sha256((Path(prepared.paths["prepared_root"]) / "manifest.json").read_bytes()).hexdigest()
    final_power = PowerSample.from_payload(payload["power_samples"][-1])
    record = LifecycleRecord(
        LifecycleRecord.schema, prepared.study_id, manifest_sha, datetime.now(UTC), datetime.now(UTC),
        "COMPLETE", refs, 18, 18, 17, 0, 0, 0, (), final_power, True, True, False,
    )
    lifecycle = Path(prepared.paths["lifecycle_root"]) / "finalized.json"
    lifecycle.write_bytes(record.to_json_bytes())
    return lifecycle


# Break caught: selecting only trusted caller-supplied rows instead of reloading
# all lifecycle-bound bundles lets stale/swapped evidence reach Task 3 metrics.
async def test_complete_lifecycle_reloads_all_evidence_and_reaches_task_three(prepared, tmp_path, monkeypatch) -> None:
    lifecycle = await _publish_finalized_fixture(prepared)
    calls = []
    real_analysis = aggregate.analyze_overhead_study
    monkeypatch.setattr(aggregate, "analyze_overhead_study", lambda evidence: calls.append(evidence) or real_analysis(evidence))
    manifest = Path(prepared[1].paths["prepared_root"]) / "manifest.json"
    staged = aggregate.stage_independent_overhead_report(
        manifest, lifecycle, Path(prepared[1].paths["staging_root"]) / "aggregate-staging"
    )

    assert staged.report.status == "ACCEPTED"
    assert len(staged.report.condition_bundle_manifest_sha256) == 18
    assert len(staged.report.c_validation_report_sha256) == 6
    assert len(staged.report.condition_metrics) == 18
    assert len(staged.report.metric_decisions) == 2
    assert len(calls) == 1
    verified = aggregate.verify_staged_overhead_report(
        staged, manifest_path=manifest, lifecycle_record_path=lifecycle
    )
    published = aggregate.publish_verified_overhead_report(verified, Path(prepared[1].paths["report_root"]))
    assert published.status == "ACCEPTED"


# Break caught: malformed, missing, swapped, stale, or token-divergent retained
# evidence must never yield a metric decision, even if other runs are complete.
@pytest.mark.parametrize("attack", ["lifecycle", "bundle", "c_report", "tokens"])
async def test_retained_evidence_attacks_short_circuit_without_metrics(prepared, tmp_path, attack) -> None:
    lifecycle = await _publish_finalized_fixture(prepared)
    prepared_manifest = Path(prepared[1].paths["prepared_root"]) / "manifest.json"
    report_root = Path(prepared[1].paths["report_root"])
    first_a = next(run for run in prepared[1].plan.runs if run.condition is OverheadCondition.A)
    if attack == "lifecycle":
        lifecycle.write_bytes(lifecycle.read_bytes() + b" ")
    elif attack == "bundle":
        path = Path(prepared[1].paths["condition_bundle_root"]) / first_a.run_id / "manifest.json"
        path.chmod(0o644)
        path.write_bytes(path.read_bytes() + b" ")
        path.chmod(0o444)
    elif attack == "c_report":
        reports = sorted(report_root.glob("*-condition-validation.json"))
        reports[0].chmod(0o644)
        reports[0].write_bytes(reports[1].read_bytes())
        reports[0].chmod(0o444)
    else:
        bundle = Path(prepared[1].paths["condition_bundle_root"]) / first_a.run_id
        rows = [json.loads(line) for line in (bundle / "requests.jsonl").read_bytes().splitlines()]
        rows[4]["input_tokens"] = 63
        rewrite_bundle(type("Bundle", (), {"path": bundle})(), "requests.jsonl", rows)
        record = LifecycleRecord.from_json_bytes(lifecycle.read_bytes())
        refs = list(record.condition_runs)
        refs[0] = replace(refs[0], condition_bundle_manifest_sha256=sha256(
            (bundle / "manifest.json").read_bytes()
        ).hexdigest())
        lifecycle.write_bytes(replace(record, condition_runs=tuple(refs)).to_json_bytes())

    staged = aggregate.stage_independent_overhead_report(
        prepared_manifest, lifecycle,
        Path(prepared[1].paths["staging_root"]) / f"aggregate-{attack}",
    )
    assert staged.report.status == "INVALID_EVIDENCE"
    assert staged.report.condition_metrics == staged.report.metric_decisions == ()
    assert staged.report.condition_bundle_manifest_sha256 == staged.report.c_validation_report_sha256 == ()


def _rebind_lifecycle_digest(lifecycle: Path, run_id: str, bundle: Path) -> None:
    record = LifecycleRecord.from_json_bytes(lifecycle.read_bytes())
    refs = list(record.condition_runs)
    index = next(index for index, ref in enumerate(refs) if ref.run_id == run_id)
    refs[index] = replace(refs[index], condition_bundle_manifest_sha256=sha256(
        (bundle / "manifest.json").read_bytes()
    ).hexdigest())
    lifecycle.write_bytes(replace(record, condition_runs=tuple(refs)).to_json_bytes())


def _resign_bundle(bundle: Path) -> None:
    manifest_path = bundle / "manifest.json"
    manifest_path.chmod(0o644)
    manifest = json.loads(manifest_path.read_bytes())
    for item in manifest["files"]:
        raw = (bundle / item["relative_path"]).read_bytes()
        item["sha256"], item["size_bytes"] = sha256(raw).hexdigest(), len(raw)
    manifest_path.write_bytes(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode() + b"\n")
    manifest_path.chmod(0o444)


def _rewrite_execution(lifecycle: Path, run, prepared, mutate) -> Path:
    bundle = Path(prepared.paths["condition_bundle_root"]) / run.run_id
    path = bundle / "condition-execution.json"
    path.chmod(0o644)
    payload = json.loads(path.read_bytes())
    mutate(payload)
    path.write_bytes(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode() + b"\n")
    path.chmod(0o444)
    _resign_bundle(bundle)
    _rebind_lifecycle_digest(lifecycle, run.run_id, bundle)
    return bundle


# Break caught: a canonical COMPLETE record with unsafe global final state must
# be rejected before any condition statistic, even when all bundles are valid.
@pytest.mark.parametrize("field,value", [
    ("stop_reasons", ("unexpected_stop",)),
    ("no_owned_processes", False),
    ("listener_released", False),
    ("deadline_exhausted", True),
    ("final_power_sample", None),
])
async def test_invalid_complete_lifecycle_short_circuits_before_statistics(
    prepared, monkeypatch, field, value,
) -> None:
    lifecycle = await _publish_finalized_fixture(prepared)
    record = LifecycleRecord.from_json_bytes(lifecycle.read_bytes())
    lifecycle.write_bytes(replace(record, **{field: value}).to_json_bytes())
    monkeypatch.setattr(aggregate, "analyze_overhead_study", lambda evidence: pytest.fail(
        "statistics ran with invalid global lifecycle evidence"))

    staged = aggregate.stage_independent_overhead_report(
        Path(prepared[1].paths["prepared_root"]) / "manifest.json", lifecycle,
        Path(prepared[1].paths["staging_root"]) / "invalid-final-state",
    )
    assert staged.report.status == "INVALID_EVIDENCE"
    assert staged.report.condition_metrics == staged.report.metric_decisions == ()


# Break caught: a well-typed but unsafe or unbound last inner power sample cannot
# authorize the complete-study estimator.
@pytest.mark.parametrize("field,value", [
    ("stage", "FINAL"), ("ac_power", False),
    ("low_power_mode", True), ("thermal_warning", True),
    ("monotonic_ns", 999), ("raw_capture_sha256", "f" * 64),
])
async def test_unsafe_final_power_short_circuits_before_statistics(
    prepared, monkeypatch, field, value,
) -> None:
    lifecycle = await _publish_finalized_fixture(prepared)
    record = LifecycleRecord.from_json_bytes(lifecycle.read_bytes())
    sample = replace(record.final_power_sample, **{field: value})
    lifecycle.write_bytes(replace(record, final_power_sample=sample).to_json_bytes())
    monkeypatch.setattr(aggregate, "analyze_overhead_study", lambda evidence: pytest.fail(
        "statistics ran with unsafe final power evidence"))

    staged = aggregate.stage_independent_overhead_report(
        Path(prepared[1].paths["prepared_root"]) / "manifest.json", lifecycle,
        Path(prepared[1].paths["staging_root"]) / "unsafe-final-power",
    )
    assert staged.report.status == "INVALID_EVIDENCE"
    assert staged.report.condition_metrics == staged.report.metric_decisions == ()


# Break caught: treating null thermal data as false loses the required limitation;
# rejecting null would also violate the existing bounded Mac power policy.
@pytest.mark.parametrize("thermal_warning", [False, None])
async def test_safe_final_power_allows_unknown_thermal_with_limitation(
    prepared, thermal_warning,
) -> None:
    lifecycle = await _publish_finalized_fixture(prepared)
    run = prepared[1].plan.runs[-1]
    _rewrite_execution(lifecycle, run, prepared[1], lambda payload: payload["power_samples"][-1].update(
        thermal_warning=thermal_warning))
    record = LifecycleRecord.from_json_bytes(lifecycle.read_bytes())
    sample = replace(record.final_power_sample, thermal_warning=thermal_warning)
    lifecycle.write_bytes(replace(record, final_power_sample=sample).to_json_bytes())
    staged = aggregate.stage_independent_overhead_report(
        Path(prepared[1].paths["prepared_root"]) / "manifest.json", lifecycle,
        Path(prepared[1].paths["staging_root"]) / "safe-final-power",
    )
    assert staged.report.status == "ACCEPTED"
    assert staged.report.metric_decisions
    if thermal_warning is None:
        assert any("thermal" in note.lower() and "unknown" in note.lower()
                   for note in staged.report.bounded_limitations)


# Break caught: correctly re-signed B/C execution bytes can still carry a
# forged server identity or staging path unless rebound to the exact run.
@pytest.mark.parametrize("condition", [OverheadCondition.B, OverheadCondition.C])
@pytest.mark.parametrize("field,value", [
    ("PAPER1_MEI_SERVER_INSTANCE_ID", "forged-instance"),
    ("PAPER1_MEI_STAGING_DIR", "/forged/staging"),
])
async def test_resigned_instrumentation_environment_is_rebound_before_statistics(
    prepared, monkeypatch, condition, field, value,
) -> None:
    lifecycle = await _publish_finalized_fixture(prepared)
    run = next(run for run in prepared[1].plan.runs if run.condition is condition)

    def mutate(payload):
        values = {entry["name"]: entry for entry in payload["instrumentation_environment"]}
        values[field]["value"] = value

    bundle = _rewrite_execution(lifecycle, run, prepared[1], mutate)
    execution = ConditionExecution.from_json_bytes((bundle / "condition-execution.json").read_bytes())
    assert not aggregate._execution_matches_preparation(execution, prepared[1], run)
    monkeypatch.setattr(aggregate, "analyze_overhead_study", lambda evidence: pytest.fail(
        "statistics ran with a forged instrumentation environment"))
    staged = aggregate.stage_independent_overhead_report(
        Path(prepared[1].paths["prepared_root"]) / "manifest.json", lifecycle,
        Path(prepared[1].paths["staging_root"]) / "forged-environment",
    )
    assert staged.report.status == "INVALID_EVIDENCE"
    assert staged.report.condition_metrics == staged.report.metric_decisions == ()


# Break caught: re-signed producer-time execution provenance must still be
# rebound to the prepared source roots and protected module inventory.
@pytest.mark.parametrize("field", ["source_root", "protected_source_hashes", "resolved_module_paths"])
async def test_resigned_execution_provenance_is_independently_rebound(prepared, tmp_path, field) -> None:
    lifecycle = await _publish_finalized_fixture(prepared)
    run = next(run for run in prepared[1].plan.runs if run.condition is OverheadCondition.B)
    bundle = Path(prepared[1].paths["condition_bundle_root"]) / run.run_id
    path = bundle / "condition-execution.json"
    path.chmod(0o644)
    payload = json.loads(path.read_bytes())
    if field == "source_root":
        payload[field] = "/forged/source"
    elif field == "protected_source_hashes":
        payload[field][0]["sha256"] = "0" * 64
    else:
        payload[field][0]["resolved_path"] = "/forged/source/__init__.py"
    path.write_bytes(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode() + b"\n")
    path.chmod(0o444)
    _resign_bundle(bundle)
    _rebind_lifecycle_digest(lifecycle, run.run_id, bundle)
    staged = aggregate.stage_independent_overhead_report(
        Path(prepared[1].paths["prepared_root"]) / "manifest.json", lifecycle,
        Path(prepared[1].paths["staging_root"]) / f"provenance-{field}",
    )
    assert staged.report.status == "INVALID_EVIDENCE"
    assert staged.report.metric_decisions == ()


# Break caught: setup and measured triples must bind observed token and finish
# evidence; Task 3's measured-only pairing is not enough for the aggregate.
@pytest.mark.parametrize("sequence_index,field,value", [
    (0, "output_tokens_actual", 4), (4, "finish_reason", "length"),
])
async def test_setup_and_measured_pairing_attacks_short_circuit(
    prepared, tmp_path, sequence_index, field, value
) -> None:
    lifecycle = await _publish_finalized_fixture(prepared)
    run = next(run for run in prepared[1].plan.runs if run.condition is OverheadCondition.A)
    bundle = Path(prepared[1].paths["condition_bundle_root"]) / run.run_id
    rows = [json.loads(line) for line in (bundle / "requests.jsonl").read_bytes().splitlines()]
    rows[sequence_index][field] = value
    rewrite_bundle(type("Bundle", (), {"path": bundle})(), "requests.jsonl", rows)
    _rebind_lifecycle_digest(lifecycle, run.run_id, bundle)
    staged = aggregate.stage_independent_overhead_report(
        Path(prepared[1].paths["prepared_root"]) / "manifest.json", lifecycle,
        Path(prepared[1].paths["staging_root"]) / f"pair-{sequence_index}",
    )
    assert staged.report.status == "INVALID_EVIDENCE"
    assert staged.report.condition_metrics == staged.report.metric_decisions == ()


# Break caught: producer-valid execution payloads that do not prove successful
# child exit, cleanup, listener release, or required power history must never
# reach the statistical analyzer.
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("power_samples", []),
        ("cleanup_started", False),
        ("cleanup_complete", False),
        ("listener_released", False),
        ("client_exit_code", 2),
        ("server_exit_code", 9),
    ],
)
async def test_incomplete_execution_integrity_short_circuits_before_statistics(
    prepared, monkeypatch, field, value,
) -> None:
    lifecycle = await _publish_finalized_fixture(prepared)
    run = prepared[1].plan.runs[0]
    _rewrite_execution(lifecycle, run, prepared[1], lambda payload: payload.__setitem__(field, value))
    monkeypatch.setattr(
        aggregate,
        "analyze_overhead_study",
        lambda evidence: pytest.fail("statistics ran before execution integrity validation"),
    )

    staged = aggregate.stage_independent_overhead_report(
        Path(prepared[1].paths["prepared_root"]) / "manifest.json",
        lifecycle,
        Path(prepared[1].paths["staging_root"]) / f"execution-{field}",
    )

    assert staged.report.status == "INVALID_EVIDENCE"
    assert staged.report.condition_metrics == staged.report.metric_decisions == ()


# Break caught: null thermal information is boundedly acceptable, but every
# retained sample still needs positive AC, low-power off, and no positive warning.
@pytest.mark.parametrize(
    ("field", "value"),
    [("ac_power", False), ("low_power_mode", True), ("thermal_warning", True)],
)
async def test_unsafe_power_history_short_circuits_before_statistics(
    prepared, monkeypatch, field, value,
) -> None:
    lifecycle = await _publish_finalized_fixture(prepared)
    run = prepared[1].plan.runs[0]

    def mutate(payload) -> None:
        payload["power_samples"][0][field] = value

    _rewrite_execution(lifecycle, run, prepared[1], mutate)
    monkeypatch.setattr(
        aggregate,
        "analyze_overhead_study",
        lambda evidence: pytest.fail("statistics ran with unsafe power evidence"),
    )
    staged = aggregate.stage_independent_overhead_report(
        Path(prepared[1].paths["prepared_root"]) / "manifest.json",
        lifecycle,
        Path(prepared[1].paths["staging_root"]) / f"power-{field}",
    )

    assert staged.report.status == "INVALID_EVIDENCE"
    assert staged.report.condition_metrics == staged.report.metric_decisions == ()


# Break caught: set-equivalent reordered keys and producer-only stop reasons can
# pass bundle binding, but they are not exact completed-condition accounting.
@pytest.mark.parametrize("attack", ["planned", "attempted", "terminal", "stop"])
async def test_completed_execution_requires_exact_accounting(
    prepared, monkeypatch, attack,
) -> None:
    lifecycle = await _publish_finalized_fixture(prepared)
    run = prepared[1].plan.runs[0]

    def mutate(payload) -> None:
        if attack == "planned":
            payload["planned_pair_keys"] = payload["planned_pair_keys"][1:] + payload["planned_pair_keys"][:1]
        elif attack == "attempted":
            payload["attempted_pair_keys"] = list(reversed(payload["attempted_pair_keys"]))
        elif attack == "terminal":
            payload["terminal_pair_keys"] = list(reversed(payload["terminal_pair_keys"]))
        else:
            payload["stop_reasons"] = ["unexpected_stop"]

    _rewrite_execution(lifecycle, run, prepared[1], mutate)
    monkeypatch.setattr(
        aggregate,
        "analyze_overhead_study",
        lambda evidence: pytest.fail("statistics ran with incomplete accounting"),
    )
    staged = aggregate.stage_independent_overhead_report(
        Path(prepared[1].paths["prepared_root"]) / "manifest.json",
        lifecycle,
        Path(prepared[1].paths["staging_root"]) / f"accounting-{attack}",
    )

    assert staged.report.status == "INVALID_EVIDENCE"
    assert staged.report.condition_metrics == staged.report.metric_decisions == ()


# Break caught: graceful SIGTERM is a frozen A/B server shutdown outcome, not a
# blanket successful server exit for the instrumented C condition.
async def test_server_sigterm_is_allowed_only_for_original_and_patched_off(
    prepared, monkeypatch,
) -> None:
    lifecycle = await _publish_finalized_fixture(prepared)
    for run in prepared[1].plan.runs:
        if run.condition in {OverheadCondition.A, OverheadCondition.B}:
            _rewrite_execution(
                lifecycle,
                run,
                prepared[1],
                lambda payload: payload.__setitem__("server_exit_code", -signal.SIGTERM),
            )

    accepted = aggregate.stage_independent_overhead_report(
        Path(prepared[1].paths["prepared_root"]) / "manifest.json",
        lifecycle,
        Path(prepared[1].paths["staging_root"]) / "ab-sigterm",
    )
    assert accepted.report.status == "ACCEPTED"

    c_run = next(run for run in prepared[1].plan.runs if run.condition is OverheadCondition.C)
    _rewrite_execution(
        lifecycle,
        c_run,
        prepared[1],
        lambda payload: payload.__setitem__("server_exit_code", -signal.SIGTERM),
    )
    monkeypatch.setattr(
        aggregate,
        "analyze_overhead_study",
        lambda evidence: pytest.fail("statistics ran with invalid C server exit"),
    )
    invalid = aggregate.stage_independent_overhead_report(
        Path(prepared[1].paths["prepared_root"]) / "manifest.json",
        lifecycle,
        Path(prepared[1].paths["staging_root"]) / "c-sigterm",
    )
    assert invalid.report.status == "INVALID_EVIDENCE"
    assert invalid.report.condition_metrics == invalid.report.metric_decisions == ()
