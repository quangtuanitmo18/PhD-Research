"""Independent acceptance of real, immutable pilot bundles (no server needed)."""

import hashlib
import importlib
import importlib.util
import json
from datetime import timedelta
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from paper1 import pilot
from paper1.records import RequestStatus
from tests.fakes import PilotTrackingBackend
from tests.test_pilot import fixture_config


@pytest.fixture
def validator():
    def validate(*args):
        assert importlib.util.find_spec("paper1.pilot_validation"), (
            "independent validator is missing"
        )
        return importlib.import_module("paper1.pilot_validation").validate_pilot_bundle(*args)

    return SimpleNamespace(validate_pilot_bundle=validate)


async def bundle(tmp_path, *, smoke=True, partial=False):
    backend = PilotTrackingBackend(
        delay_s=0.011, statuses=[RequestStatus.HTTP_ERROR] * 3 if partial else []
    )
    config = fixture_config(pilot, tmp_path, backend, smoke=smoke)
    result = await pilot.run_pilot(config)
    assert result.run_dir is not None
    return result.run_dir


def json_edit(root, name, edit):
    path = root / name
    value = json.loads(path.read_bytes())
    edit(value)
    path.write_text(json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n")


def parquet_edit(root, name, edit):
    path = root / name
    table = pq.read_table(path)
    rows = table.to_pylist()
    edit(rows)
    pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), path)


def rehash(root):
    files = sorted(
        p for p in root.rglob("*") if p.is_file() and p.name not in {"manifest.json", "SHA256SUMS"}
    )
    (root / "SHA256SUMS").write_text(
        "".join(
            f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(root).as_posix()}\n"
            for p in files
        )
    )

    def inventory(manifest):
        for name, value in manifest["artifact_files"].items():
            if (root / name).is_file():
                value["byte_count"] = (root / name).stat().st_size
        for name, value in manifest["parquet_files"].items():
            value["row_count"] = pq.read_metadata(root / name).num_rows

    json_edit(root, "manifest.json", inventory)


async def test_complete_smoke_is_verified_and_raw_bytes_unchanged(validator, tmp_path):
    root = await bundle(tmp_path)
    before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    result = validator.validate_pilot_bundle(root, tmp_path / "reports")
    assert result.valid and result.status == "SMOKE_VERIFIED", result.reasons
    assert result.report_path.is_file()
    assert result.report_path.is_relative_to(tmp_path / "reports")
    assert before == {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


async def test_full_pilot_requires_reconstructed_warmup(validator, tmp_path):
    root = await bundle(tmp_path, smoke=False)
    result = validator.validate_pilot_bundle(root, tmp_path / "reports")
    assert result.valid and result.status == "PILOT_PIPELINE_VERIFIED", result.reasons


async def test_partial_internally_valid_is_never_promoted(validator, tmp_path):
    root = await bundle(tmp_path, partial=True)
    json_edit(
        root,
        "evidence/execution-summary.json",
        lambda value: value.update(status="SMOKE_COMPLETE_UNVALIDATED"),
    )
    rehash(root)
    result = validator.validate_pilot_bundle(root, tmp_path / "reports")
    assert result.valid and result.status == "PARTIAL", result.reasons


@pytest.mark.parametrize(
    "field,value",
    [
        ("input_tokens", 123),
        ("output_tokens_actual", 9999),
        ("output_tokens_actual", None),
        ("offered_concurrency", 2),
        ("server_queue_ms", 0.0),
        ("admitted_concurrency", 1),
        ("metric_qualification", "QUALIFIED_SERVER"),
        ("client_total_ms", 9000.0),
        ("seed", 29),
        ("client_deadline_met", False),
        ("request_id", "unplanned-request"),
        ("workload_cell_id", "warmup-reference"),
    ],
)
async def test_corrupt_observation_fails_even_with_updated_checksum(
    validator, tmp_path, field, value
):
    root = await bundle(tmp_path)
    parquet_edit(root, "requests.parquet", lambda rows: rows[0].update({field: value}))
    rehash(root)
    result = validator.validate_pilot_bundle(root, tmp_path / "reports")
    assert not result.valid and result.status == "FAILED"


@pytest.mark.parametrize(
    "artifact",
    [
        "protocol.toml",
        "pilot-config.toml",
        "prompt-bank.json",
        "planned-workload.json",
        "environment.json",
    ],
)
async def test_bound_digest_mismatch_fails(validator, tmp_path, artifact):
    root = await bundle(tmp_path)
    path = root / "evidence" / artifact
    path.write_bytes(path.read_bytes() + b"\n")
    rehash(root)
    assert not validator.validate_pilot_bundle(root, tmp_path / "reports").valid


@pytest.mark.parametrize(
    "damage",
    [
        "sha",
        "missing",
        "extra",
        "schema",
        "duplicate_id",
        "duplicate_index",
        "grid",
        "accounting",
        "fabricated",
    ],
)
async def test_structural_corruption_fails(validator, tmp_path, damage):
    root = await bundle(tmp_path)
    if damage == "sha":
        path = root / "evidence/environment.json"
        path.write_bytes(path.read_bytes() + b" ")
    elif damage == "missing":
        (root / "evidence/environment.json").unlink()
    elif damage == "extra":
        (root / "extra.txt").write_text("extra")
    elif damage == "schema":
        table = pq.read_table(root / "requests.parquet")
        pq.write_table(table.append_column("extra", pa.array([1] * 12)), root / "requests.parquet")
    elif damage in {"duplicate_id", "duplicate_index", "grid"}:
        field = {
            "duplicate_id": "request_id",
            "duplicate_index": "sequence_index",
            "grid": "input_tokens",
        }[damage]
        json_edit(
            root,
            "evidence/planned-workload.json",
            lambda rows: rows[1].update({field: rows[0][field] if damage != "grid" else 65}),
        )
    elif damage == "accounting":
        json_edit(
            root,
            "evidence/execution-summary.json",
            lambda value: value.update(undispatched_measurement=1),
        )
    elif damage == "fabricated":
        json_edit(
            root,
            "evidence/execution-summary.json",
            lambda value: value.update(
                measurement_request_ids=value["measurement_request_ids"][:-1],
                attempted_measurement=11,
                undispatched_measurement=1,
            ),
        )
    if damage != "sha":
        rehash(root)
    assert not validator.validate_pilot_bundle(root, tmp_path / "reports").valid


async def test_producer_success_cannot_replace_warmup(validator, tmp_path):
    root = await bundle(tmp_path, smoke=False)
    parquet_edit(
        root,
        "requests.parquet",
        lambda rows: rows[199].update(
            client_ttft_ms=9.0, client_first_token_ns=rows[199]["client_send_ns"] + 9_000_000
        ),
    )

    # Corrupt a majority of the final block, leaving all clocks internally consistent.
    def unstable(rows):
        for row in rows[180:200]:
            row.update(
                client_ttft_ms=9.0,
                client_total_ms=10.0,
                client_first_token_ns=row["client_send_ns"] + 9_000_000,
                client_received_ns=row["client_send_ns"] + 10_000_000,
            )

    parquet_edit(root, "requests.parquet", unstable)
    rehash(root)
    assert not validator.validate_pilot_bundle(root, tmp_path / "reports").valid


async def test_report_destination_cannot_be_inside_bundle_or_overwrite(validator, tmp_path):
    root = await bundle(tmp_path)
    with pytest.raises(ValueError, match="outside"):
        validator.validate_pilot_bundle(root, root / "evidence")
    result = validator.validate_pilot_bundle(root, tmp_path / "reports")
    original = result.report_path.read_bytes()
    with pytest.raises(FileExistsError):
        validator.validate_pilot_bundle(root, tmp_path / "reports")
    assert result.report_path.read_bytes() == original


@pytest.mark.parametrize("damage", ["grid", "missing_warmup", "warmup_counted_measurement"])
async def test_full_grid_and_warmup_phase_are_required(validator, tmp_path, damage):
    root = await bundle(tmp_path, smoke=False)
    if damage == "grid":
        json_edit(root, "evidence/planned-workload.json", lambda plan: plan.pop())
    elif damage == "missing_warmup":
        parquet_edit(root, "requests.parquet", lambda rows: rows.__delitem__(slice(0, 200)))
        json_edit(
            root,
            "evidence/execution-summary.json",
            lambda value: value.update(warmup_attempted=0, warmup_request_ids=[]),
        )

        def no_warmup(rows):
            workload = json.loads(rows[0]["workload_config_json"])
            workload["phase_counts"]["warmup_attempted"] = 0
            rows[0]["workload_config_json"] = json.dumps(workload)

        parquet_edit(root, "run.parquet", no_warmup)
    else:
        json_edit(
            root,
            "evidence/execution-summary.json",
            lambda value: value.update(attempted_measurement=440),
        )
    rehash(root)
    result = validator.validate_pilot_bundle(root, tmp_path / "reports")
    assert not result.valid and result.status == "FAILED", result


@pytest.mark.parametrize(
    "field,value",
    [
        ("warmup_policy_json", "{}"),
        ("serving_config_json", '{"prompt_cache_size":0,"temperature":1}'),
    ],
)
async def test_run_policy_cannot_contradict_approved_settings(validator, tmp_path, field, value):
    root = await bundle(tmp_path)
    parquet_edit(root, "run.parquet", lambda rows: rows[0].update({field: value}))
    if field == "serving_config_json":
        json_edit(root, "evidence/environment.json", lambda env: env.update({field: value}))

        def update_digest(rows):
            digests = json.loads(rows[0]["checksums_json"])
            digests["environment.json"] = hashlib.sha256(
                (root / "evidence/environment.json").read_bytes()
            ).hexdigest()
            workload = json.loads(rows[0]["workload_config_json"])
            workload["digests"] = digests
            rows[0].update(
                checksums_json=json.dumps(digests), workload_config_json=json.dumps(workload)
            )

        parquet_edit(root, "run.parquet", update_digest)
    rehash(root)
    assert not validator.validate_pilot_bundle(root, tmp_path / "reports").valid


@pytest.mark.parametrize("damage", ["missing_start", "missing_end", "outside_run"])
async def test_measurement_utc_window_is_complete_and_within_run(validator, tmp_path, damage):
    root = await bundle(tmp_path)

    def damage_window(rows):
        row = rows[0]
        if damage == "missing_start":
            row["measurement_window_start_at"] = None
        elif damage == "missing_end":
            row["measurement_window_end_at"] = None
        else:
            row["measurement_window_start_at"] = row["started_at"] - timedelta(seconds=1)

    parquet_edit(root, "run.parquet", damage_window)
    rehash(root)
    assert not validator.validate_pilot_bundle(root, tmp_path / "reports").valid


def reconcile_observations(root):
    rows = pq.read_table(root / "requests.parquet").to_pylist()
    counts = {
        "attempted_measurement": len(rows),
        "completed_measurement": sum(row["request_status"] == "COMPLETED" for row in rows),
        "undispatched_measurement": 12 - len(rows),
    }
    json_edit(
        root,
        "evidence/execution-summary.json",
        lambda summary: summary.update(
            **counts, measurement_request_ids=[row["request_id"] for row in rows]
        ),
    )

    def update_counts(runs):
        workload = json.loads(runs[0]["workload_config_json"])
        workload["phase_counts"].update(counts)
        runs[0]["workload_config_json"] = json.dumps(workload)

    parquet_edit(root, "run.parquet", update_counts)
    rehash(root)


@pytest.mark.parametrize("at_end", [False, True])
async def test_consecutive_failure_stop_is_independently_enforced(validator, tmp_path, at_end):
    root = await bundle(tmp_path)

    def failures(rows):
        for row in rows[-3:] if at_end else rows[:3]:
            row.update(request_status="HTTP_ERROR", censored=True, client_deadline_met=False)

    parquet_edit(root, "requests.parquet", failures)
    reconcile_observations(root)
    result = validator.validate_pilot_bundle(root, tmp_path / "reports")
    assert result.status == ("PARTIAL" if at_end else "FAILED"), result
    assert result.valid is at_end


@pytest.mark.parametrize("policy", ["request_timeout", "run_timeout"])
@pytest.mark.parametrize("terminal_timeout", [False, True])
async def test_observable_time_limits_prevent_verification(
    validator, tmp_path, policy, terminal_timeout
):
    root = await bundle(tmp_path)

    def over_limit(rows):
        if terminal_timeout:
            rows.pop()
        if policy == "request_timeout":
            rows[-1].update(
                client_received_ns=rows[-1]["client_send_ns"] + 130_000_000_000,
                client_total_ms=130_000.0,
                client_deadline_met=False,
            )
        else:
            # Keep all individual durations/order consistent while exceeding 45 minutes.
            for row in rows[1:]:
                for clock in ("client_send_ns", "client_first_token_ns", "client_received_ns"):
                    row[clock] += 3_000_000_000_000
        if terminal_timeout:
            rows[-1].update(request_status="TIMED_OUT", censored=True, client_deadline_met=False)
            if policy == "run_timeout":
                # A terminal timeout can cross the bound, but dispatches cannot start after it.
                for row in rows[1:]:
                    for clock in ("client_send_ns", "client_first_token_ns", "client_received_ns"):
                        row[clock] -= 3_000_000_000_000
                shift = rows[0]["client_send_ns"] + 2_699_999_000_000 - rows[-1]["client_send_ns"]
                for clock in ("client_send_ns", "client_first_token_ns", "client_received_ns"):
                    rows[-1][clock] += shift

    parquet_edit(root, "requests.parquet", over_limit)
    reconcile_observations(root)
    result = validator.validate_pilot_bundle(root, tmp_path / "reports")
    assert result.status == ("PARTIAL" if terminal_timeout else "FAILED"), result
    assert result.valid is terminal_timeout


@pytest.mark.parametrize("policy", ["request_timeout", "run_timeout", "failure_reset"])
async def test_observable_policy_boundaries_do_not_reject_legal_runs(validator, tmp_path, policy):
    root = await bundle(tmp_path)

    def at_limit(rows):
        if policy == "request_timeout":
            rows[-1].update(
                client_received_ns=rows[-1]["client_send_ns"] + 120_000_000_000,
                client_total_ms=120_000.0,
                client_deadline_met=False,
            )
        elif policy == "run_timeout":
            shift = rows[0]["client_send_ns"] + 2_700_000_000_000 - rows[-1]["client_received_ns"]
            for clock in ("client_send_ns", "client_first_token_ns", "client_received_ns"):
                rows[-1][clock] += shift
        else:
            for index in (0, 1, 3, 4):
                rows[index].update(
                    request_status="HTTP_ERROR", censored=True, client_deadline_met=False
                )

    parquet_edit(root, "requests.parquet", at_limit)
    reconcile_observations(root)
    result = validator.validate_pilot_bundle(root, tmp_path / "reports")
    assert result.valid and result.status == "SMOKE_VERIFIED", result


async def test_incomplete_bundle_cannot_hide_over_timeout_completion(validator, tmp_path):
    root = await bundle(tmp_path)

    def over_limit(rows):
        rows.pop()
        rows[-1].update(
            client_received_ns=rows[-1]["client_send_ns"] + 130_000_000_000,
            client_total_ms=130_000.0,
            client_deadline_met=False,
        )

    parquet_edit(root, "requests.parquet", over_limit)
    reconcile_observations(root)
    result = validator.validate_pilot_bundle(root, tmp_path / "reports")
    assert not result.valid and result.status == "FAILED", result


async def test_fully_attempted_run_over_time_is_not_a_valid_partial(validator, tmp_path):
    root = await bundle(tmp_path)

    def over_limit(rows):
        shift = rows[0]["client_send_ns"] + 2_699_999_000_000 - rows[-1]["client_send_ns"]
        for clock in ("client_send_ns", "client_first_token_ns", "client_received_ns"):
            rows[-1][clock] += shift
        rows[-1].update(request_status="TIMED_OUT", censored=True, client_deadline_met=False)

    parquet_edit(root, "requests.parquet", over_limit)
    reconcile_observations(root)
    result = validator.validate_pilot_bundle(root, tmp_path / "reports")
    assert not result.valid and result.status == "FAILED", result
