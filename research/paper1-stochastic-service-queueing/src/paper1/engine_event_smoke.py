"""Bounded engineering client collection, without event qualification/publication.

Timeout/cancellation drains reuse the pilot contract: a backend which ignores
cancellation can outlive these budgets. Only the external launcher's hard ceiling
can end such a process; its unresolved staging ledger is incomplete evidence, not
fabricated successful/timed request rows. This module never starts a server.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import stat
import uuid
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from time import monotonic

from paper1 import pilot
from paper1.backends import BackendResult, InferenceBackend
from paper1.engine_event_workload import SmokeAttempt, _workload_cell_id
from paper1.records import GenerationMode, RequestRecord, RequestStatus
from paper1.runner import run_open_loop
from paper1.workload import ScheduledRequest

_OFFERED_STATE = "client_outstanding_at_dispatch_not_engine_admission"


@dataclass(frozen=True, slots=True)
class SmokeCollection:
    rows: tuple[RequestRecord, ...]
    response_ids: dict[str, str]
    completed_order: tuple[str, ...]
    stop_reasons: tuple[str, ...]
    undispatched_ids: tuple[str, ...]
    started_at: datetime
    finished_at: datetime


class _Staging:
    """Publish exclusive records behind a durable, fail-closed pending barrier."""

    def __init__(self, path: Path):
        path.mkdir(parents=True, exist_ok=True)
        self.fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)

    def write(self, name: str, value: object) -> None:
        raw = (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
               + "\n").encode("utf-8")
        # Do not add a barrier to an already committed/pre-existing record.
        try:
            os.stat(name, dir_fd=self.fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError(f"staging destination already exists: {name}")
        barrier = f".{name}.pending"
        barrier_fd = os.open(
            barrier, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
            dir_fd=self.fd,
        )
        try:
            barrier_identity = os.fstat(barrier_fd)
            # Empty by design: no prompt, content or other request data.
            os.fsync(barrier_fd)
        finally:
            os.close(barrier_fd)
        os.fsync(self.fd)

        temporary = f".{name}.{uuid.uuid4().hex}.tmp"
        fd = os.open(
            temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
            dir_fd=self.fd,
        )
        with os.fdopen(fd, "wb") as handle:
            identity = os.fstat(handle.fileno())
            published = False
            try:
                if handle.write(raw) != len(raw):
                    raise OSError("incomplete staging record write")
                handle.flush()
                os.fsync(handle.fileno())
                # A same-directory hard link atomically publishes a fully
                # written inode and fails rather than replacing any destination.
                os.link(
                    temporary, name, src_dir_fd=self.fd, dst_dir_fd=self.fd,
                    follow_symlinks=False,
                )
                published = True
                os.fsync(self.fd)
                self._unlink_owned(temporary, identity)
            except BaseException:
                if published:
                    try:
                        self._unlink_owned(name, identity)
                    except OSError:
                        # A filesystem failure may also prevent rollback. The
                        # already-durable barrier, not more writes/truncation,
                        # keeps even complete leftover JSON out of evidence.
                        pass
                raise
            finally:
                self._unlink_owned(temporary, identity)
        # Commit is the last operation: all record I/O/cleanup/close has
        # succeeded. No fallible operation follows removal of our barrier.
        # Power loss may resurrect the marker; that is conservative rejection,
        # never acceptance of a failed or partly published record.
        if not self._unlink_owned(barrier, barrier_identity):
            raise OSError("pending publication barrier changed during publication")

    def _unlink_owned(self, name: str, identity: os.stat_result) -> bool:
        try:
            current = os.stat(name, dir_fd=self.fd, follow_symlinks=False)
        except FileNotFoundError:
            return False
        if (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino):
            os.unlink(name, dir_fd=self.fd)
            return True
        return False

    def close(self) -> None:
        os.close(self.fd)


def read_staging_record(staging_dir: Path, name: str) -> dict[str, object]:
    """Read only committed client staging evidence, without following symlinks.

    Tasks 6/7 and recovery must use this boundary, not direct JSON parsing.
    A pending barrier always rejects a record, even if its JSON is complete.
    Removing a retained barrier to accept/retry failed evidence is not recovery.
    """
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\.json", name, re.ASCII):
        raise ValueError("staging record name must be one safe JSON filename")
    directory_fd = os.open(staging_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)

    def check_barrier() -> None:
        try:
            os.stat(f".{name}.pending", dir_fd=directory_fd, follow_symlinks=False)
        except FileNotFoundError:
            return
        raise ValueError("staging record has a pending publication barrier")

    try:
        check_barrier()
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise ValueError("staging record must be a regular file")
            value = json.load(handle)
        check_barrier()
        if not isinstance(value, dict):
            raise TypeError("staging record must be a JSON object")
        return value
    finally:
        os.close(directory_fd)


def _attempt_metadata(attempt: SmokeAttempt) -> dict[str, object]:
    return {
        "request_id": attempt.spec.request_id,
        "phase": attempt.phase,
        "family": attempt.family,
        "group_index": attempt.group_index,
        "sequence_index": attempt.sequence_index,
        "workload_cell_id": attempt.workload_cell_id,
        "prompt_sha256": attempt.prompt_sha256,
        "expected_input_tokens": attempt.spec.expected_input_tokens,
        "output_tokens_max": attempt.spec.output_tokens_max,
        "generation_mode": attempt.spec.generation_mode.value,
        "temperature": attempt.spec.temperature,
        "deadline_ms": attempt.spec.deadline_ms,
    }


def _validate_plan(plan: Sequence[SmokeAttempt], seed: int) -> None:
    if Counter(a.phase for a in plan) != {"SETUP": 4, "SEQUENTIAL": 12, "BURST": 12}:
        raise ValueError("unexpected engine-event smoke inventory")
    if len({a.spec.request_id for a in plan}) != 28 or len({a.prompt_sha256 for a in plan}) != 28:
        raise ValueError("smoke IDs and prompt hashes must be distinct")
    for index, a in enumerate(plan):
        spec = a.spec
        phase = "SETUP" if index < 4 else "SEQUENTIAL" if index < 16 else "BURST"
        if spec.request_id != f"mei-v1-seed-{seed}-{phase.lower()}-{index:02d}":
            raise ValueError("attempt identity does not match the inventory seed/phase/order")
        if a.workload_cell_id != _workload_cell_id(spec.expected_input_tokens, a.family):
            raise ValueError("workload cell does not match the attempt condition")
        if (
            not re.fullmatch(r"mei-v1-[A-Za-z0-9._-]{1,121}", spec.request_id, re.ASCII)
            or a.sequence_index != index or a.group_index != index // 4
            or a.phase != phase
            or hashlib.sha256(spec.prompt.encode("utf-8")).hexdigest() != a.prompt_sha256
            or spec.output_tokens_max != 32 or spec.deadline_ms != 60000
            or spec.generation_mode is not GenerationMode.NATURAL_EOS or spec.temperature != 0
        ):
            raise ValueError("invalid frozen smoke attempt")
    for offset in range(0, 28, 4):
        block = plan[offset:offset + 4]
        if {(a.spec.expected_input_tokens, a.family) for a in block} != {
            (64, "SUMMARIZE_NOTES"), (64, "LIST_PROPERTIES"),
            (256, "SUMMARIZE_NOTES"), (256, "LIST_PROPERTIES"),
        } or any(a.family == b.family for a, b in pairwise(block)):
            raise ValueError("smoke blocks must balance and interleave all four conditions")


def _consume_cancellation() -> None:
    task = asyncio.current_task()
    if task is not None:
        while task.cancelling():
            task.uncancel()


def _token_error(row: RequestRecord) -> str | None:
    if row.output_tokens_actual is not None and row.output_tokens_actual > row.output_tokens_max:
        return "output_token_mismatch"
    if row.input_tokens is not None and row.input_tokens != row.expected_input_tokens:
        return "input_token_mismatch"
    if row.request_status is RequestStatus.COMPLETED and (
        row.input_tokens is None or row.output_tokens_actual is None
    ):
        return "completed_usage_missing"
    return None


async def collect_event_smoke(
    plan: Sequence[SmokeAttempt],
    backend: InferenceBackend,
    *,
    run_id: str,
    seed: int,
    staging_dir: Path,
    response_ids: Mapping[str, str],
    stop_requested: Callable[[], bool],
    clock: Callable[[], float] = monotonic,
    request_timeout_s: float = 120.0,
    phase_timeout_s: float = 600.0,
) -> SmokeCollection:
    """Collect 4 setup + 24 smoke attempts, never retrying/replacing an attempt.

    Rows retain plan/dispatch order; ``completed_order`` is observed wrapper-done
    callback order, used for the three-failure stop. A run-local observer owns the
    supplied mapping and stop flag; no private backend/client attributes are read.
    Injected clocks/budgets support tests; budgets may only shorten real limits.
    Per-attempt records are saved immediately; the caller must explicitly invoke
    ``serialize_collection`` after return to distinguish final from killed runs.
    """
    plan = tuple(plan)
    if not run_id.strip() or type(seed) is not int or seed < 0:
        raise ValueError("run_id and non-negative integer seed are required")
    _validate_plan(plan, seed)
    for value, maximum in ((request_timeout_s, 120), (phase_timeout_s, 600)):
        if type(value) not in (float, int) or not math.isfinite(value) or not 0 < value <= maximum:
            raise ValueError("timeout budget must be positive and cannot exceed the real limit")

    staging = _Staging(staging_dir)
    started_at = datetime.now(UTC)
    reasons: list[str] = []
    dispatched: set[str] = set()
    rows: dict[str, RequestRecord] = {}
    completed: list[str] = []
    queue: asyncio.Queue[asyncio.Task[RequestRecord | None]] = asyncio.Queue()
    pending: set[asyncio.Task[RequestRecord | None]] = set()
    cancel_sent: set[asyncio.Task[RequestRecord | None]] = set()
    outstanding = 0
    failures = 0

    def stop(reason: str) -> None:
        if reason not in reasons:
            reasons.append(reason)

    def check_stop() -> None:
        if not reasons:
            if stop_requested():
                stop("stop_requested")
            elif clock() - origin >= phase_timeout_s:
                stop("phase_time_limit")
        if reasons:
            for task in pending - cancel_sent:
                if not task.done():
                    task.cancel()
                    cancel_sent.add(task)

    async def attempt(item: SmokeAttempt) -> RequestRecord | None:
        nonlocal outstanding
        if stop_requested():
            stop("stop_requested")
        remaining = phase_timeout_s - (clock() - origin)
        if reasons or remaining <= 0:
            if remaining <= 0:
                stop("phase_time_limit")
            return None
        offered = outstanding + 1
        try:
            staging.write(f"dispatch-{item.spec.request_id}.json", {
                **_attempt_metadata(item), "run_id": run_id, "seed": seed,
                "dispatched_at": datetime.now(UTC).isoformat(),
                "offered_concurrency": offered, "offered_concurrency_semantics": _OFFERED_STATE,
            })
        except OSError:
            stop("staging_write_failed")
            return None
        dispatched.add(item.spec.request_id)
        outstanding += 1
        try:
            result = await pilot._generate_with_timeout(
                backend, item.spec, min(request_timeout_s, remaining),
            )
        finally:
            outstanding -= 1
        if isinstance(result, BackendResult):
            if result.error_type == "ResponseIdBridgeError":
                stop("response_id_bridge_failure")
            result = replace(result, raw_metrics={})
            if (
                result.request_status is RequestStatus.COMPLETED
                and result.output_tokens_actual is not None
                and result.output_tokens_actual > item.spec.output_tokens_max
            ):
                result = replace(
                    result, request_status=RequestStatus.FAILED, censored=True,
                    error_type="EngineEventOutputTokenMismatch",
                )
        normalization = asyncio.create_task(run_open_loop(
            [ScheduledRequest(item.spec, 0.0)], pilot._OneResultBackend(result),
            run_id, seed, workload_cell_id=item.workload_cell_id,
        ))
        while True:
            try:
                normalized = await asyncio.shield(normalization)
                return normalized[0].model_copy(update={"offered_concurrency": offered})
            except asyncio.CancelledError:
                if not reasons:
                    stop("user_cancellation")
                _consume_cancellation()

    try:
        # All exact prompt hashes/order are durable before the first dispatch;
        # neither prompt text nor generated content enters client staging.
        staging.write("workload.json", {
            "workload_version": "mei-v1", "run_id": run_id, "seed": seed,
            "started_at": started_at.isoformat(),
            "request_timeout_s": request_timeout_s, "phase_timeout_s": phase_timeout_s,
            "offered_concurrency_semantics": _OFFERED_STATE,
            "setup_is_stability_evidence": False,
            "attempts": [_attempt_metadata(item) for item in plan],
        })
        origin = clock()
        index = 0
        while index < len(plan):
            check_stop()
            if reasons:
                break
            size = 4 if plan[index].phase == "BURST" else 1
            for item in plan[index:index + size]:
                task = asyncio.create_task(attempt(item))
                pending.add(task)
                task.add_done_callback(queue.put_nowait)
            index += size
            # Do not start the next singleton/group until every wrapper drains.
            while pending:
                try:
                    check_stop()
                    task = await asyncio.wait_for(queue.get(), timeout=0.01)
                except TimeoutError:
                    continue
                except asyncio.CancelledError:
                    _consume_cancellation()
                    stop("user_cancellation")
                    continue
                pending.remove(task)
                if task.cancelled():
                    # Cancelled before entering the wrapper: no local dispatch,
                    # no fabricated row. A started wrapper always drains itself.
                    continue
                row = task.result()
                if row is None:
                    continue
                rows[row.request_id] = row
                completed.append(row.request_id)
                try:
                    staging.write(f"result-{row.request_id}.json", {
                        "row": row.model_dump(mode="json"),
                        "completion_index": len(completed) - 1,
                        "response_id": response_ids.get(row.request_id),
                        "offered_concurrency_semantics": _OFFERED_STATE,
                    })
                except OSError:
                    stop("staging_write_failed")
                if reason := _token_error(row):
                    stop(reason)
                failures = 0 if row.request_status is RequestStatus.COMPLETED else failures + 1
                if not reasons and failures >= 3:
                    stop("consecutive_failure_limit")
        check_stop()
        return SmokeCollection(
            rows=tuple(rows[a.spec.request_id] for a in plan if a.spec.request_id in rows),
            response_ids=dict(response_ids), completed_order=tuple(completed),
            stop_reasons=tuple(reasons),
            undispatched_ids=tuple(a.spec.request_id for a in plan if a.spec.request_id not in dispatched),
            started_at=started_at, finished_at=datetime.now(UTC),
        )
    finally:
        staging.close()


def serialize_collection(collection: SmokeCollection, staging_dir: Path) -> None:
    """Exclusively save the final client snapshot, never publish a raw bundle."""
    staging = _Staging(staging_dir)
    try:
        staging.write("collection.json", {
            "rows": [row.model_dump(mode="json") for row in collection.rows],
            "response_ids": collection.response_ids,
            "completed_order": collection.completed_order,
            "stop_reasons": collection.stop_reasons,
            "undispatched_ids": collection.undispatched_ids,
            "started_at": collection.started_at.isoformat(),
            "finished_at": collection.finished_at.isoformat(),
            "offered_concurrency_semantics": _OFFERED_STATE,
        })
    finally:
        staging.close()
