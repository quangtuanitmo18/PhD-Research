"""R2 run 3: ``resolve-unconfirmed-stop`` on the Mac host (finding of the run-3 tiny loss probe, 2026-12-14).

The production command runs the four L4 checks with the system probes of the pod (Linux): the process scan reads
``/proc/<pid>/cmdline`` (``scan_processes_referencing_campaign``), the port probe ``/proc/net/tcp*`` or ``ss -lnt``,
the GPU probe ``nvidia-smi``. On the Mac none exists, so the probe refused ``PROC_SCAN_UNAVAILABLE`` and DEV stopped
there; the pod (Linux) is not affected. The driver gets a Mac seam, like ``preflight-seam``: mode ``resolve-seam``
runs the production ``resolve-unconfirmed-stop`` (``nvidia_commands.campaign_main``) with
- the process scan over a ``/proc``-shaped snapshot of the Mac's real process table (``ps``: pid, ppid, argv);
- the listening ports of the Mac (``lsof``), in the probe's output format;
- the GPU probe answered "no compute process" (the Mac has no NVIDIA GPU; labelled FAKED_ON_MAC like mac_probes).
The seam is used only when the driver is told to (``set_resolve_seam``; ``main`` sets it off Linux); the default
command stays ``paper1ctl resolve-unconfirmed-stop`` (pinned by tests/test_rehearsal_d6_unconfirmed_stop.py).
Test harness only: src/paper1 is unchanged.
"""

from __future__ import annotations

from pathlib import Path

from paper1 import nvidia_campaign as nc
from tests.t3_fake_vllm import rehearsal_three_campaigns as drv
from tests.test_rehearsal_d6_unconfirmed_stop import _pod

DEV = drv.DEV
SEAM_STEPS = (f"{DEV}.resolve-unconfirmed-stop", f"{DEV}.probe-resolve-again", f"{DEV}.probe-resolve-after-resume")


def test_the_default_keeps_the_production_command(tmp_path: Path) -> None:
    r = _pod(tmp_path)
    r.all()
    for step in SEAM_STEPS:
        assert r.call(step)[1][:2] == ["paper1ctl", "resolve-unconfirmed-stop"], step


def test_with_the_seam_every_resolve_runs_the_seam_mode_with_the_same_arguments(tmp_path: Path) -> None:
    r = _pod(tmp_path)
    r.set_resolve_seam(True)
    r.all()
    want = ["py", "-m", "tests.t3_fake_vllm.rehearsal_three_campaigns", "resolve-seam", str(r.root), DEV,
            drv.REHEARSAL_OPERATOR]
    for step in SEAM_STEPS:
        _s, argv, env = r.call(step)
        assert argv == want, step
        assert env["PYTHONPATH"].split(":")[0] == str(r.chain.TESTS_ROOT)
    rows = {row["step"]: row for row in r.outcome_rows()}
    assert rows[f"{DEV}.probe-already-resolved"]["refusal"] == "ALREADY_RESOLVED"
    assert rows[f"{DEV}.probe-after-resume-recorded"]["answer"] == "NOTHING_TO_RESOLVE"


def test_the_proc_snapshot_lets_the_production_scan_find_a_writer_and_follow_ancestors(tmp_path: Path) -> None:
    camp_root = tmp_path / "campaigns" / DEV
    ps_rows = [(101, 1, ["/usr/bin/python3", "-m", "paper1.nvidia_commands", "collect", "--root",
                         str(camp_root.parent), "--campaign", DEV]),
               (102, 1, ["/bin/zsh", "-l"]),
               (103, 102, ["/usr/bin/tail", "-f", str(camp_root / "logs" / "x.log")])]
    proc = drv.mac_proc_snapshot(tmp_path / "proc", ps_rows)
    scan = nc.scan_processes_referencing_campaign(camp_root, DEV, proc_root=proc)
    assert scan["processes_scanned"] == 3
    assert sorted(h["pid"] for h in scan["live_references"]) == [101, 103] and scan["passed"] is False
    clean = drv.mac_proc_snapshot(tmp_path / "proc2", [ps_rows[1]])
    assert nc.scan_processes_referencing_campaign(camp_root, DEV, proc_root=clean)["passed"] is True
    stat = (proc / "103" / "stat").read_text(encoding="utf-8")
    assert int(stat[stat.rindex(")") + 1:].split()[1]) == 102


def test_ps_output_is_parsed_into_pid_ppid_and_argv() -> None:
    text = "  101     1 /usr/bin/python3 -m paper1.nvidia_commands collect\n  7 1 /sbin/launchd\n\n"
    assert drv.parse_ps_rows(text) == [(101, 1, ["/usr/bin/python3", "-m", "paper1.nvidia_commands", "collect"]),
                                       (7, 1, ["/sbin/launchd"])]


def test_lsof_listening_ports_in_the_probe_format() -> None:
    text = ("COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\n"
            "python3 1 u 3u IPv4 0x1 0t0 TCP 127.0.0.1:8000 (LISTEN)\n"
            "rapportd 2 u 4u IPv6 0x2 0t0 TCP *:49152 (LISTEN)\n"
            "x 3 u 5u IPv4 0x3 0t0 TCP [::1]:631 (LISTEN)\n")
    assert drv.parse_lsof_listening_ports(text) == "631 8000 49152"
    assert drv.parse_lsof_listening_ports("") == ""  # lsof prints nothing (rc 1) when no port listens


def test_the_seam_runs_the_production_command_with_the_mac_probes(tmp_path: Path, monkeypatch) -> None:
    seen: dict = {}

    def fake_main(argv):
        from paper1 import nvidia_campaign as camp
        from paper1 import nvidia_qualification as q

        seen["argv"] = list(argv)
        seen["gpu"] = q._probe_foreign_gpu_pids()
        seen["ports"] = q._probe_listening_ports()
        seen["proc_root"] = camp.resolve_unconfirmed_stop.keywords["proc_root"]
        return 2

    from paper1 import nvidia_commands as cmds

    monkeypatch.setattr(cmds, "campaign_main", fake_main)
    monkeypatch.setattr(drv, "mac_ps_rows", lambda: [(5, 1, ["/bin/zsh"])])
    monkeypatch.setattr(drv, "mac_listening_ports", lambda: "22 8000")
    orig = nc.resolve_unconfirmed_stop
    rc = drv.resolve_seam_main([str(tmp_path / "campaigns"), DEV, "OP"])
    assert rc == 2
    assert seen["argv"] == ["resolve-unconfirmed-stop", "--campaign", DEV, "--root", str(tmp_path / "campaigns"),
                            "--operator", "OP"]
    assert seen["gpu"] == "" and seen["ports"] == "22 8000"
    assert (Path(seen["proc_root"]) / "5" / "cmdline").is_file() is False  # the snapshot is removed after the call
    assert nc.resolve_unconfirmed_stop is orig  # the module is restored
