"""Offline preparation and validation commands for MLX engine-event smoke runs."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import tempfile
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from paper1.artifacts import write_json_atomic
from paper1.backends.openai_stream import OpenAIStreamingBackend
from paper1.engine_event_artifacts import validate_event_bundle
from paper1.engine_event_smoke import _validate_plan, collect_event_smoke, serialize_collection
from paper1.engine_event_source import (
    PATCH_SHA256,
    PINNED_SOURCE_HASHES,
    RUNTIME_SHA256,
    _expected_patch_result,
    prepare_engine_copy,
)
from paper1.engine_event_workload import SmokeAttempt, build_event_workload
from paper1.json_evidence import DuplicateJsonKeyError, strict_json_loads
from paper1.records import GenerationMode
from paper1.storage import _rename_no_replace
from paper1.tokenization import count_chat_input_tokens
from paper1.workload import RequestSpec

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_MODEL_REVISION = "4f83f8f146fdf28b512a06562b671d7af4fab457"
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", re.ASCII)
_HASH = re.compile(r"[0-9a-f]{64}", re.ASCII)
_VERSIONS = {
    "instrumentation_version": "mlx-int-v1",
    "event_semantics_version": "p1-mei-events-v1",
    "event_schema_version": "paper1.mlx_engine_events.v1",
}
_RUNTIME_VERSIONS = {
    "mlx": "0.32.2",
    "mlx_metal": "0.32.2",
    "mlx_lm": "0.31.3",
    "transformers": "5.17.0",
}
_SCHEDULER = {
    "decode_concurrency": 4,
    "prompt_concurrency": 1,
    "prefill_step_size": 512,
    "prompt_cache_size": 0,
    "temperature": 0,
    "max_tokens": 512,
    "serving_path": "single_process_batchable_chat",
}
_LOGGER = {
    "enabled": True,
    "buffer_mode": "bounded_memory_end_flush",
    "buffer_capacity_events": 8192,
    "max_log_bytes": 1_048_576,
}
_CLOCK = {"primitive": "time.perf_counter_ns", "domain": "server_instance"}
_SERVER = {
    "host": "127.0.0.1",
    "port": 8080,
    "base_url": "http://127.0.0.1:8080/v1",
    "request_timeout_s": 120,
    "readiness_timeout_s": 180,
    "client_timeout_s": 600,
    "cleanup_timeout_s": 60,
    "total_timeout_s": 900,
    "power_poll_interval_s": 30,
}
_MANIFEST_KEYS = {
    "schema_version", "approved_phase", "live_authorized", "authorized_at_utc",
    "enabled", "run_id", "seed", "prepared_dir", "source_package", "isolated_source",
    "isolated_source_manifest", "source_manifest_sha256", "model_snapshot",
    "model_revision", "model_inventory", "workload_manifest", "inventory_sha256",
    "source_provenance", "instrumentation_version", "event_semantics_version",
    "event_schema_version", "runtime_versions", "scheduler_config", "logger_config",
    "clock_contract", "environment_evidence", "paths", "server",
}


def register_engine_event_commands(subparsers: argparse._SubParsersAction) -> None:
    """Register Task 7 commands without importing tokenizer/MLX runtime packages."""
    prepare = subparsers.add_parser("mei-prepare", help="freeze MLX engine-event smoke inputs")
    prepare.add_argument("--source-package", type=Path, required=True)
    prepare.add_argument("--model-snapshot", type=Path, required=True)
    prepare.add_argument("--output-dir", type=Path, required=True)
    prepare.add_argument("--seed", type=int, default=11)
    prepare.set_defaults(engine_event_handler=_prepare_command)

    collect = subparsers.add_parser("mei-collect", help="prepare client staging for engine-event smoke")
    collect.add_argument("--manifest", type=Path, required=True)
    collect.add_argument("--staging-root", type=Path, required=True)
    collect.add_argument("--confirm-engine-event-smoke", action="store_true", required=True)
    collect.set_defaults(engine_event_handler=_collect_command)

    validate = subparsers.add_parser(
        "validate-engine-events", help="offline validate an engine-event raw bundle"
    )
    validate.add_argument("--run-dir", type=Path, required=True)
    validate.add_argument("--report-root", type=Path, required=True)
    validate.set_defaults(engine_event_handler=_validate_command)


def _prepare_command(args: argparse.Namespace) -> int:
    try:
        prepared = prepare_engine_event_inputs(
            source_package=args.source_package,
            model_snapshot=args.model_snapshot,
            output_dir=args.output_dir,
            seed=args.seed,
        )
    except Exception:  # noqa: BLE001 - do not print untrusted paths/prompt/tokenizer details
        print("Engine-event preparation status: FAILED")
        print("Reason: strict offline source, model, tokenizer or output validation failed")
        return 2
    print("Engine-event preparation status: PREPARED_NOT_AUTHORIZED")
    print(f"Prepared directory: {prepared}")
    print(f"Manifest: {prepared / 'manifest.json'}")
    return 0


def _collect_command(args: argparse.Namespace) -> int:
    backend: OpenAIStreamingBackend | None = None
    try:
        manifest = load_preparation_manifest(args.manifest, require_live=True)
        attest_prepared_inputs(manifest)
        staging = Path(args.staging_root)
        if os.path.lexists(staging) or staging.resolve() != Path(manifest["paths"]["client_staging"]):
            raise ValueError("client staging root differs from the authorized manifest")
        staging.parent.mkdir(parents=True, exist_ok=True)
        staging.mkdir(exist_ok=False)
        client = staging
        plan = _load_smoke_plan(Path(manifest["workload_manifest"]))
        _validate_plan(plan, manifest["seed"])
        response_ids: dict[str, str] = {}
        allowed_ids = {item.spec.request_id for item in plan}
        stop_file = Path(manifest["paths"]["stop_file"])
        bridge_failed = False

        def stop_bridge() -> None:
            nonlocal bridge_failed
            bridge_failed = True
            try:
                stop_file.touch(exist_ok=True)
            except OSError:
                pass  # In-memory stop remains authoritative for this collector.

        def observe_response(request_id: str, response_id: str) -> None:
            if (request_id not in allowed_ids
                    or any(owner != request_id and value == response_id
                           for owner, value in response_ids.items())
                    or response_ids.get(request_id, response_id) != response_id):
                stop_bridge()
                raise ValueError("response identity is not one-to-one")
            response_ids[request_id] = response_id

        backend = OpenAIStreamingBackend(
            manifest["server"]["base_url"],
            manifest["model_snapshot"],
            None,
            send_request_id_header=True,
            response_id_observer=observe_response,
            response_id_failure_observer=stop_bridge,
        )
        write_json_atomic(
            client / "collection-plan.json",
            {
                "manifest_sha256": hashlib.sha256(Path(args.manifest).read_bytes()).hexdigest(),
                "run_id": manifest["run_id"],
                "workload_manifest": manifest["workload_manifest"],
                "approved_phase": "client_collection_started",
            },
        )
        async def collect():
            try:
                return await collect_event_smoke(
                    plan, backend, run_id=manifest["run_id"], seed=manifest["seed"],
                    staging_dir=client, response_ids=response_ids,
                    stop_requested=lambda: bridge_failed or os.path.lexists(stop_file),
                    request_timeout_s=manifest["server"]["request_timeout_s"],
                    phase_timeout_s=manifest["server"]["client_timeout_s"],
                )
            finally:
                client_handle = getattr(backend, "_client", None)
                if client_handle is not None:
                    await client_handle.close()

        collection = asyncio.run(collect())
        serialize_collection(collection, client)
    except Exception:  # noqa: BLE001 - keep potentially sensitive manifest content off stdout
        print("Engine-event collect status: FAILED")
        print("Reason: strict authorization, attestation, staging or collection failed")
        return 2
    print("Engine-event collect status: CLIENT_STAGING_PREPARED")
    print(f"Client staging: {client}")
    return 0


def _validate_command(args: argparse.Namespace) -> int:
    try:
        report = validate_event_bundle(args.run_dir, args.report_root)
    except Exception:  # noqa: BLE001 - validator details are written to external report when possible
        print("Engine-event validation status: INVALID_EVIDENCE")
        print("Reason: offline validation could not verify the bundle")
        return 2
    print(f"Engine-event validation status: {report.status}")
    for reason in report.reasons:
        print(f"Reason: {reason}")
    return 0 if report.status == "ENGINE_EVENT_SMOKE_VERIFIED" else 2


def prepare_engine_event_inputs(
    *, source_package: Path, model_snapshot: Path, output_dir: Path, seed: int = 11
) -> Path:
    source = _strict_existing_directory(source_package)
    model = _strict_existing_directory(model_snapshot)
    if model.name != _MODEL_REVISION:
        raise ValueError("pinned local model snapshot is required")
    if type(seed) is not int or seed < 0:
        raise ValueError("seed must be a non-negative integer")
    output = Path(output_dir)
    if os.path.lexists(output):
        raise FileExistsError("prepared directory already exists")
    parent = _strict_existing_directory(output.parent)
    if source.resolve() in output.resolve().parents or model.resolve() in output.resolve().parents:
        raise ValueError("output cannot be below source or model inputs")

    tokenizer = _load_event_tokenizer(model)
    count = lambda prompt: count_chat_input_tokens(tokenizer, prompt)
    plan = build_event_workload(count, seed=seed)
    workload = _workload_payload(plan, seed)
    workload_bytes = _json_bytes(workload)
    runtime_versions = _installed_runtime_versions()
    if runtime_versions != _RUNTIME_VERSIONS:
        raise ValueError("pinned preparation runtime is required")

    staging = Path(tempfile.mkdtemp(prefix=f".{output.name}.staging-", dir=parent))
    try:
        source_manifest = prepare_engine_copy(
            source,
            staging / "isolated-source",
            _PROJECT_ROOT / "experiments/patches/mlx-lm-0.31.3-engine-events.patch",
            _PROJECT_ROOT / "src/paper1/engine_event_runtime.py",
        )
        source_payload = _read_json(source_manifest)
        (staging / "workload.json").write_bytes(workload_bytes)
        run_id = f"mei-{uuid.uuid4().hex}"
        run_root = output / "live-run"
        manifest = {
            "schema_version": "paper1.mei.prepare.v1",
            "approved_phase": "PREPARED_NOT_AUTHORIZED",
            "live_authorized": False,
            "authorized_at_utc": None,
            "enabled": True,
            "run_id": run_id,
            "seed": seed,
            "prepared_dir": str(output.resolve()),
            "source_package": str(source.resolve()),
            "isolated_source": str((output / "isolated-source").resolve()),
            "isolated_source_manifest": str((output / "isolated-source/manifest.json").resolve()),
            "source_manifest_sha256": _sha_file(source_manifest),
            "model_snapshot": str(model.resolve()),
            "model_revision": _MODEL_REVISION,
            "model_inventory": _inventory_directory(model),
            "workload_manifest": str((output / "workload.json").resolve()),
            "inventory_sha256": hashlib.sha256(workload_bytes).hexdigest(),
            "source_provenance": _source_provenance(source_payload),
            **_VERSIONS,
            "runtime_versions": runtime_versions,
            "scheduler_config": dict(_SCHEDULER),
            "logger_config": dict(_LOGGER),
            "clock_contract": dict(_CLOCK),
            "environment_evidence": None,
            "paths": {
                "run_root": str(run_root.resolve()),
                "server_staging": str((run_root / "server-staging").resolve()),
                "client_staging": str((run_root / "client-staging").resolve()),
                "stop_file": str((run_root / "stop-requested").resolve()),
                "raw_output_dir": str((run_root / f"raw/{run_id}").resolve()),
                "report_root": str((run_root / "reports").resolve()),
            },
            "server": dict(_SERVER),
        }
        (staging / "manifest.json").write_bytes(_json_bytes(manifest))
        _rename_no_replace(staging, output)
        staging = output
        return output
    finally:
        if staging.exists() and staging != output and not staging.is_symlink():
            shutil.rmtree(staging)


def load_preparation_manifest(
    path: Path, *, require_live: bool = False, now: datetime | None = None
) -> dict[str, Any]:
    manifest_path = _strict_existing_file(path)
    payload = _read_json(manifest_path)
    if type(payload) is not dict or set(payload) != _MANIFEST_KEYS:
        raise ValueError("manifest schema is not exact")
    if payload["schema_version"] != "paper1.mei.prepare.v1" or payload["enabled"] is not True:
        raise ValueError("manifest identity is invalid")
    if any(payload[key] != expected for key, expected in _VERSIONS.items()):
        raise ValueError("instrumentation version tuple is incompatible")
    if payload["runtime_versions"] != _RUNTIME_VERSIONS:
        raise ValueError("runtime version tuple is incompatible")
    if payload["scheduler_config"] != _SCHEDULER or payload["logger_config"] != _LOGGER:
        raise ValueError("scheduler/logger contract is incompatible")
    if payload["clock_contract"] != _CLOCK or payload["server"] != _SERVER:
        raise ValueError("clock/server budget contract is incompatible")
    if payload["model_revision"] != _MODEL_REVISION or type(payload["seed"]) is not int or payload["seed"] < 0:
        raise ValueError("model/seed contract is invalid")
    run_id = payload["run_id"]
    if not isinstance(run_id, str) or _SAFE_ID.fullmatch(run_id) is None:
        raise ValueError("run_id must be one bounded safe path component")
    _source_provenance(payload["source_provenance"])
    _validate_hash(payload["source_manifest_sha256"], "source manifest")
    _validate_hash(payload["inventory_sha256"], "workload inventory")
    for key in ("prepared_dir", "source_package", "isolated_source", "model_snapshot"):
        _strict_existing_directory(Path(payload[key]))
    for key in ("isolated_source_manifest", "workload_manifest"):
        _strict_existing_file(Path(payload[key]))
    prepared = Path(payload["prepared_dir"])
    if manifest_path.parent.resolve() != prepared.resolve():
        raise ValueError("manifest must be the prepared directory manifest")
    if not all(
        _is_below(Path(payload[key]), prepared)
        for key in ("isolated_source", "isolated_source_manifest", "workload_manifest")
    ):
        raise ValueError("prepared inputs escaped the prepared directory")
    expected_paths = {
        "run_root": prepared / "live-run",
        "server_staging": prepared / "live-run/server-staging",
        "client_staging": prepared / "live-run/client-staging",
        "stop_file": prepared / "live-run/stop-requested",
        "raw_output_dir": prepared / f"live-run/raw/{run_id}",
        "report_root": prepared / "live-run/reports",
    }
    if type(payload["paths"]) is not dict or set(payload["paths"]) != set(expected_paths):
        raise ValueError("run path schema is invalid")
    if any(
        not isinstance(payload["paths"][key], str)
        or Path(payload["paths"][key]).resolve() != expected.resolve()
        for key, expected in expected_paths.items()
    ):
        raise ValueError("run paths are not frozen below prepared_dir")
    if not isinstance(payload["model_inventory"], dict) or not payload["model_inventory"]:
        raise ValueError("model inventory is required")

    workload = Path(payload["workload_manifest"])
    if _sha_file(workload) != payload["inventory_sha256"]:
        raise ValueError("workload inventory digest mismatch")
    plan = _load_smoke_plan(workload)
    _validate_plan(plan, payload["seed"])
    if require_live:
        if payload["approved_phase"] != "ENGINE_EVENT_SMOKE" or payload["live_authorized"] is not True:
            raise ValueError("manifest is not live authorized")
        if not isinstance(payload["authorized_at_utc"], str):
            raise ValueError("live authorization timestamp is required")
        environment = payload["environment_evidence"]
        if type(environment) is not dict or set(environment) != {
            "captured_at_utc", "hardware_json", "os_version", "power_thermal_settings_json"
        }:
            raise ValueError("fresh environment evidence is required")
        reference = datetime.now(UTC) if now is None else now
        captured = datetime.fromisoformat(environment["captured_at_utc"])
        authorized = datetime.fromisoformat(payload["authorized_at_utc"])
        if authorized.utcoffset() != timedelta(0):
            raise ValueError("live authorization must use UTC")
        if (
            captured.utcoffset() != timedelta(0)
            or authorized.utcoffset() is None
            or not 0 <= (reference - captured).total_seconds() <= 3600
        ):
            raise ValueError("environment evidence is stale or non-UTC")
        if not captured <= authorized <= reference or (
            reference - authorized
        ).total_seconds() > 3600:
            raise ValueError("live authorization is stale, future, or precedes environment capture")
        power = strict_json_loads(environment["power_thermal_settings_json"])
        thermal_warning = power.get("thermal_warning") if isinstance(power, dict) else None
        if (
            not isinstance(power, dict)
            or power.get("ac_power") is not True
            or power.get("low_power_mode") is not False
            or (thermal_warning is not False and thermal_warning is not None)
        ):
            raise ValueError("authorized environment power state is unsafe")
    return payload


def _load_event_tokenizer(snapshot: Path):
    """Use only the already-installed pinned tokenizer and local snapshot."""
    from transformers import AutoTokenizer

    if version("transformers") != "5.17.0":
        raise ValueError("pinned tokenizer runtime is required")
    return AutoTokenizer.from_pretrained(
        str(snapshot), local_files_only=True, trust_remote_code=False
    )


def _workload_payload(plan: tuple[SmokeAttempt, ...], seed: int) -> dict[str, Any]:
    return {
        "workload_version": "mei-v1",
        "scope": "ENGINE_EVENT_DEBUG",
        "seed": seed,
        "attempts": [
            {
                "request_id": item.spec.request_id,
                "phase": item.phase,
                "family": item.family,
                "group_index": item.group_index,
                "sequence_index": item.sequence_index,
                "workload_cell_id": item.workload_cell_id,
                "prompt_sha256": item.prompt_sha256,
                "prompt": item.spec.prompt,
                "expected_input_tokens": item.spec.expected_input_tokens,
                "output_tokens_max": item.spec.output_tokens_max,
                "generation_mode": item.spec.generation_mode.value,
                "temperature": item.spec.temperature,
                "deadline_ms": item.spec.deadline_ms,
            }
            for item in plan
        ],
    }


def _load_smoke_plan(path: Path) -> tuple[SmokeAttempt, ...]:
    payload = _read_json(path)
    attempts = payload.get("attempts") if isinstance(payload, dict) else None
    if not isinstance(attempts, list):
        raise TypeError("invalid smoke workload")
    result = []
    for item in attempts:
        if not isinstance(item, dict):
            raise TypeError("smoke attempt must be an object")
        result.append(
            SmokeAttempt(
                spec=RequestSpec(
                    request_id=str(item["request_id"]),
                    prompt=str(item["prompt"]),
                    expected_input_tokens=int(item["expected_input_tokens"]),
                    output_tokens_max=int(item["output_tokens_max"]),
                    generation_mode=GenerationMode(str(item["generation_mode"])),
                    temperature=float(item["temperature"]),
                    deadline_ms=float(item["deadline_ms"]),
                ),
                phase=str(item["phase"]),
                family=str(item["family"]),
                group_index=int(item["group_index"]),
                sequence_index=int(item["sequence_index"]),
                workload_cell_id=str(item["workload_cell_id"]),
                prompt_sha256=str(item["prompt_sha256"]),
            )
        )
    return tuple(result)


def _source_provenance(payload: Mapping[str, Any]) -> dict[str, str]:
    if not isinstance(payload, Mapping):
        raise TypeError("source provenance is invalid")
    if "source_provenance" in payload:
        payload = payload["source_provenance"]
    original = payload.get("original_files")
    if isinstance(original, Mapping):
        provenance = {
            "original_server_sha256": original.get("server.py"),
            "original_generate_sha256": original.get("generate.py"),
            "patch_sha256": payload.get("patch_sha256"),
            "patched_source_sha256": payload.get("patched_package_sha256"),
            "recorder_sha256": payload.get("runtime_sha256"),
        }
    else:
        fields = {
            "original_server_sha256", "original_generate_sha256", "patch_sha256",
            "patched_source_sha256", "recorder_sha256",
        }
        if set(payload) != fields:
            raise ValueError("source provenance fields are not exact")
        provenance = {key: payload[key] for key in fields}
    if any(not isinstance(value, str) or _HASH.fullmatch(value) is None for value in provenance.values()):
        raise ValueError("source provenance hashes are invalid")
    return provenance


def attest_prepared_inputs(payload: Mapping[str, Any]) -> None:
    """Rehash source, model, and workload evidence immediately before dispatch."""
    source_manifest = Path(payload["isolated_source_manifest"])
    if _sha_file(source_manifest) != payload["source_manifest_sha256"]:
        raise ValueError("isolated source manifest changed")
    source = _read_json(source_manifest)
    if _source_provenance(source) != payload["source_provenance"]:
        raise ValueError("isolated source provenance changed")
    output_files = source.get("output_files") if isinstance(source, dict) else None
    if not isinstance(output_files, dict) or not output_files:
        raise ValueError("isolated source file inventory is absent")
    isolated = Path(payload["isolated_source"])
    actual = {
        path.relative_to(isolated).as_posix()
        for path in isolated.rglob("*")
        if path.is_file() and path != source_manifest
    }
    if actual != set(output_files):
        raise ValueError("isolated source file inventory changed")
    for name, digest in output_files.items():
        _validate_hash(digest, "isolated source file")
        candidate = isolated / name
        if candidate.is_symlink() or _sha_file(candidate) != digest:
            raise ValueError("isolated source bytes changed")
    original = Path(payload["source_package"])
    provenance = payload["source_provenance"]
    if (
        provenance["original_server_sha256"] != PINNED_SOURCE_HASHES["server.py"]
        or provenance["original_generate_sha256"] != PINNED_SOURCE_HASHES["generate.py"]
        or provenance["patch_sha256"] != PATCH_SHA256
        or provenance["recorder_sha256"] != RUNTIME_SHA256
        or output_files.get("applied.patch") != PATCH_SHA256
        or output_files.get("mlx_lm/_paper1_events.py") != RUNTIME_SHA256
    ):
        raise ValueError("pinned source recipe mismatch")
    if (
        _sha_file(original / "server.py") != provenance["original_server_sha256"]
        or _sha_file(original / "generate.py") != provenance["original_generate_sha256"]
    ):
        raise ValueError("original installed source changed")
    patched_files = {name.removeprefix("mlx_lm/"): digest
                     for name, digest in output_files.items() if name.startswith("mlx_lm/")}
    if (source.get("patched_files") != patched_files
            or hashlib.sha256(_json_bytes(patched_files)).hexdigest()
            != provenance["patched_source_sha256"]):
        raise ValueError("pinned source recipe aggregate mismatch")
    expected = _expected_patch_result(
        (isolated / "applied.patch").read_bytes(),
        {name: (original / name).read_bytes() for name in PINNED_SOURCE_HASHES},
        set(PINNED_SOURCE_HASHES),
    )
    if any((isolated / "mlx_lm" / name).read_bytes() != raw for name, raw in expected.items()):
        raise ValueError("pinned source recipe patched bytes mismatch")
    if _inventory_directory(Path(payload["model_snapshot"])) != payload["model_inventory"]:
        raise ValueError("model snapshot inventory changed")
    if _sha_file(Path(payload["workload_manifest"])) != payload["inventory_sha256"]:
        raise ValueError("workload inventory changed")


def _installed_runtime_versions() -> dict[str, str]:
    try:
        mlx_version = version("mlx")
        return {
            "mlx": mlx_version,
            "mlx_metal": version("mlx-metal"),
            "mlx_lm": version("mlx-lm"),
            "transformers": version("transformers"),
        }
    except PackageNotFoundError as exc:
        raise ValueError("pinned runtime metadata is unavailable") from exc


def _inventory_directory(root: Path) -> dict[str, dict[str, object]]:
    result: dict[str, dict[str, object]] = {}
    for path in sorted(root.rglob("*")):
        if path.is_dir():
            continue
        target = path.resolve()
        if not target.is_file():
            raise ValueError("model inventory contains a non-file")
        result[path.relative_to(root).as_posix()] = {
            "sha256": _sha_file(target),
            "size": target.stat().st_size,
        }
    if not result:
        raise ValueError("model inventory is empty")
    return result


def _strict_existing_directory(path: Path) -> Path:
    value = Path(path)
    if not value.exists() or value.is_symlink() or not value.is_dir():
        raise ValueError("strict directory path is required")
    if any(part.is_symlink() for part in (value, *value.parents)):
        raise ValueError("strict directory path must not cross symlinks")
    return value


def _strict_existing_file(path: Path) -> Path:
    value = Path(path)
    if not value.exists() or value.is_symlink() or not value.is_file():
        raise ValueError("strict file path is required")
    if any(part.is_symlink() for part in (value.parent, *value.parent.parents)):
        raise ValueError("strict file path must not cross symlinks")
    return value


def _is_below(path: Path, root: Path) -> bool:
    resolved, parent = path.resolve(), root.resolve()
    return resolved == parent or parent in resolved.parents


def _read_json(path: Path) -> Any:
    try:
        return strict_json_loads(path.read_text(encoding="utf-8"))
    except (UnicodeError, json.JSONDecodeError, DuplicateJsonKeyError) as exc:
        raise ValueError("strict JSON evidence is required") from exc


def _validate_hash(value: object, label: str) -> None:
    if not isinstance(value, str) or _HASH.fullmatch(value) is None:
        raise ValueError(f"{label} digest is invalid")


def _sha_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, allow_nan=False, indent=2, sort_keys=True).encode("utf-8") + b"\n"
