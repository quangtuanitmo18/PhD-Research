"""Bounded, standard-library-only event recording for the isolated MLX copy.

This module deliberately has no dependency on the Paper 1 harness so it can be
copied verbatim into ``mlx_lm/_paper1_events.py``.
"""

from __future__ import annotations

import json
import os
import re
import stat
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Final

INSTRUMENTATION_VERSION: Final = "mlx-int-v1"
EVENT_SEMANTICS_VERSION: Final = "p1-mei-events-v1"
EVENT_SCHEMA_VERSION: Final = "paper1.mlx_engine_events.v1"
BUFFER_CAPACITY: Final = 8192

_REQUEST_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", re.ASCII)
_SAFE_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", re.ASCII)
_EVENT_KINDS: Final = frozenset(
    {
        "FRONTEND_SUBMITTED",
        "ENGINE_ENQUEUED",
        "FIRST_ADMITTED",
        "FIRST_TOKEN_READY",
        "GENERATION_FINISHED",
        "HTTP_STREAM_FINISHED",
        "REQUEST_TERMINATED",
        "ADMISSION_SNAPSHOT",
    }
)


class InvalidRequestIdentity(ValueError):
    """A rejected request ID with no retention of its untrusted header value."""

    def __init__(self, attempt_id: str, reason: str) -> None:
        self.attempt_id = attempt_id
        self.reason = reason
        super().__init__(f"request identity rejected: {reason} ({attempt_id})")


@dataclass(frozen=True, slots=True)
class EngineEvent:
    """An immutable event captured from one server monotonic clock domain."""

    instrumentation_version: str
    event_semantics_version: str
    event_schema_version: str
    run_id: str
    server_instance_id: str
    producer_id: str
    producer_seq: int
    timestamp_ns: int
    kind: str
    attempt_id: str | None
    server_request_id: str | None
    epoch: int | None
    engine_uid: int | None
    engine_step_id: int | None
    admission_decision_id: int | None
    payload: Mapping[str, object]

    def __post_init__(self) -> None:
        if self.instrumentation_version != INSTRUMENTATION_VERSION:
            raise ValueError("incompatible instrumentation_version")
        if self.event_semantics_version != EVENT_SEMANTICS_VERSION:
            raise ValueError("incompatible event_semantics_version")
        if self.event_schema_version != EVENT_SCHEMA_VERSION:
            raise ValueError("incompatible event_schema_version")
        _require_nonempty_text(self.run_id, "run_id")
        _require_nonempty_text(self.server_instance_id, "server_instance_id")
        _require_nonempty_text(self.producer_id, "producer_id")
        _require_nonnegative_int(self.producer_seq, "producer_seq", positive=True)
        _require_timestamp(self.timestamp_ns)
        if self.kind not in _EVENT_KINDS:
            raise ValueError(f"unknown event kind: {self.kind}")
        _require_optional_identity(self.attempt_id, "attempt_id")
        _require_optional_identity(self.server_request_id, "server_request_id")
        for value, name in (
            (self.epoch, "epoch"),
            (self.engine_uid, "engine_uid"),
            (self.engine_step_id, "engine_step_id"),
            (self.admission_decision_id, "admission_decision_id"),
        ):
            if value is not None:
                _require_nonnegative_int(value, name)
        object.__setattr__(self, "payload", _freeze_payload(self.kind, self.payload))


@dataclass(slots=True)
class _Attempt:
    harness_request_id: str | None
    server_request_id: str | None
    epoch: int | None = None
    engine_uid: int | None = None
    rejection_reason: str | None = None


@dataclass(frozen=True, slots=True)
class _StagingDirectory:
    parent_fd: int
    directory_fd: int
    name: str
    device: int
    inode: int


class EventRecorder:
    """Synchronous bounded recorder; callers own shutdown before ``flush``."""

    def __init__(
        self,
        run_id: str,
        server_instance_id: str,
        *,
        enabled: bool,
        clock_ns: Callable[[], int],
        capacity: int = BUFFER_CAPACITY,
    ) -> None:
        _require_nonempty_text(run_id, "run_id")
        _require_nonempty_text(server_instance_id, "server_instance_id")
        _require_nonnegative_int(capacity, "capacity", positive=True)
        if not callable(clock_ns):
            raise TypeError("clock_ns must be callable")
        self.run_id = run_id
        self.server_instance_id = server_instance_id
        self.enabled = enabled
        self.clock_ns = clock_ns
        self.capacity = capacity
        self._lock = threading.Lock()
        self._events: list[EngineEvent] = []
        self._joins: list[dict[str, object]] = []
        self._join_index: dict[str, int] = {}
        self._attempts: dict[str, _Attempt] = {}
        self._harness_ids: set[str] = set()
        self._server_ids: dict[str, str] = {}
        self._engine_ids: dict[tuple[int, int], str] = {}
        self._producer_sequences: dict[str, int] = {}
        self._next_attempt = 1
        self._next_epoch = 1
        self._epoch_steps: dict[int, int] = {}
        self._epoch_decisions: dict[int, int] = {}
        self._overflow_count = 0
        self._recorder_error_count = 0
        self._stop_requested = False
        self._sealed = False
        self._flushed = False
        self._flush_failed = False
        self._flush_error: str | None = None

    def record(
        self,
        kind: str,
        *,
        producer_id: str,
        attempt_id: str | None = None,
        server_request_id: str | None = None,
        epoch: int | None = None,
        engine_uid: int | None = None,
        engine_step_id: int | None = None,
        admission_decision_id: int | None = None,
        payload: Mapping[str, object] | None = None,
    ) -> bool:
        """Capture an event without assigning a misleading cross-thread order."""
        if not self.enabled:
            return False
        try:
            timestamp_ns = self.clock_ns()
            _require_timestamp(timestamp_ns)
            _require_optional_identity(attempt_id, "attempt_id")
            _require_optional_identity(server_request_id, "server_request_id")
            frozen_payload = _freeze_payload(kind, payload or {})
        except Exception:
            self._record_failure("record_validation_failed")
            raise
        with self._lock:
            if self._sealed:
                self._record_failure_locked("record_after_seal")
                return False
            if self._stop_requested:
                return False
            if self._flushed:
                self._record_failure_locked("record_after_flush")
                return False
            if len(self._events) >= self.capacity:
                self._record_overflow_locked()
                return False
            producer_seq = self._producer_sequences.get(producer_id, 0) + 1
            self._producer_sequences[producer_id] = producer_seq
            try:
                event = EngineEvent(
                    instrumentation_version=INSTRUMENTATION_VERSION,
                    event_semantics_version=EVENT_SEMANTICS_VERSION,
                    event_schema_version=EVENT_SCHEMA_VERSION,
                    run_id=self.run_id,
                    server_instance_id=self.server_instance_id,
                    producer_id=producer_id,
                    producer_seq=producer_seq,
                    timestamp_ns=timestamp_ns,
                    kind=kind,
                    attempt_id=attempt_id,
                    server_request_id=server_request_id,
                    epoch=epoch,
                    engine_uid=engine_uid,
                    engine_step_id=engine_step_id,
                    admission_decision_id=admission_decision_id,
                    payload=frozen_payload,
                )
            except Exception:
                self._record_failure_locked("event_construction_failed")
                raise
            self._events.append(event)
            return True

    def register_attempt(self, header_values: Sequence[str], server_request_id: str | None) -> str:
        """Create a private attempt identity and retain only accepted harness IDs."""
        if not self.enabled:
            return ""
        with self._lock:
            self._ensure_mutable_locked()
            self._reserve_identity_capacity_locked()
            reason = _header_reason(header_values)
            harness_request_id = header_values[0] if reason is None else None
            try:
                _require_optional_identity(server_request_id, "server_request_id")
                if server_request_id is not None and server_request_id in self._server_ids:
                    raise ValueError("server_request_id is already bound to another attempt")
            except Exception:
                self._record_failure_locked("register_attempt_failed")
                raise
            if reason is None and harness_request_id in self._harness_ids:
                reason = "duplicate_request_id"
                harness_request_id = None
            if reason is None and harness_request_id is not None:
                self._harness_ids.add(harness_request_id)
            attempt_id = self._allocate_attempt_id()
            attempt = _Attempt(harness_request_id, server_request_id, rejection_reason=reason)
            self._attempts[attempt_id] = attempt
            if server_request_id is not None:
                self._server_ids[server_request_id] = attempt_id
            self._upsert_join_locked(attempt_id)
            if reason is not None:
                raise InvalidRequestIdentity(attempt_id, reason)
            return attempt_id

    def bind_server(self, attempt_id: str, server_request_id: str) -> None:
        if not self.enabled:
            return
        with self._lock:
            self._ensure_mutable_locked()
            try:
                self._require_attempt_locked(attempt_id)
                self._bind_server_locked(attempt_id, server_request_id)
                self._upsert_join_locked(attempt_id)
            except Exception:
                self._record_failure_locked("bind_server_failed")
                raise

    def bind_engine(self, attempt_id: str, epoch: int, engine_uid: int) -> None:
        if not self.enabled:
            return
        with self._lock:
            self._ensure_mutable_locked()
            try:
                _require_nonnegative_int(epoch, "epoch")
                _require_nonnegative_int(engine_uid, "engine_uid")
                attempt = self._require_attempt_locked(attempt_id)
                key = (epoch, engine_uid)
                owner = self._engine_ids.get(key)
                if owner is not None and owner != attempt_id:
                    raise ValueError("engine UID is already bound in this epoch")
                if attempt.epoch is not None and (attempt.epoch, attempt.engine_uid) != key:
                    raise ValueError("attempt is already bound to a different engine UID")
                self._engine_ids[key] = attempt_id
                attempt.epoch = epoch
                attempt.engine_uid = engine_uid
                self._upsert_join_locked(attempt_id)
            except Exception:
                self._record_failure_locked("bind_engine_failed")
                raise

    def new_epoch(self) -> int:
        if not self.enabled:
            return 0
        with self._lock:
            self._ensure_mutable_locked()
            if len(self._epoch_steps) >= self.capacity:
                self._record_overflow_locked()
                raise RuntimeError("recorder capacity reached")
            epoch = self._next_epoch
            self._next_epoch += 1
            self._epoch_steps[epoch] = 0
            self._epoch_decisions[epoch] = 0
            return epoch

    def begin_step(self, epoch: int) -> int:
        if not self.enabled:
            return 0
        with self._lock:
            self._ensure_mutable_locked()
            try:
                self._require_epoch_locked(epoch)
                self._epoch_steps[epoch] += 1
                return self._epoch_steps[epoch]
            except Exception:
                self._record_failure_locked("begin_step_failed")
                raise

    def next_admission_decision(self, epoch: int) -> int:
        if not self.enabled:
            return 0
        with self._lock:
            self._ensure_mutable_locked()
            try:
                self._require_epoch_locked(epoch)
                self._epoch_decisions[epoch] += 1
                return self._epoch_decisions[epoch]
            except Exception:
                self._record_failure_locked("next_admission_decision_failed")
                raise

    def snapshot(self) -> tuple[EngineEvent, ...]:
        with self._lock:
            return tuple(self._events)

    def health(self) -> dict[str, object]:
        with self._lock:
            return self._health_locked()

    def flush(self, staging_dir: Path) -> None:
        """Write a new staging directory with exclusive files after producer shutdown."""
        if not self.enabled:
            return
        destination = Path(staging_dir)
        with self._lock:
            if self._sealed:
                self._record_failure_locked("staging_destination_exists")
                raise FileExistsError(destination)
            events = tuple(self._events)
            joins = tuple(dict(join) for join in self._joins)
            self._sealed = True
        staging: _StagingDirectory | None = None
        try:
            staging = _create_staging_directory(destination)
            _write_exclusive(staging.directory_fd, "events.jsonl", _events_jsonl(events))
            _verify_staging_directory(staging)
            _write_exclusive(staging.directory_fd, "joins.json", _json_bytes(joins))
            _verify_staging_directory(staging)
            _write_exclusive(staging.directory_fd, "recorder-health.json", _json_bytes(self._health_for_flush()))
            _verify_staging_directory(staging)
            with self._lock:
                self._flushed = True
        except FileExistsError:
            with self._lock:
                self._flush_failed = True
                self._record_failure_locked("staging_destination_exists")
            raise
        except Exception:
            with self._lock:
                self._flush_failed = True
                self._record_failure_locked("flush_failed")
            raise
        finally:
            if staging is not None:
                os.close(staging.directory_fd)
                os.close(staging.parent_fd)

    def _allocate_attempt_id(self) -> str:
        attempt_id = f"attempt-{self._next_attempt}"
        self._next_attempt += 1
        return attempt_id

    def _require_attempt_locked(self, attempt_id: str) -> _Attempt:
        try:
            return self._attempts[attempt_id]
        except KeyError as error:
            raise ValueError("unknown attempt_id") from error

    def _bind_server_locked(self, attempt_id: str, server_request_id: str) -> None:
        _require_optional_identity(server_request_id, "server_request_id")
        attempt = self._require_attempt_locked(attempt_id)
        owner = self._server_ids.get(server_request_id)
        if owner is not None and owner != attempt_id:
            raise ValueError("server_request_id is already bound to another attempt")
        if attempt.server_request_id not in (None, server_request_id):
            raise ValueError("attempt is already bound to a different server_request_id")
        self._server_ids[server_request_id] = attempt_id
        attempt.server_request_id = server_request_id

    def _upsert_join_locked(self, attempt_id: str) -> None:
        attempt = self._attempts[attempt_id]
        join = {
            "run_id": self.run_id,
            "server_instance_id": self.server_instance_id,
            "attempt_id": attempt_id,
            "harness_request_id": attempt.harness_request_id,
            "server_request_id": attempt.server_request_id,
            "epoch": attempt.epoch,
            "engine_uid": attempt.engine_uid,
            "rejection_reason": attempt.rejection_reason,
        }
        existing_index = self._join_index.get(attempt_id)
        if existing_index is not None:
            self._joins[existing_index] = join
            return
        self._join_index[attempt_id] = len(self._joins)
        self._joins.append(join)

    def _require_epoch_locked(self, epoch: int) -> None:
        _require_nonnegative_int(epoch, "epoch")
        if epoch not in self._epoch_steps:
            raise ValueError("unknown epoch")

    def _ensure_mutable_locked(self) -> None:
        if self._sealed:
            self._record_failure_locked("recorder_sealed")
            raise RuntimeError("recorder is sealed")
        if self._stop_requested:
            raise RuntimeError("recorder stop requested")

    def _reserve_identity_capacity_locked(self) -> None:
        if len(self._joins) >= self.capacity:
            self._record_overflow_locked()
            raise RuntimeError("recorder capacity reached")

    def _record_overflow_locked(self) -> None:
        self._overflow_count += 1
        self._stop_requested = True

    def _record_failure(self, reason: str) -> None:
        with self._lock:
            self._record_failure_locked(reason)

    def _record_failure_locked(self, reason: str) -> None:
        self._recorder_error_count += 1
        self._flush_error = reason
        self._stop_requested = True

    def _health_for_flush(self) -> dict[str, object]:
        with self._lock:
            result = self._health_locked()
            result["flushed"] = True
            return result

    def _health_locked(self) -> dict[str, object]:
        return {
            "instrumentation_version": INSTRUMENTATION_VERSION,
            "event_semantics_version": EVENT_SEMANTICS_VERSION,
            "event_schema_version": EVENT_SCHEMA_VERSION,
            "enabled": self.enabled,
            "buffer_capacity_events": self.capacity,
            "event_count": len(self._events),
            "join_count": len(self._joins),
            "attempt_count": len(self._attempts),
            "epoch_count": len(self._epoch_steps),
            "overflow_count": self._overflow_count,
            "recorder_error_count": self._recorder_error_count,
            "stop_requested": self._stop_requested,
            "sealed": self._sealed,
            "flushed": self._flushed,
            "flush_failed": self._flush_failed,
            "flush_error": self._flush_error,
        }


def _require_nonempty_text(value: object, name: str) -> None:
    if not isinstance(value, str) or not value:
        raise TypeError(f"{name} must be a non-empty string")


def _require_nonnegative_int(value: object, name: str, *, positive: bool = False) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if value < 0 or (positive and value == 0):
        raise ValueError(f"{name} must be non-negative")


def _require_timestamp(value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError("timestamp_ns must be an integer")
    if value < 0:
        raise ValueError("timestamp_ns must be non-negative")


def _require_optional_identity(value: object, name: str) -> None:
    if value is None:
        return
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string or None")
    if _REQUEST_ID.fullmatch(value) is None:
        raise ValueError(f"{name} must match the bounded request identity contract")


def _header_reason(header_values: Sequence[str]) -> str | None:
    if len(header_values) == 0:
        return "missing"
    if len(header_values) != 1:
        return "duplicate"
    value = header_values[0]
    if not isinstance(value, str) or _REQUEST_ID.fullmatch(value) is None:
        return "invalid"
    return None


def _freeze_payload(kind: str, payload: Mapping[str, object]) -> Mapping[str, object]:
    if kind not in _EVENT_KINDS:
        raise ValueError(f"unknown event kind: {kind}")
    if not isinstance(payload, Mapping):
        raise TypeError("payload must be a mapping")
    values = dict(payload)
    if kind in {"FRONTEND_SUBMITTED", "ENGINE_ENQUEUED"}:
        _require_exact_fields(values, {"prompt_hash"}, optional=True)
        if "prompt_hash" in values:
            _require_safe_label(values["prompt_hash"], "prompt_hash")
    elif kind == "FIRST_ADMITTED":
        _require_exact_fields(values, {"C_adm", "Q_adm"})
        _validate_admission_counts(values)
    elif kind == "ADMISSION_SNAPSHOT":
        _require_exact_fields(
            values,
            {"C_adm", "Q_adm", "active_uids", "waiting_uids", "newly_admitted_uids"},
        )
        _validate_admission_counts(values)
        active = _freeze_uid_list(values["active_uids"], "active_uids")
        waiting = _freeze_uid_list(values["waiting_uids"], "waiting_uids")
        admitted = _freeze_uid_list(values["newly_admitted_uids"], "newly_admitted_uids")
        if set(active).intersection(waiting):
            raise ValueError("active_uids and waiting_uids must be disjoint")
        if not set(admitted).issubset(active):
            raise ValueError("newly_admitted_uids must be active")
        values.update(active_uids=active, waiting_uids=waiting, newly_admitted_uids=admitted)
    elif kind == "FIRST_TOKEN_READY":
        _require_exact_fields(values, {"raw_generation_token_count"})
        _require_nonnegative_int(values["raw_generation_token_count"], "raw_generation_token_count", positive=True)
    elif kind == "GENERATION_FINISHED":
        _require_exact_fields(values, {"finish_reason", "raw_generation_token_count"})
        _require_safe_label(values["finish_reason"], "finish_reason")
        _require_nonnegative_int(values["raw_generation_token_count"], "raw_generation_token_count", positive=True)
    elif kind == "HTTP_STREAM_FINISHED":
        _require_exact_fields(values, {"emitted_completion_tokens"})
        _require_nonnegative_int(values["emitted_completion_tokens"], "emitted_completion_tokens")
    elif kind == "REQUEST_TERMINATED":
        _require_exact_fields(values, {"outcome", "reason_code"})
        _require_safe_label(values["outcome"], "outcome")
        _require_safe_label(values["reason_code"], "reason_code")
    return MappingProxyType(values)


def _require_exact_fields(values: Mapping[str, object], fields: set[str], *, optional: bool = False) -> None:
    if set(values) - fields:
        raise ValueError("payload contains unknown fields")
    if not optional and set(values) != fields:
        raise ValueError("payload fields do not match event schema")


def _validate_admission_counts(values: dict[str, object]) -> None:
    _require_nonnegative_int(values["C_adm"], "C_adm")
    _require_nonnegative_int(values["Q_adm"], "Q_adm")


def _freeze_uid_list(value: object, name: str) -> tuple[int, ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise TypeError(f"{name} must be a sequence of integers")
    frozen = tuple(value)
    for uid in frozen:
        _require_nonnegative_int(uid, name)
    if len(set(frozen)) != len(frozen):
        raise ValueError(f"{name} must not contain duplicates")
    return frozen


def _require_safe_label(value: object, name: str) -> None:
    if not isinstance(value, str) or _SAFE_LABEL.fullmatch(value) is None:
        raise ValueError(f"{name} must be a bounded safe label")


def _events_jsonl(events: Sequence[EngineEvent]) -> bytes:
    return b"".join(_json_bytes(_event_to_dict(event)) + b"\n" for event in events)


def _event_to_dict(event: EngineEvent) -> dict[str, object]:
    return {
        "instrumentation_version": event.instrumentation_version,
        "event_semantics_version": event.event_semantics_version,
        "event_schema_version": event.event_schema_version,
        "run_id": event.run_id,
        "server_instance_id": event.server_instance_id,
        "producer_id": event.producer_id,
        "producer_seq": event.producer_seq,
        "timestamp_ns": event.timestamp_ns,
        "kind": event.kind,
        "attempt_id": event.attempt_id,
        "server_request_id": event.server_request_id,
        "epoch": event.epoch,
        "engine_uid": event.engine_uid,
        "engine_step_id": event.engine_step_id,
        "admission_decision_id": event.admission_decision_id,
        "payload": dict(event.payload),
    }


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, allow_nan=False, separators=(",", ":"), sort_keys=True).encode("utf-8")


def _create_staging_directory(destination: Path) -> _StagingDirectory:
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
        raise OSError("safe staging requires directory no-follow support")
    if destination.name in {"", ".", ".."}:
        raise ValueError("staging destination must name a new directory")
    parent_fd = _open_verified_parent(destination)
    try:
        os.mkdir(destination.name, mode=0o700, dir_fd=parent_fd)
        before = os.stat(destination.name, dir_fd=parent_fd, follow_symlinks=False)
        if not stat.S_ISDIR(before.st_mode):
            raise OSError("staging destination is not a directory")
        directory_fd = os.open(
            destination.name,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
            dir_fd=parent_fd,
        )
        opened = os.fstat(directory_fd)
        if (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino):
            os.close(directory_fd)
            raise OSError("staging directory changed during open")
        return _StagingDirectory(
            parent_fd=parent_fd,
            directory_fd=directory_fd,
            name=destination.name,
            device=opened.st_dev,
            inode=opened.st_ino,
        )
    except Exception:
        os.close(parent_fd)
        raise


def _open_verified_parent(destination: Path) -> int:
    parent = destination.parent
    if destination.is_absolute():
        directory_fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        parts = parent.parts[1:]
    else:
        directory_fd = os.open(".", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        parts = parent.parts
    try:
        for part in parts:
            if part in {"", "."}:
                continue
            if part == "..":
                raise ValueError("staging destination cannot contain parent traversal")
            next_fd = os.open(
                part,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=directory_fd,
            )
            os.close(directory_fd)
            directory_fd = next_fd
        return directory_fd
    except Exception:
        os.close(directory_fd)
        raise


def _verify_staging_directory(staging: _StagingDirectory) -> None:
    current = os.stat(staging.name, dir_fd=staging.parent_fd, follow_symlinks=False)
    if not stat.S_ISDIR(current.st_mode) or (current.st_dev, current.st_ino) != (
        staging.device,
        staging.inode,
    ):
        raise OSError("staging directory changed during flush")


def _write_exclusive(directory_fd: int, filename: str, contents: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if not hasattr(os, "O_NOFOLLOW"):
        raise OSError("safe staging requires file no-follow support")
    flags |= os.O_NOFOLLOW
    descriptor = os.open(filename, flags, 0o600, dir_fd=directory_fd)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(contents)


_runtime: EventRecorder | None = None


def configure_runtime(
    run_id: str,
    server_instance_id: str,
    enabled: bool,
    staging_dir: Path,
) -> EventRecorder:
    """Initialize the process-local recorder before worker threads start."""
    del staging_dir  # The caller owns the explicit, shutdown-time flush destination.
    global _runtime
    _runtime = EventRecorder(
        run_id,
        server_instance_id,
        enabled=enabled,
        clock_ns=time.perf_counter_ns,
    )
    return _runtime


def get_runtime() -> EventRecorder | None:
    """Return the process-local recorder, if the isolated server initialized one."""
    return _runtime
