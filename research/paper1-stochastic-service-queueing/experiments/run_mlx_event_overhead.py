"""Explicitly confirmed, deadline-bound outer overhead supervisor."""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from paper1.engine_event_source import _open_directory
from paper1.engine_event_workers import run_owned
from paper1.engine_overhead_aggregate import (
    StagedOverheadReport,
    _lifecycle,
    _read_regular,
    publish_verified_overhead_report,
    stage_independent_overhead_report,
    verify_staged_overhead_report,
)
from paper1.engine_overhead_artifacts import _read_bundle
from paper1.engine_overhead_collection import _check_directory, _read_file, _write_file
from paper1.engine_overhead_environment import child_environment, validate_outer_environment
from paper1.engine_overhead_evidence import ConditionExecution, LifecycleState
from paper1.engine_overhead_lifecycle import capture_power, listener_owner, stop_owned
from paper1.engine_overhead_prepare import (
    _canonical,
    _preparation_payload,
    load_overhead_manifest,
)
from paper1.engine_overhead_server_worker import CAPABILITY
from paper1.json_evidence import strict_json_loads


class InterruptionState:
    def __init__(self):
        self.signum = None

    def request(self, signum, _frame):
        if self.signum is None:
            self.signum = signum


@dataclass(frozen=True)
class OuterExitRecord:
    schema_version: str
    study_id: str
    preparation_manifest_sha256: str
    lifecycle_record_sha256: str | None
    canonical_report_sha256: str | None
    aggregate_status: str | None
    inner_exit_code: int | None
    inner_signal: int | None
    outer_exit_code: int
    final_power_safe: bool
    no_owned_processes: bool
    listener_released: bool
    deadline_exhausted: bool
    finished_at_utc: str

    def __post_init__(self):
        if self.schema_version != "paper1.mei_overhead.outer_exit.v1":
            raise ValueError("wrong outer exit schema")
        if not isinstance(self.study_id, str) or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", self.study_id) is None:
            raise ValueError("unsafe study id")
        for name in ("preparation_manifest_sha256", "lifecycle_record_sha256", "canonical_report_sha256"):
            value = getattr(self, name)
            if value is None and name != "preparation_manifest_sha256":
                continue
            if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
                raise ValueError("invalid digest")
        if self.aggregate_status not in {None, "ACCEPTED", "REJECTED", "INCONCLUSIVE", "INVALID_EVIDENCE"}:
            raise ValueError("invalid aggregate status")
        if (self.canonical_report_sha256 is None) != (self.aggregate_status is None):
            raise ValueError("status must bind a canonical report")
        for name in ("inner_exit_code", "inner_signal", "outer_exit_code"):
            value = getattr(self, name)
            if value is None and name != "outer_exit_code":
                continue
            if type(value) is not int or not 0 <= value <= 255:
                raise ValueError("invalid exit code or signal")
        if self.inner_signal is not None and not 1 <= self.inner_signal < signal.NSIG:
            raise ValueError("invalid inner signal")
        for name in ("final_power_safe", "no_owned_processes", "listener_released", "deadline_exhausted"):
            if type(getattr(self, name)) is not bool:
                raise ValueError("strict boolean required")
        stamp = datetime.fromisoformat(self.finished_at_utc)
        if stamp.tzinfo is None or stamp.utcoffset() != UTC.utcoffset(None):
            raise ValueError("UTC finish required")
        if self.outer_exit_code in {0, 1}:
            if (self.inner_exit_code != 0 or self.inner_signal is not None
                    or not all((self.final_power_safe, self.no_owned_processes, self.listener_released))
                    or self.deadline_exhausted or self.lifecycle_record_sha256 is None):
                raise ValueError("successful exit lacks evidence")
            allowed = {"ACCEPTED"} if self.outer_exit_code == 0 else {"REJECTED", "INCONCLUSIVE"}
            if self.aggregate_status not in allowed:
                raise ValueError("exit differs from aggregate status")

    def to_json_bytes(self):
        return json.dumps(asdict(self), sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"

    @classmethod
    def from_json_bytes(cls, raw):
        value = strict_json_loads(raw)
        if type(value) is not dict or set(value) != set(cls.__dataclass_fields__):
            raise ValueError("outer exit schema is not exact")
        record = cls(**value)
        if raw != record.to_json_bytes():
            raise ValueError("outer exit must be canonical JSON")
        return record


def _remaining(deadline, clock):
    remaining = deadline - clock()
    if remaining <= 0:
        raise TimeoutError("study deadline exhausted")
    return remaining


class _ParentDeadlineExpired(BaseException):
    """Do not let evidence helpers swallow the alarm as an ordinary IO error."""


def _parent_call(deadline, clock, operation, /, *args, **kwargs):
    """Interrupt synchronous parent work; macOS/POSIX main-thread only.

    No process owns publication on the parent's behalf. An existing alarm is
    not borrowed: fail closed without altering its timer, handler or pending
    signal. INT/TERM remain live throughout this narrowly scoped ALRM guard.
    """
    _remaining(deadline, clock)
    previous_mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})
    installed = expired = False
    previous_handler = None

    def expire(_signum, _frame):
        raise _ParentDeadlineExpired()

    try:
        try:
            if any(signal.getitimer(signal.ITIMER_REAL)) or signal.SIGALRM in signal.sigpending():
                raise ValueError("parent deadline requires an unused SIGALRM timer")
            previous_handler = signal.signal(signal.SIGALRM, expire)
            installed = True
            # Keep interrupting application-controlled cleanup while an expired
            # helper unwinds. A one-shot alarm is consumed by the first raise.
            signal.setitimer(signal.ITIMER_REAL, _remaining(deadline, clock), 0.01)
            signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask - {signal.SIGALRM})
            result = operation(*args, **kwargs)
        except _ParentDeadlineExpired:
            expired = True
        finally:
            # Only the guard's own restoration is exempt from interruption.
            # If delivery races the block, retry until it has taken effect;
            # then disarm and drain before restoring the caller's disposition.
            while True:
                try:
                    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})
                    break
                except _ParentDeadlineExpired:
                    expired = True
            if installed:
                try:
                    signal.setitimer(signal.ITIMER_REAL, 0)
                    if signal.SIGALRM in signal.sigpending():
                        signal.sigwait({signal.SIGALRM})
                        expired = True
                finally:
                    signal.signal(signal.SIGALRM, previous_handler)
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask)
    if expired:
        raise TimeoutError("parent operation interrupted at study deadline")
    _remaining(deadline, clock)
    return result


def _attest_and_claim(manifest):
    preparation = load_overhead_manifest(manifest, require_live=False)
    child_environment(preparation, {})
    manifest_raw = _read_regular(manifest)
    if manifest_raw != _canonical(_preparation_payload(preparation)):
        raise ValueError("manifest changed after preparation attestation")
    manifest_sha = sha256(manifest_raw).hexdigest()
    lifecycle_path = Path(preparation.paths["lifecycle_root"]) / "lifecycle.json"
    report_root = Path(preparation.paths["report_root"])
    exit_path = report_root / "outer-exit.json"
    if any(os.path.lexists(path) for path in (lifecycle_path, report_root / "aggregate", exit_path)):
        raise FileExistsError("study already attempted")
    # Persist only an exclusive attempt marker, never authorization.
    fd = _open_directory(lifecycle_path.parent)
    try:
        claim = os.open("outer-attempt", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        os.close(claim)
    finally:
        os.close(fd)
    return preparation, manifest_sha, lifecycle_path, report_root, exit_path


def commit_outer_exit(path, record, *, deadline, clock, interruption=None):
    """One durable no-replace commit; never repair/rewrite committed evidence."""
    _remaining(deadline, clock)
    if interruption is not None and interruption.signum is not None:
        record = replace(record, outer_exit_code=128 + interruption.signum)
    raw = record.to_json_bytes()
    OuterExitRecord.from_json_bytes(raw)
    fd = _open_directory(path.parent)
    temporary = ".outer-exit-" + uuid.uuid4().hex
    try:
        _write_file(fd, temporary, raw, readonly=True)
        _check_directory(path.parent, fd)
        _remaining(deadline, clock)
        # Signal may arrive during the staged write. Do not commit stale success.
        if interruption is not None and interruption.signum is not None and record.outer_exit_code != 128 + interruption.signum:
            raise InterruptedError("signal before outer exit commit")
        os.link(temporary, path.name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        os.unlink(temporary, dir_fd=fd)
        os.fsync(fd)
        _check_directory(path.parent, fd)
        if _read_file(fd, path.name) != raw:
            raise ValueError("outer exit changed after publication")
        _remaining(deadline, clock)
    finally:
        if temporary in os.listdir(fd):
            os.unlink(temporary, dir_fd=fd)
        os.close(fd)


def listener_released(preparation, *, timeout):
    return listener_owner(preparation, timeout=timeout) is None


def no_owned_processes(preparation, record, *, deadline, clock):
    """Read-only PID existence checks; never signal a server/client for cleanup."""
    if record is None or not record.no_owned_processes:
        return False
    for ref in record.condition_runs:
        _remaining(deadline, clock)
        if ref.state is LifecycleState.PLANNED_NOT_STARTED:
            continue
        if ref.condition_bundle is None:
            return False
        _, _, files = _read_bundle(Path(preparation.paths["condition_bundle_root"]) / ref.run_id)
        execution = ConditionExecution.from_payload(strict_json_loads(files["condition-execution.json"]))
        if not execution.cleanup_complete:
            return False
        for pid in (execution.server_pid, execution.client_pid):
            _remaining(deadline, clock)
            if pid is not None:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    continue
                except PermissionError:
                    return False
                return False
    _remaining(deadline, clock)
    return True


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--confirm-overhead-study", action="store_true", required=True)
    return parser


def main(argv=None, *, interruption=None, **dependencies):
    """Reusable test/library call, restoring the caller's signal dispositions.

    This is not the executable's OS-exit boundary: restoring SIG_IGN can
    discard a signal arriving during that handoff. The executable instead
    retains capture ownership until `_executable_main` exits the process.
    """
    state = interruption if interruption is not None else InterruptionState()
    previous = []
    try:
        if interruption is None:
            for signum in (signal.SIGINT, signal.SIGTERM):
                previous.append((signum, signal.signal(signum, state.request)))
        code = _main(argv, interruption=state, **dependencies)
    finally:
        if previous:
            # Restore library-call state and collect pending non-ignored
            # signals. SIG_IGN restoration is not an atomic OS-exit handoff;
            # only the executable boundary below provides that guarantee.
            watched = {signal.SIGINT, signal.SIGTERM}
            mask = signal.pthread_sigmask(signal.SIG_BLOCK, watched)
            try:
                for signum, handler in previous:
                    signal.signal(signum, handler)
                for signum in sorted(signal.sigpending() & watched):
                    state.request(signum, None)
                    signal.sigwait({signum})
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, mask)
    return 128 + state.signum if state.signum is not None else code


def _executable_main(argv=None, *, exit_func=os._exit, **dependencies):
    """Own INT/TERM until the actual process exit, never restore SIG_IGN.

    Applying the final signal mask is the exit cutoff, after `_main` has
    returned from all evidence and cleanup work. Record signals pending at
    this boundary under the capture disposition, then exit with the mask
    still applied. Signals arriving after the cutoff need not revise the
    selected status. There is no disposition-restoration/discard window.

    `exit_func` is injected only by offline tests; the real process does not
    return to a caller or run atexit callbacks after this final handoff.
    """
    if not _no_site_enabled():
        exit_func(2)
        return
    state = InterruptionState()
    watched = {signal.SIGINT, signal.SIGTERM}
    for signum in sorted(watched):
        signal.signal(signum, state.request)
    code = _main(argv, interruption=state, **dependencies)
    signal.pthread_sigmask(signal.SIG_BLOCK, watched)
    for signum in sorted(signal.sigpending() & watched):
        state.request(signum, None)
        signal.sigwait({signum})
    exit_func(128 + state.signum if state.signum is not None else code)


def _no_site_enabled():
    return sys.flags.no_site == 1


def _main(argv, *, interruption, process_factory=subprocess.Popen, clock=time.monotonic,
          power_check=capture_power, listener_check=listener_released,
          processes_check=no_owned_processes, inherited_environment=None,
          environment_gate=validate_outer_environment):
    # This in-process gate detects an invalid launch before attestation/claim. It cannot undo
    # pre-Python dyld action: the authorized final runner must start us via `/usr/bin/env -i`.
    inherited = dict(os.environ if inherited_environment is None else inherited_environment)
    try:
        environment_gate(inherited)
    except (ValueError, TypeError):
        return 2
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code)
    deadline = clock() + 3600.0

    def check():
        _remaining(deadline, clock)
        if interruption.signum is not None:
            raise InterruptedError("interrupted")

    try:
        check()
        preparation, manifest_sha, lifecycle_path, report_root, exit_path = _parent_call(
            deadline, clock, _attest_and_claim, args.manifest,
        )
        check()
    except (OSError, ValueError, TypeError, KeyError):
        return 128 + interruption.signum if interruption.signum is not None else 2

    child = None
    inner_code = None
    reaped = False
    inner_finished = False
    failed = False
    report = None
    report_sha = None
    try:
        env = child_environment(preparation, inherited)
        env[CAPABILITY] = manifest_sha
        check()
        child = process_factory(
            [preparation.environment_contract["runtime_identity"]["python_launch"]["path"],
             "-S", "-m", "paper1.engine_overhead_lifecycle_worker", "--manifest", str(args.manifest),
             "--absolute-study-deadline", str(deadline), "--lifecycle-record", str(lifecycle_path)],
            env=env, start_new_session=True, stdin=subprocess.DEVNULL,
        )
        # Leave bounded cleanup time for the directly owned child and evidence.
        while True:
            check()
            remaining = deadline - 30.0 - clock()
            if remaining <= 0:
                raise TimeoutError("inner consumed study budget")
            try:
                inner_code = child.wait(timeout=min(0.2, remaining))
                reaped = True
                inner_finished = True
                break
            except subprocess.TimeoutExpired:
                continue
        check()
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        failed = True
    finally:
        if child is not None and not reaped:
            reaped = stop_owned(child, deadline=min(deadline, clock() + 15.0), clock=clock)
            inner_code = child.returncode
    try:
        check()
        if child is not None and not reaped:
            raise RuntimeError("inner still owns mutable lifecycle evidence")
        staging = Path(preparation.paths["staging_root"]) / ("aggregate-" + uuid.uuid4().hex)
        staged = run_owned(stage_independent_overhead_report, (args.manifest, lifecycle_path, staging), {},
                           deadline=deadline, clock=clock, cancelled=lambda: interruption.signum is not None)
        check()
        if (type(staged) is not StagedOverheadReport or staged.path != staging
                or staged.json_path != staging / "aggregate.json" or staged.markdown_path != staging / "aggregate.md"):
            raise ValueError("worker returned a different staging contract")
        verified = _parent_call(deadline, clock, verify_staged_overhead_report, staged,
                                manifest_path=args.manifest, lifecycle_record_path=lifecycle_path)
        check()
        if verified.report.preparation_manifest_sha256 != manifest_sha or verified.report.study_id != preparation.study_id:
            raise ValueError("preparation changed during study")
        published = _parent_call(deadline, clock, publish_verified_overhead_report, verified, report_root)
        check()
        report = verified.report
        raw = _parent_call(deadline, clock, _read_regular, published.json_path)
        if raw != report.to_json_bytes():
            raise ValueError("canonical report differs from verified bytes")
        report_sha = sha256(raw).hexdigest()
        check()
    except (OSError, ValueError, TypeError, RuntimeError):
        failed = True

    record = lifecycle_sha = None
    try:
        _remaining(deadline, clock)
        record, lifecycle_sha, _ = _parent_call(deadline, clock, _lifecycle, lifecycle_path)
        _remaining(deadline, clock)
    except (OSError, ValueError, TypeError):
        failed = True
    power_safe = released = no_owned = False
    # Each independent final check is attempted even after another check fails,
    # but never after the shared deadline. None starts a model/server/client.
    try:
        sample = _parent_call(deadline, clock, power_check, timeout=min(3.0, _remaining(deadline, clock)))
        _remaining(deadline, clock)
        power_safe = sample.get("ac_power") is True and sample.get("low_power_mode") is False and sample.get("thermal_warning") in (None, False)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        failed = True
    try:
        released = _parent_call(deadline, clock, listener_check, preparation,
                                timeout=min(3.0, _remaining(deadline, clock))) is True
        _remaining(deadline, clock)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        failed = True
    try:
        _remaining(deadline, clock)
        no_owned = _parent_call(deadline, clock, processes_check, preparation, record,
                                deadline=deadline, clock=clock) is True and reaped
        _remaining(deadline, clock)
    except (OSError, ValueError, TypeError):
        failed = True

    inner_signal = -inner_code if inner_code is not None and inner_code < 0 else None
    if inner_code is not None and 128 < inner_code < 128 + signal.NSIG:
        inner_signal = inner_code - 128
    code = 2
    exhausted = clock() >= deadline
    if (not failed and not exhausted and reaped and inner_code == 0 and record is not None
            and record.lifecycle_outcome == "COMPLETE" and report is not None
            and report.lifecycle_record_sha256 == lifecycle_sha
            and record.preparation_manifest_sha256 == manifest_sha and record.study_id == preparation.study_id
            and not record.deadline_exhausted and power_safe and released and no_owned):
        code = {"ACCEPTED": 0, "REJECTED": 1, "INCONCLUSIVE": 1, "INVALID_EVIDENCE": 2}[report.status]
    if interruption.signum is not None:
        code = 128 + interruption.signum
    elif inner_signal is not None and inner_finished:
        code = 128 + inner_signal
    try:
        _remaining(deadline, clock)
        exit_record = OuterExitRecord(
            "paper1.mei_overhead.outer_exit.v1", preparation.study_id, manifest_sha, lifecycle_sha,
            report_sha, report.status if report is not None else None,
            inner_code if inner_code is not None and inner_code >= 0 else None, inner_signal, code,
            power_safe, no_owned, released, exhausted, datetime.now(UTC).isoformat(),
        )
        _parent_call(deadline, clock, commit_outer_exit, exit_path, exit_record,
                     deadline=deadline, clock=clock, interruption=interruption)
        _remaining(deadline, clock)
    except (OSError, ValueError, TypeError):
        code = 2
    if interruption.signum is not None:
        return 128 + interruption.signum
    return 128 + inner_signal if inner_signal is not None and inner_finished else code


if __name__ == "__main__":
    _executable_main()
