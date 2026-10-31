"""Direct owned-child lifecycle; produces evidence, never statistical status."""

from __future__ import annotations

import math
import os
import re
import signal
import socket
import subprocess
import time
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from paper1.engine_event_source import _open_directory
from paper1.engine_overhead_artifacts import (
    _read_bundle,
    attest_condition_bundle,
    publish_condition_bundle,
)
from paper1.engine_overhead_collection import (
    _decode_collection,
    _read_file,
    _read_tree,
    read_condition_collection,
)
from paper1.engine_overhead_condition_validation import validate_overhead_condition_bundle
from paper1.engine_overhead_evidence import (
    ConditionExecution,
    EnvironmentEntry,
    FileDigest,
    LifecycleConditionRef,
    LifecycleRecord,
    LifecycleState,
    PowerSample,
    ResolvedModuleEvidence,
)
from paper1.engine_overhead_server_worker import (
    atomic_publish,
    canonical,
    confirmed_preparation,
    pinned_server_args,
    read_startup,
    server_environment,
)
from paper1.json_evidence import strict_json_loads
from paper1.records import RequestStatus


class LifecycleStop(Exception):
    """A stable evidence reason, not exception text from arbitrary processes."""


class LifecycleInterrupted(Exception):
    """A signal was observed at/after immutable commit; carry evidence unchanged."""

    def __init__(self, record: LifecycleRecord, signum: int):
        self.record = record
        self.signum = signum
        super().__init__(f"lifecycle interrupted by signal {signum}")


def listener_available(preparation) -> bool:
    http = preparation.environment_contract["http"]
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((http["host"], http["port"]))
        except OSError:
            return False
    return True


def listener_owner(preparation, *, timeout: float) -> int | None:
    """Read-only bounded socket ownership evidence; malformed output fails closed."""
    http = preparation.environment_contract["http"]
    result = subprocess.run(["/usr/sbin/lsof", "-nP", f"-iTCP:{http['port']}",
        "-sTCP:LISTEN", "-Ts", "-F", "pfnT"], capture_output=True, text=True,
        timeout=timeout, check=False)
    if result.returncode == 1 and not result.stdout and not result.stderr:
        return None
    if result.returncode != 0 or result.stderr:
        raise OSError("listener ownership unavailable")
    # One IPv4 loopback listener owned by exactly one positive PID. macOS may
    # append one receive and one send queue record, in either order. Reject
    # wildcard, wrong-port, duplicate/multiple socket/process or state records.
    pattern = rf"p([1-9][0-9]*)\nf[0-9]+\nn{re.escape(http['host'])}:{http['port']}\nTST=LISTEN\n"
    queues = r"(?:TQR=[0-9]+\nTQS=[0-9]+\n|TQS=[0-9]+\nTQR=[0-9]+\n)?"
    match = re.fullmatch(pattern + queues, result.stdout)
    if match is None:
        raise ValueError("listener ownership evidence is not exact")
    return int(match.group(1))


def owned_server_ready(preparation, pid: int, timeout: float) -> bool:
    owner = listener_owner(preparation, timeout=timeout)
    if owner is None:
        return False
    if owner != pid:
        raise LifecycleStop("foreign_listener")
    return True


server_ready = owned_server_ready


def capture_power(*, timeout: float = 3.0) -> dict:
    """Bounded OS captures; unknown thermal information remains unknown."""
    captures = {}
    deadline = time.monotonic() + timeout
    for name, args in (("battery", ["batt"]), ("settings", ["custom"]), ("thermal", ["therm"])):
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired("pmset", timeout)
            result = subprocess.run(["/usr/bin/pmset", "-g", *args], capture_output=True,
                                    text=True, timeout=min(1.0, remaining), check=False)
            captures[name] = {"returncode": result.returncode, "stdout": result.stdout,
                              "stderr": result.stderr}
        except (OSError, subprocess.TimeoutExpired) as exc:
            captures[name] = {"error": type(exc).__name__}
    battery = captures["battery"].get("stdout", "")
    settings = captures["settings"].get("stdout", "")
    thermal = captures["thermal"].get("stdout", "")
    low = re.findall(r"\blowpowermode\s+(\d+)\b", settings)
    # An unknown low-power state fails closed, unlike explicitly unknown thermal.
    warning = None
    for line in thermal.lower().splitlines():
        if "thermal warning" not in line and "performance warning" not in line:
            continue
        if any(value in line for value in ("failed", "error", "unavailable", "recorded")):
            continue
        _, _, value = line.partition(":")
        if line.strip().startswith(("no thermal warning", "no performance warning")) or value.strip() in {"0", "no", "false", "none", "normal", "nominal"}:
            warning = False if warning is None else warning
        else:
            warning = True
    return {"ac_power": captures["battery"].get("returncode") == 0 and "'AC Power'" in battery,
            "low_power_mode": captures["settings"].get("returncode") != 0 or not low or any(v != "0" for v in low),
            "thermal_warning": warning, "raw": canonical(captures).decode()}


def spawn_logged(process_factory, argv, *, env, stage, kind):
    """Keep child diagnostics in its exclusive staging without pipe deadlocks."""
    fd = _open_directory(stage)
    try:
        log_fd = os.open(kind + ".log", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=fd)
        with os.fdopen(log_fd, "wb") as log:
            return process_factory(argv, env=env, start_new_session=True,
                                   stdout=log, stderr=subprocess.STDOUT)
    finally:
        os.close(fd)


def verify_engine_evidence(preparation, run, startup) -> tuple[bool, bool | None]:
    engine = Path(preparation.paths["staging_root"]) / run.run_id / "engine"
    if run.condition.value != "C":
        if os.path.lexists(engine):
            raise LifecycleStop("unexpected_engine_evidence")
        if run.condition.value == "B" and startup["logger_enabled"] is not False:
            raise LifecycleStop("logger_not_disabled")
        return False, None
    files = _read_tree(engine, {"events.jsonl", "joins.json", "recorder-health.json"})
    health = strict_json_loads(files["recorder-health.json"])
    if (type(health) is not dict or health.get("enabled") is not True
            or health.get("sealed") is not True or health.get("flushed") is not True
            or health.get("flush_failed") is not False or health.get("flush_error") is not None):
        raise LifecycleStop("engine_flush_incomplete")
    return True, True


def finalize_execution(preparation, run, startup, collection, samples, server, client,
                       started, engine_state) -> ConditionExecution:
    planned = tuple(a.pair_key for a in run.attempts)
    undispatched = collection.undispatched_pair_keys
    attempted = tuple(k for k in planned if k not in undispatched)
    terminal = tuple(r.pair_key for r in collection.rows)
    failed = tuple(r.pair_key for r in collection.rows if r.status is not RequestStatus.COMPLETED)
    return ConditionExecution(
        schema_version=ConditionExecution.schema, study_id=preparation.study_id, run_id=run.run_id,
        block_index=run.block_index, order_position=run.order_position, condition=run.condition,
        source_root=startup["source_root"],
        resolved_module_paths=tuple(ResolvedModuleEvidence.from_payload(v) for v in startup["resolved_module_paths"]),
        protected_source_hashes=tuple(FileDigest.from_payload(v) for v in startup["protected_source_hashes"]),
        logger_enabled=startup["logger_enabled"], logger_schema_version=startup["logger_schema_version"],
        instrumentation_environment=tuple(EnvironmentEntry.from_payload(v) for v in startup["instrumentation_environment"]),
        planned_pair_keys=planned, attempted_pair_keys=attempted, terminal_pair_keys=terminal,
        failed_pair_keys=failed, undispatched_pair_keys=undispatched, planned_count=16,
        attempted_count=len(attempted), terminal_count=len(terminal), failed_count=len(failed),
        undispatched_count=len(undispatched), setup_count=4, measured_count=12,
        started_at_utc=started, finished_at_utc=datetime.now(UTC),
        power_samples=tuple(sorted(samples, key=lambda p: (p.captured_at_utc, p.monotonic_ns, p.stage))),
        server_pid=server.pid, client_pid=client.pid, server_exit_code=server.returncode,
        client_exit_code=client.returncode, stop_reasons=collection.stop_reasons,
        cleanup_started=True, cleanup_complete=True, listener_released=True,
        engine_staging_present=engine_state[0], engine_flush_complete=engine_state[1])


def verify_published_pairing(preparation, preparation_digest, refs, *, block_index):
    """Reopen retained same-block evidence before permitting another launch."""
    observed = {}
    try:
        for run, ref in zip(preparation.plan.runs, refs, strict=True):
            if run.block_index != block_index or ref.state not in {
                    LifecycleState.BUNDLE_PUBLISHED, LifecycleState.C_VALIDATED}:
                continue
            path = Path(preparation.paths["condition_bundle_root"]) / run.run_id
            manifest, raw, files = _read_bundle(path)
            if (sha256(raw).hexdigest() != ref.condition_bundle_manifest_sha256
                    or manifest.preparation_manifest_sha256 != preparation_digest
                    or manifest.run_id != run.run_id):
                raise ValueError("published pairing evidence is not bound")
            collection = _decode_collection(files, run)
            if collection.stop_reasons or collection.undispatched_pair_keys:
                raise ValueError("published pairing evidence is incomplete")
            for row in collection.rows:
                key = (row.block_index, row.pair_key)
                value = (row.input_tokens, row.output_tokens_actual, row.finish_reason)
                if key in observed and observed[key] != value:
                    raise LifecycleStop("cross_condition_token_finish_mismatch")
                observed[key] = value
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise LifecycleStop("pairing_evidence_invalid") from exc


def stop_owned(process, *, deadline, clock, service=None, shutdown_requested=None) -> bool:
    """Terminate/kill/reap exactly this Popen child, never its process group."""
    if process is None:
        return True

    def wait_until(limit):
        while True:
            # Service time is part of this wait phase and the shared cleanup
            # budget, never the later condition deadline. Expired phases still
            # perform a nonblocking reap, but cannot start another capture.
            interval = service(limit) if service is not None and clock() < limit else 30.0
            remaining = max(0.0, limit - clock())
            try:
                return process.wait(timeout=min(remaining, interval))
            except subprocess.TimeoutExpired:
                if clock() >= limit:
                    raise

    try:
        try:
            if process.poll() is None:
                if shutdown_requested is not None:
                    shutdown_requested()
                process.terminate()
            wait_until(clock() + max(0.0, min(15.0, (deadline - clock()) / 2)))
            return True
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
            wait_until(deadline)
            return True
    except (OSError, subprocess.TimeoutExpired):
        return False


def run_inner_lifecycle(manifest_path: Path, *, absolute_study_deadline: float,
                        process_factory=subprocess.Popen, clock=time.monotonic,
                        sleep=time.sleep, power_check=capture_power) -> LifecycleRecord:
    """Consume an inherited capability, dispatch once, and finalize 18 refs once.

    Cleanup reserves the last 30 seconds inside each 240-second condition. All
    polling, graceful waits and cooldowns are clipped by the inherited study cap.
    Signal handlers request stop; owned cleanup and final publication still run.
    """
    origin = clock()
    if (type(absolute_study_deadline) not in {int, float}
            or not math.isfinite(absolute_study_deadline) or absolute_study_deadline <= 0
            or absolute_study_deadline > origin + 3600):
        raise ValueError("invalid inherited study deadline")
    preparation, digest = confirmed_preparation(Path(manifest_path))
    record_path = Path(preparation.paths["lifecycle_root"]) / "lifecycle.json"
    if os.path.lexists(record_path):
        raise FileExistsError(record_path)
    refs = [LifecycleConditionRef(r.run_id, r.block_index, r.order_position, r.condition,
            LifecycleState.PLANNED_NOT_STARTED, None, None, None, None) for r in preparation.plan.runs]
    started = datetime.now(UTC)
    reasons = set()
    cooldowns = 0
    no_owned, released = True, False
    final_power = None
    requested_signal = None
    previous = {}

    def interrupted(signum, frame):
        nonlocal requested_signal
        requested_signal = signum

    def check(deadline, *, ignore_signal=False):
        if requested_signal is not None and not ignore_signal:
            raise LifecycleStop("signal_" + str(requested_signal))
        if clock() >= deadline:
            raise LifecycleStop("study_deadline" if clock() >= absolute_study_deadline else "condition_deadline")

    def verify_listener_release(cleanup_deadline):
        nonlocal released
        released = False
        remaining = cleanup_deadline - clock()
        if remaining <= 0:
            raise LifecycleStop("cleanup_deadline")
        try:
            owner = listener_owner(preparation, timeout=min(3.0, remaining))
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            raise LifecycleStop("listener_probe_failed") from exc
        if clock() >= cleanup_deadline:
            raise LifecycleStop("cleanup_deadline")
        if owner is not None:
            raise LifecycleStop("listener_leak")
        released = True

    def power(stage, destination, number, deadline, *, ignore_signal=False):
        nonlocal final_power
        check(deadline, ignore_signal=ignore_signal)
        capture = (capture_power(timeout=min(3.0, deadline - clock()))
                   if power_check is capture_power else power_check())
        raw = capture["raw"].encode("utf-8")
        sample = PowerSample(datetime.now(UTC), int(clock() * 1e9), stage,
            capture["ac_power"], capture["low_power_mode"], capture["thermal_warning"], sha256(raw).hexdigest())
        atomic_publish(destination / f"power-{number:03d}-{stage}.txt", raw)
        final_power = sample
        if not sample.ac_power or sample.low_power_mode or sample.thermal_warning is True:
            raise LifecycleStop("power_unsafe")
        check(deadline, ignore_signal=ignore_signal)
        return sample

    try:
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, interrupted)
        for index, run in enumerate(preparation.plan.runs):
            server = client = None
            server_shutdown_requested = False
            next_power = clock() + 30
            publication_started = False
            bundle_path = Path(preparation.paths["condition_bundle_root"]) / run.run_id
            stage = Path(preparation.paths["staging_root"]) / run.run_id
            samples = []
            condition_start = datetime.now(UTC)
            deadline = min(absolute_study_deadline, clock() + preparation.deadlines["condition_s"])
            cleanup_done = False

            def mark_shutdown():
                nonlocal server_shutdown_requested
                server_shutdown_requested = True

            def cleanup_service(wait_deadline, server_get=lambda: server, client_get=lambda: client,
                                samples=samples, deadline=deadline, stage=stage):
                nonlocal next_power
                deadline = min(deadline, wait_deadline)
                active = any(p is not None and p.poll() is None for p in (client_get(), server_get()))
                if active and clock() >= next_power and clock() < deadline:
                    try:
                        samples.append(power("RUNNING", stage, len(samples), deadline, ignore_signal=True))
                    except (LifecycleStop, OSError, ValueError, TypeError, KeyError):
                        reasons.add("cleanup_power_failed")
                    next_power = clock() + 30
                return min(1.0, max(0.0, next_power - clock())) if active and clock() < deadline else 1.0

            try:
                check(deadline)
                if os.path.lexists(bundle_path):
                    raise FileExistsError(bundle_path)
                parent_fd = _open_directory(stage.parent)
                try:
                    os.mkdir(stage.name, 0o700, dir_fd=parent_fd)
                finally:
                    os.close(parent_fd)
                samples.append(power("PRE_LAUNCH", stage, 0, deadline))
                released = listener_available(preparation)
                if not released:
                    raise LifecycleStop("occupied_listener")
                refs[index] = replace(refs[index], state=LifecycleState.STARTED_NO_BUNDLE)
                check(deadline)
                env = server_environment(preparation, run, os.environ)
                python = preparation.environment_contract["runtime_identity"]["python_launch"]["path"]
                startup_path = stage / "server-startup.json"
                server = spawn_logged(process_factory, [python, "-S", "-m", "paper1.engine_overhead_server_worker",
                    "--manifest", str(manifest_path), "--condition-run-id", run.run_id,
                    "--startup-attestation", str(startup_path), "--", *pinned_server_args(preparation)],
                    env=env, stage=stage, kind="server")
                no_owned, released = False, False
                next_power = clock() + 30
                # Always preserve a cleanup allowance inside the complete budget.
                dispatch_deadline = deadline - min(preparation.deadlines["cleanup_s"],
                                                   max(0, deadline - clock()) / 2)

                def poll(dispatch_deadline=dispatch_deadline, server=server, samples=samples, stage=stage):
                    nonlocal next_power
                    check(dispatch_deadline)
                    if server.poll() is not None:
                        raise LifecycleStop("server_exited")
                    if clock() >= next_power:
                        samples.append(power("RUNNING", stage, len(samples), dispatch_deadline))
                        next_power = clock() + 30

                while True:
                    poll()
                    if os.path.lexists(startup_path):
                        startup = read_startup(startup_path, preparation, run, server.pid)
                        if server_ready(preparation, server.pid, timeout=min(0.1, dispatch_deadline - clock())):
                            break
                    sleep(min(0.1, max(0.0, dispatch_deadline - clock()), max(0.0, next_power - clock())))
                client_env = server_environment(preparation, run, os.environ)
                controls = preparation.environment_contract["private_client_controls"]
                client_env[controls["absolute_condition_deadline_env"]] = str(deadline)
                poll()
                client = spawn_logged(process_factory, [python, "-S", "-m", "paper1.engine_overhead_client_worker",
                    "--manifest", str(manifest_path), "--condition-run-id", run.run_id,
                    "--staging-dir", str(stage / "client")], env=client_env, stage=stage, kind="client")
                while client.poll() is None:
                    poll()
                    sleep(min(0.1, max(0.0, dispatch_deadline - clock()), max(0.0, next_power - clock())))
                check(deadline)
                if server.poll() is not None:
                    raise LifecycleStop("server_exited")
                if client.returncode != 0:
                    raise LifecycleStop("client_failed")
                cleanup_deadline = min(deadline, clock() + preparation.deadlines["cleanup_s"])
                client_reaped = stop_owned(client, deadline=cleanup_deadline, clock=clock, service=cleanup_service)
                server_reaped = stop_owned(server, deadline=cleanup_deadline, clock=clock, service=cleanup_service,
                                           shutdown_requested=mark_shutdown)
                no_owned = client_reaped and server_reaped
                cleanup_done = True
                if not no_owned:
                    raise LifecycleStop("owned_cleanup_incomplete")
                if "cleanup_power_failed" in reasons:
                    raise LifecycleStop("cleanup_power_failed")
                allowed_exit = {0, -signal.SIGTERM} if server_shutdown_requested and run.condition.value in {"A", "B"} else {0}
                if server.returncode not in allowed_exit:
                    raise LifecycleStop("server_failed")
                check(deadline)
                engine_state = verify_engine_evidence(preparation, run, startup)
                verify_listener_release(cleanup_deadline)
                samples.append(power("POST_CONDITION", stage, len(samples), deadline))
                collection = read_condition_collection(stage / "client", plan=run)
                if collection.stop_reasons:
                    raise LifecycleStop("request_failed")
                execution = finalize_execution(preparation, run, startup, collection, samples,
                                               server, client, condition_start, engine_state)
                atomic_publish(stage / "condition-execution.json", execution.to_json_bytes())
                check(deadline)
                publication_started = True
                bundle = publish_condition_bundle(preparation=preparation, collection=collection,
                    execution=execution, client_staging=stage / "client",
                    engine_staging=stage / "engine" if run.condition.value == "C" else None,
                    condition_bundle_dir=bundle_path)
                refs[index] = replace(refs[index], state=LifecycleState.BUNDLE_PUBLISHED,
                    condition_bundle=bundle.path.relative_to(manifest_path.parent).as_posix(),
                    condition_bundle_manifest_sha256=bundle.condition_bundle_manifest_sha256)
                check(deadline)
                if run.condition.value == "C":
                    report_root = Path(preparation.paths["report_root"])
                    report = validate_overhead_condition_bundle(bundle.path, report_root)
                    if report.status != "OVERHEAD_CONDITION_VERIFIED":
                        raise LifecycleStop("c_validation_failed")
                    path = report_root / (run.run_id + "-condition-validation.json")
                    report_fd = _open_directory(report_root)
                    try:
                        report_bytes = _read_file(report_fd, path.name)
                    finally:
                        os.close(report_fd)
                    if report_bytes != report.to_json_bytes():
                        raise LifecycleStop("c_report_changed")
                    refs[index] = replace(refs[index], state=LifecycleState.C_VALIDATED,
                        c_validation_report=path.relative_to(manifest_path.parent).as_posix(),
                        c_validation_report_sha256=sha256(report_bytes).hexdigest())
                    check(deadline)
                verify_published_pairing(preparation, digest, refs, block_index=run.block_index)
                check(deadline)
                if index < 17:
                    end = clock() + preparation.deadlines["cooldown_s"]
                    while clock() < end:
                        check(absolute_study_deadline)
                        sleep(min(1.0, end - clock(), absolute_study_deadline - clock()))
                    cooldowns += 1
            except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001 - finalize retained refs on child/IO failures
                reasons.add(str(exc) if isinstance(exc, LifecycleStop) else "lifecycle_error")
                if publication_started and refs[index].state is LifecycleState.STARTED_NO_BUNDLE:
                    # Publication may have committed before a final fsync/reopen
                    # failed. Preserve that exact state, but never continue.
                    try:
                        bundle = attest_condition_bundle(bundle_path)
                        manifest, _, files = _read_bundle(bundle_path)
                        if (manifest.preparation_manifest_sha256 != digest or manifest.run_id != run.run_id
                                or files["condition-execution.json"] != execution.to_json_bytes()):
                            raise ValueError("unbound committed bundle")
                        refs[index] = replace(refs[index], state=LifecycleState.BUNDLE_PUBLISHED,
                            condition_bundle=bundle_path.relative_to(manifest_path.parent).as_posix(),
                            condition_bundle_manifest_sha256=bundle.condition_bundle_manifest_sha256)
                    except (ValueError, TypeError, OSError, KeyError):
                        reasons.add("bundle_commit_unattestable")
                break
            finally:
                if not cleanup_done:
                    cleanup_deadline = min(deadline, clock() + preparation.deadlines["cleanup_s"])
                    client_reaped = stop_owned(client, deadline=cleanup_deadline, clock=clock, service=cleanup_service)
                    server_reaped = stop_owned(server, deadline=cleanup_deadline, clock=clock, service=cleanup_service,
                                               shutdown_requested=mark_shutdown)
                    no_owned = client_reaped and server_reaped
                    if not no_owned:
                        reasons.add("owned_cleanup_incomplete")
                    try:
                        verify_listener_release(cleanup_deadline)
                    except LifecycleStop as exc:
                        reasons.add(str(exc))
        exhausted = clock() >= absolute_study_deadline
        if exhausted:
            reasons.add("study_deadline")
        if requested_signal is not None:
            reasons.add("signal_" + str(requested_signal))
        record = LifecycleRecord(LifecycleRecord.schema, preparation.study_id, digest, started,
            datetime.now(UTC), "STOPPED" if exhausted or requested_signal is not None else "FAILED" if reasons else "COMPLETE",
            tuple(refs), sum(r.state is not LifecycleState.PLANNED_NOT_STARTED for r in refs),
            sum(r.state in {LifecycleState.BUNDLE_PUBLISHED, LifecycleState.C_VALIDATED} for r in refs),
            cooldowns, 0, 0, 0, tuple(sorted(reasons)), final_power, no_owned, released, exhausted)
        atomic_publish(record_path, record.to_json_bytes())
        if requested_signal is not None and "signal_" + str(requested_signal) not in record.stop_reasons:
            raise LifecycleInterrupted(record, requested_signal)
        return record
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
