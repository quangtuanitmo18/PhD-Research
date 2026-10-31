"""Fake-only common collection, bounded cancellation, and checked retention."""

import asyncio
import json
import os
import time
from dataclasses import FrozenInstanceError, replace

import pytest

from paper1.backends.base import BackendResult
from paper1.engine_overhead_workload import build_overhead_workload
from paper1.records import RequestStatus


def plan_for(condition="A"):
    return build_overhead_workload(
        lambda prompt: 1 + prompt.count(" note") + prompt.count(" detail"),
        study_id="study", seed=11,
    ).runs["ABC".index(condition)]


class Backend:
    def __init__(self, ids, *, fail_at=None, resist=False, updates=None):
        self.ids = ids
        self.fail_at = fail_at
        self.resist = resist
        self.updates = updates or {}
        self.started = []
        self.active = 0
        self.peaks = []
        self.cancelled = []
        self.tasks = []
        self.release = asyncio.Event()

    async def generate(self, spec):
        index = len(self.started)
        self.started.append(spec.request_id)
        self.tasks.append(asyncio.current_task())
        self.active += 1
        self.peaks.append(self.active)
        self.ids[spec.request_id] = f"response-{index}"
        result = BackendResult(
            request_id=spec.request_id, content="DO_NOT_RETAIN_GENERATED_TEXT",
            input_tokens=spec.expected_input_tokens, output_tokens_actual=3,
            client_send_ns=100 + index * 100, client_received_ns=150 + index * 100,
            finish_reason="stop", request_status=RequestStatus.COMPLETED,
        )
        try:
            await asyncio.sleep(0)
            if self.fail_at is not None and index > self.fail_at:
                await self.release.wait()
            if index == self.fail_at:
                result = replace(result, request_status=RequestStatus.FAILED,
                                 finish_reason=None, error_type="SyntheticFailure")
            return replace(result, **self.updates)
        except asyncio.CancelledError:
            self.cancelled.append(index)
            if self.resist:
                await self.release.wait()
            return replace(result, request_status=RequestStatus.CANCELLED, finish_reason=None)
        finally:
            self.active -= 1


async def collect(tmp_path, backend, ids, **kwargs):
    from paper1.engine_overhead_collection import collect_overhead_condition
    return await collect_overhead_condition(
        plan_for(), backend, staging_dir=tmp_path / "client", response_ids=ids,
        stop_requested=kwargs.pop("stop_requested", lambda: False),
        condition_deadline=kwargs.pop("condition_deadline", time.monotonic() + 2), **kwargs,
    )


async def test_sequential_and_two_four_task_bursts_use_first_completed(tmp_path, monkeypatch):
    ids = {}
    backend = Backend(ids)
    observed = []
    real_wait = asyncio.wait

    async def wait(tasks, **kwargs):
        observed.append((len(tasks), kwargs["return_when"]))
        return await real_wait(tasks, **kwargs)

    monkeypatch.setattr(asyncio, "wait", wait)
    result = await collect(tmp_path, backend, ids)
    assert backend.started == [item.pair_key for item in plan_for().attempts]
    assert backend.peaks == [1] * 8 + [1, 2, 3, 4] * 2
    assert all(mode == asyncio.FIRST_COMPLETED for _, mode in observed)
    assert [size for size, _ in observed] == [1] * 8 + [4, 4]
    assert len(result.rows) == len(result.completed_order) == 16
    assert result.stop_reasons == result.undispatched_pair_keys == ()
    assert result.rows[0].client_send_ns == 100
    assert result.rows[0].client_received_ns == 150
    assert result.rows[0].response_id == "response-0"
    with pytest.raises(FrozenInstanceError):
        result.rows = ()
    for file in (tmp_path / "client").iterdir():
        assert b"DO_NOT_RETAIN_GENERATED_TEXT" not in file.read_bytes()
        assert b'"prompt"' not in file.read_bytes()


async def test_unsuccessful_burst_stops_dispatch_cancels_once_and_drains(tmp_path):
    ids = {}
    backend = Backend(ids, fail_at=8)
    result = await collect(tmp_path, backend, ids)
    assert len(backend.started) == len(result.rows) == 12
    assert sorted(backend.cancelled) == [9, 10, 11]
    assert result.rows[8].status is RequestStatus.FAILED
    assert {row.status for row in result.rows[9:]} == {RequestStatus.CANCELLED}
    assert "unsuccessful_burst_attempt" in result.stop_reasons
    assert result.undispatched_pair_keys == tuple(a.pair_key for a in plan_for().attempts[12:])


async def test_cancellation_resistant_work_is_incomplete_at_deadline(tmp_path):
    ids = {}
    backend = Backend(ids, fail_at=8, resist=True)
    started = time.monotonic()
    try:
        result = await collect(tmp_path, backend, ids, condition_deadline=started + 0.08)
        assert time.monotonic() - started < 0.5
        assert len(result.rows) == len(result.completed_order) == 9
        assert sorted(backend.cancelled) == [9, 10, 11]
        assert "condition_deadline" in result.stop_reasons
        assert "incomplete_attempts" in result.stop_reasons
        assert len(result.undispatched_pair_keys) == 4
        assert sum(not task.done() for task in backend.tasks) == 3
        summary = json.loads((tmp_path / "client/collection.json").read_bytes())
        assert len(summary["completed_order"]) == 9
    finally:
        backend.release.set()
        await asyncio.gather(*backend.tasks)


async def test_first_setup_failure_has_no_retry_or_later_dispatch(tmp_path):
    ids = {}
    backend = Backend(ids, fail_at=0)
    result = await collect(tmp_path, backend, ids)
    assert len(backend.started) == len(result.rows) == 1
    assert len(result.undispatched_pair_keys) == 15


@pytest.mark.parametrize("updates", [
    {"input_tokens": 999}, {"finish_reason": None}, {"finish_reason": "eos"},
    {"client_send_ns": 0}, {"request_id": "wrong"},
])
async def test_invalid_backend_evidence_stops_without_fabricated_row(tmp_path, updates):
    ids = {}
    backend = Backend(ids, updates=updates)
    result = await collect(tmp_path, backend, ids)
    assert len(backend.started) == 1
    assert result.rows == ()
    assert "invalid_terminal_evidence" in result.stop_reasons
    assert len(result.undispatched_pair_keys) == 15


async def test_timeout_cancels_request_once_without_retry(tmp_path):
    ids = {}
    backend = Backend(ids, fail_at=-1)
    result = await collect(tmp_path, backend, ids, request_timeout_s=0.01)
    assert backend.cancelled == [0]
    assert len(result.rows) == 1
    assert "request_timeout" in result.stop_reasons
    assert len(result.undispatched_pair_keys) == 15


async def test_stop_or_expired_deadline_prevents_dispatch(tmp_path):
    ids = {}
    backend = Backend(ids)
    result = await collect(tmp_path, backend, ids, stop_requested=lambda: True)
    assert not backend.started and not result.rows
    assert len(result.undispatched_pair_keys) == 16


async def test_checked_staging_roundtrip_and_digest_tampering(tmp_path):
    from paper1.engine_overhead_collection import read_condition_collection
    ids = {}
    result = await collect(tmp_path, Backend(ids), ids)
    assert read_condition_collection(tmp_path / "client", plan=plan_for()) == result
    path = tmp_path / "client/requests.jsonl"
    path.write_bytes(path.read_bytes().replace(b'"output_tokens_actual":3',
                                               b'"output_tokens_actual":2', 1))
    with pytest.raises(ValueError, match="digest"):
        read_condition_collection(tmp_path / "client", plan=plan_for())


async def test_existing_staging_never_overwritten(tmp_path):
    (tmp_path / "client").mkdir()
    (tmp_path / "client/sentinel").write_bytes(b"keep")
    ids = {}
    backend = Backend(ids)
    with pytest.raises((ValueError, FileExistsError)):
        await collect(tmp_path, backend, ids)
    assert not backend.started
    assert (tmp_path / "client/sentinel").read_bytes() == b"keep"


async def test_fake_clock_expiry_never_dispatches_next_group(tmp_path):
    ids = {}
    backend = Backend(ids)
    now = [10.0]
    original = backend.generate

    async def generate(spec):
        result = await original(spec)
        now[0] = 20.0
        return result

    backend.generate = generate
    result = await collect(tmp_path, backend, ids, clock=lambda: now[0], condition_deadline=15)
    assert len(backend.started) == 1
    assert result.stop_reasons == ("condition_deadline",)
    assert len(result.rows) == 1 and len(result.undispatched_pair_keys) == 15


async def test_staging_write_failure_cancels_pending_owned_tasks_once(tmp_path, monkeypatch):
    from paper1 import engine_overhead_collection as module
    ids = {}
    backend = Backend(ids, fail_at=8)
    original = module._check_directory

    def checked(path, fd):
        original(path, fd)
        if len(backend.started) == 12:
            raise OSError("fixture staging failure")

    monkeypatch.setattr(module, "_check_directory", checked)
    try:
        with pytest.raises(OSError):
            await collect(tmp_path, backend, ids)
        await asyncio.sleep(0)
        assert sorted(backend.cancelled) == [9, 10, 11]
    finally:
        backend.release.set()
        await asyncio.gather(*backend.tasks)


async def test_stop_between_task_creation_and_start_retains_incomplete(tmp_path):
    ids = {}
    backend = Backend(ids)
    calls = []

    def stop():
        calls.append(1)
        return len(calls) >= 2

    result = await collect(tmp_path, backend, ids, stop_requested=stop)
    assert not result.rows and not backend.started
    assert "stop_requested" in result.stop_reasons
    assert "incomplete_attempts" in result.stop_reasons


async def test_request_output_is_never_reopened_through_replaceable_name(tmp_path, monkeypatch):
    from paper1 import engine_overhead_collection as module
    outside = tmp_path / "outside"
    outside.write_bytes(b"untouched")
    real_open = module.os.open

    def attack(name, flags, *args, **kwargs):
        if name == "requests.jsonl" and flags & os.O_APPEND:
            target = tmp_path / "client/requests.jsonl"
            target.unlink()
            os.link(outside, target)
        return real_open(name, flags, *args, **kwargs)

    monkeypatch.setattr(module.os, "open", attack)
    ids = {}
    try:
        await collect(tmp_path, Backend(ids), ids)
    except ValueError:
        pass
    assert outside.read_bytes() == b"untouched"
