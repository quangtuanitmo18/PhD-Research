"""D-1 (T9 on image 2g, 2026-11-23; decision in chat, Category A): SIGTERM and SIGHUP stop a
server-owning command in a controlled way.

In T9 a SIGTERM ended ``collect`` without running its ``finally``; its vLLM server (own process group)
survived, and the resume was refused with ``PORT_IN_USE``. Now:
- ``qualify``, ``estimate`` and ``collect`` turn SIGTERM and SIGHUP into SignalTerminated: every
  ``finally`` runs, the servers are stopped, the run in progress is PARTIAL with SIGNAL_TERMINATED,
  and the exit status is 128 + the signal;
- a SIGKILL cannot be caught. Its server survives and ``stop-owned`` (the registry) removes it; the
  next start then proceeds. Nothing kills a server on a later start.
"""

from __future__ import annotations

import json
import os
import platform
import signal
import socket
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from paper1 import nvidia_commands as cmds
from paper1 import nvidia_runtime as rt

SRC = Path(__file__).resolve().parents[1] / "src"

# A command that owns one real server process (own session, listening on a port) through the real
# lifecycle manager and the real stop-on-exit helper, wrapped like qualify/estimate/collect.
DRIVER = textwrap.dedent("""
    import subprocess, sys, time
    from pathlib import Path
    from paper1 import nvidia_commands as cmds, nvidia_runtime as rt

    camp, port = Path(sys.argv[1]), int(sys.argv[2])
    # no SO_REUSEADDR: on macOS a second SO_REUSEADDR bind would succeed and hide the listener
    server = ("import socket, sys, time; s = socket.socket(); "
              "s.bind(('127.0.0.1', int(sys.argv[1]))); s.listen(); time.sleep(300)")

    def spawn(_model, _cond):
        return subprocess.Popen([sys.executable, "-c", server, str(port)], start_new_session=True)

    rt.SingleGpuServerLifecycleManager.wait_healthy = lambda self, timeout_s: True
    rt.SingleGpuServerLifecycleManager._verify_spawned_process_cmdline = lambda *_a: None
    rt.SingleGpuServerLifecycleManager.quiesce_and_drain = lambda self, timeout_s=30.0: None
    cfg = {"server_spawn_hook": spawn, "term_timeout_s": 2.0, "kill_timeout_s": 2.0,
           "port_release_timeout_s": 5.0}

    def run():
        owned = []
        try:
            mgr = rt.SingleGpuServerLifecycleManager(campaign_dir=camp, port=port, runtime_cfg=cfg)
            owned.append(mgr)
            mgr.start_server("main7b", "C")
            print("READY", flush=True)
            while True:
                time.sleep(0.1)
        finally:
            cmds._stop_owned_cli_servers(owned)

    sys.exit(cmds._with_terminating_signals("collect", run))
""")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _registry(camp: Path) -> dict:
    path = camp / "manifest" / "lifecycle-servers.json"
    return json.loads(path.read_text())["servers"] if path.is_file() else {}


def _listening(port: int) -> bool:
    """A connect, not a bind: on macOS a SO_REUSEADDR bind succeeds next to a listener."""
    with socket.socket() as s:
        s.settimeout(1.0)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _wait(cond, timeout: float = 10.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


def _start_driver(tmp_path: Path) -> tuple[subprocess.Popen, Path, int, int]:
    camp, port = tmp_path / "camp", _free_port()
    (camp / "manifest").mkdir(parents=True)
    script = tmp_path / "driver.py"
    script.write_text(DRIVER)
    env = {**os.environ, "PYTHONPATH": str(SRC), "PYTHONDONTWRITEBYTECODE": "1"}
    proc = subprocess.Popen([sys.executable, str(script), str(camp), str(port)], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert proc.stdout is not None and proc.stdout.readline().strip() == "READY", proc.stderr.read()
    servers = _registry(camp)
    assert len(servers) == 1 and _wait(lambda: _listening(port)), "the test server did not listen"
    return proc, camp, port, int(next(iter(servers)))


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGHUP])
def test_a_terminating_signal_mid_command_leaves_no_server(tmp_path: Path, signum: int) -> None:
    proc, camp, port, server_pid = _start_driver(tmp_path)
    try:
        proc.send_signal(signum)
        _out, err = proc.communicate(timeout=30)
        assert proc.returncode == 128 + signum, err
        assert f"SIGNAL_TERMINATED ({signal.Signals(signum).name})" in err
        assert _wait(lambda: not _alive(server_pid)), "the server survived the signal (T9 D-1)"
        assert _registry(camp) == {} and not _listening(port)
    finally:
        if _alive(server_pid):
            os.killpg(server_pid, signal.SIGKILL)


def test_after_a_sigkill_stop_owned_cleans_up_and_the_next_start_proceeds(tmp_path: Path) -> None:
    proc, camp, port, server_pid = _start_driver(tmp_path)
    try:
        proc.kill()
        proc.wait(timeout=10)
        assert _alive(server_pid) and _listening(port), "SIGKILL cannot be caught: an orphan remains"
        if platform.system() == "Linux":  # the bind-based port check is exact on Linux only
            # The next start refuses and names the recovery; it never kills the orphan itself.
            mgr = rt.SingleGpuServerLifecycleManager(campaign_dir=camp, port=port, runtime_cfg={
                "server_spawn_hook": lambda *_a: pytest.fail("spawned onto a busy port")})
            with pytest.raises(RuntimeError, match="PORT_IN_USE.*never kills it.*stop-owned"):
                mgr.start_server("main7b", "C")
            assert _alive(server_pid)
        report = rt.stop_lifecycle_servers(camp, port=port, term_timeout_s=2.0, kill_timeout_s=2.0)
        assert report["stopped"] == [{"pid": server_pid, "found_by": "registry"}] and report["port_free"] is True
        assert _wait(lambda: not _alive(server_pid)) and _registry(camp) == {}
        # resume: the port is free again, so a new server can start
        assert not _listening(port) and rt._port_free_within(port, 2.0)
    finally:
        if _alive(server_pid):
            os.killpg(server_pid, signal.SIGKILL)


def test_the_handler_raises_once_restores_handlers_and_forgets_the_signal() -> None:
    before = {s: signal.getsignal(s) for s in rt.TERMINATING_SIGNALS}
    with pytest.raises(rt.SignalTerminated) as info, rt.terminating_signals_raise() as received:
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(1)
    assert info.value.signum == signal.SIGTERM and received == [signal.SIGTERM]
    assert {s: signal.getsignal(s) for s in rt.TERMINATING_SIGNALS} == before
    assert rt.received_terminating_signal() is None
    with rt.terminating_signals_raise() as received:
        with pytest.raises(rt.SignalTerminated):
            os.kill(os.getpid(), signal.SIGHUP)
            time.sleep(1)
        os.kill(os.getpid(), signal.SIGHUP)  # the second one is ignored: the stop path is not cut short
        time.sleep(0.2)
        assert received == [signal.SIGHUP, signal.SIGHUP] and rt.received_terminating_signal() == signal.SIGHUP


def test_collect_marks_the_run_in_progress_partial_with_signal_terminated(tmp_path: Path, monkeypatch) -> None:
    """In-process production collect on the frozen pilot fixture: SIGTERM during run 2 of 3."""
    # imported here: the other tests of this file also run on the pod, where only tests/ is copied
    from tests.v4_pilot_collect_fixtures import (
        ATTEMPTS,
        PILOT,
        FakeEngine,
        SamplerLog,
        collect_hooks,
        seat_and_freeze,
    )

    seeded, camp, _toml, runs, hooks, trace = seat_and_freeze(tmp_path, attempts=ATTEMPTS)
    chosen = [r.run_id for r in runs][:3]
    cfg_path = camp / "manifest" / "runtime-config.json"
    cfg = json.loads(cfg_path.read_text("utf-8"))
    cfg["run_ids"] = chosen
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    original = FakeEngine.generate
    order: list[str] = []  # runs in execution order (macroblock order, not list order)
    sent: list[str] = []

    async def generate(self, spec):
        run_id = next(c for c in chosen if str(spec.request_id).startswith(c))
        if run_id not in order:
            order.append(run_id)
        if len(order) == 2 and not sent:  # the first request of the second run executed
            sent.append(str(spec.request_id))
            os.kill(os.getpid(), signal.SIGTERM)
        return await original(self, spec)

    monkeypatch.setattr(FakeEngine, "generate", generate)
    argv = ["collect", "--campaign", PILOT, "--root", str(seeded.root), "--manifest", str(camp / "main.json")]
    engine = FakeEngine(trace)
    rc = cmds.campaign_main(argv, runtime_hooks=collect_hooks(seeded, camp, runs, hooks, engine, SamplerLog()))
    assert sent and rc == 128 + signal.SIGTERM
    first, second = order
    third = next(c for c in chosen if c not in order)
    ledger = json.loads((camp / "manifest" / "campaign-ledger.json").read_text())
    assert ledger["runs"][first]["status"] == "COMPLETE"
    assert (ledger["runs"][second]["status"], ledger["runs"][second]["reason"]) == ("PARTIAL", "SIGNAL_TERMINATED")
    assert ledger["runs"][third]["status"] == "PLANNED_NOT_STARTED"
    assert ledger["state"] == "PARTIAL" and ledger.get("stop_reason") == "SIGNAL_TERMINATED"
    artifact = json.loads((camp / "raw" / second / "failure-artifact.json").read_text())
    assert artifact["reason"] == "SIGNAL_TERMINATED"
    # resume: the interrupted run is never re-run; the next one runs
    monkeypatch.setattr(FakeEngine, "generate", original)
    engine2 = FakeEngine(trace)  # the admission collector reads this path (as the other resume tests)
    rc2 = cmds.campaign_main(argv, runtime_hooks=collect_hooks(seeded, camp, runs, hooks, engine2, SamplerLog()))
    ledger = json.loads((camp / "manifest" / "campaign-ledger.json").read_text())
    assert (ledger["runs"][second]["status"], ledger["runs"][second]["reason"]) == ("PARTIAL", "SIGNAL_TERMINATED")
    assert ledger["runs"][third]["status"] == "COMPLETE", (rc2, ledger["runs"][third])
