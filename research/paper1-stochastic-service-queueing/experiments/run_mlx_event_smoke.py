"""Confirmed MLX engine-event smoke launcher with owned-child cleanup only."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import select
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from paper1.engine_event_artifacts import finalize_event_bundle, validate_event_bundle
from paper1.engine_event_commands import attest_prepared_inputs, load_preparation_manifest
from paper1.engine_event_smoke import SmokeCollection, read_staging_record
from paper1.engine_event_workers import replace_report, run_owned
from paper1.json_evidence import strict_json_loads
from paper1.records import (
    BackendKind,
    GenerationMode,
    RequestRecord,
    RunRecord,
    RunStatus,
)


class InterruptionState:
    """Signal state shared with the bounded lifecycle loop."""

    def __init__(self) -> None:
        self.signum: int | None = None
        self.count = 0

    def request(self, signum: int, _frame: object) -> None:
        self.count += 1
        if self.signum is None:
            self.signum = signum


class _BoundedLogBudget:
    """Thread-safe shared byte cap for both owned child logs."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.remaining = limit
        self.overflow = False
        self.stop = threading.Event()
        self.failed = False
        self.lock = threading.Lock()

    def retain(self, chunk: bytes) -> bytes:
        with self.lock:
            keep = chunk[: self.remaining]
            self.remaining -= len(keep)
            if len(keep) != len(chunk):
                self.overflow = True
            return keep


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run a confirmed MLX engine-event smoke lifecycle")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--confirm-engine-event-smoke", action="store_true", required=True)
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    interruption: InterruptionState | None = None,
    **dependencies: Any,
) -> int:
    state = interruption if interruption is not None else InterruptionState()
    previous = _install_signal_handlers(state) if interruption is None else ()
    try:
        return _main(argv, interruption=state, **dependencies)
    finally:
        _restore_signal_handlers(previous)


def _main(
    argv: Sequence[str] | None = None,
    *,
    popen: Callable[..., Any] = subprocess.Popen,
    port_in_use: Callable[[int], bool] | None = None,
    wait_ready: Callable[..., bool] | None = None,
    check_power: Callable[[str], object] | None = None,
    attest_runtime: Callable[[Mapping[str, Any]], Mapping[str, Any]] | None = None,
    log_size: Callable[[Sequence[Path]], int] | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    interruption: InterruptionState | None = None,
) -> int:
    port_in_use = _port_in_use if port_in_use is None else port_in_use
    wait_ready = _wait_ready if wait_ready is None else wait_ready
    check_power = _check_power if check_power is None else check_power
    attest_runtime = _attest_runtime if attest_runtime is None else attest_runtime
    log_size = _log_size if log_size is None else log_size
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code)
    if not args.confirm_engine_event_smoke:  # argparse enforces this; keep as defense-in-depth.
        print("Launcher status: FAILED", file=sys.stderr)
        print("Reason: --confirm-engine-event-smoke is required", file=sys.stderr)
        return 2

    reasons: list[str] = []
    power_samples: list[dict[str, object]] = []
    started_at = datetime.now(UTC)
    started_clock = clock()
    # The frozen manifest also requires 900 seconds. Start this before any
    # file attestation; reserve time for shared cleanup and evidence retention.
    total_deadline = started_clock + 900.0

    def bounded_power(stage: str) -> object:
        _remaining(total_deadline, clock)
        value = (
            _check_power(stage, deadline=total_deadline, clock=clock)
            if check_power is _check_power else check_power(stage)
        )
        _remaining(total_deadline, clock)
        return value

    try:
        config = run_owned(
            _preflight_files, (args.manifest,), {}, deadline=total_deadline - 1, clock=clock
        )
        remaining = _remaining(total_deadline, clock)
        attestation = (
            _attest_runtime(config, timeout_s=min(30.0, remaining))
            if attest_runtime is _attest_runtime else attest_runtime(config)
        )
        _verify_runtime_attestation(config, attestation)
        _remaining(total_deadline, clock)
        server_config = config["server"]
        total_deadline = started_clock + float(server_config["total_timeout_s"])
        if clock() >= total_deadline:
            raise ValueError("total_timeout")
        port = int(server_config["port"])
        if port_in_use(port):
            raise ValueError("port_occupied")
        sample = _power_sample("pre", bounded_power)
        power_samples.append(sample)
        if not _power_is_safe(sample):
            raise ValueError("power_precheck_failed")
    except Exception as exc:  # noqa: BLE001 - never print manifest details
        reason = str(exc)
        print("Engine-event smoke status: INVALID_EVIDENCE")
        print(f"Reason: {reason if reason and ' ' not in reason else 'preflight_or_authorization_failed'}")
        return 2

    paths = {key: Path(value) for key, value in config["paths"].items()}
    run_root = paths["run_root"]
    try:
        run_owned(_claim_run_root, (config,), {}, deadline=total_deadline - 1, clock=clock)
    except Exception:  # noqa: BLE001 - no child is started if reservation fails
        print("Engine-event smoke status: INVALID_EVIDENCE")
        print("Reason: exclusive_run_root_failed")
        return 2

    state = interruption if interruption is not None else InterruptionState()
    server = client = None
    log_threads: list[threading.Thread] = []
    log_limit = int(config["logger_config"]["max_log_bytes"])
    log_budget = _BoundedLogBudget(log_limit)
    work_deadline = total_deadline - float(server_config["cleanup_timeout_s"]) - 30.0

    def lifecycle_log_size(log_paths: Sequence[Path]) -> int:
        return _captured_log_size(log_paths, log_budget, log_size)

    client_status: int | None = None
    cleanup_ok = True
    run_dir: Path | None = None
    try:
        _remaining(work_deadline, clock)
        server = popen(
            _server_command(config, paths["server_staging"]),
            cwd=str(ROOT),
            env=_server_env(config, paths["server_staging"]),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        if thread := _start_bounded_log_capture(
            getattr(server, "stdout", None), run_root / "server.log", log_budget
        ):
            log_threads.append(thread)
        if server.poll() is not None:
            reasons.append("server_early_exit")
        elif not _watch_readiness(
            server=server,
            wait_ready=wait_ready,
            base_url=server_config["base_url"],
            model_snapshot=Path(config["model_snapshot"]),
            readiness_timeout_s=float(server_config["readiness_timeout_s"]),
            total_deadline=work_deadline,
            power_interval_s=float(server_config["power_poll_interval_s"]),
            check_power=bounded_power,
            power_samples=power_samples,
            log_paths=(run_root / "server.log", run_root / "client.log"),
            log_limit=log_limit,
            log_size=lifecycle_log_size,
            interruption=state,
            stop_file=paths["stop_file"],
            reasons=reasons,
            clock=clock,
            sleep=sleep,
        ):
            if not reasons:
                reasons.append("readiness_timeout_or_server_exit")
        else:
            _remaining(work_deadline, clock)
            client = popen(
                _client_command(args.manifest, paths["client_staging"]),
                cwd=str(ROOT),
                env=_client_env(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            if thread := _start_bounded_log_capture(
                getattr(client, "stdout", None), run_root / "client.log", log_budget
            ):
                log_threads.append(thread)
            client_status = _monitor_client(
                client=client,
                server=server,
                stop_file=paths["stop_file"],
                log_paths=(run_root / "server.log", run_root / "client.log"),
                log_limit=log_limit,
                client_timeout_s=float(server_config["client_timeout_s"]),
                total_deadline=work_deadline,
                power_interval_s=float(server_config["power_poll_interval_s"]),
                check_power=bounded_power,
                power_samples=power_samples,
                log_size=lifecycle_log_size,
                interruption=state,
                reasons=reasons,
                clock=clock,
                sleep=sleep,
            )
            if client_status != 0 and not reasons:
                reasons.append("client_nonzero_exit")
    except TimeoutError:
        reasons.append("total_timeout")
    except Exception:  # noqa: BLE001 - started failures retain available evidence
        reasons.append("lifecycle_exception")
    finally:
        if reasons or state.signum is not None:
            _request_stop(paths["stop_file"])
        cleanup_deadline = min(
            total_deadline - 30.0,
            clock() + float(server_config["cleanup_timeout_s"]),
        )
        next_cleanup_power = clock() + float(server_config["power_poll_interval_s"])

        def stop_cleanup_wait() -> bool:
            nonlocal next_cleanup_power
            # Second and later signals shorten grace, never publication.
            if state.count > 1:
                return True
            if lifecycle_log_size((run_root / "server.log", run_root / "client.log")) > log_limit:
                if "log_overflow" not in reasons:
                    reasons.append("log_overflow")
                return True
            now = clock()
            if now >= next_cleanup_power:
                next_cleanup_power = now + float(server_config["power_poll_interval_s"])
                try:
                    sample = _power_sample("cleanup", bounded_power)
                    power_samples.append(sample)
                    if _power_is_safe(sample):
                        return False
                except Exception:  # noqa: BLE001 - unsafe/unavailable guard forces owned stop
                    reasons.append("power_sample_failed")
                    return True
                reasons.append("power_sample_failed")
                return True
            return False

        if client is not None:
            cleanup_ok = _stop_client(
                client, cleanup_deadline, clock, sleep, stop_wait=stop_cleanup_wait
            ) and cleanup_ok
        if server is not None:
            cleanup_ok = _stop_server(
                server, cleanup_deadline, clock, sleep, stop_wait=stop_cleanup_wait
            ) and cleanup_ok
        for thread in log_threads:
            thread.join(timeout=min(0.1, max(0.0, cleanup_deadline - clock())))
        log_budget.stop.set()
        for thread in log_threads:
            thread.join(timeout=max(0.0, cleanup_deadline - clock()))
            if thread.is_alive():
                cleanup_ok = False
        if log_budget.failed:
            cleanup_ok = False
        if log_budget.overflow and "log_overflow" not in reasons:
            reasons.append("log_overflow")
        if not cleanup_ok:
            reasons.append("owned_child_cleanup_failed")
        if clock() >= total_deadline and "total_timeout" not in reasons:
            reasons.append("total_timeout")

    # Post guards precede the immutable raw summary. Late retention outcomes
    # belong to the authoritative external lifecycle report, never a raw edit.
    try:
        if clock() >= total_deadline and "total_timeout" not in reasons:
            reasons.append("total_timeout")
        sample = _power_sample("post", bounded_power)
        power_samples.append(sample)
        if not _power_is_safe(sample):
            reasons.append("power_postcheck_failed")
    except TimeoutError:
        reasons.extend(["total_timeout", "power_postcheck_failed"])
    except Exception:  # noqa: BLE001
        reasons.append("power_postcheck_failed")

    if state.signum is not None:
        reasons.append("interrupted")
    result = None
    variant = "failure"
    try:
        result = run_owned(
            _retain_and_validate,
            (config, args.manifest, reasons, power_samples, cleanup_ok, client_status, started_at),
            {"deadline": total_deadline - 1, "clock": clock,
             "server_status": getattr(server, "returncode", None)},
            deadline=total_deadline - 1, clock=clock,
        )
        reasons.extend(result["reasons"])
        run_dir = Path(result["run_dir"]) if result["run_dir"] else None
        variant = "outcome"
    except TimeoutError:
        reasons.append("total_timeout")
        variant = "timeout"
    except Exception:  # noqa: BLE001
        reasons.append("retention_or_validation_failed")
    if clock() >= total_deadline - 1:
        reasons.append("total_timeout")
        variant = "timeout"
    if state.signum is not None:
        reasons.append("interrupted")
        variant = f"{variant}-interrupted" if variant in {"timeout", "failure"} else "interrupted"
    # The parent selects a snapshot; an owned worker performs the atomic commit
    # under the same deadline. A late stop changes our exit, not committed bytes.
    try:
        variant = _commit_report(config, variant, state, total_deadline, clock)
    except TimeoutError:
        reasons.append("total_timeout")
        variant = "timeout"
    except InterruptedError:
        reasons.append("interrupted")
        variant = "interrupted"
    except (OSError, RuntimeError):
        reasons.append("authoritative_report_commit_failed")
        variant = "failure"
    if clock() >= total_deadline:
        reasons.append("total_timeout")
        variant = "timeout"
    if state.signum is not None:
        reasons.append("interrupted")
        variant = "timeout-interrupted" if "timeout" in variant else "interrupted"
    if "timeout" in variant:
        reasons.append("total_timeout")
    if "interrupted" in variant:
        reasons.append("interrupted")
    if variant == "outcome" and result is not None:
        status = result["status"]
    else:
        status = "INVALID_EVIDENCE"
    verified = status == "ENGINE_EVENT_SMOKE_VERIFIED" and not reasons
    print(f"Engine-event smoke status: {status}")
    if run_dir is not None:
        print(f"Run bundle: {run_dir}")
    for reason in sorted(set(reasons)):
        print(f"Reason: {reason}")
    if state.count > 1:
        print("Reason: repeated_signal_retained")
    if state.signum == signal.SIGINT:
        return 130
    if state.signum == signal.SIGTERM:
        return 143
    return 0 if verified else 2


def _preflight_files(manifest: Path) -> dict[str, Any]:
    config = load_preparation_manifest(manifest, require_live=True)
    attest_prepared_inputs(config)
    return config


def _claim_run_root(config: Mapping[str, Any]) -> None:
    paths = config["paths"]
    Path(paths["run_root"]).mkdir(parents=True, exist_ok=False)
    Path(paths["report_root"]).mkdir(exist_ok=False)
    (Path(paths["report_root"]) / ".lifecycle-candidates").mkdir(exist_ok=False)
    _stage_lifecycle_candidates(config, reasons=(), summary=None)


def _atomic_candidate(path: Path, payload: Mapping[str, Any]) -> None:
    """Worker-only durable staging; never expose a partially written report."""
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as output:
        json.dump(payload, output, sort_keys=True, allow_nan=False)
        output.write("\n")
        output.flush()
        os.fsync(output.fileno())
        temporary = output.name
    os.replace(temporary, path)


def _stage_lifecycle_candidates(
    config: Mapping[str, Any], *, reasons: Sequence[str], summary: Mapping[str, Any] | None,
    status: str = "INVALID_EVIDENCE", validation: Any = None,
) -> None:
    """Stage alternative final outcomes privately, including timeout recovery.

    Only the parent selects a canonical result. Raw execution-summary.json is
    explicitly a pre-retention snapshot; this external summary is authoritative
    at its atomic commit point, not proof of subsequent launcher completion.
    """
    root = Path(config["paths"]["report_root"]) / ".lifecycle-candidates"
    raw_manifest = Path(config["paths"]["raw_output_dir"]) / "manifest.json"
    source_digest = hashlib.sha256(raw_manifest.read_bytes()).hexdigest() if raw_manifest.is_file() else None
    variants = {
        "outcome": (),
        "failure": ("retention_or_validation_failed",),
        "timeout": ("total_timeout",),
        "interrupted": ("interrupted",),
        "timeout-interrupted": ("total_timeout", "interrupted"),
        "failure-interrupted": ("retention_or_validation_failed", "interrupted"),
    }
    for name, extra in variants.items():
        stop_reasons = sorted({*reasons, *extra, *(summary or {}).get("stop_reasons", ())})
        saved_summary = dict(summary) if summary is not None else {"accounting_status": "NOT_RECOVERED"}
        saved_summary["stop_reasons"] = stop_reasons
        saved_summary["authoritative"] = True
        saved_summary["scope"] = "lifecycle_outcome_at_canonical_commit"
        if {"interrupted", "total_timeout"}.intersection(stop_reasons):
            saved_summary["execution_status"] = "STOPPED_PARTIAL"
        elif "retention_or_validation_failed" in stop_reasons:
            saved_summary["execution_status"] = "FAILED_SMOKE"
        if name != "outcome":
            saved_summary["integrity_status"] = "INVALID_EVIDENCE"
        payload = {
            "event_schema_version": "paper1.mlx_engine_events.v1",
            "source_manifest_sha256": source_digest,
            "status": status if name == "outcome" else "INVALID_EVIDENCE",
            "reasons": stop_reasons,
            "execution_summary": saved_summary,
            "capabilities": getattr(validation, "capabilities", {}),
            "metrics": list(getattr(validation, "metrics", ())),
            "qualification": "ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN",
            "authority": "launcher_lifecycle_including_post_guards_and_retention",
            "commit_contract": "atomic_snapshot; launcher_exit_confirms_commit_acknowledgement",
            "raw_execution_summary_scope": "pre_retention_snapshot_not_final_lifecycle",
            "raw_bundle": config["paths"]["raw_output_dir"],
        }
        _atomic_candidate(root / f"{name}.json", payload)


def _commit_report(
    config: Mapping[str, Any], variant: str, state: InterruptionState,
    deadline: float, clock: Callable[[], float],
) -> str:
    root = Path(config["paths"]["report_root"])
    target = root / f"{config['run_id']}-engine-events.json"

    def guarded(current: str) -> str:
        if clock() >= deadline - 1:
            current = "timeout"
        if state.signum is not None:
            if current in {"timeout", "timeout-interrupted"}:
                current = "timeout-interrupted"
            elif current in {"failure", "failure-interrupted"}:
                current = "failure-interrupted"
            else:
                current = "interrupted"
        return current

    signal_count = state.count
    variant = guarded(variant)
    run_owned(
        replace_report,
        (str(root / ".lifecycle-candidates" / f"{variant}.json"), str(target)), {},
        deadline=deadline, clock=clock, cancelled=lambda: state.count != signal_count,
    )
    # Once atomic replace completes, that snapshot is immutable. A timeout or
    # signal before acknowledgement is a nonzero launcher exit, not permission
    # to race a second writer against a possibly completed commit.
    return guarded(variant)


def _retain_and_validate(
    config: Mapping[str, Any], manifest: Path, reasons: list[str],
    power_samples: list[dict[str, object]], cleanup_ok: bool, client_status: int | None,
    started_at: datetime, *, deadline: float, clock: Callable[[], float],
    server_status: int | None = None,
) -> dict[str, Any]:
    """Owned offline worker: all recovery/fsync/publish/validate work stays here."""
    reasons = list(reasons)
    paths = {key: Path(value) for key, value in config["paths"].items()}
    _stage_lifecycle_candidates(config, reasons=reasons, summary=None)
    collection = _recover_collection(
        paths["client_staging"], reasons, workload_manifest=Path(config["workload_manifest"])
    )
    ledger = _client_ledger_state(
        paths["client_staging"], _fallback_workload(Path(config["workload_manifest"]))
    )
    execution_status = _execution_status(reasons, None, client_status, collection)
    coverage = "COMPLETE" if len(getattr(collection, "rows", ())) == 28 and not getattr(
        collection, "undispatched_ids", ()
    ) else "NOT_ASSESSED"
    integrity = _integrity_status(reasons)
    summary = {**ledger, "stop_reasons": sorted(set(reasons))}
    run_dir = None
    validation = None
    try:
        _remaining(deadline, clock)
        _write_launcher_server_artifacts(
            config, paths["server_staging"], paths["client_staging"], collection=collection,
            ledger=ledger, reasons=reasons, cleanup_ok=cleanup_ok, server_status=server_status,
        )
        summary = _load_optional_json(paths["server_staging"] / "execution-summary.json") or summary
        _stage_lifecycle_candidates(config, reasons=reasons, summary=summary)
        run = _run_record_from_manifest(
            config, collection=collection, execution_status=execution_status,
            integrity_status=integrity, coverage_status=coverage, power_samples=power_samples,
            reasons=reasons, started_at=started_at,
        )
        run_dir = finalize_event_bundle(
            run=run, collection=collection, server_staging=paths["server_staging"],
            preparation_manifest=manifest, workload_manifest=Path(config["workload_manifest"]),
            output_dir=paths["raw_output_dir"],
        )
        _remaining(deadline, clock)
        # Evidence-only validator output is provisional/private. It can never
        # become the canonical lifecycle report without the parent's guard.
        validation = validate_event_bundle(run_dir, paths["run_root"] / ".provisional-validation")
        reasons.extend(validation.reasons)
        _remaining(deadline, clock)
    except TimeoutError:
        reasons.append("total_timeout")
        execution_status = "STOPPED_PARTIAL"
    except Exception:  # noqa: BLE001 - retain available evidence and nonverified candidates
        reasons.append("retention_or_validation_failed")
        execution_status = "FAILED_SMOKE"
    status = _summary_status(
        execution_status, integrity, coverage,
        validation.status if validation is not None else "INVALID_EVIDENCE",
    )
    if reasons and status == "ENGINE_EVENT_SMOKE_VERIFIED":
        status = "FAILED_SMOKE"
    _stage_lifecycle_candidates(config, reasons=reasons, summary=summary, status=status, validation=validation)
    return {"status": status, "reasons": reasons, "run_dir": str(run_dir) if run_dir else None}


def _server_command(config: Mapping[str, Any], _staging: Path) -> list[str]:
    scheduler = config["scheduler_config"]
    return [
        str(ROOT / ".venv-mlx/bin/python"),
        "-B",
        "-m",
        "mlx_lm.server",
        "--model",
        config["model_snapshot"],
        "--host",
        "127.0.0.1",
        "--port",
        str(config["server"]["port"]),
        "--allowed-origins",
        f"http://127.0.0.1:{config['server']['port']}",
        "--temp",
        str(scheduler["temperature"]),
        "--max-tokens",
        str(scheduler["max_tokens"]),
        "--decode-concurrency",
        str(scheduler["decode_concurrency"]),
        "--prompt-concurrency",
        str(scheduler["prompt_concurrency"]),
        "--prefill-step-size",
        str(scheduler["prefill_step_size"]),
        "--prompt-cache-size",
        str(scheduler["prompt_cache_size"]),
    ]


def _client_command(manifest: Path, client_staging: Path) -> list[str]:
    python = ROOT / ".venv" / "bin" / "python"
    return [
        str(python),
        "-B",
        "-m",
        "paper1.cli",
        "mei-collect",
        "--manifest",
        str(manifest),
        "--staging-root",
        str(client_staging),
        "--confirm-engine-event-smoke",
    ]


def _server_env(config: Mapping[str, Any], staging: Path) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": f"{config['isolated_source']}:{SRC}",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PAPER1_MEI_RUN_ID": config["run_id"],
        "PAPER1_MEI_SERVER_INSTANCE_ID": f"{config['run_id']}-server",
        "PAPER1_MEI_ENABLED": "1",
        "PAPER1_MEI_STAGING_DIR": str(staging),
    }


def _client_env() -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(SRC),
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _recover_collection(
    client_staging: Path,
    reasons: list[str],
    *,
    workload_manifest: Path | None,
) -> SmokeCollection:
    try:
        return _collection_from_payload(read_staging_record(client_staging, "collection.json"))
    except (OSError, ValueError, TypeError, KeyError):
        reasons.append("missing_client_collection")

    try:
        workload = read_staging_record(client_staging, "workload.json")
    except (OSError, ValueError, TypeError, KeyError):
        workload = _fallback_workload(workload_manifest)
    attempts = workload.get("attempts", []) if isinstance(workload, dict) else []
    rows: list[tuple[int, RequestRecord]] = []
    response_ids: dict[str, str] = {}
    undispatched: list[str] = []
    for item in attempts:
        request_id = item.get("request_id") if isinstance(item, dict) else None
        if not isinstance(request_id, str):
            continue
        try:
            read_staging_record(client_staging, f"dispatch-{request_id}.json")
        except (OSError, ValueError, TypeError, KeyError):
            undispatched.append(request_id)
            continue
        try:
            result = read_staging_record(client_staging, f"result-{request_id}.json")
            row = RequestRecord.model_validate(result["row"])
            rows.append((int(result["completion_index"]), row))
            response_id = result.get("response_id")
            if isinstance(response_id, str) and response_id:
                response_ids[request_id] = response_id
        except (OSError, ValueError, TypeError, KeyError):
            continue
    rows.sort(key=lambda item: item[0])
    now = datetime.now(UTC)
    try:
        started_at = datetime.fromisoformat(str(workload.get("started_at")))
    except ValueError:
        started_at = now
    return SmokeCollection(
        rows=tuple(item[1] for item in rows),
        response_ids=response_ids,
        completed_order=tuple(item[1].request_id for item in rows),
        stop_reasons=("missing_client_collection",),
        undispatched_ids=tuple(undispatched),
        started_at=started_at,
        finished_at=now,
    )


def _fallback_workload(path: Path | None) -> dict[str, object]:
    if path is None:
        return {"attempts": []}
    try:
        value = strict_json_loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return {"attempts": []}
    return value if isinstance(value, dict) else {"attempts": []}


def _client_ledger_state(
    client_staging: Path, workload: Mapping[str, object]
) -> dict[str, list[str]]:
    """Classify every planned ID using only Task 5's checked records."""
    attempts = workload.get("attempts", [])
    planned = [
        item["request_id"]
        for item in attempts
        if isinstance(item, dict) and isinstance(item.get("request_id"), str)
    ] if isinstance(attempts, list) else []
    attempted: list[str] = []
    terminal: list[str] = []
    unresolved: list[str] = []
    undispatched: list[str] = []
    for request_id in planned:
        try:
            read_staging_record(client_staging, f"dispatch-{request_id}.json")
        except (OSError, ValueError, TypeError, KeyError):
            undispatched.append(request_id)
            continue
        attempted.append(request_id)
        try:
            result = read_staging_record(client_staging, f"result-{request_id}.json")
            row = RequestRecord.model_validate(result["row"])
        except (OSError, ValueError, TypeError, KeyError):
            unresolved.append(request_id)
            continue
        if row.request_status.value not in {"TIMED_OUT", "CONNECTION_ERROR"}:
            terminal.append(request_id)
    return {
        "planned_request_ids": planned,
        "attempted_request_ids": attempted,
        "terminal_request_ids": terminal,
        "unresolved_request_ids": unresolved,
        "undispatched_request_ids": undispatched,
    }


def _collection_from_payload(payload: Mapping[str, object]) -> SmokeCollection:
    return SmokeCollection(
        rows=tuple(RequestRecord.model_validate(row) for row in payload["rows"]),
        response_ids=dict(payload["response_ids"]),
        completed_order=tuple(payload["completed_order"]),
        stop_reasons=tuple(payload["stop_reasons"]),
        undispatched_ids=tuple(payload["undispatched_ids"]),
        started_at=datetime.fromisoformat(str(payload["started_at"])),
        finished_at=datetime.fromisoformat(str(payload["finished_at"])),
    )


def _run_record_from_manifest(
    config: Mapping[str, Any],
    *,
    collection: SmokeCollection,
    execution_status: str,
    integrity_status: str,
    coverage_status: str,
    power_samples: Sequence[Mapping[str, object]],
    reasons: Sequence[str],
    started_at: datetime | None = None,
) -> RunRecord:
    now = datetime.now(UTC)
    started = collection.started_at if started_at is None else started_at
    environment = config["environment_evidence"]
    return RunRecord(
        schema_version="1.0.0",
        run_id=config["run_id"],
        seed=int(config["seed"]),
        run_status=RunStatus.COMPLETED if execution_status == "COMPLETED" else RunStatus.ABORTED,
        started_at=started,
        finished_at=now,
        backend_kind=BackendKind.MLX,
        hardware_json=str(environment["hardware_json"]),
        os_version=str(environment["os_version"]),
        driver_version=None,
        cuda_version=None,
        power_thermal_settings_json=json.dumps({"samples": list(power_samples)}, sort_keys=True),
        model_name="Qwen2.5-3B-Instruct-4bit",
        model_revision=config["model_revision"],
        engine_version="mlx_lm==0.31.3",
        serving_config_json=json.dumps(config["scheduler_config"], sort_keys=True),
        workload_generator_version="mei-v1",
        workload_config_json=json.dumps(
            {
                "scope": "ENGINE_EVENT_DEBUG",
                "execution_status": execution_status,
                "integrity_status": integrity_status,
                "coverage_status": coverage_status,
                "stop_reasons": list(collection.stop_reasons),
                "undispatched_ids": list(collection.undispatched_ids),
                "launcher_reasons": sorted(set(reasons)),
            },
            sort_keys=True,
        ),
        warmup_policy_json='{"setup_requests":4,"setup_is_stability_evidence":false}',
        measurement_window_start_at=collection.started_at,
        measurement_window_end_at=collection.finished_at,
        arrival_process="engine_event_debug_grouped_smoke",
        target_load=0.0,
        generation_mode=GenerationMode.NATURAL_EOS,
        deadlines_ms=[60000.0],
        logs_json='{"bounded":true,"client":"client.log","server":"server.log"}',
        checksums_json='{"publication":"Task6"}',
    )


def _verify_runtime_attestation(config: Mapping[str, Any], result: Mapping[str, Any]) -> None:
    if not isinstance(result, Mapping) or set(result) != {"imported_mlx_lm", "runtime_versions"}:
        raise TypeError("runtime_attestation_failed")
    imported = Path(result["imported_mlx_lm"]).resolve()
    isolated = Path(config["isolated_source"]).resolve()
    if isolated not in imported.parents or imported.parent.name != "mlx_lm":
        raise ValueError("runtime_import_escaped_isolated_source")
    if result["runtime_versions"] != config["runtime_versions"]:
        raise ValueError("runtime_version_attestation_failed")


def _attest_runtime(config: Mapping[str, Any], *, timeout_s: float = 30) -> Mapping[str, Any]:
    code = (
        "import importlib.metadata,json,mlx_lm;"
        "print(json.dumps({'imported_mlx_lm':mlx_lm.__file__,"
        "'runtime_versions':{'mlx':importlib.metadata.version('mlx'),"
        "'mlx_metal':importlib.metadata.version('mlx-metal'),"
        "'mlx_lm':importlib.metadata.version('mlx-lm'),"
        "'transformers':importlib.metadata.version('transformers')}}))"
    )
    completed = subprocess.run(
        [str(ROOT / ".venv-mlx/bin/python"), "-B", "-c", code],
        cwd=ROOT,
        env=_server_env(config, Path(config["paths"]["server_staging"])),
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    if completed.returncode != 0:
        raise ValueError("runtime_attestation_failed")
    value = json.loads(completed.stdout)
    if not isinstance(value, dict):
        raise TypeError("runtime_attestation_failed")
    return value


def _watch_readiness(
    *,
    server: Any,
    wait_ready: Callable[..., bool],
    base_url: str,
    model_snapshot: Path,
    readiness_timeout_s: float,
    total_deadline: float,
    power_interval_s: float,
    check_power: Callable[[str], object],
    power_samples: list[dict[str, object]],
    log_paths: Sequence[Path],
    log_limit: int,
    log_size: Callable[[Sequence[Path]], int],
    interruption: InterruptionState,
    stop_file: Path,
    reasons: list[str],
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> bool:
    readiness_deadline = min(total_deadline, clock() + readiness_timeout_s)
    next_power = clock() + power_interval_s
    ready = False
    while True:
        now = clock()
        if interruption.signum is not None:
            reasons.append("interrupted")
            _request_stop(stop_file)
            return False
        if server.poll() is not None:
            reasons.append("server_early_exit")
            return False
        if log_size(log_paths) > log_limit:
            reasons.append("log_overflow")
            _request_stop(stop_file)
            return False
        if now >= next_power:
            sample = _power_sample("sample", check_power)
            power_samples.append(sample)
            next_power = now + power_interval_s
            if not _power_is_safe(sample):
                reasons.append("power_sample_failed")
                _request_stop(stop_file)
                return False
        if now >= readiness_deadline:
            reasons.append("total_timeout" if now >= total_deadline else "readiness_timeout")
            return False
        if ready:
            return True
        ready = wait_ready(server, base_url, min(1.0, readiness_deadline - now), clock, model_snapshot)
        sleep(0.05)


def _monitor_client(
    *,
    client: Any,
    server: Any,
    stop_file: Path,
    log_paths: Sequence[Path],
    log_limit: int,
    client_timeout_s: float,
    total_deadline: float,
    power_interval_s: float,
    check_power: Callable[[str], object],
    power_samples: list[dict[str, object]],
    log_size: Callable[[Sequence[Path]], int],
    interruption: InterruptionState,
    reasons: list[str],
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> int | None:
    client_deadline = clock() + client_timeout_s
    next_power = clock() + power_interval_s
    while True:
        now = clock()
        if interruption.signum is not None:
            reasons.append("interrupted")
            _request_stop(stop_file)
            return None
        if server.poll() is not None:
            reasons.append("server_early_exit")
            _request_stop(stop_file)
            return None
        if log_size(log_paths) > log_limit:
            reasons.append("log_overflow")
            _request_stop(stop_file)
            return None
        if now >= next_power:
            sample = _power_sample("sample", check_power)
            power_samples.append(sample)
            next_power = now + power_interval_s
            if not _power_is_safe(sample):
                reasons.append("power_sample_failed")
                _request_stop(stop_file)
                return None
        if now >= total_deadline:
            reasons.append("total_timeout")
            _request_stop(stop_file)
            return None
        if now >= client_deadline:
            reasons.append("client_timeout")
            _request_stop(stop_file)
            return None
        status = client.poll()
        if status is not None:
            return status
        sleep(0.05)


def _request_stop(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    os.close(descriptor)


def _stop_client(
    process: Any, deadline: float, clock: Callable[[], float], sleep: Callable[[float], None],
    *, stop_wait: Callable[[], bool] | None = None,
) -> bool:
    if process.poll() is None:
        process.terminate()
    return _bounded_wait(process, deadline, clock, sleep, stop_wait=stop_wait)


def _stop_server(
    process: Any, deadline: float, clock: Callable[[], float], sleep: Callable[[float], None],
    *, stop_wait: Callable[[], bool] | None = None,
) -> bool:
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
    stopped = _bounded_wait(process, deadline, clock, sleep, stop_wait=stop_wait)
    return stopped and process.returncode == 0


def _bounded_wait(
    process: Any, deadline: float, clock: Callable[[], float], sleep: Callable[[float], None],
    *, stop_wait: Callable[[], bool] | None = None,
) -> bool:
    if process.poll() is not None:
        process.wait(timeout=0)
        return True
    while (remaining := deadline - clock()) > 0:
        if stop_wait is not None and stop_wait():
            break
        remaining = max(0.0, deadline - clock())
        try:
            process.wait(timeout=min(0.05, remaining))
            return process.poll() is not None
        except subprocess.TimeoutExpired:
            sleep(min(0.05, max(0.0, deadline - clock())))
    if process.poll() is None:
        process.kill()
        try:
            process.wait(timeout=min(0.1, max(0.0, deadline - clock())))
        except subprocess.TimeoutExpired:
            pass
        return False  # Forced termination is never successful graceful cleanup.
    return True


def _write_launcher_server_artifacts(
    config: Mapping[str, Any],
    server_staging: Path,
    _client_staging: Path,
    *,
    collection: SmokeCollection,
    ledger: Mapping[str, Sequence[str]],
    reasons: Sequence[str],
    cleanup_ok: bool,
    server_status: int | None = None,
) -> None:
    if server_staging.exists():
        if server_staging.is_symlink() or not server_staging.is_dir():
            raise ValueError("invalid server staging")
    else:
        server_staging.mkdir(parents=False, exist_ok=False)
    health = _load_optional_json(server_staging / "recorder-health.json")
    workload = strict_json_loads(Path(config["workload_manifest"]).read_text(encoding="utf-8"))
    attempts = workload.get("attempts", []) if isinstance(workload, dict) else []
    planned = [item["request_id"] for item in attempts if isinstance(item, dict)]
    row_ids = [row.request_id for row in collection.rows]
    attempted = list(dict.fromkeys([*ledger["attempted_request_ids"], *row_ids]))
    unresolved = list(dict.fromkeys([
        *ledger["unresolved_request_ids"],
        *(request_id for request_id in attempted if request_id not in row_ids),
    ]))
    incomplete = {"TIMED_OUT", "CONNECTION_ERROR"}
    terminal = [
        row.request_id for row in collection.rows if row.request_status.value not in incomplete
    ]
    undispatched = [request_id for request_id in planned if request_id not in attempted]
    execution = {
        "scope": "pre_retention_snapshot_not_final_lifecycle",
        "execution_status": _execution_status(reasons, None, 0, collection),
        "integrity_status": _integrity_status(reasons),
        "planned_request_ids": planned,
        "setup_request_ids": planned[:4],
        "smoke_request_ids": planned[4:],
        "attempted_request_ids": attempted,
        "terminal_request_ids": terminal,
        "unresolved_request_ids": unresolved,
        "undispatched_request_ids": undispatched,
        "stop_reasons": sorted({*reasons, *collection.stop_reasons}),
        "hard_crash": not cleanup_ok,
        "server_exit_code": server_status,
        "recorder_health": health
        or {
            "enabled": True,
            "buffer_capacity_events": config["logger_config"]["buffer_capacity_events"],
            "overflow_count": 0,
            "recorder_error_count": 0,
            "flush_failed": True,
            "flushed": False,
            "event_count": 0,
            "join_count": 0,
        },
    }
    instance = f"{config['run_id']}-server"
    manifest = {
        "instrumentation_version": config["instrumentation_version"],
        "event_semantics_version": config["event_semantics_version"],
        "event_schema_version": config["event_schema_version"],
        "run_id": config["run_id"],
        "server_instance_id": instance,
        "logger_enabled": config["logger_config"]["enabled"],
        "logger_buffer_mode": config["logger_config"]["buffer_mode"],
        "logger_buffer_capacity_events": config["logger_config"]["buffer_capacity_events"],
        "clock_domain": {
            "server_instance_id": instance,
            "primitive": config["clock_contract"]["primitive"],
            "resolution_ns": max(1, round(time.get_clock_info("perf_counter").resolution * 1e9)),
        },
        "source_provenance": config["source_provenance"],
        "verified_source_provenance": config["source_provenance"],
        "supported_path": "single_process_batchable_text_chat",
        "mlx_version": config["runtime_versions"]["mlx"],
        "mlx_metal_version": config["runtime_versions"]["mlx_metal"],
        "mlx_lm_version": config["runtime_versions"]["mlx_lm"],
        "model_revision": config["model_revision"],
        "scheduler_config": {
            "decode_concurrency": config["scheduler_config"]["decode_concurrency"],
            "prompt_concurrency": config["scheduler_config"]["prompt_concurrency"],
            "prefill_step": config["scheduler_config"]["prefill_step_size"],
            "prompt_cache_capacity": config["scheduler_config"]["prompt_cache_size"],
        },
    }
    _write_json_exclusive(server_staging / "instrumentation-manifest.json", manifest)
    _write_json_exclusive(server_staging / "execution-summary.json", execution)


def _write_json_exclusive(path: Path, value: object) -> None:
    raw = json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":")) + "\n"
    with path.open("x", encoding="utf-8") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def _load_optional_json(path: Path) -> dict[str, object] | None:
    try:
        value = strict_json_loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _execution_status(
    reasons: Sequence[str], signum: int | None, client_status: int | None, collection: SmokeCollection
) -> str:
    if signum is not None or getattr(collection, "undispatched_ids", ()) or getattr(
        collection, "stop_reasons", ()
    ) or any(
        reason in reasons for reason in ("power_sample_failed", "client_timeout", "total_timeout")
    ):
        return "STOPPED_PARTIAL"
    if reasons or client_status != 0 or any(
        row.request_status.value != "COMPLETED" for row in getattr(collection, "rows", ())
    ):
        return "FAILED_SMOKE"
    return "COMPLETED"


def _integrity_status(reasons: Sequence[str]) -> str:
    integrity_reasons = {
        "owned_child_cleanup_failed",
        "launcher_artifact_write_failed",
        "lifecycle_exception",
    }
    if integrity_reasons.intersection(reasons):
        return "INVALID_EVIDENCE"
    return "VALID_PARTIAL" if reasons else "PENDING_OFFLINE_VALIDATION"


def _summary_status(
    execution_status: str,
    integrity_status: str,
    coverage_status: str,
    validation_status: str,
) -> str:
    if integrity_status == "INVALID_EVIDENCE" or validation_status == "INVALID_EVIDENCE":
        return "INVALID_EVIDENCE"
    if "STOPPED_PARTIAL" in {execution_status, validation_status}:
        return "STOPPED_PARTIAL"
    if "FAILED_SMOKE" in {execution_status, validation_status}:
        return "FAILED_SMOKE"
    if coverage_status != "COMPLETE" or validation_status == "INCONCLUSIVE_COVERAGE":
        return "INCONCLUSIVE_COVERAGE"
    return validation_status


def _install_signal_handlers(state: InterruptionState) -> tuple[tuple[int, Any], ...]:
    previous: list[tuple[int, Any]] = []
    try:
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous.append((signum, signal.getsignal(signum)))
            signal.signal(signum, state.request)
    except ValueError:
        return ()
    return tuple(previous)


def _restore_signal_handlers(previous: Sequence[tuple[int, Any]]) -> None:
    for signum, handler in previous:
        signal.signal(signum, handler)


def _power_sample(stage: str, check: Callable[[str], object]) -> dict[str, object]:
    value = check(stage)
    if isinstance(value, bool):
        return {
            "stage": stage,
            "captured_at_utc": datetime.now(UTC).isoformat(),
            "ac_power": value,
            "low_power_mode": False,
            "thermal_warning": not value,
        }
    if not isinstance(value, Mapping):
        raise TypeError("invalid power sample")
    sample = dict(value)
    sample["stage"] = stage
    sample["captured_at_utc"] = datetime.now(UTC).isoformat()
    return sample


def _power_is_safe(sample: Mapping[str, object]) -> bool:
    thermal_warning = sample.get("thermal_warning")
    return (
        sample.get("ac_power") is True
        and sample.get("low_power_mode") is False
        and (thermal_warning is False or thermal_warning is None)
    )


def _log_size(paths: Sequence[Path]) -> int:
    return sum(path.stat().st_size for path in paths if path.exists())


def _captured_log_size(
    paths: Sequence[Path], budget: _BoundedLogBudget, size: Callable[[Sequence[Path]], int]
) -> int:
    return max(size(paths), budget.limit + 1 if budget.overflow or budget.failed else 0)


def _start_bounded_log_capture(
    stream: Any, path: Path, budget: _BoundedLogBudget
) -> threading.Thread | None:
    if stream is None:
        path.open("xb").close()
        return None

    def drain() -> None:
        try:
            try:
                descriptor = stream.fileno()
            except (AttributeError, OSError):
                descriptor = None  # In-memory test streams only.
            with path.open("xb") as output:
                while not budget.stop.is_set():
                    if descriptor is not None:
                        if not select.select([descriptor], [], [], 0.05)[0]:
                            continue
                        chunk = os.read(descriptor, 64 * 1024)
                    else:
                        chunk = stream.read(64 * 1024)
                    if not chunk:
                        break
                    retained = budget.retain(chunk)
                    if retained:
                        output.write(retained)
                output.flush()
                os.fsync(output.fileno())
        except OSError:
            budget.failed = True
        finally:
            stream.close()

    thread = threading.Thread(target=drain, name=f"paper1-log-{path.name}", daemon=True)
    thread.start()
    return thread


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _wait_ready(
    process: Any,
    base_url: str,
    timeout_s: int,
    clock: Callable[[], float],
    model_snapshot: Path,
) -> bool:
    deadline = clock() + timeout_s
    while clock() <= deadline:
        if process.poll() is not None:
            return False
        try:
            request = Request(
                f"{base_url.rstrip('/')}/models", headers={"Accept": "application/json"}
            )
            with urlopen(request, timeout=1) as response:
                payload = strict_json_loads(response.read().decode("utf-8"))
            models = payload.get("data") if isinstance(payload, dict) else None
            if isinstance(models, list) and any(
                isinstance(item, dict) and item.get("id") == str(model_snapshot)
                for item in models
            ):
                return True
        except (OSError, ValueError, json.JSONDecodeError, UnicodeError):
            time.sleep(0.1)
    return False


def _remaining(deadline: float, clock: Callable[[], float]) -> float:
    remaining = deadline - clock()
    if remaining <= 0:
        raise TimeoutError("total_timeout")
    return remaining


def _check_power(
    _stage: str, *, deadline: float | None = None, clock: Callable[[], float] = time.monotonic
) -> dict[str, object]:
    deadline = clock() + 15.0 if deadline is None else deadline
    battery = subprocess.run(
        ["pmset", "-g", "batt"], capture_output=True, text=True,
        timeout=min(5.0, _remaining(deadline, clock)), check=False,
    )
    settings = subprocess.run(
        ["pmset", "-g", "custom"], capture_output=True, text=True,
        timeout=min(5.0, _remaining(deadline, clock)), check=False,
    )
    thermal = subprocess.run(
        ["pmset", "-g", "therm"], capture_output=True, text=True,
        timeout=min(5.0, _remaining(deadline, clock)), check=False,
    )
    if battery.returncode != 0 or settings.returncode != 0 or thermal.returncode != 0:
        raise OSError("power state unavailable")
    return {
        "ac_power": "ac power" in battery.stdout.lower(),
        "low_power_mode": any(
            line.strip().startswith("lowpowermode") and line.split()[-1] == "1"
            for line in settings.stdout.splitlines()
        ),
        "thermal_warning": _thermal_warning_state(thermal.stdout),
    }


def _thermal_warning_state(raw: str) -> bool | None:
    clear = False
    for line in raw.splitlines():
        lowered = line.strip().lower()
        if "thermal warning" not in lowered and "performance warning" not in lowered:
            continue
        if (
            "failed" in lowered
            or "error" in lowered
            or "unavailable" in lowered
            or ("no " in lowered and "recorded" in lowered)
        ):
            continue
        _, separator, value = lowered.partition(":")
        if separator and value.strip() in {"0", "no", "false", "none", "normal", "nominal"}:
            clear = True
            continue
        if lowered.startswith(("no thermal warning", "no performance warning")):
            clear = True
            continue
        return True
    return False if clear else None


if __name__ == "__main__":
    raise SystemExit(main())
