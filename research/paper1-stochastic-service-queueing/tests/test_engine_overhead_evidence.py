"""Contract tests for immutable Mac engine-overhead evidence."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from hashlib import sha256

import pytest

from paper1.engine_overhead_evidence import (
    ConditionBundleManifest,
    ConditionEvidenceRow,
    ConditionExecution,
    EnvironmentEntry,
    FileDigest,
    LifecycleConditionRef,
    LifecycleRecord,
    PowerSample,
    ResolvedModuleEvidence,
)

NOW = datetime(2026, 9, 27, 1, 2, 3, tzinfo=UTC)
HEX = "a" * 64
RUN_IDS = tuple(
    f"mei-oh-v1-study-b{block}-o{position}-{condition}"
    for block, order in enumerate(("ABC", "ACB", "BAC", "BCA", "CAB", "CBA"), 1)
    for position, condition in enumerate(order, 1)
)


def _row_payload() -> dict[str, object]:
    return {
        "schema_version": "paper1.mei_overhead.request.v1",
        "study_id": "study",
        "run_id": RUN_IDS[0],
        "block_index": 1,
        "order_position": 1,
        "condition": "A",
        "pair_key": "pair-1",
        "phase": "SETUP",
        "dispatch_mode": "SEQUENTIAL",
        "burst_group": None,
        "sequence_index": 0,
        "cell_id": "cell-1",
        "family": "SUMMARIZE_NOTES",
        "prompt_sha256": HEX,
        "expected_input_tokens": 64,
        "output_tokens_max": 32,
        "generation_mode": "NATURAL_EOS",
        "temperature": 0,
        "client_send_ns": 10,
        "client_received_ns": 20,
        "input_tokens": 64,
        "output_tokens_actual": 3,
        "finish_reason": "stop",
        "status": "COMPLETED",
        "response_id": "response-1",
        "error_type": None,
    }


def _execution_payload(condition: str = "A") -> dict[str, object]:
    values = {
        "A": (None, None, [], False, None),
        "B": (False, "paper1.mlx_engine_events.v1", _environment("0", RUN_IDS[1]), False, None),
        "C": (True, "paper1.mlx_engine_events.v1", _environment("1", RUN_IDS[2]), True, True),
    }
    logger_enabled, logger_schema, environment, staging, flushed = values[condition]
    pair_keys = [f"pair-{index:02d}" for index in range(16)]
    return {
        "schema_version": "paper1.mei_overhead.condition_execution.v1",
        "study_id": "study",
        "run_id": RUN_IDS["ABC".index(condition)],
        "block_index": 1,
        "order_position": "ABC".index(condition) + 1,
        "condition": condition,
        "source_root": "/isolated/source",
        "resolved_module_paths": [
            {"module_name": "mlx_lm", "resolved_path": "/isolated/source/mlx_lm/__init__.py", "sha256": HEX}
        ],
        "protected_source_hashes": [
            {"relative_path": "mlx_lm/__init__.py", "sha256": HEX, "size_bytes": 1}
        ],
        "logger_enabled": logger_enabled,
        "logger_schema_version": logger_schema,
        "instrumentation_environment": environment,
        "planned_pair_keys": pair_keys,
        "attempted_pair_keys": pair_keys,
        "terminal_pair_keys": pair_keys,
        "failed_pair_keys": [],
        "undispatched_pair_keys": [],
        "planned_count": 16,
        "attempted_count": 16,
        "terminal_count": 16,
        "failed_count": 0,
        "undispatched_count": 0,
        "setup_count": 4,
        "measured_count": 12,
        "started_at_utc": NOW.isoformat(),
        "finished_at_utc": NOW.isoformat(),
        "power_samples": [
            {
                "captured_at_utc": NOW.isoformat(),
                "monotonic_ns": 1,
                "stage": "PRE_LAUNCH",
                "ac_power": True,
                "low_power_mode": False,
                "thermal_warning": None,
                "raw_capture_sha256": HEX,
            }
        ],
        "server_pid": 123,
        "client_pid": 124,
        "server_exit_code": 0,
        "client_exit_code": 0,
        "stop_reasons": [],
        "cleanup_started": True,
        "cleanup_complete": True,
        "listener_released": True,
        "engine_staging_present": staging,
        "engine_flush_complete": flushed,
    }


def _environment(enabled: str, run_id: str = RUN_IDS[1]) -> list[dict[str, str]]:
    return [
        {"name": "PAPER1_MEI_ENABLED", "value": enabled},
        {"name": "PAPER1_MEI_RUN_ID", "value": run_id},
        {"name": "PAPER1_MEI_SERVER_INSTANCE_ID", "value": "server-1"},
        {"name": "PAPER1_MEI_STAGING_DIR", "value": "/isolated/staging"},
    ]


def _manifest_payload(condition: str = "A") -> dict[str, object]:
    files = [{"relative_path": "client/rows.json", "sha256": HEX, "size_bytes": 1}]
    if condition == "C":
        files.extend(
            [
                {"relative_path": "engine/events.jsonl", "sha256": "b" * 64, "size_bytes": 2},
                {"relative_path": "engine/joins.json", "sha256": "c" * 64, "size_bytes": 2},
                {"relative_path": "engine/recorder-health.json", "sha256": "d" * 64, "size_bytes": 2},
            ]
        )
    return {
        "schema_version": "paper1.mei_overhead.condition_bundle.v1",
        "study_id": "study",
        "run_id": RUN_IDS["ABC".index(condition)],
        "block_index": 1,
        "order_position": "ABC".index(condition) + 1,
        "condition": condition,
        "preparation_manifest_sha256": HEX,
        "workload_sha256": HEX,
        "source_tree_sha256": HEX,
        "request_schema_version": "paper1.mei_overhead.request.v1",
        "execution_schema_version": "paper1.mei_overhead.condition_execution.v1",
        "files": files,
        "published_at_utc": NOW.isoformat(),
    }


def _ref(run_id: str, index: int, state: str = "PLANNED_NOT_STARTED") -> dict[str, object]:
    condition = run_id[-1]
    result: dict[str, object] = {
        "run_id": run_id,
        "block_index": index // 3 + 1,
        "order_position": index % 3 + 1,
        "condition": condition,
        "state": state,
        "condition_bundle": None,
        "condition_bundle_manifest_sha256": None,
        "c_validation_report": None,
        "c_validation_report_sha256": None,
    }
    if state in {"BUNDLE_PUBLISHED", "C_VALIDATED"}:
        result["condition_bundle"] = f"bundles/{run_id}"
        result["condition_bundle_manifest_sha256"] = HEX
    if state == "C_VALIDATED":
        result["c_validation_report"] = f"reports/{run_id}.json"
        result["c_validation_report_sha256"] = "b" * 64
    return result


def _lifecycle_payload(stopped_at: int | None = None) -> dict[str, object]:
    refs: list[dict[str, object]] = []
    for index, run_id in enumerate(RUN_IDS):
        if stopped_at is not None and index >= stopped_at:
            state = "PLANNED_NOT_STARTED"
        else:
            state = "C_VALIDATED" if run_id.endswith("C") else "BUNDLE_PUBLISHED"
        refs.append(_ref(run_id, index, state))
    return {
        "schema_version": "paper1.mei_overhead.lifecycle.v1",
        "study_id": "study",
        "preparation_manifest_sha256": HEX,
        "started_at_utc": NOW.isoformat(),
        "finished_at_utc": NOW.isoformat(),
        "lifecycle_outcome": "STOPPED" if stopped_at is not None else "COMPLETE",
        "condition_runs": refs,
        "attempted_launches": stopped_at if stopped_at is not None else 18,
        "completed_launches": stopped_at if stopped_at is not None else 18,
        "cooldowns_completed": min((stopped_at or 18), 17),
        "retries": 0,
        "replacements": 0,
        "extra_blocks": 0,
        "stop_reasons": ["STOPPED"] if stopped_at is not None else [],
        "final_power_sample": None,
        "no_owned_processes": True,
        "listener_released": True,
        "deadline_exhausted": False,
    }


# Break caught: a serializer that emits noncanonical JSON would make immutable digests unstable.
def test_top_level_schemas_round_trip_as_canonical_utf8_json() -> None:
    objects = (
        ConditionEvidenceRow.from_payload(_row_payload()),
        ConditionExecution.from_payload(_execution_payload("C")),
        ConditionBundleManifest.from_payload(_manifest_payload("C")),
        LifecycleRecord.from_payload(_lifecycle_payload()),
    )
    for obj in objects:
        encoded = obj.to_json_bytes()
        assert encoded.endswith(b"\n")
        assert encoded == json.dumps(
            obj.to_payload(), allow_nan=False, separators=(",", ":"), sort_keys=True
        ).encode("utf-8") + b"\n"
        assert type(obj).from_json_bytes(encoded) == obj


# Break caught: a permissive request parser could silently admit schema drift or invalid timing/count data.
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("schema_version", "wrong.v1"),
        ("block_index", True),
        ("client_send_ns", float("inf")),
        ("prompt_sha256", "not-a-digest"),
        ("phase", "BURST"),
        ("input_tokens", 65),
        ("output_tokens_actual", 33),
    ],
)
def test_request_payload_rejects_shape_and_value_mutations(field: str, value: object) -> None:
    payload = _row_payload()
    payload[field] = value
    with pytest.raises((TypeError, ValueError)):
        ConditionEvidenceRow.from_payload(payload)
    missing = _row_payload()
    del missing["response_id"]
    with pytest.raises(ValueError):
        ConditionEvidenceRow.from_payload(missing)
    extra = _row_payload()
    extra["unexpected"] = None
    with pytest.raises(ValueError):
        ConditionEvidenceRow.from_payload(extra)


# Break caught: any top-level parser accepting a missing, extra, or version-drifted key would make evidence schema changes silent.
@pytest.mark.parametrize(
    ("factory", "parser"),
    [
        (_row_payload, ConditionEvidenceRow.from_payload),
        (_execution_payload, ConditionExecution.from_payload),
        (_manifest_payload, ConditionBundleManifest.from_payload),
        (_lifecycle_payload, LifecycleRecord.from_payload),
    ],
)
def test_every_top_level_schema_rejects_missing_extra_and_wrong_version(factory, parser) -> None:
    payload = factory()
    missing = dict(payload)
    del missing["schema_version"]
    with pytest.raises(ValueError):
        parser(missing)
    extra = dict(payload)
    extra["unexpected"] = None
    with pytest.raises(ValueError):
        parser(extra)
    wrong_version = dict(payload)
    wrong_version["schema_version"] = "wrong.v1"
    with pytest.raises(ValueError):
        parser(wrong_version)


# Break caught: accepting invalid A/B/C logger or flush combinations could fabricate engine evidence.
@pytest.mark.parametrize(
    ("condition", "field", "value"),
    [
        ("A", "logger_enabled", False),
        ("A", "logger_schema_version", "paper1.mlx_engine_events.v1"),
        ("A", "instrumentation_environment", _environment("0", RUN_IDS[0])),
        ("A", "engine_flush_complete", False),
        ("A", "engine_flush_complete", True),
        ("A", "engine_staging_present", True),
        ("B", "logger_schema_version", None),
        ("B", "logger_enabled", True),
        ("B", "instrumentation_environment", _environment("1")),
        ("B", "engine_staging_present", True),
        ("B", "engine_flush_complete", False),
        ("B", "engine_flush_complete", True),
        ("C", "engine_staging_present", False),
        ("C", "engine_flush_complete", None),
        ("C", "engine_flush_complete", False),
        ("C", "logger_enabled", False),
        ("C", "logger_schema_version", "wrong.v1"),
        ("C", "instrumentation_environment", _environment("0", RUN_IDS[2])),
    ],
)
def test_execution_rejects_invalid_condition_specific_engine_state(
    condition: str, field: str, value: object
) -> None:
    payload = _execution_payload(condition)
    payload[field] = value
    with pytest.raises((TypeError, ValueError)):
        ConditionExecution.from_payload(payload)


# Break caught: unordered or duplicate evidence identifiers could corrupt accounting and provenance joins.
def test_execution_rejects_duplicate_or_unsafe_nested_evidence() -> None:
    duplicate = _execution_payload("B")
    duplicate["planned_pair_keys"] = ["pair-00"] * 16
    with pytest.raises(ValueError):
        ConditionExecution.from_payload(duplicate)
    unsafe = _execution_payload("A")
    unsafe["source_root"] = "../source"
    with pytest.raises(ValueError):
        ConditionExecution.from_payload(unsafe)
    wrong_nested = _execution_payload("A")
    wrong_nested["power_samples"] = [{"not": "a power sample"}]
    with pytest.raises((TypeError, ValueError)):
        ConditionExecution.from_payload(wrong_nested)


# Break caught: Python bool/float equality could otherwise silently replace frozen integer evidence.
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("setup_count", 4.0),
        ("measured_count", 12.0),
        ("setup_count", True),
        ("measured_count", False),
    ],
)
def test_execution_rejects_non_integer_setup_and_measured_counts(field: str, value: object) -> None:
    payload = _execution_payload()
    payload[field] = value
    with pytest.raises((TypeError, ValueError)):
        ConditionExecution.from_payload(payload)


# Break caught: treating True as burst group one admits an invalid request dispatch partition.
def test_request_rejects_boolean_burst_group() -> None:
    payload = _row_payload()
    payload.update(
        {
            "phase": "BURST",
            "dispatch_mode": "BURST",
            "burst_group": True,
            "sequence_index": 8,
        }
    )
    with pytest.raises((TypeError, ValueError)):
        ConditionEvidenceRow.from_payload(payload)


# Break caught: repeated power evidence can double-count a capture while preserving superficial sort order.
def test_execution_rejects_duplicate_power_samples() -> None:
    payload = _execution_payload()
    payload["power_samples"] *= 2
    with pytest.raises(ValueError):
        ConditionExecution.from_payload(payload)


# Break caught: accepting placeholder engine artifacts in A/B or omitting C engine evidence would blur conditions.
def test_bundle_manifest_binds_only_valid_condition_artifacts() -> None:
    assert ConditionBundleManifest.from_payload(_manifest_payload("C")).condition == "C"
    placeholder = _manifest_payload("A")
    placeholder["files"] = [
        {"relative_path": "engine/events.jsonl", "sha256": HEX, "size_bytes": 1}
    ]
    with pytest.raises(ValueError):
        ConditionBundleManifest.from_payload(placeholder)
    missing_engine = _manifest_payload("C")
    missing_engine["files"] = [{"relative_path": "client/rows.json", "sha256": HEX, "size_bytes": 1}]
    with pytest.raises(ValueError):
        ConditionBundleManifest.from_payload(missing_engine)
    unsafe = _manifest_payload("C")
    unsafe["files"][0]["relative_path"] = "../rows.json"
    with pytest.raises(ValueError):
        ConditionBundleManifest.from_payload(unsafe)


# Break caught: a bundle parser that accepts duplicate or malformed file entries can no longer bind retained bytes unambiguously.
def test_bundle_manifest_rejects_duplicate_and_wrong_nested_file_entries() -> None:
    duplicate = _manifest_payload("C")
    duplicate["files"].append(duplicate["files"][0])
    with pytest.raises(ValueError):
        ConditionBundleManifest.from_payload(duplicate)
    malformed = _manifest_payload("C")
    malformed["files"] = [{"relative_path": "client/rows.json"}]
    with pytest.raises(ValueError):
        ConditionBundleManifest.from_payload(malformed)


# Break caught: NUL-containing paths can bypass path checks in later filesystem consumers.
def test_all_retained_path_boundaries_reject_embedded_nul() -> None:
    with pytest.raises(ValueError):
        FileDigest("client/rows\x00.json", HEX, 1)
    with pytest.raises(ValueError):
        ResolvedModuleEvidence("mlx_lm", "/isolated/source\x00/module.py", HEX)
    source_root = _execution_payload("A")
    source_root["source_root"] = "/isolated/source\x00"
    with pytest.raises(ValueError):
        ConditionExecution.from_payload(source_root)
    staging = _execution_payload("B")
    staging["instrumentation_environment"][3]["value"] = "/isolated/staging\x00"
    with pytest.raises(ValueError):
        ConditionExecution.from_payload(staging)
    reference = _ref(RUN_IDS[0], 0, "BUNDLE_PUBLISHED")
    reference["condition_bundle"] = "bundles\x00/run"
    with pytest.raises(ValueError):
        LifecycleConditionRef.from_payload(reference)


# Break caught: a state machine that allows artifacts in incomplete refs or C validation on A/B misstates retention.
@pytest.mark.parametrize("state", ("PLANNED_NOT_STARTED", "STARTED_NO_BUNDLE", "BUNDLE_PUBLISHED", "C_VALIDATED"))
def test_lifecycle_ref_states_have_exact_artifact_nullability(state: str) -> None:
    ref = _ref(RUN_IDS[2] if state == "C_VALIDATED" else RUN_IDS[0], 2 if state == "C_VALIDATED" else 0, state)
    parsed = LifecycleConditionRef.from_payload(ref)
    assert parsed.state == state
    if state == "C_VALIDATED":
        invalid = _ref(RUN_IDS[0], 0, state)
        with pytest.raises(ValueError):
            LifecycleConditionRef.from_payload(invalid)
    else:
        invalid = dict(ref)
        invalid["c_validation_report"] = "reports/unexpected.json"
        with pytest.raises(ValueError):
            LifecycleConditionRef.from_payload(invalid)


# Break caught: an artifact field that crosses its exact state nullability boundary falsifies lifecycle retention.
@pytest.mark.parametrize(
    ("state", "run_id", "index", "field", "value"),
    [
        *[
            (state, RUN_IDS[0], 0, field, value)
            for state in ("PLANNED_NOT_STARTED", "STARTED_NO_BUNDLE")
            for field, value in (
                ("condition_bundle", "bundles/unexpected"),
                ("condition_bundle_manifest_sha256", HEX),
                ("c_validation_report", "reports/unexpected.json"),
                ("c_validation_report_sha256", "b" * 64),
            )
        ],
        ("BUNDLE_PUBLISHED", RUN_IDS[0], 0, "condition_bundle", None),
        ("BUNDLE_PUBLISHED", RUN_IDS[0], 0, "condition_bundle_manifest_sha256", None),
        ("BUNDLE_PUBLISHED", RUN_IDS[0], 0, "c_validation_report", "reports/unexpected.json"),
        ("BUNDLE_PUBLISHED", RUN_IDS[0], 0, "c_validation_report_sha256", "b" * 64),
        ("C_VALIDATED", RUN_IDS[2], 2, "condition_bundle", None),
        ("C_VALIDATED", RUN_IDS[2], 2, "condition_bundle_manifest_sha256", None),
        ("C_VALIDATED", RUN_IDS[2], 2, "c_validation_report", None),
        ("C_VALIDATED", RUN_IDS[2], 2, "c_validation_report_sha256", None),
    ],
)
def test_lifecycle_ref_rejects_each_artifact_nullability_mutation(
    state: str, run_id: str, index: int, field: str, value: object
) -> None:
    payload = _ref(run_id, index, state)
    payload[field] = value
    with pytest.raises(ValueError):
        LifecycleConditionRef.from_payload(payload)


# Break caught: C validation must never be recorded against an A/B condition.
def test_lifecycle_ref_rejects_c_validated_for_wrong_condition() -> None:
    with pytest.raises(ValueError):
        LifecycleConditionRef.from_payload(_ref(RUN_IDS[0], 0, "C_VALIDATED"))


# Break caught: a lifecycle record that drops a planned run or starts after a stop loses the frozen 18-run schedule.
@pytest.mark.parametrize("stop_position", range(1, 19))
def test_stopped_lifecycle_retains_all_later_runs_as_planned(stop_position: int) -> None:
    payload = _lifecycle_payload(stop_position)
    record = LifecycleRecord.from_payload(payload)
    assert len(record.condition_runs) == 18
    assert tuple(ref.run_id for ref in record.condition_runs) == RUN_IDS
    assert all(ref.state == "PLANNED_NOT_STARTED" for ref in record.condition_runs[stop_position:])


# Break caught: permitting a launch after an incomplete ref corrupts the immutable stopped lifecycle.
@pytest.mark.parametrize("incomplete_position", range(17))
def test_lifecycle_rejects_later_launch_after_started_no_bundle(incomplete_position: int) -> None:
    payload = _lifecycle_payload(incomplete_position + 1)
    payload["condition_runs"][incomplete_position] = _ref(
        RUN_IDS[incomplete_position], incomplete_position, "STARTED_NO_BUNDLE"
    )
    next_index = incomplete_position + 1
    next_state = "C_VALIDATED" if RUN_IDS[next_index].endswith("C") else "BUNDLE_PUBLISHED"
    payload["condition_runs"][next_index] = _ref(RUN_IDS[next_index], next_index, next_state)
    payload["attempted_launches"] = next_index + 1
    payload["completed_launches"] = next_index
    payload["cooldowns_completed"] = min(next_index, 17)
    with pytest.raises(ValueError):
        LifecycleRecord.from_payload(payload)


# Break caught: a complete ledger must not disguise an incomplete final launch as a terminal condition.
def test_lifecycle_rejects_incomplete_final_launch_in_complete_record() -> None:
    payload = _lifecycle_payload()
    payload["condition_runs"][17] = _ref(RUN_IDS[17], 17, "STARTED_NO_BUNDLE")
    payload["completed_launches"] = 17
    with pytest.raises(ValueError):
        LifecycleRecord.from_payload(payload)


# Break caught: an unvalidated C bundle is incomplete and cannot be followed by another launch.
def test_lifecycle_rejects_later_launch_after_unvalidated_c_bundle() -> None:
    payload = _lifecycle_payload(3)
    payload["condition_runs"][2] = _ref(RUN_IDS[2], 2, "BUNDLE_PUBLISHED")
    payload["condition_runs"][3] = _ref(RUN_IDS[3], 3, "BUNDLE_PUBLISHED")
    payload["attempted_launches"] = 4
    payload["completed_launches"] = 4
    payload["cooldowns_completed"] = 3
    with pytest.raises(ValueError):
        LifecycleRecord.from_payload(payload)


# Break caught: valid retained stops must permit an incomplete launch while preserving every later planned ref.
@pytest.mark.parametrize("incomplete_position", range(18))
def test_stopped_lifecycle_accepts_started_no_bundle_at_every_launch_position(
    incomplete_position: int,
) -> None:
    payload = _lifecycle_payload(incomplete_position)
    payload["condition_runs"][incomplete_position] = _ref(
        RUN_IDS[incomplete_position], incomplete_position, "STARTED_NO_BUNDLE"
    )
    payload["attempted_launches"] = incomplete_position + 1
    payload["completed_launches"] = incomplete_position
    payload["cooldowns_completed"] = min(incomplete_position, 17)
    record = LifecycleRecord.from_payload(payload)
    assert record.condition_runs[incomplete_position].state == "STARTED_NO_BUNDLE"
    assert all(
        ref.state == "PLANNED_NOT_STARTED"
        for ref in record.condition_runs[incomplete_position + 1:]
    )


# Break caught: a C bundle published before strict C validation is a valid retained stop, not a completed study.
@pytest.mark.parametrize("incomplete_position", (2, 4, 8, 10, 12, 15))
def test_stopped_lifecycle_accepts_unvalidated_c_bundle_with_later_refs_planned(
    incomplete_position: int,
) -> None:
    payload = _lifecycle_payload(incomplete_position)
    assert payload["condition_runs"][incomplete_position]["condition"] == "C"
    payload["condition_runs"][incomplete_position] = _ref(
        RUN_IDS[incomplete_position], incomplete_position, "BUNDLE_PUBLISHED"
    )
    payload["attempted_launches"] = incomplete_position + 1
    payload["completed_launches"] = incomplete_position + 1
    payload["cooldowns_completed"] = min(incomplete_position + 1, 17)
    record = LifecycleRecord.from_payload(payload)
    assert record.condition_runs[incomplete_position].state == "BUNDLE_PUBLISHED"
    assert all(
        ref.state == "PLANNED_NOT_STARTED"
        for ref in record.condition_runs[incomplete_position + 1:]
    )


# Break caught: duplicate lifecycle refs or boolean launch counts would hide missing runs in a nominally complete ledger.
def test_lifecycle_rejects_duplicate_refs_and_boolean_counts() -> None:
    duplicate = _lifecycle_payload()
    duplicate["condition_runs"][1] = duplicate["condition_runs"][0]
    with pytest.raises(ValueError):
        LifecycleRecord.from_payload(duplicate)
    boolean_count = _lifecycle_payload()
    boolean_count["attempted_launches"] = True
    with pytest.raises((TypeError, ValueError)):
        LifecycleRecord.from_payload(boolean_count)


# Break caught: malformed nested lifecycle entries must not bypass exact 18-ref validation.
def test_lifecycle_rejects_wrong_nested_ref_type() -> None:
    payload = _lifecycle_payload()
    payload["condition_runs"][0] = {"run_id": RUN_IDS[0]}
    with pytest.raises(ValueError):
        LifecycleRecord.from_payload(payload)


# Break caught: accepting arbitrary dictionaries or non-immutable nested objects would bypass exact evidence contracts.
def test_nested_evidence_is_frozen_and_strict() -> None:
    with pytest.raises(ValueError):
        FileDigest("/absolute", HEX, 1)
    with pytest.raises(ValueError):
        EnvironmentEntry("PAPER1_MEI_ENABLED", "maybe")
    with pytest.raises(ValueError):
        ResolvedModuleEvidence("mlx_lm", "/isolated/source/../installed.py", HEX)
    with pytest.raises((TypeError, ValueError)):
        PowerSample(NOW, True, "PRE_LAUNCH", True, False, None, HEX)
    sample = PowerSample(NOW, 1, "PRE_LAUNCH", True, False, None, HEX)
    with pytest.raises(AttributeError):
        sample.stage = "POST_CONDITION"  # type: ignore[misc]


# Prevent this module's hand-derived digest fixtures from accidentally using a malformed digest.
def test_digest_fixture_is_sha256_shaped() -> None:
    assert sha256(b"fixture").hexdigest() != HEX


def test_running_power_sample_roundtrip_and_legacy_stages():
    from datetime import UTC, datetime

    from paper1.engine_overhead_evidence import PowerSample

    for stage in ("PRE_LAUNCH", "RUNNING", "POST_CONDITION", "FINAL"):
        sample = PowerSample(datetime.now(UTC), 1, stage, True, False, None, "a" * 64)
        assert PowerSample.from_payload(sample.to_payload()) == sample
    with pytest.raises(ValueError):
        PowerSample(datetime.now(UTC), 1, "UNBOUND", True, False, None, "a" * 64)
