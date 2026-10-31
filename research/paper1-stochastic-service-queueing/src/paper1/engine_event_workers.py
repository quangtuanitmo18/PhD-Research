"""Bounded, owned, spawned workers for blocking offline evidence operations."""

from __future__ import annotations

import multiprocessing
import os
import pickle
import signal
import time
from collections.abc import Callable
from typing import Any

_CHUNK_BYTES = 256  # Frame + payload stays below POSIX's minimum PIPE_BUF (512).
_MAX_RESULT_BYTES = 4 * 1024 * 1024


def replace_report(source: str, destination: str) -> None:
    """Commit one parent-selected snapshot; no later recovery writer races it."""
    os.replace(source, destination)


def _invoke(connection: Any, function: Callable, args: tuple, kwargs: dict) -> None:
    # Only the supervisor owns interruption/retention policy. terminate() must
    # retain its default behavior so a blocked worker remains killable.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    try:
        result = pickle.dumps((True, function(*args, **kwargs)), protocol=5)
    except BaseException as error:  # noqa: BLE001 - transport only the exception type, never details
        result = pickle.dumps((False, type(error).__name__), protocol=5)
    if len(result) > _MAX_RESULT_BYTES:
        result = pickle.dumps((False, "WorkerResultTooLarge"), protocol=5)
    try:
        # Small messages avoid an unbounded recv after poll observes only a
        # frame header. Results are from this exact owned child, not a file.
        for offset in range(0, len(result), _CHUNK_BYTES):
            connection.send_bytes(result[offset:offset + _CHUNK_BYTES])
        connection.send_bytes(b"")
    finally:
        connection.close()


def run_owned(
    function: Callable,
    args: tuple,
    kwargs: dict,
    *,
    deadline: float,
    clock: Callable[[], float] = time.monotonic,
    cancelled: Callable[[], bool] | None = None,
) -> Any:
    """Run offline work with one absolute deadline, including owned cleanup.

    No worker may launch a server/client/model: those remain parent-owned.
    Evidence results are provisional; only replace_report may publish the
    parent's selected canonical snapshot. Cancellation is parent-side only.
    """
    remaining = deadline - clock()
    if remaining <= 0:
        raise TimeoutError("total_timeout")
    if cancelled is not None and cancelled():
        raise InterruptedError("interrupted")
    # Independently enforce elapsed time even with an injected/stalled clock.
    wall_deadline = time.monotonic() + remaining
    context = multiprocessing.get_context("spawn")
    reader, writer = context.Pipe(duplex=False)
    process = context.Process(target=_invoke, args=(writer, function, args, kwargs), daemon=True)
    started = False

    def left() -> float:
        return min(deadline - clock(), wall_deadline - time.monotonic())

    try:
        process.start()
        started = True
        writer.close()
        data = bytearray()
        while left() > 0.15:  # Reserve bounded terminate/kill/reap time.
            if cancelled is not None and cancelled():
                raise InterruptedError("interrupted")
            if reader.poll(min(0.02, max(0.0, left() - 0.15))):
                try:
                    chunk = reader.recv_bytes(_CHUNK_BYTES)
                except EOFError as error:
                    raise RuntimeError("owned_worker_failed") from error
                if not chunk:
                    process.join(timeout=max(0.0, left() - 0.1))
                    if process.is_alive() or left() <= 0:
                        raise TimeoutError("total_timeout")
                    if cancelled is not None and cancelled():
                        raise InterruptedError("interrupted")
                    success, value = pickle.loads(data)  # Exact owned child only, never a file.
                    if not success:
                        raise RuntimeError("owned_worker_failed")
                    return value
                data.extend(chunk)
                if len(data) > _MAX_RESULT_BYTES:
                    raise RuntimeError("owned_worker_result_too_large")
            elif not process.is_alive():
                raise RuntimeError("owned_worker_failed")
        raise TimeoutError("total_timeout")
    finally:
        writer.close()
        reader.close()
        if started:
            if process.is_alive():
                process.terminate()
                process.join(timeout=min(0.05, max(0.0, left())))
            if process.is_alive():
                process.kill()
                process.join(timeout=max(0.0, left()))
            if not process.is_alive():
                process.close()
