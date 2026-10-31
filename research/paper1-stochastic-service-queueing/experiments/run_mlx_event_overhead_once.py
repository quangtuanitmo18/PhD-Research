#!/usr/bin/env python3
"""Launch one authorized overhead supervisor and capture its actual OS exit."""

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
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from paper1.engine_event_source import _open_directory, _read_regular
from paper1.engine_overhead_collection import _check_directory, _read_file, _write_file
from paper1.engine_overhead_environment import (
    child_environment,
    is_dynamic_loader_override,
)
from paper1.engine_overhead_prepare import (
    MANIFEST_SCHEMA_VERSION,
    attest_overhead_inputs,
    load_overhead_manifest,
)
from paper1.json_evidence import strict_json_loads

SCHEMA_VERSION = "paper1.mei_overhead.process_runner_exit.v1"
PARENT_MARGIN_SECONDS = 30.0
PARENT_CLEANUP_GRACE_SECONDS = 5.0
_DIGEST = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_CF_ENCODING = re.compile(r"0x[0-9A-F]{1,8}:0x[0-9A-F]{1,8}:0x[0-9A-F]{1,8}\Z")
_WATCHED_SIGNALS = {signal.SIGINT, signal.SIGTERM}
_ROOT_NAMES = (
    "condition_bundle_root",
    "lifecycle_root",
    "staging_root",
    "report_root",
)
_OUTER_FIELDS = {
    "schema_version",
    "study_id",
    "preparation_manifest_sha256",
    "lifecycle_record_sha256",
    "canonical_report_sha256",
    "aggregate_status",
    "inner_exit_code",
    "inner_signal",
    "outer_exit_code",
    "final_power_safe",
    "no_owned_processes",
    "listener_released",
    "deadline_exhausted",
    "finished_at_utc",
}


@dataclass(frozen=True, slots=True)
class ProcessRunnerExitRecord:
    schema_version: str
    study_id: str
    preparation_manifest_sha256: str
    argv: tuple[str, ...]
    child_pid: int
    started_at_utc: str
    finished_at_utc: str
    subprocess_returncode: int
    exit_code: int | None
    signal: int | None
    reaped: bool
    parent_interruption_signal: int | None
    wrapper_exit_code: int
    outer_exit_status: str
    outer_exit_sha256: str | None
    outer_exit_code: int | None
    outer_aggregate_status: str | None

    def __post_init__(self):
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError("wrong process runner exit schema")
        if (
            type(self.study_id) is not str
            or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", self.study_id) is None
            or type(self.preparation_manifest_sha256) is not str
            or _DIGEST.fullmatch(self.preparation_manifest_sha256) is None
        ):
            raise ValueError("invalid process runner identity")
        if (
            type(self.argv) is not tuple
            or not self.argv
            or any(type(item) is not str or not item for item in self.argv)
            or type(self.child_pid) is not int
            or self.child_pid <= 0
            or type(self.subprocess_returncode) is not int
            or self.reaped is not True
        ):
            raise ValueError("invalid process identity, return code, or reaped state")
        for stamp in (self.started_at_utc, self.finished_at_utc):
            parsed = datetime.fromisoformat(stamp)
            if parsed.tzinfo is None or parsed.utcoffset() != UTC.utcoffset(None):
                raise ValueError("process timestamps must be UTC")
        if self.subprocess_returncode < 0:
            if self.exit_code is not None or self.signal != -self.subprocess_returncode:
                raise ValueError("signal derivation differs from subprocess return code")
        elif self.exit_code != self.subprocess_returncode or self.signal is not None:
            raise ValueError("exit-code derivation differs from subprocess return code")
        if self.signal is not None and (
            type(self.signal) is not int or not 1 <= self.signal < signal.NSIG
        ):
            raise ValueError("invalid child signal")
        if self.parent_interruption_signal is not None and (
            type(self.parent_interruption_signal) is not int
            or self.parent_interruption_signal not in {signal.SIGINT, signal.SIGTERM}
        ):
            raise ValueError("invalid parent interruption signal")
        expected_wrapper = _wrapper_status(
            self.subprocess_returncode, self.parent_interruption_signal
        )
        if self.wrapper_exit_code not in {2, expected_wrapper}:
            raise ValueError("wrapper exit differs from child and interruption state")
        if self.outer_exit_status not in {"ABSENT", "INVALID", "VALID"}:
            raise ValueError("invalid outer exit status")
        if self.outer_exit_status == "VALID":
            if (
                type(self.outer_exit_sha256) is not str
                or _DIGEST.fullmatch(self.outer_exit_sha256) is None
                or type(self.outer_exit_code) is not int
                or not 0 <= self.outer_exit_code <= 255
                or self.outer_aggregate_status
                not in {None, "ACCEPTED", "REJECTED", "INCONCLUSIVE", "INVALID_EVIDENCE"}
            ):
                raise ValueError("valid outer exit binding is incomplete")
        elif any(
            value is not None
            for value in (
                self.outer_exit_sha256,
                self.outer_exit_code,
                self.outer_aggregate_status,
            )
        ):
            raise ValueError("invalid or absent outer exit must not be trusted")

    def to_json_bytes(self) -> bytes:
        payload = {
            name: list(value) if name == "argv" else value
            for name, value in (
                (field, getattr(self, field))
                for field in self.__dataclass_fields__
            )
        }
        return (
            json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
            + b"\n"
        )

    @classmethod
    def from_json_bytes(cls, raw: bytes) -> ProcessRunnerExitRecord:
        payload = strict_json_loads(raw)
        if type(payload) is not dict or set(payload) != set(cls.__dataclass_fields__):
            raise ValueError("process runner exit schema is not exact")
        if type(payload["argv"]) is not list:
            raise ValueError("process runner argv must be an array")
        payload["argv"] = tuple(payload["argv"])
        record = cls(**payload)
        if raw != record.to_json_bytes():
            raise ValueError("process runner exit must be canonical JSON")
        return record


def _runner_environment(preparation) -> dict[str, str]:
    environment = child_environment(preparation, {})
    environment.update(LC_ALL="C", LANG="C")
    return environment


def _validate_launch_environment(inherited, expected) -> None:
    if type(inherited) is not dict:
        raise ValueError("runner requires an exact env-i environment")
    actual = dict(inherited)
    synthesized = actual.pop("__CF_USER_TEXT_ENCODING", None)
    if synthesized is not None and (
        type(synthesized) is not str or _CF_ENCODING.fullmatch(synthesized) is None
    ):
        raise ValueError("macOS synthesized text encoding is invalid")
    if actual != expected:
        raise ValueError("runner requires the exact generated env-i environment")


def env_i_command(preparation, manifest: Path, digest: str) -> list[str]:
    """Return the exact clean-environment command authorized for a future run."""
    manifest = Path(manifest)
    if (
        not hasattr(preparation, "controller_source")
        or type(preparation.controller_source) is not dict
        or type(preparation.controller_source.get("project_root")) is not str
        or type(preparation.environment_contract) is not dict
        or type(preparation.environment_contract.get("runtime_identity")) is not dict
        or type(preparation.environment_contract["runtime_identity"].get("python_launch")) is not dict
        or type(preparation.environment_contract["runtime_identity"]["python_launch"].get("path")) is not str
        or not preparation.environment_contract["runtime_identity"]["python_launch"]["path"]
        or not Path(preparation.environment_contract["runtime_identity"]["python_launch"]["path"]).is_absolute()
        or not manifest.is_absolute()
        or ".." in manifest.parts
        or _DIGEST.fullmatch(digest) is None
    ):
        raise ValueError("unsafe env-i invocation contract")
    controller = Path(preparation.controller_source["project_root"])
    if not controller.is_absolute() or ".." in controller.parts:
        raise ValueError("unsafe frozen controller root")
    environment = _runner_environment(preparation)
    assignments = [f"{name}={environment[name]}" for name in (
        "PYTHONPATH", "PYTHONDONTWRITEBYTECODE", "PYTHONNOUSERSITE",
        "PYTHONSAFEPATH", "LC_ALL", "LANG",
    )]
    return [
        "/usr/bin/env",
        "-i",
        *assignments,
        preparation.environment_contract["runtime_identity"]["python_launch"]["path"],
        "-S",
        str(controller / "experiments/run_mlx_event_overhead_once.py"),
        "--manifest",
        str(manifest),
        "--authorized-manifest-sha256",
        digest,
        "--confirm-overhead-study",
    ]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--authorized-manifest-sha256", required=True)
    parser.add_argument("--confirm-overhead-study", action="store_true", required=True)
    return parser


def _exact_manifest_path(raw: str) -> Path:
    path = Path(raw)
    if (
        not path.is_absolute()
        or ".." in path.parts
        or str(path) != raw
        or path.name != "manifest.json"
    ):
        raise ValueError("exact absolute manifest path is required")
    return path


def _require_empty_roots(preparation) -> None:
    for name in _ROOT_NAMES:
        root = Path(preparation.paths[name])
        descriptor = _open_directory(root)
        try:
            if os.listdir(descriptor):
                raise FileExistsError(f"future output root is not empty: {name}")
        finally:
            os.close(descriptor)
    lifecycle_root = Path(preparation.paths["lifecycle_root"])
    report_root = Path(preparation.paths["report_root"])
    for path in (
        lifecycle_root / "outer-attempt",
        report_root / "outer-exit.json",
        report_root / "process-runner-exit.json",
    ):
        if os.path.lexists(path):
            raise FileExistsError("study already has process evidence")


def _authorize(args, inherited_environment, no_site):
    if no_site is not True:
        raise ValueError("runner requires python -S under /usr/bin/env -i")
    manifest = _exact_manifest_path(args.manifest)
    if _DIGEST.fullmatch(args.authorized_manifest_sha256) is None:
        raise ValueError("authorized manifest digest is invalid")
    preparation = load_overhead_manifest(manifest, require_live=False)
    attest_overhead_inputs(preparation)
    if (
        preparation.schema_version != MANIFEST_SCHEMA_VERSION
        or preparation.approved_phase != "PREPARED_NOT_AUTHORIZED"
        or preparation.live_authorized is not False
        or preparation.authorized_at_utc is not None
        or Path(preparation.paths["prepared_root"]) / "manifest.json" != manifest
    ):
        raise ValueError("only the exact current prepared manifest may run")
    environment = _runner_environment(preparation)
    _validate_launch_environment(inherited_environment, environment)
    manifest_raw = _read_regular(manifest)
    manifest_sha = sha256(manifest_raw).hexdigest()
    if manifest_sha != args.authorized_manifest_sha256:
        raise ValueError("runtime authorization does not match current manifest bytes")
    _require_empty_roots(preparation)
    if (
        type(environment) is not dict
        or any(
            type(name) is not str
            or type(value) is not str
            or is_dynamic_loader_override(name)
            or name == "PAPER1_OVERHEAD_AUTHORIZED_MANIFEST_SHA256"
            for name, value in environment.items()
        )
    ):
        raise ValueError("manifest-derived outer environment is unsafe")
    if _read_regular(manifest) != manifest_raw:
        raise ValueError("manifest changed after authorization")
    return preparation, manifest, manifest_sha, environment


def _wrapper_status(returncode: int, interruption_signal: int | None) -> int:
    if interruption_signal is not None:
        return 128 + interruption_signal
    if returncode in {0, 1, 2, 128 + signal.SIGINT, 128 + signal.SIGTERM}:
        return returncode
    if returncode < 0 and 1 <= -returncode < signal.NSIG:
        return 128 - returncode
    return 2


class InterruptionState:
    def __init__(self, killpg):
        self.signum = None
        self.child = None
        self.killpg = killpg
        self.cutoff_mask = None

    def request(self, signum, _frame):
        signum = int(signum)
        if self.signum is None:
            self.signum = signum
        _signal_owned(self.child, signum, self.killpg)

    def attach(self, child):
        if self.child is not None:
            raise ValueError("process runner already owns a child")
        self.child = child
        if self.signum is not None:
            _signal_owned(child, self.signum, self.killpg)


class _ParentDeadlineExpired(BaseException):
    """Keep synchronous evidence helpers from swallowing deadline expiry."""


def _remaining(deadline, clock):
    remaining = deadline - clock()
    if remaining <= 0:
        raise TimeoutError("process runner parent deadline exhausted")
    return remaining


def _parent_call(deadline, clock, operation, /, *args, **kwargs):
    """Interrupt synchronous parent evidence work at the shared deadline."""
    _remaining(deadline, clock)
    previous_mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})
    installed = expired = False
    previous_handler = None

    def expire(_signum, _frame):
        raise _ParentDeadlineExpired()

    try:
        try:
            if (
                any(signal.getitimer(signal.ITIMER_REAL))
                or signal.SIGALRM in signal.sigpending()
            ):
                raise ValueError("parent deadline requires an unused SIGALRM timer")
            previous_handler = signal.signal(signal.SIGALRM, expire)
            installed = True
            signal.setitimer(signal.ITIMER_REAL, _remaining(deadline, clock), 0.01)
            signal.pthread_sigmask(
                signal.SIG_SETMASK, previous_mask - {signal.SIGALRM}
            )
            result = operation(*args, **kwargs)
        except _ParentDeadlineExpired:
            expired = True
        finally:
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
        raise TimeoutError("parent operation interrupted at process runner deadline")
    _remaining(deadline, clock)
    return result


def _drain_pending(state: InterruptionState) -> None:
    for signum in sorted(signal.sigpending() & _WATCHED_SIGNALS):
        state.request(signum, None)
        signal.sigwait({signum})


def _outer_exit_binding(path: Path, study_id: str, manifest_sha: str):
    if not os.path.lexists(path):
        return "ABSENT", None, None, None
    try:
        raw = _read_regular(path)
        payload = strict_json_loads(raw)
        if (
            type(payload) is not dict
            or set(payload) != _OUTER_FIELDS
            or payload["schema_version"] != "paper1.mei_overhead.outer_exit.v1"
            or payload["study_id"] != study_id
            or payload["preparation_manifest_sha256"] != manifest_sha
            or type(payload["outer_exit_code"]) is not int
            or not 0 <= payload["outer_exit_code"] <= 255
            or payload["aggregate_status"]
            not in {None, "ACCEPTED", "REJECTED", "INCONCLUSIVE", "INVALID_EVIDENCE"}
            or any(
                value is not None
                and (type(value) is not str or _DIGEST.fullmatch(value) is None)
                for value in (
                    payload["lifecycle_record_sha256"],
                    payload["canonical_report_sha256"],
                )
            )
            or (payload["canonical_report_sha256"] is None)
            != (payload["aggregate_status"] is None)
            or any(
                value is not None
                and (type(value) is not int or not 0 <= value <= 255)
                for value in (payload["inner_exit_code"], payload["inner_signal"])
            )
            or (
                payload["inner_signal"] is not None
                and not 1 <= payload["inner_signal"] < signal.NSIG
            )
            or any(
                type(payload[name]) is not bool
                for name in (
                    "final_power_safe",
                    "no_owned_processes",
                    "listener_released",
                    "deadline_exhausted",
                )
            )
            or not _is_utc_timestamp(payload["finished_at_utc"])
            or not _outer_success_is_consistent(payload)
            or raw
            != json.dumps(
                payload, sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode()
            + b"\n"
        ):
            raise ValueError("outer exit is not canonical and bound")
        return (
            "VALID",
            sha256(raw).hexdigest(),
            payload["outer_exit_code"],
            payload["aggregate_status"],
        )
    except (OSError, ValueError, TypeError, KeyError):
        return "INVALID", None, None, None


def _is_utc_timestamp(value) -> bool:
    if type(value) is not str:
        return False
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        return False
    return stamp.tzinfo is not None and stamp.utcoffset() == UTC.utcoffset(None)


def _outer_success_is_consistent(payload) -> bool:
    code = payload["outer_exit_code"]
    if code not in {0, 1}:
        return True
    if (
        payload["inner_exit_code"] != 0
        or payload["inner_signal"] is not None
        or payload["lifecycle_record_sha256"] is None
        or payload["deadline_exhausted"]
        or not all(
            payload[name]
            for name in (
                "final_power_safe",
                "no_owned_processes",
                "listener_released",
            )
        )
    ):
        return False
    allowed = {"ACCEPTED"} if code == 0 else {"REJECTED", "INCONCLUSIVE"}
    return payload["aggregate_status"] in allowed


def _commit_record(path: Path, record: ProcessRunnerExitRecord) -> None:
    raw = record.to_json_bytes()
    ProcessRunnerExitRecord.from_json_bytes(raw)
    directory_fd = _open_directory(path.parent)
    temporary = ".process-runner-exit-" + uuid.uuid4().hex
    try:
        _write_file(directory_fd, temporary, raw, readonly=True)
        _check_directory(path.parent, directory_fd)
        os.link(
            temporary,
            path.name,
            src_dir_fd=directory_fd,
            dst_dir_fd=directory_fd,
            follow_symlinks=False,
        )
        os.unlink(temporary, dir_fd=directory_fd)
        os.fsync(directory_fd)
        _check_directory(path.parent, directory_fd)
        if _read_file(directory_fd, path.name) != raw:
            raise ValueError("process runner exit changed after publication")
    finally:
        if temporary in os.listdir(directory_fd):
            os.unlink(temporary, dir_fd=directory_fd)
        os.close(directory_fd)


def _signal_owned(child, signum, killpg):
    if child is None or child.poll() is not None:
        return
    try:
        killpg(child.pid, signum)
    except ProcessLookupError:
        pass


def _wait_and_reap(child, wait_deadline, parent_deadline, clock, killpg):
    timed_out = False
    try:
        remaining = wait_deadline - clock()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(child.args, 0)
        return child.wait(timeout=remaining), True, timed_out
    except subprocess.TimeoutExpired:
        timed_out = True
        _signal_owned(child, signal.SIGTERM, killpg)
        try:
            remaining = max(0.0, parent_deadline - clock())
            return child.wait(
                timeout=min(PARENT_CLEANUP_GRACE_SECONDS, remaining)
            ), True, timed_out
        except subprocess.TimeoutExpired:
            _signal_owned(child, signal.SIGKILL, killpg)
            try:
                remaining = max(0.0, parent_deadline - clock())
                return child.wait(
                    timeout=min(PARENT_CLEANUP_GRACE_SECONDS, remaining)
                ), True, timed_out
            except subprocess.TimeoutExpired:
                return child.returncode, False, timed_out


def _run(
    argv,
    *,
    process_factory,
    inherited_environment,
    no_site,
    clock,
    utc_now,
    killpg,
    interruption,
):
    try:
        args = build_parser().parse_args(argv)
        preparation, manifest, manifest_sha, environment = _authorize(
            args, inherited_environment, no_site
        )
    except (OSError, ValueError, TypeError, KeyError, SystemExit):
        return 2
    if interruption.signum is not None:
        return 128 + interruption.signum

    child = None
    returncode = None
    reaped = False
    timed_out = False
    supervision_failed = False
    started = utc_now().isoformat()
    controller = Path(preparation.controller_source["project_root"])
    child_argv = [
        preparation.environment_contract["runtime_identity"]["python_launch"]["path"],
        "-S",
        str(controller / "experiments/run_mlx_event_overhead.py"),
        "--manifest",
        str(manifest),
        "--confirm-overhead-study",
    ]
    parent_deadline = (
        clock()
        + preparation.deadlines["study_s"]
        + PARENT_MARGIN_SECONDS
    )
    wait_deadline = parent_deadline - min(
        PARENT_CLEANUP_GRACE_SECONDS, PARENT_MARGIN_SECONDS / 2
    )

    try:
        child = process_factory(
            child_argv,
            env=environment,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
        )
        interruption.attach(child)
        returncode, reaped, timed_out = _wait_and_reap(
            child, wait_deadline, parent_deadline, clock, killpg
        )
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        if child is None:
            return 2
        supervision_failed = True
        _signal_owned(child, signal.SIGTERM, killpg)
        try:
            returncode = child.wait(
                timeout=min(
                    PARENT_CLEANUP_GRACE_SECONDS,
                    max(0.0, parent_deadline - clock()),
                )
            )
            reaped = True
        except (OSError, subprocess.SubprocessError):
            _signal_owned(child, signal.SIGKILL, killpg)
            try:
                returncode = child.wait(
                    timeout=min(
                        PARENT_CLEANUP_GRACE_SECONDS,
                        max(0.0, parent_deadline - clock()),
                    )
                )
                reaped = True
            except (OSError, subprocess.SubprocessError):
                returncode = child.returncode
    if type(returncode) is not int or not reaped:
        return 2
    exit_code = returncode if returncode >= 0 else None
    child_signal = -returncode if returncode < 0 else None
    try:
        outer = _parent_call(
            parent_deadline,
            clock,
            _outer_exit_binding,
            Path(preparation.paths["report_root"]) / "outer-exit.json",
            preparation.study_id,
            manifest_sha,
        )
    except (OSError, ValueError, TypeError, TimeoutError):
        return 2
    interruption.cutoff_mask = signal.pthread_sigmask(
        signal.SIG_BLOCK, _WATCHED_SIGNALS
    )
    _drain_pending(interruption)
    wrapper_exit_code = (
        2
        if supervision_failed or timed_out
        else _wrapper_status(returncode, interruption.signum)
    )
    record = ProcessRunnerExitRecord(
        SCHEMA_VERSION,
        preparation.study_id,
        manifest_sha,
        tuple(child_argv),
        child.pid,
        started,
        utc_now().isoformat(),
        returncode,
        exit_code,
        child_signal,
        reaped,
        interruption.signum,
        wrapper_exit_code,
        *outer,
    )
    try:
        _parent_call(
            parent_deadline,
            clock,
            _commit_record,
            Path(preparation.paths["report_root"]) / "process-runner-exit.json",
            record,
        )
    except (OSError, ValueError, TypeError, TimeoutError):
        return 2
    return wrapper_exit_code


def main(
    argv=None,
    *,
    process_factory=subprocess.Popen,
    inherited_environment=None,
    no_site=None,
    clock=time.monotonic,
    utc_now=lambda: datetime.now(UTC),
    killpg=os.killpg,
    retain_signal_handlers=False,
    interruption=None,
):
    state = interruption if interruption is not None else InterruptionState(killpg)
    state.killpg = killpg
    previous = [
        (signum, signal.signal(signum, state.request))
        for signum in sorted(_WATCHED_SIGNALS)
    ]
    try:
        code = _run(
            argv,
            process_factory=process_factory,
            inherited_environment=dict(os.environ)
            if inherited_environment is None
            else inherited_environment,
            no_site=sys.flags.no_site == 1 if no_site is None else no_site,
            clock=clock,
            utc_now=utc_now,
            killpg=killpg,
            interruption=state,
        )
    finally:
        if not retain_signal_handlers:
            previous_mask = (
                state.cutoff_mask
                if state.cutoff_mask is not None
                else signal.pthread_sigmask(signal.SIG_BLOCK, _WATCHED_SIGNALS)
            )
            try:
                for signum, handler in previous:
                    signal.signal(signum, handler)
                for signum in sorted(signal.sigpending() & _WATCHED_SIGNALS):
                    signal.sigwait({signum})
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask)
    if state.cutoff_mask is None and state.signum is not None:
        return 128 + state.signum
    return code


def _executable_main(argv=None, *, exit_func=os._exit, **dependencies):
    state = InterruptionState(dependencies.get("killpg", os.killpg))
    dependencies["retain_signal_handlers"] = True
    dependencies["interruption"] = state
    code = main(argv, **dependencies)
    if state.cutoff_mask is None:
        signal.pthread_sigmask(signal.SIG_BLOCK, _WATCHED_SIGNALS)
        _drain_pending(state)
        if state.signum is not None:
            code = 128 + state.signum
    exit_func(code)


if __name__ == "__main__":
    _executable_main()
