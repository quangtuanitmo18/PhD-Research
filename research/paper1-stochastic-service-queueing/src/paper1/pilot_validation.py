"""Read-only, independent acceptance of the frozen WP2-A pilot evidence."""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
import tomllib
from collections import Counter
from dataclasses import asdict, dataclass
from itertools import pairwise
from pathlib import Path
from statistics import median
from typing import Literal

import pyarrow as pa
import pyarrow.parquet as pq

from paper1.arrow_schemas import iteration_schema, request_schema, run_schema
from paper1.pilot_config import PilotConfig, _validate_approved_constants
from paper1.protocol import ProtocolConfig
from paper1.records import RequestRecord, RunRecord

_INPUTS = (64, 256, 1024, 4096)
_CAPS = (32, 128, 512)
_REVISION = "4f83f8f146fdf28b512a06562b671d7af4fab457"


@dataclass(frozen=True, slots=True)
class PilotValidationReport:
    valid: bool
    status: Literal["PILOT_PIPELINE_VERIFIED", "SMOKE_VERIFIED", "PARTIAL", "FAILED"]
    reasons: tuple[str, ...]
    run_id: str
    report_path: Path
    phase: str = "UNKNOWN"
    planned_measurement: int = 0
    attempted_measurement: int = 0
    completed_measurement: int = 0
    undispatched_measurement: int = 0
    warmup_attempted: int = 0
    planned_workload: tuple[dict, ...] = ()
    observation_sha256: str = ""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _observation_digest(rows: list[dict]) -> str:
    """Bind every retained field and row position, including excluded warm-up rows."""
    return _digest(
        json.dumps(rows, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    )


def _read_bundle(root: Path) -> tuple[dict[str, bytes], dict, list[dict], dict]:
    _require(root.is_dir() and not root.is_symlink(), "bundle must be a real directory")
    paths = list(root.rglob("*"))
    _require(not any(p.is_symlink() for p in paths), "bundle symlinks are forbidden")
    raw = {p.relative_to(root).as_posix(): p.read_bytes() for p in paths if p.is_file()}
    manifest = json.loads(raw["manifest.json"])
    _require(manifest.get("finalized") is True, "bundle is not finalized")
    sums = {}
    for line in raw["SHA256SUMS"].decode().splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        _require(match is not None, "malformed checksum line")
        digest, name = match.groups()
        _require(name not in sums, "duplicate checksum path")
        sums[name] = digest
    _require(
        set(sums) == set(raw) - {"manifest.json", "SHA256SUMS"},
        "checksum inventory differs from artifact inventory",
    )
    for name, digest in sums.items():
        _require(_digest(raw[name]) == digest, f"SHA256 mismatch: {name}")
    schemas = {
        "run.parquet": run_schema(),
        "requests.parquet": request_schema(),
        "iterations.parquet": iteration_schema(),
    }
    tables = {}
    _require(set(manifest["parquet_files"]) == set(schemas), "manifest parquet inventory mismatch")
    for name, schema in schemas.items():
        table = pq.read_table(pa.BufferReader(raw[name]))
        _require(table.schema.equals(schema, check_metadata=True), f"exact schema mismatch: {name}")
        _require(
            all(field.nullable or table[field.name].null_count == 0 for field in schema),
            f"required column has nulls: {name}",
        )
        _require(
            manifest["parquet_files"][name] == {"row_count": len(table), "schema_version": "1.0.0"},
            f"manifest row/schema count mismatch: {name}",
        )
        tables[name] = table.to_pylist()
    _require(len(tables["run.parquet"]) == 1, "expected one run")
    _require(
        not tables["iterations.parquet"], "MLX client-only pilot cannot contain server iterations"
    )
    run = tables["run.parquet"][0]
    RunRecord.model_validate(run)
    _require(manifest["run_id"] == run["run_id"] == root.name, "run identity mismatch")
    _require(manifest["schema_version"] == run["schema_version"] == "1.0.0", "run schema mismatch")
    return raw, run, tables["requests.parquet"], manifest


def _plan(raw: dict[str, bytes], run: dict) -> tuple[list[dict], str, PilotConfig]:
    config = PilotConfig.model_validate(tomllib.loads(raw["evidence/pilot-config.toml"].decode()))
    _validate_approved_constants(config)
    _require(
        json.loads(run["warmup_policy_json"])
        == {k: v for k, v in config.model_dump().items() if k.startswith("warmup_")},
        "warmup policy contradicts frozen config",
    )
    protocol = ProtocolConfig.model_validate(tomllib.loads(raw["evidence/protocol.toml"].decode()))
    _require(
        protocol.mac_pilot.input_lengths == list(_INPUTS)
        and protocol.mac_pilot.output_max_lengths == list(_CAPS)
        and protocol.seeds == [11, 29, 47]
        and protocol.warmup_min_completions == 200,
        "protocol does not bind the approved grid",
    )
    plan = json.loads(raw["evidence/planned-workload.json"])
    _require(isinstance(plan, list) and len(plan) in {12, 240}, "wrong 12/240 planned grid")
    phase = "SMOKE" if len(plan) == 12 else "MEASUREMENT"
    bank = json.loads(raw["evidence/prompt-bank.json"])
    _require(
        isinstance(bank, list) and len(bank) == (4 if phase == "SMOKE" else 80),
        "prompt bank size mismatch",
    )
    prompts = {}
    texts = set()
    variants = {}
    for entry in bank:
        _require(
            set(entry)
            == {
                "prompt_id",
                "seed",
                "input_tokens",
                "variant_index",
                "family",
                "prompt",
                "prompt_sha256",
            },
            "prompt fields mismatch",
        )
        _require(
            entry["prompt_id"] not in prompts and entry["prompt"] not in texts,
            "duplicate prompt identity/text",
        )
        _require(
            entry["seed"] == run["seed"]
            and entry["input_tokens"] in _INPUTS
            and entry["family"] in {"SUMMARIZE_NOTES", "LIST_PROPERTIES"}
            and entry["prompt_id"].startswith(phase.lower() + "-")
            and _digest(entry["prompt"].encode()) == entry["prompt_sha256"],
            "prompt provenance mismatch",
        )
        key = (entry["input_tokens"], 0 if phase == "SMOKE" else entry["variant_index"])
        _require(key not in variants, "duplicate prompt variant")
        variants[key] = entry
        prompts[entry["prompt_id"]] = entry
        texts.add(entry["prompt"])
    rounds = 1 if phase == "SMOKE" else 20
    _require(
        set(variants) == {(n, r) for n in _INPUTS for r in range(rounds)},
        "prompt variant grid mismatch",
    )
    if phase != "SMOKE":
        for n in _INPUTS:
            _require(
                Counter(e["family"] for e in bank if e["input_tokens"] == n)
                == {"SUMMARIZE_NOTES": 10, "LIST_PROPERTIES": 10},
                "family balance mismatch",
            )
    rng = random.Random(run["seed"])
    previous = None
    expected = []
    for round_index in range(rounds):
        cells = [(n, cap) for n in _INPUTS for cap in _CAPS]
        rng.shuffle(cells)
        if cells[0] == previous:
            cells[0], cells[1] = cells[1], cells[0]
        for n, cap in cells:
            entry = variants[(n, round_index)]
            expected.append(
                {
                    "sequence_index": len(expected),
                    "round_index": round_index,
                    "request_id": f"{phase.lower()}-v1-0-0-seed-{run['seed']}-lin-{n}"
                    f"-family-{entry['family'].lower()}-variant-{entry['variant_index']}-loutmax-{cap}",
                    "prompt_id": entry["prompt_id"],
                    "workload_cell_id": f"lin-{n}__loutmax-{cap}__natural-eos",
                    "input_tokens": n,
                    "output_tokens_max": cap,
                    "phase": phase,
                }
            )
            previous = (n, cap)
    _require(plan == expected, "planned identity, sequence, round or grid mismatch")
    _require(len({p["request_id"] for p in plan}) == len(plan), "duplicate planned request ID")
    return plan, phase, config


def _bindings(raw: dict[str, bytes], run: dict, manifest: dict, phase: str) -> dict:
    names = {
        "protocol.toml",
        "pilot-config.toml",
        "prompt-bank.json",
        "planned-workload.json",
        "environment.json",
    }
    if phase == "MEASUREMENT":
        names.add("warmup-prompt.json")
    artifacts = {f"evidence/{name}" for name in names | {"execution-summary.json"}}
    _require(
        set(raw)
        == artifacts
        | {"manifest.json", "SHA256SUMS", "run.parquet", "requests.parquet", "iterations.parquet"},
        "missing/extra pilot artifact",
    )
    _require(set(manifest["artifact_files"]) == artifacts, "manifest artifact inventory mismatch")
    for name in artifacts:
        _require(
            manifest["artifact_files"][name] == {"byte_count": len(raw[name])},
            f"manifest artifact size mismatch: {name}",
        )
    digests = {name: _digest(raw[f"evidence/{name}"]) for name in names}
    workload = json.loads(run["workload_config_json"])
    _require(
        workload["digests"] == digests == json.loads(run["checksums_json"]),
        "protocol/config/prompt/workload/environment digest binding mismatch",
    )
    _require(
        workload["usage_scope"] == "PILOT_DEBUG"
        and workload["target_load_kind"] == "outstanding_client_request_limit"
        and workload["request_seed_enabled"] is False
        and workload["seed_scope"] == "prompt_variants_and_cell_order_only",
        "pilot workload semantics mismatch",
    )
    _require(
        run["backend_kind"] == "MLX"
        and run["seed"] in (11, 29, 47)
        and run["arrival_process"] == "SEQUENTIAL_CLOSED_LOOP_PILOT"
        and run["target_load"] == 1.0
        and run["generation_mode"] == "NATURAL_EOS"
        and run["deadlines_ms"] == [60000.0]
        and run["finished_at"] is not None,
        "run is not the bounded sequential MLX pilot",
    )
    environment = json.loads(raw["evidence/environment.json"])
    for name in (
        "model_revision",
        "engine_version",
        "hardware_json",
        "os_version",
        "power_thermal_settings_json",
        "serving_config_json",
    ):
        _require(environment[name] == run[name], f"environment binding mismatch: {name}")
    _require(
        environment["model_snapshot"] == run["model_name"]
        and run["model_revision"] == _REVISION
        and Path(run["model_name"]).name == _REVISION
        and run["engine_version"] == "0.31.3",
        "model/runtime pin mismatch",
    )
    serving = json.loads(run["serving_config_json"])
    _require(
        serving.get("temperature", 0) == 0
        and serving.get("generation_mode", "NATURAL_EOS") == "NATURAL_EOS",
        "serving policy contradicts frozen config",
    )
    _require(
        type(serving.get("prompt_cache_size")) is int and serving["prompt_cache_size"] == 0,
        "prompt cache must be disabled",
    )
    _require(
        json.loads(run["power_thermal_settings_json"]).get("thermal_warning") is not True,
        "explicit thermal warning",
    )
    return workload


def _observation(row: dict, run: dict) -> None:
    RequestRecord.model_validate(row)
    _require(
        row["run_id"] == run["run_id"]
        and row["seed"] == run["seed"]
        and row["schema_version"] == "1.0.0",
        "request run/seed/schema mismatch",
    )
    _require(
        row["offered_concurrency"] == 1
        and row["metric_qualification"] == "CLIENT_ONLY"
        and row["metric_source"] == "client"
        and row["deadline_ms"] == 60000.0,
        "request is not sequential CLIENT_ONLY",
    )
    _require(
        all(
            value is None
            for name, value in row.items()
            if name.startswith(("server_", "admitted_"))
        ),
        "unqualified server metric must be null",
    )
    _require(
        row["input_tokens"] is None or row["input_tokens"] == row["expected_input_tokens"],
        "input token mismatch",
    )
    _require(
        row["output_tokens_actual"] is None
        or row["output_tokens_actual"] <= row["output_tokens_max"],
        "output exceeds cap",
    )
    for clock, metric in (
        ("client_first_token_ns", "client_ttft_ms"),
        ("client_received_ns", "client_total_ms"),
    ):
        timestamp, value = row[clock], row[metric]
        if timestamp is None:
            _require(value is None, "client duration without clock")
        else:
            _require(
                timestamp >= row["client_send_ns"]
                and value is not None
                and math.isfinite(value)
                and math.isclose(
                    value, (timestamp - row["client_send_ns"]) / 1e6, rel_tol=1e-9, abs_tol=1e-9
                ),
                "client clock/duration mismatch",
            )
    if row["client_first_token_ns"] is not None and row["client_received_ns"] is not None:
        _require(row["client_first_token_ns"] <= row["client_received_ns"], "client clock order")
    if row["request_status"] == "COMPLETED":
        _require(
            row["input_tokens"] is not None
            and row["output_tokens_actual"] is not None
            and row["client_total_ms"] is not None
            and not row["censored"],
            "completed usage/timing missing or censored",
        )
    expected_deadline = None
    if row["client_total_ms"] is not None:
        expected_deadline = (
            row["request_status"] == "COMPLETED"
            and not row["censored"]
            and row["client_total_ms"] <= row["deadline_ms"]
        )
    _require(row["client_deadline_met"] is expected_deadline, "client deadline flag mismatch")


def _warmup_passed(rows: list[dict]) -> bool:
    valid = [
        r["request_status"] == "COMPLETED"
        and not r["censored"]
        and r["client_ttft_ms"] is not None
        and r["client_total_ms"] is not None
        for r in rows
    ]
    if not (200 <= sum(valid) and len(rows) <= 400 and len(rows) % 20 == 0 and all(valid[-40:])):
        return False
    elapsed = (rows[-1]["client_received_ns"] - rows[0]["client_send_ns"]) / 1e9
    if elapsed >= 900:
        return False
    return all(
        abs(median(r[m] for r in rows[-20:]) - median(r[m] for r in rows[-40:-20]))
        / max(median(r[m] for r in rows[-40:-20]), 1.0)
        <= 0.10
        for m in ("client_total_ms", "client_ttft_ms")
    )


def _stop_policies(rows: list[dict], config: PilotConfig, complete: bool) -> bool:
    """Reconstruct observable stop conditions without trusting producer status.

    A final censored timeout/cancellation in an incomplete run may include cleanup
    beyond its bound. It remains partial; a completion or subsequent dispatch
    beyond the bound contradicts the frozen policy. No UTC/monotonic subtraction
    is used: the first dispatch gives a lower bound on elapsed run time.
    """
    failures = 0
    for index, row in enumerate(rows):
        _require(failures < config.consecutive_failure_limit, "observation after failure stop")
        failures = 0 if row["request_status"] == "COMPLETED" else failures + 1
        terminal_censoring = (
            not complete
            and index == len(rows) - 1
            and row["request_status"] in {"TIMED_OUT", "CANCELLED"}
            and row["censored"]
        )
        latest = max(
            row[clock]
            for clock in ("client_send_ns", "client_first_token_ns", "client_received_ns")
            if row[clock] is not None
        )
        _require(
            latest - row["client_send_ns"] <= config.request_timeout_s * 1_000_000_000
            or terminal_censoring,
            "observable request duration exceeds frozen timeout",
        )
        _require(
            row["client_send_ns"] - rows[0]["client_send_ns"]
            < config.run_timeout_s * 1_000_000_000,
            "request dispatched after frozen run timeout",
        )
        _require(
            latest - rows[0]["client_send_ns"] <= config.run_timeout_s * 1_000_000_000
            or terminal_censoring,
            "observable run span exceeds frozen timeout",
        )
    return failures >= config.consecutive_failure_limit


def _validate(root: Path) -> dict:
    raw, run, rows, manifest = _read_bundle(root)
    plan, phase, config = _plan(raw, run)
    workload = _bindings(raw, run, manifest, phase)
    summary = json.loads(raw["evidence/execution-summary.json"])
    _require(
        summary["run_id"] == run["run_id"] and summary["usage_scope"] == "PILOT_DEBUG",
        "summary run/scope mismatch",
    )
    ids = [r["request_id"] for r in rows]
    _require(len(ids) == len(set(ids)), "duplicate observed request ID")
    warmup = [r for r in rows if r["workload_cell_id"] == "warmup-reference"]
    measurement = [r for r in rows if r["workload_cell_id"] != "warmup-reference"]
    window_start = run["measurement_window_start_at"]
    window_end = run["measurement_window_end_at"]
    if measurement:
        _require(
            window_start is not None
            and window_end is not None
            and run["started_at"] <= window_start <= window_end <= run["finished_at"],
            "measurement UTC window missing or outside run",
        )
    else:
        _require(
            window_start is None and window_end is None,
            "measurement window recorded without dispatched measurements",
        )
    _require(rows == warmup + measurement, "warmup/measurement phase order mismatch")
    for row in rows:
        _observation(row, run)
    for before, after in pairwise(rows):
        _require(
            before["client_received_ns"] is not None
            and after["client_send_ns"] >= before["client_received_ns"],
            "observations are not sequential",
        )
    _require(
        [r["request_id"] for r in measurement]
        == [p["request_id"] for p in plan[: len(measurement)]],
        "observed request is unplanned, out of order, or fabricated",
    )
    for row, planned in zip(measurement, plan):
        _require(
            row["expected_input_tokens"] == planned["input_tokens"]
            and row["output_tokens_max"] == planned["output_tokens_max"]
            and row["workload_cell_id"] == planned["workload_cell_id"],
            "planned/observed cell identity mismatch",
        )
    _require(
        summary["warmup_request_ids"] == [r["request_id"] for r in warmup]
        and summary["measurement_request_ids"] == [r["request_id"] for r in measurement],
        "retained/attempted inventory mismatch",
    )
    counts = {
        "planned_measurement": len(plan),
        "attempted_measurement": len(measurement),
        "completed_measurement": sum(r["request_status"] == "COMPLETED" for r in measurement),
        "undispatched_measurement": len(plan) - len(measurement),
        "warmup_attempted": len(warmup),
    }
    _require(
        all(type(summary.get(k)) is int and summary[k] == v for k, v in counts.items())
        and workload["phase_counts"] == counts,
        "phase accounting mismatch",
    )
    if phase == "SMOKE":
        _require(not warmup, "smoke must not include warmup")
    else:
        reference = json.loads(raw["evidence/warmup-prompt.json"])
        bank = json.loads(raw["evidence/prompt-bank.json"])
        _require(
            reference["input_tokens"] == 256
            and reference["seed"] == run["seed"]
            and reference["prompt_id"].startswith("warmup-")
            and reference["prompt"] not in {e["prompt"] for e in bank}
            and _digest(reference["prompt"].encode()) == reference["prompt_sha256"],
            "warmup reference provenance mismatch",
        )
        for i, row in enumerate(warmup):
            _require(
                row["request_id"] == f"warmup-{run['run_id']}-{i}"
                and row["expected_input_tokens"] == 256
                and row["output_tokens_max"] == 32,
                "warmup identity mismatch",
            )
        _require(not measurement or _warmup_passed(warmup), "measurement without passing warmup")
    complete = len(measurement) == len(plan)
    stopped = _stop_policies(rows, config, complete)
    status = (
        ("SMOKE_VERIFIED" if phase == "SMOKE" else "PILOT_PIPELINE_VERIFIED")
        if complete and not stopped
        else "PARTIAL"
    )
    return dict(
        valid=True,
        status=status,
        reasons=(),
        phase=phase,
        planned_workload=tuple(plan),
        observation_sha256=_observation_digest(rows),
        **counts,
    )


def validate_pilot_bundle(run_dir: Path, report_root: Path) -> PilotValidationReport:
    """Validate frozen bytes, writing a new JSON report only outside the raw bundle.

    Producer status is deliberately ignored. Corrupt evidence yields FAILED;
    unsafe output locations and overwrite attempts raise before any writes.
    """
    source = Path(run_dir)
    root, destination = source.resolve(), Path(report_root).resolve()
    if destination.is_relative_to(root):
        raise ValueError("report_root must be outside the raw bundle")
    report_path = destination / f"{root.name}-validation.json"
    if report_path.exists() or report_path.is_symlink():
        raise FileExistsError(report_path)
    try:
        _require(not source.is_symlink(), "bundle symlinks are forbidden")
        fields = _validate(root)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        pa.ArrowException,
    ) as exc:
        fields = {"valid": False, "status": "FAILED", "reasons": (f"{type(exc).__name__}: {exc}",)}
    report = PilotValidationReport(run_id=root.name, report_path=report_path, **fields)
    destination.mkdir(parents=True, exist_ok=True)
    payload = asdict(report)
    payload["report_path"] = str(report_path)
    with report_path.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, sort_keys=True, indent=2, allow_nan=False)
        stream.write("\n")
    return report
