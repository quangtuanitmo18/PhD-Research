"""Actual process-exit capture with tiny local children only."""

from __future__ import annotations

import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "experiments/run_mlx_event_overhead_once.py"
OUTER = ROOT / "experiments/run_mlx_event_overhead.py"


@pytest.fixture
def runner():
    assert TARGET.is_file(), "actual-exit runner is absent"
    spec = importlib.util.spec_from_file_location("overhead_process_runner", TARGET)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def harness(runner, tmp_path, monkeypatch):
    manifest = tmp_path / "prepared/manifest.json"
    manifest.parent.mkdir()
    controller = manifest.parent / "controller"
    (controller / "experiments").mkdir(parents=True)
    (controller / "src/paper1").mkdir(parents=True)
    (controller / "experiments/run_mlx_event_overhead.py").write_bytes(b"FROZEN = True\n")
    (controller / "experiments/run_mlx_event_overhead_once.py").write_bytes(
        b"FROZEN = True\n"
    )
    manifest.write_bytes(b'{"approved_phase":"PREPARED_NOT_AUTHORIZED","live_authorized":false}\n')
    roots = {}
    for name in ("condition_bundle_root", "lifecycle_root", "staging_root", "report_root"):
        path = manifest.parent / name
        path.mkdir()
        roots[name] = str(path)
    prep = SimpleNamespace(
        schema_version="paper1.mei_overhead.prepare.v3",
        study_id="study",
        approved_phase="PREPARED_NOT_AUTHORIZED",
        live_authorized=False,
        authorized_at_utc=None,
        deadlines={"study_s": 10},
        paths={"prepared_root": str(manifest.parent), **roots},
        environment_contract={
            "runtime_identity": {"python_launch": {"path": "/pinned/python3.12"}},
            "child_environment": {},
        },
        controller_source={"project_root": str(controller), "files": {}},
    )
    calls = []
    monkeypatch.setattr(runner, "load_overhead_manifest", lambda path, require_live=False: prep)
    monkeypatch.setattr(runner, "attest_overhead_inputs", lambda value: calls.append(value))

    def environment(value, inherited):
        assert value is prep and inherited == {}
        return {
            "PYTHONPATH": "/reviewed/src:/reviewed/runtime:/reviewed/harness",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONNOUSERSITE": "1",
            "PYTHONSAFEPATH": "1",
        }

    monkeypatch.setattr(runner, "child_environment", environment)
    launch_env = {
        "PYTHONPATH": "/reviewed/src:/reviewed/runtime:/reviewed/harness",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONSAFEPATH": "1",
        "LC_ALL": "C",
        "LANG": "C",
    }
    return SimpleNamespace(
        module=runner,
        manifest=manifest,
        prep=prep,
        digest=sha256(manifest.read_bytes()).hexdigest(),
        calls=calls,
        output=Path(roots["report_root"]) / "process-runner-exit.json",
        launch_env=launch_env,
    )


def _argv(harness, *, digest=None, confirm=True):
    argv = [
        "--manifest",
        str(harness.manifest),
        "--authorized-manifest-sha256",
        harness.digest if digest is None else digest,
    ]
    if confirm:
        argv.append("--confirm-overhead-study")
    return argv


def _tiny_process_factory(source, observations):
    def spawn(argv, **kwargs):
        observations.append((argv, kwargs))
        return subprocess.Popen(
            [sys.executable, "-S", "-c", source],
            env={},
            start_new_session=kwargs["start_new_session"],
            stdin=kwargs["stdin"],
        )

    return spawn


@pytest.mark.parametrize(
    ("source", "returncode", "exit_code", "child_signal", "wrapper_code"),
    (
        ("raise SystemExit(0)", 0, 0, None, 0),
        ("raise SystemExit(1)", 1, 1, None, 1),
        ("raise SystemExit(2)", 2, 2, None, 2),
        ("import os, signal; os.kill(os.getpid(), signal.SIGTERM)", -signal.SIGTERM, None, signal.SIGTERM, 128 + signal.SIGTERM),
    ),
)
def test_records_actual_os_returncode_and_mirrors_supported_exit_semantics(
    harness, source, returncode, exit_code, child_signal, wrapper_code,
):
    observations = []
    code = harness.module.main(
        _argv(harness),
        inherited_environment=harness.launch_env,
        no_site=True,
        process_factory=_tiny_process_factory(source, observations),
    )

    assert code == wrapper_code
    payload = json.loads(harness.output.read_bytes())
    assert payload["subprocess_returncode"] == returncode
    assert payload["exit_code"] == exit_code
    assert payload["signal"] == child_signal
    assert payload["reaped"] is True
    assert payload["preparation_manifest_sha256"] == harness.digest
    assert payload["study_id"] == "study"
    assert payload["argv"] == [
        "/pinned/python3.12",
        "-S",
        str(harness.manifest.parent / "controller/experiments/run_mlx_event_overhead.py"),
        "--manifest",
        str(harness.manifest),
        "--confirm-overhead-study",
    ]
    assert harness.calls == [harness.prep]
    assert observations[0][1]["env"] == {
        "PYTHONPATH": "/reviewed/src:/reviewed/runtime:/reviewed/harness",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONSAFEPATH": "1",
        "LC_ALL": "C",
        "LANG": "C",
    }
    assert observations[0][1]["start_new_session"] is True
    assert observations[0][1]["stdin"] is subprocess.DEVNULL


def test_timeout_terminates_owned_session_reaps_and_fails_closed(harness, monkeypatch):
    observations = []
    monkeypatch.setattr(harness.module, "PARENT_MARGIN_SECONDS", 0.02)
    harness.prep.deadlines["study_s"] = 0
    code = harness.module.main(
        _argv(harness),
        inherited_environment=harness.launch_env,
        no_site=True,
        process_factory=_tiny_process_factory("import time; time.sleep(60)", observations),
    )

    assert code == 2
    payload = json.loads(harness.output.read_bytes())
    assert payload["reaped"] is True
    assert payload["subprocess_returncode"] in {-signal.SIGTERM, -signal.SIGKILL}
    assert payload["signal"] in {signal.SIGTERM, signal.SIGKILL}


def test_timeout_cleanup_never_exceeds_study_budget_plus_parent_margin(
    harness, monkeypatch,
):
    class Clock:
        now = 10.0

        def __call__(self):
            return self.now

    clock = Clock()

    class Child:
        pid = 4321
        args = ("fake",)
        returncode = None

        def poll(self):
            return self.returncode

        def wait(self, timeout):
            clock.now += timeout
            if self.returncode is None:
                raise subprocess.TimeoutExpired(self.args, timeout)
            return self.returncode

    child = Child()
    sent = []

    def killpg(pid, signum):
        sent.append((pid, signum))
        if signum == signal.SIGKILL:
            child.returncode = -signal.SIGKILL

    monkeypatch.setattr(harness.module, "PARENT_MARGIN_SECONDS", 0.02)
    monkeypatch.setattr(harness.module, "PARENT_CLEANUP_GRACE_SECONDS", 5.0)
    harness.prep.deadlines["study_s"] = 0
    assert harness.module.main(
        _argv(harness), inherited_environment=harness.launch_env, no_site=True, clock=clock,
        process_factory=lambda *args, **kwargs: child, killpg=killpg,
    ) == 2
    assert clock.now <= 10.02
    assert sent == [(4321, signal.SIGTERM), (4321, signal.SIGKILL)]
    assert not harness.output.exists()


def test_wait_failure_still_terminates_and_reaps_before_fail_closed(harness):
    class Child:
        pid = 9876
        args = ("fake",)
        returncode = None
        waits = 0

        def poll(self):
            return self.returncode

        def wait(self, timeout):
            self.waits += 1
            if self.waits == 1:
                raise OSError("injected wait failure")
            return self.returncode

    child = Child()
    sent = []

    def killpg(pid, signum):
        sent.append((pid, signum))
        child.returncode = -signum

    assert harness.module.main(
        _argv(harness), inherited_environment=harness.launch_env, no_site=True,
        process_factory=lambda *args, **kwargs: child, killpg=killpg,
    ) == 2
    assert sent == [(9876, signal.SIGTERM)]
    payload = json.loads(harness.output.read_bytes())
    assert payload["subprocess_returncode"] == -signal.SIGTERM
    assert payload["reaped"] is True


def test_parent_signal_is_forwarded_only_to_owned_child_session(harness):
    forwarded = []

    class Child:
        pid = 5432
        args = ("fake",)
        returncode = None

        def poll(self):
            return self.returncode

        def wait(self, timeout):
            os.kill(os.getpid(), signal.SIGINT)
            self.returncode = -signal.SIGINT
            return self.returncode

    assert harness.module.main(
        _argv(harness), inherited_environment=harness.launch_env, no_site=True,
        process_factory=lambda *args, **kwargs: Child(),
        killpg=lambda pid, signum: forwarded.append((pid, signum)),
    ) == 128 + signal.SIGINT
    assert forwarded == [(5432, signal.SIGINT)]


def test_signal_during_authorization_prevents_dispatch_and_record(
    harness, monkeypatch
):
    original = harness.module._authorize

    def authorize(*args):
        result = original(*args)
        os.kill(os.getpid(), signal.SIGTERM)
        return result

    def spawn(*args, **kwargs):
        pytest.fail("spawned after an interruption was recorded")

    monkeypatch.setattr(harness.module, "_authorize", authorize)
    assert harness.module.main(
        _argv(harness),
        inherited_environment=harness.launch_env,
        no_site=True,
        process_factory=spawn,
    ) == 128 + signal.SIGTERM
    assert not harness.output.exists()


def test_signal_during_spawn_is_replayed_to_owned_group_reaped_and_recorded(harness):
    spawned = []
    forwarded = []

    def spawn(*args, **kwargs):
        child = subprocess.Popen(
            [sys.executable, "-S", "-c", "import time; time.sleep(0.2)"],
            env={},
            start_new_session=True,
            stdin=subprocess.DEVNULL,
        )
        spawned.append(child)
        os.kill(os.getpid(), signal.SIGTERM)
        return child

    def forward(pid, signum):
        forwarded.append((pid, signum))
        os.killpg(pid, signum)

    assert harness.module.main(
        _argv(harness),
        inherited_environment=harness.launch_env,
        no_site=True,
        process_factory=spawn,
        killpg=forward,
    ) == 128 + signal.SIGTERM
    assert len(spawned) == 1
    assert forwarded == [(spawned[0].pid, signal.SIGTERM)]
    assert spawned[0].returncode == -signal.SIGTERM
    payload = json.loads(harness.output.read_bytes())
    assert payload["subprocess_returncode"] == -signal.SIGTERM
    assert payload["signal"] == signal.SIGTERM
    assert payload["reaped"] is True
    assert payload["parent_interruption_signal"] == signal.SIGTERM
    assert payload["wrapper_exit_code"] == 128 + signal.SIGTERM


def test_child_attachment_replays_first_signal_and_preserves_later_forwarding(runner):
    forwarded = []

    class Child:
        pid = 2468

        @staticmethod
        def poll():
            return None

    state = runner.InterruptionState(
        lambda pid, signum: forwarded.append((pid, signum))
    )
    state.request(signal.SIGTERM, None)
    state.attach(Child())
    state.request(signal.SIGINT, None)

    assert state.signum == signal.SIGTERM
    assert forwarded == [
        (2468, signal.SIGTERM),
        (2468, signal.SIGINT),
    ]


def test_post_reap_pre_cutoff_signal_selects_recorded_wrapper_exit(
    harness, monkeypatch
):
    handlers = {
        signal.SIGINT: lambda _signum, _frame: None,
        signal.SIGTERM: lambda _signum, _frame: None,
    }

    def install(signum, handler):
        previous = handlers.get(signum, signal.SIG_DFL)
        handlers[signum] = handler
        return previous

    monkeypatch.setattr(harness.module.signal, "signal", install)
    monkeypatch.setattr(
        harness.module,
        "_outer_exit_binding",
        lambda *args: (
            handlers[signal.SIGINT](signal.SIGINT, None),
            ("ABSENT", None, None, None),
        )[1],
    )

    assert harness.module.main(
        _argv(harness),
        inherited_environment=harness.launch_env,
        no_site=True,
        process_factory=_tiny_process_factory("raise SystemExit(0)", []),
    ) == 128 + signal.SIGINT
    payload = json.loads(harness.output.read_bytes())
    assert payload["subprocess_returncode"] == 0
    assert payload["parent_interruption_signal"] == signal.SIGINT
    assert payload["wrapper_exit_code"] == 128 + signal.SIGINT


def test_outer_exit_read_is_bounded_by_parent_deadline(harness, monkeypatch):
    monkeypatch.setattr(harness.module, "PARENT_MARGIN_SECONDS", 0.05)
    harness.prep.deadlines["study_s"] = 0
    monkeypatch.setattr(
        harness.module,
        "_outer_exit_binding",
        lambda *args: (time.sleep(0.2), ("ABSENT", None, None, None))[1],
    )

    started = time.monotonic()
    assert harness.module.main(
        _argv(harness),
        inherited_environment=harness.launch_env,
        no_site=True,
        process_factory=_tiny_process_factory("raise SystemExit(0)", []),
    ) == 2
    assert time.monotonic() - started < 0.18
    assert not harness.output.exists()


@pytest.mark.parametrize("operation", ("write", "link", "fsync", "read"))
def test_record_publication_operations_are_bounded_and_never_rewritten(
    harness, monkeypatch, operation
):
    monkeypatch.setattr(harness.module, "PARENT_MARGIN_SECONDS", 0.05)
    harness.prep.deadlines["study_s"] = 0
    if operation == "write":
        original = harness.module._write_file
        monkeypatch.setattr(
            harness.module,
            "_write_file",
            lambda *args, **kwargs: (time.sleep(0.2), original(*args, **kwargs))[1],
        )
    elif operation == "link":
        original = harness.module.os.link
        monkeypatch.setattr(
            harness.module.os,
            "link",
            lambda *args, **kwargs: (time.sleep(0.2), original(*args, **kwargs))[1],
        )
    elif operation == "fsync":
        original = harness.module.os.fsync
        monkeypatch.setattr(
            harness.module.os,
            "fsync",
            lambda *args, **kwargs: (time.sleep(0.2), original(*args, **kwargs))[1],
        )
    else:
        original = harness.module._read_file
        monkeypatch.setattr(
            harness.module,
            "_read_file",
            lambda *args, **kwargs: (time.sleep(0.2), original(*args, **kwargs))[1],
        )

    started = time.monotonic()
    assert harness.module.main(
        _argv(harness),
        inherited_environment=harness.launch_env,
        no_site=True,
        process_factory=_tiny_process_factory("raise SystemExit(0)", []),
    ) == 2
    assert time.monotonic() - started < 0.18
    if harness.output.exists():
        published = harness.output.read_bytes()
        assert harness.module.main(
            _argv(harness),
            inherited_environment=harness.launch_env,
            no_site=True,
            process_factory=lambda *args, **kwargs: pytest.fail("spawned"),
        ) == 2
        assert harness.output.read_bytes() == published


def test_executable_retains_signal_ownership_until_os_exit(runner, monkeypatch):
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return 0

    class Exited(BaseException):
        pass

    monkeypatch.setattr(runner, "main", run)
    monkeypatch.setattr(
        runner.signal,
        "pthread_sigmask",
        lambda how, watched: calls.append((how, watched)),
    )
    with pytest.raises(Exited):
        runner._executable_main(
            ["args"], exit_func=lambda code: (_ for _ in ()).throw(Exited(code))
        )
    assert calls[0][1]["retain_signal_handlers"] is True
    assert calls[1] == (
        signal.SIG_BLOCK,
        {signal.SIGINT, signal.SIGTERM},
    )


@pytest.mark.parametrize("case", ("digest", "no_site", "dirty_env", "no_confirm"))
def test_authorization_and_launch_gates_reject_before_spawn(harness, case):
    argv = _argv(
        harness,
        digest="f" * 64 if case == "digest" else None,
        confirm=case != "no_confirm",
    )
    spawned = []
    code = harness.module.main(
        argv,
        inherited_environment=(
            {**harness.launch_env, "PATH": "/usr/bin"}
            if case == "dirty_env"
            else harness.launch_env
        ),
        no_site=case != "no_site",
        process_factory=lambda *a, **kw: spawned.append((a, kw)),
    )
    assert code == 2
    assert spawned == []
    assert not harness.output.exists()


@pytest.mark.parametrize(
    ("synthesized", "expected"),
    (("0x1F6:0x0:0x0", 0), ("501:0:0", 2), ("0x1f6:0x0:0x0", 2)),
)
def test_only_strict_macos_text_encoding_may_extend_exact_environment(
    harness, synthesized, expected
):
    environment = {
        **harness.launch_env,
        "__CF_USER_TEXT_ENCODING": synthesized,
    }
    spawned = []
    assert harness.module.main(
        _argv(harness),
        inherited_environment=environment,
        no_site=True,
        process_factory=_tiny_process_factory("raise SystemExit(0)", spawned),
    ) == expected
    assert bool(spawned) is (expected == 0)


def test_nonexact_manifest_path_is_rejected_before_spawn(harness):
    argv = _argv(harness)
    argv[argv.index(str(harness.manifest))] = harness.manifest.name
    assert harness.module.main(
        argv, inherited_environment=harness.launch_env, no_site=True,
        process_factory=lambda *a, **kw: pytest.fail("spawned"),
    ) == 2


@pytest.mark.parametrize(
    "occupied",
    ("condition_bundle_root", "lifecycle_root", "staging_root", "report_root"),
)
def test_nonempty_future_root_is_rejected_before_spawn(harness, occupied):
    (Path(harness.prep.paths[occupied]) / "existing").write_bytes(b"x")
    spawned = []
    assert harness.module.main(
        _argv(harness), inherited_environment=harness.launch_env, no_site=True,
        process_factory=lambda *a, **kw: spawned.append((a, kw)),
    ) == 2
    assert spawned == []


@pytest.mark.parametrize(
    "relative",
    ("lifecycle_root/outer-attempt", "report_root/process-runner-exit.json"),
)
def test_existing_attempt_or_runner_exit_is_no_replace_and_rejected(harness, relative):
    root_name, name = relative.split("/")
    path = Path(harness.prep.paths[root_name]) / name
    path.write_bytes(b"existing\n")
    assert harness.module.main(
        _argv(harness), inherited_environment=harness.launch_env, no_site=True,
        process_factory=lambda *a, **kw: pytest.fail("spawned"),
    ) == 2
    assert path.read_bytes() == b"existing\n"


def test_runner_exit_race_is_no_replace_and_fails_closed(harness):
    existing = b"racing publisher\n"

    def spawn(argv, **kwargs):
        harness.output.write_bytes(existing)
        return subprocess.Popen(
            [sys.executable, "-S", "-c", "raise SystemExit(0)"], env={},
            start_new_session=True, stdin=subprocess.DEVNULL,
        )

    assert harness.module.main(
        _argv(harness), inherited_environment=harness.launch_env, no_site=True, process_factory=spawn,
    ) == 2
    assert harness.output.read_bytes() == existing


def _outer_exit_bytes(harness, *, manifest_digest=None):
    payload = {
        "schema_version": "paper1.mei_overhead.outer_exit.v1",
        "study_id": "study",
        "preparation_manifest_sha256": manifest_digest or harness.digest,
        "lifecycle_record_sha256": None,
        "canonical_report_sha256": None,
        "aggregate_status": None,
        "inner_exit_code": None,
        "inner_signal": None,
        "outer_exit_code": 2,
        "final_power_safe": False,
        "no_owned_processes": False,
        "listener_released": False,
        "deadline_exhausted": False,
        "finished_at_utc": "2026-10-10T00:00:00+00:00",
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode() + b"\n"


@pytest.mark.parametrize("valid", (True, False))
def test_outer_exit_digest_is_bound_only_when_canonical_and_matching(harness, valid):
    raw = _outer_exit_bytes(harness, manifest_digest=None if valid else "f" * 64)

    def spawn(argv, **kwargs):
        (Path(harness.prep.paths["report_root"]) / "outer-exit.json").write_bytes(raw)
        return subprocess.Popen(
            [sys.executable, "-S", "-c", "raise SystemExit(2)"], env={},
            start_new_session=True, stdin=subprocess.DEVNULL,
        )

    assert harness.module.main(
        _argv(harness), inherited_environment=harness.launch_env, no_site=True, process_factory=spawn,
    ) == 2
    payload = json.loads(harness.output.read_bytes())
    assert payload["outer_exit_status"] == ("VALID" if valid else "INVALID")
    assert payload["outer_exit_sha256"] == (sha256(raw).hexdigest() if valid else None)
    assert payload["outer_exit_code"] == (2 if valid else None)


def test_canonical_but_malformed_outer_exit_is_not_trusted(harness):
    payload = json.loads(_outer_exit_bytes(harness))
    payload["final_power_safe"] = 1
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode() + b"\n"

    def spawn(argv, **kwargs):
        (Path(harness.prep.paths["report_root"]) / "outer-exit.json").write_bytes(raw)
        return subprocess.Popen(
            [sys.executable, "-S", "-c", "raise SystemExit(2)"], env={},
            start_new_session=True, stdin=subprocess.DEVNULL,
        )

    assert harness.module.main(
        _argv(harness), inherited_environment=harness.launch_env, no_site=True, process_factory=spawn,
    ) == 2
    record = json.loads(harness.output.read_bytes())
    assert record["outer_exit_status"] == "INVALID"
    assert record["outer_exit_sha256"] is None


def test_manifest_never_receives_runtime_authorization_or_capability(harness):
    before = harness.manifest.read_bytes()
    assert harness.module.main(
        _argv(harness), inherited_environment=harness.launch_env, no_site=True,
        process_factory=_tiny_process_factory("raise SystemExit(0)", []),
    ) == 0
    assert harness.manifest.read_bytes() == before
    assert harness.digest.encode() not in before
    payload = json.loads(before)
    assert "authorized_manifest_sha256" not in payload
    assert "capability" not in payload


def test_exact_env_i_invocation_contract(runner, tmp_path, monkeypatch):
    manifest = tmp_path / "prepared/manifest.json"
    digest = "a" * 64
    controller = manifest.parent / "controller"
    preparation = SimpleNamespace(
        schema_version="paper1.mei_overhead.prepare.v3",
        controller_source={"project_root": str(controller)},
        environment_contract={
            "runtime_identity": {"python_launch": {"path": "/pinned/python3.12"}},
            "child_environment": {
                "pythonpath": [
                    str(controller / "src"),
                    "/reviewed/runtime-site",
                    "/reviewed/harness-site",
                ]
            },
        },
    )
    monkeypatch.setattr(
        runner,
        "child_environment",
        lambda value, inherited: {
            "PYTHONPATH": os.pathsep.join(
                value.environment_contract["child_environment"]["pythonpath"]
            ),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONNOUSERSITE": "1",
            "PYTHONSAFEPATH": "1",
        },
    )
    assert runner.env_i_command(preparation, manifest, digest) == [
        "/usr/bin/env",
        "-i",
        f"PYTHONPATH={controller / 'src'}:/reviewed/runtime-site:/reviewed/harness-site",
        "PYTHONDONTWRITEBYTECODE=1",
        "PYTHONNOUSERSITE=1",
        "PYTHONSAFEPATH=1",
        "LC_ALL=C",
        "LANG=C",
        "/pinned/python3.12",
        "-S",
        str(controller / "experiments/run_mlx_event_overhead_once.py"),
        "--manifest",
        str(manifest),
        "--authorized-manifest-sha256",
        digest,
        "--confirm-overhead-study",
    ]


@pytest.mark.parametrize("returncode", (128 + signal.SIGINT, 128 + signal.SIGTERM))
def test_positive_handled_signal_exit_is_mirrored_after_record(harness, returncode):
    assert harness.module.main(
        _argv(harness), inherited_environment=harness.launch_env, no_site=True,
        process_factory=_tiny_process_factory(f"raise SystemExit({returncode})", []),
    ) == returncode
    payload = json.loads(harness.output.read_bytes())
    assert payload["subprocess_returncode"] == returncode
    assert payload["exit_code"] == returncode
    assert payload["signal"] is None
    assert payload["parent_interruption_signal"] is None
    assert payload["wrapper_exit_code"] == returncode


def test_process_runner_record_requires_reaped_true(runner):
    with pytest.raises(ValueError, match="reaped"):
        runner.ProcessRunnerExitRecord(
            schema_version=runner.SCHEMA_VERSION,
            study_id="study",
            preparation_manifest_sha256="a" * 64,
            argv=("/python", "-S", "/runner"),
            child_pid=123,
            started_at_utc="2026-10-10T00:00:00+00:00",
            finished_at_utc="2026-10-10T00:00:01+00:00",
            subprocess_returncode=0,
            exit_code=0,
            signal=None,
            reaped=False,
            parent_interruption_signal=None,
            wrapper_exit_code=0,
            outer_exit_status="ABSENT",
            outer_exit_sha256=None,
            outer_exit_code=None,
            outer_aggregate_status=None,
        )


def test_spawn_uses_frozen_controller_when_active_runner_mutates_after_authorization(
    harness, tmp_path
):
    frozen = harness.manifest.parent / "controller"
    frozen_outer = frozen / "experiments/run_mlx_event_overhead.py"
    frozen_outer.write_bytes(b"raise SystemExit(0)\n")
    (frozen / "experiments/run_mlx_event_overhead_once.py").write_bytes(b"FROZEN = True\n")
    harness.prep.controller_source = {"project_root": str(frozen), "files": {}}
    active = tmp_path / "active/run_mlx_event_overhead.py"
    active.parent.mkdir()
    active.write_bytes(b"ORIGINAL = True\n")
    active_marker = tmp_path / "active-executed"
    observed = []

    def spawn(argv, **kwargs):
        active.write_text(
            f"from pathlib import Path\nPath({str(active_marker)!r}).touch()\n",
            encoding="utf-8",
        )
        observed.append((argv, kwargs))
        return subprocess.Popen(
            [sys.executable, *argv[1:]],
            env={},
            start_new_session=kwargs["start_new_session"],
            stdin=kwargs["stdin"],
        )

    assert harness.module.main(
        _argv(harness), inherited_environment=harness.launch_env, no_site=True,
        process_factory=spawn,
    ) == 0
    assert observed[0][0][2] == str(frozen_outer)
    assert frozen_outer.read_bytes() == b"raise SystemExit(0)\n"
    assert not active_marker.exists()


