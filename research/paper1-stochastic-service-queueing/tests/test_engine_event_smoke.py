"""Socket-free inventory, completion-order stops and recoverable client evidence."""

import asyncio
import hashlib
import importlib
import importlib.util
import json
import stat
import time
from collections import Counter
from contextlib import contextmanager
from dataclasses import FrozenInstanceError, replace
from datetime import UTC
from itertools import pairwise

import pytest

from paper1.backends import BackendResult
from paper1.records import MetricQualification, RequestRecord, RequestStatus
from paper1.tokenization import count_chat_input_tokens


@pytest.fixture
def workload():
    assert importlib.util.find_spec("paper1.engine_event_workload") is not None, (
        "engine-event workload implementation is missing"
    )
    return importlib.import_module("paper1.engine_event_workload")


@pytest.fixture
def smoke():
    assert importlib.util.find_spec("paper1.engine_event_smoke") is not None, (
        "engine-event collector implementation is missing"
    )
    return importlib.import_module("paper1.engine_event_smoke")


@pytest.fixture
def plan(workload):
    return workload.build_event_workload(lambda text: len(text.split()))


class FakeBackend:
    """Transport double with explicit response bridge; never opens a connection."""

    def __init__(self, *, delay=0, updates=None):
        self.delay = delay
        self.updates = updates or {}
        self.active = 0
        self.maximum = 0
        self.specs = []
        self.events = []
        self.response_ids = {}

    async def generate(self, spec):
        self.specs.append(spec)
        self.events.append(("start", spec.request_id, self.active))
        self.active += 1
        self.maximum = max(self.maximum, self.active)
        sent = time.perf_counter_ns()
        try:
            await asyncio.sleep(self.delay)
            self.response_ids[spec.request_id] = f"response-{len(self.specs)}-{spec.request_id}"
            return BackendResult(
                **{
                    "request_id": spec.request_id,
                    "content": "private-generated-content",
                    "input_tokens": spec.expected_input_tokens,
                    "output_tokens_actual": 2,
                    "client_send_ns": sent,
                    "client_first_token_ns": sent + 1,
                    "client_received_ns": time.perf_counter_ns(),
                    "request_status": RequestStatus.COMPLETED,
                    "finish_reason": "stop",
                    **self.updates,
                }
            )
        finally:
            self.active -= 1
            self.events.append(("finish", spec.request_id, self.active))


async def collect(smoke, plan, backend, tmp_path, **kwargs):
    return await smoke.collect_event_smoke(
        plan,
        backend,
        run_id="mei-test",
        seed=11,
        staging_dir=tmp_path / "client",
        response_ids=backend.response_ids,
        stop_requested=kwargs.pop("stop_requested", lambda: False),
        **kwargs,
    )


def test_small_plan_counts_and_family_balance(plan):
    assert isinstance(plan, tuple)
    assert Counter(a.phase for a in plan) == {"SETUP": 4, "SEQUENTIAL": 12, "BURST": 12}
    assert len({a.spec.request_id for a in plan}) == 28
    assert len({a.spec.prompt for a in plan}) == 28
    assert len({a.prompt_sha256 for a in plan}) == 28
    assert all(a.spec.request_id.startswith("mei-v1-") for a in plan)
    assert all(a.spec.output_tokens_max == 32 and a.spec.deadline_ms == 60000 for a in plan)
    assert all(a.spec.temperature == 0 for a in plan)
    assert [a.sequence_index for a in plan] == list(range(28))
    for offset in range(0, 28, 4):
        block = plan[offset:offset + 4]
        assert {(a.spec.expected_input_tokens, a.family) for a in block} == {
            (64, "SUMMARIZE_NOTES"), (64, "LIST_PROPERTIES"),
            (256, "SUMMARIZE_NOTES"), (256, "LIST_PROPERTIES"),
        }
        assert len({a.group_index for a in block}) == 1
        assert all(a.family != b.family for a, b in pairwise(block))
    for a in plan:
        assert len(a.spec.prompt.split()) == a.spec.expected_input_tokens
        assert hashlib.sha256(a.spec.prompt.encode()).hexdigest() == a.prompt_sha256
    with pytest.raises(FrozenInstanceError):
        plan[0].phase = "WARMUP"


def test_seed_freezes_both_prompts_and_order(workload, plan):
    assert plan == workload.build_event_workload(lambda text: len(text.split()), seed=11)
    other = workload.build_event_workload(lambda text: len(text.split()), seed=29)
    assert {a.prompt_sha256 for a in plan}.isdisjoint(a.prompt_sha256 for a in other)


def test_chat_template_counter_counts_formatted_input(workload):
    class Tokenizer:
        def apply_chat_template(self, messages, **kwargs):
            assert kwargs == {
                "tools": None, "tokenize": True, "add_generation_prompt": True,
                "return_dict": False,
            }
            return list(range(12 + len(messages[0]["content"].split())))

    tokenizer = Tokenizer()
    plan = workload.build_event_workload(lambda text: count_chat_input_tokens(tokenizer, text))
    assert {len(a.spec.prompt.split()) for a in plan} == {52, 244}


async def test_unreachable_budget_fails_before_dispatch(workload, smoke, tmp_path):
    backend = FakeBackend()
    with pytest.raises(ValueError, match="fit|budget"):
        plan = workload.build_event_workload(lambda text: 1)
        await collect(smoke, plan, backend, tmp_path)
    assert backend.specs == []
    assert not (tmp_path / "client").exists()


async def test_full_collection_is_client_only_and_per_cell(smoke, plan, tmp_path):
    backend = FakeBackend(updates={"raw_metrics": {
        "queue_time_ms": 1, "generation_time_ms": 3, "time_to_first_token_ms": 2,
    }})
    collection = await collect(smoke, plan, backend, tmp_path)
    assert len(collection.rows) == 28
    assert collection.undispatched_ids == collection.stop_reasons == ()
    assert {row.request_status for row in collection.rows} == {RequestStatus.COMPLETED}
    assert [row.request_id for row in collection.rows] == [a.spec.request_id for a in plan]
    assert set(collection.completed_order) == {a.spec.request_id for a in plan}
    assert len(collection.completed_order) == 28
    assert collection.response_ids == backend.response_ids
    backend.response_ids.clear()
    assert len(collection.response_ids) == 28
    assert collection.started_at.tzinfo is UTC and collection.finished_at.tzinfo is UTC
    assert collection.finished_at >= collection.started_at
    for attempt, row in zip(plan, collection.rows):
        assert row.workload_cell_id == attempt.workload_cell_id
        assert row.metric_qualification is MetricQualification.CLIENT_ONLY
        assert row.metric_source == "client"
        assert row.admitted_concurrency is None and row.admitted_queue_length is None
        assert all(value is None for key, value in row.model_dump().items()
                   if key.startswith("server_"))


async def test_singletons_await_and_each_four_attempt_burst_drains(smoke, plan, tmp_path):
    backend = FakeBackend(delay=0.002)
    collection = await collect(smoke, plan, backend, tmp_path)
    assert backend.maximum == 4 and backend.active == 0
    starts = [event for event in backend.events if event[0] == "start"]
    assert [active for _, _, active in starts[:16]] == [0] * 16
    for offset in (16, 20, 24):
        assert [active for _, _, active in starts[offset:offset + 4]] == [0, 1, 2, 3]
    assert [row.offered_concurrency for row in collection.rows] == [1] * 16 + [1, 2, 3, 4] * 3


@pytest.mark.parametrize("updates,reason", [
    ({"input_tokens": 999}, "input_token_mismatch"),
    ({"output_tokens_actual": 33}, "output_token_mismatch"),
    ({"input_tokens": None}, "completed_usage_missing"),
    ({"output_tokens_actual": None}, "completed_usage_missing"),
])
async def test_token_failure_stops_without_fabricating_undispatched_rows(
    smoke, plan, tmp_path, updates, reason,
):
    collection = await collect(smoke, plan, FakeBackend(updates=updates), tmp_path)
    assert len(collection.rows) == 1
    assert collection.stop_reasons == (reason,)
    assert collection.undispatched_ids == tuple(a.spec.request_id for a in plan[1:])
    if reason == "output_token_mismatch":
        assert collection.rows[0].request_status is RequestStatus.FAILED
        assert collection.rows[0].censored and collection.rows[0].output_tokens_actual == 33


async def test_stop_flag_before_start_has_no_attempt_rows(smoke, plan, tmp_path):
    backend = FakeBackend()
    collection = await collect(smoke, plan, backend, tmp_path, stop_requested=lambda: True)
    assert collection.rows == collection.completed_order == ()
    assert collection.stop_reasons == ("stop_requested",)
    assert len(collection.undispatched_ids) == 28 and backend.specs == []


class PartialBackend(FakeBackend):
    def __init__(self):
        super().__init__()
        self.entered = asyncio.Event()
        self.cleaning = asyncio.Event()
        self.release = asyncio.Event()

    async def generate(self, spec):
        self.specs.append(spec)
        self.entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cleaning.set()
            await self.release.wait()
            return BackendResult(
                request_id=spec.request_id, content="partial-content", input_tokens=None,
                output_tokens_actual=1, client_send_ns=1, client_first_token_ns=2,
                client_received_ns=3, request_status=RequestStatus.CANCELLED, censored=True,
            )


async def test_request_timeout_retains_partial_result_and_stops_at_three_failures(
    smoke, plan, tmp_path,
):
    backend = PartialBackend()
    backend.release.set()
    collection = await collect(smoke, plan, backend, tmp_path, request_timeout_s=0.001)
    assert len(collection.rows) == 3
    assert all(row.request_status is RequestStatus.TIMED_OUT for row in collection.rows)
    assert all(row.output_tokens_actual == 1 and row.client_first_token_ns == 2
               and row.censored for row in collection.rows)
    assert collection.stop_reasons == ("consecutive_failure_limit",)
    assert len(collection.undispatched_ids) == 25


async def test_repeated_user_cancel_drains_once_and_preserves_partial_result(smoke, plan, tmp_path):
    backend = PartialBackend()
    task = asyncio.create_task(collect(smoke, plan, backend, tmp_path))
    await backend.entered.wait()
    task.cancel()
    await backend.cleaning.wait()
    task.cancel()
    await asyncio.sleep(0)
    backend.release.set()
    collection = await task
    assert len(collection.rows) == 1 and len(collection.undispatched_ids) == 27
    assert collection.rows[0].request_status is RequestStatus.CANCELLED
    assert collection.rows[0].output_tokens_actual == 1
    assert collection.stop_reasons == ("user_cancellation",)


async def test_stop_flag_cancels_an_active_attempt(smoke, plan, tmp_path):
    backend = PartialBackend()
    backend.release.set()
    stopped = False
    task = asyncio.create_task(collect(
        smoke, plan, backend, tmp_path, stop_requested=lambda: stopped,
    ))
    await backend.entered.wait()
    stopped = True
    collection = await asyncio.wait_for(task, timeout=1)
    assert len(collection.rows) == 1 and collection.rows[0].output_tokens_actual == 1
    assert collection.stop_reasons == ("stop_requested",)


async def test_phase_budget_cancels_and_retains_partial_evidence(smoke, plan, tmp_path):
    backend = PartialBackend()
    backend.release.set()
    collection = await collect(smoke, plan, backend, tmp_path, phase_timeout_s=0.003)
    assert len(collection.rows) == 1 and collection.rows[0].censored
    assert collection.rows[0].output_tokens_actual == 1
    assert collection.stop_reasons == ("phase_time_limit",)
    assert len(collection.undispatched_ids) == 27


async def test_injected_clock_stops_before_next_dispatch(smoke, plan, tmp_path):
    now = 0.0

    class Backend(FakeBackend):
        async def generate(self, spec):
            nonlocal now
            result = await super().generate(spec)
            now = 601.0
            return result

    collection = await collect(smoke, plan, Backend(), tmp_path, clock=lambda: now)
    assert len(collection.rows) == 1 and collection.stop_reasons == ("phase_time_limit",)


@pytest.mark.parametrize("kwargs", [
    {"request_timeout_s": 121}, {"phase_timeout_s": 601},
    {"request_timeout_s": 0}, {"phase_timeout_s": float("nan")},
])
async def test_test_budget_injection_cannot_expand_real_limits(smoke, plan, tmp_path, kwargs):
    backend = FakeBackend()
    with pytest.raises(ValueError, match="budget|timeout"):
        await collect(smoke, plan, backend, tmp_path, **kwargs)
    assert backend.specs == []


async def test_three_failures_follow_completion_order_not_dispatch_order(smoke, plan, tmp_path):
    lookup = {a.spec.request_id: a.sequence_index for a in plan}

    class Backend(FakeBackend):
        async def generate(self, spec):
            index = lookup[spec.request_id]
            if index == 16:
                await asyncio.Event().wait()
            if index in (17, 18, 19):
                await asyncio.sleep((index - 16) * 0.003)
                raise RuntimeError("controlled failure")
            return await super().generate(spec)

    collection = await collect(smoke, plan, Backend(), tmp_path)
    assert collection.completed_order[16:19] == tuple(a.spec.request_id for a in plan[17:20])
    assert len(collection.rows) == 20 and len(collection.undispatched_ids) == 8
    assert collection.stop_reasons == ("consecutive_failure_limit",)
    assert collection.rows[16].request_status is RequestStatus.CANCELLED
    assert all(row.error_type == "RuntimeError" for row in collection.rows[17:20])


async def test_success_between_failures_resets_completion_order_limit(smoke, plan, tmp_path):
    lookup = {a.spec.request_id: a.sequence_index for a in plan}

    class Backend(FakeBackend):
        async def generate(self, spec):
            index = lookup[spec.request_id]
            if index in (16, 17, 18, 19):
                await asyncio.sleep({16: 0.002, 17: 0.006, 18: 0.008, 19: 0.004}[index])
            if index in (16, 17, 18):
                raise RuntimeError("controlled failure")
            return await super().generate(spec)

    collection = await collect(smoke, plan, Backend(), tmp_path)
    assert collection.completed_order[16:20] == tuple(plan[i].spec.request_id for i in (16, 19, 17, 18))
    assert len(collection.rows) == 28 and collection.stop_reasons == ()


async def test_cancel_during_normalization_retains_completed_row(smoke, plan, tmp_path, monkeypatch):
    from paper1 import pilot

    original = pilot._OneResultBackend.generate
    parent_task = None

    async def cancel_parent(self, spec):
        result = await original(self, spec)
        asyncio.get_running_loop().call_soon(parent_task.cancel)
        return result

    monkeypatch.setattr(pilot._OneResultBackend, "generate", cancel_parent)
    parent_task = asyncio.create_task(collect(smoke, plan, FakeBackend(), tmp_path))
    collection = await parent_task
    assert len(collection.rows) == 1
    assert collection.rows[0].request_status is RequestStatus.COMPLETED
    assert collection.rows[0].output_tokens_actual == 2
    assert collection.stop_reasons == ("user_cancellation",)


async def test_staging_freezes_order_before_dispatch_and_excludes_contents(smoke, plan, tmp_path):
    stage = tmp_path / "client"

    class Backend(FakeBackend):
        async def generate(self, spec):
            frozen = json.loads((stage / "workload.json").read_text())
            assert [a["request_id"] for a in frozen["attempts"]] == [a.spec.request_id for a in plan]
            assert (stage / f"dispatch-{spec.request_id}.json").exists()
            return await super().generate(spec)

    collection = await collect(smoke, plan, Backend(), tmp_path)
    assert len(list(stage.glob("dispatch-*.json"))) == 28
    assert len(list(stage.glob("result-*.json"))) == 28
    assert not (stage / "collection.json").exists()
    smoke.serialize_collection(collection, stage)
    saved = smoke.read_staging_record(stage, "collection.json")
    assert saved["completed_order"] == list(collection.completed_order)
    assert len(saved["rows"]) == 28 and saved["undispatched_ids"] == []
    text = "".join(path.read_text() for path in stage.iterdir())
    assert "private-generated-content" not in text
    assert all(a.spec.prompt not in text for a in plan)
    assert all(a.prompt_sha256 in text for a in plan)
    with pytest.raises(FileExistsError):
        smoke.serialize_collection(collection, stage)


async def test_unresolved_dispatch_is_recoverable_without_fabricating_result(smoke, plan, tmp_path):
    entered = asyncio.Event()
    release = asyncio.Event()

    class Backend(FakeBackend):
        async def generate(self, spec):
            if len(self.specs) == 1:
                entered.set()
                await release.wait()
            return await super().generate(spec)

    backend = Backend()
    task = asyncio.create_task(collect(smoke, plan, backend, tmp_path))
    await entered.wait()
    stage = tmp_path / "client"
    dispatch_ids = {
        smoke.read_staging_record(stage, p.name)["request_id"]
        for p in stage.glob("dispatch-*.json")
    }
    results = [smoke.read_staging_record(stage, p.name) for p in stage.glob("result-*.json")]
    recovered = [RequestRecord.model_validate(result["row"]) for result in results]
    assert len(recovered) == 1 and recovered[0].request_id == plan[0].spec.request_id
    assert dispatch_ids - {row.request_id for row in recovered} == {plan[1].spec.request_id}
    assert not (stage / "collection.json").exists()
    task.cancel()
    collection = await task
    assert len(collection.rows) == 2 and len(collection.undispatched_ids) == 26


@pytest.mark.parametrize("alteration", ["missing", "duplicate", "hash", "group", "path"])
async def test_invalid_inventory_rejected_before_staging_or_dispatch(
    smoke, plan, tmp_path, alteration,
):
    changed = list(plan)
    if alteration == "missing":
        changed.pop()
    elif alteration == "duplicate":
        changed[1] = changed[0]
    elif alteration == "hash":
        changed[0] = replace(changed[0], prompt_sha256="0" * 64)
    elif alteration == "group":
        changed[16] = replace(changed[16], group_index=999)
    else:
        changed[0] = replace(changed[0], spec=replace(changed[0].spec, request_id="../../escape"))
    backend = FakeBackend()
    with pytest.raises(ValueError):
        await collect(smoke, changed, backend, tmp_path)
    assert backend.specs == [] and not (tmp_path / "client").exists()


async def test_existing_staging_or_symlink_cannot_be_overwritten(smoke, plan, tmp_path):
    stage = tmp_path / "client"
    stage.mkdir()
    frozen = stage / "workload.json"
    frozen.write_text("preserve")
    backend = FakeBackend()
    with pytest.raises(FileExistsError):
        await collect(smoke, plan, backend, tmp_path)
    assert frozen.read_text() == "preserve" and backend.specs == []
    outside = tmp_path / "outside"
    outside.mkdir()
    linked = tmp_path / "linked"
    linked.symlink_to(outside, target_is_directory=True)
    with pytest.raises((OSError, ValueError)):
        await smoke.collect_event_smoke(
            plan, backend, run_id="mei-test", seed=11, staging_dir=linked,
            response_ids=backend.response_ids, stop_requested=lambda: False,
        )
    assert list(outside.iterdir()) == [] and backend.specs == []


async def test_forged_cell_rejected_before_staging_or_dispatch(smoke, plan, tmp_path):
    changed = (replace(plan[0], workload_cell_id="unrelated-cell"), *plan[1:])
    backend = FakeBackend()
    with pytest.raises(ValueError, match="cell"):
        await collect(smoke, changed, backend, tmp_path)
    assert backend.specs == [] and not (tmp_path / "client").exists()


async def test_seed_substitution_rejected_before_staging_or_dispatch(smoke, plan, tmp_path):
    backend = FakeBackend()
    with pytest.raises(ValueError, match="identity|seed"):
        await smoke.collect_event_smoke(
            plan, backend, run_id="mei-test", seed=29, staging_dir=tmp_path / "client",
            response_ids=backend.response_ids, stop_requested=lambda: False,
        )
    assert backend.specs == [] and not (tmp_path / "client").exists()


def inject_record_io_failure(smoke, monkeypatch, final_path, failure):
    """Fail actual record I/O once, retaining real partial-write side effects."""
    real_open, real_fdopen, real_fsync = smoke.os.open, smoke.os.fdopen, smoke.os.fsync
    targeted = {}
    failed = False

    def open_file(name, *args, **kwargs):
        fd = real_open(name, *args, **kwargs)
        targeted[fd] = str(name) == final_path.name or (
            str(name).startswith(f".{final_path.name}.") and str(name).endswith(".tmp")
        )
        return fd

    @contextmanager
    def open_handle(fd, *args, **kwargs):
        with real_fdopen(fd, *args, **kwargs) as handle:
            class Handle:
                def __getattr__(self, name):
                    return getattr(handle, name)

                def write(self, data):
                    nonlocal failed
                    if targeted.get(fd) and failure == "partial_write" and not failed:
                        failed = True
                        handle.write(data[:9])
                        handle.flush()
                        raise OSError("injected partial record write")
                    return handle.write(data)

            yield Handle()

    def fsync(fd):
        nonlocal failed
        directory = stat.S_ISDIR(smoke.os.fstat(fd).st_mode)
        selected = (
            failure == "file_fsync" and targeted.get(fd) and not directory
            or failure == "directory_fsync" and directory and final_path.exists()
        )
        if selected and not failed:
            failed = True
            raise OSError("injected record fsync failure")
        return real_fsync(fd)

    monkeypatch.setattr(smoke.os, "open", open_file)
    monkeypatch.setattr(smoke.os, "fdopen", open_handle)
    monkeypatch.setattr(smoke.os, "fsync", fsync)


@pytest.mark.parametrize("record_kind", ["dispatch", "result", "collection"])
@pytest.mark.parametrize("failure", ["partial_write", "file_fsync", "directory_fsync"])
async def test_failed_staging_record_is_unpublished_and_blocked_by_barrier(
    smoke, plan, tmp_path, monkeypatch, record_kind, failure,
):
    backend = FakeBackend()
    stage = tmp_path / "client"
    stage.mkdir()
    unrelated = stage / ".unrelated.tmp"
    unrelated.write_text("preserve unrelated work")
    filename = (
        "collection.json" if record_kind == "collection"
        else f"{record_kind}-{plan[0].spec.request_id}.json"
    )
    final_path = stage / filename
    if record_kind == "collection":
        collection = await collect(smoke, plan, backend, tmp_path)
    inject_record_io_failure(smoke, monkeypatch, final_path, failure)
    if record_kind == "collection":
        with pytest.raises(OSError, match="injected"):
            smoke.serialize_collection(collection, stage)
    else:
        collection = await collect(smoke, plan, backend, tmp_path)
        assert collection.stop_reasons == ("staging_write_failed",)
        if record_kind == "dispatch":
            assert collection.rows == () and backend.specs == []
            assert len(collection.undispatched_ids) == 28
        else:
            assert len(collection.rows) == len(backend.specs) == 1
            assert collection.rows[0].request_status is RequestStatus.COMPLETED
            assert (stage / f"dispatch-{plan[0].spec.request_id}.json").exists()
    assert not final_path.exists()
    assert list(stage.glob(f".{filename}.*.tmp")) == []
    assert unrelated.read_text() == "preserve unrelated work"

    assert (stage / f".{filename}.pending").read_bytes() == b""
    with pytest.raises(ValueError, match="pending publication"):
        smoke.read_staging_record(stage, filename)
    # A failed publication is quarantined, not silently retried or blessed by
    # a second writer after the original I/O fault happens to clear.
    writer = smoke._Staging(stage)
    try:
        with pytest.raises(FileExistsError):
            writer.write(filename, {"request_id": plan[0].spec.request_id})
    finally:
        writer.close()


async def test_staging_publish_never_overwrites_an_existing_symlink(smoke, plan, tmp_path):
    stage = tmp_path / "client"
    stage.mkdir()
    outside = tmp_path / "preserved.json"
    outside.write_text('{"preserve":true}')
    (stage / "workload.json").symlink_to(outside)
    backend = FakeBackend()
    with pytest.raises(FileExistsError):
        await collect(smoke, plan, backend, tmp_path)
    assert (stage / "workload.json").is_symlink()
    assert outside.read_text() == '{"preserve":true}' and backend.specs == []
    assert list(stage.glob(".*.tmp")) == []


async def test_failed_publication_cleanup_keeps_record_uncommitted(
    smoke, plan, tmp_path, monkeypatch,
):
    collection = await collect(smoke, plan, FakeBackend(), tmp_path)
    stage = tmp_path / "client"
    final_path = stage / "collection.json"
    inject_record_io_failure(smoke, monkeypatch, final_path, "directory_fsync")
    real_unlink = smoke.os.unlink

    def deny_final_unlink(name, *args, **kwargs):
        if str(name) == "collection.json":
            raise OSError("injected failed publication cleanup")
        return real_unlink(name, *args, **kwargs)

    monkeypatch.setattr(smoke.os, "unlink", deny_final_unlink)
    with pytest.raises(OSError):
        smoke.serialize_collection(collection, stage)
    assert len(json.loads(final_path.read_text())["rows"]) == 28
    with pytest.raises(ValueError, match="pending publication"):
        smoke.read_staging_record(stage, "collection.json")
    assert list(stage.glob(".collection.json.*.tmp")) == []


async def test_publication_rollback_never_deletes_a_different_inode(
    smoke, plan, tmp_path, monkeypatch,
):
    collection = await collect(smoke, plan, FakeBackend(), tmp_path)
    stage = tmp_path / "client"
    final_path = stage / "collection.json"
    real_fsync = smoke.os.fsync

    def replace_during_directory_fsync(fd):
        if stat.S_ISDIR(smoke.os.fstat(fd).st_mode) and final_path.exists():
            final_path.unlink()
            final_path.write_text("preserve replacement inode")
            raise OSError("injected destination replacement")
        return real_fsync(fd)

    monkeypatch.setattr(smoke.os, "fsync", replace_during_directory_fsync)
    with pytest.raises(OSError, match="replacement"):
        smoke.serialize_collection(collection, stage)
    assert final_path.read_text() == "preserve replacement inode"
    assert list(stage.glob(".collection.json.*.tmp")) == []


async def test_compound_publication_failure_retains_barrier_and_refuses_evidence(
    smoke, plan, tmp_path, monkeypatch,
):
    collection = await collect(smoke, plan, FakeBackend(), tmp_path)
    stage = tmp_path / "client"
    final_path = stage / "collection.json"
    inject_record_io_failure(smoke, monkeypatch, final_path, "directory_fsync")
    real_unlink = smoke.os.unlink

    def deny_final_unlink(name, *args, **kwargs):
        if str(name) == "collection.json":
            raise OSError("injected rollback unlink failure")
        return real_unlink(name, *args, **kwargs)

    def deny_invalidation(fd, length):
        raise OSError("injected invalidation failure")

    monkeypatch.setattr(smoke.os, "unlink", deny_final_unlink)
    monkeypatch.setattr(smoke.os, "ftruncate", deny_invalidation)
    with pytest.raises(OSError):
        smoke.serialize_collection(collection, stage)

    # Reproduce the exact hazard: the leftover bytes look fully valid to a
    # naive JSON parser, but cannot be consumed by the staging protocol.
    assert len(json.loads(final_path.read_text())["rows"]) == 28
    barrier = stage / ".collection.json.pending"
    assert barrier.exists(), "failed publication lost its fail-closed barrier"
    assert barrier.read_bytes() == b""
    with pytest.raises(ValueError, match="pending publication"):
        smoke.read_staging_record(stage, "collection.json")


async def test_checked_staging_reader_accepts_successful_publication(smoke, plan, tmp_path):
    collection = await collect(smoke, plan, FakeBackend(), tmp_path)
    stage = tmp_path / "client"
    smoke.serialize_collection(collection, stage)
    assert hasattr(smoke, "read_staging_record"), "checked staging reader is missing"
    saved = smoke.read_staging_record(stage, "collection.json")
    assert saved["completed_order"] == list(collection.completed_order)
    assert len(saved["rows"]) == 28
    assert list(stage.glob(".*.pending")) == []


async def test_preexisting_pending_barrier_cannot_be_overwritten(smoke, plan, tmp_path):
    collection = await collect(smoke, plan, FakeBackend(), tmp_path)
    stage = tmp_path / "client"
    barrier = stage / ".collection.json.pending"
    barrier.write_bytes(b"preserve pre-existing marker")
    with pytest.raises(FileExistsError):
        smoke.serialize_collection(collection, stage)
    assert barrier.read_bytes() == b"preserve pre-existing marker"
    assert not (stage / "collection.json").exists()


@pytest.mark.parametrize("unsafe", ["directory_symlink", "record_symlink", "pending_symlink", "escape"])
async def test_checked_staging_reader_refuses_unsafe_paths(smoke, plan, tmp_path, unsafe):
    collection = await collect(smoke, plan, FakeBackend(), tmp_path)
    stage = tmp_path / "client"
    smoke.serialize_collection(collection, stage)
    final_name = "collection.json"
    if unsafe == "directory_symlink":
        linked = tmp_path / "linked"
        linked.symlink_to(stage, target_is_directory=True)
        stage = linked
    elif unsafe == "record_symlink":
        linked = stage / "linked.json"
        linked.symlink_to(stage / final_name)
        final_name = "linked.json"
    elif unsafe == "pending_symlink":
        (stage / ".collection.json.pending").symlink_to(tmp_path / "missing")
    else:
        final_name = "../client/collection.json"
    assert hasattr(smoke, "read_staging_record"), "checked staging reader is missing"
    with pytest.raises((OSError, ValueError)):
        smoke.read_staging_record(stage, final_name)
