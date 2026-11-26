"""No vLLM server survives its command (T9 rerun 2026-11-23, D2/D3/F2; Category A).

In T9 a /metrics failure at exit made ``drain_and_stop`` raise before it stopped the server, the
server was in no registry, and ``stop-owned`` returned 0 with nothing stopped. Now:
- the server is recorded in ``manifest/lifecycle-servers.json`` at spawn, before any check;
- a failed drain check still stops the server and is then raised;
- a failed post-launch cmdline check stops the server;
- a busy port refuses the start with ``PORT_IN_USE``;
- ``stop-owned`` stops registry entries, the vLLM holding the port, and a vLLM whose environment points
  into the campaign, and refuses (rc 2) while the port is bound.
"""

from __future__ import annotations

import json
import platform
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from paper1 import nvidia_commands as cmds
from paper1 import nvidia_runtime as rt


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _sleeper() -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True)


def _manager(tmp_path: Path, monkeypatch, procs: list) -> rt.SingleGpuServerLifecycleManager:
    def spawn(_model, _cond):
        p = _sleeper()
        procs.append(p)
        return p

    monkeypatch.setattr(rt.SingleGpuServerLifecycleManager, "wait_healthy", lambda self, timeout_s: True)
    monkeypatch.setattr(rt.SingleGpuServerLifecycleManager, "_verify_spawned_process_cmdline", lambda *_a: None)
    cfg = {"server_spawn_hook": spawn, "term_timeout_s": 2.0, "kill_timeout_s": 2.0, "port_release_timeout_s": 2.0}
    return rt.SingleGpuServerLifecycleManager(campaign_dir=tmp_path, port=_free_port(), runtime_cfg=cfg)


def _registry(tmp_path: Path) -> dict:
    return json.loads((tmp_path / "manifest" / "lifecycle-servers.json").read_text())["servers"]


@pytest.fixture
def procs():
    started: list[subprocess.Popen] = []
    yield started
    for p in started:
        if p.poll() is None:
            p.kill()


def test_the_server_is_registered_at_spawn_and_forgotten_after_stop(tmp_path, monkeypatch, procs) -> None:
    mgr = _manager(tmp_path, monkeypatch, procs)
    monkeypatch.setattr(mgr, "quiesce_and_drain", lambda timeout_s=30.0: None)
    mgr.start_server("main7b", "C")
    pid = procs[0].pid
    assert str(pid) in _registry(tmp_path) and _registry(tmp_path)[str(pid)]["port"] == mgr.port
    mgr.drain_and_stop()
    assert procs[0].poll() is not None and _registry(tmp_path) == {}


def test_a_failed_drain_check_still_stops_the_server_and_is_raised(tmp_path, monkeypatch, procs) -> None:
    mgr = _manager(tmp_path, monkeypatch, procs)
    mgr.start_server("main7b", "C")

    def boom(timeout_s=30.0):
        raise rt.DrainFailureError("failed to fetch Prometheus /metrics: HTTP Error 500")

    monkeypatch.setattr(mgr, "quiesce_and_drain", boom)
    with pytest.raises(rt.DrainFailureError):
        mgr.drain_and_stop()
    procs[0].wait(timeout=5)
    assert procs[0].poll() is not None, "the server survived a failed drain check (T9 D2)"
    assert _registry(tmp_path) == {}


def test_metrics_500_at_exit_leaves_no_server(tmp_path, monkeypatch, procs, capsys) -> None:
    """The T4 case T9 found: the command's stop-on-exit meets a /metrics 500."""
    mgr = _manager(tmp_path, monkeypatch, procs)
    mgr.start_server("main7b", "C")
    monkeypatch.setattr(mgr, "quiesce_and_drain",
                        lambda timeout_s=30.0: (_ for _ in ()).throw(rt.DrainFailureError("HTTP Error 500")))
    cmds._stop_owned_cli_servers([mgr])
    assert "server stop on exit failed: DrainFailureError" in capsys.readouterr().err
    procs[0].wait(timeout=5)
    assert procs[0].poll() is not None


def test_a_failed_post_launch_cmdline_check_stops_the_server(tmp_path, monkeypatch, procs) -> None:
    mgr = _manager(tmp_path, monkeypatch, procs)

    def bad(*_a):
        raise RuntimeError("Post-launch /proc/<pid>/cmdline contract verification failed")

    monkeypatch.setattr(rt.SingleGpuServerLifecycleManager, "_verify_spawned_process_cmdline", bad)
    with pytest.raises(RuntimeError, match="cmdline contract"):
        mgr.start_server("main7b", "C")
    procs[0].wait(timeout=5)
    assert procs[0].poll() is not None and _registry(tmp_path) == {}


def test_a_busy_port_refuses_the_start_with_port_in_use(tmp_path, monkeypatch, procs) -> None:
    mgr = _manager(tmp_path, monkeypatch, procs)
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", mgr.port))
        holder.listen()
        with pytest.raises(RuntimeError, match=f"PORT_IN_USE: port {mgr.port}"):
            mgr.start_server("main7b", "C")
    assert procs == [], "nothing may be spawned onto a busy port"


def test_stop_lifecycle_servers_stops_a_registered_server(tmp_path, procs) -> None:
    p = _sleeper()
    procs.append(p)
    rt.record_lifecycle_server(tmp_path, pid=p.pid, pgid=p.pid, start_identity=rt.get_process_start_identity(p.pid),
                               port=_free_port(), server_tag="main7b-C")
    report = rt.stop_lifecycle_servers(tmp_path, port=_free_port(), term_timeout_s=2.0, kill_timeout_s=2.0)
    p.wait(timeout=5)
    assert report["stopped"] == [{"pid": p.pid, "found_by": "registry"}] and report["port_free"] is True
    assert _registry(tmp_path) == {}


def test_stop_lifecycle_servers_refuses_while_the_port_is_bound(tmp_path) -> None:
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen()
        port = holder.getsockname()[1]
        with pytest.raises(rt.ProcessStopError, match="STOP_OWNED_INCOMPLETE"):
            rt.stop_lifecycle_servers(tmp_path, port=port, term_timeout_s=0.1, kill_timeout_s=0.1)


def test_the_stop_owned_cli_refuses_while_the_port_is_bound(tmp_path, capsys) -> None:
    root = tmp_path / "campaigns"
    camp = root / "test-camp-01"
    (camp / "manifest").mkdir(parents=True)
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen()
        (camp / "manifest" / "runtime-config.json").write_text(json.dumps({"port": holder.getsockname()[1]}))
        rc = cmds.campaign_main(["stop-owned", "--campaign", "test-camp-01", "--root", str(root)])
    assert rc == 2 and "stop-owned refused: STOP_OWNED_INCOMPLETE" in capsys.readouterr().err


def test_the_vllm_holding_the_port_is_found_without_a_registry(tmp_path) -> None:
    if platform.system() != "Linux":
        pytest.skip("port owners are read from /proc (Linux); runs in the image and on the pod")
    port = _free_port()
    fake_vllm = tmp_path / "vllm" / "entrypoints" / "openai"
    fake_vllm.mkdir(parents=True)
    for d in (tmp_path / "vllm", tmp_path / "vllm" / "entrypoints", fake_vllm):
        (d / "__init__.py").write_text("")
    (fake_vllm / "api_server.py").write_text(
        "import socket, sys, time\n"
        "s = socket.socket(); s.bind(('127.0.0.1', int(sys.argv[sys.argv.index('--port') + 1]))); s.listen()\n"
        "time.sleep(120)\n")
    p = subprocess.Popen([sys.executable, "-m", "vllm.entrypoints.openai.api_server", "--port", str(port)],
                         cwd=tmp_path, start_new_session=True)
    try:
        for _ in range(100):
            if not rt.port_is_free(port):
                break
            __import__("time").sleep(0.05)
        report = rt.stop_lifecycle_servers(tmp_path / "campaign", port=port, term_timeout_s=2.0, kill_timeout_s=2.0)
        assert {"pid": p.pid, "found_by": "port_owner"} in report["stopped"] and report["port_free"] is True
    finally:
        if p.poll() is None:
            p.kill()
