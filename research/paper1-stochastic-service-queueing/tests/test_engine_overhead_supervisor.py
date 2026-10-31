"""Outer supervision with fake children only; real staged bytes and commits."""

import importlib.util
import json
import signal
import subprocess
import sys
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from paper1 import engine_overhead_aggregate as aggregate
from paper1.engine_overhead_evidence import LifecycleRecord
from paper1.engine_overhead_reports import AggregateOverheadReport, RunDigest
from tests.test_engine_overhead_evidence import _lifecycle_payload
from tests.test_engine_overhead_prepare import fake_child_environment

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "experiments/run_mlx_event_overhead.py"


@pytest.fixture
def outer():
    assert TARGET.is_file(), "Task 9 supervisor is absent"
    spec = importlib.util.spec_from_file_location("overhead_supervisor", TARGET)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class Clock:
    now = 100.0

    def __call__(self):
        return self.now

    def sleep(self, delay):
        self.now += delay


class FakeSignals:
    """Deterministic POSIX timer delivery; never arm or send a real signal."""

    def __init__(self, clock):
        self.clock = clock
        self.handlers = {number: signal.getsignal(number) for number in (
            signal.SIGINT, signal.SIGTERM, signal.SIGALRM,
        )}
        self.masked, self.pending = set(), set()
        self.alarm_at, self.interval = None, 0.0

    def __getattr__(self, name):
        return getattr(signal, name)

    def getsignal(self, number):
        return self.handlers[number]

    def signal(self, number, handler):
        previous = self.handlers[number]
        self.handlers[number] = handler
        # POSIX/macOS drops an already-pending signal when SIG_IGN is set.
        if handler == signal.SIG_IGN:
            self.pending.discard(number)
        return previous

    def send(self, number):
        if self.handlers[number] == signal.SIG_IGN:
            return
        if number in self.masked:
            self.pending.add(number)
        else:
            self.handlers[number](number, None)

    def pthread_sigmask(self, how, values):
        previous = set(self.masked)
        if how == signal.SIG_BLOCK:
            self.masked.update(values)
        elif how == signal.SIG_SETMASK:
            self.masked = set(values)
        else:
            pytest.fail("unexpected mask operation")
        return previous

    def sigpending(self):
        return set(self.pending)

    def sigwait(self, numbers):
        number = min(self.pending & set(numbers))
        assert number in self.masked
        self.pending.remove(number)
        return number

    def getitimer(self, which):
        assert which == signal.ITIMER_REAL
        remaining = 0.0 if self.alarm_at is None else max(0.0, self.alarm_at - self.clock())
        return remaining, self.interval

    def setitimer(self, which, seconds, interval=0.0):
        previous = self.getitimer(which)
        self.alarm_at = self.clock() + seconds if seconds else None
        self.interval = interval
        return previous

    def block(self, seconds):
        finish = self.clock() + seconds
        if self.alarm_at is not None and self.alarm_at <= finish:
            self.clock.now = self.alarm_at
            self.alarm_at = self.clock() + self.interval if self.interval else None
            if signal.SIGALRM in self.masked:
                self.pending.add(signal.SIGALRM)
            else:
                self.handlers[signal.SIGALRM](signal.SIGALRM, None)
        self.clock.now = finish


class Child:
    pid = 12345

    def __init__(self, harness):
        self.h = harness
        self.returncode = None
        self.waited = False

    def poll(self):
        return self.returncode

    def wait(self, timeout):
        assert 0 <= timeout <= 3700 - self.h.clock()
        self.h.events.append("wait")
        self.h.boundary("inner")
        if self.h.hang and self.returncode is None:
            self.h.clock.sleep(timeout)
            raise subprocess.TimeoutExpired("fake", timeout)
        self.returncode = self.h.inner_code if self.returncode is None else self.returncode
        self.waited = True
        return self.returncode

    def terminate(self):
        self.h.events.append("terminate")
        if not self.h.ignore_term:
            self.returncode = -signal.SIGTERM

    def kill(self):
        self.h.events.append("kill")
        self.returncode = -signal.SIGKILL


class Harness:
    def __init__(self, outer, tmp_path, monkeypatch):
        self.outer, self.clock = outer, Clock()
        self.signals = FakeSignals(self.clock)
        monkeypatch.setattr(outer, "signal", self.signals)
        self.events, self.children = [], []
        self.inner_code, self.hang, self.ignore_term = 0, False, False
        self.fail = self.expire = self.interrupt_at = self.tamper = None
        self.costs = {}
        self.state = outer.InterruptionState()
        self.manifest = tmp_path / "manifest.json"
        self.manifest.write_bytes(b'{"approved_phase":"PREPARED_NOT_AUTHORIZED","live_authorized":false}\n')
        self.digest = sha256(self.manifest.read_bytes()).hexdigest()
        self.prepared_payload = json.loads(self.manifest.read_bytes())
        runtime = {"python_launch": {"path": sys.executable}}
        self.prep = SimpleNamespace(
            schema_version="paper1.mei_overhead.prepare.v1",
            study_id="study",
            paths={},
            environment_contract={
                "runtime_identity": runtime,
                "child_environment": fake_child_environment(runtime),
            },
        )
        for name in ("report_root", "staging_root", "lifecycle_root", "condition_bundle_root"):
            path = tmp_path / name
            path.mkdir()
            self.prep.paths[name] = str(path)
        self.lifecycle = Path(self.prep.paths["lifecycle_root"]) / "lifecycle.json"
        self.exit_path = Path(self.prep.paths["report_root"]) / "outer-exit.json"
        self.canonical = Path(self.prep.paths["report_root"]) / "aggregate/aggregate.json"
        payload = _lifecycle_payload()
        payload["preparation_manifest_sha256"] = self.digest
        self.record = LifecycleRecord.from_payload(payload)
        self.report_status = "ACCEPTED"
        self.lifecycle_mode = "valid"
        self.real_verify = outer.verify_staged_overhead_report
        self.real_publish = outer.publish_verified_overhead_report
        self.real_commit = outer.commit_outer_exit
        monkeypatch.setattr(outer, "_no_site_enabled", lambda: True)
        monkeypatch.setattr(outer, "load_overhead_manifest", lambda *a, **kw: self.prep)
        monkeypatch.setattr(outer, "_preparation_payload", lambda prep: self.prepared_payload, raising=False)
        monkeypatch.setattr(aggregate, "load_overhead_manifest", lambda *a, **kw: self.prep)
        monkeypatch.setattr(aggregate, "_build_report", self.report)
        monkeypatch.setattr(outer, "verify_staged_overhead_report", self.verify)
        monkeypatch.setattr(outer, "publish_verified_overhead_report", self.publish)
        monkeypatch.setattr(outer, "commit_outer_exit", self.commit)
        monkeypatch.setattr(outer, "run_owned", self.worker)

    def boundary(self, phase):
        self.clock.sleep(self.costs.get(phase, 0))
        if self.expire == phase:
            self.clock.now = 3700.0
        if self.interrupt_at == phase:
            self.state.request(signal.SIGINT, None)
        if self.fail == phase:
            raise OSError("injected " + phase)

    def report(self, manifest, lifecycle, generated):
        record, digest, reasons = aggregate._lifecycle(lifecycle)
        invalid = self.report_status == "INVALID_EVIDENCE" or record is None or record.lifecycle_outcome != "COMPLETE"
        return AggregateOverheadReport(
            "paper1.mei_overhead.aggregate.v1", "study", self.digest, digest,
            record.lifecycle_outcome if record else None,
            () if invalid else tuple(RunDigest(r.run_id, "a" * 64) for r in record.condition_runs),
            () if invalid else tuple(RunDigest(r.run_id, "b" * 64) for r in record.condition_runs if r.condition.value == "C"),
            reasons, (), (), 6, 6, not invalid, ("fixture analysis",),
            "INVALID_EVIDENCE" if invalid else self.report_status, ("fake offline metrics",), generated,
        )

    def spawn(self, argv, **kwargs):
        assert argv[1:4] == ["-S", "-m", "paper1.engine_overhead_lifecycle_worker"]
        assert float(argv[argv.index("--absolute-study-deadline") + 1]) == 3700
        assert Path(argv[argv.index("--lifecycle-record") + 1]) == self.lifecycle
        assert kwargs["env"]["PAPER1_OVERHEAD_AUTHORIZED_MANIFEST_SHA256"] == self.digest
        self.events.append("spawn")
        self.boundary("spawn")
        if self.lifecycle_mode == "valid":
            self.lifecycle.write_bytes(self.record.to_json_bytes())
        elif self.lifecycle_mode == "corrupt":
            self.lifecycle.write_bytes(b"broken")
        child = Child(self)
        self.children.append(child)
        return child

    def worker(self, function, args, kwargs, *, deadline, clock, cancelled):
        assert function is aggregate.stage_independent_overhead_report
        assert args[:2] == (self.manifest, self.lifecycle)
        assert args[2].parent == Path(self.prep.paths["staging_root"])
        assert not args[2].exists() and not self.canonical.exists()
        assert deadline == 3700 and clock is self.clock and not cancelled()
        assert not self.children or self.children[0].waited
        self.events.append("stage")
        self.boundary("stage")
        staged = function(*args, **kwargs)
        if self.tamper == "markdown":
            staged.markdown_path.write_bytes(b"tampered")
        if self.tamper == "contract":
            self.report_status = "REJECTED"
        if self.tamper == "return_path":
            staged = replace(staged, path=Path(self.prep.paths["report_root"]))
        return staged

    def verify(self, *args, **kwargs):
        self.events.append("verify")
        self.boundary("verify")
        return self.real_verify(*args, **kwargs)

    def publish(self, *args):
        self.events.append("publish")
        self.boundary("publish")
        return self.real_publish(*args)

    def power(self, *, timeout):
        assert 0 < timeout <= 3700 - self.clock()
        self.events.append("power")
        self.boundary("power")
        return {"ac_power": self.fail != "unsafe_power", "low_power_mode": False, "thermal_warning": None}

    def listener(self, prep, *, timeout):
        assert prep is self.prep and 0 < timeout <= 3700 - self.clock()
        self.events.append("listener")
        self.boundary("listener")
        return self.fail != "occupied"

    def processes(self, prep, record, *, deadline, clock):
        assert deadline == 3700 and clock is self.clock
        self.events.append("processes")
        self.boundary("processes")
        return self.fail != "alive"

    def commit(self, *args, **kwargs):
        self.events.append("commit")
        self.boundary("commit")
        return self.real_commit(*args, **kwargs)

    def run(self, argv=None):
        return self.outer.main(
            ["--manifest", str(self.manifest), "--confirm-overhead-study"] if argv is None else argv,
            process_factory=self.spawn, clock=self.clock, power_check=self.power,
            listener_check=self.listener, processes_check=self.processes, interruption=self.state,
        )


@pytest.fixture
def harness(outer, tmp_path, monkeypatch):
    return Harness(outer, tmp_path, monkeypatch)


# Break caught: permissive argparse abbreviations or inherited capability start children.
@pytest.mark.parametrize("flags", [[], ["--confirm-overhead"], ["--confirm-overhead-study=false"], ["--confirm-overhead-study", "--extra"]])
def test_exact_confirmation_is_the_only_gate(harness, monkeypatch, flags):
    monkeypatch.setenv("PAPER1_OVERHEAD_AUTHORIZED_MANIFEST_SHA256", harness.digest)
    assert harness.run(["--manifest", str(harness.manifest), *flags]) == 2
    assert harness.events == []


# Break caught: success before both no-replace commits or persisted authorization.
@pytest.mark.parametrize(("status", "expected"), [("ACCEPTED", 0), ("REJECTED", 1), ("INCONCLUSIVE", 1), ("INVALID_EVIDENCE", 2)])
def test_exit_mapping_digest_links_and_phase_order(harness, status, expected):
    harness.report_status = status
    before = harness.manifest.read_bytes()
    assert harness.run() == expected
    payload = json.loads(harness.exit_path.read_bytes())
    assert payload["outer_exit_code"] == expected
    assert payload["canonical_report_sha256"] == sha256(harness.canonical.read_bytes()).hexdigest()
    assert payload["lifecycle_record_sha256"] == sha256(harness.lifecycle.read_bytes()).hexdigest()
    assert payload["preparation_manifest_sha256"] == harness.digest
    assert harness.manifest.read_bytes() == before
    assert harness.events == ["spawn", "wait", "stage", "verify", "publish", "power", "listener", "processes", "commit"]
    assert harness.children[0].waited
    saved = harness.exit_path.read_bytes()
    assert harness.run() == 2
    assert harness.exit_path.read_bytes() == saved


# Break caught: treating inner exit alone as acceptance or skipping independent validation on failure.
@pytest.mark.parametrize(("code", "expected"), [(7, 2), (-15, 143), (130, 130)])
def test_nonzero_inner_still_validates_independently(harness, code, expected):
    harness.inner_code = code
    assert harness.run() == expected
    assert "verify" in harness.events and harness.canonical.exists()
    assert json.loads(harness.canonical.read_bytes())["status"] == "ACCEPTED"
    assert json.loads(harness.exit_path.read_bytes())["outer_exit_code"] == expected


@pytest.mark.parametrize("mode", ["missing", "corrupt", "incomplete"])
def test_bad_lifecycle_cannot_succeed(harness, mode):
    if mode == "incomplete":
        payload = _lifecycle_payload(1)
        payload["preparation_manifest_sha256"] = harness.digest
        harness.record = LifecycleRecord.from_payload(payload)
    else:
        harness.lifecycle_mode = mode
    assert harness.run() == 2
    assert "verify" in harness.events
    assert json.loads(harness.canonical.read_bytes())["status"] == "INVALID_EVIDENCE"


@pytest.mark.parametrize("tamper", ["markdown", "contract", "return_path"])
def test_staging_tamper_never_reaches_canonical(harness, tamper):
    harness.tamper = tamper
    assert harness.run() == 2
    assert not harness.canonical.exists()


@pytest.mark.parametrize("phase", ["spawn", "stage", "verify", "publish", "power", "listener", "processes", "commit", "unsafe_power", "occupied", "alive"])
def test_phase_failure_is_not_success(harness, phase):
    harness.fail = phase
    assert harness.run() == 2
    if harness.exit_path.exists():
        assert json.loads(harness.exit_path.read_bytes())["outer_exit_code"] == 2


@pytest.mark.parametrize("phase", ["inner", "stage", "verify", "publish", "power", "listener", "processes", "commit"])
def test_each_phase_consumes_the_same_deadline(harness, phase):
    harness.expire = phase
    assert harness.run() == 2
    assert not harness.exit_path.exists()
    assert harness.events[-1] == phase or phase == "inner"


def test_elapsed_budget_is_not_reset_between_phases(harness):
    harness.costs = {"inner": 2000, "stage": 1000, "verify": 400, "publish": 100, "power": 50, "listener": 50}
    assert harness.run() == 2
    assert "processes" not in harness.events and "commit" not in harness.events


@pytest.mark.parametrize("phase", ["spawn", "inner", "stage", "verify", "publish", "power", "listener", "processes", "commit"])
def test_signal_at_every_boundary_is_not_success(harness, phase):
    harness.interrupt_at = phase
    assert harness.run() == 130
    if harness.exit_path.exists():
        assert json.loads(harness.exit_path.read_bytes())["outer_exit_code"] == 130


def test_timeout_terminates_kills_and_reaps_only_direct_inner(harness):
    harness.hang = harness.ignore_term = True
    assert harness.run() == 2
    assert len(harness.children) == 1 and harness.children[0].waited
    assert "terminate" in harness.events and "kill" in harness.events


def test_outer_exit_schema_canonical_and_no_replace(harness):
    assert harness.run() == 0
    raw = harness.exit_path.read_bytes()
    payload = json.loads(raw)
    assert set(payload) == {
        "schema_version", "study_id", "preparation_manifest_sha256", "lifecycle_record_sha256",
        "canonical_report_sha256", "aggregate_status", "inner_exit_code", "inner_signal",
        "outer_exit_code", "final_power_safe", "no_owned_processes", "listener_released",
        "deadline_exhausted", "finished_at_utc",
    }
    assert raw == json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"
    assert harness.outer.OuterExitRecord.from_json_bytes(raw).to_json_bytes() == raw
    with pytest.raises(FileExistsError):
        harness.real_commit(harness.exit_path, harness.outer.OuterExitRecord.from_json_bytes(raw), deadline=3700, clock=harness.clock)
    assert harness.exit_path.read_bytes() == raw


@pytest.mark.parametrize(("key", "value"), [("schema_version", "wrong"), ("outer_exit_code", True), ("inner_signal", False), ("preparation_manifest_sha256", "x"), ("final_power_safe", 1), ("finished_at_utc", "yesterday"), ("extra", None)])
def test_outer_exit_rejects_schema_mutations(harness, key, value):
    assert harness.run() == 0
    payload = json.loads(harness.exit_path.read_bytes())
    payload[key] = value
    with pytest.raises((ValueError, TypeError)):
        harness.outer.OuterExitRecord.from_json_bytes(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode() + b"\n")


def test_worker_implementation_is_immutable():
    assert sha256((ROOT / "src/paper1/engine_event_workers.py").read_bytes()).hexdigest() == "7e40e28e467b053892bacd48c03c9d3cf56e8d5a888f8645edfe1714e2f147d3"


# Break caught: an inner signal losing its exit semantics after a later failure.
def test_inner_signal_survives_validation_failure(harness):
    harness.inner_code = -signal.SIGTERM
    harness.fail = "verify"
    assert harness.run() == 143


# Break caught: mandatory lifecycle re-read starts despite an already expired budget.
def test_no_lifecycle_reload_after_deadline(harness, monkeypatch):
    harness.expire = "stage"
    monkeypatch.setattr(harness.outer, "_lifecycle", lambda *args: pytest.fail("late lifecycle read"))
    assert harness.run() == 2


@pytest.mark.parametrize("failure", [TimeoutError, RuntimeError])
def test_worker_timeout_or_failure_does_not_publish(harness, monkeypatch, failure):
    def worker(*args, **kwargs):
        assert kwargs["deadline"] == 3700
        raise failure("fake worker failure")
    monkeypatch.setattr(harness.outer, "run_owned", worker)
    assert harness.run() == 2
    assert not harness.canonical.exists()
    assert json.loads(harness.exit_path.read_bytes())["canonical_report_sha256"] is None


@pytest.mark.parametrize("phase", ["write", "link", "fsync", "readback"])
@pytest.mark.parametrize("effect", ["timeout", "signal", "failure"])
def test_commit_internal_boundaries_never_report_success(harness, monkeypatch, phase, effect):
    real_commit = harness.real_commit
    def commit(*args, **kwargs):
        attr = {"write": "_write_file", "link": "link", "fsync": "fsync", "readback": "_read_file"}[phase]
        owner = harness.outer.os if phase in {"link", "fsync"} else harness.outer
        original = getattr(owner, attr)
        fired = False
        def injected(*a, **kw):
            nonlocal fired
            result = original(*a, **kw)
            if not fired:
                fired = True
                if effect == "timeout":
                    harness.clock.now = 3700
                elif effect == "signal":
                    harness.state.request(signal.SIGTERM, None)
                else:
                    raise OSError("commit operation failed")
            return result
        with monkeypatch.context() as patch:
            patch.setattr(owner, attr, injected)
            return real_commit(*args, **kwargs)
    monkeypatch.setattr(harness.outer, "commit_outer_exit", commit)
    assert harness.run() == (143 if effect == "signal" else 2)
    assert harness.canonical.exists()
    # Committed evidence is never rewritten, even if a later operation fails.
    if harness.exit_path.exists():
        raw = harness.exit_path.read_bytes()
        assert json.loads(raw)["aggregate_status"] == "ACCEPTED"
        assert json.loads(raw)["outer_exit_code"] == 0


@pytest.mark.parametrize("mutation", ["missing", "duplicate", "noncanonical", "null_integer"])
def test_outer_exit_rejects_additional_invalid_json(harness, mutation):
    assert harness.run() == 0
    raw = harness.exit_path.read_bytes()
    payload = json.loads(raw)
    if mutation == "missing":
        del payload["inner_signal"]
    elif mutation == "null_integer":
        payload["outer_exit_code"] = None
    elif mutation == "duplicate":
        raw = b'{"inner_signal":null,' + raw[1:]
    else:
        raw = raw + b" "
    if mutation in {"missing", "null_integer"}:
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    with pytest.raises((ValueError, TypeError)):
        harness.outer.OuterExitRecord.from_json_bytes(raw)


def test_preexisting_attempt_marker_prevents_any_new_child(harness):
    (harness.lifecycle.parent / "outer-attempt").write_bytes(b"")
    assert harness.run() == 2
    assert harness.events == []


def test_non_no_site_executable_fails_before_attestation_or_attempt_marker(
    outer, tmp_path, monkeypatch
):
    attempted = tmp_path / "outer-attempt"

    def forbidden(*args, **kwargs):
        attempted.write_bytes(b"bad")
        pytest.fail("attestation reached without -S")

    exits = []
    monkeypatch.setattr(outer, "_main", forbidden)
    outer._executable_main([], exit_func=exits.append)
    assert exits == [2]
    assert not attempted.exists()


@pytest.mark.parametrize("name", [
    "DYLD_INSERT_LIBRARIES", "DYLD_LIBRARY_PATH", "DYLD_FRAMEWORK_PATH",
    "DYLD_FALLBACK_LIBRARY_PATH", "LD_PRELOAD", "LD_LIBRARY_PATH",
])
def test_loader_override_environment_fails_before_attestation_or_attempt_marker(
    outer, tmp_path, monkeypatch, name
):
    attempted = tmp_path / "outer-attempt"

    def forbidden(*args, **kwargs):
        attempted.write_bytes(b"bad")
        pytest.fail("attestation reached with dynamic-loader override")

    monkeypatch.setattr(outer, "_attest_and_claim", forbidden)
    code = outer._main(
        ["--manifest", str(tmp_path / "manifest.json"), "--confirm-overhead-study"],
        interruption=outer.InterruptionState(),
        inherited_environment={"PATH": "/usr/bin", name: "/unreviewed/value"},
    )
    assert code == 2
    assert not attempted.exists()


def test_outer_clean_environment_gate_names_final_env_i_launch_contract(outer):
    with pytest.raises(ValueError, match=r"/usr/bin/env -i"):
        outer.validate_outer_environment({"DYLD_INSERT_LIBRARIES": "/unreviewed/value"})
    outer.validate_outer_environment({"PATH": "/usr/bin", "LANG": "C"})


def test_sigterm_before_launch_is_not_authorization(harness):
    harness.state.request(signal.SIGTERM, None)
    assert harness.run() == 143
    assert harness.events == []


def test_handlers_are_restored_without_real_signals(outer, monkeypatch):
    handlers = {signal.SIGINT: "original-int", signal.SIGTERM: "original-term"}
    def install(number, handler):
        previous = handlers[number]
        handlers[number] = handler
        return previous
    monkeypatch.setattr(outer.signal, "signal", install)
    assert outer.main([]) == 2
    assert handlers == {signal.SIGINT: "original-int", signal.SIGTERM: "original-term"}


def test_default_listener_check_requires_absent_owner(outer, monkeypatch):
    monkeypatch.setattr(outer, "listener_owner", lambda prep, timeout: 321)
    assert outer.listener_released(None, timeout=0.1) is False
    monkeypatch.setattr(outer, "listener_owner", lambda prep, timeout: None)
    assert outer.listener_released(None, timeout=0.1) is True


@pytest.mark.parametrize("alive", [False, True, "denied"])
def test_default_process_check_uses_read_only_pid_probe(harness, monkeypatch, alive):
    from tests.test_engine_overhead_evidence import _execution_payload
    payload = _execution_payload("C")
    payload.update(server_pid=111, client_pid=222, cleanup_complete=True)
    monkeypatch.setattr(harness.outer, "_read_bundle", lambda path: (None, None, {
        "condition-execution.json": json.dumps(payload).encode(),
    }))
    probes = []
    def probe(pid, number):
        assert number == 0 and pid in (111, 222)
        probes.append(pid)
        if alive == "denied":
            raise PermissionError("fake")
        if not alive:
            raise ProcessLookupError("fake")
    monkeypatch.setattr(harness.outer.os, "kill", probe)
    assert harness.outer.no_owned_processes(harness.prep, harness.record, deadline=3700, clock=harness.clock) is (alive is False)
    assert probes


# Break caught: stage validation racing an inner child whose cleanup/reap failed.
def test_failed_inner_reap_skips_staging_and_fails_closed(harness, monkeypatch):
    harness.hang = True
    def fail_stop(self):
        raise OSError("owned child could not be stopped")
    monkeypatch.setattr(Child, "terminate", fail_stop)
    monkeypatch.setattr(Child, "kill", fail_stop)
    assert harness.run() == 2
    assert "stage" not in harness.events
    assert not harness.canonical.exists()
    assert json.loads(harness.exit_path.read_bytes())["no_owned_processes"] is False


@pytest.mark.parametrize("phase", ["load", "read", "claim"])
def test_preparation_deadline_never_starts_a_child(harness, monkeypatch, phase):
    if phase == "load":
        attr, owner = "load_overhead_manifest", harness.outer
    elif phase == "read":
        attr, owner = "_read_regular", harness.outer
    else:
        attr, owner = "open", harness.outer.os
    original = getattr(owner, attr)
    def expire(*args, **kwargs):
        value = original(*args, **kwargs)
        harness.clock.now = 3700
        return value
    monkeypatch.setattr(owner, attr, expire)
    assert harness.run() == 2
    assert harness.children == []


def test_signal_during_inner_cleanup_retains_interruption(harness, monkeypatch):
    harness.hang = True
    original = Child.terminate
    def terminate(child):
        harness.state.request(signal.SIGTERM, None)
        original(child)
    monkeypatch.setattr(Child, "terminate", terminate)
    assert harness.run() == 143
    assert harness.children[0].waited and "stage" not in harness.events


def test_final_checks_continue_after_power_failure(harness):
    harness.fail = "power"
    assert harness.run() == 2
    assert harness.events[-4:] == ["power", "listener", "processes", "commit"]


def test_default_process_check_cannot_invent_cleanup_for_missing_record(harness):
    assert harness.outer.no_owned_processes(harness.prep, None, deadline=3700, clock=harness.clock) is False
    record = replace(harness.record, no_owned_processes=False)
    assert harness.outer.no_owned_processes(harness.prep, record, deadline=3700, clock=harness.clock) is False


# Review R2: replacement after load must not gain a capability for unattested bytes.
def test_manifest_swapped_between_attestation_and_digest_never_launches(harness, monkeypatch):
    def load(*args, **kwargs):
        harness.manifest.write_bytes(b'{"approved_phase":"PREPARED_NOT_AUTHORIZED","live_authorized":false,"swapped":true}\n')
        return harness.prep
    monkeypatch.setattr(harness.outer, "load_overhead_manifest", load)
    assert harness.run() == 2
    assert harness.children == [] and harness.events == []


# Review R2: a swap after capability creation is rejected by the private child
# check itself, before any fake condition dispatch; no private executable runs.
def test_manifest_swapped_after_capability_fails_before_dispatch(harness, monkeypatch):
    from paper1 import engine_overhead_server_worker as server
    dispatched = []
    monkeypatch.setattr(server, "load_overhead_manifest", lambda *a, **kw: harness.prep)
    monkeypatch.setattr(server, "_preparation_payload", lambda prep: json.loads(harness.manifest.read_bytes()))
    def spawn(argv, **kwargs):
        capability = kwargs["env"][server.CAPABILITY]
        assert capability == harness.digest
        harness.manifest.write_bytes(b'{"approved_phase":"PREPARED_NOT_AUTHORIZED","live_authorized":false,"swapped":true}\n')
        monkeypatch.setenv(server.CAPABILITY, capability)
        with pytest.raises(ValueError, match="capability"):
            server.confirmed_preparation(harness.manifest)
            dispatched.append("condition")
        harness.inner_code = 2
        child = Child(harness)
        harness.children.append(child)
        return child
    monkeypatch.setattr(harness, "spawn", spawn)
    assert harness.run() == 2
    assert dispatched == []


# Review R3: Python fixes a return expression before executing its finally.
@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_signal_during_handler_restoration_overrides_saved_success(harness, monkeypatch, signum):
    original_handlers = {number: signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM, signal.SIGALRM)}
    handlers = dict(original_handlers)
    observed = []
    def install(number, handler):
        previous = handlers[number]
        if number != signal.SIGALRM and handler == original_handlers[number] and not observed:
            handlers[signum](signum, None)
            observed.append(signum)
        handlers[number] = handler
        return previous
    monkeypatch.setattr(harness.outer.signal, "signal", install)
    result = harness.outer.main(
        ["--manifest", str(harness.manifest), "--confirm-overhead-study"],
        process_factory=harness.spawn, clock=harness.clock, power_check=harness.power,
        listener_check=harness.listener, processes_check=harness.processes,
    )
    assert result == 128 + signum
    assert json.loads(harness.canonical.read_bytes())["status"] == "ACCEPTED"
    assert json.loads(harness.exit_path.read_bytes())["outer_exit_code"] == 0
    assert handlers == original_handlers


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_pending_signal_at_restoration_is_recorded_and_mask_restored(harness, monkeypatch, signum):
    original_handlers = {number: signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM, signal.SIGALRM)}
    handlers = dict(original_handlers)
    masked = {signal.SIGUSR1}
    pending = set()
    def mask(how, values):
        previous = set(masked)
        if how == signal.SIG_BLOCK:
            masked.update(values)
        elif how == signal.SIG_SETMASK:
            masked.clear()
            masked.update(values)
        else:
            pytest.fail("unexpected signal mask operation")
        return previous
    def install(number, handler):
        previous = handlers[number]
        if number != signal.SIGALRM and handler == original_handlers[number]:
            assert {signal.SIGINT, signal.SIGTERM} <= masked
            pending.add(signum)
        handlers[number] = handler
        return previous
    def consume(values):
        assert signum in values and signum in masked
        pending.remove(signum)
        return signum
    monkeypatch.setattr(harness.outer.signal, "signal", install)
    monkeypatch.setattr(harness.outer.signal, "pthread_sigmask", mask)
    monkeypatch.setattr(harness.outer.signal, "sigpending", lambda: set(pending))
    monkeypatch.setattr(harness.outer.signal, "sigwait", consume)
    result = harness.outer.main(
        ["--manifest", str(harness.manifest), "--confirm-overhead-study"],
        process_factory=harness.spawn, clock=harness.clock, power_check=harness.power,
        listener_check=harness.listener, processes_check=harness.processes,
    )
    assert result == 128 + signum
    assert handlers == original_handlers and masked == {signal.SIGUSR1} and not pending


# Review R1: an application-controlled blocking helper must be interrupted at
# the absolute deadline; detecting its late return is explicitly insufficient.
@pytest.mark.parametrize("phase", ["manifest", "manifest_read", "verify", "publish", "canonical_read", "lifecycle", "power", "listener", "processes", "commit"])
def test_blocked_parent_phase_is_interrupted_at_shared_deadline(harness, monkeypatch, phase):
    names = {"manifest": "load_overhead_manifest", "manifest_read": "_read_regular",
             "verify": "verify_staged_overhead_report", "publish": "publish_verified_overhead_report",
             "canonical_read": "_read_regular", "lifecycle": "_lifecycle", "commit": "commit_outer_exit"}
    reached, completed = [], []
    if phase in {"power", "listener", "processes"}:
        owner, name = harness, phase
    else:
        owner, name = harness.outer, names[phase]
    original = getattr(owner, name)
    def blocked(*args, **kwargs):
        if phase == "canonical_read" and Path(args[0]) != harness.canonical:
            return original(*args, **kwargs)
        reached.append(phase)
        harness.signals.block(7200)
        completed.append(phase)
        return original(*args, **kwargs)
    monkeypatch.setattr(owner, name, blocked)
    assert harness.run() == 2
    assert reached == [phase] and completed == []
    assert harness.clock() == 3700
    assert harness.signals.alarm_at is None
    assert harness.signals.handlers[signal.SIGALRM] == signal.getsignal(signal.SIGALRM)
    assert harness.signals.masked == set()


@pytest.mark.parametrize("failure", [False, True])
def test_alarm_guard_restores_mask_handler_and_disarms(harness, monkeypatch, failure):
    harness.signals.masked = {signal.SIGALRM, signal.SIGUSR1}
    original_handler = harness.signals.handlers[signal.SIGALRM]
    original = harness.outer.verify_staged_overhead_report
    def verify(*args, **kwargs):
        assert signal.SIGALRM not in harness.signals.masked
        assert harness.signals.alarm_at == 3700
        if failure:
            raise ValueError("validation failed")
        return original(*args, **kwargs)
    monkeypatch.setattr(harness.outer, "verify_staged_overhead_report", verify)
    assert harness.run() == (2 if failure else 0)
    assert harness.signals.masked == {signal.SIGALRM, signal.SIGUSR1}
    assert harness.signals.handlers[signal.SIGALRM] == original_handler
    assert harness.signals.alarm_at is None


def test_existing_alarm_is_preserved_and_launch_fails_closed(harness):
    harness.signals.setitimer(signal.ITIMER_REAL, 30, 5)
    assert harness.run() == 2
    assert harness.children == []
    assert harness.signals.getitimer(signal.ITIMER_REAL) == (30, 5)


def test_preexisting_pending_alarm_is_not_consumed_or_repurposed(harness):
    harness.signals.pending.add(signal.SIGALRM)
    assert harness.run() == 2
    assert harness.children == [] and harness.signals.pending == {signal.SIGALRM}


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_parent_alarm_does_not_mask_or_override_interruption(harness, monkeypatch, signum):
    def blocked(*args, **kwargs):
        assert not ({signal.SIGINT, signal.SIGTERM} & harness.signals.masked)
        harness.state.request(signum, None)
        harness.signals.block(7200)
        pytest.fail("deadline did not interrupt the blocked operation")
    monkeypatch.setattr(harness.outer, "verify_staged_overhead_report", blocked)
    assert harness.run() == 128 + signum
    assert harness.clock() == 3700 and harness.signals.alarm_at is None


def test_alarm_arming_failure_restores_original_signal_state(harness, monkeypatch):
    original = harness.signals.setitimer
    def fail_arm(which, seconds, interval=0):
        if seconds:
            raise OSError("timer could not be armed")
        return original(which, seconds, interval)
    monkeypatch.setattr(harness.signals, "setitimer", fail_arm)
    harness.signals.masked = {signal.SIGUSR1}
    assert harness.run() == 2
    assert harness.children == [] and harness.signals.alarm_at is None
    assert harness.signals.masked == {signal.SIGUSR1}
    assert harness.signals.handlers[signal.SIGALRM] == signal.getsignal(signal.SIGALRM)


@pytest.mark.parametrize("delivery", ["pending", "restoration_race"])
def test_alarm_at_guard_cleanup_is_drained_and_fails_closed(harness, monkeypatch, delivery):
    original_verify = harness.outer.verify_staged_overhead_report
    cleanup = []
    def verify(*args, **kwargs):
        result = original_verify(*args, **kwargs)
        harness.clock.now = 3700
        if delivery == "pending":
            harness.signals.pending.add(signal.SIGALRM)
        else:
            cleanup.append(True)
        return result
    original_mask = harness.signals.pthread_sigmask
    def mask(how, values):
        if cleanup and how == signal.SIG_BLOCK and signal.SIGALRM in values:
            cleanup.clear()
            harness.signals.handlers[signal.SIGALRM](signal.SIGALRM, None)
        return original_mask(how, values)
    monkeypatch.setattr(harness.outer, "verify_staged_overhead_report", verify)
    monkeypatch.setattr(harness.signals, "pthread_sigmask", mask)
    assert harness.run() == 2
    assert harness.clock() == 3700 and not harness.canonical.exists()
    assert harness.signals.alarm_at is None and not harness.signals.pending
    assert harness.signals.masked == set()
    assert harness.signals.handlers[signal.SIGALRM] == signal.getsignal(signal.SIGALRM)


@pytest.mark.parametrize("phase", ["write", "link", "fsync", "readback"])
def test_blocked_commit_io_is_interrupted_before_io_returns(harness, monkeypatch, phase):
    completed = []
    def commit(*args, **kwargs):
        attr = {"write": "_write_file", "link": "link", "fsync": "fsync", "readback": "_read_file"}[phase]
        owner = harness.outer.os if phase in {"link", "fsync"} else harness.outer
        original = getattr(owner, attr)
        def blocked(*a, **kw):
            harness.signals.block(7200)
            completed.append(phase)
            return original(*a, **kw)
        with monkeypatch.context() as patch:
            patch.setattr(owner, attr, blocked)
            return harness.real_commit(*args, **kwargs)
    monkeypatch.setattr(harness.outer, "commit_outer_exit", commit)
    assert harness.run() == 2
    assert harness.clock() == 3700 and completed == []
    assert harness.signals.alarm_at is None


def test_blocked_publication_rename_cannot_finish_after_deadline(harness, monkeypatch):
    completed = []
    def blocked(*args, **kwargs):
        harness.signals.block(7200)
        completed.append(True)
    monkeypatch.setattr(aggregate, "_rename_no_replace", blocked)
    assert harness.run() == 2
    assert harness.clock() == 3700 and completed == []
    assert not harness.canonical.exists()


# Round 2 R1: the first timeout must not consume protection for helper cleanup.
@pytest.mark.parametrize("phase", ["open", "listdir", "unlink", "fsync"])
def test_timeout_during_publication_reinterrupts_blocked_handoff_cleanup(harness, monkeypatch, phase):
    reached, completed = [], []
    original = getattr(aggregate.os, phase)

    def blocked_cleanup(*args, **kwargs):
        if harness.clock() >= 3700:
            reached.append(phase)
            harness.signals.block(7200)
            completed.append(phase)
        return original(*args, **kwargs)

    def blocked_rename(*args, **kwargs):
        harness.signals.block(7200)
        pytest.fail("initial publication timeout did not interrupt")

    monkeypatch.setattr(aggregate.os, phase, blocked_cleanup)
    monkeypatch.setattr(aggregate, "_rename_no_replace", blocked_rename)
    assert harness.run() == 2
    assert reached == [phase] and completed == []
    assert 3700 <= harness.clock() <= 3700.1
    assert harness.signals.alarm_at is None and not harness.signals.pending
    assert harness.signals.masked == set()
    assert harness.signals.handlers[signal.SIGALRM] == signal.getsignal(signal.SIGALRM)
    assert not harness.canonical.exists()


@pytest.mark.parametrize("phase", ["listdir", "unlink", "close"])
def test_timeout_during_exit_commit_reinterrupts_blocked_cleanup(harness, monkeypatch, phase):
    reached, completed = [], []

    def commit(*args, **kwargs):
        original = getattr(harness.outer.os, phase)

        def blocked_cleanup(*a, **kw):
            if harness.clock() >= 3700:
                reached.append(phase)
                harness.signals.block(7200)
                completed.append(phase)
            return original(*a, **kw)

        def blocked_link(*a, **kw):
            harness.signals.block(7200)
            pytest.fail("initial commit timeout did not interrupt")

        with monkeypatch.context() as patch:
            patch.setattr(harness.outer.os, phase, blocked_cleanup)
            patch.setattr(harness.outer.os, "link", blocked_link)
            return harness.real_commit(*args, **kwargs)

    monkeypatch.setattr(harness.outer, "commit_outer_exit", commit)
    assert harness.run() == 2
    assert reached == [phase] and completed == []
    assert 3700 <= harness.clock() <= 3700.1
    assert harness.signals.alarm_at is None and not harness.signals.pending
    assert harness.signals.masked == set()
    assert not harness.exit_path.exists()


class FakeProcessExit(BaseException):
    def __init__(self, code):
        self.code = code


def executable_call(harness, exit_func):
    argv = ["--manifest", str(harness.manifest), "--confirm-overhead-study"]
    return harness.outer._executable_main(
        argv, exit_func=exit_func, process_factory=harness.spawn, clock=harness.clock,
        power_check=harness.power, listener_check=harness.listener, processes_check=harness.processes,
    )


# Round 2 R3: SIG_IGN must not discard a signal before actual OS exit selection.
@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
@pytest.mark.parametrize("arrival", ["before_cutoff", "at_cutoff"])
def test_executable_records_signal_before_ignore_can_discard_it(harness, monkeypatch, signum, arrival):
    watched = {signal.SIGINT, signal.SIGTERM}
    harness.signals.handlers.update(dict.fromkeys(watched, signal.SIG_IGN))
    harness.signals.masked = {signal.SIGUSR1}
    original_mask = harness.signals.pthread_sigmask
    injected, exits = [], []

    def mask(how, values):
        if how == signal.SIG_BLOCK and watched <= set(values) and not injected:
            assert harness.exit_path.exists(), "cutoff must follow evidence and cleanup"
            injected.append(signum)
            if arrival == "before_cutoff":
                harness.signals.send(signum)
            previous = original_mask(how, values)
            if arrival == "at_cutoff":
                harness.signals.send(signum)
                assert signum in harness.signals.pending
            return previous
        return original_mask(how, values)

    def exit_process(code):
        exits.append(code)
        raise FakeProcessExit(code)

    monkeypatch.setattr(harness.signals, "pthread_sigmask", mask)
    with pytest.raises(FakeProcessExit) as caught:
        executable_call(harness, exit_process)
    assert caught.value.code == 128 + signum and exits == [128 + signum]
    assert injected == [signum]
    assert watched <= harness.signals.masked and signal.SIGUSR1 in harness.signals.masked
    assert all(callable(harness.signals.handlers[number]) for number in watched)
    assert not harness.signals.pending
    assert json.loads(harness.canonical.read_bytes())["status"] == "ACCEPTED"
    assert json.loads(harness.exit_path.read_bytes())["outer_exit_code"] == 0


@pytest.mark.parametrize("status, expected", [("ACCEPTED", 0), ("REJECTED", 1), ("INVALID_EVIDENCE", 2)])
def test_executable_exits_only_after_evidence_and_cleanup(harness, status, expected):
    harness.report_status = status
    harness.signals.handlers[signal.SIGINT] = signal.SIG_IGN
    harness.signals.handlers[signal.SIGTERM] = signal.SIG_IGN

    def exit_process(code):
        assert harness.children[0].waited
        assert harness.exit_path.exists()
        assert json.loads(harness.exit_path.read_bytes())["outer_exit_code"] == expected
        assert {signal.SIGINT, signal.SIGTERM} <= harness.signals.masked
        raise FakeProcessExit(code)

    with pytest.raises(FakeProcessExit) as caught:
        executable_call(harness, exit_process)
    assert caught.value.code == expected


def test_library_main_preserves_incoming_ignore_dispositions_and_mask(harness):
    watched = {signal.SIGINT, signal.SIGTERM}
    harness.signals.handlers.update(dict.fromkeys(watched, signal.SIG_IGN))
    previous = dict(harness.signals.handlers)
    harness.signals.masked = {signal.SIGUSR1}
    assert harness.outer.main(
        ["--manifest", str(harness.manifest), "--confirm-overhead-study"],
        process_factory=harness.spawn, clock=harness.clock, power_check=harness.power,
        listener_check=harness.listener, processes_check=harness.processes,
    ) == 0
    assert harness.signals.handlers == previous
    assert harness.signals.masked == {signal.SIGUSR1}


def test_repeated_alarm_races_cannot_interrupt_guard_restoration(harness, monkeypatch):
    original_mask = harness.signals.pthread_sigmask
    races = []

    def blocked(*args, **kwargs):
        harness.signals.block(7200)

    def mask(how, values):
        if (harness.clock() >= 3700 and how == signal.SIG_BLOCK
                and signal.SIGALRM in values and len(races) < 2):
            races.append(True)
            harness.signals.handlers[signal.SIGALRM](signal.SIGALRM, None)
        return original_mask(how, values)

    monkeypatch.setattr(harness.signals, "pthread_sigmask", mask)
    monkeypatch.setattr(harness.outer, "verify_staged_overhead_report", blocked)
    assert harness.run() == 2
    assert len(races) == 2
    assert harness.signals.alarm_at is None and harness.signals.interval == 0
    assert not harness.signals.pending and harness.signals.masked == set()
    assert harness.signals.handlers[signal.SIGALRM] == signal.getsignal(signal.SIGALRM)


def test_deadline_persists_across_multiple_nested_cleanup_blocks(harness):
    reached, completed = [], []

    def block(label):
        reached.append(label)
        harness.signals.block(7200)
        completed.append(label)

    def operation():
        try:
            try:
                block("operation")
            finally:
                block("inner cleanup")
        finally:
            block("outer cleanup")

    with pytest.raises(TimeoutError):
        harness.outer._parent_call(3700, harness.clock, operation)
    assert reached == ["operation", "inner cleanup", "outer cleanup"] and completed == []
    assert 3700 <= harness.clock() <= 3700.1
    assert harness.signals.alarm_at is None and harness.signals.interval == 0
