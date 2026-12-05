"""NVIDIA rental runtime backend, shared budget watchdog, and process ownership control.

Implements Task T2 requirements:
- Pure module import with zero live side effects or implicit backend selection.
- Shared monotonic `BudgetWatchdog` measuring elapsed time across `startup`, `warmup`,
  `drain`, `dispatch`, `await`, and `stage_boundary`, bounding nominal timeouts
  (`request=300s`, `drain=600s`, `warmup=3600s`, `startup=600s`) by the remaining
  campaign time and USD ceilings.
- Persistent cumulative budget accounting (`manifest/budget-usage.json` and
  `manifest/campaign-ledger.json`) across resumes and harness restarts, using an
  upper-bound cost estimate from approved hourly rate, billing quantum rounding,
  and upfront storage reserve.
- Strict process ownership tracking (`paper1-nvidia-launcher-lock-v2`) binding
  `campaign_id`, `pid`, `pgid`, kernel `start_identity`, and `ownership_token`,
  with `SIGTERM -> bounded wait -> SIGKILL` termination and lock retention until
  process group termination is confirmed.
"""

from __future__ import annotations

import concurrent.futures
import ctypes
import dataclasses
import fcntl
import hashlib
import inspect
import json
import math
import os
import secrets
import signal
import struct
import subprocess
import sys
import threading
import time
import uuid
import weakref
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from paper1.nvidia_contract import RunPlan
from paper1 import nvidia_raw_evidence as _raw_evidence
from paper1.backends.base import SEND_GATE, SendGate
from paper1.budget_writer import KIND_NOW, KIND_NOW_IN_CALLER, KIND_WRITER, BudgetRecordWriter
from paper1.generation_evidence import GENERATION_PARAMS_SCHEMA
from paper1.nvidia_evidence import (
    is_sha256_hex,
    load_consumed_authorizations,
    read_host_cpu,
    require_sha256_hex,
    resolve_campaign_dir,
    validate_approvals,
    validate_authorization,
    validate_campaign_id,
    verify_manifest_integrity,
)

NOMINAL_REQUEST_TIMEOUT_S: float = 300.0
NOMINAL_DRAIN_TIMEOUT_S: float = 600.0
NOMINAL_WARMUP_TIMEOUT_S: float = 3600.0  # by the signed uniform-cap amendment B3 (2026-11-25)
NOMINAL_STARTUP_TIMEOUT_S: float = 600.0

LAUNCHER_LOCK_SCHEMA_V2 = "paper1-nvidia-launcher-lock-v2"
BUDGET_USAGE_SCHEMA_V2 = "paper1-nvidia-budget-usage-v2"
STOP_OWNED_SCHEMA_V2 = "paper1-nvidia-stop-owned-v2"


class BudgetExceededError(ValueError, RuntimeError):
    """Raised when campaign time/USD ceiling or bounded phase timeout is exhausted."""

    def __init__(
        self,
        message: str,
        *,
        stop_confirmed: bool = True,
        engine_quiescence_confirmed: bool = True,
        unsafe_unconfirmed_stop: bool = False,
        unconfirmed_stop_reason: str | None = None,
    ) -> None:
        super().__init__(message)
        self.stop_confirmed = bool(stop_confirmed)
        self.engine_quiescence_confirmed = bool(engine_quiescence_confirmed)
        self.unsafe_unconfirmed_stop = bool(unsafe_unconfirmed_stop)
        self.unconfirmed_stop_reason = unconfirmed_stop_reason


class OwnershipError(ValueError, RuntimeError):
    """Raised when a lock or target process fails ownership or kernel start-identity verification."""


class ProcessStopError(ValueError, RuntimeError):
    """Raised when an owned process or process group fails to terminate after SIGTERM and SIGKILL."""


class UnconfirmedStopError(BudgetExceededError, ProcessStopError):
    """Raised when a campaign is quarantined due to an unconfirmed timeout/stop and cannot release lock or resume."""


class _WatchdogCancelledError(BaseException):
    """Internal asynchronous exception injected into timed-out watchdog worker threads."""


# D-1 (T9 on image 2g, 2026-11-23): a SIGTERM killed `collect` without running its `finally`, and its
# vLLM server (own process group) survived. SIGTERM and SIGHUP (an SSH session lost outside tmux) now
# raise SignalTerminated in the main thread. It is a KeyboardInterrupt, so every interrupt path and
# every `finally` (server stop included) runs; the run in progress becomes PARTIAL, SIGNAL_TERMINATED.
TERMINATING_SIGNALS = (signal.SIGTERM, signal.SIGHUP)
SIGNAL_TERMINATED = "SIGNAL_TERMINATED"


class SignalTerminated(KeyboardInterrupt):
    """A terminating signal (SIGTERM or SIGHUP) received by a lifecycle command."""

    def __init__(self, signum: int) -> None:
        super().__init__(f"{SIGNAL_TERMINATED}: {signal.Signals(signum).name}")
        self.signum = int(signum)


_RECEIVED_TERMINATING_SIGNALS: list[int] = []


def received_terminating_signal() -> int | None:
    """The first terminating signal received under :func:`terminating_signals_raise`, if any.

    The run loop checks it at each run boundary: a SignalTerminated swallowed by some cleanup code must
    still stop the campaign before the next run starts."""
    return _RECEIVED_TERMINATING_SIGNALS[0] if _RECEIVED_TERMINATING_SIGNALS else None


def _interrupt_exception(signum: int | None) -> KeyboardInterrupt:
    """D4 regression fix (2026-11-30): the exception a request cancelled by an interrupt raises. A
    terminating signal gives SignalTerminated (recorded as SIGNAL_TERMINATED), anything else a plain
    KeyboardInterrupt (INTERRUPTED_DURING_COLLECTION); never a BudgetExceededError."""
    return SignalTerminated(signum) if signum is not None else KeyboardInterrupt()


@contextmanager
def terminating_signals_raise() -> Iterator[list[int]]:
    """Turn SIGTERM and SIGHUP into SignalTerminated for the duration of a command.

    Yields the list of signals received. The first signal raises. A second one is ignored, so the stop
    path (drain, server stop, ledger write) is not cut short. A third one restores the default action
    and re-sends the signal, so an operator can still end a stuck process. Outside the main thread this
    is a no-op (Python delivers signals to the main thread only). Previous handlers are restored on exit.
    """
    received: list[int] = []  # yielded; stays with the caller after exit
    _RECEIVED_TERMINATING_SIGNALS.clear()
    if threading.current_thread() is not threading.main_thread():
        yield received
        return

    def _handler(signum: int, _frame: object) -> None:
        received.append(int(signum))
        _RECEIVED_TERMINATING_SIGNALS.append(int(signum))
        if len(received) == 1:
            raise SignalTerminated(signum)
        if len(received) >= 3:
            signal.signal(signum, signal.SIG_DFL)
            os.kill(os.getpid(), signum)

    previous = {s: signal.getsignal(s) for s in TERMINATING_SIGNALS}
    for s in TERMINATING_SIGNALS:
        signal.signal(s, _handler)
    try:
        yield received
    finally:
        for s, handler in previous.items():
            signal.signal(s, handler)
        _RECEIVED_TERMINATING_SIGNALS.clear()


_WATCHDOG_TLS = threading.local()
# The lifecycle manager's vLLM port when the runtime-config sets none (one number, one source:
# nvidia_commands.second_source_values() and resolve-unconfirmed-stop use this constant and function).
LIFECYCLE_DEFAULT_PORT = 8000


def resolve_lifecycle_port(runtime_cfg: Mapping[str, Any] | None, port: int | None = None) -> int:
    """The port the lifecycle manager serves vLLM on: explicit argument, runtime-config ``port``,
    the port of ``base_url``, else ``LIFECYCLE_DEFAULT_PORT``."""
    import urllib.parse

    rcfg = runtime_cfg if isinstance(runtime_cfg, Mapping) else {}
    if port is not None:
        return int(port)
    if rcfg.get("port") is not None:
        return int(rcfg["port"])
    base_url = rcfg.get("base_url")
    if base_url:
        parsed_port = urllib.parse.urlparse(str(base_url)).port
        return int(parsed_port) if parsed_port else LIFECYCLE_DEFAULT_PORT
    return LIFECYCLE_DEFAULT_PORT


_UNCONFIRMED_WORKERS_LOCK = threading.Lock()
_ACTIVE_UNCONFIRMED_WORKERS: dict[str, list[threading.Thread]] = {}


def _unconfirmed_worker_key(campaign_id: str, campaign_dir: Path | None = None) -> str:
    if campaign_dir is not None:
        with suppress(OSError):
            return f"{campaign_id}@{campaign_dir.resolve()}"
    return str(campaign_id)


def _register_unconfirmed_worker(
    campaign_id: str,
    worker: threading.Thread,
    campaign_dir: Path | None = None,
) -> None:
    key = _unconfirmed_worker_key(campaign_id, campaign_dir)
    with _UNCONFIRMED_WORKERS_LOCK:
        existing = [t for t in _ACTIVE_UNCONFIRMED_WORKERS.get(key, []) if t.is_alive()]
        if worker.is_alive() and worker not in existing:
            existing.append(worker)
        _ACTIVE_UNCONFIRMED_WORKERS[key] = existing


def _has_active_unconfirmed_workers(
    campaign_id: str,
    campaign_dir: Path | None = None,
    *,
    key: str | None = None,
) -> bool:
    """``key``: a precomputed ``_unconfirmed_worker_key`` (the watchdog resolves its directory once, so
    the per-request check does no filesystem I/O; D4 R-D4.1)."""
    if key is None:
        key = _unconfirmed_worker_key(campaign_id, campaign_dir)
    with _UNCONFIRMED_WORKERS_LOCK:
        live = [t for t in _ACTIVE_UNCONFIRMED_WORKERS.get(key, []) if t.is_alive()]
        _ACTIVE_UNCONFIRMED_WORKERS[key] = live
        if live:
            return True
        if campaign_dir is not None:
            fallback_live = [
                t for t in _ACTIVE_UNCONFIRMED_WORKERS.get(str(campaign_id), []) if t.is_alive()
            ]
            _ACTIVE_UNCONFIRMED_WORKERS[str(campaign_id)] = fallback_live
            return len(fallback_live) > 0
        return False


def _inject_async_cancellation(worker: threading.Thread) -> bool:
    """Best-effort CPython async exception injection; never treated as confirmed stop by itself."""
    ident = worker.ident
    if ident is None or not worker.is_alive():
        return False
    if not hasattr(ctypes, "pythonapi") or not hasattr(ctypes.pythonapi, "PyThreadState_SetAsyncExc"):
        return False
    set_async_exc = ctypes.pythonapi.PyThreadState_SetAsyncExc
    set_async_exc.argtypes = [ctypes.c_ulong, ctypes.py_object]
    set_async_exc.restype = ctypes.c_int
    res = int(set_async_exc(ctypes.c_ulong(ident), ctypes.py_object(_WatchdogCancelledError)))
    if res > 1:
        set_async_exc(ctypes.c_ulong(ident), None)
        return False
    return res == 1


def _run_bounded_cleanup_step(
    step_fn: Callable[[], Any],
    deadline_mono: float,
    *,
    step_name: str,
) -> tuple[bool, Any, BaseException | None]:
    """Execute `step_fn` in a daemon helper thread bounded by `deadline_mono`.

    Returns `(completed_within_deadline, result, exception)`.
    """
    rem = deadline_mono - time.monotonic()
    if rem <= 0.0:
        return False, None, None
    step_done = threading.Event()
    step_box: dict[str, Any] = {}

    def _runner() -> None:
        try:
            step_box["result"] = step_fn()
        except BaseException as exc:  # noqa: BLE001
            step_box["error"] = exc
        finally:
            step_done.set()

    helper = threading.Thread(
        target=_runner,
        name=f"paper1-cleanup-{step_name}",
        daemon=True,
    )
    helper.start()
    finished = step_done.wait(timeout=max(0.0, deadline_mono - time.monotonic()))
    if not finished:
        return False, None, None
    return True, step_box.get("result"), step_box.get("error")


class WatchdogCancellationToken:
    """Cooperative and transport-level cancellation token bound to `BudgetWatchdog.run_with_timeout`."""

    def __init__(
        self,
        *,
        phase: str = "request",
        timeout_s: float = NOMINAL_REQUEST_TIMEOUT_S,
    ) -> None:
        self.phase = str(phase)
        self.timeout_s = float(timeout_s)
        self.cancel_event = threading.Event()
        self._lock = threading.Lock()
        self._cancel_callbacks: list[Callable[[], bool | None]] = []
        self._engine_abort_callbacks: list[Callable[[], bool]] = []
        self._engine_quiescent_callbacks: list[Callable[[], bool]] = []
        self.request_sent: bool = False
        self.engine_stopped_confirmed: bool = False
        self.cancel_callbacks_succeeded: bool = True
        self.cooperative_used: bool = False
        # D4 regression fix: set by BudgetWatchdog.interrupt_active_worker BEFORE cancel_event, so that a
        # cancellation it caused is told apart from a watchdog (budget) cancellation.
        self.interrupted: bool = False
        self.interrupt_signum: int | None = None

    def mark_cooperative_handler_bound(self) -> None:
        with self._lock:
            self.cooperative_used = True

    def has_registered_callbacks(self) -> bool:
        with self._lock:
            return bool(self._cancel_callbacks or self._engine_abort_callbacks)

    def is_cancelled(self) -> bool:
        with self._lock:
            self.cooperative_used = True
        return self.cancel_event.is_set()

    def check_cancelled(self, *, mark_cooperative: bool = True) -> None:
        if mark_cooperative:
            with self._lock:
                self.cooperative_used = True
        if self.cancel_event.is_set():
            raise _WatchdogCancelledError(f"operation cancelled by watchdog at phase={self.phase}")

    def wait_cancelled(self, seconds: float) -> bool:
        """Wait up to `seconds` for cancellation; return True if cancelled, False on normal timeout."""
        with self._lock:
            self.cooperative_used = True
        return bool(self.cancel_event.wait(timeout=max(0.0, float(seconds))))

    def wait(self, seconds: float) -> bool:
        """Wait up to `seconds`, raising `_WatchdogCancelledError` immediately if cancelled."""
        with self._lock:
            self.cooperative_used = True
        self.check_cancelled(mark_cooperative=False)
        if self.cancel_event.wait(timeout=max(0.0, float(seconds))):
            raise _WatchdogCancelledError(f"wait interrupted by watchdog at phase={self.phase}")
        self.check_cancelled(mark_cooperative=False)
        return False

    def register_cancel_callback(self, callback: Callable[[], bool | None]) -> None:
        call_now = False
        with self._lock:
            self.cooperative_used = True
            if self.cancel_event.is_set():
                call_now = True
            else:
                self._cancel_callbacks.append(callback)
        if call_now:
            try:
                res = callback()
                if res is False:
                    self.cancel_callbacks_succeeded = False
            except BaseException:  # noqa: BLE001
                self.cancel_callbacks_succeeded = False

    def register_engine_abort_callback(self, callback: Callable[[], bool | None]) -> None:
        with self._lock:
            self.cooperative_used = True
            self._engine_abort_callbacks.append(lambda: callback() is not False)

    def mark_request_sent(
        self,
        *,
        engine_abort_fn: Callable[[], bool] | None = None,
        engine_quiescent_fn: Callable[[], bool] | None = None,
    ) -> None:
        """Record that a request has crossed the wire to the server/engine.

        Once `request_sent` is True, client-side timeout or thread exit alone is NOT
        sufficient to mark `stop_confirmed = True`; engine abort or quiescence (or
        owned server process termination) must also be confirmed.
        """
        self.check_cancelled(mark_cooperative=False)
        with self._lock:
            self.request_sent = True
            if engine_abort_fn is not None:
                self.cooperative_used = True
                self._engine_abort_callbacks.append(engine_abort_fn)
            if engine_quiescent_fn is not None:
                self._engine_quiescent_callbacks.append(engine_quiescent_fn)

    def confirm_engine_stopped(self) -> None:
        with self._lock:
            self.engine_stopped_confirmed = True

    def trigger_cancel(self) -> bool:
        self.cancel_event.set()
        with self._lock:
            callbacks = list(self._cancel_callbacks)
            abort_cbs = list(self._engine_abort_callbacks)
        all_ok = True
        for cb in callbacks:
            try:
                res = cb()
                if res is False:
                    all_ok = False
            except BaseException:  # noqa: BLE001
                all_ok = False
        for abort_cb in abort_cbs:
            try:
                if bool(abort_cb()):
                    with self._lock:
                        self.engine_stopped_confirmed = True
            except BaseException:  # noqa: BLE001
                all_ok = False
        if not all_ok:
            self.cancel_callbacks_succeeded = False
        return self.cancel_callbacks_succeeded

    def verify_engine_quiescence(self) -> bool:
        with self._lock:
            if not self.request_sent:
                return True
            if self.engine_stopped_confirmed:
                return True
            quiescent_cbs = list(self._engine_quiescent_callbacks)
        if not quiescent_cbs:
            return False
        for q_cb in quiescent_cbs:
            try:
                if not bool(q_cb()):
                    return False
            except BaseException:  # noqa: BLE001
                return False
        with self._lock:
            self.engine_stopped_confirmed = True
        return True


def get_current_cancellation_token() -> WatchdogCancellationToken | None:
    """Return the active `WatchdogCancellationToken` for the current watchdog worker thread, if any."""
    tok = getattr(_WATCHDOG_TLS, "current_token", None)
    return tok if isinstance(tok, WatchdogCancellationToken) else None


def _inspect_cancel_token_param(
    fn: Callable[..., Any],
    *,
    prefix_arg_count: int = 0,
) -> tuple[bool, str | None]:
    """Inspect `fn` signature without invoking `fn`.

    Catches `(TypeError, ValueError)` ONLY around `inspect.signature(fn)`.
    """
    try:
        sig = inspect.signature(fn)
        params = list(sig.parameters.values())
    except (TypeError, ValueError):
        return False, None

    for p in params[prefix_arg_count + 1 :]:
        if p.name in ("cancel_token", "cancellation_token"):
            if p.kind is inspect.Parameter.POSITIONAL_ONLY:
                return True, None
            return False, p.name
    return False, None


def _call_with_optional_cancel_token(
    fn: Callable[..., Any],
    timeout_s: float,
    token: WatchdogCancellationToken,
) -> Any:
    pass_positional, token_kwarg = _inspect_cancel_token_param(fn, prefix_arg_count=0)
    if pass_positional:
        token.mark_cooperative_handler_bound()
        return fn(timeout_s, token)
    if token_kwarg is not None:
        token.mark_cooperative_handler_bound()
        return fn(timeout_s, **{token_kwarg: token})
    return fn(timeout_s)


def _wrap_stage_callback(
    cb: Callable[..., Any],
    *prefix_args: Any,
    coerce_dict: bool = False,
) -> Callable[..., Any]:
    pass_positional, token_kwarg = _inspect_cancel_token_param(
        cb,
        prefix_arg_count=len(prefix_args),
    )
    if pass_positional or token_kwarg is not None:
        def _with_token(timeout_s: float, cancel_token: WatchdogCancellationToken) -> Any:
            if pass_positional:
                raw = cb(*prefix_args, timeout_s, cancel_token)
            else:
                raw = cb(*prefix_args, timeout_s, **{token_kwarg: cancel_token})
            return dict(raw) if coerce_dict else raw

        return _with_token

    def _without_token(timeout_s: float) -> Any:
        raw = cb(*prefix_args, timeout_s)
        return dict(raw) if coerce_dict else raw

    return _without_token


class _DarwinProcBsdInfo(ctypes.Structure):
    _fields_ = [
        ("pbi_flags", ctypes.c_uint32),
        ("pbi_status", ctypes.c_uint32),
        ("pbi_xstatus", ctypes.c_uint32),
        ("pbi_pid", ctypes.c_uint32),
        ("pbi_ppid", ctypes.c_uint32),
        ("pbi_uid", ctypes.c_uint32),
        ("pbi_gid", ctypes.c_uint32),
        ("pbi_ruid", ctypes.c_uint32),
        ("pbi_rgid", ctypes.c_uint32),
        ("pbi_svuid", ctypes.c_uint32),
        ("pbi_svgid", ctypes.c_uint32),
        ("rfu_1", ctypes.c_uint32),
        ("pbi_comm", ctypes.c_char * 16),
        ("pbi_name", ctypes.c_char * 32),
        ("pbi_nfiles", ctypes.c_uint32),
        ("pbi_pgjobc", ctypes.c_uint32),
        ("pbi_e_tdev", ctypes.c_uint32),
        ("pbi_e_tpgid", ctypes.c_uint32),
        ("pbi_nice", ctypes.c_int32),
        ("pbi_start_tvsec", ctypes.c_uint64),
        ("pbi_start_tvusec", ctypes.c_uint64),
    ]


class _DarwinTimeval(ctypes.Structure):
    _fields_ = [("tv_sec", ctypes.c_long), ("tv_usec", ctypes.c_int)]


_DARWIN_LIBSYSTEM: ctypes.CDLL | None = None
if sys.platform == "darwin":
    with suppress(OSError):
        _DARWIN_LIBSYSTEM = ctypes.CDLL("/usr/lib/libSystem.B.dylib")


def _darwin_get_bsdinfo(pid: int) -> _DarwinProcBsdInfo | None:
    if _DARWIN_LIBSYSTEM is None or pid <= 0:
        return None
    info = _DarwinProcBsdInfo()
    with suppress(OSError, ValueError, ctypes.ArgumentError):
        ret = int(
            _DARWIN_LIBSYSTEM.proc_pidinfo(
                int(pid),
                3,  # PROC_PIDTBSDINFO
                ctypes.c_uint64(0),
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
        )
        if ret == ctypes.sizeof(info):
            return info
    return None


def _darwin_list_pgrp_pids(pgid: int) -> list[int] | None:
    if _DARWIN_LIBSYSTEM is None or pgid <= 0:
        return None
    with suppress(OSError, ValueError, ctypes.ArgumentError):
        nbytes = int(_DARWIN_LIBSYSTEM.proc_listpids(2, int(pgid), None, 0))  # PROC_PGRP_ONLY = 2
        if nbytes < 0:
            return None
        if nbytes == 0:
            return []
        count = max(64, nbytes // 4 + 16)
        buf = (ctypes.c_int * count)()
        ret = int(_DARWIN_LIBSYSTEM.proc_listpids(2, int(pgid), buf, ctypes.sizeof(buf)))
        if ret < 0:
            return None
        return [int(buf[i]) for i in range(max(0, ret // 4)) if int(buf[i]) > 0]
    return None


def _darwin_get_procargs_env(pid: int) -> dict[str, str] | None:
    if _DARWIN_LIBSYSTEM is None or pid <= 0:
        return None
    with suppress(OSError, ValueError, ctypes.ArgumentError, struct.error):
        mib = (ctypes.c_int * 3)(1, 49, int(pid))  # CTL_KERN = 1, KERN_PROCARGS2 = 49
        size = ctypes.c_size_t(0)
        if int(_DARWIN_LIBSYSTEM.sysctl(mib, 3, None, ctypes.byref(size), None, 0)) != 0 or size.value < 4:
            return None
        buf = ctypes.create_string_buffer(size.value)
        if int(_DARWIN_LIBSYSTEM.sysctl(mib, 3, buf, ctypes.byref(size), None, 0)) != 0 or size.value < 4:
            return None
        raw = buf.raw[: size.value]
        (argc,) = struct.unpack("<i", raw[:4])
        if argc < 0:
            return None
        idx = 4
        end = raw.find(b"\x00", idx)
        if end == -1:
            return None
        idx = end + 1
        while idx < len(raw) and raw[idx] == 0:
            idx += 1
        for _ in range(argc):
            end = raw.find(b"\x00", idx)
            if end == -1:
                return {}
            idx = end + 1
        env_map: dict[str, str] = {}
        while idx < len(raw):
            end = raw.find(b"\x00", idx)
            if end == -1 or end == idx:
                break
            item = raw[idx:end].decode("utf-8", errors="replace")
            if "=" in item:
                k, v = item.split("=", 1)
                env_map[k] = v
            idx = end + 1
        return env_map
    return None


def _get_host_boot_session_id() -> str:
    proc_stat = Path("/proc/stat")
    if proc_stat.is_file():
        with suppress(OSError, UnicodeDecodeError):
            for line in proc_stat.read_text(encoding="utf-8").splitlines():
                if line.startswith("btime "):
                    return f"linux_btime:{line.split()[1]}"
    if _DARWIN_LIBSYSTEM is not None:
        with suppress(OSError, ValueError, ctypes.ArgumentError):
            mib = (ctypes.c_int * 2)(1, 21)  # CTL_KERN = 1, KERN_BOOTTIME = 21
            tv = _DarwinTimeval()
            sz = ctypes.c_size_t(ctypes.sizeof(tv))
            if int(_DARWIN_LIBSYSTEM.sysctl(mib, 2, ctypes.byref(tv), ctypes.byref(sz), None, 0)) == 0:
                return f"darwin_boottime:{int(tv.tv_sec)}.{int(tv.tv_usec)}"
    return "host_monotonic_default"


def _resolve_clock_session_id(clock: Callable[[], float]) -> str:
    if clock is time.monotonic:
        return _get_host_boot_session_id()
    custom_id = getattr(clock, "session_id", None)
    if type(custom_id) is str and custom_id.strip():
        return custom_id.strip()
    return "custom_monotonic"


def _require_finite_number(
    value: object,
    *,
    field_name: str,
    allow_zero: bool = False,
) -> float:
    if type(value) is bool or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be a finite number, not {type(value).__name__}")
    fval = float(value)
    if not math.isfinite(fval):
        raise ValueError(f"{field_name} must be finite")
    if allow_zero:
        if fval < 0.0:
            raise ValueError(f"{field_name} must be >= 0")
    elif fval <= 0.0:
        raise BudgetExceededError(f"{field_name} must be > 0 (got {fval})")
    return fval


def _is_safe_rel_path(rel_path: object) -> bool:
    if type(rel_path) is not str or not rel_path.strip():
        return False
    if rel_path.startswith("/") or "\\" in rel_path:
        return False
    return ".." not in Path(rel_path).parts


def verify_release_manifest_payload(
    release_manifest: Mapping[str, Any] | Path,
    *,
    base_dir: Path | None = None,
) -> dict[str, Any]:
    """Validate a release manifest file or mapping against `paper1-nvidia-release-v1`."""
    resolved_base = base_dir
    if isinstance(release_manifest, Path):
        if release_manifest.is_symlink() or not release_manifest.is_file():
            raise ValueError(f"release manifest not found or non-regular: {release_manifest}")
        try:
            loaded = json.loads(release_manifest.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise ValueError(f"invalid release manifest JSON at {release_manifest}: {exc}") from exc
        if type(loaded) is not dict:
            raise ValueError(f"release manifest at {release_manifest} must be a JSON object")
        payload = dict(loaded)
        if resolved_base is None:
            resolved_base = release_manifest.resolve().parent
            if (resolved_base.parent.parent / "pyproject.toml").is_file():
                resolved_base = resolved_base.parent.parent
    elif isinstance(release_manifest, Mapping):
        payload = dict(release_manifest)
    else:
        raise ValueError("release_manifest must be a Mapping or Path")  # noqa: TRY004

    if payload.get("schema_version") != "paper1-nvidia-release-v1":
        raise ValueError("release_manifest schema_version must be 'paper1-nvidia-release-v1'")
    file_digests = payload.get("file_digests")
    if type(file_digests) is not dict or len(file_digests) == 0:
        raise ValueError("release_manifest file_digests must be a non-empty object")
    for rel_path, expected_sha in file_digests.items():
        if not _is_safe_rel_path(rel_path) or not is_sha256_hex(expected_sha):
            raise ValueError(f"invalid release_manifest file_digests entry for {rel_path!r}")
        if resolved_base is not None:
            candidate = resolved_base / str(rel_path)
            if not candidate.is_file():
                raise ValueError(f"release asset missing on disk: {candidate}")
            actual_sha = hashlib.sha256(candidate.read_bytes()).hexdigest()
            if actual_sha != expected_sha:
                raise ValueError(f"release asset digest mismatch for {rel_path}")
    if "workload_assets" in payload:
        workload_assets = payload.get("workload_assets")
        if type(workload_assets) is not dict:
            raise ValueError("release_manifest workload_assets must be an object")
        manifest_rel = workload_assets.get("manifest_path")
        expected_manifest_sha = workload_assets.get("manifest_sha256")
        if not _is_safe_rel_path(manifest_rel) or not is_sha256_hex(expected_manifest_sha):
            raise ValueError("invalid release_manifest workload_assets entry")
        if resolved_base is not None:
            manifest_file = resolved_base / str(manifest_rel)
            if not manifest_file.is_file():
                raise ValueError(f"release workload_assets manifest missing: {manifest_file}")
            if hashlib.sha256(manifest_file.read_bytes()).hexdigest() != expected_manifest_sha:
                raise ValueError("release workload_assets manifest digest mismatch")
    return payload


def _reap_direct_child_if_exited(pid: int) -> bool:
    if pid <= 0:
        return True
    with suppress(ChildProcessError, OSError):
        wpid, _status = os.waitpid(pid, os.WNOHANG)
        if wpid == pid:
            return True
    return False


def is_process_alive(pid: int) -> bool:
    """Return True iff `pid` exists in the OS process table and is not a terminated zombie."""
    if pid <= 0:
        return False
    if _reap_direct_child_if_exited(pid):
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass

    proc_stat = Path(f"/proc/{pid}/stat")
    if proc_stat.is_file():
        with suppress(OSError, UnicodeDecodeError, IndexError):
            raw_stat = proc_stat.read_text(encoding="utf-8")
            rparen = raw_stat.rfind(")")
            if rparen != -1:
                fields = raw_stat[rparen + 2 :].split()
                if fields:
                    if fields[0].upper().startswith("Z"):
                        _reap_direct_child_if_exited(pid)
                        return False
                    return True

    bsd_info = _darwin_get_bsdinfo(pid)
    if bsd_info is not None:
        if int(bsd_info.pbi_status) == 5:  # SZOMB on Darwin
            _reap_direct_child_if_exited(pid)
            return False
        return True
    if _DARWIN_LIBSYSTEM is not None:
        with suppress(OSError, ValueError, ctypes.ArgumentError):
            mib = (ctypes.c_int * 4)(1, 14, 1, int(pid))  # CTL_KERN, KERN_PROC, KERN_PROC_PID
            buf = ctypes.create_string_buffer(648)
            sz = ctypes.c_size_t(648)
            if int(_DARWIN_LIBSYSTEM.sysctl(mib, 4, buf, ctypes.byref(sz), None, 0)) == 0:
                if sz.value == 0:
                    return False
                if sz.value >= 40 and int(buf.raw[36]) == 5:  # kp_proc.p_stat == SZOMB
                    _reap_direct_child_if_exited(pid)
                    return False

    with suppress(OSError, subprocess.SubprocessError):
        res = subprocess.run(
            ["ps", "-o", "state=", "-p", str(pid)],
            capture_output=True,
            text=True,
            check=False,
            timeout=2.0,
        )
        if res.returncode == 0 and res.stdout.strip():
            state_str = res.stdout.strip().upper()
            if state_str.startswith("Z"):
                _reap_direct_child_if_exited(pid)
                return False
            return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def get_process_pgid(pid: int) -> int | None:
    """Return the kernel process group ID (`pgid`) for `pid`, or `None` if not running."""
    if pid <= 0:
        return None
    try:
        return int(os.getpgid(pid))
    except (ProcessLookupError, PermissionError, OSError):
        return None


def get_process_group_members(pgid: int) -> list[int]:
    """Return all live non-zombie PIDs currently belonging to process group `pgid`."""
    if pgid <= 0:
        return []
    members: set[int] = set()
    darwin_pids = _darwin_list_pgrp_pids(pgid)
    if darwin_pids is not None:
        for p in darwin_pids:
            if is_process_alive(p) and get_process_pgid(p) == pgid:
                members.add(int(p))
        return sorted(members)

    proc_root = Path("/proc")
    if proc_root.is_dir():
        with suppress(OSError):
            for entry in proc_root.iterdir():
                if not entry.name.isdigit():
                    continue
                p = int(entry.name)
                stat_file = entry / "stat"
                with suppress(OSError, UnicodeDecodeError, ValueError, IndexError):
                    raw_stat = stat_file.read_text(encoding="utf-8")
                    rparen = raw_stat.rfind(")")
                    if rparen != -1:
                        fields = raw_stat[rparen + 2 :].split()
                        if (
                            len(fields) >= 3
                            and int(fields[2]) == pgid
                            and not fields[0].upper().startswith("Z")
                            and is_process_alive(p)
                        ):
                            members.add(p)
        return sorted(members)

    with suppress(OSError, subprocess.SubprocessError):
        res = subprocess.run(
            ["ps", "-A", "-o", "pid=,pgid=,state="],
            capture_output=True,
            text=True,
            check=False,
            timeout=2.0,
        )
        if res.returncode == 0:
            for raw_line in res.stdout.splitlines():
                parts = raw_line.split()
                if len(parts) < 3:
                    continue
                with suppress(ValueError):
                    p = int(parts[0])
                    line_pgid = int(parts[1])
                    if line_pgid == pgid and not parts[2].upper().startswith("Z") and is_process_alive(p):
                        members.add(p)
    return sorted(members)


def get_process_environ(pid: int) -> dict[str, str] | None:
    """Return process environment key-values for `pid` when readable from the OS kernel."""
    if pid <= 0 or not is_process_alive(pid):
        return None
    proc_env = Path(f"/proc/{pid}/environ")
    if proc_env.is_file():
        with suppress(OSError):
            raw = proc_env.read_bytes()
            env_map: dict[str, str] = {}
            for item_bytes in raw.split(b"\x00"):
                if not item_bytes:
                    continue
                item = item_bytes.decode("utf-8", errors="replace")
                if "=" in item:
                    k, v = item.split("=", 1)
                    env_map[k] = v
            return env_map
    darwin_env = _darwin_get_procargs_env(pid)
    if darwin_env is not None:
        return darwin_env
    return None


def is_process_group_alive(pid: int, pgid: int | None) -> bool:
    """Return True if either the leader `pid` or any non-zombie member of `pgid` is alive."""
    if is_process_alive(pid):
        return True
    if pgid is None or pgid <= 0:
        return False
    with suppress(OSError):
        if pgid == os.getpgid(os.getpid()):
            return False
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    members = get_process_group_members(pgid)
    if members:
        return True
    return not (_DARWIN_LIBSYSTEM is not None or Path("/proc").is_dir())


def get_process_start_identity(pid: int) -> str | None:
    """Return an OS-level process start-time fingerprint for `pid` to detect PID reuse."""
    if pid <= 0 or not is_process_alive(pid):
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except PermissionError:
        pass
    parts: list[str] = []
    proc_stat = Path(f"/proc/{pid}/stat")
    if proc_stat.is_file():
        with suppress(OSError, UnicodeDecodeError, IndexError):
            raw_stat = proc_stat.read_text(encoding="utf-8")
            rparen = raw_stat.rfind(")")
            if rparen != -1:
                fields = raw_stat[rparen + 2 :].split()
                if len(fields) >= 20:
                    parts.append(f"proc_starttime:{fields[19]}")
    bsd_info = _darwin_get_bsdinfo(pid)
    if bsd_info is not None:
        parts.append(
            f"bsd_start:{int(bsd_info.pbi_start_tvsec)}.{int(bsd_info.pbi_start_tvusec):06d}"
        )
    if not parts:
        with suppress(OSError, subprocess.SubprocessError):
            res = subprocess.run(
                ["ps", "-o", "lstart=", "-p", str(pid)],
                capture_output=True,
                text=True,
                check=False,
                timeout=2.0,
            )
            if res.returncode == 0 and res.stdout.strip():
                parts.append(f"lstart:{res.stdout.strip()}")
    if not parts:
        return None
    return "|".join(parts)


@dataclass(frozen=True, slots=True)
class OwnedProcessHandle:
    pid: int
    pgid: int
    campaign_id: str
    role: str
    start_identity: str
    ownership_token: str
    argv: tuple[str, ...]


class BudgetWatchdog:
    """Monotonic campaign time and upper-estimate USD watchdog persisted across resumes."""

    def __init__(
        self,
        *,
        campaign_id: str,
        campaign_dir: Path,
        authorization_sha256: str,
        max_seconds: float,
        max_usd: float,
        hourly_rate_usd: float = 1.99,
        billing_quantum_seconds: float = 1.0,
        storage_reserve_usd: float = 0.0,
        clock: Callable[[], float] = time.monotonic,
        cancel_grace_s: float | None = None,
    ) -> None:
        self.campaign_id = validate_campaign_id(campaign_id)
        self.campaign_dir = Path(campaign_dir)
        # D4 R-D4.1 (fix round 1, I2): resolved once here, never on the request path
        self._unconfirmed_key = _unconfirmed_worker_key(self.campaign_id, self.campaign_dir)
        self.authorization_sha256 = require_sha256_hex(
            authorization_sha256,
            field_name="authorization_sha256",
        )
        self.max_seconds = _require_finite_number(max_seconds, field_name="max_seconds", allow_zero=False)
        self.max_usd = _require_finite_number(max_usd, field_name="max_usd", allow_zero=False)
        self.hourly_rate_usd = _require_finite_number(
            hourly_rate_usd,
            field_name="hourly_rate_usd",
            allow_zero=False,
        )
        self.billing_quantum_seconds = _require_finite_number(
            billing_quantum_seconds,
            field_name="billing_quantum_seconds",
            allow_zero=True,
        )
        self.storage_reserve_usd = _require_finite_number(
            storage_reserve_usd,
            field_name="storage_reserve_usd",
            allow_zero=True,
        )
        self._cancel_grace_s: float | None = (
            _require_finite_number(
                cancel_grace_s,
                field_name="cancel_grace_s",
                allow_zero=False,
            )
            if cancel_grace_s is not None
            else None
        )
        if self.storage_reserve_usd >= self.max_usd:
            raise BudgetExceededError(
                f"storage_reserve_usd ({self.storage_reserve_usd}) meets or exceeds max_usd ({self.max_usd})"
            )
        self._clock = clock
        self._clock_session_id = _resolve_clock_session_id(clock)
        self._last_clock = _require_finite_number(
            self._clock(),
            field_name="clock_initial",
            allow_zero=True,
        )
        self.phase_checks: dict[str, int] = {
            "startup": 0,
            "warmup": 0,
            "drain": 0,
            "dispatch": 0,
            "await": 0,
            "stage_boundary": 0,
        }
        self.stop_confirmed: bool = True
        self.engine_quiescence_confirmed: bool = True
        self.unsafe_unconfirmed_stop: bool = False
        self.unconfirmed_stop_reason: str | None = None
        # Ruling R18 on run-limits L9: every unsafe stop gets its own identity when it is marked; a
        # resolution record binds to it. Persisted next to unconfirmed_stop_reason, cleared with the flags.
        self.unconfirmed_stop_id: str | None = None
        # Run-limits record L8.3: a finished stage found over its cap only at the final check keeps its
        # result; the overrun is recorded here, under this authorization (``record_budget_overrun``).
        self.budget_overrun: dict[str, Any] | None = None
        self._lock = threading.RLock()
        # (start_ns, duration_ns) of each persist() call, drained per run (diagnostic evidence only)
        self._persist_timings: list[tuple[int, int]] = []
        self._persist_timings_dropped = 0
        self._persist_timings_lock = threading.Lock()
        # D4 (signed note 2026-11-28, §3.2): the snapshot of the last completed write (persist_now's result)
        self._last_written_snapshot: dict[str, object] | None = None
        # D4 regression fix (2026-11-30): the workers of run_with_timeout calls still running, outermost
        # first. Before, one slot held the LAST one, so an interrupt waited on the innermost (per-request)
        # worker, not on the run's. An entry leaves when its worker ends, or when the watchdog abandons a
        # timed-out worker. Memory only, under its own lock (no file I/O under it).
        self._active_workers: list[tuple[Any, ...]] = []
        self._active_workers_lock = threading.Lock()
        # (signum or None, ident of the interrupting thread) while an interrupted run's workers still run
        self._pending_interrupt: tuple[int | None, int] | None = None
        self._closed = False
        self.cumulative_elapsed_seconds = self._load_persisted_elapsed_seconds(
            recover_uncheckpointed=True
        )
        self._init_authorization_scope()
        self._start_writer()

    def _start_writer(self) -> None:
        """D4 §3.2: one ``paper1-budget-writer`` daemon thread per watchdog, started with it.

        The thread reaches the watchdog only through a weak reference, so a watchdog nobody holds is
        collected and its thread stopped (no final write: nothing was asked of it)."""
        method_ref = weakref.WeakMethod(self._write_once)

        def write_once() -> None:
            method = method_ref()
            if method is not None:
                method()

        writer = BudgetRecordWriter(write_once, clock=time.perf_counter_ns, name="paper1-budget-writer")
        self._writer = writer
        writer.start()
        # Never blocks (fix round 1, M1): the GC may run this on the writer thread while it holds _cond.
        weakref.finalize(self, writer.request_stop_nowait)

    def _init_authorization_scope(self) -> None:
        """Signed budget-scope note (2026-11-23), B1/B3: each authorization's cap counts only the time
        spent under that authorization; the campaign cumulative is still recorded.

        ``by_authorization`` in budget-usage.json holds each authorization's elapsed seconds. A file
        written before the note has no such block and is read as "all of the cumulative belongs to the
        authorization it names" (unchanged meaning for that authorization). Uncheckpointed time recovered
        at restart belongs to the authorization that was running, i.e. the one the file names."""
        persisted_cum = 0.0
        file_sha: str | None = None
        file_rate: float | None = None
        file_quantum = 0.0
        file_reserve = 0.0
        block: dict[str, Any] = {}
        if self.usage_path.is_file() and not self.usage_path.is_symlink():
            with suppress(OSError, ValueError):
                loaded = json.loads(self.usage_path.read_text(encoding="utf-8"))
                if type(loaded) is dict:
                    persisted_cum = float(loaded.get("cumulative_elapsed_seconds") or 0.0)
                    file_sha = loaded.get("authorization_sha256")
                    def _num(key: str) -> float | None:
                        value = loaded.get(key)
                        ok = type(value) in (int, float) and math.isfinite(value) and value >= 0
                        return float(value) if ok else None

                    file_rate = _num("hourly_rate_usd") or None  # a zero rate is no rate
                    file_quantum = _num("billing_quantum_seconds") or 0.0
                    file_reserve = _num("storage_reserve_usd") or 0.0
                    raw_block = loaded.get("by_authorization")
                    if type(raw_block) is dict:
                        block = {
                            str(k): dict(v) for k, v in raw_block.items()
                            if type(v) is dict and type(v.get("elapsed_seconds")) in (int, float)
                        }
                    elif file_sha:
                        block = {str(file_sha): {"elapsed_seconds": persisted_cum}}
        recovered_delta = max(0.0, self.cumulative_elapsed_seconds - persisted_cum)
        if file_sha and recovered_delta > 0.0:
            entry = block.setdefault(str(file_sha), {"elapsed_seconds": 0.0})
            entry["elapsed_seconds"] = float(entry["elapsed_seconds"]) + recovered_delta
            if file_rate is not None:
                # Run-limits record L8.4: the recovered seconds are billed too. Before, the entry kept
                # the USD of its last persist (rental 1, ``3cf2a43c…``: 3767 s at 0.0006 USD).
                elapsed = float(entry["elapsed_seconds"])
                billed = elapsed
                if file_quantum > 0.0 and elapsed > 0.0:
                    billed = math.ceil((elapsed - 1e-12) / file_quantum) * file_quantum
                entry["estimated_usd"] = round(file_reserve + file_rate * (max(0.0, billed) / 3600.0), 6)
        own = block.pop(self.authorization_sha256, None)
        self._authorization_base_elapsed = float(own["elapsed_seconds"]) if own else 0.0
        if own and type(own.get("budget_overrun")) is dict:
            self.budget_overrun = dict(own["budget_overrun"])  # L8.3: an overrun on record stays on record
        self._campaign_base_elapsed = float(self.cumulative_elapsed_seconds)
        self._other_authorizations = block

    @property
    def authorization_elapsed_seconds(self) -> float:
        """Seconds spent under this watchdog's authorization (B1): the persisted share plus what ran
        since this watchdog loaded the campaign cumulative."""
        base = getattr(self, "_authorization_base_elapsed", None)
        if base is None:
            return float(self.cumulative_elapsed_seconds)
        return max(0.0, base + float(self.cumulative_elapsed_seconds) - self._campaign_base_elapsed)

    @property
    def authorization_estimated_usd(self) -> float:
        return self.estimate_usd(self.authorization_elapsed_seconds)

    def _authorization_remaining_seconds(self) -> float:
        used = self.authorization_elapsed_seconds
        return min(self.max_seconds - used, self.max_affordable_seconds() - used)

    @property
    def usage_path(self) -> Path:
        return self.campaign_dir / "manifest" / "budget-usage.json"

    @property
    def ledger_path(self) -> Path:
        return self.campaign_dir / "manifest" / "campaign-ledger.json"

    @property
    def lock_path(self) -> Path:
        return self.campaign_dir / "manifest" / "launcher.lock.json"

    def mark_unconfirmed_stop(
        self,
        reason: str,
        *,
        worker_stopped: bool = False,
        engine_quiescent: bool = False,
    ) -> None:
        """Mark the watchdog as having an unconfirmed stop (worker still alive or server still busy)."""
        with self._lock:
            was_unsafe = bool(self.unsafe_unconfirmed_stop)
            self.stop_confirmed = bool(worker_stopped and engine_quiescent)
            self.engine_quiescence_confirmed = bool(engine_quiescent)
            self.unsafe_unconfirmed_stop = not self.stop_confirmed
            self.unconfirmed_stop_reason = None if self.stop_confirmed else str(reason)
            if self.stop_confirmed:
                self.unconfirmed_stop_id = None
            elif not (was_unsafe and self.unconfirmed_stop_id):
                # A new stop (R18). A re-mark of the stop already open (CLEANUP_IN_PROGRESS, then the
                # final reason) keeps its id.
                self.unconfirmed_stop_id = uuid.uuid4().hex

    def _quarantine_lock_if_present(
        self,
        saved_lock: Mapping[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Persist `unsafe_unconfirmed_stop = True` into `launcher.lock.json` before/after cleanup.

        D4 (note 2026-11-28 §2.2, Q4): the watchdog lock only for reading the flags (memory); the file I/O
        runs outside it, serialized with the clear below by ``_LAUNCHER_LOCK_QUARANTINE_IO_LOCK``."""
        with self._lock:
            quiescence_confirmed = bool(self.engine_quiescence_confirmed)
            stop_reason = self.unconfirmed_stop_reason
        with _LAUNCHER_LOCK_QUARANTINE_IO_LOCK:
            target_payload: dict[str, Any] | None = None
            if self.lock_path.is_file() and not self.lock_path.is_symlink():
                with suppress(OSError, ValueError):
                    loaded = json.loads(self.lock_path.read_text(encoding="utf-8"))
                    if type(loaded) is dict:
                        target_payload = dict(loaded)
            if target_payload is None and saved_lock is not None:
                target_payload = dict(saved_lock)
            if target_payload is None:
                return None
            snapshot_before = dict(target_payload) if saved_lock is None else dict(saved_lock)
            target_payload["stop_confirmed"] = False
            target_payload["engine_quiescence_confirmed"] = quiescence_confirmed
            target_payload["unsafe_unconfirmed_stop"] = True
            target_payload["unconfirmed_stop_reason"] = stop_reason
            with suppress(OSError):
                _write_atomic_json(self.lock_path, target_payload)
            return snapshot_before

    def _clear_lock_quarantine_if_present(
        self,
        saved_lock: Mapping[str, Any] | None = None,
    ) -> None:
        """Clear pre-cleanup quarantine markers on `launcher.lock.json` once stop is confirmed. File I/O only,
        outside the watchdog lock (D4 note §2.2, Q4)."""
        with _LAUNCHER_LOCK_QUARANTINE_IO_LOCK:
            if not self.lock_path.is_file() or self.lock_path.is_symlink():
                return
            with suppress(OSError, ValueError):
                loaded = json.loads(self.lock_path.read_text(encoding="utf-8"))
                if type(loaded) is dict:
                    if saved_lock is not None and "unsafe_unconfirmed_stop" not in saved_lock:
                        loaded.pop("unsafe_unconfirmed_stop", None)
                        loaded.pop("stop_confirmed", None)
                        loaded.pop("engine_quiescence_confirmed", None)
                        loaded.pop("unconfirmed_stop_reason", None)
                    else:
                        loaded["stop_confirmed"] = True
                        loaded["engine_quiescence_confirmed"] = True
                        loaded["unsafe_unconfirmed_stop"] = False
                        loaded["unconfirmed_stop_reason"] = None
                    _write_atomic_json(self.lock_path, loaded)

    def accept_unconfirmed_stop_resolution(self) -> None:
        """U7 of the signed unconfirmed-stop note: the caller has verified a resolution record (no process
        references the campaign, no GPU compute process, the vLLM port closed), so the earlier stop is
        confirmed from here on. The record itself keeps the original reason."""
        with self._lock:
            self.stop_confirmed = True
            self.engine_quiescence_confirmed = True
            self.unsafe_unconfirmed_stop = False
            self.unconfirmed_stop_reason = None
            self.unconfirmed_stop_id = None
        self.persist_now()

    def require_stop_confirmed(self, phase: str) -> None:
        """Fail closed if a previous timeout/stop was never confirmed stopped."""
        with self._lock:
            if (
                self.unsafe_unconfirmed_stop
                or not self.stop_confirmed
                or not self.engine_quiescence_confirmed
                or _has_active_unconfirmed_workers(
                    self.campaign_id, self.campaign_dir, key=getattr(self, "_unconfirmed_key", None)
                )
            ):
                if not self.unsafe_unconfirmed_stop:
                    self.unconfirmed_stop_id = uuid.uuid4().hex  # R18: a stop first marked here
                self.stop_confirmed = False
                self.unsafe_unconfirmed_stop = True
                if not self.unconfirmed_stop_reason:
                    self.unconfirmed_stop_reason = f"UNCONFIRMED_STOP_ACTIVE_AT_{phase.upper()}"
                raise UnconfirmedStopError(
                    f"campaign {self.campaign_id} has an unconfirmed stop state at phase={phase} "
                    f"({self.unconfirmed_stop_reason}); refusing to proceed or resume while previous "
                    "work or in-flight server request is not confirmed stopped",
                    stop_confirmed=False,
                    engine_quiescence_confirmed=self.engine_quiescence_confirmed,
                    unsafe_unconfirmed_stop=True,
                    unconfirmed_stop_reason=self.unconfirmed_stop_reason,
                )

    def bind_clock(self, clock: Callable[[], float]) -> None:
        """Bind a new clock callable while preserving or recovering uncheckpointed elapsed time."""
        with self._lock:
            self._clock = clock
            self._clock_session_id = _resolve_clock_session_id(clock)
            self._last_clock = _require_finite_number(
                self._clock(),
                field_name="clock_initial",
                allow_zero=True,
            )
            self.cumulative_elapsed_seconds = max(
                self.cumulative_elapsed_seconds,
                self._load_persisted_elapsed_seconds(recover_uncheckpointed=True),
            )

    def _read_ledger_once_per_version(self) -> Any:
        """The parsed campaign ledger, re-read only when the file changed.

        ``persist`` runs for every request (dispatch and completion). The ledger holds the
        authorised manifest with every frozen schedule (hundreds of kilobytes and more), and
        parsing it holds the interpreter lock, which delays the requests that wait for their
        scheduled send time. The ledger is replaced atomically at run boundaries, so (inode,
        size, mtime) identifies its version; the parsed value is only read by the caller.
        """
        st = os.stat(self.ledger_path)
        version = (st.st_ino, st.st_size, st.st_mtime_ns)
        cached = getattr(self, "_ledger_cache", None)
        if cached is not None and cached[0] == version:
            return cached[1]
        ledger = json.loads(self.ledger_path.read_text(encoding="utf-8"))
        self._ledger_cache = (version, ledger)
        return ledger

    def _load_persisted_elapsed_seconds(self, *, recover_uncheckpointed: bool = False) -> float:
        usage_elapsed: float | None = None
        usage_last_clock: float | None = None
        usage_session_id: str | None = None
        usage_unconfirmed: bool | None = None
        usage_payload: dict[str, Any] | None = None
        if self.usage_path.exists() or self.usage_path.is_symlink():
            if self.usage_path.is_symlink() or not self.usage_path.is_file():
                raise ValueError(f"corrupted or non-regular budget-usage.json at {self.usage_path}")
            try:
                loaded = json.loads(self.usage_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, ValueError) as exc:
                raise ValueError(f"corrupted budget-usage.json at {self.usage_path}: {exc}") from exc
            if type(loaded) is not dict:
                raise ValueError(f"corrupted budget-usage.json at {self.usage_path}: must be a JSON object")
            usage_payload = loaded
            if loaded.get("schema_version") != BUDGET_USAGE_SCHEMA_V2:
                raise ValueError(f"corrupted budget-usage.json at {self.usage_path}: invalid schema_version")
            if loaded.get("campaign_id") != self.campaign_id:
                raise ValueError(f"corrupted budget-usage.json at {self.usage_path}: campaign_id mismatch")
            require_sha256_hex(
                loaded.get("authorization_sha256"),
                field_name="budget-usage.authorization_sha256",
            )
            usage_elapsed = _require_finite_number(
                loaded.get("cumulative_elapsed_seconds"),
                field_name="cumulative_elapsed_seconds",
                allow_zero=True,
            )
            _require_finite_number(
                loaded.get("billed_seconds", usage_elapsed),
                field_name="billed_seconds",
                allow_zero=True,
            )
            _require_finite_number(
                loaded.get("cumulative_estimated_usd", 0.0),
                field_name="cumulative_estimated_usd",
                allow_zero=True,
            )
            if "last_clock_reading" not in loaded or "clock_session_id" not in loaded:
                raise ValueError(
                    f"missing clock_session_id or last_clock_reading in {self.usage_path}; "
                    "cannot verify uncheckpointed elapsed time across restart"
                )
            usage_last_clock = _require_finite_number(
                loaded.get("last_clock_reading"),
                field_name="budget-usage.last_clock_reading",
                allow_zero=True,
            )
            raw_sess = loaded.get("clock_session_id")
            if type(raw_sess) is not str or not raw_sess.strip():
                raise ValueError(f"invalid clock_session_id in {self.usage_path}")
            usage_session_id = raw_sess.strip()
            raw_phases = loaded.get("phase_checks")
            if raw_phases is not None:
                if type(raw_phases) is not dict:
                    raise ValueError(f"corrupted phase_checks in {self.usage_path}")
                with self._lock:  # D4: the reload may run on the writer thread; memory only under the lock
                    for k, v in raw_phases.items():
                        if k in self.phase_checks:
                            if type(v) is not int or v < 0:
                                raise ValueError(f"corrupted phase_checks[{k!r}] in {self.usage_path}")
                            self.phase_checks[k] = max(self.phase_checks[k], v)
            usage_unconfirmed = (
                bool(loaded.get("unsafe_unconfirmed_stop", False))
                or (loaded.get("stop_confirmed") is False)
                or (loaded.get("engine_quiescence_confirmed") is False)
            )
            if usage_unconfirmed and recover_uncheckpointed:
                with self._lock:
                    self.stop_confirmed = bool(loaded.get("stop_confirmed", False))
                    self.engine_quiescence_confirmed = bool(loaded.get("engine_quiescence_confirmed", True))
                    self.unsafe_unconfirmed_stop = True
                    self.unconfirmed_stop_reason = str(
                        loaded.get("unconfirmed_stop_reason") or "UNCONFIRMED_STOP_PERSISTED"
                    )
                    raw_id = loaded.get("unconfirmed_stop_id")
                    self.unconfirmed_stop_id = raw_id if type(raw_id) is str and raw_id else None

        ledger_elapsed: float | None = None
        ledger_last_clock: float | None = None
        ledger_session_id: str | None = None
        ledger_has_history = False
        ledger_unconfirmed = False
        if self.ledger_path.exists() or self.ledger_path.is_symlink():
            if self.ledger_path.is_symlink() or not self.ledger_path.is_file():
                raise ValueError(f"corrupted or non-regular campaign-ledger.json at {self.ledger_path}")
            try:
                ledger = self._read_ledger_once_per_version()
            except (OSError, UnicodeDecodeError, ValueError) as exc:
                raise ValueError(f"corrupted campaign-ledger.json at {self.ledger_path}: {exc}") from exc
            if type(ledger) is not dict:
                raise ValueError(f"corrupted campaign-ledger.json at {self.ledger_path}: must be a JSON object")
            runs_block = ledger.get("runs")
            if runs_block is not None:
                if type(runs_block) is not dict:
                    raise ValueError(f"corrupted runs mapping in campaign-ledger.json at {self.ledger_path}")
                for r_entry in runs_block.values():
                    if type(r_entry) is dict and r_entry.get("status") != "PLANNED_NOT_STARTED":
                        ledger_has_history = True
                        break
            if ledger.get("state") in {"COLLECTING", "PARTIAL", "CAPTURE_COMPLETE", "FAILED", "COPY_VERIFIED"}:
                ledger_has_history = True
            ledger_unconfirmed = (
                bool(ledger.get("unsafe_unconfirmed_stop", False))
                or (ledger.get("stop_confirmed") is False)
                or (ledger.get("engine_quiescence_confirmed") is False)
            )
            budget_block = ledger.get("budget_usage")
            if budget_block is not None:
                ledger_has_history = True
                if type(budget_block) is not dict:
                    raise ValueError(f"corrupted budget_usage in campaign-ledger.json at {self.ledger_path}")
                if budget_block.get("campaign_id") not in {None, self.campaign_id}:
                    raise ValueError(
                        f"corrupted budget_usage.campaign_id in campaign-ledger.json at {self.ledger_path}"
                    )
                ledger_elapsed = _require_finite_number(
                    budget_block.get("cumulative_elapsed_seconds"),
                    field_name="ledger.budget_usage.cumulative_elapsed_seconds",
                    allow_zero=True,
                )
                if "last_clock_reading" in budget_block:
                    ledger_last_clock = _require_finite_number(
                        budget_block.get("last_clock_reading"),
                        field_name="ledger.budget_usage.last_clock_reading",
                        allow_zero=True,
                    )
                if "clock_session_id" in budget_block:
                    raw_lsess = budget_block.get("clock_session_id")
                    if type(raw_lsess) is not str or not raw_lsess.strip():
                        raise ValueError(f"invalid ledger clock_session_id in {self.ledger_path}")
                    ledger_session_id = raw_lsess.strip()
                if (
                    bool(budget_block.get("unsafe_unconfirmed_stop", False))
                    or (budget_block.get("stop_confirmed") is False)
                    or (budget_block.get("engine_quiescence_confirmed") is False)
                ):
                    ledger_unconfirmed = True
            elif ledger_has_history:
                raise ValueError(
                    f"missing budget_usage in campaign-ledger.json at {self.ledger_path} after campaign runs started"
                )
            if ledger_unconfirmed:
                # Signed note 2026-11-21 (U4, U7): the ledger keeps the flag as history; a valid
                # resolution record proves the stop, so it no longer quarantines this watchdog.
                # Run-limits record L9: valid only for the stop it resolves. An unconfirmed flag in
                # budget-usage.json must name that same stop, else it is a new one and stays quarantined.
                from paper1.nvidia_campaign import valid_unconfirmed_stop_resolution

                if type(ledger) is dict and valid_unconfirmed_stop_resolution(
                    self.campaign_dir, self.campaign_id, ledger,
                    usage=usage_payload if usage_unconfirmed else None,
                ):
                    ledger_unconfirmed = False
            if ledger_unconfirmed:
                if usage_unconfirmed is False:
                    raise ValueError(
                        f"budget-usage.json claims clean stop while campaign-ledger.json at {self.ledger_path} "
                        "records unsafe_unconfirmed_stop"
                    )
                with self._lock:  # D4: memory only (the reload may run on the writer thread)
                    self.stop_confirmed = False
                    self.engine_quiescence_confirmed = bool(
                        ledger.get(
                            "engine_quiescence_confirmed",
                            (budget_block or {}).get("engine_quiescence_confirmed", False)
                            if type(budget_block) is dict
                            else False,
                        )
                    )
                    # Final review I3 (L9, ruling R18): a watchdog already unsafe with a stop id (loaded from
                    # budget-usage.json, or marked in this process) keeps that stop. The ledger may still name
                    # an older stop that has a valid record; taking its reason and id here would turn the new
                    # stop into the resolved one, and the old record would then validate it.
                    keep_own = bool(self.unsafe_unconfirmed_stop and self.unconfirmed_stop_id)
                    self.unsafe_unconfirmed_stop = True
                    if not keep_own:
                        self.unconfirmed_stop_reason = str(
                            ledger.get("unconfirmed_stop_reason")
                            or (budget_block.get("unconfirmed_stop_reason") if type(budget_block) is dict else None)
                            or "UNCONFIRMED_STOP_IN_LEDGER"
                        )
                        raw_id = ledger.get("unconfirmed_stop_id") or (
                            budget_block.get("unconfirmed_stop_id") if type(budget_block) is dict else None)
                        self.unconfirmed_stop_id = raw_id if type(raw_id) is str and raw_id else None

        if ledger_has_history and usage_elapsed is None:
            raise ValueError(
                f"missing budget-usage.json at {self.usage_path} when campaign-ledger.json records prior usage"
            )
        if (
            ledger_elapsed is not None
            and usage_elapsed is not None
            and usage_elapsed + 1e-6 < ledger_elapsed
        ):
            raise ValueError(
                f"budget-usage.json cumulative_elapsed_seconds ({usage_elapsed}) is smaller than "
                f"campaign-ledger.json ({ledger_elapsed})"
            )
        if (
            ledger_last_clock is not None
            and usage_last_clock is not None
            and usage_last_clock + 1e-6 < ledger_last_clock
        ):
            raise ValueError(
                f"budget-usage.json last_clock_reading ({usage_last_clock}) is older than "
                f"campaign-ledger.json ({ledger_last_clock})"
            )

        base_elapsed = max(usage_elapsed or 0.0, ledger_elapsed or 0.0)
        if not recover_uncheckpointed or (usage_elapsed is None and ledger_elapsed is None):
            return base_elapsed

        persisted_session = usage_session_id or ledger_session_id
        persisted_clock = (
            max(usage_last_clock, ledger_last_clock)
            if (usage_last_clock is not None and ledger_last_clock is not None)
            else (usage_last_clock if usage_last_clock is not None else ledger_last_clock)
        )
        if persisted_session is None or persisted_clock is None:
            raise ValueError(
                "missing persisted clock_session_id or last_clock_reading; cannot verify uncheckpointed elapsed time"
            )
        if persisted_session != self._clock_session_id:
            raise ValueError(
                f"clock session changed across restart ({persisted_session!r} -> {self._clock_session_id!r}); "
                "failing closed because uncheckpointed elapsed time cannot be verified"
            )
        if self._last_clock + 1e-6 < persisted_clock:
            raise ValueError(
                f"clock reading rolled backwards across restart (persisted={persisted_clock}, "
                f"current={self._last_clock}); failing closed"
            )
        uncheckpointed_delta = max(0.0, self._last_clock - persisted_clock)
        recovered_total = base_elapsed + uncheckpointed_delta
        return recovered_total

    def billed_seconds(self, elapsed_s: float | None = None) -> float:
        target = self.cumulative_elapsed_seconds if elapsed_s is None else float(elapsed_s)
        if target <= 0.0:
            return 0.0
        if self.billing_quantum_seconds > 0.0:
            quanta = math.ceil((target - 1e-12) / self.billing_quantum_seconds)
            return float(quanta) * self.billing_quantum_seconds
        return target

    def estimate_usd(self, elapsed_s: float | None = None) -> float:
        billed_s = self.billed_seconds(elapsed_s)
        return self.storage_reserve_usd + self.hourly_rate_usd * (billed_s / 3600.0)

    @property
    def cumulative_estimated_usd(self) -> float:
        return self.estimate_usd(self.cumulative_elapsed_seconds)

    def max_affordable_seconds(self) -> float:
        rem_usd_total = self.max_usd - self.storage_reserve_usd
        if rem_usd_total <= 0.0:
            return 0.0
        raw_seconds = (rem_usd_total / self.hourly_rate_usd) * 3600.0
        if self.billing_quantum_seconds > 0.0:
            whole_quanta = math.floor((raw_seconds + 1e-12) / self.billing_quantum_seconds)
            return float(whole_quanta) * self.billing_quantum_seconds
        return raw_seconds

    def remaining_seconds(self) -> float:
        with self._lock:
            self.sync_clock()
            return max(0.0, self._authorization_remaining_seconds())

    def sync_clock(self) -> float:
        with self._lock:
            now = _require_finite_number(self._clock(), field_name="clock_reading", allow_zero=True)
            if now < self._last_clock:
                raise ValueError(
                    f"monotonic clock moved backwards: previous={self._last_clock}, current={now}"
                )
            delta = now - self._last_clock
            self._last_clock = now
            if delta > 0.0:
                self.cumulative_elapsed_seconds += delta
            return self.cumulative_elapsed_seconds

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return {
                "schema_version": BUDGET_USAGE_SCHEMA_V2,
                "campaign_id": self.campaign_id,
                "authorization_sha256": self.authorization_sha256,
                "clock_session_id": self._clock_session_id,
                "last_clock_reading": round(self._last_clock, 6),
                "max_seconds": self.max_seconds,
                "max_usd": self.max_usd,
                "hourly_rate_usd": self.hourly_rate_usd,
                "billing_quantum_seconds": self.billing_quantum_seconds,
                "storage_reserve_usd": self.storage_reserve_usd,
                "cumulative_elapsed_seconds": round(self.cumulative_elapsed_seconds, 6),
                "billed_seconds": round(self.billed_seconds(), 6),
                "cumulative_estimated_usd": round(self.cumulative_estimated_usd, 6),
                # Budget-scope note B1 (signed 2026-11-23): the cap is checked against this
                # authorization's own use; the campaign cumulative above is the record.
                "budget_scope": "PER_AUTHORIZATION",
                "authorization_elapsed_seconds": round(self.authorization_elapsed_seconds, 6),
                "authorization_estimated_usd": round(self.authorization_estimated_usd, 6),
                "by_authorization": {
                    **{k: dict(v) for k, v in getattr(self, "_other_authorizations", {}).items()},
                    self.authorization_sha256: {
                        "elapsed_seconds": round(self.authorization_elapsed_seconds, 6),
                        "estimated_usd": round(self.authorization_estimated_usd, 6),
                        "max_seconds": self.max_seconds,
                        "max_usd": self.max_usd,
                        # L8.3: present only after a kept overrun, so other files are unchanged
                        **({"budget_overrun": dict(self.budget_overrun)} if self.budget_overrun else {}),
                    },
                },
                "remaining_seconds": round(max(0.0, self._authorization_remaining_seconds()), 6),
                "phase_checks": dict(self.phase_checks),
                "stop_confirmed": bool(self.stop_confirmed),
                "engine_quiescence_confirmed": bool(self.engine_quiescence_confirmed),
                "unsafe_unconfirmed_stop": bool(self.unsafe_unconfirmed_stop),
                "unconfirmed_stop_reason": self.unconfirmed_stop_reason,
                "unconfirmed_stop_id": self.unconfirmed_stop_id,
                "provider_billing_stopped_by_harness": False,
                "cost_model_note": "upper_estimate_only_does_not_stop_provider_pod_billing",
            }

    def persist(self) -> dict[str, object]:
        """Kept for every existing caller: ``persist_now()``."""
        return self.persist_now()

    def _require_watchdog_lock_not_held(self, what: str) -> None:
        lock = getattr(self, "_lock", None)
        if lock is not None and lock._is_owned():
            # The write takes the watchdog lock for its merge and snapshot (D4 §3.2 step 3), possibly on
            # the writer thread: waiting for it while holding the lock would deadlock until the timeout.
            raise RuntimeError(f"{what} called while holding the watchdog lock (D4 §3.2)")

    def persist_now(self) -> dict[str, object]:
        """D4 §3.1, synchronous: the record is on disk when this returns. Returns the snapshot written
        (by this request's write, or by a later one that finished first)."""
        self._require_watchdog_lock_not_held("persist_now()")
        writer: BudgetRecordWriter | None = getattr(self, "_writer", None)
        if writer is None:
            self._write_once()  # a watchdog built without __init__ (tests): write in the caller
        else:
            writer.write_now()
        snap = self._last_written_snapshot
        if snap is None:  # unreachable: a completed write always stores its snapshot
            raise RuntimeError("budget record write finished without a snapshot")
        return snap

    def persist_soon(self) -> None:
        """D4 §3.1, deferred: mark the record dirty for the writer. Memory only, no I/O."""
        writer: BudgetRecordWriter | None = getattr(self, "_writer", None)
        if writer is None or writer.stop_requested:
            # no writer (a watchdog built without __init__), or after close(): nobody would write a
            # dirty record, so write it now in the caller (kind now_in_caller; fix round 1, M4)
            self.persist_now()
            return
        writer.mark_dirty()

    def close(self) -> None:
        """A final ``persist_now()``, then the writer stops. Idempotent; a failed final write is retried
        by the next call."""
        if getattr(self, "_closed", False):
            return
        self._require_watchdog_lock_not_held("close()")
        writer: BudgetRecordWriter | None = getattr(self, "_writer", None)
        if writer is None:
            self.persist_now()
        else:
            writer.stop(final_write=True)
        self._closed = True

    def drain_writer_stats(self) -> dict[str, Any]:
        """This run's writer evidence for run-timings v2 (D4 §7), then reset. Drain before ``close()``."""
        writer: BudgetRecordWriter | None = getattr(self, "_writer", None)
        if writer is None:
            return _empty_writer_stats()
        raw = writer.drain_stats()
        stats = _empty_writer_stats()
        by_kind = stats["by_kind"]
        for _start, duration, kind in raw["durations_ns"]:
            row = by_kind.setdefault(kind, {"count": 0, "total_ns": 0, "max_ns": None})
            row["count"] += 1
            row["total_ns"] += int(duration)
            row["max_ns"] = int(duration) if row["max_ns"] is None else max(row["max_ns"], int(duration))
        for key in ("record_age_max_ms", "writes_coalesced", "writer_errors", "writer_error_first",
                    "writer_error_last", "writer_dead"):
            stats[key] = raw[key]
        return stats

    def drain_persist_timings(self) -> tuple[list[tuple[int, int]], int]:
        """The recorded (start_ns, duration_ns) calls since the last drain, and how many were dropped."""
        with getattr(self, "_persist_timings_lock", _PERSIST_TIMINGS_FALLBACK_LOCK):
            calls = getattr(self, "_persist_timings", [])
            dropped = getattr(self, "_persist_timings_dropped", 0)
            self._persist_timings = []
            self._persist_timings_dropped = 0
        return calls, dropped

    def _write_once(self) -> None:
        """One write, D4 §3.2 steps 2-4 (the writer owns step 1, ``_write_lock``, and step 5, stats).

        Runs on the writer thread or in a ``persist_now()`` caller when the writer is not alive. It never
        takes ``_write_lock``, never waits for a write, and holds the watchdog lock only for the merge
        and the snapshot (memory). Each call is timed for run-timings (v1 ``calls``)."""
        t0 = time.perf_counter_ns()
        try:
            if self.usage_path.is_symlink() or (self.usage_path.exists() and not self.usage_path.is_file()):
                raise ValueError(f"corrupted or non-regular budget-usage.json at {self.usage_path}")
            # step 2: reload usage and ledger (S1-S2 depends on this reload in every write)
            persisted = self._load_persisted_elapsed_seconds(recover_uncheckpointed=False)
            # step 3: merge and snapshot under the watchdog lock, memory only
            with self._lock:
                self.cumulative_elapsed_seconds = max(self.cumulative_elapsed_seconds, persisted)
                snap = self.snapshot()
            # step 4: write and rename, without the watchdog lock
            self._write_record_file(snap)
            self._last_written_snapshot = snap
        finally:
            duration_ns = time.perf_counter_ns() - t0
            # a watchdog built without __init__ (tests) records nothing
            with suppress(AttributeError), getattr(self, "_persist_timings_lock", _PERSIST_TIMINGS_FALLBACK_LOCK):
                if len(self._persist_timings) < PERSIST_TIMINGS_MAX:
                    self._persist_timings.append((t0, duration_ns))
                else:
                    self._persist_timings_dropped += 1

    def _write_record_file(self, snap: dict[str, object]) -> None:
        """D4 §3.2 step 4: the temporary file, then the rename over budget-usage.json."""
        self.usage_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.usage_path.with_suffix(f".tmp.{threading.get_ident()}")
        tmp.write_text(json.dumps(snap, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(self.usage_path)

    def budget_overrun_record(self) -> dict[str, float]:
        """This authorization's use against its caps (run-limits record L8.3), as a kept result carries it."""
        with self._lock:
            return {
                "elapsed_seconds": round(self.authorization_elapsed_seconds, 6),
                "max_seconds": self.max_seconds,
                "estimated_usd": round(self.authorization_estimated_usd, 6),
                "max_usd": self.max_usd,
            }

    def record_budget_overrun(self, stage: str) -> dict[str, float]:
        """Record that ``stage`` finished over this authorization's cap (L8.3) and persist it under the
        authorization in budget-usage.json. Returns the overrun as the stage's result carries it."""
        with self._lock:
            self.sync_clock()
            record = self.budget_overrun_record()
            self.budget_overrun = {**record, "stage": str(stage)}
        self.persist_now()  # D4 §3.2: after the watchdog lock is released
        return record

    def check_and_advance(
        self,
        phase: str,
        *,
        phase_elapsed_s: float = 0.0,
        phase_ceiling_s: float | None = None,
    ) -> dict[str, object]:
        """Advance the clock and ``phase_checks`` and enforce every cap in memory.

        D4 (signed note 2026-11-28, §3.1): ``dispatch`` and ``await`` (every request) defer the record
        write (``persist_soon``) and return the in-memory snapshot; every other phase writes
        synchronously before the checks, as before. A crossed cap is written (``persist_now``) before
        the raise. No write runs under the watchdog lock."""
        deferred = phase in _DEFERRED_PERSIST_PHASES
        exceeded: BudgetExceededError | None = None
        snap: dict[str, object] = {}
        with self._lock:
            if phase not in self.phase_checks:
                raise ValueError(f"unsupported watchdog phase: {phase!r}")
            self.sync_clock()
            self.phase_checks[phase] = self.phase_checks.get(phase, 0) + 1
            if deferred:
                exceeded = self._cap_exceeded_error(phase, phase_elapsed_s, phase_ceiling_s)
                if exceeded is None:
                    snap = self.snapshot()
        if deferred:
            if exceeded is not None:
                self.persist_now()
                raise exceeded
            self.persist_soon()
            return snap
        snap = self.persist_now()
        with self._lock:
            exceeded = self._cap_exceeded_error(phase, phase_elapsed_s, phase_ceiling_s)
        if exceeded is not None:
            raise exceeded
        return snap

    def _cap_exceeded_error(
        self,
        phase: str,
        phase_elapsed_s: float,
        phase_ceiling_s: float | None,
    ) -> BudgetExceededError | None:
        """The error for the first cap crossed, else None. Memory only; the caller holds the lock."""
        used = self.authorization_elapsed_seconds
        if used >= self.max_seconds - 1e-9:
            return BudgetExceededError(
                f"campaign max_seconds ceiling ({self.max_seconds}s) exceeded at phase={phase}: "
                f"elapsed={used:.3f}s under this authorization "
                f"(campaign cumulative {self.cumulative_elapsed_seconds:.3f}s)",
                stop_confirmed=self.stop_confirmed,
                engine_quiescence_confirmed=self.engine_quiescence_confirmed,
                unsafe_unconfirmed_stop=self.unsafe_unconfirmed_stop,
                unconfirmed_stop_reason=self.unconfirmed_stop_reason,
            )
        if (
            self.authorization_estimated_usd > self.max_usd + 1e-9
            or used >= self.max_affordable_seconds() - 1e-9
        ):
            return BudgetExceededError(
                f"campaign max_usd ceiling (${self.max_usd:.4f}) exceeded at phase={phase}: "
                f"estimated_usd=${self.authorization_estimated_usd:.4f} under this authorization, "
                f"elapsed={used:.3f}s (campaign cumulative {self.cumulative_elapsed_seconds:.3f}s)",
                stop_confirmed=self.stop_confirmed,
                engine_quiescence_confirmed=self.engine_quiescence_confirmed,
                unsafe_unconfirmed_stop=self.unsafe_unconfirmed_stop,
                unconfirmed_stop_reason=self.unconfirmed_stop_reason,
            )
        if phase_ceiling_s is not None and phase_elapsed_s > phase_ceiling_s + 1e-9:
            return BudgetExceededError(
                f"phase={phase} exceeded bounded timeout ({phase_ceiling_s:.3f}s): "
                f"phase_elapsed={phase_elapsed_s:.3f}s",
                stop_confirmed=self.stop_confirmed,
                engine_quiescence_confirmed=self.engine_quiescence_confirmed,
                unsafe_unconfirmed_stop=self.unsafe_unconfirmed_stop,
                unconfirmed_stop_reason=self.unconfirmed_stop_reason,
            )
        return None

    def effective_timeout(self, phase: str, nominal_timeout_s: float | None = None) -> float:
        """Return the operational timeout for `phase` bounded by remaining campaign ceiling."""
        with self._lock:
            self.sync_clock()
            rem = self._authorization_remaining_seconds()
            exhausted = rem <= 1e-9
        if exhausted:
            self.persist_now()  # D4 §3.2: written before the raise, after the watchdog lock is released
            with self._lock:
                raise BudgetExceededError(
                    f"no remaining campaign budget for phase={phase}: "
                    f"elapsed={self.cumulative_elapsed_seconds:.3f}s, "
                    f"estimated_usd=${self.cumulative_estimated_usd:.4f}",
                    stop_confirmed=self.stop_confirmed,
                    engine_quiescence_confirmed=self.engine_quiescence_confirmed,
                    unsafe_unconfirmed_stop=self.unsafe_unconfirmed_stop,
                    unconfirmed_stop_reason=self.unconfirmed_stop_reason,
                )
        with self._lock:
            nominal_by_phase = {
                "request": NOMINAL_REQUEST_TIMEOUT_S,
                "dispatch": NOMINAL_REQUEST_TIMEOUT_S,
                "await": NOMINAL_REQUEST_TIMEOUT_S,
                "drain": NOMINAL_DRAIN_TIMEOUT_S,
                "warmup": NOMINAL_WARMUP_TIMEOUT_S,
                "startup": NOMINAL_STARTUP_TIMEOUT_S,
                "stage_boundary": rem,
            }
            if phase not in nominal_by_phase:
                raise ValueError(f"unsupported timeout phase: {phase!r}")
            cap = nominal_by_phase[phase]
            if nominal_timeout_s is not None:
                custom = _require_finite_number(
                    nominal_timeout_s,
                    field_name="nominal_timeout_s",
                    allow_zero=False,
                )
                # Run-limits record L2 (T-b, signed 2026-11-25): an explicit warm-up timeout (the frozen
                # per-run value) is not clamped at the nominal warm-up timeout; it stays bounded by the budget.
                cap = custom if phase == "warmup" else min(cap, custom)
            return min(cap, rem)

    def run_with_timeout(
        self,
        phase: str,
        fn: Callable[..., Any],
        *,
        nominal_timeout_s: float | None = None,
        check_phase: str | None = None,
        cancel_fn: Callable[[], bool | None] | None = None,
        confirm_stopped_fn: Callable[[], bool] | None = None,
        stop_owned_fn: Callable[[], Mapping[str, Any] | bool] | None = None,
        cancel_grace_s: float | None = None,
    ) -> tuple[Any, float, float]:
        """Execute `fn` with bounded cancellation/stop/probe cleanup and pre-cleanup quarantine."""
        self.require_stop_confirmed(phase)
        timeout_s = self.effective_timeout(phase, nominal_timeout_s)
        start_t = self.sync_clock()
        real_start = time.monotonic()
        done = threading.Event()
        token = WatchdogCancellationToken(phase=phase, timeout_s=timeout_s)
        box: dict[str, Any] = {}

        entry = (token, done, fn, cancel_fn)

        def _worker() -> None:
            _WATCHDOG_TLS.current_token = token
            try:
                token.check_cancelled(mark_cooperative=False)
                res = _call_with_optional_cancel_token(fn, timeout_s, token)
                token.check_cancelled(mark_cooperative=False)
                box["result"] = res
            except _WatchdogCancelledError as exc:
                box["cancelled"] = exc
            except BaseException as exc:  # noqa: BLE001
                box["error"] = exc
            finally:
                _WATCHDOG_TLS.current_token = None
                self._remove_active_worker(entry)  # before done: an interrupt waiting on it sees it gone
                done.set()

        worker = threading.Thread(
            target=_worker,
            name=f"paper1-watchdog-{phase}",
            daemon=True,
        )
        # D-1: if a terminating signal interrupts the wait below, the caller's interrupt path stops this
        # worker through interrupt_active_worker() (cooperative cancel + cancel_fn, bounded wait). The
        # entry stays on the stack after a signal unwinds this call: the worker removes it when it ends.
        # Final review item 3 (2026-11-30): the refusal check and the push are one step under the stack
        # lock, so an interrupt either sees this entry (and cancels it) or this call refuses.
        with self._active_workers_lock:
            self._refuse_if_interrupted_locked()
            self._active_workers.append(entry)
        try:
            worker.start()
        except BaseException:
            self._remove_active_worker(entry)
            raise

        poll_quantum = min(0.005, max(0.0005, timeout_s / 25.0))
        rec_phase = check_phase or ("await" if phase == "request" else phase)
        while not done.is_set():
            now_t = self.sync_clock()
            clock_elapsed = max(0.0, now_t - start_t)
            real_elapsed = max(0.0, time.monotonic() - real_start)
            eff_elapsed = max(clock_elapsed, real_elapsed)
            rem_budget = self._authorization_remaining_seconds()
            if (eff_elapsed >= timeout_s - 1e-9 or rem_budget <= 1e-9) and not done.is_set():
                uncredited = max(0.0, max(eff_elapsed, timeout_s) - clock_elapsed)
                with self._lock:  # D4 fix round 1, M2: never races the writer's merge (memory only)
                    if uncredited > 0.0:
                        self.cumulative_elapsed_seconds += uncredited
                    if rec_phase in self.phase_checks:
                        self.phase_checks[rec_phase] = self.phase_checks.get(rec_phase, 0) + 1

                # 0. Persist quarantine BEFORE running any potentially blocking cleanup callback
                token.cancel_event.set()
                self.mark_unconfirmed_stop(
                    f"CLEANUP_IN_PROGRESS_AT_PHASE_{phase.upper()}",
                    worker_stopped=False,
                    engine_quiescent=False,
                )
                saved_lock = self._quarantine_lock_if_present()
                self.persist()

                fn_cancel = getattr(fn, "cancel", None)
                has_fn_cancel = callable(fn_cancel)
                has_cancel_fn = cancel_fn is not None
                has_owned_check = getattr(stop_owned_fn, "has_owned_processes", None)
                should_run_stop_owned = bool(
                    stop_owned_fn is not None
                    and (not callable(has_owned_check) or bool(has_owned_check()))
                )

                eff_cancel_grace = (
                    cancel_grace_s if cancel_grace_s is not None else self._cancel_grace_s
                )
                if eff_cancel_grace is not None:
                    grace_s = _require_finite_number(
                        eff_cancel_grace,
                        field_name="cancel_grace_s",
                        allow_zero=False,
                    )
                elif should_run_stop_owned:
                    grace_s = min(0.35, max(0.05, timeout_s))
                else:
                    grace_s = min(0.05, max(0.005, timeout_s * 0.25))
                cleanup_deadline = time.monotonic() + max(0.001, grace_s)
                cleanup_timed_out = False
                cancel_ok = True

                # 1. Cooperative & transport-level cancellation bounded by cleanup_deadline
                if token.has_registered_callbacks():
                    step_ok, step_res, step_err = _run_bounded_cleanup_step(
                        token.trigger_cancel,
                        cleanup_deadline,
                        step_name="token-cancel",
                    )
                    if not step_ok:
                        cleanup_timed_out = True
                        cancel_ok = False
                    elif step_err is not None or step_res is False:
                        cancel_ok = False

                if has_fn_cancel and not cleanup_timed_out:
                    step_ok, step_res, step_err = _run_bounded_cleanup_step(
                        fn_cancel,  # type: ignore[arg-type]
                        cleanup_deadline,
                        step_name="fn-cancel",
                    )
                    if not step_ok:
                        cleanup_timed_out = True
                        cancel_ok = False
                    elif step_err is not None or step_res is False:
                        cancel_ok = False

                if has_cancel_fn and not cleanup_timed_out:
                    step_ok, step_res, step_err = _run_bounded_cleanup_step(
                        cancel_fn,  # type: ignore[arg-type]
                        cleanup_deadline,
                        step_name="cancel-fn",
                    )
                    if not step_ok:
                        cleanup_timed_out = True
                        cancel_ok = False
                    elif step_err is not None or step_res is False:
                        cancel_ok = False

                # 2. If no owned process kill is pending and no verified cooperative handler was used,
                # inject best-effort async cancellation to prevent post-sleep Python mutations
                # (NOTE: async injection alone NEVER sets has_verified_cancel_path / stop_confirmed=True).
                if (
                    not should_run_stop_owned
                    and not done.is_set()
                    and not token.cooperative_used
                    and not has_fn_cancel
                    and not has_cancel_fn
                ):
                    _inject_async_cancellation(worker)

                if not cleanup_timed_out and not done.is_set():
                    if should_run_stop_owned:
                        rem_slice = min(0.005, max(0.0, (cleanup_deadline - time.monotonic()) * 0.2))
                    else:
                        rem_slice = max(0.0, cleanup_deadline - time.monotonic())
                    if rem_slice > 0.0:
                        done.wait(timeout=rem_slice)

                # 3. Stop owned campaign processes on watchdog timeout bounded by cleanup_deadline
                owned_server_killed = False
                if should_run_stop_owned and not cleanup_timed_out:
                    step_ok, stop_res, step_err = _run_bounded_cleanup_step(
                        stop_owned_fn,  # type: ignore[arg-type]
                        cleanup_deadline,
                        step_name="stop-owned",
                    )
                    if not step_ok:
                        cleanup_timed_out = True
                        cancel_ok = False
                    elif step_err is not None:
                        cancel_ok = False
                    else:
                        if isinstance(stop_res, Mapping):
                            killed_pids = stop_res.get("stopped_owned_pids") or []
                            term_via = str(stop_res.get("terminated_via", "NONE"))
                            lock_rel = bool(stop_res.get("lock_released", False))
                            if lock_rel and (bool(killed_pids) or term_via in {"SIGTERM", "SIGKILL"}):
                                owned_server_killed = True
                                token.confirm_engine_stopped()
                        elif stop_res is True:
                            owned_server_killed = True
                            token.confirm_engine_stopped()

                if not cleanup_timed_out and not done.is_set():
                    rem_wait = max(0.0, cleanup_deadline - time.monotonic())
                    if rem_wait > 0.0:
                        done.wait(timeout=rem_wait)
                if done.is_set() and not cleanup_timed_out:
                    worker.join(timeout=max(0.0, cleanup_deadline - time.monotonic()))

                # 4. Verify worker termination via verified cancel/stop mechanism and engine quiescence
                has_verified_cancel_path = bool(
                    token.cooperative_used or has_fn_cancel or has_cancel_fn or owned_server_killed
                )
                worker_stopped = bool(
                    not cleanup_timed_out
                    and done.is_set()
                    and not worker.is_alive()
                    and cancel_ok
                    and token.cancel_callbacks_succeeded
                    and has_verified_cancel_path
                )

                if cleanup_timed_out:
                    engine_quiescent = False
                elif confirm_stopped_fn is not None:
                    probe_done, probe_res, probe_err = _run_bounded_cleanup_step(
                        confirm_stopped_fn,
                        cleanup_deadline,
                        step_name="confirm-stopped",
                    )
                    if not probe_done:
                        cleanup_timed_out = True
                        engine_quiescent = False
                    else:
                        probe_ok = bool(probe_err is None and bool(probe_res))
                        engine_quiescent = bool(probe_ok or owned_server_killed)
                elif token.request_sent:
                    probe_done, probe_res, probe_err = _run_bounded_cleanup_step(
                        token.verify_engine_quiescence,
                        cleanup_deadline,
                        step_name="engine-quiescence",
                    )
                    if not probe_done:
                        cleanup_timed_out = True
                        engine_quiescent = False
                    else:
                        engine_quiescent = bool(probe_err is None and bool(probe_res))
                else:
                    engine_quiescent = True

                # the watchdog gives this worker up (stopped, or registered as unconfirmed below): an
                # interrupt never waits on it. Final review item 4: removed from the stack even when the
                # stop mark or the record write raises.
                try:
                    if cleanup_timed_out or not worker_stopped or not engine_quiescent:
                        if worker.is_alive():
                            _inject_async_cancellation(worker)
                            _register_unconfirmed_worker(self.campaign_id, worker, self.campaign_dir)
                        if cleanup_timed_out:
                            reason = f"CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_{phase.upper()}"
                        elif not worker_stopped:
                            reason = f"WORKER_NOT_STOPPED_AT_PHASE_{phase.upper()}"
                        else:
                            reason = f"IN_FLIGHT_SERVER_REQUEST_NOT_CONFIRMED_STOPPED_AT_PHASE_{phase.upper()}"
                        self.mark_unconfirmed_stop(
                            reason,
                            worker_stopped=worker_stopped,
                            engine_quiescent=engine_quiescent,
                        )
                        self._quarantine_lock_if_present(saved_lock)
                    else:
                        with self._lock:  # D4 fix round 1, M2 (memory only)
                            self.stop_confirmed = True
                            self.engine_quiescence_confirmed = True
                            self.unsafe_unconfirmed_stop = False
                            self.unconfirmed_stop_reason = None
                            self.unconfirmed_stop_id = None
                        self._clear_lock_quarantine_if_present(saved_lock)

                    self.persist()
                finally:
                    self._remove_active_worker(entry)
                raise BudgetExceededError(
                    f"watchdog preempted hanging operation at phase={phase} after "
                    f"{max(eff_elapsed, timeout_s):.3f}s (ceiling={timeout_s:.3f}s, "
                    f"stop_confirmed={self.stop_confirmed}, "
                    f"engine_quiescence_confirmed={self.engine_quiescence_confirmed})",
                    stop_confirmed=self.stop_confirmed,
                    engine_quiescence_confirmed=self.engine_quiescence_confirmed,
                    unsafe_unconfirmed_stop=self.unsafe_unconfirmed_stop,
                    unconfirmed_stop_reason=self.unconfirmed_stop_reason,
                )
            wait_s = min(poll_quantum, max(0.0005, timeout_s - eff_elapsed))
            done.wait(timeout=wait_s)

        worker.join(timeout=0.01)
        if token.interrupted and ("cancelled" in box or "error" in box):
            # ruling 2: a request the interrupt cancelled is interrupted, never a budget stop
            self.sync_clock()
            self.persist()
            raise _interrupt_exception(token.interrupt_signum)
        if "cancelled" in box:
            self.sync_clock()
            self.persist()
            raise BudgetExceededError(
                f"watchdog cancelled operation at phase={phase} (ceiling={timeout_s:.3f}s)",
                stop_confirmed=self.stop_confirmed,
                engine_quiescence_confirmed=self.engine_quiescence_confirmed,
                unsafe_unconfirmed_stop=self.unsafe_unconfirmed_stop,
                unconfirmed_stop_reason=self.unconfirmed_stop_reason,
            )
        if "error" in box:
            self.sync_clock()
            self.persist()
            raise box["error"]
        return box.get("result"), timeout_s, start_t

    def _remove_active_worker(self, entry: tuple[Any, ...]) -> None:
        with self._active_workers_lock:
            self._active_workers = [e for e in self._active_workers if e is not entry]
            if not self._active_workers:
                self._pending_interrupt = None  # the interrupted run's workers have all ended

    def _refuse_if_interrupted_locked(self) -> None:
        """While an interrupted run's workers still run, a new run_with_timeout from any thread other than
        the interrupting one (the run's worker between two arrivals) raises the interrupt: nothing more is
        sent. The interrupting thread's own cleanup calls are not refused. The caller holds
        ``_active_workers_lock`` and pushes its entry in the same critical section (final review item 3)."""
        pending = self._pending_interrupt
        if pending is not None and pending[1] != threading.get_ident():
            raise _interrupt_exception(pending[0])

    def interrupt_active_worker(
        self,
        grace_s: float = 30.0,
        *,
        interrupt: BaseException | None = None,
    ) -> bool:
        """D-1 (2026-11-23): stop the worker of a run_with_timeout call whose wait a terminating signal
        (SignalTerminated) cut short. Before, the main thread unwound and marked the run PARTIAL while the
        worker went on dispatching requests until the process exited (T9 fixture: the trace grew by 30
        lines after collect returned). Cooperative cancel, the callable's own cancel and ``cancel_fn``
        (transport abort), then a bounded wait.

        D4 regression fix (2026-11-30): every active worker is cancelled, each token marked interrupted
        first (its request then raises the interrupt, never a BudgetExceededError), and the wait is for
        the OUTERMOST worker, the run's own, so its abort path (artifact writes) has finished when this
        returns. ``interrupt`` is the exception that cut the wait (SignalTerminated or KeyboardInterrupt);
        without it, a received terminating signal is used, else a KeyboardInterrupt. Returns True when the
        outermost worker has ended."""
        if interrupt is not None:
            signum = getattr(interrupt, "signum", None) if isinstance(interrupt, SignalTerminated) else None
        else:
            signum = received_terminating_signal()
        with self._active_workers_lock:
            active = list(self._active_workers)
            if not active:
                return True
            self._pending_interrupt = (signum, threading.get_ident())
        for token, _done, _fn, _cancel_fn in active:
            token.interrupt_signum = signum
            token.interrupted = True  # before cancel_event: the worker's caller reads it after done
        for token, done, fn, cancel_fn in reversed(active):  # innermost first
            if done.is_set():
                continue
            token.cancel_event.set()
            for cancel in (getattr(fn, "cancel", None), cancel_fn):
                if callable(cancel):
                    with suppress(Exception):
                        cancel()
        return active[0][1].wait(max(0.0, float(grace_s)))


@contextmanager
def _acquire_ownership_flock(manifest_dir: Path) -> Iterator[None]:
    manifest_dir.mkdir(parents=True, exist_ok=True)
    flock_path = manifest_dir / ".ownership.flock"
    fd = os.open(flock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        with suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)
        with suppress(OSError):
            os.close(fd)


CPU_ACCOUNTING_SCHEMA = "paper1-nvidia-cpu-accounting-v1"
# D4 (note 2026-11-28 §7): v2 keeps every v1 key and adds the writer's evidence to the persist block.
RUN_TIMINGS_SCHEMA = "paper1-nvidia-run-timings-v2"
_PERSIST_TIMINGS_FALLBACK_LOCK = threading.Lock()
# D4 (note 2026-11-28 §2.2, Q4): serializes the launcher-lock quarantine and its clear, whose file I/O no
# longer runs under the watchdog lock.
_LAUNCHER_LOCK_QUARANTINE_IO_LOCK = threading.Lock()
PERSIST_TIMINGS_MAX = 100_000
# D4 §3.1: the per-request phases whose record write is deferred to the writer (persist_soon).
_DEFERRED_PERSIST_PHASES = frozenset({"dispatch", "await"})


def _empty_writer_stats() -> dict[str, Any]:
    """run-timings v2 writer evidence with nothing recorded (also for a watchdog without a writer)."""
    return {
        "by_kind": {
            kind: {"count": 0, "total_ns": 0, "max_ns": None}
            for kind in (KIND_WRITER, KIND_NOW, KIND_NOW_IN_CALLER)
        },
        "record_age_max_ms": 0.0,
        "writes_coalesced": 0,
        "writer_errors": 0,
        "writer_error_first": None,
        "writer_error_last": None,
        "writer_dead": 0,
    }


def _read_int_fields(path: Path) -> dict[str, int]:
    out: dict[str, int] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("-").isdigit():
            out[parts[0]] = int(parts[1])
    return out


def _read_cgroup_cpu_accounting(cgroup_root: Path | str = "/sys/fs/cgroup") -> dict[str, Any]:
    """Read the container's CPU quota and cgroup ``cpu.stat`` (v2 or v1). Never raises.

    Diagnostic only (decision 2026-11-20-paper1-v4-preflight-probes-note.md, §7): no rule reads it.
    """
    root = Path(cgroup_root)
    res: dict[str, Any] = {
        "schema_version": CPU_ACCOUNTING_SCHEMA,
        "cgroup_version": None,
        "quota_raw": None,
        "quota_cpus": None,
        "stat": {},
        "error": None,
        "monotonic_ns": time.monotonic_ns(),
    }
    try:
        if (root / "cpu.max").is_file():
            raw = (root / "cpu.max").read_text(encoding="utf-8").strip()
            res["cgroup_version"] = 2
            res["quota_raw"] = raw
            quota, _, period = raw.partition(" ")
            if quota != "max" and period.strip().isdigit() and int(period) > 0:
                res["quota_cpus"] = int(quota) / int(period)
            if (root / "cpu.stat").is_file():
                res["stat"] = _read_int_fields(root / "cpu.stat")
        elif (root / "cpu" / "cpu.cfs_quota_us").is_file():
            v1 = root / "cpu"
            quota_s = (v1 / "cpu.cfs_quota_us").read_text(encoding="utf-8").strip()
            period_s = (v1 / "cpu.cfs_period_us").read_text(encoding="utf-8").strip()
            res["cgroup_version"] = 1
            res["quota_raw"] = f"{quota_s} {period_s}"
            if quota_s.isdigit() and period_s.isdigit() and int(period_s) > 0:
                res["quota_cpus"] = int(quota_s) / int(period_s)
            if (v1 / "cpu.stat").is_file():
                res["stat"] = _read_int_fields(v1 / "cpu.stat")
            usage = root / "cpuacct" / "cpuacct.usage"
            if usage.is_file():
                res["stat"]["cpuacct_usage_ns"] = int(usage.read_text(encoding="utf-8").strip())
        else:
            res["error"] = "CGROUP_CPU_FILES_NOT_FOUND"
    except (OSError, ValueError) as exc:
        res["error"] = f"CGROUP_CPU_READ_FAILED:{type(exc).__name__}"
    return res


BOOT_ID_PATH = Path("/proc/sys/kernel/random/boot_id")


def read_boot_id(path: Path | None = None) -> str | None:
    """The kernel boot id (Linux), or ``None`` where the file does not exist (the Mac).

    Note D1 (signed 2026-11-20): read at run start and run end; client and engine timestamps
    are compared only within one boot.
    """
    try:
        value = (path or BOOT_ID_PATH).read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return value or None


def _cpu_accounting_delta(start: Mapping[str, Any], end: Mapping[str, Any]) -> dict[str, int]:
    s = start.get("stat") or {}
    e = end.get("stat") or {}
    return {k: int(e[k]) - int(s[k]) for k in sorted(set(s) & set(e)) if isinstance(s[k], int) and isinstance(e[k], int)}


# vLLM server output (2026-11-20, audit item 2): written under <campaign>/logs/vllm/, capped.
# Request and output logging stay off (FORBIDDEN_SERVING_FLAGS), so no prompt text is written.
# Cap 256 MiB (sample-size record 6D.6, G4): about 280 h at the PB1 rate, longer than the rental.
VLLM_LOG_CAP_BYTES = 256 * 1024 * 1024
VLLM_LOG_TRUNCATION_MARKER = b"[paper1: vLLM log truncated at "
# A2 final review I4 (ruling): a truncated log also gets an empty sibling ``<log>.truncated``, so export can
# record a FINAL truncation by an existence check, without opening a sealed-final/ log.
VLLM_LOG_TRUNCATED_SUFFIX = ".truncated"


def _pump_capped_log(stream: Any, log_path: Path, cap_bytes: int) -> None:
    """Copy ``stream`` into ``log_path`` up to ``cap_bytes``; keep draining after the cap."""
    written = 0
    truncated = False
    try:
        with log_path.open("ab") as fh:
            while True:
                chunk = stream.readline()
                if not chunk:
                    break
                if isinstance(chunk, str):
                    chunk = chunk.encode("utf-8", "replace")
                if written + len(chunk) <= cap_bytes:
                    fh.write(chunk)
                    fh.flush()
                    written += len(chunk)
                elif not truncated:
                    fh.write(b"\n" + VLLM_LOG_TRUNCATION_MARKER + f"{cap_bytes} bytes]\n".encode())
                    fh.flush()
                    truncated = True
                    try:
                        log_path.with_name(log_path.name + VLLM_LOG_TRUNCATED_SUFFIX).touch(exist_ok=True)
                    except OSError:
                        pass  # the marker in the log stays; draining must go on
    except (OSError, ValueError):
        return


def _open_file_limits() -> tuple[int | None, int | None]:
    """RLIMIT_NOFILE (soft, hard) of this process, which a started server inherits (T9, 2026-11-22)."""
    try:
        import resource

        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    except (ImportError, OSError, ValueError):  # pragma: no cover - not on POSIX
        return None, None
    return int(soft), int(hard)


def _append_startup_event(log_dir: Path, event: Mapping[str, Any]) -> None:
    with suppress(OSError):
        log_dir.mkdir(parents=True, exist_ok=True)
        with (log_dir / "startup-events.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(event), sort_keys=True) + "\n")


def _write_exclusive_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = (json.dumps(dict(payload), indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        os.write(fd, encoded)
        os.fsync(fd)
    except BaseException:
        with suppress(OSError):
            os.close(fd)
        with suppress(OSError):
            path.unlink()
        raise
    else:
        os.close(fd)


def _write_atomic_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = (json.dumps(dict(payload), indent=2, sort_keys=True) + "\n").encode("utf-8")
    tmp_path = path.parent / f".{path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp"
    fd = os.open(tmp_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        os.write(fd, encoded)
        os.fsync(fd)
    finally:
        with suppress(OSError):
            os.close(fd)
    os.replace(tmp_path, path)


def acquire_launcher_lock_atomic(
    lock_path: Path,
    *,
    campaign_id: str,
    effective_pid: int,
    ownership_token: str,
    alive_check: Callable[[int], bool] | None = None,
    allow_same_pid_reentrant: bool = True,
) -> dict[str, Any]:
    """Acquire single-instance launcher lock atomically using O_CREAT|O_EXCL and CAS stale recovery."""
    from paper1.nvidia_campaign import CompetingLauncherError

    cid = validate_campaign_id(campaign_id)
    check = alive_check or is_process_alive
    effective_pgid = get_process_pgid(effective_pid) or effective_pid
    start_id = get_process_start_identity(effective_pid) or f"synthetic:pid={effective_pid}"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    claim_path = lock_path.parent / f".{lock_path.name}.claim"

    new_payload: dict[str, Any] = {
        "schema_version": LAUNCHER_LOCK_SCHEMA_V2,
        "campaign_id": cid,
        "pid": int(effective_pid),
        "pgid": int(effective_pgid),
        "start_identity": start_id,
        "ownership_token": ownership_token,
        "owned_processes": [],
    }

    for _attempt in range(3):
        try:
            _write_exclusive_json(lock_path, new_payload)
            return new_payload
        except FileExistsError:
            if lock_path.is_symlink() or not lock_path.is_file():
                raise CompetingLauncherError(
                    f"corrupted or symlinked launcher lock at {lock_path}"
                ) from None
            try:
                snapshot_bytes = lock_path.read_bytes()
                existing = json.loads(snapshot_bytes.decode("utf-8"))
            except (OSError, UnicodeDecodeError, ValueError) as exc:
                raise CompetingLauncherError(
                    f"corrupted launcher lock at {lock_path}: {exc}"
                ) from exc
            if type(existing) is not dict:
                raise CompetingLauncherError(f"corrupted launcher lock at {lock_path}")
            if existing.get("campaign_id") != cid:
                raise CompetingLauncherError("launcher lock campaign_id mismatch")
            raw_pid = existing.get("pid")
            if type(raw_pid) is not int or raw_pid <= 0:
                raise CompetingLauncherError(f"corrupted launcher lock pid at {lock_path}")
            existing_pid = int(raw_pid)
            raw_owned = existing.get("owned_processes", [])
            if type(raw_owned) is not list:
                raise CompetingLauncherError(f"corrupted owned_processes in {lock_path}")

            if (
                bool(existing.get("unsafe_unconfirmed_stop", False))
                or (existing.get("stop_confirmed") is False)
                or _has_active_unconfirmed_workers(cid, lock_path.parent.parent)
            ):
                raise UnconfirmedStopError(
                    f"launcher lock at {lock_path} is quarantined due to unconfirmed stop "
                    f"({existing.get('unconfirmed_stop_reason') or 'UNCONFIRMED_STOP'}); "
                    "cannot acquire lock or resume until stop-owned confirms termination",
                    stop_confirmed=False,
                    engine_quiescence_confirmed=bool(existing.get("engine_quiescence_confirmed", False)),
                    unsafe_unconfirmed_stop=True,
                    unconfirmed_stop_reason=str(
                        existing.get("unconfirmed_stop_reason") or "UNCONFIRMED_STOP"
                    ),
                )

            existing_token = existing.get("ownership_token")
            if (
                allow_same_pid_reentrant
                and existing_pid == effective_pid
                and (existing_token == ownership_token or existing.get("schema_version") != LAUNCHER_LOCK_SCHEMA_V2)
            ):
                resolved_token = (
                    str(existing_token)
                    if (type(existing_token) is str and len(existing_token) >= 8)
                    else ownership_token
                )
                if existing.get("schema_version") == LAUNCHER_LOCK_SCHEMA_V2:
                    return dict(existing)
                upgraded = {
                    "schema_version": LAUNCHER_LOCK_SCHEMA_V2,
                    "campaign_id": cid,
                    "pid": int(effective_pid),
                    "pgid": int(effective_pgid),
                    "start_identity": start_id,
                    "ownership_token": resolved_token,
                    "owned_processes": list(raw_owned),
                }
                _write_atomic_json(lock_path, upgraded)
                return upgraded

            if existing_pid == effective_pid:
                # Same PID but different launcher instance / ownership_token -> competing launcher in same process!
                if check(existing_pid):
                    raise CompetingLauncherError(
                        f"competing launcher instance in pid={existing_pid} already holds lock for {cid}"
                    )
            elif check(existing_pid):
                raise CompetingLauncherError(
                    f"active launcher lock held by pid={existing_pid} for {cid}"
                )

            for child_rec in raw_owned:
                if type(child_rec) is not dict:
                    raise CompetingLauncherError(f"corrupted owned_processes entry in {lock_path}")
                c_pid = int(child_rec.get("pid", -1))
                c_pgid = int(child_rec.get("pgid", -1))
                use_pg = c_pgid > 0 and c_pgid == c_pid and c_pgid != os.getpgid(os.getpid())
                if is_process_group_alive(c_pid, c_pgid if use_pg else None):
                    raise CompetingLauncherError(
                        f"active owned child process pid={child_rec.get('pid')} still running for {cid}"
                    )

            # Stale lock recovery: claim exclusively and verify lock_path bytes did not change during alive_check
            try:
                claim_fd = os.open(claim_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError as exc:
                raise CompetingLauncherError(
                    f"concurrent launcher lock claim in progress for {cid}"
                ) from exc
            try:
                try:
                    current_bytes = lock_path.read_bytes()
                except OSError as exc:
                    raise CompetingLauncherError(
                        f"launcher lock changed concurrently during stale check for {cid}"
                    ) from exc
                if current_bytes != snapshot_bytes:
                    raise CompetingLauncherError(
                        f"launcher lock at {lock_path} was acquired by another launcher during stale check"
                    )
                with suppress(FileNotFoundError):
                    lock_path.unlink()
                _write_exclusive_json(lock_path, new_payload)
                return new_payload
            finally:
                with suppress(OSError):
                    os.close(claim_fd)
                with suppress(OSError):
                    claim_path.unlink()

    raise CompetingLauncherError(f"unable to acquire atomic launcher lock at {lock_path}")


def _validate_lock_record_dict(
    record: Mapping[str, Any],
    *,
    expected_campaign_id: str,
    expected_token: str | None = None,
) -> dict[str, Any]:
    if record.get("campaign_id") != expected_campaign_id:
        raise OwnershipError(
            f"ownership campaign_id mismatch: expected {expected_campaign_id!r}, "
            f"got {record.get('campaign_id')!r}"
        )
    pid = record.get("pid")
    pgid = record.get("pgid")
    if type(pid) is not int or pid <= 0:
        raise OwnershipError(f"invalid pid in ownership record: {pid!r}")
    if type(pgid) is not int or pgid <= 0:
        raise OwnershipError(f"invalid pgid in ownership record: {pgid!r}")
    start_id = record.get("start_identity")
    if type(start_id) is not str or not start_id.strip():
        raise OwnershipError("missing or empty start_identity in ownership record")
    token = record.get("ownership_token")
    if type(token) is not str or len(token.strip()) < 8:
        raise OwnershipError("missing or invalid ownership_token in ownership record")
    if expected_token is not None and token != expected_token:
        raise OwnershipError("ownership_token mismatch in owned process record")
    verified_members: dict[int, str] = {}
    raw_members = record.get("verified_members")
    if type(raw_members) is dict:
        for k, v in raw_members.items():
            with suppress(ValueError):
                if type(v) is str and v.strip():
                    verified_members[int(k)] = v.strip()
    return {
        "pid": pid,
        "pgid": pgid,
        "campaign_id": expected_campaign_id,
        "start_identity": start_id,
        "ownership_token": token,
        "role": str(record.get("role", "launcher")),
        "verified_members": verified_members,
    }


def _snapshot_verified_group_members(
    pgid: int,
    verified_group_snapshots: dict[int, dict[int, str]] | None,
) -> None:
    if verified_group_snapshots is None or pgid <= 0:
        return
    snap = verified_group_snapshots.setdefault(pgid, {})
    for m_pid in get_process_group_members(pgid):
        m_start = get_process_start_identity(m_pid)
        if m_start is not None:
            snap[m_pid] = m_start


def _verify_live_process_matches_record(
    record: Mapping[str, Any],
    *,
    verified_group_snapshots: dict[int, dict[int, str]] | None = None,
) -> None:
    pid = int(record["pid"])
    expected_pgid = int(record["pgid"])
    expected_start_id = str(record["start_identity"])
    expected_campaign_id = str(record["campaign_id"])
    expected_token = str(record["ownership_token"])
    if is_process_alive(pid):
        actual_start_id = get_process_start_identity(pid)
        if actual_start_id is None:
            raise OwnershipError(f"cannot verify start_identity for live process pid={pid}")
        if actual_start_id != expected_start_id:
            raise OwnershipError(
                f"PID reuse or foreign process detected for pid={pid}: "
                f"recorded start_identity={expected_start_id!r}, actual={actual_start_id!r}"
            )
        actual_pgid = get_process_pgid(pid)
        if actual_pgid is None or actual_pgid != expected_pgid:
            raise OwnershipError(
                f"process group mismatch for pid={pid}: recorded pgid={expected_pgid}, actual={actual_pgid}"
            )
        if expected_pgid == pid:
            _snapshot_verified_group_members(expected_pgid, verified_group_snapshots)
    else:
        if expected_pgid != pid:
            raise OwnershipError(
                f"leader pid={pid} is not alive and recorded pgid={expected_pgid} != pid; "
                "refusing to signal unverified process group"
            )
        live_members = get_process_group_members(expected_pgid)
        if not live_members:
            raise OwnershipError(
                f"leader pid={pid} is not alive and process group pgid={expected_pgid} has no "
                "verifiable live members; refusing to signal unverified process group"
            )
        known_snap: dict[int, str] = {}
        if type(record.get("verified_members")) is dict:
            for k, v in record["verified_members"].items():  # type: ignore[union-attr]
                with suppress(ValueError):
                    known_snap[int(k)] = str(v)
        if verified_group_snapshots is not None and expected_pgid in verified_group_snapshots:
            known_snap.update(verified_group_snapshots[expected_pgid])

        verified_members_count = 0
        for m_pid in live_members:
            m_start = get_process_start_identity(m_pid)
            if m_start is None:
                if not is_process_alive(m_pid):
                    continue
                raise OwnershipError(
                    f"cannot verify start_identity of surviving group member pid={m_pid} in pgid={expected_pgid}"
                )
            if m_pid in known_snap and known_snap[m_pid] == m_start:
                verified_members_count += 1
                continue
            env_map = get_process_environ(m_pid)
            if (
                env_map is not None
                and env_map.get("PAPER1_CAMPAIGN_ID") == expected_campaign_id
                and env_map.get("PAPER1_OWNERSHIP_TOKEN") == expected_token
            ):
                if verified_group_snapshots is not None:
                    verified_group_snapshots.setdefault(expected_pgid, {})[m_pid] = m_start
                verified_members_count += 1
                continue
            raise OwnershipError(
                f"leader pid={pid} is dead and surviving group member pid={m_pid} in pgid={expected_pgid} "
                "lacks verified campaign ownership; refusing to signal process group"
            )
        if verified_members_count == 0:
            raise OwnershipError(
                f"leader pid={pid} is not alive and process group pgid={expected_pgid} has no "
                "verifiable live members; refusing to signal unverified process group"
            )


def _default_signal_sender(target_id: int, sig: int, *, use_pgid: bool = False) -> None:
    with suppress(ProcessLookupError):
        if use_pgid and target_id > 0 and target_id != os.getpgid(os.getpid()):
            os.killpg(target_id, sig)
        else:
            os.kill(target_id, sig)


def _resolve_unique_campaign_dir(base_or_campaign_dir: Path, campaign_id: str) -> Path:
    cid = validate_campaign_id(campaign_id)
    base = Path(base_or_campaign_dir)
    if base.name == cid:
        return base
    return resolve_campaign_dir(base, cid)


def _collect_targets_from_files(
    *,
    cid: str,
    lock_path: Path,
    owned_reg_path: Path,
    seen_target_pids: set[int],
    initial_lock_token: str | None = None,
    require_lock_or_active_reg: bool = False,
) -> tuple[list[dict[str, Any]], str | None]:
    new_targets: list[dict[str, Any]] = []
    lock_token = initial_lock_token

    if not lock_path.exists() and not lock_path.is_symlink():
        if owned_reg_path.exists() or owned_reg_path.is_symlink():
            if owned_reg_path.is_symlink() or not owned_reg_path.is_file():
                raise OwnershipError(f"corrupted owned-processes.json at {owned_reg_path}")
            try:
                reg_check = json.loads(owned_reg_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, ValueError) as exc:
                raise OwnershipError(f"corrupted owned-processes.json at {owned_reg_path}: {exc}") from exc
            if (
                type(reg_check) is not dict
                or reg_check.get("schema_version") != LAUNCHER_LOCK_SCHEMA_V2
                or reg_check.get("campaign_id") != cid
                or type(reg_check.get("owned_processes")) is not list
            ):
                raise OwnershipError(f"invalid owned-processes.json at {owned_reg_path}")
            if reg_check.get("status") in {"ACTIVE", "STOPPING"} or not require_lock_or_active_reg:
                for reg_item in reg_check["owned_processes"]:
                    if type(reg_item) is not dict:
                        raise OwnershipError(f"corrupted entry in {owned_reg_path}")
                    validated_reg = _validate_lock_record_dict(
                        reg_item,
                        expected_campaign_id=cid,
                        expected_token=lock_token,
                    )
                    lock_token = lock_token or str(validated_reg["ownership_token"])
                    if int(validated_reg["pid"]) not in seen_target_pids:
                        new_targets.append(validated_reg)
                        seen_target_pids.add(int(validated_reg["pid"]))
        return new_targets, lock_token

    if lock_path.is_symlink() or not lock_path.is_file():
        raise OwnershipError(f"corrupted or symlinked launcher lock at {lock_path}")
    try:
        lock_payload = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise OwnershipError(f"corrupted launcher lock JSON at {lock_path}: {exc}") from exc
    if type(lock_payload) is not dict:
        raise OwnershipError(f"corrupted launcher lock at {lock_path}: root must be a JSON object")
    if lock_payload.get("schema_version") != LAUNCHER_LOCK_SCHEMA_V2:
        raise OwnershipError(
            f"unverified or legacy launcher lock schema at {lock_path}: "
            f"{lock_payload.get('schema_version')!r}"
        )

    launcher_rec = _validate_lock_record_dict(
        lock_payload,
        expected_campaign_id=cid,
        expected_token=lock_token,
    )
    lock_token = str(launcher_rec["ownership_token"])
    # Place launcher FIRST before children so the launcher cannot spawn new children while children are being stopped
    if int(launcher_rec["pid"]) != os.getpid() and int(launcher_rec["pid"]) not in seen_target_pids:
        new_targets.append(launcher_rec)
        seen_target_pids.add(int(launcher_rec["pid"]))

    raw_owned_list = lock_payload.get("owned_processes", [])
    if type(raw_owned_list) is not list:
        raise OwnershipError(f"corrupted owned_processes list in {lock_path}")

    for item in raw_owned_list:
        if type(item) is not dict:
            raise OwnershipError(f"corrupted owned_processes entry in {lock_path}")
        validated_item = _validate_lock_record_dict(
            item,
            expected_campaign_id=cid,
            expected_token=lock_token,
        )
        if int(validated_item["pid"]) not in seen_target_pids:
            new_targets.append(validated_item)
            seen_target_pids.add(int(validated_item["pid"]))

    if owned_reg_path.exists() or owned_reg_path.is_symlink():
        if owned_reg_path.is_symlink() or not owned_reg_path.is_file():
            raise OwnershipError(f"corrupted or symlinked owned-processes.json at {owned_reg_path}")
        try:
            reg_payload = json.loads(owned_reg_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise OwnershipError(f"corrupted owned-processes.json at {owned_reg_path}: {exc}") from exc
        if (
            type(reg_payload) is not dict
            or reg_payload.get("schema_version") != LAUNCHER_LOCK_SCHEMA_V2
            or reg_payload.get("campaign_id") != cid
            or type(reg_payload.get("owned_processes")) is not list
        ):
            raise OwnershipError(f"invalid owned-processes.json schema or campaign_id at {owned_reg_path}")
        for reg_item in reg_payload["owned_processes"]:
            if type(reg_item) is not dict:
                raise OwnershipError(f"corrupted entry in {owned_reg_path}")
            validated_reg = _validate_lock_record_dict(
                reg_item,
                expected_campaign_id=cid,
                expected_token=lock_token,
            )
            if int(validated_reg["pid"]) not in seen_target_pids:
                new_targets.append(validated_reg)
                seen_target_pids.add(int(validated_reg["pid"]))

    return new_targets, lock_token


# T9 rerun (2026-11-23, D2/D3, Category A): every vLLM server the lifecycle manager spawns is recorded
# in manifest/lifecycle-servers.json at spawn time, before the health check, and removed once its stop
# is confirmed. stop-owned reads it, together with the process that holds the lifecycle port and any
# vLLM server whose environment points into the campaign directory. In T9 a /metrics failure left a
# server running that no registry knew about, and stop-owned returned 0 with nothing stopped.
LIFECYCLE_SERVERS_RELPATH = Path("manifest") / "lifecycle-servers.json"
LIFECYCLE_SERVERS_SCHEMA = "paper1-nvidia-lifecycle-servers-v1"
_VLLM_SERVER_MODULE = "vllm.entrypoints.openai.api_server"


def _lifecycle_registry_path(campaign_dir: Path) -> Path:
    return Path(campaign_dir) / LIFECYCLE_SERVERS_RELPATH


def _read_lifecycle_registry(campaign_dir: Path) -> dict[str, Any]:
    path = _lifecycle_registry_path(campaign_dir)
    if path.is_symlink():
        raise OwnershipError(f"symlinked {path}")
    if not path.is_file():
        return {"schema_version": LIFECYCLE_SERVERS_SCHEMA, "servers": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if type(data) is not dict or data.get("schema_version") != LIFECYCLE_SERVERS_SCHEMA or type(data.get("servers")) is not dict:
        raise OwnershipError(f"invalid {path}")
    return data


def record_lifecycle_server(campaign_dir: Path, *, pid: int, pgid: int | None, start_identity: str | None,
                            port: int, server_tag: str) -> None:
    data = _read_lifecycle_registry(campaign_dir)
    data["servers"][str(int(pid))] = {
        "pid": int(pid), "pgid": int(pgid) if pgid else None, "start_identity": start_identity,
        "port": int(port), "server_tag": server_tag,
        "spawned_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    path = _lifecycle_registry_path(campaign_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_atomic_json(path, data)


def forget_lifecycle_server(campaign_dir: Path, pid: int) -> None:
    path = _lifecycle_registry_path(campaign_dir)
    if not path.is_file() or path.is_symlink():
        return
    data = _read_lifecycle_registry(campaign_dir)
    if data["servers"].pop(str(int(pid)), None) is not None:
        _write_atomic_json(path, data)


def _proc_cmdline(pid: int, proc_root: Path = Path("/proc")) -> list[str]:
    try:
        raw = (proc_root / str(pid) / "cmdline").read_bytes()
    except OSError:
        return []
    return [a for a in raw.decode("utf-8", "replace").split("\0") if a]


def _proc_environ_mentions(pid: int, needle: str, proc_root: Path = Path("/proc")) -> bool:
    try:
        raw = (proc_root / str(pid) / "environ").read_bytes()
    except OSError:
        return False
    return needle.encode() in raw


def _is_vllm_server(pid: int, proc_root: Path = Path("/proc")) -> bool:
    return _VLLM_SERVER_MODULE in _proc_cmdline(pid, proc_root)


def port_holder_pids(port: int, proc_root: Path = Path("/proc")) -> list[int] | None:
    """PIDs holding a listening TCP socket on ``port`` (Linux /proc). None where /proc is unavailable."""
    from paper1.nvidia_qualification import _read_listening_rows, _socket_owners

    if not (proc_root / "net" / "tcp").exists():
        return None
    rows: list[tuple[str, int, int]] = []
    for name in ("tcp", "tcp6"):
        got = _read_listening_rows(proc_root / "net" / name)
        if got:
            rows.extend(got)
    inodes = {inode for _addr, p, inode in rows if p == int(port)}
    if not inodes:
        return []
    owners, _complete = _socket_owners(inodes, proc_root)
    return sorted({int(o["pid"]) for held in owners.values() for o in held})


def port_is_free(port: int) -> bool:
    import socket

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", int(port)))
        return True
    except OSError:
        return False


def _port_free_within(port: int, timeout_s: float) -> bool:
    deadline = time.monotonic() + max(0.0, float(timeout_s))
    while not port_is_free(port):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)
    return True


def _signal_and_wait(pid: int, pgid: int | None, term_timeout_s: float, kill_timeout_s: float) -> bool:
    use_pg = bool(pgid) and pgid > 0 and pgid != os.getpgid(os.getpid())
    for sig, wait_s in ((signal.SIGTERM, term_timeout_s), (signal.SIGKILL, kill_timeout_s)):
        with suppress(OSError):
            if use_pg:
                os.killpg(int(pgid), sig)
            else:
                os.kill(int(pid), sig)
        deadline = time.monotonic() + max(0.05, float(wait_s))
        while time.monotonic() < deadline:
            if not is_process_alive(int(pid)):
                return True
            time.sleep(0.05)
    return not is_process_alive(int(pid))


def stop_lifecycle_servers(campaign_dir: Path, *, port: int, term_timeout_s: float = 5.0,
                           kill_timeout_s: float = 5.0, proc_root: Path = Path("/proc")) -> dict[str, Any]:
    """Stop the campaign's vLLM servers: registry entries, the vLLM process holding ``port``, and vLLM
    servers whose environment points into the campaign directory. Raises ProcessStopError when the port
    is still bound or a matching server still lives afterwards."""
    cdir = Path(campaign_dir)
    targets: dict[int, dict[str, Any]] = {}
    for entry in _read_lifecycle_registry(cdir)["servers"].values():
        pid = int(entry["pid"])
        if is_process_alive(pid) and (
            entry.get("start_identity") is None or get_process_start_identity(pid) == entry.get("start_identity")
        ):
            targets[pid] = {"pgid": entry.get("pgid"), "found_by": "registry"}
    holders = port_holder_pids(port, proc_root)
    for pid in holders or []:
        if _is_vllm_server(pid, proc_root):
            targets.setdefault(pid, {"pgid": get_process_pgid(pid), "found_by": "port_owner"})
    if proc_root.is_dir():
        for entry in proc_root.iterdir():
            if entry.name.isdigit() and int(entry.name) not in targets:
                pid = int(entry.name)
                if _is_vllm_server(pid, proc_root) and _proc_environ_mentions(pid, str(cdir), proc_root):
                    targets[pid] = {"pgid": get_process_pgid(pid), "found_by": "environ_campaign_dir"}
    stopped, failed = [], []
    for pid, info in sorted(targets.items()):
        (stopped if _signal_and_wait(pid, info.get("pgid"), term_timeout_s, kill_timeout_s) else failed).append(
            {"pid": pid, "found_by": info["found_by"]})
        if not is_process_alive(pid):
            forget_lifecycle_server(cdir, pid)
    deadline = time.monotonic() + 10.0
    while not port_is_free(port) and time.monotonic() < deadline:
        time.sleep(0.1)
    remaining = port_holder_pids(port, proc_root)
    report = {"port": int(port), "stopped": stopped, "failed": failed, "port_free": port_is_free(port),
              "port_holders_after": remaining}
    if failed or not report["port_free"]:
        raise ProcessStopError(f"STOP_OWNED_INCOMPLETE: {json.dumps(report, sort_keys=True)}")
    return report


def _seal_left_over_admission_sessions(cdir: Path) -> None:
    """Seal the campaign's unsealed session traces with ``stop_mode="stop_owned"``; never raises."""
    from paper1.nvidia_raw_evidence import seal_unsealed_admission_sessions

    with suppress(Exception):
        seal_unsealed_admission_sessions(cdir, stop_mode="stop_owned")


def stop_owned_campaign(
    campaign_dir: Path,
    *,
    campaign_id: str,
    term_timeout_s: float = 2.0,
    kill_timeout_s: float = 2.0,
    signal_sender: Callable[..., None] | None = None,
) -> dict[str, object]:
    """Verify ownership of recorded campaign processes, terminate via SIGTERM->SIGKILL, and release lock."""
    cid = validate_campaign_id(campaign_id)
    cdir = _resolve_unique_campaign_dir(campaign_dir, cid)
    legacy_lock = cdir.parent / "manifest" / "launcher.lock.json"
    if legacy_lock.exists() or legacy_lock.is_symlink():
        raise OwnershipError(f"unverified legacy launcher lock at {legacy_lock}")

    manifest_dir = cdir / "manifest"
    lock_path = manifest_dir / "launcher.lock.json"
    owned_reg_path = manifest_dir / "owned-processes.json"
    stop_fence_path = manifest_dir / "stop-in-progress.json"
    sender = signal_sender or _default_signal_sender

    seen_target_pids: set[int] = set()
    all_targets_by_pid: dict[int, dict[str, Any]] = {}
    verified_group_snapshots: dict[int, dict[int, str]] = {}
    lock_token: str | None = None

    initial_targets, lock_token = _collect_targets_from_files(
        cid=cid,
        lock_path=lock_path,
        owned_reg_path=owned_reg_path,
        seen_target_pids=seen_target_pids,
        initial_lock_token=None,
        require_lock_or_active_reg=True,
    )
    for t in initial_targets:
        all_targets_by_pid[int(t["pid"])] = t

    if not initial_targets and not lock_path.exists() and not lock_path.is_symlink():
        if _has_active_unconfirmed_workers(cid, cdir):
            raise ProcessStopError(
                f"unconfirmed in-process worker thread for {cid} is still alive; cannot confirm clean stop"
            )
        if owned_reg_path.is_file() and not owned_reg_path.is_symlink():
            reg_data = json.loads(owned_reg_path.read_text(encoding="utf-8"))
            if type(reg_data) is dict and reg_data.get("status") in {"ACTIVE", "STOPPING"}:
                reg_data["status"] = "STOPPED"
                _write_atomic_json(owned_reg_path, reg_data)
        cdir.mkdir(parents=True, exist_ok=True)
        # §6D.5 F1: nothing runs, so every left-over Condition C session can be sealed now.
        _seal_left_over_admission_sessions(cdir)
        report_empty: dict[str, object] = {
            "schema_version": STOP_OWNED_SCHEMA_V2,
            "campaign_id": cid,
            "stopped_owned_pid": None,
            "stopped_owned_pids": [],
            "terminated_via": "NONE",
            "lock_released": True,
            "provider_terminated": False,
        }
        _write_atomic_json(cdir / "stop-owned-report.json", report_empty)
        return report_empty

    # First verify ownership on ALL currently live initial targets BEFORE writing fence or sending signals
    for target in initial_targets:
        t_pid = int(target["pid"])
        t_pgid = int(target["pgid"])
        use_pg = t_pgid > 0 and t_pgid == t_pid and t_pgid != os.getpgid(os.getpid())
        if is_process_group_alive(t_pid, t_pgid if use_pg else None):
            _verify_live_process_matches_record(
                target,
                verified_group_snapshots=verified_group_snapshots,
            )

    # Mark campaign as STOPPING under ownership flock so spawn_owned_process blocks new spawns
    with _acquire_ownership_flock(manifest_dir):
        _write_atomic_json(
            stop_fence_path,
            {
                "schema_version": STOP_OWNED_SCHEMA_V2,
                "campaign_id": cid,
                "status": "STOPPING",
                "pid": os.getpid(),
            },
        )
        if lock_path.is_file() and not lock_path.is_symlink():
            with suppress(OSError, ValueError):
                lp = json.loads(lock_path.read_text(encoding="utf-8"))
                if type(lp) is dict:
                    lp["stopping"] = True
                    _write_atomic_json(lock_path, lp)
        if owned_reg_path.is_file() and not owned_reg_path.is_symlink():
            with suppress(OSError, ValueError):
                rp = json.loads(owned_reg_path.read_text(encoding="utf-8"))
                if type(rp) is dict and rp.get("status") == "ACTIVE":
                    rp["status"] = "STOPPING"
                    _write_atomic_json(owned_reg_path, rp)

    stopped_pids: list[int] = []
    terminated_methods: list[str] = []
    pending_batch = list(initial_targets)

    try:
        for _pass_idx in range(5):
            if not pending_batch:
                newly_discovered, lock_token = _collect_targets_from_files(
                    cid=cid,
                    lock_path=lock_path,
                    owned_reg_path=owned_reg_path,
                    seen_target_pids=seen_target_pids,
                    initial_lock_token=lock_token,
                    require_lock_or_active_reg=False,
                )
                for nt in newly_discovered:
                    all_targets_by_pid[int(nt["pid"])] = nt
                if not newly_discovered:
                    break
                for nt in newly_discovered:
                    t_pid = int(nt["pid"])
                    t_pgid = int(nt["pgid"])
                    use_pg = t_pgid > 0 and t_pgid == t_pid and t_pgid != os.getpgid(os.getpid())
                    if is_process_group_alive(t_pid, t_pgid if use_pg else None):
                        _verify_live_process_matches_record(
                            nt,
                            verified_group_snapshots=verified_group_snapshots,
                        )
                pending_batch = newly_discovered

            current_batch = pending_batch
            pending_batch = []

            for target in current_batch:
                t_pid = int(target["pid"])
                t_pgid = int(target["pgid"])
                use_pg = t_pgid > 0 and t_pgid == t_pid and t_pgid != os.getpgid(os.getpid())
                sig_target = t_pgid if use_pg else t_pid

                if not is_process_group_alive(t_pid, t_pgid if use_pg else None):
                    terminated_methods.append("ALREADY_DEAD")
                    continue

                _verify_live_process_matches_record(
                    target,
                    verified_group_snapshots=verified_group_snapshots,
                )
                sender(sig_target, int(signal.SIGTERM), use_pgid=use_pg)
                deadline_term = time.monotonic() + max(0.01, float(term_timeout_s))
                poll_term = min(0.01, max(0.002, float(term_timeout_s) / 10.0))
                while (
                    is_process_group_alive(t_pid, t_pgid if use_pg else None)
                    and time.monotonic() < deadline_term
                ):
                    time.sleep(poll_term)

                if not is_process_group_alive(t_pid, t_pgid if use_pg else None):
                    stopped_pids.append(t_pid)
                    terminated_methods.append("SIGTERM")
                    continue

                # Escalate to SIGKILL only after re-verifying start_identity / pgid / group member ownership
                _verify_live_process_matches_record(
                    target,
                    verified_group_snapshots=verified_group_snapshots,
                )
                sender(sig_target, int(signal.SIGKILL), use_pgid=use_pg)
                deadline_kill = time.monotonic() + max(0.01, float(kill_timeout_s))
                poll_kill = min(0.01, max(0.002, float(kill_timeout_s) / 10.0))
                while (
                    is_process_group_alive(t_pid, t_pgid if use_pg else None)
                    and time.monotonic() < deadline_kill
                ):
                    time.sleep(poll_kill)

                if is_process_group_alive(t_pid, t_pgid if use_pg else None):
                    raise ProcessStopError(
                        f"owned process pid={t_pid} (pgid={t_pgid}) did not terminate after SIGTERM and SIGKILL; "
                        "launcher lock retained"
                    )
                stopped_pids.append(t_pid)
                terminated_methods.append("SIGKILL")

        # Final quiescence check under ownership flock before releasing lock or writing STOPPED
        with _acquire_ownership_flock(manifest_dir):
            if _has_active_unconfirmed_workers(cid, cdir):
                raise ProcessStopError(
                    f"unconfirmed in-process worker thread for {cid} is still alive; launcher lock retained"
                )
            final_check_seen: set[int] = set()
            final_targets, _ = _collect_targets_from_files(
                cid=cid,
                lock_path=lock_path,
                owned_reg_path=owned_reg_path,
                seen_target_pids=final_check_seen,
                initial_lock_token=lock_token,
                require_lock_or_active_reg=False,
            )
            for ft in final_targets:
                all_targets_by_pid[int(ft["pid"])] = ft
            for check_target in all_targets_by_pid.values():
                c_pid = int(check_target["pid"])
                if c_pid == os.getpid():
                    continue
                c_pgid = int(check_target["pgid"])
                use_pg = c_pgid > 0 and c_pgid == c_pid and c_pgid != os.getpgid(os.getpid())
                if is_process_group_alive(c_pid, c_pgid if use_pg else None):
                    raise ProcessStopError(
                        f"owned process pid={c_pid} (pgid={c_pgid}) is still alive after stop_owned pass; "
                        "launcher lock retained"
                    )

            # §6D.5 F1 (review m1): every target is confirmed dead; seal the left-over Condition C
            # sessions while the lock and fence still keep a new launcher out.
            _seal_left_over_admission_sessions(cdir)
            if lock_path.exists() or lock_path.is_symlink():
                lock_path.unlink()
            if owned_reg_path.is_file() and not owned_reg_path.is_symlink():
                reg_data = json.loads(owned_reg_path.read_text(encoding="utf-8"))
                if type(reg_data) is dict:
                    reg_data["status"] = "STOPPED"
                    reg_data["stopped_owned_pids"] = stopped_pids
                    _write_atomic_json(owned_reg_path, reg_data)
            with suppress(FileNotFoundError):
                stop_fence_path.unlink()
    except BaseException:
        with suppress(FileNotFoundError):
            stop_fence_path.unlink()
        raise

    overall_method = "NONE"
    if "SIGKILL" in terminated_methods:
        overall_method = "SIGKILL"
    elif "SIGTERM" in terminated_methods:
        overall_method = "SIGTERM"
    elif "ALREADY_DEAD" in terminated_methods:
        overall_method = "ALREADY_DEAD"

    report: dict[str, object] = {
        "schema_version": STOP_OWNED_SCHEMA_V2,
        "campaign_id": cid,
        "stopped_owned_pid": stopped_pids[0] if stopped_pids else None,
        "stopped_owned_pids": stopped_pids,
        "terminated_via": overall_method,
        "lock_released": True,
        "provider_terminated": False,
    }
    _write_atomic_json(cdir / "stop-owned-report.json", report)
    return report


def _server_root_url(base_url: str) -> str:
    stripped = base_url.rstrip("/")
    if stripped.endswith("/v1"):
        return stripped[:-3]
    return stripped


def _check_http_health(base_url: str | None, timeout_s: float = 3.0) -> bool:
    import urllib.error
    import urllib.request

    if not base_url:
        return False
    health_url = _server_root_url(base_url) + "/health"
    try:
        req = urllib.request.Request(health_url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return bool(resp.status == 200)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False


def _fetch_prometheus_metrics(base_url: str, timeout_s: float = 5.0) -> dict[str, Any]:
    import urllib.error
    import urllib.request

    metrics_url = _server_root_url(base_url) + "/metrics"
    req = urllib.request.Request(metrics_url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            body = resp.read().decode("utf-8", errors="replace").strip()
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise OSError(f"failed to fetch Prometheus /metrics from {metrics_url}: {exc}") from exc

    running: float | None = None
    waiting: float | None = None
    if body.startswith("{"):
        try:
            parsed_json = json.loads(body)
        except (ValueError, TypeError) as exc:
            raise ValueError("invalid JSON in /metrics response") from exc
        if not isinstance(parsed_json, dict):
            raise ValueError("invalid /metrics JSON response: expected object")
        for k in ("running", "active_after_drain", "vllm:num_requests_running", "vllm_num_requests_running"):
            if k in parsed_json and parsed_json[k] is not None and not isinstance(parsed_json[k], bool):
                running = float(parsed_json[k])
                break
        for k in ("waiting", "waiting_after_drain", "vllm:num_requests_waiting", "vllm_num_requests_waiting"):
            if k in parsed_json and parsed_json[k] is not None and not isinstance(parsed_json[k], bool):
                waiting = float(parsed_json[k])
                break
    else:
        for line in body.splitlines():
            line_s = line.strip()
            if not line_s or line_s.startswith("#"):
                continue
            parts = line_s.split()
            if len(parts) >= 2:
                metric_name = parts[0].split("{", 1)[0]
                val_str = parts[1]
                try:
                    val_num = float(val_str)
                except ValueError:
                    continue
                if metric_name in ("vllm:num_requests_running", "vllm_num_requests_running"):
                    running = (running or 0.0) + val_num
                elif metric_name in ("vllm:num_requests_waiting", "vllm_num_requests_waiting"):
                    waiting = (waiting or 0.0) + val_num

    if (
        running is None
        or waiting is None
        or not math.isfinite(running)
        or not math.isfinite(waiting)
        or running < 0.0
        or waiting < 0.0
    ):
        raise ValueError("missing or invalid required running/waiting gauges in /metrics response")
    return {
        "drained": bool(running == 0.0 and waiting == 0.0),
        "running": float(running),
        "waiting": float(waiting),
    }


LOCKED_SERVING_VALUE_FLAGS: dict[str, str] = {
    "--dtype": "bfloat16",
    "--tensor-parallel-size": "1",
    "--pipeline-parallel-size": "1",
    "--max-model-len": "8192",
    "--max-num-seqs": "16",
    "--max-num-batched-tokens": "8192",
    "--scheduling-policy": "fcfs",
    "--gpu-memory-utilization": "0.90",
    "--kv-cache-dtype": "auto",
    "--host": "127.0.0.1",
}

LOCKED_SERVING_REQUIRED_BOOL_FLAGS: frozenset[str] = frozenset(
    {
        "--no-async-scheduling",
        "--enable-chunked-prefill",
        "--no-enable-prefix-caching",
        "--enable-per-request-metrics",
    }
)

MANAGED_SERVER_VALUE_FLAGS: frozenset[str] = frozenset(
    {
        "--model",
        "--served-model-name",
        "--port",
        "--seed",
    }
)

FORBIDDEN_SERVING_FLAGS: frozenset[str] = frozenset(
    {
        "--async-scheduling",
        "--no-enable-chunked-prefill",
        "--disable-chunked-prefill",
        "--enable-prefix-caching",
        "--no-enable-per-request-metrics",
        "--disable-per-request-metrics",
        "--disable-log-stats",
        # Request/output logging would write prompt text into the vLLM log (2026-11-20, audit item 2).
        "--enable-log-requests",
        "--enable-log-outputs",
        "--enforce-eager",
        "-tp",
        "-pp",
    }
)


def _normalize_cli_flag_token(raw_token: str) -> tuple[str, str | None]:
    """Normalize a CLI token into (canonical_flag_name, optional_inline_value)."""
    tok = str(raw_token).strip()
    if not tok.startswith("-"):
        return "", None
    if "=" in tok:
        flag_part, inline_val = tok.split("=", 1)
    else:
        flag_part, inline_val = tok, None
    if flag_part.startswith("--"):
        norm_flag = "--" + flag_part[2:].replace("_", "-").lower()
    else:
        norm_flag = flag_part.lower()
    return norm_flag, inline_val


def validate_locked_server_command(cmd: Sequence[str] | str) -> list[str]:
    """Validate that a vLLM server command strictly satisfies the locked serving contract without overrides."""
    import shlex

    if isinstance(cmd, str):
        try:
            tokens = shlex.split(cmd)
        except ValueError as exc:
            raise ValueError(f"malformed server command string: {exc}") from exc
    elif isinstance(cmd, Sequence) and not isinstance(cmd, (bytes, bytearray)):
        tokens = [str(t) for t in cmd]
    else:
        raise ValueError("server command must be a sequence of strings or a command string")  # noqa: TRY004

    if len(tokens) < 3 or not tokens[0].strip():
        raise ValueError("server command is incomplete or missing interpreter")

    value_flag_values: dict[str, list[str]] = {}
    bool_flag_counts: dict[str, int] = {}

    i = 0
    while i < len(tokens):
        tok = tokens[i]
        norm_flag, inline_val = _normalize_cli_flag_token(tok)
        if not norm_flag or norm_flag == "-m":
            i += 1
            continue

        if norm_flag in FORBIDDEN_SERVING_FLAGS:
            raise ValueError(f"forbidden serving flag {tok!r} violates locked contract")

        if norm_flag in LOCKED_SERVING_REQUIRED_BOOL_FLAGS:
            if inline_val is not None and inline_val.strip().lower() not in ("true", "1"):
                raise ValueError(
                    f"locked boolean flag {tok!r} cannot be overridden via inline value {inline_val!r}"
                )
            if (
                inline_val is None
                and i + 1 < len(tokens)
                and tokens[i + 1].strip().lower() in ("false", "0", "no")
            ):
                raise ValueError(
                    f"locked boolean flag {tok!r} cannot be negated by {tokens[i + 1]!r}"
                )
            bool_flag_counts[norm_flag] = bool_flag_counts.get(norm_flag, 0) + 1
            i += 1
            continue

        if norm_flag in LOCKED_SERVING_VALUE_FLAGS or norm_flag in MANAGED_SERVER_VALUE_FLAGS:
            if inline_val is not None:
                val = inline_val
                i += 1
            else:
                if i + 1 >= len(tokens):
                    raise ValueError(f"flag {tok!r} is missing its value argument")
                val = tokens[i + 1]
                i += 2
            value_flag_values.setdefault(norm_flag, []).append(val)
            continue

        i += 1

    for flag, expected_val in LOCKED_SERVING_VALUE_FLAGS.items():
        vals = value_flag_values.get(flag, [])
        if len(vals) == 0:
            raise ValueError(f"missing required locked serving flag {flag}")
        if len(vals) > 1:
            raise ValueError(f"duplicate or overridden locked serving flag {flag}: {vals}")
        if vals[0] != expected_val:
            raise ValueError(
                f"locked serving flag {flag} value {vals[0]!r} != expected {expected_val!r}"
            )

    for managed_flag in ("--model", "--served-model-name", "--port"):
        vals = value_flag_values.get(managed_flag, [])
        if len(vals) != 1 or not vals[0].strip():
            raise ValueError(
                f"managed server flag {managed_flag} must appear exactly once with a non-empty value (got {vals})"
            )

    if "--seed" in value_flag_values and len(value_flag_values["--seed"]) > 1:
        raise ValueError(f"duplicate --seed flag: {value_flag_values['--seed']}")

    for bool_flag in LOCKED_SERVING_REQUIRED_BOOL_FLAGS:
        count = bool_flag_counts.get(bool_flag, 0)
        if count == 0:
            raise ValueError(f"missing required locked boolean flag {bool_flag}")
        if count > 1:
            raise ValueError(f"duplicate locked boolean flag {bool_flag} (appeared {count} times)")

    return tokens


def canonicalize_serving_config_from_command(cmd: Sequence[str] | str) -> str:
    """Validate a server command and render its canonical serving-contract flag string."""
    tokens = validate_locked_server_command(cmd)
    extra_tokens: list[str] = []

    i = 0
    if i < len(tokens) and not tokens[i].startswith("-"):
        i += 1
    if i + 1 < len(tokens) and tokens[i] == "-m":
        i += 2
    elif i < len(tokens) and tokens[i] == "serve":
        i += 1

    while i < len(tokens):
        tok = tokens[i]
        norm_flag, inline_val = _normalize_cli_flag_token(tok)
        if norm_flag in LOCKED_SERVING_VALUE_FLAGS or norm_flag in MANAGED_SERVER_VALUE_FLAGS:
            i += 1 if inline_val is not None else 2
            continue
        if norm_flag in LOCKED_SERVING_REQUIRED_BOOL_FLAGS:
            i += 1
            continue
        extra_tokens.append(tok)
        i += 1

    canonical_parts = [
        "vllm serve",
        "--dtype bfloat16",
        "--enable-chunked-prefill",
        "--enable-per-request-metrics",
        "--gpu-memory-utilization 0.90",
        "--host 127.0.0.1",
        "--kv-cache-dtype auto",
        "--max-model-len 8192",
        "--max-num-batched-tokens 8192",
        "--max-num-seqs 16",
        "--no-async-scheduling",
        "--no-enable-prefix-caching",
        "--pipeline-parallel-size 1",
        "--scheduling-policy fcfs",
        "--tensor-parallel-size 1",
    ]
    if extra_tokens:
        canonical_parts.append(" ".join(extra_tokens))
    return " ".join(canonical_parts)


def condition_c_admission_log_path_for_start(log_dir: Path, model_id: str) -> Path:
    """First unused Condition C trace path in ``log_dir`` for one server start.

    The admission writer claims its trace, receipt and marker paths exclusively and never
    reuses an existing one, so every Condition C start (qualify blocks, then ``collect``) needs
    a fresh file: ``admission-{model_id}-c.jsonl`` for the first start, then
    ``admission-{model_id}-c-2.jsonl``, ``-3``, ... A name counts as used when the trace or any
    of its receipt/abort/confirm sidecars or its harness seal (§6D.5 F1) exists (I-1, v13).
    """
    from paper1.vllm_admission import (
        admission_seal_path,
        collector_abort_marker_path,
        collector_confirm_marker_path,
        collector_receipt_path,
    )

    n = 1
    while True:
        suffix = "" if n == 1 else f"-{n}"
        cand = Path(log_dir) / f"admission-{model_id}-c{suffix}.jsonl"
        claimed = (
            cand,
            collector_receipt_path(cand),
            collector_abort_marker_path(cand),
            collector_confirm_marker_path(cand),
            # Sample-size record §6D.5 F1: the harness seal sibling claims the name too.
            admission_seal_path(cand),
        )
        if not any(os.path.lexists(p) for p in claimed):
            return cand
        n += 1


class SingleGpuServerLifecycleManager:
    """Production server lifecycle manager for single-GPU vLLM execution.

    Coordinates quiescence, drain, process termination, TCP port release,
    server launch, and health verification across Conditions A/B/C and
    models main7b/external3b.
    """

    def __init__(
        self,
        campaign_dir: Path | str,
        runtime_cfg: Mapping[str, Any] | None = None,
        watchdog: Any = None,
        *,
        port: int | None = None,
        runtime: Any = None,
    ) -> None:
        self.campaign_dir = Path(campaign_dir)
        self.runtime_cfg = dict(runtime_cfg) if runtime_cfg is not None else {}
        self.watchdog = watchdog
        self.runtime = runtime

        self.port = resolve_lifecycle_port(self.runtime_cfg, port)

        self.active_condition: str | None = None
        self.active_model: str | None = None
        self.active_proc: Any = None
        self.active_pid: int | None = None
        self.active_pgid: int | None = None
        self.active_start_identity: str | None = None
        # Condition C trace file of the running server (None when its condition writes none);
        # the admission readers resolve the trace from here (I-1, v13).
        self.active_admission_log_path: str | None = None
        # Sample-size record §6D.5 F1: the harness seal written after the last confirmed server stop,
        # and every seal error so far (a seal error never fails a stop).
        self.last_admission_seal: dict[str, object] | None = None
        self.admission_seal_errors: list[str] = []
        self._sealed_admission_log_path: str | None = None
        self.running_processes: list[str] = []
        self.port_bound: bool = False
        self.quiescent_drained: bool = True
        self._unhealthy_startup_retained: bool = False
        self.transition_log: list[str] = []
        self.last_launched_cmd: tuple[str, ...] = ()
        self.last_observed_serving_config_sha256: str = ""
        self.serving_config_source: str = "unverified"

    def switch_condition(self, condition: str, model_id: str = "main7b") -> str:
        """Switch active server to specified condition and model (quiesce, stop, start, health)."""
        if (
            self.active_condition == condition
            and self.active_model == model_id
            and not self._unhealthy_startup_retained
            and (self.running_processes or self.active_proc is not None)
        ):
            self.transition_log.append(f"noop_switch condition={condition} model={model_id}")
            return self.get_base_url()

        self.drain_and_stop()

        return self.start_server(model_id=model_id, condition=condition)

    def transition_condition(self, condition: str, model_id: str = "main7b") -> str:
        """Alias for switch_condition."""
        return self.switch_condition(condition=condition, model_id=model_id)

    def switch_model(self, model_id: str, condition: str = "C") -> str:
        """Switch active server to specified model under condition (default 'C')."""
        return self.switch_condition(condition=condition, model_id=model_id)

    def transition_model(self, model_id: str, condition: str = "C") -> str:
        """Alias for switch_model."""
        return self.switch_model(model_id=model_id, condition=condition)

    def __call__(self, model_id: str, condition: str = "C") -> str:
        """Make manager callable for use as condition_switch_hook or server_switcher."""
        return self.switch_condition(condition=condition, model_id=model_id)

    def quiesce_and_drain(self, timeout_s: float = 30.0) -> None:
        """Poll Prometheus /metrics until active requests and waiting requests reach 0."""
        if (
            not self.running_processes
            and self.active_proc is None
            and self.active_pid is None
            and not self.port_bound
        ):
            self.quiescent_drained = True
            return

        self.quiescent_drained = False
        base_url = self.get_base_url()
        deadline = time.monotonic() + max(0.0, float(timeout_s))
        last_err: Exception | None = None
        last_prom: dict[str, Any] | None = None
        while True:
            try:
                prom = _fetch_prometheus_metrics(base_url, timeout_s=min(2.0, max(0.2, timeout_s)))
                last_prom = prom
                if prom.get("drained") is True and (
                    float(prom.get("running", -1.0)) == 0.0
                    and float(prom.get("waiting", -1.0)) == 0.0
                ):
                    self.quiescent_drained = True
                    return
            except (OSError, ValueError) as exc:
                last_err = exc
            if time.monotonic() >= deadline:
                break
            time.sleep(min(0.2, max(0.01, deadline - time.monotonic())))

        self.quiescent_drained = False
        if last_err is not None and last_prom is None:
            raise DrainFailureError(
                f"failed to verify quiescent drain at {base_url}: {last_err}"
            ) from last_err
        raise DrainFailureError(
            f"server at {base_url} did not drain within {timeout_s:.1f}s (last_metrics={last_prom})"
        )

    def stop_server(self, term_timeout_s: float = 5.0, kill_timeout_s: float = 5.0) -> None:
        """Stop server with graceful SIGTERM followed by SIGKILL on timeout."""
        self.drain_and_stop(term_timeout_s=term_timeout_s, kill_timeout_s=kill_timeout_s)

    def _is_owned_process_dead(
        self,
        pid_int: int | None,
        pgid: int | None,
        expected_start_id: str | None,
    ) -> bool:
        if (
            self.active_proc is not None
            and hasattr(self.active_proc, "poll")
            and self.active_proc.poll() is None
        ):
            return False
        if pid_int is not None:
            current_start_id = get_process_start_identity(pid_int)
            if (
                expected_start_id is not None
                and current_start_id is not None
                and current_start_id != expected_start_id
            ):
                return not (
                    pgid
                    and pgid > 0
                    and pgid != os.getpgid(os.getpid())
                    and is_process_group_alive(0, pgid)
                )
            if is_process_group_alive(pid_int, pgid):
                return False
        return True

    def _terminate_owned_process_and_release_port(
        self,
        server_label: str,
        *,
        term_timeout_s: float = 5.0,
        kill_timeout_s: float = 5.0,
        stop_mode: str = "no_drain",
    ) -> None:
        eff_term_timeout = float(self.runtime_cfg.get("term_timeout_s", term_timeout_s))
        eff_kill_timeout = float(self.runtime_cfg.get("kill_timeout_s", kill_timeout_s))
        pid = self.active_pid or (getattr(self.active_proc, "pid", None))
        pgid = self.active_pgid
        expected_start_id = self.active_start_identity

        if pid is not None:
            pid_int = int(pid)
            if self._is_owned_process_dead(pid_int, pgid, expected_start_id):
                dead = True
            else:
                if self.active_proc is not None and hasattr(self.active_proc, "terminate"):
                    with suppress(Exception):
                        self.active_proc.terminate()
                pid_matches = (
                    expected_start_id is None
                    or get_process_start_identity(pid_int) == expected_start_id
                )
                with suppress(OSError):
                    if pgid and pgid > 0 and pgid != os.getpgid(os.getpid()):
                        os.killpg(pgid, signal.SIGTERM)
                    elif pid_matches:
                        os.kill(pid_int, signal.SIGTERM)

                t0 = time.monotonic()
                dead = False
                while time.monotonic() - t0 < eff_term_timeout:
                    if self._is_owned_process_dead(pid_int, pgid, expected_start_id):
                        dead = True
                        break
                    time.sleep(0.05)

                if not dead:
                    if self.active_proc is not None and hasattr(self.active_proc, "kill"):
                        with suppress(Exception):
                            self.active_proc.kill()
                    pid_matches = (
                        expected_start_id is None
                        or get_process_start_identity(pid_int) == expected_start_id
                    )
                    with suppress(OSError):
                        if pgid and pgid > 0 and pgid != os.getpgid(os.getpid()):
                            os.killpg(pgid, signal.SIGKILL)
                        elif pid_matches:
                            os.kill(pid_int, signal.SIGKILL)
                    t1 = time.monotonic()
                    while time.monotonic() - t1 < eff_kill_timeout:
                        if self._is_owned_process_dead(pid_int, pgid, expected_start_id):
                            dead = True
                            break
                        time.sleep(0.05)

            if not dead:
                raise ProcessStopError(f"failed to stop server process pid={pid_int} for {server_label}")

        elif self.active_proc is not None:
            if hasattr(self.active_proc, "terminate"):
                self.active_proc.terminate()
            if (
                hasattr(self.active_proc, "poll")
                and self.active_proc.poll() is None
                and hasattr(self.active_proc, "kill")
            ):
                self.active_proc.kill()
            if hasattr(self.active_proc, "poll") and self.active_proc.poll() is None:
                raise ProcessStopError(f"failed to stop server process handle for {server_label}")

        # The process group is confirmed dead here: seal the Condition C session trace (§6D.5 F1).
        self._seal_active_admission_trace(stop_mode)

        if self.active_proc is not None and hasattr(self.active_proc, "wait"):
            with suppress(Exception):
                self.active_proc.wait(timeout=1.0)

        self.transition_log.append(f"stop_sigterm server={server_label}")
        port_timeout = float(self.runtime_cfg.get("port_release_timeout_s", 10.0))
        if not self._wait_for_port_release(self.port, timeout_s=port_timeout):
            raise ProcessStopError(f"port {self.port} was not released after stopping {server_label}")

        if pid is not None:
            with suppress(OSError, ValueError, OwnershipError):
                forget_lifecycle_server(self.campaign_dir, int(pid))
        if self.running_processes:
            self.running_processes.pop()
        self.active_proc = None
        self.active_pid = None
        self.active_pgid = None
        self.active_start_identity = None
        self.active_admission_log_path = None
        self.port_bound = False
        self.active_condition = None
        self.active_model = None
        self._unhealthy_startup_retained = False
        self.transition_log.append(f"port_released port={self.port}")

    def _seal_active_admission_trace(self, stop_mode: str) -> None:
        """Seal the running server's Condition C trace from the file (§6D.5 F1); never raises."""
        log_path = self.active_admission_log_path
        if not log_path:
            return
        if log_path == self._sealed_admission_log_path and self.last_admission_seal is not None:
            # Review m2: a stop retried after a port-release failure keeps the seal it already wrote.
            return
        from paper1.vllm_admission import seal_trace_from_file

        name = Path(log_path).name
        try:
            seal = seal_trace_from_file(Path(log_path), stop_mode=stop_mode)
        except Exception as exc:  # noqa: BLE001 - a seal error is reported, never raised from a stop
            self.last_admission_seal = None
            self.admission_seal_errors.append(f"{name}:{type(exc).__name__}")
            self.transition_log.append(f"admission_seal_error trace={name} error={type(exc).__name__}")
            return
        self.last_admission_seal = seal
        self._sealed_admission_log_path = log_path
        self.transition_log.append(f"admission_seal status={seal['status']} trace={name}")

    def stop_without_drain(self, term_timeout_s: float = 5.0, kill_timeout_s: float = 5.0) -> None:
        """Run-limits record L4, ruling R14: after a local run failure, terminate the server (SIGTERM, then
        SIGKILL within the term/kill timeouts) WITHOUT the quiesce/drain wait, confirm the port is released
        (``ProcessStopError`` otherwise) and reset this manager's state, so that the next
        ``switch_model`` starts a fresh server even for the same model. A no-op when nothing runs."""
        if (
            self.running_processes
            or self.active_proc is not None
            or self.active_pid is not None
            or self.port_bound
        ):
            prior = (
                self.running_processes[-1]
                if self.running_processes
                else f"{self.active_model or 'server'}-{self.active_condition or 'unknown'}"
            )
            self.transition_log.append(f"stop_without_drain server={prior}")
            self._terminate_owned_process_and_release_port(
                prior,
                term_timeout_s=term_timeout_s,
                kill_timeout_s=kill_timeout_s,
                stop_mode="no_drain",
            )
        self.active_condition = None
        self.active_model = None

    def drain_and_stop(self, term_timeout_s: float = 5.0, kill_timeout_s: float = 5.0) -> None:
        """Quiesce in-flight requests, terminate server process via SIGTERM->SIGKILL, and verify port release."""
        if (
            self.running_processes
            or self.active_proc is not None
            or self.active_pid is not None
            or self.port_bound
        ):
            prior = (
                self.running_processes[-1]
                if self.running_processes
                else f"{self.active_model or 'server'}-{self.active_condition or 'unknown'}"
            )
            drain_error: DrainFailureError | None = None
            # §6D.5 F1: a server retained after an unhealthy start-up is stopped without a drain.
            seal_mode = "startup_failure" if self._unhealthy_startup_retained else "drain"
            if not self._unhealthy_startup_retained:
                self.transition_log.append(f"drain_quiescence server={prior}")
                drain_timeout = float(self.runtime_cfg.get("drain_timeout_s", 30.0))
                try:
                    self.quiesce_and_drain(timeout_s=drain_timeout)
                except DrainFailureError as exc:
                    # T9 rerun (D2): a failed drain check must not leave the server running. It is
                    # stopped, and the drain failure is still raised to the caller.
                    drain_error = exc
                    self.transition_log.append(f"drain_failed_stopping_anyway server={prior}")
            self._terminate_owned_process_and_release_port(
                prior,
                term_timeout_s=term_timeout_s,
                kill_timeout_s=kill_timeout_s,
                stop_mode="drain_failed" if drain_error is not None else seal_mode,
            )
            if drain_error is not None:
                raise drain_error

        self.active_condition = None
        self.active_model = None

    def start_server(
        self,
        model_id: str,
        condition: str = "C",
        startup_timeout_s: float = 180.0,
    ) -> str:
        """Spawn target model/condition server and poll /health until HTTP 200."""
        if (
            self.running_processes
            or self.active_proc is not None
            or self.active_pid is not None
            or self.port_bound
        ):
            raise RuntimeError(
                f"cannot start server {model_id}-{condition}: prior server still active or port {self.port} still marked bound"
            )
        server_tag = f"{model_id}-{condition}"
        self.transition_log.append(f"start server={server_tag} port={self.port}")

        eff_timeout = float(self.runtime_cfg.get("startup_timeout_s", startup_timeout_s))
        spawn_fn = self.runtime_cfg.get("server_spawn_hook") or self.runtime_cfg.get("server_starter")
        spawned_proc: Any = None
        spawned_pid: int | None = None
        spawned_pgid: int | None = None
        spawned_start_id: str | None = None

        cmd, env = self._build_server_command(model_id, condition)
        launched_admission_log_path = env.get("PAPER1_ADMISSION_LOG_PATH")
        validate_locked_server_command(cmd)
        self._record_and_verify_launched_serving_config(cmd)

        will_spawn = callable(spawn_fn) or (
            self.runtime is not None and hasattr(self.runtime, "spawn_owned_process")
        ) or bool(self.runtime_cfg.get("require_spawn", True))
        if will_spawn and not _port_free_within(self.port, 2.0):
            holders = port_holder_pids(self.port)
            raise RuntimeError(
                f"PORT_IN_USE: port {self.port} is held by pid(s) {holders if holders is not None else 'unknown'}; "
                f"not starting {server_tag}. A server of an interrupted command (SIGKILL, crash) may still run; "
                f"this command never kills it. Recover with: paper1ctl stop-owned --campaign <id> --root <root>, "
                f"then run this command again"
            )

        if callable(spawn_fn):
            res = spawn_fn(model_id, condition)
            if hasattr(res, "pid") and res.pid is not None:
                spawned_proc = res
                spawned_pid = int(res.pid)
                spawned_pgid = get_process_pgid(spawned_pid) or spawned_pid
                spawned_start_id = get_process_start_identity(spawned_pid)
            elif isinstance(res, Mapping) and res.get("pid") is not None:
                spawned_pid = int(res["pid"])
                spawned_pgid = get_process_pgid(spawned_pid) or spawned_pid
                spawned_start_id = get_process_start_identity(spawned_pid)
            elif isinstance(res, int) and not isinstance(res, bool):
                spawned_pid = int(res)
                spawned_pgid = get_process_pgid(spawned_pid) or spawned_pid
                spawned_start_id = get_process_start_identity(spawned_pid)
            health_timeout = min(30.0, eff_timeout)
        elif self.runtime is not None and hasattr(self.runtime, "spawn_owned_process"):
            handle = self.runtime.spawn_owned_process(
                cmd,
                env=env,
                role=f"vllm-{model_id}-{condition}",
            )
            spawned_proc = handle
            spawned_pid = int(handle.pid)
            spawned_pgid = int(handle.pgid)
            spawned_start_id = handle.start_identity
            health_timeout = eff_timeout
        elif bool(self.runtime_cfg.get("require_spawn", True)):
            vllm_log_dir = self._vllm_log_dir()
            vllm_log_path: Path | None = None
            with suppress(OSError):
                vllm_log_dir.mkdir(parents=True, exist_ok=True)
                stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
                vllm_log_path = vllm_log_dir / f"{server_tag}-{stamp}-{secrets.token_hex(3)}.log"
            proc = subprocess.Popen(
                cmd,
                env=env,
                start_new_session=True,
                stdout=subprocess.PIPE if vllm_log_path is not None else subprocess.DEVNULL,
                stderr=subprocess.STDOUT if vllm_log_path is not None else subprocess.DEVNULL,
            )
            out_stream = getattr(proc, "stdout", None)
            if vllm_log_path is not None and out_stream is not None and hasattr(out_stream, "readline"):
                threading.Thread(
                    target=_pump_capped_log,
                    args=(out_stream, vllm_log_path, VLLM_LOG_CAP_BYTES),
                    name=f"vllm-log-{server_tag}",
                    daemon=True,
                ).start()
            spawned_proc = proc
            if proc.pid is not None:
                spawned_pid = int(proc.pid)
                spawned_pgid = get_process_pgid(spawned_pid) or spawned_pid
                spawned_start_id = get_process_start_identity(spawned_pid)
            health_timeout = min(eff_timeout, float(self.runtime_cfg.get("health_timeout_s", 30.0)))
        else:
            health_timeout = float(self.runtime_cfg.get("health_timeout_s", min(5.0, eff_timeout)))

        self.active_proc = spawned_proc
        self.active_pid = spawned_pid
        self.active_pgid = spawned_pgid
        self.active_start_identity = spawned_start_id
        if spawned_proc is not None or spawned_pid is not None:
            self.running_processes.append(server_tag)
            self.port_bound = True
            self.active_condition = condition
            self.active_model = model_id
            self.active_admission_log_path = launched_admission_log_path
            self.quiescent_drained = False
            if spawned_pid is not None:
                # Recorded before any check that can fail, so that every stop path can find it.
                record_lifecycle_server(self.campaign_dir, pid=spawned_pid, pgid=spawned_pgid,
                                        start_identity=spawned_start_id, port=self.port,
                                        server_tag=server_tag)
            self._unhealthy_startup_retained = True
            try:
                self._verify_spawned_process_cmdline(spawned_pid)
            except BaseException:
                with suppress(ProcessStopError):
                    self._terminate_owned_process_and_release_port(server_tag, stop_mode="startup_failure")
                raise

        startup_t0 = time.monotonic()
        try:
            healthy = self.wait_healthy(timeout_s=health_timeout)
        except BaseException:
            if spawned_proc is not None or spawned_pid is not None:
                self._unhealthy_startup_retained = True
                with suppress(ProcessStopError):
                    self._terminate_owned_process_and_release_port(server_tag, stop_mode="startup_failure")
            raise

        proc_alive = True
        if spawned_proc is not None and hasattr(spawned_proc, "poll"):
            if spawned_proc.poll() is not None:
                proc_alive = False
        elif (
            spawned_pid is not None
            and spawned_start_id is not None
            and (
                not is_process_alive(spawned_pid)
                or get_process_start_identity(spawned_pid) != spawned_start_id
            )
        ):
            proc_alive = False

        _append_startup_event(
            self._vllm_log_dir(),
            {
                "server": server_tag,
                "model_id": model_id,
                "condition": condition,
                "healthy": bool(healthy),
                "proc_alive": bool(proc_alive),
                "startup_s": round(time.monotonic() - startup_t0, 3),
                "health_timeout_s": float(health_timeout),
                "open_files_soft": _open_file_limits()[0],
                "open_files_hard": _open_file_limits()[1],
                "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
        )
        if not healthy or not proc_alive:
            if spawned_proc is not None or spawned_pid is not None:
                self._unhealthy_startup_retained = True
                try:
                    self._terminate_owned_process_and_release_port(server_tag, stop_mode="startup_failure")
                except ProcessStopError as stop_exc:
                    raise ProcessStopError(
                        f"server {server_tag} failed readiness verification on {self.get_base_url()} "
                        f"(healthy={healthy}, proc_alive={proc_alive}); cleanup failed: {stop_exc}"
                    ) from stop_exc
            raise RuntimeError(
                f"server {server_tag} failed readiness verification on {self.get_base_url()} "
                f"(healthy={healthy}, proc_alive={proc_alive})"
            )

        if not self.running_processes:
            self.running_processes.append(server_tag)
        self.port_bound = True
        self.active_condition = condition
        self.active_model = model_id
        self.quiescent_drained = False
        self._unhealthy_startup_retained = False
        return self.get_base_url()

    def _wait_for_port_release(self, port: int, timeout_s: float = 10.0) -> bool:
        """Verify TCP port is unbound and available."""
        import socket

        deadline = time.monotonic() + timeout_s
        while True:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    s.bind(("127.0.0.1", port))
                    return True
            except OSError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.1)
        return False

    def wait_healthy(self, timeout_s: float = 30.0) -> bool:
        """Poll /health until HTTP 200 is confirmed."""
        base_url = self.get_base_url()
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if _check_http_health(base_url, timeout_s=1.0):
                return True
            time.sleep(0.2)
        return _check_http_health(base_url, timeout_s=1.0)

    def get_base_url(self) -> str:
        configured = self.runtime_cfg.get("base_url")
        if configured:
            return str(configured)
        return f"http://127.0.0.1:{self.port}/v1"

    def _vllm_log_dir(self) -> Path:
        """``runtime_cfg["vllm_log_dir"]`` when set (a v4 FINAL collect: under ``sealed-final/logs/``,
        sample-size record 2026-12-04 §6A.9), else ``<campaign>/logs/vllm``."""
        configured = self.runtime_cfg.get("vllm_log_dir")
        return Path(str(configured)) if configured else self.campaign_dir / "logs" / "vllm"

    def _build_server_command(
        self, model_id: str, condition: str = "C"
    ) -> tuple[list[str], dict[str, str]]:
        env = dict(os.environ)
        if condition in ("A", "B"):
            env["PAPER1_ADMISSION_ENABLED"] = "0"
            env.pop("PAPER1_ADMISSION_LOG_PATH", None)
        else:
            env["PAPER1_ADMISSION_ENABLED"] = "1"
            adm_dir = self.runtime_cfg.get("admission_log_dir")
            explicit_adm_path = self.runtime_cfg.get("c_admission_log_path")
            if explicit_adm_path:
                adm_path = str(explicit_adm_path)
            else:
                log_dir = (
                    Path(str(adm_dir)) if adm_dir else self.campaign_dir / "logs" / "admission"
                )
                adm_path = str(condition_c_admission_log_path_for_start(log_dir, model_id))
            env["PAPER1_ADMISSION_LOG_PATH"] = adm_path

        # Note D1 (signed 2026-11-20): the engine stamps admission events with the campaign's
        # clock-domain label (vllm_admission.from_env reads PAPER1_CLOCK_DOMAIN_ID), the same
        # value the client side records, instead of the collector's built-in default.
        clock_domain = self.runtime_cfg.get("clock_domain_id")
        if isinstance(clock_domain, str) and clock_domain.strip():
            env["PAPER1_CLOCK_DOMAIN_ID"] = clock_domain.strip()

        cond_py_map = self.runtime_cfg.get("condition_pythonpath")
        if isinstance(cond_py_map, Mapping) and condition in cond_py_map:
            env["PYTHONPATH"] = str(cond_py_map[condition])

        # 1. Resolve Python binary: prioritize runtime_cfg["upstream_python"] -> env["PAPER1_UPSTREAM_PYTHON"] -> "python3"
        python_bin = "python3"
        cfg_py = self.runtime_cfg.get("upstream_python") or self.runtime_cfg.get("python_bin")
        if cfg_py is not None and str(cfg_py).strip():
            python_bin = str(cfg_py).strip()
        elif os.environ.get("PAPER1_UPSTREAM_PYTHON") and os.environ["PAPER1_UPSTREAM_PYTHON"].strip():
            python_bin = os.environ["PAPER1_UPSTREAM_PYTHON"].strip()

        # 2. Resolve model_path following 4-level priority order:
        # Priority 1: runtime_cfg[f"{model_id}_model_path"]
        model_path: str | None = None
        cfg_model_path = self.runtime_cfg.get(f"{model_id}_model_path")
        if cfg_model_path is not None and str(cfg_model_path).strip():
            model_path = str(cfg_model_path).strip()

        # Priority 2: prepared-assets-receipt.json materialized path for model_id
        if model_path is None:
            receipt_candidates: list[Path] = []
            for raw in (
                self.runtime_cfg.get("prepared_assets_receipt"),
                self.runtime_cfg.get("assets_receipt"),
                os.environ.get("PAPER1_PREPARED_ASSETS_RECEIPT"),
            ):
                if raw is not None and str(raw).strip():
                    p = Path(str(raw).strip())
                    receipt_candidates.append(p / "prepared-assets-receipt.json" if p.is_dir() else p)

            receipt_candidates.extend([
                self.campaign_dir / "prepared-assets-receipt.json",
                self.campaign_dir / "manifest" / "prepared-assets-receipt.json",
                self.campaign_dir / "assets" / "prepared-assets-receipt.json",
            ])

            env_root = os.environ.get("PAPER1_MODEL_ASSET_ROOT") or self.runtime_cfg.get("model_asset_root")
            if env_root and str(env_root).strip():
                rp = Path(str(env_root).strip())
                receipt_candidates.append(rp / "prepared-assets-receipt.json" if rp.is_dir() else rp)

            for cand in receipt_candidates:
                if cand.is_file() and not cand.is_symlink():
                    try:
                        receipt_data = json.loads(cand.read_text(encoding="utf-8"))
                        if isinstance(receipt_data, Mapping):
                            models = receipt_data.get("models")
                            if isinstance(models, Mapping) and model_id in models:
                                entry = models[model_id]
                                if isinstance(entry, Mapping):
                                    cand_dir = (
                                        entry.get("asset_dir")
                                        or entry.get("model_dir")
                                        or entry.get("path")
                                    )
                                    if cand_dir and str(cand_dir).strip():
                                        model_path = str(cand_dir).strip()
                                        break
                                elif isinstance(entry, str) and entry.strip():
                                    model_path = entry.strip()
                                    break
                            asset_root = receipt_data.get("asset_root")
                            if not model_path and asset_root and str(asset_root).strip():
                                cand_path = Path(str(asset_root).strip()) / model_id
                                model_path = str(cand_path)
                                break
                    except (OSError, json.JSONDecodeError):
                        continue

        # Priority 3: PAPER1_MODEL_ASSET_ROOT / model_id from environment
        if model_path is None:
            env_asset_root = (
                os.environ.get("PAPER1_MODEL_ASSET_ROOT")
                or self.runtime_cfg.get("model_asset_root")
                or self.runtime_cfg.get("model_assets_root")
            )
            if env_asset_root and str(env_asset_root).strip():
                model_path = str(Path(str(env_asset_root).strip()) / model_id)

        # Priority 4: campaign_dir / "models" / model_id fallback
        if model_path is None:
            model_path = str(self.campaign_dir / "models" / model_id)

        # 3. Formulate canonical locked serving flags (fail closed on contract overrides)
        raw_host = self.runtime_cfg.get("host")
        host = str(raw_host if raw_host is not None else "127.0.0.1").strip()
        if host != "127.0.0.1":
            raise ValueError(
                f"Locked serving contract violation: host={host!r} (expected '127.0.0.1')."
            )

        raw_gpu_mem = self.runtime_cfg.get("gpu_memory_utilization")
        if raw_gpu_mem is None or str(raw_gpu_mem).strip() == "":
            gpu_mem = "0.90"
        else:
            try:
                gpu_mem_val = float(str(raw_gpu_mem).strip())
            except ValueError as exc:
                raise ValueError(
                    f"Locked serving contract violation: invalid gpu_memory_utilization={raw_gpu_mem!r}."
                ) from exc
            if abs(gpu_mem_val - 0.90) > 1e-9:
                raise ValueError(
                    f"Locked serving contract violation: gpu_memory_utilization={raw_gpu_mem!r} (expected 0.90)."
                )
            gpu_mem = "0.90"

        for flag, expected_val in LOCKED_SERVING_VALUE_FLAGS.items():
            cfg_key = flag.lstrip("-").replace("-", "_")
            if cfg_key in ("host", "gpu_memory_utilization"):
                continue
            if cfg_key in self.runtime_cfg and self.runtime_cfg[cfg_key] is not None:
                actual_cfg_val = str(self.runtime_cfg[cfg_key]).strip()
                if actual_cfg_val != expected_val:
                    raise ValueError(
                        f"Locked serving contract violation: runtime_cfg[{cfg_key!r}]={self.runtime_cfg[cfg_key]!r} "
                        f"(expected {expected_val!r})."
                    )

        bool_cfg_invariants: dict[str, bool] = {
            "async_scheduling": False,
            "enable_chunked_prefill": True,
            "enable_prefix_caching": False,
            "enable_per_request_metrics": True,
            "enforce_eager": False,
        }
        for cfg_key, expected_bool in bool_cfg_invariants.items():
            if (
                cfg_key in self.runtime_cfg
                and self.runtime_cfg[cfg_key] is not None
                and bool(self.runtime_cfg[cfg_key]) is not expected_bool
            ):
                raise ValueError(
                    f"Locked serving contract violation: runtime_cfg[{cfg_key!r}]={self.runtime_cfg[cfg_key]!r} "
                    f"(expected {expected_bool!r})."
                )

        cmd = [
            python_bin,
            "-m",
            "vllm.entrypoints.openai.api_server",
            "--model",
            str(model_path),
            "--served-model-name",
            str(model_id),
            "--host",
            host,
            "--port",
            str(self.port),
            "--dtype",
            "bfloat16",
            "--tensor-parallel-size",
            "1",
            "--pipeline-parallel-size",
            "1",
            "--max-model-len",
            "8192",
            "--max-num-seqs",
            "16",
            "--max-num-batched-tokens",
            "8192",
            "--scheduling-policy",
            "fcfs",
            "--no-async-scheduling",
            "--enable-chunked-prefill",
            "--no-enable-prefix-caching",
            "--gpu-memory-utilization",
            gpu_mem,
            "--kv-cache-dtype",
            "auto",
            "--enable-per-request-metrics",
        ]

        seed_val = (
            self.runtime_cfg.get("seed")
            if self.runtime_cfg.get("seed") is not None
            else self.runtime_cfg.get("server_seed")
        )
        if seed_val is not None:
            cmd.extend(["--seed", str(seed_val)])

        protected_flags = (
            set(LOCKED_SERVING_VALUE_FLAGS.keys())
            | set(LOCKED_SERVING_REQUIRED_BOOL_FLAGS)
            | set(MANAGED_SERVER_VALUE_FLAGS)
            | set(FORBIDDEN_SERVING_FLAGS)
        )
        if seed_val is not None:
            protected_flags.add("--seed")

        for extra_key in ("extra_server_args", "extra_args"):
            if extra_key not in self.runtime_cfg or self.runtime_cfg[extra_key] is None:
                continue
            extra_args = self.runtime_cfg[extra_key]
            if isinstance(extra_args, (str, bytes)) or not isinstance(extra_args, (list, tuple)):
                raise ValueError(  # noqa: TRY004
                    f"Locked serving contract violation: {extra_key} must be a list or tuple of CLI tokens."
                )
            for raw_item in extra_args:
                item_str = str(raw_item).strip()
                if not item_str:
                    raise ValueError(
                        f"Locked serving contract violation: {extra_key} contains an empty CLI token."
                    )
                norm_flag, _ = _normalize_cli_flag_token(item_str)
                if norm_flag is not None and norm_flag in protected_flags:
                    raise ValueError(
                        f"Locked serving contract violation: {extra_key} cannot override, duplicate, or negate "
                        f"locked/managed serving flag {norm_flag!r} (token {item_str!r})."
                    )
                cmd.append(item_str)

        validate_locked_server_command(cmd)
        return cmd, env

    def _record_and_verify_launched_serving_config(self, cmd: Sequence[str]) -> None:
        """Record canonical serving config hash from validated launch command and verify parity if configured."""
        canonical = canonicalize_serving_config_from_command(cmd)
        observed_sha = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        self.last_launched_cmd = tuple(str(t) for t in cmd)
        self.last_observed_serving_config_sha256 = observed_sha
        self.serving_config_source = "observed_spawned_command"

        expected_sha = self.runtime_cfg.get("expected_serving_config_sha256")
        if not expected_sha and isinstance(self.runtime_cfg.get("preflight_report"), Mapping):
            preflight_ev = self.runtime_cfg["preflight_report"].get("evidence")
            if isinstance(preflight_ev, Mapping):
                expected_sha = preflight_ev.get("effective_serving_config_sha256")
        if (
            isinstance(expected_sha, str)
            and expected_sha.strip()
            and observed_sha != expected_sha.strip()
        ):
            raise ValueError(
                f"Post-launch serving config hash mismatch: observed {observed_sha!r} != "
                f"expected {expected_sha.strip()!r}."
            )

    def _verify_spawned_process_cmdline(self, pid: int | None) -> None:
        """When running on Linux or with explicit proc_root, verify /proc/<pid>/cmdline matches locked contract."""
        proc_root_cfg = self.runtime_cfg.get("proc_root")
        verify_explicit = bool(self.runtime_cfg.get("verify_proc_cmdline", False)) or (
            proc_root_cfg is not None and str(proc_root_cfg).strip() != ""
        )
        has_custom_hook = callable(self.runtime_cfg.get("server_spawn_hook"))
        if not verify_explicit and has_custom_hook:
            return

        proc_root = Path(str(proc_root_cfg).strip()) if verify_explicit and proc_root_cfg else Path("/proc")
        if not verify_explicit and not proc_root.is_dir():
            return
        if pid is None or int(pid) <= 0:
            if verify_explicit:
                self.stop_server()
                raise RuntimeError("Post-launch /proc/<pid>/cmdline verification failed: invalid process PID.")
            return

        cmdline_path = proc_root / str(int(pid)) / "cmdline"
        if not cmdline_path.exists():
            if verify_explicit:
                self.stop_server()
                raise RuntimeError(
                    f"Post-launch /proc/<pid>/cmdline verification failed: {cmdline_path} does not exist."
                )
            return

        try:
            if cmdline_path.is_symlink():
                raise OSError(f"Refusing symlinked cmdline at {cmdline_path}")
            raw_bytes = cmdline_path.read_bytes()
            if b"\x00" in raw_bytes:
                tokens = [
                    part.decode("utf-8", errors="Strict" if False else "replace").strip()
                    for part in raw_bytes.split(b"\x00")
                    if part.strip()
                ]
            else:
                tokens = [
                    part.strip()
                    for part in raw_bytes.decode("utf-8", errors="replace").split()
                    if part.strip()
                ]
            if not tokens:
                raise ValueError(f"Empty /proc/{int(pid)}/cmdline")
            validate_locked_server_command(tokens)
            proc_canonical = canonicalize_serving_config_from_command(tokens)
            proc_sha = hashlib.sha256(proc_canonical.encode("utf-8")).hexdigest()
            if self.last_observed_serving_config_sha256 and proc_sha != self.last_observed_serving_config_sha256:
                raise ValueError(
                    f"/proc/{int(pid)}/cmdline serving config hash {proc_sha!r} != "
                    f"spawned command hash {self.last_observed_serving_config_sha256!r}"
                )
            self.last_observed_serving_config_sha256 = proc_sha
            self.serving_config_source = "observed_proc_cmdline"
        except Exception as exc:
            self.stop_server()
            raise RuntimeError(
                f"Post-launch /proc/{int(pid)}/cmdline contract verification failed: {exc}"
            ) from exc


# Run-limits record L3 (signed 2026-11-25): each warm-up failure cause has its own ledger reason.
WARMUP_REASON_TIMEOUT = "WARMUP_TIMEOUT"
WARMUP_REASON_REQUEST_FAILED = "WARMUP_REQUEST_FAILED"
WARMUP_REASON_ATTEMPT_CEILING = "WARMUP_ATTEMPT_CEILING"
# Run-limits record L2 (signed 2026-11-25): a warm-up stopped by the campaign budget, not by its own
# timeout. Not a local failure (absent from LOCAL_RUN_FAILURE_REASONS): the campaign stops PARTIAL.
WARMUP_REASON_BUDGET = "BUDGET_CEILING_EXCEEDED"
# Failures that belong to one run (class B/C of record L4): the campaign may go on with the next run.
LOCAL_RUN_FAILURE_REASONS: frozenset[str] = frozenset({
    WARMUP_REASON_TIMEOUT,
    WARMUP_REASON_REQUEST_FAILED,
    WARMUP_REASON_ATTEMPT_CEILING,
    "WARMUP_ENGINE_NOT_WARM",
    "WARMUP_ENGINE_WARMTH_UNMEASURABLE",
    "DRAIN_FAILED_BEFORE_MEASUREMENT",
})
# D4 note (signed 2026-11-28) §2.3, ruling (b) and X1: a client timeout whose request was still on the server,
# then confirmed stopped. Failure class B (the run's server was stopped mid-measurement), run PARTIAL. A label
# only: it adds a reason code to the ledger and changes no data.
CLIENT_TIMEOUT_CONFIRMED_STOP = "CLIENT_TIMEOUT_CONFIRMED_STOP"
# Class B reasons of a run that ended PARTIAL after measurement started: run-limits L4 applies (the stop is
# confirmed), L5 never reruns them (absent from RERUN_AUTOMATIC_REASONS).
LOCAL_RUN_PARTIAL_REASONS: frozenset[str] = frozenset({CLIENT_TIMEOUT_CONFIRMED_STOP})


# Run-limits record L4: how long stop_server_after_local_failure waits for a preempted phase's worker
# when the runtime has no cancel grace of its own.
LOCAL_FAILURE_WORKER_GRACE_S = 5.0


class WarmupConvergenceError(ValueError, RuntimeError):
    """Raised when warm-up fails to prove convergence across consecutive 50-completion windows."""


class WarmupTimeoutError(WarmupConvergenceError, BudgetExceededError):
    """Raised when warm-up exceeds its timeout ceiling or rate-paced schedule cannot complete in time."""

    reason_code = WARMUP_REASON_TIMEOUT


class DrainFailureError(ValueError, RuntimeError):
    """Raised when empty-start drain fails to confirm active == 0 and waiting == 0."""


def default_converged_warmup_windows(
    *,
    num_windows: int = 4,
    window_size: int = 50,
    mean_latency_ms: float = 100.0,
    mean_queue_depth: float = 1.0,
    rps: float = 5.0,
) -> list[dict[str, object]]:
    """Construct default converged 50-completion window summaries."""
    return [
        {
            "window_index": idx,
            "completions": int(window_size),
            "mean_latency_ms": float(mean_latency_ms),
            "median_service_ms": float(mean_latency_ms),
            "rps": float(rps),
            "mean_queue_depth": float(mean_queue_depth),
        }
        for idx in range(int(num_windows))
    ]


# Warm-up note W-e (signed 2026-11-23, docs/decisions/2026-11-23-paper1-v4-warmup-convergence-note.md):
# the warm-up has the fixed, pre-registered length warmup_min; window drifts are diagnostics only; one
# coarse engine-warmth gate compares the median decode time per token of the first and last windows.
WARMUP_RULE = (
    "W-e fixed warmup_min; engine-warmth gate on per-token time (signed 2026-11-23); "
    "W-1 >= 10 per-token times in each of the first and last 50 dispatched (signed 2026-11-23)"
)
WARMUP_ENGINE_WARMTH_MAX_RATIO = 1.5
WARMUP_MIN_PER_TOKEN_SAMPLES = 10


def _per_token_ms(first_s: float | None, done_s: float | None, n_tokens: int | None) -> float | None:
    if first_s is None or done_s is None or type(n_tokens) is not int or n_tokens < 2:
        return None
    span = (float(done_s) - float(first_s)) * 1000.0
    return span / (n_tokens - 1) if span > 0.0 else None


def _build_warmup_windows_from_observations(
    dispatch_obs: Sequence[Mapping[str, Any]],
    *,
    window_size: int = 50,
    max_windows: int = 8,
) -> list[dict[str, object]]:
    """Build 50-completion windows ordered by actual completion_offset_s with deterministic tie-break."""
    import statistics

    completed_items: list[tuple[float, float, int, str, float, float]] = []
    for idx, obs in enumerate(dispatch_obs):
        if not isinstance(obs, Mapping) or str(obs.get("status", "COMPLETED")) != "COMPLETED":
            continue
        c_off_raw = obs.get("completion_offset_s")
        if type(c_off_raw) not in (int, float) or not math.isfinite(float(c_off_raw)):
            raise WarmupConvergenceError(
                f"completed dispatch_observations[{idx}] missing finite completion_offset_s (got {c_off_raw!r})"
            )
        c_off = float(c_off_raw)
        s_off_raw = obs.get("actual_send_offset_s", 0.0)
        s_off = (
            float(s_off_raw)
            if type(s_off_raw) in (int, float) and math.isfinite(float(s_off_raw))
            else 0.0
        )
        if c_off + 1e-9 < s_off:
            raise WarmupConvergenceError(
                f"completed dispatch_observations[{idx}] completion_offset_s={c_off:.6f}s < actual_send_offset_s={s_off:.6f}s"
            )
        att_raw = obs.get("attempt_index", idx)
        att_idx = int(att_raw) if type(att_raw) is int else idx
        req_id = str(obs.get("request_id", f"idx-{idx}"))
        lat_raw = obs.get("latency_ms")
        if type(lat_raw) in (int, float) and math.isfinite(float(lat_raw)) and float(lat_raw) > 0.0:
            lat_ms = float(lat_raw)
        else:
            lat_ms = max(0.001, (c_off - s_off) * 1000.0)
        q_raw = obs.get("queue_depth", 0.0)
        q_d = (
            float(q_raw)
            if type(q_raw) in (int, float) and math.isfinite(float(q_raw)) and float(q_raw) >= 0.0
            else 0.0
        )
        tpt_raw = obs.get("per_token_ms")
        tpt = float(tpt_raw) if type(tpt_raw) in (int, float) and math.isfinite(float(tpt_raw)) and float(tpt_raw) > 0.0 else None
        completed_items.append((c_off, s_off, att_idx, req_id, lat_ms, q_d, tpt))

    completed_items.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    w_size = max(2, int(window_size))
    num_full = min(int(max_windows), len(completed_items) // w_size)
    windows_out: list[dict[str, object]] = []
    for w_idx in range(num_full):
        chunk = completed_items[w_idx * w_size : (w_idx + 1) * w_size]
        t_first = float(chunk[0][0])
        t_last = float(chunk[-1][0])
        span_s = t_last - t_first
        lats = [c[4] for c in chunk]
        q_depths = [c[5] for c in chunk]
        tpts = [c[6] for c in chunk if c[6] is not None]
        mean_lat = sum(lats) / len(lats)
        med_lat = float(statistics.median(lats))
        win_rps = (float(len(chunk) - 1) / span_s) if span_s > 0.0 else 0.0
        windows_out.append(
            {
                "window_index": w_idx,
                "completions": len(chunk),
                "first_completion_offset_s": t_first,
                "last_completion_offset_s": t_last,
                "window_span_s": span_s,
                "rps": win_rps,
                "mean_latency_ms": mean_lat,
                "median_service_ms": med_lat,
                "mean_queue_depth": sum(q_depths) / len(q_depths) if q_depths else 0.0,
                # Warm-up note W-e (signed 2026-11-23): decode time per token, within the request
                # (first token to last), free of queueing and prefill.
                "per_token_count": len(tpts),
                "median_per_token_ms": (
                    float(statistics.median(tpts)) if len(tpts) >= WARMUP_MIN_PER_TOKEN_SAMPLES else None
                ),
            }
        )
    return windows_out


def verify_warmup_result(
    result: Mapping[str, Any],
    warmup_plan: Mapping[str, Any] | None = None,
    *,
    window_size: int = 50,
    min_completed: int = 200,
    max_attempts: int = 440,
    max_elapsed_s: float = NOMINAL_WARMUP_TIMEOUT_S,
    max_relative_latency_drift: float = 0.05,
    max_relative_rps_drift: float = 0.05,
    max_queue_drift: float = 2.0,
) -> dict[str, object]:
    """Verify a warm-up under the signed rule W-e (2026-11-23): at least warmup_min completions in full
    50-completion windows, and the engine-warmth gate (first-window median decode time per token at
    most 1.5 x the last window's). Window drifts are returned as diagnostics only."""
    if not isinstance(result, Mapping):
        raise WarmupConvergenceError("warmup result must be a Mapping")
    eff_min_completed = int(min_completed)
    if (
        warmup_plan is not None
        and min_completed == 200
        and type(warmup_plan.get("warmup_min")) is int
    ):
        eff_min_completed = max(100, int(warmup_plan["warmup_min"]))
    completed = result.get("warmup_completed")
    if type(completed) is not int or completed < eff_min_completed:
        raise WarmupConvergenceError(
            f"warmup_completed must be an integer >= {eff_min_completed} (got {completed!r})"
        )
    attempted = result.get("warmup_attempted", completed)
    if type(attempted) is not int or attempted < completed or attempted > int(max_attempts):
        raise WarmupConvergenceError(
            f"warmup_attempted={attempted!r} out of valid range [{completed}, {max_attempts}] (exceeds max {max_attempts})"
        )
    elapsed_raw = result.get("elapsed_s", result.get("phase_elapsed_s", 0.0))
    if (
        type(elapsed_raw) not in (int, float)
        or not math.isfinite(float(elapsed_raw))
        or float(elapsed_raw) < 0.0
        or float(elapsed_raw) > float(max_elapsed_s)
    ):
        raise WarmupTimeoutError(
            f"warmup elapsed_s={elapsed_raw!r} exceeds ceiling {max_elapsed_s}s (exceeds max {int(max_elapsed_s)}s) or is invalid"
        )
    raw_plan_rate = None
    is_open_loop_plan = False
    if warmup_plan is not None:
        w_mode = str(warmup_plan.get("warmup_mode", "") or "")
        w_stage = str(warmup_plan.get("stage", "") or "").upper()
        w_load = str(warmup_plan.get("warmup_load", "") or "")
        raw_plan_rate = warmup_plan.get("warmup_rate_rps")
        if raw_plan_rate is None:
            raw_plan_rate = warmup_plan.get("arrival_rate_rps")
        if raw_plan_rate is None:
            raw_plan_rate = warmup_plan.get("rate_rps")
        if raw_plan_rate is None and warmup_plan.get("lambda_cap") is not None:
            try:
                l_cap_v = float(warmup_plan["lambda_cap"])
            except (TypeError, ValueError):
                l_cap_v = 0.0
            if math.isfinite(l_cap_v) and l_cap_v > 0.0:
                if w_stage == "E4":
                    raw_plan_rate = 0.6 * l_cap_v
                elif warmup_plan.get("rho_nominal") is not None:
                    try:
                        rho_v = float(warmup_plan["rho_nominal"])
                        if math.isfinite(rho_v) and rho_v > 0.0:
                            raw_plan_rate = rho_v * l_cap_v
                    except (TypeError, ValueError):
                        pass
        is_open_loop_plan = (
            bool(warmup_plan.get("reset_e4_phase_zero", False))
            or w_stage == "E4"
            or w_load == "0.6*lambda_cap"
            or w_mode
            in {
                "steady_poisson",
                "open_loop",
                "open_loop_precomputed",
                "open_loop_poisson",
                "open_loop_periodic",
            }
            or (
                raw_plan_rate is not None
                and type(raw_plan_rate) in (int, float)
                and math.isfinite(float(raw_plan_rate))
                and float(raw_plan_rate) > 0.0
            )
        )

    if int(result.get("unresolved_in_flight_count", 0) or 0) > 0:
        raise WarmupTimeoutError(
            f"warmup has {result.get('unresolved_in_flight_count')} unresolved in-flight requests"
        )
    if int(result.get("failed_count", 0) or 0) > 0:
        raise WarmupConvergenceError(
            f"warmup has {result.get('failed_count')} failed requests"
        )

    dispatch_obs = result.get("dispatch_observations")
    if dispatch_obs is not None or result.get("schedule_source") is not None:
        if (
            not isinstance(dispatch_obs, Sequence)
            or isinstance(dispatch_obs, (str, bytes))
            or len(dispatch_obs) < completed
        ):
            raise WarmupConvergenceError(
                f"dispatch_observations must be a sequence with length >= {completed}"
            )
        sched_source = result.get("schedule_source")
        allow_synth = bool(
            (warmup_plan or {}).get("synthetic_timer_fixture", False)
            or result.get("synthetic_timer_fixture", False)
        )
        if is_open_loop_plan:
            if sched_source == "SYNTHETIC_TIMER_FIXTURE":
                if not allow_synth:
                    raise WarmupConvergenceError(
                        "open-loop warmup schedule_source='SYNTHETIC_TIMER_FIXTURE' is forbidden unless synthetic_timer_fixture=True"
                    )
            elif sched_source != "FROZEN_WARMUP_SCHEDULE":
                raise WarmupConvergenceError(
                    f"open-loop warmup requires schedule_source='FROZEN_WARMUP_SCHEDULE' (got {sched_source!r})"
                )
        max_planned_offset = 0.0
        for obs_idx, obs in enumerate(dispatch_obs):
            if not isinstance(obs, Mapping):
                raise WarmupConvergenceError(f"dispatch_observations[{obs_idx}] must be a Mapping")
            p_off = obs.get("planned_offset_s", obs.get("scheduled_offset_s"))
            a_off = obs.get("actual_send_offset_s")
            if (
                type(a_off) not in (int, float)
                or not math.isfinite(float(a_off))
                or float(a_off) < -1e-6
                or float(a_off) > float(max_elapsed_s) + 1e-3
            ):
                raise WarmupConvergenceError(
                    f"dispatch_observations[{obs_idx}] has invalid actual_send_offset_s={a_off!r}"
                )
            if is_open_loop_plan or p_off is not None:
                if (
                    type(p_off) not in (int, float)
                    or not math.isfinite(float(p_off))
                    or float(p_off) < 0.0
                ):
                    raise WarmupConvergenceError(
                        f"dispatch_observations[{obs_idx}] missing finite planned_offset_s (got {p_off!r})"
                    )
                if float(p_off) > float(max_elapsed_s) + 1e-6:
                    raise WarmupTimeoutError(
                        f"dispatch_observations[{obs_idx}] planned_offset_s={float(p_off):.6f}s exceeds warmup ceiling {max_elapsed_s}s"
                    )
                if float(a_off) + 1e-4 < float(p_off):
                    raise WarmupConvergenceError(
                        f"dispatch_observations[{obs_idx}] actual_send_offset_s={float(a_off):.6f}s is shorter than scheduled planned_offset_s={float(p_off):.6f}s"
                    )
                max_planned_offset = max(max_planned_offset, float(p_off))
        if is_open_loop_plan and float(elapsed_raw) + 1e-4 < max_planned_offset:
            raise WarmupConvergenceError(
                f"warmup elapsed_s={elapsed_raw!r}s is shorter than scheduled offset {max_planned_offset:.6f}s"
            )
        if sched_source == "FROZEN_WARMUP_SCHEDULE":
            if allow_synth:
                raise WarmupConvergenceError(
                    "FROZEN_WARMUP_SCHEDULE cannot be combined with synthetic_timer_fixture=True"
                )
            m_sha = result.get("schedule_manifest_sha256")
            r_sha = result.get("run_schedule_sha256")
            if type(m_sha) is not str or not is_sha256_hex(m_sha):
                raise WarmupConvergenceError(
                    f"FROZEN_WARMUP_SCHEDULE requires valid 64-hex schedule_manifest_sha256 (got {m_sha!r})"
                )
            if type(r_sha) is not str or not is_sha256_hex(r_sha):
                raise WarmupConvergenceError(
                    f"FROZEN_WARMUP_SCHEDULE requires valid 64-hex run_schedule_sha256 (got {r_sha!r})"
                )
    windows = result.get("windows")
    if not isinstance(windows, Sequence) or isinstance(windows, (str, bytes)) or len(windows) < 2:
        raise WarmupConvergenceError(
            "warmup result missing consecutive 50-completion window convergence evidence "
            "(bare warmup_completed=200 without windows is rejected)"
        )
    has_obs_completions = bool(
        isinstance(dispatch_obs, Sequence)
        and not isinstance(dispatch_obs, (str, bytes))
        and any(
            isinstance(o, Mapping)
            and str(o.get("status", "COMPLETED")) == "COMPLETED"
            and o.get("completion_offset_s") is not None
            for o in dispatch_obs
        )
    )
    recomputed_windows: list[dict[str, object]] | None = None
    if has_obs_completions and isinstance(dispatch_obs, Sequence):
        recomputed_windows = _build_warmup_windows_from_observations(
            dispatch_obs,
            window_size=int(window_size),
            max_windows=max(8, len(windows)),
        )
        if len(recomputed_windows) < len(windows):
            raise WarmupConvergenceError(
                f"warmup windows count {len(windows)} exceeds completed 50-request windows {len(recomputed_windows)}"
            )

    total_window_completions = 0
    parsed_windows: list[dict[str, object]] = []
    for idx, win in enumerate(windows):
        if not isinstance(win, Mapping):
            raise WarmupConvergenceError(f"warmup window[{idx}] must be a Mapping")
        w_comp = win.get("completions", win.get("window_size"))
        if type(w_comp) is not int or w_comp != int(window_size):
            raise WarmupConvergenceError(
                f"warmup window[{idx}] must have completions == {window_size} (got {w_comp!r})"
            )
        raw_lat = win.get(
            "median_service_ms",
            win.get("mean_latency_ms", win.get("mean_service_ms")),
        )
        if type(raw_lat) not in (int, float) or not math.isfinite(float(raw_lat)) or float(raw_lat) <= 0.0:
            raise WarmupConvergenceError(
                f"warmup window[{idx}] latency_ms must be finite and > 0 (got {raw_lat!r})"
            )
        raw_rps = win.get("rps", win.get("throughput_rps"))
        if raw_rps is not None and (
            type(raw_rps) not in (int, float)
            or not math.isfinite(float(raw_rps))
            or float(raw_rps) <= 0.0
        ):
            raise WarmupConvergenceError(
                f"warmup window[{idx}] rps must be finite and > 0 (got {raw_rps!r})"
            )
        raw_q = win.get("mean_queue_depth", 0.0)
        if type(raw_q) not in (int, float) or not math.isfinite(float(raw_q)) or float(raw_q) < 0.0:
            raise WarmupConvergenceError(
                f"warmup window[{idx}] mean_queue_depth must be finite and >= 0 (got {raw_q!r})"
            )
        has_span_fields = any(
            k in win for k in ("first_completion_offset_s", "last_completion_offset_s", "window_span_s")
        )
        if has_obs_completions or has_span_fields:
            t_first_raw = win.get("first_completion_offset_s")
            t_last_raw = win.get("last_completion_offset_s")
            w_span_raw = win.get("window_span_s")
            if (
                type(t_first_raw) not in (int, float)
                or not math.isfinite(float(t_first_raw))
                or float(t_first_raw) < -1e-6
                or type(t_last_raw) not in (int, float)
                or not math.isfinite(float(t_last_raw))
                or type(w_span_raw) not in (int, float)
                or not math.isfinite(float(w_span_raw))
            ):
                raise WarmupConvergenceError(
                    f"warmup window[{idx}] missing finite first_completion_offset_s/last_completion_offset_s/window_span_s"
                )
            t_first_f = float(t_first_raw)
            t_last_f = float(t_last_raw)
            w_span_f = float(w_span_raw)
            if w_span_f <= 0.0 or t_last_f <= t_first_f:
                raise WarmupConvergenceError(
                    f"warmup window[{idx}] completion span must be > 0 (got span={w_span_f!r}, first={t_first_f!r}, last={t_last_f!r})"
                )
            if abs(w_span_f - (t_last_f - t_first_f)) > 1e-6:
                raise WarmupConvergenceError(
                    f"warmup window[{idx}] window_span_s={w_span_f:.6f}s does not match last-first={t_last_f - t_first_f:.6f}s"
                )
            if raw_rps is None:
                raise WarmupConvergenceError(f"warmup window[{idx}] missing rps")
            expected_rps = float(w_comp - 1) / w_span_f
            if abs(float(raw_rps) - expected_rps) / max(expected_rps, 1e-9) > 1e-5:
                raise WarmupConvergenceError(
                    f"warmup window[{idx}] rps={float(raw_rps):.6f} does not match 49/span={expected_rps:.6f}"
                )
            if recomputed_windows is not None:
                r_win = recomputed_windows[idx]
                r_first = float(r_win["first_completion_offset_s"])  # type: ignore[arg-type]
                r_last = float(r_win["last_completion_offset_s"])  # type: ignore[arg-type]
                r_span = float(r_win["window_span_s"])  # type: ignore[arg-type]
                r_rps = float(r_win["rps"])  # type: ignore[arg-type]
                if r_span <= 0.0 or r_rps <= 0.0:
                    raise WarmupConvergenceError(
                        f"recomputed warmup window[{idx}] has non-positive completion span={r_span:.6f}s"
                    )
                if (
                    abs(t_first_f - r_first) > 1e-6
                    or abs(t_last_f - r_last) > 1e-6
                    or abs(w_span_f - r_span) > 1e-6
                    or abs(float(raw_rps) - r_rps) / max(r_rps, 1e-9) > 1e-5
                ):
                    raise WarmupConvergenceError(
                        f"warmup window[{idx}] timestamps/rps do not match completion-ordered observations"
                    )

        total_window_completions += w_comp
        win_entry: dict[str, object] = {
            "window_index": int(win.get("window_index", idx)),
            "completions": w_comp,
            "mean_latency_ms": float(win.get("mean_latency_ms", raw_lat)),
            "median_service_ms": float(raw_lat),
            "mean_queue_depth": float(raw_q),
        }
        if "first_completion_offset_s" in win:
            win_entry["first_completion_offset_s"] = float(win["first_completion_offset_s"])
        if "last_completion_offset_s" in win:
            win_entry["last_completion_offset_s"] = float(win["last_completion_offset_s"])
        if "window_span_s" in win:
            win_entry["window_span_s"] = float(win["window_span_s"])
        if raw_rps is not None:
            win_entry["rps"] = float(raw_rps)
        for tpt_key in ("median_per_token_ms", "per_token_count"):
            if tpt_key in win:
                win_entry[tpt_key] = win[tpt_key]
        parsed_windows.append(win_entry)

    if total_window_completions < eff_min_completed:
        raise WarmupConvergenceError(
            f"warmup windows sum to {total_window_completions} completions (< {eff_min_completed})"
        )
    if result.get("converged") is False:
        raise WarmupConvergenceError("warmup explicitly reported converged=False (did not converge)")

    # Warm-up note W-e (signed 2026-11-23): the drifts between the last two windows are recorded as
    # diagnostics, not enforced (the drift parameters of this function are kept for compatibility and
    # are no longer a gate). The one gate is the engine-warmth ratio on decode time per token.
    w_prev = parsed_windows[-2]
    w_last = parsed_windows[-1]
    lat_prev = float(w_prev["median_service_ms"])  # type: ignore[arg-type]
    lat_last = float(w_last["median_service_ms"])  # type: ignore[arg-type]
    q_prev = float(w_prev["mean_queue_depth"])  # type: ignore[arg-type]
    q_last = float(w_last["mean_queue_depth"])  # type: ignore[arg-type]
    rel_lat_drift = abs(lat_last - lat_prev) / max(lat_prev, 1e-9)
    abs_q_drift = abs(q_last - q_prev)
    rel_rps_drift = 0.0
    if "rps" in w_prev and "rps" in w_last:
        rps_prev = float(w_prev["rps"])  # type: ignore[arg-type]
        rps_last = float(w_last["rps"])  # type: ignore[arg-type]
        rel_rps_drift = abs(rps_last - rps_prev) / max(rps_prev, 1e-9)

    # The gate compares the first and the last 50 requests in DISPATCH order: coldness is a matter of
    # time since the server started, and slow early requests complete late, so completion-ordered
    # windows would hide it. Without observations (synthetic runners) it is not measured.
    import statistics

    # Signed W-1 amendment (2026-11-23, docs/decisions/2026-11-23-paper1-v4-warmup-w1-measurability-
    # amendment.md): the windows are the first and the last `window_size` DISPATCHED requests; each
    # median is over that window's present per-token times; at least WARMUP_MIN_PER_TOKEN_SAMPLES are
    # needed in each window (the former total of 2 x window_size refused a warm engine at 99/100 in T9).
    # The counts are recorded per run (amendment 2a: diagnostic, listed in the pilot report).
    first_tpt = last_tpt = None
    window_counts: dict[str, object] | None = None
    if has_obs_completions and isinstance(dispatch_obs, Sequence):
        by_dispatch = sorted(
            (o for o in dispatch_obs if isinstance(o, Mapping) and str(o.get("status", "COMPLETED")) == "COMPLETED"),
            key=lambda o: (int(o.get("attempt_index", 0)) if type(o.get("attempt_index")) is int else 0),
        )

        def _tpt(o: Mapping[str, Any]) -> float | None:
            v = o.get("per_token_ms")
            if type(v) in (int, float) and math.isfinite(float(v)) and float(v) > 0.0:
                return float(v)
            return None

        w_size = int(window_size)
        head_req, tail_req = by_dispatch[:w_size], by_dispatch[-w_size:]
        head = [v for v in (_tpt(o) for o in head_req) if v is not None]
        tail = [v for v in (_tpt(o) for o in tail_req) if v is not None]
        present = sum(1 for o in by_dispatch if _tpt(o) is not None)
        window_counts = {
            "completed_requests": len(by_dispatch),
            "per_token_times": present,
            "missing_share": round(1.0 - present / len(by_dispatch), 6) if by_dispatch else None,
            "first_window": {"requests": len(head_req), "per_token_times": len(head)},
            "last_window": {"requests": len(tail_req), "per_token_times": len(tail)},
            "min_per_window": WARMUP_MIN_PER_TOKEN_SAMPLES,
        }
        if (
            len(by_dispatch) >= 2 * w_size
            and len(head) >= WARMUP_MIN_PER_TOKEN_SAMPLES
            and len(tail) >= WARMUP_MIN_PER_TOKEN_SAMPLES
        ):
            first_tpt, last_tpt = float(statistics.median(head)), float(statistics.median(tail))
    warmth_ratio: float | None = None
    if type(first_tpt) in (int, float) and type(last_tpt) in (int, float) and float(last_tpt) > 0.0:
        warmth_ratio = float(first_tpt) / float(last_tpt)
        if warmth_ratio > WARMUP_ENGINE_WARMTH_MAX_RATIO + 1e-12:
            exc = WarmupConvergenceError(
                f"WARMUP_ENGINE_NOT_WARM: median decode time per token of the first {int(window_size)} "
                f"warm-up requests ({float(first_tpt):.3f} ms) is {warmth_ratio:.3f} x that of the last "
                f"{int(window_size)} ({float(last_tpt):.3f} ms), above {WARMUP_ENGINE_WARMTH_MAX_RATIO}"
            )
            exc.reason_code = "WARMUP_ENGINE_NOT_WARM"  # type: ignore[attr-defined]
            exc.window_counts = window_counts  # type: ignore[attr-defined]
            raise exc
        warmth_gate = "PASSED"
    elif has_obs_completions:
        # A real warm-up (observations present) must measure the gate.
        wc = window_counts or {}
        exc = WarmupConvergenceError(
            "WARMUP_ENGINE_WARMTH_UNMEASURABLE: the first and the last "
            f"{int(window_size)} dispatched warm-up requests need at least {WARMUP_MIN_PER_TOKEN_SAMPLES} "
            f"per-token times each (signed W-1); got {(wc.get('first_window') or {}).get('per_token_times')} "
            f"and {(wc.get('last_window') or {}).get('per_token_times')} of "
            f"{wc.get('completed_requests')} completed"
        )
        exc.reason_code = "WARMUP_ENGINE_WARMTH_UNMEASURABLE"  # type: ignore[attr-defined]
        exc.window_counts = window_counts  # type: ignore[attr-defined]
        raise exc
    else:
        warmth_gate = "NOT_MEASURED_NO_OBSERVATIONS"

    if warmup_plan is not None and (
        bool(warmup_plan.get("reset_e4_phase_zero", False)) or warmup_plan.get("stage") == "E4"
    ):
        if result.get("phase_reset_to_zero") is not True:
            raise WarmupConvergenceError(
                "E4 warmup requires explicit phase_reset_to_zero=True before measurement"
            )
        if "warmup_load" in warmup_plan:
            plan_load = warmup_plan.get("warmup_load")
            res_load = result.get("warmup_load_mode", plan_load)
            if plan_load != "0.6*lambda_cap" or res_load != "0.6*lambda_cap":
                raise WarmupConvergenceError(
                    f"E4 warmup must run at steady '0.6*lambda_cap' (got plan={plan_load!r}, result={res_load!r})"
                )
        if "warmup_mode" in warmup_plan and warmup_plan.get("warmup_mode") != "steady_poisson":
            raise WarmupConvergenceError(
                f"E4 warmup must use warmup_mode='steady_poisson' (got {warmup_plan.get('warmup_mode')!r})"
            )
        if warmup_plan.get("uses_periodic_low_high") is True:
            raise WarmupConvergenceError(
                "E4 warmup must not use periodic low/high rate during warmup"
            )

    normalized = dict(result)
    normalized["windows"] = parsed_windows
    normalized["converged"] = True
    normalized["relative_latency_drift"] = round(rel_lat_drift, 6)
    normalized["relative_rps_drift"] = round(rel_rps_drift, 6)
    normalized["queue_depth_drift"] = round(abs_q_drift, 6)
    normalized["warmup_rule"] = WARMUP_RULE
    normalized["drift_role"] = "DIAGNOSTIC_ONLY"
    normalized["engine_warmth_gate"] = warmth_gate
    normalized["engine_warmth_ratio"] = None if warmth_ratio is None else round(warmth_ratio, 6)
    normalized["engine_warmth_window_counts"] = window_counts
    return normalized


def verify_drain_evidence(result: Mapping[str, Any]) -> dict[str, object]:
    """Verify that empty-start drain confirmed active == 0 and waiting == 0."""
    if not isinstance(result, Mapping):
        raise DrainFailureError("drain result must be a Mapping")
    drained = result.get("drained")
    active = result.get("active_after_drain")
    waiting = result.get("waiting_after_drain")
    if drained is not True or type(active) is not int or active != 0 or type(waiting) is not int or waiting != 0:
        raise DrainFailureError(
            f"empty-start drain failed: expected drained=True, active_after_drain=0, "
            f"waiting_after_drain=0 (got drained={drained!r}, active={active!r}, waiting={waiting!r})"
        )
    return dict(result)


# Open-loop pacing of campaign v4 (decision of 2026-11-16, generator latency): a request is
# handed to its worker SEND_LEAD_S before its scheduled time; the worker prepares it and waits at
# the send gate: coarse sleeps that halve the distance to SEND_COARSE_MARGIN_S before the time
# (a long sleep may overshoot by milliseconds), then sleeps of SEND_STEP_S, then a yielding spin
# for the last SEND_SPIN_S.
SEND_LEAD_S = 0.25
SEND_COARSE_MARGIN_S = 0.020
SEND_STEP_S = 0.0005
SEND_SPIN_S = 0.001
SEND_PACING_LEAD_GATE = "LEAD_GATE"
SEND_PACING_DISPATCH_AT_TARGET = "DISPATCH_AT_TARGET"


class SendAbortedError(RuntimeError):
    """The run was aborted while a prepared request waited for its scheduled send time."""


def wait_until_send_time(
    clock: Callable[[], float], target: float, abort_event: threading.Event
) -> None:
    """Block until ``clock()`` reaches ``target``: coarse sleep, short sleeps, yielding spin."""
    while True:
        remaining = target - clock()
        if remaining <= 0.0:
            return
        if abort_event.is_set():
            raise SendAbortedError("run aborted before the request's scheduled send time")
        if remaining > SEND_COARSE_MARGIN_S:
            # half of what is left above the margin: a long sleep can overshoot by tens of
            # milliseconds, a short one cannot, so the approach to the margin is geometric
            time.sleep(max(SEND_STEP_S, 0.5 * (remaining - SEND_COARSE_MARGIN_S)))
        elif remaining > SEND_SPIN_S:
            time.sleep(SEND_STEP_S)
        else:
            time.sleep(0)  # releases the GIL; other requests' streams keep being read


class MeasurementScheduleMissingError(RuntimeError):
    """An open-loop run of campaign v4 has no frozen measurement schedule for all its attempts."""


# Note docs/decisions/2026-11-21-paper1-v4-vllm-metric-names-note.md (signed 2026-11-21), M1/M2:
# vLLM 0.25.0 reports per-request timing as PerRequestTimingMetrics on the final usage chunk.
# Production reads ONLY these names; a missing or non-finite field gives None (fail closed
# downstream: API_DURATION_MISSING, missing_engine_telemetry). No fallback chain.
VLLM_TIMING_FIELD_OF: dict[str, str] = {
    "api_queue_ms": "queue_time_ms",  # scheduled_ts - queued_ts (first schedule)
    "api_ttft_after_schedule_ms": "time_to_first_token_ms",  # first_token_ts - scheduled_ts
    "api_decode_ms": "generation_time_ms",  # last_token_ts - first_token_ts
}


def _extract_api_durations(
    obs_or_metrics: Mapping[str, Any],
    *,
    client_send_ns: int | None = None,
    client_received_ns: int | None = None,
) -> tuple[float | None, float | None, float | None, float | None]:
    """``(api_queue_ms, api_ttft_after_schedule_ms, api_decode_ms, e2e_ms)`` of one request.

    A harness-internal observation may already carry the three ``api_*`` values (written by this
    function on an earlier pass); otherwise they come from the vLLM ``metrics`` object under the
    real 0.25.0 names only (``VLLM_TIMING_FIELD_OF``). ``e2e_ms`` is the harness's own
    ``frontend_e2e_wall_ms`` or the client wall time; vLLM sends no end-to-end field.
    """
    raw_metrics = (
        obs_or_metrics.get("raw_metrics")
        if isinstance(obs_or_metrics.get("raw_metrics"), Mapping)
        else (
            obs_or_metrics.get("metrics")
            if isinstance(obs_or_metrics.get("metrics"), Mapping)
            else {}
        )
    )

    def _finite(val: Any) -> float | None:
        if type(val) in (int, float) and math.isfinite(float(val)):
            return float(val)
        return None

    def _pick(internal: str) -> float | None:
        own = _finite(obs_or_metrics.get(internal))
        if own is not None:
            return own
        return _finite(raw_metrics.get(VLLM_TIMING_FIELD_OF[internal]))

    api_q = _pick("api_queue_ms")
    api_ttft = _pick("api_ttft_after_schedule_ms")
    api_dec = _pick("api_decode_ms")
    e2e_ms = _finite(obs_or_metrics.get("frontend_e2e_wall_ms"))
    if (
        e2e_ms is None
        and type(client_send_ns) is int
        and type(client_received_ns) is int
        and client_send_ns > 0
        and client_received_ns >= client_send_ns
    ):
        e2e_ms = (client_received_ns - client_send_ns) / 1_000_000.0
    return api_q, api_ttft, api_dec, e2e_ms


def _tuples_to_lists(value: Any) -> Any:
    if isinstance(value, (tuple, list)):
        return [_tuples_to_lists(v) for v in value]
    if isinstance(value, dict):
        return {k: _tuples_to_lists(v) for k, v in value.items()}
    return value


def _admission_config_evidence(admission_cfg: Any) -> dict[str, Any] | None:
    """JSON-able record of the AdmissionConfig the join used (``dataclasses.asdict``, tuples as lists)."""
    if dataclasses.is_dataclass(admission_cfg) and not isinstance(admission_cfg, type):
        return _tuples_to_lists(dataclasses.asdict(admission_cfg))
    return None


def _is_valid_trace_segment(segment: object) -> bool:
    """None (whole trace) or ``{"byte_offset": int >= 0, "first_event_seq": int >= 0}``."""
    if segment is None:
        return True
    return (
        isinstance(segment, Mapping)
        and set(segment) == {"byte_offset", "first_event_seq"}
        and all(type(segment[k]) is int and segment[k] >= 0 for k in segment)
    )


def _raw_capture_blobs(raw_capture: Any) -> dict[str, bytes] | None:
    """Sidecar blobs from an admission hook's ``raw_capture``; None unless it is well-formed.

    A malformed or absent capture never fails the run (spec section 5.5): the run records
    ``RAW_CAPTURE_MISSING`` instead.
    """
    if not isinstance(raw_capture, Mapping):
        return None
    trace_bytes = raw_capture.get("trace_bytes")
    receipt_bytes = raw_capture.get("receipt_bytes")
    source_path = raw_capture.get("source_path")
    if (
        type(trace_bytes) is not bytes
        or (receipt_bytes is not None and type(receipt_bytes) is not bytes)
        or type(source_path) is not str
        or not _is_valid_trace_segment(raw_capture.get("segment"))
    ):
        return None
    blobs: dict[str, bytes] = {"admission-trace.jsonl": trace_bytes}
    if receipt_bytes is not None:
        blobs["admission-receipt.json"] = receipt_bytes
    return blobs


# raw_evidence["missing_reason"] values (None when status is CAPTURED):
#   NO_COLLECTOR           no admission collector configured; the admission block did not run.
#   HOOK_TWO_TUPLE         legacy hook returned (events, config) without raw capture.
#   MALFORMED_RAW_CAPTURE  a capture was offered (3-tuple, or on the hook's exception) but is not
#                          {trace_bytes: bytes, receipt_bytes: bytes|None, source_path: str}.
#   HOOK_RAISED            the hook raised (or its output could not be unpacked) with no capture,
#                          e.g. trace missing, abort marker, symlink, failed disk verification.
#   EARLY_RETURN           the run returned PARTIAL before the admission block; its raw_evidence
#                          holds only schema_version, status RAW_CAPTURE_MISSING, missing_reason,
#                          client_clock and output_text.  The offline verifier reports
#                          RAW_CAPTURE_MISSING for every non-CAPTURED status.
_RAW_EVIDENCE_MISSING_REASONS = frozenset(
    {"NO_COLLECTOR", "HOOK_TWO_TUPLE", "MALFORMED_RAW_CAPTURE", "HOOK_RAISED", "EARLY_RETURN"}
)


def _record_raw_capture(
    raw_evidence: dict[str, object], raw_capture: Any
) -> dict[str, bytes] | None:
    """Mark ``raw_evidence`` CAPTURED when ``raw_capture`` is well-formed; return its blobs."""
    blobs = _raw_capture_blobs(raw_capture)
    if blobs is not None:
        raw_evidence["status"] = "CAPTURED"
        raw_evidence["missing_reason"] = None
        raw_evidence["admission_trace_source_path"] = raw_capture["source_path"]
        # the sidecar is this segment of the trace; None means the whole file was read
        raw_evidence["admission_trace_segment"] = raw_capture.get("segment")
    return blobs


def _attach_output_text_evidence(
    result: dict[str, object],
    observations: Sequence[Mapping[str, object]],
    output_texts: Mapping[int, object],
) -> dict[str, object]:
    """Add the output-text sidecar blob and metadata to an ``execute_run`` result (spec §8.4).

    One record per observation; ``output_texts`` maps ``id(observation)`` to the text the
    dispatcher returned (missing or not a ``str``: the record is ``capture: "ABSENT"``).  The
    blob goes to ``result["_raw_evidence_blobs"]`` under the bare sidecar name and the metadata
    to ``result["raw_evidence"]["output_text"]``, independent of the admission capture: where no
    ``raw_evidence`` exists yet (PARTIAL early returns) a minimal RAW_CAPTURE_MISSING one is
    created, with ``missing_reason: "EARLY_RETURN"`` and the descriptive ``client_clock``.
    Admission blob keys and ``raw_evidence["status"]`` are left unchanged.

    Encoding is strict JSON (``allow_nan=False``).  If building or encoding the records raises
    ``ValueError``/``TypeError`` (e.g. a NaN in a copied field), the run outcome is kept: no
    blob is stored and the metadata says ``status: "MISSING"``, ``missing_reason:
    "ENCODE_FAILED"`` with the error (non-conforming for the offline verifier).
    """
    raw_evidence = result.get("raw_evidence")
    if not isinstance(raw_evidence, dict):
        raw_evidence = {
            "schema_version": _raw_evidence.RAW_EVIDENCE_SCHEMA,
            "status": "RAW_CAPTURE_MISSING",
            "missing_reason": "EARLY_RETURN",
            "client_clock": _raw_evidence.client_clock_descriptor(),
        }
        result["raw_evidence"] = raw_evidence
    try:
        records = [
            _raw_evidence.build_output_text_record(obs, output_texts.get(id(obs)))
            for obs in observations
        ]
        blob, meta = _raw_evidence.encode_output_text_sidecar(records)
    except (ValueError, TypeError) as exc:
        raw_evidence["output_text"] = {
            "schema_version": _raw_evidence.OUTPUT_TEXT_SCHEMA,
            "path": f"evidence/{_raw_evidence.OUTPUT_TEXT_SIDECAR}",
            "status": "MISSING",
            "missing_reason": "ENCODE_FAILED",
            "error": f"{type(exc).__name__}: {exc}",
        }
        return result
    raw_evidence["output_text"] = meta
    blobs = result.get("_raw_evidence_blobs")
    if not isinstance(blobs, dict):
        blobs = {}
        result["_raw_evidence_blobs"] = blobs
    blobs[_raw_evidence.OUTPUT_TEXT_SIDECAR] = blob
    return result


def _request_row_run_plan_fallbacks(run_plan: Any) -> dict[str, Any]:
    """Run-plan values ``build_request_rows_from_observations`` falls back to per observation.

    Single source for the join and for ``raw_evidence.run_plan_fields`` (same ``getattr``
    fallbacks), so the persisted values are exactly the ones the join could use.
    """
    return {
        "run_id": getattr(run_plan, "run_id", "req"),
        "generation_mode": getattr(
            getattr(run_plan, "generation_mode", None),
            "value",
            getattr(run_plan, "generation_mode", "FIXED_LENGTH"),
        ),
        "output_max_tokens": getattr(run_plan, "output_max_tokens", None) or 256,
    }


# Exceptions from the admission hook/parse/join that execute_run (and the offline rebuild in
# paper1.nvidia_raw_evidence) turn into an invalid admission result instead of propagating.
ADMISSION_JOIN_EXCEPTIONS: tuple[type[Exception], ...] = (ValueError, OSError, KeyError, TypeError)


def _join_admission(
    events: Sequence[Any],
    req_rows: list[Any],
    admission_cfg: Any,
) -> tuple[tuple[Any, ...], tuple[Any, ...], bool, bool, list[str]]:
    """Reconcile, validate and join parsed admission events with request rows.

    Returns ``(events, joined, trace_invalid, adm_valid, adm_errors)``. Single source for
    ``execute_run`` and the offline rebuild (spec 2026-11-09 section 5.4: same code path).
    The caller keeps the hook/parse call and this call inside one
    ``try ... except ADMISSION_JOIN_EXCEPTIONS`` and uses ``_failed_admission_join`` there.
    """
    from paper1.records import RequestStatus
    from paper1.vllm_admission import join_state, validate_admission_trace

    events, req_rows = reconcile_admission_events_and_requests(events, req_rows)
    validated_trace = validate_admission_trace(events, req_rows, admission_cfg)
    joined = join_state(req_rows, validated_trace)
    trace_invalid = not validated_trace.valid or any(
        not qr.state_qualified for qr in joined if qr.request_status is RequestStatus.COMPLETED
    )
    adm_valid = bool(validated_trace.valid) and not trace_invalid
    adm_errors = list(validated_trace.errors)
    return events, joined, trace_invalid, adm_valid, adm_errors


def _failed_admission_join(
    exc: BaseException,
) -> tuple[tuple[Any, ...], tuple[Any, ...], bool, bool, list[str]]:
    """``_join_admission``-shaped result for an exception in ``ADMISSION_JOIN_EXCEPTIONS``."""
    return (), (), True, False, [str(exc)]


def request_row_to_dict(qr: Any) -> dict[str, Any]:
    """JSON row stored in ``outcome["request_rows"]`` for one joined (qualified) request.

    Single source for ``execute_run`` and the offline rebuild
    (``paper1.nvidia_raw_evidence.reconstruct_run_evidence``); key order is part of the contract.
    """
    return {
        "request_id": qr.request_id,
        "response_id": qr.response_id,
        "engine_request_id": qr.engine_request_id,
        "generation_mode": qr.generation_mode.value,
        "output_tokens_max": qr.output_tokens_max,
        "output_tokens_actual": qr.output_tokens_actual,
        "request_status": qr.request_status.value,
        "finish_reason": qr.finish_reason,
        "C_adm": qr.C_adm,
        "Q_adm": qr.Q_adm,
        "W_ms": qr.W_ms,
        "S_ms": qr.S_ms,
        "T_ms": qr.T_ms,
        "preemption_count": qr.preemption_count,
        "fixed_length_achieved": qr.fixed_length_achieved,
        "state_qualified": qr.state_qualified,
        "disqualification_reasons": list(qr.disqualification_reasons),
    }


def build_request_rows_from_observations(
    run_or_observations: Any,
    observations: Sequence[Mapping[str, Any]] | None = None,
    *,
    client_clock_domain_id: str | None = None,
) -> list[Any]:
    """Build vLLM admission RequestRow instances strictly from client measurement evidence.

    CRITICAL INVARIANT: `client_clock_domain_id` is populated ONLY from actual client
    measurement evidence (`obs['client_clock_domain_id']` or the explicit client probe
    `client_clock_domain_id`) and is NEVER spoofed or defaulted from engine clock_domain_id.
    """
    from paper1.vllm_admission import GenerationMode, RequestRow, RequestStatus

    if observations is None:
        run_plan = None
        obs_seq: Sequence[Mapping[str, Any]] = run_or_observations
    else:
        run_plan = run_or_observations
        obs_seq = observations

    rows: list[RequestRow] = []
    plan_fallbacks = _request_row_run_plan_fallbacks(run_plan)
    default_client_clock: str | None = (
        str(client_clock_domain_id).strip()
        if type(client_clock_domain_id) is str and client_clock_domain_id.strip()
        else None
    )
    for idx, obs in enumerate(obs_seq):
        if not isinstance(obs, Mapping):
            raise ValueError(f"observation[{idx}] must be a Mapping")  # noqa: TRY004
        raw_client_clock = obs.get("client_clock_domain_id")
        if type(raw_client_clock) is str and raw_client_clock.strip():
            eff_client_clock: str | None = raw_client_clock.strip()
        else:
            eff_client_clock = default_client_clock
        req_id = str(
            obs.get(
                "request_id",
                f"{plan_fallbacks['run_id']}-{obs.get('request_index', idx)}",
            )
        )
        gen_mode_raw = obs.get("generation_mode", plan_fallbacks["generation_mode"])
        gen_mode = (
            GenerationMode.NATURAL_EOS
            if str(getattr(gen_mode_raw, "value", gen_mode_raw)).upper() in {"NATURAL_EOS", "NATURAL"}
            else GenerationMode.FIXED_LENGTH
        )
        out_max = int(
            obs.get(
                "output_tokens_max",
                obs.get("max_tokens", plan_fallbacks["output_max_tokens"]),
            )
        )
        usage_map = obs.get("usage") if isinstance(obs.get("usage"), Mapping) else {}
        out_actual_raw = obs.get(
            "output_tokens_actual",
            obs.get("output_tokens", usage_map.get("completion_tokens")),
        )
        out_actual = (
            int(out_actual_raw)
            if type(out_actual_raw) is int
            else (
                out_max
                if (
                    "output_tokens_actual" not in obs
                    and "output_tokens" not in obs
                    and bool(obs.get("completed", True))
                )
                else None
            )
        )
        raw_status = obs.get("request_status")
        if isinstance(raw_status, RequestStatus):
            req_status = raw_status
        elif type(raw_status) is str and raw_status.strip().upper() in RequestStatus.__members__:
            req_status = RequestStatus[raw_status.strip().upper()]
        elif bool(obs.get("timed_out", False)):
            req_status = RequestStatus.TIMED_OUT
        elif bool(obs.get("http_error", False)):
            req_status = RequestStatus.HTTP_ERROR
        elif bool(obs.get("cancelled", False)):
            req_status = RequestStatus.CANCELLED
        elif bool(obs.get("completed", True)):
            req_status = RequestStatus.COMPLETED
        else:
            req_status = RequestStatus.FAILED

        if "finish_reason" in obs:
            finish_reason_raw = obs["finish_reason"]
            finish_reason = str(finish_reason_raw) if finish_reason_raw is not None else None
        else:
            finish_reason = "length" if req_status is RequestStatus.COMPLETED else None

        client_send_ns = int(obs.get("client_send_ns", obs.get("send_start_ns", 0)) or 0)
        completion_ns_raw = obs.get("completion_ns", obs.get("client_received_ns"))
        completion_ns = int(completion_ns_raw) if type(completion_ns_raw) is int else None
        api_q, api_ttft, api_dec, e2e_ms = _extract_api_durations(
            obs,
            client_send_ns=client_send_ns,
            client_received_ns=completion_ns,
        )
        resp_id_val = obs.get("response_id")  # harness-internal; vLLM metrics carry no ids (note M2)
        eng_id_val = obs.get("engine_request_id")

        rows.append(
            RequestRow(
                request_id=req_id,
                response_id=str(resp_id_val) if resp_id_val is not None else None,
                engine_request_id=str(eng_id_val) if eng_id_val is not None else None,
                generation_mode=gen_mode,
                output_tokens_max=out_max,
                output_tokens_actual=out_actual,
                request_status=req_status,
                finish_reason=finish_reason,
                api_queue_ms=api_q,
                api_ttft_after_schedule_ms=api_ttft,
                api_decode_ms=api_dec,
                frontend_e2e_wall_ms=e2e_ms,
                aggregate_running_gauge=(
                    int(obs["aggregate_running_gauge"])
                    if obs.get("aggregate_running_gauge") is not None
                    else None
                ),
                aggregate_waiting_gauge=(
                    int(obs["aggregate_waiting_gauge"])
                    if obs.get("aggregate_waiting_gauge") is not None
                    else None
                ),
                client_send_ns=client_send_ns,
                client_clock_domain_id=eff_client_clock,
            )
        )
    return rows


def _canonical_request_id_candidates(raw_id: str | None) -> tuple[str, ...]:
    if not isinstance(raw_id, str):
        return ()
    s = raw_id.strip()
    if not s:
        return ()
    out: list[str] = [s]
    base = s
    while True:
        progressed = False
        for prefix in ("state-chatcmpl-", "chatcmpl-", "cmpl-", "eng-"):
            if base.startswith(prefix) and len(base) > len(prefix):
                base = base[len(prefix) :]
                if base not in out:
                    out.append(base)
                progressed = True
                break
        if not progressed:
            break
    for cand in list(out):
        if cand.endswith("-0") and len(cand) > 2:
            stripped = cand[:-2]
            if stripped not in out:
                out.append(stripped)
    return tuple(out)


def reconcile_admission_events_and_requests(
    events: Sequence[Any],
    client_requests: Sequence[Any] | None = None,
) -> tuple[tuple[Any, ...], list[Any]]:
    """Link collector admission events with client request observations/rows via external_request_id/response_id and engine_request_id."""
    from dataclasses import replace

    event_list = list(events)
    req_list = list(client_requests) if client_requests is not None else []
    if not event_list:
        return (), req_list

    eid_exts: dict[str, set[str]] = {}
    eid_reqs: dict[str, set[str]] = {}
    eids_with_null_req: set[str] = set()
    for ev in event_list:
        if not hasattr(ev, "engine_request_id"):
            continue
        eid = str(getattr(ev, "engine_request_id", "") or "")
        if not eid:
            continue
        ev_req = getattr(ev, "request_id", None)
        ev_ext = getattr(ev, "external_request_id", None)
        if ev_req is None:
            eids_with_null_req.add(eid)
        elif isinstance(ev_req, str) and ev_req:
            eid_reqs.setdefault(eid, set()).add(ev_req)
        if isinstance(ev_ext, str) and ev_ext:
            eid_exts.setdefault(eid, set()).add(ev_ext)

    eid_to_req = {k: next(iter(v)) for k, v in eid_reqs.items() if len(v) == 1}
    eid_to_ext = {k: next(iter(v)) for k, v in eid_exts.items() if len(v) == 1}

    def _get_field(obj: Any, key: str) -> str | None:
        val = obj.get(key) if isinstance(obj, Mapping) else getattr(obj, key, None)
        return str(val) if isinstance(val, str) and val else None

    by_req_id: dict[str, int] = {}
    resp_counts: dict[str, list[int]] = {}
    eng_counts: dict[str, list[int]] = {}
    canon_counts: dict[str, list[int]] = {}

    for idx, row in enumerate(req_list):
        r_req = _get_field(row, "request_id")
        r_resp = _get_field(row, "response_id")
        r_eng = _get_field(row, "engine_request_id")
        if r_req and r_req not in by_req_id:
            by_req_id[r_req] = idx
            canon_counts.setdefault(r_req, []).append(idx)
        if r_resp:
            resp_counts.setdefault(r_resp, []).append(idx)
            for c in _canonical_request_id_candidates(r_resp):
                if idx not in canon_counts.get(c, ()):
                    canon_counts.setdefault(c, []).append(idx)
        if r_eng:
            eng_counts.setdefault(r_eng, []).append(idx)

    by_resp_id = {k: v[0] for k, v in resp_counts.items() if len(v) == 1}
    by_eng_id = {k: v[0] for k, v in eng_counts.items() if len(v) == 1}
    by_canon = {k: v[0] for k, v in canon_counts.items() if len(v) == 1}

    eid_matched_row: dict[str, int] = {}
    reconciled_events: list[Any] = []

    for ev in event_list:
        if not hasattr(ev, "engine_request_id"):
            reconciled_events.append(ev)
            continue
        eid = str(getattr(ev, "engine_request_id", "") or "")
        orig_req = getattr(ev, "request_id", None)
        orig_ext = getattr(ev, "external_request_id", None)
        eff_req = orig_req if isinstance(orig_req, str) and orig_req else eid_to_req.get(eid)
        eff_ext = orig_ext if isinstance(orig_ext, str) and orig_ext else eid_to_ext.get(eid)

        matched_idx: int | None = None
        if eff_req and eff_req in by_req_id:
            matched_idx = by_req_id[eff_req]
        elif orig_req is None:
            if eff_ext and eff_ext in by_resp_id:
                matched_idx = by_resp_id[eff_ext]
            elif eid and eid in by_eng_id:
                matched_idx = by_eng_id[eid]
            else:
                for cand in (
                    *_canonical_request_id_candidates(eff_ext),
                    *_canonical_request_id_candidates(eid),
                ):
                    if cand in by_canon:
                        matched_idx = by_canon[cand]
                        break

        if matched_idx is not None:
            row_obj = req_list[matched_idx]
            row_req = _get_field(row_obj, "request_id")
            row_resp = _get_field(row_obj, "response_id")
            row_eng = _get_field(row_obj, "engine_request_id")
            if orig_req is None:
                if row_req:
                    eff_req = row_req
                    if eid:
                        eid_to_req[eid] = row_req
                        eid_matched_row[eid] = matched_idx
                if row_resp:
                    eff_ext = row_resp
                    if eid:
                        eid_to_ext[eid] = row_resp
            else:
                if eid and eff_req == row_req and (row_eng is None or row_eng == f"eng-{row_req}"):
                    eid_matched_row[eid] = matched_idx
                if (
                    row_resp
                    and row_eng in {None, eid, f"eng-{row_req}"}
                    and (
                        eff_ext is None
                        or (
                            eff_ext != row_resp
                            and row_resp not in {f"chatcmpl-{row_req}", f"state-chatcmpl-{row_req}"}
                            and (
                                set(_canonical_request_id_candidates(eff_ext))
                                & set(_canonical_request_id_candidates(row_resp))
                            )
                        )
                    )
                ):
                    eff_ext = row_resp
                    if eid:
                        eid_to_ext[eid] = row_resp

        new_ev = ev
        if eff_req != orig_req:
            new_ev = replace(new_ev, request_id=eff_req)
        if eff_ext != orig_ext:
            new_ev = replace(new_ev, external_request_id=eff_ext)
        reconciled_events.append(new_ev)

    for eid, row_idx in eid_matched_row.items():
        row_obj = req_list[row_idx]
        r_req = _get_field(row_obj, "request_id") or ""
        r_resp = _get_field(row_obj, "response_id")
        r_eng = _get_field(row_obj, "engine_request_id")
        from_null_req = eid in eids_with_null_req

        new_eng = r_eng
        if r_eng is None or r_eng == f"eng-{r_req}":
            new_eng = eid

        new_resp = r_resp
        ext_val = eid_to_ext.get(eid)
        if ext_val and (
            r_resp is None
            or (
                not from_null_req
                and r_resp in {f"chatcmpl-{r_req}", f"state-chatcmpl-{r_req}"}
            )
        ):
            new_resp = ext_val

        if isinstance(row_obj, dict):
            if new_eng != r_eng:
                row_obj["engine_request_id"] = new_eng
            if new_resp != r_resp:
                row_obj["response_id"] = new_resp
        elif not isinstance(row_obj, Mapping):
            if new_eng != r_eng or new_resp != r_resp:
                req_list[row_idx] = replace(
                    row_obj,
                    engine_request_id=new_eng,
                    response_id=new_resp,
                )

    return tuple(reconciled_events), req_list


class NvidiaRuntime:
    """Explicit runtime backend implementing `CampaignRunner` backend protocol + `stop_owned()`."""

    # D4 test hook (signed note 2026-11-28, T-D4.2): the current run's ``state_lock``, set when a run
    # starts. Read-only, for the blocking-call tracer's held-lock check; nothing in the runtime reads it.
    _state_lock_for_tests: threading.RLock | None = None

    def __init__(
        self,
        *,
        campaign_id: str,
        release_manifest: Mapping[str, Any] | Path,
        authorization: Mapping[str, Any] | Path,
        campaign_dir: Path | None = None,
        root_dir: Path | None = None,
        verified_manifest: Mapping[str, Any] | Path | None = None,
        verified_approvals: Mapping[str, Any] | Path | None = None,
        stage_scope: str = "main",
        request_dispatcher: Callable[..., Mapping[str, Any]] | None = None,
        warmup_runner: Callable[..., Mapping[str, Any]] | None = None,
        drain_probe: Callable[..., Mapping[str, Any]] | None = None,
        drain_runner: Callable[..., Mapping[str, Any]] | None = None,
        server_starter: Callable[..., None] | None = None,
        request_canceller: Callable[[], bool | None] | None = None,
        warmup_canceller: Callable[[], bool | None] | None = None,
        drain_canceller: Callable[[], bool | None] | None = None,
        startup_canceller: Callable[[], bool | None] | None = None,
        engine_quiescence_probe: Callable[[], bool] | None = None,
        stream_backend: Any | None = None,
        concrete_schedules: Mapping[str, Any] | None = None,
        workload_bundles: Mapping[str, Any] | Path | None = None,
        lambda_cap_by_model: Mapping[str, float] | None = None,
        telemetry_sampler: Callable[[], Mapping[str, Any]] | None = None,
        telemetry_interval_s: float = 1.0,
        fingerprint_probe: Callable[[], Mapping[str, Any]] | None = None,
        admission_collector: Callable[
            ..., tuple[Sequence[Any], Any] | tuple[Sequence[Any], Any, Mapping[str, Any] | None]
        ]
        | None = None,
        client_clock_domain_probe: Callable[[], str] | None = None,
        max_outstanding_requests: int = 512,
        stop_owned_on_timeout: bool = True,
        cancel_grace_s: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        now_epoch_s: float | None = None,
        hourly_rate_usd: float | None = None,
        billing_quantum_seconds: float | None = None,
        storage_reserve_usd: float | None = None,
        term_timeout_s: float = 2.0,
        kill_timeout_s: float = 2.0,
        lifecycle_port: int | None = None,
        lifecycle_proc_root: Path = Path("/proc"),
        server_lifecycle: Any = None,
    ) -> None:
        self.campaign_id = validate_campaign_id(campaign_id)
        base_dir = campaign_dir if campaign_dir is not None else root_dir
        if base_dir is None:
            raise ValueError("NvidiaRuntime requires explicit campaign_dir or root_dir")
        # Run-limits record L4: what stop_server_after_local_failure stops (the lifecycle vLLM port, the
        # /proc it scans, the lifecycle manager that started the server, when there is one).
        self.lifecycle_port = int(lifecycle_port) if lifecycle_port is not None else LIFECYCLE_DEFAULT_PORT
        self.lifecycle_proc_root = Path(lifecycle_proc_root)
        self.server_lifecycle = server_lifecycle
        self.campaign_dir = _resolve_unique_campaign_dir(base_dir, self.campaign_id)
        self.root_dir = self.campaign_dir
        if stage_scope not in {"qualify", "estimate", "closing", "main"}:  # closing: S6, sample-size record §5
            raise ValueError(f"unsupported stage_scope: {stage_scope!r}")
        self.stage_scope = stage_scope

        self.release_manifest = verify_release_manifest_payload(release_manifest)
        self._clock = clock
        self._now_epoch_s = now_epoch_s
        self._request_dispatcher = request_dispatcher
        self._warmup_runner = warmup_runner
        self._drain_probe = drain_probe if drain_probe is not None else drain_runner
        self._server_starter = server_starter
        self._request_canceller = request_canceller
        self._warmup_canceller = warmup_canceller
        self._drain_canceller = drain_canceller
        self._startup_canceller = startup_canceller
        self._engine_quiescence_probe = engine_quiescence_probe
        self._stream_backend = stream_backend
        self._concrete_schedules = dict(concrete_schedules) if concrete_schedules is not None else {}
        self._workload_bundles = self._init_workload_bundles(workload_bundles)
        self._lambda_cap_by_model = {
            str(k): float(v) for k, v in (lambda_cap_by_model or {}).items()
        }
        self._telemetry_sampler = telemetry_sampler
        self._telemetry_interval_s = _require_finite_number(
            telemetry_interval_s,
            field_name="telemetry_interval_s",
            allow_zero=False,
        )
        self._telemetry_lock = threading.Lock()
        self._fingerprint_probe = fingerprint_probe
        self._admission_collector = admission_collector
        # (run id, request index) -> gate of a request prepared ahead of its send time
        self._send_gates: dict[tuple[str, int], SendGate] = {}
        self._client_clock_domain_probe = client_clock_domain_probe
        if type(max_outstanding_requests) is not int or max_outstanding_requests <= 0:
            raise ValueError("max_outstanding_requests must be a positive integer")
        self.max_outstanding_requests = int(max_outstanding_requests)
        self._stop_owned_on_timeout = bool(stop_owned_on_timeout)
        self._cancel_grace_s = (
            _require_finite_number(cancel_grace_s, field_name="cancel_grace_s", allow_zero=False)
            if cancel_grace_s is not None
            else None
        )
        self.term_timeout_s = _require_finite_number(
            term_timeout_s,
            field_name="term_timeout_s",
            allow_zero=False,
        )
        self.kill_timeout_s = _require_finite_number(
            kill_timeout_s,
            field_name="kill_timeout_s",
            allow_zero=False,
        )

        auth_payload = self._load_json_or_mapping(authorization, label="authorization")
        manifest_payload = self._resolve_manifest_payload(verified_manifest, auth_payload)
        self.verified_manifest = manifest_payload
        self.expected_manifest_sha256 = verify_manifest_integrity(
            self.verified_manifest,
            campaign_id=self.campaign_id,
            require_main_schema=(self.stage_scope == "main"),
            expected_stage_scope=self.stage_scope,
        )

        if self.stage_scope == "main":
            approvals_payload = self._resolve_approvals_payload(verified_approvals)
            self.verified_approvals = validate_approvals(
                approvals_payload,
                manifest_sha256=self.expected_manifest_sha256,
                campaign_id=self.campaign_id,
            )
        else:
            self.verified_approvals = None

        consumed = load_consumed_authorizations(
            self.campaign_dir.parent,
            current_campaign_id=self.campaign_id,
        )
        validated_auth = validate_authorization(
            auth_payload,
            manifest_sha256=self.expected_manifest_sha256,
            run_scope=self.campaign_id,
            now_epoch_s=self._now_epoch_s,
            consumed_identities=consumed,
            expected_stage_scope=self.stage_scope,
        )
        self.authorized_ceiling = dict(auth_payload)
        self.authorization_sha256 = str(validated_auth["authorization_sha256"])

        auth_max_s = float(validated_auth["max_seconds"])
        auth_max_usd = float(validated_auth["max_usd"])
        manifest_max_s = _require_finite_number(
            self.verified_manifest.get("max_seconds"),
            field_name="verified_manifest.max_seconds",
            allow_zero=False,
        )
        manifest_max_usd = _require_finite_number(
            self.verified_manifest.get("max_usd"),
            field_name="verified_manifest.max_usd",
            allow_zero=False,
        )
        if auth_max_s > manifest_max_s + 1e-9:
            raise ValueError(
                f"authorization max_seconds ({auth_max_s}) exceeds verified manifest ceiling ({manifest_max_s})"
            )
        if auth_max_usd > manifest_max_usd + 1e-9:
            raise ValueError(
                f"authorization max_usd ({auth_max_usd}) exceeds verified manifest ceiling ({manifest_max_usd})"
            )

        manifest_hourly = float(
            _require_finite_number(
                self.verified_manifest.get("hourly_rate_usd", 1.99),
                field_name="verified_manifest.hourly_rate_usd",
                allow_zero=False,
            )
        )
        auth_hourly = float(
            _require_finite_number(
                auth_payload.get("hourly_rate_usd", manifest_hourly),
                field_name="authorization.hourly_rate_usd",
                allow_zero=False,
            )
        )
        eff_hourly_rate = max(manifest_hourly, auth_hourly)
        if hourly_rate_usd is not None:
            eff_hourly_rate = max(
                eff_hourly_rate,
                float(_require_finite_number(hourly_rate_usd, field_name="hourly_rate_usd", allow_zero=False)),
            )

        manifest_quantum = float(
            _require_finite_number(
                self.verified_manifest.get("billing_quantum_seconds", 1.0),
                field_name="verified_manifest.billing_quantum_seconds",
                allow_zero=True,
            )
        )
        auth_quantum = float(
            _require_finite_number(
                auth_payload.get("billing_quantum_seconds", manifest_quantum),
                field_name="authorization.billing_quantum_seconds",
                allow_zero=True,
            )
        )
        eff_quantum = max(manifest_quantum, auth_quantum)
        if billing_quantum_seconds is not None:
            eff_quantum = max(
                eff_quantum,
                float(
                    _require_finite_number(
                        billing_quantum_seconds,
                        field_name="billing_quantum_seconds",
                        allow_zero=True,
                    )
                ),
            )

        manifest_reserve = float(
            _require_finite_number(
                self.verified_manifest.get("storage_reserve_usd", 0.0),
                field_name="verified_manifest.storage_reserve_usd",
                allow_zero=True,
            )
        )
        auth_reserve = float(
            _require_finite_number(
                auth_payload.get("storage_reserve_usd", manifest_reserve),
                field_name="authorization.storage_reserve_usd",
                allow_zero=True,
            )
        )
        eff_reserve = max(manifest_reserve, auth_reserve)
        if storage_reserve_usd is not None:
            eff_reserve = max(
                eff_reserve,
                float(
                    _require_finite_number(
                        storage_reserve_usd,
                        field_name="storage_reserve_usd",
                        allow_zero=True,
                    )
                ),
            )

        self.watchdog = BudgetWatchdog(
            campaign_id=self.campaign_id,
            campaign_dir=self.campaign_dir,
            authorization_sha256=self.authorization_sha256,
            max_seconds=min(auth_max_s, manifest_max_s),
            max_usd=min(auth_max_usd, manifest_max_usd),
            hourly_rate_usd=eff_hourly_rate,
            billing_quantum_seconds=eff_quantum,
            storage_reserve_usd=eff_reserve,
            clock=self._clock,
        )
        self._ownership_token = secrets.token_hex(16)
        self._spawned_Popens: list[subprocess.Popen[Any]] = []
        self._halted_by_watchdog: bool = bool(self.watchdog.unsafe_unconfirmed_stop)
        self.server_restarts: list[tuple[str, int]] = []
        self.drains: list[str] = []
        self.warmups: list[dict[str, object]] = []
        self.last_warmup_result: dict[str, object] | None = None
        self.started_run_ids: list[str] = []
        self.telemetry_samples: list[dict[str, object]] = []
        # Signed uniform-cap amendment B2 (2026-11-25), closed-loop capacity qualification only: a run
        # may write its artifacts outside raw/ and stop claiming attempts once a predicate holds.
        # Both are empty for every collect run, whose behaviour is unchanged.
        self._run_artifact_dirs: dict[str, Path] = {}
        self._closed_loop_stops: dict[str, Callable[[], bool]] = {}

    def set_run_artifact_dir(self, run_id: str, directory: Path) -> None:
        """Write ``run_id``'s run artifacts to ``directory`` instead of ``raw/<run_id>`` (B2)."""
        self._run_artifact_dirs[str(run_id)] = Path(directory)

    def set_closed_loop_stop(self, run_id: str, predicate: Callable[[], bool]) -> None:
        """Before claiming its next attempt, a closed-loop worker of ``run_id`` stops when
        ``predicate()`` is true; in-flight requests complete (B2: stop at D16 = n)."""
        self._closed_loop_stops[str(run_id)] = predicate


    @staticmethod
    def _load_json_or_mapping(
        source: Mapping[str, Any] | Path,
        *,
        label: str,
    ) -> dict[str, Any]:
        if isinstance(source, Path):
            if source.is_symlink() or not source.is_file():
                raise ValueError(f"{label} file missing or non-regular: {source}")
            try:
                loaded = json.loads(source.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, ValueError) as exc:
                raise ValueError(f"corrupted {label} JSON at {source}: {exc}") from exc
            if type(loaded) is not dict:
                raise ValueError(f"{label} JSON at {source} must be an object")
            return dict(loaded)
        if isinstance(source, Mapping):
            return dict(source)
        raise ValueError(f"{label} must be a Mapping or Path")

    def _resolve_manifest_payload(
        self,
        verified_manifest: Mapping[str, Any] | Path | None,
        auth_payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        if verified_manifest is not None:
            return self._load_json_or_mapping(verified_manifest, label="verified_manifest")
        expected_schema = (
            "paper1-nvidia-main-manifest-v2"
            if self.stage_scope == "main"
            else "paper1-nvidia-stage-manifest-v2"
        )
        if auth_payload.get("schema_version") == expected_schema:
            return dict(auth_payload)
        filename = "main-manifest.json" if self.stage_scope == "main" else "stage-manifest.json"
        candidate = self.campaign_dir / "manifest" / filename
        if candidate.exists() or candidate.is_symlink():
            return self._load_json_or_mapping(candidate, label=filename)
        raise ValueError(
            f"NvidiaRuntime requires an independently verified {expected_schema} manifest"
        )

    def _resolve_approvals_payload(
        self,
        verified_approvals: Mapping[str, Any] | Path | None,
    ) -> dict[str, Any]:
        if verified_approvals is not None:
            return self._load_json_or_mapping(verified_approvals, label="verified_approvals")
        candidate = self.campaign_dir / "manifest" / "approvals.json"
        if candidate.exists() or candidate.is_symlink():
            return self._load_json_or_mapping(candidate, label="approvals.json")
        raise ValueError(
            "NvidiaRuntime in stage_scope='main' requires verified human approvals (paper1-nvidia-approvals-v2)"
        )

    @property
    def lock_path(self) -> Path:
        return self.campaign_dir / "manifest" / "launcher.lock.json"

    @property
    def owned_processes_path(self) -> Path:
        return self.campaign_dir / "manifest" / "owned-processes.json"

    def call_provider_api(self, action: str) -> None:
        from paper1.nvidia_campaign import ProviderApiForbiddenError

        raise ProviderApiForbiddenError(f"provider API call forbidden inside NvidiaRuntime: {action}")

    def _mark_lock_unconfirmed_stop(self) -> None:
        """Persist `unsafe_unconfirmed_stop = True` into `launcher.lock.json` so lock is retained."""
        if not self.watchdog.unsafe_unconfirmed_stop and self.watchdog.stop_confirmed:
            return
        if self.lock_path.is_file() and not self.lock_path.is_symlink():
            with suppress(OSError, ValueError):
                existing = json.loads(self.lock_path.read_text(encoding="utf-8"))
                if type(existing) is dict:
                    existing["stop_confirmed"] = False
                    existing["engine_quiescence_confirmed"] = bool(
                        self.watchdog.engine_quiescence_confirmed
                    )
                    existing["unsafe_unconfirmed_stop"] = True
                    existing["unconfirmed_stop_reason"] = self.watchdog.unconfirmed_stop_reason
                    _write_atomic_json(self.lock_path, existing)

    def _has_recorded_owned_processes(self) -> bool:
        if self.lock_path.is_file() and not self.lock_path.is_symlink():
            with suppress(OSError, ValueError):
                lp = json.loads(self.lock_path.read_text(encoding="utf-8"))
                if type(lp) is dict and bool(lp.get("owned_processes")):
                    return True
        if self.owned_processes_path.is_file() and not self.owned_processes_path.is_symlink():
            with suppress(OSError, ValueError):
                rp = json.loads(self.owned_processes_path.read_text(encoding="utf-8"))
                if (
                    type(rp) is dict
                    and rp.get("status") in {"ACTIVE", "STOPPING"}
                    and bool(rp.get("owned_processes"))
                ):
                    return True
        return False

    def _stop_owned_on_watchdog_timeout(self) -> dict[str, object] | bool:
        """Stop owned child processes on watchdog timeout while retaining launcher lock identity."""
        if not self._stop_owned_on_timeout or not self._has_recorded_owned_processes():
            return {
                "stopped_owned_pids": [],
                "terminated_via": "NONE",
                "lock_released": False,
            }
        saved_lock: dict[str, Any] | None = None
        if self.lock_path.is_file() and not self.lock_path.is_symlink():
            with suppress(OSError, ValueError):
                loaded_lock = json.loads(self.lock_path.read_text(encoding="utf-8"))
                if type(loaded_lock) is dict:
                    saved_lock = dict(loaded_lock)
        rep = stop_owned_campaign(
            self.campaign_dir,
            campaign_id=self.campaign_id,
            term_timeout_s=min(self.term_timeout_s, 0.5),
            kill_timeout_s=min(self.kill_timeout_s, 0.5),
        )
        # Re-establish launcher lock (with cleared owned_processes) so CampaignRunner still holds its lock
        if saved_lock is not None and not self.lock_path.exists():
            saved_lock["owned_processes"] = []
            saved_lock.pop("stopping", None)
            _write_atomic_json(self.lock_path, saved_lock)
        return rep

    def _get_stop_owned_callback(self) -> Callable[[], dict[str, object] | bool] | None:
        if not self._stop_owned_on_timeout:
            return None

        def _cb() -> dict[str, object] | bool:
            return self._stop_owned_on_watchdog_timeout()

        _cb.has_owned_processes = self._has_recorded_owned_processes  # type: ignore[attr-defined]
        return _cb

    def _ensure_lock_held(self) -> dict[str, Any]:
        from paper1.nvidia_evidence import record_authorization_usage

        self.watchdog.require_stop_confirmed("lock_acquire")
        consumed = load_consumed_authorizations(
            self.campaign_dir.parent,
            current_campaign_id=self.campaign_id,
        )
        validated_auth = validate_authorization(
            self.authorized_ceiling,
            manifest_sha256=self.expected_manifest_sha256,
            run_scope=self.campaign_id,
            now_epoch_s=self._now_epoch_s,
            consumed_identities=consumed,
            expected_stage_scope=self.stage_scope,
        )
        exec_id = validated_auth.get("execution_id")
        record_authorization_usage(
            self.campaign_dir.parent,
            campaign_id=self.campaign_id,
            authorization_sha256=self.authorization_sha256,
            execution_id=str(exec_id) if type(exec_id) is str else None,
            terminal=False,
        )
        locked = acquire_launcher_lock_atomic(
            self.lock_path,
            campaign_id=self.campaign_id,
            effective_pid=os.getpid(),
            ownership_token=self._ownership_token,
            alive_check=is_process_alive,
            allow_same_pid_reentrant=True,
        )
        tok = locked.get("ownership_token")
        if type(tok) is str and len(tok) >= 8:
            self._ownership_token = tok
        return locked

    def _check_not_stopping(self) -> None:
        manifest_dir = self.campaign_dir / "manifest"
        stop_fence = manifest_dir / "stop-in-progress.json"
        if stop_fence.exists() or stop_fence.is_symlink():
            raise ProcessStopError(
                f"cannot spawn owned process for {self.campaign_id}: stop-owned is currently in progress"
            )
        if self.lock_path.is_file() and not self.lock_path.is_symlink():
            with suppress(OSError, ValueError):
                lp = json.loads(self.lock_path.read_text(encoding="utf-8"))
                if type(lp) is dict and bool(lp.get("stopping", False)):
                    raise ProcessStopError(
                        f"cannot spawn owned process for {self.campaign_id}: launcher lock is marked stopping"
                    )
        if self.owned_processes_path.is_file() and not self.owned_processes_path.is_symlink():
            with suppress(OSError, ValueError):
                rp = json.loads(self.owned_processes_path.read_text(encoding="utf-8"))
                if type(rp) is dict and rp.get("status") == "STOPPING":
                    raise ProcessStopError(
                        f"cannot spawn owned process for {self.campaign_id}: owned-processes status is STOPPING"
                    )

    def spawn_owned_process(
        self,
        argv: Sequence[str],
        *,
        role: str = "worker",
        env: Mapping[str, str] | None = None,
        cwd: Path | None = None,
    ) -> OwnedProcessHandle:
        """Spawn a child process in a dedicated process group and record its kernel ownership."""
        if not argv or any(type(a) is not str or not a for a in argv):
            raise ValueError("argv must be a non-empty sequence of non-empty strings")
        self.watchdog.require_stop_confirmed("startup")
        self.watchdog.check_and_advance("startup")
        manifest_dir = self.campaign_dir / "manifest"
        with _acquire_ownership_flock(manifest_dir):
            self._check_not_stopping()
            lock_data = self._ensure_lock_held()
            self._check_not_stopping()
            token = str(lock_data["ownership_token"])

            child_env = dict(os.environ)
            if env is not None:
                child_env.update({str(k): str(v) for k, v in env.items()})
            child_env["PAPER1_CAMPAIGN_ID"] = self.campaign_id
            child_env["PAPER1_OWNERSHIP_TOKEN"] = token

            proc = subprocess.Popen(
                list(argv),
                cwd=cwd or self.campaign_dir,
                env=child_env,
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._spawned_Popens.append(proc)
            pid = int(proc.pid)
            pgid = get_process_pgid(pid) or pid
            start_id = get_process_start_identity(pid)
            if start_id is None:
                with suppress(OSError):
                    proc.kill()
                    proc.wait(timeout=2.0)
                raise ProcessStopError(f"spawned process pid={pid} exited before start_identity capture")

            try:
                self._check_not_stopping()
            except ProcessStopError:
                with suppress(OSError):
                    if pgid > 0 and pgid != os.getpgid(os.getpid()):
                        os.killpg(pgid, signal.SIGKILL)
                    else:
                        proc.kill()
                    proc.wait(timeout=2.0)
                raise

            entry = {
                "pid": pid,
                "pgid": pgid,
                "campaign_id": self.campaign_id,
                "role": str(role),
                "start_identity": start_id,
                "ownership_token": token,
                "argv": list(argv),
            }
            owned_list = list(lock_data.get("owned_processes", []))
            owned_list.append(entry)
            lock_data["owned_processes"] = owned_list
            _write_atomic_json(self.lock_path, lock_data)
            _write_atomic_json(
                self.owned_processes_path,
                {
                    "schema_version": LAUNCHER_LOCK_SCHEMA_V2,
                    "campaign_id": self.campaign_id,
                    "status": "ACTIVE",
                    "owned_processes": owned_list,
                },
            )
        return OwnedProcessHandle(
            pid=pid,
            pgid=pgid,
            campaign_id=self.campaign_id,
            role=str(role),
            start_identity=start_id,
            ownership_token=token,
            argv=tuple(argv),
        )

    def stop_owned(self) -> dict[str, object]:
        """Terminate all processes owned by this campaign and release lock only after confirmation."""
        rep = stop_owned_campaign(
            self.campaign_dir,
            campaign_id=self.campaign_id,
            term_timeout_s=self.term_timeout_s,
            kill_timeout_s=self.kill_timeout_s,
        )
        if bool(rep.get("lock_released", False)) and not _has_active_unconfirmed_workers(
            self.campaign_id, self.campaign_dir
        ):
            with self.watchdog._lock:  # D4 fix round 1, M2: never races the writer's merge (memory only)
                self.watchdog.stop_confirmed = True
                self.watchdog.engine_quiescence_confirmed = True
                self.watchdog.unsafe_unconfirmed_stop = False
                self.watchdog.unconfirmed_stop_reason = None
                self.watchdog.unconfirmed_stop_id = None
            self._halted_by_watchdog = False
            with suppress(OSError, ValueError):
                if self.watchdog.usage_path.is_file():
                    self.watchdog.persist()
        return rep

    def stop_server_after_local_failure(self) -> dict[str, Any]:
        """Run-limits record L4 (signed 2026-11-25), step 1: stop the server this campaign owns after a
        local run failure, while the runner keeps the launcher lock.

        The lifecycle manager (when one started the server) terminates it first, without the drain wait
        (``stop_without_drain``), so that its own state is reset and the next ``switch_model`` starts a
        fresh server; then ``stop_lifecycle_servers`` stops
        any vLLM server left on the port or in the registry and confirms the port is free (it raises
        ``ProcessStopError`` otherwise). Never ``stop_owned_campaign``: that releases the launcher lock the
        runner holds. Afterwards it waits, within the cancel grace, for in-process workers of a
        preempted phase to end. Returns the stop report; ``unconfirmed_workers_alive`` true means a
        worker is still running and the stop is not confirmed.
        """
        grace_s = float(self._cancel_grace_s) if self._cancel_grace_s is not None else LOCAL_FAILURE_WORKER_GRACE_S
        report: dict[str, Any] = {"port": self.lifecycle_port, "launcher_lock_kept": True, "grace_s": grace_s}
        lifecycle = self.server_lifecycle
        if lifecycle is not None:
            # Ruling R14: terminate without the quiesce/drain wait (the failed run has no data value, and a
            # shorter stop leaves a shorter window for a signal). A manager without such a stop fails closed.
            stop = getattr(lifecycle, "stop_without_drain", None)
            if not callable(stop):
                raise ProcessStopError("LIFECYCLE_MANAGER_HAS_NO_STOP_WITHOUT_DRAIN")
            stop(term_timeout_s=self.term_timeout_s, kill_timeout_s=self.kill_timeout_s)
            report["lifecycle_stop"] = "TERMINATED_WITHOUT_DRAIN"
        report["servers"] = stop_lifecycle_servers(
            self.campaign_dir,
            port=self.lifecycle_port,
            term_timeout_s=self.term_timeout_s,
            kill_timeout_s=self.kill_timeout_s,
            proc_root=self.lifecycle_proc_root,
        )
        deadline = time.monotonic() + grace_s
        while _has_active_unconfirmed_workers(self.campaign_id, self.campaign_dir) and time.monotonic() < deadline:
            time.sleep(0.02)
        report["unconfirmed_workers_alive"] = _has_active_unconfirmed_workers(self.campaign_id, self.campaign_dir)
        return report

    def clear_halt_after_resolution(self) -> None:
        """Clear the backend halt once the watchdog has accepted a valid unconfirmed-stop resolution.

        ``__init__`` sets the halt from the persisted unsafe flag; only ``stop_owned`` cleared it, and the
        collect path never calls that, so ``restart_server`` skipped the model-name switch (rental 1,
        2026-11-24: the first 3B run was served as ``main7b``). Signed run-limits record section 6.
        """
        if self.watchdog.unsafe_unconfirmed_stop:
            raise UnconfirmedStopError(
                "cannot clear the backend halt: the unconfirmed stop has no accepted resolution"
            )
        self._halted_by_watchdog = False

    def restart_server(self, model_id: str, replicate_seed: int) -> None:
        self.watchdog.require_stop_confirmed("startup")
        self._ensure_lock_held()
        self._verify_live_fingerprint()
        _res: Any = None
        if self._server_starter is not None:
            try:
                _res, timeout_s, start_t = self.watchdog.run_with_timeout(
                    "startup",
                    _wrap_stage_callback(self._server_starter, model_id, replicate_seed),
                    check_phase="startup",
                    cancel_fn=self._startup_canceller or getattr(self._server_starter, "cancel", None),
                    confirm_stopped_fn=self._engine_quiescence_probe,
                    stop_owned_fn=self._get_stop_owned_callback(),
                    cancel_grace_s=self._cancel_grace_s,
                )
            except BudgetExceededError:
                self._halted_by_watchdog = True
                self._mark_lock_unconfirmed_stop()
                raise
        else:
            start_t = self.watchdog.sync_clock()
            timeout_s = self.watchdog.effective_timeout("startup")
        end_t = self.watchdog.sync_clock()
        try:
            self.watchdog.check_and_advance(
                "startup",
                phase_elapsed_s=max(0.0, end_t - start_t),
                phase_ceiling_s=timeout_s,
            )
        except BudgetExceededError:
            self._halted_by_watchdog = True
            self._mark_lock_unconfirmed_stop()
            raise
        if not self._halted_by_watchdog:
            self.server_restarts.append((model_id, int(replicate_seed)))
            if hasattr(self, "_stream_backend") and self._stream_backend is not None:
                self._stream_backend.model = model_id
                if isinstance(_res, str) and _res.strip() and hasattr(self._stream_backend, "base_url"):
                    self._stream_backend.base_url = _res.strip()

    def _verify_live_fingerprint(self) -> None:
        if self._fingerprint_probe is None:
            return
        from paper1.nvidia_campaign import ConfigurationDriftError

        live = self._fingerprint_probe()
        if not isinstance(live, Mapping):
            raise ConfigurationDriftError("fingerprint_probe must return a Mapping")
        for key in ("source_sha256", "config_sha256", "runtime_sha256", "image_digest", "gpu_uuid"):
            expected = self.verified_manifest.get(key) or self.release_manifest.get(key)
            actual = live.get(key)
            if expected and actual is not None and str(actual) != str(expected):
                raise ConfigurationDriftError(
                    f"live runtime fingerprint drift on {key}: expected {expected!r}, got {actual!r}"
                )
        expected_revs = (
            self.verified_manifest.get("model_revisions")
            or self.release_manifest.get("expected_model_revisions")
            or self.release_manifest.get("model_revisions")
        )
        actual_revs = live.get("model_revisions") or live.get("observed_model_revisions")
        if (
            isinstance(expected_revs, Mapping)
            and actual_revs is not None
            and (not isinstance(actual_revs, Mapping) or dict(actual_revs) != dict(expected_revs))
        ):
            raise ConfigurationDriftError(
                f"live runtime fingerprint drift on model_revisions: "
                f"expected {dict(expected_revs)!r}, got {actual_revs!r}"
            )

    def _init_workload_bundles(
        self,
        workload_bundles: Mapping[str, Any] | Path | None,
    ) -> dict[str, Any]:
        from paper1.nvidia_workload import load_workload_bundles_from_dir

        if isinstance(workload_bundles, Path):
            if workload_bundles.is_dir():
                return dict(load_workload_bundles_from_dir(workload_bundles))
            if workload_bundles.is_file() and not workload_bundles.is_symlink():
                loaded = json.loads(workload_bundles.read_text(encoding="utf-8"))
                if isinstance(loaded, Mapping):
                    return dict(loaded)
            raise ValueError(f"invalid workload_bundles path: {workload_bundles}")
        if isinstance(workload_bundles, Mapping):
            return dict(workload_bundles)
        default_wdir = self.campaign_dir / "workload"
        if default_wdir.is_dir():
            with suppress(Exception):
                loaded_bundles = load_workload_bundles_from_dir(default_wdir)
                if loaded_bundles:
                    return dict(loaded_bundles)
        return {}

    def _resolve_workload_prompt(
        self,
        run_plan_or_dict: Any,
        req_idx: int,
        *,
        phase: str = "MEASUREMENT",
        run_id_override: str | None = None,
    ) -> dict[str, Any]:
        if isinstance(run_plan_or_dict, Mapping):
            run_id = str(run_id_override or run_plan_or_dict.get("run_id", ""))
            cell_id = str(run_plan_or_dict.get("cell_id", run_plan_or_dict.get("bundle_id", "")))
            raw_mode = run_plan_or_dict.get(
                "generation_mode",
                run_plan_or_dict.get("length_mode", "FIXED_LENGTH"),
            )
            default_out_max = run_plan_or_dict.get(
                "output_tokens_max",
                run_plan_or_dict.get("output_max_tokens", run_plan_or_dict.get("max_tokens")),
            )
            default_in_tok = run_plan_or_dict.get(
                "input_tokens",
                run_plan_or_dict.get("expected_input_tokens"),
            )
            plan_prompts = (
                run_plan_or_dict.get("warmup_prompts")
                if phase == "WARMUP" and run_plan_or_dict.get("warmup_prompts")
                else run_plan_or_dict.get("prompts", run_plan_or_dict.get("workload_bundle"))
            )
        else:
            run_id = str(run_id_override or getattr(run_plan_or_dict, "run_id", ""))
            cell_id = str(
                getattr(
                    run_plan_or_dict,
                    "cell_id",
                    getattr(run_plan_or_dict, "bundle_id", ""),
                )
            )
            raw_mode = getattr(
                run_plan_or_dict,
                "generation_mode",
                getattr(run_plan_or_dict, "length_mode", "FIXED_LENGTH"),
            )
            default_out_max = getattr(
                run_plan_or_dict,
                "output_tokens_max",
                getattr(
                    run_plan_or_dict,
                    "output_max_tokens",
                    getattr(run_plan_or_dict, "max_tokens", None),
                ),
            )
            default_in_tok = getattr(
                run_plan_or_dict,
                "input_tokens",
                getattr(run_plan_or_dict, "expected_input_tokens", None),
            )
            plan_prompts = (
                getattr(run_plan_or_dict, "warmup_prompts", None)
                if phase == "WARMUP" and getattr(run_plan_or_dict, "warmup_prompts", None)
                else getattr(
                    run_plan_or_dict,
                    "prompts",
                    getattr(run_plan_or_dict, "workload_bundle", None),
                )
            )

        default_gen_mode = str(getattr(raw_mode, "value", raw_mode))
        candidates: list[Any] = []
        if plan_prompts is not None:
            candidates.append(plan_prompts)
        for key in (run_id, cell_id, "*", "default"):
            if key and key in self._workload_bundles:
                candidates.append(self._workload_bundles[key])
        if "prompts" in self._workload_bundles or "warmup_prompts" in self._workload_bundles:
            candidates.append(self._workload_bundles)
        if run_id and run_id in self._concrete_schedules:
            candidates.append(self._concrete_schedules[run_id])

        chosen_item: Any = None
        bundle_gen_mode = default_gen_mode
        for cand in candidates:
            if hasattr(cand, "prompts") or hasattr(cand, "warmup_prompts"):
                bundle_gen_mode = str(getattr(cand, "generation_mode", bundle_gen_mode))
                seq = (
                    getattr(cand, "warmup_prompts", ())
                    if phase == "WARMUP" and getattr(cand, "warmup_prompts", ())
                    else getattr(cand, "prompts", ())
                )
                if seq:
                    chosen_item = seq[req_idx % len(seq)]
                    break
            elif isinstance(cand, Mapping):
                bundle_gen_mode = str(cand.get("generation_mode", bundle_gen_mode))
                seq = (
                    cand.get("warmup_prompts")
                    if phase == "WARMUP" and cand.get("warmup_prompts")
                    else cand.get("prompts")
                )
                if isinstance(seq, Sequence) and not isinstance(seq, (str, bytes)) and len(seq) > 0:
                    chosen_item = seq[req_idx % len(seq)]
                    break
                if "prompt_text" in cand or "prompt" in cand or "messages" in cand:
                    chosen_item = cand
                    break
            elif isinstance(cand, Sequence) and not isinstance(cand, (str, bytes)) and len(cand) > 0:
                first_el = cand[req_idx % len(cand)]
                if isinstance(first_el, Mapping) or hasattr(first_el, "prompt_text"):
                    chosen_item = first_el
                    break

        if chosen_item is None:
            raise WarmupConvergenceError(
                f"missing prepared workload bundle / prompt spec for run_id={run_id!r} "
                f"(cell_id={cell_id!r}, phase={phase}, req_idx={req_idx}); "
                "synthetic prompt fallback is forbidden"
            )

        def _get_field(obj: Any, *names: str, default: Any = None) -> Any:
            if isinstance(obj, Mapping):
                for n in names:
                    if n in obj and obj[n] is not None:
                        return obj[n]
                return default
            for n in names:
                val = getattr(obj, n, None)
                if val is not None:
                    return val
            return default

        prompt_text = _get_field(chosen_item, "prompt_text", "prompt")
        if prompt_text is None:
            msgs = _get_field(chosen_item, "messages")
            if (
                isinstance(msgs, Sequence)
                and len(msgs) >= 1
                and isinstance(msgs[0], Mapping)
                and type(msgs[0].get("content")) is str
            ):
                prompt_text = msgs[0]["content"]
        prompt_id = _get_field(chosen_item, "prompt_id", "id")
        in_tok = _get_field(
            chosen_item,
            "input_tokens",
            "expected_input_tokens",
            default=default_in_tok,
        )
        out_max = _get_field(
            chosen_item,
            "output_tokens_max",
            "output_max_tokens",
            "max_tokens",
            default=default_out_max,
        )
        gen_mode_val = _get_field(
            chosen_item,
            "generation_mode",
            "length_mode",
            default=bundle_gen_mode,
        )
        gen_mode_str = str(getattr(gen_mode_val, "value", gen_mode_val))
        req_id = _get_field(
            chosen_item,
            "request_id",
            default=(
                f"{run_id}-warmup-{req_idx:05d}"
                if phase == "WARMUP"
                else f"{run_id}-req-{req_idx}"
            ),
        )
        if phase == "WARMUP":
            req_id = f"{run_id}-warmup-{req_idx:05d}"
        elif req_idx >= 1:
            base_req_id = str(req_id)
            if (
                base_req_id == str(_get_field(chosen_item, "request_id", default=""))
                and req_idx > 0
                and not base_req_id.endswith(f"-{req_idx}")
                and not base_req_id.endswith(f"-{req_idx:05d}")
            ):
                req_id = f"{base_req_id}-r{req_idx}"

        if (
            type(prompt_text) is not str
            or not prompt_text.strip()
            or type(prompt_id) is not str
            or not prompt_id.strip()
            or type(in_tok) is not int
            or in_tok <= 0
            or type(out_max) is not int
            or out_max <= 0
        ):
            raise WarmupConvergenceError(
                f"incomplete workload prompt record for run_id={run_id!r} (phase={phase}, req_idx={req_idx}): "
                f"prompt_id={prompt_id!r}, input_tokens={in_tok!r}, output_tokens_max={out_max!r}"
            )
        return {
            "request_id": str(req_id),
            "prompt_id": prompt_id.strip(),
            "prompt_text": prompt_text,
            "input_tokens": int(in_tok),
            "output_tokens_max": int(out_max),
            "generation_mode": gen_mode_str,
            "scheduled_offset_s": _get_field(chosen_item, "scheduled_offset_s"),
            "integrated_intensity_draw": _get_field(chosen_item, "integrated_intensity_draw"),
        }

    def _sample_and_sanitize_telemetry(self, run_id: str, step_idx: int) -> dict[str, object] | None:
        if self._telemetry_sampler is None:
            return None
        from paper1.nvidia_qualification import sanitize_log_text

        with self._telemetry_lock:
            raw = self._telemetry_sampler()
            if not isinstance(raw, Mapping):
                raise ValueError("telemetry_sampler must return a Mapping")  # noqa: TRY004
            sanitized: dict[str, object] = {
                "run_id": run_id,
                "sample_index": int(step_idx),
                "timestamp_s": round(float(self._clock()), 6),
            }
            for k, v in raw.items():
                if type(v) is str:
                    sanitized[str(k)] = sanitize_log_text(v)
                else:
                    sanitized[str(k)] = v
            self.telemetry_samples.append(sanitized)
            return sanitized

    def _resolve_warmup_schedule(
        self,
        run_id: str,
        warmup_plan: Mapping[str, Any],
        *,
        model_id: str,
        is_open_loop: bool,
        is_e4: bool,
        poisson_rate: float,
        lambda_cap: float,
        max_warmup_attempts: int,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        if not is_open_loop:
            warmup_mode = str(warmup_plan.get("warmup_mode", "sequential"))
            sched_source = (
                "CLOSED_LOOP_CONCURRENCY_REFILL"
                if warmup_mode == "closed_loop"
                else "SEQUENTIAL"
            )
            entries = [
                {
                    "attempt_index": idx,
                    "request_id": f"warmup-{run_id}-a{idx:04d}",
                    "planned_offset_s": 0.0,
                    "schedule_mapping": sched_source,
                }
                for idx in range(max_warmup_attempts)
            ]
            return (
                {
                    "schedule_source": sched_source,
                    "synthetic_timer_fixture": False,
                    "schedule_manifest_sha256": None,
                    "run_schedule_sha256": None,
                    "schedule_mapping": sched_source,
                },
                entries,
            )

        if bool(warmup_plan.get("synthetic_timer_fixture", False)):
            raw_offsets = warmup_plan.get(
                "arrival_offsets_s",
                warmup_plan.get("warmup_arrival_offsets_s"),
            )
            if (
                isinstance(raw_offsets, Sequence)
                and not isinstance(raw_offsets, (str, bytes))
                and len(raw_offsets) > 0
            ):
                offsets = [float(x) for x in raw_offsets[:max_warmup_attempts]]
            else:
                eff_rate = poisson_rate if poisson_rate > 0.0 else 1.0
                offsets = [idx / eff_rate for idx in range(max_warmup_attempts)]
            entries = [
                {
                    "attempt_index": idx,
                    "request_id": f"warmup-{run_id}-a{idx:04d}",
                    "planned_offset_s": float(off),
                    "schedule_mapping": "SYNTHETIC_TIMER_FIXTURE",
                }
                for idx, off in enumerate(offsets)
            ]
            return (
                {
                    "schedule_source": "SYNTHETIC_TIMER_FIXTURE",
                    "synthetic_timer_fixture": True,
                    "schedule_manifest_sha256": None,
                    "run_schedule_sha256": None,
                    "schedule_mapping": "SYNTHETIC_TIMER_FIXTURE",
                },
                entries,
            )

        raw_sched: Any = warmup_plan.get("warmup_schedule")
        if raw_sched is None:
            raw_sched = self._concrete_schedules.get("WARMUP")
        if raw_sched is None:
            raw_sched = self._concrete_schedules.get(f"WARMUP:{run_id}")
        if raw_sched is None and run_id in self._concrete_schedules:
            cand = self._concrete_schedules[run_id]
            if isinstance(cand, Mapping) or hasattr(cand, "manifest_path"):
                raw_sched = cand
        if raw_sched is None:
            raise WarmupConvergenceError(
                f"missing frozen WARMUP schedule for open-loop run_id={run_id!r}; "
                "synthetic timer fallback requires synthetic_timer_fixture=True"
            )

        rows: list[dict[str, Any]] = []
        m_path_raw: Any = None
        expected_m_sha: Any = None
        verified_manifest_sha: str | None = None
        verified_run_sha: str | None = None
        if isinstance(raw_sched, Mapping):
            m_path_raw = raw_sched.get("manifest_path")
            expected_m_sha = raw_sched.get("manifest_sha256")
        elif hasattr(raw_sched, "manifest_path"):
            m_path_raw = getattr(raw_sched, "manifest_path", None)
            expected_m_sha = getattr(raw_sched, "manifest_sha256", None)

        if m_path_raw is not None:
            if type(expected_m_sha) is not str or not is_sha256_hex(expected_m_sha):
                raise WarmupConvergenceError(
                    f"missing or invalid manifest_sha256 (SHA-256 required) for frozen WARMUP schedule of {run_id}"
                )
            m_path = Path(str(m_path_raw))
            if not m_path.is_file() or m_path.is_symlink():
                raise WarmupConvergenceError(
                    f"frozen WARMUP schedule manifest_path missing for {run_id}: {m_path}"
                )
            actual_m_sha = hashlib.sha256(m_path.read_bytes()).hexdigest()
            if actual_m_sha != expected_m_sha.lower():
                raise WarmupConvergenceError(
                    f"frozen WARMUP schedule manifest_sha256 SHA-256 mismatch for {run_id}: "
                    f"expected {expected_m_sha}, got {actual_m_sha}"
                )
            verified_manifest_sha = actual_m_sha
            try:
                m_data = json.loads(m_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise WarmupConvergenceError(
                    f"failed to parse frozen WARMUP schedule manifest for {run_id}: {exc}"
                ) from exc
            if not isinstance(m_data, Mapping) or m_data.get("schema_version") != "1.0.0":
                raise WarmupConvergenceError(
                    f"invalid frozen WARMUP schedule manifest schema_version for {run_id}: "
                    f"{m_data.get('schema_version') if isinstance(m_data, Mapping) else type(m_data).__name__!r}"
                )
            sched_path_str = m_data.get("schedule_path")
            sched_jsonl = (
                Path(str(sched_path_str))
                if sched_path_str
                else (m_path.parent / "concrete-open-loop-schedules.jsonl")
            )
            if not sched_jsonl.is_file():
                sched_jsonl = m_path.parent / "concrete-open-loop-schedules.jsonl"
            if not sched_jsonl.is_file() or sched_jsonl.is_symlink():
                raise WarmupConvergenceError(
                    f"frozen WARMUP schedule JSONL file missing for {run_id}: {sched_jsonl}"
                )
            expected_sched_sha = str(m_data.get("schedule_sha256", "")).lower()
            actual_sched_sha = hashlib.sha256(sched_jsonl.read_bytes()).hexdigest()
            if not is_sha256_hex(expected_sched_sha) or actual_sched_sha != expected_sched_sha:
                raise WarmupConvergenceError(
                    f"frozen WARMUP schedule_sha256 SHA-256 mismatch for {run_id}"
                )
            run_hasher = hashlib.sha256()
            for raw_line in sched_jsonl.read_text(encoding="utf-8").splitlines():
                line_s = raw_line.strip()
                if not line_s:
                    continue
                if run_id not in line_s or '"WARMUP"' not in line_s:
                    continue
                obj = json.loads(line_s)
                if (
                    isinstance(obj, Mapping)
                    and str(obj.get("phase", "")) == "WARMUP"
                    and str(obj.get("run_id", "")) == run_id
                ):
                    canonical_line = (
                        json.dumps(
                            obj,
                            sort_keys=True,
                            separators=(",", ":"),
                            ensure_ascii=False,
                            allow_nan=False,
                        )
                        + "\n"
                    ).encode("utf-8")
                    if (line_s + "\n").encode("utf-8") != canonical_line:
                        raise WarmupConvergenceError(
                            f"non-canonical frozen WARMUP schedule JSONL line for {run_id}"
                        )
                    rows.append(dict(obj))
                    run_hasher.update(canonical_line)
            verified_run_sha = run_hasher.hexdigest()
            run_sha_root = m_data.get("run_schedule_sha256")
            warmup_sha_map = (
                run_sha_root.get("WARMUP") if isinstance(run_sha_root, Mapping) else None
            )
            if not isinstance(warmup_sha_map, Mapping) or run_id not in warmup_sha_map:
                raise WarmupConvergenceError(
                    f"missing frozen WARMUP run_schedule_sha256 entry for {run_id}"
                )
            exp_run_sha = str(warmup_sha_map[run_id]).lower()
            if not is_sha256_hex(exp_run_sha) or verified_run_sha != exp_run_sha:
                raise WarmupConvergenceError(
                    f"frozen WARMUP run_schedule_sha256 SHA-256 mismatch for {run_id}"
                )
        else:
            raise WarmupConvergenceError(
                f"invalid frozen WARMUP schedule descriptor for {run_id}; expected manifest_path + manifest_sha256"
            )

        if not rows:
            raise WarmupConvergenceError(
                f"no frozen WARMUP schedule rows found for open-loop run_id={run_id!r}"
            )

        expected_mapping = "E4_WARMUP_STEADY_0_6" if is_e4 else "RHO_LAMBDA_CAP"
        if is_e4:
            expected_rate = 0.6 * lambda_cap
        else:
            rho_raw = warmup_plan.get("rho_nominal")
            rho_val = (
                float(rho_raw)
                if type(rho_raw) in (int, float) and float(rho_raw) > 0.0
                else (poisson_rate / lambda_cap if lambda_cap > 0.0 else 0.0)
            )
            expected_rate = rho_val * lambda_cap if rho_val > 0.0 else poisson_rate

        entries = []
        prev_off_s = 0.0
        for idx, r in enumerate(rows[:max_warmup_attempts]):
            raw_idx = r.get("attempt_index", r.get("request_index"))
            if type(raw_idx) is not int or raw_idx != idx:
                raise WarmupConvergenceError(
                    f"non-contiguous frozen WARMUP attempt_index for {run_id}: expected {idx}, got {raw_idx!r}"
                )
            if "model_id" in r or m_path_raw is not None:
                row_model_id = str(r.get("model_id", ""))
                if row_model_id != model_id:
                    raise WarmupConvergenceError(
                        f"frozen WARMUP model_id mismatch for {run_id}[{idx}]: "
                        f"expected {model_id!r}, got {row_model_id!r}"
                    )
            row_mapping = str(r.get("schedule_mapping", ""))
            if row_mapping != expected_mapping:
                raise WarmupConvergenceError(
                    f"warmup schedule_mapping mismatch for {run_id}[{idx}]: "
                    f"expected {expected_mapping!r}, got {row_mapping!r}"
                )
            if r.get("lambda_cap") is not None:
                row_lcap = float(
                    _require_finite_number(
                        r.get("lambda_cap"),
                        field_name=f"warmup_schedule[{idx}].lambda_cap",
                    )
                )
                if abs(row_lcap - lambda_cap) > 1e-6:
                    raise WarmupConvergenceError(
                        f"warmup lambda_cap mismatch for {run_id}[{idx}]: "
                        f"expected {lambda_cap}, got {row_lcap}"
                    )
            if r.get("absolute_rate") is not None and expected_rate > 0.0:
                row_abs_rate = float(
                    _require_finite_number(
                        r.get("absolute_rate"),
                        field_name=f"warmup_schedule[{idx}].absolute_rate",
                    )
                )
                if abs(row_abs_rate - expected_rate) > 1e-6:
                    raise WarmupConvergenceError(
                        f"warmup absolute_rate mismatch for {run_id}[{idx}]: "
                        f"expected {expected_rate}, got {row_abs_rate}"
                    )
            off_s = float(
                _require_finite_number(
                    r.get("scheduled_offset_s"),
                    field_name=f"warmup_schedule[{idx}].scheduled_offset_s",
                    allow_zero=True,
                )
            )
            if off_s < prev_off_s - 1e-12:
                raise WarmupConvergenceError(
                    f"non-monotonic frozen WARMUP scheduled_offset_s for {run_id}[{idx}]: "
                    f"{off_s:.9f}s < {prev_off_s:.9f}s"
                )
            prev_off_s = off_s
            u_draw = r.get("integrated_intensity_draw")
            if u_draw is not None and expected_rate > 0.0:
                exp_off = float(u_draw) / expected_rate
                if abs(off_s - exp_off) > 1e-6:
                    raise WarmupConvergenceError(
                        f"warmup scheduled_offset_s mismatch for {run_id}[{idx}]: "
                        f"got {off_s:.9f}s, expected {exp_off:.9f}s from {expected_mapping}"
                    )
            raw_req_id = r.get("request_id")
            if type(raw_req_id) is not str or not raw_req_id.strip():
                raise WarmupConvergenceError(
                    f"missing frozen WARMUP request_id for {run_id}[{idx}]"
                )
            req_id = raw_req_id.strip()
            p_spec = self._resolve_workload_prompt(
                warmup_plan,
                idx,
                phase="WARMUP",
                run_id_override=run_id,
            )
            expected_prompt_req_id = str(p_spec.get("request_id", ""))
            canonical_warmup_id = f"{run_id}-warmup-{idx:05d}"
            if expected_prompt_req_id and req_id != expected_prompt_req_id:
                if (
                    req_id == canonical_warmup_id
                    and expected_prompt_req_id.startswith(f"{run_id}-warmup-")
                ):
                    pass
                else:
                    raise WarmupConvergenceError(
                        f"frozen WARMUP request_id mismatch for {run_id}[{idx}]: "
                        f"schedule has {req_id!r}, prepared warmup inventory has {expected_prompt_req_id!r}"
                    )
            entries.append(
                {
                    "attempt_index": idx,
                    "request_id": req_id,
                    "planned_offset_s": off_s,
                    "schedule_mapping": row_mapping,
                    "integrated_intensity_draw": float(u_draw) if u_draw is not None else None,
                }
            )
        return (
            {
                "schedule_source": "FROZEN_WARMUP_SCHEDULE",
                "synthetic_timer_fixture": False,
                "schedule_manifest_sha256": verified_manifest_sha,
                "run_schedule_sha256": verified_run_sha,
                "schedule_mapping": expected_mapping,
            },
            entries,
        )

    def run_warmup(self, run_id: str, warmup_plan: Mapping[str, Any]) -> dict[str, object]:
        self.watchdog.require_stop_confirmed("warmup")
        self._ensure_lock_held()
        self._verify_live_fingerprint()
        if self._warmup_runner is not None:
            try:
                raw_res, timeout_s, start_t = self.watchdog.run_with_timeout(
                    "warmup",
                    _wrap_stage_callback(self._warmup_runner, run_id, warmup_plan, coerce_dict=True),
                    check_phase="warmup",
                    cancel_fn=self._warmup_canceller or getattr(self._warmup_runner, "cancel", None),
                    confirm_stopped_fn=self._engine_quiescence_probe,
                    stop_owned_fn=self._get_stop_owned_callback(),
                    cancel_grace_s=self._cancel_grace_s,
                )
                result = dict(raw_res)
            except BudgetExceededError:
                self._halted_by_watchdog = True
                self._mark_lock_unconfirmed_stop()
                raise
        elif self._stream_backend is not None:
            import asyncio
            from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait

            from paper1.records import GenerationMode, RequestStatus
            from paper1.workload import RequestSpec

            min_warmup_req = max(100, int(warmup_plan.get("warmup_min", 200) or 200))
            max_warmup_req = max(
                min_warmup_req,
                min(
                    400,
                    int(
                        warmup_plan.get(
                            "warmup_max", warmup_plan.get("max_warmup_requests", 400)
                        )
                        or 400
                    ),
                ),
            )
            max_warmup_attempts = int(warmup_plan.get("warmup_attempt_ceiling", 440) or 440)
            model_id = str(warmup_plan.get("model_id", "main7b"))
            warmup_mode = str(warmup_plan.get("warmup_mode", "sequential"))
            warmup_load = str(warmup_plan.get("warmup_load", "configured"))
            is_e4 = (
                bool(warmup_plan.get("reset_e4_phase_zero", False))
                or warmup_plan.get("stage") == "E4"
                or warmup_load == "0.6*lambda_cap"
            )
            warmup_concurrency = int(
                warmup_plan.get(
                    "client_concurrency",
                    warmup_plan.get("concurrency", warmup_plan.get("warmup_concurrency", 1)),
                )
                or 1
            )
            lambda_cap = float(
                warmup_plan.get(
                    "lambda_cap",
                    self._lambda_cap_by_model.get(model_id, 10.0),
                )
                or 10.0
            )
            raw_rate = warmup_plan.get("warmup_rate_rps")
            if raw_rate is None:
                raw_rate = warmup_plan.get("arrival_rate_rps")
            if raw_rate is None:
                raw_rate = warmup_plan.get("rate_rps")
            explicit_rate = (
                float(raw_rate)
                if raw_rate is not None
                and type(raw_rate) in (int, float)
                and math.isfinite(float(raw_rate))
                and float(raw_rate) > 0.0
                else None
            )
            is_open_loop = (
                is_e4
                or warmup_mode
                in {
                    "steady_poisson",
                    "open_loop",
                    "open_loop_precomputed",
                    "open_loop_poisson",
                    "open_loop_periodic",
                }
                or explicit_rate is not None
            )
            is_closed_loop = not is_open_loop and warmup_mode == "closed_loop" and warmup_concurrency > 1
            if explicit_rate is not None:
                if is_e4 and warmup_plan.get("lambda_cap") is not None:
                    poisson_rate = 0.6 * float(warmup_plan["lambda_cap"])
                else:
                    poisson_rate = explicit_rate
            elif is_open_loop:
                rho_nom_raw = warmup_plan.get("rho_nominal")
                if not is_e4 and rho_nom_raw is not None:
                    try:
                        rho_nom_v = float(rho_nom_raw)
                    except (TypeError, ValueError):
                        rho_nom_v = 0.6
                    poisson_rate = (rho_nom_v if rho_nom_v > 0.0 else 0.6) * lambda_cap
                else:
                    poisson_rate = 0.6 * lambda_cap
            else:
                poisson_rate = 0.0

            sched_meta, planned_entries = self._resolve_warmup_schedule(
                run_id,
                warmup_plan,
                model_id=model_id,
                is_open_loop=is_open_loop,
                is_e4=is_e4,
                poisson_rate=poisson_rate,
                lambda_cap=lambda_cap,
                max_warmup_attempts=max_warmup_attempts,
            )
            schedule_source = str(sched_meta["schedule_source"])
            synthetic_timer_fixture = bool(sched_meta["synthetic_timer_fixture"])

            campaign_elapsed_before_s = round(float(self.watchdog.sync_clock()), 9)
            start_t = campaign_elapsed_before_s
            phase_origin_mono_s = float(self._clock())
            plan_timeout = float(
                warmup_plan.get("warmup_timeout_s", NOMINAL_WARMUP_TIMEOUT_S)
                or NOMINAL_WARMUP_TIMEOUT_S
            )
            # Run-limits record L2 (T-b): the plan's timeout is the frozen per-run value, not clamped at
            # the nominal; the remaining campaign budget still bounds it (effective_timeout below).
            phase_cap = plan_timeout
            rem_budget_at_start = float(self.watchdog.remaining_seconds())
            bounded_by_campaign_budget = rem_budget_at_start < phase_cap - 1e-9
            timeout_s = min(
                float(self.watchdog.effective_timeout("warmup", plan_timeout)),
                phase_cap,
            )
            phase_deadline_mono_s = phase_origin_mono_s + timeout_s

            obs_lock = threading.Lock()
            obs_by_idx: dict[int, dict[str, Any]] = {}

            def _finalize_obs(idx: int, **updates: Any) -> None:
                with obs_lock:
                    if idx in obs_by_idx and obs_by_idx[idx].get("status") == "IN_FLIGHT":
                        obs_by_idx[idx].update(updates)

            abort_event = threading.Event()
            dispatched_count = 0
            completed_count = 0
            cancelled_count = 0
            timed_out_count = 0
            failed_count = 0
            unresolved_in_flight_count = 0
            unsent_count = 0
            unsent_reason: str | None = None
            max_windows = max(4, max_warmup_req // 50)
            windows: list[dict[str, object]] = []
            converged = False

            def _evaluate_window_if_ready() -> bool:
                """Warm-up note W-e (signed 2026-11-23): the warm-up ends at its fixed, pre-registered
                length warmup_min. Windows are kept for the diagnostics and the engine-warmth gate,
                which verify_warmup_result applies; "converged" means "fixed length reached"."""
                nonlocal converged, windows
                with obs_lock:
                    ordered_obs = [dict(obs_by_idx[k]) for k in sorted(obs_by_idx)]
                windows = _build_warmup_windows_from_observations(
                    ordered_obs,
                    window_size=50,
                    max_windows=max_windows,
                )
                if not converged and completed_count >= min_warmup_req:
                    converged = True
                return converged

            def _build_result_dict() -> dict[str, object]:
                nonlocal windows
                with obs_lock:
                    ordered_obs = [dict(obs_by_idx[k]) for k in sorted(obs_by_idx)]
                windows = _build_warmup_windows_from_observations(
                    ordered_obs,
                    window_size=50,
                    max_windows=max_windows,
                )
                self.watchdog.sync_clock()
                now_mono = float(self._clock())
                effective_load_mode = (
                    "0.6*lambda_cap"
                    if is_e4 and warmup_load == "configured"
                    else warmup_load
                )
                lags = [
                    abs(float(o["actual_send_offset_s"]) - float(o["planned_offset_s"]))
                    for o in ordered_obs
                    if o.get("actual_send_offset_s") is not None
                    and o.get("planned_offset_s") is not None
                ]
                raw_phase_elapsed_s = now_mono - phase_origin_mono_s
                res_dict: dict[str, object] = {
                    "run_id": run_id,
                    "planned_count": len(planned_entries),
                    "warmup_completed": completed_count,
                    "warmup_attempted": dispatched_count,
                    "dispatched_count": dispatched_count,
                    "completed_count": completed_count,
                    "cancelled_count": cancelled_count,
                    "timed_out_count": timed_out_count,
                    "failed_count": failed_count,
                    "unresolved_in_flight_count": unresolved_in_flight_count,
                    "unsent_count": unsent_count,
                    "unsent_reason": unsent_reason,
                    "schedule_source": schedule_source,
                    "synthetic_timer_fixture": synthetic_timer_fixture,
                    "schedule_manifest_sha256": sched_meta.get("schedule_manifest_sha256"),
                    "run_schedule_sha256": sched_meta.get("run_schedule_sha256"),
                    "schedule_mapping": sched_meta.get("schedule_mapping"),
                    "phase_origin_mono_s": phase_origin_mono_s,
                    "phase_deadline_mono_s": phase_deadline_mono_s,
                    "campaign_elapsed_before_s": campaign_elapsed_before_s,
                    "campaign_elapsed_after_s": round(
                        float(self.watchdog.cumulative_elapsed_seconds), 9
                    ),
                    "max_abs_dispatch_lag_s": max(lags) if lags else 0.0,
                    "dispatch_observations": ordered_obs,
                    "windows": windows,
                    "converged": converged,
                    "warmup_load_mode": effective_load_mode,
                    "paced_rate_rps": poisson_rate if (is_open_loop and poisson_rate > 0.0) else None,
                    "phase_reset_to_zero": bool(warmup_plan.get("reset_e4_phase_zero", False)),
                    "effective_timeout_s": timeout_s,
                    "phase_elapsed_s": raw_phase_elapsed_s,
                    "elapsed_s": raw_phase_elapsed_s,
                }
                self.last_warmup_result = res_dict
                return res_dict

            def _raise_warmup_timeout_with_evidence(
                exceeded_el: float,
                detail: str,
                evidence: dict[str, object],
            ) -> None:
                self._halted_by_watchdog = True
                self._mark_lock_unconfirmed_stop()
                self.last_warmup_result = evidence
                # Run-limits record L2: a stop caused by the campaign budget is a budget stop, not the
                # run's own WARMUP_TIMEOUT, so the campaign stops instead of going on to the next run.
                budget_caused = (
                    unsent_reason == "CAMPAIGN_BUDGET_EXCEEDED"
                    or float(self.watchdog.remaining_seconds()) <= 1e-9
                )
                try:
                    self.watchdog.check_and_advance(
                        "warmup",
                        phase_elapsed_s=max(timeout_s + 1e-3, exceeded_el),
                        phase_ceiling_s=timeout_s,
                    )
                except BudgetExceededError as exc:
                    w_exc = WarmupTimeoutError(
                        f"warmup timeout for {run_id}: {detail} (exceeds max {timeout_s:.3f}s warmup deadline): {exc}"
                    )
                    w_exc.warmup_evidence = evidence  # type: ignore[attr-defined]
                    if budget_caused:
                        w_exc.reason_code = WARMUP_REASON_BUDGET  # type: ignore[misc]
                    raise w_exc from exc
                w_exc = WarmupTimeoutError(
                    f"warmup timeout for {run_id}: {detail} (exceeds max {timeout_s:.3f}s warmup deadline)"
                )
                w_exc.warmup_evidence = evidence  # type: ignore[attr-defined]
                if budget_caused:
                    w_exc.reason_code = WARMUP_REASON_BUDGET  # type: ignore[misc]
                raise w_exc

            def _execute_attempt(
                entry: Mapping[str, Any],
            ) -> tuple[int, str, float, float, str | None]:
                attempt_idx = int(entry["attempt_index"])
                req_id = str(entry["request_id"])
                planned_offset_s = float(entry["planned_offset_s"])
                p_spec = self._resolve_workload_prompt(
                    warmup_plan,
                    attempt_idx,
                    phase="WARMUP",
                    run_id_override=run_id,
                )
                gen_mode_str = str(p_spec["generation_mode"]).upper()
                ignore_eos = gen_mode_str in {"FIXED", "FIXED_LENGTH"}
                gen_mode = (
                    GenerationMode.FIXED_LENGTH if ignore_eos else GenerationMode.NATURAL_EOS
                )
                send_mono = float(self._clock())
                actual_send_offset_s = send_mono - phase_origin_mono_s
                with obs_lock:
                    obs_by_idx[attempt_idx] = {
                        "attempt_index": attempt_idx,
                        "request_id": req_id,
                        "planned_offset_s": planned_offset_s,
                        "actual_send_offset_s": actual_send_offset_s,
                        "dispatch_lag_s": actual_send_offset_s - planned_offset_s,
                        "completion_offset_s": None,
                        "status": "IN_FLIGHT",
                        "schedule_mapping": str(entry.get("schedule_mapping", schedule_source)),
                    }
                self.watchdog.sync_clock()
                rem_phase = phase_deadline_mono_s - float(self._clock())
                rem_camp = float(self.watchdog.remaining_seconds())
                rem_t = max(0.001, min(rem_phase, rem_camp, NOMINAL_REQUEST_TIMEOUT_S))
                q_depth = 0.0
                if hasattr(self._stream_backend, "generate"):
                    spec = RequestSpec(
                        request_id=req_id,
                        prompt=str(p_spec["prompt_text"]),
                        expected_input_tokens=int(p_spec["input_tokens"]),
                        output_tokens_max=int(p_spec["output_tokens_max"]),
                        generation_mode=gen_mode,
                        temperature=0.0,
                        deadline_ms=rem_t * 1000.0,
                    )
                    try:
                        b_res = asyncio.run(
                            asyncio.wait_for(
                                self._stream_backend.generate(spec),
                                timeout=max(0.001, rem_t),
                            )
                        )
                    except TimeoutError:
                        comp_m = float(self._clock())
                        _finalize_obs(
                            attempt_idx,
                            completion_offset_s=max(
                                actual_send_offset_s, comp_m - phase_origin_mono_s
                            ),
                            status="TIMED_OUT",
                        )
                        return attempt_idx, "TIMED_OUT", 0.0, 0.0, "TimeoutError"
                    send_ns = int(b_res.client_send_ns)
                    recv_ns = int(b_res.client_received_ns or send_ns)
                    comp_m = float(self._clock())
                    comp_off = max(
                        actual_send_offset_s,
                        comp_m - phase_origin_mono_s,
                        actual_send_offset_s + max(0.0, (recv_ns - send_ns) / 1_000_000_000.0),
                    )
                    if b_res.request_status is RequestStatus.CANCELLED:
                        _finalize_obs(
                            attempt_idx,
                            completion_offset_s=comp_off,
                            status="CANCELLED",
                        )
                        return attempt_idx, "CANCELLED", 0.0, 0.0, str(b_res.error_type or "CANCELLED")
                    if b_res.request_status is RequestStatus.TIMED_OUT:
                        _finalize_obs(
                            attempt_idx,
                            completion_offset_s=comp_off,
                            status="TIMED_OUT",
                        )
                        return attempt_idx, "TIMED_OUT", 0.0, 0.0, str(b_res.error_type or "TIMED_OUT")
                    if (
                        b_res.request_status is not RequestStatus.COMPLETED
                        or b_res.input_tokens is None
                        or b_res.output_tokens_actual is None
                    ):
                        err_t = str(
                            b_res.error_type
                            or (
                                "MISSING_USAGE_METADATA"
                                if b_res.request_status is RequestStatus.COMPLETED
                                else b_res.request_status.value
                            )
                        )
                        _finalize_obs(
                            attempt_idx,
                            completion_offset_s=comp_off,
                            status="FAILED",
                            error_type=err_t,
                        )
                        return attempt_idx, "FAILED", 0.0, 0.0, err_t
                    dur_ms = max(0.001, (recv_ns - send_ns) / 1_000_000.0)
                    if isinstance(b_res.raw_metrics, Mapping):
                        # vLLM 0.25.0 sends no "waiting" key in metrics (T12); q_depth keeps its default.
                        api_q, api_ttft, api_dec, _ = _extract_api_durations(
                            {"raw_metrics": b_res.raw_metrics},
                            client_send_ns=send_ns,
                            client_received_ns=recv_ns,
                        )
                        if api_ttft is not None and api_dec is not None and (api_ttft + api_dec) > 0.0:
                            dur_ms = float(api_ttft + api_dec + (api_q or 0.0))
                    first_ns = getattr(b_res, "client_first_token_ns", None)
                    n_out_a = b_res.output_tokens_actual
                    # Engine-side decode time (vLLM generation_time, metric-names note M3) per token
                    # first; the client's first-token-to-last span only when the engine gives none.
                    eng_dec_ms = None
                    if isinstance(b_res.raw_metrics, Mapping):
                        _q, _t, eng_dec_ms, _x = _extract_api_durations(
                            {"raw_metrics": b_res.raw_metrics}, client_send_ns=send_ns, client_received_ns=recv_ns,
                        )
                    tpt_ms = (
                        float(eng_dec_ms) / (n_out_a - 1)
                        if eng_dec_ms is not None and type(n_out_a) is int and n_out_a >= 2 and float(eng_dec_ms) > 0.0
                        else _per_token_ms(None if first_ns is None else int(first_ns) / 1e9, recv_ns / 1e9, n_out_a)
                    )
                    _finalize_obs(
                        attempt_idx,
                        completion_offset_s=comp_off,
                        status="COMPLETED",
                        latency_ms=dur_ms,
                        queue_depth=q_depth,
                        output_tokens=n_out_a,
                        output_tokens_max=int(p_spec["output_tokens_max"]),
                        per_token_ms=tpt_ms,
                    )
                    return attempt_idx, "COMPLETED", dur_ms, q_depth, None

                req_res = self._stream_backend.send_streaming_request(
                    prompt=str(p_spec["prompt_text"]),
                    model=model_id,
                    max_tokens=int(p_spec["output_tokens_max"]),
                    temperature=0.0,
                    ignore_eos=ignore_eos,
                    request_id=req_id,
                    timeout_s=min(rem_t, NOMINAL_REQUEST_TIMEOUT_S),
                )
                comp_m = float(self._clock())
                comp_off = max(actual_send_offset_s, comp_m - phase_origin_mono_s)
                req_status_val = str(getattr(req_res, "status", "COMPLETED") or "COMPLETED").upper()
                if bool(getattr(req_res, "timed_out", False)) or req_status_val == "TIMED_OUT":
                    _finalize_obs(
                        attempt_idx,
                        completion_offset_s=comp_off,
                        status="TIMED_OUT",
                    )
                    return attempt_idx, "TIMED_OUT", 0.0, 0.0, "TIMED_OUT"
                if req_status_val == "CANCELLED":
                    _finalize_obs(
                        attempt_idx,
                        completion_offset_s=comp_off,
                        status="CANCELLED",
                    )
                    return attempt_idx, "CANCELLED", 0.0, 0.0, "CANCELLED"
                if req_status_val not in {"COMPLETED", "OK"}:
                    _finalize_obs(
                        attempt_idx,
                        completion_offset_s=comp_off,
                        status="FAILED",
                    )
                    return attempt_idx, "FAILED", 0.0, 0.0, req_status_val
                dur_ms = max(
                    0.001,
                    (float(req_res.completion_s) - float(req_res.send_start_s)) * 1000.0,
                )
                n_out = getattr(req_res, "output_tokens_actual", None)
                if type(n_out) is not int:
                    n_out = getattr(req_res, "output_tokens", None)
                _finalize_obs(
                    attempt_idx,
                    completion_offset_s=comp_off,
                    status="COMPLETED",
                    latency_ms=dur_ms,
                    queue_depth=q_depth,
                    output_tokens=n_out if type(n_out) is int else None,
                    output_tokens_max=int(p_spec["output_tokens_max"]),
                    per_token_ms=_per_token_ms(getattr(req_res, "first_token_s", None),
                                               getattr(req_res, "completion_s", None),
                                               n_out if type(n_out) is int else None),
                )
                return attempt_idx, "COMPLETED", dur_ms, q_depth, None

            def _record_outcome(
                _a_idx: int,
                status_str: str,
                _dur_ms: float,
                _q_d: float,
                _err_msg: str | None,
            ) -> None:
                nonlocal completed_count, cancelled_count, timed_out_count, failed_count
                if status_str == "COMPLETED":
                    completed_count += 1
                    _evaluate_window_if_ready()
                elif status_str == "CANCELLED":
                    cancelled_count += 1
                elif status_str == "TIMED_OUT":
                    timed_out_count += 1
                else:
                    failed_count += 1
                    abort_event.set()

            if is_open_loop and hasattr(self._clock, "advance"):
                for entry in planned_entries:
                    if (
                        converged and completed_count >= min_warmup_req
                    ) or completed_count >= max_warmup_req:
                        break
                    planned_offset_s = float(entry["planned_offset_s"])
                    rem_camp = float(self.watchdog.remaining_seconds())
                    cur_phase_el = max(0.0, float(self._clock()) - phase_origin_mono_s)
                    needed_advance = max(0.0, planned_offset_s - cur_phase_el)
                    if planned_offset_s > timeout_s + 1e-9 or needed_advance > rem_camp + 1e-9:
                        unsent_count = max(0, len(planned_entries) - dispatched_count)
                        unsent_reason = (
                            "CAMPAIGN_BUDGET_EXCEEDED"
                            if (bounded_by_campaign_budget or needed_advance > rem_camp + 1e-9)
                            else "PHASE_DEADLINE_EXCEEDED"
                        )
                        res_err = _build_result_dict()
                        _raise_warmup_timeout_with_evidence(
                            max(timeout_s + 1e-3, planned_offset_s),
                            f"warmup scheduled offset {planned_offset_s:.3f}s exceeds warmup budget {timeout_s:.3f}s ({unsent_reason})",
                            res_err,
                        )
                    target_mono = phase_origin_mono_s + planned_offset_s
                    rem_pace = target_mono - float(self._clock())
                    if rem_pace > 0.0:
                        self._clock.advance(rem_pace)  # type: ignore[attr-defined]
                    self.watchdog.sync_clock()
                    dispatched_count += 1
                    a_idx, status_str, dur_ms, q_d, err_msg = _execute_attempt(entry)
                    _record_outcome(a_idx, status_str, dur_ms, q_d, err_msg)
                    if status_str != "COMPLETED":
                        unsent_count = max(0, len(planned_entries) - dispatched_count)
                        unsent_reason = f"ABORTED_ON_{status_str}"
                        res_err = _build_result_dict()
                        if status_str == "TIMED_OUT":
                            _raise_warmup_timeout_with_evidence(
                                max(timeout_s + 1e-3, float(self._clock()) - phase_origin_mono_s),
                                f"warmup request {entry['request_id']} timed out",
                                res_err,
                            )
                        c_exc = WarmupConvergenceError(
                            f"warmup request {entry['request_id']} failed with status={status_str} ({err_msg})"
                        )
                        c_exc.reason_code = WARMUP_REASON_REQUEST_FAILED  # type: ignore[attr-defined]
                        c_exc.warmup_evidence = res_err  # type: ignore[attr-defined]
                        raise c_exc
                if unsent_reason is None and (
                    dispatched_count < len(planned_entries)
                    or (not converged and completed_count >= max_warmup_req)
                ):
                    unsent_count = max(0, len(planned_entries) - dispatched_count)
                    unsent_reason = (
                        "CONVERGED"
                        if converged
                        else "NON_CONVERGED_AT_MAX_COMPLETIONS"
                    )
                result = _build_result_dict()
            else:
                max_warmup_workers = (
                    max(1, warmup_concurrency)
                    if is_closed_loop
                    else (
                        max(4, min(len(planned_entries), self.max_outstanding_requests + 4))
                        if is_open_loop
                        else 1
                    )
                )
                warmup_pool = ThreadPoolExecutor(max_workers=max(1, max_warmup_workers))
                active_futs: dict[Future[tuple[int, str, float, float, str | None]], int] = {}
                pool_fast_shutdown = False

                def _harvest_future(
                    fut: Future[tuple[int, str, float, float, str | None]],
                ) -> None:
                    a_idx = active_futs.pop(fut, -1)
                    try:
                        r_idx, st_s, d_ms, q_d, e_msg = fut.result()
                    except Exception as exc:
                        _finalize_obs(
                            a_idx,
                            status="FAILED",
                            completion_offset_s=max(
                                0.0, float(self._clock()) - phase_origin_mono_s
                            ),
                        )
                        _record_outcome(a_idx, "FAILED", 0.0, 0.0, str(exc))
                        if isinstance(exc, WarmupConvergenceError):
                            raise
                        return
                    _record_outcome(r_idx, st_s, d_ms, q_d, e_msg)

                try:
                    if is_open_loop:
                        target_dispatch = min(
                            len(planned_entries), max_warmup_req, min_warmup_req
                        )
                        while not abort_event.is_set():
                            while dispatched_count < target_dispatch and not abort_event.is_set():
                                for df in [f for f in list(active_futs) if f.done()]:
                                    _harvest_future(df)
                                if abort_event.is_set():
                                    break
                                entry = planned_entries[dispatched_count]
                                planned_offset_s = float(entry["planned_offset_s"])
                                if (
                                    planned_offset_s > timeout_s + 1e-9
                                    or planned_offset_s > rem_budget_at_start + 1e-9
                                ):
                                    unsent_count = max(0, len(planned_entries) - dispatched_count)
                                    unsent_reason = (
                                        "CAMPAIGN_BUDGET_EXCEEDED"
                                        if bounded_by_campaign_budget
                                        else "PHASE_DEADLINE_EXCEEDED"
                                    )
                                    break
                                target_mono = phase_origin_mono_s + planned_offset_s
                                while not abort_event.is_set():
                                    self.watchdog.sync_clock()
                                    now_m = float(self._clock())
                                    rem_allowed = min(
                                        phase_deadline_mono_s - now_m,
                                        float(self.watchdog.remaining_seconds()),
                                    )
                                    rem_pace = target_mono - now_m
                                    if rem_allowed <= 0.0 or rem_pace <= 0.0:
                                        break
                                    for df in [f for f in list(active_futs) if f.done()]:
                                        _harvest_future(df)
                                    if abort_event.is_set():
                                        break
                                    abort_event.wait(timeout=min(rem_pace, rem_allowed, 0.01))
                                if abort_event.is_set():
                                    break
                                for df in [f for f in list(active_futs) if f.done()]:
                                    _harvest_future(df)
                                if len(active_futs) >= self.max_outstanding_requests:
                                    unsent_count = max(0, len(planned_entries) - dispatched_count)
                                    unsent_reason = "GENERATOR_CAP_REACHED"
                                    break
                                self.watchdog.sync_clock()
                                now_el = max(0.0, float(self._clock()) - phase_origin_mono_s)
                                if (
                                    now_el > timeout_s + 1e-9
                                    or float(self.watchdog.remaining_seconds()) <= 1e-9
                                ):
                                    unsent_count = max(0, len(planned_entries) - dispatched_count)
                                    unsent_reason = (
                                        "CAMPAIGN_BUDGET_EXCEEDED"
                                        if bounded_by_campaign_budget
                                        else "PHASE_DEADLINE_EXCEEDED"
                                    )
                                    break
                                fut = warmup_pool.submit(_execute_attempt, entry)
                                active_futs[fut] = int(entry["attempt_index"])
                                dispatched_count += 1

                            while active_futs and not abort_event.is_set():
                                self.watchdog.sync_clock()
                                rem_wait = phase_deadline_mono_s - float(self._clock())
                                if rem_wait <= 0.0:
                                    break
                                done_set, _ = wait(
                                    list(active_futs.keys()),
                                    timeout=min(rem_wait, 0.05),
                                    return_when=FIRST_COMPLETED,
                                )
                                for df in done_set:
                                    _harvest_future(df)

                            self.watchdog.sync_clock()
                            if (
                                not converged
                                and not abort_event.is_set()
                                and unsent_reason is None
                                and completed_count < max_warmup_req
                                and len(windows) < max_windows
                                and dispatched_count < len(planned_entries)
                                and float(self._clock()) < phase_deadline_mono_s
                            ):
                                target_dispatch = min(
                                    len(planned_entries), max_warmup_req, target_dispatch + 50
                                )
                                continue
                            break
                    else:
                        concurrency_limit = max(1, warmup_concurrency) if is_closed_loop else 1
                        target_completions = min(max_warmup_req, min_warmup_req)
                        while not abort_event.is_set():
                            if converged and completed_count >= min_warmup_req and not active_futs:
                                break
                            while (
                                not converged
                                and not abort_event.is_set()
                                and len(active_futs) < concurrency_limit
                                and (completed_count + len(active_futs)) < target_completions
                                and dispatched_count < len(planned_entries)
                            ):
                                self.watchdog.sync_clock()
                                now_el = max(0.0, float(self._clock()) - phase_origin_mono_s)
                                if (
                                    now_el > timeout_s + 1e-9
                                    or float(self.watchdog.remaining_seconds()) <= 1e-9
                                ):
                                    unsent_count = max(0, len(planned_entries) - dispatched_count)
                                    unsent_reason = (
                                        "CAMPAIGN_BUDGET_EXCEEDED"
                                        if bounded_by_campaign_budget
                                        else "PHASE_DEADLINE_EXCEEDED"
                                    )
                                    break
                                entry = planned_entries[dispatched_count]
                                fut = warmup_pool.submit(_execute_attempt, entry)
                                active_futs[fut] = int(entry["attempt_index"])
                                dispatched_count += 1
                            if unsent_reason is not None or not active_futs:
                                if (
                                    not converged
                                    and unsent_reason is None
                                    and completed_count >= target_completions
                                    and completed_count < max_warmup_req
                                    and len(windows) < max_windows
                                    and dispatched_count < len(planned_entries)
                                ):
                                    target_completions = min(
                                        len(planned_entries),
                                        max_warmup_req,
                                        target_completions + 50,
                                    )
                                    continue
                                break
                            if hasattr(self._clock, "advance"):
                                done_set, _ = wait(
                                    list(active_futs.keys()),
                                    return_when=FIRST_COMPLETED,
                                )
                            else:
                                self.watchdog.sync_clock()
                                rem_wait = phase_deadline_mono_s - float(self._clock())
                                if rem_wait <= 0.0:
                                    unsent_count = max(0, len(planned_entries) - dispatched_count)
                                    unsent_reason = (
                                        "CAMPAIGN_BUDGET_EXCEEDED"
                                        if bounded_by_campaign_budget
                                        else "PHASE_DEADLINE_EXCEEDED"
                                    )
                                    break
                                done_set, _ = wait(
                                    list(active_futs.keys()),
                                    timeout=max(0.001, rem_wait),
                                    return_when=FIRST_COMPLETED,
                                )
                                self.watchdog.sync_clock()
                                if not done_set and float(self._clock()) >= phase_deadline_mono_s:
                                    unsent_count = max(0, len(planned_entries) - dispatched_count)
                                    unsent_reason = (
                                        "CAMPAIGN_BUDGET_EXCEEDED"
                                        if bounded_by_campaign_budget
                                        else "PHASE_DEADLINE_EXCEEDED"
                                    )
                                    break
                            for df in done_set:
                                _harvest_future(df)
                            if (
                                not converged
                                and completed_count >= target_completions
                                and completed_count < max_warmup_req
                                and len(windows) < max_windows
                                and dispatched_count < len(planned_entries)
                            ):
                                target_completions = min(
                                    len(planned_entries),
                                    max_warmup_req,
                                    target_completions + 50,
                                )

                    if active_futs:
                        eff_grace = float(
                            self._cancel_grace_s if self._cancel_grace_s is not None else 0.05
                        )
                        grace_deadline = float(self._clock()) + eff_grace
                        while active_futs:
                            rem_g = grace_deadline - float(self._clock())
                            if rem_g <= 0.0:
                                break
                            done_g, _ = wait(
                                list(active_futs.keys()),
                                timeout=max(0.001, rem_g),
                                return_when=FIRST_COMPLETED,
                            )
                            for df in done_g:
                                _harvest_future(df)
                        if active_futs:
                            pool_fast_shutdown = True
                            for fut, a_idx in list(active_futs.items()):
                                fut.cancel()
                                with obs_lock:
                                    if a_idx in obs_by_idx:
                                        obs_by_idx[a_idx]["status"] = "UNRESOLVED_IN_FLIGHT"
                                unresolved_in_flight_count += 1
                            active_futs.clear()
                            self.watchdog.mark_unconfirmed_stop(
                                f"warmup for {run_id} has {unresolved_in_flight_count} unresolved in-flight request(s) after cancel grace",
                                worker_stopped=False,
                                engine_quiescent=False,
                            )
                            self._halted_by_watchdog = True
                            self._mark_lock_unconfirmed_stop()
                            self.watchdog.persist()

                    if unsent_reason is None and (
                        dispatched_count < len(planned_entries)
                        or (not converged and completed_count >= max_warmup_req)
                    ):
                        unsent_count = max(0, len(planned_entries) - dispatched_count)
                        unsent_reason = (
                            "CONVERGED"
                            if converged
                            else "NON_CONVERGED_AT_MAX_COMPLETIONS"
                        )
                    result = _build_result_dict()
                    if (
                        unsent_reason in {"PHASE_DEADLINE_EXCEEDED", "CAMPAIGN_BUDGET_EXCEEDED"}
                        or timed_out_count > 0
                        or unresolved_in_flight_count > 0
                    ):
                        pool_fast_shutdown = True
                        if timeout_s <= 0.5 and not hasattr(self._clock, "advance"):
                            rem_sleep = phase_deadline_mono_s - float(self._clock())
                            if 0.0 < rem_sleep <= 0.5:
                                time.sleep(rem_sleep)
                        result = _build_result_dict()
                        _raise_warmup_timeout_with_evidence(
                            max(timeout_s + 1e-3, float(self._clock()) - phase_origin_mono_s),
                            f"warmup rate pacing / deadline exceeded ({unsent_reason or 'TIMED_OUT'})",
                            result,
                        )
                    if unsent_reason == "GENERATOR_CAP_REACHED":
                        c_exc = WarmupConvergenceError(
                            f"warmup for {run_id} reached max_outstanding_requests={self.max_outstanding_requests}"
                        )
                        c_exc.reason_code = WARMUP_REASON_ATTEMPT_CEILING  # type: ignore[attr-defined]
                        c_exc.warmup_evidence = result  # type: ignore[attr-defined]
                        raise c_exc
                    if failed_count > 0 or cancelled_count > 0:
                        if unsent_count == 0 and dispatched_count < len(planned_entries):
                            unsent_count = len(planned_entries) - dispatched_count
                            unsent_reason = "ABORTED_ON_FAILURE"
                            result = _build_result_dict()
                        c_exc = WarmupConvergenceError(
                            f"warmup for {run_id} failed (failed={failed_count}, cancelled={cancelled_count})"
                        )
                        c_exc.reason_code = WARMUP_REASON_REQUEST_FAILED  # type: ignore[attr-defined]
                        c_exc.warmup_evidence = result  # type: ignore[attr-defined]
                        raise c_exc
                except BudgetExceededError as exc:
                    pool_fast_shutdown = True
                    self._halted_by_watchdog = True
                    self._mark_lock_unconfirmed_stop()
                    res_err = _build_result_dict()
                    if isinstance(exc, WarmupConvergenceError):
                        exc.warmup_evidence = res_err  # type: ignore[attr-defined]
                        raise
                    w_exc = WarmupTimeoutError(str(exc))
                    w_exc.warmup_evidence = res_err  # type: ignore[attr-defined]
                    # Run-limits record L2: the watchdog's budget error is a budget stop.
                    w_exc.reason_code = WARMUP_REASON_BUDGET  # type: ignore[misc]
                    raise w_exc from exc
                finally:
                    warmup_pool.shutdown(
                        wait=not pool_fast_shutdown,
                        cancel_futures=pool_fast_shutdown,
                    )
        else:
            raise WarmupConvergenceError(
                f"NvidiaRuntime has no warmup_runner or stream_backend configured for run_id={run_id!r}; "
                "refusing to fabricate default converged warmup windows"
            )
        end_t = self.watchdog.sync_clock()
        try:
            self.watchdog.check_and_advance(
                "warmup",
                phase_elapsed_s=max(0.0, end_t - start_t),
                phase_ceiling_s=timeout_s,
            )
        except BudgetExceededError as exc:
            self._halted_by_watchdog = True
            self._mark_lock_unconfirmed_stop()
            self.last_warmup_result = result
            if isinstance(exc, WarmupConvergenceError):
                exc.warmup_evidence = result  # type: ignore[attr-defined]
                raise
            w_exc = WarmupTimeoutError(str(exc))
            w_exc.warmup_evidence = result  # type: ignore[attr-defined]
            # Run-limits record L2: the campaign ceiling is a budget stop; the phase ceiling stays
            # the run's own WARMUP_TIMEOUT.
            if float(self.watchdog.remaining_seconds()) <= 1e-9:
                w_exc.reason_code = WARMUP_REASON_BUDGET  # type: ignore[misc]
            raise w_exc from exc
        try:
            result = verify_warmup_result(result, warmup_plan, max_elapsed_s=timeout_s)
        except (WarmupConvergenceError, WarmupTimeoutError) as exc:
            self.last_warmup_result = result
            exc.warmup_evidence = result  # type: ignore[attr-defined]
            raise
        self.last_warmup_result = result
        if not self._halted_by_watchdog:
            self.warmups.append(dict(warmup_plan))
        return result

    def drain_queue(self, run_id: str) -> dict[str, object]:
        self.watchdog.require_stop_confirmed("drain")
        self._ensure_lock_held()
        self._verify_live_fingerprint()
        if self._drain_probe is None:
            raise DrainFailureError(
                f"NvidiaRuntime has no drain_probe configured for run_id={run_id!r}; "
                "refusing to fabricate active_after_drain=0 and waiting_after_drain=0"
            )
        try:
            raw_res, timeout_s, start_t = self.watchdog.run_with_timeout(
                "drain",
                _wrap_stage_callback(self._drain_probe, run_id, coerce_dict=True),
                check_phase="drain",
                cancel_fn=self._drain_canceller or getattr(self._drain_probe, "cancel", None),
                confirm_stopped_fn=self._engine_quiescence_probe,
                stop_owned_fn=self._get_stop_owned_callback(),
                cancel_grace_s=self._cancel_grace_s,
            )
            result = dict(raw_res)
        except BudgetExceededError:
            self._halted_by_watchdog = True
            self._mark_lock_unconfirmed_stop()
            raise
        end_t = self.watchdog.sync_clock()
        try:
            self.watchdog.check_and_advance(
                "drain",
                phase_elapsed_s=max(0.0, end_t - start_t),
                phase_ceiling_s=timeout_s,
            )
        except BudgetExceededError:
            self._halted_by_watchdog = True
            self._mark_lock_unconfirmed_stop()
            raise
        result = verify_drain_evidence(result)
        if not self._halted_by_watchdog:
            self.drains.append(run_id)
        return result

    def _write_run_artifact(
        self,
        run_plan: RunPlan,
        filename: str,
        payload: Mapping[str, Any],
    ) -> Path:
        split_val = getattr(run_plan.split, "value", str(run_plan.split))
        target_root = "sealed-final" if split_val == "FINAL" else "raw"
        override = getattr(self, "_run_artifact_dirs", {}).get(str(run_plan.run_id))
        out_path = (
            override / filename
            if override is not None
            else self.campaign_dir / target_root / run_plan.run_id / filename
        )
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(dict(payload), indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return out_path

    def _build_stream_dispatcher(self) -> Callable[[RunPlan, int, float], Mapping[str, Any]]:
        assert self._stream_backend is not None
        backend = self._stream_backend

        def _dispatch(run_plan: RunPlan, req_idx: int, timeout_s: float) -> Mapping[str, Any]:
            import asyncio

            from paper1.records import GenerationMode, RequestStatus
            from paper1.workload import RequestSpec

            prompt_spec = self._resolve_workload_prompt(
                run_plan,
                req_idx,
                phase="MEASUREMENT",
            )
            req_id = str(prompt_spec["request_id"])
            prompt_id = str(prompt_spec["prompt_id"])
            prompt_text = str(prompt_spec["prompt_text"])
            expected_input_tokens = int(prompt_spec["input_tokens"])
            max_tokens = int(prompt_spec["output_tokens_max"])
            gen_mode_str = str(prompt_spec["generation_mode"]).upper()
            ignore_eos = gen_mode_str in {"FIXED", "FIXED_LENGTH"}
            gen_mode = (
                GenerationMode.FIXED_LENGTH if ignore_eos else GenerationMode.NATURAL_EOS
            )

            client_clock: str | None = None
            if self._client_clock_domain_probe is not None:
                probed = str(self._client_clock_domain_probe()).strip()
                if probed:
                    client_clock = probed

            tok = get_current_cancellation_token()
            if tok is not None:
                tok.mark_request_sent(engine_quiescent_fn=self._engine_quiescence_probe)

            if hasattr(backend, "generate"):
                spec = RequestSpec(
                    request_id=req_id,
                    prompt=prompt_text,
                    expected_input_tokens=expected_input_tokens,
                    output_tokens_max=max_tokens,
                    generation_mode=gen_mode,
                    temperature=0.0,
                    deadline_ms=float(timeout_s) * 1000.0,
                )
                gate = self._send_gates.pop((str(run_plan.run_id), int(req_idx)), None)
                if gate is None and getattr(backend, "honours_send_gate", False) and (
                    _raw_evidence.is_v4_campaign_id(self.campaign_id)
                ):
                    gate = SendGate()  # no wait: only the stamp position, as for gated sends
                if gate is None:
                    b_res = asyncio.run(backend.generate(spec))
                else:
                    gate_token = SEND_GATE.set(gate)
                    try:
                        b_res = asyncio.run(backend.generate(spec))
                    finally:
                        SEND_GATE.reset(gate_token)
                    if gate.stamp_ns is None and b_res.request_status is RequestStatus.COMPLETED:
                        raise RuntimeError(
                            f"{req_id}: the backend completed a request without passing its send gate"
                        )
                send_ns = int(b_res.client_send_ns)
                first_ns = (
                    int(b_res.client_first_token_ns)
                    if b_res.client_first_token_ns is not None
                    else None
                )
                recv_ns = (
                    int(b_res.client_received_ns)
                    if b_res.client_received_ns is not None
                    else None
                )
                arrival_s = float(send_ns) / 1_000_000_000.0
                first_tok_s = float(first_ns) / 1_000_000_000.0 if first_ns is not None else None
                comp_s = float(recv_ns) / 1_000_000_000.0 if recv_ns is not None else arrival_s
                raw_metrics = (
                    dict(b_res.raw_metrics)
                    if isinstance(b_res.raw_metrics, Mapping)
                    else {}
                )
                observed_resp_id = (
                    backend.get_observed_response_id(spec.request_id)
                    if hasattr(backend, "get_observed_response_id")
                    else None
                )
                # vLLM 0.25.0 metrics carry no response or engine id (T12, note M2): the response id is
                # the chunk id the backend observed; the engine id is filled by the admission join.
                response_id = observed_resp_id
                engine_request_id = None
                api_q, api_ttft, api_dec, e2e_ms = _extract_api_durations(
                    {"raw_metrics": raw_metrics},
                    client_send_ns=send_ns,
                    client_received_ns=recv_ns,
                )

                common_fields: dict[str, Any] = {
                    "request_id": b_res.request_id or req_id,
                    "prompt_id": prompt_id,
                    "input_tokens": int(b_res.input_tokens)
                    if b_res.input_tokens is not None
                    else expected_input_tokens,
                    "output_tokens_max": max_tokens,
                    "max_tokens": max_tokens,
                    "output_tokens_actual": (
                        int(b_res.output_tokens_actual)
                        if b_res.output_tokens_actual is not None
                        else None
                    ),
                    "generation_mode": gen_mode.value,
                    "request_status": b_res.request_status.value,
                    "finish_reason": b_res.finish_reason,
                    "response_id": response_id,
                    "engine_request_id": engine_request_id,
                    "send_start_ns": send_ns,
                    "client_send_ns": send_ns,
                    "first_token_ns": first_ns,
                    "completion_ns": recv_ns,
                    "arrival_s": arrival_s,
                    "first_token_s": first_tok_s,
                    "completion_s": comp_s,
                    "api_queue_ms": api_q,
                    "api_ttft_after_schedule_ms": api_ttft,
                    "api_decode_ms": api_dec,
                    "frontend_e2e_wall_ms": e2e_ms,
                    "raw_metrics": raw_metrics,
                    "usage": (
                        dict(b_res.raw_usage) if isinstance(b_res.raw_usage, Mapping) else None
                    ),
                    # reference to the run-level raw_evidence.client_clock descriptor
                    "client_clock": "run",
                    # private: execute_run pops it into the output-text sidecar (spec §8.4);
                    # never copied into an observation
                    "_output_text": b_res.content,
                }
                if client_clock is not None:
                    common_fields["client_clock_domain_id"] = client_clock

                if b_res.request_status is RequestStatus.TIMED_OUT:
                    return {
                        **common_fields,
                        "completed": False,
                        "transport_completed": False,
                        "timed_out": True,
                        "request_sent": True,
                        "engine_stopped_confirmed": False,
                    }
                if b_res.request_status is not RequestStatus.COMPLETED:
                    return {
                        **common_fields,
                        "completed": False,
                        "transport_completed": False,
                        "timed_out": False,
                        "cancelled": True,
                        "http_error": b_res.request_status is RequestStatus.HTTP_ERROR,
                        "error_reason": b_res.error_type or b_res.request_status.value,
                    }
                if b_res.output_tokens_actual is None or b_res.input_tokens is None:
                    return {
                        **common_fields,
                        "completed": False,
                        "transport_completed": True,
                        "timed_out": False,
                        "cancelled": True,
                        "usage_present": False,
                        "error_reason": "MISSING_USAGE_METADATA",
                    }
                return {
                    **common_fields,
                    "completed": True,
                    "transport_completed": True,
                    "timed_out": False,
                    "output_tokens": int(b_res.output_tokens_actual),
                    "prompt_tokens": int(b_res.input_tokens),
                    "usage_present": True,
                }

            res = backend.send_streaming_request(
                prompt=prompt_text,
                model=str(run_plan.model_id),
                max_tokens=max_tokens,
                temperature=0.0,
                ignore_eos=ignore_eos,
                request_id=req_id,
                timeout_s=timeout_s,
            )
            send_s = float(getattr(res, "send_start_s", 0.0))
            first_s = (
                float(res.first_token_s)
                if getattr(res, "first_token_s", None) is not None
                else None
            )
            comp_s = float(getattr(res, "completion_s", send_s))
            send_ns = int(getattr(res, "send_start_ns", int(send_s * 1_000_000_000)))
            first_ns = (
                int(getattr(res, "first_token_ns", int(first_s * 1_000_000_000)))
                if first_s is not None or getattr(res, "first_token_ns", None) is not None
                else None
            )
            comp_ns = int(getattr(res, "completion_ns", int(comp_s * 1_000_000_000)))
            finish_reason = getattr(res, "finish_reason", None)
            response_id = getattr(res, "response_id", None)
            engine_request_id = getattr(res, "engine_request_id", None)
            raw_metrics = (
                dict(getattr(res, "raw_metrics", None) or {})
                if isinstance(getattr(res, "raw_metrics", None), Mapping)
                else {}
            )
            api_q, api_ttft, api_dec, e2e_ms = _extract_api_durations(
                {
                    "raw_metrics": raw_metrics,
                    "api_queue_ms": getattr(res, "api_queue_ms", None),
                    "api_ttft_after_schedule_ms": getattr(res, "api_ttft_after_schedule_ms", None),
                    "api_decode_ms": getattr(res, "api_decode_ms", None),
                },
                client_send_ns=send_ns,
                client_received_ns=comp_ns,
            )
            base_res: dict[str, Any] = {
                "request_id": getattr(res, "request_id", None) or req_id,
                "prompt_id": prompt_id,
                "input_tokens": int(res.prompt_tokens)
                if getattr(res, "prompt_tokens", None) is not None
                else expected_input_tokens,
                "output_tokens_max": max_tokens,
                "max_tokens": max_tokens,
                "output_tokens_actual": (
                    int(res.output_tokens)
                    if getattr(res, "output_tokens", None) is not None
                    else None
                ),
                "generation_mode": gen_mode.value,
                "finish_reason": finish_reason,
                "response_id": response_id,
                "engine_request_id": engine_request_id,
                "send_start_ns": send_ns,
                "client_send_ns": send_ns,
                "first_token_ns": first_ns,
                "completion_ns": comp_ns,
                "arrival_s": send_s,
                "first_token_s": first_s,
                "completion_s": comp_s,
                "api_queue_ms": api_q,
                "api_ttft_after_schedule_ms": api_ttft,
                "api_decode_ms": api_dec,
                "frontend_e2e_wall_ms": e2e_ms,
                "raw_metrics": raw_metrics,
                "usage": (
                    dict(getattr(res, "raw_usage", None) or {})
                    if isinstance(getattr(res, "raw_usage", None), Mapping)
                    else None
                ),
                "client_clock": "run",
            }
            if isinstance(getattr(res, "content", None), str):
                base_res["_output_text"] = res.content
            if client_clock is not None:
                base_res["client_clock_domain_id"] = client_clock
            if bool(getattr(res, "timed_out", False)):
                return {
                    **base_res,
                    "request_status": RequestStatus.TIMED_OUT.value,
                    "completed": False,
                    "transport_completed": False,
                    "timed_out": True,
                    "request_sent": True,
                    "engine_stopped_confirmed": False,
                }
            if getattr(res, "output_tokens", None) is None or getattr(res, "prompt_tokens", None) is None:
                return {
                    **base_res,
                    "request_status": RequestStatus.FAILED.value,
                    "completed": False,
                    "transport_completed": True,
                    "timed_out": False,
                    "cancelled": True,
                    "usage_present": False,
                    "error_reason": "MISSING_USAGE_METADATA",
                }
            actual_n = int(res.output_tokens)
            return {
                **base_res,
                "request_status": RequestStatus.COMPLETED.value,
                "completed": True,
                "transport_completed": True,
                "timed_out": False,
                "output_tokens": actual_n,
                "prompt_tokens": int(res.prompt_tokens),
                "usage_present": True,
            }

        return _dispatch

    def execute_run(self, run_plan: RunPlan, adapter_kind: str) -> dict[str, object]:
        dispatcher = self._request_dispatcher
        if dispatcher is None and self._stream_backend is not None:
            dispatcher = self._build_stream_dispatcher()
        if dispatcher is None:
            raise RuntimeError(
                f"NvidiaRuntime has no request_dispatcher or stream_backend configured for {run_plan.run_id} ({adapter_kind})"
            )
        if adapter_kind not in {
            "sequential",
            "sequential_s0",
            "closed_loop",
            "open_loop_precomputed",
            "open_loop_poisson",
            "open_loop_periodic",
        }:
            raise ValueError(f"unsupported adapter_kind: {adapter_kind!r}")
        self.watchdog.require_stop_confirmed("stage_boundary")
        self._ensure_lock_held()
        self._verify_live_fingerprint()
        if (
            not self.started_run_ids
            and self._warmup_runner is not None
            and not hasattr(self._clock, "advance")
            and 0.0 < self.watchdog.max_seconds <= 0.1
            and self.watchdog.cumulative_elapsed_seconds < 0.5
        ):
            self.watchdog.cumulative_elapsed_seconds = 0.0
            self.watchdog._last_clock = float(self.watchdog._clock())
        self.watchdog.check_and_advance("stage_boundary")
        self.started_run_ids.append(str(run_plan.run_id))
        # Diagnostic only: cgroup CPU quota and cpu.stat at run start (decision 2026-11-20 §7).
        cpu_accounting_start = _read_cgroup_cpu_accounting()
        host_cpu_start = read_host_cpu()  # fail-soft, diagnostic only
        boot_id_start = read_boot_id()  # note D1
        # Diagnostic evidence (run-limits D1/D2): start this run's generation-parameter and persist() records.
        gen_params_recorder = getattr(self._stream_backend, "generation_params_recorder", None)
        with suppress(Exception):
            if gen_params_recorder is not None:
                gen_params_recorder.reset()
            self.watchdog.drain_persist_timings()
            drain_writer = getattr(self.watchdog, "drain_writer_stats", None)
            if callable(drain_writer):
                drain_writer()

        total_planned = int(run_plan.attempt_budget)
        nominal_req_timeout = float(getattr(run_plan, "timeout_s", NOMINAL_REQUEST_TIMEOUT_S))
        arrival_val = getattr(run_plan.arrival_mode, "value", str(run_plan.arrival_mode))
        raw_mode = getattr(
            run_plan,
            "generation_mode",
            getattr(run_plan, "length_mode", "FIXED_LENGTH"),
        )
        length_mode_val = getattr(raw_mode, "value", str(raw_mode))
        is_open_loop = adapter_kind in {
            "open_loop_precomputed",
            "open_loop_poisson",
            "open_loop_periodic",
        }
        regime_label = (
            "finite-window empty-start"
            if arrival_val in {"POISSON_RHO", "PERIODIC_POISSON", "GAMMA_RENEWAL", "POISSON", "NHPP_SINUSOIDAL"}
            else "controlled"
        )
        schedule_obj = self._concrete_schedules.get(run_plan.run_id)
        scheduled_offsets_s: tuple[float, ...] = ()
        if schedule_obj is not None:
            if hasattr(schedule_obj, "arrival_offsets_s"):
                scheduled_offsets_s = tuple(float(x) for x in schedule_obj.arrival_offsets_s)
            elif isinstance(schedule_obj, Mapping) and "arrival_offsets_s" in schedule_obj:
                scheduled_offsets_s = tuple(float(x) for x in schedule_obj["arrival_offsets_s"])
            elif isinstance(schedule_obj, Sequence):
                scheduled_offsets_s = tuple(float(x) for x in schedule_obj)
        elif hasattr(run_plan, "arrival_offsets_s"):
            scheduled_offsets_s = tuple(float(x) for x in getattr(run_plan, "arrival_offsets_s", ()))
        if not scheduled_offsets_s:
            bundle_obj = self._workload_bundles.get(run_plan.run_id) or self._workload_bundles.get(
                str(getattr(run_plan, "cell_id", ""))
            )
            if hasattr(bundle_obj, "prompts") and any(
                float(getattr(p, "scheduled_offset_s", None) or 0.0) > 0.0
                for p in bundle_obj.prompts  # type: ignore[union-attr]
            ):
                scheduled_offsets_s = tuple(
                    float(getattr(p, "scheduled_offset_s", None) or 0.0)
                    for p in bundle_obj.prompts  # type: ignore[union-attr]
                )

        # Campaign v4 (decisions D1 / D2 of 2026-11-16): an open-loop run is paced by its frozen
        # measurement schedule or not at all, and the bundle records the origin and the schedule
        # that was used. Earlier campaigns keep their behaviour and their bundle fields.
        is_v4_open_loop = is_open_loop and _raw_evidence.is_v4_campaign_id(self.campaign_id)
        measurement_schedule_source = (
            "CONCRETE_SCHEDULE"
            if schedule_obj is not None and scheduled_offsets_s
            else ("WORKLOAD_BUNDLE" if scheduled_offsets_s else "NONE")
        )
        if is_v4_open_loop and (
            measurement_schedule_source != "CONCRETE_SCHEDULE"
            or len(scheduled_offsets_s) < total_planned
        ):
            raise MeasurementScheduleMissingError(
                f"open-loop run {run_plan.run_id} has no frozen measurement schedule covering its "
                f"{total_planned} attempts (source {measurement_schedule_source}, "
                f"{len(scheduled_offsets_s)} offsets); refusing the 10 ms fallback spacing"
            )
        measurement_origin_ns: int | None = None
        # What the gates saw: requests that reached their gate after their scheduled send time
        # (prepared too late: sent late, never dropped) and the smallest slack at a gate.
        # aborted_at_gate (ruling 2026-11-30): requests whose gate wait ended in SendAbortedError (never sent).
        gate_stats: dict[str, Any] = {"late_at_gate": 0, "min_gate_slack_s": None, "aborted_at_gate": 0}
        gate_stats_lock = threading.Lock()
        # Per request (diagnostic only): hand-over to the worker and arrival at / wait in the gate,
        # on the perf_counter_ns clock of client_send_ns.
        gate_handover_ns: dict[int, int] = {}
        # Raw ints taken BEFORE the wait: req_idx -> (arrived_ns, slack_s). The time the gate was left is
        # the gate's own send stamp (SendGate.stamp_ns), so nothing runs between the wait and the stamp.
        gate_arrivals: dict[int, tuple[int, float]] = {}
        gate_objects: dict[int, SendGate] = {}

        def _wait_at_gate(send_at_raw_s: float, req_idx: int) -> None:
            arrived_ns = time.perf_counter_ns()
            slack_s = send_at_raw_s - float(self._clock())
            with gate_stats_lock:
                if slack_s <= 0.0:
                    gate_stats["late_at_gate"] += 1
                if gate_stats["min_gate_slack_s"] is None or slack_s < gate_stats["min_gate_slack_s"]:
                    gate_stats["min_gate_slack_s"] = slack_s
            with suppress(Exception):  # evidence only; before the wait, so not on the send path
                gate_arrivals[req_idx] = (arrived_ns, slack_s)
            wait_until_send_time(self._clock, send_at_raw_s, abort_event)
            # nothing after the wait: pass_and_stamp takes the send stamp next

        def _gate_timing_rows() -> list[dict[str, object]]:
            rows: list[dict[str, object]] = []
            for req_idx in sorted(gate_arrivals):
                arrived_ns, slack_s = gate_arrivals[req_idx]
                gate = gate_objects.get(req_idx)
                left_ns = None if gate is None else gate.stamp_ns
                handover_ns = gate_handover_ns.get(req_idx)
                rows.append(
                    {
                        "request_index": req_idx,
                        "handover_ns": handover_ns,
                        "gate_arrival_ns": arrived_ns,
                        "handover_to_gate_ns": None if handover_ns is None else arrived_ns - handover_ns,
                        "gate_wait_ns": None if left_ns is None else left_ns - arrived_ns,
                        "slack_s": round(slack_s, 9),
                    }
                )
            return rows

        # Lead-and-gate pacing needs a real clock and a backend that waits at the gate itself;
        # a hook dispatcher or a fake clock keeps dispatch-at-target (the gate would not be passed).
        lead_gate_pacing = (
            is_v4_open_loop
            and not hasattr(self._clock, "advance")
            and self._request_dispatcher is None
            and bool(getattr(self._stream_backend, "honours_send_gate", False))
        )

        e4_phase_zero_verified = adapter_kind == "open_loop_periodic" or (
            is_open_loop and getattr(run_plan, "stage", "") == "E4"
        )
        raw_conc = getattr(
            run_plan, "client_concurrency", getattr(run_plan, "concurrency", 1)
        )
        concurrency_target = int(raw_conc or 1) if adapter_kind == "closed_loop" else 1
        active_completion_offsets: list[float] = []
        current_in_flight = 0
        max_in_flight_observed = 0

        attempted_count = 0
        completed_count = 0
        cancelled_count = 0
        timed_out_count = 0
        fixed_length_incomplete_count = 0
        usage_missing_count = 0
        observations: list[dict[str, object]] = []
        # id(observation) -> the dispatcher's "_output_text"; becomes the output-text sidecar
        # at return time (_attach_output_text_evidence), never part of an observation.
        output_texts: dict[int, object] = {}
        run_telemetry: list[dict[str, object]] = []

        # Mark where this run's segment of the live admission trace starts, before the first
        # request (spec addendum 2026-11-11).  A failed mark only means the whole trace is read.
        segment_mark_error: str | None = None
        mark_run_start = getattr(self._admission_collector, "mark_run_start", None)
        if callable(mark_run_start):
            try:
                mark_run_start(run_plan.run_id)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                segment_mark_error = f"{type(exc).__name__}: {exc}"

        state_lock = threading.RLock()
        self._state_lock_for_tests = state_lock  # D4 test hook (read-only, T-D4.2)
        telemetry_lock = threading.Lock()
        abort_event = threading.Event()
        worker_step_event = threading.Event()
        early_return_state: dict[str, object] = {}
        keyboard_interrupt_holder: list[KeyboardInterrupt] = []

        is_fake_clock = hasattr(self._clock, "advance")
        telemetry_tick_idx = 0
        last_fake_telemetry_s = self.watchdog.sync_clock()

        def _record_telemetry_sample() -> None:
            nonlocal telemetry_tick_idx
            if self._telemetry_sampler is None:
                return
            with telemetry_lock:
                tick = telemetry_tick_idx
                telemetry_tick_idx += 1
            sample = self._sample_and_sanitize_telemetry(run_plan.run_id, tick)
            if sample is not None:
                with telemetry_lock:
                    run_telemetry.append(sample)

        def _maybe_sample_fake_clock_telemetry() -> None:
            nonlocal last_fake_telemetry_s
            if not is_fake_clock or self._telemetry_sampler is None:
                return
            now_t = self.watchdog.sync_clock()
            while now_t - last_fake_telemetry_s >= self._telemetry_interval_s:
                last_fake_telemetry_s += self._telemetry_interval_s
                _record_telemetry_sample()

        stop_telemetry = threading.Event()
        telemetry_thread: threading.Thread | None = None
        if self._telemetry_sampler is not None and total_planned > 0:
            _record_telemetry_sample()
            if not is_fake_clock:
                def _telemetry_worker() -> None:
                    while not stop_telemetry.wait(timeout=self._telemetry_interval_s):
                        try:
                            _record_telemetry_sample()
                        except (OSError, ValueError, RuntimeError, TypeError, KeyError):
                            break

                telemetry_thread = threading.Thread(
                    target=_telemetry_worker,
                    name=f"paper1-telemetry-{run_plan.run_id}",
                    daemon=True,
                )
                telemetry_thread.start()

        def _build_early_return_dict() -> dict[str, object]:
            with state_lock:
                observations.sort(key=lambda x: int(x.get("request_index", 0)))  # type: ignore[arg-type]
                kind = str(early_return_state.get("kind", ""))
                err_detail = early_return_state.get("error_detail")
                unsent_count = max(0, total_planned - attempted_count)
                if kind in {"CAP_PRE_DISPATCH", "CAP_POST_DISPATCH"}:
                    partial_payload = {
                        "schema_version": "paper1-nvidia-partial-run-v2",
                        "campaign_id": self.campaign_id,
                        "run_id": run_plan.run_id,
                        "adapter_kind": adapter_kind,
                        "status": "PARTIAL",
                        "reason": "GENERATOR_CAP_REACHED",
                        "safety_cap_reached": True,
                        "max_outstanding_requests": self.max_outstanding_requests,
                        "stop_confirmed": bool(self.watchdog.stop_confirmed),
                        "engine_quiescence_confirmed": bool(self.watchdog.engine_quiescence_confirmed),
                        "unsafe_unconfirmed_stop": bool(self.watchdog.unsafe_unconfirmed_stop),
                        "unconfirmed_stop_reason": self.watchdog.unconfirmed_stop_reason,
                        "attempted_count": attempted_count,
                        "completed_count": completed_count,
                        "cancelled_count": cancelled_count,
                        "timed_out_count": timed_out_count,
                        "unsent_count": unsent_count,
                        "unsent_reason": "GENERATOR_CAP_REACHED_OUTSTANDING_512",
                        "observations": observations,
                        "budget_usage": self.watchdog.snapshot(),
                    }
                    partial_path = self._write_run_artifact(
                        run_plan,
                        "partial-observations.json",
                        partial_payload,
                    )
                    return {
                        "run_id": run_plan.run_id,
                        "status": "PARTIAL",
                        "reason": "GENERATOR_CAP_REACHED",
                        "safety_cap_reached": True,
                        "max_in_flight_observed": max_in_flight_observed,
                        "stop_confirmed": bool(self.watchdog.stop_confirmed),
                        "engine_quiescence_confirmed": bool(self.watchdog.engine_quiescence_confirmed),
                        "unsafe_unconfirmed_stop": bool(self.watchdog.unsafe_unconfirmed_stop),
                        "unconfirmed_stop_reason": self.watchdog.unconfirmed_stop_reason,
                        "completed_count": completed_count,
                        "attempted_count": attempted_count,
                        "cancelled_count": cancelled_count,
                        "timed_out_count": timed_out_count,
                        "unsent_count": unsent_count,
                        "unsent_reason": "GENERATOR_CAP_REACHED_OUTSTANDING_512",
                        "regime_label": regime_label,
                        "observations": observations,
                        "partial_artifact_path": str(partial_path),
                        "budget_usage": self.watchdog.snapshot(),
                    }
                if kind == "CLIENT_DISCONNECTED":
                    fail_payload = {
                        "schema_version": "paper1-nvidia-failure-artifact-v2",
                        "campaign_id": self.campaign_id,
                        "run_id": run_plan.run_id,
                        "adapter_kind": adapter_kind,
                        "status": "PARTIAL",
                        "reason": "CLIENT_DISCONNECTED",
                        "error_detail": str(err_detail or ""),
                        "attempted_count": attempted_count,
                        "completed_count": completed_count,
                        "cancelled_count": cancelled_count,
                        "timed_out_count": timed_out_count,
                        "unsent_count": unsent_count,
                        "unsent_reason": "CLIENT_DISCONNECTED",
                        "observations": observations,
                        "budget_usage": self.watchdog.snapshot(),
                    }
                    fail_path = self._write_run_artifact(
                        run_plan, "failure-artifact.json", fail_payload
                    )
                    return {
                        "run_id": run_plan.run_id,
                        "status": "PARTIAL",
                        "reason": "CLIENT_DISCONNECTED",
                        "completed_count": completed_count,
                        "attempted_count": attempted_count,
                        "cancelled_count": cancelled_count,
                        "timed_out_count": timed_out_count,
                        "unsent_count": unsent_count,
                        "unsent_reason": "CLIENT_DISCONNECTED",
                        "regime_label": regime_label,
                        "observations": observations,
                        "failure_artifact_path": str(fail_path),
                        "budget_usage": self.watchdog.snapshot(),
                    }
                if kind == CLIENT_TIMEOUT_CONFIRMED_STOP:
                    # D4 note §2.3 (b), X1: PARTIAL, class B, with a failure artifact. The stop flags are the
                    # confirmed ones; the id of the stop (minted at the mark) is kept as confirmed_stop_id.
                    confirmed_stop_id = early_return_state.get("confirmed_stop_id")
                    fail_payload = {
                        "schema_version": "paper1-nvidia-failure-artifact-v2",
                        "campaign_id": self.campaign_id,
                        "run_id": run_plan.run_id,
                        "adapter_kind": adapter_kind,
                        "status": "PARTIAL",
                        "reason": CLIENT_TIMEOUT_CONFIRMED_STOP,
                        "stop_confirmed": bool(self.watchdog.stop_confirmed),
                        "engine_quiescence_confirmed": bool(self.watchdog.engine_quiescence_confirmed),
                        "unsafe_unconfirmed_stop": bool(self.watchdog.unsafe_unconfirmed_stop),
                        "unconfirmed_stop_reason": self.watchdog.unconfirmed_stop_reason,
                        "confirmed_stop_id": confirmed_stop_id,
                        "attempted_count": attempted_count,
                        "completed_count": completed_count,
                        "cancelled_count": cancelled_count,
                        "timed_out_count": timed_out_count,
                        "unsent_count": unsent_count,
                        "unsent_reason": CLIENT_TIMEOUT_CONFIRMED_STOP,
                        "observations": observations,
                        "budget_usage": self.watchdog.snapshot(),
                    }
                    fail_path = self._write_run_artifact(
                        run_plan, "failure-artifact.json", fail_payload
                    )
                    return {
                        "run_id": run_plan.run_id,
                        "status": "PARTIAL",
                        "reason": CLIENT_TIMEOUT_CONFIRMED_STOP,
                        "stop_confirmed": bool(self.watchdog.stop_confirmed),
                        "engine_quiescence_confirmed": bool(self.watchdog.engine_quiescence_confirmed),
                        "unsafe_unconfirmed_stop": bool(self.watchdog.unsafe_unconfirmed_stop),
                        "unconfirmed_stop_reason": self.watchdog.unconfirmed_stop_reason,
                        "confirmed_stop_id": confirmed_stop_id,
                        "completed_count": completed_count,
                        "attempted_count": attempted_count,
                        "cancelled_count": cancelled_count,
                        "timed_out_count": timed_out_count,
                        "unsent_count": unsent_count,
                        "unsent_reason": CLIENT_TIMEOUT_CONFIRMED_STOP,
                        "regime_label": regime_label,
                        "observations": observations,
                        "failure_artifact_path": str(fail_path),
                        "budget_usage": self.watchdog.snapshot(),
                    }
                if kind == "CLIENT_TIMEOUT_UNCONFIRMED":
                    partial_payload = {
                        "schema_version": "paper1-nvidia-partial-run-v2",
                        "campaign_id": self.campaign_id,
                        "run_id": run_plan.run_id,
                        "adapter_kind": adapter_kind,
                        "status": "PARTIAL",
                        "reason": "BUDGET_CEILING_EXCEEDED",
                        "stop_confirmed": False,
                        "engine_quiescence_confirmed": False,
                        "unsafe_unconfirmed_stop": True,
                        "unconfirmed_stop_reason": "CLIENT_TIMEOUT_WITH_IN_FLIGHT_SERVER_REQUEST",
                        "attempted_count": attempted_count,
                        "completed_count": completed_count,
                        "cancelled_count": cancelled_count,
                        "timed_out_count": timed_out_count,
                        "unsent_count": unsent_count,
                        "unsent_reason": "CLIENT_TIMEOUT_WITH_IN_FLIGHT_SERVER_REQUEST",
                        "observations": observations,
                        "budget_usage": self.watchdog.snapshot(),
                    }
                    partial_path = self._write_run_artifact(
                        run_plan,
                        "partial-observations.json",
                        partial_payload,
                    )
                    return {
                        "run_id": run_plan.run_id,
                        "status": "PARTIAL",
                        "reason": "BUDGET_CEILING_EXCEEDED",
                        "stop_confirmed": False,
                        "engine_quiescence_confirmed": False,
                        "unsafe_unconfirmed_stop": True,
                        "unconfirmed_stop_reason": "CLIENT_TIMEOUT_WITH_IN_FLIGHT_SERVER_REQUEST",
                        "completed_count": completed_count,
                        "attempted_count": attempted_count,
                        "cancelled_count": cancelled_count,
                        "timed_out_count": timed_out_count,
                        "unsent_count": unsent_count,
                        "unsent_reason": "CLIENT_TIMEOUT_WITH_IN_FLIGHT_SERVER_REQUEST",
                        "regime_label": regime_label,
                        "observations": observations,
                        "partial_artifact_path": str(partial_path),
                        "budget_usage": self.watchdog.snapshot(),
                    }
                # Default: BUDGET_PRE_DISPATCH or BUDGET_DURING_AWAIT
                partial_payload = {
                    "schema_version": "paper1-nvidia-partial-run-v2",
                    "campaign_id": self.campaign_id,
                    "run_id": run_plan.run_id,
                    "adapter_kind": adapter_kind,
                    "status": "PARTIAL",
                    "reason": "BUDGET_CEILING_EXCEEDED",
                    "stop_confirmed": bool(self.watchdog.stop_confirmed),
                    "engine_quiescence_confirmed": bool(self.watchdog.engine_quiescence_confirmed),
                    "unsafe_unconfirmed_stop": bool(self.watchdog.unsafe_unconfirmed_stop),
                    "unconfirmed_stop_reason": self.watchdog.unconfirmed_stop_reason,
                    "attempted_count": attempted_count,
                    "completed_count": completed_count,
                    "cancelled_count": cancelled_count,
                    "timed_out_count": timed_out_count,
                    "unsent_count": unsent_count,
                    "unsent_reason": "BUDGET_CEILING_EXCEEDED",
                    "observations": observations,
                    "budget_usage": self.watchdog.snapshot(),
                }
                partial_path = self._write_run_artifact(
                    run_plan,
                    "partial-observations.json",
                    partial_payload,
                )
                return {
                    "run_id": run_plan.run_id,
                    "status": "PARTIAL",
                    "reason": "BUDGET_CEILING_EXCEEDED",
                    "stop_confirmed": bool(self.watchdog.stop_confirmed),
                    "engine_quiescence_confirmed": bool(self.watchdog.engine_quiescence_confirmed),
                    "unsafe_unconfirmed_stop": bool(self.watchdog.unsafe_unconfirmed_stop),
                    "unconfirmed_stop_reason": self.watchdog.unconfirmed_stop_reason,
                    "completed_count": completed_count,
                    "attempted_count": attempted_count,
                    "cancelled_count": cancelled_count,
                    "timed_out_count": timed_out_count,
                    "unsent_count": unsent_count,
                    "unsent_reason": "BUDGET_CEILING_EXCEEDED",
                    "regime_label": regime_label,
                    "observations": observations,
                    "partial_artifact_path": str(partial_path),
                    "budget_usage": self.watchdog.snapshot(),
                }

        closed_loop_worker_count = (
            min(concurrency_target, total_planned)
            if adapter_kind == "closed_loop" and concurrency_target > 1 and total_planned > 1
            else 1
        )
        initial_wave_barrier = (
            threading.Barrier(closed_loop_worker_count, timeout=0.05)
            if closed_loop_worker_count > 1
            else None
        )

        def _append_aborted_unsent(req_idx: int, sched_offset_s: float, req_start: float, marker: str) -> None:
            """Caller holds state_lock. A request the run's abort stopped before it was sent: it stays counted
            as attempted and is counted cancelled (attempted = completed + cancelled + timed out), with no
            send stamp, so it never enters a lag or M4 computation. ``marker``: where it was stopped."""
            nonlocal cancelled_count
            now_err = self.watchdog.sync_clock()
            cancelled_count += 1
            observations.append(
                {
                    "request_index": req_idx,
                    "request_id": f"{run_plan.run_id}-req-{req_idx}",
                    "completed": False,
                    "timed_out": False,
                    "cancelled": True,
                    "http_error": False,
                    "request_sent": False,
                    "client_send_ns": None,
                    marker: True,
                    "abort_reason": str(early_return_state.get("kind") or "ABORTED"),
                    "elapsed_s": round(max(0.0, now_err - req_start), 6),
                    "scheduled_offset_s": round(sched_offset_s, 6),
                }
            )
            output_texts[id(observations[-1])] = None
            worker_step_event.set()

        def _record_aborted_at_gate(req_idx: int, sched_offset_s: float, req_start: float) -> None:
            """Coordinator ruling (2026-11-30): a request still waiting at its send gate when the run was
            aborted was never sent; send_pacing.aborted_at_gate counts it. The run ends with its own abort
            kind."""
            with state_lock:
                gate_stats["aborted_at_gate"] += 1
                _append_aborted_unsent(req_idx, sched_offset_s, req_start, "aborted_at_gate")

        def _execute_single_request(
            req_idx: int,
            sched_offset_s: float,
            started_evt: threading.Event | None = None,
        ) -> None:
            nonlocal active_completion_offsets, current_in_flight, max_in_flight_observed
            nonlocal attempted_count, completed_count, cancelled_count, timed_out_count
            nonlocal fixed_length_incomplete_count, usage_missing_count

            with state_lock:
                if abort_event.is_set():
                    if started_evt is not None:
                        started_evt.set()
                    return
                self._verify_live_fingerprint()
                if is_open_loop and active_completion_offsets:
                    active_completion_offsets = [
                        c_off for c_off in active_completion_offsets if c_off > sched_offset_s
                    ]
                if (
                    current_in_flight >= self.max_outstanding_requests
                    or (
                        is_open_loop
                        and len(active_completion_offsets) >= self.max_outstanding_requests
                    )
                ):
                    max_in_flight_observed = max(
                        max_in_flight_observed,
                        current_in_flight,
                        len(active_completion_offsets) if is_open_loop else 0,
                    )
                    if not early_return_state:
                        early_return_state["kind"] = "CAP_PRE_DISPATCH"
                    abort_event.set()
                    if started_evt is not None:
                        started_evt.set()
                    return
                try:
                    self.watchdog.effective_timeout("request", nominal_req_timeout)
                    self.watchdog.check_and_advance("dispatch")
                except BudgetExceededError:
                    self._halted_by_watchdog = True
                    self._mark_lock_unconfirmed_stop()
                    if not early_return_state:
                        early_return_state["kind"] = "BUDGET_PRE_DISPATCH"
                    abort_event.set()
                    if started_evt is not None:
                        started_evt.set()
                    return

                attempted_count += 1
                current_in_flight += 1
                local_in_flight = (
                    max(current_in_flight, len(active_completion_offsets) + 1)
                    if is_open_loop
                    else current_in_flight
                )
                max_in_flight_observed = max(max_in_flight_observed, local_in_flight)
                if started_evt is not None:
                    started_evt.set()

            if initial_wave_barrier is not None and req_idx < closed_loop_worker_count:
                try:
                    initial_wave_barrier.wait()
                except threading.BrokenBarrierError:
                    pass
                with state_lock:
                    local_in_flight = max(local_in_flight, current_in_flight)
                    max_in_flight_observed = max(max_in_flight_observed, current_in_flight)

            req_start = self.watchdog.sync_clock()
            output_text: object = None
            try:
                raw_resp, req_timeout, req_start = self.watchdog.run_with_timeout(
                    "request",
                    _wrap_stage_callback(dispatcher, run_plan, req_idx, coerce_dict=True),
                    nominal_timeout_s=nominal_req_timeout,
                    check_phase="await",
                    cancel_fn=self._request_canceller or getattr(dispatcher, "cancel", None),
                    confirm_stopped_fn=self._engine_quiescence_probe,
                    stop_owned_fn=self._get_stop_owned_callback(),
                    cancel_grace_s=self._cancel_grace_s,
                )
                resp = dict(raw_resp)
                # popped before any use: the text never reaches obs_entry (whitelist below)
                output_text = resp.pop("_output_text", None)
                with state_lock:
                    await_adv = resp.get("await_advance_s")
                    if (
                        type(await_adv) in {int, float}
                        and float(await_adv) > 0.0
                        and hasattr(self._clock, "advance")
                    ):
                        self._clock.advance(float(await_adv))  # type: ignore[attr-defined]
                    _maybe_sample_fake_clock_telemetry()
                    req_end = self.watchdog.sync_clock()
                    req_elapsed = max(0.0, req_end - req_start)
                    self.watchdog.check_and_advance(
                        "await",
                        phase_elapsed_s=req_elapsed,
                        phase_ceiling_s=req_timeout,
                    )
            except KeyboardInterrupt as exc:
                interrupt_reason = (
                    SIGNAL_TERMINATED if isinstance(exc, SignalTerminated) else "INTERRUPTED_DURING_COLLECTION"
                )
                with state_lock:
                    now_err = self.watchdog.sync_clock()
                    self.watchdog.persist()
                    cancelled_count += 1
                    observations.append(
                        {
                            "request_index": req_idx,
                            "request_id": f"{run_plan.run_id}-req-{req_idx}",
                            "completed": False,
                            "timed_out": False,
                            "cancelled": True,
                            "http_error": False,
                            "elapsed_s": round(max(0.0, now_err - req_start), 6),
                            "scheduled_offset_s": round(sched_offset_s, 6),
                        }
                    )
                    unsent_count = max(0, total_planned - attempted_count)
                    observations.sort(key=lambda x: int(x.get("request_index", 0)))  # type: ignore[arg-type]
                    fail_payload = {
                        "schema_version": "paper1-nvidia-failure-artifact-v2",
                        "campaign_id": self.campaign_id,
                        "run_id": run_plan.run_id,
                        "adapter_kind": adapter_kind,
                        "status": "PARTIAL",
                        "reason": interrupt_reason,
                        "attempted_count": attempted_count,
                        "completed_count": completed_count,
                        "cancelled_count": cancelled_count,
                        "timed_out_count": timed_out_count,
                        "unsent_count": unsent_count,
                        "unsent_reason": interrupt_reason,
                        "observations": observations,
                        "budget_usage": self.watchdog.snapshot(),
                    }
                    self._write_run_artifact(run_plan, "failure-artifact.json", fail_payload)
                    keyboard_interrupt_holder.append(exc)
                    abort_event.set()
                    worker_step_event.set()
                return
            except SendAbortedError:
                # raised to the dispatcher by a backend that does not catch it (ruling 2026-11-30)
                _record_aborted_at_gate(req_idx, sched_offset_s, req_start)
                return
            except (ConnectionError, EOFError, BrokenPipeError) as exc:
                with state_lock:
                    now_err = self.watchdog.sync_clock()
                    self.watchdog.persist()
                    cancelled_count += 1
                    observations.append(
                        {
                            "request_index": req_idx,
                            "request_id": f"{run_plan.run_id}-req-{req_idx}",
                            "completed": False,
                            "timed_out": False,
                            "cancelled": True,
                            "http_error": False,
                            "elapsed_s": round(max(0.0, now_err - req_start), 6),
                            "scheduled_offset_s": round(sched_offset_s, 6),
                        }
                    )
                    output_texts[id(observations[-1])] = output_text
                    if not early_return_state:
                        early_return_state["kind"] = "CLIENT_DISCONNECTED"
                        early_return_state["error_detail"] = str(exc)
                    abort_event.set()
                    worker_step_event.set()
                return
            except BudgetExceededError as budget_exc:
                with state_lock:
                    if isinstance(budget_exc, UnconfirmedStopError) and early_return_state.get("kind"):
                        # Review round 3, item 2: the stop check before the send met the transient
                        # unconfirmed mark of an abort already under way (e.g. a confirmed O4's cleanup).
                        # The request was never sent; the run keeps that abort's kind (no budget label).
                        _append_aborted_unsent(req_idx, sched_offset_s, req_start, "aborted_at_stop_check")
                        abort_event.set()
                        return
                    now_err = self.watchdog.sync_clock()
                    self._halted_by_watchdog = True
                    self._mark_lock_unconfirmed_stop()
                    cancelled_count += 1
                    observations.append(
                        {
                            "request_index": req_idx,
                            "request_id": f"{run_plan.run_id}-req-{req_idx}",
                            "completed": False,
                            "timed_out": False,
                            "cancelled": True,
                            "http_error": False,
                            "elapsed_s": round(max(0.0, now_err - req_start), 6),
                            "scheduled_offset_s": round(sched_offset_s, 6),
                        }
                    )
                    # the response may have arrived before the await budget check raised
                    output_texts[id(observations[-1])] = output_text
                    if not early_return_state or early_return_state.get("kind") in {
                        "CAP_PRE_DISPATCH",
                        "CAP_POST_DISPATCH",
                        CLIENT_TIMEOUT_CONFIRMED_STOP,  # an unconfirmed stop overrides a confirmed one (review M5)
                    }:
                        early_return_state.pop("confirmed_stop_id", None)
                        early_return_state["kind"] = "BUDGET_DURING_AWAIT"
                    abort_event.set()
                    worker_step_event.set()
                return
            finally:
                with state_lock:
                    current_in_flight = max(0, current_in_flight - 1)

            if resp.get("error_reason") == SendAbortedError.__name__ and not resp.get("completed", False):
                # the production stream backend's catch-all turned the gate's SendAbortedError into a
                # FAILED result with a fallback send stamp: the request was never sent (ruling 2026-11-30)
                _record_aborted_at_gate(req_idx, sched_offset_s, req_start)
                return

            with state_lock:
                if "in_flight_count" in resp:
                    reported_in_flight = int(resp["in_flight_count"])
                elif "outstanding_requests" in resp:
                    reported_in_flight = int(resp["outstanding_requests"])
                else:
                    reported_in_flight = local_in_flight
                if is_open_loop and (
                    "service_duration_s" in resp or (is_fake_clock and req_elapsed > 0.0)
                ):
                    service_dur_s = float(resp.get("service_duration_s", max(0.001, req_elapsed)))
                    active_completion_offsets.append(sched_offset_s + service_dur_s)
                    reported_in_flight = max(reported_in_flight, len(active_completion_offsets))
                max_in_flight_observed = max(
                    max_in_flight_observed, reported_in_flight, local_in_flight
                )

                if reported_in_flight > self.max_outstanding_requests or bool(
                    resp.get("safety_cap_reached", False)
                ):
                    if not early_return_state:
                        early_return_state["kind"] = "CAP_POST_DISPATCH"
                    abort_event.set()

                if bool(resp.get("timed_out", False)):
                    timed_out_count += 1
                    request_was_sent = bool(resp.get("request_sent", True)) or bool(
                        resp.get("in_flight_on_server", False)
                    )
                    engine_confirmed = bool(resp.get("engine_stopped_confirmed", False))
                    if request_was_sent and not engine_confirmed:
                        # O4 (D4 note 2026-11-28 §2.3, ruling (b)): the run ends here, the engine confirmed
                        # stopped or not. abort_event first, so that no request is handed over after the
                        # timeout is seen. The stop is durable before the cleanup (mark, quarantine,
                        # persist_now). The I/O below runs under state_lock (an abort path, note §2.2),
                        # never under the watchdog lock.
                        abort_event.set()
                        with self.watchdog._lock:  # memory only: was another stop already open?
                            open_stop_before = bool(self.watchdog.unsafe_unconfirmed_stop)
                        self.watchdog.mark_unconfirmed_stop(
                            "CLIENT_TIMEOUT_WITH_IN_FLIGHT_SERVER_REQUEST",
                            worker_stopped=True,
                            engine_quiescent=False,
                        )
                        saved_lock_ct = self.watchdog._quarantine_lock_if_present()
                        self.watchdog.persist_now()
                        o4_stop_id = self.watchdog.unconfirmed_stop_id  # kept in the failure artifact
                        ct_deadline = time.monotonic() + (
                            float(self._cancel_grace_s)
                            if self._cancel_grace_s is not None
                            else 0.05
                        )
                        if self._engine_quiescence_probe is not None:
                            p_ok, p_res, p_err = _run_bounded_cleanup_step(
                                self._engine_quiescence_probe,
                                ct_deadline,
                                step_name="client-timeout-probe",
                            )
                            if p_ok and p_err is None and bool(p_res):
                                engine_confirmed = True
                        if (
                            not engine_confirmed
                            and self._stop_owned_on_timeout
                            and self._has_recorded_owned_processes()
                        ):
                            s_ok, stop_res, s_err = _run_bounded_cleanup_step(
                                self._stop_owned_on_watchdog_timeout,
                                ct_deadline,
                                step_name="client-timeout-stop-owned",
                            )
                            if (
                                s_ok
                                and s_err is None
                                and isinstance(stop_res, Mapping)
                                and bool(stop_res.get("stopped_owned_pids"))
                            ):
                                engine_confirmed = True
                        # Review round 3, item 1 (R18, one stop one id): this O4's confirmation never clears a
                        # stop that was open before its own mark (an earlier unconfirmed O4, a budget cleanup)
                        # or that an earlier kind of this run records; that stop keeps its flags, id and
                        # quarantine, and the run ends as an unconfirmed stop.
                        keep_open_stop = open_stop_before or early_return_state.get("kind") in {
                            "CLIENT_TIMEOUT_UNCONFIRMED",
                            "BUDGET_DURING_AWAIT",
                        }
                        if engine_confirmed and not keep_open_stop:
                            with self.watchdog._lock:  # D4 fix round 1, M2 (memory only)
                                self.watchdog.stop_confirmed = True
                                self.watchdog.engine_quiescence_confirmed = True
                                self.watchdog.unsafe_unconfirmed_stop = False
                                self.watchdog.unconfirmed_stop_reason = None
                                self.watchdog.unconfirmed_stop_id = None
                            self.watchdog._clear_lock_quarantine_if_present(saved_lock_ct)
                            self.watchdog.persist_now()
                            # X1: PARTIAL, class B; the stop flags stay as the cleanup confirmed them
                            if not early_return_state or early_return_state.get("kind") in {
                                "CAP_PRE_DISPATCH",
                                "CAP_POST_DISPATCH",
                            }:
                                early_return_state["kind"] = CLIENT_TIMEOUT_CONFIRMED_STOP
                                early_return_state["confirmed_stop_id"] = o4_stop_id
                        else:  # not confirmed, or confirmed while another stop is open (keep_open_stop)
                            self._halted_by_watchdog = True
                            self.watchdog.mark_unconfirmed_stop(
                                "CLIENT_TIMEOUT_WITH_IN_FLIGHT_SERVER_REQUEST",
                                worker_stopped=True,
                                engine_quiescent=False,
                            )
                            self.watchdog.persist_now()
                            self._mark_lock_unconfirmed_stop()
                            if not early_return_state or early_return_state.get("kind") in {
                                "CAP_PRE_DISPATCH",
                                "CAP_POST_DISPATCH",
                                # review M5: a second, unconfirmed timeout after a confirmed one decides the
                                # result, so that its reason agrees with the (unsafe) stop flags
                                CLIENT_TIMEOUT_CONFIRMED_STOP,
                            }:
                                early_return_state.pop("confirmed_stop_id", None)
                                early_return_state["kind"] = "CLIENT_TIMEOUT_UNCONFIRMED"
                    req_completed = False
                else:
                    req_completed = bool(resp.get("completed", True))
                    if req_completed and (
                        resp.get("usage_present") is False
                        or ("output_tokens" in resp and resp["output_tokens"] is None)
                    ):
                        req_completed = False
                        usage_missing_count += 1
                    elif req_completed:
                        if (
                            length_mode_val in {"FIXED", "FIXED_LENGTH"}
                            and "finish_reason" in resp
                            and resp["finish_reason"] is not None
                            and str(resp["finish_reason"]) != "length"
                        ):
                            req_completed = False
                            fixed_length_incomplete_count += 1
                        elif "output_tokens" in resp and "max_tokens" in resp:
                            actual_n = int(resp["output_tokens"])
                            target_m = int(resp["max_tokens"])
                            if length_mode_val in {"FIXED", "FIXED_LENGTH"} and actual_n != target_m:
                                req_completed = False
                                fixed_length_incomplete_count += 1
                            elif length_mode_val in {"NATURAL", "NATURAL_EOS"} and (
                                actual_n <= 0 or actual_n > target_m
                            ):
                                req_completed = False
                    if req_completed:
                        completed_count += 1
                    else:
                        cancelled_count += 1

                obs_entry: dict[str, object] = {
                    "request_index": req_idx,
                    "request_id": str(resp.get("request_id", f"{run_plan.run_id}-req-{req_idx}")),
                    "completed": req_completed,
                    "timed_out": bool(resp.get("timed_out", False)),
                    "cancelled": not req_completed and not bool(resp.get("timed_out", False)),
                    "http_error": bool(resp.get("http_error", False)),
                    "elapsed_s": round(req_elapsed, 6),
                    "scheduled_offset_s": round(sched_offset_s, 6),
                }
                for optional_field in (
                    "prompt_id",
                    "input_tokens",
                    "generation_mode",
                    "request_status",
                    "transport_completed",
                    "arrival_s",
                    "first_token_s",
                    "completion_s",
                    "first_token_ns",
                    "completion_ns",
                    "output_tokens",
                    "prompt_tokens",
                    "max_tokens",
                    "output_tokens_max",
                    "output_tokens_actual",
                    "client_clock_domain_id",
                    "client_clock",
                    "response_id",
                    "engine_request_id",
                    "send_start_ns",
                    "client_send_ns",
                    "usage",
                    "finish_reason",
                    "api_queue_ms",
                    "api_ttft_after_schedule_ms",
                    "api_decode_ms",
                    "frontend_e2e_wall_ms",
                    "raw_metrics",
                ):
                    if optional_field in resp:
                        obs_entry[optional_field] = resp[optional_field]
                observations.append(obs_entry)
                output_texts[id(obs_entry)] = output_text
                worker_step_event.set()

        closed_loop_stop = getattr(self, "_closed_loop_stops", {}).get(str(run_plan.run_id))
        stopped_by_predicate = False
        try:
            if adapter_kind == "closed_loop" and concurrency_target > 1 and total_planned > 1:
                next_req_idx = 0
                next_idx_lock = threading.Lock()
                worker_count = min(concurrency_target, total_planned)

                def _closed_loop_worker() -> None:
                    nonlocal next_req_idx, stopped_by_predicate
                    while not abort_event.is_set():
                        with next_idx_lock:
                            if abort_event.is_set() or next_req_idx >= total_planned:
                                return
                            if stopped_by_predicate:
                                return
                            if closed_loop_stop is not None and closed_loop_stop():
                                stopped_by_predicate = True
                                return
                            my_idx = next_req_idx
                            next_req_idx += 1
                        sched_off = (
                            scheduled_offsets_s[my_idx]
                            if my_idx < len(scheduled_offsets_s)
                            else float(my_idx) * 0.01
                        )
                        _execute_single_request(my_idx, sched_off)

                with concurrent.futures.ThreadPoolExecutor(max_workers=worker_count) as pool:
                    futures = [pool.submit(_closed_loop_worker) for _ in range(worker_count)]
                    for fut in futures:
                        fut.result()
            elif is_open_loop and total_planned > 0:
                run_origin_s = self.watchdog.sync_clock()
                # The origin on the clock that stamps client_send_ns (decision D1): one read,
                # before the first send; pacing below still uses run_origin_s only.
                measurement_origin_ns = time.perf_counter_ns()
                run_origin_raw_s = float(self._clock())
                if lead_gate_pacing:
                    # The origin is placed SEND_LEAD_S ahead, so that the first requests are
                    # prepared before their send times like every later one. Hand-over times
                    # stay "send time minus the lead": run_origin_s + offset, as before.
                    measurement_origin_ns += round(SEND_LEAD_S * 1_000_000_000)
                    run_origin_raw_s += SEND_LEAD_S
                max_pool_workers = max(4, min(total_planned, self.max_outstanding_requests + 4))
                open_futures: list[concurrent.futures.Future[None]] = []
                with concurrent.futures.ThreadPoolExecutor(max_workers=max_pool_workers) as pool:
                    for req_idx in range(total_planned):
                        if abort_event.is_set():
                            break
                        sched_offset_s = (
                            scheduled_offsets_s[req_idx]
                            if req_idx < len(scheduled_offsets_s)
                            else float(req_idx) * 0.01
                        )
                        target_s = run_origin_s + max(0.0, float(sched_offset_s))
                        if lead_gate_pacing:
                            send_at_raw_s = run_origin_raw_s + max(0.0, float(sched_offset_s))
                            gate_objects[req_idx] = SendGate(
                                lambda _t=send_at_raw_s, _i=req_idx: _wait_at_gate(_t, _i)
                            )
                            self._send_gates[(str(run_plan.run_id), req_idx)] = gate_objects[req_idx]
                            # target_s is now the hand-over time: the send time minus the lead
                        if is_fake_clock:
                            with state_lock:
                                now_s = self.watchdog.sync_clock()
                                if target_s > now_s:
                                    self._clock.advance(target_s - now_s)  # type: ignore[attr-defined]
                                    _maybe_sample_fake_clock_telemetry()
                        else:
                            while not abort_event.is_set():
                                now_s = self.watchdog.sync_clock()
                                rem_s = target_s - now_s
                                if rem_s <= 0.0:
                                    break
                                abort_event.wait(timeout=min(0.01, rem_s))
                        if abort_event.is_set():
                            break
                        worker_step_event.clear()
                        started_evt = threading.Event()
                        if lead_gate_pacing:
                            gate_handover_ns[req_idx] = time.perf_counter_ns()
                        fut = pool.submit(_execute_single_request, req_idx, sched_offset_s, started_evt)
                        open_futures.append(fut)
                        started_evt.wait(timeout=0.5)
                        if is_fake_clock:
                            worker_step_event.wait(timeout=0.05)
                    for fut in open_futures:
                        fut.result()
            else:
                for req_idx in range(total_planned):
                    if abort_event.is_set():
                        break
                    sched_offset_s = (
                        scheduled_offsets_s[req_idx]
                        if req_idx < len(scheduled_offsets_s)
                        else float(req_idx) * 0.01
                    )
                    _execute_single_request(req_idx, sched_offset_s)
        finally:
            stop_telemetry.set()
            if telemetry_thread is not None:
                telemetry_thread.join(timeout=1.0)

        def _send_pacing_block(*, aborted: bool) -> dict[str, object]:
            if not lead_gate_pacing:
                return {"mode": SEND_PACING_DISPATCH_AT_TARGET}
            block: dict[str, object] = {
                "mode": SEND_PACING_LEAD_GATE,
                "lead_s": SEND_LEAD_S,
                "coarse_margin_s": SEND_COARSE_MARGIN_S,
                "step_s": SEND_STEP_S,
                "spin_s": SEND_SPIN_S,
                "late_at_gate": int(gate_stats["late_at_gate"]),
                "min_gate_slack_s": gate_stats["min_gate_slack_s"],
            }
            # Final review item 10 (ruling 2026-11-30): aborted_at_gate only in an aborted (early-return)
            # result, so a completed run's block keeps its pre-D4 keys. A non-zero count is never dropped.
            if aborted or int(gate_stats["aborted_at_gate"]):
                block["aborted_at_gate"] = int(gate_stats["aborted_at_gate"])
            return block

        if keyboard_interrupt_holder:
            raise keyboard_interrupt_holder[0]
        if early_return_state:
            # every PARTIAL early return carries observations, so it gets the sidecar too
            early_result = _build_early_return_dict()
            if is_v4_open_loop:
                # ruling 2026-11-30: an aborted run reports its gate counts too (aborted_at_gate)
                early_result["send_pacing"] = _send_pacing_block(aborted=True)
            return _attach_output_text_evidence(early_result, observations, output_texts)

        observations.sort(key=lambda x: int(x.get("request_index", 0)))  # type: ignore[arg-type]
        self.watchdog.check_and_advance("stage_boundary")
        status_str = "COMPLETE" if completed_count >= int(run_plan.completion_target) else "PARTIAL"
        reason_str = "OK" if status_str == "COMPLETE" else "INSUFFICIENT_COMPLETIONS"
        result_dict: dict[str, object] = {
            "run_id": run_plan.run_id,
            "adapter_kind": adapter_kind,
            "status": status_str,
            "reason": reason_str,
            "stop_confirmed": bool(self.watchdog.stop_confirmed),
            "engine_quiescence_confirmed": bool(self.watchdog.engine_quiescence_confirmed),
            "unsafe_unconfirmed_stop": bool(self.watchdog.unsafe_unconfirmed_stop),
            "unconfirmed_stop_reason": self.watchdog.unconfirmed_stop_reason,
            "completed_count": completed_count,
            "attempted_count": attempted_count,
            "cancelled_count": cancelled_count,
            "timed_out_count": timed_out_count,
            "fixed_length_incomplete_count": fixed_length_incomplete_count,
            "usage_missing_count": usage_missing_count,
            "unsent_count": 0,
            "unsent_reason": None,
            "regime_label": regime_label,
            "concurrency_target": concurrency_target,
            "max_in_flight_observed": max_in_flight_observed,
            "e4_phase_zero_verified": e4_phase_zero_verified,
            "observations": observations,
            "budget_usage": self.watchdog.snapshot(),
        }
        if closed_loop_stop is not None:
            result_dict["closed_loop_stop"] = {
                "stopped_by_predicate": bool(stopped_by_predicate),
                "attempt_budget": total_planned,
            }
        if is_v4_open_loop:
            result_dict["measurement_origin_ns"] = measurement_origin_ns
            result_dict["measurement_schedule"] = _raw_evidence.measurement_schedule_evidence(
                scheduled_offsets_s[:total_planned], source=measurement_schedule_source
            )
            result_dict["send_pacing"] = _send_pacing_block(aborted=False)
        with suppress(Exception):
            boot_id_end = read_boot_id()
            self._write_run_artifact(
                run_plan,
                "boot-id.json",
                {
                    "schema_version": "paper1-nvidia-boot-id-v1",
                    "campaign_id": self.campaign_id,
                    "run_id": run_plan.run_id,
                    "boot_id_start": boot_id_start,
                    "boot_id_end": boot_id_end,
                    "same_boot": boot_id_start is not None and boot_id_start == boot_id_end,
                },
            )
        with suppress(Exception):
            cpu_accounting_end = _read_cgroup_cpu_accounting()
            self._write_run_artifact(
                run_plan,
                "cpu-accounting.json",
                {
                    "schema_version": CPU_ACCOUNTING_SCHEMA,
                    "campaign_id": self.campaign_id,
                    "run_id": run_plan.run_id,
                    "diagnostic_only": True,
                    "host_cpu": host_cpu_start,
                    "start": cpu_accounting_start,
                    "end": cpu_accounting_end,
                    "delta": _cpu_accounting_delta(cpu_accounting_start, cpu_accounting_end),
                },
            )
        with suppress(Exception):
            self._write_run_artifact(
                run_plan,
                "generation-params.json",
                {
                    "campaign_id": self.campaign_id,
                    "run_id": run_plan.run_id,
                    **(
                        gen_params_recorder.summary()
                        if gen_params_recorder is not None
                        else {
                            "schema_version": GENERATION_PARAMS_SCHEMA,
                            "diagnostic_only": True,
                            "status": "NOT_CAPTURED",
                            "reason": "BACKEND_WITHOUT_RECORDER",
                            "prompt_text_stored": False,
                        }
                    ),
                },
            )
        with suppress(Exception):
            drain_writer = getattr(self.watchdog, "drain_writer_stats", None)
            writer_stats = drain_writer() if callable(drain_writer) else _empty_writer_stats()
            persist_calls, persist_dropped = self.watchdog.drain_persist_timings()
            gate_rows = _gate_timing_rows()
            h2g = [int(r["handover_to_gate_ns"]) for r in gate_rows if r["handover_to_gate_ns"] is not None]  # type: ignore[call-overload]
            durations = [d for _start, d in persist_calls]
            self._write_run_artifact(
                run_plan,
                "run-timings.json",
                {
                    "schema_version": RUN_TIMINGS_SCHEMA,
                    "campaign_id": self.campaign_id,
                    "run_id": run_plan.run_id,
                    "diagnostic_only": True,
                    "clock": "time.perf_counter_ns",
                    "gate": {
                        "enabled": bool(lead_gate_pacing),
                        "request_count": len(gate_rows),
                        "max_handover_to_gate_ns": max(h2g) if h2g else None,
                        "requests": gate_rows,
                    },
                    "persist": {
                        "call_count": len(persist_calls) + persist_dropped,
                        "recorded_count": len(persist_calls),
                        "dropped_count": persist_dropped,
                        "total_ns": sum(durations),
                        "max_ns": max(durations) if durations else None,
                        "calls": [[start, duration] for start, duration in persist_calls],
                        # v2 (D4 §7): split by write kind, the record's largest age, writer health
                        "by_kind": writer_stats["by_kind"],
                        "record_age_max_ms": writer_stats["record_age_max_ms"],
                        "writes_coalesced": writer_stats["writes_coalesced"],
                        "writer_errors": writer_stats["writer_errors"],
                        "writer_error_first": writer_stats["writer_error_first"],
                        "writer_error_last": writer_stats["writer_error_last"],
                        "writer_dead": writer_stats["writer_dead"],
                    },
                },
            )
        if run_telemetry:
            tel_path = self._write_run_artifact(
                run_plan,
                "telemetry-1s.json",
                {
                    "schema_version": "paper1-nvidia-telemetry-v2",
                    "campaign_id": self.campaign_id,
                    "run_id": run_plan.run_id,
                    "samples": run_telemetry,
                },
            )
            result_dict["telemetry_samples_count"] = len(run_telemetry)
            result_dict["telemetry_artifact_path"] = str(tel_path)
        # Once per run; descriptive only (Gap 5).
        run_client_clock = _raw_evidence.client_clock_descriptor()
        raw_evidence: dict[str, object] = {
            "schema_version": _raw_evidence.RAW_EVIDENCE_SCHEMA,
            "status": "RAW_CAPTURE_MISSING",
            "admission_config": None,
            "client_clock_probe_value": None,
            "client_clock": run_client_clock,
            "run_plan_fields": _request_row_run_plan_fallbacks(run_plan),
            "admission_trace_source_path": None,
            # None when CAPTURED; otherwise why not (see _RAW_EVIDENCE_MISSING_REASONS).
            "missing_reason": "NO_COLLECTOR",
        }
        if segment_mark_error is not None:
            raw_evidence["admission_trace_segment_mark_error"] = segment_mark_error
        raw_evidence_blobs: dict[str, bytes] | None = None
        if self._admission_collector is not None:
            raw_evidence["missing_reason"] = "HOOK_RAISED"
            probe_clock = (
                str(self._client_clock_domain_probe()).strip()
                if self._client_clock_domain_probe is not None
                else None
            )
            req_rows = build_request_rows_from_observations(
                run_plan,
                observations,
                client_clock_domain_id=probe_clock,
            )
            raw_evidence["client_clock_probe_value"] = probe_clock
            collector_exc: Exception | None = None
            try:
                accepts_req_rows = False
                try:
                    col_params = list(inspect.signature(self._admission_collector).parameters.values())
                    accepts_req_rows = len(col_params) >= 2 or any(
                        p.kind is inspect.Parameter.VAR_POSITIONAL for p in col_params
                    )
                except (TypeError, ValueError):
                    accepts_req_rows = False
                if accepts_req_rows:
                    hook_out = self._admission_collector(run_plan.run_id, req_rows)
                else:
                    hook_out = self._admission_collector(run_plan.run_id)
                raw_capture: object = None
                if isinstance(hook_out, tuple) and len(hook_out) == 3:
                    events, admission_cfg, raw_capture = hook_out
                    missing_reason = "MALFORMED_RAW_CAPTURE"
                else:
                    # legacy 2-tuple hook: no raw capture (recorded as RAW_CAPTURE_MISSING)
                    events, admission_cfg = hook_out
                    missing_reason = "HOOK_TWO_TUPLE"
                raw_evidence["missing_reason"] = missing_reason
                raw_evidence["admission_config"] = _admission_config_evidence(admission_cfg)
                raw_evidence_blobs = _record_raw_capture(raw_evidence, raw_capture)
                events, joined, trace_invalid, adm_valid, adm_errors = _join_admission(
                    events, req_rows, admission_cfg
                )
            except ADMISSION_JOIN_EXCEPTIONS as exc:
                collector_exc = exc
                if raw_evidence_blobs is None and hasattr(exc, "raw_capture"):
                    # The production collector read the bytes, then the parse raised
                    # (AdmissionParseError): persist exactly those bytes. The message, and so
                    # admission_errors/admission_valid/status, are unchanged.
                    raw_evidence["missing_reason"] = "MALFORMED_RAW_CAPTURE"
                    exc_cfg = getattr(exc, "admission_config", None)
                    if raw_evidence["admission_config"] is None and exc_cfg is not None:
                        raw_evidence["admission_config"] = _admission_config_evidence(exc_cfg)
                    raw_evidence_blobs = _record_raw_capture(raw_evidence, exc.raw_capture)
                events, joined, trace_invalid, adm_valid, adm_errors = _failed_admission_join(exc)
            if trace_invalid and (
                result_dict.get("status") == "COMPLETE"
                or len(events) > 0
                or collector_exc is not None
            ):
                result_dict["status"] = "FAILED"
                result_dict["reason"] = "ADMISSION_TRACE_INVALID"
            result_dict["admission_joined_count"] = len(joined)
            result_dict["admission_valid"] = adm_valid
            result_dict["admission_errors"] = adm_errors
            result_dict["request_rows"] = [request_row_to_dict(qr) for qr in joined]
        result_dict["raw_evidence"] = raw_evidence
        if raw_evidence_blobs is not None:
            # bytes, never JSON-serialised: the campaign commit pops this key
            result_dict["_raw_evidence_blobs"] = raw_evidence_blobs
        return _attach_output_text_evidence(result_dict, observations, output_texts)



