"""R3 sweep of the production send paths (D4 erratum 2026-11-30 §2; signed note 2026-11-28 R-D4.1).

``SendPathSweep`` runs any production path with a send under the ``BlockingCallTracer`` and finds, from
what happened at run time (not from reading the code):

- **window calls**: wrapped calls on a thread that carries a request, between the request's hand-over
  or claim and its send stamp. A request is carried by the thread that sends it, the threads that
  started that thread for it (``threading.Thread.start``), and the thread that submitted the task the
  chain runs in (``ThreadPoolExecutor.submit``). On a carrier the window opens at the latest of: the
  carrier's start, the start of its task, the completion of the previous request it carried (for the
  closed loop this is "from a slot's completion to its next send"). On the submitter it opens at the
  submit. For a closed-loop request (its task is ``_closed_loop_worker``) the sending thread's work after
  the completion also counts (the slot waits for it before its next claim).
- **lock calls**: wrapped calls made while the calling thread held a lock created by ``paper1`` code
  during the sweep. Such a call is a finding when a carrier thread waited on that lock inside one of its
  windows (R-D4.1: "no wait on a lock that any thread can hold across such a call"); otherwise it is
  listed as off the send path.

Intended waits (R-D4.1 §2.1) are not findings: the send gate's sleep (``wait_until_send_time``) and a
dispatcher's pacing sleep until a scheduled send time (``dispatch_scheduled_requests``). Waits on events
(``abort_event.wait``) are not wrapped calls at all.

Sends are recorded by wrapping the fake engine's ``generate`` (``watch_backend``): the send stamp is the
result's ``client_send_ns`` (the gate stamp, ``stamp_send``) and the completion its ``client_received_ns``,
both ``time.perf_counter_ns()``, the tracer's clock.

Closed-loop refill (``analyse(refill=True)``, review round 2 item 3): when a dispatcher refills a slot after
harvesting a completion (the closed-loop warm-up of ``run_warmup``), its window opens at the latest
completion of the analysed sends before the submit, not at the submit.

Locks: while the sweep is active, ``threading.Lock()`` and ``threading.RLock()`` called from a ``paper1``
module return a tracked re-entrant lock named after its creation site (module.function:line), which keeps
the set of tracked locks each thread holds. Module-level locks of loaded ``paper1`` modules (created at
import, before the sweep) are swapped for tracked locks named ``module.ATTRIBUTE`` and restored on exit
(review round 2 item 5). A lock held in an instance created before the sweep starts is not tracked.
"""

from __future__ import annotations

import _thread
import concurrent.futures
import sys
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Self

from tests.d4_tracer import BlockingCallTracer, TraceEvent

INTENDED_WAITS = (
    ("time.sleep", "wait_until_send_time"),  # the send gate's wait (R-D4.1 §2.1)
    ("time.sleep", "dispatch_scheduled_requests"),  # a dispatcher's pacing until the scheduled send
)
CLOSED_LOOP_TASKS = frozenset({"_closed_loop_worker"})
_LOCK_TYPES = (type(_thread.allocate_lock()), type(_thread.RLock()))


def _is_intended_wait(event: TraceEvent) -> bool:
    return any(event.call == call and event.stack and event.stack[0] == where for call, where in INTENDED_WAITS)


# ---- tracked locks ---------------------------------------------------------------------------------


_HELD = threading.local()


def _held_map() -> dict[str, Any]:
    held = getattr(_HELD, "locks", None)
    if held is None:
        held = _HELD.locks = {}
    return held


class _TrackedLock(threading._PyRLock):  # type: ignore[misc,name-defined]
    """A re-entrant lock that knows its creation site and records each outer acquisition attempt."""

    def __init__(self, name: str, sink: list[tuple[str, int, int]]) -> None:
        super().__init__()
        self.name = name
        self._sink = sink

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        outer = not self._is_owned()
        if outer:
            self._sink.append((self.name, threading.get_ident(), time.perf_counter_ns()))
        ok = super().acquire(blocking, timeout)
        if ok and outer:
            _held_map()[self.name] = self
        return ok

    __enter__ = acquire

    def release(self) -> None:
        last = self._count == 1
        super().release()
        if last:
            _held_map().pop(self.name, None)

    def __exit__(self, *exc: object) -> None:
        self.release()


# ---- records ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Send:
    request_id: str
    thread_id: int
    send_ns: int
    recv_ns: int | None


@dataclass
class _Task:
    name: str
    submitter: int
    submit_ns: int
    thread_id: int | None = None
    start_ns: int | None = None
    end_ns: int | None = None


@dataclass(frozen=True)
class _Spawn:
    parent: int
    child: int
    t_ns: int


@dataclass
class SweepResult:
    path: str
    sends: int
    windows_checked: int
    window_calls: list[TraceEvent] = field(default_factory=list)
    lock_calls: list[tuple[TraceEvent, str]] = field(default_factory=list)  # (event, lock) on the send path
    offpath_lock_calls: list[tuple[TraceEvent, str]] = field(default_factory=list)
    send_path_locks: tuple[str, ...] = ()

    @property
    def verdict(self) -> str:
        return "PASS" if not self.window_calls and not self.lock_calls else "FAIL"

    def describe(self, limit: int = 12) -> dict[str, Any]:
        def row(e: TraceEvent, lock: str | None = None) -> str:
            held = lock or ",".join(e.held_locks) or "-"
            return f"{e.thread_name} {e.call} lock={held} via {'<'.join(e.stack[:6])}"

        return {
            "path": self.path, "sends": self.sends, "windows_checked": self.windows_checked,
            "window_calls": [row(e) for e in self.window_calls[:limit]],
            "lock_calls": [row(e, lk) for e, lk in self.lock_calls[:limit]],
            "offpath_lock_calls": sorted({row(e, lk) for e, lk in self.offpath_lock_calls})[:limit],
            "send_path_locks": list(self.send_path_locks), "verdict": self.verdict,
        }


# ---- the sweep -------------------------------------------------------------------------------------


class SendPathSweep:
    """Context manager: tracer, tracked locks, task/thread/send records for one production path."""

    def __init__(self) -> None:
        self.lock_attempts: list[tuple[str, int, int]] = []
        self.tracer = BlockingCallTracer(lambda: list(_held_map().items()))
        self.sends: list[Send] = []
        self.tasks: list[_Task] = []
        self.spawns: list[_Spawn] = []
        self.thread_ends: dict[int, list[int]] = defaultdict(list)
        self.start_ns = 0
        self._restore: list[tuple[Any, str, Any]] = []
        self._backends: list[tuple[Any, Any]] = []

    # -- recording -----------------------------------------------------------------------------------

    def watch_backend(self, backend: Any) -> Any:
        """Record every send of ``backend`` (its ``generate`` is wrapped on the instance)."""
        real = backend.generate
        sends = self.sends

        async def generate(spec: Any) -> Any:
            result = await real(spec)
            recv = getattr(result, "client_received_ns", None)
            sends.append(Send(str(spec.request_id), threading.get_ident(), int(result.client_send_ns),
                              int(recv) if recv is not None else None))
            return result

        backend.generate = generate
        self._backends.append((backend, real))
        return backend

    def _patch(self, owner: Any, attr: str, value: Any) -> None:
        self._restore.append((owner, attr, owner.__dict__.get(attr) if isinstance(owner, type) else getattr(owner, attr)))
        setattr(owner, attr, value)

    def __enter__(self) -> Self:
        """Install every patch; if any step fails, undo what was installed and re-raise (round 3)."""
        try:
            self._install()
        except BaseException:
            self._uninstall()
            raise
        return self

    def __exit__(self, *exc: object) -> None:
        self._uninstall()

    def _uninstall(self) -> None:
        """Undo every patch, the tracer's included, even if one step raises (the first error is re-raised)."""
        try:
            self.tracer.__exit__(None, None, None)  # restores what it installed; a no-op when nothing is
        finally:
            while self._restore:
                owner, attr, original = self._restore.pop()
                setattr(owner, attr, original)
            while self._backends:
                backend, real = self._backends.pop()
                backend.generate = real

    def _install(self) -> None:
        self.start_ns = time.perf_counter_ns()
        sweep = self
        real_lock, real_rlock = threading.Lock, threading.RLock

        def factory(original: Callable[..., Any]) -> Callable[..., Any]:
            def make(*args: Any, **kwargs: Any) -> Any:
                frame = sys._getframe(1)
                module = str(frame.f_globals.get("__name__", ""))
                if module.startswith("paper1"):
                    name = f"{module.rsplit('.', 1)[-1]}.{frame.f_code.co_name}:{frame.f_lineno}"
                    return _TrackedLock(name, sweep.lock_attempts)
                return original(*args, **kwargs)

            return make

        self._patch(threading, "Lock", factory(real_lock))
        self._patch(threading, "RLock", factory(real_rlock))
        for module_name, module in list(sys.modules.items()):
            if not module_name.startswith("paper1") or module is None:
                continue
            for attr, value in list(vars(module).items()):
                if type(value) in _LOCK_TYPES:
                    self._patch(module, attr, _TrackedLock(f"{module_name.rsplit('.', 1)[-1]}.{attr}",
                                                           self.lock_attempts))

        real_submit = concurrent.futures.ThreadPoolExecutor.submit

        def submit(pool: Any, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Any:
            task = _Task(getattr(fn, "__name__", repr(fn)), threading.get_ident(), time.perf_counter_ns())
            sweep.tasks.append(task)

            def run_task(*a: Any, **k: Any) -> Any:
                task.thread_id, task.start_ns = threading.get_ident(), time.perf_counter_ns()
                try:
                    return fn(*a, **k)
                finally:
                    task.end_ns = time.perf_counter_ns()

            return real_submit(pool, run_task, *args, **kwargs)

        self._patch(concurrent.futures.ThreadPoolExecutor, "submit", submit)

        real_start = threading.Thread.start

        def start(thread: threading.Thread) -> None:
            parent, t_ns = threading.get_ident(), time.perf_counter_ns()
            real_run = thread.run

            def run() -> None:
                try:
                    real_run()
                finally:
                    sweep.thread_ends[threading.get_ident()].append(time.perf_counter_ns())

            thread.run = run  # type: ignore[method-assign]
            real_start(thread)
            if thread.ident is not None:
                sweep.spawns.append(_Spawn(parent, thread.ident, t_ns))

        self._patch(threading.Thread, "start", start)
        self.tracer.__enter__()

    # -- analysis ------------------------------------------------------------------------------------

    def _active_task(self, thread_id: int, t_ns: int) -> _Task | None:
        best = None
        for task in self.tasks:
            if task.thread_id == thread_id and task.start_ns is not None and task.start_ns <= t_ns and (
                task.end_ns is None or task.end_ns >= t_ns
            ) and (best is None or task.start_ns > best.start_ns):
                best = task
        return best

    def _spawn_of(self, thread_id: int, t_ns: int) -> _Spawn | None:
        found = [s for s in self.spawns if s.child == thread_id and s.t_ns <= t_ns]
        return max(found, key=lambda s: s.t_ns) if found else None

    def _chain(self, send: Send) -> tuple[list[tuple[int, int | None]], tuple[int, int] | None, str | None]:
        """Carriers ``(thread, floor)`` from the sending thread up, the submitter ``(thread, submit_ns)``
        and the task's name. ``floor`` is the carrier's own start (spawn or task start) or None."""
        carriers: list[tuple[int, int | None]] = []
        thread: int | None = send.thread_id
        seen: set[int] = set()
        while thread is not None and thread not in seen:
            seen.add(thread)
            task = self._active_task(thread, send.send_ns)
            spawn = self._spawn_of(thread, send.send_ns)
            floor = max([v for v in (task.start_ns if task else None, spawn.t_ns if spawn else None) if v is not None],
                        default=None)
            carriers.append((thread, floor))
            if task is not None:
                return carriers, (task.submitter, task.submit_ns), task.name
            thread = spawn.parent if spawn is not None else None
        return carriers, None, None

    def analyse(self, path: str, *, sends: Iterable[Send] | None = None, refill: bool = False) -> SweepResult:
        chosen = sorted(self.sends if sends is None else sends, key=lambda s: s.send_ns)
        chains = {id(s): self._chain(s) for s in chosen}
        all_chains = {id(s): self._chain(s) for s in self.sends}
        # completions carried by each thread (any send of the sweep, not only the chosen ones)
        recvs: dict[int, list[int]] = defaultdict(list)
        for s in self.sends:
            if s.recv_ns is not None:
                for thread, _floor in all_chains[id(s)][0]:
                    recvs[thread].append(s.recv_ns)
        events = [e for e in self.tracer.snapshot() if not _is_intended_wait(e)]
        by_thread: dict[int, list[TraceEvent]] = defaultdict(list)
        for e in events:
            by_thread[e.thread_id].append(e)
        windows: list[tuple[int, int, int]] = []  # (thread, start_ns, end_ns)
        for s in chosen:
            carriers, submitter, task_name = chains[id(s)]
            for thread, floor in carriers:
                prior = [r for r in recvs[thread] if r < s.send_ns]
                start = max([v for v in (floor, max(prior, default=None)) if v is not None], default=self.start_ns)
                windows.append((thread, start, s.send_ns))
            if submitter is not None:
                start = submitter[1]
                if refill:  # the dispatcher refills after a harvested completion: from that completion
                    start = max((c.recv_ns for c in chosen if c.recv_ns is not None and c.recv_ns < start),
                                default=start)
                windows.append((submitter[0], start, s.send_ns))
            if task_name in CLOSED_LOOP_TASKS and s.recv_ns is not None:
                ends = [t for t in self.thread_ends.get(s.thread_id, []) if t >= s.recv_ns]
                windows.append((s.thread_id, s.recv_ns, min(ends) if ends else s.recv_ns))
        found: dict[int, TraceEvent] = {}
        for thread, start, end in windows:
            for e in by_thread.get(thread, []):
                if start <= e.t_ns <= end:
                    found[id(e)] = e
        window_calls = sorted(found.values(), key=lambda e: e.t_ns)
        # locks a carrier waited on inside one of its windows
        win_by_thread: dict[int, list[tuple[int, int]]] = defaultdict(list)
        for thread, start, end in windows:
            win_by_thread[thread].append((start, end))
        path_locks = {
            name for name, thread, t_ns in self.lock_attempts
            if any(a <= t_ns <= b for a, b in win_by_thread.get(thread, []))
        }
        lock_calls: list[tuple[TraceEvent, str]] = []
        offpath: list[tuple[TraceEvent, str]] = []
        for e in events:
            for lock in e.held_locks:
                (lock_calls if lock in path_locks else offpath).append((e, lock))
        return SweepResult(path=path, sends=len(chosen), windows_checked=len(windows), window_calls=window_calls,
                           lock_calls=lock_calls, offpath_lock_calls=offpath,
                           send_path_locks=tuple(sorted(path_locks)))
