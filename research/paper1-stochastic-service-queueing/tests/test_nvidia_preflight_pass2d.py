"""Pass 2d: preflight probes that failed on a real Runpod A100 pod (2026-11-20).

Decision record: docs/decisions/2026-11-20-paper1-v4-preflight-probes-note.md.
Tests marked ``real_linux`` run only on a Linux host (the Docker exercise on the Mac and the
cheap pod); they exercise the default /proc paths that the fake-file tests never reach.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
from pathlib import Path

import pytest
from test_nvidia_qualification import release_fixture, runtime_evidence_fixture
from test_nvidia_release import (
    _populate_verified_model_dir,
    _write_test_release_json_with_weight_digests,
)

from paper1 import nvidia_commands as cmds
from paper1 import nvidia_qualification as q
from paper1 import nvidia_release as release_module
from paper1 import nvidia_runtime as rt_module

def _require_real_linux() -> None:
    # The project forbids skip decorators; these tests skip in the body when not on Linux.
    if platform.system() != "Linux" or not Path("/proc/self/mounts").is_file():
        pytest.skip("needs a real Linux /proc (runs in the Docker exercise and on the pod)")


# --- Part A: the default mounts source -------------------------------------------------------


def test_default_mounts_source_is_proc_self_mounts() -> None:
    # /proc/mounts is the symlink "self/mounts" on every Linux host; the default must be its target.
    assert q._DEFAULT_PROC_MOUNTS_PATH == Path("/proc/self/mounts")


def test_default_mounts_source_is_used_on_linux(tmp_path: Path, monkeypatch) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    mounts = tmp_path / "self_mounts"
    mounts.write_text(
        "overlay / overlay rw,relatime 0 0\n"
        f"mfs#us-wa-1.runpod.net:9421 {ws} fuse rw,nosuid,nodev,relatime 0 0\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(q.platform, "system", lambda: "Linux")
    monkeypatch.setattr(q, "_DEFAULT_PROC_MOUNTS_PATH", mounts)
    assert q._verify_persistent_workspace_mount(ws) is True


def test_default_mounts_source_still_refuses_rootfs_workspace(tmp_path: Path, monkeypatch) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    mounts = tmp_path / "self_mounts"
    mounts.write_text("overlay / overlay rw,relatime 0 0\n", encoding="utf-8")
    monkeypatch.setattr(q.platform, "system", lambda: "Linux")
    monkeypatch.setattr(q, "_DEFAULT_PROC_MOUNTS_PATH", mounts)
    assert q._verify_persistent_workspace_mount(ws) is False


def test_default_mounts_source_still_refuses_tmpfs_workspace(tmp_path: Path, monkeypatch) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    mounts = tmp_path / "self_mounts"
    mounts.write_text(
        "overlay / overlay rw,relatime 0 0\n" f"tmpfs {ws} tmpfs rw 0 0\n", encoding="utf-8"
    )
    monkeypatch.setattr(q.platform, "system", lambda: "Linux")
    monkeypatch.setattr(q, "_DEFAULT_PROC_MOUNTS_PATH", mounts)
    assert q._verify_persistent_workspace_mount(ws) is False


def test_explicit_symlinked_mounts_path_is_still_refused(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    real = tmp_path / "mounts_real"
    real.write_text(f"/dev/nvme1n1 {ws} ext4 rw 0 0\n", encoding="utf-8")
    link = tmp_path / "mounts_link"
    link.symlink_to(real)
    assert q._verify_persistent_workspace_mount(ws, proc_mounts_path=link) is False
    assert q._verify_persistent_workspace_mount(ws, proc_mounts_path=real) is True


def test_real_linux_default_mounts_source_is_readable() -> None:
    _require_real_linux()
    assert q._DEFAULT_PROC_MOUNTS_PATH.is_file()
    assert not q._DEFAULT_PROC_MOUNTS_PATH.is_symlink()
    root_line = [ln for ln in q._DEFAULT_PROC_MOUNTS_PATH.read_text().splitlines() if ln.split()[1] == "/"]
    assert root_line, "no root mount in /proc/self/mounts"


def test_real_linux_workspace_disk_probe_returns_a_number() -> None:
    _require_real_linux()
    if not os.path.ismount("/workspace"):
        pytest.skip("needs a mounted /workspace")
    raw = q._probe_free_disk_gb()
    assert not raw.startswith("ERROR:"), raw
    assert float(raw) == pytest.approx(shutil.disk_usage("/workspace").free / 1024**3, rel=0.05)


# --- Part B1: listener exemption for Docker's embedded DNS, with an owner check ---------------


_TCP_HEADER = (
    "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
)


def _tcp_row(sl: int, addr_hex: str, port: int, state: str, inode: int) -> str:
    return (
        f"   {sl}: {addr_hex}:{port:04X} 00000000:0000 {state} 00000000:00000000 00:00000000 "
        f"00000000     0        0 {inode} 1 0000000000000000 100 0 0 10 0\n"
    )


def _fake_proc(tmp_path: Path, rows: list[str], owners: dict[int, list[int]]) -> tuple[Path, Path, Path]:
    tcp = tmp_path / "tcp"
    tcp.write_text(_TCP_HEADER + "".join(rows), encoding="utf-8")
    tcp6 = tmp_path / "tcp6"
    tcp6.write_text(_TCP_HEADER, encoding="utf-8")
    proc = tmp_path / "proc"
    proc.mkdir()
    for pid, inodes in owners.items():
        fd = proc / str(pid) / "fd"
        fd.mkdir(parents=True)
        (proc / str(pid) / "cmdline").write_bytes(f"proc{pid}\0--flag\0".encode())
        for i, inode in enumerate(inodes):
            (fd / str(i + 3)).symlink_to(f"socket:[{inode}]")
    return tcp, tcp6, proc


def test_decode_proc_net_ipv4_address() -> None:
    assert q._decode_proc_net_address("0B00007F") == "127.0.0.11"
    assert q._decode_proc_net_address("00000000") == "0.0.0.0"
    assert q._decode_proc_net_address("00000000000000000000000000000000") == "::"
    assert q._decode_proc_net_address("00000000000000000000000001000000") == "::1"


def test_docker_dns_listener_without_owner_is_exempt(tmp_path: Path) -> None:
    tcp, tcp6, proc = _fake_proc(
        tmp_path,
        [_tcp_row(0, "00000000", 22, "0A", 111), _tcp_row(1, "0B00007F", 38571, "0A", 222)],
        owners={497: [111]},
    )
    socks = json.loads(q._probe_listening_sockets(tcp_path=tcp, tcp6_path=tcp6, proc_root=proc))
    by_port = {s["port"]: s for s in socks}
    assert by_port[38571]["address"] == "127.0.0.11"
    assert by_port[38571]["owners"] == [] and by_port[38571]["owner_known"] is True
    assert by_port[38571]["exempt"] is True
    assert by_port[22]["exempt"] is False
    assert by_port[22]["owners"][0]["pid"] == 497


def test_docker_dns_address_owned_by_a_container_process_is_not_exempt(tmp_path: Path) -> None:
    tcp, tcp6, proc = _fake_proc(
        tmp_path, [_tcp_row(0, "0B00007F", 5353, "0A", 333)], owners={900: [333]}
    )
    socks = json.loads(q._probe_listening_sockets(tcp_path=tcp, tcp6_path=tcp6, proc_root=proc))
    assert socks[0]["exempt"] is False
    assert socks[0]["owners"][0]["pid"] == 900


def test_other_loopback_listener_without_owner_is_not_exempt(tmp_path: Path) -> None:
    tcp, tcp6, proc = _fake_proc(tmp_path, [_tcp_row(0, "0100007F", 8000, "0A", 444)], owners={})
    socks = json.loads(q._probe_listening_sockets(tcp_path=tcp, tcp6_path=tcp6, proc_root=proc))
    assert socks[0]["address"] == "127.0.0.1" and socks[0]["exempt"] is False


def test_unreadable_fd_table_makes_ownership_unknown_and_nothing_exempt(tmp_path: Path, monkeypatch) -> None:
    tcp, tcp6, proc = _fake_proc(tmp_path, [_tcp_row(0, "0B00007F", 38571, "0A", 222)], owners={10: [999]})
    real_listdir = os.listdir

    def deny(path):
        if str(path).endswith("/10/fd"):
            raise PermissionError(path)
        return real_listdir(path)

    monkeypatch.setattr(q.os, "listdir", deny)
    socks = json.loads(q._probe_listening_sockets(tcp_path=tcp, tcp6_path=tcp6, proc_root=proc))
    assert socks[0]["owner_known"] is False and socks[0]["exempt"] is False


def test_non_listening_rows_are_ignored(tmp_path: Path) -> None:
    tcp, tcp6, proc = _fake_proc(tmp_path, [_tcp_row(0, "0100007F", 40000, "01", 555)], owners={})
    assert json.loads(q._probe_listening_sockets(tcp_path=tcp, tcp6_path=tcp6, proc_root=proc)) == []


def _capture(outputs: dict[str, str]):
    return q.capture_runtime(probe_runner=lambda cmd: outputs.get(cmd, ""))


def _socket(address: str, port: int, *, exempt: bool, owners=(), known: bool = True) -> dict:
    return {
        "address": address, "port": port, "inode": port + 1, "owners": list(owners),
        "owner_known": known, "exempt": exempt,
        "exempt_reason": "DOCKER_EMBEDDED_DNS_NO_CONTAINER_OWNER" if exempt else None,
    }


def test_capture_drops_only_exempt_ports_and_records_every_socket() -> None:
    socks = [
        _socket("0.0.0.0", 22, exempt=False, owners=[{"pid": 497, "cmd": "sshd"}]),
        _socket("127.0.0.11", 38571, exempt=True),
    ]
    ev = _capture({"ports": "22 38571", "listening_sockets": json.dumps(socks)})
    assert ev.listening_ports == (22,)
    assert [s["port"] for s in ev.listening_sockets] == [22, 38571]


def test_capture_keeps_a_port_shared_by_an_exempt_and_a_foreign_socket() -> None:
    socks = [
        _socket("127.0.0.11", 38571, exempt=True),
        _socket("0.0.0.0", 38571, exempt=False, owners=[{"pid": 5, "cmd": "x"}]),
    ]
    ev = _capture({"ports": "22 38571", "listening_sockets": json.dumps(socks)})
    assert 38571 in ev.listening_ports


def test_capture_without_socket_probe_keeps_the_old_rule() -> None:
    ev = _capture({"ports": "22 38571"})
    assert ev.listening_ports == (22, 38571)
    assert ev.listening_sockets == ()


def test_check_runtime_accepts_exempt_docker_dns_listener() -> None:
    ev = runtime_evidence_fixture(
        listening_ports=(22,),
        listening_sockets=(_socket("127.0.0.11", 38571, exempt=True),),
    )
    rep = q.check_runtime(release_fixture(), ev)
    assert "FOREIGN_LISTENER_DETECTED" not in rep.errors


def test_check_runtime_refuses_an_exemption_that_breaks_the_signed_rule() -> None:
    for bad in (
        _socket("0.0.0.0", 38571, exempt=True),
        _socket("127.0.0.11", 38571, exempt=True, owners=[{"pid": 9, "cmd": "dnsmasq"}]),
        _socket("127.0.0.11", 38571, exempt=True, known=False),
    ):
        ev = runtime_evidence_fixture(listening_ports=(22,), listening_sockets=(bad,))
        rep = q.check_runtime(release_fixture(), ev)
        assert "FOREIGN_LISTENER_DETECTED" in rep.errors, bad


def test_preflight_report_round_trip_keeps_listening_sockets() -> None:
    ev = runtime_evidence_fixture(
        listening_ports=(22,), listening_sockets=(_socket("127.0.0.11", 38571, exempt=True),)
    )
    rep = q.check_runtime(release_fixture(), ev)
    back = q.preflight_report_from_dict(json.loads(json.dumps(q.preflight_report_to_dict(rep))))
    assert back.evidence is not None
    assert back.evidence.listening_sockets[0]["address"] == "127.0.0.11"


def test_real_linux_listening_sockets_probe_parses_this_host() -> None:
    _require_real_linux()
    raw = q._probe_listening_sockets()
    assert not raw.startswith("ERROR:"), raw
    for s in json.loads(raw):
        assert {"address", "port", "inode", "owners", "owner_known", "exempt"} <= set(s)
        if s["exempt"]:
            assert s["address"] == "127.0.0.11" and s["owners"] == []


# --- Preflight reports why it refused ---------------------------------------------------------


def _preflight_env(tmp_path: Path, monkeypatch, ports: str) -> tuple[argparse.Namespace, Path]:
    rel = tmp_path / "release.json"
    rel.write_text("{}", encoding="utf-8")
    camp = tmp_path / "campaigns" / "c1"
    (camp / "qualification").mkdir(parents=True)
    monkeypatch.setattr(cmds, "_verify_release_digests", lambda *_a, **_k: True)
    monkeypatch.setattr(cmds, "resolve_campaign_dir", lambda *_a, **_k: camp)
    monkeypatch.setattr(cmds, "_load_production_runtime_config", lambda *_a, **_k: {})
    monkeypatch.setattr(cmds, "_contains_forbidden_probe_overrides", lambda *_a, **_k: False)
    monkeypatch.setattr(cmds, "_verify_execution_assets_ready", lambda *_a, **_k: True)
    monkeypatch.setattr(q, "release_expectation_from_dict", lambda *_a, **_k: release_fixture())
    outputs = {"uname": "Linux", "python": "3.12.9", "vcpu": "27", "ram_gb": "232.8",
               "free_disk_gb": "177000.0", "ports": ports}
    monkeypatch.setattr(q, "make_system_probe_runner", lambda **_k: (lambda c: outputs.get(c, "")))
    args = argparse.Namespace(release=rel, root=tmp_path / "campaigns", campaign="c1")
    return args, camp


def test_preflight_refusal_writes_reasons_report_and_stderr(tmp_path: Path, monkeypatch, capsys) -> None:
    args, camp = _preflight_env(tmp_path, monkeypatch, ports="22 8000")
    stale = camp / "qualification" / "preflight-report.json"
    stale.write_text('{"preflight_ok": true}\n', encoding="utf-8")
    (camp / "preflight.json").write_text('{"preflight_ok": true}\n', encoding="utf-8")

    assert cmds._run_preflight_cmd(args, {}) == 2

    failure = json.loads((camp / "qualification" / "preflight-failure.json").read_text())
    assert failure["status"] == "FAILED"
    assert "FOREIGN_LISTENER_DETECTED" in failure["reasons"]
    assert failure["preflight_report"]["evidence"]["probe_status"]["listening_ports"] == "ok"
    report = json.loads((camp / "preflight.json").read_text())
    assert report["preflight_ok"] is False and "FOREIGN_LISTENER_DETECTED" in report["errors"]
    assert not stale.exists()  # an earlier OK report can no longer be read as current
    assert any(p.name.startswith("preflight-report.json.superseded-") for p in (camp / "qualification").iterdir())
    err = capsys.readouterr().err
    assert "preflight refused:" in err and "FOREIGN_LISTENER_DETECTED" in err


def test_preflight_refusal_before_probes_names_the_step(tmp_path: Path, monkeypatch, capsys) -> None:
    args, camp = _preflight_env(tmp_path, monkeypatch, ports="22")
    monkeypatch.setattr(cmds, "_verify_execution_assets_ready", lambda *_a, **_k: False)
    assert cmds._run_preflight_cmd(args, {}) == 2
    failure = json.loads((camp / "qualification" / "preflight-failure.json").read_text())
    assert failure["reasons"] == ["PREFLIGHT_ASSETS_NOT_READY"]
    assert failure["preflight_report"] is None
    assert "PREFLIGHT_ASSETS_NOT_READY" in capsys.readouterr().err


def test_preflight_success_still_writes_ok_report_and_no_failure(tmp_path: Path, monkeypatch) -> None:
    args, camp = _preflight_env(tmp_path, monkeypatch, ports="22")
    monkeypatch.setattr(q, "check_runtime", lambda *_a, **_k: q.PreflightReport(
        preflight_ok=True, rent_ready=True, errors=(), warnings=(), evidence_sha256="x",
        evidence=runtime_evidence_fixture()))
    assert cmds._run_preflight_cmd(args, {}) == 0
    assert json.loads((camp / "preflight.json").read_text())["preflight_ok"] is True
    assert not (camp / "qualification" / "preflight-failure.json").exists()


# --- prepare-assets writes REVISION when materialising a pinned snapshot ------------------------


def _hf_cache_with_snapshots(cache: Path, *, drop_revision: bool, bad_revision: bool = False) -> None:
    for key, desc in release_module.PINNED_MODEL_ASSET_DESCRIPTORS.items():
        snap = cache / ("models--" + desc.repo_id.replace("/", "--")) / "snapshots" / desc.revision
        _populate_verified_model_dir(snap, key, include_weights=True)
        if drop_revision:
            (snap / "REVISION").unlink()
        if bad_revision:
            (snap / "REVISION").write_text("0" * 40 + "\n", encoding="utf-8")


def test_prepare_assets_from_hf_cache_writes_pinned_revision(tmp_path: Path) -> None:
    rel = _write_test_release_json_with_weight_digests(tmp_path / "release.json")
    cache = tmp_path / "hf-cache"
    _hf_cache_with_snapshots(cache, drop_revision=True)
    res = release_module.prepare_release_assets(
        release_json_path=rel, asset_root=tmp_path / "models", hf_cache_dir=cache, require_full_weights=True
    )
    assert res.verified is True, res.errors
    for key, desc in release_module.PINNED_MODEL_ASSET_DESCRIPTORS.items():
        assert (tmp_path / "models" / key / "REVISION").read_text(encoding="utf-8") == desc.revision + "\n"


def test_prepare_assets_does_not_overwrite_a_wrong_revision_in_the_cache(tmp_path: Path) -> None:
    rel = _write_test_release_json_with_weight_digests(tmp_path / "release.json")
    cache = tmp_path / "hf-cache"
    _hf_cache_with_snapshots(cache, drop_revision=False, bad_revision=True)
    res = release_module.prepare_release_assets(
        release_json_path=rel, asset_root=tmp_path / "models", hf_cache_dir=cache, require_full_weights=True
    )
    assert res.verified is False
    assert any("REVISION_MISMATCH" in e for e in res.errors)


# --- cgroup CPU accounting, diagnostic only (v1 and v2) -----------------------------------------


def test_cgroup_v2_cpu_accounting(tmp_path: Path) -> None:
    (tmp_path / "cpu.max").write_text("1360000 100000\n")
    (tmp_path / "cpu.stat").write_text(
        "usage_usec 500\nuser_usec 300\nsystem_usec 200\nnr_periods 10\nnr_throttled 2\nthrottled_usec 7000\n"
    )
    got = rt_module._read_cgroup_cpu_accounting(cgroup_root=tmp_path)
    assert got["cgroup_version"] == 2
    assert got["quota_cpus"] == pytest.approx(13.6)
    assert got["stat"]["nr_throttled"] == 2 and got["stat"]["throttled_usec"] == 7000


def test_cgroup_v1_cpu_accounting(tmp_path: Path) -> None:
    cpu = tmp_path / "cpu"
    cpu.mkdir()
    (cpu / "cpu.cfs_quota_us").write_text("2720000\n")
    (cpu / "cpu.cfs_period_us").write_text("100000\n")
    (cpu / "cpu.stat").write_text("nr_periods 10\nnr_throttled 0\nthrottled_time 0\n")
    got = rt_module._read_cgroup_cpu_accounting(cgroup_root=tmp_path)
    assert got["cgroup_version"] == 1
    assert got["quota_cpus"] == pytest.approx(27.2)
    assert got["stat"]["nr_throttled"] == 0


def test_cgroup_unlimited_and_missing(tmp_path: Path) -> None:
    (tmp_path / "cpu.max").write_text("max 100000\n")
    (tmp_path / "cpu.stat").write_text("usage_usec 1\n")
    assert rt_module._read_cgroup_cpu_accounting(cgroup_root=tmp_path)["quota_cpus"] is None
    empty = tmp_path / "empty"
    empty.mkdir()
    got = rt_module._read_cgroup_cpu_accounting(cgroup_root=empty)
    assert got["cgroup_version"] is None and got["error"]


def test_cpu_accounting_delta() -> None:
    start = {"cgroup_version": 2, "stat": {"nr_throttled": 2, "throttled_usec": 100, "nr_periods": 5}}
    end = {"cgroup_version": 2, "stat": {"nr_throttled": 5, "throttled_usec": 400, "nr_periods": 9}}
    assert rt_module._cpu_accounting_delta(start, end) == {
        "nr_periods": 4, "nr_throttled": 3, "throttled_usec": 300,
    }


def test_real_linux_cgroup_cpu_accounting_reads_this_host() -> None:
    _require_real_linux()
    got = rt_module._read_cgroup_cpu_accounting()
    assert got["cgroup_version"] in (1, 2), got
    assert "nr_throttled" in got["stat"]


# --- Audit (4): a hanging nvidia-smi is a probe error, not a crash -----------------------------


def _timeout_run(*args, **kwargs):
    raise q.subprocess.TimeoutExpired(cmd=args[0] if args else "nvidia-smi", timeout=kwargs.get("timeout", 1))


def test_nvidia_smi_timeout_becomes_a_probe_error(monkeypatch) -> None:
    monkeypatch.setattr(q.platform, "system", lambda: "Linux")
    monkeypatch.setattr(q.subprocess, "run", _timeout_run)
    runner = q.make_system_probe_runner()
    assert runner("nvidia-smi") == "ERROR:NVIDIA_SMI_TIMEOUT"
    assert runner("driver_version") == ""
    ev = q.capture_runtime(probe_runner=lambda c: {"nvidia-smi": "ERROR:NVIDIA_SMI_TIMEOUT"}.get(c, ""))
    assert "NVIDIA_SMI_TIMEOUT" in ev.probe_errors


def test_preflight_reports_a_subprocess_timeout_instead_of_crashing(tmp_path: Path, monkeypatch, capsys) -> None:
    args, camp = _preflight_env(tmp_path, monkeypatch, ports="22")

    def boom(**_k):
        raise q.subprocess.TimeoutExpired(cmd="nvidia-smi", timeout=10)

    monkeypatch.setattr(q, "capture_runtime", boom)
    assert cmds._run_preflight_cmd(args, {}) == 2
    failure = json.loads((camp / "qualification" / "preflight-failure.json").read_text())
    assert failure["reasons"] == ["PREFLIGHT_EXCEPTION:TimeoutExpired"]


# --- Audit (3): the KV metric name of the pinned vLLM 0.25.0 -----------------------------------

import subprocess  # noqa: E402

from analysis.preregistered import measurement_checks_v4 as mc  # noqa: E402


def test_kv_metric_name_is_the_one_vllm_0_25_0_exposes() -> None:
    # Read from the pinned source in the 2c image (v1/metrics/loggers.py), 2026-11-20.
    assert cmds.VLLM_KV_CACHE_USAGE_METRIC == "vllm:kv_cache_usage_perc"


def _sample_rows(tmp_path: Path, metrics: dict) -> list[dict]:
    out = tmp_path / "kv.jsonl"
    cmds.run_kv_sampler("http://x/v1", out, fetch=lambda _u: metrics, sleep=lambda _s: None, max_seconds=0.0)
    return [json.loads(x) for x in out.read_text().splitlines() if x.strip()]


def test_kv_sampler_reads_the_pinned_metric_and_records_its_name(tmp_path: Path) -> None:
    rows = _sample_rows(tmp_path, {"vllm:kv_cache_usage_perc": 0.42, "running": 3, "waiting": 1})
    assert rows[0]["kv_cache_usage_perc"] == 0.42
    assert rows[0]["kv_metric_name"] == "vllm:kv_cache_usage_perc"


def test_kv_sampler_does_not_read_the_old_name_and_says_why(tmp_path: Path) -> None:
    rows = _sample_rows(tmp_path, {"vllm:gpu_cache_usage_perc": 0.42, "running": 3, "waiting": 1})
    assert rows[0]["kv_cache_usage_perc"] is None
    assert rows[0]["kv_missing_reason"] == "METRIC_ABSENT:vllm:kv_cache_usage_perc"


def test_m3_is_not_computed_when_the_metric_is_absent() -> None:
    rows = [{"kv_cache_usage_perc": None, "kv_missing_reason": "METRIC_ABSENT:vllm:kv_cache_usage_perc"}] * 30
    res = mc.m3_kv_peak(rows, 30.0)
    assert res["status"] == "NOT_COMPUTED"
    assert res["reason"] == "METRIC_ABSENT:vllm:kv_cache_usage_perc"
    assert res["peak_kv_cache_usage_perc"] is None


def _upstream_python() -> str | None:
    py = os.environ.get("PAPER1_UPSTREAM_PYTHON")
    return py if py and Path(py).is_file() else None


def test_in_image_vllm_source_exposes_the_pinned_kv_metric() -> None:
    if _upstream_python() is None:
        pytest.skip("needs the image's upstream Python with vLLM")
    code = (
        "import importlib.util, pathlib;"
        "r=pathlib.Path(importlib.util.find_spec('vllm').origin).parent;"
        "t=(r/'v1'/'metrics'/'loggers.py').read_text();"
        "print('\"vllm:kv_cache_usage_perc\"' in t, '\"vllm:gpu_cache_usage_perc\"' in t)"
    )
    out = subprocess.run([_upstream_python(), "-c", code], capture_output=True, text=True, timeout=120, check=True)
    assert out.stdout.split() == ["True", "False"]


def test_in_image_vllm_request_logging_is_off_by_default() -> None:
    if _upstream_python() is None:
        pytest.skip("needs the image's upstream Python with vLLM")
    code = (
        "import importlib.util, pathlib;"
        "r=pathlib.Path(importlib.util.find_spec('vllm').origin).parent;"
        "print('enable_log_requests: bool = False' in (r/'engine'/'arg_utils.py').read_text(),"
        " 'enable_log_outputs: bool = False' in (r/'entrypoints'/'openai'/'cli_args.py').read_text())"
    )
    out = subprocess.run([_upstream_python(), "-c", code], capture_output=True, text=True, timeout=120, check=True)
    assert out.stdout.split() == ["True", "True"]


def test_request_logging_flags_are_forbidden_in_the_locked_server_command() -> None:
    for flag in ("--enable-log-requests", "--enable-log-outputs"):
        assert flag in rt_module.FORBIDDEN_SERVING_FLAGS


# --- Audit (1)(2): vLLM startup timeout, startup duration, vLLM log to a capped file --------------

import io  # noqa: E402


class _PipeProc:
    _next_pid = 52000

    def __init__(self, cmd, **kwargs) -> None:
        _PipeProc._next_pid += 1
        self.pid = _PipeProc._next_pid
        self.kwargs = kwargs
        self.stdout = io.BytesIO(b"INFO loading weights\n" + b"x" * 200 + b"\nINFO Application startup complete.\n")
        self._rc = None

    def poll(self):
        return self._rc

    def terminate(self):
        self._rc = 0

    def kill(self):
        self._rc = -9

    def wait(self, timeout=None):
        self._rc = 0
        return 0


def _start(tmp_path: Path, monkeypatch, cfg: dict) -> tuple[object, Path]:
    monkeypatch.setattr("subprocess.Popen", _PipeProc)
    monkeypatch.setattr(rt_module, "is_process_alive", lambda _pid: True)
    monkeypatch.setattr(rt_module, "get_process_start_identity", lambda _pid: None)
    monkeypatch.setattr(rt_module.SingleGpuServerLifecycleManager, "_verify_spawned_process_cmdline", lambda *_a: None)
    seen = {}

    def healthy(self, timeout_s):
        seen["timeout_s"] = timeout_s
        return True

    monkeypatch.setattr(rt_module.SingleGpuServerLifecycleManager, "wait_healthy", healthy)
    mgr = rt_module.SingleGpuServerLifecycleManager(campaign_dir=tmp_path, port=8000, runtime_cfg=cfg)
    mgr.start_server("main7b", "C")
    for _ in range(50):
        logs = list((tmp_path / "logs" / "vllm").glob("main7b-C-*.log"))
        if logs and b"startup complete" in logs[0].read_bytes():
            break
        import time as _t
        _t.sleep(0.02)
    return seen, tmp_path / "logs" / "vllm"


def test_vllm_waits_the_configured_600_s_and_records_startup(tmp_path: Path, monkeypatch) -> None:
    seen, logdir = _start(tmp_path, monkeypatch, {"startup_timeout_s": 600.0, "health_timeout_s": 600.0})
    assert seen["timeout_s"] == 600.0
    events = [json.loads(x) for x in (logdir / "startup-events.jsonl").read_text().splitlines()]
    assert events[-1]["server"] == "main7b-C" and events[-1]["healthy"] is True
    assert events[-1]["health_timeout_s"] == 600.0 and events[-1]["startup_s"] >= 0.0


def test_vllm_output_goes_to_a_log_file_not_devnull(tmp_path: Path, monkeypatch) -> None:
    _seen, logdir = _start(tmp_path, monkeypatch, {})
    log = next(logdir.glob("main7b-C-*.log"))
    assert b"Application startup complete" in log.read_bytes()
    # The preflight log excerpt reads <campaign>/logs/*.log only; vLLM logs stay in logs/vllm/.
    assert not list((tmp_path / "logs").glob("*.log"))


def test_vllm_log_is_capped(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(rt_module, "VLLM_LOG_CAP_BYTES", 64)
    _seen, logdir = _start(tmp_path, monkeypatch, {})
    data = next(logdir.glob("main7b-C-*.log")).read_bytes()
    assert len(data) < 64 + 200
    assert b"[paper1: vLLM log truncated at 64 bytes" in data
    assert rt_module.VLLM_LOG_TRUNCATION_MARKER in data


def test_a_truncated_vllm_log_leaves_an_empty_flag_file(tmp_path: Path, monkeypatch) -> None:
    """A2 final review I4 (ruling): truncation also creates an empty sibling ``<log>.truncated`` (DEV path)."""
    monkeypatch.setattr(rt_module, "VLLM_LOG_CAP_BYTES", 64)
    _seen, logdir = _start(tmp_path, monkeypatch, {})
    log = next(logdir.glob("main7b-C-*.log"))
    flag = log.with_name(log.name + ".truncated")
    for _ in range(100):
        if flag.exists():
            break
        import time as _t

        _t.sleep(0.02)
    assert flag.is_file() and flag.stat().st_size == 0


def test_an_untruncated_vllm_log_has_no_flag_file(tmp_path: Path, monkeypatch) -> None:
    _seen, logdir = _start(tmp_path, monkeypatch, {})
    assert not list(logdir.glob("*.truncated"))


def test_the_flag_file_is_written_next_to_a_final_log(tmp_path: Path) -> None:
    """FINAL path: the pump writes the flag next to a sealed-final/logs/vllm log; nothing else is needed."""
    log = tmp_path / "sealed-final" / "logs" / "vllm" / "main7b-C-1.log"
    log.parent.mkdir(parents=True)
    rt_module._pump_capped_log(io.BytesIO(b"aaaa\n" * 10), log, 16)
    assert (log.parent / "main7b-C-1.log.truncated").is_file()
    assert (log.parent / "main7b-C-1.log.truncated").stat().st_size == 0
    small = log.with_name("main7b-C-2.log")
    rt_module._pump_capped_log(io.BytesIO(b"aaaa\n"), small, 16)
    assert not small.with_name(small.name + ".truncated").exists()


def test_vllm_log_cap_is_at_least_200_mib_6d6_g4() -> None:
    """Sample-size record 6D.6, G4: the cap is 256 MiB (at least 200 MiB), the marker is named."""
    assert rt_module.VLLM_LOG_CAP_BYTES == 256 * 1024 * 1024
    assert rt_module.VLLM_LOG_CAP_BYTES >= 200 * 1024 * 1024
    assert rt_module.VLLM_LOG_TRUNCATION_MARKER == b"[paper1: vLLM log truncated at "


def test_runtime_config_writer_sets_600_s_vllm_startup() -> None:
    src = (Path(__file__).resolve().parents[1] / "environment" / "nvidia" / "prepare-operator-inputs.py").read_text()
    assert '"startup_timeout_s": VLLM_STARTUP_TIMEOUT_S' in src and '"health_timeout_s": VLLM_STARTUP_TIMEOUT_S' in src
    assert "VLLM_STARTUP_TIMEOUT_S = 600.0" in src


# --- Audit (5): the real preflight runs the vLLM source and CLI-flag checks ---------------------


def test_system_probe_runner_is_marked_as_the_real_host_runner() -> None:
    assert getattr(q.make_system_probe_runner(), "paper1_system_probe_runner", False) is True


def test_capture_with_the_system_runner_runs_the_vllm_checks(monkeypatch) -> None:
    def runner(cmd: str) -> str:
        return {"vllm --help=all": "no flags here", "vllm-installed-source": ""}.get(cmd, "")

    runner.paper1_system_probe_runner = True  # what make_system_probe_runner returns
    ev = q.capture_runtime(probe_runner=runner)
    assert ev.probe_status["vllm_cli_flags"] == "error"
    assert ev.probe_status["vllm_installed_source"] == "error"
    assert "VLLM_INSTALLED_SOURCE_UNVERIFIABLE" in ev.probe_errors


def test_preflight_command_path_reaches_the_vllm_checks(tmp_path: Path, monkeypatch) -> None:
    args, camp = _preflight_env(tmp_path, monkeypatch, ports="22")
    outputs = {"uname": "Linux", "ports": "22", "vllm --help=all": ""}

    def system_runner(**_k):
        def run(cmd: str) -> str:
            return outputs.get(cmd, "")

        run.paper1_system_probe_runner = True
        return run

    monkeypatch.setattr(q, "make_system_probe_runner", system_runner)
    assert cmds._run_preflight_cmd(args, {}) == 2
    failure = json.loads((camp / "qualification" / "preflight-failure.json").read_text())
    status = failure["preflight_report"]["evidence"]["probe_status"]
    assert status["vllm_cli_flags"] == "error" and status["vllm_installed_source"] == "error"
