"""Offline lifecycle ownership, order, deadlines and retained-state regressions."""

import asyncio
import errno
import json
import signal
import socket
import subprocess
import time
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from paper1 import engine_overhead_aggregate as aggregate
from paper1 import engine_overhead_lifecycle as lifecycle
from paper1 import engine_overhead_server_worker as server
from paper1.engine_overhead_artifacts import publish_condition_bundle
from paper1.engine_overhead_collection import collect_overhead_condition
from paper1.engine_overhead_evidence import LifecycleRecord
from paper1.engine_overhead_prepare import load_overhead_manifest
from paper1.engine_overhead_source import ProtectedSourceFile
from tests.test_engine_overhead_collection import Backend
from tests.test_engine_overhead_prepare import _prepare, fake_runtime_installation  # noqa: F401
from tests.test_engine_overhead_prepare import (
    preparation_inputs as preparation_inputs_fixture,  # noqa: F401
)


@pytest.fixture(name="prepared")
def _prepared(request, tmp_path):
    manifest = _prepare(request.getfixturevalue("preparation_inputs_fixture"), tmp_path / "prepared")
    return manifest, load_overhead_manifest(manifest)


class Clock:
    def __init__(self):
        self.now = 100.0
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        assert seconds >= 0
        self.sleeps.append(seconds)
        self.now += seconds


class Harness:
    def __init__(self, prepared, monkeypatch, *, failure=None, position=1):
        self.manifest, self.prep = prepared
        self.clock = Clock()
        self.events = []
        self.children = []
        self.failure, self.position = failure, position
        self.index = 0
        self.listener_checks = 0
        monkeypatch.setenv("PAPER1_OVERHEAD_AUTHORIZED_MANIFEST_SHA256",
                           sha256(self.manifest.read_bytes()).hexdigest())
        monkeypatch.setattr(lifecycle, "listener_available", self.listener)
        monkeypatch.setattr(lifecycle, "listener_owner", self.listener_owner)
        monkeypatch.setattr(lifecycle, "server_ready", lambda *args, **kwargs: True)
        real_engine = lifecycle.verify_engine_evidence
        real_execution = lifecycle.finalize_execution
        real_publish = lifecycle.publish_condition_bundle

        def engine(*args, **kwargs):
            result = real_engine(*args, **kwargs)
            self.events.append("engine_evidence_verified")
            return result

        def execution(*args, **kwargs):
            result = real_execution(*args, **kwargs)
            self.events.append("execution_finalized")
            return result

        def publish(**kwargs):
            if self.fails("publication"):
                raise OSError("injected")
            result = real_publish(**kwargs)
            self.events.append("bundle_published")
            if self.fails("after_publication"):
                raise OSError("injected after commit")
            return result

        def validate(bundle, report_root):
            # Task 6 has independent semantic tests. This lifecycle boundary fake
            # emits an immutable report and verifies dispatch only for C bundles.
            assert json.loads((bundle / "manifest.json").read_bytes())["condition"] == "C"
            if self.fails("validation"):
                raise ValueError("injected")
            report = SimpleNamespace(status="OVERHEAD_CONDITION_VERIFIED",
                                     to_json_bytes=lambda: b'{"fixture_report":true}\n')
            path = report_root / (bundle.name + "-condition-validation.json")
            path.write_bytes(b'{"substituted":true}\n' if self.fails("report_swap") else report.to_json_bytes())
            self.events.append("C_report_published_if_C")
            return report

        monkeypatch.setattr(lifecycle, "verify_engine_evidence", engine)
        monkeypatch.setattr(lifecycle, "finalize_execution", execution)
        monkeypatch.setattr(lifecycle, "publish_condition_bundle", publish)
        monkeypatch.setattr(lifecycle, "validate_overhead_condition_bundle", validate)

    def fails(self, kind):
        return self.failure == kind and self.index == self.position

    def listener(self, *args):
        self.listener_checks += 1
        return self.failure != "occupied"

    def listener_owner(self, *args, timeout):
        assert 0 < timeout <= 3
        self.events.append("listener_release_verified")
        return 999999 if self.failure == "occupied" or self.fails("listener") else None

    def power(self):
        self.events.append("power")
        return {"ac_power": not self.fails("power"), "low_power_mode": False,
                "thermal_warning": None, "raw": "fixture capture"}

    def factory(self, argv, **kwargs):
        assert argv[1] == "-S"
        kind = "server" if argv[3].endswith("server_worker") else "client"
        if kind == "server":
            self.index += 1
            if self.fails("launch"):
                raise OSError("injected")
        run = self.prep.plan.runs[self.index - 1]
        assert argv[argv.index("--condition-run-id") + 1] == run.run_id
        assert kwargs["start_new_session"] is True
        assert kwargs["stderr"] == subprocess.STDOUT
        kwargs["stdout"].write((kind + " fixture log\n").encode())
        process = FakeProcess(self, kind, 1000 + len(self.children))
        self.children.append(process)
        self.events.append(kind + "_started")
        stage = Path(self.prep.paths["staging_root"]) / run.run_id
        if kind == "server":
            payload = server.expected_startup(self.prep, run, process.pid)
            if self.fails("startup"):
                payload["pid"] += 1
            server.atomic_publish(stage / "server-startup.json", server.canonical(payload))
        else:
            assert kwargs["env"]["PAPER1_OVERHEAD_AUTHORIZED_MANIFEST_SHA256"] == sha256(self.manifest.read_bytes()).hexdigest()
            deadline = float(kwargs["env"]["PAPER1_OVERHEAD_ABSOLUTE_CONDITION_DEADLINE"])
            assert 0 < deadline <= min(self.clock() + 240, self.deadline)
            ids = {}
            asyncio.run(collect_overhead_condition(run, Backend(ids), staging_dir=stage / "client",
                response_ids=ids, stop_requested=lambda: False,
                clock=self.clock, condition_deadline=deadline))
            if run.condition.value == "C" or self.fails("placeholder"):
                engine = stage / "engine"
                engine.mkdir()
                (engine / "events.jsonl").write_bytes(b"{}\n")
                (engine / "joins.json").write_bytes(b"[]\n")
                health = {"enabled": True, "sealed": True, "flushed": not self.fails("flush"),
                          "flush_failed": False, "flush_error": None}
                if not self.fails("missing_flush"):
                    (engine / "recorder-health.json").write_text(json.dumps(health))
            if not self.fails("resistant"):
                process.returncode = 3 if self.fails("client") else 0
                self.events.append("workload_finished")
            if self.fails("server_exit"):
                self.children[-2].returncode = 0
            if self.fails("server_signal"):
                self.children[-2].returncode = -signal.SIGTERM
        return process

    def run(self, deadline=3700):
        self.deadline = deadline
        return lifecycle.run_inner_lifecycle(self.manifest, absolute_study_deadline=deadline,
            process_factory=self.factory, clock=self.clock, sleep=self.clock.sleep,
            power_check=self.power)


class FakeProcess:
    def __init__(self, harness, kind, pid):
        self.harness, self.kind, self.pid = harness, kind, pid
        self.returncode = None
        self.killed = False
        self.reaped = False

    def poll(self):
        if self.kind == "client" and self.harness.fails("delayed") and self.harness.clock() < 161:
            return None
        return self.returncode

    def terminate(self):
        if not self.harness.fails("resistant") and not self.harness.fails("cleanup"):
            condition = self.harness.prep.plan.runs[self.harness.index - 1].condition.value
            self.returncode = -signal.SIGTERM if self.kind == "server" and condition in {"A", "B"} else 0

    def kill(self):
        self.killed = True
        if not self.harness.fails("cleanup"):
            self.returncode = -signal.SIGKILL

    def wait(self, timeout):
        assert 0 <= timeout <= 30
        if self.returncode is None:
            self.harness.clock.sleep(timeout)
            raise subprocess.TimeoutExpired(self.kind, timeout)
        self.reaped = True
        self.harness.events.append(self.kind + "_stopped_reaped")
        return self.returncode


def test_exact_schedule_fresh_processes_cleanup_order_and_atomic_record(prepared, monkeypatch):
    h = Harness(prepared, monkeypatch)
    record = h.run()
    assert record.lifecycle_outcome == "COMPLETE"
    assert "".join(r.condition.value for r in record.condition_runs) == "ABCACBBACBCACABCBA"
    assert (record.attempted_launches, record.completed_launches, record.cooldowns_completed) == (18, 18, 17)
    assert len(h.children) == 36 and len({p.pid for p in h.children}) == 36
    assert all(p.reaped for p in h.children)
    assert sum(h.clock.sleeps) == 510
    assert h.events[0] == "power"
    for index, run in enumerate(h.prep.plan.runs):
        start = h.events.index("server_started")
        events = h.events[:start]
        assert events[-1] == "power"
        h.events = h.events[start + 1:]
        wanted = ["client_started", "workload_finished", "client_stopped_reaped",
                  "server_stopped_reaped", "engine_evidence_verified", "listener_release_verified",
                  "power", "execution_finalized", "bundle_published"]
        if run.condition.value == "C":
            wanted.append("C_report_published_if_C")
        assert h.events[:len(wanted)] == wanted
        h.events = h.events[len(wanted):]
        ref = record.condition_runs[index]
        assert ref.state.value == ("C_VALIDATED" if run.condition.value == "C" else "BUNDLE_PUBLISHED")
        assert ref.condition_bundle == "live/condition-bundles/" + run.run_id
    path = Path(h.prep.paths["lifecycle_root"]) / "lifecycle.json"
    assert LifecycleRecord.from_json_bytes(path.read_bytes()) == record
    with pytest.raises(FileExistsError):
        h.run()
    assert len(h.children) == 36


async def test_startup_hash_inventory_is_globally_sorted_before_execution_finalization(prepared):
    """Break caught: traversal-ordered nested source hashes must not reach the execution schema."""
    _, preparation = prepared
    run = preparation.plan.runs[0]
    protected = (
        ProtectedSourceFile("A", "mlx_lm/__init__.py", "a" * 64, 1),
        ProtectedSourceFile("A", "mlx_lm/cli.py", "b" * 64, 2),
        ProtectedSourceFile("A", "mlx_lm/generate.py", "c" * 64, 3),
        ProtectedSourceFile("A", "mlx_lm/server.py", "d" * 64, 4),
        ProtectedSourceFile("A", "mlx_lm/chat_templates/chatml.py", "e" * 64, 5),
    )
    preparation = replace(
        preparation,
        source_preparation=replace(preparation.source_preparation, protected_files=protected),
    )
    stage = Path(preparation.paths["staging_root"]) / run.run_id
    stage.mkdir()
    startup_path = stage / "server-startup.json"
    startup = server.expected_startup(preparation, run, pid=101)
    server.atomic_publish(startup_path, server.canonical(startup))
    assert server.read_startup(startup_path, preparation, run, 101) == startup

    response_ids = {}
    started = datetime.now(UTC)
    collection = await collect_overhead_condition(
        run, Backend(response_ids), staging_dir=stage / "client", response_ids=response_ids,
        stop_requested=lambda: False, condition_deadline=time.monotonic() + 2,
    )
    execution = lifecycle.finalize_execution(
        preparation, run, startup, collection, (),
        SimpleNamespace(pid=101, returncode=0), SimpleNamespace(pid=102, returncode=0),
        started, (False, None),
    )

    assert [item.relative_path for item in execution.protected_source_hashes] == [
        "mlx_lm/__init__.py",
        "mlx_lm/chat_templates/chatml.py",
        "mlx_lm/cli.py",
        "mlx_lm/generate.py",
        "mlx_lm/server.py",
    ]


async def test_nested_source_hashes_publish_and_match_preparation(request, tmp_path):
    """Break caught: all provenance comparisons need execution's lexical source-digest order."""
    preparation_inputs = request.getfixturevalue("preparation_inputs_fixture")
    source, _ = preparation_inputs
    template = source / "chat_templates/chatml.py"
    template.parent.mkdir()
    template.write_text("CHAT_TEMPLATE = 'fixture'\n", encoding="utf-8")
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    preparation = load_overhead_manifest(manifest)
    run = preparation.plan.runs[0]
    stage = Path(preparation.paths["staging_root"]) / run.run_id
    stage.mkdir()
    startup_path = stage / "server-startup.json"
    startup = server.expected_startup(preparation, run, pid=101)
    server.atomic_publish(startup_path, server.canonical(startup))
    assert server.read_startup(startup_path, preparation, run, 101) == startup

    response_ids = {}
    started = datetime.now(UTC)
    collection = await collect_overhead_condition(
        run, Backend(response_ids), staging_dir=stage / "client", response_ids=response_ids,
        stop_requested=lambda: False, condition_deadline=time.monotonic() + 2,
    )
    execution = lifecycle.finalize_execution(
        preparation, run, startup, collection, (),
        SimpleNamespace(pid=101, returncode=0), SimpleNamespace(pid=102, returncode=0),
        started, (False, None),
    )
    publish_condition_bundle(
        preparation=preparation, collection=collection, execution=execution,
        client_staging=stage / "client", engine_staging=None,
        condition_bundle_dir=Path(preparation.paths["condition_bundle_root"]) / run.run_id,
    )
    assert aggregate._execution_matches_preparation(execution, preparation, run)


# Break caught: a published token/finish mismatch must prevent the next launch,
# including when the second observed condition is A or C, not only B.
@pytest.mark.parametrize("position", [2, 5, 8, 11, 14, 17])
@pytest.mark.parametrize("attempt_index,changes", [
    (0, {"output_tokens_actual": 4}),
    (4, {"finish_reason": "length"}),
    (8, {"output_tokens_actual": 4}),
])
def test_pair_mismatch_stops_after_publication_before_next_condition(
    prepared, monkeypatch, position, attempt_index, changes,
):
    h = Harness(prepared, monkeypatch)
    run = h.prep.plan.runs[position - 1]
    pair_key = run.attempts[attempt_index].pair_key
    original_generate = Backend.generate

    async def generate(backend, spec):
        result = await original_generate(backend, spec)
        if h.index == position and spec.request_id == pair_key:
            return replace(result, **changes)
        return result

    monkeypatch.setattr(Backend, "generate", generate)
    record = h.run()
    assert record.lifecycle_outcome == "FAILED"
    assert record.stop_reasons == ("cross_condition_token_finish_mismatch",)
    assert (record.attempted_launches, record.completed_launches) == (position, position)
    assert record.cooldowns_completed == position - 1
    assert (record.retries, record.replacements, record.extra_blocks) == (0, 0, 0)
    assert len(h.children) == 2 * position
    assert all(child.reaped for child in h.children)
    assert all(ref.state.value == "PLANNED_NOT_STARTED" for ref in record.condition_runs[position:])
    ref = record.condition_runs[position - 1]
    assert ref.state.value == ("C_VALIDATED" if run.condition.value == "C" else "BUNDLE_PUBLISHED")
    bundle = h.manifest.parent / ref.condition_bundle
    published = lifecycle.attest_condition_bundle(
        bundle, expected_manifest_sha256=ref.condition_bundle_manifest_sha256,
    )
    rows = [json.loads(line) for line in (published.path / "requests.jsonl").read_bytes().splitlines()]
    row = next(row for row in rows if row["pair_key"] == pair_key)
    assert all(row[field] == value for field, value in changes.items())
    assert h.events[-1] == ("C_report_published_if_C" if run.condition.value == "C" else "bundle_published")
    path = Path(h.prep.paths["lifecycle_root"]) / "lifecycle.json"
    assert LifecycleRecord.from_json_bytes(path.read_bytes()) == record


# Break caught: comparison must consume verified published evidence, not a
# pre-publication collection or a stale cached copy of earlier paired rows.
@pytest.mark.parametrize("corruption", ["current_checksum", "earlier_checksum", "current_missing"])
def test_pair_comparison_fails_closed_on_unreadable_retained_evidence(prepared, monkeypatch, corruption):
    h = Harness(prepared, monkeypatch)
    original_publish = lifecycle.publish_condition_bundle

    def publish(**kwargs):
        published = original_publish(**kwargs)
        if h.index == 2:
            run = h.prep.plan.runs[0 if corruption == "earlier_checksum" else 1]
            bundle = Path(h.prep.paths["condition_bundle_root"]) / run.run_id
            requests = bundle / "requests.jsonl"
            if corruption == "current_missing":
                bundle.chmod(0o755)
                requests.rename(bundle / "requests-retained.jsonl")
            else:
                requests.chmod(0o644)
                requests.write_bytes(requests.read_bytes() + b"\n")
        return published

    monkeypatch.setattr(lifecycle, "publish_condition_bundle", publish)
    record = h.run()
    assert record.lifecycle_outcome == "FAILED"
    assert record.stop_reasons == ("pairing_evidence_invalid",)
    assert record.attempted_launches == record.completed_launches == 2
    assert len(h.children) == 4 and all(child.reaped for child in h.children)
    assert [ref.state.value for ref in record.condition_runs[:2]] == ["BUNDLE_PUBLISHED"] * 2
    assert all(ref.state.value == "PLANNED_NOT_STARTED" for ref in record.condition_runs[2:])
    path = Path(h.prep.paths["lifecycle_root"]) / "lifecycle.json"
    assert LifecycleRecord.from_json_bytes(path.read_bytes()) == record


@pytest.mark.parametrize("position", range(1, 19))
def test_failure_at_each_launch_retains_exact_eighteen_refs(prepared, monkeypatch, position):
    h = Harness(prepared, monkeypatch, failure="launch", position=position)
    record = h.run()
    assert record.lifecycle_outcome == "FAILED"
    assert len(record.condition_runs) == 18
    for i, ref in enumerate(record.condition_runs, 1):
        expected = ("C_VALIDATED" if ref.condition.value == "C" else "BUNDLE_PUBLISHED") if i < position else (
            "STARTED_NO_BUNDLE" if i == position else "PLANNED_NOT_STARTED")
        assert ref.state.value == expected


@pytest.mark.parametrize("failure,position,state", [
    ("startup", 1, "STARTED_NO_BUNDLE"), ("client", 1, "STARTED_NO_BUNDLE"),
    ("server_exit", 1, "STARTED_NO_BUNDLE"),
    ("server_signal", 2, "STARTED_NO_BUNDLE"),
    ("flush", 3, "STARTED_NO_BUNDLE"), ("missing_flush", 3, "STARTED_NO_BUNDLE"),
    ("placeholder", 1, "STARTED_NO_BUNDLE"), ("placeholder", 2, "STARTED_NO_BUNDLE"),
    ("validation", 3, "BUNDLE_PUBLISHED"), ("publication", 1, "STARTED_NO_BUNDLE"),
    ("report_swap", 3, "BUNDLE_PUBLISHED"),
    ("power", 1, "STARTED_NO_BUNDLE"), ("listener", 1, "STARTED_NO_BUNDLE"),
    ("cleanup", 1, "STARTED_NO_BUNDLE"), ("resistant", 1, "STARTED_NO_BUNDLE"),
])
def test_failure_stops_new_dispatch_at_exact_publication_state(prepared, monkeypatch, failure, position, state):
    h = Harness(prepared, monkeypatch, failure=failure, position=position)
    record = h.run()
    assert record.lifecycle_outcome != "COMPLETE"
    assert record.condition_runs[position - 1].state.value == state
    assert all(r.state.value == "PLANNED_NOT_STARTED" for r in record.condition_runs[position:])
    assert len(h.children) <= position * 2
    if failure in {"resistant", "cleanup"}:
        assert any(p.killed for p in h.children)
        assert h.clock() <= 340
    if failure == "resistant":
        assert all(p.reaped for p in h.children)


def test_occupied_port_is_not_killed_or_substituted(prepared, monkeypatch):
    h = Harness(prepared, monkeypatch, failure="occupied")
    record = h.run()
    assert not h.children
    assert all(r.state.value == "PLANNED_NOT_STARTED" for r in record.condition_runs)
    assert not record.listener_released


# Break caught: a default bind can reject a recently released endpoint even
# though the frozen ThreadingHTTPServer-style reusable bind would succeed.
def test_listener_available_matches_threading_http_server_reuse_before_bind(monkeypatch):
    calls = []

    class TimeWaitSocket:
        def __init__(self, family, kind):
            assert (family, kind) == (socket.AF_INET, socket.SOCK_STREAM)
            self.reusable = False

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def setsockopt(self, level, option, value):
            calls.append(("setsockopt", level, option, value))
            assert (level, option, value) == (socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.reusable = True

        def bind(self, address):
            calls.append(("bind", address))
            if not self.reusable:
                raise OSError("default bind rejected TIME_WAIT")

    monkeypatch.setattr(lifecycle, "socket", SimpleNamespace(
        AF_INET=socket.AF_INET,
        SOCK_STREAM=socket.SOCK_STREAM,
        SOL_SOCKET=socket.SOL_SOCKET,
        SO_REUSEADDR=socket.SO_REUSEADDR,
        socket=TimeWaitSocket,
    ))
    preparation = SimpleNamespace(environment_contract={"http": {"host": "127.0.0.1", "port": 8080}})

    assert lifecycle.listener_available(preparation)
    assert calls == [
        ("setsockopt", socket.SOL_SOCKET, socket.SO_REUSEADDR, 1),
        ("bind", ("127.0.0.1", 8080)),
    ]


# Break caught: reuse matching must not permit launch over an existing LISTEN
# owner; the preflight must reject it before creating or acting on a child.
def test_prelaunch_rejects_occupied_listener_without_child_action(prepared, monkeypatch):
    real_available = lifecycle.listener_available
    h = Harness(prepared, monkeypatch)
    calls = []

    class OccupiedSocket:
        def __init__(self, family, kind):
            assert (family, kind) == (socket.AF_INET, socket.SOCK_STREAM)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def setsockopt(self, level, option, value):
            calls.append(("setsockopt", level, option, value))
            assert (level, option, value) == (socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

        def bind(self, address):
            calls.append(("bind", address))
            raise OSError(errno.EADDRINUSE, "existing LISTEN owner")

    monkeypatch.setattr(lifecycle, "listener_available", real_available)
    monkeypatch.setattr(lifecycle, "socket", SimpleNamespace(
        AF_INET=socket.AF_INET,
        SOCK_STREAM=socket.SOCK_STREAM,
        SOL_SOCKET=socket.SOL_SOCKET,
        SO_REUSEADDR=socket.SO_REUSEADDR,
        socket=OccupiedSocket,
    ))

    record = h.run()

    assert record.stop_reasons == ("occupied_listener",)
    assert not h.children
    assert all(ref.state.value == "PLANNED_NOT_STARTED" for ref in record.condition_runs)
    assert calls == [
        ("setsockopt", socket.SOL_SOCKET, socket.SO_REUSEADDR, 1),
        ("bind", ("127.0.0.1", 8080)),
    ]


def test_study_deadline_clips_condition_and_partial_cooldown(prepared, monkeypatch):
    h = Harness(prepared, monkeypatch)
    record = h.run(deadline=115)
    assert record.deadline_exhausted
    assert record.cooldowns_completed == 0
    assert record.attempted_launches == 1
    assert h.clock() <= 115


def test_absent_capability_never_spawns(prepared, monkeypatch):
    h = Harness(prepared, monkeypatch)
    monkeypatch.delenv("PAPER1_OVERHEAD_AUTHORIZED_MANIFEST_SHA256")
    with pytest.raises(ValueError):
        h.run()
    assert not h.children


def test_running_power_samples_are_in_execution_and_raw_capture_is_retained(prepared, monkeypatch):
    h = Harness(prepared, monkeypatch, failure="delayed")
    record = h.run()
    assert record.lifecycle_outcome == "COMPLETE"
    bundle = prepared[0].parent / record.condition_runs[0].condition_bundle
    execution = json.loads((bundle / "condition-execution.json").read_bytes())
    assert [p["stage"] for p in execution["power_samples"]] == [
        "PRE_LAUNCH", "RUNNING", "RUNNING", "POST_CONDITION"]
    stage = Path(h.prep.paths["staging_root"]) / h.prep.plan.runs[0].run_id
    for i, sample in enumerate(execution["power_samples"]):
        assert sha256((stage / f"power-{i:03d}-{sample['stage']}.txt").read_bytes()).hexdigest() == sample["raw_capture_sha256"]


@pytest.mark.parametrize("position", range(1, 19))
def test_error_after_atomic_bundle_commit_retains_publication_state(prepared, monkeypatch, position):
    h = Harness(prepared, monkeypatch, failure="after_publication", position=position)
    record = h.run()
    assert record.lifecycle_outcome == "FAILED"
    assert record.condition_runs[position - 1].state.value == "BUNDLE_PUBLISHED"
    assert all(r.state.value == "PLANNED_NOT_STARTED" for r in record.condition_runs[position:])


def test_signal_stops_dispatch_reaps_and_finalizes(prepared, monkeypatch):
    h = Harness(prepared, monkeypatch, failure="resistant")
    original_sleep = h.clock.sleep

    def interrupted_sleep(seconds):
        original_sleep(seconds)
        signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)

    h.clock.sleep = interrupted_sleep
    before = signal.getsignal(signal.SIGTERM)
    record = h.run()
    assert record.lifecycle_outcome == "STOPPED"
    assert record.stop_reasons == ("signal_15",)
    assert record.attempted_launches == 1
    assert all(p.reaped for p in h.children)
    assert signal.getsignal(signal.SIGTERM) == before


def test_listener_probe_error_still_finalizes_failure_record(prepared, monkeypatch):
    h = Harness(prepared, monkeypatch)

    def broken(*args, **kwargs):
        raise OSError("probe failure")

    monkeypatch.setattr(lifecycle, "listener_available", broken)
    monkeypatch.setattr(lifecycle, "listener_owner", broken)
    record = h.run()
    assert record.lifecycle_outcome == "FAILED"
    assert not record.listener_released
    assert len(record.condition_runs) == 18


# Break caught: TIME_WAIT-like bind rejection after reap is not a LISTEN owner,
# in either normal cleanup or finalization after an earlier client failure.
@pytest.mark.parametrize("failure", [None, "client"])
def test_cleanup_release_uses_owner_absence_not_post_reap_bind(prepared, monkeypatch, failure):
    real_available, real_owner = lifecycle.listener_available, lifecycle.listener_owner
    h = Harness(prepared, monkeypatch, failure=failure)
    binds, probes = [], []

    class Socket:
        def __init__(self, family, kind):
            assert (family, kind) == (lifecycle.socket.AF_INET, lifecycle.socket.SOCK_STREAM)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def setsockopt(self, level, option, value):
            assert (level, option, value) == (
                lifecycle.socket.SOL_SOCKET, lifecycle.socket.SO_REUSEADDR, 1,
            )

        def bind(self, address):
            binds.append(address)
            if h.events[-1] != "power":
                raise OSError("address unavailable after reap")

    def probe(*args, **kwargs):
        assert h.children and all(child.reaped for child in h.children)
        probes.append(kwargs["timeout"])
        return SimpleNamespace(returncode=1, stdout="", stderr="")

    monkeypatch.setattr(lifecycle, "listener_available", real_available)
    monkeypatch.setattr(lifecycle, "listener_owner", real_owner)
    monkeypatch.setattr(lifecycle, "socket", SimpleNamespace(
        AF_INET=lifecycle.socket.AF_INET,
        SOCK_STREAM=lifecycle.socket.SOCK_STREAM,
        SOL_SOCKET=lifecycle.socket.SOL_SOCKET,
        SO_REUSEADDR=lifecycle.socket.SO_REUSEADDR,
        socket=Socket,
    ))
    monkeypatch.setattr(lifecycle.subprocess, "run", probe)
    record = h.run()
    assert record.listener_released and record.no_owned_processes
    assert record.stop_reasons == (() if failure is None else ("client_failed",))
    assert record.lifecycle_outcome == ("COMPLETE" if failure is None else "FAILED")
    count = 18 if failure is None else 1
    assert binds == [("127.0.0.1", 8080)] * count
    assert len(probes) == count and all(0 < timeout <= 3 for timeout in probes)
    assert record.attempted_launches == count
    assert record.completed_launches == (18 if failure is None else 0)
    assert len(h.children) == 2 * count and all(child.reaped for child in h.children)
    if failure is not None:
        assert record.condition_runs[0].state.value == "STARTED_NO_BUNDLE"
        assert all(ref.state.value == "PLANNED_NOT_STARTED" for ref in record.condition_runs[1:])
    path = Path(h.prep.paths["lifecycle_root"]) / "lifecycle.json"
    assert LifecycleRecord.from_json_bytes(path.read_bytes()) == record


def test_prelaunch_bind_unavailable_stops_even_when_owner_absent(prepared, monkeypatch):
    # Break caught: replacing pre-launch bind with owner absence permits an
    # endpoint that cannot actually be bound to launch.
    h = Harness(prepared, monkeypatch, failure="occupied")
    monkeypatch.setattr(lifecycle, "listener_owner", lambda *args, **kwargs: None)
    record = h.run()
    assert record.lifecycle_outcome == "FAILED"
    assert record.stop_reasons == ("occupied_listener",)
    assert not h.children and h.listener_checks == 1
    assert record.attempted_launches == record.completed_launches == 0
    assert all(ref.state.value == "PLANNED_NOT_STARTED" for ref in record.condition_runs)


@pytest.mark.parametrize("failure", [None, "client"])
@pytest.mark.parametrize("evidence,reason", [
    ("owned", "listener_leak"), ("foreign", "listener_leak"),
    ("malformed", "listener_probe_failed"), ("stderr", "listener_probe_failed"),
    ("empty_success", "listener_probe_failed"), ("nonempty_absent", "listener_probe_failed"),
    ("error", "listener_probe_failed"), ("timeout", "listener_probe_failed"),
])
def test_cleanup_release_fails_closed_without_next_dispatch(
    prepared, monkeypatch, failure, evidence, reason,
):
    # Break caught: ambiguous/failed ownership evidence or any remaining owner
    # must not publish a bundle, dispatch another condition, or escape finalization.
    real_owner = lifecycle.listener_owner
    h = Harness(prepared, monkeypatch, failure=failure)
    probes = []

    def probe(*args, **kwargs):
        assert all(child.reaped for child in h.children)
        probes.append(kwargs["timeout"])
        if evidence == "error":
            raise OSError("injected ownership error")
        if evidence == "timeout":
            raise subprocess.TimeoutExpired("lsof", kwargs["timeout"])
        pid = 1000 if evidence == "owned" else 999999
        output = f"p{pid}\nf3\nn127.0.0.1:8080\nTST=LISTEN\nTQR=0\nTQS=0\n"
        if evidence == "malformed":
            output += "TQR=0\n"
        return SimpleNamespace(
            returncode=1 if evidence == "nonempty_absent" else 0,
            stdout="" if evidence == "empty_success" else output,
            stderr="diagnostic" if evidence == "stderr" else "",
        )

    monkeypatch.setattr(lifecycle, "listener_owner", real_owner)
    monkeypatch.setattr(lifecycle.subprocess, "run", probe)
    record = h.run()
    assert record.lifecycle_outcome == "FAILED"
    assert record.stop_reasons == tuple(sorted([reason] + (["client_failed"] if failure else [])))
    assert record.no_owned_processes and not record.listener_released
    assert (record.attempted_launches, record.completed_launches, record.cooldowns_completed) == (1, 0, 0)
    assert len(h.children) == 2 and all(child.reaped for child in h.children)
    assert len(probes) == 1 and 0 < probes[0] <= 3
    assert h.listener_checks == 1
    assert record.condition_runs[0].state.value == "STARTED_NO_BUNDLE"
    assert all(ref.state.value == "PLANNED_NOT_STARTED" for ref in record.condition_runs[1:])
    assert not list(Path(h.prep.paths["condition_bundle_root"]).iterdir())
    path = Path(h.prep.paths["lifecycle_root"]) / "lifecycle.json"
    assert LifecycleRecord.from_json_bytes(path.read_bytes()) == record


@pytest.mark.parametrize("failure", [None, "client"])
@pytest.mark.parametrize("budget", ["cleanup", "condition", "study"])
@pytest.mark.parametrize("remaining,overrun", [(0.25, False), (0.0, False), (0.25, True)])
def test_cleanup_release_respects_existing_deadline(
    prepared, monkeypatch, failure, budget, remaining, overrun,
):
    # Break caught: reaping cannot reset the cleanup allowance; no probe may
    # start at expiry, and absence returned at/after expiry is not evidence.
    real_owner = lifecycle.listener_owner
    h = Harness(prepared, monkeypatch, failure=failure)
    original_stop, original_factory = lifecycle.stop_owned, h.factory
    end = {"cleanup": 130.0, "condition": 340.0, "study": 100.5}[budget]
    probes = []

    def launch(argv, **kwargs):
        process = original_factory(argv, **kwargs)
        if process.kind == "client" and budget == "condition":
            h.clock.now = 339.0
        return process

    def stop(process, **kwargs):
        result = original_stop(process, **kwargs)
        if process is not None and process.kind == "server":
            assert kwargs["deadline"] == end
            h.clock.now = end - remaining
        return result

    def probe(*args, **kwargs):
        probes.append(kwargs["timeout"])
        assert 0 < kwargs["timeout"] <= end - h.clock()
        if overrun:
            h.clock.sleep(kwargs["timeout"])
        return SimpleNamespace(returncode=1, stdout="", stderr="")

    h.factory = launch
    monkeypatch.setattr(lifecycle, "stop_owned", stop)
    monkeypatch.setattr(lifecycle, "listener_owner", real_owner)
    monkeypatch.setattr(lifecycle.subprocess, "run", probe)
    # Stop a successful normal cleanup at publication, so this test isolates
    # the first condition's probe budget without beginning another condition.
    if failure is None:
        h.failure = "publication"
    record = h.run(deadline=end if budget == "study" else 3700)
    expired = remaining == 0 or overrun
    assert record.listener_released is not expired
    assert record.no_owned_processes
    assert record.lifecycle_outcome == ("STOPPED" if expired and budget == "study" else "FAILED")
    reasons = (["client_failed"] if failure else (
        [] if expired else ["bundle_commit_unattestable", "lifecycle_error"]))
    if expired:
        if failure is None and remaining == 0 and budget != "cleanup":
            reasons.append(budget + "_deadline")
        else:
            reasons.append("cleanup_deadline")
        if budget == "study":
            reasons.append("study_deadline")
    assert record.stop_reasons == tuple(sorted(set(reasons)))
    assert probes == ([] if remaining == 0 else [remaining])
    assert h.clock() <= end and h.listener_checks == 1
    assert record.attempted_launches == 1 and record.completed_launches == 0
    assert len(h.children) == 2 and all(child.reaped for child in h.children)
    assert record.condition_runs[0].state.value == "STARTED_NO_BUNDLE"
    assert all(ref.state.value == "PLANNED_NOT_STARTED" for ref in record.condition_runs[1:])
    path = Path(h.prep.paths["lifecycle_root"]) / "lifecycle.json"
    assert LifecycleRecord.from_json_bytes(path.read_bytes()) == record


def test_terminate_error_still_kills_and_reaps_only_owned_child():
    clock = Clock()
    calls = []

    class Process:
        def poll(self):
            return None

        def terminate(self):
            calls.append("terminate")
            raise OSError("cannot terminate")

        def kill(self):
            calls.append("kill")

        def wait(self, timeout):
            calls.append("wait")
            return -9

    assert lifecycle.stop_owned(Process(), deadline=130, clock=clock)
    assert calls == ["terminate", "kill", "wait"]


def test_default_power_capture_clips_every_command_and_retains_unknown(monkeypatch):
    calls = []

    def capture(argv, **kwargs):
        assert 0 < kwargs["timeout"] <= 0.25
        calls.append(argv[-1])
        return SimpleNamespace(returncode=0, stdout={"batt": "Now drawing from 'AC Power'",
            "custom": "lowpowermode 0", "therm": "capture unsupported"}[argv[-1]], stderr="")

    monkeypatch.setattr(lifecycle.subprocess, "run", capture)
    result = lifecycle.capture_power(timeout=0.25)
    assert calls == ["batt", "custom", "therm"]
    assert result["ac_power"] and not result["low_power_mode"]
    assert result["thermal_warning"] is None
    assert "capture unsupported" in result["raw"]


@pytest.mark.parametrize("warning,expected", [
    ("Thermal warning: 1", True), ("Performance warning: yes", True),
    ("No thermal warning has been recorded", None),
    ("No thermal warning\nNo performance warning", False),
])
def test_power_capture_distinguishes_positive_clear_and_unknown(monkeypatch, warning, expected):
    monkeypatch.setattr(lifecycle.subprocess, "run", lambda argv, **kwargs: SimpleNamespace(
        returncode=0, stdout={"batt": "'AC Power'", "custom": "lowpowermode 0", "therm": warning}[argv[-1]], stderr=""))
    assert lifecycle.capture_power()["thermal_warning"] is expected


def test_symlinked_venv_launch_path_used_by_both_children(
    request, tmp_path, monkeypatch,
):
    from paper1 import engine_overhead_prepare as module
    from tests.test_engine_overhead_prepare import _prepare

    runtime_fixture = request.getfixturevalue("fake_runtime_installation")
    prep_inputs = request.getfixturevalue("preparation_inputs_fixture")
    launch = tmp_path / "venv/bin/python"
    launch.parent.mkdir(parents=True)
    launch.symlink_to(runtime_fixture["python"])
    (launch.parent.parent / "pyvenv.cfg").write_text("include-system-site-packages = false\n")
    monkeypatch.setattr(module, "_capture_runtime_identity", lambda: module._runtime_identity_from_paths(
        launch, runtime_fixture["distributions"]))
    manifest = _prepare(prep_inputs, tmp_path / "prepared-venv")
    h = Harness((manifest, module.load_overhead_manifest(manifest)), monkeypatch)
    factory = h.factory
    launches = []

    def spawn(argv, **kwargs):
        launches.append(argv[0])
        assert argv[0] == str(launch)
        assert argv[0] != str(launch.resolve())
        assert argv[1] == "-S"
        return factory(argv, **kwargs)

    h.factory = spawn
    assert h.run().lifecycle_outcome == "COMPLETE"
    assert len(launches) == 36


def test_intentional_b_sigterm_is_normal(prepared, monkeypatch):
    h = Harness(prepared, monkeypatch)
    result = h.run()
    assert result.lifecycle_outcome == "COMPLETE"
    b = next(p for i, p in enumerate(h.children) if i == 2)
    assert b.returncode == -signal.SIGTERM and b.reaped


def test_foreign_listener_race_never_receives_client_dispatch(prepared, monkeypatch):
    h = Harness(prepared, monkeypatch)
    monkeypatch.setattr(lifecycle, "server_ready", lifecycle.owned_server_ready)
    monkeypatch.setattr(lifecycle, "listener_owner", lambda *args, **kwargs: 999999)
    result = h.run()
    assert result.lifecycle_outcome == "FAILED"
    assert len(h.children) == 1 and h.children[0].reaped
    assert "foreign_listener" in result.stop_reasons


def test_listener_owner_accepts_macos_queue_records(prepared, monkeypatch):
    # Break caught: macOS lsof emits numeric receive/send queue records after
    # the LISTEN state for an otherwise exact listener.
    output = "p99366\nf3\nn127.0.0.1:8080\nTST=LISTEN\nTQR=0\nTQS=0\n"

    def probe(*args, **kwargs):
        return SimpleNamespace(stdout=output, stderr="", returncode=0)

    monkeypatch.setattr(lifecycle.subprocess, "run", probe)
    assert lifecycle.listener_owner(prepared[1], timeout=0.2) == 99366


def test_listener_owner_accepts_macos_queue_records_in_either_order(prepared, monkeypatch):
    output = "p99366\nf3\nn127.0.0.1:8080\nTST=LISTEN\nTQS=0\nTQR=0\n"
    monkeypatch.setattr(
        lifecycle.subprocess, "run",
        lambda *args, **kwargs: SimpleNamespace(stdout=output, stderr="", returncode=0),
    )
    assert lifecycle.listener_owner(prepared[1], timeout=0.2) == 99366


@pytest.mark.parametrize("output,code,expected", [
    ("p123\nf7\nn127.0.0.1:8080\nTST=LISTEN\n", 0, 123),
    ("", 1, None),
    ("p123\nf7\nn127.0.0.1:9999\nTST=LISTEN\n", 0, "error"),
    ("p123\nf7\nn*:8080\nTST=LISTEN\n", 0, "error"),
    ("p123\nf7\nn127.0.0.1:8080\nTST=ESTABLISHED\n", 0, "error"),
    ("p123\nf7\nn127.0.0.1:8080\n", 0, "error"),
    ("p123\nf7\nn127.0.0.1:8080\nTST=LISTEN\np999\nf8\nn127.0.0.1:8080\nTST=LISTEN\n", 0, "error"),
    ("", 2, "error"),
])
def test_listener_owner_parses_exact_pid_loopback_port_and_listen_state(prepared, monkeypatch, output, code, expected):
    def probe(argv, **kwargs):
        assert argv == ["/usr/sbin/lsof", "-nP", "-iTCP:8080", "-sTCP:LISTEN", "-Ts", "-F", "pfnT"]
        assert 0 < kwargs["timeout"] <= 0.2
        return SimpleNamespace(stdout=output, stderr="", returncode=code)

    monkeypatch.setattr(lifecycle.subprocess, "run", probe)
    if expected == "error":
        with pytest.raises((ValueError, OSError)):
            lifecycle.listener_owner(prepared[1], timeout=0.2)
    else:
        assert lifecycle.listener_owner(prepared[1], timeout=0.2) == expected


@pytest.mark.parametrize("output", [
    "p123\nf7\nn127.0.0.1:8080\nTST=LISTEN\nTQR=0\nTQS=0\nTFO=0\n",
    "p123\nf7\nn127.0.0.1:8080\nTST=LISTEN\nTQR=0\nTQR=0\nTQS=0\n",
    "p123\nf7\nn127.0.0.1:8080\nTST=LISTEN\nTQR=zero\nTQS=0\n",
    "p123\nf7\nn127.0.0.1:8080\nTST=LISTEN\nTQR=0\nTQS=0\np999\nf8\nn127.0.0.1:8080\nTST=LISTEN\n",
    "p123\nf7\nn127.0.0.1:8081\nTST=LISTEN\nTQR=0\nTQS=0\n",
    "p123\nf7\nn127.0.0.1:8080\nTST=ESTABLISHED\nTQR=0\nTQS=0\n",
])
def test_listener_owner_rejects_malformed_macos_queue_records(prepared, monkeypatch, output):
    # Break caught: accepting extra, duplicate, nonnumeric, or wrong listener
    # records could attribute a socket to the wrong process.
    monkeypatch.setattr(
        lifecycle.subprocess, "run",
        lambda *args, **kwargs: SimpleNamespace(stdout=output, stderr="", returncode=0),
    )
    with pytest.raises(ValueError, match="listener ownership evidence is not exact"):
        lifecycle.listener_owner(prepared[1], timeout=0.2)


@pytest.mark.parametrize(("output", "stderr"), [
    ("p123\nf7\nn127.0.0.1:8080\nTST=LISTEN\nTQR=0\n", ""),
    ("p123\nf7\nn127.0.0.1:8080\nTST=LISTEN\nTQS=0\n", ""),
    ("p123\nf7\nn127.0.0.1:8080\nTST=LISTEN\nTQR=0\nTQS=0\nTQS=0\n", ""),
    ("p123\nf7\nn127.0.0.1:8080\nTST=LISTEN\nTQR=0\nTQS=0\n", "diagnostic\n"),
    ("p123\nf7\nn127.0.0.1:8080\nTST=LISTEN\nTQR=0\nTQS=0", ""),
    ("p123\r\nf7\r\nn127.0.0.1:8080\r\nTST=LISTEN\r\nTQR=0\r\nTQS=0\r\n", ""),
    ("p123\nf7\nn127.0.0.1:8080\nTST=LISTEN\nTQR=0\nTQS=0\nf8\nn127.0.0.1:8080\nTST=LISTEN\n", ""),
])
def test_listener_owner_rejects_noncanonical_queue_and_socket_records(
    prepared, monkeypatch, output, stderr,
):
    # Break caught: accepting an incomplete queue pair, output diagnostics,
    # noncanonical newlines, or another socket could misattribute ownership.
    monkeypatch.setattr(
        lifecycle.subprocess, "run",
        lambda *args, **kwargs: SimpleNamespace(stdout=output, stderr=stderr, returncode=0),
    )
    with pytest.raises((ValueError, OSError), match="listener ownership"):
        lifecycle.listener_owner(prepared[1], timeout=0.2)


def test_cleanup_sampling_has_no_over_30_second_active_gap(prepared, monkeypatch):
    h = Harness(prepared, monkeypatch, failure="resistant")
    power = h.power
    samples = []

    def capture():
        samples.append(h.clock())
        return power()

    h.power = capture
    result = h.run()
    assert result.no_owned_processes
    intervals = [b - a for a, b in zip(samples, [*samples[1:], h.clock()], strict=True)]
    assert max(intervals) <= 30.000000001
    assert any(t >= 310 for t in samples)


@pytest.mark.parametrize("owner,expected", [(1000, True), (None, False), (1001, "foreign")])
def test_owned_readiness_requires_exact_child_pid(prepared, monkeypatch, owner, expected):
    monkeypatch.setattr(lifecycle, "listener_owner", lambda *args, **kwargs: owner)
    if expected == "foreign":
        with pytest.raises(lifecycle.LifecycleStop, match="foreign_listener"):
            lifecycle.owned_server_ready(prepared[1], 1000, 0.1)
    else:
        assert lifecycle.owned_server_ready(prepared[1], 1000, 0.1) is expected


def test_lsof_timeout_stops_and_reaps_owned_server(prepared, monkeypatch):
    real_owner = lifecycle.listener_owner
    h = Harness(prepared, monkeypatch)
    monkeypatch.setattr(lifecycle, "server_ready", lifecycle.owned_server_ready)
    monkeypatch.setattr(lifecycle, "listener_owner", real_owner)

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("lsof", kwargs["timeout"])

    monkeypatch.setattr(lifecycle.subprocess, "run", timeout)
    record = h.run()
    assert record.lifecycle_outcome == "FAILED"
    assert len(h.children) == 1 and h.children[0].reaped


def test_cleanup_power_violation_stops_dispatch_without_abandoning_reap(prepared, monkeypatch):
    h = Harness(prepared, monkeypatch, failure="resistant")
    original = h.power

    def power():
        result = original()
        if h.clock() >= 310:
            result["ac_power"] = False
        return result

    h.power = power
    record = h.run()
    assert "cleanup_power_failed" in record.stop_reasons
    assert all(p.reaped for p in h.children) and record.attempted_launches == 1


def test_cleanup_power_violation_cannot_publish_after_successful_reap(prepared, monkeypatch):
    h = Harness(prepared, monkeypatch)
    original_stop = lifecycle.stop_owned
    original_power = h.power
    factory = h.factory

    def launch(argv, **kwargs):
        child = factory(argv, **kwargs)
        if child.kind == "client" and h.index == 1:
            h.clock.now = 101  # Shared cleanup deadline 131; due sample at 130.
        return child

    h.factory = launch

    def power():
        result = original_power()
        result["ac_power"] = h.clock() != 130
        return result

    def delayed_stop(process, **kwargs):
        if process is not None and process.kind == "server" and h.index == 1:
            h.clock.now = 130
            kwargs["service"](kwargs["deadline"])
            h.clock.now = 130.01
        return original_stop(process, **kwargs)

    h.power = power
    monkeypatch.setattr(lifecycle, "stop_owned", delayed_stop)
    record = h.run()
    assert record.lifecycle_outcome == "FAILED"
    assert record.attempted_launches == 1
    assert record.condition_runs[0].state.value == "STARTED_NO_BUNDLE"


@pytest.mark.parametrize("cleanup_started", [100.0, 101.0])
def test_cleanup_capture_uses_remaining_shared_budget_and_never_starts_after_it(
    prepared, monkeypatch, cleanup_started,
):
    h = Harness(prepared, monkeypatch, failure="cleanup")
    captures = []
    factory = h.factory

    def launch(argv, **kwargs):
        child = factory(argv, **kwargs)
        if child.kind == "client":
            h.clock.now = cleanup_started
        return child

    def bounded_capture(*, timeout):
        captures.append((h.clock(), timeout))
        if len(captures) > 1:
            h.clock.sleep(timeout)
        return {"ac_power": True, "low_power_mode": False,
                "thermal_warning": None, "raw": "bounded capture"}

    h.factory = launch
    h.power = bounded_capture
    monkeypatch.setattr(lifecycle, "capture_power", bounded_capture)
    record = h.run()
    end = cleanup_started + 30
    assert h.clock() <= end
    assert record.lifecycle_outcome == "FAILED" and not record.no_owned_processes
    assert h.children[0].killed and h.children[1].reaped
    assert all(start < end and timeout <= end - start for start, timeout in captures[1:])
    if cleanup_started == 100:
        assert len(captures) == 1  # Due at 130, but budget is already exhausted.
    else:
        assert captures[1:] == [(130.0, 1.0)]


def test_exhausted_shared_cleanup_budget_skips_service_but_still_kills_and_reaps():
    clock = Clock()
    calls = []

    class Process:
        def poll(self):
            return None

        def terminate(self):
            calls.append("terminate")

        def kill(self):
            calls.append("kill")

        def wait(self, timeout):
            assert timeout == 0
            calls.append("wait")
            if "kill" not in calls:
                raise subprocess.TimeoutExpired("owned", 0)
            return -9

    def forbidden(*args):
        pytest.fail("started sampling after shared cleanup deadline")

    assert lifecycle.stop_owned(Process(), deadline=100, clock=clock, service=forbidden)
    assert calls == ["terminate", "wait", "kill", "wait"]
