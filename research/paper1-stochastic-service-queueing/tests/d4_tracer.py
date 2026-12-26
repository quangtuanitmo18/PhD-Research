"""Blocking-call tracer for the D4 request-path tests (signed note 2026-11-28, T-D4.2).

``BlockingCallTracer`` is a context manager. While active it wraps the calls R-D4.1 counts as
blocking and records one ``TraceEvent`` per call: thread, ``time.perf_counter_ns()`` at the call,
the call's name, and which of the watched locks the calling thread held (``RLock._is_owned()``).

Wrapped: ``builtins.open``, ``os.open``, ``os.replace``, ``os.rename``, ``pathlib.Path.write_text``,
``Path.read_text``, ``Path.open``, ``subprocess.Popen.__init__``, ``time.sleep``,
``socket.socket.connect``, file-system metadata calls (``os.stat``, ``os.lstat``,
``os.path.realpath``; writer review finding, Task 2), and ``os.fsync``, ``os.unlink``, ``os.remove``,
``os.mkdir``, ``os.makedirs``, ``os.listdir``, ``os.scandir`` (Task 3 review, M1).

A call made inside another wrapped call (``Path.write_text`` -> ``Path.open``) is recorded once, as
the outer call. The tracer itself does no I/O: the call stack is read from frames (``sys._getframe``),
never through ``traceback``/``linecache``.
"""

from __future__ import annotations

import builtins
import os
import pathlib
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Self

_STACK_DEPTH = 40  # frames kept per event (function names only)

_INHERITED = object()

LockSource = Callable[[], Iterable[tuple[str, Any]]]


@dataclass(frozen=True)
class TraceEvent:
    thread_name: str
    thread_id: int
    t_ns: int
    call: str
    held_locks: tuple[str, ...]
    stack: tuple[str, ...]  # innermost first: function names of the caller's frames

    def in_function(self, name: str) -> bool:
        return name in self.stack


class BlockingCallTracer:
    """Record every wrapped blocking call made while the context is active.

    ``locks`` returns ``(name, lock)`` pairs to check on each call; a lock is reported held when
    ``lock._is_owned()`` is true in the calling thread. ``None`` entries are skipped, so a source
    may return locks that do not exist yet.
    """

    def __init__(self, locks: LockSource | None = None) -> None:
        self._locks = locks
        self._tls = threading.local()
        self._events_lock = threading.Lock()
        self.events: list[TraceEvent] = []
        self._restore: list[tuple[Any, str, Any]] = []

    # -- recording -------------------------------------------------------------------------------

    def held_locks_now(self) -> tuple[str, ...]:
        """The watched locks the calling thread holds now (the check each recorded call gets)."""
        return self._held()

    def _held(self) -> tuple[str, ...]:
        if self._locks is None:
            return ()
        held: list[str] = []
        try:
            for name, lock in self._locks():
                is_owned = getattr(lock, "_is_owned", None)
                if callable(is_owned) and is_owned():
                    held.append(name)
        except Exception:  # noqa: BLE001 - a lock source must never break the traced code
            held.append("<lock-source-error>")
        return tuple(held)

    def _record(self, call: str) -> None:
        frame = sys._getframe(2)  # the caller of the wrapper
        names: list[str] = []
        while frame is not None and len(names) < _STACK_DEPTH:
            names.append(frame.f_code.co_name)
            frame = frame.f_back
        thread = threading.current_thread()
        event = TraceEvent(
            thread_name=thread.name,
            thread_id=threading.get_ident(),
            t_ns=time.perf_counter_ns(),
            call=call,
            held_locks=self._held(),
            stack=tuple(names),
        )
        with self._events_lock:
            self.events.append(event)

    def _wrap(self, call: str, original: Callable[..., Any]) -> Callable[..., Any]:
        tracer = self

        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if getattr(tracer._tls, "busy", False):
                return original(*args, **kwargs)
            tracer._tls.busy = True
            try:
                tracer._record(call)
                return original(*args, **kwargs)
            finally:
                tracer._tls.busy = False

        wrapper.__name__ = getattr(original, "__name__", call)
        wrapper.__qualname__ = getattr(original, "__qualname__", call)
        wrapper.__doc__ = getattr(original, "__doc__", None)
        return wrapper

    # -- context ---------------------------------------------------------------------------------

    def _targets(self) -> list[tuple[Any, str, str]]:
        return [
            (builtins, "open", "builtins.open"),
            (os, "open", "os.open"),
            (os, "replace", "os.replace"),
            (os, "rename", "os.rename"),
            (os, "stat", "os.stat"),
            (os, "lstat", "os.lstat"),
            (os.path, "realpath", "os.path.realpath"),
            (os, "fsync", "os.fsync"),
            (os, "unlink", "os.unlink"),
            (os, "remove", "os.remove"),
            (os, "mkdir", "os.mkdir"),
            (os, "makedirs", "os.makedirs"),
            (os, "listdir", "os.listdir"),
            (os, "scandir", "os.scandir"),
            (pathlib.Path, "write_text", "Path.write_text"),
            (pathlib.Path, "read_text", "Path.read_text"),
            (pathlib.Path, "open", "Path.open"),
            (subprocess.Popen, "__init__", "subprocess.Popen"),
            (time, "sleep", "time.sleep"),
            (socket.socket, "connect", "socket.connect"),
        ]

    def __enter__(self) -> Self:
        for owner, attr, call in self._targets():
            # a class attribute may be inherited (socket.socket.connect comes from _socket.socket):
            # then the wrapper is set on the class and deleted again on exit
            original = owner.__dict__.get(attr, _INHERITED) if isinstance(owner, type) else getattr(owner, attr)
            self._restore.append((owner, attr, original))
            setattr(owner, attr, self._wrap(call, getattr(owner, attr)))
        return self

    def __exit__(self, *exc: object) -> None:
        while self._restore:
            owner, attr, original = self._restore.pop()
            if original is _INHERITED:
                delattr(owner, attr)
            else:
                setattr(owner, attr, original)

    # -- queries ---------------------------------------------------------------------------------

    def snapshot(self) -> list[TraceEvent]:
        with self._events_lock:
            return list(self.events)

    def under_locks(self, *, start_ns: int | None = None, end_ns: int | None = None) -> list[TraceEvent]:
        """Events whose thread held a watched lock, optionally within [start_ns, end_ns]."""
        return [
            e for e in self.snapshot()
            if e.held_locks
            and (start_ns is None or e.t_ns >= start_ns)
            and (end_ns is None or e.t_ns <= end_ns)
        ]
