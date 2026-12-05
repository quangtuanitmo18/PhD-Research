"""Version-specific vLLM 0.25.0 admission telemetry, trace validation, and state join."""

from __future__ import annotations

import contextlib
import ctypes
import enum
import errno
import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any

try:
    from paper1.records import GenerationMode, RequestStatus
except ImportError:  # pragma: no cover - fallback when imported inside bare vLLM runtime

    class GenerationMode(str, enum.Enum):  # type: ignore[no-redef]
        FIXED_LENGTH = "FIXED_LENGTH"
        NATURAL_EOS = "NATURAL_EOS"

    class RequestStatus(str, enum.Enum):  # type: ignore[no-redef]
        COMPLETED = "COMPLETED"
        TIMED_OUT = "TIMED_OUT"
        REJECTED = "REJECTED"
        CANCELLED = "CANCELLED"
        CONNECTION_ERROR = "CONNECTION_ERROR"
        HTTP_ERROR = "HTTP_ERROR"
        FAILED = "FAILED"


PINNED_VLLM_VERSION = "0.25.0"
PINNED_VLLM_COMMIT = "702f4814fe54fabff350d43cb753ae3e47c0c276"
PINNED_VLLM_MANIFEST_SHA256 = (
    "e3277fa307b2155c6925624b763783957b0003a807a2d07b8e360026d2339d4d"
)
EVENT_SCHEMA_VERSION = "paper1-vllm-admission-event-v2"
INSTRUMENTATION_VERSION = "paper1-vllm-0.25.0-admission-v2"
RECEIPT_SCHEMA_VERSION = "paper1-vllm-admission-receipt-v2"
_ALLOWED_PATCH_TARGETS = frozenset(
    {
        "vllm/v1/core/sched/scheduler.py",
        "vllm/v1/request.py",
    }
)
_VALID_EVENT_KINDS = frozenset(
    {
        "QUEUED",
        "FIRST_SCHEDULED",
        "READMITTED",
        "PREEMPTED",
        "COMPLETED",
        "CANCELLED",
        "FAILED",
    }
)
_TERMINAL_EVENT_KINDS = frozenset({"COMPLETED", "CANCELLED", "FAILED"})
_SCHEDULING_EVENT_KINDS = frozenset({"FIRST_SCHEDULED", "READMITTED", "PREEMPTED"})
_WAITING_STATUSES = frozenset(
    {
        "WAITING",
        "WAITING_FOR_STRUCTURED_OUTPUT_GRAMMAR",
        "WAITING_FOR_REMOTE_KVS",
        "WAITING_FOR_STREAMING_REQ",
    }
)
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_RENAME_EXCL = 0x00000004
_RENAME_NOREPLACE = 1 << 0
_SYS_RENAMEAT2_LINUX_X86_64 = 316
_SYS_RENAMEAT2_LINUX_AARCH64 = 276


def _open_directory(path: Path) -> int:
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_DIRECTORY", 0)
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"Expected directory: {path}")
        return fd
    except Exception:
        os.close(fd)
        raise


def _read_regular(path: Path) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(f"Expected single-link regular file: {path}")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            return handle.read()
    finally:
        os.close(fd)


def _rename_no_replace(src: Path, dst: Path) -> None:
    src_b = os.fsencode(src)
    dst_b = os.fsencode(dst)
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        fn = libc.renamex_np
        fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        fn.restype = ctypes.c_int
        if fn(src_b, dst_b, _RENAME_EXCL) != 0:
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err), str(src), None, str(dst))
        return
    if sys.platform.startswith("linux"):
        if hasattr(libc, "renameat2"):
            fn = libc.renameat2
            fn.argtypes = [
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_uint,
            ]
            fn.restype = ctypes.c_int
            rc = fn(-100, src_b, -100, dst_b, _RENAME_NOREPLACE)
        else:
            machine = os.uname().machine
            nr = (
                _SYS_RENAMEAT2_LINUX_X86_64
                if machine == "x86_64"
                else _SYS_RENAMEAT2_LINUX_AARCH64
                if machine in {"aarch64", "arm64"}
                else None
            )
            if nr is None:
                raise RuntimeError(f"Unsupported Linux architecture for renameat2: {machine}")
            syscall = libc.syscall
            syscall.argtypes = [
                ctypes.c_long,
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_uint,
            ]
            syscall.restype = ctypes.c_long
            rc = syscall(nr, -100, src_b, -100, dst_b, _RENAME_NOREPLACE)
        if rc != 0:
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err), str(src), None, str(dst))
        return
    if os.path.lexists(dst):
        raise FileExistsError(errno.EEXIST, "File exists", str(dst))
    os.replace(src, dst)


class AdmissionTraceMissingError(ValueError):
    """The admission trace file of a probe does not exist.

    This is what an unpatched vLLM, or a patched one with the collector off, produces. It is a
    ``ValueError`` so every existing fail-closed handler still applies; ``qualify`` turns it
    into a written failure report with the reason ``TRACE_MISSING`` (decision of 2026-11-16).
    """

    reason_code = "TRACE_MISSING"


class CollectorHealthError(RuntimeError):
    """Raised when the admission collector encounters overflow, write failure, or incomplete state."""


@dataclass(frozen=True, slots=True)
class CollectorReceipt:
    schema_version: str
    instrumentation_version: str
    clock_domain_id: str
    enabled: bool
    captured_count: int
    persisted_count: int
    dropped_count: int
    overflowed: bool
    healthy: bool
    complete: bool
    success: bool
    flush_status: str
    trace_sha256: str | None
    write_error: str | None = None
    log_path: str | None = None
    receipt_path: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "instrumentation_version": self.instrumentation_version,
            "clock_domain_id": self.clock_domain_id,
            "enabled": self.enabled,
            "captured_count": self.captured_count,
            "persisted_count": self.persisted_count,
            "dropped_count": self.dropped_count,
            "overflowed": self.overflowed,
            "healthy": self.healthy,
            "complete": self.complete,
            "success": self.success,
            "flush_status": self.flush_status,
            "trace_sha256": self.trace_sha256,
            "write_error": self.write_error,
            "log_path": self.log_path,
            "receipt_path": self.receipt_path,
        }


@dataclass(frozen=True, slots=True)
class AdmissionEvent:
    request_id: str | None
    engine_request_id: str | None
    event_kind: str
    decision_id: str | None
    monotonic_ns: int
    clock_domain_id: str
    running_ids: tuple[str, ...]
    waiting_ids: tuple[str, ...]
    preempted_ids: tuple[str, ...]
    terminal_reason: str | None
    external_request_id: str | None = None
    native_queued_ns: int | None = None
    native_scheduled_ns: int | None = None
    native_output_envelope_ns: int | None = None
    pre_finish_status: str | None = None
    log_stats_enabled: bool = True
    event_seq: int = 0
    schema_version: str = EVENT_SCHEMA_VERSION
    instrumentation_version: str = INSTRUMENTATION_VERSION


@dataclass(frozen=True, slots=True)
class RequestRow:
    request_id: str
    response_id: str | None
    engine_request_id: str | None
    generation_mode: GenerationMode
    output_tokens_max: int
    output_tokens_actual: int | None
    request_status: RequestStatus
    finish_reason: str | None
    api_queue_ms: float | None = None
    api_ttft_after_schedule_ms: float | None = None
    api_decode_ms: float | None = None
    frontend_e2e_wall_ms: float | None = None
    aggregate_running_gauge: int | None = None
    aggregate_waiting_gauge: int | None = None
    client_send_ns: int = 0
    client_clock_domain_id: str | None = None


FLOAT_TIMESTAMP_TOLERANCE_NS = 1_000


@dataclass(frozen=True, slots=True)
class AdmissionConfig:
    clock_domain_id: str
    max_num_seqs: int = 16
    require_log_stats: bool = True
    parity_tolerance_ms: float = 1e-3
    float_timestamp_tolerance_ns: int = FLOAT_TIMESTAMP_TOLERANCE_NS
    upstream_tree_sha256: str | None = PINNED_VLLM_MANIFEST_SHA256
    patched_b_tree_sha256: str | None = None
    patched_c_tree_sha256: str | None = None
    require_bc_source_identity: bool = True
    collector_overflowed: bool = False
    collector_healthy: bool = True
    collector_complete: bool = True
    initial_running_ids: tuple[str, ...] = ()
    initial_waiting_ids: tuple[str, ...] = ()
    initial_preempted_ids: tuple[str, ...] = ()



@dataclass(frozen=True, slots=True)
class FirstAdmissionState:
    request_id: str
    external_request_id: str | None
    engine_request_id: str
    decision_id: str
    C_adm: int
    Q_adm: int
    admitted_ns: int
    post_decision_ns: int
    running_ids: tuple[str, ...]
    waiting_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RequestLifecycle:
    request_id: str
    external_request_id: str | None
    engine_request_id: str | None
    W_ms: float | None
    S_ms: float | None
    T_ms: float | None
    preemption_count: int
    readmission_count: int
    terminal_event_kind: str | None
    terminal_reason: str | None
    completed: bool
    cancelled: bool
    cancelled_before_admission: bool
    parity_verified: bool


@dataclass(frozen=True, slots=True)
class StateValidation:
    valid: bool
    status: str
    errors: tuple[str, ...]
    first_admission: Mapping[str, FirstAdmissionState]
    lifecycle_by_request: Mapping[str, RequestLifecycle]
    source_identity_verified: bool

    @property
    def is_valid(self) -> bool:
        return self.valid


@dataclass(frozen=True, slots=True)
class QualifiedRequest:
    request_id: str
    response_id: str | None
    engine_request_id: str | None
    generation_mode: GenerationMode
    output_tokens_max: int
    output_tokens_actual: int | None
    request_status: RequestStatus
    finish_reason: str | None
    C_adm: int | None
    Q_adm: int | None
    W_ms: float | None
    S_ms: float | None
    T_ms: float | None
    preemption_count: int
    fixed_length_achieved: bool | None
    state_qualified: bool
    disqualification_reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PatchVerification:
    commit: str
    manifest_sha256: str
    patch_sha256: str
    patched_files: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class VllmAbcPreparation:
    a_root: Path
    b_root: Path
    c_root: Path
    a_tree_sha256: str
    b_tree_sha256: str
    c_tree_sha256: str


_SYSTEM_SYMLINK_ROOTS = frozenset({Path("/tmp"), Path("/var"), Path("/etc")})
_ACTIVE_PATHS_LOCK = threading.Lock()
_ACTIVE_COLLECTOR_PATHS: set[str] = set()
_ABORTED_RECEIPTS_LOCK = threading.Lock()
_ABORTED_RECEIPT_PATHS: dict[str, CollectorReceipt] = {}
_PENDING_RECEIPT_TMP_PATHS: dict[str, dict[Path, int | None]] = {}


def _canonical_path_key(path: Path) -> str:
    p = Path(path)
    try:
        parent_resolved = p.parent.resolve(strict=False)
    except OSError:
        parent_resolved = p.parent.absolute()
    return str(parent_resolved / p.name)


def _assert_no_symlink_chain(path: Path) -> None:
    p = Path(path).expanduser()
    if not p.is_absolute():
        p = Path(os.getcwd()) / p
    for idx, candidate in enumerate((p, *p.parents)):
        if idx > 0 and candidate in _SYSTEM_SYMLINK_ROOTS:
            continue
        try:
            st = os.lstat(candidate)
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(st.st_mode):
            raise OSError(
                errno.ELOOP, f"Refusing symlink path component: {candidate}"
            )


def _ensure_parent_dirs_no_symlink(path: Path) -> None:
    target = Path(path)
    _assert_no_symlink_chain(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    _assert_no_symlink_chain(target)


def collector_receipt_path(log_path: Path) -> Path:
    p = Path(log_path)
    return p.with_name(f"{p.name}.receipt.json")


def collector_abort_marker_path(log_path: Path) -> Path:
    p = Path(log_path)
    return p.with_name(f"{p.name}.aborted.json")


def collector_confirm_marker_path(log_path: Path) -> Path:
    p = Path(log_path)
    return p.with_name(f"{p.name}.confirmed.json")


# Sample-size record 2026-12-04 §6D.5 F1: once the server process group is confirmed dead the harness
# seals each Condition C session trace from the file itself. The collector's own receipt is never
# touched; the seal is a separate sibling written once (O_EXCL). A non-drained stop records the open
# requests and stays SEALED; only a drained stop fails on a missing terminal event (reviewer ruling 3).
ADMISSION_SEAL_SCHEMA = "paper1-admission-seal-v1"
SEAL_STOP_MODES = ("drain", "drain_failed", "no_drain", "startup_failure", "stop_owned")


def admission_seal_path(log_path: Path) -> Path:
    p = Path(log_path)
    return p.with_name(f"{p.name}.seal.json")


def _receipt_flush_status_for_seal(log_path: Path) -> str:
    receipt_file = collector_receipt_path(log_path)
    try:
        payload = json.loads(_read_regular(receipt_file).decode("utf-8"))
    except FileNotFoundError:
        return "MISSING"
    except (OSError, ValueError, UnicodeDecodeError):
        return "UNREADABLE"
    status = payload.get("flush_status") if isinstance(payload, dict) else None
    return status if isinstance(status, str) else "UNREADABLE"


def _seal_payload_from_bytes(data: bytes | None) -> dict[str, object]:
    defects: list[str] = []
    if data is None:
        return {
            "defects": ["TRACE_MISSING"],
            "trace_sha256": None,
            "size_bytes": 0,
            "line_count": 0,
            "last_event_seq": None,
            "requests": 0,
            "requests_without_terminal": 0,
            "requests_with_extra_terminal": 0,
        }
    chunks = data.split(b"\n")
    tail = chunks.pop()  # bytes after the last newline; empty for a well-terminated file
    if tail:
        defects.append("TRUNCATED_LAST_LINE")
    last_event_seq: int | None = None
    seq_ok = True
    terminals: dict[str, int] = {}
    for position, line in enumerate(chunks):
        try:
            row = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            row = None
        if not isinstance(row, dict):
            if "INVALID_JSON_LINE" not in defects:
                defects.append("INVALID_JSON_LINE")
            continue
        seq = row.get("event_seq")
        if type(seq) is not int or seq != position:
            seq_ok = False
        if type(seq) is int:
            last_event_seq = seq
        key = row.get("engine_request_id") or row.get("external_request_id")
        if isinstance(key, str) and key:
            count = terminals.setdefault(key, 0)
            if row.get("event_kind") in _TERMINAL_EVENT_KINDS:
                terminals[key] = count + 1
    if not seq_ok:
        defects.append("EVENT_SEQ_NOT_CONTIGUOUS")
    without_terminal = sum(1 for c in terminals.values() if c == 0)
    extra_terminal = sum(1 for c in terminals.values() if c > 1)
    if extra_terminal:
        defects.append("EXTRA_TERMINAL_EVENT")
    return {
        "defects": defects,
        "trace_sha256": _sha256(data),
        "size_bytes": len(data),
        "line_count": len(chunks),
        "last_event_seq": last_event_seq,
        "requests": len(terminals),
        "requests_without_terminal": without_terminal,
        "requests_with_extra_terminal": extra_terminal,
    }


def seal_trace_from_file(
    log_path: Path, *, stop_mode: str, utc: str | None = None
) -> dict[str, object]:
    """Seal a session trace from its bytes; refuse a second seal (FileExistsError)."""
    if stop_mode not in SEAL_STOP_MODES:
        raise ValueError(f"Unknown admission seal stop_mode: {stop_mode!r}")
    trace_path = Path(log_path)
    seal_file = admission_seal_path(trace_path)
    _assert_no_symlink_chain(trace_path)
    _assert_no_symlink_chain(seal_file)
    if os.path.lexists(seal_file):
        raise FileExistsError(errno.EEXIST, "Admission seal already exists", str(seal_file))
    try:
        data: bytes | None = _read_regular(trace_path)
    except FileNotFoundError:
        data = None
    facts = _seal_payload_from_bytes(data)
    defects = list(facts.pop("defects"))  # type: ignore[call-overload]
    if stop_mode == "drain" and int(facts["requests_without_terminal"]) > 0:  # type: ignore[call-overload]
        defects.append("MISSING_TERMINAL_EVENT")
    if utc is None:
        utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    payload: dict[str, object] = {
        "schema_version": ADMISSION_SEAL_SCHEMA,
        "sealed_by": "harness-post-stop",
        "status": "SEAL_FAILED" if defects else "SEALED",
        "defects": defects,
        "stop_mode": stop_mode,
        "trace_name": trace_path.name,
        **facts,
        "collector_receipt_flush_status": _receipt_flush_status_for_seal(trace_path),
        "captured_count": None,
        "dropped_count": "unattested",
        "utc": utc,
    }
    body = (json.dumps(payload, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")
    # Review m3: write a temp sibling, fsync it, then publish with link() - atomic and no-replace, so a
    # crash never leaves a truncated seal and a concurrent seal still loses with FileExistsError.
    # (link() rather than os.replace(): replace would overwrite a seal written in between.)
    tmp_file = seal_file.with_name(f".{seal_file.name}.tmp-{os.getpid()}-{threading.get_ident()}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_CLOEXEC", 0)
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(tmp_file, flags, 0o644)
        try:
            view = memoryview(body)
            while view:
                written = os.write(fd, view)
                view = view[written:]
            os.fsync(fd)
        finally:
            os.close(fd)
        os.link(tmp_file, seal_file, follow_symlinks=False)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp_file)
    try:
        dir_fd = _open_directory(seal_file.parent)
    except (OSError, ValueError):
        dir_fd = None
    if dir_fd is not None:
        try:
            os.fsync(dir_fd)
        except OSError:
            pass
        finally:
            os.close(dir_fd)
    return payload


def load_admission_seal(log_path: Path) -> dict[str, object] | None:
    """The harness seal of a session trace, or None when no seal exists."""
    seal_file = admission_seal_path(Path(log_path))
    _assert_no_symlink_chain(seal_file)
    try:
        raw = _read_regular(seal_file)
    except FileNotFoundError:
        return None
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict) or payload.get("schema_version") != ADMISSION_SEAL_SCHEMA:
        raise ValueError(f"Invalid admission seal: {seal_file.name}")
    return payload


def _reset_receipt_publication_state(receipt_file: Path) -> None:
    key = _canonical_path_key(receipt_file)
    with _ABORTED_RECEIPTS_LOCK:
        _ABORTED_RECEIPT_PATHS.pop(key, None)
        pending = tuple(_PENDING_RECEIPT_TMP_PATHS.pop(key, {}).items())
    for tmp_path, dup_fd in pending:
        if dup_fd is not None:
            try:
                os.close(dup_fd)
            except OSError:
                pass
        if os.path.lexists(tmp_path):
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _overwrite_and_close_dup_fds(
    dup_fds: Sequence[int], timeout_bytes: bytes
) -> None:
    for dup_fd in dup_fds:
        try:
            os.lseek(dup_fd, 0, os.SEEK_SET)
            os.ftruncate(dup_fd, 0)
            view = memoryview(timeout_bytes)
            total = 0
            while total < len(timeout_bytes):
                written = os.write(dup_fd, view[total:])
                if written <= 0:
                    break
                total += written
        except OSError:
            pass
        finally:
            try:
                os.close(dup_fd)
            except OSError:
                pass


def _register_aborted_receipt(
    receipt_file: Path, receipt: CollectorReceipt
) -> tuple[Path, ...]:
    key = _canonical_path_key(receipt_file)
    with _ABORTED_RECEIPTS_LOCK:
        _ABORTED_RECEIPT_PATHS[key] = receipt
        pending = tuple(_PENDING_RECEIPT_TMP_PATHS.pop(key, {}).items())
    tmp_paths: list[Path] = []
    dup_fds: list[int] = []
    for tmp_path, dup_fd in pending:
        tmp_paths.append(tmp_path)
        if dup_fd is not None:
            dup_fds.append(dup_fd)
    if dup_fds:
        timeout_bytes = _serialize_receipt_bytes(receipt)
        poison_thread = threading.Thread(
            target=_overwrite_and_close_dup_fds,
            args=(tuple(dup_fds), timeout_bytes),
            name="paper1-vllm-admission-poison-tmp",
            daemon=True,
        )
        poison_thread.start()
        poison_thread.join(timeout=0.002)
    return tuple(tmp_paths)


def _get_aborted_receipt(receipt_file: Path) -> CollectorReceipt | None:
    key = _canonical_path_key(receipt_file)
    with _ABORTED_RECEIPTS_LOCK:
        return _ABORTED_RECEIPT_PATHS.get(key)


def _neutralize_and_truncate_confirm_fds(
    confirm_fd: int | None,
    confirm_trunc_fd: int | None,
    *,
    in_use: bool = False,
) -> None:
    if confirm_fd is not None:
        if in_use:
            devnull_fd: int | None = None
            try:
                devnull_fd = os.open(
                    os.devnull, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
                )
                os.dup2(devnull_fd, confirm_fd)
            except OSError:
                try:
                    os.close(confirm_fd)
                except OSError:
                    pass
            finally:
                if devnull_fd is not None:
                    try:
                        os.close(devnull_fd)
                    except OSError:
                        pass
        else:
            try:
                os.close(confirm_fd)
            except OSError:
                pass
    if confirm_trunc_fd is not None:
        try:
            os.ftruncate(confirm_trunc_fd, 0)
        except OSError:
            pass
        try:
            os.close(confirm_trunc_fd)
        except OSError:
            pass


def _default_stream_factory(path: Path) -> Any:
    target = Path(path)
    _ensure_parent_dirs_no_symlink(target)
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    fd = os.open(target, flags, 0o644)
    try:
        return os.fdopen(fd, "wb", buffering=65536)
    except Exception:
        os.close(fd)
        if os.path.lexists(target):
            try:
                target.unlink()
            except OSError:
                pass
        raise


def _serialize_event_bytes(ev: AdmissionEvent) -> bytes:
    row = {
        "schema_version": ev.schema_version,
        "instrumentation_version": ev.instrumentation_version,
        "event_seq": ev.event_seq,
        "request_id": ev.request_id,
        "engine_request_id": ev.engine_request_id,
        "event_kind": ev.event_kind,
        "decision_id": ev.decision_id,
        "monotonic_ns": ev.monotonic_ns,
        "clock_domain_id": ev.clock_domain_id,
        "running_ids": list(ev.running_ids),
        "waiting_ids": list(ev.waiting_ids),
        "preempted_ids": list(ev.preempted_ids),
        "terminal_reason": ev.terminal_reason,
        "external_request_id": ev.external_request_id,
        "native_queued_ns": ev.native_queued_ns,
        "native_scheduled_ns": ev.native_scheduled_ns,
        "native_output_envelope_ns": ev.native_output_envelope_ns,
        "pre_finish_status": ev.pre_finish_status,
        "log_stats_enabled": ev.log_stats_enabled,
    }
    return (
        json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode("utf-8")


def _serialize_receipt_bytes(receipt: CollectorReceipt) -> bytes:
    return (
        json.dumps(
            receipt.to_dict(), sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        + "\n"
    ).encode("utf-8")


def _write_receipt_file_exclusive(
    receipt_file: Path, receipt: CollectorReceipt
) -> None:
    target = Path(receipt_file)
    _ensure_parent_dirs_no_symlink(target)
    payload_bytes = _serialize_receipt_bytes(receipt)
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    fd = os.open(target, flags, 0o644)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload_bytes)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError as exc:
                if exc.errno not in {
                    errno.EINVAL,
                    errno.ENOTSUP,
                    getattr(errno, "EOPNOTSUPP", errno.ENOTSUP),
                    errno.EBADF,
                }:
                    raise
    except Exception:
        if os.path.lexists(target):
            try:
                target.unlink()
            except OSError:
                pass
        raise


def _write_aborted_receipt_direct(
    receipt_file: Path, receipt: CollectorReceipt
) -> None:
    """Persist an aborted/timed-out receipt or abort marker directly without fsync, os.replace, or locks."""
    target = Path(receipt_file)
    _ensure_parent_dirs_no_symlink(target)
    payload_bytes = _serialize_receipt_bytes(receipt)
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_TRUNC
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    fd = os.open(target, flags, 0o644)
    try:
        view = memoryview(payload_bytes)
        total = 0
        while total < len(payload_bytes):
            written = os.write(fd, view[total:])
            if written <= 0:
                raise OSError(errno.EIO, f"Short write to {target}")
            total += written
    finally:
        os.close(fd)


def _write_receipt_file_atomic(
    receipt_file: Path,
    receipt: CollectorReceipt,
    *,
    abort_check: Callable[[], bool] | None = None,
) -> None:
    target = Path(receipt_file)
    _ensure_parent_dirs_no_symlink(target)
    key = _canonical_path_key(target)
    if (abort_check is not None and abort_check()) or _get_aborted_receipt(
        target
    ) is not None:
        raise TimeoutError("Receipt write aborted after close deadline")

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.tmp-", dir=str(target.parent)
    )
    tmp_path = Path(tmp_name)
    dup_fd: int | None = None
    try:
        dup_fd = os.dup(fd)
    except OSError:
        dup_fd = None
    with _ABORTED_RECEIPTS_LOCK:
        if key in _ABORTED_RECEIPT_PATHS:
            aborted_before_write = True
        else:
            _PENDING_RECEIPT_TMP_PATHS.setdefault(key, {})[tmp_path] = None
            aborted_before_write = False
    if aborted_before_write:
        try:
            os.close(fd)
        except OSError:
            pass
        if dup_fd is not None:
            try:
                os.close(dup_fd)
            except OSError:
                pass
        if os.path.lexists(tmp_path):
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise TimeoutError("Receipt write aborted after close deadline")

    payload_bytes = _serialize_receipt_bytes(receipt)
    registered_dup_fd = False
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        pre_replace_aborted = (
            (abort_check is not None and abort_check())
            or not os.path.lexists(tmp_path)
        )
        with _ABORTED_RECEIPTS_LOCK:
            if pre_replace_aborted or key in _ABORTED_RECEIPT_PATHS:
                aborted_after_write = True
            else:
                _PENDING_RECEIPT_TMP_PATHS.setdefault(key, {})[tmp_path] = dup_fd
                registered_dup_fd = True
                aborted_after_write = False
        if aborted_after_write:
            raise TimeoutError("Receipt commit aborted after close deadline")
        try:
            os.replace(tmp_path, target)
        except FileNotFoundError as exc:
            if _get_aborted_receipt(target) is not None or (
                abort_check is not None and abort_check()
            ):
                raise TimeoutError(
                    "Receipt commit aborted after close deadline"
                ) from exc
            raise
        aborted_after_replace = _get_aborted_receipt(target)
        if aborted_after_replace is not None or (
            abort_check is not None and abort_check()
        ):
            if aborted_after_replace is not None:
                try:
                    _write_aborted_receipt_direct(target, aborted_after_replace)
                except OSError:
                    pass
            raise TimeoutError("Receipt commit aborted after close deadline")
    finally:
        popped_dup_fd: int | None = None
        with _ABORTED_RECEIPTS_LOCK:
            pending = _PENDING_RECEIPT_TMP_PATHS.get(key)
            if pending is not None and tmp_path in pending:
                popped_dup_fd = pending.pop(tmp_path, None)
                if not pending:
                    _PENDING_RECEIPT_TMP_PATHS.pop(key, None)
        fd_to_close = popped_dup_fd if registered_dup_fd else dup_fd
        if fd_to_close is not None:
            try:
                os.close(fd_to_close)
            except OSError:
                pass
        if os.path.lexists(tmp_path):
            try:
                tmp_path.unlink()
            except OSError:
                pass


class VllmAdmissionCollector:
    """Bounded queue + background writer collector for vLLM 0.25.0 scheduler admission events.

    When ``enabled=False`` (Condition B), all recording methods return immediately
    without starting a writer thread, allocating events, or touching disk.
    When ``enabled=True`` (Condition C), hooks append immutable ``AdmissionEvent``
    records to a bounded queue (no unbounded full-run list) and a background writer
    thread serializes and flushes them to ``log_path``.
    """

    def __init__(
        self,
        *,
        clock_domain_id: str,
        enabled: bool = False,
        max_events: int = 131_072,
        log_path: Path | None = None,
        writer_batch_size: int = 512,
        stream_factory: Callable[[Path], Any] | None = None,
        receipt_writer: Callable[[Path, CollectorReceipt], None] | None = None,
        on_health_failure: Callable[[CollectorReceipt], None] | None = None,
        auto_start_writer: bool = False,
    ) -> None:
        if not isinstance(clock_domain_id, str) or not clock_domain_id:
            raise ValueError("clock_domain_id must be a non-empty string")
        if type(enabled) is not bool:
            raise ValueError("enabled must be a bool")
        if type(max_events) is not int or max_events <= 0:
            raise ValueError("max_events must be a positive int")
        if type(writer_batch_size) is not int or writer_batch_size <= 0:
            raise ValueError("writer_batch_size must be a positive int")
        if type(auto_start_writer) is not bool:
            raise ValueError("auto_start_writer must be a bool")

        self.clock_domain_id = clock_domain_id
        self.enabled = enabled
        self.max_events = max_events
        self.log_path = Path(log_path) if log_path is not None else None
        self.receipt_path = (
            collector_receipt_path(self.log_path) if self.log_path is not None else None
        )
        self._writer_batch_size = writer_batch_size
        self._stream_factory = stream_factory or _default_stream_factory
        self._receipt_writer = receipt_writer
        self._on_health_failure = on_health_failure

        self._cond = threading.Condition(threading.Lock())
        self._queue: deque[AdmissionEvent] = deque()
        self._external_to_request_id: dict[str, str] = {}
        self._decision_seq = 0

        self._captured_count = 0
        self._persisted_count = 0
        self._dropped_count = 0
        self._in_flight_batch_count = 0
        self.overflowed = False
        self._healthy = True
        self._flush_status = "DISABLED" if not enabled else "IN_PROGRESS"
        self._write_error: str | None = None
        self._stream_failed = False
        self._owns_output_paths = False
        self._path_claim_failed = False
        self._claimed_path_keys: tuple[str, ...] = ()
        self._stream_finalizing = False
        self._stop_requested = False
        self._aborted = False
        self._closed = False
        self._close_receipt: CollectorReceipt | None = None
        self._health_notified = False

        self._writer_thread: threading.Thread | None = None
        self._close_worker: threading.Thread | None = None
        self._stream: Any = None
        self._confirm_fd: int | None = None
        self._confirm_trunc_fd: int | None = None
        self._confirm_fd_in_use = False
        self._sha256_hasher = hashlib.sha256()

        if self.enabled and auto_start_writer and self.log_path is not None:
            self.start_writer()

    @classmethod
    def from_env(cls, *, clock_domain_id: str | None = None) -> VllmAdmissionCollector:
        enabled_raw = os.environ.get("PAPER1_ADMISSION_ENABLED", "0").strip().lower()
        enabled = enabled_raw in {"1", "true", "yes", "on"}
        domain = clock_domain_id or os.environ.get("PAPER1_CLOCK_DOMAIN_ID", "mono-node-01")
        log_env = os.environ.get("PAPER1_ADMISSION_LOG_PATH")
        max_events_raw = os.environ.get("PAPER1_ADMISSION_MAX_EVENTS")
        batch_size_raw = os.environ.get("PAPER1_ADMISSION_BATCH_SIZE")
        max_events = int(max_events_raw) if max_events_raw is not None else 131_072
        batch_size = int(batch_size_raw) if batch_size_raw is not None else 512
        return cls(
            clock_domain_id=domain,
            enabled=enabled,
            max_events=max_events,
            writer_batch_size=batch_size,
            log_path=Path(log_env) if log_env else None,
        )

    @property
    def writer_alive(self) -> bool:
        t = self._writer_thread
        return bool(t is not None and t.is_alive())

    @property
    def queued_count(self) -> int:
        with self._cond:
            return len(self._queue)

    @property
    def healthy(self) -> bool:
        with self._cond:
            return self._healthy and not self.overflowed and self._write_error is None

    def _snapshot_receipt_locked(
        self,
        *,
        complete: bool,
        success: bool,
        flush_status: str,
        trace_sha256: str | None,
    ) -> CollectorReceipt:
        return CollectorReceipt(
            schema_version=RECEIPT_SCHEMA_VERSION,
            instrumentation_version=INSTRUMENTATION_VERSION,
            clock_domain_id=self.clock_domain_id,
            enabled=self.enabled,
            captured_count=self._captured_count,
            persisted_count=self._persisted_count,
            dropped_count=self._dropped_count,
            overflowed=self.overflowed,
            healthy=self._healthy and not self.overflowed and self._write_error is None,
            complete=complete,
            success=success,
            flush_status=flush_status,
            trace_sha256=trace_sha256,
            write_error=self._write_error,
            log_path=str(self.log_path) if self.log_path is not None else None,
            receipt_path=str(self.receipt_path) if self.receipt_path is not None else None,
        )

    def _trigger_health_failure_locked(
        self, *, flush_status: str, error: str
    ) -> CollectorReceipt:
        had_stream_failure = self._stream_failed
        self._healthy = False
        if flush_status in {"WRITE_ERROR", "TIMEOUT"}:
            self._stream_failed = True
        if self._flush_status not in {"WRITE_ERROR", "TIMEOUT", "OVERFLOW"} or (
            not had_stream_failure and flush_status in {"WRITE_ERROR", "TIMEOUT"}
        ):
            self._flush_status = flush_status
        if self._write_error is None or (
            not had_stream_failure and flush_status in {"WRITE_ERROR", "TIMEOUT"}
        ):
            self._write_error = error
        receipt = self._snapshot_receipt_locked(
            complete=False,
            success=False,
            flush_status=self._flush_status,
            trace_sha256=None,
        )
        return receipt

    def _notify_health_callback_only(self, receipt: CollectorReceipt) -> None:
        cb = self._on_health_failure
        should_call = False
        with self._cond:
            if not self._health_notified:
                self._health_notified = True
                should_call = cb is not None
        if should_call and cb is not None:
            try:
                cb(receipt)
            except (OSError, RuntimeError, ValueError, TypeError):
                return

    def _notify_and_persist_health_failure(self, receipt: CollectorReceipt) -> None:
        with self._cond:
            owns_paths = self._owns_output_paths
            receipt_path = self.receipt_path
            confirm_fd_to_close = self._confirm_fd
            confirm_trunc_to_close = self._confirm_trunc_fd
            confirm_in_use = self._confirm_fd_in_use
            self._confirm_fd = None
            self._confirm_trunc_fd = None
        _neutralize_and_truncate_confirm_fds(
            confirm_fd_to_close, confirm_trunc_to_close, in_use=confirm_in_use
        )
        if owns_paths and receipt_path is not None:
            try:
                _write_aborted_receipt_direct(receipt_path, receipt)
            except OSError:
                pass
        self._notify_health_callback_only(receipt)

    def _claim_output_paths_and_open_stream(self, *, open_stream: bool) -> None:
        """Exclusively claim (log_path, receipt_path, abort_marker_path, confirm_marker_path) without overwriting any existing file or symlink."""
        with self._cond:
            already_owns = self._owns_output_paths
            if already_owns and (not open_stream or self._stream is not None):
                return
            if self._path_claim_failed:
                raise FileExistsError(
                    self._write_error or "Collector output path claim already failed"
                )
            log_path = self.log_path
            receipt_path = self.receipt_path
            init_status = "OVERFLOW" if self.overflowed else "IN_PROGRESS"
            init_receipt = self._snapshot_receipt_locked(
                complete=False,
                success=False,
                flush_status=init_status,
                trace_sha256=None,
            )

        if log_path is None:
            raise ValueError("log_path is required when claiming collector output paths")

        if already_owns:
            _assert_no_symlink_chain(log_path)
            if os.path.lexists(log_path):
                raise FileExistsError(
                    errno.EEXIST,
                    "Admission trace file already exists",
                    str(log_path),
                )
            opened_stream = self._stream_factory(log_path)
            with self._cond:
                self._stream = opened_stream
            return

        abort_marker_path = collector_abort_marker_path(log_path)
        confirm_marker_path = collector_confirm_marker_path(log_path)
        claimed_keys: tuple[str, ...] = ()
        created_receipt = False
        created_confirm = False
        opened_confirm_fd: int | None = None
        opened_confirm_trunc_fd: int | None = None
        opened_stream: Any = None
        try:
            _assert_no_symlink_chain(log_path)
            _assert_no_symlink_chain(abort_marker_path)
            _assert_no_symlink_chain(confirm_marker_path)
            if receipt_path is not None:
                _assert_no_symlink_chain(receipt_path)

            if os.path.lexists(log_path):
                raise FileExistsError(
                    errno.EEXIST, "Admission trace file already exists", str(log_path)
                )
            if os.path.lexists(abort_marker_path):
                raise FileExistsError(
                    errno.EEXIST,
                    "Admission abort marker file already exists",
                    str(abort_marker_path),
                )
            if os.path.lexists(confirm_marker_path):
                raise FileExistsError(
                    errno.EEXIST,
                    "Admission confirm marker file already exists",
                    str(confirm_marker_path),
                )
            if receipt_path is not None and os.path.lexists(receipt_path):
                raise FileExistsError(
                    errno.EEXIST,
                    "Admission receipt file already exists",
                    str(receipt_path),
                )

            log_key = _canonical_path_key(log_path)
            abort_key = _canonical_path_key(abort_marker_path)
            confirm_key = _canonical_path_key(confirm_marker_path)
            keys = (
                (log_key, _canonical_path_key(receipt_path), abort_key, confirm_key)
                if receipt_path is not None
                else (log_key, abort_key, confirm_key)
            )
            with _ACTIVE_PATHS_LOCK:
                if any(k in _ACTIVE_COLLECTOR_PATHS for k in keys):
                    raise FileExistsError(
                        errno.EEXIST,
                        "Admission trace path is already claimed by another collector",
                        str(log_path),
                    )
                for k in keys:
                    _ACTIVE_COLLECTOR_PATHS.add(k)
                claimed_keys = keys

            if receipt_path is not None:
                _reset_receipt_publication_state(receipt_path)
                _write_receipt_file_exclusive(receipt_path, init_receipt)
                created_receipt = True

            _ensure_parent_dirs_no_symlink(confirm_marker_path)
            confirm_flags = (
                os.O_WRONLY
                | os.O_CREAT
                | os.O_EXCL
                | getattr(os, "O_CLOEXEC", 0)
                | getattr(os, "O_NOFOLLOW", 0)
            )
            opened_confirm_fd = os.open(confirm_marker_path, confirm_flags, 0o644)
            created_confirm = True
            opened_confirm_trunc_fd = os.dup(opened_confirm_fd)

            if open_stream:
                _assert_no_symlink_chain(log_path)
                if os.path.lexists(log_path):
                    raise FileExistsError(
                        errno.EEXIST,
                        "Admission trace file already exists",
                        str(log_path),
                    )
                opened_stream = self._stream_factory(log_path)
        except Exception:
            if opened_stream is not None:
                try:
                    opened_stream.close()
                except (OSError, RuntimeError, ValueError, TypeError):
                    pass
            if opened_confirm_trunc_fd is not None:
                try:
                    os.close(opened_confirm_trunc_fd)
                except OSError:
                    pass
            if opened_confirm_fd is not None:
                try:
                    os.close(opened_confirm_fd)
                except OSError:
                    pass
            if created_confirm and os.path.lexists(confirm_marker_path):
                try:
                    confirm_marker_path.unlink()
                except OSError:
                    pass
            if created_receipt and receipt_path is not None and os.path.lexists(receipt_path):
                try:
                    receipt_path.unlink()
                except OSError:
                    pass
            if claimed_keys:
                with _ACTIVE_PATHS_LOCK:
                    for k in claimed_keys:
                        _ACTIVE_COLLECTOR_PATHS.discard(k)
            with self._cond:
                self._path_claim_failed = True
                self._owns_output_paths = False
            raise

        with self._cond:
            self._owns_output_paths = True
            self._claimed_path_keys = claimed_keys
            self._confirm_fd = opened_confirm_fd
            self._confirm_trunc_fd = opened_confirm_trunc_fd
            if open_stream:
                self._stream = opened_stream

    def _release_claimed_paths(self) -> None:
        with self._cond:
            keys = self._claimed_path_keys
            self._claimed_path_keys = ()
        if keys:
            with _ACTIVE_PATHS_LOCK:
                for k in keys:
                    _ACTIVE_COLLECTOR_PATHS.discard(k)

    def check_health(self) -> None:
        """Raise CollectorHealthError if any overflow, write error, or timeout occurred."""
        with self._cond:
            self._external_finish_batch_ns = None
            if not self._healthy or self.overflowed or self._write_error is not None:
                detail = self._write_error or self._flush_status
                raise CollectorHealthError(
                    f"Admission collector unhealthy ({self._flush_status}): {detail}"
                )

    def start_writer(self) -> bool:
        if not self.enabled:
            return False
        failure_receipt: CollectorReceipt | None = None
        with self._cond:
            if self._closed or self._aborted or self._stream_failed or not self._healthy:
                return False
            if self._writer_thread is not None and self._writer_thread.is_alive():
                return True
            if self.log_path is None:
                failure_receipt = self._trigger_health_failure_locked(
                    flush_status="WRITE_ERROR",
                    error="log_path is required when collector writer is started",
                )

        if failure_receipt is None:
            try:
                self._claim_output_paths_and_open_stream(open_stream=True)
            except (OSError, RuntimeError, ValueError, TypeError) as exc:
                with self._cond:
                    failure_receipt = self._trigger_health_failure_locked(
                        flush_status="WRITE_ERROR",
                        error=f"Failed to start collector writer: {exc}",
                    )
            else:
                with self._cond:
                    if self._closed or self._aborted or self._stream_failed:
                        return False
                    self._stop_requested = False
                    thread = threading.Thread(
                        target=self._writer_loop,
                        name="paper1-vllm-admission-writer",
                        daemon=True,
                    )
                    self._writer_thread = thread
                    thread.start()
                    return True

        if failure_receipt is not None:
            self._notify_and_persist_health_failure(failure_receipt)
        return False

    def _writer_loop(self) -> None:
        while True:
            with self._cond:
                while (
                    not self._queue
                    and not self._stop_requested
                    and not self._aborted
                    and not self._stream_failed
                ):
                    self._cond.wait(timeout=0.05)

                if self._aborted or self._stream_failed:
                    self._in_flight_batch_count = 0
                    self._cond.notify_all()
                    return

                if not self._queue:
                    if self._stop_requested:
                        self._in_flight_batch_count = 0
                        self._cond.notify_all()
                        return
                    continue

                batch: list[AdmissionEvent] = []
                while self._queue and len(batch) < self._writer_batch_size:
                    batch.append(self._queue.popleft())
                self._in_flight_batch_count = len(batch)
                self._cond.notify_all()

            failure_receipt: CollectorReceipt | None = None
            for idx, ev in enumerate(batch):
                with self._cond:
                    if self._aborted:
                        self._in_flight_batch_count = 0
                        self._cond.notify_all()
                        return
                    stream = self._stream

                line_bytes = _serialize_event_bytes(ev)
                try:
                    if stream is None:
                        raise OSError("Collector writer stream is not open")
                    written = stream.write(line_bytes)
                    if type(written) is not int or written != len(line_bytes):
                        raise OSError(
                            f"Partial write: expected {len(line_bytes)} bytes, wrote {written!r} bytes"
                        )
                    if idx == len(batch) - 1:
                        stream.flush()
                except (OSError, RuntimeError, ValueError, TypeError) as exc:
                    with self._cond:
                        if self._aborted:
                            self._in_flight_batch_count = 0
                            self._cond.notify_all()
                            return
                        remaining_in_batch = len(batch) - idx
                        queued_remaining = len(self._queue)
                        self._queue.clear()
                        self._dropped_count += remaining_in_batch + queued_remaining
                        failure_receipt = self._trigger_health_failure_locked(
                            flush_status="WRITE_ERROR",
                            error=f"{type(exc).__name__}: {exc}",
                        )
                    break
                else:
                    with self._cond:
                        if self._aborted:
                            self._in_flight_batch_count = 0
                            self._cond.notify_all()
                            return
                        self._sha256_hasher.update(line_bytes)
                        self._persisted_count += 1
                        self._in_flight_batch_count -= 1
                        self._cond.notify_all()

            if failure_receipt is not None:
                try:
                    self._notify_and_persist_health_failure(failure_receipt)
                finally:
                    with self._cond:
                        self._in_flight_batch_count = 0
                        self._cond.notify_all()
                return

    def wait_for_writer(self, timeout_s: float = 5.0) -> bool:
        """Wait up to timeout_s for the background writer to drain and flush all queued events."""
        if type(timeout_s) not in {int, float} or math.isnan(timeout_s) or timeout_s < 0:
            raise ValueError("timeout_s must be a non-negative number")
        if not self.enabled:
            return True
        deadline = time.monotonic() + float(timeout_s)
        with self._cond:
            while (
                (self._queue or self._in_flight_batch_count > 0)
                and not self._aborted
                and self._writer_thread is not None
                and self._writer_thread.is_alive()
            ):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._cond.wait(timeout=min(remaining, 0.02))
            return (
                not self._queue
                and self._in_flight_batch_count == 0
                and not self._aborted
                and self._write_error is None
            )

    def _drain_synchronously(
        self, *, deadline: float | None = None
    ) -> tuple[int, bool]:
        """Drain queued events without holding _cond across I/O calls. Returns (written_count, timed_out)."""
        if not self.enabled or self.log_path is None:
            return 0, False

        with self._cond:
            if self._aborted or self._closed or self._stream_failed or self._path_claim_failed:
                return 0, False
            has_items = bool(self._queue)
            needs_claim = not self._owns_output_paths or (
                has_items and self._stream is None
            )

        failure_receipt: CollectorReceipt | None = None
        if needs_claim and (has_items or deadline is not None):
            try:
                self._claim_output_paths_and_open_stream(open_stream=has_items)
            except (OSError, RuntimeError, ValueError, TypeError) as exc:
                with self._cond:
                    self._dropped_count = max(
                        self._dropped_count,
                        self._captured_count - self._persisted_count,
                    )
                    self._queue.clear()
                    failure_receipt = self._trigger_health_failure_locked(
                        flush_status="WRITE_ERROR",
                        error=f"{type(exc).__name__}: {exc}",
                    )
                self._notify_and_persist_health_failure(failure_receipt)
                return 0, False

        written_count = 0
        while True:
            if deadline is not None and time.monotonic() > deadline:
                return written_count, True
            with self._cond:
                if self._aborted or self._stream_failed or not self._queue:
                    stream_to_flush = self._stream if written_count > 0 and not self._aborted and not self._stream_failed else None
                    break
                ev = self._queue.popleft()
                self._in_flight_batch_count = 1
                stream = self._stream

            line_bytes = _serialize_event_bytes(ev)
            try:
                if stream is None:
                    raise OSError("Collector stream is not open")
                written = stream.write(line_bytes)
                if type(written) is not int or written != len(line_bytes):
                    raise OSError(
                        f"Partial write: expected {len(line_bytes)} bytes, wrote {written!r} bytes"
                    )
            except (OSError, RuntimeError, ValueError, TypeError) as exc:
                with self._cond:
                    self._in_flight_batch_count = 0
                    if self._aborted:
                        return written_count, True
                    self._dropped_count = max(
                        self._dropped_count,
                        self._captured_count - self._persisted_count,
                    )
                    self._queue.clear()
                    failure_receipt = self._trigger_health_failure_locked(
                        flush_status="WRITE_ERROR",
                        error=f"{type(exc).__name__}: {exc}",
                    )
                self._notify_and_persist_health_failure(failure_receipt)
                return written_count, False
            else:
                with self._cond:
                    self._in_flight_batch_count = 0
                    if self._aborted:
                        return written_count, True
                    self._sha256_hasher.update(line_bytes)
                    self._persisted_count += 1
                    written_count += 1

        if stream_to_flush is not None:
            if deadline is not None and time.monotonic() > deadline:
                return written_count, True
            try:
                stream_to_flush.flush()
            except (OSError, RuntimeError, ValueError, TypeError) as exc:
                with self._cond:
                    if self._aborted:
                        return written_count, True
                    self._dropped_count = max(
                        self._dropped_count,
                        self._captured_count - self._persisted_count,
                    )
                    failure_receipt = self._trigger_health_failure_locked(
                        flush_status="WRITE_ERROR",
                        error=f"{type(exc).__name__}: {exc}",
                    )
                self._notify_and_persist_health_failure(failure_receipt)
                return written_count, False

        return written_count, False

    def flush(self) -> int:
        """Drain currently queued events to log_path without finalizing the close receipt."""
        if not self.enabled or self.log_path is None:
            return 0
        if self.writer_alive:
            before = self._persisted_count
            self.wait_for_writer(timeout_s=5.0)
            return max(0, self._persisted_count - before)
        written, _ = self._drain_synchronously(deadline=None)
        return written

    def _is_aborted_or_past_deadline(self, deadline: float) -> bool:
        if time.monotonic() > deadline:
            return True
        with self._cond:
            return self._aborted or self._close_receipt is not None

    def _finalize_stream(
        self, *, capture_errors: bool, deadline: float | None = None
    ) -> str | None:
        with self._cond:
            if self._stream_finalizing:
                return None
            stream = self._stream
            if stream is None:
                return None
            self._stream_finalizing = True
            self._stream = None
            already_failed = self._stream_failed or self._aborted

        close_error: str | None = None
        try:
            if not already_failed and (
                deadline is None or not self._is_aborted_or_past_deadline(deadline)
            ):
                stream.flush()
                if deadline is None or not self._is_aborted_or_past_deadline(deadline):
                    if hasattr(stream, "fsync") and callable(stream.fsync):
                        stream.fsync()
                    elif hasattr(stream, "fileno"):
                        try:
                            fd = stream.fileno()
                        except (OSError, ValueError, AttributeError):
                            fd = None
                        if isinstance(fd, int) and fd >= 0:
                            try:
                                os.fsync(fd)
                            except OSError as exc:
                                if exc.errno not in {
                                    errno.EINVAL,
                                    errno.ENOTSUP,
                                    getattr(errno, "EOPNOTSUPP", errno.ENOTSUP),
                                    errno.EBADF,
                                }:
                                    raise
        except (OSError, RuntimeError, ValueError, TypeError) as exc:
            if capture_errors:
                close_error = f"{type(exc).__name__}: {exc}"
        finally:
            try:
                stream.close()
            except (OSError, RuntimeError, ValueError, TypeError) as exc:
                if capture_errors and close_error is None:
                    close_error = f"{type(exc).__name__}: {exc}"
        return close_error

    def _close_worker_entry(self, deadline: float, mark_incomplete: bool) -> None:
        with self._cond:
            if self._aborted or self._close_receipt is not None:
                return
            writer = self._writer_thread
            has_live_writer = writer is not None and writer.is_alive()

        # Phase 1: Drain queued events within shared deadline
        if has_live_writer and writer is not None:
            remaining = max(0.0, deadline - time.monotonic())
            writer.join(timeout=remaining)
            if writer.is_alive() or self._is_aborted_or_past_deadline(deadline):
                return
        elif self.log_path is not None:
            _, drain_timed_out = self._drain_synchronously(deadline=deadline)
            if drain_timed_out or self._is_aborted_or_past_deadline(deadline):
                return

        if self._is_aborted_or_past_deadline(deadline):
            return

        # Phase 2: Flush, fsync, and close stream within shared deadline
        stream_close_error = self._finalize_stream(
            capture_errors=True, deadline=deadline
        )
        if self._is_aborted_or_past_deadline(deadline):
            return

        # Phase 3: Verify persisted trace SHA-256 on disk within shared deadline
        trace_sha: str | None = None
        disk_verify_error: str | None = stream_close_error
        with self._cond:
            owns_paths = self._owns_output_paths
            persisted_count = self._persisted_count
            stream_failed = self._stream_failed
            expected_sha = self._sha256_hasher.hexdigest()

        if (
            owns_paths
            and self.log_path is not None
            and self.log_path.is_file()
            and persisted_count > 0
        ):
            try:
                disk_bytes = _read_regular(self.log_path)
                disk_sha = _sha256(disk_bytes)
                if not stream_failed and disk_sha != expected_sha:
                    if disk_verify_error is None:
                        disk_verify_error = (
                            f"Persisted trace SHA-256 mismatch: expected {expected_sha}, got {disk_sha}"
                        )
                else:
                    trace_sha = disk_sha
            except (OSError, ValueError) as exc:
                if disk_verify_error is None:
                    disk_verify_error = f"Failed to verify persisted trace: {exc}"

        if self._is_aborted_or_past_deadline(deadline):
            return

        # Phase 4: Build candidate receipt under lock
        failure_to_notify: CollectorReceipt | None = None
        with self._cond:
            if self._aborted or self._close_receipt is not None or time.monotonic() > deadline:
                return

            if disk_verify_error is not None:
                failure_to_notify = self._trigger_health_failure_locked(
                    flush_status="WRITE_ERROR",
                    error=disk_verify_error,
                )

            self._dropped_count = max(
                self._dropped_count, self._captured_count - self._persisted_count
            )

            if (
                self._stream_failed
                or self._path_claim_failed
                or disk_verify_error is not None
            ):
                final_status = "WRITE_ERROR"
                self._healthy = False
            elif self.overflowed:
                final_status = "OVERFLOW"
                self._healthy = False
            elif (
                mark_incomplete
                or self.log_path is None
                or not self._owns_output_paths
                or self._captured_count == 0
                or self._persisted_count != self._captured_count
                or self._dropped_count != 0
                or trace_sha is None
            ):
                final_status = "INCOMPLETE"
                self._healthy = False
            else:
                final_status = "COMPLETE"

            is_complete = final_status == "COMPLETE"
            is_healthy = (
                is_complete
                and self._healthy
                and not self.overflowed
                and self._write_error is None
            )
            is_success = (
                is_complete
                and is_healthy
                and self._captured_count > 0
                and self._persisted_count == self._captured_count
                and self._dropped_count == 0
                and trace_sha is not None
            )
            candidate_receipt = CollectorReceipt(
                schema_version=RECEIPT_SCHEMA_VERSION,
                instrumentation_version=INSTRUMENTATION_VERSION,
                clock_domain_id=self.clock_domain_id,
                enabled=self.enabled,
                captured_count=self._captured_count,
                persisted_count=self._persisted_count,
                dropped_count=self._dropped_count,
                overflowed=self.overflowed,
                healthy=is_healthy,
                complete=is_complete,
                success=is_success,
                flush_status=final_status,
                trace_sha256=trace_sha,
                write_error=self._write_error,
                log_path=str(self.log_path) if self.log_path is not None else None,
                receipt_path=str(self.receipt_path)
                if self.receipt_path is not None
                else None,
            )
            owns_paths = self._owns_output_paths
            receipt_path = self.receipt_path

        # Phase 5: Persist receipt to disk within shared deadline
        receipt_write_err: str | None = None
        if owns_paths and receipt_path is not None:
            try:
                if self._receipt_writer is not None:
                    self._receipt_writer(receipt_path, candidate_receipt)
                    if self._is_aborted_or_past_deadline(deadline):
                        aborted_after_custom = _get_aborted_receipt(receipt_path)
                        if aborted_after_custom is not None:
                            try:
                                _write_aborted_receipt_direct(
                                    receipt_path, aborted_after_custom
                                )
                            except OSError:
                                pass
                        return
                else:
                    _write_receipt_file_atomic(
                        receipt_path,
                        candidate_receipt,
                        abort_check=lambda: self._is_aborted_or_past_deadline(deadline),
                    )
            except TimeoutError:
                return
            except (OSError, RuntimeError, ValueError, TypeError) as exc:
                if self._is_aborted_or_past_deadline(deadline):
                    return
                receipt_write_err = f"Receipt write failed: {exc}"

        # Phase 5b: Write final confirmation sidecar within shared deadline BEFORE committing _close_receipt
        confirm_err: str | None = None
        confirm_timeout = False
        confirm_fd_for_write: int | None = None
        with self._cond:
            if (
                self._aborted
                or self._close_receipt is not None
                or time.monotonic() > deadline
            ):
                confirm_timeout = True
            elif (
                receipt_write_err is None
                and candidate_receipt.success
                and self._confirm_fd is not None
            ):
                confirm_fd_for_write = self._confirm_fd
                self._confirm_fd_in_use = True

        if confirm_fd_for_write is not None:
            try:
                confirm_bytes = _serialize_receipt_bytes(candidate_receipt)
                view = memoryview(confirm_bytes)
                total = 0
                while total < len(confirm_bytes):
                    if self._is_aborted_or_past_deadline(deadline):
                        raise TimeoutError(
                            "Receipt confirmation aborted after close deadline"
                        )
                    written = os.write(confirm_fd_for_write, view[total:])
                    if written <= 0:
                        raise OSError(
                            errno.EIO, "Short write to collector confirm marker"
                        )
                    total += written
            except TimeoutError:
                confirm_timeout = True
            except OSError as exc:
                if self._is_aborted_or_past_deadline(deadline):
                    confirm_timeout = True
                else:
                    confirm_err = f"Receipt confirmation write failed: {exc}"
            finally:
                detached_confirm_fd: int | None = None
                with self._cond:
                    self._confirm_fd_in_use = False
                    if self._confirm_fd is None:
                        detached_confirm_fd = confirm_fd_for_write
                if detached_confirm_fd is not None:
                    try:
                        os.close(detached_confirm_fd)
                    except OSError:
                        pass

        # Phase 6: Commit receipt under lock only if not aborted and within deadline
        committed_receipt: CollectorReceipt | None = None
        aborted_snap: CollectorReceipt | None = None
        confirm_fd: int | None = None
        confirm_trunc_fd: int | None = None
        combined_write_err = receipt_write_err or confirm_err
        with self._cond:
            if (
                confirm_timeout
                or self._aborted
                or self._close_receipt is not None
                or time.monotonic() > deadline
            ):
                aborted_snap = self._close_receipt if self._aborted else None
            else:
                confirm_fd = self._confirm_fd
                confirm_trunc_fd = self._confirm_trunc_fd
                self._confirm_fd = None
                self._confirm_trunc_fd = None
                if combined_write_err is not None:
                    self._healthy = False
                    self._stream_failed = True
                    self._write_error = self._write_error or combined_write_err
                    self._flush_status = "WRITE_ERROR"
                    candidate_receipt = self._snapshot_receipt_locked(
                        complete=False,
                        success=False,
                        flush_status="WRITE_ERROR",
                        trace_sha256=None,
                    )
                else:
                    self._flush_status = candidate_receipt.flush_status
                self._closed = True
                self._close_receipt = candidate_receipt
                committed_receipt = candidate_receipt
                self._cond.notify_all()

        if committed_receipt is not None and committed_receipt.success:
            if confirm_fd is not None:
                try:
                    os.close(confirm_fd)
                except OSError:
                    pass
            if confirm_trunc_fd is not None:
                try:
                    os.close(confirm_trunc_fd)
                except OSError:
                    pass
        else:
            _neutralize_and_truncate_confirm_fds(
                confirm_fd, confirm_trunc_fd, in_use=False
            )
            if (
                committed_receipt is not None
                and owns_paths
                and self.log_path is not None
            ):
                confirm_marker = collector_confirm_marker_path(self.log_path)
                if os.path.lexists(confirm_marker):
                    try:
                        confirm_marker.unlink()
                    except OSError:
                        pass

        if committed_receipt is None:
            if owns_paths and receipt_path is not None:
                restore = aborted_snap or _get_aborted_receipt(receipt_path)
                if restore is not None:
                    try:
                        _write_aborted_receipt_direct(receipt_path, restore)
                    except OSError:
                        pass
            return

        self._release_claimed_paths()

        if combined_write_err is not None and owns_paths and receipt_path is not None:
            try:
                _write_aborted_receipt_direct(receipt_path, committed_receipt)
            except OSError:
                pass
        if failure_to_notify is not None or not committed_receipt.healthy:
            self._notify_health_callback_only(committed_receipt)

    def close(
        self, timeout_s: float = 5.0, *, mark_incomplete: bool = False
    ) -> CollectorReceipt:
        """Stop the background writer, flush bounded queue, verify trace, and emit receipt within timeout_s."""
        if type(timeout_s) not in {int, float} or math.isnan(timeout_s) or timeout_s < 0:
            raise ValueError("timeout_s must be a non-negative number")
        if type(mark_incomplete) is not bool:
            raise ValueError("mark_incomplete must be a bool")

        deadline = time.monotonic() + float(timeout_s)

        start_worker = False
        with self._cond:
            if self._close_receipt is not None:
                return self._close_receipt
            if not self.enabled:
                self._closed = True
                self._close_receipt = self._snapshot_receipt_locked(
                    complete=False,
                    success=False,
                    flush_status="DISABLED",
                    trace_sha256=None,
                )
                return self._close_receipt
            if self._path_claim_failed:
                self._closed = True
                self._healthy = False
                self._flush_status = "WRITE_ERROR"
                self._close_receipt = self._snapshot_receipt_locked(
                    complete=False,
                    success=False,
                    flush_status="WRITE_ERROR",
                    trace_sha256=None,
                )
                return self._close_receipt

            self._stop_requested = True
            self._cond.notify_all()
            if self._close_worker is None:
                self._close_worker = threading.Thread(
                    target=self._close_worker_entry,
                    args=(deadline, mark_incomplete),
                    name="paper1-vllm-admission-closer",
                    daemon=True,
                )
                start_worker = True
            close_worker = self._close_worker

        if start_worker:
            close_worker.start()
        remaining = max(0.0, deadline - time.monotonic())
        close_worker.join(timeout=remaining)

        committed_in_worker: CollectorReceipt | None = None
        confirm_fd_to_close: int | None = None
        confirm_trunc_to_close: int | None = None
        confirm_in_use = False
        with self._cond:
            if self._close_receipt is not None and not self._aborted:
                committed_in_worker = self._close_receipt
            else:
                owns_paths = self._owns_output_paths
                log_path = self.log_path
                receipt_path = self.receipt_path
                confirm_fd_to_close = self._confirm_fd
                confirm_trunc_to_close = self._confirm_trunc_fd
                confirm_in_use = self._confirm_fd_in_use
                self._confirm_fd = None
                self._confirm_trunc_fd = None
                self._aborted = True
                self._closed = True
                self._healthy = False
                self._stream_failed = True
                self._queue.clear()
                self._in_flight_batch_count = 0
                self._dropped_count = max(
                    self._dropped_count, self._captured_count - self._persisted_count
                )
                timeout_receipt = self._trigger_health_failure_locked(
                    flush_status="TIMEOUT",
                    error=f"Collector close timed out after {float(timeout_s):.3f}s",
                )
                self._close_receipt = timeout_receipt
                self._cond.notify_all()

        if committed_in_worker is not None:
            return committed_in_worker

        _neutralize_and_truncate_confirm_fds(
            confirm_fd_to_close, confirm_trunc_to_close, in_use=confirm_in_use
        )

        pending_tmps: tuple[Path, ...] = ()
        if owns_paths and receipt_path is not None:
            pending_tmps = _register_aborted_receipt(receipt_path, timeout_receipt)

        def _timeout_write_markers() -> None:
            if owns_paths and log_path is not None:
                abort_marker = collector_abort_marker_path(log_path)
                try:
                    _write_aborted_receipt_direct(abort_marker, timeout_receipt)
                except OSError:
                    pass
            if owns_paths and receipt_path is not None:
                try:
                    _write_aborted_receipt_direct(receipt_path, timeout_receipt)
                except OSError:
                    pass
            self._finalize_stream(capture_errors=False, deadline=deadline)
            self._notify_health_callback_only(timeout_receipt)

        def _timeout_unlink_tmps() -> None:
            for tmp_path in pending_tmps:
                if os.path.lexists(tmp_path):
                    try:
                        tmp_path.unlink()
                    except OSError:
                        pass
            if owns_paths and log_path is not None:
                confirm_marker = collector_confirm_marker_path(log_path)
                if os.path.lexists(confirm_marker):
                    try:
                        confirm_marker.unlink()
                    except OSError:
                        pass

        marker_thread = threading.Thread(
            target=_timeout_write_markers,
            name="paper1-vllm-admission-timeout-markers",
            daemon=True,
        )
        unlink_thread = threading.Thread(
            target=_timeout_unlink_tmps,
            name="paper1-vllm-admission-timeout-unlink",
            daemon=True,
        )
        marker_thread.start()
        unlink_thread.start()
        join_deadline = time.monotonic() + 0.005
        marker_thread.join(timeout=max(0.0, join_deadline - time.monotonic()))
        unlink_thread.join(timeout=max(0.0, join_deadline - time.monotonic()))
        return timeout_receipt

    @staticmethod
    def read_jsonl_events(
        path: Path, *, allow_incomplete: bool = False
    ) -> tuple[AdmissionEvent, ...]:
        trace_path = Path(path)
        try:
            _assert_no_symlink_chain(trace_path)
            _assert_no_symlink_chain(collector_receipt_path(trace_path))
            _assert_no_symlink_chain(collector_abort_marker_path(trace_path))
            _assert_no_symlink_chain(collector_confirm_marker_path(trace_path))
        except OSError as exc:
            raise ValueError(f"Symlink rejected for admission trace: {exc}") from exc
        if not trace_path.is_file():
            raise ValueError(f"Admission trace file does not exist: {trace_path}")

        receipt = verify_collector_trace(trace_path)
        if not allow_incomplete and not receipt.success:
            raise ValueError(
                f"Admission trace {trace_path} is not complete/healthy "
                f"(flush_status={receipt.flush_status}, write_error={receipt.write_error!r})"
            )

        raw_bytes = _read_regular(trace_path)
        raw_text = raw_bytes.decode("utf-8", errors="strict")
        return VllmAdmissionCollector.read_jsonl_events_from_text(
            raw_text, allow_incomplete=allow_incomplete, receipt=receipt
        )

    @staticmethod
    def read_jsonl_events_from_text(
        text: str,
        *,
        allow_incomplete: bool = False,
        receipt: CollectorReceipt | None = None,
        first_event_seq: int = 0,
    ) -> tuple[AdmissionEvent, ...]:
        """Parse trace text.  With ``allow_incomplete=False`` a verified ``receipt`` is required.

        ``first_event_seq`` is the ``event_seq`` of the first line: 0 for a whole trace, the
        marked value for a run's segment of a longer trace (spec addendum 2026-11-11).
        """
        if not allow_incomplete and receipt is None:
            raise ValueError("A verified collector receipt is required for a strict trace read")
        if type(first_event_seq) is not int or first_event_seq < 0:
            raise ValueError(f"first_event_seq must be a non-negative int, got {first_event_seq!r}")
        raw_lines = text.splitlines(keepends=True)
        out: list[AdmissionEvent] = []
        expected_seq = first_event_seq

        for line_idx, raw_line in enumerate(raw_lines):
            if not raw_line.strip():
                continue
            if not raw_line.endswith("\n"):
                if allow_incomplete and line_idx == len(raw_lines) - 1:
                    break
                raise ValueError(
                    f"Partial write / unterminated JSONL line at line {line_idx + 1}"
                )
            try:
                d = json.loads(raw_line)
                if not isinstance(d, dict):
                    raise TypeError("JSONL line is not an object")
                schema_ver = d.get("schema_version", EVENT_SCHEMA_VERSION)
                instr_ver = d.get("instrumentation_version", INSTRUMENTATION_VERSION)
                if schema_ver != EVENT_SCHEMA_VERSION:
                    raise ValueError(f"Unsupported event schema_version: {schema_ver!r}")
                if instr_ver != INSTRUMENTATION_VERSION:
                    raise ValueError(
                        f"Unsupported instrumentation_version: {instr_ver!r}"
                    )
                seq_val = d.get("event_seq", expected_seq)
                if type(seq_val) is not int or seq_val != expected_seq:
                    raise ValueError(
                        f"Non-contiguous event_seq at line {line_idx + 1}: "
                        f"expected {expected_seq}, got {seq_val!r}"
                    )
                ev = AdmissionEvent(
                    request_id=d["request_id"],
                    engine_request_id=d["engine_request_id"],
                    event_kind=d["event_kind"],
                    decision_id=d["decision_id"],
                    monotonic_ns=int(d["monotonic_ns"]),
                    clock_domain_id=d["clock_domain_id"],
                    running_ids=tuple(d["running_ids"]),
                    waiting_ids=tuple(d["waiting_ids"]),
                    preempted_ids=tuple(d["preempted_ids"]),
                    terminal_reason=d["terminal_reason"],
                    external_request_id=d["external_request_id"],
                    native_queued_ns=d["native_queued_ns"],
                    native_scheduled_ns=d["native_scheduled_ns"],
                    native_output_envelope_ns=d["native_output_envelope_ns"],
                    pre_finish_status=d["pre_finish_status"],
                    log_stats_enabled=bool(d["log_stats_enabled"]),
                    event_seq=seq_val,
                    schema_version=schema_ver,
                    instrumentation_version=instr_ver,
                )
            except Exception as exc:
                if allow_incomplete and line_idx == len(raw_lines) - 1:
                    break
                raise ValueError(
                    f"Invalid admission event at line {line_idx + 1}: {exc}"
                ) from exc

            out.append(ev)
            expected_seq += 1

        if not allow_incomplete and first_event_seq + len(out) != receipt.persisted_count:
            raise ValueError(
                f"Admission trace event count mismatch: receipt persisted_count={receipt.persisted_count}, "
                f"parsed={len(out)}"
                + (f" from event_seq {first_event_seq}" if first_event_seq else "")
            )
        return tuple(out)

    def register_client_mapping(
        self, *, request_id: str, external_request_id: str
    ) -> None:
        if not self.enabled:
            return
        with self._cond:
            if len(self._external_to_request_id) >= self.max_events:
                oldest_key = next(iter(self._external_to_request_id))
                self._external_to_request_id.pop(oldest_key, None)
            self._external_to_request_id[external_request_id] = request_id

    def _resolve_request_id(self, ext_id: str | None, *, terminal: bool = False) -> str | None:
        if not ext_id:
            return None
        with self._cond:
            if terminal:
                return self._external_to_request_id.pop(ext_id, None)
            return self._external_to_request_id.get(ext_id)

    def _append(self, event: AdmissionEvent) -> None:
        if not self.enabled:
            return
        failure_receipt: CollectorReceipt | None = None
        with self._cond:
            if self._closed or self._aborted or self._stop_requested:
                return
            seq = self._captured_count
            self._captured_count += 1
            versioned = replace(
                event,
                event_seq=seq,
                schema_version=EVENT_SCHEMA_VERSION,
                instrumentation_version=INSTRUMENTATION_VERSION,
            )
            if self._stream_failed or self.overflowed:
                self._dropped_count += 1
                return
            if (
                self._writer_thread is not None
                and self._writer_thread.is_alive()
                and self.max_events >= 1024
                and len(self._queue) >= self.max_events // 2
            ):
                self._cond.notify_all()
                self._cond.wait(timeout=0.002)
                if self._closed or self._aborted or self._stop_requested:
                    self._dropped_count += 1
                    return
                if self._stream_failed or self.overflowed:
                    self._dropped_count += 1
                    return
            if len(self._queue) + self._in_flight_batch_count >= self.max_events:
                self.overflowed = True
                self._dropped_count += 1
                failure_receipt = self._trigger_health_failure_locked(
                    flush_status="OVERFLOW",
                    error=f"Admission collector queue overflow at max_events={self.max_events}",
                )
            else:
                self._queue.append(versioned)
                self._cond.notify_all()

        if failure_receipt is not None:
            self._notify_and_persist_health_failure(failure_receipt)

    def record_queued(
        self,
        *,
        request_id: str | None,
        external_request_id: str | None,
        engine_request_id: str,
        monotonic_ns: int,
        native_queued_ns: int | None,
        log_stats_enabled: bool,
        running_ids: tuple[str, ...] = (),
        waiting_ids: tuple[str, ...] = (),
    ) -> None:
        if not self.enabled:
            return
        self._append(
            AdmissionEvent(
                request_id=request_id,
                engine_request_id=engine_request_id,
                event_kind="QUEUED",
                decision_id=None,
                monotonic_ns=monotonic_ns,
                clock_domain_id=self.clock_domain_id,
                running_ids=running_ids,
                waiting_ids=waiting_ids or (engine_request_id,),
                preempted_ids=(),
                terminal_reason=None,
                external_request_id=external_request_id,
                native_queued_ns=native_queued_ns,
                log_stats_enabled=log_stats_enabled,
            )
        )

    def record_enqueued_request(
        self,
        *,
        request: Any,
        running_reqs: Sequence[Any],
        waiting_reqs: Iterable[Any],
        skipped_waiting_reqs: Iterable[Any],
        log_stats_enabled: bool,
    ) -> None:
        if not self.enabled:
            return
        now_ns = time.monotonic_ns()
        ext_id = getattr(request, "external_req_id", None)
        req_id = self._resolve_request_id(ext_id)
        native_q_ns = _extract_last_event_ns(request, "QUEUED")
        running_ids = tuple(r.request_id for r in running_reqs)
        waiting_ids = tuple(
            r.request_id for r in (*waiting_reqs, *skipped_waiting_reqs)
        )
        self.record_queued(
            request_id=req_id,
            external_request_id=ext_id,
            engine_request_id=request.request_id,
            monotonic_ns=now_ns,
            native_queued_ns=native_q_ns,
            log_stats_enabled=log_stats_enabled,
            running_ids=running_ids,
            waiting_ids=waiting_ids,
        )
        self.check_health()

    @staticmethod
    def _extract_preempted_waiting_ids(
        waiting_all: Sequence[Any],
        preempted_req_ids: Iterable[str] = (),
    ) -> tuple[str, ...]:
        waiting_id_set = {getattr(r, "request_id", "") for r in waiting_all}
        explicit = set(preempted_req_ids) & waiting_id_set
        from_status = {
            getattr(r, "request_id", "")
            for r in waiting_all
            if getattr(getattr(r, "status", None), "name", str(getattr(r, "status", "")))
            == "PREEMPTED"
        }
        return tuple(sorted((explicit | from_status) - {""}))

    def record_schedule_decision(
        self,
        *,
        scheduled_new_reqs: Sequence[Any],
        scheduled_resumed_reqs: Sequence[Any],
        running_reqs: Sequence[Any],
        waiting_reqs: Iterable[Any],
        skipped_waiting_reqs: Iterable[Any],
        preempted_req_ids: Iterable[str],
        scheduled_timestamp: float,
        log_stats_enabled: bool,
    ) -> None:
        if not self.enabled:
            return
        post_ns = time.monotonic_ns()
        native_sched_ns = (
            round(scheduled_timestamp * 1_000_000_000) if log_stats_enabled else None
        )
        with self._cond:
            self._decision_seq += 1
            decision_id = f"dec-{self._decision_seq:06d}"
        running_ids = tuple(r.request_id for r in running_reqs)
        waiting_all = (*waiting_reqs, *skipped_waiting_reqs)
        waiting_ids = tuple(r.request_id for r in waiting_all)
        preempted_tuple = self._extract_preempted_waiting_ids(
            waiting_all, preempted_req_ids
        )

        for req in (*scheduled_new_reqs, *scheduled_resumed_reqs):
            already_admitted = bool(getattr(req, "_paper1_first_admitted", False))
            kind = "READMITTED" if already_admitted else "FIRST_SCHEDULED"
            if not already_admitted:
                req._paper1_first_admitted = True
            ext_id = getattr(req, "external_req_id", None)
            req_id = self._resolve_request_id(ext_id)
            self._append(
                AdmissionEvent(
                    request_id=req_id,
                    engine_request_id=req.request_id,
                    event_kind=kind,
                    decision_id=decision_id,
                    monotonic_ns=post_ns,
                    clock_domain_id=self.clock_domain_id,
                    running_ids=running_ids,
                    waiting_ids=waiting_ids,
                    preempted_ids=preempted_tuple,
                    terminal_reason=None,
                    external_request_id=ext_id,
                    native_scheduled_ns=native_sched_ns,
                    log_stats_enabled=log_stats_enabled,
                )
            )
        self.check_health()

    def record_preempted_request(
        self,
        *,
        request: Any,
        running_reqs: Sequence[Any],
        waiting_reqs: Iterable[Any],
        skipped_waiting_reqs: Iterable[Any],
        preempted_req_ids: Iterable[str],
        preempted_timestamp: float,
        log_stats_enabled: bool,
    ) -> None:
        if not self.enabled:
            return
        ext_id = getattr(request, "external_req_id", None)
        req_id = self._resolve_request_id(ext_id)
        waiting_all = (*waiting_reqs, *skipped_waiting_reqs)
        waiting_ids_tuple = tuple(r.request_id for r in waiting_all)
        preempt_ns = round(preempted_timestamp * 1_000_000_000)
        self._append(
            AdmissionEvent(
                request_id=req_id,
                engine_request_id=request.request_id,
                event_kind="PREEMPTED",
                decision_id=None,
                monotonic_ns=preempt_ns,
                clock_domain_id=self.clock_domain_id,
                running_ids=tuple(r.request_id for r in running_reqs),
                waiting_ids=waiting_ids_tuple,
                preempted_ids=self._extract_preempted_waiting_ids(
                    waiting_all, preempted_req_ids
                ),
                terminal_reason=None,
                external_request_id=ext_id,
                log_stats_enabled=log_stats_enabled,
            )
        )
        self.check_health()

    def record_natural_completions(
        self,
        *,
        stopped_running_reqs: Iterable[Any],
        stopped_preempted_reqs: Iterable[Any],
        engine_core_outputs: Mapping[int, Any],
        running_reqs: Sequence[Any],
        waiting_reqs: Iterable[Any],
        skipped_waiting_reqs: Iterable[Any],
        log_stats_enabled: bool,
    ) -> None:
        if not self.enabled:
            return
        now_ns = time.monotonic_ns()
        running_ids = tuple(r.request_id for r in running_reqs)
        waiting_ids = tuple(
            r.request_id for r in (*waiting_reqs, *skipped_waiting_reqs)
        )
        ordered_stopped = [
            r
            for r in (
                *sorted(stopped_running_reqs, key=lambda r: getattr(r, "request_id", "")),
                *sorted(stopped_preempted_reqs, key=lambda r: getattr(r, "request_id", "")),
            )
            if r.is_finished()
        ]
        for req in ordered_stopped:
            ext_id = getattr(req, "external_req_id", None)
            req_id = self._resolve_request_id(ext_id, terminal=True)
            envelope = engine_core_outputs.get(req.client_index)
            envelope_ts = (
                getattr(envelope, "timestamp", None) if envelope is not None else None
            )
            envelope_ns = (
                round(envelope_ts * 1_000_000_000)
                if isinstance(envelope_ts, (int, float))
                else None
            )
            status_name = getattr(getattr(req, "status", None), "name", "")
            if "ERROR" in status_name:
                kind = "FAILED"
                reason = "error"
            else:
                kind = "COMPLETED"
                reason = str(req.get_finished_reason() or "stop")
            self._append(
                AdmissionEvent(
                    request_id=req_id,
                    engine_request_id=req.request_id,
                    event_kind=kind,
                    decision_id=None,
                    monotonic_ns=now_ns,
                    clock_domain_id=self.clock_domain_id,
                    running_ids=running_ids,
                    waiting_ids=waiting_ids,
                    preempted_ids=(),
                    terminal_reason=reason,
                    external_request_id=ext_id,
                    native_output_envelope_ns=envelope_ns,
                    pre_finish_status="RUNNING",
                    log_stats_enabled=log_stats_enabled,
                )
            )
        self.check_health()

    def record_external_finish(
        self,
        *,
        request: Any,
        pre_finish_status: Any,
        finished_status: Any,
        running_reqs: Sequence[Any],
        waiting_reqs: Iterable[Any],
        skipped_waiting_reqs: Iterable[Any],
        log_stats_enabled: bool,
        raise_on_unhealthy: bool = True,
    ) -> None:
        if not self.enabled:
            return
        now_ns = time.monotonic_ns()
        ext_id = getattr(request, "external_req_id", None)
        req_id = self._resolve_request_id(ext_id, terminal=True)
        status_name = getattr(finished_status, "name", str(finished_status))
        pre_name = getattr(pre_finish_status, "name", str(pre_finish_status))
        kind = "FAILED" if "ERROR" in status_name else "CANCELLED"
        reason = "error" if kind == "FAILED" else "abort"
        self._append(
            AdmissionEvent(
                request_id=req_id,
                engine_request_id=request.request_id,
                event_kind=kind,
                decision_id=None,
                monotonic_ns=now_ns,
                clock_domain_id=self.clock_domain_id,
                running_ids=tuple(r.request_id for r in running_reqs),
                waiting_ids=tuple(
                    r.request_id for r in (*waiting_reqs, *skipped_waiting_reqs)
                ),
                preempted_ids=(),
                terminal_reason=reason,
                external_request_id=ext_id,
                pre_finish_status=pre_name,
                log_stats_enabled=log_stats_enabled,
            )
        )
        if raise_on_unhealthy:
            self.check_health()


    def drain_events(self) -> tuple[AdmissionEvent, ...]:
        if not self.enabled:
            return ()
        with self._cond:
            drained = tuple(self._queue)
            self._queue.clear()
            return drained


def maybe_collector_from_env() -> VllmAdmissionCollector:
    """Return an environment-configured VllmAdmissionCollector instance for vLLM Scheduler."""
    return VllmAdmissionCollector.from_env()


def _parse_receipt_file_payload(
    source_file: Path,
    *,
    trace_path: Path,
    receipt_file: Path,
    force_aborted: bool = False,
) -> CollectorReceipt:
    return _parse_receipt_payload_bytes(
        _read_regular(source_file),
        trace_path=trace_path,
        receipt_file=receipt_file,
        force_aborted=force_aborted,
    )


def _parse_receipt_payload_bytes(
    raw_receipt: bytes,
    *,
    trace_path: Path,
    receipt_file: Path,
    force_aborted: bool = False,
) -> CollectorReceipt:
    payload = json.loads(raw_receipt.decode("utf-8"))
    if not isinstance(payload, dict):
        raise TypeError("Receipt payload must be a JSON object")
    schema_ver = payload.get("schema_version")
    instr_ver = payload.get("instrumentation_version")
    raw_status = payload.get("flush_status")
    clock_dom = payload.get("clock_domain_id")
    if (
        not isinstance(schema_ver, str)
        or not isinstance(instr_ver, str)
        or not isinstance(raw_status, str)
        or not isinstance(clock_dom, str)
    ):
        raise TypeError("Receipt string metadata fields must be strings")

    captured = payload.get("captured_count")
    persisted = payload.get("persisted_count")
    dropped = payload.get("dropped_count")
    if (
        type(captured) is not int
        or type(persisted) is not int
        or type(dropped) is not int
        or captured < 0
        or persisted < 0
        or dropped < 0
    ):
        raise TypeError("Receipt count fields must be non-negative integers")

    overflowed = payload.get("overflowed")
    enabled = payload.get("enabled")
    raw_complete = payload.get("complete")
    raw_healthy = payload.get("healthy")
    raw_success = payload.get("success")
    if (
        type(overflowed) is not bool
        or type(enabled) is not bool
        or type(raw_complete) is not bool
        or type(raw_healthy) is not bool
        or type(raw_success) is not bool
    ):
        raise TypeError("Receipt boolean flags must be booleans")

    trace_sha = payload.get("trace_sha256")
    if trace_sha is not None and not _is_sha256(trace_sha):
        raise ValueError("Invalid trace_sha256 in collector receipt")
    write_error = payload.get("write_error")
    if write_error is not None and not isinstance(write_error, str):
        raise TypeError("Receipt write_error must be a string or null")

    # An IN_PROGRESS receipt on disk means the writer process exited without finalizing close().
    if raw_status == "IN_PROGRESS":
        raw_status = "INCOMPLETE"
        if write_error is None:
            write_error = "Process exited before writing final collector receipt"

    if force_aborted:
        if raw_status in {"COMPLETE", "IN_PROGRESS"}:
            raw_status = "TIMEOUT"
        if write_error is None:
            write_error = "Collector close timed out (abort marker present)"

    version_ok = (
        schema_ver == RECEIPT_SCHEMA_VERSION
        and instr_ver == INSTRUMENTATION_VERSION
    )
    complete = (
        not force_aborted
        and version_ok
        and raw_complete
        and raw_status == "COMPLETE"
    )
    healthy = (
        not force_aborted
        and version_ok
        and raw_healthy
        and complete
        and not overflowed
        and write_error is None
    )
    success = (
        not force_aborted
        and version_ok
        and raw_success
        and complete
        and healthy
        and enabled
        and captured > 0
        and persisted == captured
        and dropped == 0
        and _is_sha256(trace_sha)
    )
    return CollectorReceipt(
        schema_version=schema_ver,
        instrumentation_version=instr_ver,
        clock_domain_id=clock_dom,
        enabled=enabled,
        captured_count=captured,
        persisted_count=persisted,
        dropped_count=dropped,
        overflowed=overflowed,
        healthy=healthy,
        complete=complete,
        success=success,
        flush_status=raw_status if version_ok else "WRITE_ERROR",
        trace_sha256=trace_sha if (not force_aborted and isinstance(trace_sha, str)) else None,
        write_error=write_error
        if version_ok
        else (write_error or "Collector receipt version mismatch"),
        log_path=str(trace_path),
        receipt_path=str(receipt_file),
    )


def load_collector_receipt(log_path: Path) -> CollectorReceipt:
    """Load the collector receipt sidecar for log_path, failing closed on missing, IN_PROGRESS, unconfirmed, or aborted receipts."""
    trace_path = Path(log_path)
    receipt_file = collector_receipt_path(trace_path)
    abort_marker_file = collector_abort_marker_path(trace_path)
    confirm_marker_file = collector_confirm_marker_path(trace_path)
    try:
        _assert_no_symlink_chain(trace_path)
        _assert_no_symlink_chain(receipt_file)
        _assert_no_symlink_chain(abort_marker_file)
        _assert_no_symlink_chain(confirm_marker_file)
    except OSError as exc:
        return CollectorReceipt(
            schema_version=RECEIPT_SCHEMA_VERSION,
            instrumentation_version=INSTRUMENTATION_VERSION,
            clock_domain_id="unknown",
            enabled=True,
            captured_count=0,
            persisted_count=0,
            dropped_count=0,
            overflowed=False,
            healthy=False,
            complete=False,
            success=False,
            flush_status="WRITE_ERROR",
            trace_sha256=None,
            write_error=f"Symlink rejected for collector trace or receipt: {exc}",
            log_path=str(trace_path),
            receipt_path=str(receipt_file),
        )
    aborted = _get_aborted_receipt(receipt_file)
    if aborted is not None:
        return aborted
    if os.path.lexists(abort_marker_file):
        try:
            return _parse_receipt_file_payload(
                abort_marker_file,
                trace_path=trace_path,
                receipt_file=receipt_file,
                force_aborted=True,
            )
        except (OSError, ValueError, TypeError, KeyError) as exc:
            return CollectorReceipt(
                schema_version=RECEIPT_SCHEMA_VERSION,
                instrumentation_version=INSTRUMENTATION_VERSION,
                clock_domain_id="unknown",
                enabled=True,
                captured_count=0,
                persisted_count=0,
                dropped_count=0,
                overflowed=False,
                healthy=False,
                complete=False,
                success=False,
                flush_status="TIMEOUT",
                trace_sha256=None,
                write_error=f"Collector close aborted (abort marker present: {exc})",
                log_path=str(trace_path),
                receipt_path=str(receipt_file),
            )
    if not receipt_file.is_file():
        return CollectorReceipt(
            schema_version=RECEIPT_SCHEMA_VERSION,
            instrumentation_version=INSTRUMENTATION_VERSION,
            clock_domain_id="unknown",
            enabled=True,
            captured_count=0,
            persisted_count=0,
            dropped_count=0,
            overflowed=False,
            healthy=False,
            complete=False,
            success=False,
            flush_status="INCOMPLETE",
            trace_sha256=None,
            write_error="Missing final collector receipt sidecar",
            log_path=str(trace_path),
            receipt_path=str(receipt_file),
        )
    try:
        parsed_receipt = _parse_receipt_file_payload(
            receipt_file,
            trace_path=trace_path,
            receipt_file=receipt_file,
            force_aborted=False,
        )
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return CollectorReceipt(
            schema_version=RECEIPT_SCHEMA_VERSION,
            instrumentation_version=INSTRUMENTATION_VERSION,
            clock_domain_id="unknown",
            enabled=True,
            captured_count=0,
            persisted_count=0,
            dropped_count=0,
            overflowed=False,
            healthy=False,
            complete=False,
            success=False,
            flush_status="WRITE_ERROR",
            trace_sha256=None,
            write_error=f"Corrupted collector receipt: {exc}",
            log_path=str(trace_path),
            receipt_path=str(receipt_file),
        )
    if (
        parsed_receipt.flush_status == "COMPLETE"
        or parsed_receipt.complete
        or parsed_receipt.success
    ):
        if os.path.lexists(abort_marker_file):
            try:
                return _parse_receipt_file_payload(
                    abort_marker_file,
                    trace_path=trace_path,
                    receipt_file=receipt_file,
                    force_aborted=True,
                )
            except (OSError, ValueError, TypeError, KeyError) as exc:
                return replace(
                    parsed_receipt,
                    healthy=False,
                    complete=False,
                    success=False,
                    flush_status="TIMEOUT",
                    trace_sha256=None,
                    write_error=f"Collector close aborted (abort marker present: {exc})",
                )
        if not confirm_marker_file.is_file():
            return replace(
                parsed_receipt,
                healthy=False,
                complete=False,
                success=False,
                flush_status="INCOMPLETE",
                trace_sha256=None,
                write_error=parsed_receipt.write_error
                or "Collector receipt is unconfirmed (missing final confirmation sidecar)",
            )
        try:
            confirmed = _parse_receipt_file_payload(
                confirm_marker_file,
                trace_path=trace_path,
                receipt_file=receipt_file,
                force_aborted=False,
            )
        except (OSError, ValueError, TypeError, KeyError) as exc:
            return replace(
                parsed_receipt,
                healthy=False,
                complete=False,
                success=False,
                flush_status="INCOMPLETE",
                trace_sha256=None,
                write_error=parsed_receipt.write_error
                or f"Collector receipt is unconfirmed (invalid final confirmation: {exc})",
            )
        confirm_matches = (
            confirmed.success is True
            and confirmed.complete is True
            and confirmed.healthy is True
            and confirmed.flush_status == "COMPLETE"
            and confirmed.schema_version == parsed_receipt.schema_version
            and confirmed.instrumentation_version
            == parsed_receipt.instrumentation_version
            and confirmed.clock_domain_id == parsed_receipt.clock_domain_id
            and confirmed.captured_count == parsed_receipt.captured_count
            and confirmed.persisted_count == parsed_receipt.persisted_count
            and confirmed.dropped_count == parsed_receipt.dropped_count
            and confirmed.trace_sha256 == parsed_receipt.trace_sha256
            and confirmed.trace_sha256 is not None
        )
        if not confirm_matches:
            return replace(
                parsed_receipt,
                healthy=False,
                complete=False,
                success=False,
                flush_status="INCOMPLETE",
                trace_sha256=None,
                write_error=parsed_receipt.write_error
                or "Collector receipt is unconfirmed (final confirmation mismatch)",
            )
    return parsed_receipt


def verify_collector_trace(log_path: Path) -> CollectorReceipt:
    """Verify both the collector receipt sidecar and the on-disk trace SHA-256 digest."""
    trace_path = Path(log_path)
    receipt = load_collector_receipt(trace_path)
    if not receipt.success:
        return receipt
    if not trace_path.is_file():
        return replace(
            receipt,
            healthy=False,
            complete=False,
            success=False,
            flush_status="INCOMPLETE",
            write_error="Admission trace file missing on disk",
        )
    try:
        raw_bytes = _read_regular(trace_path)
        actual_sha = _sha256(raw_bytes)
    except (OSError, ValueError) as exc:
        return replace(
            receipt,
            healthy=False,
            complete=False,
            success=False,
            flush_status="WRITE_ERROR",
            write_error=f"Failed to read admission trace file: {exc}",
        )
    if actual_sha != receipt.trace_sha256:
        return replace(
            receipt,
            healthy=False,
            complete=False,
            success=False,
            flush_status="WRITE_ERROR",
            write_error=(
                f"Admission trace SHA-256 mismatch: receipt={receipt.trace_sha256}, "
                f"actual={actual_sha}"
            ),
        )
    non_empty_lines = sum(1 for ln in raw_bytes.splitlines() if ln.strip())
    if not raw_bytes.endswith(b"\n") or non_empty_lines != receipt.persisted_count:
        return replace(
            receipt,
            healthy=False,
            complete=False,
            success=False,
            flush_status="WRITE_ERROR",
            write_error=(
                f"Admission trace line count mismatch: receipt persisted_count={receipt.persisted_count}, "
                f"actual_lines={non_empty_lines}"
            ),
        )
    return receipt


def _receipt_or_corrupt(receipt_bytes: bytes, trace_label: str) -> CollectorReceipt:
    """Parsed receipt payload, or a failed WRITE_ERROR receipt when it is corrupted."""
    try:
        return _parse_receipt_payload_bytes(
            receipt_bytes,
            trace_path=Path(trace_label),
            receipt_file=Path(trace_label + ".receipt.json"),
        )
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return CollectorReceipt(
            schema_version=RECEIPT_SCHEMA_VERSION,
            instrumentation_version=INSTRUMENTATION_VERSION,
            clock_domain_id="unknown",
            enabled=True,
            captured_count=0,
            persisted_count=0,
            dropped_count=0,
            overflowed=False,
            healthy=False,
            complete=False,
            success=False,
            flush_status="WRITE_ERROR",
            trace_sha256=None,
            write_error=f"Corrupted collector receipt: {exc}",
            log_path=trace_label,
            receipt_path=trace_label + ".receipt.json",
        )


def verify_collector_trace_bytes(
    trace_bytes: bytes,
    receipt_bytes: bytes,
    *,
    trace_label: str = "<bytes>",
) -> CollectorReceipt:
    """Byte-level counterpart of ``verify_collector_trace``.

    Checks the receipt payload, the trace SHA-256 and the line count against the given bytes.
    The on-disk abort and confirmation markers are not visible to a byte-level check; callers that
    hold a path (``_read_admission_events_from_disk``) still run ``verify_collector_trace`` first.
    """
    receipt = _receipt_or_corrupt(receipt_bytes, trace_label)
    if not receipt.success:
        return receipt
    actual_sha = _sha256(trace_bytes)
    if actual_sha != receipt.trace_sha256:
        return replace(
            receipt,
            healthy=False,
            complete=False,
            success=False,
            flush_status="WRITE_ERROR",
            write_error=(
                f"Admission trace SHA-256 mismatch: receipt={receipt.trace_sha256}, "
                f"actual={actual_sha}"
            ),
        )
    non_empty_lines = sum(1 for ln in trace_bytes.splitlines() if ln.strip())
    if not trace_bytes.endswith(b"\n") or non_empty_lines != receipt.persisted_count:
        return replace(
            receipt,
            healthy=False,
            complete=False,
            success=False,
            flush_status="WRITE_ERROR",
            write_error=(
                f"Admission trace line count mismatch: receipt persisted_count={receipt.persisted_count}, "
                f"actual_lines={non_empty_lines}"
            ),
        )
    return receipt


def verify_collector_trace_segment_bytes(
    segment_bytes: bytes,
    receipt_bytes: bytes,
    *,
    first_event_seq: int,
    trace_label: str = "<bytes>",
) -> CollectorReceipt:
    """Final-receipt check for a run's segment of a longer trace (spec addendum 2026-11-11).

    The segment starts at the line whose ``event_seq`` is ``first_event_seq`` and runs to the end
    of the trace.  Checks the receipt payload (success), that the segment is empty or ends with a
    newline, and that ``first_event_seq`` plus its line count equals ``persisted_count``.  The
    receipt's SHA-256 covers the whole file, so it cannot be checked here: the capture verifies the
    whole file on disk (``verify_collector_trace``) before reading the segment.
    """
    receipt = _receipt_or_corrupt(receipt_bytes, trace_label)
    if not receipt.success:
        return receipt
    non_empty_lines = sum(1 for ln in segment_bytes.splitlines() if ln.strip())
    if (segment_bytes and not segment_bytes.endswith(b"\n")) or (
        first_event_seq + non_empty_lines != receipt.persisted_count
    ):
        return replace(
            receipt,
            healthy=False,
            complete=False,
            success=False,
            flush_status="WRITE_ERROR",
            write_error=(
                f"Admission trace segment line count mismatch: receipt persisted_count="
                f"{receipt.persisted_count}, first_event_seq={first_event_seq}, "
                f"segment_lines={non_empty_lines}"
            ),
        )
    return receipt


def _extract_last_event_ns(request: Any, event_name: str) -> int | None:
    events = getattr(request, "events", None) or ()
    for ev in reversed(events):
        ev_type = getattr(getattr(ev, "type", None), "name", None)
        ts = getattr(ev, "timestamp", None)
        if ev_type == event_name and isinstance(ts, (int, float)):
            return round(ts * 1_000_000_000)
    return None


def _is_sha256(value: object) -> bool:
    return type(value) is str and _HEX64.fullmatch(value) is not None


def validate_admission_trace(
    events: Sequence[AdmissionEvent],
    request_rows: Sequence[RequestRow],
    config: AdmissionConfig,
) -> StateValidation:
    """Validate an admission trace against request rows and pinned vLLM 0.25.0 constraints."""
    errors: list[str] = []

    def add_error(code: str) -> None:
        if code not in errors:
            errors.append(code)

    source_identity_verified = True
    if config.require_bc_source_identity:
        if not (
            _is_sha256(config.upstream_tree_sha256)
            and _is_sha256(config.patched_b_tree_sha256)
            and _is_sha256(config.patched_c_tree_sha256)
        ):
            source_identity_verified = False
            add_error("MISSING_BC_SOURCE_IDENTITY")
        elif config.patched_b_tree_sha256 != config.patched_c_tree_sha256:
            source_identity_verified = False
            add_error("MISMATCHED_BC_SOURCE_IDENTITY")
        elif config.patched_b_tree_sha256 == config.upstream_tree_sha256:
            source_identity_verified = False
            add_error("PATCHED_SOURCE_EQUALS_UPSTREAM")

    if config.collector_overflowed:
        add_error("COLLECTOR_OVERFLOW")
    if not config.collector_healthy:
        add_error("COLLECTOR_UNHEALTHY")
    if not config.collector_complete:
        add_error("COLLECTOR_INCOMPLETE")

    if not events:
        add_error("EMPTY_TRACE")

    if any(type(ev.event_seq) is not int or ev.event_seq < 0 for ev in events):
        add_error("INVALID_EVENT_SEQUENCE")
    elif any(ev.event_seq != 0 for ev in events):
        prev_seq: int | None = None
        for seq_idx, seq_ev in enumerate(events):
            if seq_idx == 0:
                prev_seq = seq_ev.event_seq
            else:
                if prev_seq is None or seq_ev.event_seq != prev_seq + 1:
                    add_error("INVALID_EVENT_SEQUENCE")
                    break
                prev_seq = seq_ev.event_seq

    row_by_req_id: dict[str, RequestRow] = {}
    engine_to_req_id: dict[str, str] = {}
    response_to_req_id: dict[str, str] = {}
    for row in request_rows:
        if type(row.client_send_ns) is not int or row.client_send_ns < 0:
            add_error("INVALID_TIMESTAMP")
        if row.request_id in row_by_req_id:
            add_error("DUPLICATE_REQUEST_ROW")
        row_by_req_id[row.request_id] = row
        if row.engine_request_id:
            if row.engine_request_id in engine_to_req_id:
                add_error("AMBIGUOUS_ENGINE_ID")
            engine_to_req_id[row.engine_request_id] = row.request_id
        if row.response_id:
            if row.response_id in response_to_req_id:
                add_error("AMBIGUOUS_RESPONSE_ID")
            response_to_req_id[row.response_id] = row.request_id

    events_by_req: dict[str, list[AdmissionEvent]] = {
        row.request_id: [] for row in request_rows
    }
    decision_snapshots: dict[
        str,
        tuple[
            tuple[str, ...],
            tuple[str, ...],
            tuple[str, ...],
            int | None,
            int | None,
        ],
    ] = {}
    seen_scheduling_decision_ids: set[str] = set()

    sim_running: set[str] = set()
    sim_waiting: set[str] = set()
    sim_preempted: set[str] = set()

    if (
        type(config.float_timestamp_tolerance_ns) is not int
        or config.float_timestamp_tolerance_ns < 0
    ):
        add_error("INVALID_TIMESTAMP")
        float_tol_ns = 0
    else:
        float_tol_ns = config.float_timestamp_tolerance_ns

    engine_req_state: dict[str, str] = {}
    engine_admitted_once: set[str] = set()
    engine_first_ev: dict[str, AdmissionEvent] = {}
    engine_queued_ev: dict[str, AdmissionEvent] = {}
    engine_term_ev: dict[str, AdmissionEvent] = {}
    engine_preempt_count: dict[str, int] = {}
    engine_readmit_count: dict[str, int] = {}
    last_admitted_ns: dict[str, int] = {}
    last_admitted_post_ns: dict[str, int] = {}
    last_preempted_ns: dict[str, int] = {}
    req_last_int_ts: dict[str, int] = {}
    req_last_float_ts: dict[str, int] = {}

    prev_int_monotonic_ns: int = -1
    prev_float_native_ns: int = -1
    prev_decision_sched_ns: int = -1
    prev_decision_post_ns: int = -1

    trace_eid_to_ext_id: dict[str, str] = {}
    trace_ext_id_to_eid: dict[str, str] = {}
    trace_eid_to_req_id: dict[str, str] = {}
    trace_req_id_to_eid: dict[str, str] = {}

    init_run = config.initial_running_ids
    init_wait = config.initial_waiting_ids
    init_preempt = config.initial_preempted_ids
    if init_run or init_wait or init_preempt:
        if (
            not isinstance(init_run, tuple)
            or not isinstance(init_wait, tuple)
            or not isinstance(init_preempt, tuple)
            or any(not isinstance(x, str) or not x for x in (*init_run, *init_wait, *init_preempt))
            or len(set(init_run)) != len(init_run)
            or len(set(init_wait)) != len(init_wait)
            or len(set(init_preempt)) != len(init_preempt)
            or not set(init_run).isdisjoint(init_wait)
            or len(init_run) > config.max_num_seqs
            or not set(init_preempt).issubset(set(init_wait))
        ):
            add_error("INCONSISTENT_INITIAL_STATE")
            add_error("INCONSISTENT_POST_DECISION_STATE")
        else:
            for rid in init_run:
                sim_running.add(rid)
                engine_req_state[rid] = "RUNNING"
                engine_admitted_once.add(rid)
            for wid in init_wait:
                sim_waiting.add(wid)
                if wid in init_preempt:
                    sim_preempted.add(wid)
                    engine_req_state[wid] = "PREEMPTED"
                    engine_admitted_once.add(wid)
                else:
                    engine_req_state[wid] = "QUEUED"

    idx = 0
    total_events = len(events)

    while idx < total_events:
        ev = events[idx]
        if ev.event_kind not in _VALID_EVENT_KINDS:
            add_error("UNKNOWN_EVENT_KIND")
            idx += 1
            continue

        if idx == 0:
            first_run_set = set(ev.running_ids) if isinstance(ev.running_ids, tuple) else set()
            first_wait_set = set(ev.waiting_ids) if isinstance(ev.waiting_ids, tuple) else set()
            if ev.event_kind == "QUEUED":
                expected_first_wait = set(sim_waiting) | ({ev.engine_request_id} if ev.engine_request_id else set())
                if (first_run_set - sim_running) or (first_wait_set - expected_first_wait):
                    add_error("UNEXPLAINED_INITIAL_STATE")
            elif not (init_run or init_wait):
                add_error("UNEXPLAINED_INITIAL_STATE")

        is_joint_decision = (
            type(ev.decision_id) is str
            and bool(ev.decision_id.strip())
            and ev.event_kind in _SCHEDULING_EVENT_KINDS
        )
        is_terminal_batch = (
            not is_joint_decision
            and ev.event_kind in _TERMINAL_EVENT_KINDS
        )
        batch: list[AdmissionEvent] = [ev]
        if is_joint_decision:
            lookahead = idx + 1
            while lookahead < total_events:
                next_ev = events[lookahead]
                if (
                    next_ev.decision_id == ev.decision_id
                    and next_ev.event_kind in _SCHEDULING_EVENT_KINDS
                ):
                    batch.append(next_ev)
                    lookahead += 1
                else:
                    break
        elif is_terminal_batch:
            seen_term_eids: set[str] = {ev.engine_request_id or ""}
            ev_pre_state = engine_req_state.get(ev.engine_request_id or "", "UNENQUEUED")
            can_batch_terminals = (
                bool(ev.engine_request_id)
                and ev_pre_state in {"QUEUED", "PREEMPTED", "RUNNING"}
                and isinstance(ev.running_ids, tuple)
                and isinstance(ev.waiting_ids, tuple)
                and isinstance(ev.preempted_ids, tuple)
                and ev.engine_request_id not in ev.running_ids
                and ev.engine_request_id not in ev.waiting_ids
            )
            if can_batch_terminals:
                lookahead = idx + 1
                while lookahead < total_events:
                    next_ev = events[lookahead]
                    next_eid = next_ev.engine_request_id or ""
                    next_pre_state = engine_req_state.get(next_eid, "UNENQUEUED")
                    if (
                        next_ev.event_kind in _TERMINAL_EVENT_KINDS
                        and bool(next_eid)
                        and next_eid not in seen_term_eids
                        and next_pre_state in {"QUEUED", "PREEMPTED", "RUNNING"}
                        and next_ev.running_ids == ev.running_ids
                        and next_ev.waiting_ids == ev.waiting_ids
                        and next_ev.preempted_ids == ev.preempted_ids
                        and next_eid not in next_ev.running_ids
                        and next_eid not in next_ev.waiting_ids
                    ):
                        batch.append(next_ev)
                        seen_term_eids.add(next_eid)
                        lookahead += 1
                    else:
                        break

        prev_batch_int_ns = prev_int_monotonic_ns
        prev_batch_float_ns = prev_float_native_ns
        batch_int_max_ns = prev_int_monotonic_ns
        batch_float_max_ns = prev_float_native_ns
        prev_batch_envelope_ns: int = -1

        for b_ev in batch:
            if b_ev.event_kind not in _VALID_EVENT_KINDS:
                add_error("UNKNOWN_EVENT_KIND")
            if b_ev.clock_domain_id != config.clock_domain_id:
                add_error("CLOCK_DOMAIN_MISMATCH")
            if config.require_log_stats and not b_ev.log_stats_enabled:
                add_error("MISSING_LOG_STATS")

            if b_ev.decision_id is not None and (
                type(b_ev.decision_id) is not str or not b_ev.decision_id.strip()
            ):
                add_error("MISSING_DECISION_ID")
                add_error("INCONSISTENT_POST_DECISION_STATE")

            mono_valid = type(b_ev.monotonic_ns) is int and b_ev.monotonic_ns >= 0
            if not mono_valid:
                add_error("INVALID_TIMESTAMP")

            q_ts_valid = b_ev.native_queued_ns is not None and (
                type(b_ev.native_queued_ns) is int and b_ev.native_queued_ns >= 0
            )
            if b_ev.native_queued_ns is not None and not q_ts_valid:
                add_error("INVALID_TIMESTAMP")

            s_ts_valid = b_ev.native_scheduled_ns is not None and (
                type(b_ev.native_scheduled_ns) is int and b_ev.native_scheduled_ns >= 0
            )
            if b_ev.native_scheduled_ns is not None and not s_ts_valid:
                add_error("INVALID_TIMESTAMP")

            o_ts_valid = b_ev.native_output_envelope_ns is not None and (
                type(b_ev.native_output_envelope_ns) is int
                and b_ev.native_output_envelope_ns >= 0
            )
            if b_ev.native_output_envelope_ns is not None and not o_ts_valid:
                add_error("INVALID_TIMESTAMP")

            mono_is_float_sourced = b_ev.event_kind == "PREEMPTED"
            ev_int_ts: int | None = (
                b_ev.monotonic_ns
                if (mono_valid and not mono_is_float_sourced)
                else None
            )
            ev_float_timestamps: list[int] = []
            if mono_valid and mono_is_float_sourced:
                ev_float_timestamps.append(b_ev.monotonic_ns)
            if q_ts_valid:
                ev_float_timestamps.append(b_ev.native_queued_ns)  # type: ignore[arg-type]
            if s_ts_valid:
                ev_float_timestamps.append(b_ev.native_scheduled_ns)  # type: ignore[arg-type]
            if o_ts_valid:
                ev_float_timestamps.append(b_ev.native_output_envelope_ns)  # type: ignore[arg-type]

            if mono_valid:
                if q_ts_valid and b_ev.native_queued_ns > b_ev.monotonic_ns + float_tol_ns:  # type: ignore[operator]
                    add_error("INVALID_TIMESTAMP_ORDER")
                    add_error("INCONSISTENT_POST_DECISION_STATE")
                if s_ts_valid and b_ev.native_scheduled_ns > b_ev.monotonic_ns + float_tol_ns:  # type: ignore[operator]
                    add_error("INVALID_TIMESTAMP_ORDER")
                    add_error("INCONSISTENT_POST_DECISION_STATE")
                if o_ts_valid and b_ev.native_output_envelope_ns > b_ev.monotonic_ns + float_tol_ns:  # type: ignore[operator]
                    add_error("INVALID_TIMESTAMP_ORDER")
                    add_error("INCONSISTENT_POST_DECISION_STATE")

            if ev_int_ts is not None:
                if (
                    prev_int_monotonic_ns >= 0
                    and ev_int_ts < prev_int_monotonic_ns
                ):
                    add_error("INVALID_TIMESTAMP_ORDER")
                    add_error("INCONSISTENT_POST_DECISION_STATE")
                if (
                    prev_batch_float_ns >= 0
                    and ev_int_ts + float_tol_ns < prev_batch_float_ns
                ):
                    add_error("INVALID_TIMESTAMP_ORDER")
                    add_error("INCONSISTENT_POST_DECISION_STATE")
                prev_int_monotonic_ns = max(prev_int_monotonic_ns, ev_int_ts)
                batch_int_max_ns = max(batch_int_max_ns, ev_int_ts)

            for fts in ev_float_timestamps:
                if prev_batch_float_ns >= 0 and fts < prev_batch_float_ns:
                    add_error("INVALID_TIMESTAMP_ORDER")
                    add_error("INCONSISTENT_POST_DECISION_STATE")
                    break
                if (
                    prev_batch_int_ns >= 0
                    and fts + float_tol_ns < prev_batch_int_ns
                ):
                    add_error("INVALID_TIMESTAMP_ORDER")
                    add_error("INCONSISTENT_POST_DECISION_STATE")
                    break

            if ev_float_timestamps:
                batch_float_max_ns = max(batch_float_max_ns, *ev_float_timestamps)

            if is_terminal_batch and o_ts_valid:
                if (
                    prev_batch_envelope_ns >= 0
                    and b_ev.native_output_envelope_ns < prev_batch_envelope_ns  # type: ignore[operator]
                ):
                    add_error("INVALID_TIMESTAMP_ORDER")
                    add_error("INCONSISTENT_POST_DECISION_STATE")
                prev_batch_envelope_ns = max(
                    prev_batch_envelope_ns,
                    b_ev.native_output_envelope_ns,  # type: ignore[arg-type]
                )

            if (
                not isinstance(b_ev.running_ids, tuple)
                or not isinstance(b_ev.waiting_ids, tuple)
                or not isinstance(b_ev.preempted_ids, tuple)
                or len(set(b_ev.running_ids)) != len(b_ev.running_ids)
                or len(set(b_ev.waiting_ids)) != len(b_ev.waiting_ids)
                or len(set(b_ev.preempted_ids)) != len(b_ev.preempted_ids)
                or not set(b_ev.running_ids).isdisjoint(b_ev.waiting_ids)
                or len(b_ev.running_ids) > config.max_num_seqs
                or not set(b_ev.preempted_ids).issubset(set(b_ev.waiting_ids))
                or not set(b_ev.preempted_ids).isdisjoint(set(b_ev.running_ids))
            ):
                add_error("INCONSISTENT_POST_DECISION_STATE")

            eid = b_ev.engine_request_id or ""
            if not eid:
                add_error("IDENTITY_MISMATCH")
            else:
                if b_ev.external_request_id is not None:
                    prev_ext = trace_eid_to_ext_id.get(eid)
                    if prev_ext is not None and prev_ext != b_ev.external_request_id:
                        add_error("IDENTITY_MISMATCH")
                    else:
                        trace_eid_to_ext_id[eid] = b_ev.external_request_id
                    prev_eid_for_ext = trace_ext_id_to_eid.get(b_ev.external_request_id)
                    if prev_eid_for_ext is not None and prev_eid_for_ext != eid:
                        add_error("AMBIGUOUS_RESPONSE_ID")
                        add_error("IDENTITY_MISMATCH")
                    else:
                        trace_ext_id_to_eid[b_ev.external_request_id] = eid
                if b_ev.request_id is not None:
                    prev_req = trace_eid_to_req_id.get(eid)
                    if prev_req is not None and prev_req != b_ev.request_id:
                        add_error("IDENTITY_MISMATCH")
                    else:
                        trace_eid_to_req_id[eid] = b_ev.request_id
                    prev_eid_for_req = trace_req_id_to_eid.get(b_ev.request_id)
                    if prev_eid_for_req is not None and prev_eid_for_req != eid:
                        add_error("AMBIGUOUS_ENGINE_ID")
                        add_error("IDENTITY_MISMATCH")
                    else:
                        trace_req_id_to_eid[b_ev.request_id] = eid

            c_req_id = b_ev.request_id
            if c_req_id is None:
                c_req_id = engine_to_req_id.get(eid) or (
                    response_to_req_id.get(b_ev.external_request_id)
                    if b_ev.external_request_id
                    else None
                )

            is_client = (
                b_ev.request_id is not None
                or eid in engine_to_req_id
                or (
                    b_ev.external_request_id is not None
                    and b_ev.external_request_id in response_to_req_id
                )
            )

            if is_client:
                if c_req_id is None or c_req_id not in row_by_req_id:
                    add_error("IDENTITY_MISMATCH")
                else:
                    expected_row = row_by_req_id[c_req_id]
                    if (
                        not b_ev.engine_request_id
                        or expected_row.engine_request_id != b_ev.engine_request_id
                    ):
                        add_error("IDENTITY_MISMATCH")
                    if (
                        b_ev.request_id is not None
                        and b_ev.request_id != expected_row.request_id
                    ):
                        add_error("IDENTITY_MISMATCH")
                    if (
                        expected_row.response_id is not None
                        and b_ev.external_request_id != expected_row.response_id
                    ):
                        add_error("IDENTITY_MISMATCH")
                    row_clock_dom = getattr(
                        expected_row, "client_clock_domain_id", None
                    )
                    same_client_engine_clock_domain = (
                        type(row_clock_dom) is str
                        and bool(row_clock_dom.strip())
                        and row_clock_dom == config.clock_domain_id
                        and b_ev.clock_domain_id == config.clock_domain_id
                    )
                    if (
                        same_client_engine_clock_domain
                        and type(expected_row.client_send_ns) is int
                        and expected_row.client_send_ns > 0
                    ):
                        if (
                            ev_int_ts is not None
                            and ev_int_ts < expected_row.client_send_ns
                        ):
                            add_error("INVALID_TIMESTAMP_ORDER")
                            add_error("INCONSISTENT_POST_DECISION_STATE")
                        for fts in ev_float_timestamps:
                            if fts + float_tol_ns < expected_row.client_send_ns:
                                add_error("INVALID_TIMESTAMP_ORDER")
                                add_error("INCONSISTENT_POST_DECISION_STATE")
                                break
                    events_by_req[c_req_id].append(b_ev)

            curr_st = engine_req_state.get(eid, "UNENQUEUED")
            kind = b_ev.event_kind

            if eid:
                prev_req_int = req_last_int_ts.get(eid, -1)
                prev_req_flt = req_last_float_ts.get(eid, -1)
                if ev_int_ts is not None:
                    if prev_req_int >= 0 and ev_int_ts < prev_req_int:
                        add_error("INVALID_TIMESTAMP_ORDER")
                        add_error("INCONSISTENT_POST_DECISION_STATE")
                    if (
                        prev_req_flt >= 0
                        and ev_int_ts + float_tol_ns < prev_req_flt
                    ):
                        add_error("INVALID_TIMESTAMP_ORDER")
                        add_error("INCONSISTENT_POST_DECISION_STATE")
                for fts in ev_float_timestamps:
                    if prev_req_flt >= 0 and fts < prev_req_flt:
                        add_error("INVALID_TIMESTAMP_ORDER")
                        add_error("INCONSISTENT_POST_DECISION_STATE")
                        break
                    if (
                        prev_req_int >= 0
                        and fts + float_tol_ns < prev_req_int
                    ):
                        add_error("INVALID_TIMESTAMP_ORDER")
                        add_error("INCONSISTENT_POST_DECISION_STATE")
                        break

            if kind == "QUEUED":
                if config.require_log_stats and (
                    not b_ev.log_stats_enabled
                    or type(b_ev.native_queued_ns) is not int
                    or b_ev.native_queued_ns < 0
                ):
                    add_error("MISSING_NATIVE_TIMESTAMP")
                if curr_st in _TERMINAL_EVENT_KINDS:
                    add_error("TRANSITION_AFTER_TERMINAL")
                elif curr_st != "UNENQUEUED":
                    add_error("INVALID_QUEUED_COUNT")
                else:
                    engine_req_state[eid] = "QUEUED"
                    engine_queued_ev[eid] = b_ev
                    sim_waiting.add(eid)

            elif kind == "FIRST_SCHEDULED":
                if config.require_log_stats and (
                    not b_ev.log_stats_enabled
                    or type(b_ev.native_scheduled_ns) is not int
                    or b_ev.native_scheduled_ns < 0
                ):
                    add_error("MISSING_NATIVE_TIMESTAMP")
                if curr_st in _TERMINAL_EVENT_KINDS:
                    add_error("TRANSITION_AFTER_TERMINAL")
                    add_error("DUPLICATE_FIRST_ADMISSION")
                elif eid in engine_admitted_once:
                    add_error("DUPLICATE_FIRST_ADMISSION")
                elif curr_st != "QUEUED":
                    add_error("ILLEGAL_STATE_TRANSITION")
                else:
                    q_ev_prev = engine_queued_ev.get(eid)
                    if (
                        q_ev_prev is not None
                        and type(q_ev_prev.native_queued_ns) is int
                        and type(b_ev.native_scheduled_ns) is int
                        and b_ev.native_scheduled_ns < q_ev_prev.native_queued_ns
                    ):
                        add_error("NEGATIVE_QUEUE_DURATION")
                        add_error("INVALID_TIMESTAMP_ORDER")
                        add_error("INCONSISTENT_POST_DECISION_STATE")
                    engine_req_state[eid] = "RUNNING"
                    engine_admitted_once.add(eid)
                    engine_first_ev[eid] = b_ev
                    if type(b_ev.native_scheduled_ns) is int:
                        last_admitted_ns[eid] = b_ev.native_scheduled_ns
                    if mono_valid:
                        last_admitted_post_ns[eid] = b_ev.monotonic_ns
                    sim_waiting.discard(eid)
                    sim_preempted.discard(eid)
                    sim_running.add(eid)

            elif kind == "READMITTED":
                if config.require_log_stats and (
                    not b_ev.log_stats_enabled
                    or type(b_ev.native_scheduled_ns) is not int
                    or b_ev.native_scheduled_ns < 0
                ):
                    add_error("MISSING_NATIVE_TIMESTAMP")
                if curr_st in _TERMINAL_EVENT_KINDS:
                    add_error("TRANSITION_AFTER_TERMINAL")
                elif curr_st != "PREEMPTED":
                    add_error("READMISSION_WITHOUT_PREEMPTION")
                    add_error("PREMATURE_READMISSION")
                    add_error("ILLEGAL_STATE_TRANSITION")
                else:
                    if type(b_ev.native_scheduled_ns) is int:
                        prev_p_ns = last_preempted_ns.get(eid)
                        if prev_p_ns is not None and b_ev.native_scheduled_ns < prev_p_ns:
                            add_error("INVALID_TIMESTAMP_ORDER")
                            add_error("INCONSISTENT_POST_DECISION_STATE")
                        prev_a_ns = last_admitted_ns.get(eid)
                        if prev_a_ns is not None and b_ev.native_scheduled_ns < prev_a_ns:
                            add_error("INVALID_TIMESTAMP_ORDER")
                            add_error("INCONSISTENT_POST_DECISION_STATE")
                        prev_ap_ns = last_admitted_post_ns.get(eid)
                        if (
                            prev_ap_ns is not None
                            and b_ev.native_scheduled_ns + float_tol_ns < prev_ap_ns
                        ):
                            add_error("INVALID_TIMESTAMP_ORDER")
                            add_error("INCONSISTENT_POST_DECISION_STATE")
                        last_admitted_ns[eid] = b_ev.native_scheduled_ns
                    if mono_valid:
                        prev_p_ns = last_preempted_ns.get(eid)
                        if (
                            prev_p_ns is not None
                            and b_ev.monotonic_ns + float_tol_ns < prev_p_ns
                        ):
                            add_error("INVALID_TIMESTAMP_ORDER")
                            add_error("INCONSISTENT_POST_DECISION_STATE")
                        prev_ap_ns = last_admitted_post_ns.get(eid)
                        if prev_ap_ns is not None and b_ev.monotonic_ns < prev_ap_ns:
                            add_error("INVALID_TIMESTAMP_ORDER")
                            add_error("INCONSISTENT_POST_DECISION_STATE")
                        last_admitted_post_ns[eid] = b_ev.monotonic_ns
                    engine_req_state[eid] = "RUNNING"
                    engine_readmit_count[eid] = engine_readmit_count.get(eid, 0) + 1
                    sim_waiting.discard(eid)
                    sim_preempted.discard(eid)
                    sim_running.add(eid)

            elif kind == "PREEMPTED":
                if curr_st in _TERMINAL_EVENT_KINDS:
                    add_error("TRANSITION_AFTER_TERMINAL")
                elif curr_st != "RUNNING":
                    add_error("PREEMPTION_WITHOUT_RUNNING")
                    add_error("INVALID_PREEMPTION")
                    add_error("ILLEGAL_STATE_TRANSITION")
                else:
                    if type(b_ev.monotonic_ns) is int:
                        prev_a_ns = last_admitted_ns.get(eid)
                        if prev_a_ns is not None and b_ev.monotonic_ns < prev_a_ns:
                            add_error("INVALID_TIMESTAMP_ORDER")
                            add_error("INCONSISTENT_POST_DECISION_STATE")
                        prev_ap_ns = last_admitted_post_ns.get(eid)
                        if (
                            prev_ap_ns is not None
                            and b_ev.monotonic_ns + float_tol_ns < prev_ap_ns
                        ):
                            add_error("INVALID_TIMESTAMP_ORDER")
                            add_error("INCONSISTENT_POST_DECISION_STATE")
                        last_preempted_ns[eid] = b_ev.monotonic_ns
                    engine_req_state[eid] = "PREEMPTED"
                    engine_preempt_count[eid] = engine_preempt_count.get(eid, 0) + 1
                    sim_running.discard(eid)
                    sim_waiting.add(eid)
                    sim_preempted.add(eid)

            elif kind == "COMPLETED":
                if config.require_log_stats and (
                    not b_ev.log_stats_enabled
                    or type(b_ev.native_output_envelope_ns) is not int
                    or b_ev.native_output_envelope_ns < 0
                ):
                    add_error("MISSING_NATIVE_OUTPUT_ENVELOPE_TIMESTAMP")
                if curr_st in _TERMINAL_EVENT_KINDS:
                    add_error("DUPLICATE_TERMINAL_EVENT")
                    add_error("TRANSITION_AFTER_TERMINAL")
                elif eid not in engine_admitted_once:
                    add_error("COMPLETED_WITHOUT_ADMISSION")
                elif curr_st != "RUNNING":
                    add_error("ILLEGAL_STATE_TRANSITION")
                else:
                    if type(b_ev.native_output_envelope_ns) is int:
                        prev_a_ns = last_admitted_ns.get(eid)
                        if prev_a_ns is not None and b_ev.native_output_envelope_ns < prev_a_ns:
                            add_error("NEGATIVE_SERVICE_DURATION")
                            add_error("INVALID_TIMESTAMP_ORDER")
                            add_error("INCONSISTENT_POST_DECISION_STATE")
                        prev_ap_ns = last_admitted_post_ns.get(eid)
                        if (
                            prev_ap_ns is not None
                            and b_ev.native_output_envelope_ns + float_tol_ns < prev_ap_ns
                        ):
                            add_error("INVALID_TIMESTAMP_ORDER")
                            add_error("INCONSISTENT_POST_DECISION_STATE")
                        prev_p_ns = last_preempted_ns.get(eid)
                        if prev_p_ns is not None and b_ev.native_output_envelope_ns < prev_p_ns:
                            add_error("INVALID_TIMESTAMP_ORDER")
                            add_error("INCONSISTENT_POST_DECISION_STATE")
                    engine_req_state[eid] = "COMPLETED"
                    engine_term_ev[eid] = b_ev
                    sim_running.discard(eid)
                    sim_waiting.discard(eid)
                    sim_preempted.discard(eid)

            elif kind == "CANCELLED":
                if curr_st in _TERMINAL_EVENT_KINDS:
                    add_error("DUPLICATE_TERMINAL_EVENT")
                    add_error("TRANSITION_AFTER_TERMINAL")
                elif curr_st not in {"QUEUED", "PREEMPTED", "RUNNING"}:
                    add_error("ILLEGAL_STATE_TRANSITION")
                else:
                    if (
                        (
                            curr_st == "QUEUED"
                            and b_ev.pre_finish_status is not None
                            and b_ev.pre_finish_status not in _WAITING_STATUSES
                        )
                        or (
                            curr_st == "PREEMPTED"
                            and b_ev.pre_finish_status is not None
                            and b_ev.pre_finish_status
                            not in (_WAITING_STATUSES | {"PREEMPTED"})
                        )
                        or (
                            curr_st == "RUNNING"
                            and b_ev.pre_finish_status is not None
                            and b_ev.pre_finish_status != "RUNNING"
                        )
                    ):
                        add_error("INCONSISTENT_CANCELLATION_STATE")
                    engine_req_state[eid] = "CANCELLED"
                    engine_term_ev[eid] = b_ev
                    sim_running.discard(eid)
                    sim_waiting.discard(eid)
                    sim_preempted.discard(eid)

            elif kind == "FAILED":
                if curr_st in _TERMINAL_EVENT_KINDS:
                    add_error("DUPLICATE_TERMINAL_EVENT")
                    add_error("TRANSITION_AFTER_TERMINAL")
                elif curr_st not in {"QUEUED", "PREEMPTED", "RUNNING"}:
                    add_error("ILLEGAL_STATE_TRANSITION")
                else:
                    engine_req_state[eid] = "FAILED"
                    engine_term_ev[eid] = b_ev
                    sim_running.discard(eid)
                    sim_waiting.discard(eid)
                    sim_preempted.discard(eid)

            if eid:
                if ev_int_ts is not None:
                    req_last_int_ts[eid] = max(
                        req_last_int_ts.get(eid, -1), ev_int_ts
                    )
                if ev_float_timestamps:
                    req_last_float_ts[eid] = max(
                        req_last_float_ts.get(eid, -1), *ev_float_timestamps
                    )

        rep_ev = batch[0]
        if is_joint_decision:
            if len({x.engine_request_id for x in batch}) != len(batch):
                add_error("INCONSISTENT_POST_DECISION_STATE")
            admit_evs = [
                x for x in batch if x.event_kind in {"FIRST_SCHEDULED", "READMITTED"}
            ]
            ref_sched_ns = (
                admit_evs[0].native_scheduled_ns
                if admit_evs
                else rep_ev.native_scheduled_ns
            )
            if not rep_ev.decision_id:
                add_error("MISSING_DECISION_ID")
            else:
                if rep_ev.decision_id in seen_scheduling_decision_ids:
                    add_error("DUPLICATE_DECISION_ID")
                    add_error("INCONSISTENT_POST_DECISION_STATE")
                seen_scheduling_decision_ids.add(rep_ev.decision_id)
                snap = (
                    rep_ev.running_ids,
                    rep_ev.waiting_ids,
                    rep_ev.preempted_ids,
                    rep_ev.monotonic_ns,
                    ref_sched_ns,
                )
                prev_snap = decision_snapshots.get(rep_ev.decision_id)
                if prev_snap is None:
                    decision_snapshots[rep_ev.decision_id] = snap
                else:
                    if prev_snap[3] != snap[3] or prev_snap[4] != snap[4]:
                        add_error("INCONSISTENT_DECISION_TIMESTAMP")
                    if prev_snap != snap:
                        add_error("INCONSISTENT_POST_DECISION_STATE")

            if type(ref_sched_ns) is int and ref_sched_ns >= 0:
                if (
                    prev_decision_sched_ns >= 0
                    and ref_sched_ns < prev_decision_sched_ns
                ):
                    add_error("INVALID_TIMESTAMP_ORDER")
                    add_error("INCONSISTENT_POST_DECISION_STATE")
                prev_decision_sched_ns = max(prev_decision_sched_ns, ref_sched_ns)

            if type(rep_ev.monotonic_ns) is int and rep_ev.monotonic_ns >= 0:
                if (
                    prev_decision_post_ns >= 0
                    and rep_ev.monotonic_ns < prev_decision_post_ns
                ):
                    add_error("INVALID_TIMESTAMP_ORDER")
                    add_error("INCONSISTENT_POST_DECISION_STATE")
                prev_decision_post_ns = max(
                    prev_decision_post_ns, rep_ev.monotonic_ns
                )

            for b_ev in batch:
                if (
                    b_ev.running_ids != rep_ev.running_ids
                    or b_ev.waiting_ids != rep_ev.waiting_ids
                    or b_ev.preempted_ids != rep_ev.preempted_ids
                ):
                    add_error("INCONSISTENT_POST_DECISION_STATE")

                if (
                    b_ev.monotonic_ns != rep_ev.monotonic_ns
                    or b_ev.native_queued_ns != rep_ev.native_queued_ns
                    or b_ev.native_output_envelope_ns
                    != rep_ev.native_output_envelope_ns
                ):
                    add_error("INCONSISTENT_DECISION_TIMESTAMP")
                    add_error("INCONSISTENT_POST_DECISION_STATE")

                if b_ev.event_kind in {"FIRST_SCHEDULED", "READMITTED"}:
                    if b_ev.native_scheduled_ns != ref_sched_ns:
                        add_error("INCONSISTENT_DECISION_TIMESTAMP")
                        add_error("INCONSISTENT_POST_DECISION_STATE")
                    if b_ev.engine_request_id not in b_ev.running_ids:
                        add_error("INCONSISTENT_POST_DECISION_STATE")
                    if b_ev.engine_request_id in b_ev.waiting_ids:
                        add_error("INCONSISTENT_POST_DECISION_STATE")
                    if b_ev.engine_request_id in b_ev.preempted_ids:
                        add_error("INCONSISTENT_POST_DECISION_STATE")
                elif b_ev.event_kind == "PREEMPTED":
                    if (
                        not admit_evs
                        and b_ev.native_scheduled_ns != ref_sched_ns
                    ) or (
                        admit_evs
                        and b_ev.native_scheduled_ns is not None
                        and b_ev.native_scheduled_ns != ref_sched_ns
                    ):
                        add_error("INCONSISTENT_DECISION_TIMESTAMP")
                        add_error("INCONSISTENT_POST_DECISION_STATE")
                    if b_ev.engine_request_id in b_ev.running_ids:
                        add_error("INCONSISTENT_POST_DECISION_STATE")
                    if b_ev.engine_request_id not in b_ev.waiting_ids:
                        add_error("INCONSISTENT_POST_DECISION_STATE")
                    if b_ev.engine_request_id not in b_ev.preempted_ids:
                        add_error("INCONSISTENT_POST_DECISION_STATE")

                snap_running = set(b_ev.running_ids)
                snap_waiting = set(b_ev.waiting_ids)
                snap_preempted = set(b_ev.preempted_ids)

                ghost_running = snap_running - sim_running
                if ghost_running:
                    add_error("GHOST_RUNNING_ID")
                    add_error("INCONSISTENT_POST_DECISION_STATE")

                ghost_waiting = snap_waiting - sim_waiting
                if ghost_waiting:
                    add_error("GHOST_WAITING_ID")
                    add_error("INCONSISTENT_POST_DECISION_STATE")

                ghost_preempted = snap_preempted - sim_preempted
                if ghost_preempted:
                    add_error("GHOST_PREEMPTED_ID")
                    add_error("INCONSISTENT_POST_DECISION_STATE")

                disappeared_running = sim_running - snap_running
                if disappeared_running:
                    add_error("SILENT_REQUEST_DISAPPEARANCE")
                    add_error("SILENT_ID_DISAPPEARANCE")
                    add_error("INCONSISTENT_POST_DECISION_STATE")

                disappeared_waiting = sim_waiting - snap_waiting
                if disappeared_waiting:
                    add_error("SILENT_REQUEST_DISAPPEARANCE")
                    add_error("SILENT_ID_DISAPPEARANCE")
                    add_error("INCONSISTENT_POST_DECISION_STATE")

                disappeared_preempted = sim_preempted - snap_preempted
                if disappeared_preempted:
                    add_error("SILENT_PREEMPTION_DISAPPEARANCE")
                    add_error("INCONSISTENT_POST_DECISION_STATE")

                for tid in (snap_running | snap_waiting | snap_preempted):
                    if engine_req_state.get(tid) in _TERMINAL_EVENT_KINDS:
                        add_error("LINGERING_TERMINATED_ID")
                        add_error("LINGERING_REQUEST_ID")
                        add_error("INCONSISTENT_POST_DECISION_STATE")
        else:
            if rep_ev.event_kind in {"FIRST_SCHEDULED", "READMITTED"} and not rep_ev.decision_id:
                add_error("MISSING_DECISION_ID")

            snap_running = set(rep_ev.running_ids)
            snap_waiting = set(rep_ev.waiting_ids)
            snap_preempted = set(rep_ev.preempted_ids)

            if rep_ev.event_kind == "PREEMPTED":
                if rep_ev.engine_request_id in snap_running:
                    add_error("INCONSISTENT_POST_DECISION_STATE")
                if rep_ev.engine_request_id not in snap_waiting:
                    add_error("INCONSISTENT_POST_DECISION_STATE")
                if rep_ev.engine_request_id not in snap_preempted:
                    add_error("INCONSISTENT_POST_DECISION_STATE")
                disappeared_preempted = sim_preempted - snap_preempted
                if disappeared_preempted:
                    add_error("SILENT_PREEMPTION_DISAPPEARANCE")
                    add_error("INCONSISTENT_POST_DECISION_STATE")
            elif rep_ev.event_kind == "QUEUED":
                if (
                    rep_ev.engine_request_id not in snap_waiting
                    or rep_ev.engine_request_id in snap_running
                    or rep_ev.engine_request_id in snap_preempted
                ):
                    add_error("INCONSISTENT_POST_DECISION_STATE")
            elif rep_ev.event_kind in _TERMINAL_EVENT_KINDS:
                for b_ev in batch:
                    if b_ev.event_kind == "COMPLETED" or rep_ev.decision_id is not None:
                        term_mono_mismatch = b_ev.monotonic_ns != rep_ev.monotonic_ns
                    else:
                        term_mono_mismatch = (
                            type(b_ev.monotonic_ns) is not int
                            or type(rep_ev.monotonic_ns) is not int
                            or b_ev.monotonic_ns < rep_ev.monotonic_ns
                            or (b_ev.monotonic_ns - rep_ev.monotonic_ns) > 1_000_000
                        )
                    if (
                        term_mono_mismatch
                        or b_ev.native_output_envelope_ns
                        != rep_ev.native_output_envelope_ns
                        or b_ev.decision_id != rep_ev.decision_id
                    ):
                        add_error("INCONSISTENT_DECISION_TIMESTAMP")
                        add_error("SILENT_REQUEST_DISAPPEARANCE")
                        add_error("INCONSISTENT_POST_DECISION_STATE")
                    t_eid = b_ev.engine_request_id
                    if (
                        t_eid in snap_running
                        or t_eid in snap_waiting
                        or t_eid in snap_preempted
                    ):
                        add_error("LINGERING_TERMINATED_ID")
                        add_error("LINGERING_REQUEST_ID")
                        add_error("INCONSISTENT_POST_DECISION_STATE")

            ghost_running = snap_running - sim_running
            if ghost_running:
                add_error("GHOST_RUNNING_ID")
                add_error("INCONSISTENT_POST_DECISION_STATE")

            ghost_waiting = snap_waiting - sim_waiting
            if ghost_waiting:
                add_error("GHOST_WAITING_ID")
                add_error("INCONSISTENT_POST_DECISION_STATE")

            ghost_preempted = snap_preempted - sim_preempted
            if ghost_preempted:
                add_error("GHOST_PREEMPTED_ID")
                add_error("INCONSISTENT_POST_DECISION_STATE")

            disappeared_running = sim_running - snap_running
            if disappeared_running:
                add_error("SILENT_REQUEST_DISAPPEARANCE")
                add_error("SILENT_ID_DISAPPEARANCE")
                add_error("INCONSISTENT_POST_DECISION_STATE")

            disappeared_waiting = sim_waiting - snap_waiting
            if disappeared_waiting:
                add_error("SILENT_REQUEST_DISAPPEARANCE")
                add_error("SILENT_ID_DISAPPEARANCE")
                add_error("INCONSISTENT_POST_DECISION_STATE")

            for tid in (snap_running | snap_waiting | snap_preempted):
                if engine_req_state.get(tid) in _TERMINAL_EVENT_KINDS:
                    add_error("LINGERING_TERMINATED_ID")
                    add_error("LINGERING_REQUEST_ID")
                    add_error("INCONSISTENT_POST_DECISION_STATE")

        prev_int_monotonic_ns = max(prev_int_monotonic_ns, batch_int_max_ns)
        prev_float_native_ns = max(prev_float_native_ns, batch_float_max_ns)
        idx += len(batch)


    if sim_running or sim_waiting:
        add_error("ABSENT_TERMINAL_EVENT")
        add_error("TRUNCATED_TRACE")

    first_admission: dict[str, FirstAdmissionState] = {}
    lifecycles: dict[str, RequestLifecycle] = {}

    for row in request_rows:
        req_id = row.request_id
        eid = row.engine_request_id or ""
        req_events = events_by_req.get(req_id, [])
        if not req_events:
            add_error("MISSING_REQUEST_EVENTS")
            continue

        first_ev = engine_first_ev.get(eid)
        queued_ev = engine_queued_ev.get(eid)
        term_ev = engine_term_ev.get(eid)

        if term_ev is None or not term_ev.terminal_reason:
            add_error("ABSENT_TERMINAL_EVENT")
        else:
            if (
                (row.request_status == RequestStatus.COMPLETED and term_ev.event_kind != "COMPLETED")
                or (row.request_status == RequestStatus.CANCELLED and term_ev.event_kind != "CANCELLED")
                or (row.request_status == RequestStatus.FAILED and term_ev.event_kind != "FAILED")
            ):
                add_error("TERMINAL_STATUS_MISMATCH")

        if (
            row.generation_mode is GenerationMode.FIXED_LENGTH
            and row.request_status == RequestStatus.COMPLETED
            and row.finish_reason is not None
            and row.finish_reason != "length"
        ):
            add_error("FIXED_LENGTH_EARLY_STOP")

        cancelled = term_ev is not None and term_ev.event_kind == "CANCELLED"
        completed = term_ev is not None and term_ev.event_kind == "COMPLETED"
        cancelled_before_admission = bool(
            cancelled
            and first_ev is None
            and (
                term_ev.pre_finish_status in _WAITING_STATUSES
                or term_ev.pre_finish_status is None
            )
        )

        w_ms: float | None = None
        s_ms: float | None = None
        t_ms: float | None = None
        parity_ok = False

        if queued_ev is not None and first_ev is not None:
            q_ns = queued_ev.native_queued_ns if queued_ev.log_stats_enabled else None
            a_ns = first_ev.native_scheduled_ns if first_ev.log_stats_enabled else None
            if q_ns is None or a_ns is None:
                add_error("MISSING_NATIVE_TIMESTAMP")
            elif a_ns < q_ns:
                add_error("NEGATIVE_QUEUE_DURATION")
            else:
                w_ms = (a_ns - q_ns) / 1_000_000.0
                first_admission[req_id] = FirstAdmissionState(
                    request_id=req_id,
                    external_request_id=first_ev.external_request_id or row.response_id,
                    engine_request_id=first_ev.engine_request_id or "",
                    decision_id=first_ev.decision_id or "",
                    C_adm=len(first_ev.running_ids),
                    Q_adm=len(first_ev.waiting_ids),
                    admitted_ns=a_ns,
                    post_decision_ns=first_ev.monotonic_ns,
                    running_ids=first_ev.running_ids,
                    waiting_ids=first_ev.waiting_ids,
                )

                if completed and term_ev is not None:
                    fin_ns = (
                        term_ev.native_output_envelope_ns
                        if term_ev.log_stats_enabled
                        else None
                    )
                    if fin_ns is None:
                        add_error("MISSING_NATIVE_OUTPUT_ENVELOPE_TIMESTAMP")
                    elif fin_ns < a_ns:
                        add_error("NEGATIVE_SERVICE_DURATION")
                    else:
                        s_ms = (fin_ns - a_ns) / 1_000_000.0
                        t_ms = w_ms + s_ms
                        if (
                            row.api_queue_ms is not None
                            and row.api_ttft_after_schedule_ms is not None
                            and row.api_decode_ms is not None
                        ):
                            api_s_ms = (
                                row.api_ttft_after_schedule_ms + row.api_decode_ms
                            )
                            if math.isclose(
                                w_ms,
                                row.api_queue_ms,
                                rel_tol=0.0,
                                abs_tol=config.parity_tolerance_ms,
                            ) and math.isclose(
                                s_ms,
                                api_s_ms,
                                rel_tol=0.0,
                                abs_tol=config.parity_tolerance_ms,
                            ):
                                parity_ok = True
                            else:
                                add_error("NATIVE_PARITY_MISMATCH")
                        else:
                            add_error("API_DURATION_MISSING")

        lifecycles[req_id] = RequestLifecycle(
            request_id=req_id,
            external_request_id=row.response_id,
            engine_request_id=row.engine_request_id,
            W_ms=w_ms,
            S_ms=s_ms,
            T_ms=t_ms,
            preemption_count=engine_preempt_count.get(eid, 0),
            readmission_count=engine_readmit_count.get(eid, 0),
            terminal_event_kind=term_ev.event_kind if term_ev is not None else None,
            terminal_reason=term_ev.terminal_reason if term_ev is not None else None,
            completed=completed,
            cancelled=cancelled,
            cancelled_before_admission=cancelled_before_admission,
            parity_verified=parity_ok,
        )

    is_valid = len(errors) == 0
    return StateValidation(
        valid=is_valid,
        status="VALID" if is_valid else "INVALID",
        errors=tuple(errors),
        first_admission=first_admission,
        lifecycle_by_request=lifecycles,
        source_identity_verified=source_identity_verified,
    )


def join_state(
    request_rows: Sequence[RequestRow],
    validated_trace: StateValidation,
) -> tuple[QualifiedRequest, ...]:
    """Join request rows with validated admission state, failing closed on missing/invalid data.

    Aggregate gauges on request rows are intentionally ignored; per-request admission
    state comes exclusively from the verified post-decision snapshot.
    """
    response_counts: dict[str, int] = {}
    engine_counts: dict[str, int] = {}
    for row in request_rows:
        if row.response_id:
            response_counts[row.response_id] = (
                response_counts.get(row.response_id, 0) + 1
            )
        if row.engine_request_id:
            engine_counts[row.engine_request_id] = (
                engine_counts.get(row.engine_request_id, 0) + 1
            )

    results: list[QualifiedRequest] = []
    for row in request_rows:
        reasons: list[str] = []
        if not validated_trace.valid:
            reasons.append("TRACE_INVALID")

        if (
            not row.request_id
            or not row.response_id
            or not row.engine_request_id
            or response_counts.get(row.response_id, 0) != 1
            or engine_counts.get(row.engine_request_id, 0) != 1
        ):
            reasons.append("MISSING_OR_AMBIGUOUS_IDENTITY")

        adm = validated_trace.first_admission.get(row.request_id)
        lifecycle = validated_trace.lifecycle_by_request.get(row.request_id)

        if (
            adm is None
            or lifecycle is None
            or adm.engine_request_id != row.engine_request_id
            or (
                adm.external_request_id is not None
                and adm.external_request_id != row.response_id
            )
        ):
            reasons.append("MISSING_ADMISSION_JOIN")

        fixed_achieved: bool | None = None
        if row.generation_mode is GenerationMode.FIXED_LENGTH:
            early_stop = (
                row.finish_reason is not None and row.finish_reason != "length"
            )
            fixed_achieved = (
                row.request_status is RequestStatus.COMPLETED
                and row.output_tokens_actual is not None
                and row.output_tokens_actual == row.output_tokens_max
                and not early_stop
            )
            if not fixed_achieved:
                reasons.append("FIXED_LENGTH_SHORTFALL")
            if early_stop:
                reasons.append("FIXED_LENGTH_EARLY_STOP")
        elif row.generation_mode is not GenerationMode.NATURAL_EOS:
            reasons.append("UNSUPPORTED_GENERATION_MODE")

        if row.request_status is not RequestStatus.COMPLETED:
            reasons.append("REQUEST_NOT_COMPLETED")
        if lifecycle is None or not lifecycle.completed or lifecycle.S_ms is None:
            reasons.append("INCOMPLETE_SERVER_LIFECYCLE")
        elif not lifecycle.parity_verified:
            reasons.append("MISSING_OR_MISMATCHED_API_PARITY")

        has_identity_join = (
            "TRACE_INVALID" not in reasons
            and "MISSING_OR_AMBIGUOUS_IDENTITY" not in reasons
            and "MISSING_ADMISSION_JOIN" not in reasons
            and adm is not None
        )
        c_adm = adm.C_adm if has_identity_join and adm is not None else None
        q_adm = adm.Q_adm if has_identity_join and adm is not None else None
        w_ms = lifecycle.W_ms if has_identity_join and lifecycle is not None else None
        s_ms = lifecycle.S_ms if has_identity_join and lifecycle is not None else None
        t_ms = lifecycle.T_ms if has_identity_join and lifecycle is not None else None
        preemptions = (
            lifecycle.preemption_count
            if has_identity_join and lifecycle is not None
            else 0
        )

        results.append(
            QualifiedRequest(
                request_id=row.request_id,
                response_id=row.response_id,
                engine_request_id=row.engine_request_id,
                generation_mode=row.generation_mode,
                output_tokens_max=row.output_tokens_max,
                output_tokens_actual=row.output_tokens_actual,
                request_status=row.request_status,
                finish_reason=row.finish_reason,
                C_adm=c_adm,
                Q_adm=q_adm,
                W_ms=w_ms,
                S_ms=s_ms,
                T_ms=t_ms,
                preemption_count=preemptions,
                fixed_length_achieved=fixed_achieved,
                state_qualified=len(reasons) == 0,
                disqualification_reasons=tuple(reasons),
            )
        )

    return tuple(results)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _verify_upstream_manifest(upstream_dir: Path) -> tuple[str, dict[str, bytes]]:
    manifest_bytes = _read_regular(upstream_dir / "manifest.json")
    manifest_sha = _sha256(manifest_bytes)
    if manifest_sha != PINNED_VLLM_MANIFEST_SHA256:
        raise ValueError("pinned vLLM 0.25.0 manifest SHA-256 mismatch")
    payload = json.loads(manifest_bytes)
    if (
        payload.get("tag") != f"v{PINNED_VLLM_VERSION}"
        or payload.get("commit") != PINNED_VLLM_COMMIT
    ):
        raise ValueError("pinned vLLM 0.25.0 commit or tag mismatch")
    files_meta = payload.get("files")
    if not isinstance(files_meta, list) or not files_meta:
        raise ValueError("pinned vLLM 0.25.0 manifest files list is invalid")

    verified_files: dict[str, bytes] = {}
    for entry in files_meta:
        rel_path = entry["path"]
        raw = _read_regular(upstream_dir / rel_path)
        if len(raw) != entry["size_bytes"] or _sha256(raw) != entry["sha256"]:
            raise ValueError(f"upstream file hash mismatch for {rel_path}")
        verified_files[rel_path] = raw
    return manifest_sha, verified_files


def verify_vllm_patch_applies(
    upstream_dir: Path, patch_path: Path
) -> PatchVerification:
    """Verify the pinned vLLM 0.25.0 patch applies cleanly with zero fuzz/offset."""
    upstream_dir, patch_path = Path(upstream_dir), Path(patch_path)
    manifest_sha, verified_files = _verify_upstream_manifest(upstream_dir)
    patch_bytes = _read_regular(patch_path)
    patch_sha = _sha256(patch_bytes)

    headers: list[str] = []
    for line in patch_bytes.splitlines():
        if line.startswith(b"--- a/"):
            rel = line[len(b"--- a/") :].decode("ascii")
            p = PurePosixPath(rel)
            if p.is_absolute() or ".." in p.parts or rel not in _ALLOWED_PATCH_TARGETS:
                raise ValueError(f"disallowed patch target: {rel}")
            headers.append(rel)
    if tuple(sorted(headers)) != tuple(sorted(_ALLOWED_PATCH_TARGETS)):
        raise ValueError("patch must target exactly the pinned vLLM admission files")

    with tempfile.TemporaryDirectory(prefix="paper1-vllm-patch-") as tmp_str:
        staging = Path(tmp_str)
        for rel, content in verified_files.items():
            dest = staging / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)

        for dry_run in (True, False):
            proc = subprocess.run(
                [
                    "/usr/bin/patch",
                    "-p1",
                    "-f",
                    "-F",
                    "0",
                    "--posix",
                    *(["-C"] if dry_run else []),
                ],
                input=patch_bytes,
                capture_output=True,
                cwd=staging,
                env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
                timeout=30,
                check=False,
            )
            diag = (proc.stdout + proc.stderr).decode("utf-8", "replace")
            if proc.returncode != 0 or re.search(
                r"offset|fuzz|revers|skip|fail|reject|malformed|unexpected",
                diag,
                re.IGNORECASE,
            ):
                raise ValueError(f"patch did not apply cleanly: {diag}")

    return PatchVerification(
        commit=PINNED_VLLM_COMMIT,
        manifest_sha256=manifest_sha,
        patch_sha256=patch_sha,
        patched_files=tuple(sorted(headers)),
    )


def _tree_digest(root: Path) -> str:
    entries: list[dict[str, object]] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        parent = Path(dirpath)
        dirnames.sort()
        for name in sorted(filenames):
            fpath = parent / name
            mode = fpath.lstat().st_mode
            if stat.S_ISLNK(mode) or not stat.S_ISREG(mode):
                raise ValueError("invalid file entry in prepared tree")
            raw = _read_regular(fpath)
            entries.append(
                {
                    "path": fpath.relative_to(root).as_posix(),
                    "sha256": _sha256(raw),
                    "size_bytes": len(raw),
                }
            )
    canonical = (
        json.dumps(entries, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        + b"\n"
    )
    return _sha256(canonical)


def prepare_vllm_abc_sources(
    *,
    upstream_dir: Path,
    patch_path: Path,
    destination: Path,
) -> VllmAbcPreparation:
    """Materialize isolated A (upstream) and identical B/C (patched) vLLM 0.25.0 trees."""
    upstream_dir, patch_path, destination = (
        Path(upstream_dir),
        Path(patch_path),
        Path(destination),
    )
    if os.path.lexists(destination):
        raise FileExistsError(destination)
    _, verified_files = _verify_upstream_manifest(upstream_dir)
    verify_vllm_patch_applies(upstream_dir, patch_path)
    patch_bytes = _read_regular(patch_path)

    destination.parent.mkdir(parents=True, exist_ok=True)
    parent_fd = _open_directory(destination.parent)
    staging: Path | None = None
    try:
        staging = Path(
            tempfile.mkdtemp(
                prefix=f".{destination.name}.staging-", dir=destination.parent
            )
        )
        for cond in ("A", "B", "C"):
            cond_root = staging / cond
            for rel, content in verified_files.items():
                target = cond_root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as handle:
                    handle.write(content)
            if cond in {"B", "C"}:
                proc = subprocess.run(
                    ["/usr/bin/patch", "-p1", "-f", "-F", "0", "--posix"],
                    input=patch_bytes,
                    capture_output=True,
                    cwd=cond_root,
                    env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
                    timeout=30,
                    check=False,
                )
                if proc.returncode != 0:
                    raise ValueError(f"failed to patch condition {cond}")

        a_sha = _tree_digest(staging / "A")
        b_sha = _tree_digest(staging / "B")
        c_sha = _tree_digest(staging / "C")
        if b_sha != c_sha or a_sha == b_sha:
            raise ValueError("invalid A/B/C tree digest relationship")

        _rename_no_replace(staging, destination)
        staging = None
    finally:
        if staging is not None and staging.exists() and not staging.is_symlink():
            shutil.rmtree(staging)
        os.close(parent_fd)

    return VllmAbcPreparation(
        a_root=destination / "A",
        b_root=destination / "B",
        c_root=destination / "C",
        a_tree_sha256=a_sha,
        b_tree_sha256=b_sha,
        c_tree_sha256=c_sha,
    )


class _StubKVCacheBlocks:
    def get_block_ids(self, allow_none: bool = False) -> tuple[list[int], ...]:
        _ = allow_none
        return ([1],)


class _StubKVCacheManager:
    def __init__(self, **kwargs: Any) -> None:
        from types import SimpleNamespace

        self.log_stats = bool(kwargs.get("log_stats", False))
        self.block_pool = SimpleNamespace(free_blocks=lambda _blocks: None)
        self.coordinator = None
        self.prefix_cache_stats = SimpleNamespace(record=lambda **_kw: None)
        self.empty_kv_cache_blocks = _StubKVCacheBlocks()
        self.usage = 0.0
        self.fail_next_running_allocations = 0

    def new_step_starts(self) -> None:
        pass

    def allocate_slots(
        self, request: Any, num_new_tokens: int, **kwargs: Any
    ) -> _StubKVCacheBlocks | None:
        _ = (request, num_new_tokens, kwargs)
        if self.fail_next_running_allocations > 0:
            self.fail_next_running_allocations -= 1
            return None
        return _StubKVCacheBlocks()

    def get_computed_blocks(self, request: Any) -> tuple[_StubKVCacheBlocks, int]:
        _ = request
        return (_StubKVCacheBlocks(), 0)

    def get_blocks(self, request_id: str) -> _StubKVCacheBlocks:
        _ = request_id
        return _StubKVCacheBlocks()

    def get_num_common_prefix_blocks(self, request_id: str) -> list[int]:
        _ = request_id
        return [0]

    def take_new_block_ids(self) -> None:
        return None

    def free(self, request: Any) -> None:
        _ = request

    def pop_blocks_for_free(self, request: Any) -> list[Any]:
        _ = request
        return []

    def take_events(self) -> list[Any]:
        return []

    def make_prefix_cache_stats(self) -> Any:
        from types import SimpleNamespace

        return SimpleNamespace(reset=False, requests=0, queries=0, hits=0)

    def reset_prefix_cache(self) -> bool:
        return True


class PatchedVllmSchedulerHarness:
    """In-process harness loading the real patched vLLM 0.25.0 Request and Scheduler modules."""

    def __init__(
        self,
        *,
        request_mod: Any,
        scheduler_mod: Any,
        engine_mod: Any,
        outputs_mod: Any,
    ) -> None:
        self.request_mod = request_mod
        self.scheduler_mod = scheduler_mod
        self.engine_mod = engine_mod
        self.outputs_mod = outputs_mod
        self.Request = request_mod.Request
        self.RequestStatus = request_mod.RequestStatus
        self.Scheduler = scheduler_mod.Scheduler

    def create_request(
        self,
        request_id: str,
        *,
        external_req_id: str | None = None,
        prompt_token_ids: list[int] | None = None,
        max_tokens: int = 2,
        client_index: int = 0,
    ) -> Any:
        from types import SimpleNamespace

        tokens = list(prompt_token_ids) if prompt_token_ids is not None else [1]
        sampling_params = SimpleNamespace(
            max_tokens=max_tokens,
            extra_args=None,
            skip_reading_prefix_cache=False,
            num_logprobs=None,
            routed_experts_prompt_start=None,
        )
        engine_req = self.engine_mod.EngineCoreRequest(
            request_id=request_id,
            prompt_token_ids=tokens,
            mm_features=None,
            sampling_params=sampling_params,
            pooling_params=None,
            arrival_time=time.time(),
            lora_request=None,
            cache_salt=None,
            data_parallel_rank=None,
            client_index=client_index,
            external_req_id=external_req_id,
        )
        return self.Request.from_engine_core_request(engine_req, block_hasher=None)

    def create_scheduler(
        self,
        *,
        max_num_seqs: int = 2,
        max_num_batched_tokens: int = 128,
        max_model_len: int = 128,
        log_stats: bool = True,
        collector: VllmAdmissionCollector | None = None,
    ) -> Any:
        from types import SimpleNamespace

        vllm_config = SimpleNamespace(
            scheduler_config=SimpleNamespace(
                max_num_seqs=max_num_seqs,
                max_num_scheduled_tokens=max_num_batched_tokens,
                max_num_batched_tokens=max_num_batched_tokens,
                policy="fcfs",
                watermark=0.01,
                scheduler_reserve_full_isl=False,
                long_prefill_token_threshold=0,
                enable_chunked_prefill=True,
                disable_chunked_mm_input=False,
                async_scheduling=False,
            ),
            cache_config=SimpleNamespace(
                num_gpu_blocks=64,
                enable_prefix_caching=False,
                mamba_cache_mode="none",
            ),
            lora_config=None,
            kv_events_config=None,
            parallel_config=SimpleNamespace(
                data_parallel_index=0,
                decode_context_parallel_size=1,
                prefill_context_parallel_size=1,
                pipeline_parallel_size=1,
            ),
            observability_config=SimpleNamespace(
                kv_cache_metrics=False,
                kv_cache_metrics_sample=0.0,
                enable_mfu_metrics=False,
                _paper1_admission_collector=collector,
            ),
            model_config=SimpleNamespace(
                is_encoder_decoder=False,
                max_model_len=max_model_len,
                is_diffusion=False,
                enable_return_routed_experts=False,
            ),
            kv_transfer_config=None,
            ec_transfer_config=None,
            speculative_config=None,
            num_speculative_tokens=0,
            max_concurrent_batches=1,
            use_v2_model_runner=False,
        )
        kv_cache_config = SimpleNamespace(
            has_mamba_layers=False,
            needs_kv_cache_zeroing=False,
            kv_cache_groups=[SimpleNamespace()],
        )
        structured_output_manager = SimpleNamespace(
            should_advance=lambda _req: False,
        )
        mm_registry = SimpleNamespace(
            supports_multimodal_inputs=lambda _mc: False,
        )
        return self.Scheduler(
            vllm_config=vllm_config,
            kv_cache_config=kv_cache_config,
            structured_output_manager=structured_output_manager,
            block_size=16,
            mm_registry=mm_registry,
            log_stats=log_stats,
        )

    def make_model_output(
        self,
        scheduler_output: Any,
        *,
        token_by_req: Mapping[str, Sequence[int]],
    ) -> Any:
        req_ids = list(scheduler_output.num_scheduled_tokens.keys())
        req_id_to_index = {rid: idx for idx, rid in enumerate(req_ids)}
        sampled_token_ids = [list(token_by_req.get(rid, ())) for rid in req_ids]
        return self.outputs_mod.ModelRunnerOutput(
            req_ids=req_ids,
            req_id_to_index=req_id_to_index,
            sampled_token_ids=sampled_token_ids,
        )


def _load_module_from_file(module_name: str, file_path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(module_name, file_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Failed to create module spec for {file_path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)
    return mod


def load_patched_vllm_scheduler_harness(tree_root: Path) -> Any:
    """Context manager loading the real patched vLLM 0.25.0 Request and Scheduler from tree_root."""
    import contextlib

    @contextlib.contextmanager
    def _ctx() -> Iterator[PatchedVllmSchedulerHarness]:
        root = Path(tree_root)
        saved_modules = {
            k: v
            for k, v in sys.modules.items()
            if k == "torch" or k.startswith("vllm")
        }
        try:
            for k in list(sys.modules):
                if k == "torch" or k.startswith("vllm"):
                    sys.modules.pop(k, None)

            def _ensure_pkg(name: str) -> types.ModuleType:
                if name in sys.modules:
                    return sys.modules[name]
                pkg = types.ModuleType(name)
                pkg.__path__ = []  # type: ignore[attr-defined]
                sys.modules[name] = pkg
                if "." in name:
                    parent_name, child_name = name.rsplit(".", 1)
                    parent = _ensure_pkg(parent_name)
                    setattr(parent, child_name, pkg)
                return pkg

            torch_mod = types.ModuleType("torch")
            torch_mod.Tensor = object  # type: ignore[attr-defined]
            sys.modules["torch"] = torch_mod

            for pkg_name in (
                "vllm",
                "vllm.compilation",
                "vllm.distributed",
                "vllm.distributed.ec_transfer",
                "vllm.distributed.ec_transfer.ec_connector",
                "vllm.distributed.kv_transfer",
                "vllm.distributed.kv_transfer.kv_connector",
                "vllm.distributed.kv_transfer.kv_connector.v1",
                "vllm.lora",
                "vllm.model_executor",
                "vllm.model_executor.layers",
                "vllm.model_executor.layers.fused_moe",
                "vllm.multimodal",
                "vllm.v1",
                "vllm.v1.core",
                "vllm.v1.core.sched",
                "vllm.v1.engine",
                "vllm.v1.metrics",
                "vllm.v1.spec_decode",
                "vllm.v1.spec_decode.dynamic",
                "vllm.v1.structured_output",
            ):
                _ensure_pkg(pkg_name)

            # External dependency stubs not part of the 26-file pinned source subset
            mm_mod = sys.modules["vllm.multimodal"]
            mm_mod.MultiModalRegistry = object  # type: ignore[attr-defined]
            mm_mod.MULTIMODAL_REGISTRY = types.SimpleNamespace(  # type: ignore[attr-defined]
                supports_multimodal_inputs=lambda _mc: False
            )

            mm_inputs = _ensure_pkg("vllm.multimodal.inputs")
            mm_inputs.MultiModalFeatureSpec = object  # type: ignore[attr-defined]
            mm_budget = _ensure_pkg("vllm.multimodal.encoder_budget")
            mm_budget.MultiModalBudget = object  # type: ignore[attr-defined]
            mm_utils = _ensure_pkg("vllm.multimodal.utils")
            mm_utils.get_mm_features_in_window = lambda *_a, **_kw: (0, 0)  # type: ignore[attr-defined]

            pooling_mod = _ensure_pkg("vllm.pooling_params")
            pooling_mod.PoolingParams = object  # type: ignore[attr-defined]
            sampling_mod = _ensure_pkg("vllm.sampling_params")
            sampling_mod.SamplingParams = object  # type: ignore[attr-defined]
            lora_req_mod = _ensure_pkg("vllm.lora.request")
            lora_req_mod.LoRARequest = object  # type: ignore[attr-defined]

            utils_mod = _ensure_pkg("vllm.utils")
            utils_mod.length_from_prompt_token_ids_or_embeds = (  # type: ignore[attr-defined]
                lambda prompt_token_ids, _embeds: len(prompt_token_ids or ())
            )

            v1_utils_mod = _ensure_pkg("vllm.v1.utils")
            v1_utils_mod.ConstantList = list  # type: ignore[attr-defined]
            v1_utils_mod.record_function_or_nullcontext = (  # type: ignore[attr-defined]
                lambda _name: contextlib.nullcontext()
            )

            so_mod = sys.modules["vllm.v1.structured_output"]
            so_mod.StructuredOutputManager = object  # type: ignore[attr-defined]
            so_req_mod = _ensure_pkg("vllm.v1.structured_output.request")
            so_req_mod.StructuredOutputRequest = types.SimpleNamespace(  # type: ignore[attr-defined]
                from_sampling_params=lambda _sp: None
            )

            # Engine core event / request / output types matching vllm/v1/engine/__init__.py
            engine_mod = sys.modules["vllm.v1.engine"]

            class FinishReason(enum.IntEnum):
                STOP = 0
                LENGTH = 1
                ABORT = 2
                ERROR = 3
                REPETITION = 4

                def __str__(self) -> str:
                    return ("stop", "length", "abort", "error", "repetition")[
                        self.value
                    ]

            class EngineCoreEventType(enum.IntEnum):
                QUEUED = 1
                SCHEDULED = 2
                PREEMPTED = 3

            @dataclass
            class EngineCoreEvent:
                type: EngineCoreEventType
                timestamp: float

                @classmethod
                def new_event(
                    cls,
                    event_type: EngineCoreEventType,
                    timestamp: float | None = None,
                ) -> EngineCoreEvent:
                    return cls(
                        event_type,
                        time.monotonic() if timestamp is None else timestamp,
                    )

            @dataclass
            class EngineCoreRequest:
                request_id: str
                prompt_token_ids: list[int] | None
                mm_features: list[Any] | None
                sampling_params: Any
                pooling_params: Any
                arrival_time: float
                lora_request: Any
                cache_salt: str | None
                data_parallel_rank: int | None
                prompt_embeds: Any = None
                prompt_is_token_ids: list[bool] | None = None
                client_index: int = 0
                current_wave: int = 0
                priority: int = 0
                trace_headers: Mapping[str, str] | None = None
                resumable: bool = False
                external_req_id: str | None = None
                reasoning_ended: bool | None = None
                reasoning_parser_kwargs: dict[str, Any] | None = None
                abort_immediately: bool = False

            @dataclass
            class EngineCoreOutput:
                request_id: str
                new_token_ids: list[int]
                new_logprobs: Any = None
                new_prompt_logprobs_tensors: Any = None
                pooling_output: Any = None
                finish_reason: FinishReason | None = None
                stop_reason: int | str | None = None
                events: list[EngineCoreEvent] | None = None
                kv_transfer_params: dict[str, Any] | None = None
                trace_headers: Mapping[str, str] | None = None
                prefill_stats: Any = None
                routed_experts: Any = None
                num_nans_in_logits: int = 0

            @dataclass
            class EngineCoreOutputs:
                engine_index: int = 0
                outputs: list[EngineCoreOutput] | None = None
                scheduler_stats: Any = None
                timestamp: float = 0.0
                utility_output: Any = None
                finished_requests: set[str] | None = None

                def __post_init__(self) -> None:
                    if self.outputs is None:
                        self.outputs = []
                    if self.timestamp == 0.0:
                        self.timestamp = time.monotonic()

            engine_mod.FinishReason = FinishReason  # type: ignore[attr-defined]
            engine_mod.EngineCoreEventType = EngineCoreEventType  # type: ignore[attr-defined]
            engine_mod.EngineCoreEvent = EngineCoreEvent  # type: ignore[attr-defined]
            engine_mod.EngineCoreRequest = EngineCoreRequest  # type: ignore[attr-defined]
            engine_mod.EngineCoreOutput = EngineCoreOutput  # type: ignore[attr-defined]
            engine_mod.EngineCoreOutputs = EngineCoreOutputs  # type: ignore[attr-defined]

            cg_mod = _ensure_pkg("vllm.compilation.cuda_graph")
            cg_mod.CUDAGraphStat = object  # type: ignore[attr-defined]
            perf_mod = _ensure_pkg("vllm.v1.metrics.perf")
            perf_mod.ModelMetrics = object  # type: ignore[attr-defined]
            perf_mod.PerfStats = object  # type: ignore[attr-defined]
            spec_metrics_mod = _ensure_pkg("vllm.v1.spec_decode.metrics")
            spec_metrics_mod.SpecDecodingStats = object  # type: ignore[attr-defined]
            spec_dyn_mod = _ensure_pkg("vllm.v1.spec_decode.dynamic.utils")
            spec_dyn_mod.build_dynamic_sd_schedule_lookup = lambda *_a, **_kw: []  # type: ignore[attr-defined]
            envs_mod = _ensure_pkg("vllm.envs")
            envs_mod.VLLM_LOG_STATS_INTERVAL = 1.0  # type: ignore[attr-defined]

            # Load REAL vllm/v1/metrics/stats.py from tree_root
            _load_module_from_file(
                "vllm.v1.metrics.stats", root / "vllm/v1/metrics/stats.py"
            )

            # Load REAL patched vllm/v1/request.py from tree_root
            request_mod = _load_module_from_file(
                "vllm.v1.request", root / "vllm/v1/request.py"
            )

            # Load REAL vllm/v1/core/sched/{interface,output,request_queue}.py from tree_root
            _load_module_from_file(
                "vllm.v1.core.sched.interface",
                root / "vllm/v1/core/sched/interface.py",
            )
            _load_module_from_file(
                "vllm.v1.core.sched.output",
                root / "vllm/v1/core/sched/output.py",
            )
            _load_module_from_file(
                "vllm.v1.core.sched.request_queue",
                root / "vllm/v1/core/sched/request_queue.py",
            )

            # Provide remaining scheduler helper stubs
            cfg_mod = _ensure_pkg("vllm.config")
            cfg_mod.VllmConfig = object  # type: ignore[attr-defined]

            ec_base = _ensure_pkg("vllm.distributed.ec_transfer.ec_connector.base")
            ec_base.ECConnectorMetadata = object  # type: ignore[attr-defined]
            ec_base.ECConnectorRole = enum.Enum("ECConnectorRole", ["SCHEDULER"])  # type: ignore[attr-defined]
            ec_fac = _ensure_pkg("vllm.distributed.ec_transfer.ec_connector.factory")
            ec_fac.ECConnectorFactory = types.SimpleNamespace(  # type: ignore[attr-defined]
                create_connector=lambda **_kw: None
            )

            kv_ev = _ensure_pkg("vllm.distributed.kv_events")
            kv_ev.EventPublisherFactory = types.SimpleNamespace(  # type: ignore[attr-defined]
                create=lambda *_a, **_kw: None
            )
            kv_ev.KVEventBatch = object  # type: ignore[attr-defined]

            kv_fac = _ensure_pkg("vllm.distributed.kv_transfer.kv_connector.factory")
            kv_fac.KVConnectorFactory = types.SimpleNamespace(  # type: ignore[attr-defined]
                create_connector=lambda **_kw: None
            )
            kv_v1 = sys.modules["vllm.distributed.kv_transfer.kv_connector.v1"]
            kv_v1.KVConnectorBase_V1 = object  # type: ignore[attr-defined]
            kv_v1.KVConnectorRole = enum.Enum("KVConnectorRole", ["SCHEDULER"])  # type: ignore[attr-defined]
            kv_v1.SupportsHMA = object  # type: ignore[attr-defined]
            kv_v1_base = _ensure_pkg(
                "vllm.distributed.kv_transfer.kv_connector.v1.base"
            )
            kv_v1_base.KVConnectorMetadata = object  # type: ignore[attr-defined]
            kv_v1_metrics = _ensure_pkg(
                "vllm.distributed.kv_transfer.kv_connector.v1.metrics"
            )
            kv_v1_metrics.KVConnectorStats = object  # type: ignore[attr-defined]

            logger_mod = _ensure_pkg("vllm.logger")
            logger_mod.init_logger = lambda _name: types.SimpleNamespace(  # type: ignore[attr-defined]
                debug=lambda *_a, **_kw: None,
                debug_once=lambda *_a, **_kw: None,
                info=lambda *_a, **_kw: None,
                warning=lambda *_a, **_kw: None,
                error=lambda *_a, **_kw: None,
            )

            re_mod = _ensure_pkg(
                "vllm.model_executor.layers.fused_moe.routed_experts_capturer"
            )
            re_mod.RoutedExpertsManager = object  # type: ignore[attr-defined]

            enc_mgr_mod = _ensure_pkg("vllm.v1.core.encoder_cache_manager")

            class _StubEncoderCacheManager:
                def __init__(self, cache_size: int = 0) -> None:
                    self.cache_size = cache_size

                def free(self, _request: Any) -> None:
                    pass

                def get_freed_mm_hashes(self) -> list[str]:
                    return []

                def get_cached_input_ids(self, _request: Any) -> set[int]:
                    return set()

                def reset(self) -> None:
                    pass

            enc_mgr_mod.EncoderCacheManager = _StubEncoderCacheManager  # type: ignore[attr-defined]
            enc_mgr_mod.EncoderDecoderCacheManager = _StubEncoderCacheManager  # type: ignore[attr-defined]

            kv_coord_mod = _ensure_pkg("vllm.v1.core.kv_cache_coordinator")
            kv_coord_mod.HybridKVCacheCoordinator = object  # type: ignore[attr-defined]

            kv_mgr_mod = _ensure_pkg("vllm.v1.core.kv_cache_manager")
            kv_mgr_mod.KVCacheBlocks = _StubKVCacheBlocks  # type: ignore[attr-defined]
            kv_mgr_mod.KVCacheManager = _StubKVCacheManager  # type: ignore[attr-defined]

            kv_metrics_mod = _ensure_pkg("vllm.v1.core.kv_cache_metrics")
            kv_metrics_mod.KVCacheMetricsCollector = object  # type: ignore[attr-defined]
            kv_utils_mod = _ensure_pkg("vllm.v1.core.kv_cache_utils")
            kv_utils_mod.KVCacheBlock = object  # type: ignore[attr-defined]
            kv_Utils_block_hash = object
            kv_utils_mod.BlockHash = kv_Utils_block_hash  # type: ignore[attr-defined]

            sched_utils_mod = _ensure_pkg("vllm.v1.core.sched.utils")

            def _check_stop(request: Any, max_model_len: int) -> bool:
                if (
                    request.num_tokens >= max_model_len
                    or request.num_output_tokens >= request.max_tokens
                ):
                    request.status = request_mod.RequestStatus.FINISHED_LENGTH_CAPPED
                    return True
                return False

            def _remove_all(lst: list[Any], to_remove: Iterable[Any]) -> list[Any]:
                rem = set(to_remove)
                return [item for item in lst if item not in rem]

            sched_utils_mod.check_stop = _check_stop  # type: ignore[attr-defined]
            sched_utils_mod.remove_all = _remove_all  # type: ignore[attr-defined]

            kv_iface_mod = _ensure_pkg("vllm.v1.kv_cache_interface")
            kv_iface_mod.KVCacheConfig = object  # type: ignore[attr-defined]

            outputs_mod = _ensure_pkg("vllm.v1.outputs")
            outputs_mod.DraftTokenIds = object  # type: ignore[attr-defined]
            outputs_mod.KVConnectorOutput = object  # type: ignore[attr-defined]
            outputs_mod.LogprobsLists = object  # type: ignore[attr-defined]
            outputs_mod.LogprobsTensors = object  # type: ignore[attr-defined]

            @dataclass
            class ModelRunnerOutput:
                req_ids: list[str]
                req_id_to_index: dict[str, int]
                sampled_token_ids: list[list[int]]
                logprobs: Any = None
                prompt_logprobs_dict: dict[str, Any] = field(default_factory=dict)
                pooler_output: list[Any] | None = None
                kv_connector_output: Any = None
                num_nans_in_logits: dict[str, int] | None = None
                cudagraph_stats: Any = None
                routed_experts: Any = None

            outputs_mod.ModelRunnerOutput = ModelRunnerOutput  # type: ignore[attr-defined]

            # Load REAL patched vllm/v1/core/sched/scheduler.py from tree_root
            scheduler_mod = _load_module_from_file(
                "vllm.v1.core.sched.scheduler",
                root / "vllm/v1/core/sched/scheduler.py",
            )

            yield PatchedVllmSchedulerHarness(
                request_mod=request_mod,
                scheduler_mod=scheduler_mod,
                engine_mod=engine_mod,
                outputs_mod=outputs_mod,
            )
        finally:
            for k in list(sys.modules):
                if k == "torch" or k.startswith("vllm"):
                    sys.modules.pop(k, None)
            sys.modules.update(saved_modules)

    return _ctx()

