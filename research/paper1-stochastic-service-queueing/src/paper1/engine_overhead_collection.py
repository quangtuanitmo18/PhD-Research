"""Common bounded collection; unresolved requests remain incomplete, never invented.

The parent owns the client process. Cancellation-resistant tasks may survive this
coroutine and even asyncio.run's shutdown; retained staging lets that parent kill
only its owned process at its inherited deadline without losing terminal evidence.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import stat
from collections.abc import Callable, MutableMapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from paper1.backends.base import BackendResult, InferenceBackend
from paper1.engine_event_source import _open_directory
from paper1.engine_overhead_evidence import ConditionEvidenceRow
from paper1.engine_overhead_workload import ConditionRunPlan, OverheadAttempt, _validate_attempts
from paper1.json_evidence import strict_json_loads
from paper1.records import RequestStatus

COLLECTION_SCHEMA = "paper1.mei_overhead.collection.v1"
_INCOMPLETE_TASKS: set[asyncio.Task] = set()


def _canonical(payload: object) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _utc() -> str:
    return datetime.now(UTC).isoformat()


def _identity(info: os.stat_result) -> tuple[int, int]:
    return info.st_dev, info.st_ino


def _check_directory(path: Path, fd: int) -> None:
    current = _open_directory(path)
    try:
        if _identity(os.fstat(fd)) != _identity(os.fstat(current)):
            raise ValueError("directory identity changed")
    finally:
        os.close(current)


def _read_file(fd: int, name: str) -> bytes:
    """Stable, no-follow, nonblocking regular-file read; reject shared inodes."""
    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise ValueError("file must be regular with link count one")
        raw = stream.read()
        after = os.fstat(stream.fileno())
        named = os.stat(name, dir_fd=fd, follow_symlinks=False)
        stable_fields = ("st_dev", "st_ino", "st_mode", "st_nlink", "st_size", "st_mtime_ns", "st_ctime_ns")
        if (any(getattr(before, field) != getattr(after, field) for field in stable_fields)
                or _identity(named) != _identity(after)
                or named.st_nlink != 1 or len(raw) != before.st_size):
            raise ValueError("file identity or contents changed during read")
        return raw


def _write_file(fd: int, name: str, raw: bytes, *, readonly: bool = False) -> None:
    descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=fd)
    with os.fdopen(descriptor, "wb") as stream:
        if stream.write(raw) != len(raw):
            raise OSError("short evidence write")
        stream.flush()
        if readonly:
            os.fchmod(stream.fileno(), 0o444)
        os.fsync(stream.fileno())
    os.fsync(fd)


def _read_tree(path: Path, names: set[str]) -> dict[str, bytes]:
    fd = _open_directory(path)
    try:
        if set(os.listdir(fd)) != names:
            raise ValueError("staging file inventory is not exact")
        result = {name: _read_file(fd, name) for name in sorted(names)}
        _check_directory(path, fd)
        if set(os.listdir(fd)) != names:
            raise ValueError("staging file inventory changed")
        return result
    finally:
        os.close(fd)


@dataclass(frozen=True, slots=True)
class ConditionCollection:
    rows: tuple[ConditionEvidenceRow, ...]
    completed_order: tuple[str, ...]
    stop_reasons: tuple[str, ...]
    undispatched_pair_keys: tuple[str, ...]
    started_at_utc: str
    finished_at_utc: str

    def __post_init__(self) -> None:
        for field in ("rows", "completed_order", "stop_reasons", "undispatched_pair_keys"):
            object.__setattr__(self, field, tuple(getattr(self, field)))
        if any(not isinstance(row, ConditionEvidenceRow) for row in self.rows):
            raise TypeError("rows must be strict ConditionEvidenceRow values")
        keys = tuple(row.pair_key for row in self.rows)
        if len(set(keys)) != len(keys) or self.completed_order != keys:
            raise ValueError("completed order must equal unique retained terminal row order")
        if any(row.client_received_ns is None for row in self.rows):
            raise ValueError("retained rows require actual terminal endpoints")
        if len(set(self.undispatched_pair_keys)) != len(self.undispatched_pair_keys):
            raise ValueError("undispatched keys must be unique")
        if set(keys) & set(self.undispatched_pair_keys):
            raise ValueError("terminal rows cannot be undispatched")
        if self.stop_reasons != tuple(sorted(set(self.stop_reasons))):
            raise ValueError("stop reasons must be sorted and unique")
        for value in (*self.completed_order, *self.undispatched_pair_keys, *self.stop_reasons):
            if not isinstance(value, str) or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", value) is None:
                raise ValueError("summary identities must be safe")
        start, finish = (datetime.fromisoformat(value) for value in
                         (self.started_at_utc, self.finished_at_utc))
        if any(value.tzinfo is None or value.utcoffset() != UTC.utcoffset(None)
               for value in (start, finish)) or finish < start:
            raise ValueError("collection timestamps must be ordered UTC")


def _summary(collection: ConditionCollection, requests: bytes) -> dict[str, object]:
    return {"schema_version": COLLECTION_SCHEMA, "requests_sha256": _sha(requests),
            "completed_order": list(collection.completed_order),
            "stop_reasons": list(collection.stop_reasons),
            "undispatched_pair_keys": list(collection.undispatched_pair_keys),
            "started_at_utc": collection.started_at_utc, "finished_at_utc": collection.finished_at_utc}


def _study_id(plan: ConditionRunPlan) -> str:
    suffix = f"-b{plan.block_index}-o{plan.order_position}-{plan.condition.value}"
    if not plan.run_id.startswith("mei-oh-v1-") or not plan.run_id.endswith(suffix):
        raise ValueError("run identity is not bound")
    return plan.run_id[len("mei-oh-v1-"):-len(suffix)]


def _row(plan: ConditionRunPlan, attempt: OverheadAttempt, result: BackendResult,
         response_id: str | None) -> ConditionEvidenceRow:
    if not isinstance(result, BackendResult) or result.request_id != attempt.pair_key:
        raise ValueError("backend identity mismatch")
    return ConditionEvidenceRow(
        schema_version=ConditionEvidenceRow.schema, study_id=_study_id(plan), run_id=plan.run_id,
        block_index=plan.block_index, order_position=plan.order_position, condition=plan.condition,
        pair_key=attempt.pair_key, phase=attempt.phase, dispatch_mode=attempt.dispatch_mode,
        burst_group=attempt.burst_group, sequence_index=attempt.sequence_index, cell_id=attempt.cell_id,
        family=attempt.family, prompt_sha256=attempt.prompt_sha256,
        expected_input_tokens=attempt.spec.expected_input_tokens,
        output_tokens_max=attempt.spec.output_tokens_max, generation_mode=attempt.spec.generation_mode,
        temperature=attempt.spec.temperature, client_send_ns=result.client_send_ns,
        client_received_ns=result.client_received_ns, input_tokens=result.input_tokens,
        output_tokens_actual=result.output_tokens_actual,
        finish_reason=result.finish_reason if result.request_status is RequestStatus.COMPLETED else None,
        status=result.request_status, response_id=response_id, error_type=result.error_type,
    )


def _bind_collection(collection: ConditionCollection, plan: ConditionRunPlan) -> None:
    _validate_attempts(plan.attempts)
    attempts = {a.pair_key: a for a in plan.attempts}
    if not set(collection.undispatched_pair_keys) <= attempts.keys():
        raise ValueError("unknown undispatched key")
    for row in collection.rows:
        attempt = attempts.get(row.pair_key)
        if attempt is None:
            raise ValueError("unbound row")
        expected = _row(plan, attempt, BackendResult(
            request_id=row.pair_key, content="", input_tokens=row.input_tokens,
            output_tokens_actual=row.output_tokens_actual, client_send_ns=row.client_send_ns,
            client_received_ns=row.client_received_ns, finish_reason=row.finish_reason,
            request_status=row.status, error_type=row.error_type,
        ), row.response_id)
        if expected != row:
            raise ValueError("row differs from frozen attempt")
    if not collection.stop_reasons and (len(collection.rows) != 16
            or any(row.status is not RequestStatus.COMPLETED for row in collection.rows)):
        raise ValueError("incomplete collection must retain stop reasons")


def _decode_collection(files: dict[str, bytes], plan: ConditionRunPlan | None = None) -> ConditionCollection:
    summary = strict_json_loads(files["collection.json"])
    fields = {"schema_version", "requests_sha256", "completed_order", "stop_reasons",
              "undispatched_pair_keys", "started_at_utc", "finished_at_utc"}
    if type(summary) is not dict or set(summary) != fields or summary["schema_version"] != COLLECTION_SCHEMA:
        raise ValueError("collection schema is not exact")
    requests = files["requests.jsonl"]
    if summary["requests_sha256"] != _sha(requests):
        raise ValueError("request digest mismatch")
    rows = tuple(ConditionEvidenceRow.from_payload(strict_json_loads(line))
                 for line in requests.splitlines())
    for field in ("completed_order", "stop_reasons", "undispatched_pair_keys"):
        if type(summary[field]) is not list:
            raise ValueError("summary arrays are required")
    collection = ConditionCollection(rows, tuple(summary["completed_order"]),
        tuple(summary["stop_reasons"]), tuple(summary["undispatched_pair_keys"]),
        summary["started_at_utc"], summary["finished_at_utc"])
    if requests != b"".join(row.to_json_bytes() for row in rows) or files["collection.json"] != _canonical(_summary(collection, requests)):
        raise ValueError("collection bytes are not canonical")
    if plan is not None:
        _bind_collection(collection, plan)
    return collection


def read_condition_collection(staging_dir: Path, *, plan: ConditionRunPlan) -> ConditionCollection:
    """Strict reload for the parent after the client exits (or is killed)."""
    return _decode_collection(_read_tree(staging_dir, {"collection.json", "requests.jsonl"}), plan)


async def collect_overhead_condition(
    plan: ConditionRunPlan, backend: InferenceBackend, *, staging_dir: Path,
    response_ids: MutableMapping[str, str], stop_requested: Callable[[], bool],
    clock: Callable[[], float] = monotonic, request_timeout_s: float = 60.0,
    condition_deadline: float,
) -> ConditionCollection:
    """Dispatch frozen groups once; cancel once and retain only real backend endpoints."""
    _validate_attempts(plan.attempts)
    _study_id(plan)
    if not math.isfinite(condition_deadline) or not math.isfinite(request_timeout_s) or request_timeout_s <= 0:
        raise ValueError("deadlines must be finite and request timeout positive")
    staging_dir = Path(staging_dir)
    parent_fd = _open_directory(staging_dir.parent)
    fd = None
    pending: set[asyncio.Task] = set()
    cancellation_sent = False
    rows: list[ConditionEvidenceRow] = []
    attempted: set[str] = set()
    reasons: set[str] = set()
    started = _utc()
    wall_deadline = monotonic() + max(0.0, condition_deadline - clock())
    completion: dict[asyncio.Task, int] = {}

    async def run_attempt(attempt):
        try:
            return await backend.generate(attempt.spec)
        finally:
            completion[asyncio.current_task()] = len(completion)

    def left():
        return min(condition_deadline - clock(), wall_deadline - monotonic())

    try:
        os.mkdir(staging_dir.name, 0o700, dir_fd=parent_fd)
        fd = os.open(staging_dir.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
        _check_directory(staging_dir.parent, parent_fd)
        _check_directory(staging_dir, fd)
        request_fd = os.open("requests.jsonl", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=fd)
        with os.fdopen(request_fd, "wb") as requests:
            groups = [(a,) for a in plan.attempts[:8]] + [plan.attempts[8:12], plan.attempts[12:16]]
            for group in groups:
                if stop_requested():
                    reasons.add("stop_requested")
                if left() <= 0:
                    reasons.add("condition_deadline")
                if reasons:
                    break
                tasks = {asyncio.create_task(run_attempt(a)): a for a in group}
                pending = set(tasks)
                attempted.update(a.pair_key for a in group)
                request_deadline = monotonic() + request_timeout_s
                cancellation_sent = False
                while pending:
                    if stop_requested():
                        reasons.add("stop_requested")
                    remaining = left()
                    if remaining <= 0:
                        reasons.add("condition_deadline")
                    if monotonic() >= request_deadline:
                        reasons.add("request_timeout")
                    if reasons and not cancellation_sent:
                        cancellation_sent = True
                        for task in pending:
                            task.cancel()
                    if remaining <= 0:
                        reasons.add("incomplete_attempts")
                        break
                    timeout = min(remaining, 0.05)
                    if not cancellation_sent:
                        timeout = min(timeout, max(0.0, request_deadline - monotonic()))
                    done, pending = await asyncio.wait(pending, timeout=timeout,
                                                       return_when=asyncio.FIRST_COMPLETED)
                    for task in sorted(done, key=lambda t: completion.get(t, -1)):
                        try:
                            result = task.result()
                            row = _row(plan, tasks[task], result, response_ids.get(tasks[task].pair_key))
                            if row.client_received_ns is None:
                                raise ValueError("terminal endpoint missing")
                        except asyncio.CancelledError:
                            reasons.add("incomplete_attempts")
                            continue
                        except Exception:  # noqa: BLE001 - unknown backend failures are incomplete evidence
                            reasons.add("invalid_terminal_evidence")
                            continue
                        rows.append(row)
                        requests.write(row.to_json_bytes())
                        requests.flush()
                        os.fsync(requests.fileno())
                        _check_directory(staging_dir, fd)
                        if row.status is not RequestStatus.COMPLETED:
                            reasons.add("unsuccessful_burst_attempt" if len(group) == 4 else "unsuccessful_attempt")
                if reasons:
                    break
        collection = ConditionCollection(tuple(rows), tuple(row.pair_key for row in rows),
            tuple(sorted(reasons)), tuple(a.pair_key for a in plan.attempts if a.pair_key not in attempted),
            started, _utc())
        _bind_collection(collection, plan)
        _write_file(fd, "collection.json", _canonical(_summary(collection, _read_file(fd, "requests.jsonl"))))
        _check_directory(staging_dir, fd)
        return collection
    finally:
        # Never implicitly await a cancellation-resistant request here.
        for task in pending:
            if not cancellation_sent:
                task.cancel()
            _INCOMPLETE_TASKS.add(task)
            task.add_done_callback(_INCOMPLETE_TASKS.discard)
        if fd is not None:
            os.close(fd)
        os.close(parent_fd)
